"""Comprehensive tests for MedReference AI v1.0 mega-upgrade features."""
from __future__ import annotations

import gzip
import json
from contextlib import contextmanager
from io import BytesIO

import pytest
from pptx import Presentation

import app as medref
from clinical_tools import (
    build_anki_csv,
    calculate_medical_score,
    check_renal_hepatic_dosing,
    classify_medical_system,
)
from document_processor import DocumentProcessingError, process_uploaded_file
from pptx_builder import build_clinical_case_pptx, build_topic_presentation_pptx
from storage_backend import StorageBackend
from tests.test_app_integration import FakeResult, InMemoryDB


class ExtendedInMemoryDB(InMemoryDB):
    """Extends InMemoryDB with v1 tables (bank_items categories, feedback, mcq_reviews, upgrade_requests, support_messages)."""

    def __init__(self):
        super().__init__()
        self.bank_items: list[dict] = []
        self.question_feedback: list[dict] = []
        self.mcq_reviews: list[dict] = []
        self.upgrade_requests: list[dict] = []
        self.support_messages: list[dict] = []
        for k in ("bank_items", "question_feedback", "mcq_reviews", "upgrade_requests", "support_messages"):
            self._seq[k] = 0

    def execute(self, query, params=()):
        q = str(query).strip()
        q_low = " ".join(q.lower().split())

        # bank_items insert/select/update
        if q_low.startswith("insert into bank_items("):
            bank, page, stem, choices, correct, note, norm, fp, uid, subj, top, cat, yr, sys_name, *_rest = params
            ex_part = _rest[0] if _rest else ""
            opts = choices.obj if hasattr(choices, "obj") else choices
            for row in self.bank_items:
                if row["bank"] == bank and row["page"] == page and row["fingerprint"] == fp:
                    row.update(correct=correct, note=note, subject=subj, topic=top, category=cat, exam_year=yr, system_name=sys_name)
                    return FakeResult([{"id": row["id"]}])
            self._seq["bank_items"] += 1
            rec = {
                "id": self._seq["bank_items"],
                "bank": bank, "page": page, "stem": stem, "choices": opts,
                "correct": correct, "note": note, "norm": norm, "fingerprint": fp,
                "uid": uid, "subject": subj, "topic": top, "category": cat,
                "exam_year": yr, "system_name": sys_name, "exam_part": ex_part,
                "printed": None, "number": None, "figure": None, "review": None, "scan_count": None,
            }
            self.bank_items.append(rec)
            return FakeResult([{"id": rec["id"]}])

        if "select exam_year as year," in q_low and "from bank_items" in q_low:
            (cat,) = params
            counts: dict[tuple[int, str], int] = {}
            for r in self.bank_items:
                if (r.get("category") or "bank") == cat and r.get("exam_year") is not None:
                    k = (r["exam_year"], r.get("exam_session") or "")
                    counts[k] = counts.get(k, 0) + 1
            return FakeResult([{"year": y, "session": s, "total": t} for (y, s), t in sorted(counts.items(), key=lambda x: (-x[0][0], x[0][1]))])

        if "as system, count(*) as total from bank_items" in q_low:
            (cat,) = params
            counts_s: dict[str, int] = {}
            for r in self.bank_items:
                if (r.get("category") or "bank") == cat:
                    s = r.get("system_name") or r.get("subject") or "General Internal Medicine"
                    counts_s[s] = counts_s.get(s, 0) + 1
            return FakeResult([{"system": s, "total": t} for s, t in sorted(counts_s.items(), key=lambda kv: (-kv[1], kv[0]))])

        if "select bank, count(*) as total from bank_items where coalesce(category,'bank')=%s" in q_low:
            (cat,) = params
            counts_b: dict[str, int] = {}
            for r in self.bank_items:
                if (r.get("category") or "bank") == cat:
                    counts_b[r["bank"]] = counts_b.get(r["bank"], 0) + 1
            return FakeResult([{"bank": b, "total": t} for b, t in sorted(counts_b.items())])

        if "select id from bank_items where coalesce(category,'bank')=%s" in q_low:
            cat, y1, _, s1, _, b1, _, sub1, _, top1, _ = params
            out = []
            for r in self.bank_items:
                if (r.get("category") or "bank") != cat:
                    continue
                if y1 is not None and r.get("exam_year") != y1:
                    continue
                sys_eff = r.get("system_name") or r.get("subject") or "General Internal Medicine"
                if s1 is not None and sys_eff != s1:
                    continue
                if b1 is not None and r.get("bank") != b1:
                    continue
                if sub1 is not None and r.get("subject") != sub1:
                    continue
                if top1 is not None and r.get("topic") != top1:
                    continue
                out.append({"id": r["id"]})
            return FakeResult(out)

        if q_low == "select id from bank_items where id=%s":
            (bid,) = params
            return FakeResult([{"id": r["id"]} for r in self.bank_items if r["id"] == bid])

        if q_low == "select * from bank_items where id=%s":
            (bid,) = params
            return FakeResult([dict(r) for r in self.bank_items if r["id"] == bid])

        if q_low.startswith("update bank_items set correct=%s where id=%s"):
            val, bid = params
            for r in self.bank_items:
                if r["id"] == bid:
                    r["correct"] = val
            return FakeResult()

        if q_low == "select count(*) as n from bank_items":
            return FakeResult([{"n": len(self.bank_items)}])

        # question_feedback
        if q_low.startswith("insert into question_feedback("):
            qid, uid, email, cat, msg, sc, now = params
            self._seq["question_feedback"] += 1
            rec = {
                "id": self._seq["question_feedback"],
                "question_id": qid, "user_id": uid, "user_email": email,
                "category": cat, "message": msg, "suggested_correct": sc,
                "status": "pending", "admin_reply": "", "created_at": now,
            }
            self.question_feedback.append(rec)
            return FakeResult([{"id": rec["id"]}])

        if "from question_feedback f left join bank_items" in q_low:
            rows = []
            for f in reversed(self.question_feedback):
                b = next((x for x in self.bank_items if x["id"] == f["question_id"]), {})
                rows.append({**f, "stem": b.get("stem"), "bank": b.get("bank"), "correct": b.get("correct"), "note": b.get("note"), "system_name": b.get("system_name")})
            return FakeResult(rows)

        if q_low == "select id,question_id,suggested_correct from question_feedback where id=%s":
            (fid,) = params
            return FakeResult([dict(f) for f in self.question_feedback if f["id"] == fid])

        if q_low.startswith("update question_feedback set status=%s,admin_reply=%s where id=%s"):
            st, rep, fid = params
            for f in self.question_feedback:
                if f["id"] == fid:
                    f["status"] = st
                    f["admin_reply"] = rep
            return FakeResult()

        if q_low == "select count(*) as n from question_feedback where status='pending'":
            return FakeResult([{"n": sum(1 for f in self.question_feedback if f["status"] == "pending")}])

        # mcq_reviews
        if "from mcq_reviews where owner_id=%s and question_hash=%s" in q_low:
            uid, qh = params
            return FakeResult([dict(r) for r in self.mcq_reviews if r["owner_id"] == uid and r["question_hash"] == qh])

        if q_low.startswith("insert into mcq_reviews("):
            uid, qh, qj, ef, iv, reps, nd, lw, now = params
            self._seq["mcq_reviews"] += 1
            self.mcq_reviews.append({
                "id": self._seq["mcq_reviews"], "owner_id": uid, "question_hash": qh,
                "question_json": qj, "ease_factor": ef, "interval_days": iv,
                "repetitions": reps, "next_review_at": nd, "last_wrong": lw, "created_at": now,
            })
            return FakeResult()

        if q_low.startswith("update mcq_reviews set"):
            qj, ef, iv, reps, nd, lw, rid = params
            for r in self.mcq_reviews:
                if r["id"] == rid:
                    r.update(question_json=qj, ease_factor=ef, interval_days=iv, repetitions=reps, next_review_at=nd, last_wrong=lw)
            return FakeResult()

        if "from mcq_reviews where owner_id=%s and next_review_at<=%s" in q_low:
            uid, cutoff = params
            rows = [dict(r) for r in self.mcq_reviews if r["owner_id"] == uid and r["next_review_at"] <= cutoff]
            return FakeResult(rows)

        # upgrade_requests
        if "select id from upgrade_requests where user_id=%s and status='pending'" in q_low:
            (uid,) = params
            return FakeResult([{"id": r["id"]} for r in self.upgrade_requests if r["user_id"] == uid and r["status"] == "pending"])

        if q_low.startswith("insert into upgrade_requests("):
            uid, email, note, now = params
            self._seq["upgrade_requests"] += 1
            rec = {"id": self._seq["upgrade_requests"], "user_id": uid, "user_email": email, "note": note, "status": "pending", "created_at": now, "resolved_at": 0}
            self.upgrade_requests.append(rec)
            return FakeResult([{"id": rec["id"]}])

        if "from upgrade_requests order by" in q_low:
            return FakeResult([dict(r) for r in reversed(self.upgrade_requests)])

        if q_low == "select id,user_id from upgrade_requests where id=%s":
            (rid,) = params
            return FakeResult([dict(r) for r in self.upgrade_requests if r["id"] == rid])

        if q_low.startswith("update upgrade_requests set status=%s,resolved_at=%s where id=%s"):
            st, res_at, rid = params
            for r in self.upgrade_requests:
                if r["id"] == rid:
                    r["status"] = st
                    r["resolved_at"] = res_at
            return FakeResult()

        if q_low == "update users set paid=1 where id=%s":
            (uid,) = params
            for u in self.users:
                if u["id"] == uid:
                    u["paid"] = 1
            return FakeResult()

        if q_low == "select count(*) as n from upgrade_requests where status='pending'":
            return FakeResult([{"n": sum(1 for r in self.upgrade_requests if r["status"] == "pending")}])

        # support_messages
        if q_low.startswith("insert into support_messages("):
            uid, email, body, now = params
            sender = "admin" if "'admin'" in q_low else "user"
            self._seq["support_messages"] += 1
            rec = {"id": self._seq["support_messages"], "user_id": uid, "user_email": email, "sender_role": sender, "body": body, "is_read": 0, "created_at": now}
            self.support_messages.append(rec)
            return FakeResult([{"id": rec["id"]}])

        if "from support_messages where user_id=%s" in q_low:
            (uid,) = params
            return FakeResult([dict(m) for m in self.support_messages if m["user_id"] == uid])

        if q_low.startswith("update support_messages set is_read=1"):
            (uid,) = params
            target_role = "admin" if "sender_role='admin'" in q_low else "user"
            for m in self.support_messages:
                if m["user_id"] == uid and m["sender_role"] == target_role:
                    m["is_read"] = 1
            return FakeResult()

        if "from support_messages group by user_id, user_email" in q_low:
            grouped: dict[int, dict] = {}
            for m in self.support_messages:
                g = grouped.setdefault(m["user_id"], {"user_id": m["user_id"], "user_email": m["user_email"], "total": 0, "unread": 0, "last_at": 0})
                g["total"] += 1
                if m["sender_role"] == "user" and not m["is_read"]:
                    g["unread"] += 1
                g["last_at"] = max(g["last_at"], m["created_at"])
            return FakeResult(list(grouped.values()))

        if q_low == "select count(*) as n from support_messages where sender_role='user' and is_read=0":
            return FakeResult([{"n": sum(1 for m in self.support_messages if m["sender_role"] == "user" and not m["is_read"])}])

        # Book collection grouping (PATCH /api/admin/books/collection)
        if q_low.startswith("update books set collection_name=%s where id=%s"):
            col_name, bid = params
            n = 0
            for b in self.books:
                if b["id"] == bid:
                    b["collection_name"] = col_name
                    n += 1
            res = FakeResult()
            res.rowcount = n
            return res

        # Admin bank mover (POST /api/admin/exams/move-bank)
        if q_low.startswith("select id,bank,topic,stem,choices,note,system_name,subject,exam_year from bank_items where bank=%s"):
            (bank_name,) = params
            rows = [dict(r) for r in self.bank_items if r["bank"] == bank_name]
            return FakeResult(rows)

        if q_low.startswith("update bank_items set category=%s, exam_part=%s, exam_year=coalesce(%s, exam_year), system_name=%s, subject=%s where id=%s"):
            cat, ex_part, yr, sys_n, subj, qid = params
            for r in self.bank_items:
                if r["id"] == qid:
                    r.update(category=cat, exam_part=ex_part, exam_year=(yr if yr is not None else r.get("exam_year")), system_name=sys_n, subject=subj)
            return FakeResult()

        # Admin direct question edit (PATCH /api/admin/exams/item/<id>)
        if q_low == "select * from bank_items where id=%s":
            (qid,) = params
            return FakeResult([dict(r) for r in self.bank_items if r["id"] == qid])

        if q_low.startswith("update bank_items set stem=%s, choices=%s, correct=%s, note=%s, system_name=%s, subject=%s, category=%s, exam_year=%s where id=%s"):
            stem, choices, correct, note, sys_n, subj, cat, yr, qid = params
            for r in self.bank_items:
                if r["id"] == qid:
                    r.update(stem=stem, choices=(choices.obj if hasattr(choices, "obj") else choices), correct=correct, note=note, system_name=sys_n, subject=subj, category=cat, exam_year=yr)
            return FakeResult()

        # Analytics helpers
        if q_low == "select id,email,admin,paid,role from users":
            return FakeResult([dict(u) for u in self.users])
        if q_low == "select id,title,scope from books":
            return FakeResult([dict(b) for b in self.books])
        if q_low == "select count(*) as n from chats":
            return FakeResult([{"n": len(self.chats)}])
        if q_low == "select owner_id,n from usage where day=%s":
            (day,) = params
            return FakeResult([{"owner_id": uid, "n": n} for (uid, d), n in self.usage.items() if d == day])
        if q_low == "select id,email from users where id=%s":
            (uid,) = params
            return FakeResult([{"id": u["id"], "email": u["email"]} for u in self.users if u["id"] == uid])

        return super().execute(query, params)


@pytest.fixture()
def v1_env(monkeypatch):
    fake_db = ExtendedInMemoryDB()
    admin = fake_db.seed_user("admin@medref.test", "AdminPassword123!", role="admin", paid=1)
    pro_doc = fake_db.seed_user("pro.doc@medref.test", "ProDoctorPass123!", role="doctor", paid=1)
    free_doc = fake_db.seed_user("free.doc@medref.test", "FreeDoctorPass123!", role="doctor", paid=0)

    @contextmanager
    def _db():
        yield fake_db

    monkeypatch.setattr(medref, "db", _db)
    monkeypatch.setattr(medref, "storage", StorageBackend(bucket_name=""))
    medref.app.config["WTF_CSRF_ENABLED"] = False
    medref.app.config["TESTING"] = True

    def login(email: str, password: str):
        c = medref.app.test_client()
        r = c.post("/api/auth", json={"email": email, "password": password, "register": False})
        assert r.status_code == 200, r.get_json()
        return c

    return {"db": fake_db, "admin": admin, "pro_doc": pro_doc, "free_doc": free_doc, "login": login}


def test_json_and_jsonl_gz_reference_ingestion():
    json_payload = json.dumps({
        "title": "KDIGO AKI Guideline",
        "sections": [
            {"section": "Staging", "page": 12, "text": "Stage 1 AKI is defined as a serum creatinine rise of >= 0.3 mg/dL within 48 hours."},
            {"section": "Management", "page": 18, "text": "Discontinue nephrotoxic agents including NSAIDs and aminoglycosides promptly."},
        ],
    }).encode("utf-8")
    doc_json = process_uploaded_file(json_payload, "kdigo_aki.json")
    assert doc_json.file_type == "json"
    assert len(doc_json.passages) == 2
    assert "Stage 1 AKI" in doc_json.passages[0][2]

    # Compress NDJSON into .jsonl.gz
    jsonl_lines = "\n".join([
        json.dumps({"chapter": "Cardiology", "page": 101, "text": "Atrial fibrillation rate control targets resting heart rate below 110 bpm initially."}),
        json.dumps({"chapter": "Nephrology", "page": 205, "text": "Hyperkalemia with ECG changes requires immediate intravenous calcium gluconate."}),
    ]).encode("utf-8")
    gz_bytes = gzip.compress(jsonl_lines)
    doc_gz = process_uploaded_file(gz_bytes, "board_corpus.jsonl.gz")
    assert doc_gz.file_type == "json"
    assert doc_gz.extension == ".jsonl.gz"
    assert len(doc_gz.passages) == 2
    assert "Cardiology" in doc_gz.passages[0][1]
    assert "calcium gluconate" in doc_gz.passages[1][2]

    with pytest.raises(DocumentProcessingError):
        process_uploaded_file(b"not-a-valid-gzip", "broken.jsonl.gz")


def test_illustrated_pptx_has_graphics_and_no_bottom_source_strip():
    sample_result = {
        "mode": "slides",
        "lang": "ar",
        "deck_title": "التعامل مع قصور القلب الحاد",
        "deck_subtitle": "عرض تعليمي مصوّر من المراجع المحددة",
        "references_used": ["Davidson 24th", "ESC 2024"],
        "slides": [
            {
                "title": "العلامات السريرية وتشخيص القلب",
                "bullets": ["ضيق التنفس الاضطجاعي", "ارتفاع BNP وJVP"],
                "speaker_notes": "راجع علامات الاحتقان والارتواء.",
                "citation": "Davidson · Page 412",
                "quote": "orthopnea and elevated JVP",
            }
        ],
        "sources": [{"title": "Davidson", "filename": "davidson.pdf", "page": 412, "citation": "Davidson · Page 412", "quote": "orthopnea"}],
    }
    buf, fname = build_topic_presentation_pptx(sample_result, "Heart Failure")
    assert fname.endswith(".pptx")
    prs = Presentation(buf)
    assert len(prs.slides) == 3  # Cover + 1 Content + References

    # Both Cover and Content slides must contain embedded medical vector illustration pictures!
    assert any(sh.shape_type == 13 for sh in prs.slides[0].shapes)  # PICTURE == 13
    assert any(sh.shape_type == 13 for sh in prs.slides[1].shapes)

    # Content slide must NOT have the distracting bottom "المصدر:" strip!
    slide2_texts = "\n".join(sh.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert "المصدر:" not in slide2_texts
    assert 'rtl="1"' in prs.slides[1]._element.xml
    # No speaker notes at all; citation lives only on the Final References Slide
    assert all(not s.has_notes_slide for s in prs.slides)
    refs_texts = "\n".join(sh.text for sh in prs.slides[2].shapes if sh.has_text_frame)
    assert "Davidson · Page 412" in refs_texts


def test_deterministic_calculators_and_renal_hepatic_dosing_and_system_classifier():
    ag = calculate_medical_score("anion_gap", {"na": 140, "cl": 100, "hco3": 12, "albumin": 2.0})
    assert ag["value"] == 33.0  # raw AG 28 + 2.5*(4-2) = 33
    assert "24.0–28.0" in ag["interpretation_en"]  # Winter's 1.5*12+8 ± 2 = 24.0–28.0

    egfr = calculate_medical_score("egfr", {"creatinine": 2.0, "age": 60, "sex": "male"})
    assert 30.0 <= egfr["value"] <= 45.0  # CKD-EPI 2021 G3b

    ca = calculate_medical_score("corrected_calcium", {"calcium": 8.0, "albumin": 2.0})
    assert ca["value"] == 9.6

    chads = calculate_medical_score("cha2ds2_vasc", {"htn": True, "dm": True, "age75": True})
    assert chads["value"] == 4

    alerts = check_renal_hepatic_dosing("62M on metformin 1000mg BID and ibuprofen for knee pain. Labs: Creatinine 2.6 mg/dL, K+ 5.9 mEq/L, on lisinopril.")
    drugs = {a["drug"] for a in alerts}
    assert "Metformin" in drugs
    assert "NSAIDs" in drugs
    assert "ACEi / ARB / Spironolactone" in drugs

    assert classify_medical_system("A 65yo man with STEMI and elevated troponin on ECG") == "Cardiology"
    assert classify_medical_system("Patient has nephrotic syndrome with heavy proteinuria and low eGFR") == "Nephrology"
    assert classify_medical_system("Macrocytic anemia with low vitamin B12 and low hemoglobin") == "Hematology"

    csv_out = build_anki_csv([{"stem": "Best first-line in DKA?", "choices": ["IV fluids + Insulin", "Oral metformin"], "correct": 0, "explanation": "Volume resuscitation first.", "system": "Endocrinology"}])
    assert "Front,Back,Tags" in csv_out
    assert "IV fluids + Insulin" in csv_out


def test_case_to_pptx_and_dosing_alerts_and_trends_end_to_end(v1_env, monkeypatch):
    monkeypatch.setattr(
        medref,
        "generate",
        lambda prompt, payload, board=False: json.dumps({
            "title": "تقرير حالة قصور كلوي حاد للميتنج",
            "problem_representation": "مريض 64 سنة لديه سكري ويتناول ميتفورمين مع ارتفاع حاد في الكرياتينين.",
            "abnormal_table": [{"test": "Creatinine", "value": "2.6 mg/dL", "reference": "0.7-1.3", "flag": "HIGH", "source": "notes", "interpretation": "AKI"}],
            "trends_table": [{"test": "Creatinine", "previous": "1.1 mg/dL", "current": "2.6 mg/dL", "delta": "↑ +1.5", "direction": "WORSENING", "alert": "Acute Kidney Injury stage 2"}],
            "sections": [{"key": "plan", "heading": "خطة التدبير", "items": ["إيقاف الميتفورمين فوراً", "إرواء وريدي متوازن"]}],
            "ready_report_text": "تقرير حالة قصور كلوي حاد جاهز للميتنج الصباحي مع كافة التفاصيل السريرية والمخبرية.",
        }, ensure_ascii=False),
    )
    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")
    r = doc.post("/api/clinical-case", json={"notes": "64M DM on metformin, yesterday Cr 1.1, today Creatinine 2.6 mg/dL", "style": "meeting", "lang": "ar", "compare_trends": True})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert len(body["trends_table"]) == 1
    assert any(a["drug"] == "Metformin" for a in body["dosing_alerts"])

    # Export Case -> Morning Meeting .pptx
    r_pptx = doc.get(f"/api/history/{body['id']}/case-pptx")
    assert r_pptx.status_code == 200
    assert "presentationml.presentation" in r_pptx.content_type
    prs = Presentation(BytesIO(r_pptx.data))
    # Cover + Abnormal table + Trends table + Section + Dosing Alerts = 5 slides
    assert len(prs.slides) == 5


def test_compare_mcq_spaced_repetition_anki_and_osce_end_to_end(v1_env, monkeypatch):
    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    b1 = admin.post("/api/books", data={"title": "Davidson", "scope": "public", "file": (BytesIO(b"Hypertension target BP in adults is below 140/90 mmHg with ACE inhibitors or CCB."), "dav.txt")}, content_type="multipart/form-data").get_json()["book_id"]
    b2 = admin.post("/api/books", data={"title": "ACC AHA Guideline", "scope": "public", "file": (BytesIO(b"Hypertension stage 1 begins at 130/80 mmHg and target BP is below 130/80 mmHg."), "aha.txt")}, content_type="multipart/form-data").get_json()["book_id"]
    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")

    # Compare References
    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "summary": "Both recommend ACEi/CCB, but differ on diagnostic and target blood pressure thresholds.",
        "agreements": [{"point": "ACE inhibitors and CCB are first-line choices", "sources": [1], "quote": "ACE inhibitors or CCB"}],
        "differences": [{"aspect": "Target BP", "positions": [
            {"reference": "Davidson", "stance": "< 140/90 mmHg", "source": 1, "quote": "below 140/90 mmHg"},
            {"reference": "ACC AHA Guideline", "stance": "< 130/80 mmHg", "source": 2, "quote": "below 130/80 mmHg"},
        ], "exam_pearl": "Know both NICE/Davidson vs ACC/AHA cutoffs"}],
    }))
    r_cmp = doc.post("/api/compare-references", json={"books": [b1, b2], "topic": "Hypertension target BP", "lang": "en"})
    assert r_cmp.status_code == 200
    cmp_body = r_cmp.get_json()
    assert len(cmp_body["agreements"]) == 1
    assert len(cmp_body["differences"]) == 1

    # MCQ Generator + SM-2 Spaced Repetition + Anki CSV
    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "mcqs": [{
            "stem": "A 55-year-old man has clinic BP 136/84 mmHg. According to ACC/AHA, what is his classification?",
            "choices": ["Normal", "Stage 1 Hypertension", "Hypertensive emergency", "Hypotension"],
            "correct": 1,
            "explanation": "ACC/AHA defines stage 1 hypertension starting at 130/80 mmHg.",
            "source": 1,
            "quote": "stage 1 begins at 130/80 mmHg",
        }]
    }))
    r_mcq = doc.post("/api/mcq/generate", json={"books": [b2], "topic": "Hypertension", "count": 2, "lang": "en"})
    assert r_mcq.status_code == 200
    mcqs = r_mcq.get_json()["mcqs"]
    assert len(mcqs) == 1
    # Mark wrong -> immediately due in Spaced Repetition!
    assert doc.post("/api/mcq/review", json={"mcq": mcqs[0], "correct": False}).status_code == 200
    due = doc.get("/api/mcq/due").get_json()["due"]
    assert len(due) == 1 and due[0]["last_wrong"] is True
    # Export Anki CSV
    r_anki = doc.post("/api/mcq/anki-export", json={"mcqs": mcqs})
    assert r_anki.status_code == 200
    assert "Stage 1 Hypertension" in r_anki.get_data(as_text=True)

    # OSCE Examiner session
    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "case_title": "Hypertension Clinic Station",
        "vignette": "55M presents with BP 156/94 mmHg.",
        "examiner_prompt": "What focused history will you take?",
        "feedback": "Good coverage of target organ damage.",
        "step_score": 9,
        "step_max": 10,
        "new_clinical_data": "ECG shows LVH.",
        "next_prompt": "What initial medications?",
        "ready_to_finish": True,
        "score_percent": 90,
        "grade": "Distinction",
        "passed_items": ["Asked about chest pain and renal symptoms"],
        "missed_items": ["Check secondary causes"],
        "key_pearls": ["Screen for target organ damage"],
    }))
    assert doc.post("/api/osce/session", json={"action": "start", "books": [b1], "topic": "Hypertension"}).status_code == 200
    assert doc.post("/api/osce/session", json={"action": "reply", "books": [b1], "topic": "Hypertension", "step": 1, "reply": "Ask about headache, chest pain, vision changes"}).status_code == 200
    r_fin = doc.post("/api/osce/session", json={"action": "finish", "books": [b1], "topic": "Hypertension", "history": []})
    assert r_fin.status_code == 200 and r_fin.get_json()["score_percent"] == 90


def test_3tab_board_exams_auto_system_import_feedback_chat_upgrades_and_analytics(v1_env):
    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    pro = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")
    free = v1_env["login"]("free.doc@medref.test", "FreeDoctorPass123!")

    # Admin uploads Arab Board 2026 JSONL.GZ with system_name="auto" -> auto-distributes across Cardiology & Nephrology!
    exam_jsonl = "\n".join([
        json.dumps({"stem": "A 60yo man with acute STEMI and elevated troponin on ECG. First step?", "choices": ["Primary PCI", "Discharge"], "answer": "A", "note": "Reperfusion immediately"}),
        json.dumps({"stem": "A 45yo woman with nephrotic syndrome, heavy proteinuria, and low eGFR.", "choices": ["Renal biopsy", "NSAIDs"], "answer": "A", "note": "Evaluate glomerular disease"}),
    ]).encode("utf-8")
    r_imp = admin.post(
        "/api/exams/import",
        data={
            "category": "arab_board",
            "exam_year": "2026",
            "system_name": "auto",
            "files": [(BytesIO(gzip.compress(exam_jsonl)), "arab_2026.jsonl.gz")],
        },
        content_type="multipart/form-data",
    )
    assert r_imp.status_code == 200, r_imp.get_json()
    imp_body = r_imp.get_json()
    assert imp_body["imported"] == 2
    assert imp_body["by_system"]["Cardiology"] == 1
    assert imp_body["by_system"]["Nephrology"] == 1

    # Admin also uploads a Yemeni Board Cardiology-only JSON file
    ym_json = json.dumps([{"stem": "Atrial fibrillation with rapid ventricular rate.", "choices": ["Beta blocker", "Atropine"], "answer": "A"}]).encode("utf-8")
    assert admin.post(
        "/api/exams/import",
        data={"category": "yemeni_board", "exam_year": "2025", "system_name": "Cardiology", "files": [(BytesIO(ym_json), "yemeni_cardio.json")]},
        content_type="multipart/form-data",
    ).status_code == 200

    # Pro doctor browses Arab Board by Year (2026 -> 2 Qs) AND by System (Cardiology -> 1 Q)
    cat_ab = pro.get("/api/exams/catalog?category=arab_board").get_json()
    assert cat_ab["years"][0] == {"year": 2026, "total": 2}
    assert {s["system"] for s in cat_ab["systems"]} == {"Cardiology", "Nephrology"}
    q_2026 = pro.get("/api/exams/questions?category=arab_board&year=2026").get_json()
    q_cardio = pro.get("/api/exams/questions?category=arab_board&system=Cardiology").get_json()
    assert len(q_2026) == 2
    assert len(q_cardio) == 1

    # Pro doctor sends a Question Correction/Edit suggestion -> Admin applies edit!
    qid = q_cardio[0]
    r_fb = pro.post(f"/api/banks/item/{qid}/feedback", json={"type": "wrong_key", "suggested_correct": 1, "message": "Check guideline update"})
    assert r_fb.status_code == 200
    fid = r_fb.get_json()["id"]
    fb_list = admin.get("/api/admin/feedback").get_json()
    assert len(fb_list) == 1
    assert admin.patch(f"/api/admin/feedback/{fid}", json={"status": "resolved", "apply_edit": True}).status_code == 200
    assert pro.post(f"/api/banks/item/{qid}", json={"index": 1}).get_json()["right"] is True

    # Free user sends in-app Support Chat message + One-Click Pro Upgrade Request
    assert free.post("/api/chat/messages", json={"body": "السلام عليكم أريد تفعيل Pro"}).status_code == 200
    assert free.post("/api/upgrade-request", json={"note": "Resident physician"}).status_code == 200

    # Admin checks Analytics, replies in Support Chat, and approves Pro Upgrade Request!
    analytics = admin.get("/api/admin/analytics").get_json()
    assert analytics["total_users"] == 3
    assert analytics["pending_upgrades"] == 1
    assert analytics["unread_chats"] == 1

    threads = admin.get("/api/admin/chat/threads").get_json()["threads"]
    assert len(threads) == 1
    free_uid = threads[0]["user_id"]
    assert admin.post(f"/api/admin/chat/threads/{free_uid}", json={"body": "تم التفعيل أهلاً بك!"}).status_code == 200
    user_msgs = free.get("/api/chat/messages").get_json()["messages"]
    assert len(user_msgs) == 2 and user_msgs[1]["sender_role"] == "admin"

    reqs = admin.get("/api/admin/upgrade-requests").get_json()["requests"]
    assert admin.patch(f"/api/admin/upgrade-requests/{reqs[0]['id']}", json={"action": "approve"}).status_code == 200
    # Free user is now Pro immediately!
    assert free.get("/api/me").get_json()["user"]["is_pro"] is True


def test_home_html_and_v1_static_js_served(v1_env):
    c = medref.app.test_client()
    html = c.get("/").get_data(as_text=True)
    for marker in (
        'id="examCatArab"', 'id="examCatYemeni"', 'id="examCatBanks"',
        'id="smartExamImportForm"', 'id="voiceDictateBtn"', 'id="clinicalTrends"',
        'id="comparePage"', 'id="consensusPage"', 'id="consensusAgentsBox"', 'id="consensusRunBtn"',
        'id="mcqPage"', 'id="oscePage"', 'id="calculatorsPage"',
        'id="chatFab"', 'id="chatDrawer"', 'id="feedbackModal"',
        'id="admTabAnalytics"', 'id="admTabFeedback"', 'id="admTabSupport"',
        '/static/v1_features.js',
    ):
        assert marker in html, f"Missing UI marker: {marker}"

    js_resp = c.get("/static/v1_features.js")
    assert js_resp.status_code == 200
    js_text = js_resp.get_data(as_text=True)
    assert "downloadPosterPng" in js_text
    assert "renderConsensusSummary" in js_text


def test_multi_agent_consensus_summary_ltr_and_providers(v1_env, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setenv("OPENAI_API_KEY", "fake-openai-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-claude-key")

    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    cfg = admin.get("/api/config").get_json()
    prov_ids = {p["id"] for p in cfg["ai_providers"]}
    assert prov_ids == {"gemini", "openai", "claude"}

    b_id = admin.post(
        "/api/books",
        data={
            "title": "Harrison Heart Failure",
            "scope": "public",
            "file": (
                BytesIO(
                    b"Acute Decompensated Heart Failure: Intravenous loop diuretics (furosemide) are first-line for congestion. "
                    b"Monitor renal function, potassium, and urine output closely. Vasodilators may be added if SBP > 110 mmHg."
                ),
                "harrison_hf.txt",
            ),
        },
        content_type="multipart/form-data",
    ).get_json()["book_id"]

    called_providers = []

    def fake_single(prov, prompt, payload, board=False):
        called_providers.append(prov)
        return json.dumps({
            "key_findings": [f"{prov} confirmed IV furosemide first-line"],
            "management_priorities": ["Monitor K+ and urine output"],
            "pitfalls_and_caveats": ["Avoid vasodilators if hypotensive"],
        })

    def fake_synth(prompt, payload, board=False):
        return json.dumps({
            "title": "Acute Decompensated Heart Failure: Deep Clinical Summary",
            "subtitle": "Multi-Agent Second Opinion Consensus",
            "executive_summary": "IV loop diuretics are first-line for decongestion with close electrolyte and renal monitoring.",
            "sections": [
                {
                    "heading": "1. Definitive Pharmacologic Management",
                    "subheadings": [
                        {
                            "title": "First-Line Decongestion",
                            "bullets": ["Intravenous loop diuretics (furosemide) are first-line for congestion."],
                            "pearl": "Track hourly urine output and serum K+ to avoid diuretic-induced hypokalemia.",
                            "source": 1,
                            "quote": "Intravenous loop diuretics (furosemide) are first-line for congestion",
                        },
                        {
                            "title": "Adjunctive Vasodilators",
                            "bullets": ["Consider IV vasodilators when systolic blood pressure exceeds 110 mmHg."],
                            "pearl": "Hold vasodilators if SBP drops below 90 mmHg.",
                            "source": 1,
                            "quote": "Vasodilators may be added if SBP > 110 mmHg",
                        },
                    ],
                }
            ],
            "consensus_points": ["All agents agree IV loop diuretics are first-line therapy."],
            "second_opinion_notes": ["Watch closely for hypotension when adding vasodilators."],
        })

    monkeypatch.setattr(medref, "_call_single_provider", fake_single)
    monkeypatch.setattr(medref, "generate", fake_synth)

    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")
    r = doc.post(
        "/api/consensus-summary",
        json={"books": [b_id], "topic": "Acute Decompensated Heart Failure", "agents": ["gemini", "openai", "claude"], "lang": "en"},
    )
    assert r.status_code == 200, r.get_json()
    res = r.get_json()
    assert res["mode"] == "consensus_summary"
    assert res["direction"] == "ltr"
    assert res["consensus_mode"] == "multi_provider"
    assert set(called_providers) == {"gemini", "openai", "claude"}
    assert len(res["sections"]) == 1
    assert len(res["sections"][0]["subheadings"]) == 2
    assert len(res["consensus_points"]) == 1
    assert len(res["second_opinion_notes"]) == 1


def test_grouped_collections_admin_bank_mover_question_editor_and_5tab_ui(v1_env, monkeypatch):
    # 1. infer_collection_name automatically unifies Harrison (22 parts) & Davidson (2 chapters)
    assert medref.infer_collection_name("Harrison 21st Part 1", "harrison_part01.pdf") == "Harrison's Principles of Internal Medicine"
    assert medref.infer_collection_name("Harrison Part 22", "harrison_22.pdf") == "Harrison's Principles of Internal Medicine"
    assert medref.infer_collection_name("Davidson Ch 1 Cardiology", "davidson_ch1.pdf") == "Davidson's Principles and Practice of Medicine"
    assert medref.infer_collection_name("Davidson Ch 2 Nephrology", "davidson_ch2.pdf") == "Davidson's Principles and Practice of Medicine"

    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")

    # 2. Upload 2 parts of Harrison and verify collection_name grouping + ask across collection
    b1 = admin.post("/api/books", data={"title": "Harrison Part 1", "scope": "public", "file": (BytesIO(b"Acute pericarditis presents with pleuritic chest pain relieved by leaning forward."), "harrison_p1.txt")}, content_type="multipart/form-data").get_json()["book_id"]
    b2 = admin.post("/api/books", data={"title": "Harrison Part 2", "scope": "public", "file": (BytesIO(b"Colchicine plus NSAID is first-line therapy for acute pericarditis."), "harrison_p2.txt")}, content_type="multipart/form-data").get_json()["book_id"]
    books = doc.get("/api/books").get_json()
    harr_books = [b for b in books if b["id"] in (b1, b2)]
    assert len(harr_books) == 2
    assert all(b["collection_name"] == "Harrison's Principles of Internal Medicine" for b in harr_books)

    # Admin can rename/group books explicitly; non-admin gets 403
    assert doc.patch("/api/admin/books/collection", json={"book_ids": [b1, b2], "collection_name": "Harrison 21e"}).status_code == 403
    r_col = admin.patch("/api/admin/books/collection", json={"book_ids": [b1, b2], "collection_name": "Harrison 21e"})
    assert r_col.status_code == 200
    assert r_col.get_json()["updated"] == 2

    # Ask using col:public:Harrison 21e searches across both parts
    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "answer": "Colchicine plus NSAID is first-line therapy for acute pericarditis.",
        "points": ["Colchicine plus NSAID is first-line therapy for acute pericarditis."],
        "citations": [{"source": 1, "quote": "Colchicine plus NSAID is first-line therapy for acute pericarditis."}],
    }))
    r_ask = doc.post("/api/ask", json={"book": "col:public:Harrison 21e", "question": "First line therapy for acute pericarditis?", "mode": "ask", "lang": "en"})
    assert r_ask.status_code == 200, r_ask.get_json()

    # 3. Admin Bank Mover: import bank into 'bank', then move to 'arab_board' with auto-system classification
    items_json = json.dumps([
        {"stem": "A 65yo man with STEMI and elevated troponin", "choices": ["PCI", "Oral antibiotics", "Discharge", "Observation"], "correct": 0, "note": "Immediate reperfusion"},
    ]).encode("utf-8")
    r_imp = admin.post("/api/exams/import", data={
        "category": "bank",
        "bank": "Arab Board Mixed Bank",
        "file": (BytesIO(items_json), "ab_bank.json"),
    }, content_type="multipart/form-data")
    assert r_imp.status_code == 200

    assert doc.post("/api/admin/exams/move-bank", json={"bank": "Arab Board Mixed Bank", "target_category": "arab_board"}).status_code == 403
    r_mv = admin.post("/api/admin/exams/move-bank", json={
        "bank": "Arab Board Mixed Bank",
        "target_category": "arab_board",
        "exam_year": "2026",
        "auto_classify": True,
    })
    assert r_mv.status_code == 200, r_mv.get_json()
    assert r_mv.get_json()["moved"] == 1

    # Verify it now appears under Arab Board 2026 Cardiology
    cat = doc.get("/api/exams/catalog?category=arab_board").get_json()
    assert any(str(y["year"]) == "2026" for y in cat["years"])
    assert any(s["system"] == "Cardiology" for s in cat["systems"])

    # 4. Admin Direct Question & Answer Editor
    qid = v1_env["db"].bank_items[0]["id"]
    assert doc.patch(f"/api/admin/exams/item/{qid}", json={"correct": 1}).status_code == 403
    r_ed = admin.patch(f"/api/admin/exams/item/{qid}", json={"correct": 1, "note": "Updated verified answer key"})
    assert r_ed.status_code == 200
    assert r_ed.get_json()["ok"] is True
    assert r_ed.get_json()["correct"] == 1

    # 5. Verify 5-tab UI, Bottom Nav, Admin Bank Mover & Edit Modal are in HTML
    html = doc.get("/").get_data(as_text=True)
    for elem_id in ("home5Grid", "bottomNav", "sectionSubNav", "moveBankTab", "adminMoveBankForm", "adminEditQModal"):
        assert elem_id in html, f"Missing UI element: {elem_id}"


def test_clinical_algorithm_flowchart_poster_endpoint(v1_env, monkeypatch):
    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    b_id = admin.post("/api/books", data={"title": "ICU Guidelines", "scope": "public", "file": (BytesIO(b"Refractory septic shock: hydrocortisone 200 mg/day IV. Severe CAP: hydrocortisone 200 mg/day. Avoid steroids in influenza pneumonia."), "icu.txt")}, content_type="multipart/form-data").get_json()["book_id"]

    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "title": "ICU Corticosteroid Therapy Algorithm",
        "subtitle": "Evidence-based clinical flowchart",
        "not_indicated": {"title": "NOT INDICATED", "items": ["Uncomplicated sepsis without shock", "Influenza pneumonia"]},
        "entry_step": "1. Evaluate ICU Patient for Corticosteroid Indication",
        "branches": [
            {"title": "1. Septic Shock", "kind": "indicated", "points": ["Refractory to vasopressors", "Hydrocortisone 200 mg/day"]},
            {"title": "2. Severe CAP", "kind": "indicated", "points": ["ICU admission", "Hydrocortisone 200 mg/day x 4-7d"]},
            {"title": "3. Influenza Pneumonia", "kind": "contraindicated", "points": ["DO NOT administer", "Increased mortality"]},
        ],
        "safety_gate": {"title": "PRE-TREATMENT SAFETY GATE", "items": ["Verify antimicrobial coverage", "Baseline glucose & electrolytes"]},
        "initiations": [
            {"title": "Continuous IV Infusion", "points": ["200 mg/day continuous", "Less glycemic variability"]},
            {"title": "Intermittent IV Bolus", "points": ["50 mg IV q6h", "Standard alternative"]},
        ],
        "surveillance": [
            {"title": "Glycemic Control", "points": ["Target 140-180 mg/dL"]},
            {"title": "Infection Watch", "points": ["Daily fever & WBC check"]},
            {"title": "Electrolytes & GI", "points": ["Monitor Na+/K+ & GI prophylaxis"]},
        ],
        "response_decision": {
            "question": "Clinical Response at 48-72h?",
            "improving_title": "IMPROVING",
            "improving_points": ["Wean vasopressors", "Prepare taper"],
            "failing_title": "FAILING / DETERIORATING",
            "failing_points": ["Re-evaluate source control", "Rule out superinfection"],
        },
        "transition": {"title": "TRANSITION, TAPER & DISCHARGE", "points": ["Discontinue once off vasopressors", "No taper needed if <= 7 days"]},
    }))

    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")
    r = doc.post("/api/summary-poster", json={"books": [b_id], "topic": "ICU Corticosteroid Therapy", "lang": "en"})
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["poster"]
    assert data["title"] == "ICU Corticosteroid Therapy Algorithm"
    assert len(data["branches"]) == 3
    assert data["branches"][2]["kind"] == "contraindicated"
    assert len(data["safety_gate"]["items"]) == 2
    assert len(data["initiations"]) == 2
    assert len(data["surveillance"]) == 3
    assert "improving_points" in data["response_decision"]
    assert len(data["transition"]["points"]) == 2


def test_resilient_summary_json_recovery_grouped_poster_and_section_hub_ui(v1_env, monkeypatch):
    # 1. Markdown-fenced JSON & truncated claims JSON recover cleanly without "Invalid summary format"
    fenced = '```json\n{"claims":[{"text":"Point A","source":1,"quote":"exact quote text"}]}\n```'
    assert medref._parse_llm_json_response(fenced)["claims"][0]["text"] == "Point A"

    truncated = (
        '{"claims":['
        '{"text":"Duke criteria diagnose infective endocarditis.","source":1,"quote":"Duke criteria diagnose infective endocarditis"},'
        '{"text":"Truncated incomplete item...'
    )
    recovered = medref._parse_llm_json_response(truncated)
    assert recovered is not None
    assert len(recovered["claims"]) == 1
    assert "Duke criteria" in recovered["claims"][0]["text"]

    admin = v1_env["login"]("admin@medref.test", "AdminPassword123!")
    doc = v1_env["login"]("pro.doc@medref.test", "ProDoctorPass123!")

    # 2. Upload 2 parts of Harrison and call /api/summary-poster with book="col:public:Harrison's Principles of Internal Medicine"
    admin.post("/api/books", data={"title": "Harrison Part 1", "scope": "public", "file": (BytesIO(b"Infective endocarditis is diagnosed using Modified Duke criteria and blood cultures."), "h1.txt")}, content_type="multipart/form-data")
    admin.post("/api/books", data={"title": "Harrison Part 2", "scope": "public", "file": (BytesIO(b"Empiric therapy for infective endocarditis includes vancomycin plus ceftriaxone pending cultures."), "h2.txt")}, content_type="multipart/form-data")

    # End-to-end /api/ask summary with truncated JSON still succeeds (200) instead of Invalid summary format!
    monkeypatch.setattr(
        medref,
        "generate",
        lambda p, pl, board=False: (
            '```json\n{"claims":[{"text":"Modified Duke criteria and blood cultures establish infective endocarditis.",'
            '"source":1,"quote":"Modified Duke criteria and blood cultures"},{"text":"Cut off mid-stream'
        ),
    )
    r_sum = doc.post("/api/ask", json={
        "book": "col:public:Harrison's Principles of Internal Medicine",
        "question": "Infective endocarditis",
        "mode": "summary",
        "depth": "board",
        "lang": "en",
    })
    assert r_sum.status_code == 200, r_sum.get_json()
    assert r_sum.get_json()["grounded"] is True

    # End-to-end /api/summary-poster accepts grouped collection book="col:public:..."
    monkeypatch.setattr(medref, "generate", lambda p, pl, board=False: json.dumps({
        "title": "Infective Endocarditis Algorithm",
        "entry_step": "Suspect IE: Obtain 3 sets of blood cultures + TTE/TEE",
        "branches": [
            {"number": "1", "title": "Native Valve IE", "bullets": ["Vancomycin + Ceftriaxone empiric"]},
            {"number": "2", "title": "Prosthetic Valve IE", "bullets": ["Vancomycin + Gentamicin + Rifampin"]},
        ],
        "safety_gate": {"heading": "SAFETY GATE", "left_items": ["Draw 3 blood culture sets before antibiotics"], "right_items": ["Monitor vancomycin troughs"]},
    }))
    r_p = doc.post("/api/summary-poster", json={
        "book": "col:public:Harrison's Principles of Internal Medicine",
        "topic": "Infective endocarditis",
        "lang": "en",
    })
    assert r_p.status_code == 200, r_p.get_json()
    assert r_p.get_json()["poster"]["title"] == "Infective Endocarditis Algorithm"

    # 3. Verify Section Hub & Direct Algorithm Poster button exist in HTML
    html = doc.get("/").get_data(as_text=True)
    for elem in ("sectionHubPage", "sectionHubGrid", "directAlgoPosterBtn", "hub-grid"):
        assert elem in html, f"Missing element: {elem}"


def test_frontend_dom_integrity_cache_busting_and_admin_modals(v1_env):
    import pathlib, re

    root = pathlib.Path(__file__).resolve().parent.parent
    core_txt = (root / "static" / "medref_core.js").read_text(encoding="utf-8")
    v1_txt = (root / "static" / "v1_features.js").read_text(encoding="utf-8")

    # 1. Rendered home HTML must serve dynamic cache-busting hashes for CSS, core JS, and v1 JS
    client = medref.app.test_client()
    home_html = client.get("/").get_data(as_text=True)
    assert '/static/v1_features.js?v=1"' not in home_html
    assert re.search(r"/static/medref\.css\?v=[0-9a-f]{10}", home_html)
    assert re.search(r"/static/medref_core\.js\?v=[0-9a-f]{10}", home_html)
    assert re.search(r"/static/v1_features\.js\?v=[0-9a-f]{10}", home_html)
    assert "MEDREFERENCE / 07" not in home_html
    assert 'id="admQId"' in home_html
    assert 'id="brandHome"' in home_html

    # 2. Every $('id') referenced in static/v1_features.js and static/medref_core.js must exist in HTML or dynamic IDs
    dom_ids = set(re.findall(r'\bid="([^"]+)"', home_html))
    dyn_ids = set(re.findall(r'\.id\s*=\s*["\']([^"\']+)["\']', core_txt + "\n" + v1_txt))
    all_ids = dom_ids | dyn_ids
    for src_name, src in (("static/v1_features.js", v1_txt), ("static/medref_core.js", core_txt)):
        missing = [
            ref for ref in re.findall(r'\$\(["\']([^"\']+)["\']\)', src)
            if ref not in all_ids
        ]
        assert not missing, f"Broken DOM ID references in {src_name}: {missing}"

    # 3. Regression guards: no broken /download link or window.tab/window.quizAt
    assert "/api/books/${b.id}/original" in v1_txt
    assert "/api/books/${b.id}/download" not in v1_txt
    assert "window.tab" not in v1_txt
    assert "window.quizAt" not in v1_txt
    assert "groupBooksByCollection" in core_txt.split("function renderSlideBooksList")[1][:1200]
    # Consensus tab is hidden from visible navigation (multi-model works silently behind the scenes)
    nav_block = v1_txt.split("const NAV_GROUPS = [")[1].split("];")[0]
    assert 'id: "consensus"' not in nav_block


def test_silent_multi_model_task_router_and_failover(monkeypatch):
    monkeypatch.setattr(
        medref,
        "available_ai_providers",
        lambda: [
            {"id": "gemini", "name": "Gemini", "configured": True},
            {"id": "openai", "name": "OpenAI", "configured": True},
            {"id": "claude", "name": "Claude", "configured": True},
        ],
    )
    assert medref.select_provider_order(task="ask") == ["gemini", "openai", "claude"]
    assert medref.select_provider_order(task="summary") == ["claude", "openai", "gemini"]
    assert medref.select_provider_order(task="compare") == ["claude", "openai", "gemini"]
    assert medref.select_provider_order(task="slides") == ["openai", "claude", "gemini"]
    assert medref.select_provider_order(task="poster") == ["openai", "claude", "gemini"]

    # Automatic silent failover: if first provider raises AIServiceError, next configured provider succeeds
    called = []

    def fake_single(prov, prompt, payload, board=False):
        called.append(prov)
        if prov == "openai":
            raise medref.AIServiceError("rate limit")
        return '{"ok": true}'

    monkeypatch.setattr(medref, "_call_single_provider", fake_single)
    out = medref.generate("sys", "{}", board=True, task="slides")
    assert out == '{"ok": true}'
    assert called == ["openai", "claude"]


def test_notebooklm_style_5layout_pptx_and_all_11_medical_motifs():
    from pptx import Presentation
    from PIL import Image
    from pptx_builder import _render_medical_illustration, VALID_MOTIFS

    # All 11+ medical motifs render cleanly at 780x780 RGBA
    for motif in VALID_MOTIFS:
        buf = _render_medical_illustration(motif, (15, 38, 61), (13, 148, 136), (236, 250, 248))
        im = Image.open(buf)
        assert im.size == (780, 780)
        assert im.mode == "RGBA"

    sample_deck = {
        "lang": "en",
        "deck_title": "Infective Endocarditis Clinical Briefing",
        "deck_subtitle": "Evidence-based diagnostic and therapeutic pathway",
        "references_used": ["Davidson's Principles", "Harrison's Internal Medicine"],
        "slides": [
            {
                "kicker": "OVERVIEW",
                "title": "Pathophysiology & High-Risk Valves",
                "layout": "split_visual",
                "visual_theme": "cardio",
                "key_stat": "MIC <= 0.125",
                "key_stat_label": "Penicillin-sensitive threshold",
                "bullets": [
                    "Endothelial Injury: Turbulence exposes subendothelial collagen triggering sterile vegetations.",
                    "Bacteremia Seeding: Viridans streptococci and S. aureus adhere to fibrin-platelet thrombi.",
                    "Valvular Destruction: Leads to acute regurgitation and refractory heart failure.",
                ],
                "takeaway": "Early recognition of high-risk native and prosthetic valves prevents embolic complications.",
                "citation": "Davidson · Page 82",
            },
            {
                "kicker": "DIAGNOSTIC PILLARS",
                "title": "Modified Duke Criteria Essentials",
                "layout": "bento",
                "visual_theme": "labs",
                "bullets": [
                    "Blood Cultures: Three separate sets drawn prior to empiric antibiotics.",
                    "Echocardiography: TTE initially followed by TEE for prosthetic valves or abscess.",
                    "Vascular Phenomena: Arterial emboli, septic pulmonary infarcts, Janeway lesions.",
                    "Immunologic Signs: Osler nodes, Roth spots, glomerulonephritis, positive RF.",
                ],
                "takeaway": "Definite IE requires 2 major, 1 major + 3 minor, or 5 minor Duke criteria.",
                "citation": "Harrison · Page 1044",
            },
            {
                "kicker": "MANAGEMENT PATHWAY",
                "title": "Stepwise Empiric & Targeted Therapy",
                "layout": "timeline",
                "visual_theme": "pharma",
                "bullets": [
                    "Obtain Cultures: Draw 3 sets from separate venipuncture sites immediately.",
                    "Empiric IV Regimen: Start Vancomycin + Ceftriaxone for native valve IE.",
                    "De-escalate Therapy: Tailor antibiotics to organism MIC for 4–6 weeks.",
                    "Surgical Consult: Evaluate early for heart failure, abscess, or large vegetations.",
                ],
                "takeaway": "Never delay bactericidal IV therapy in unstable patients once cultures are drawn.",
                "citation": "Davidson · Page 85",
            },
            {
                "kicker": "THERAPY MATRIX",
                "title": "Native vs Prosthetic Valve Regimens",
                "layout": "comparison",
                "visual_theme": "infectious",
                "key_stat": "4–6 Weeks",
                "key_stat_label": "Standard IV duration",
                "bullets": ["Native vs Prosthetic comparison"],
                "table": {
                    "headers": ["Valve Type", "Empiric Regimen", "Duration"],
                    "rows": [
                        ["Native Valve", "Vancomycin + Ceftriaxone", "4 weeks"],
                        ["Prosthetic Valve", "Vancomycin + Gentamicin + Rifampin", "6 weeks"],
                    ],
                },
                "takeaway": "Prosthetic valve IE requires biofilm-active rifampin once bacteremia clears.",
                "citation": "Harrison · Page 1051",
            },
            {
                "kicker": "RED FLAGS & SURGERY",
                "title": "Indications for Urgent Cardiac Surgery",
                "layout": "spotlight",
                "visual_theme": "emergency",
                "key_stat": "> 10 mm",
                "key_stat_label": "High embolic risk vegetation",
                "bullets": [
                    "Red Flag — Acute Heart Failure: Severe aortic or mitral regurgitation with pulmonary edema.",
                    "Uncontrolled Infection: Persistent fever/bacteremia > 5–7 days or perivalvular abscess.",
                    "Embolic Prevention: Left-sided vegetations > 10 mm after prior embolic event.",
                ],
                "takeaway": "Early multidisciplinary endocarditis team consultation reduces mortality.",
                "citation": "Davidson · Page 86",
            },
        ],
        "sources": [
            {"title": "Davidson's Principles", "filename": "davidson.pdf", "page": 82, "citation": "Davidson · Page 82"},
            {"title": "Harrison's Internal Medicine", "filename": "harrison.pdf", "page": 1044, "citation": "Harrison · Page 1044"},
        ],
    }

    buf, fname = build_topic_presentation_pptx(sample_deck, "Infective Endocarditis")
    assert fname.endswith(".pptx")
    prs = Presentation(buf)
    assert len(prs.slides) == 7  # Cover + 5 varied content layouts + References
    # Every slide (Cover + 5 content) has an embedded medical illustration PICTURE (shape_type == 13)
    for si in range(6):
        assert any(sh.shape_type == 13 for sh in prs.slides[si].shapes), f"Slide {si} missing medical illustration"
    # Comparison slide (index 4) has a real native PowerPoint table!
    assert any(sh.has_table for sh in prs.slides[4].shapes)
    # Zero speaker notes on ALL slides!
    assert all(not s.has_notes_slide for s in prs.slides)
    # Hero stat and takeaway rendered on split_visual slide
    s1_txt = "\n".join(sh.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert "MIC <= 0.125" in s1_txt
    assert "CLINICAL TAKEAWAY" in s1_txt
    # Final References slide contains both citations
    ref_txt = "\n".join(sh.text for sh in prs.slides[6].shapes if sh.has_text_frame)
    assert "Davidson · Page 82" in ref_txt
    assert "Harrison · Page 1044" in ref_txt



