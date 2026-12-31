"""The school's SIWES letter: uploaded once, attached to SIWES emails, and never changed under an approved one."""
import json

from app.outreach import gmail, writer
from tests.test_discovery import scout  # noqa: F401  (the fixture)

PDF, PNG = b"%PDF-1.4 letter", b"\x89PNG\r\n\x1a\nphoto"
FORM = {"to": "hr@zeta.com", "company": "Zeta Ltd", "role": "Software", "purpose": "siwes"}
SIWES = {"institution": "Covenant University", "course": "Computer Science", "level": "300 level", "duration": "six months", "start_date": "June 2027"}


def setup(client, pid):
    prefs = client.get(f"/profiles/{pid}").json()["preferences"]
    client.put(f"/profiles/{pid}/preferences", json=prefs | {"siwes": SIWES})
    return f"/profiles/{pid}/siwes-letter"


def test_letter_goes_with_siwes_emails_only(scout, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    path = setup(client, pid)
    assert client.get(path).json() is None
    assert client.put(path + "?filename=../my letter.pdf", content=PDF).json()["filename"] == "my letter.pdf"
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM).json()
    assert o["siwes_letter_id"] and writer.SIWES_LINE in o["body"]
    assert "provides a log book and ITF forms" in o["body"]  # the letter isn't also offered on request
    sent = {}
    monkeypatch.setattr(gmail, "create_draft", lambda **k: sent.update(k) or "d1")
    client.post(f"/outreach/{o['id']}/approve")
    assert client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).json()["status"] == "sent"
    assert sent["attachments"] == [("Ada_Obi_SIWES_Letter.pdf", PDF, "application/pdf")]
    job = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"purpose": "job", "company": "Acme", "to": "hr@acme.com"}).json()
    assert job["siwes_letter_id"] is None and "SIWES" not in job["body"]
    # A sent email keeps the letter that went with it, even after it's replaced.
    client.put(path, content=PNG)
    assert client.get(f"{path}/file?id={o['siwes_letter_id']}").content == PDF and client.get(f"{path}/file").content == PNG


def test_replacing_or_removing_it_needs_approval_again(scout):  # noqa: F811
    client, pid, _ = scout
    path = setup(client, pid)
    first = client.put(path, content=PDF).json()["id"]
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM).json()
    client.post(f"/outreach/{o['id']}/approve")
    second = client.put(path, content=PNG).json()["id"]
    now = client.get(f"/outreach/{o['id']}").json()
    assert now["status"] == "draft" and now["siwes_letter_id"] == second != first
    assert client.get(f"{path}/file?id={first}").status_code == 404
    client.post(f"/outreach/{o['id']}/approve")
    assert client.delete(path).status_code == 204
    now = client.get(f"/outreach/{o['id']}").json()
    assert now["status"] == "draft" and now["siwes_letter_id"] is None and "attached" not in now["body"] and writer.OFFER_LINE in now["body"]


def test_without_a_letter_scout_says_so_and_it_can_be_attached_later(scout):  # noqa: F811
    client, pid, _ = scout
    path = setup(client, pid)
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM).json()
    assert any("SIWES letter isn't attached" in w for w in o["report"]["warnings"])
    assert client.put(f"/outreach/{o['id']}", json={"attach_siwes_letter": True}).status_code == 400
    client.put(path, content=PDF)
    o = client.put(f"/outreach/{o['id']}", json={"attach_siwes_letter": True}).json()
    assert writer.SIWES_LINE in o["body"] and o["body"].count("glad to send my CV") == 1
    assert not any("SIWES letter" in w for w in o["report"]["warnings"])


def test_bad_files_are_refused_and_the_letter_is_yours_to_export_and_delete(scout):  # noqa: F811
    client, pid, _ = scout
    path = f"/profiles/{pid}/siwes-letter"
    assert client.put(path, content=b"MZ program").status_code == 415
    client.put(path, content=PDF)
    assert json.loads(client.get(f"/profiles/{pid}/export").content)["siwes_letters"][0]["kind"] == "pdf"
    assert client.delete(f"/profiles/{pid}").status_code == 204
    assert client.app.state.db.execute("SELECT count(*) FROM siwes_letters").fetchone()[0] == 0
