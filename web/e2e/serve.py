"""Start the app on fresh demo data for the browser tests (Playwright starts this; see playwright.config.ts).

The data lives in a throwaway SQLite file. Any database address in the environment is cleared first,
so the browser tests can never reach a Postgres database, least of all the live one.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8123

for name in ("DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(name, None)
os.environ["SKILLAGE_DB"] = str(Path(tempfile.mkdtemp(prefix="skillage-e2e-")) / "e2e.db")
sys.path.insert(0, str(ROOT))

if not (ROOT / "public" / "index.html").is_file():
    sys.exit("Build the web app first: npm run build")

from server.seed import seed  # noqa: E402  (after SKILLAGE_DB is set)
from server.app import serve  # noqa: E402

seed()
serve("127.0.0.1", PORT)
