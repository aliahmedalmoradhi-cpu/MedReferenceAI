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
