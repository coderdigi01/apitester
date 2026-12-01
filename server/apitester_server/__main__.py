"""``python -m apitester_server [--host H] [--port P] [--db PATH]``"""
import argparse
import os

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="API Tester sync server")
    parser.add_argument("--host", default=os.environ.get("APITESTER_HOST", "127.0.0.1"),
                        help="interface to bind (use 0.0.0.0 to accept connections from other machines)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("APITESTER_PORT", "8787")))
    parser.add_argument("--db", help="SQLite database file (default ./data/server.db)")
    args = parser.parse_args()
    if args.db:
        os.environ["APITESTER_DB"] = args.db
    uvicorn.run("apitester_server.main:create_app", factory=True, host=args.host, port=args.port,
                proxy_headers=True)


if __name__ == "__main__":
    main()
