import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://civ:civ@localhost:5433/civ_memory")
CUBE_URL = os.environ.get("CUBE_URL", "http://localhost:4000")
GOTENBERG_URL = os.environ.get("GOTENBERG_URL", "http://localhost:3001")
DEV_CUBE_SECRET = "dev-only-secret-change-me-0123456789abcdef"  # local Docker only; refused for a remote Cube
CUBEJS_API_SECRET = os.environ.get("CUBEJS_API_SECRET", DEV_CUBE_SECRET)
SOCRATA_APP_TOKEN = os.environ.get("SOCRATA_APP_TOKEN") or None
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY") or None
CIV_MODEL = os.environ.get("CIV_MODEL") or None  # required; no default so nothing spends money silently

CORPUS_DIR = Path(os.environ.get("CIV_CORPUS_DIR", REPO_ROOT / "Civ Memory – Queens Corpus (Nov 2026)"))
PDF_DIR = Path(os.environ.get("CIV_PDF_DIR", REPO_ROOT / "corpus_pdf"))

# Start of the ~3-year Queens window (matches the original notebook exports).
WINDOW_START = "2023-11-19T00:00:00"
