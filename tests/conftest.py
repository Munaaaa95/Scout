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


@pytest.fixture(autouse=True)
def no_latex(monkeypatch):
    """Results shouldn't depend on whether this computer has LaTeX."""
    monkeypatch.setenv("SCOUT_LATEX", "off")


@pytest.fixture(autouse=True)
def no_gemini(monkeypatch):
    """A test that forgets to fake Gemini fails, instead of using the key in .env."""
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_API_KEY", "")


@pytest.fixture(autouse=True)
def no_real_gmail(tmp_path, monkeypatch):
    """Nor read or change the Gmail sign-ins saved on this computer. Starting Scout encrypts the ones it finds."""
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "token.json"))
    monkeypatch.setenv("SCOUT_KEY_FILE", str(tmp_path / "keys" / "scout.key"))


@pytest.fixture(autouse=True)
def no_cloud(monkeypatch):
    """Nor send backups anywhere."""
    for name in ("B2_KEY_ID", "B2_APPLICATION_KEY"):
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def no_mail(monkeypatch):
    """Nor send real email, whatever .env says."""
    from app import accounts

    for name in ("SCOUT_SMTP_HOST", "SCOUT_OWNER_EMAIL", "SCOUT_PUBLIC_URL"):  # .env may be set up for hosting
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("GMAIL_REDIRECT_URI", "http://localhost:8000/gmail/oauth/callback")
    accounts._failures.clear()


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
    phone="+234 801 234 5678",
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


def sign_up(c, email: str = "ada@example.com") -> str:
    res = c.post("/auth/sign-up", json={"name": "Ada Obi", "email": email, "password": "correct horse"})
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.outreach.contacts._lookup", lambda domain: True)  # no DNS in tests
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "test.db"))
    captured: dict = {}

    async def fake_structure_cv(text: str) -> CVProfile:
        captured["text"] = text
        return FAKE_PROFILE

    monkeypatch.setattr("app.profile.router.structure_cv", fake_structure_cv)

    from app.main import app

    monkeypatch.setattr("app.accounts.SCRYPT_N", 2**4)  # quick hashing
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.captured = captured
        c.user_id = sign_up(c)
        yield c
