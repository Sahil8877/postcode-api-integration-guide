# Postcode API integration guide

A small Python client for the free [Postcodes.io](https://postcodes.io) API, plus a step by step guide to integrating with it. The example use case: an insurance quote form that fills in the customer's country, local authority and location from their postcode.

The point of this repo is the guide as much as the code. It goes from your first API call to a client that copes with bad input, rate limits and outages.

## Quick start

```bash
git clone https://github.com/Sahil8877/postcode-api-integration-guide.git
cd postcode-api-integration-guide
pip install -r requirements.txt

python prefill.py "G1 1XQ"
python prefill.py "G1 1XQ" "PA1 1AA" "not a postcode"
python -m unittest -v
```

The tests use a fake HTTP session, so they run offline and take milliseconds.

## Step 1: your first call

Before writing any code, call the API by hand and look at what comes back.

```bash
curl https://api.postcodes.io/postcodes/G11XQ
```

You get JSON with two parts: `status` (the HTTP status code, repeated in the body) and `result` (the data). For a postcode lookup, `result` holds fields such as `postcode`, `country`, `region`, `admin_district`, `latitude` and `longitude`.

Now try one that doesn't exist:

```bash
curl -i https://api.postcodes.io/postcodes/ZZ99ZZ
```

The `-i` flag shows the HTTP headers. You'll see a `404`. Seeing the failure case by hand first tells you what your code needs to handle.

## Step 2: the concepts you need

**REST.** Each thing you can ask about has its own address (a URL), and the HTTP method says what you want to do with it. `GET /postcodes/G11XQ` reads one postcode. `POST /postcodes` with a list in the body looks up many at once.

**JSON.** The format of the data going in and out. Python turns it into dictionaries and lists with `response.json()`.

**HTTP status codes.** The first thing to check on every response:

| Code | Meaning | What this client does |
|---|---|---|
| 200 | Success | Returns the data |
| 400 | Your request is wrong | Raises `APIError` straight away. Retrying the same bad request won't help |
| 404 | Not found | Raises `PostcodeNotFound`. Not an outage, so no retry |
| 429 | Too many requests | Waits, then retries |
| 500, 502, 503, 504 | Server problem | Waits, then retries |

**Authentication.** Postcodes.io needs no API key, which makes it a good first integration. Most commercial APIs do need one. You'd usually send it in a header (for example `Authorization: Bearer <key>`), read it from an environment variable, and never commit it to Git. A leaked key can be used by anyone until you revoke it.

**Rate limits.** Every API has a limit on how fast you can call it, whether or not it's published. Going over usually returns `429`, sometimes with a `Retry-After` header saying how many seconds to wait.

## Step 3: what the client does, and why

`postcode_client.py` is about 150 lines. The decisions that matter:

1. **Clean the input first.** `normalise(" g11xq ")` returns `"G1 1XQ"`. Text that can't be a postcode raises `InvalidPostcode` without a network call, so customers get a fast, clear message and you don't waste requests.
2. **Always set a timeout.** Without one, a request to a server that has stopped responding can hang forever. Every call here has a 10 second timeout.
3. **Retry only what's worth retrying.** `429`, `5xx` and network errors might succeed next time. `400` and `404` won't, so they fail immediately.
4. **Back off between retries.** Waits of 1, 2 then 4 seconds, so a struggling server gets time to recover. If the server sends `Retry-After`, that wins.
5. **Batch bulk requests.** The bulk endpoint takes up to 100 postcodes per call. `bulk_lookup` splits longer lists and maps each answer back to what the user typed.
6. **Clear exceptions.** Callers catch `InvalidPostcode`, `PostcodeNotFound` or `APIError` and show the right message, instead of reading raw status codes.

## Step 4: using it

```python
from postcode_client import PostcodeClient, PostcodeNotFound, quote_prefill

client = PostcodeClient()
try:
    record = client.lookup("g1 1xq")
    print(quote_prefill(record))
except PostcodeNotFound:
    print("That postcode doesn't exist. Please check it.")
```

Bulk:

```python
results = client.bulk_lookup(["G1 1XQ", "PA1 1AA", "rubbish"])
# {"G1 1XQ": {...}, "PA1 1AA": {...}, "rubbish": None}
```

## Troubleshooting

| You see | Likely cause | Fix |
|---|---|---|
| `InvalidPostcode` | Typo, or not a UK postcode | Check the input. Nothing was sent to the API |
| `PostcodeNotFound` | Shaped right, but doesn't exist (or was retired) | Ask the user to check it |
| `APIError ... 400` | The request body is wrong | Check the JSON you're sending, for example `{"postcodes": [...]}` |
| `APIError: Gave up after 4 attempts` | Rate limited or the API is down | Wait and retry later. For heavy use, slow down or cache results |
| Hangs then `Timeout` | Network or server not responding | Check your connection, or raise `timeout` |

## Limits

- The tests check the client's logic against fake responses, not the live API. Run Step 1 to see real responses.
- Postcodes.io's docs don't publish a rate limit or every response field, so the client is written defensively rather than to a documented number.

## How this was built

Built with AI assisted development using Claude Code. The design decisions above are the ones to question if you're reviewing it.
