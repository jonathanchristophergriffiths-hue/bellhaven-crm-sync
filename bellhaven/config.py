"""Settings come from environment variables or a local .env file (never committed)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv():
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()
BASE_URL = os.environ.get("BELLHAVEN_BASE_URL", "").rstrip("/")
TOKEN = os.environ.get("BELLHAVEN_TOKEN", "")
DB_PATH = Path(os.environ.get("BELLHAVEN_DB", ROOT / "data" / "review.db"))

# The parent account this pipeline keeps in sync.
PARENT_NAME = "Bellhaven Senior Living (Parent Account)"

# People allowed to approve a write, separated by commas.
REVIEWERS = [r.strip() for r in os.environ.get("BELLHAVEN_REVIEWERS", "").split(",") if r.strip()]


def require():
    if not BASE_URL or not TOKEN:
        raise SystemExit("Set BELLHAVEN_BASE_URL and BELLHAVEN_TOKEN (copy .env.example to .env).")
