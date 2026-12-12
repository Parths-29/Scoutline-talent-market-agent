"""Print the replay API endpoint for the explicitly labelled saved demo."""

import argparse
import json
import urllib.request


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    request = urllib.request.Request(f"{args.base_url.rstrip('/')}/api/replay", method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.load(response)
    payload["label"] = "Replay of a saved run"
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print("Poll GET /api/runs/{thread_id}; POST /api/runs/{thread_id}/resume twice to see both demo pauses.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
