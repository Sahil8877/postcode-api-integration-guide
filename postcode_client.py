"""A small, careful client for the Postcodes.io API.

Postcodes.io is a free, public REST API for UK postcode data. It needs no
API key. This client shows the habits a real integration needs:

* normalising user input before sending it
* timeouts on every request
* retrying only the errors that are worth retrying (429 and 5xx)
* backing off between retries, and honouring Retry-After
* turning HTTP errors into clear Python exceptions
* splitting bulk requests into batches the API accepts (100 per call)
"""

import re
import time

import requests

BASE_URL = "https://api.postcodes.io"
BULK_LIMIT = 100  # Postcodes.io accepts up to 100 postcodes per bulk request
RETRY_STATUSES = {429, 500, 502, 503, 504}

# Rough shape check for UK postcodes. The API is the final judge.
POSTCODE_PATTERN = re.compile(r"^[A-Z]{1,2}[0-9][A-Z0-9]? ?[0-9][A-Z]{2}$")


class PostcodeError(Exception):
    """Base class for every error this client raises."""


class InvalidPostcode(PostcodeError):
    """The input is not shaped like a UK postcode, so we never sent it."""


class PostcodeNotFound(PostcodeError):
    """The API answered 404: the postcode does not exist or is not valid."""


class APIError(PostcodeError):
    """The API failed, or kept failing after all retries."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def normalise(postcode):
    """Turn ' g11xq ' into 'G1 1XQ'. Raise InvalidPostcode if it can't be one."""
    if not isinstance(postcode, str):
        raise InvalidPostcode(f"Expected text, got {type(postcode).__name__}")
    compact = re.sub(r"\s+", "", postcode).upper()
    if len(compact) < 5 or len(compact) > 7:
        raise InvalidPostcode(f"{postcode!r} is not the length of a UK postcode")
    spaced = compact[:-3] + " " + compact[-3:]
    if not POSTCODE_PATTERN.match(spaced):
        raise InvalidPostcode(f"{postcode!r} is not shaped like a UK postcode")
    return spaced


class PostcodeClient:
    def __init__(self, base_url=BASE_URL, timeout=10, max_retries=3,
                 backoff=1.0, session=None, sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = session or requests.Session()
        self._sleep = sleep  # swapped out in tests so they run instantly

    def _request(self, method, path, json_body=None):
        """Send one request, retrying 429 and 5xx with exponential backoff."""
        url = f"{self.base_url}{path}"
        last_problem = None

        for attempt in range(self.max_retries + 1):
            response = None
            try:
                response = self.session.request(
                    method, url, json=json_body, timeout=self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_problem = APIError(f"Network problem calling {url}: {exc}")
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code == 404:
                    raise PostcodeNotFound(f"Not found: {path}")
                if response.status_code not in RETRY_STATUSES:
                    # 400 and similar: our request is wrong, so retrying won't help
                    raise APIError(
                        f"{method} {path} failed with {response.status_code}: "
                        f"{response.text[:200]}",
                        status=response.status_code)
                last_problem = APIError(
                    f"{method} {path} returned {response.status_code}",
                    status=response.status_code)

            if attempt < self.max_retries:
                self._sleep(self._wait_time(attempt, response))

        raise APIError(f"Gave up after {self.max_retries + 1} attempts. "
                       f"Last problem: {last_problem}",
                       status=getattr(last_problem, "status", None))

    def _wait_time(self, attempt, response=None):
        """Use the server's Retry-After if given, else 1s, 2s, 4s, ..."""
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                return int(retry_after)
        return self.backoff * (2 ** attempt)

    def lookup(self, postcode):
        """Return the data for one postcode as a dict."""
        clean = normalise(postcode)
        body = self._request("GET", f"/postcodes/{requests.utils.quote(clean)}")
        return body["result"]

    def bulk_lookup(self, postcodes):
        """Look up many postcodes. Returns {input: result or None}.

        Inputs that aren't shaped like postcodes map to None without being
        sent. Valid ones go to the API in batches of 100.
        """
        results = {}
        to_send = {}
        for original in postcodes:
            try:
                to_send[normalise(original)] = original
            except InvalidPostcode:
                results[original] = None

        cleaned = list(to_send)
        for start in range(0, len(cleaned), BULK_LIMIT):
            batch = cleaned[start:start + BULK_LIMIT]
            body = self._request("POST", "/postcodes", {"postcodes": batch})
            for item in body["result"]:
                original = to_send.get(item["query"], item["query"])
                results[original] = item["result"]
        return results


def quote_prefill(record):
    """Pick the fields an insurance quote form would prefill from a postcode."""
    return {
        "postcode": record.get("postcode"),
        "country": record.get("country"),
        "region": record.get("region"),
        "local_authority": record.get("admin_district"),
        "latitude": record.get("latitude"),
        "longitude": record.get("longitude"),
    }
