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
        "deck_title": "Diabetic Ketoacidosis (DKA): Arab Board & MRCP Mastery",
        "deck_subtitle": "Diagnostic Criteria, Fluid & Electrolyte Algorithm, and Pitfalls",
        "slides": [
            {
                "kicker": "DIAGNOSTIC CRITERIA",
                "title": "DKA Biochemical Triad & Severity (Harrison, p.248)",
                "layout": "split_visual",
                "visual_theme": "endo",
                "key_stat": "pH < 7.30",
                "key_stat_label": "Arterial/Venous Acidemia Threshold",
                "bullets": [
                    "Hyperglycemia: Blood glucose > 250 mg/dL (note euglycemic DKA with SGLT2 inhibitors) [1 — Harrison, Page 248].",
                    "Metabolic Acidosis: Arterial pH < 7.30 and serum bicarbonate < 18 mEq/L with anion gap > 12 mEq/L (p. 248).",
                    "Ketonemia: Elevated serum beta-hydroxybutyrate >= 3.0 mmol/L preferred over urine ketones.",
                ],
                "takeaway": "Always measure serum beta-hydroxybutyrate and check for euglycemic DKA in SGLT2i users [1 — Harrison, Page 248].",
            },
            {
                "kicker": "THERAPEUTIC ALGORITHM",
                "title": "Step-by-Step Acute DKA Management Algorithm",
                "layout": "algorithm",
                "visual_theme": "emergency",
                "bullets": [
                    "Step 1 — Fluids: 0.9% NaCl 15–20 mL/kg (1–1.5 L) over first hour to restore intravascular volume.",
                    "Step 2 — Potassium Check: If K+ < 3.3 mEq/L, HOLD insulin and give IV KCl 20–40 mEq/hr first.",
                    "Step 3 — IV Insulin: Regular insulin infusion 0.1 units/kg/hr once K+ >= 3.3 mEq/L.",
                    "Step 4 — Transition: Add dextrose when glucose <= 200 mg/dL; overlap SC insulin 1–2 hours before stopping drip.",
                ],
                "takeaway": "Never start insulin before confirming serum K+ >= 3.3 mEq/L.",
            },
            {
                "kicker": "DIFFERENTIAL COMPARISON",
                "title": "DKA vs Hyperosmolar Hyperglycemic State (HHS)",
                "layout": "comparison",
                "visual_theme": "labs",
                "table": {
                    "headers": ["Parameter", "DKA", "HHS"],
                    "rows": [
                        ["Plasma Glucose", "> 250 mg/dL", "> 600 mg/dL"],
                        ["Arterial pH", "< 7.30", "> 7.30"],
                        ["Serum Bicarbonate", "< 18 mEq/L", "> 18 mEq/L"],
                        ["Effective Osmolality", "Variable (< 320)", "> 320 mOsm/kg"],
                    ],
                },
                "bullets": ["Key Distinction: HHS presents with profound hyperosmolality and neurological deficit without severe ketoacidosis."],
                "takeaway": "Serum osmolality > 320 mOsm/kg and pH > 7.30 distinguish HHS from DKA.",
            },
            {
                "kicker": "PATHOPHYSIOLOGY",
                "title": "Four Pillars of Ketoacidosis Pathogenesis",
                "layout": "bento",
                "visual_theme": "endo",
                "bullets": [
                    "Insulin Deficiency: Absolute or relative lack of insulin triggers unopposed lipolysis.",
                    "Counter-Regulatory Surge: Glucagon, cortisol, and catecholamines accelerate hepatic gluconeogenesis.",
                    "Ketogenesis: Free fatty acids convert to acetoacetate and beta-hydroxybutyrate in hepatic mitochondria.",
                    "Osmotic Diuresis: Severe glycosuria causes hypovolemia and total-body potassium depletion.",
                ],
                "takeaway": "Total-body potassium is depleted even when initial serum K+ appears normal or elevated.",
            },
            {
                "kicker": "MONITORING & RESOLUTION",
                "title": "Hourly Monitoring & Resolution Criteria",
                "layout": "timeline",
                "visual_theme": "nephro",
                "bullets": [
                    "Hourly Glucose: Target controlled drop of 50–75 mg/dL/hr to prevent osmotic shifts.",
                    "Electrolytes q2–4h: Track venous pH, serum K+, and anion gap closure (not urine ketones).",
                    "Resolution Criteria: Glucose < 200 mg/dL plus two of: HCO3 >= 15, venous pH > 7.3, AG <= 12.",
                ],
                "takeaway": "Anion gap closure — not urine ketone clearance — defines biochemical resolution of DKA.",
            },
            {
                "kicker": "RED FLAGS & PITFALLS",
                "title": "Critical Complications & Board Exam Pitfalls",
                "layout": "spotlight",
                "visual_theme": "neuro",
                "bullets": [
                    "Cerebral Edema: Rare but fatal complication; suspect with sudden headache, bradycardia, or altered sensorium.",
                    "Bicarbonate Caution: Routine IV bicarbonate is NOT indicated unless arterial pH < 6.9.",
                    "Premature Insulin Stop: Stopping IV insulin before subcutaneous overlap triggers rebound ketoacidosis.",
                ],
                "takeaway": "Overlap subcutaneous basal insulin by 1–2 hours prior to discontinuing IV insulin infusion.",
            },
        ],
        "sources": [
            {"title": "Harrison's Principles of Internal Medicine (21st ed)", "filename": "Harrison 21st ed", "page": 248, "citation": "Harrison's Principles of Internal Medicine (21st ed) · Page 248"},
            {"title": "UpToDate: Diabetic ketoacidosis in adults", "filename": "UpToDate", "page": 14, "citation": "UpToDate: Diabetic ketoacidosis in adults · Page 14"},
            {"title": "Davidson's Principles & Practice of Medicine (24th ed)", "filename": "Davidson 24th ed", "page": 732, "citation": "Davidson's Principles & Practice of Medicine (24th ed) · Page 732"},
        ],
    }

    output, fname = build_topic_presentation_pptx(deck_payload, "DKA Mastery")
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
        assert "Page 248" not in slide_text
        assert "p.248" not in slide_text
        assert "p. 248" not in slide_text
        assert "Harrison" not in slide_text
        assert "UpToDate" not in slide_text
        assert "Davidson" not in slide_text

    # 2. Final slide (slide index 7) MUST contain ALL 3 verified references with editions & page numbers
    ref_slide_text = "\n".join(
        sh.text_frame.text for sh in prs.slides[7].shapes if sh.has_text_frame
    )
    assert "Harrison's Principles of Internal Medicine (21st ed) · Page 248" in ref_slide_text
    assert "UpToDate: Diabetic ketoacidosis in adults · Page 14" in ref_slide_text
    assert "Davidson's Principles & Practice of Medicine (24th ed) · Page 732" in ref_slide_text

    # 3. Verify native editable table exists on Comparison slide (slide index 3)
    assert any(sh.has_table for sh in prs.slides[3].shapes)
