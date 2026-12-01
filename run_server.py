"""Start the sync server from the project root:

    .venv/bin/python run_server.py                 # http://127.0.0.1:8787 (this computer only)
    .venv/bin/python run_server.py --host 0.0.0.0  # reachable from other machines on your network

Same options as ``python -m apitester_server`` (run inside ``server/``).
The database defaults to ``server/data/server.db``.
"""
import os
import sys
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent / "server"
sys.path.insert(0, str(SERVER_DIR))
os.environ.setdefault("APITESTER_DB", str(SERVER_DIR / "data" / "server.db"))

from apitester_server.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
