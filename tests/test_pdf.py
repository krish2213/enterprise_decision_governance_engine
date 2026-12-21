import io

import pytest

from edge import files as edge_files
from tests.pdf_fixture import make_pdf


def test_generated_pdf_parses_with_pypdf():
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(make_pdf("Quarterly revenue grew")))
    assert len(reader.pages) == 1
    assert "Quarterly revenue grew" in reader.pages[0].extract_text()


def test_validate_upload_accepts_real_pdf():
    edge_files.validate_upload(make_pdf("Hello EDGE"), "ok.pdf")


@pytest.mark.parametrize(
    "data, reason",
    [
        (b"%PDF-1.4 minimal", "not a readable PDF"),
        (make_pdf("x")[:120], "not a readable PDF"),
        (make_pdf(""), "no extractable text"),
    ],
)
def test_validate_upload_rejects_unparseable_or_textless_pdf(data, reason):
    with pytest.raises(ValueError, match=reason):
        edge_files.validate_upload(data, "bad.pdf")


def test_loader_indexes_generated_pdf(tmp_path):
    from rag.doc_loader import load_documents_from_folder

    (tmp_path / "doc.pdf").write_bytes(make_pdf("Service catalogue"))
    loaded = load_documents_from_folder(str(tmp_path))
    assert loaded and "Service catalogue" in loaded[0][2][0].page_content
