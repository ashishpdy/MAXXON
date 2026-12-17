"""Stdio bridge so the Vite dev server can run the inquiry handlers locally."""

from __future__ import annotations

import json
import sys

from inquiry import issue_challenge, submit_inquiry


def main():
    request = json.load(sys.stdin)
    path = str(request.get("path") or "")
    body = request.get("body") if isinstance(request.get("body"), dict) else {}
    ip = "127.0.0.1"
    if path.rstrip("/").endswith("/challenge"):
        status, payload = issue_challenge(ip)
    else:
        status, payload = submit_inquiry(body, ip)
    json.dump({"status": status, "payload": payload}, sys.stdout)


if __name__ == "__main__":
    main()
