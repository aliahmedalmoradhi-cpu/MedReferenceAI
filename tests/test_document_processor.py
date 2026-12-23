"""Unit tests for multi-format medical document ingestion and Gemini Vision OCR."""
from __future__ import annotations

import json
from io import BytesIO

import pymupdf as fitz
import pytest
from docx import Document
from PIL import Image

from document_processor import (
    DocumentProcessingError,
    detect_file_type,
    process_uploaded_file,
)


def _make_text_pdf(pages_text: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 540, 750), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_png(color=(240, 248, 250)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (400, 220), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (400, 220), color=(255, 255, 255)).save(buf, format="JPEG")
    return buf.getvalue()


def _make_scanned_pdf(num_pages: int = 1) -> bytes:
    img_bytes = _make_png()
    doc = fitz.open()
    for _ in range(num_pages):
        page = doc.new_page()
        page.insert_image(fitz.Rect(36, 36, 300, 200), stream=img_bytes)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_hybrid_pdf() -> bytes:
    img_bytes = _make_png()
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text(
        (72, 72),
        "Acute severe ulcerative colitis is managed initially with intravenous corticosteroids such as hydrocortisone.",
    )
    p2 = doc.new_page()
    p2.insert_image(fitz.Rect(36, 36, 300, 200), stream=img_bytes)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_docx() -> bytes:
    doc = Document()
    doc.add_heading("Clinical Management of DKA", level=1)
    doc.add_paragraph(
        "Initial management includes isotonic saline resuscitation, intravenous regular insulin, and potassium replacement."
    )
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Parameter"
    table.cell(0, 1).text = "Target"
    table.cell(1, 0).text = "Serum Potassium"
    table.cell(1, 1).text = "Maintain between 4.0 and 5.0 mmol/L"
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _fake_gemini_ocr(extracted_text: str):
    calls = []

    def _runner(model, method, payload):
        calls.append((model, method, payload))
        return {
            "candidates": [
                {"content": {"parts": [{"text": json.dumps({"text": extracted_text})}]}}
            ]
        }

    return _runner, calls


def test_native_text_pdf_extraction():
    pdf_bytes = _make_text_pdf(
        [
            "Systemic lupus erythematosus is an autoimmune multisystem disease characterized by antinuclear antibodies.",
            "Hydroxychloroquine is recommended for all patients with systemic lupus erythematosus unless contraindicated.",
        ]
    )
    runner, calls = _fake_gemini_ocr("should not be called")
    result = process_uploaded_file(pdf_bytes, "sle_guide.pdf", gemini_request=runner)
    assert result.file_type == "pdf"
    assert result.processing_mode == "native_text"
    assert result.pages == 2
    assert result.ocr_pages == 0
    assert len(calls) == 0
    assert len(result.passages) == 2
    assert result.passages[0][0] == 1
    assert "PDF page 1" in result.passages[0][1]
    assert "antinuclear antibodies" in " ".join(result.passages[0][2].split())


def test_scanned_pdf_uses_gemini_ocr():
    pdf_bytes = _make_scanned_pdf(num_pages=1)
    runner, calls = _fake_gemini_ocr(
        "CBC Report: Hemoglobin 9.1 g/dL, MCV 71 fL, Ferritin 8 ng/mL consistent with iron deficiency anaemia."
    )
    result = process_uploaded_file(pdf_bytes, "scanned_lab.pdf", gemini_request=runner)
    assert result.file_type == "pdf"
    assert result.processing_mode == "ocr_gemini"
    assert result.ocr_pages == 1
    assert len(calls) == 1
    assert result.passages[0][1] == "PDF page 1 (OCR)"
    assert "Hemoglobin 9.1 g/dL" in result.passages[0][2]


def test_hybrid_pdf_combines_native_and_ocr():
    pdf_bytes = _make_hybrid_pdf()
    runner, calls = _fake_gemini_ocr("Rescue therapy options include infliximab or ciclosporin after day 3.")
    result = process_uploaded_file(pdf_bytes, "hybrid_asuc.pdf", gemini_request=runner)
    assert result.processing_mode == "hybrid_text_ocr"
    assert result.pages == 2
    assert result.ocr_pages == 1
    assert len(calls) == 1
    assert any("hydrocortisone" in body for _, _, body in result.passages)
    assert any("infliximab" in body for _, _, body in result.passages)


def test_medical_image_png_and_jpg_via_gemini_vision():
    runner, calls = _fake_gemini_ocr(
        "Chest X-ray report: Right lower lobe consolidation without pleural effusion."
    )
    png_res = process_uploaded_file(_make_png(), "cxr_report.png", gemini_request=runner)
    assert png_res.file_type == "image"
    assert png_res.mime_type == "image/png"
    assert png_res.pages == 1
    assert png_res.ocr_pages == 1
    assert "Image 1" in png_res.passages[0][1]
    assert "Right lower lobe consolidation" in png_res.passages[0][2]

    jpg_res = process_uploaded_file(_make_jpeg(), "ecg_strip.jpg", gemini_request=runner)
    assert jpg_res.file_type == "image"
    assert jpg_res.mime_type == "image/jpeg"
    assert len(calls) == 2


def test_docx_extracts_headings_paragraphs_and_tables():
    docx_bytes = _make_docx()
    result = process_uploaded_file(docx_bytes, "dka_protocol.docx")
    assert result.file_type == "docx"
    assert result.processing_mode == "docx"
    assert result.pages >= 1
    combined = "\n".join(body for _, _, body in result.passages)
    assert "Clinical Management of DKA" in combined
    assert "isotonic saline resuscitation" in combined
    assert "Serum Potassium | Maintain between 4.0 and 5.0 mmol/L" in combined
    assert "Clinical Management of DKA" in result.passages[0][1]


def test_text_and_markdown_files_with_arabic_and_english():
    md_text = (
        "# تشخيص فقر الدم بعوز الحديد\n"
        "يُعد انخفاض الفيريتين المصلي أدق مؤشر مخبري لتشخيص فقر الدم بعوز الحديد.\n\n"
        "## العلاج\n"
        "يُعطى الحديد الفموي ويُتابع ارتفاع الهيموغلوبين بعد 2 إلى 4 أسابيع.\n"
    ).encode("utf-8")
    md_res = process_uploaded_file(md_text, "iron_deficiency.md")
    assert md_res.file_type == "text"
    assert md_res.pages == 2
    assert "تشخيص فقر الدم" in md_res.passages[0][1]
    assert "العلاج" in md_res.passages[1][1]

    txt_res = process_uploaded_file(
        b"Patient presented with atrial fibrillation and rapid ventricular response managed with beta blockers.",
        "clinic_note.txt",
    )
    assert txt_res.file_type == "text"
    assert txt_res.pages == 1
    assert "Segment 1" in txt_res.passages[0][1]


def test_unsupported_and_corrupted_files_raise_clean_errors():
    with pytest.raises(DocumentProcessingError):
        detect_file_type("malware.exe")
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(b"", "empty.txt")
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(b"not-a-zip-docx", "broken.docx")
    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(_make_scanned_pdf(), "scan_no_ocr.pdf", gemini_request=None, enable_ocr=False)
