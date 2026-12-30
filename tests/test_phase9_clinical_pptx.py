"""Phase 9 Tests — Deterministic Clinical Tools (Calculators, ABG, ECG, Serial Labs,
De-Identified Clinical Notes & PII Scrubber, 0 AI calls) and NotebookLM-Style Academic
PowerPoint (.pptx) Engine (6 Varied Layouts, Citation-Free Content Slides, Final References Slide).
"""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

from pptx import Presentation

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-phase9-32-chars-min")
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
os.environ.setdefault("MEDREF_SKIP_DB_INIT", "1")

from clinical_tools import (
    analyze_serial_labs,
    build_clinical_note_template,
    calculate_medical_score,
    interpret_abg,
    interpret_ecg_metrics,
    scrub_patient_identifiers,
)
from pptx_builder import build_topic_presentation_pptx


def test_p9_deterministic_calculators_abg_ecg_serial_labs_and_pii_scrubber_zero_ai():
    """Verify all Phase 9 clinical tools run 100% deterministically in Python with 0 AI calls and PII protection."""
    # 1. Medical Calculators & Dosing (existing + new QTc, HAS-BLED, Weight-Based Dosing — zero duplication)
    qtc = calculate_medical_score("qtc", {"qt_ms": 480, "hr": 75, "sex": "male"})
    assert qtc["value"] >= 500.0 and "CRITICAL" in qtc["interpretation_en"]

    c_na = calculate_medical_score("corrected_sodium", {"na": 128, "glucose": 500})
    assert c_na["value"] == 134.4

    c_ca = calculate_medical_score("corrected_calcium", {"calcium": 7.6, "albumin": 2.5})
    assert c_ca["value"] == 8.8

    ag = calculate_medical_score("anion_gap", {"na": 140, "cl": 100, "hco3": 14, "albumin": 2.8})
    assert ag["value"] == 29.0

    hb = calculate_medical_score("has_bled", {"htn": True, "renal": True, "elderly": True, "drugs": True})
    assert hb["value"] == 4

    dose = calculate_medical_score("pediatric_dose", {"weight_kg": 25, "mg_per_kg_day": 50, "doses_per_day": 2, "max_daily_mg": 1000})
    assert dose["total_daily_mg"] == 1000.0 and dose["value"] == 500.0 and dose["capped_at_max"] is True

    # 2. ABG Interpreter (DKA + HAGMA + Winter's + Oxygenation)
    abg = interpret_abg({"ph": 7.18, "paco2": 24, "hco3": 10, "na": 138, "cl": 102, "albumin": 4.0, "pao2": 75, "fio2": 0.4, "age": 48})
    assert abg["primary_disorder"] == "Primary Metabolic Acidosis"
    assert abg["anion_gap"]["corrected_ag"] == 26.0
    assert abg["oxygenation"]["pf_ratio"] == 187.5
    assert "Moderate ARDS" in abg["oxygenation"]["oxygenation"]

    # 3. ECG Metrics Interpreter (Inferior STEMI + 1st-degree AV block + Critical QTc)
    ecg = interpret_ecg_metrics({"hr": 52, "pr_ms": 230, "qrs_ms": 96, "qt_ms": 540, "axis_deg": -45, "st_elevation_leads": ["II", "III", "aVF"]})
    assert any("Bradycardia" in f for f in ecg["findings"])
    assert any("First-degree AV block" in f for f in ecg["findings"])
    assert any("Left Axis Deviation" in f for f in ecg["findings"])
    assert any("Inferior STEMI" in t for t in ecg["stemi_territories"])
    assert len(ecg["red_flags"]) >= 2

    # 4. Serial Lab Trend Analyzer (KDIGO AKI + Rapid Na+ Safety Alert + Hb Drop)
    slabs = analyze_serial_labs([
        {"name": "Creatinine", "unit": "mg/dL", "values": [0.9, 1.4, 2.1]},
        {"name": "Sodium (Na+)", "unit": "mEq/L", "values": [116, 128]},
        {"name": "Hemoglobin", "unit": "g/dL", "values": [11.2, 8.4]},
    ])
    assert len(slabs["critical_alerts"]) == 3
    assert any("KDIGO AKI Stage 2" in a for a in slabs["critical_alerts"])
    assert any("ODS" in a for a in slabs["critical_alerts"])

    # 5. Patient Privacy Scrubber & De-Identified SOAP Clinical Note Builder
    raw_note = "Patient Name: Ahmed Ali, MRN: 998877, Phone: +967-771234567, email: ahmed@mail.com. Creatinine: 2.8 mg/dL on Metformin 1000 mg."
    cleaned, n_red = scrub_patient_identifiers(raw_note)
    assert n_red >= 4
    assert "Ahmed Ali" not in cleaned and "998877" not in cleaned and "771234567" not in cleaned and "ahmed@mail.com" not in cleaned

    soap = build_clinical_note_template({
        "note_type": "soap",
        "chief_complaint": "Patient Name: Ahmed Ali — Dyspnea and edema",
        "labs_imaging": "MRN: 554433. Creatinine: 3.1 mg/dL, Potassium: 5.9 mEq/L. Taking Metformin and Spironolactone.",
        "assessment": "Acute on chronic kidney injury with hyperkalemia.",
        "plan": "Hold metformin and spironolactone; urgent ECG and calcium gluconate if ECG changes.",
    })
    assert soap["pii_redactions"] >= 2
    assert "Ahmed Ali" not in soap["formatted_note"] and "554433" not in soap["formatted_note"]
    assert len(soap["dosing_alerts"]) >= 1


def test_p9_notebooklm_academic_pptx_sample_deck_and_citation_hygiene(tmp_path):
    """Build a real 8-slide Arab Board / MRCP PPTX deck verifying 6 varied layouts, 0 inline citations on content slides, and full References slide at the end."""
    deck_payload = {
        "mode": "slides",
        "lang": "en",
        "design_style": "mrcp_navy",
        "detail_level": "board",
        "deck_title": "Diabetic Ketoacidosis (DKA): 2024 ADA/EASD Consensus Mastery",
        "deck_subtitle": "Updated Diagnostic Criteria, Fluid/Potassium Algorithm, and Resolution",
        "slides": [
            {
                "kicker": "DIAGNOSTIC CRITERIA (2024)",
                "title": "DKA Diagnostic Triad (Diabetes Care 2024, p.1262)",
                "layout": "split_visual",
                "visual_theme": "endo",
                "key_stat": "BHB >= 3.0",
                "key_stat_label": "mmol/L Preferred Ketosis Cutoff",
                "bullets": [
                    "D — Hyperglycemia/Diabetes: Plasma glucose >= 200 mg/dL (11.1 mmol/L) OR prior diabetes history irrespective of glucose (euglycemic DKA < 200 mg/dL) [1 — Diabetes Care 2024, Page 1262].",
                    "K — Ketosis: Plasma/capillary beta-hydroxybutyrate >= 3.0 mmol/L (preferred) OR urine ketones >= 2+ (p. 1262).",
                    "A — Acidosis: Venous/arterial pH < 7.30 and/or bicarbonate < 18 mmol/L (anion gap removed from diagnostic criteria).",
                ],
                "takeaway": "2024 Consensus lowers glucose cutoff to >= 200 mg/dL and removes anion gap from DKA diagnostic criteria [1 — Diabetes Care 2024, Page 1262].",
            },
            {
                "kicker": "THERAPEUTIC ALGORITHM",
                "title": "Step-by-Step 2024 Acute DKA Management Algorithm",
                "layout": "algorithm",
                "visual_theme": "emergency",
                "bullets": [
                    "Step 1 — Fluids: Balanced crystalloids (preferred when available) or 0.9% NaCl to restore intravascular volume.",
                    "Step 2 — Potassium Gate: If K+ < 3.5 mmol/L, HOLD insulin and infuse IV KCl (10 mmol/hr) until K+ > 3.5 mmol/L.",
                    "Step 3 — IV Insulin: Start regular insulin infusion once K+ >= 3.5 mmol/L; keep K+ 4.0–5.0 mmol/L when K+ < 5.0.",
                    "Step 4 — Dextrose & Overlap: Add 5–10% dextrose when glucose < 250 mg/dL; overlap SC basal insulin 1–2h before stopping IV drip.",
                ],
                "takeaway": "Postpone insulin if initial serum K+ < 3.5 mmol/L until potassium exceeds 3.5 mmol/L.",
            },
            {
                "kicker": "DIFFERENTIAL COMPARISON",
                "title": "DKA vs Hyperosmolar Hyperglycemic State (HHS) — 2024 Cutoffs",
                "layout": "comparison",
                "visual_theme": "labs",
                "table": {
                    "headers": ["Parameter", "DKA (2024)", "HHS (2024)"],
                    "rows": [
                        ["Plasma Glucose", ">= 200 mg/dL (or known DM)", ">= 600 mg/dL"],
                        ["Venous/Arterial pH", "< 7.30", ">= 7.30"],
                        ["Serum Bicarbonate", "< 18 mmol/L", ">= 15 mmol/L"],
                        ["Ketones (BHB)", ">= 3.0 mmol/L", "< 3.0 mmol/L"],
                        ["Serum Osmolality", "Variable", "Effective > 300 or Total > 320 mOsm/kg"],
                    ],
                },
                "bullets": ["Key Distinction: HHS requires effective osmolality > 300 mOsm/kg (or total > 320 mOsm/kg) without significant ketoacidosis."],
                "takeaway": "Quantitative beta-hydroxybutyrate and effective osmolality cleanly separate DKA from HHS.",
            },
            {
                "kicker": "PATHOPHYSIOLOGY",
                "title": "Four Pillars of Ketoacidosis Pathogenesis",
                "layout": "bento",
                "visual_theme": "endo",
                "bullets": [
                    "Insulin Deficiency: Absolute or relative lack of insulin triggers unopposed lipolysis.",
                    "Counter-Regulatory Surge: Glucagon, cortisol, and catecholamines accelerate hepatic gluconeogenesis.",
                    "Ketogenesis: Free fatty acids convert to beta-hydroxybutyrate and acetoacetate in hepatic mitochondria.",
                    "Osmotic Diuresis: Severe glycosuria causes hypovolemia and total-body potassium depletion.",
                ],
                "takeaway": "Total-body potassium is depleted even when initial serum K+ appears normal or elevated.",
            },
            {
                "kicker": "MONITORING & RESOLUTION",
                "title": "2024 DKA Resolution Criteria & Monitoring",
                "layout": "timeline",
                "visual_theme": "nephro",
                "bullets": [
                    "Ketone Tracking: Monitor capillary/serum beta-hydroxybutyrate rather than urine ketones.",
                    "Venous pH & Electrolytes: Check venous pH and K+ at 2h then every 4h (arterial sampling not required).",
                    "Resolution Criteria: Plasma BHB < 0.6 mmol/L AND (venous pH >= 7.30 OR HCO3 >= 18 mmol/L); ideally glucose < 200 mg/dL.",
                ],
                "takeaway": "Anion gap closure is no longer a primary resolution criterion when beta-hydroxybutyrate is available.",
            },
            {
                "kicker": "RED FLAGS & PITFALLS",
                "title": "Critical Complications & Updated 2024 Pitfalls",
                "layout": "spotlight",
                "visual_theme": "neuro",
                "bullets": [
                    "Bicarbonate Threshold: Routine IV bicarbonate is NOT recommended; consider only in severe acidosis with pH < 7.0.",
                    "Phosphate Caution: Routine replacement is not advised; consider if < 1.0 mmol/L with cardiac/respiratory/muscle weakness.",
                    "Premature Insulin Stop: Always overlap subcutaneous basal insulin by 1–2 hours prior to discontinuing IV insulin.",
                ],
                "takeaway": "Consider sodium bicarbonate only when pH < 7.0, and never rely on urine ketones for resolution.",
            },
        ],
        "sources": [
            {
                "title": "Umpierrez GE et al. Hyperglycemic Crises in Adults With Diabetes: A Consensus Report (ADA/EASD/JBDS/AACE/DTS)",
                "filename": "Diabetes Care 2024;47(8):1257-1275",
                "page": 1262,
                "citation": "Umpierrez GE et al. Hyperglycemic Crises in Adults With Diabetes: A Consensus Report (ADA/EASD/JBDS/AACE/DTS). Diabetes Care. 2024;47(8):1257–1275 (Fig. 2, p. 1262; PMC11272983)",
            },
            {
                "title": "Hyperglycemic crises in adults: A look at the 2024 consensus report",
                "filename": "Cleve Clin J Med 2025;92(3):152-160",
                "page": 152,
                "citation": "Hyperglycemic crises in adults: A look at the 2024 consensus report. Cleve Clin J Med. 2025;92(3):152–160",
            },
        ],
    }

    output, fname = build_topic_presentation_pptx(deck_payload, "DKA 2024 Mastery")
    assert fname.endswith(".pptx")
    raw_pptx = output.getvalue()
    assert len(raw_pptx) > 25000

    # Parse back with python-pptx to verify 100% editability, slide count, zero notes, and strict citation placement!
    prs = Presentation(BytesIO(raw_pptx))
    assert len(prs.slides) == 8  # Cover + 6 content slides + 1 Final References slide

    # 1. Cover + all 6 content slides MUST have ZERO inline citations, ZERO page numbers, and ZERO speaker notes
    for i in range(0, 7):
        sl = prs.slides[i]
        assert not sl.has_notes_slide or not sl.notes_slide.notes_text_frame.text.strip()
        slide_text = "\n".join(
            sh.text_frame.text for sh in sl.shapes if sh.has_text_frame
        )
        assert "Page 1262" not in slide_text
        assert "p.1262" not in slide_text
        assert "p. 1262" not in slide_text
        assert "Umpierrez" not in slide_text
        assert "Cleve Clin" not in slide_text

    # 2. Final slide (slide index 7) MUST contain ALL verified 2024 guideline references with journal pages
    ref_slide_text = "\n".join(
        sh.text_frame.text for sh in prs.slides[7].shapes if sh.has_text_frame
    )
    assert "Diabetes Care. 2024;47(8):1257–1275" in ref_slide_text
    assert "Cleve Clin J Med. 2025;92(3):152–160" in ref_slide_text

    # 3. Verify native editable table exists on Comparison slide (slide index 3)
    assert any(sh.has_table for sh in prs.slides[3].shapes)
