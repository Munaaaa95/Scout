import pytest

from app.profile.parser import UnsupportedFileError, detect_type, extract_text


def test_pdf_text_extracted(pdf_bytes):
    file_type, text = extract_text(pdf_bytes)
    assert file_type == "pdf"
    assert "Ada Obi" in text
    assert "Paystack" in text


def test_docx_text_and_tables_extracted(docx_bytes):
    file_type, text = extract_text(docx_bytes)
    assert file_type == "docx"
    assert "Backend Engineer" in text
    assert "AWS Cloud Practitioner" in text


def test_unknown_type_rejected():
    with pytest.raises(UnsupportedFileError):
        detect_type(b"hello, plain text")


def test_corrupt_docx_rejected():
    with pytest.raises(UnsupportedFileError):
        extract_text(b"PK\x03\x04 not really a zip")
