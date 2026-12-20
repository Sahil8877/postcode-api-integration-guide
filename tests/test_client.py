"""Tests use a fake HTTP session, so they run offline and instantly."""

import os
import sys
import unittest

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from postcode_client import (APIError, InvalidPostcode, PostcodeClient,  # noqa: E402
                             PostcodeNotFound, normalise, quote_prefill)


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.text = str(body)

    def json(self):
        return self._body


class FakeSession:
    """Plays back a list of responses (or exceptions) in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def request(self, method, url, json=None, timeout=None):
        self.calls.append((method, url, json, timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


GLASGOW = {"postcode": "G1 1XQ", "country": "Scotland", "region": None,
           "admin_district": "Glasgow City", "latitude": 55.86, "longitude": -4.25}


def make_client(replies):
    waits = []
    client = PostcodeClient(session=FakeSession(replies), sleep=waits.append)
    return client, waits


class NormaliseTests(unittest.TestCase):
    def test_adds_space_and_uppercases(self):
        self.assertEqual(normalise(" g11xq "), "G1 1XQ")
        self.assertEqual(normalise("pa1  1aa"), "PA1 1AA")

    def test_rejects_rubbish_before_calling_api(self):
        for bad in ["", "hello", "12345", "G1", None]:
            with self.assertRaises(InvalidPostcode):
                normalise(bad)


class LookupTests(unittest.TestCase):
    def test_success(self):
        client, _ = make_client([FakeResponse(200, {"status": 200, "result": GLASGOW})])
        self.assertEqual(client.lookup("g11xq")["admin_district"], "Glasgow City")
        method, url, _, timeout = client.session.calls[0]
        self.assertEqual(method, "GET")
        self.assertTrue(url.endswith("/postcodes/G1%201XQ"))
        self.assertEqual(timeout, 10)

    def test_404_is_not_found_and_not_retried(self):
        client, waits = make_client([FakeResponse(404, {"status": 404})])
        with self.assertRaises(PostcodeNotFound):
            client.lookup("ZZ9 9ZZ")
        self.assertEqual(len(client.session.calls), 1)
        self.assertEqual(waits, [])

    def test_400_is_not_retried(self):
        client, _ = make_client([FakeResponse(400, {"status": 400})])
        with self.assertRaises(APIError) as ctx:
            client.lookup("G1 1XQ")
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(len(client.session.calls), 1)

    def test_429_then_success_uses_retry_after(self):
        client, waits = make_client([
            FakeResponse(429, headers={"Retry-After": "3"}),
            FakeResponse(200, {"status": 200, "result": GLASGOW}),
        ])
        self.assertEqual(client.lookup("G1 1XQ")["postcode"], "G1 1XQ")
        self.assertEqual(waits, [3])

    def test_500s_back_off_then_give_up(self):
        client, waits = make_client([FakeResponse(500)] * 4)
        with self.assertRaises(APIError):
            client.lookup("G1 1XQ")
        self.assertEqual(waits, [1.0, 2.0, 4.0])
        self.assertEqual(len(client.session.calls), 4)

    def test_network_error_is_retried(self):
        client, waits = make_client([
            requests.ConnectionError("boom"),
            FakeResponse(200, {"status": 200, "result": GLASGOW}),
        ])
        self.assertEqual(client.lookup("G1 1XQ")["country"], "Scotland")
        self.assertEqual(waits, [1.0])


class BulkTests(unittest.TestCase):
    def test_batches_of_100_and_maps_back_to_input(self):
        inputs = [f"G1 {i % 10}AA" for i in range(150)]
        unique = list(dict.fromkeys(normalise(p) for p in inputs))

        def reply(batch):
            return FakeResponse(200, {"status": 200, "result": [
                {"query": pc, "result": {"postcode": pc}} for pc in batch]})

        client, _ = make_client([reply(unique[:100])])
        results = client.bulk_lookup(inputs)
        self.assertEqual(len(client.session.calls), 1)  # only 10 unique postcodes
        self.assertEqual(results["G1 0AA"]["postcode"], "G1 0AA")

    def test_more_than_100_unique_is_split(self):
        inputs = [f"G{a} {b}AB" for a in range(1, 13) for b in range(10)]  # 120
        client, _ = make_client([
            FakeResponse(200, {"status": 200, "result": []}),
            FakeResponse(200, {"status": 200, "result": []}),
        ])
        client.bulk_lookup(inputs)
        sizes = [len(call[2]["postcodes"]) for call in client.session.calls]
        self.assertEqual(sizes, [100, 20])

    def test_invalid_inputs_become_none_without_a_call(self):
        client, _ = make_client([FakeResponse(200, {"status": 200, "result": [
            {"query": "G1 1XQ", "result": GLASGOW},
            {"query": "ZZ9 9ZZ", "result": None},
        ]})])
        results = client.bulk_lookup(["g1 1xq", "ZZ9 9ZZ", "nope"])
        self.assertEqual(results["g1 1xq"]["country"], "Scotland")
        self.assertIsNone(results["ZZ9 9ZZ"])
        self.assertIsNone(results["nope"])
        self.assertEqual(client.session.calls[0][2], {"postcodes": ["G1 1XQ", "ZZ9 9ZZ"]})


class PrefillTests(unittest.TestCase):
    def test_picks_quote_fields(self):
        self.assertEqual(quote_prefill(GLASGOW)["local_authority"], "Glasgow City")


if __name__ == "__main__":
    unittest.main()
