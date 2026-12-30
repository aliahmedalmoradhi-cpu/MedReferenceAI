"""Board Question Bank Engine for MedReference AI — Phase 8 ($0 Budget, Zero Auto-AI Calls).

Supports:
- Native multi-format QBank ingestion (PDF, JSON, JSONL, JSONL.GZ, SQLite/DB, CSV, ZIP) with
  strict security & integrity validation and guaranteed temp-file cleanup.
- Classification by Board (Arab Board, Yemen Board, MRCP, General), Specialty, Chapter, Year, and Source.
- Preservation of existing English explanations, Remember Boxes, distractor wrong-reasons, and original sources
  without calling AI per question (saving the $0 Gemini Free Tier quota).
- Zero-AI reference verification against local/external FTS5 textbooks & 4 clinical encyclopedias,
  explicitly marking unconfirmed answers without fabricating explanations.
- SM-2 Spaced Repetition scheduling & compressed `.jsonl.gz` external archive export for large banks.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz

from document_processor import (
    DocumentProcessingError,
    _decompress_gzip_bounded,
    _validate_zip_archive,
    sanitize_filename,
)

VALID_BOARDS = frozenset({"arab_board", "yemen_board", "mrcp", "bank"})

_FORBIDDEN_ARCHIVE_EXTS = frozenset({
    ".exe", ".dll", ".so", ".dylib", ".sh", ".bat", ".cmd", ".ps1", ".py", ".js", ".vbs", ".jar",
})

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "what", "which", "most", "best",
    "likely", "next", "step", "following", "patient", "year", "old", "man", "woman", "presents",
    "history", "shows", "initial", "management", "diagnosis", "treatment", "associated",
})


def normalize_stem(stem: str) -> str:
    """Normalize a question stem for deduplication and lexical matching."""
    cleaned = re.sub(r"[^\w\s]", " ", (stem or "").casefold())
    return re.sub(r"\s+", " ", cleaned).strip()


def question_fingerprint(stem: str, choices: list[str] | None = None) -> str:
    """Deterministic SHA-256 fingerprint preventing duplicate questions across imports."""
    norm = normalize_stem(stem)
    ch_norm = "|".join(normalize_stem(c)[:60] for c in (choices or [])[:6])
    return hashlib.sha256(f"{norm}||{ch_norm}".encode("utf-8")).hexdigest()[:40]


def _parse_correct_index(raw_val: Any, num_choices: int) -> int:
    """Convert 'A'/'B'/'C'/'D'/'E', 0-based int, or 1-based string into valid 0-based index (or -1 if unknown)."""
    if raw_val is None:
        return -1
    if isinstance(raw_val, int):
        if 0 <= raw_val < num_choices:
            return raw_val
        if 1 <= raw_val <= num_choices:
            return raw_val - 1
        return -1
    s = str(raw_val).strip().upper()
    if not s:
        return -1
    m = re.match(r"^([A-F])\b", s)
    if m:
        idx = ord(m.group(1)) - ord("A")
        return idx if 0 <= idx < num_choices else -1
    if s.isdecimal():
        val = int(s)
        if 0 <= val < num_choices:
            return val
        if 1 <= val <= num_choices:
            return val - 1
    return -1


def _normalize_wrong_reasons(raw: Any, num_choices: int) -> dict[str, str]:
    """Normalize per-option wrong reasons dict into {'0': '...', '2': '...'} without fabricating missing items."""
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            txt = str(v or "").strip()[:600]
            if not txt:
                continue
            ks = str(k).strip().upper()
            if ks.isdecimal() and 0 <= int(ks) < num_choices:
                out[str(int(ks))] = txt
            elif len(ks) == 1 and "A" <= ks <= "F":
                idx = ord(ks) - ord("A")
                if 0 <= idx < num_choices:
                    out[str(idx)] = txt
    elif isinstance(raw, list):
        for i, v in enumerate(raw[:num_choices]):
            txt = str(v or "").strip()[:600]
            if txt:
                out[str(i)] = txt
    return out


def _extract_remember_from_explanation(explanation: str) -> str:
    """Extract an existing Remember/Pearl/Key-Point line if already present in the bank explanation (never invent)."""
    if not explanation:
        return ""
    m = re.search(
        r"(?:Remember|Key\s*Point|Clinical\s*Pearl|Takeaway|Bottom\s*Line)\s*[:\-–]\s*([^\n]{12,320})",
        explanation,
        flags=re.IGNORECASE,
    )
    return m.group(1).strip() if m else ""


def _normalize_board_category(raw: str | None) -> str:
    low = re.sub(r"[\s\-]+", "_", str(raw or "").strip().lower())
    if low in ("arab", "arab_board", "arabboard", "البورد_العربي"):
        return "arab_board"
    if low in ("yemen", "yemen_board", "yemenboard", "البورد_اليمني"):
        return "yemen_board"
    if low in ("mrcp", "mrcp_uk", "mrcp_part1", "mrcp_part2"):
        return "mrcp"
    return "bank"


def _normalize_item(
    rec: dict[str, Any],
    *,
    bank_name: str,
    board_category: str,
    default_year: int | None,
    default_source: str,
    fallback_page: int,
) -> dict[str, Any] | None:
    stem = str(rec.get("stem") or rec.get("question") or rec.get("q") or rec.get("prompt") or "").strip()
    if len(stem) < 10:
        return None
    raw_choices = rec.get("choices") if rec.get("choices") is not None else rec.get("options")
    if isinstance(raw_choices, str):
        try:
            parsed_ch = json.loads(raw_choices)
            raw_choices = parsed_ch if isinstance(parsed_ch, list) else None
        except Exception:
            raw_choices = [x.strip() for x in re.split(r"\s*\|\|\s*|\n", raw_choices) if x.strip()]
    if not isinstance(raw_choices, list):
        raw_choices = [
            rec.get(k)
            for k in ("A", "B", "C", "D", "E", "F", "option_a", "option_b", "option_c", "option_d", "option_e", "choice_a", "choice_b", "choice_c", "choice_d")
            if str(rec.get(k) or "").strip()
        ]
    choices = [str(c).strip()[:500] for c in (raw_choices or []) if str(c).strip()][:6]
    if len(choices) < 2:
        return None

    correct_idx = _parse_correct_index(
        rec.get("correct") if rec.get("correct") is not None else (rec.get("answer") if rec.get("answer") is not None else rec.get("correct_index")),
        len(choices),
    )
    explanation = str(
        rec.get("explanation") or rec.get("note") or rec.get("rationale") or rec.get("discussion") or ""
    ).strip()[:5000]
    remember_box = str(
        rec.get("remember_box") or rec.get("remember") or rec.get("pearl") or rec.get("key_point") or ""
    ).strip()[:600] or _extract_remember_from_explanation(explanation)

    raw_wrong = rec.get("wrong_reasons") or rec.get("distractor_reasons") or rec.get("why_wrong")
    if isinstance(raw_wrong, str) and raw_wrong.strip().startswith(("{", "[")):
        try:
            raw_wrong = json.loads(raw_wrong)
        except Exception:
            raw_wrong = {}
    wrong_reasons = _normalize_wrong_reasons(raw_wrong, len(choices))

    cat = _normalize_board_category(rec.get("board") or rec.get("category") or board_category)
    subject = str(rec.get("subject") or rec.get("specialty") or rec.get("system_name") or rec.get("system") or "General").strip()[:120]
    chapter = str(rec.get("chapter") or rec.get("topic") or rec.get("section") or "").strip()[:140]
    source_ref = str(rec.get("source") or rec.get("source_ref") or rec.get("reference") or default_source or bank_name).strip()[:200]

    raw_year = rec.get("exam_year") if rec.get("exam_year") is not None else (rec.get("year") if rec.get("year") is not None else default_year)
    exam_year: int | None = None
    if raw_year is not None and str(raw_year).strip().isdecimal():
        yv = int(str(raw_year).strip())
        if 1980 <= yv <= 2100:
            exam_year = yv

    raw_page = rec.get("page") if rec.get("page") is not None else rec.get("page_number")
    page = int(raw_page) if raw_page is not None and str(raw_page).strip().isdecimal() and int(str(raw_page).strip()) > 0 else max(1, int(fallback_page))

    norm = normalize_stem(stem)
    fp = question_fingerprint(stem, choices)
    return {
        "bank": bank_name[:140],
        "page": page,
        "stem": stem[:3000],
        "choices": choices,
        "correct": correct_idx if correct_idx >= 0 else 0,
        "has_confirmed_key": correct_idx >= 0,
        "note": explanation,
        "remember_box": remember_box,
        "wrong_reasons": wrong_reasons,
        "norm": norm[:3000],
        "fingerprint": fp,
        "category": cat,
        "subject": subject,
        "system_name": subject,
        "topic": chapter,
        "chapter": chapter,
        "exam_year": exam_year,
        "source_ref": source_ref,
        "verification_status": "unverified",
        "verified_citation": "",
    }


def _parse_pdf_mcqs(raw: bytes, *, bank_name: str, board_category: str, default_year: int | None, default_source: str) -> list[dict[str, Any]]:
    """Extract structured MCQs directly from native PDF text WITHOUT calling AI."""
    try:
        doc = fitz.open(stream=raw, filetype="pdf")
    except Exception:
        raise DocumentProcessingError("ملف PDF غير صالح أو تالف. / Invalid or corrupted PDF file.") from None
    items: list[dict[str, Any]] = []
    try:
        q_split = re.compile(r"(?m)^(?:\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,4})[\.\)\:]\s+)")
        opt_re = re.compile(r"(?m)^\s*([A-E])[\.\)\:]\s+(.+)$")
        ans_re = re.compile(r"(?:Answer|Correct(?:\s+Answer)?|Key)\s*[:\-]\s*([A-E])", re.IGNORECASE)
        exp_re = re.compile(r"(?:Explanation|Rationale|Discussion|Note)\s*[:\-]\s*(.+)", re.IGNORECASE | re.DOTALL)
        for p_idx in range(min(len(doc), 2000)):
            page_text = (doc[p_idx].get_text("text") or "").replace("\x00", "").strip()
            if not page_text:
                continue
            matches = list(q_split.finditer(page_text))
            blocks: list[str] = []
            if matches:
                for i, m in enumerate(matches):
                    start = m.end()
                    end = matches[i + 1].start() if i + 1 < len(matches) else len(page_text)
                    blocks.append(page_text[start:end].strip())
            else:
                blocks = [page_text]
            for blk in blocks:
                opt_matches = list(opt_re.finditer(blk))
                if len(opt_matches) < 2:
                    continue
                stem = blk[: opt_matches[0].start()].strip()
                choices = [m.group(2).strip() for m in opt_matches[:6]]
                tail = blk[opt_matches[-1].end() :].strip()
                ans_m = ans_re.search(tail) or ans_re.search(blk)
                ans_letter = ans_m.group(1) if ans_m else None
                exp_m = exp_re.search(tail)
                explanation = exp_m.group(1).strip() if exp_m else ""
                item = _normalize_item(
                    {
                        "stem": stem,
                        "choices": choices,
                        "correct": ans_letter,
                        "explanation": explanation,
                        "page": p_idx + 1,
                    },
                    bank_name=bank_name,
                    board_category=board_category,
                    default_year=default_year,
                    default_source=default_source,
                    fallback_page=p_idx + 1,
                )
                if item:
                    items.append(item)
    finally:
        doc.close()
    return items


def _parse_sqlite_mcqs(raw: bytes, *, bank_name: str, board_category: str, default_year: int | None, default_source: str) -> list[dict[str, Any]]:
    """Validate SQLite integrity (PRAGMA quick_check) and stream MCQs read-only with guaranteed temp cleanup."""
    if len(raw) < 100 or not raw.startswith(b"SQLite format 3\x00"):
        raise DocumentProcessingError("ملف SQLite غير صالح. / Invalid SQLite database header.")
    tmp_path: Path | None = None
    items: list[dict[str, Any]] = []
    try:
        with tempfile.NamedTemporaryFile(prefix="medref_qbank_", suffix=".sqlite", delete=False) as tf:
            tf.write(raw)
            tmp_path = Path(tf.name)
        conn = sqlite3.connect(f"file:{tmp_path}?mode=ro", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            chk = conn.execute("PRAGMA quick_check").fetchone()
            if not chk or str(chk[0]).lower() != "ok":
                raise DocumentProcessingError("فشل فحص سلامة قاعدة بيانات SQLite. / SQLite integrity check failed.")
            tables = [
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            idx_counter = 0
            for tbl in tables[:20]:
                safe_tbl = tbl.replace('"', "")
                cols = [r["name"] for r in conn.execute(f'PRAGMA table_info("{safe_tbl}")').fetchall()]
                if not cols:
                    continue
                cur = conn.execute(f'SELECT * FROM "{safe_tbl}"')
                while len(items) < 25000:
                    batch = cur.fetchmany(200)
                    if not batch:
                        break
                    for row in batch:
                        idx_counter += 1
                        rd = {k: row[k] for k in cols if row[k] is not None and not isinstance(row[k], (bytes, bytearray))}
                        item = _normalize_item(
                            rd,
                            bank_name=bank_name,
                            board_category=board_category,
                            default_year=default_year,
                            default_source=default_source,
                            fallback_page=idx_counter,
                        )
                        if item:
                            items.append(item)
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        raise DocumentProcessingError("قاعدة بيانات SQLite تالفة. / Corrupted SQLite database.") from None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return items


def parse_qbank_file(
    raw: bytes,
    filename: str,
    *,
    bank_name: str,
    board_category: str = "arab_board",
    default_year: int | None = None,
    default_source: str = "",
) -> list[dict[str, Any]]:
    """Parse board MCQs from PDF, JSON, JSONL, JSONL.GZ, SQLite/DB, CSV, or ZIP with zero AI calls."""
    clean = sanitize_filename(filename)
    low = clean.lower()
    if not raw:
        raise DocumentProcessingError("الملف فارغ. / Uploaded QBank file is empty.")

    if low.endswith(".gz"):
        inner = _decompress_gzip_bounded(raw)
        inner_name = clean[:-3] or "bank.jsonl"
        return parse_qbank_file(
            inner,
            inner_name,
            bank_name=bank_name,
            board_category=board_category,
            default_year=default_year,
            default_source=default_source,
        )

    if low.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            raise DocumentProcessingError("ملف ZIP غير صالح. / Invalid ZIP archive.") from None
        all_items: list[dict[str, Any]] = []
        with zf:
            infos = _validate_zip_archive(zf)
            for info in infos:
                if info.is_dir():
                    continue
                mname = sanitize_filename(info.filename)
                if mname.startswith(".") or "__MACOSX" in info.filename:
                    continue
                mext = Path(mname).suffix.lower()
                if mext in _FORBIDDEN_ARCHIVE_EXTS:
                    raise DocumentProcessingError(f"تم رفض ملف غير آمن داخل ZIP ({mname}). / Unsafe file rejected in ZIP.")
                if mext in (".pdf", ".json", ".jsonl", ".sqlite", ".db", ".csv", ".gz"):
                    all_items.extend(
                        parse_qbank_file(
                            zf.read(info),
                            mname,
                            bank_name=bank_name,
                            board_category=board_category,
                            default_year=default_year,
                            default_source=default_source,
                        )
                    )
        return all_items

    if low.endswith(".pdf"):
        return _parse_pdf_mcqs(raw, bank_name=bank_name, board_category=board_category, default_year=default_year, default_source=default_source)

    if low.endswith((".sqlite", ".db")):
        return _parse_sqlite_mcqs(raw, bank_name=bank_name, board_category=board_category, default_year=default_year, default_source=default_source)

    if low.endswith(".csv"):
        decoded = raw.decode("utf-8", errors="replace").replace("\x00", "")
        reader = csv.DictReader(io.StringIO(decoded))
        out: list[dict[str, Any]] = []
        for idx, row in enumerate(reader, start=1):
            item = _normalize_item(
                dict(row),
                bank_name=bank_name,
                board_category=board_category,
                default_year=default_year,
                default_source=default_source,
                fallback_page=idx,
            )
            if item:
                out.append(item)
        return out

    if low.endswith((".json", ".jsonl")):
        decoded = raw.decode("utf-8", errors="replace").replace("\x00", "").strip()
        records: list[dict[str, Any]] = []
        if low.endswith(".jsonl"):
            for ln, line in enumerate(decoded.splitlines(), start=1):
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        records.append(obj)
                except json.JSONDecodeError:
                    raise DocumentProcessingError(f"خطأ في صيغة JSONL عند السطر {ln}. / Invalid JSONL at line {ln}.") from None
        else:
            try:
                parsed = json.loads(decoded)
            except json.JSONDecodeError:
                raise DocumentProcessingError("ملف JSON غير صالح. / Invalid JSON file.") from None
            if isinstance(parsed, list):
                records = [r for r in parsed if isinstance(r, dict)]
            elif isinstance(parsed, dict):
                for k in ("questions", "items", "data", "records", "mcqs"):
                    if isinstance(parsed.get(k), list):
                        records = [r for r in parsed[k] if isinstance(r, dict)]
                        break
                if not records and ("stem" in parsed or "question" in parsed):
                    records = [parsed]
        out = []
        for idx, rec in enumerate(records, start=1):
            item = _normalize_item(
                rec,
                bank_name=bank_name,
                board_category=board_category,
                default_year=default_year,
                default_source=default_source,
                fallback_page=idx,
            )
            if item:
                out.append(item)
        return out

    raise DocumentProcessingError(
        "صيغة بنك الأسئلة غير مدعومة. الصيغ المدعومة: PDF, JSON, JSONL, JSONL.GZ, SQLite, DB, CSV, ZIP."
    )


def sm2_update(
    *,
    ease_factor: float,
    interval_days: int,
    repetitions: int,
    is_correct: bool,
    now_ts: int,
) -> dict[str, Any]:
    """SuperMemo SM-2 spaced repetition update (quality 4 for correct, 1 for wrong)."""
    q = 4 if is_correct else 1
    ef = float(ease_factor or 2.5)
    reps = int(repetitions or 0)
    ivl = int(interval_days or 1)
    if q < 3:
        reps = 0
        ivl = 1
    else:
        if reps == 0:
            ivl = 1
        elif reps == 1:
            ivl = 6
        else:
            ivl = max(1, round(ivl * ef))
        reps += 1
    ef = max(1.3, round(ef + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)), 3))
    next_review = int(now_ts) + ivl * 86400
    return {
        "ease_factor": ef,
        "interval_days": ivl,
        "repetitions": reps,
        "next_review_at": next_review,
    }


def _extract_clinical_tokens(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-zA-Z0-9]{3,}|[\u0600-\u06FF]{3,}", (text or "").casefold())
        if t not in _STOPWORDS
    }


def verify_question_against_references(
    question: dict[str, Any],
    search_passages_fn: Callable[[str, int], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Zero-AI reference verification for a board question against textbooks & clinical encyclopedias.

    Returns verification_status ('verified_by_reference' | 'unverified'), verified_citation, and exact snippet.
    NEVER fabricates an explanation if evidence is absent.
    """
    stem = str(question.get("stem") or "")
    choices = question.get("choices") or []
    corr_idx = int(question.get("correct") or 0)
    correct_text = str(choices[corr_idx]) if 0 <= corr_idx < len(choices) else ""

    stem_toks = _extract_clinical_tokens(stem)
    ans_toks = _extract_clinical_tokens(correct_text)
    query = " ".join(list(ans_toks)[:4] + list(stem_toks)[:6]).strip()
    if not query:
        return {"verification_status": "unverified", "verified_citation": "", "snippet": "", "grounded": False}

    passages = search_passages_fn(query, 8) or []
    best_score = 0.0
    best_hit: dict[str, Any] | None = None
    for hit in passages:
        body = str(hit.get("body") or "")
        body_toks = _extract_clinical_tokens(body)
        if not body_toks:
            continue
        ans_overlap = len(ans_toks & body_toks) / max(1, len(ans_toks)) if ans_toks else 0.0
        stem_overlap = len(stem_toks & body_toks) / max(1, min(6, len(stem_toks))) if stem_toks else 0.0
        score = ans_overlap * 0.65 + stem_overlap * 0.35
        if ans_overlap > 0 and score > best_score:
            best_score = score
            best_hit = hit

    if best_hit is not None and best_score >= 0.45:
        title = str(best_hit.get("title") or best_hit.get("filename") or "Reference")
        page = best_hit.get("page") or 1
        sec = str(best_hit.get("section_label") or f"Page {page}")
        citation = f"{title} · {sec}"
        snippet = str(best_hit.get("body") or "")[:360].strip()
        return {
            "verification_status": "verified_by_reference",
            "verified_citation": citation,
            "snippet": snippet,
            "grounded": True,
            "match_score": round(best_score, 2),
        }

    return {
        "verification_status": "unverified",
        "verified_citation": "",
        "snippet": "",
        "grounded": False,
        "notice": "إجابة غير مؤكدة من المراجع المتاحة حالياً (لم يتم اختلاق شرح). / Answer unconfirmed by currently indexed references (no fabricated explanation).",
    }


def save_compressed_qbank_archive(
    items: list[dict[str, Any]],
    *,
    bank_name: str,
    storage_backend: Any = None,
    archive_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Export imported question bank as a single gzip-compressed `.jsonl.gz` external archive ($0 storage)."""
    if not items:
        return {"saved": False, "compressed_bytes": 0, "uri": ""}
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
        for it in items:
            gz.write((json.dumps(it, ensure_ascii=False) + "\n").encode("utf-8"))
    gz_bytes = buf.getvalue()
    digest = hashlib.sha256(gz_bytes).hexdigest()
    out: dict[str, Any] = {"saved": False, "compressed_bytes": len(gz_bytes), "items": len(items), "uri": ""}
    if storage_backend is not None and getattr(storage_backend, "enabled", False):
        try:
            _, uri = storage_backend.save_bytes(
                gz_bytes,
                scope="qbank",
                owner_id=0,
                digest=digest,
                extension=".jsonl.gz",
                content_type="application/gzip",
            )
            if uri:
                out["saved"] = True
                out["uri"] = uri
        except Exception:
            pass
    adir = Path(archive_dir) if archive_dir else (Path(os.getenv("QBANK_ARCHIVE_DIR", "").strip()) if os.getenv("QBANK_ARCHIVE_DIR", "").strip() else None)
    if adir is not None:
        adir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", bank_name or "bank")[:60]
        dest = adir / f"{safe}_{digest[:12]}.jsonl.gz"
        dest.write_bytes(gz_bytes)
        out["saved"] = True
        out["uri"] = str(dest)
    return out


def register_qbank_routes(
    app,
    *,
    db_fn,
    require_auth,
    is_admin_fn,
    get_json_object_fn,
    storage,
    external_fts,
    clinical_db,
    list_accessible_books_fn,
) -> None:
    """Register Phase 8 Board QBank routes (Study/Exam Mode, SM-2, Flag/Fav, Similar, Reference Verify, Admin Import/Edit)."""
    import time as _time
    from flask import jsonify, request

    def _search_refs_for_user(conn, user_row, query: str, limit: int = 8) -> list[dict[str, Any]]:
        hits: list[dict[str, Any]] = []
        ext_idx = external_fts() if callable(external_fts) else external_fts
        books = list_accessible_books_fn(conn, user_row, "all")
        book_ids = [int(b["id"]) for b in books]
        if ext_idx is not None and ext_idx.enabled and book_ids:
            ext_idx.ensure_hydrated(storage_backend=storage, pg_conn=conn)
            hits.extend(ext_idx.search(query, book_ids=book_ids, limit=limit))
        if len(hits) < limit and book_ids:
            terms = [t for t in _extract_clinical_tokens(query)][:6]
            if terms:
                tsq = " | ".join(terms)
                try:
                    rows = conn.execute(
                        """SELECT c.id, c.book AS book_id, b.title, COALESCE(b.filename, b.title) AS filename,
                                  c.page, COALESCE(c.section_label, '') AS section_label, c.body
                           FROM chunks c JOIN books b ON b.id = c.book
                           WHERE c.book = ANY(%s) AND to_tsvector('simple', c.body) @@ to_tsquery('simple', %s)
                           LIMIT %s""",
                        (book_ids, tsq, limit),
                    ).fetchall()
                    hits.extend([dict(r) for r in rows])
                except Exception:
                    pass
        if clinical_db is not None and clinical_db.status().get("available"):
            hits.extend(clinical_db.search(query, source="all", limit=4))
        return hits[:limit]

    @app.post("/api/admin/qbank/import")
    @require_auth(admin=True)
    def admin_qbank_import(user_row):
        """Incremental batched multi-format QBank import (PDF/JSON/JSONL/SQLite/CSV/ZIP) with dedup & compressed external archive."""
        uploaded = request.files.get("file")
        if not uploaded or not uploaded.filename:
            return jsonify(error="اختر ملف بنك أسئلة للاستيراد / Choose a question bank file"), 400
        raw = uploaded.read()
        clean_name = sanitize_filename(uploaded.filename)
        bank_name = (request.form.get("bank_name") or Path(clean_name).stem or "Board Bank").strip()[:140]
        board = _normalize_board_category(request.form.get("board") or request.form.get("category") or "arab_board")
        raw_year = (request.form.get("year") or "").strip()
        default_year = int(raw_year) if raw_year.isdecimal() and 1980 <= int(raw_year) <= 2100 else None
        default_source = (request.form.get("source") or bank_name).strip()[:200]

        items = parse_qbank_file(
            raw,
            clean_name,
            bank_name=bank_name,
            board_category=board,
            default_year=default_year,
            default_source=default_source,
        )
        if not items:
            return jsonify(error="لم يُعثر على أسئلة صالحة داخل الملف. / No valid MCQs found in file."), 400

        imported = 0
        duplicates = 0
        batch_size = 200
        with db_fn() as conn:
            # Fetch existing fingerprints to prevent duplicates while preserving original sources
            existing_fps = {
                r["fingerprint"]
                for r in conn.execute("SELECT fingerprint FROM bank_items").fetchall()
            }
            seen_batch: set[str] = set()
            unique_items: list[dict[str, Any]] = []
            for it in items:
                fp = it["fingerprint"]
                if fp in existing_fps or fp in seen_batch:
                    duplicates += 1
                    continue
                seen_batch.add(fp)
                unique_items.append(it)

            for start in range(0, len(unique_items), batch_size):
                chunk = unique_items[start : start + batch_size]
                for it in chunk:
                    row = conn.execute(
                        """INSERT INTO bank_items(
                               bank, page, stem, choices, correct, note, norm, fingerprint,
                               category, subject, topic, system_name, chapter, exam_year,
                               source_ref, remember_box, wrong_reasons, verification_status, verified_citation
                           ) VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)
                           ON CONFLICT(bank, page, fingerprint) DO NOTHING RETURNING id""",
                        (
                            it["bank"],
                            it["page"],
                            it["stem"],
                            json.dumps(it["choices"], ensure_ascii=False),
                            it["correct"],
                            it["note"],
                            it["norm"],
                            it["fingerprint"],
                            it["category"],
                            it["subject"],
                            it["topic"],
                            it["system_name"],
                            it["chapter"],
                            it["exam_year"],
                            it["source_ref"],
                            it["remember_box"],
                            json.dumps(it["wrong_reasons"], ensure_ascii=False),
                            it["verification_status"],
                            it["verified_citation"],
                        ),
                    ).fetchone()
                    if row:
                        imported += 1
                    else:
                        duplicates += 1

        archive = save_compressed_qbank_archive(unique_items, bank_name=bank_name, storage_backend=storage)
        return jsonify(
            ok=True,
            bank=bank_name,
            board=board,
            total_parsed=len(items),
            imported=imported,
            duplicates_skipped=duplicates,
            archive=archive,
        )

    @app.patch("/api/admin/qbank/questions/<int:qid>")
    @require_auth(admin=True)
    def admin_qbank_edit_question(user_row, qid: int):
        """Admin-only question editor (stem, choices, correct answer, explanation, remember_box, wrong_reasons, classification)."""
        data = get_json_object_fn()
        with db_fn() as conn:
            cur = conn.execute("SELECT * FROM bank_items WHERE id=%s", (qid,)).fetchone()
            if not cur:
                return jsonify(error="Question not found / السؤال غير موجود"), 404
            stem = str(data.get("stem") if "stem" in data else cur["stem"]).strip()[:3000]
            choices = cur["choices"]
            if "choices" in data and isinstance(data["choices"], list) and len(data["choices"]) >= 2:
                choices = [str(c).strip()[:500] for c in data["choices"][:6] if str(c).strip()]
            correct = int(cur["correct"])
            if "correct" in data:
                parsed_c = _parse_correct_index(data["correct"], len(choices))
                if parsed_c < 0:
                    return jsonify(error="Invalid correct answer index"), 400
                correct = parsed_c
            note = str(data.get("explanation", data.get("note", cur["note"])) or "").strip()[:5000]
            remember_box = str(data.get("remember_box", cur.get("remember_box") or "") or "").strip()[:600]
            wrong_reasons = cur.get("wrong_reasons") or {}
            if "wrong_reasons" in data:
                wrong_reasons = _normalize_wrong_reasons(data["wrong_reasons"], len(choices))
            category = _normalize_board_category(data.get("board") or data.get("category") or cur.get("category") or "bank")
            subject = str(data.get("specialty", data.get("subject", cur.get("subject") or "General")) or "General").strip()[:120]
            chapter = str(data.get("chapter", cur.get("chapter") or "") or "").strip()[:140]
            source_ref = str(data.get("source_ref", data.get("source", cur.get("source_ref") or "")) or "").strip()[:200]
            exam_year = cur.get("exam_year")
            if "exam_year" in data or "year" in data:
                ry = data.get("exam_year", data.get("year"))
                exam_year = int(ry) if ry is not None and str(ry).strip().isdecimal() else None
            ver_status = str(data.get("verification_status", cur.get("verification_status") or "admin_verified")).strip()[:40]
            ver_cite = str(data.get("verified_citation", cur.get("verified_citation") or "") or "").strip()[:300]

            conn.execute(
                """UPDATE bank_items
                   SET stem=%s, choices=%s::jsonb, correct=%s, note=%s, norm=%s,
                       category=%s, subject=%s, system_name=%s, chapter=%s, topic=%s,
                       exam_year=%s, source_ref=%s, remember_box=%s, wrong_reasons=%s::jsonb,
                       verification_status=%s, verified_citation=%s
                   WHERE id=%s""",
                (
                    stem,
                    json.dumps(choices, ensure_ascii=False),
                    correct,
                    note,
                    normalize_stem(stem),
                    category,
                    subject,
                    subject,
                    chapter,
                    chapter,
                    exam_year,
                    source_ref,
                    remember_box,
                    json.dumps(wrong_reasons, ensure_ascii=False),
                    ver_status,
                    ver_cite,
                    qid,
                ),
            )
        return jsonify(ok=True, id=qid, verification_status=ver_status)

    @app.get("/api/qbank/filters")
    @require_auth()
    def qbank_filters(user_row):
        """Return available Board, Specialty, Chapter, Year, Source, and Bank filter values."""
        with db_fn() as conn:
            boards = [r["v"] for r in conn.execute("SELECT DISTINCT category AS v FROM bank_items WHERE category<>'' ORDER BY v").fetchall()]
            specialties = [r["v"] for r in conn.execute("SELECT DISTINCT COALESCE(NULLIF(subject,''), system_name) AS v FROM bank_items WHERE COALESCE(NULLIF(subject,''), system_name)<>'' ORDER BY v").fetchall()]
            chapters = [r["v"] for r in conn.execute("SELECT DISTINCT chapter AS v FROM bank_items WHERE chapter<>'' ORDER BY v").fetchall()]
            years = [int(r["v"]) for r in conn.execute("SELECT DISTINCT exam_year AS v FROM bank_items WHERE exam_year IS NOT NULL ORDER BY v DESC").fetchall()]
            sources = [r["v"] for r in conn.execute("SELECT DISTINCT source_ref AS v FROM bank_items WHERE source_ref<>'' ORDER BY v").fetchall()]
            banks = [r["v"] for r in conn.execute("SELECT DISTINCT bank AS v FROM bank_items ORDER BY v").fetchall()]
        return jsonify(boards=boards, specialties=specialties, chapters=chapters, years=years, sources=sources, banks=banks)

    @app.get("/api/qbank/questions")
    @require_auth()
    def qbank_list_questions(user_row):
        """Query classified board questions with per-user Flag, Favorite, Mistakes, and SM-2 Due filters."""
        board = (request.args.get("board") or request.args.get("category") or "").strip().lower()
        specialty = (request.args.get("specialty") or request.args.get("subject") or "").strip()
        chapter = (request.args.get("chapter") or "").strip()
        year = (request.args.get("year") or "").strip()
        source = (request.args.get("source") or "").strip()
        bank = (request.args.get("bank") or "").strip()
        q_text = (request.args.get("q") or "").strip().lower()
        mode = (request.args.get("mode") or "study").strip().lower()
        flagged_only = (request.args.get("flagged") or "") in ("1", "true")
        fav_only = (request.args.get("favorites") or "") in ("1", "true")
        mistakes_only = (request.args.get("mistakes") or "") in ("1", "true")
        due_only = (request.args.get("due") or "") in ("1", "true")
        limit = max(1, min(100, int(request.args.get("limit") or 30)))
        offset = max(0, int(request.args.get("offset") or 0))
        now_ts = int(_time.time())

        clauses = ["1=1"]
        params: list[Any] = [user_row["id"]]
        if board:
            clauses.append("b.category = %s")
            params.append(_normalize_board_category(board))
        if specialty:
            clauses.append("(lower(COALESCE(b.subject,'')) = lower(%s) OR lower(COALESCE(b.system_name,'')) = lower(%s))")
            params.extend([specialty, specialty])
        if chapter:
            clauses.append("lower(COALESCE(b.chapter,'')) = lower(%s)")
            params.append(chapter)
        if year.isdecimal():
            clauses.append("b.exam_year = %s")
            params.append(int(year))
        if source:
            clauses.append("lower(COALESCE(b.source_ref,'')) LIKE %s")
            params.append(f"%{source.lower()}%")
        if bank:
            clauses.append("b.bank = %s")
            params.append(bank)
        if q_text:
            clauses.append("(lower(b.stem) LIKE %s OR lower(COALESCE(b.note,'')) LIKE %s)")
            params.extend([f"%{q_text}%", f"%{q_text}%"])
        if flagged_only:
            clauses.append("COALESCE(s.flagged, 0) = 1")
        if fav_only:
            clauses.append("COALESCE(s.favorite, 0) = 1")
        if mistakes_only:
            clauses.append("COALESCE(s.wrong_count, 0) > 0")
        if due_only:
            clauses.append("s.next_review_at > 0 AND s.next_review_at <= %s")
            params.append(now_ts)

        params.extend([limit, offset])
        sql = f"""
            SELECT b.id, b.bank, b.page, b.stem, b.choices, b.correct, b.note,
                   b.category, COALESCE(NULLIF(b.subject,''), b.system_name, 'General') AS specialty,
                   COALESCE(b.chapter, '') AS chapter, b.exam_year, COALESCE(b.source_ref, b.bank) AS source_ref,
                   COALESCE(b.remember_box, '') AS remember_box, COALESCE(b.wrong_reasons, '{{}}'::jsonb) AS wrong_reasons,
                   COALESCE(b.verification_status, 'unverified') AS verification_status,
                   COALESCE(b.verified_citation, '') AS verified_citation,
                   COALESCE(s.flagged, 0) AS flagged, COALESCE(s.favorite, 0) AS favorite,
                   COALESCE(s.attempts, 0) AS attempts, COALESCE(s.wrong_count, 0) AS wrong_count,
                   COALESCE(s.locked, 0) AS locked, s.last_choice, COALESCE(s.next_review_at, 0) AS next_review_at
            FROM bank_items b
            LEFT JOIN qbank_user_state s ON s.question_id = b.id AND s.user_id = %s
            WHERE {' AND '.join(clauses)}
            ORDER BY b.id ASC LIMIT %s OFFSET %s
        """
        with db_fn() as conn:
            rows = conn.execute(sql, params).fetchall()

        out = []
        for r in rows:
            item = {
                "id": int(r["id"]),
                "bank": r["bank"],
                "page": int(r["page"]),
                "stem": r["stem"],
                "choices": r["choices"],
                "board": r["category"],
                "specialty": r["specialty"],
                "chapter": r["chapter"],
                "exam_year": r["exam_year"],
                "source_ref": r["source_ref"],
                "verification_status": r["verification_status"],
                "verified_citation": r["verified_citation"],
                "flagged": bool(r["flagged"]),
                "favorite": bool(r["favorite"]),
                "attempts": int(r["attempts"]),
                "wrong_count": int(r["wrong_count"]),
                "locked": bool(r["locked"]),
                "last_choice": r["last_choice"],
                "next_review_at": int(r["next_review_at"]),
            }
            if mode != "exam":
                item["correct"] = int(r["correct"])
                item["explanation"] = r["note"]
                item["remember_box"] = r["remember_box"]
                item["wrong_reasons"] = r["wrong_reasons"] or {}
            out.append(item)
        return jsonify(questions=out, count=len(out))

    @app.post("/api/qbank/answer")
    @require_auth()
    def qbank_study_answer(user_row):
        """Study Mode answer submission: locks answer if requested, returns existing English explanation/Remember Box/wrong reasons, updates SM-2 (0 AI calls)."""
        data = get_json_object_fn()
        qid = data.get("question_id")
        choice = data.get("choice")
        want_lock = bool(data.get("lock", True))
        if not isinstance(qid, int) or not isinstance(choice, int):
            return jsonify(error="Invalid question_id or choice"), 400
        now_ts = int(_time.time())
        with db_fn() as conn:
            q = conn.execute("SELECT * FROM bank_items WHERE id=%s", (qid,)).fetchone()
            if not q:
                return jsonify(error="Question not found"), 404
            choices = q["choices"] or []
            if not 0 <= choice < len(choices):
                return jsonify(error="Choice index out of range"), 400
            prev = conn.execute(
                "SELECT * FROM qbank_user_state WHERE user_id=%s AND question_id=%s",
                (user_row["id"], qid),
            ).fetchone()
            if prev and int(prev["locked"] or 0) == 1 and int(prev["last_choice"] if prev["last_choice"] is not None else -1) != choice:
                return jsonify(
                    error="تم تثبيت الإجابة لهذا السؤال ولا يمكن تغييرها. / Answer is locked for this question.",
                    locked=True,
                    locked_choice=prev["last_choice"],
                ), 409

            correct_idx = int(q["correct"])
            is_correct = choice == correct_idx
            sm2 = sm2_update(
                ease_factor=float(prev["ease_factor"]) if prev else 2.5,
                interval_days=int(prev["interval_days"]) if prev else 1,
                repetitions=int(prev["repetitions"]) if prev else 0,
                is_correct=is_correct,
                now_ts=now_ts,
            )
            conn.execute(
                """INSERT INTO qbank_user_state(
                       user_id, question_id, attempts, correct_count, wrong_count,
                       last_choice, last_correct, locked, ease_factor, interval_days,
                       repetitions, next_review_at, updated_at
                   ) VALUES(%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(user_id, question_id) DO UPDATE SET
                       attempts = qbank_user_state.attempts + 1,
                       correct_count = qbank_user_state.correct_count + EXCLUDED.correct_count,
                       wrong_count = qbank_user_state.wrong_count + EXCLUDED.wrong_count,
                       last_choice = EXCLUDED.last_choice,
                       last_correct = EXCLUDED.last_correct,
                       locked = GREATEST(qbank_user_state.locked, EXCLUDED.locked),
                       ease_factor = EXCLUDED.ease_factor,
                       interval_days = EXCLUDED.interval_days,
                       repetitions = EXCLUDED.repetitions,
                       next_review_at = EXCLUDED.next_review_at,
                       updated_at = EXCLUDED.updated_at""",
                (
                    user_row["id"],
                    qid,
                    1 if is_correct else 0,
                    0 if is_correct else 1,
                    choice,
                    1 if is_correct else 0,
                    1 if want_lock else 0,
                    sm2["ease_factor"],
                    sm2["interval_days"],
                    sm2["repetitions"],
                    sm2["next_review_at"],
                    now_ts,
                ),
            )
        ver_status = str(q.get("verification_status") or "unverified")
        return jsonify(
            question_id=qid,
            choice=choice,
            correct=correct_idx,
            is_correct=is_correct,
            locked=want_lock,
            explanation=q.get("note") or "",
            remember_box=q.get("remember_box") or "",
            wrong_reasons=q.get("wrong_reasons") or {},
            source_ref=q.get("source_ref") or q["bank"],
            verification_status=ver_status,
            verified_citation=q.get("verified_citation") or "",
            unconfirmed_notice=(
                "إجابة غير مؤكدة من المراجع بعد (لم يُستخدم الذكاء الاصطناعي لاختلاق شرح). / Unconfirmed by references yet."
                if ver_status == "unverified"
                else ""
            ),
            sm2=sm2,
        )

    @app.post("/api/qbank/exam/start")
    @require_auth()
    def qbank_exam_start(user_row):
        """Start a timed Exam Mode session with answer locking and Supabase progress persistence."""
        data = get_json_object_fn()
        qids = data.get("question_ids")
        duration_sec = max(60, min(14400, int(data.get("duration_sec") or 1800)))
        title = str(data.get("title") or "Board Timed Exam").strip()[:140]
        with db_fn() as conn:
            if isinstance(qids, list) and qids:
                clean_ids = [int(x) for x in qids[:100] if str(x).isdecimal()]
            else:
                limit = max(1, min(100, int(data.get("count") or 20)))
                rows = conn.execute("SELECT id FROM bank_items ORDER BY id ASC LIMIT %s", (limit,)).fetchall()
                clean_ids = [int(r["id"]) for r in rows]
            if not clean_ids:
                return jsonify(error="لا توجد أسئلة متاحة للاختبار. / No questions available for exam."), 404
            now_ts = int(_time.time())
            row = conn.execute(
                """INSERT INTO qbank_exam_sessions(
                       user_id, title, mode, question_ids, answers_json, locked_json,
                       duration_sec, started_at, total_n
                   ) VALUES(%s,%s,'exam',%s::jsonb,'{}'::jsonb,'{}'::jsonb,%s,%s,%s) RETURNING id""",
                (user_row["id"], title, json.dumps(clean_ids), duration_sec, now_ts, len(clean_ids)),
            ).fetchone()
        return jsonify(
            session_id=int(row["id"]),
            title=title,
            question_ids=clean_ids,
            duration_sec=duration_sec,
            started_at=now_ts,
            expires_at=now_ts + duration_sec,
        )

    @app.post("/api/qbank/exam/<int:session_id>/answer")
    @require_auth()
    def qbank_exam_answer(user_row, session_id: int):
        """Record & optionally lock an answer during an active timed Exam Mode session."""
        data = get_json_object_fn()
        qid = data.get("question_id")
        choice = data.get("choice")
        lock = bool(data.get("lock", False))
        if not isinstance(qid, int) or not isinstance(choice, int):
            return jsonify(error="Invalid question_id or choice"), 400
        now_ts = int(_time.time())
        with db_fn() as conn:
            sess = conn.execute(
                "SELECT * FROM qbank_exam_sessions WHERE id=%s AND user_id=%s",
                (session_id, user_row["id"]),
            ).fetchone()
            if not sess:
                return jsonify(error="Exam session not found"), 404
            if int(sess["submitted_at"] or 0) > 0:
                return jsonify(error="تم تسليم هذا الاختبار مسبقاً. / Exam already submitted."), 400
            if now_ts > int(sess["started_at"]) + int(sess["duration_sec"]):
                return jsonify(error="انتهى وقت الاختبار. / Exam timer expired.", timed_out=True), 400
            qids = [int(x) for x in (sess["question_ids"] or [])]
            if qid not in qids:
                return jsonify(error="Question not in this exam session"), 400
            answers = dict(sess["answers_json"] or {})
            locked = dict(sess["locked_json"] or {})
            key = str(qid)
            if locked.get(key) and answers.get(key) != choice:
                return jsonify(error="تم تثبيت الإجابة لهذا السؤال. / Answer is locked.", locked=True), 409
            answers[key] = choice
            if lock:
                locked[key] = True
            conn.execute(
                "UPDATE qbank_exam_sessions SET answers_json=%s::jsonb, locked_json=%s::jsonb WHERE id=%s",
                (json.dumps(answers), json.dumps(locked), session_id),
            )
        return jsonify(ok=True, session_id=session_id, question_id=qid, choice=choice, locked=bool(locked.get(str(qid))))

    @app.post("/api/qbank/exam/<int:session_id>/submit")
    @require_auth()
    def qbank_exam_submit(user_row, session_id: int):
        """Submit Exam Mode session, compute score & specialty breakdown, update SM-2 & mistakes (0 AI calls)."""
        now_ts = int(_time.time())
        with db_fn() as conn:
            sess = conn.execute(
                "SELECT * FROM qbank_exam_sessions WHERE id=%s AND user_id=%s",
                (session_id, user_row["id"]),
            ).fetchone()
            if not sess:
                return jsonify(error="Exam session not found"), 404
            qids = [int(x) for x in (sess["question_ids"] or [])]
            answers = dict(sess["answers_json"] or {})
            rows = conn.execute(
                "SELECT * FROM bank_items WHERE id = ANY(%s)",
                (qids,),
            ).fetchall()
            qmap = {int(r["id"]): r for r in rows}
            correct_n = 0
            review: list[dict[str, Any]] = []
            by_spec: dict[str, dict[str, int]] = {}
            for qid in qids:
                q = qmap.get(qid)
                if not q:
                    continue
                chosen = answers.get(str(qid))
                corr = int(q["correct"])
                is_ok = (chosen is not None) and (int(chosen) == corr)
                if is_ok:
                    correct_n += 1
                spec = str(q.get("subject") or q.get("system_name") or "General")
                st = by_spec.setdefault(spec, {"correct": 0, "total": 0})
                st["total"] += 1
                if is_ok:
                    st["correct"] += 1

                if chosen is not None and int(sess["submitted_at"] or 0) == 0:
                    prev = conn.execute(
                        "SELECT ease_factor, interval_days, repetitions FROM qbank_user_state WHERE user_id=%s AND question_id=%s",
                        (user_row["id"], qid),
                    ).fetchone()
                    sm2 = sm2_update(
                        ease_factor=float(prev["ease_factor"]) if prev else 2.5,
                        interval_days=int(prev["interval_days"]) if prev else 1,
                        repetitions=int(prev["repetitions"]) if prev else 0,
                        is_correct=is_ok,
                        now_ts=now_ts,
                    )
                    conn.execute(
                        """INSERT INTO qbank_user_state(
                               user_id, question_id, attempts, correct_count, wrong_count,
                               last_choice, last_correct, locked, ease_factor, interval_days,
                               repetitions, next_review_at, updated_at
                           ) VALUES(%s,%s,1,%s,%s,%s,%s,1,%s,%s,%s,%s,%s)
                           ON CONFLICT(user_id, question_id) DO UPDATE SET
                               attempts = qbank_user_state.attempts + 1,
                               correct_count = qbank_user_state.correct_count + EXCLUDED.correct_count,
                               wrong_count = qbank_user_state.wrong_count + EXCLUDED.wrong_count,
                               last_choice = EXCLUDED.last_choice,
                               last_correct = EXCLUDED.last_correct,
                               ease_factor = EXCLUDED.ease_factor,
                               interval_days = EXCLUDED.interval_days,
                               repetitions = EXCLUDED.repetitions,
                               next_review_at = EXCLUDED.next_review_at,
                               updated_at = EXCLUDED.updated_at""",
                        (
                            user_row["id"], qid, 1 if is_ok else 0, 0 if is_ok else 1,
                            int(chosen), 1 if is_ok else 0,
                            sm2["ease_factor"], sm2["interval_days"], sm2["repetitions"], sm2["next_review_at"], now_ts,
                        ),
                    )
                review.append({
                    "question_id": qid,
                    "chosen": chosen,
                    "correct": corr,
                    "is_correct": is_ok,
                    "explanation": q.get("note") or "",
                    "remember_box": q.get("remember_box") or "",
                    "wrong_reasons": q.get("wrong_reasons") or {},
                    "source_ref": q.get("source_ref") or q["bank"],
                    "verification_status": q.get("verification_status") or "unverified",
                    "verified_citation": q.get("verified_citation") or "",
                })
            total_n = max(1, len(review))
            score_pct = round((correct_n / total_n) * 100.0, 1)
            elapsed_sec = max(0, now_ts - int(sess["started_at"]))
            timed_out = elapsed_sec > int(sess["duration_sec"])
            if int(sess["submitted_at"] or 0) == 0:
                conn.execute(
                    "UPDATE qbank_exam_sessions SET submitted_at=%s, score_pct=%s, correct_n=%s, total_n=%s WHERE id=%s",
                    (now_ts, score_pct, correct_n, len(review), session_id),
                )
        return jsonify(
            session_id=session_id,
            score_pct=score_pct,
            correct_n=correct_n,
            total_n=len(review),
            elapsed_sec=elapsed_sec,
            timed_out=timed_out,
            by_specialty=by_spec,
            review=review,
        )

    @app.post("/api/qbank/questions/<int:qid>/mark")
    @require_auth()
    def qbank_mark_question(user_row, qid: int):
        """Toggle per-user Flag and/or Favorite on a question (strictly isolated per user)."""
        data = get_json_object_fn()
        now_ts = int(_time.time())
        with db_fn() as conn:
            if not conn.execute("SELECT id FROM bank_items WHERE id=%s", (qid,)).fetchone():
                return jsonify(error="Question not found"), 404
            prev = conn.execute(
                "SELECT flagged, favorite FROM qbank_user_state WHERE user_id=%s AND question_id=%s",
                (user_row["id"], qid),
            ).fetchone()
            flagged = int(bool(data["flagged"])) if "flagged" in data else (int(prev["flagged"]) if prev else 0)
            favorite = int(bool(data["favorite"])) if "favorite" in data else (int(prev["favorite"]) if prev else 0)
            conn.execute(
                """INSERT INTO qbank_user_state(user_id, question_id, flagged, favorite, updated_at)
                   VALUES(%s,%s,%s,%s,%s)
                   ON CONFLICT(user_id, question_id) DO UPDATE SET
                       flagged = EXCLUDED.flagged,
                       favorite = EXCLUDED.favorite,
                       updated_at = EXCLUDED.updated_at""",
                (user_row["id"], qid, flagged, favorite, now_ts),
            )
        return jsonify(ok=True, question_id=qid, flagged=bool(flagged), favorite=bool(favorite))

    @app.get("/api/qbank/questions/<int:qid>/similar")
    @require_auth()
    def qbank_similar_questions(user_row, qid: int):
        """Find similar board questions by lexical clinical term overlap & specialty (0 AI calls)."""
        with db_fn() as conn:
            base = conn.execute("SELECT id, stem, subject, chapter, category FROM bank_items WHERE id=%s", (qid,)).fetchone()
            if not base:
                return jsonify(error="Question not found"), 404
            base_toks = _extract_clinical_tokens(base["stem"])
            cands = conn.execute(
                "SELECT id, bank, stem, category, COALESCE(subject,'General') AS specialty, COALESCE(chapter,'') AS chapter, exam_year "
                "FROM bank_items WHERE id <> %s LIMIT 300",
                (qid,),
            ).fetchall()
        scored = []
        for c in cands:
            toks = _extract_clinical_tokens(c["stem"])
            overlap = len(base_toks & toks)
            bonus = (1.5 if c["specialty"] == (base.get("subject") or "General") else 0.0) + (1.0 if c["chapter"] and c["chapter"] == (base.get("chapter") or "") else 0.0)
            score = overlap + bonus
            if overlap >= 1:
                scored.append((score, dict(c)))
        scored.sort(key=lambda x: x[0], reverse=True)
        return jsonify(question_id=qid, similar=[item for _, item in scored[:5]])

    @app.post("/api/qbank/questions/<int:qid>/verify")
    @require_auth()
    def qbank_verify_question(user_row, qid: int):
        """Zero-AI reference verification against indexed textbooks & 4 clinical encyclopedias."""
        with db_fn() as conn:
            q = conn.execute("SELECT * FROM bank_items WHERE id=%s", (qid,)).fetchone()
            if not q:
                return jsonify(error="Question not found"), 404
            res = verify_question_against_references(
                dict(q),
                lambda query, lim: _search_refs_for_user(conn, user_row, query, lim),
            )
            conn.execute(
                "UPDATE bank_items SET verification_status=%s, verified_citation=%s WHERE id=%s",
                (res["verification_status"], res["verified_citation"], qid),
            )
        return jsonify(question_id=qid, **res)

    @app.get("/api/qbank/stats")
    @require_auth()
    def qbank_user_stats(user_row):
        """Return per-user performance analytics, mistakes, flags, favorites, and SM-2 due reviews."""
        now_ts = int(_time.time())
        with db_fn() as conn:
            agg = conn.execute(
                """SELECT
                       COUNT(*) FILTER (WHERE attempts > 0) AS attempted_questions,
                       COALESCE(SUM(attempts), 0) AS total_attempts,
                       COALESCE(SUM(correct_count), 0) AS total_correct,
                       COALESCE(SUM(wrong_count), 0) AS total_wrong,
                       COUNT(*) FILTER (WHERE wrong_count > 0) AS mistakes_count,
                       COUNT(*) FILTER (WHERE flagged = 1) AS flagged_count,
                       COUNT(*) FILTER (WHERE favorite = 1) AS favorites_count,
                       COUNT(*) FILTER (WHERE next_review_at > 0 AND next_review_at <= %s) AS due_count
                   FROM qbank_user_state WHERE user_id = %s""",
                (now_ts, user_row["id"]),
            ).fetchone()
            spec_rows = conn.execute(
                """SELECT COALESCE(NULLIF(b.subject,''), b.system_name, 'General') AS specialty,
                          COALESCE(SUM(s.correct_count), 0) AS correct_n,
                          COALESCE(SUM(s.attempts), 0) AS total_n
                   FROM qbank_user_state s JOIN bank_items b ON b.id = s.question_id
                   WHERE s.user_id = %s AND s.attempts > 0
                   GROUP BY 1 ORDER BY total_n DESC""",
                (user_row["id"],),
            ).fetchall()
            exams = conn.execute(
                """SELECT id, title, score_pct, correct_n, total_n, started_at, submitted_at
                   FROM qbank_exam_sessions WHERE user_id = %s ORDER BY id DESC LIMIT 10""",
                (user_row["id"],),
            ).fetchall()
        tot_att = int(agg["total_attempts"] or 0)
        tot_cor = int(agg["total_correct"] or 0)
        return jsonify(
            attempted_questions=int(agg["attempted_questions"] or 0),
            total_attempts=tot_att,
            total_correct=tot_cor,
            total_wrong=int(agg["total_wrong"] or 0),
            accuracy_pct=round((tot_cor / max(1, tot_att)) * 100.0, 1) if tot_att else 0.0,
            mistakes_count=int(agg["mistakes_count"] or 0),
            flagged_count=int(agg["flagged_count"] or 0),
            favorites_count=int(agg["favorites_count"] or 0),
            due_count=int(agg["due_count"] or 0),
            by_specialty=[
                {
                    "specialty": r["specialty"],
                    "correct": int(r["correct_n"]),
                    "total": int(r["total_n"]),
                    "accuracy_pct": round((int(r["correct_n"]) / max(1, int(r["total_n"]))) * 100.0, 1),
                }
                for r in spec_rows
            ],
            recent_exams=[dict(e) for e in exams],
        )
