import base64
import io
import os
from typing import Callable

import fitz  # PyMuPDF


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}
MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
}


def chunk_text(text: str, chunk_size: int = 1400, overlap: int = 180) -> list[str]:
    text = text.replace("\x00", "").strip()
    if not text:
        return []
    chunks = []
    for start in range(0, len(text), chunk_size):
        chunk = text[max(0, start - overlap) : start + chunk_size].strip()
        if len(chunk) >= 30:
            chunks.append(chunk)
    return chunks


def ocr_image_with_gemini(image_bytes: bytes, mime_type: str, gemini_fn: Callable) -> str:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Extract all medical text, tables, lab values, and clinical notes "
                            "from this image accurately. Preserve headings, numbers, and units. "
                            "Return only the extracted text."
                        )
                    },
                    {"inline_data": {"mime_type": mime_type, "data": b64}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1},
    }
    model = os.getenv("GEMINI_OCR_MODEL", "gemini-2.5-flash")
    resp = gemini_fn(model, "generateContent", payload)
    candidates = resp.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts if p.get("text")).strip()


def extract_passages(
    raw: bytes,
    filename: str,
    gemini_fn: Callable | None = None,
) -> tuple[int, list[tuple[int, str]], str]:
    """
    Extract (pages_count, [(page_number, chunk_text)], file_type) from any uploaded file.
    Supports PDF (with Gemini OCR fallback for scanned pages), Images (OCR), DOCX, and text-based files.
    """
    ext = os.path.splitext(filename.lower())[1] or ".bin"
    passages: list[tuple[int, str]] = []

    if ext == ".pdf":
        doc = fitz.open(stream=raw, filetype="pdf")
        if doc.page_count > 3000:
            doc.close()
            raise ValueError("This PDF exceeds the 3000-page pilot limit.")
        pages = doc.page_count
        for page_num, page in enumerate(doc, start=1):
            text = page.get_text("text").replace("\x00", "").strip()
            if len(text) < 40 and gemini_fn is not None and os.getenv("GEMINI_API_KEY"):
                try:
                    pix = page.get_pixmap(dpi=150)
                    text = ocr_image_with_gemini(pix.tobytes("png"), "image/png", gemini_fn)
                except Exception:
                    pass
            for c in chunk_text(text):
                passages.append((page_num, c))
        doc.close()
        return pages, passages, "pdf"

    if ext in IMAGE_EXTS:
        if gemini_fn is None or not os.getenv("GEMINI_API_KEY"):
            raise ValueError("GEMINI_API_KEY is required to process image files / يلزم مفتاح Gemini لقراءة الصور")
        mime = MIME_MAP.get(ext, "image/png")
        text = ocr_image_with_gemini(raw, mime, gemini_fn)
        for c in chunk_text(text):
            passages.append((1, c))
        return 1, passages, "image"

    if ext == ".docx":
        import docx

        document = docx.Document(io.BytesIO(raw))
        lines = [p.text.strip() for p in document.paragraphs if p.text.strip()]
        for table in document.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    lines.append(row_text)
        full_text = "\n".join(lines)
        chunks = chunk_text(full_text)
        for idx, c in enumerate(chunks, start=1):
            passages.append((idx, c))
        return max(1, len(chunks)), passages, "docx"

    # Generic fallback for .txt, .md, .csv, .json, .xml, .html, or any text-readable file
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    chunks = chunk_text(text)
    for idx, c in enumerate(chunks, start=1):
        passages.append((idx, c))
    return max(1, len(chunks)), passages, ext.lstrip(".") or "text"


def upload_to_gcs(raw: bytes, filename: str, digest: str) -> str | None:
    """Upload original file to Google Cloud Storage if GCS_BUCKET is configured."""
    bucket_name = os.getenv("GCS_BUCKET", "").strip()
    if not bucket_name:
        return None
    from google.cloud import storage

    client = storage.Client()
    bucket = client.bucket(bucket_name)
    ext = os.path.splitext(filename.lower())[1] or ".bin"
    blob_name = f"references/{digest}{ext}"
    blob = bucket.blob(blob_name)
    if not blob.exists():
        blob.upload_from_string(raw)
    return f"gs://{bucket_name}/{blob_name}"
