"""Cross-platform CLI for the SQL Agent API; no credentials stored on disk."""
import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit
import httpx


def main():
    parser = argparse.ArgumentParser(description="SQL Agent workspace CLI")
    parser.add_argument("--url", default=os.getenv("SQL_AGENT_API_URL", "http://127.0.0.1:8000"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("connections")
    for command in ("schema", "history", "saved"):
        item = sub.add_parser(command)
        item.add_argument("connection_id", type=int)
    for command in ("query", "explain"):
        item = sub.add_parser(command)
        item.add_argument("connection_id", type=int)
        group = item.add_mutually_exclusive_group(required=True)
        group.add_argument("--sql")
        group.add_argument("--file", type=Path)
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}):
        parser.error("Use HTTPS except for local development")
    if url.username or url.password or url.query or url.fragment:
        parser.error("Invalid API URL")
    try:
        with httpx.Client(base_url=args.url.rstrip("/"), timeout=45, follow_redirects=False) as client:
            token = os.getenv("SQL_AGENT_API_TOKEN")
            if not token:
                email = input("Email: ").strip()
                password = getpass.getpass("Password: ")
                login = client.post("/auth/login", json={"email":email,"password":password})
                login.raise_for_status()
                token = login.json()["access_token"]
            client.headers["Authorization"] = "Bearer " + token
            if args.command == "connections":
                response = client.get("/connections/list")
            elif args.command in {"query", "explain"}:
                sql = args.file.read_text(encoding="utf-8") if args.file else args.sql
                response = client.post(f"/workspace/{args.connection_id}/{args.command}",json={"sql":sql})
            else:
                response = client.get(f"/workspace/{args.connection_id}/{args.command}")
            response.raise_for_status()
            data = response.json()
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return int(isinstance(data, dict) and data.get("success") is False)
    except (httpx.HTTPError, OSError, ValueError, KeyError):
        print("SQL Agent request failed. Check the API URL, credentials and connection.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
