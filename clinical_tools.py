"""Deterministic clinical calculators, renal/hepatic drug safety checks,
Board exam medical system auto-classification, and Anki CSV export.

All numeric clinical scores are computed deterministically in Python (never by LLM)
to eliminate mathematical hallucinations.
"""
from __future__ import annotations

import csv
import math
import re
from io import StringIO

MEDICAL_SYSTEMS: list[tuple[str, str]] = [
    ("Cardiology", "القلب والأوعية (Cardiology)"),
    ("Nephrology", "الكلى والمسالك (Nephrology)"),
    ("Hematology", "أمراض الدم (Hematology)"),
    ("Pulmonology", "الصدرية والتنفسية (Pulmonology)"),
    ("Gastroenterology", "الجهاز الهضمي والكبد (GI & Hepatology)"),
    ("Endocrinology", "الغدد الصماء والسكري (Endocrinology)"),
    ("Neurology", "الأعصاب (Neurology)"),
    ("Rheumatology", "الروماتيزم والمناعة (Rheumatology)"),
    ("Infectious Disease", "الأمراض المعدية (Infectious Disease)"),
    ("Dermatology", "الجلدية (Dermatology)"),
    ("Critical Care & Emergency", "العناية المركزة والطوارئ (Critical Care)"),
    ("General Internal Medicine", "الباطنة العامة (General Medicine)"),
]

SYSTEM_ALIASES: dict[str, str] = {
    "cardio": "Cardiology",
    "cardiology": "Cardiology",
    "القلب": "Cardiology",
    "قلب": "Cardiology",
    "nephro": "Nephrology",
    "nephrology": "Nephrology",
    "renal": "Nephrology",
    "كلى": "Nephrology",
    "الكلى": "Nephrology",
    "hemato": "Hematology",
    "hematology": "Hematology",
    "haematology": "Hematology",
    "الدم": "Hematology",
    "دم": "Hematology",
    "pulmo": "Pulmonology",
    "pulmonology": "Pulmonology",
    "respiratory": "Pulmonology",
    "chest": "Pulmonology",
    "صدرية": "Pulmonology",
    "الصدرية": "Pulmonology",
    "gi": "Gastroenterology",
    "gastro": "Gastroenterology",
    "gastroenterology": "Gastroenterology",
    "hepatology": "Gastroenterology",
    "هضمي": "Gastroenterology",
    "الهضمي": "Gastroenterology",
    "endo": "Endocrinology",
    "endocrinology": "Endocrinology",
    "غدد": "Endocrinology",
    "الغدد": "Endocrinology",
    "neuro": "Neurology",
    "neurology": "Neurology",
    "اعصاب": "Neurology",
    "أعصاب": "Neurology",
    "الأعصاب": "Neurology",
    "rheum": "Rheumatology",
    "rheumatology": "Rheumatology",
    "روماتيزم": "Rheumatology",
    "الروماتيزم": "Rheumatology",
    "id": "Infectious Disease",
    "infectious": "Infectious Disease",
    "infectious disease": "Infectious Disease",
    "معدية": "Infectious Disease",
    "المعدية": "Infectious Disease",
    "derm": "Dermatology",
    "dermatology": "Dermatology",
    "جلدية": "Dermatology",
    "الجلدية": "Dermatology",
    "icu": "Critical Care & Emergency",
    "critical care": "Critical Care & Emergency",
    "emergency": "Critical Care & Emergency",
    "طوارئ": "Critical Care & Emergency",
    "عناية": "Critical Care & Emergency",
    "general": "General Internal Medicine",
    "general internal medicine": "General Internal Medicine",
    "باطنة": "General Internal Medicine",
}

_SYSTEM_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Cardiology": (
        "ecg", "ekg", "stemi", "nstemi", "troponin", "myocardial infarction", "heart failure",
        "atrial fibrillation", "afib", "flutter", "bradycardia", "tachycardia", "arrhythmia",
        "murmur", "aortic stenosis", "mitral", "pericarditis", "tamponade", "endocarditis",
        "hypertension", "angina", "ejection fraction", "bnp", "nt-probnp", "statin", "digoxin",
        "قصور القلب", "احتشاء", "الرجفان الأذيني", "ضغط الدم", "تخطيط القلب", "صمام", "التهاب التامور",
    ),
    "Nephrology": (
        "creatinine", "egfr", "aki", "ckd", "glomerulonephritis", "nephrotic", "nephritic",
        "proteinuria", "hematuria", "dialysis", "hyperkalemia", "hyponatremia", "rta",
        "renal tubular", "polycystic kidney", "iga nephropathy", "minimal change", "fsgs",
        "urinalysis", "casts", "potassium", "anion gap", "metabolic acidosis", "الكلى",
        "كرياتينين", "غسيل", "بيلة بروتينية", "بوتاسيوم", "صوديوم",
    ),
    "Hematology": (
        "anemia", "anaemia", "hemoglobin", "haemoglobin", "mcv", "ferritin", "thrombocytopenia",
        "leukemia", "lymphoma", "myeloma", "sickle cell", "thalassemia", "hemolysis", "dic",
        "ttp", "hus", "itp", "warfarin", "heparin", "hit", "coagulopathy", "inr", "aptt",
        "polycythemia", "myelofibrosis", "b12", "folate", "فقر الدم", "الهيموجلوبين",
        "صفائح", "لوكيميا", "ليمفوما", "تخثر", "تلاسيميا", "منجلي",
    ),
    "Pulmonology": (
        "asthma", "copd", "spirometry", "fev1", "fvc", "pneumonia", "pleural effusion",
        "pneumothorax", "pulmonary embolism", "interstitial lung", "sarcoidosis", "bronchiectasis",
        "pulmonary hypertension", "hemoptysis", "tuberculosis", "ards", "sleep apnea",
        "الربو", "انسداد رئوي", "التهاب رئوي", "انصباب جنبي", "استرواح الصدر", "انصمام رئوي",
    ),
    "Gastroenterology": (
        "cirrhosis", "ascites", "hepatitis", "jaundice", "bilirubin", "alt", "ast", "pancreatitis",
        "ulcerative colitis", "crohn", "ibd", "celiac", "gerd", "peptic ulcer", "h. pylori",
        "varices", "encephalopathy", "cholecystitis", "cholangitis", "wilson", "hemochromatosis",
        "تشمع الكبد", "استسقاء", "التهاب الكبد", "يرقان", "بنكرياس", "قولون تقرحي", "كرون", "قرحة",
    ),
    "Endocrinology": (
        "diabetes", "dka", "hhs", "hba1c", "insulin", "hypoglycemia", "thyroid", "tsh",
        "graves", "hashimoto", "hypothyroidism", "hyperthyroidism", "cushing", "addison",
        "pheochromocytoma", "hyperaldosteronism", "acromegaly", "prolactinoma", "hyperparathyroidism",
        "hypercalcemia", "osteoporosis", "siadh", "diabetes insipidus", "السكري", "حماض كيتوني",
        "الغدة الدرقية", "كوشينغ", "أديسون", "كالسيوم", "أنسولين",
    ),
    "Neurology": (
        "stroke", "tia", "seizure", "epilepsy", "meningitis", "encephalitis", "migraine",
        "multiple sclerosis", "myasthenia gravis", "guillain", "parkinson", "dementia",
        "alzheimer", "bell palsy", "cranial nerve", "neuropathy", "subarachnoid", "lumbar puncture",
        "سكتة دماغية", "صرع", "تشنج", "سحايا", "تصلب متعدد", "وهن عضلي", "باركنسون", "صداع نصفي",
    ),
    "Rheumatology": (
        "lupus", "sle", "rheumatoid arthritis", "gout", "pseudogout", "ankylosing spondylitis",
        "vasculitis", "anca", "scleroderma", "systemic sclerosis", "sjogren", "dermatomyositis",
        "polymyositis", "polymyalgia", "giant cell arteritis", "osteoarthritis", "ana", "dsdna",
        "الذئبة", "روماتويد", "نقرس", "التهاب أوعية", "تصلب جهازي", "مفاصل",
    ),
    "Infectious Disease": (
        "sepsis", "hiv", "aids", "malaria", "brucellosis", "typhoid", "dengue", "leishmaniasis",
        "antibiotic", "mrsa", "clostridium", "c. difficile", "candida", "aspergillus", "hsv",
        "cmv", "ebv", "syphilis", "leptospirosis", "rabies", "covid", "إنتان", "ملاريا",
        "بروسيلا", "تيفوئيد", "حمى الضنك", "مضاد حيوي", "إيدز", "درن",
    ),
    "Dermatology": (
        "psoriasis", "eczema", "pemphigus", "bullous pemphigoid", "erythema nodosum",
        "stevens-johnson", "toxic epidermal", "urticaria", "melanoma", "basal cell", "vitiligo",
        "صدفية", "إكزيما", "فقاع", "شرى", "طفح جلدي",
    ),
    "Critical Care & Emergency": (
        "shock", "anaphylaxis", "intubation", "ventilator", "vasopressor", "norepinephrine",
        "overdose", "poisoning", "toxicology", "cpr", "acls", "arrest", "salicylate",
        "organophosphate", "صدمة", "تسمم", "إنعاش", "تنبيب", "عناية مركزة",
    ),
}


def normalize_system_name(raw: str | None) -> str:
    """Normalize an explicit system name or alias to canonical system title."""
    val = (raw or "").strip()
    if not val:
        return ""
    low = val.lower()
    if low in SYSTEM_ALIASES:
        return SYSTEM_ALIASES[low]
    for canon, _ in MEDICAL_SYSTEMS:
        if canon.lower() == low:
            return canon
    return val[:120]


def classify_medical_system(text: str, hint: str = "") -> str:
    """Deterministically classify a Board exam question into one of the 12 medical systems."""
    explicit = normalize_system_name(hint)
    if explicit and explicit.lower() not in {"auto", "all"}:
        return explicit
    hay = (text or "").lower()
    best_sys = "General Internal Medicine"
    best_score = 0
    for sys_name, kws in _SYSTEM_KEYWORDS.items():
        score = 0
        for kw in kws:
            if kw in hay:
                score += 2 if len(kw) >= 6 else 1
        if score > best_score:
            best_score = score
            best_sys = sys_name
    return best_sys


def _f(params: dict, key: str, default: float | None = None) -> float:
    val = params.get(key)
    if val is None or str(val).strip() == "":
        if default is not None:
            return float(default)
        raise ValueError(f"Missing required field: {key}")
    try:
        return float(val)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid numeric value for {key}") from None


def _b(params: dict, key: str) -> bool:
    val = params.get(key)
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in {"1", "true", "yes", "on"}


def calculate_medical_score(calc_id: str, params: dict) -> dict:
    """Compute a deterministic, clinically standard medical score with Arabic & English output."""
    cid = (calc_id or "").strip().lower()

    if cid == "anion_gap":
        na = _f(params, "na")
        cl = _f(params, "cl")
        hco3 = _f(params, "hco3")
        albumin = _f(params, "albumin", 4.0)
        ag = na - (cl + hco3)
        corr_ag = ag + 2.5 * (4.0 - albumin)
        winters_mid = 1.5 * hco3 + 8.0
        winters_lo, winters_hi = winters_mid - 2.0, winters_mid + 2.0
        delta_ratio = None
        if corr_ag > 12 and (24.0 - hco3) > 0:
            delta_ratio = (corr_ag - 12.0) / (24.0 - hco3)
        status_ar = "فجوة أنيونية مرتفعة (HAGMA)" if corr_ag > 12 else "فجوة أنيونية طبيعية (NAGMA / طبيعي)"
        status_en = "High Anion Gap Metabolic Acidosis (HAGMA)" if corr_ag > 12 else "Normal Anion Gap (<= 12 mEq/L)"
        details_ar = f"AG = {ag:.1f} | AG المصحّح للألبومين = {corr_ag:.1f} mEq/L | معادلة Winter المتوقعة لـ PaCO2 = {winters_lo:.1f}–{winters_hi:.1f} mmHg"
        details_en = f"AG = {ag:.1f} | Albumin-corrected AG = {corr_ag:.1f} mEq/L | Winter's expected PaCO2 = {winters_lo:.1f}–{winters_hi:.1f} mmHg"
        if delta_ratio is not None:
            details_ar += f" | Delta Ratio = {delta_ratio:.2f}"
            details_en += f" | Delta Ratio = {delta_ratio:.2f}"
        return {
            "id": cid,
            "value": round(corr_ag, 1),
            "unit": "mEq/L (Corrected AG)",
            "interpretation_ar": f"{status_ar} — {details_ar}",
            "interpretation_en": f"{status_en} — {details_en}",
            "summary_note": f"Corrected Anion Gap: {corr_ag:.1f} mEq/L (raw {ag:.1f}); Winter's expected PaCO2: {winters_lo:.1f}-{winters_hi:.1f} mmHg.",
        }

    if cid == "corrected_calcium":
        ca = _f(params, "calcium")
        alb = _f(params, "albumin")
        corr = ca + 0.8 * (4.0 - alb)
        cat_ar = "فرط كالسيوم الدم" if corr > 10.5 else ("نقص كالسيوم الدم" if corr < 8.5 else "ضمن النطاق الطبيعي (8.5–10.5 mg/dL)")
        cat_en = "Hypercalcemia" if corr > 10.5 else ("Hypocalcemia" if corr < 8.5 else "Normal range (8.5–10.5 mg/dL)")
        return {
            "id": cid,
            "value": round(corr, 2),
            "unit": "mg/dL",
            "interpretation_ar": f"الكالسيوم المصحّح = {corr:.2f} mg/dL ({cat_ar})",
            "interpretation_en": f"Corrected Calcium = {corr:.2f} mg/dL ({cat_en})",
            "summary_note": f"Corrected Calcium: {corr:.2f} mg/dL (Total Ca {ca:.2f}, Albumin {alb:.2f} g/dL).",
        }

    if cid == "corrected_sodium":
        na = _f(params, "na")
        gluc = _f(params, "glucose")
        corr16 = na + 1.6 * max(0.0, (gluc - 100.0) / 100.0)
        corr24 = na + 2.4 * max(0.0, (gluc - 100.0) / 100.0)
        return {
            "id": cid,
            "value": round(corr16, 1),
            "unit": "mEq/L",
            "interpretation_ar": f"الصوديوم المصحّح (معامل Katz 1.6) = {corr16:.1f} mEq/L · وعند سكر >400 mg/dL (معامل 2.4) = {corr24:.1f} mEq/L",
            "interpretation_en": f"Corrected Na (Katz 1.6) = {corr16:.1f} mEq/L · For Glucose >400 mg/dL (2.4 factor) = {corr24:.1f} mEq/L",
            "summary_note": f"Corrected Na: {corr16:.1f} mEq/L (measured Na {na:.1f}, Glucose {gluc:.0f} mg/dL).",
        }

    if cid == "egfr":
        scr = _f(params, "creatinine")
        age = _f(params, "age")
        sex = str(params.get("sex") or "male").strip().lower()
        if scr <= 0 or age <= 0:
            raise ValueError("Creatinine and age must be positive")
        female = sex in {"female", "f", "انثى", "أنثى"}
        kappa = 0.7 if female else 0.9
        alpha = -0.241 if female else -0.302
        ratio = scr / kappa
        egfr = 142.0 * (min(ratio, 1.0) ** alpha) * (max(ratio, 1.0) ** -1.200) * (0.9938 ** age) * (1.012 if female else 1.0)
        if egfr >= 90:
            stage = "G1 (طبيعي أو مرتفع / Normal)"
        elif egfr >= 60:
            stage = "G2 (انخفاض طفيف / Mildly decreased)"
        elif egfr >= 45:
            stage = "G3a (انخفاض خفيف-متوسط / Mild-Moderate)"
        elif egfr >= 30:
            stage = "G3b (انخفاض متوسط-شديد / Moderate-Severe)"
        elif egfr >= 15:
            stage = "G4 (انخفاض شديد / Severely decreased)"
        else:
            stage = "G5 (فشل كلوي / Kidney failure)"
        return {
            "id": cid,
            "value": round(egfr, 1),
            "unit": "mL/min/1.73m²",
            "interpretation_ar": f"eGFR (CKD-EPI 2021) = {egfr:.1f} mL/min/1.73m² · المرحلة: {stage}",
            "interpretation_en": f"eGFR (CKD-EPI 2021) = {egfr:.1f} mL/min/1.73m² · KDIGO Stage: {stage}",
            "summary_note": f"eGFR (CKD-EPI 2021): {egfr:.1f} mL/min/1.73m² ({stage.split(' ')[0]}).",
        }

    if cid == "cha2ds2_vasc":
        score = (
            (1 if _b(params, "chf") else 0)
            + (1 if _b(params, "htn") else 0)
            + (2 if _b(params, "age75") else (1 if _b(params, "age65") else 0))
            + (1 if _b(params, "dm") else 0)
            + (2 if _b(params, "stroke") else 0)
            + (1 if _b(params, "vascular") else 0)
            + (1 if _b(params, "female") else 0)
        )
        female = _b(params, "female")
        if (not female and score >= 2) or (female and score >= 3):
            rec_ar = "يُوصى بمضاد تخثر فموي (DOAC خط أول ما لم يوجد مانع)."
            rec_en = "Oral anticoagulation recommended (DOAC preferred unless contraindicated)."
        elif (not female and score == 1) or (female and score == 2):
            rec_ar = "يُنظر في مضاد تخثر فموي حسب تقييم خطر النزف وتفضيل المريض."
            rec_en = "Consider oral anticoagulation weighing bleeding risk."
        else:
            rec_ar = "خطر منخفض جداً — لا حاجة لمضاد تخثر."
            rec_en = "Low stroke risk — no anticoagulation recommended."
        return {
            "id": cid,
            "value": score,
            "unit": "/ 9",
            "interpretation_ar": f"مجموع CHA2DS2-VASc = {score} — {rec_ar}",
            "interpretation_en": f"CHA2DS2-VASc Score = {score} — {rec_en}",
            "summary_note": f"CHA2DS2-VASc Score: {score}/9.",
        }

    if cid == "wells_pe":
        score = (
            (3.0 if _b(params, "dvt_signs") else 0.0)
            + (3.0 if _b(params, "pe_likely") else 0.0)
            + (1.5 if _b(params, "hr_gt_100") else 0.0)
            + (1.5 if _b(params, "immob_surg") else 0.0)
            + (1.5 if _b(params, "prev_vte") else 0.0)
            + (1.0 if _b(params, "hemoptysis") else 0.0)
            + (1.0 if _b(params, "malignancy") else 0.0)
        )
        likely = score > 4.0
        rec_ar = "PE محتمل (>4) — يُنصح بإجراء CTPA مباشرةً (أو منع تخثر تجريبي إذا تأخر التصوير)." if likely else "PE غير محتمل (≤4) — ابدأ بفحص D-dimer عالي الحساسية للاستبعاد."
        rec_en = "PE Likely (>4) — proceed directly to CTPA." if likely else "PE Unlikely (<=4) — check high-sensitivity D-dimer to rule out."
        return {
            "id": cid,
            "value": round(score, 1),
            "unit": "pts",
            "interpretation_ar": f"Wells PE = {score:.1f} — {rec_ar}",
            "interpretation_en": f"Wells PE = {score:.1f} — {rec_en}",
            "summary_note": f"Wells PE Score: {score:.1f} ({'PE Likely' if likely else 'PE Unlikely'}).",
        }

    if cid == "curb65":
        score = sum(1 for k in ("confusion", "bun_gt_19", "rr_ge_30", "low_bp", "age_ge_65") if _b(params, k))
        if score <= 1:
            disp_ar, disp_en = "خطر منخفض — يمكن العلاج في العيادة الخارجية (ما لم توجد موانع).", "Low risk — consider outpatient management."
        elif score == 2:
            disp_ar, disp_en = "خطر متوسط — يُنصح بالتنويم في القسم الداخلي.", "Moderate risk — consider inpatient ward admission."
        else:
            disp_ar, disp_en = "خطر مرتفع (التهاب رئوي شديد) — تنويم فوري وتقييم الحاجة للعناية المركزة (ICU).", "High risk (severe CAP) — urgent hospitalization and ICU evaluation."
        return {
            "id": cid,
            "value": score,
            "unit": "/ 5",
            "interpretation_ar": f"CURB-65 = {score}/5 — {disp_ar}",
            "interpretation_en": f"CURB-65 = {score}/5 — {disp_en}",
            "summary_note": f"CURB-65 Score: {score}/5.",
        }

    if cid == "meld_na":
        bili = max(1.0, _f(params, "bilirubin"))
        inr = max(1.0, _f(params, "inr"))
        cr = max(1.0, min(4.0, _f(params, "creatinine")))
        if _b(params, "dialysis"):
            cr = 4.0
        na = max(125.0, min(137.0, _f(params, "na", 137.0)))
        meld = 3.78 * math.log(bili) + 11.2 * math.log(inr) + 9.57 * math.log(cr) + 6.43
        meld_round = max(6, min(40, round(meld)))
        meld_na = meld_round
        if meld_round > 11:
            meld_na = max(6, min(40, round(meld_round + 1.32 * (137.0 - na) - (0.033 * meld_round * (137.0 - na)))))
        return {
            "id": cid,
            "value": meld_na,
            "unit": "pts",
            "interpretation_ar": f"MELD-Na = {meld_na} (MELD الأساسي = {meld_round}) — يُستخدم لتقييم شدة تشمع الكبد وأولوية الزراعة.",
            "interpretation_en": f"MELD-Na = {meld_na} (Original MELD = {meld_round}) — assesses 90-day mortality risk in cirrhosis.",
            "summary_note": f"MELD-Na Score: {meld_na} (MELD {meld_round}).",
        }

    if cid == "qtc":
        qt = _f(params, "qt_ms")
        hr = _f(params, "hr")
        if qt <= 0 or hr <= 0:
            raise ValueError("qt_ms and hr must be positive.")
        rr = 60.0 / hr
        bazett = round(qt / math.sqrt(rr), 1)
        frid = round(qt / (rr ** (1.0 / 3.0)), 1)
        prolonged = bazett >= 470 if str(params.get("sex") or "").lower().startswith("f") else bazett >= 450
        sev = bazett >= 500
        status_en = "CRITICAL QTc >= 500 ms (high Torsades de Pointes risk — check K+/Mg2+, stop QT-prolonging drugs)." if sev else ("Prolonged QTc." if prolonged else "Normal QTc.")
        status_ar = "حرج: تطاول QTc >= 500 ms (خطر مرتفع لـ Torsades de Pointes — راجع البوتاسيوم والمغنيسيوم والأدوية)." if sev else ("تطاول في QTc." if prolonged else "QTc ضمن الطبيعي.")
        return {
            "id": cid,
            "value": bazett,
            "unit": "ms",
            "fridericia_ms": frid,
            "interpretation_ar": f"QTc (Bazett) = {bazett} ms · (Fridericia) = {frid} ms — {status_ar}",
            "interpretation_en": f"QTc (Bazett) = {bazett} ms · (Fridericia) = {frid} ms — {status_en}",
            "summary_note": f"QTc Bazett {bazett} ms (Fridericia {frid} ms).",
        }

    if cid == "has_bled":
        score = sum(1 for k in ("htn", "renal", "liver", "stroke", "bleeding", "labile_inr", "elderly", "drugs", "alcohol") if _b(params, k))
        hi = score >= 3
        return {
            "id": cid,
            "value": score,
            "unit": "/ 9",
            "interpretation_ar": f"HAS-BLED = {score}/9 — {'خطر نزيف مرتفع (>=3): عالج عوامل الخطر القابلة للتعديل وراقب عن كثب (لا يُعد مانعاً مطلقاً لمضادات التخثر).' if hi else 'خطر نزيف منخفض-متوسط.'}",
            "interpretation_en": f"HAS-BLED = {score}/9 — {'High bleeding risk (>=3): address modifiable risk factors and monitor closely (not an absolute contraindication to anticoagulation).' if hi else 'Low-to-moderate bleeding risk.'}",
            "summary_note": f"HAS-BLED {score}/9.",
        }

    if cid == "pediatric_dose":
        wt = _f(params, "weight_kg")
        mg_kg_day = _f(params, "mg_per_kg_day")
        doses_day = max(1, int(_f(params, "doses_per_day", 1)))
        max_day = _f(params, "max_daily_mg", 0.0)
        if wt <= 0 or mg_kg_day <= 0:
            raise ValueError("weight_kg and mg_per_kg_day must be positive.")
        total_day = round(wt * mg_kg_day, 2)
        capped = False
        if max_day > 0 and total_day > max_day:
            total_day = round(max_day, 2)
            capped = True
        per_dose = round(total_day / doses_day, 2)
        return {
            "id": cid,
            "value": per_dose,
            "unit": "mg/dose",
            "total_daily_mg": total_day,
            "capped_at_max": capped,
            "interpretation_ar": f"الجرعة المحسوبة = {per_dose} mg لكل جرعة ({doses_day} مرات/يوم · الإجمالي {total_day} mg/يوم{' — تم تطبيق الحد الأقصى' if capped else ''}).",
            "interpretation_en": f"Calculated dose = {per_dose} mg/dose ({doses_day}x/day · Total {total_day} mg/day{' — capped at max daily dose' if capped else ''}).",
            "summary_note": f"Dose {per_dose} mg x{doses_day}/day ({total_day} mg/day).",
        }

    raise ValueError(f"Unknown calculator: {calc_id}")


def check_renal_hepatic_dosing(combined_text: str) -> list[dict]:
    """Scan clinical notes + lab OCR text for renal/hepatic impairment paired with high-risk drugs."""
    text = (combined_text or "").lower()
    if not text.strip():
        return []

    # Extract key numeric markers conservatively
    cr_vals = [float(m) for m in re.findall(r"(?:creatinine|cr|scr|الكرياتينين)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)]
    egfr_vals = [float(m) for m in re.findall(r"(?:egfr|gfr)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)]
    k_vals = [float(m) for m in re.findall(r"(?:\bk\+|(?:\bk\b)|potassium|البوتاسيوم)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)]
    alt_vals = [float(m) for m in re.findall(r"(?:alt|sgpt|ast|sgot)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)]
    bili_vals = [float(m) for m in re.findall(r"(?:bilirubin|t\.?\s*bili|البيليروبين)\s*[:=]?\s*(\d+(?:\.\d+)?)", text)]

    max_cr = max(cr_vals) if cr_vals else None
    min_egfr = min(egfr_vals) if egfr_vals else None
    max_k = max(k_vals) if k_vals else None
    max_trans = max(alt_vals) if alt_vals else None
    max_bili = max(bili_vals) if bili_vals else None

    renal_impaired = (
        (max_cr is not None and max_cr >= 1.5)
        or (min_egfr is not None and min_egfr < 45)
        or any(k in text for k in ("aki", "acute kidney injury", "ckd", "renal failure", "قصور كلوي", "إصابة كلى"))
    )
    hyper_k = (max_k is not None and max_k >= 5.3) or "hyperkalemia" in text or "فرط البوتاسيوم" in text
    hepatic_impaired = (
        (max_trans is not None and max_trans >= 120)
        or (max_bili is not None and max_bili >= 2.5)
        or any(k in text for k in ("cirrhosis", "liver failure", "acute hepatitis", "تشمع الكبد", "فشل كبدي"))
    )

    alerts: list[dict] = []

    def _has_any(terms: tuple[str, ...]) -> bool:
        return any(t in text for t in terms)

    if renal_impaired:
        if _has_any(("metformin", "glucophage", "ميتفورمين")):
            alerts.append({
                "drug": "Metformin",
                "severity": "HIGH",
                "message_ar": "تنبيه كلوي: أوقف Metformin مؤقتاً في AKI أو عند eGFR < 30 mL/min لتجنب الحماض اللاكتيكي (Lactic Acidosis)، وقلّل الجرعة عند eGFR 30–45.",
                "message_en": "Renal Alert: Hold Metformin in AKI or eGFR < 30 mL/min (lactic acidosis risk); review dose if eGFR 30–45.",
            })
        if _has_any(("nsaid", "ibuprofen", "diclofenac", "naproxen", "ketorolac", "meloxicam", "voltaren", "بروفين", "فولتارين")):
            alerts.append({
                "drug": "NSAIDs",
                "severity": "HIGH",
                "message_ar": "تنبيه كلوي: تجنّب مضادات الالتهاب غير الستيرويدية (NSAIDs) مع قصور الكلى أو AKI لأنها تفاقم نقص تروية الكلى وارتفاع البوتاسيوم.",
                "message_en": "Renal Alert: Avoid NSAIDs in AKI/CKD due to afferent arteriolar vasoconstriction and worsening renal function.",
            })
        if _has_any(("enoxaparin", "clexane", "dabigatran", "rivaroxaban", "كليكسان")):
            alerts.append({
                "drug": "LMWH / DOAC",
                "severity": "MEDIUM",
                "message_ar": "تنبيه كلوي: يتطلب Enoxaparin وDOACs تعديل الجرعة أو استبدالاً بـ UFH عند CrCl < 30 mL/min لتفادي النزف التراكمي.",
                "message_en": "Renal Alert: Adjust dose of Enoxaparin/DOACs or switch to UFH if CrCl < 30 mL/min.",
            })
        if _has_any(("gentamicin", "amikacin", "vancomycin", "nitrofurantoin", "digoxin", "lithium", "فانكومايسين", "ديجوكسين")):
            alerts.append({
                "drug": "Renally Cleared Narrow-TI Agent",
                "severity": "HIGH",
                "message_ar": "تنبيه كلوي: الدواء يُطرح كلوياً وله نافذة علاجية ضيقة (Aminoglycosides/Vancomycin/Digoxin/Lithium) — يلزم تعديل الجرعة ومتابعة المستويات الدوائية (TDM).",
                "message_en": "Renal Alert: Narrow therapeutic index renally cleared agent detected — adjust dosing and monitor drug levels.",
            })

    if hyper_k or renal_impaired:
        if _has_any(("spironolactone", "eplerenone", "lisinopril", "enalapril", "ramipril", "captopril", "losartan", "valsartan", "acei", "arb", "سبيرونولاكتون")):
            if hyper_k:
                alerts.append({
                    "drug": "ACEi / ARB / Spironolactone",
                    "severity": "HIGH",
                    "message_ar": "تنبيه بوتاسيوم/كلى: ارتفاع البوتاسيوم مع ACEi/ARB أو Spironolactone — راجع الإيقاف المؤقت وفحص ECG والبوتاسيوم.",
                    "message_en": "Potassium/Renal Alert: Hyperkalemia with RAAS blocker or MRA — consider holding and checking ECG/K+.",
                })

    if hepatic_impaired:
        if _has_any(("paracetamol", "acetaminophen", "panadol", "باراسيتامول", "بنادول")):
            alerts.append({
                "drug": "Acetaminophen / Paracetamol",
                "severity": "MEDIUM",
                "message_ar": "تنبيه كبدي: في أمراض الكبد المزمنة/التشمع يجب عدم تجاوز 2 جم/يوم وتجنّبه في القصور الكبدي الحاد.",
                "message_en": "Hepatic Alert: Limit acetaminophen to <= 2 g/day in cirrhosis and avoid in acute liver failure.",
            })
        if _has_any(("methotrexate", "isoniazid", "valproate", "statin", "atorvastatin", "simvastatin", "ميثوتريكسات")):
            alerts.append({
                "drug": "Hepatotoxic / Hepatically Cleared Drug",
                "severity": "HIGH",
                "message_ar": "تنبيه كبدي: وُجد دواء قد يسبب سمية كبدية مع ارتفاع إنزيمات الكبد أو التشمع — راجع الإيقاف أو تعديل الجرعة.",
                "message_en": "Hepatic Alert: Potentially hepatotoxic medication detected alongside hepatic impairment — review urgently.",
            })

    return alerts


def build_anki_csv(mcqs: list[dict]) -> str:
    """Export generated Board MCQs or review items as Anki-importable UTF-8 CSV (Front, Back, Tags)."""
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Front", "Back", "Tags"])
    for item in mcqs:
        stem = str(item.get("stem") or "").strip()
        choices = item.get("choices") or []
        opts_text = "\n".join(f"{chr(65 + i)}. {str(c).strip()}" for i, c in enumerate(choices))
        front = f"{stem}\n\n{opts_text}".strip()
        ans_idx = item.get("correct")
        ans_letter = chr(65 + ans_idx) if isinstance(ans_idx, int) and 0 <= ans_idx < len(choices) else "?"
        ans_text = choices[ans_idx] if isinstance(ans_idx, int) and 0 <= ans_idx < len(choices) else ""
        exp = str(item.get("explanation") or item.get("note") or "").strip()
        cite = str(item.get("citation") or "").strip()
        quote = str(item.get("quote") or "").strip()
        back_parts = [f"Answer: {ans_letter}. {ans_text}".strip()]
        if exp:
            back_parts.append(exp)
        if cite:
            back_parts.append(f"Source: {cite}")
        if quote:
            back_parts.append(f"Quote: \"{quote}\"")
        tag = re.sub(r"\s+", "_", str(item.get("system") or item.get("topic") or "MedReferenceAI")).strip("_")
        writer.writerow([front, "\n\n".join(back_parts), f"MedReferenceAI {tag}".strip()])
    return "\ufeff" + buf.getvalue()


# =============================================================================
# Phase 9: Deterministic ABG/ECG Interpreters, Serial Lab Analyzer,
# Structured Clinical Notes & Patient Privacy Scrubber (0 AI calls)
# =============================================================================

_PII_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED-EMAIL]"),
    (re.compile(r"(?:\+?\d{1,3}[\s\-]?)?(?:\(?\d{2,4}\)?[\s\-]?)\d{3,4}[\s\-]?\d{3,4}\b"), "[REDACTED-PHONE]"),
    (re.compile(r"\b(?:MRN|ID|SSN|National\s*ID|File\s*No|رقم\s*الملف|رقم\s*الهوية)\s*[:#\-]?\s*[A-Za-z0-9\-]{4,20}\b", re.IGNORECASE), "[REDACTED-ID]"),
    (re.compile(r"\b(?:Patient\s*Name|Name|اسم\s*المريض)\s*[:\-]\s*[^\n,;]{2,60}", re.IGNORECASE), "[REDACTED-NAME]"),
)


def scrub_patient_identifiers(text: str) -> tuple[str, int]:
    """Remove direct patient identifiers (name, MRN, phone, email) before processing or display."""
    cleaned = str(text or "")
    redactions = 0
    for pat, repl in _PII_PATTERNS:
        cleaned, n = pat.subn(repl, cleaned)
        redactions += n
    return cleaned, redactions


def interpret_abg(params: dict) -> dict:
    """100% deterministic Arab Board / MRCP ABG interpreter (Winter's formula, AG, Delta-Delta, A-a, P/F)."""
    ph = _f(params, "ph")
    paco2 = _f(params, "paco2")
    hco3 = _f(params, "hco3")
    if not (6.5 <= ph <= 8.0 and 5.0 <= paco2 <= 180.0 and 2.0 <= hco3 <= 70.0):
        raise ValueError("ABG values out of physiological range (pH 6.5-8.0, PaCO2 5-180, HCO3 2-70).")

    findings: list[str] = []
    primary = "Normal acid-base balance"
    if ph < 7.35:
        if hco3 < 22:
            primary = "Primary Metabolic Acidosis"
            winters_lo = round(1.5 * hco3 + 8 - 2, 1)
            winters_hi = round(1.5 * hco3 + 8 + 2, 1)
            findings.append(f"Winter's expected PaCO2 = {winters_lo}–{winters_hi} mmHg (measured {paco2} mmHg).")
            if paco2 > winters_hi:
                findings.append("Concomitant Respiratory Acidosis (PaCO2 higher than expected by Winter's formula).")
            elif paco2 < winters_lo:
                findings.append("Concomitant Respiratory Alkalosis (PaCO2 lower than expected by Winter's formula).")
            else:
                findings.append("Appropriate respiratory compensation.")
        elif paco2 > 45:
            primary = "Primary Respiratory Acidosis"
            acute_hco3 = round(24 + 0.1 * (paco2 - 40), 1)
            chronic_hco3 = round(24 + 0.35 * (paco2 - 40), 1)
            findings.append(f"Expected HCO3: Acute ~{acute_hco3} mEq/L, Chronic ~{chronic_hco3} mEq/L (measured {hco3}).")
        else:
            primary = "Acidemia (check mixed disorder)"
    elif ph > 7.45:
        if hco3 > 26:
            primary = "Primary Metabolic Alkalosis"
            exp_paco2 = round(40 + 0.7 * (hco3 - 24), 1)
            findings.append(f"Expected PaCO2 ~{exp_paco2} ± 5 mmHg (measured {paco2} mmHg).")
        elif paco2 < 35:
            primary = "Primary Respiratory Alkalosis"
            acute_hco3 = round(24 - 0.2 * (40 - paco2), 1)
            chronic_hco3 = round(24 - 0.45 * (40 - paco2), 1)
            findings.append(f"Expected HCO3: Acute ~{acute_hco3} mEq/L, Chronic ~{chronic_hco3} mEq/L (measured {hco3}).")
        else:
            primary = "Alkalemia (check mixed disorder)"
    else:
        if paco2 > 45 or paco2 < 35 or hco3 < 22 or hco3 > 26:
            primary = "Normal pH with possible mixed or fully compensated acid-base disorder"

    ag_info = None
    if params.get("na") is not None and params.get("cl") is not None:
        na = _f(params, "na")
        cl = _f(params, "cl")
        alb = _f(params, "albumin", 4.0)
        ag = round(na - (cl + hco3), 1)
        ag_corr = round(ag + 2.5 * (4.0 - alb), 1)
        delta_gap = round(ag_corr - 12.0, 1)
        delta_hco3 = round(24.0 - hco3, 1)
        ratio = round(delta_gap / delta_hco3, 2) if abs(delta_hco3) >= 0.5 else None
        ag_info = {"raw_ag": ag, "corrected_ag": ag_corr, "delta_ratio": ratio}
        if ag_corr > 12.0:
            findings.append(f"High Anion Gap Metabolic Acidosis (Corrected AG = {ag_corr} mEq/L; consider MUDPILES/GOLDMARK: DKA, lactic acidosis, uremia, toxins).")
            if ratio is not None:
                if ratio < 0.8:
                    findings.append(f"Delta ratio = {ratio} (<0.8): Combined HAGMA + Non-Anion Gap Metabolic Acidosis (NAGMA).")
                elif ratio > 2.0:
                    findings.append(f"Delta ratio = {ratio} (>2.0): Combined HAGMA + Metabolic Alkalosis or chronic respiratory acidosis.")
                else:
                    findings.append(f"Delta ratio = {ratio} (0.8–2.0): Pure High Anion Gap Metabolic Acidosis.")
        elif hco3 < 22:
            findings.append(f"Normal Anion Gap (Hyperchloremic) Metabolic Acidosis (Corrected AG = {ag_corr} mEq/L; consider diarrhea, RTA).")

    oxy_info = None
    if params.get("pao2") is not None:
        pao2 = _f(params, "pao2")
        fio2 = max(0.21, min(1.0, _f(params, "fio2", 0.21)))
        pf = round(pao2 / fio2, 1)
        pao2_alv = fio2 * (760.0 - 47.0) - (paco2 / 0.8)
        aa_grad = round(max(0.0, pao2_alv - pao2), 1)
        age = _f(params, "age", 40.0)
        expected_aa = round((age / 4.0) + 4.0, 1)
        ards = "Severe ARDS (P/F <= 100)" if pf <= 100 else ("Moderate ARDS (P/F 101-200)" if pf <= 200 else ("Mild ARDS / Hypoxemia (P/F 201-300)" if pf <= 300 else "Normal oxygenation (P/F > 300)"))
        oxy_info = {"pf_ratio": pf, "aa_gradient": aa_grad, "expected_aa_max": expected_aa, "oxygenation": ards}
        findings.append(f"Oxygenation: P/F = {pf} ({ards}); A-a gradient = {aa_grad} mmHg (expected <= {expected_aa} mmHg).")

    return {
        "engine": "deterministic_abg",
        "primary_disorder": primary,
        "inputs": {"ph": ph, "paco2": paco2, "hco3": hco3},
        "anion_gap": ag_info,
        "oxygenation": oxy_info,
        "findings": findings,
    }


def interpret_ecg_metrics(params: dict) -> dict:
    """100% deterministic ECG interval, rhythm, axis & STEMI territory interpreter (0 AI calls)."""
    hr = _f(params, "hr")
    pr = _f(params, "pr_ms", 160.0)
    qrs = _f(params, "qrs_ms", 90.0)
    qt = _f(params, "qt_ms", 400.0)
    if hr <= 0 or qt <= 0:
        raise ValueError("hr and qt_ms must be positive.")

    rr = 60.0 / hr
    qtc_bazett = round(qt / math.sqrt(rr), 1)
    qtc_frid = round(qt / (rr ** (1.0 / 3.0)), 1)
    regular = params.get("rhythm_regular", True) is not False
    p_present = params.get("p_waves_present", True) is not False

    findings: list[str] = []
    red_flags: list[str] = []

    if hr < 60:
        findings.append(f"Bradycardia (HR {int(hr)} bpm).")
    elif hr > 100:
        findings.append(f"Tachycardia (HR {int(hr)} bpm).")
    else:
        findings.append(f"Normal ventricular rate ({int(hr)} bpm).")

    if not regular and not p_present:
        findings.append("Irregularly irregular rhythm without distinct P waves — strongly suggestive of Atrial Fibrillation.")
    elif not regular:
        findings.append("Irregular rhythm — evaluate for AF, atrial flutter with variable block, MAT, or ectopy.")

    if pr > 200:
        findings.append(f"Prolonged PR interval ({int(pr)} ms > 200 ms) — First-degree AV block (or higher-grade AV block if dropped beats).")
    elif pr < 120 and p_present:
        findings.append(f"Short PR interval ({int(pr)} ms < 120 ms) — evaluate for pre-excitation (WPW; look for delta wave).")

    if qrs >= 120:
        findings.append(f"Wide QRS complex ({int(qrs)} ms >= 120 ms) — evaluate for RBBB/LBBB, ventricular rhythm, hyperkalemia, or Na+-channel blockade.")
        if hr > 120:
            red_flags.append("Wide-complex tachycardia: treat as Ventricular Tachycardia until proven otherwise.")

    if qtc_bazett >= 500:
        red_flags.append(f"CRITICAL QTc prolongation ({qtc_bazett} ms >= 500 ms) — high risk of Torsades de Pointes.")
    elif qtc_bazett >= 460:
        findings.append(f"Borderline/Prolonged QTc ({qtc_bazett} ms Bazett / {qtc_frid} ms Fridericia).")

    axis = params.get("axis_deg")
    if axis is not None:
        ax = float(axis)
        if -30 <= ax <= 90:
            findings.append(f"Normal QRS axis ({int(ax)}°).")
        elif ax < -30 and ax >= -90:
            findings.append(f"Left Axis Deviation ({int(ax)}°) — consider LAFB, LVH, or inferior MI.")
        elif ax > 90 and ax <= 180:
            findings.append(f"Right Axis Deviation ({int(ax)}°) — consider RVH, PE, LPFB, or lateral MI.")
        else:
            findings.append(f"Extreme Axis Deviation ({int(ax)}°) — strongly favors VT if wide QRS.")

    raw_ste = params.get("st_elevation_leads") or []
    if isinstance(raw_ste, str):
        raw_ste = [x.strip() for x in re.split(r"[,;\s]+", raw_ste) if x.strip()]
    ste_set = {str(x).upper() for x in raw_ste}
    territories: list[str] = []
    if {"II", "III", "AVF"} & ste_set:
        territories.append("Inferior STEMI (RCA / LCx — check right-sided V4R for RV infarction)")
    if {"V1", "V2", "V3", "V4"} & ste_set:
        territories.append("Anterior/Anteroseptal STEMI (LAD)")
    if {"I", "AVL", "V5", "V6"} & ste_set:
        territories.append("Lateral STEMI (LCx / Diagonal LAD)")
    if territories:
        red_flags.append("ST-Elevation detected: " + "; ".join(territories) + " — urgent reperfusion pathway.")

    return {
        "engine": "deterministic_ecg",
        "qtc_bazett_ms": qtc_bazett,
        "qtc_fridericia_ms": qtc_frid,
        "findings": findings,
        "red_flags": red_flags,
        "stemi_territories": territories,
    }


def analyze_serial_labs(series: list[dict]) -> dict:
    """100% deterministic serial laboratory trend analyzer (KDIGO AKI, Hb drop, Na+ correction guard, critical alerts)."""
    if not isinstance(series, list) or not series:
        raise ValueError("Provide a non-empty list of serial lab entries: [{'name','values':[...],'unit'}].")
    results: list[dict] = []
    critical_alerts: list[str] = []
    for item in series[:30]:
        name = str(item.get("name") or "").strip()
        unit = str(item.get("unit") or "").strip()
        vals = [float(v) for v in (item.get("values") or []) if v is not None]
        if not name or not vals:
            continue
        first, last = vals[0], vals[-1]
        delta = round(last - first, 3)
        pct = round((delta / abs(first)) * 100.0, 1) if first != 0 else 0.0
        trend = "rising" if delta > 0 else ("falling" if delta < 0 else "stable")
        low = name.lower()
        note = ""
        if any(k in low for k in ("creatinine", "scr", "cr")) and len(vals) >= 2:
            ratio = last / max(0.1, first)
            if delta >= 0.3 or ratio >= 1.5:
                stage = 3 if (ratio >= 3.0 or last >= 4.0) else (2 if ratio >= 2.0 else 1)
                note = f"KDIGO AKI Stage {stage} criteria met (Cr {first} -> {last}, +{delta})."
                critical_alerts.append(note)
        elif any(k in low for k in ("potassium", "k+")) and (last >= 6.0 or last <= 2.8):
            note = f"CRITICAL Potassium ({last} {unit}) — urgent ECG and stabilization."
            critical_alerts.append(note)
        elif any(k in low for k in ("sodium", "na+")) and len(vals) >= 2 and abs(delta) > 8.0:
            note = f"SAFETY WARNING: Rapid Na+ shift ({first} -> {last}, delta {delta} mEq/L > 8 mEq/L/24h) — risk of ODS!"
            critical_alerts.append(note)
        elif any(k in low for k in ("hemoglobin", "hb", "hgb")) and (last < 7.0 or delta <= -2.0):
            note = f"CRITICAL Hemoglobin drop ({first} -> {last} {unit}) — evaluate for active bleeding / transfusion threshold."
            critical_alerts.append(note)
        results.append({
            "name": name,
            "unit": unit,
            "first": first,
            "latest": last,
            "delta": delta,
            "pct_change": pct,
            "trend": trend,
            "alert": note,
        })
    return {
        "engine": "deterministic_serial_labs",
        "markers": results,
        "critical_alerts": critical_alerts,
    }


def build_clinical_note_template(params: dict) -> dict:
    """Build a structured, de-identified SOAP / Admission / Morning Meeting clinical note (0 AI calls)."""
    note_type = str(params.get("note_type") or "soap").strip().lower()
    raw_fields = {
        "chief_complaint": str(params.get("chief_complaint") or "").strip(),
        "hpi": str(params.get("hpi") or "").strip(),
        "vitals_exam": str(params.get("vitals_exam") or "").strip(),
        "labs_imaging": str(params.get("labs_imaging") or "").strip(),
        "assessment": str(params.get("assessment") or "").strip(),
        "plan": str(params.get("plan") or "").strip(),
    }
    clean_fields: dict[str, str] = {}
    total_redactions = 0
    for k, v in raw_fields.items():
        cleaned, n = scrub_patient_identifiers(v)
        clean_fields[k] = cleaned
        total_redactions += n

    dosing_alerts = check_renal_hepatic_dosing(" ".join(clean_fields.values()))
    sections = [
        ("Subjective (CC / HPI)", "\n".join(x for x in (clean_fields["chief_complaint"], clean_fields["hpi"]) if x)),
        ("Objective (Vitals, Exam, Labs & Imaging)", "\n".join(x for x in (clean_fields["vitals_exam"], clean_fields["labs_imaging"]) if x)),
        ("Assessment & Differential", clean_fields["assessment"]),
        ("Plan & Monitoring", clean_fields["plan"]),
    ]
    formatted = "\n\n".join(f"## {title}\n{body}" for title, body in sections if body)
    return {
        "engine": "deterministic_clinical_note",
        "note_type": note_type,
        "pii_redactions": total_redactions,
        "dosing_alerts": dosing_alerts,
        "formatted_note": formatted,
        "sections": [{"title": t, "body": b} for t, b in sections if b],
    }
