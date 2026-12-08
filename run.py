"""Skillage AI Assessment Tracker - entry point.

    python run.py              start the server on http://localhost:8000
                               (the first run creates an empty database with one admin account)
    python run.py --fresh      wipe everything and start empty again, with one admin (asks first)
    python run.py --seed       replace the database with DEMO data (sample people, batches, scores)
    python run.py --port 9000  use another port

Needs the packages in requirements.txt (FastAPI + uvicorn):  pip install -r requirements.txt
and the web app built once into public/ (it is not committed):  npm install && npm run build
API docs while it runs: http://localhost:8000/api/docs
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from server.app import serve  # noqa: E402
except ImportError as e:  # FastAPI / uvicorn not installed yet
    sys.exit(f"Missing package ({e.name}). Install the requirements first:\n    pip install -r requirements.txt")
from server.db import DB_PATH  # noqa: E402


def main():
    p = argparse.ArgumentParser(description="Skillage AI Assessment Tracker")
    p.add_argument("--seed", action="store_true", help="replace the database with demo data")
    p.add_argument("--fresh", action="store_true", help="wipe everything and start empty with one admin")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    p.add_argument("--host", default="0.0.0.0")
    a = p.parse_args()
    if a.seed:
        from server.seed import seed
        seed()
    elif a.fresh:
        from server.fresh import main as fresh_main
        fresh_main([])
    elif not DB_PATH.exists():
        from server.fresh import fresh
        fresh()  # first run: empty database, one admin; the sign-in details are printed below
    if not os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "public", "index.html")):
        print("Note: the web app is not built yet, so pages show a notice. Build it once with:\n"
              "    npm install\n    npm run build")
    serve(a.host, a.port)


if __name__ == "__main__":
    main()
