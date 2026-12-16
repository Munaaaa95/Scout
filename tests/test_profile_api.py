PDF = {"Content-Type": "application/pdf"}


def test_upload_pdf_creates_profile(client, pdf_bytes):
    res = client.post("/profiles", content=pdf_bytes, headers=PDF)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["source_type"] == "pdf"
    assert body["profile"]["full_name"] == "Ada Obi"
    assert body["preferences"]["target_roles"] == []
    # The CV text, not the raw bytes, is what goes to the model.
    assert "Paystack" in client.captured["text"]

    fetched = client.get(f"/profiles/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["profile"] == body["profile"]


def test_upload_docx(client, docx_bytes):
    res = client.post("/profiles", content=docx_bytes)
    assert res.status_code == 201, res.text
    assert res.json()["source_type"] == "docx"


def test_empty_and_unsupported_uploads(client):
    assert client.post("/profiles", content=b"").status_code == 400
    assert client.post("/profiles", content=b"just text").status_code == 415


def test_oversized_upload_rejected(client, monkeypatch, pdf_bytes):
    monkeypatch.setenv("SCOUT_MAX_UPLOAD_MB", "0")
    assert client.post("/profiles", content=pdf_bytes, headers=PDF).status_code == 413


def test_set_preferences_and_correct_profile(client, pdf_bytes):
    profile_id = client.post("/profiles", content=pdf_bytes, headers=PDF).json()["id"]

    prefs = {"target_roles": ["Backend Engineer"], "locations": ["Lagos"], "remote": True}
    res = client.put(f"/profiles/{profile_id}/preferences", json=prefs)
    assert res.status_code == 200
    assert res.json()["preferences"]["remote"] is True

    corrected = res.json()["profile"] | {"phone": "+234 800 000 0000"}
    res = client.put(f"/profiles/{profile_id}/profile", json=corrected)
    assert res.json()["profile"]["phone"] == "+234 800 000 0000"
    assert res.json()["preferences"]["target_roles"] == ["Backend Engineer"]


def test_missing_profile_404(client):
    assert client.get("/profiles/nope").status_code == 404
    assert client.put("/profiles/nope/preferences", json={}).status_code == 404
