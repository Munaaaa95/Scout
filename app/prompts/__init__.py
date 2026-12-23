"""Scout's writing rules (cv_rules.md, email_rules.md), sourced in docs/SOURCES.md.

The rule files are given to Gemini in full; the checks they list are enforced in code
(app/tailoring/tailor.py, app/outreach/writer.py, app/outreach/queue.py).
"""
from functools import lru_cache
from pathlib import Path


@lru_cache
def load(name: str) -> str:
    return (Path(__file__).parent / name).read_text(encoding="utf-8").strip()
