import io

import docx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.profile.models import CVProfile, Experience

CV_LINES = [
    "Ada Obi",
    "ada@example.com | Lagos, Nigeria",
    "Experience",
    "Backend Engineer, Paystack, Jan 2022 - Present",
    "- Built payment reconciliation service in Python",
    "Skills: Python, FastAPI, PostgreSQL",
]


@pytest.fixture
def pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(CV_LINES):
        page.insert_text((72, 72 + i * 18), line)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture
def docx_bytes() -> bytes:
    document = docx.Document()
    for line in CV_LINES:
        document.add_paragraph(line)
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Certifications"
    table.rows[0].cells[1].text = "AWS Cloud Practitioner"
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


FAKE_PROFILE = CVProfile(
    full_name="Ada Obi",
    email="ada@example.com",
    location="Lagos, Nigeria",
    skills=["Python", "FastAPI", "PostgreSQL"],
    experience=[
        Experience(
            title="Backend Engineer",
            company="Paystack",
            start_date="Jan 2022",
            is_current=True,
            highlights=["Built payment reconciliation service in Python"],
        )
    ],
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "test.db"))
    captured: dict = {}

    async def fake_structure_cv(text: str) -> CVProfile:
        captured["text"] = text
        return FAKE_PROFILE

    monkeypatch.setattr("app.profile.router.structure_cv", fake_structure_cv)

    from app.main import app

    with TestClient(app) as c:
        c.captured = captured
        yield c
