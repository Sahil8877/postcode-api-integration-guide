"""Command line demo: prefill an insurance quote from postcodes.

    python prefill.py "G1 1XQ"
    python prefill.py "G1 1XQ" "PA1 1AA" "not a postcode"
"""

import json
import sys

from postcode_client import (APIError, InvalidPostcode, PostcodeClient,
                             PostcodeNotFound, quote_prefill)


def main(args):
    if not args:
        print(__doc__)
        return 2

    client = PostcodeClient()

    if len(args) == 1:
        try:
            record = client.lookup(args[0])
        except InvalidPostcode as exc:
            print(f"Check the input: {exc}")
            return 1
        except PostcodeNotFound:
            print(f"{args[0]!r} looks like a postcode but does not exist.")
            return 1
        except APIError as exc:
            print(f"The API had a problem, try again later: {exc}")
            return 1
        print(json.dumps(quote_prefill(record), indent=2))
        return 0

    try:
        results = client.bulk_lookup(args)
    except APIError as exc:
        print(f"The API had a problem, try again later: {exc}")
        return 1
    output = {pc: (quote_prefill(r) if r else None) for pc, r in results.items()}
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
