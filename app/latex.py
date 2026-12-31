"""Compile the LaTeX Scout writes into a PDF, if this computer has a LaTeX program.

Looks for SCOUT_LATEX (a path, or "off"), then tools/tectonic, then tectonic, pdflatex or xelatex on the PATH.
Without one, or if a document won't compile or a character is missing from the font, compile() returns None and the
caller draws the same layout itself, so there is always a PDF.
"""

import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

log = logging.getLogger(__name__)
TOOLS = Path(__file__).resolve().parent.parent / "tools"
TIMEOUT = 120  # seconds; Tectonic downloads the fonts and packages it needs the first time
KEEP = 32
_done: OrderedDict[str, bytes] = OrderedDict()
_lock = threading.Lock()


def engine() -> str | None:
    wanted = os.getenv("SCOUT_LATEX", "").strip()
    if wanted.lower() == "off":
        return None
    return next(filter(None, (shutil.which(x) for x in (
        [wanted] if wanted else [str(TOOLS / "tectonic"), "tectonic", "pdflatex", "xelatex"]))), None)


def _command(program: str, folder: str) -> list[str]:
    if Path(program).stem.lower() == "tectonic":
        return [program, "-X", "compile", "--untrusted", "--keep-logs", "--outdir", folder, "document.tex"]
    return [program, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "document.tex"]


def compile(tex: str) -> bytes | None:
    program = engine()
    if not program:
        return None
    with _lock:  # one at a time; a repeat is answered from memory
        if tex in _done:
            _done.move_to_end(tex)
            return _done[tex]
        pdf = _compile(program, tex)
        if pdf:
            _done[tex] = pdf
            if len(_done) > KEEP:
                _done.popitem(last=False)
        return pdf


def _compile(program: str, tex: str) -> bytes | None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        Path(folder, "document.tex").write_text(tex, encoding="utf-8")
        try:
            run = subprocess.run(_command(program, folder), cwd=folder, capture_output=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("LaTeX didn't finish (%s); drawing the PDF instead.", type(exc).__name__)
            return None
        out, notes = Path(folder, "document.pdf"), Path(folder, "document.log")
        if run.returncode or not out.exists():
            log.warning("LaTeX couldn't compile a document (exit code %s); drawing the PDF instead.", run.returncode)
            return None
        if notes.exists() and "Missing character" in notes.read_text(encoding="utf-8", errors="replace"):
            log.warning("LaTeX's font lacks a character in this document; drawing the PDF instead.")
            return None
        return out.read_bytes()
