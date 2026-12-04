"""Fill the queue with N names, then drain concurrently with N+10 /next requests.

Verifies that every inserted name is returned exactly once and extra requests
receive 404 empty. Run from part2/:
  python tools/concurrent_next.py --url http://localhost:8000 --count 200
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--extra", type=int, default=10)
    parser.add_argument("--workers", type=int, default=200)
    args = parser.parse_args()
    base = args.url.rstrip("/")

    def post(route, payload=None):
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        req = Request(
            base + route,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=60) as resp:
                return resp.status, resp.read().decode("utf-8")
        except HTTPError as err:
            return err.code, err.read().decode("utf-8")
        except (URLError, OSError) as err:
            return 0, str(err)

    names = [f"next-student-{i:03d}" for i in range(args.count)]
    for name in names:
        status, body = post("/join", {"name": name})
        if status != 200:
            raise RuntimeError(f"Setup join failed for {name}: {status} {body}")

    start = threading.Event()
    total_calls = args.count + args.extra

    def call_next(_idx):
        start.wait()
        return post("/next")

    with ThreadPoolExecutor(max_workers=min(args.workers, total_calls)) as pool:
        futures = [pool.submit(call_next, i) for i in range(total_calls)]
        start.set()
        results = [f.result() for f in futures]

    taken = [body for status, body in results if status == 200]
    empties = [body for status, body in results if status == 404 and body == "empty"]
    other_errors = [
        {"status": status, "body": body}
        for status, body in results
        if not (status == 200 or (status == 404 and body == "empty"))
    ]

    actual = Counter(taken)
    wanted = Counter(names)
    duplicates = {k: v for k, v in actual.items() if v > 1}
    passed = (
        actual == wanted
        and len(empties) == args.extra
        and not other_errors
        and not duplicates
    )
    report = {
        "seeded": args.count,
        "next_requests": total_calls,
        "taken_200": len(taken),
        "empty_404": len(empties),
        "duplicates": duplicates,
        "missing_names": list((wanted - actual).elements()),
        "extra_names": list((actual - wanted).elements()),
        "other_errors": other_errors,
        "passed": passed,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
