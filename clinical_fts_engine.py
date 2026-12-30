"""SQLite FTS5 Engine for MedReference AI (Phase 5 — $0 Budget, Zero Supabase Bloat).

Provides two clean, zero-extra-dependency SQLite FTS5 engines using Python's built-in `sqlite3`:
1. `ClinicalEncyclopediaEngine`:
   - Connects to the 4 clinical medical encyclopedias (UpToDate, AMBOSS, BMJ Best Practice, Lexidrug)
     stored in a single SQLite file (locally via `CLINICAL_DB_PATH` or synced read-only from a
     Hugging Face Free Private Dataset via `CLINICAL_DB_HF_REPO` + `HF_TOKEN`).
   - Keeps all 4 sources independently filterable (`uptodate`, `amboss`, `bmj`, `lexidrug`) AND
     produces grounded passage dicts (`title`, `page`, `section_label`, `body`, `source_name`)
     directly compatible with MedReference AI's citation & quote verification pipeline.
2. `ExternalReferenceFTSIndex`:
   - Offloads full-text textbook chunk indexing into an external SQLite FTS5 database
     (`EXTERNAL_FTS_PATH`) with BM25 ranking, exact `book_id`/`page`/`section_label` citations,
     and strict `scope`/`owner_id` isolation so Supabase Free (500 MB) never fills up.
"""
from __future__ import annotations

import contextlib
import gzip
import html
import os
import re
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

try:
    from medref_ai_engine import expand_medical_query_terms
except Exception:  # pragma: no cover
    def expand_medical_query_terms(_query: str, max_extra: int = 4) -> list[str]:
        return []


CLINICAL_SOURCES: dict[str, str] = {
    "uptodate": "UpToDate",
    "amboss": "AMBOSS",
    "bmj": "BMJ Best Practice",
    "lexidrug": "Lexidrug",
}

_SOURCE_ALIASES: dict[str, str] = {
    "uptodate": "uptodate",
    "up to date": "uptodate",
    "update": "uptodate",
    "utd": "uptodate",
    "amboss": "amboss",
    "bmj": "bmj",
    "bmj best practice": "bmj",
    "best practice": "bmj",
    "lexidrug": "lexidrug",
    "lexy drug": "lexidrug",
    "lexydrug": "lexidrug",
    "lexicomp": "lexidrug",
    "lexi": "lexidrug",
}


def normalize_clinical_source(raw: str | None) -> str:
    """Normalize source name variants (e.g. 'update', 'lexy drug', 'BMJ Best Practice') to canonical ID."""
    low = re.sub(r"\s+", " ", str(raw or "").strip().lower())
    if low in _SOURCE_ALIASES:
        return _SOURCE_ALIASES[low]
    for alias, canon in _SOURCE_ALIASES.items():
        if alias in low:
            return canon
    return low or "clinical"


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    if "<" in raw and ">" in raw:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.I | re.S)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
    else:
        text = raw
    return re.sub(r"\s+", " ", text).strip()


def build_fts5_match_query(user_query: str, max_terms: int = 12) -> str:
    """Convert raw medical query text safely into an FTS5 MATCH expression with medical synonym recall."""
    tokens = [
        t
        for t in re.findall(r"[^\W_]{2,}", (user_query or "").casefold())
        if t not in {"the", "and", "for", "with", "from", "what", "how", "are", "was", "were", "عن", "في", "من", "على", "ما", "هل"}
    ]
    extras = expand_medical_query_terms(user_query or "", max_extra=4)
    dedup = list(dict.fromkeys(tokens + extras))[:max_terms]
    if not dedup:
        return ""
    # Quote each token to prevent FTS5 operator injection (AND/OR/NOT/NEAR/:)
    if len(dedup) == 1:
        return f'"{dedup[0]}"*'
    return " OR ".join(f'"{t}"*' for t in dedup)


@contextlib.contextmanager
def _interprocess_write_lock(target_path: Path):
    """Advisory POSIX file lock so multiple Gunicorn workers serialize SQLite FTS5 writes cleanly."""
    lock_path = Path(f"{target_path}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    with open(lock_path, "a+b") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


class ClinicalEncyclopediaEngine:
    """Read-only SQLite FTS5 search engine for UpToDate, AMBOSS, BMJ Best Practice, and Lexidrug."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        hf_repo: str | None = None,
        hf_filename: str | None = None,
        hf_token: str | None = None,
        hf_download_fn: Any = None,
    ) -> None:
        self._db_path_override = str(db_path) if db_path is not None else None
        self._hf_repo_override = hf_repo
        self._hf_filename_override = hf_filename
        self._hf_token_override = hf_token
        self._hf_download_fn = hf_download_fn
        self._lock = threading.Lock()
        self._resolved_path: Path | None = None
        self._schema_info: dict[str, Any] | None = None
        self._last_error: str = ""

    @property
    def configured_path(self) -> str:
        if self._db_path_override is not None:
            return self._db_path_override.strip()
        return os.getenv("CLINICAL_DB_PATH", "").strip()

    @property
    def hf_repo(self) -> str:
        if self._hf_repo_override is not None:
            return self._hf_repo_override.strip()
        return os.getenv("CLINICAL_DB_HF_REPO", "").strip()

    @property
    def hf_filename(self) -> str:
        if self._hf_filename_override is not None:
            return self._hf_filename_override.strip()
        return os.getenv("CLINICAL_DB_HF_FILENAME", "clinical_encyclopedias.sqlite").strip()

    @property
    def hf_token(self) -> str:
        if self._hf_token_override is not None:
            return self._hf_token_override.strip()
        return (os.getenv("HF_STORAGE_TOKEN") or os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN") or "").strip()

    def _ensure_local_db(self) -> Path | None:
        with self._lock:
            if self._resolved_path and self._resolved_path.exists():
                return self._resolved_path

            local = self.configured_path
            if local and Path(local).is_file():
                self._resolved_path = Path(local)
                self._last_error = ""
                return self._resolved_path

            if self.hf_repo and (self.hf_token or self._hf_download_fn is not None):
                cache_dir = Path(tempfile.gettempdir()) / "medref-clinical-db"
                cache_dir.mkdir(parents=True, exist_ok=True)
                try:
                    if self._hf_download_fn is not None:
                        downloaded = Path(self._hf_download_fn(self.hf_repo, self.hf_filename))
                    else:
                        from huggingface_hub import hf_hub_download
                        downloaded = Path(
                            hf_hub_download(
                                repo_id=self.hf_repo,
                                filename=self.hf_filename,
                                repo_type="dataset",
                                token=self.hf_token or None,
                                local_dir=str(cache_dir),
                            )
                        )
                    if downloaded.suffix.lower() == ".gz":
                        unpacked = cache_dir / downloaded.stem
                        if not unpacked.exists():
                            with gzip.open(downloaded, "rb") as src, open(unpacked, "wb") as dst:
                                while chunk := src.read(1024 * 1024):
                                    dst.write(chunk)
                        downloaded = unpacked
                    if downloaded.is_file():
                        self._resolved_path = downloaded
                        self._last_error = ""
                        return self._resolved_path
                except Exception as exc:
                    self._last_error = f"HF sync failed: {exc.__class__.__name__}"
                    return None
            return None

    def _connect_ro(self, path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _detect_schema(self, conn: sqlite3.Connection) -> dict[str, Any]:
        if self._schema_info is not None:
            return self._schema_info
        rows = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        fts_table = None
        base_table = None
        for r in rows:
            name = r["name"]
            sql = (r["sql"] or "").lower()
            if "using fts5" in sql and not name.endswith(("_data", "_idx", "_content", "_docsize", "_config")):
                fts_table = name
                break
        if not fts_table:
            for r in rows:
                name = r["name"]
                if not name.endswith(("_data", "_idx", "_content", "_docsize", "_config")):
                    base_table = name
                    break
        target = fts_table or base_table
        if not target:
            raise RuntimeError("No readable tables found in clinical SQLite database.")
        cols = [c["name"] for c in conn.execute(f'PRAGMA table_info("{target}")').fetchall()]
        low_map = {c.lower(): c for c in cols}

        def pick(*candidates: str) -> str | None:
            for cand in candidates:
                if cand in low_map:
                    return low_map[cand]
            return None

        info = {
            "table": target,
            "is_fts5": bool(fts_table),
            "source_col": pick("source", "encyclopedia", "site", "provider", "book", "category"),
            "title_col": pick("title", "topic", "name", "heading", "article"),
            "body_col": pick("body", "content", "text", "html", "summary", "description"),
            "section_col": pick("section", "section_label", "chapter", "subtitle", "url"),
            "page_col": pick("page", "page_num", "id"),
        }
        self._schema_info = info
        return info

    def status(self) -> dict[str, Any]:
        path = self._ensure_local_db()
        if not path:
            return {
                "available": False,
                "backend": "hf_private_dataset" if self.hf_repo else "unconfigured",
                "hf_repo": self.hf_repo or None,
                "sources": [{"id": k, "name": v, "count": 0} for k, v in CLINICAL_SOURCES.items()],
                "total_articles": 0,
                "fts5_enabled": False,
                "note": self._last_error or "Configure CLINICAL_DB_PATH or CLINICAL_DB_HF_REPO + HF_TOKEN.",
            }
        try:
            with self._connect_ro(path) as conn:
                info = self._detect_schema(conn)
                tbl = info["table"]
                total = int(conn.execute(f'SELECT count(*) FROM "{tbl}"').fetchone()[0])
                counts = {k: 0 for k in CLINICAL_SOURCES}
                if info["source_col"]:
                    sc = info["source_col"]
                    for r in conn.execute(f'SELECT "{sc}" AS src, count(*) AS cnt FROM "{tbl}" GROUP BY "{sc}"'):
                        canon = normalize_clinical_source(r["src"])
                        if canon in counts:
                            counts[canon] += int(r["cnt"])
                return {
                    "available": True,
                    "backend": "hf_private_dataset" if self.hf_repo else "local_sqlite",
                    "hf_repo": self.hf_repo or None,
                    "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
                    "fts5_enabled": info["is_fts5"],
                    "total_articles": total,
                    "sources": [{"id": k, "name": v, "count": counts[k]} for k, v in CLINICAL_SOURCES.items()],
                }
        except Exception as exc:
            return {
                "available": False,
                "backend": "error",
                "error": exc.__class__.__name__,
                "sources": [{"id": k, "name": v, "count": 0} for k, v in CLINICAL_SOURCES.items()],
                "total_articles": 0,
                "fts5_enabled": False,
            }

    def search(self, query: str, *, source: str = "all", limit: int = 8) -> list[dict[str, Any]]:
        """Search the 4 clinical encyclopedias via SQLite FTS5 BM25 (returns grounded passage dicts)."""
        path = self._ensure_local_db()
        if not path:
            return []
        source_filter = (source or "all").strip().lower()
        if source_filter != "all":
            source_filter = normalize_clinical_source(source_filter)
        limit = max(1, min(25, int(limit or 8)))
        fts_q = build_fts5_match_query(query)
        if not fts_q:
            return []

        with self._connect_ro(path) as conn:
            info = self._detect_schema(conn)
            tbl = info["table"]
            sc = info["source_col"]
            tc = info["title_col"]
            bc = info["body_col"]
            sec_c = info["section_col"]
            pg_c = info["page_col"]
            if not bc:
                return []

            select_cols = [
                "rowid AS _rowid",
                f'"{sc}" AS _src' if sc else "'clinical' AS _src",
                f'"{tc}" AS _title' if tc else "'' AS _title",
                f'"{bc}" AS _body',
                f'"{sec_c}" AS _section' if sec_c else "'' AS _section",
                f'"{pg_c}" AS _page' if pg_c else "1 AS _page",
            ]
            rows = []
            if info["is_fts5"]:
                sql = (
                    f'SELECT {", ".join(select_cols)}, bm25("{tbl}") AS _rank '
                    f'FROM "{tbl}" WHERE "{tbl}" MATCH ? '
                    f'ORDER BY _rank ASC LIMIT ?'
                )
                rows = conn.execute(sql, (fts_q, limit * 4)).fetchall()
            else:
                terms = [t for t in re.findall(r"[^\W_]{2,}", (query or "").casefold())][:5]
                if not terms:
                    return []
                where = " OR ".join(f'lower("{bc}") LIKE ?' for _ in terms)
                params = [f"%{t}%" for t in terms] + [limit * 4]
                rows = conn.execute(
                    f'SELECT {", ".join(select_cols)}, 0.0 AS _rank FROM "{tbl}" WHERE {where} LIMIT ?',
                    params,
                ).fetchall()

        results: list[dict[str, Any]] = []
        for idx, r in enumerate(rows):
            canon_src = normalize_clinical_source(r["_src"])
            if source_filter != "all" and canon_src != source_filter:
                continue
            src_label = CLINICAL_SOURCES.get(canon_src, str(r["_src"] or "Clinical DB"))
            art_title = _strip_html(str(r["_title"] or ""))[:180] or src_label
            clean_body = _strip_html(str(r["_body"] or ""))
            if not clean_body:
                continue
            # Bound passage length cleanly for LLM prompt efficiency while preserving exact verbatim quotes
            if len(clean_body) > 2200:
                clean_body = clean_body[:2200]
            try:
                page_num = max(1, int(r["_page"]))
            except (ValueError, TypeError):
                page_num = 1
            sec_txt = _strip_html(str(r["_section"] or ""))[:120]
            section_label = f"{src_label} · {art_title}" + (f" ({sec_txt})" if sec_txt else "")
            # Convert SQLite BM25 (more negative = better) into positive relevance score
            rank_val = float(r["_rank"] or 0.0)
            score = abs(rank_val) + 1.0 if rank_val < 0 else max(0.5, 10.0 - idx * 0.2)
            results.append(
                {
                    "id": int(r["_rowid"]),
                    "book_id": 0,
                    "title": f"{src_label}: {art_title}",
                    "filename": src_label,
                    "scope": "encyclopedia",
                    "source_id": canon_src,
                    "source_name": src_label,
                    "article_title": art_title,
                    "page": page_num,
                    "section_label": section_label,
                    "body": clean_body,
                    "_score": score,
                }
            )
            if len(results) >= limit:
                break
        return results


class ExternalReferenceFTSIndex:
    """External SQLite FTS5 textbook chunk index to prevent Supabase Free 500 MB exhaustion.

    Preserves exact `book_id`, `page`, `section_label`, `body`, and strict `scope`/`owner_id` isolation.
    """

    def __init__(self, index_path: str | Path | None = None) -> None:
        self._path_override = str(index_path) if index_path is not None else None
        self._lock = threading.Lock()

    @property
    def index_path(self) -> Path | None:
        raw = self._path_override if self._path_override is not None else os.getenv("EXTERNAL_FTS_PATH", "").strip()
        return Path(raw) if raw else None

    @property
    def enabled(self) -> bool:
        return self.index_path is not None

    def _connect(self, *, init_schema: bool = False) -> sqlite3.Connection:
        p = self.index_path
        if p is None:
            raise RuntimeError("External FTS5 index path is not configured.")
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        if init_schema or not p.exists() or p.stat().st_size == 0:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS ref_chunks(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_id INTEGER NOT NULL,
                    scope TEXT NOT NULL,
                    owner_id INTEGER NOT NULL DEFAULT 0,
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    page INTEGER NOT NULL,
                    section_label TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL
                )"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS ref_chunks_book_page_idx ON ref_chunks(book_id, page)")
            conn.execute(
                """CREATE VIRTUAL TABLE IF NOT EXISTS ref_chunks_fts USING fts5(
                    body, section_label, title,
                    content='ref_chunks', content_rowid='id',
                    tokenize='unicode61 remove_diacritics 2'
                )"""
            )
        return conn

    def index_book_chunks(
        self,
        *,
        book_id: int,
        scope: str,
        owner_id: int | None,
        title: str,
        filename: str,
        passages: list[tuple[int, str, str]],
    ) -> int:
        """Index a book's passages into external SQLite FTS5 (multi-worker safe with inter-process lock)."""
        if not self.enabled or self.index_path is None:
            return 0
        with self._lock, _interprocess_write_lock(self.index_path):
            conn = self._connect(init_schema=True)
            try:
                old_ids = [r["id"] for r in conn.execute("SELECT id FROM ref_chunks WHERE book_id=?", (int(book_id),)).fetchall()]
                for oid in old_ids:
                    conn.execute("DELETE FROM ref_chunks_fts WHERE rowid=?", (oid,))
                conn.execute("DELETE FROM ref_chunks WHERE book_id=?", (int(book_id),))

                owner_key = int(owner_id) if owner_id is not None else 0
                for page, section_label, body in passages:
                    cur = conn.execute(
                        "INSERT INTO ref_chunks(book_id,scope,owner_id,title,filename,page,section_label,body) VALUES(?,?,?,?,?,?,?,?)",
                        (int(book_id), scope, owner_key, title, filename, int(page), section_label or "", body),
                    )
                    rid = cur.lastrowid
                    conn.execute(
                        "INSERT INTO ref_chunks_fts(rowid,body,section_label,title) VALUES(?,?,?,?)",
                        (rid, body, section_label or "", title),
                    )
                conn.commit()
            finally:
                conn.close()
        return len(passages)

    def delete_book(self, book_id: int) -> int:
        if not self.enabled or self.index_path is None:
            return 0
        with self._lock, _interprocess_write_lock(self.index_path):
            conn = self._connect(init_schema=True)
            try:
                old_ids = [r["id"] for r in conn.execute("SELECT id FROM ref_chunks WHERE book_id=?", (int(book_id),)).fetchall()]
                for oid in old_ids:
                    conn.execute("DELETE FROM ref_chunks_fts WHERE rowid=?", (oid,))
                conn.execute("DELETE FROM ref_chunks WHERE book_id=?", (int(book_id),))
                conn.commit()
                return len(old_ids)
            finally:
                conn.close()

    def ensure_hydrated_from_db(self, pg_conn) -> int:
        """Self-heal external FTS5 index after a container restart if local SQLite is empty but PG has chunks."""
        if not self.enabled or self.index_path is None or pg_conn is None:
            return 0
        with self._lock, _interprocess_write_lock(self.index_path):
            conn = self._connect(init_schema=True)
            try:
                cur_n = int((conn.execute("SELECT count(*) AS n FROM ref_chunks").fetchone() or {"n": 0})["n"])
                if cur_n > 0:
                    return 0
                rows = pg_conn.execute(
                    """SELECT c.book AS book_id, b.scope, COALESCE(b.owner_id, 0) AS owner_id,
                              b.title, COALESCE(NULLIF(b.filename, ''), b.title) AS filename,
                              c.page, COALESCE(c.section_label, '') AS section_label, c.body
                       FROM chunks c
                       JOIN books b ON b.id = c.book
                       WHERE COALESCE(b.deleted_at, 0) = 0
                       ORDER BY c.book ASC, c.page ASC, c.id ASC"""
                ).fetchall()
                if not rows:
                    return 0
                for r in rows:
                    cur = conn.execute(
                        "INSERT INTO ref_chunks(book_id,scope,owner_id,title,filename,page,section_label,body) VALUES(?,?,?,?,?,?,?,?)",
                        (
                            int(r["book_id"]),
                            str(r["scope"] or "public"),
                            int(r["owner_id"] or 0),
                            str(r["title"] or ""),
                            str(r["filename"] or r["title"] or ""),
                            int(r["page"] or 1),
                            str(r["section_label"] or ""),
                            str(r["body"] or ""),
                        ),
                    )
                    conn.execute(
                        "INSERT INTO ref_chunks_fts(rowid,body,section_label,title) VALUES(?,?,?,?)",
                        (cur.lastrowid, str(r["body"] or ""), str(r["section_label"] or ""), str(r["title"] or "")),
                    )
                conn.commit()
                return len(rows)
            except Exception:
                return 0
            finally:
                conn.close()

    def search(
        self,
        query: str,
        *,
        book_ids: list[int],
        bounds: tuple[int, int] | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Search external FTS5 index restricted strictly to authorized `book_ids` & optional page bounds."""
        if not self.enabled or not book_ids:
            return []
        fts_q = build_fts5_match_query(query)
        if not fts_q:
            return []
        placeholders = ",".join("?" for _ in book_ids)
        params: list[Any] = [fts_q] + [int(b) for b in book_ids]
        bound_clause = ""
        if bounds is not None:
            bound_clause = " AND c.page BETWEEN ? AND ?"
            params.extend([int(bounds[0]), int(bounds[1])])
        params.append(max(1, min(30, int(limit))))

        p = self.index_path
        if p is None or not p.exists():
            return []
        conn = self._connect(init_schema=False)
        try:
            rows = conn.execute(
                f"""SELECT c.id, c.book_id, c.scope, c.title, c.filename, c.page, c.section_label, c.body,
                           bm25(ref_chunks_fts) AS _rank
                    FROM ref_chunks_fts f
                    JOIN ref_chunks c ON c.id = f.rowid
                    WHERE ref_chunks_fts MATCH ? AND c.book_id IN ({placeholders}){bound_clause}
                    ORDER BY _rank ASC LIMIT ?""",
                params,
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()

        return [
            {
                "id": int(r["id"]),
                "book_id": int(r["book_id"]),
                "title": r["title"],
                "filename": r["filename"],
                "scope": r["scope"],
                "page": int(r["page"]),
                "section_label": r["section_label"] or f"Page {r['page']}",
                "body": r["body"],
                "_score": abs(float(r["_rank"] or 0.0)) + 1.0,
            }
            for r in rows
        ]

    def list_book_chapters(self, book_id: int, max_chapters: int = 80) -> list[dict[str, Any]]:
        """Return chapter/section outline with page ranges directly from external FTS5."""
        p = self.index_path
        if not self.enabled or not p or not p.exists():
            return []
        conn = self._connect(init_schema=False)
        try:
            rows = conn.execute(
                "SELECT page, section_label FROM ref_chunks WHERE book_id=? ORDER BY page ASC, id ASC",
                (int(book_id),),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()
        chapters: list[dict[str, Any]] = []
        for r in rows:
            lbl = (r["section_label"] or f"Page {r['page']}").strip()[:110]
            pg = int(r["page"] or 1)
            if chapters and chapters[-1]["label"] == lbl:
                chapters[-1]["end_page"] = max(chapters[-1]["end_page"], pg)
                chapters[-1]["chunks"] += 1
            else:
                if len(chapters) >= max_chapters:
                    break
                chapters.append({"index": len(chapters) + 1, "label": lbl, "start_page": pg, "end_page": pg, "chunks": 1})
        return chapters

    def get_book_passage(self, book_id: int, page: int) -> list[dict[str, Any]]:
        """Return exact indexed passages for a given book and page from external FTS5."""
        p = self.index_path
        if not self.enabled or not p or not p.exists():
            return []
        conn = self._connect(init_schema=False)
        try:
            rows = conn.execute(
                "SELECT id, book_id, scope, title, filename, page, section_label, body "
                "FROM ref_chunks WHERE book_id=? AND page=? ORDER BY id ASC LIMIT 20",
                (int(book_id), int(page)),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()
        return [
            {
                "id": int(r["id"]),
                "book_id": int(r["book_id"]),
                "title": r["title"],
                "filename": r["filename"],
                "scope": r["scope"],
                "page": int(r["page"]),
                "section_label": r["section_label"] or f"Page {r['page']}",
                "body": r["body"],
            }
            for r in rows
        ]

    def save_compressed_snapshot(
        self,
        storage_backend: Any = None,
        *,
        snapshot_path: str | Path | None = None,
        pg_conn: Any = None,
    ) -> dict[str, Any]:
        """Persist a gzip-compressed snapshot of the external FTS5 SQLite DB so EXTERNAL_FTS_ONLY=1 survives restarts."""
        p = self.index_path
        if not self.enabled or p is None or not p.exists():
            return {"saved": False, "reason": "index_missing"}
        with self._lock, _interprocess_write_lock(p):
            conn = self._connect(init_schema=False)
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass
            finally:
                conn.close()
            raw_bytes = p.read_bytes()
        gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
        ratio = round((1.0 - (len(gz_bytes) / max(1, len(raw_bytes)))) * 100.0, 1)
        out: dict[str, Any] = {
            "saved": False,
            "raw_bytes": len(raw_bytes),
            "compressed_bytes": len(gz_bytes),
            "savings_pct": ratio,
            "uri": "",
        }
        snap_file = Path(snapshot_path) if snapshot_path else (Path(os.getenv("EXTERNAL_FTS_SNAPSHOT_PATH", "").strip()) if os.getenv("EXTERNAL_FTS_SNAPSHOT_PATH", "").strip() else None)
        if snap_file is not None:
            snap_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_s = snap_file.with_suffix(".tmp")
            try:
                tmp_s.write_bytes(gz_bytes)
                tmp_s.replace(snap_file)
                out["saved"] = True
                out["uri"] = str(snap_file)
            finally:
                tmp_s.unlink(missing_ok=True)
        if storage_backend is not None and getattr(storage_backend, "enabled", False):
            try:
                _, uri = storage_backend.save_bytes(
                    gz_bytes,
                    scope="system",
                    owner_id=0,
                    digest="external_fts_snapshot",
                    extension=".sqlite.gz",
                    content_type="application/gzip",
                )
                if uri:
                    out["saved"] = True
                    out["uri"] = uri
                    if pg_conn is not None:
                        try:
                            pg_conn.execute(
                                "INSERT INTO app_settings(key,value) VALUES(%s,%s) "
                                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                ("external_fts_snapshot_uri", str(uri)),
                            )
                        except Exception:
                            pass
            except Exception:
                pass
        return out

    def restore_compressed_snapshot(
        self,
        storage_backend: Any = None,
        *,
        snapshot_path: str | Path | None = None,
        snapshot_uri: str | None = None,
        pg_conn: Any = None,
    ) -> bool:
        """Restore compressed external FTS5 snapshot after a container restart (with integrity check)."""
        p = self.index_path
        if not self.enabled or p is None:
            return False
        gz_bytes: bytes | None = None
        snap_file = Path(snapshot_path) if snapshot_path else (Path(os.getenv("EXTERNAL_FTS_SNAPSHOT_PATH", "").strip()) if os.getenv("EXTERNAL_FTS_SNAPSHOT_PATH", "").strip() else None)
        if snap_file is not None and snap_file.is_file():
            gz_bytes = snap_file.read_bytes()
        else:
            uri = snapshot_uri or ""
            if not uri and pg_conn is not None:
                try:
                    row = pg_conn.execute("SELECT value FROM app_settings WHERE key=%s", ("external_fts_snapshot_uri",)).fetchone()
                    if row:
                        uri = str(row["value"] or "")
                except Exception:
                    pass
            if uri and storage_backend is not None and getattr(storage_backend, "enabled", False):
                try:
                    gz_bytes = storage_backend.read_bytes(uri)
                except Exception:
                    gz_bytes = None
        if not gz_bytes:
            return False
        try:
            raw_db = gzip.decompress(gz_bytes)
        except OSError:
            return False
        if len(raw_db) < 100 or not raw_db.startswith(b"SQLite format 3\x00"):
            return False

        p.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        with self._lock, _interprocess_write_lock(p):
            try:
                with tempfile.NamedTemporaryFile(dir=str(p.parent), prefix="fts_restore_", suffix=".sqlite", delete=False) as tf:
                    tf.write(raw_db)
                    tmp_path = Path(tf.name)
                chk_conn = sqlite3.connect(str(tmp_path), timeout=5.0)
                try:
                    chk = chk_conn.execute("PRAGMA quick_check").fetchone()
                    if not chk or str(chk[0]).lower() != "ok":
                        return False
                finally:
                    chk_conn.close()
                for side in (Path(f"{p}-wal"), Path(f"{p}-shm")):
                    side.unlink(missing_ok=True)
                tmp_path.replace(p)
                tmp_path = None
                return True
            except Exception:
                return False
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)

    def ensure_hydrated(self, *, storage_backend: Any = None, pg_conn: Any = None, snapshot_path: str | Path | None = None) -> int:
        """Self-heal after container restart: try compressed snapshot first (works with EXTERNAL_FTS_ONLY=1), then PG chunks."""
        if not self.enabled or self.index_path is None:
            return 0
        st = self.stats()
        if st.get("chunks", 0) > 0:
            return 0
        if self.restore_compressed_snapshot(storage_backend=storage_backend, snapshot_path=snapshot_path, pg_conn=pg_conn):
            return int(self.stats().get("chunks", 0))
        return self.ensure_hydrated_from_db(pg_conn)

    def stats(self) -> dict[str, Any]:
        p = self.index_path
        if not p or not p.exists():
            return {
                "enabled": self.enabled,
                "chunks": 0,
                "books": 0,
                "size_bytes": 0,
                "wal_enabled": False,
                "multi_worker_safe": True,
                "path": str(p) if p else "",
            }
        conn = self._connect(init_schema=False)
        try:
            row = conn.execute("SELECT count(*) AS chunks, count(DISTINCT book_id) AS books FROM ref_chunks").fetchone()
            jm = (conn.execute("PRAGMA journal_mode").fetchone() or ["delete"])[0]
            return {
                "enabled": True,
                "chunks": int(row["chunks"] or 0),
                "books": int(row["books"] or 0),
                "size_bytes": p.stat().st_size,
                "wal_enabled": str(jm).lower() == "wal",
                "multi_worker_safe": True,
                "path": str(p),
            }
        except sqlite3.OperationalError:
            return {
                "enabled": True,
                "chunks": 0,
                "books": 0,
                "size_bytes": p.stat().st_size if p.exists() else 0,
                "wal_enabled": False,
                "multi_worker_safe": True,
                "path": str(p),
            }
        finally:
            conn.close()
