"""Runtime configuration for the PaperTrail agents.

All tunables come from the environment (.env at the repo root) so the same
code runs unchanged on a laptop, in a container, or on Cloud Run — the
deployment target only swaps environment, never code.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

# Any Gemini model with vision input works; flash-tier keeps the demo snappy.
MODEL = os.environ.get("PAPERTRAIL_MODEL", "gemini-3.5-flash")

# Default language for explanations; the user can override mid-conversation
# ("explain it in Persian") because the explainer reads the request, not
# just this default.
OUTPUT_LANGUAGE = os.environ.get("PAPERTRAIL_OUTPUT_LANGUAGE", "English")
