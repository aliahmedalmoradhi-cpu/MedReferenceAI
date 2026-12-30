"""NotebookLM-inspired visual, editorial, fully editable medical PowerPoint (.pptx) generator.

Builds:
1. Evidence-based Topic Presentations (`build_topic_presentation_pptx`) with:
   - Editorial NotebookLM aesthetics: warm light canvas, bold typography, thin accents, generous whitespace
   - 5 varied visual layouts across slides (Split Visual + Insight Cards, Bento Grid, Clinical Timeline
     Flowchart, Comparison / Native Criteria Table, and Clinical Pearls Spotlight)
   - High-resolution 3x supersampled anti-aliased medical illustrations across 11 specialties
     (Cardio/ECG, Pulmo/Lungs, Nephro/Kidneys, Neuro/Brain, GI/Liver, Hemato/Smear, Endo/Glucose,
     Infectious/Shield, Pharma/Capsule, Labs/Diagnostics, Emergency/Monitor)
   - Bold colored lead-ins, Hero Clinical Stat callouts, and Bottom-Line Clinical Takeaway strips
   - Automatic Arabic RTL (`rtl="1"`) and English LTR alignment
   - Zero speaker notes (clean slides) & consolidated 2-column Final References slide
2. One-Click Morning Meeting / Board Case Presentations (`build_clinical_case_pptx`).
"""
from __future__ import annotations

import math
import re
from io import BytesIO

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

# Curated NotebookLM-inspired editorial medical palettes
THEMES = [
    {
        "primary": RGBColor(15, 38, 61),       # Midnight Slate Navy
        "accent": RGBColor(13, 148, 136),      # Clinical Teal
        "soft": RGBColor(236, 250, 248),       # Soft Mint Canvas
        "pill_bg": RGBColor(209, 244, 239),    # Kicker Pill Tint
        "rgb_primary": (15, 38, 61),
        "rgb_accent": (13, 148, 136),
        "rgb_soft": (236, 250, 248),
    },
    {
        "primary": RGBColor(23, 55, 94),       # Academic Royal Navy
        "accent": RGBColor(37, 99, 235),       # Crisp Cobalt Blue
        "soft": RGBColor(238, 245, 255),       # Soft Sky Canvas
        "pill_bg": RGBColor(219, 234, 254),    # Sky Pill Tint
        "rgb_primary": (23, 55, 94),
        "rgb_accent": (37, 99, 235),
        "rgb_soft": (238, 245, 255),
    },
    {
        "primary": RGBColor(19, 64, 57),       # Deep Forest Emerald
        "accent": RGBColor(5, 150, 105),       # Vibrant Emerald
        "soft": RGBColor(236, 253, 245),       # Soft Sage Canvas
        "pill_bg": RGBColor(209, 250, 229),    # Sage Pill Tint
        "rgb_primary": (19, 64, 57),
        "rgb_accent": (5, 150, 105),
        "rgb_soft": (236, 253, 245),
    },
    {
        "primary": RGBColor(49, 36, 92),       # Deep Academic Indigo
        "accent": RGBColor(99, 102, 241),      # Editorial Indigo
        "soft": RGBColor(242, 241, 255),       # Soft Lavender Canvas
        "pill_bg": RGBColor(224, 231, 255),    # Indigo Pill Tint
        "rgb_primary": (49, 36, 92),
        "rgb_accent": (99, 102, 241),
        "rgb_soft": (242, 241, 255),
    },
    {
        "primary": RGBColor(74, 35, 58),       # Deep Clinical Plum
        "accent": RGBColor(190, 24, 93),       # Diagnostic Rose
        "soft": RGBColor(253, 242, 248),       # Soft Rose Canvas
        "pill_bg": RGBColor(252, 231, 243),    # Rose Pill Tint
        "rgb_primary": (74, 35, 58),
        "rgb_accent": (190, 24, 93),
        "rgb_soft": (253, 242, 248),
    },
]

WHITE = RGBColor(255, 255, 255)
ICE = RGBColor(248, 250, 252)          # Clean Warm Editorial Canvas
CANVAS_WARM = RGBColor(250, 251, 252)
INK = RGBColor(15, 23, 42)             # Deep Charcoal Ink
BODY_INK = RGBColor(51, 65, 85)        # Refined Slate Body
MUTED = RGBColor(100, 116, 139)        # Subtle Editorial Muted
BORDER = RGBColor(226, 232, 240)       # Hairline Modern Border
MINT = RGBColor(153, 246, 228)         # Bright Mint Highlight
GOLD_SOFT = RGBColor(254, 243, 199)
CORAL = RGBColor(220, 38, 38)
CORAL_BG = RGBColor(254, 242, 242)
AMBER_DARK = RGBColor(180, 83, 9)
AMBER_BG = RGBColor(255, 251, 235)
GREEN_DARK = RGBColor(21, 128, 61)
GREEN_BG = RGBColor(240, 253, 244)
VALID_LAYOUTS = {"split_visual", "bento", "timeline", "comparison", "spotlight", "algorithm"}
VALID_MOTIFS = {
    "cardio", "pulmo", "nephro", "neuro", "gi", "hemato",
    "endo", "infectious", "pharma", "labs", "emergency", "clinical",
}

DESIGN_STYLE_ORDER: dict[str, list[int]] = {
    "notebook_editorial": [0, 1, 2, 3, 4],
    "mrcp_navy": [1, 0, 3, 2, 4],
    "academic_ivory": [2, 0, 1, 4, 3],
    "clinical_dark": [3, 1, 0, 4, 2],
}

DETAIL_LEVEL_CAPS: dict[str, tuple[int, int]] = {
    # (max_bullets_per_slide, max_chars_per_bullet)
    "concise": (3, 145),
    "board": (4, 210),
    "comprehensive": (5, 260),
}

_INLINE_CITE_RE = re.compile(
    r"(?:\s*\[\s*\d{1,3}\s*[—–\-]\s*[^\]]{2,140}\])"
    r"|(?:\s*\((?:[A-Za-z][A-Za-z0-9\s\.\-&]{1,40},\s*)?(?:p\.|pp\.|page|ص\.?|صفحة)\s*\d{1,5}(?:\s*[-–]\s*\d{1,5})?\))"
    r"|(?:\s*\[\s*(?:p\.|pp\.|page|ص\.?)\s*\d{1,5}\s*\])",
    flags=re.IGNORECASE,
)


def _strip_inline_citations(text: str) -> str:
    """Ensure content slides never display inline citations, reference names, or page numbers."""
    cleaned = _INLINE_CITE_RE.sub("", str(text or ""))
    return re.sub(r"\s{2,}", " ", cleaned).strip(" ·—-").strip()


def _apply_dir(paragraph, is_rtl: bool, alignment):
    paragraph.alignment = alignment
    if is_rtl:
        pPr = paragraph._p.get_or_add_pPr()
        pPr.set("rtl", "1")


def _split_lead_bullet(text: str) -> tuple[str, str]:
    """Split 'Bold Lead: concise detail' into (lead, body) for NotebookLM editorial hierarchy."""
    clean = re.sub(r"^[\-\*\•\▸\d\.\)\s]+", "", str(text or "").strip())
    clean = clean.replace("**", "").strip()
    for sep in (": ", " — ", " – ", " - ", " : "):
        if sep in clean:
            lead, rest = clean.split(sep, 1)
            if 2 <= len(lead.strip()) <= 56 and len(rest.strip()) >= 6:
                return lead.strip(), rest.strip()
    return "", clean


def _pick_visual_motif(text: str, hint: str = "") -> str:
    h = (hint or "").strip().lower()
    if h in VALID_MOTIFS:
        return h
    low = (text or "").lower()
    if any(k in low for k in (
        "heart", "cardio", "ecg", "ekg", "mi", "endocard", "valve", "arrhythmia", "afib",
        "hypertension", "bp", "shock", "failure", "القلب", "الضغط", "الذبحة", "الرجفان", "الشغاف",
    )):
        return "cardio"
    if any(k in low for k in (
        "lung", "pulm", "asthma", "copd", "pneumonia", "dyspnea", "spo2", "respir", "pleur", "embol",
        "الصدر", "الرئة", "التنفس", "الربو", "انصمام",
    )):
        return "pulmo"
    if any(k in low for k in (
        "kidney", "renal", "nephro", "creatinine", "egfr", "aki", "ckd", "dialysis", "urine", "electrolyt",
        "الكلى", "الكرياتينين", "البول", "الكلوي",
    )):
        return "nephro"
    if any(k in low for k in (
        "neuro", "stroke", "brain", "seizure", "mening", "coma", "headache", "epilep",
        "أعصاب", "دماغ", "سكتة", "صرع", "السحايا",
    )):
        return "neuro"
    if any(k in low for k in (
        "liver", "hepat", "cirrhos", "gi", "gastro", "bowel", "colitis", "pancrea", "biliar", "jaundice", "ulcer",
        "الكبد", "الهضمي", "القولون", "البنكرياس", "المعدة", "اليرقان",
    )):
        return "gi"
    if any(k in low for k in (
        "blood", "hemato", "anemia", "anaemia", "cbc", "hb", "wbc", "platelet", "coag", "leukemia", "thromb",
        "الدم", "فقر الدم", "الهيموجلوبين", "التخثر",
    )):
        return "hemato"
    if any(k in low for k in (
        "diabet", "dka", "insulin", "glucose", "thyroid", "endocrin", "hba1c", "cortisol", "adrenal",
        "السكري", "الغدة", "الأنسولين", "الجلوكوز",
    )):
        return "endo"
    if any(k in low for k in (
        "infect", "sepsis", "bacter", "virus", "fungal", "tb", "tubercul", "malaria", "hiv", "fever", "culture",
        "عدوى", "إنتان", "بكتيريا", "ميكروب", "حمى", "معدية",
    )):
        return "infectious"
    if any(k in low for k in (
        "treat", "therap", "drug", "dose", "pharma", "management", "antibiotic", "diuretic", "regimen", "medication",
        "علاج", "دواء", "جرعة", "تدبير", "مضاد",
    )):
        return "pharma"
    if any(k in low for k in (
        "lab", "investigat", "diagnos", "test", "biomarker", "scan", "imaging", "criteria", "echo", "ct", "mri",
        "تشخيص", "فحوص", "تحليل", "مختبر", "معايير", "أشعة",
    )):
        return "labs"
    if any(k in low for k in (
        "emerg", "urgent", "red flag", "complicat", "icu", "critical", "triage", "resuscit",
        "طوارئ", "خطر", "مضاعفات", "عناية", "حرج",
    )):
        return "emergency"
    return "clinical"


def _render_medical_illustration(
    motif: str,
    primary: tuple[int, int, int],
    accent: tuple[int, int, int],
    soft: tuple[int, int, int],
    *,
    dark_bg: bool = False,
) -> BytesIO:
    """Render a print-quality 3x supersampled anti-aliased medical illustration PNG (780x780)."""
    SCALE = 3
    OUT = 780
    W = H = OUT * SCALE  # 2340x2340 supersampled canvas -> razor-sharp LANCZOS downscale
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    cx, cy = W // 2, H // 2

    # Multi-layered editorial backdrop: soft concentric rings + subtle medical coordinate grid
    outer_fill = (*primary, 215) if dark_bg else (*soft, 255)
    inner_fill = (255, 255, 255, 22) if dark_bg else (255, 255, 255, 245)
    ring_col = (*accent, 150) if dark_bg else (*accent, 120)
    grid_col = (255, 255, 255, 18) if dark_bg else (*primary, 16)

    d.ellipse((90, 90, W - 90, H - 90), fill=outer_fill, outline=ring_col, width=10)
    # Subtle radial dot ring for NotebookLM scientific feel
    for deg in range(0, 360, 15):
        rad_a = math.radians(deg)
        px = int(cx + math.cos(rad_a) * 980)
        py = int(cy + math.sin(rad_a) * 980)
        r_dot = 11 if deg % 45 == 0 else 6
        d.ellipse((px - r_dot, py - r_dot, px + r_dot, py + r_dot), fill=(*accent, 110))

    d.ellipse((220, 220, W - 220, H - 220), fill=inner_fill, outline=(*accent, 65), width=7)
    # Subtle clinical millimeter grid inside inner circle
    for offset in range(-660, 661, 165):
        span = int(math.sqrt(max(0, 860 * 860 - offset * offset)))
        d.line([(cx - span, cy + offset), (cx + span, cy + offset)], fill=grid_col, width=4)
        d.line([(cx + offset, cy - span), (cx + offset, cy + span)], fill=grid_col, width=4)

    stroke_ink = (232, 248, 246, 245) if dark_bg else (*primary, 255)
    white_hi = (255, 255, 255, 235)

    if motif == "cardio":
        # Layered anatomical heart with aortic arch, pulmonary trunk, specular sheen & clinical ECG strip
        # Aortic arch & superior vessels
        d.rounded_rectangle((cx - 115, cy - 585, cx + 65, cy - 300), radius=90, fill=(205, 58, 72, 245), outline=stroke_ink, width=14)
        d.rounded_rectangle((cx - 42, cy - 495, cx + 32, cy - 335), radius=35, fill=(255, 255, 255, 225) if not dark_bg else (*primary, 230))
        d.rounded_rectangle((cx + 75, cy - 535, cx + 195, cy - 290), radius=52, fill=(59, 130, 246, 235), outline=stroke_ink, width=12)
        # Main myocardium silhouette (shaded dual lobes + ventricular apex)
        d.ellipse((cx - 490, cy - 410, cx + 60, cy + 120), fill=(225, 65, 80, 245))
        d.ellipse((cx - 60, cy - 410, cx + 490, cy + 120), fill=(210, 52, 68, 245))
        d.polygon([(cx - 472, cy - 115), (cx + 472, cy - 115), (cx + 10, cy + 510)], fill=(218, 58, 74, 245))
        # Subtle ventricular highlight & coronary curve
        d.arc((cx - 420, cy - 360, cx - 30, cy + 60), start=195, end=275, fill=(255, 195, 200, 175), width=26)
        d.line([(cx + 10, cy - 280), (cx - 40, cy - 60), (cx - 150, cy + 170)], fill=(255, 210, 215, 130), width=16, joint="curve")
        # Crisp ECG waveform ribbon across center
        d.rounded_rectangle((cx - 720, cy - 95, cx + 720, cy + 125), radius=48, fill=(15, 38, 61, 230), outline=(*accent, 230), width=10)
        ecg = [
            (cx - 650, cy + 18), (cx - 430, cy + 18), (cx - 355, cy - 55), (cx - 290, cy + 62),
            (cx - 195, cy - 235), (cx - 110, cy + 185), (cx - 20, cy - 32), (cx + 70, cy + 18),
            (cx + 220, cy + 18), (cx + 305, cy - 82), (cx + 390, cy + 18), (cx + 650, cy + 18),
        ]
        d.line(ecg, fill=(153, 246, 228, 255), width=22, joint="curve")
        d.ellipse((cx + 634, cy + 2, cx + 666, cy + 34), fill=(255, 255, 255, 255))

    elif motif == "pulmo":
        # Trachea with cartilage rings + bronchial tree + dual translucent lungs + alveoli
        d.rounded_rectangle((cx - 58, cy - 590, cx + 58, cy - 115), radius=34, fill=(*primary, 245), outline=stroke_ink, width=10)
        for ry in range(-520, -160, 68):
            d.line([(cx - 42, cy + ry), (cx + 42, cy + ry)], fill=(153, 246, 228, 200), width=14)
        # Dual lung lobes
        d.rounded_rectangle((cx - 575, cy - 265, cx - 95, cy + 495), radius=190, fill=(*accent, 215), outline=stroke_ink, width=16)
        d.rounded_rectangle((cx + 95, cy - 265, cx + 575, cy + 495), radius=190, fill=(*accent, 215), outline=stroke_ink, width=16)
        # Carina & branching bronchial tree
        for side in (-1, 1):
            d.line([(cx, cy - 140), (cx + side * 240, cy + 45)], fill=white_hi, width=30, joint="curve")
            d.line([(cx + side * 240, cy + 45), (cx + side * 390, cy - 90)], fill=white_hi, width=20)
            d.line([(cx + side * 240, cy + 45), (cx + side * 410, cy + 215)], fill=white_hi, width=20)
            d.line([(cx + side * 240, cy + 45), (cx + side * 255, cy + 320)], fill=white_hi, width=18)
            for ax, ay in [(390, -90), (410, 215), (255, 320), (330, 80)]:
                d.ellipse((cx + side * ax - 42, cy + ay - 42, cx + side * ax + 42, cy + ay + 42), fill=(255, 255, 255, 210), outline=(*primary, 180), width=8)

    elif motif == "nephro":
        # Dual shaded kidneys (cortex + inner renal pelvis), vessels, ureters & bladder
        for side in (-1, 1):
            kx1 = cx - 535 if side == -1 else cx + 125
            kx2 = cx - 125 if side == -1 else cx + 535
            d.rounded_rectangle((kx1, cy - 395, kx2, cy + 255), radius=195, fill=(196, 68, 84, 240), outline=stroke_ink, width=15)
            # Inner medulla / hilum highlight
            hx1 = cx - 320 if side == -1 else cx + 135
            hx2 = cx - 135 if side == -1 else cx + 320
            d.ellipse((hx1, cy - 175, hx2, cy + 55), fill=(254, 226, 226, 225))
            # Ureter tube descending
            ux = cx - 185 if side == -1 else cx + 185
            d.line([(ux, cy - 35), (ux - side * 55, cy + 420)], fill=(*accent, 245), width=30, joint="curve")
        # Renal aorta / vena cava central vessels
        d.line([(cx - 34, cy - 520), (cx - 34, cy + 160)], fill=(220, 38, 38, 225), width=34)
        d.line([(cx + 34, cy - 520), (cx + 34, cy + 160)], fill=(37, 99, 235, 225), width=34)
        # Bladder base
        d.rounded_rectangle((cx - 195, cy + 375, cx + 195, cy + 555), radius=85, fill=(*primary, 240), outline=(*accent, 255), width=14)

    elif motif == "neuro":
        # Detailed cerebral hemispheres + gyri arcs + brainstem + illuminated synaptic network
        d.rounded_rectangle((cx - 72, cy + 210, cx + 72, cy + 560), radius=48, fill=(*primary, 235), outline=stroke_ink, width=12)
        d.ellipse((cx - 535, cy - 455, cx + 35, cy + 280), fill=(*accent, 220), outline=stroke_ink, width=16)
        d.ellipse((cx - 35, cy - 455, cx + 535, cy + 280), fill=(*accent, 220), outline=stroke_ink, width=16)
        d.line([(cx, cy - 445), (cx, cy + 275)], fill=white_hi, width=22)
        # Gyri cortical folds
        for side in (-1, 1):
            d.arc((cx + side * 260 - 170, cy - 340, cx + side * 260 + 170, cy - 40), start=20, end=195, fill=white_hi, width=16)
            d.arc((cx + side * 270 - 160, cy - 90, cx + side * 270 + 160, cy + 190), start=185, end=350, fill=white_hi, width=16)
        # Illuminated neural synapse nodes
        nodes = [
            (cx - 280, cy - 175), (cx - 220, cy + 95), (cx - 110, cy - 40),
            (cx + 280, cy - 165), (cx + 225, cy + 105), (cx + 110, cy - 35),
        ]
        for a, b in [(0, 2), (1, 2), (2, 5), (5, 3), (5, 4), (0, 3), (1, 4)]:
            d.line([nodes[a], nodes[b]], fill=(153, 246, 228, 220), width=12)
        for nx, ny in nodes:
            d.ellipse((nx - 42, ny - 42, nx + 42, ny + 42), fill=(*primary, 255), outline=(153, 246, 228, 255), width=12)

    elif motif == "gi":
        # Anatomical liver lobe + emerald gallbladder + stomach curve + biliary ducts
        d.polygon(
            [(cx - 525, cy - 230), (cx + 280, cy - 385), (cx + 490, cy - 120), (cx - 165, cy + 115), (cx - 510, cy + 25)],
            fill=(168, 64, 68, 240),
            outline=stroke_ink,
            width=16,
        )
        # Gallbladder pear drop
        d.ellipse((cx - 190, cy + 35, cx - 10, cy + 225), fill=(16, 185, 129, 245), outline=stroke_ink, width=12)
        # Stomach J-curve
        d.rounded_rectangle((cx + 35, cy - 65, cx + 520, cy + 435), radius=190, fill=(244, 148, 126, 235), outline=stroke_ink, width=16)
        d.ellipse((cx + 95, cy + 15, cx + 335, cy + 245), fill=(255, 255, 255, 95))
        # Biliary ducts
        d.line([(cx - 100, cy + 225), (cx - 60, cy + 465), (cx + 215, cy + 465)], fill=(16, 185, 129, 255), width=26, joint="curve")

    elif motif == "hemato":
        # Microscopy lens smear with shaded biconcave RBCs, neutrophil, lymphocyte & platelets
        for ox, oy, rad in [(-320, -240, 175), (275, -175, 155), (-95, 295, 165), (-385, 140, 125)]:
            d.ellipse((cx + ox - rad, cy + oy - rad, cx + ox + rad, cy + oy + rad), fill=(220, 56, 68, 242), outline=(255, 235, 235, 230), width=14)
            inner = int(rad * 0.48)
            d.ellipse((cx + ox - inner, cy + oy - inner, cx + ox + inner, cy + oy + inner), fill=(254, 202, 202, 130))
        # Segmented Neutrophil (WBC)
        d.ellipse((cx + 155, cy + 125, cx + 535, cy + 505), fill=(238, 242, 255, 245), outline=(*primary, 240), width=14)
        for lx, ly in [(270, 265), (370, 230), (415, 345), (295, 375)]:
            d.ellipse((cx + lx - 56, cy + ly - 56, cx + lx + 56, cy + ly + 56), fill=(99, 102, 241, 240))
        # Platelets
        for px, py in [(-18, -320), (40, -270), (22, -40), (445, -340), (-260, 415)]:
            d.ellipse((cx + px - 26, cy + py - 26, cx + px + 26, cy + py + 26), fill=(*accent, 235))

    elif motif == "endo":
        # Clinical metabolic monitor card + target green band + smooth glucose/hormone curve
        d.rounded_rectangle((cx - 560, cy - 420, cx + 560, cy + 420), radius=68, fill=(255, 255, 255, 250), outline=stroke_ink, width=16)
        # Green therapeutic target zone band
        d.rectangle((cx - 535, cy - 110, cx + 535, cy + 135), fill=(209, 250, 229, 235))
        for dash_x in range(cx - 510, cx + 500, 68):
            d.line([(dash_x, cy - 110), (dash_x + 36, cy - 110)], fill=(5, 150, 105, 220), width=8)
            d.line([(dash_x, cy + 135), (dash_x + 36, cy + 135)], fill=(5, 150, 105, 220), width=8)
        pts = [
            (cx - 455, cy + 240), (cx - 235, cy - 230), (cx - 20, cy + 18),
            (cx + 205, cy - 75), (cx + 445, cy - 265),
        ]
        d.line(pts, fill=(*accent, 255), width=32, joint="curve")
        for idx_p, (px, py) in enumerate(pts):
            dot_col = (220, 38, 38, 255) if idx_p == 1 else (*primary, 255)
            d.ellipse((px - 44, py - 44, px + 44, py + 44), fill=dot_col, outline=white_hi, width=14)

    elif motif == "infectious":
        # Protective teal antimicrobial shield + stylized pathogen + clinical check defense
        shield = [
            (cx, cy - 545), (cx + 465, cy - 365), (cx + 415, cy + 125),
            (cx, cy + 545), (cx - 415, cy + 125), (cx - 465, cy - 365),
        ]
        d.polygon(shield, fill=(*accent, 235), outline=stroke_ink, width=18)
        inner_shield = [
            (cx, cy - 430), (cx + 355, cy - 285), (cx + 315, cy + 95),
            (cx, cy + 420), (cx - 315, cy + 95), (cx - 355, cy - 285),
        ]
        d.polygon(inner_shield, fill=(*primary, 225))
        # Stylized microbe ring inside + crisp defense checkmark
        d.ellipse((cx - 195, cy - 195, cx + 195, cy + 195), outline=(153, 246, 228, 170), width=16)
        for deg in range(0, 360, 45):
            ra = math.radians(deg)
            x1, y1 = cx + math.cos(ra) * 195, cy + math.sin(ra) * 195
            x2, y2 = cx + math.cos(ra) * 265, cy + math.sin(ra) * 265
            d.line([(x1, y1), (x2, y2)], fill=(153, 246, 228, 190), width=14)
            d.ellipse((x2 - 22, y2 - 22, x2 + 22, y2 + 22), fill=(153, 246, 228, 220))
        d.line([(cx - 120, cy + 10), (cx - 25, cy + 110), (cx + 155, cy - 115)], fill=white_hi, width=38, joint="curve")

    elif motif == "pharma":
        # Glossy 3D dual-tone capsule + hexagonal molecular ring + safety verification badge
        # Subtle molecular hexagon backdrop
        hex_pts = [(cx - 260 + math.cos(math.radians(a)) * 210, cy - 250 + math.sin(math.radians(a)) * 210) for a in range(0, 360, 60)]
        d.polygon(hex_pts, outline=(*accent, 140), width=14)
        # Main glossy capsule
        d.rounded_rectangle((cx - 520, cy - 185, cx + 520, cy + 185), radius=185, fill=(*accent, 245), outline=stroke_ink, width=18)
        d.rounded_rectangle((cx - 520, cy - 185, cx + 20, cy + 185), radius=185, fill=(*primary, 248))
        d.rectangle((cx - 120, cy - 175, cx + 20, cy + 175), fill=(*primary, 248))
        d.line([(cx + 20, cy - 175), (cx + 20, cy + 175)], fill=white_hi, width=16)
        # Specular highlight bar across capsule
        d.rounded_rectangle((cx - 410, cy - 125, cx + 410, cy - 72), radius=26, fill=(255, 255, 255, 95))
        # Clinical emerald verification badge
        d.ellipse((cx + 215, cy + 145, cx + 545, cy + 475), fill=(5, 150, 105, 255), outline=white_hi, width=18)
        d.line([(cx + 305, cy + 315), (cx + 365, cy + 375), (cx + 465, cy + 250)], fill=white_hi, width=30, joint="curve")

    elif motif == "labs":
        # Glass diagnostic test tube + multi-color clinical biomarker bar chart + magnifying badge
        d.rounded_rectangle((cx - 475, cy - 455, cx - 225, cy + 425), radius=115, fill=(255, 255, 255, 245), outline=stroke_ink, width=18)
        d.rounded_rectangle((cx - 448, cy - 45, cx - 252, cy + 398), radius=92, fill=(*accent, 235))
        d.rounded_rectangle((cx - 510, cy - 495, cx - 190, cy - 420), radius=24, fill=(*primary, 255))
        # Graduated scale ticks on tube
        for ty in range(-320, 320, 105):
            d.line([(cx - 445, cy + ty), (cx - 385, cy + ty)], fill=stroke_ink, width=10)
        # Biomarker bars (Normal, Elevated Red, Optimal Teal)
        bars = [
            (-85, 145, 145, (*accent, 235)),
            (110, -210, 145, (220, 38, 38, 240)),
            (305, -25, 145, (*primary, 240)),
        ]
        for bx, top_off, bw, col in bars:
            d.rounded_rectangle((cx + bx, cy + top_off, cx + bx + bw, cy + 420), radius=34, fill=col)
        d.line([(cx - 140, cy + 430), (cx + 520, cy + 430)], fill=stroke_ink, width=16)

    elif motif == "emergency":
        # Bedside critical-care vital monitor + luminous medical alert emblem
        d.rounded_rectangle((cx - 540, cy - 385, cx + 540, cy + 315), radius=65, fill=(15, 38, 61, 250), outline=(*accent, 240), width=18)
        d.rounded_rectangle((cx - 165, cy + 315, cx + 165, cy + 430), radius=24, fill=(*primary, 230))
        d.rounded_rectangle((cx - 300, cy + 415, cx + 300, cy + 465), radius=22, fill=(*accent, 240))
        # Vital waves (ECG teal + SpO2 blue)
        ecg_m = [
            (cx - 460, cy - 125), (cx - 260, cy - 125), (cx - 190, cy - 285),
            (cx - 115, cy + 15), (cx - 35, cy - 125), (cx + 185, cy - 125),
            (cx + 255, cy - 270), (cx + 325, cy - 15), (cx + 395, cy - 125), (cx + 465, cy - 125),
        ]
        d.line(ecg_m, fill=(52, 211, 153, 255), width=22, joint="curve")
        spo2_m = [(cx - 460 + i * 76, cy + 145 + int(math.sin(i * 1.1) * 62)) for i in range(13)]
        d.line(spo2_m, fill=(96, 165, 250, 245), width=18, joint="curve")

    else:
        # Editorial medical cross + concentric diagnostic halo + pulse accent
        d.rounded_rectangle((cx - 138, cy - 455, cx + 138, cy + 455), radius=76, fill=(*accent, 240), outline=stroke_ink, width=14)
        d.rounded_rectangle((cx - 455, cy - 138, cx + 455, cy + 138), radius=76, fill=(*accent, 240), outline=stroke_ink, width=14)
        d.rounded_rectangle((cx - 98, cy - 98, cx + 98, cy + 98), radius=48, fill=(*primary, 240))
        pulse = [(cx - 320, cy), (cx - 140, cy), (cx - 65, cy - 145), (cx + 25, cy + 145), (cx + 105, cy - 55), (cx + 165, cy), (cx + 320, cy)]
        d.line(pulse, fill=white_hi, width=22, joint="curve")

    final_img = img.resize((OUT, OUT), Image.Resampling.LANCZOS)
    buf = BytesIO()
    final_img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def _choose_slide_layout(sl: dict, idx: int, prev_layout: str) -> str:
    """Choose varied NotebookLM editorial layouts so no two consecutive slides feel repetitive."""
    explicit = str(sl.get("layout") or "").strip().lower()
    if explicit in VALID_LAYOUTS and explicit != prev_layout:
        return explicit

    table = sl.get("table")
    if isinstance(table, dict) and table.get("headers") and table.get("rows") and prev_layout != "comparison":
        return "comparison"

    title_low = str(sl.get("title") or "").lower()
    bullets = sl.get("bullets") or []

    if any(k in title_low for k in ("algorithm", "flowchart", "decision", "pathway", "خوارزمية", "مسار")):
        cand = "algorithm"
    elif any(k in title_low for k in (
        "management", "workup", "approach", "protocol", "treatment", "step",
        "التدبير", "العلاج", "خطوات", "بروتوكول",
    )):
        cand = "timeline"
    elif any(k in title_low for k in (
        "compar", "differential", "criteria", "classif", "vs", "versus", "staging", "score",
        "مقارنة", "تفريقي", "معايير", "تصنيف",
    )):
        cand = "comparison"
    elif any(k in title_low for k in (
        "pearl", "red flag", "complicat", "prognos", "takeaway", "summary", "alert", "pitfall", "indication",
        "مضاعفات", "تنبيه", "خلاصة", "لآلئ", "مؤشرات", "إنذار",
    )):
        cand = "spotlight"
    elif len(bullets) >= 4:
        cand = "bento"
    else:
        cycle = ["split_visual", "bento", "algorithm", "timeline", "spotlight"]
        cand = cycle[(idx - 1) % len(cycle)]

    if cand == prev_layout:
        alt = [x for x in ("split_visual", "bento", "algorithm", "timeline", "spotlight") if x != prev_layout]
        cand = alt[(idx - 1) % len(alt)]
    return cand


def _add_slide_header(slide, *, theme: dict, idx: int, total_slides: int, title: str, kicker: str, ar: bool, align, motif_png: BytesIO | None = None):
    """Add NotebookLM clean editorial header (thin top accent line + kicker pill + crisp bold dark title + counter)."""
    top_strip = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.11))
    top_strip.fill.solid()
    top_strip.fill.fore_color.rgb = theme["accent"]
    top_strip.line.fill.background()

    # Subtle bottom hairline divider under header
    div = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(1.42), Inches(12.133), Inches(0.02))
    div.fill.solid()
    div.fill.fore_color.rgb = BORDER
    div.line.fill.background()

    # Slide number pill (far end)
    num_left = Inches(0.6) if ar else Inches(11.68)
    num_pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, num_left, Inches(0.36), Inches(1.05), Inches(0.42))
    num_pill.fill.solid()
    num_pill.fill.fore_color.rgb = theme["primary"]
    num_pill.line.fill.background()
    np_tf = num_pill.text_frame
    np_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    np_p = np_tf.paragraphs[0]
    np_p.text = f"{idx + 1:02d} / {total_slides:02d}"
    np_p.font.size = Pt(11.5)
    np_p.font.bold = True
    np_p.font.color.rgb = WHITE
    np_p.alignment = PP_ALIGN.CENTER

    # Optional crisp mini medical illustration badge in header (for bento/timeline/comparison slides)
    if motif_png is not None:
        badge_x = Inches(1.85) if ar else Inches(10.68)
        slide.shapes.add_picture(motif_png, badge_x, Inches(0.24), width=Inches(0.88), height=Inches(0.88))

    # Kicker pill
    kicker_txt = (kicker or (f"المحور {idx:02d}" if ar else f"SECTION {idx:02d}")).strip()[:44]
    k_w = Inches(3.2)
    k_left = Inches(12.733 - 3.2) if ar else Inches(0.6)
    k_pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, k_left, Inches(0.24), k_w, Inches(0.32))
    k_pill.fill.solid()
    k_pill.fill.fore_color.rgb = theme["pill_bg"]
    k_pill.line.fill.background()
    ktf = k_pill.text_frame
    ktf.vertical_anchor = MSO_ANCHOR.MIDDLE
    kp = ktf.paragraphs[0]
    kp.text = kicker_txt.upper() if not ar else kicker_txt
    kp.font.size = Pt(10.5)
    kp.font.bold = True
    kp.font.color.rgb = theme["primary"]
    _apply_dir(kp, ar, PP_ALIGN.CENTER)

    # Editorial dark bold title
    title_w = Inches(9.5) if motif_png is not None else Inches(10.6)
    title_left = (Inches(12.733) - title_w) if ar else Inches(0.6)
    h_box = slide.shapes.add_textbox(title_left, Inches(0.62), title_w, Inches(0.72))
    hf = h_box.text_frame
    hf.word_wrap = True
    hp = hf.paragraphs[0]
    hp.text = title[:130]
    hp.font.size = Pt(25 if len(title) <= 55 else 21)
    hp.font.bold = True
    hp.font.color.rgb = INK
    _apply_dir(hp, ar, align)


def _add_takeaway_banner(slide, text: str, theme: dict, ar: bool, align):
    """Add a sleek NotebookLM clinical bottom-line takeaway bar at the bottom of a slide."""
    if not text:
        return
    bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.6), Inches(6.48), Inches(12.133), Inches(0.68))
    bar.fill.solid()
    bar.fill.fore_color.rgb = theme["primary"]
    bar.line.fill.background()

    accent_cap = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(12.593) if ar else Inches(0.6),
        Inches(6.48),
        Inches(0.14),
        Inches(0.68),
    )
    accent_cap.fill.solid()
    accent_cap.fill.fore_color.rgb = theme["accent"]
    accent_cap.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.9), Inches(6.55), Inches(11.55), Inches(0.54))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    label = "الخلاصة السريرية: " if ar else "CLINICAL TAKEAWAY: "
    r1 = p.add_run()
    r1.text = label
    r1.font.size = Pt(12.5)
    r1.font.bold = True
    r1.font.color.rgb = MINT
    r2 = p.add_run()
    r2.text = text[:165]
    r2.font.size = Pt(13)
    r2.font.color.rgb = WHITE
    _apply_dir(p, ar, align)


def _write_rich_bullet(paragraph, text: str, *, lead_color: RGBColor, body_color: RGBColor, size_pt: float, ar: bool, align, prefix: str = ""):
    lead, rest = _split_lead_bullet(text)
    if prefix:
        rp = paragraph.add_run()
        rp.text = prefix
        rp.font.size = Pt(size_pt)
        rp.font.bold = True
        rp.font.color.rgb = lead_color
    if lead:
        r1 = paragraph.add_run()
        r1.text = f"{lead}: "
        r1.font.size = Pt(size_pt)
        r1.font.bold = True
        r1.font.color.rgb = lead_color
        r2 = paragraph.add_run()
        r2.text = rest
        r2.font.size = Pt(size_pt)
        r2.font.color.rgb = body_color
    else:
        r = paragraph.add_run()
        r.text = rest
        r.font.size = Pt(size_pt)
        r.font.color.rgb = body_color
    _apply_dir(paragraph, ar, align)


def build_topic_presentation_pptx(result: dict, fallback_question: str = "") -> tuple[BytesIO, str]:
    """Generate a NotebookLM-inspired, richly illustrated, 5-layout editable 16:9 PowerPoint (.pptx)."""
    ar = result.get("lang") == "ar" or bool(
        re.search(r"[\u0600-\u06FF]", result.get("deck_title") or fallback_question or "")
    )
    align = PP_ALIGN.RIGHT if ar else PP_ALIGN.LEFT

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank_layout = presentation.slide_layouts[6]

    slides_data = result.get("slides")
    if not isinstance(slides_data, list) or not slides_data:
        claims = result.get("points") or (result.get("answer") or "").split("\n\n")
        slides_data = []
        for idx, (claim, source) in enumerate(zip(claims, result.get("sources") or []), start=1):
            citation = source.get("citation") or f"{source.get('filename') or source['title']} · Page {source['page']}"
            slides_data.append(
                {
                    "title": (f"النقطة السريرية {idx}" if ar else f"Clinical Point {idx}"),
                    "bullets": [claim[:500]],
                    "citation": citation,
                    "quote": source.get("quote") or "",
                }
            )

    deck_title = str(result.get("deck_title") or fallback_question or "MedReference AI").strip()[:140]
    deck_subtitle = str(result.get("deck_subtitle") or "").strip() or (
        "عرض تقديمي طبي مصوّر ومنظّم بأسلوب تحريري موثّق من المراجع"
        if ar
        else "Illustrated evidence-based clinical briefing from verified references"
    )
    refs_list = result.get("references_used") or sorted(
        {
            str(s.get("title") or s.get("filename") or "").strip()
            for s in (result.get("sources") or [])
            if s.get("title") or s.get("filename")
        }
    )

    design_style = str(result.get("design_style") or "notebook_editorial").strip().lower()
    style_order = DESIGN_STYLE_ORDER.get(design_style, DESIGN_STYLE_ORDER["notebook_editorial"])
    ordered_themes = [THEMES[i] for i in style_order]
    detail_level = str(result.get("detail_level") or "board").strip().lower()
    max_bullets_cap, max_bullet_chars = DETAIL_LEVEL_CAPS.get(detail_level, DETAIL_LEVEL_CAPS["board"])

    cover_theme = ordered_themes[0]
    total_slides = len(slides_data) + 2

    # =========================================================================
    # 1. NotebookLM Hero Cover Slide
    # =========================================================================
    cover = presentation.slides.add_slide(blank_layout)
    cbg = cover.background.fill
    cbg.solid()
    cbg.fore_color.rgb = cover_theme["primary"]

    # Crisp top teal bar + subtle geometric side accent block
    top_bar = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.16))
    top_bar.fill.solid()
    top_bar.fill.fore_color.rgb = cover_theme["accent"]
    top_bar.line.fill.background()

    panel_x = Inches(0.55) if ar else Inches(8.15)
    hero_panel = cover.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, panel_x, Inches(0.92), Inches(4.6), Inches(5.7))
    hero_panel.fill.solid()
    hero_panel.fill.fore_color.rgb = RGBColor(21, 52, 82)
    hero_panel.line.color.rgb = RGBColor(45, 110, 128)
    hero_panel.line.width = Pt(1.2)

    hero_motif = _pick_visual_motif(deck_title + " " + deck_subtitle)
    hero_png = _render_medical_illustration(
        hero_motif, cover_theme["rgb_primary"], cover_theme["rgb_accent"], cover_theme["rgb_soft"], dark_bg=True
    )
    cover.shapes.add_picture(hero_png, panel_x + Inches(0.35), Inches(1.25), width=Inches(3.9), height=Inches(3.9))

    # Mini deck stats strip inside hero panel
    st_box = cover.shapes.add_textbox(panel_x + Inches(0.3), Inches(5.45), Inches(4.0), Inches(0.9))
    stf = st_box.text_frame
    stf.word_wrap = True
    sp1 = stf.paragraphs[0]
    sp1.text = (
        f"{total_slides} شرائح تفاعلية · موثّقة بالمراجع"
        if ar
        else f"{total_slides} Visual Slides · Evidence-Grounded"
    )
    sp1.font.size = Pt(13)
    sp1.font.bold = True
    sp1.font.color.rgb = MINT
    sp1.alignment = PP_ALIGN.CENTER

    text_x = Inches(5.55) if ar else Inches(0.75)
    text_w = Inches(7.15)

    # Editorial pill badge
    pill_w = Inches(3.8)
    pill_x = (text_x + text_w - pill_w) if ar else text_x
    badge = cover.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, pill_x, Inches(0.95), pill_w, Inches(0.44))
    badge.fill.solid()
    badge.fill.fore_color.rgb = cover_theme["accent"]
    badge.line.fill.background()
    btf = badge.text_frame
    btf.vertical_anchor = MSO_ANCHOR.MIDDLE
    bp = btf.paragraphs[0]
    bp.text = "✚  MedReference AI · عرض سريري" if ar else "✚  MEDREFERENCE AI · CLINICAL BRIEFING"
    bp.font.size = Pt(11.5)
    bp.font.bold = True
    bp.font.color.rgb = WHITE
    bp.alignment = PP_ALIGN.CENTER

    title_box = cover.shapes.add_textbox(text_x, Inches(1.75), text_w, Inches(2.4))
    tf = title_box.text_frame
    tf.word_wrap = True
    tp = tf.paragraphs[0]
    tp.text = deck_title
    tp.font.size = Pt(38 if len(deck_title) < 48 else 30)
    tp.font.bold = True
    tp.font.color.rgb = WHITE
    _apply_dir(tp, ar, align)

    # Thin mint rule
    rule_x = (text_x + text_w - Inches(2.2)) if ar else text_x
    rule = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, rule_x, Inches(4.22), Inches(2.2), Inches(0.06))
    rule.fill.solid()
    rule.fill.fore_color.rgb = MINT
    rule.line.fill.background()

    sub_box = cover.shapes.add_textbox(text_x, Inches(4.48), text_w, Inches(1.05))
    sf = sub_box.text_frame
    sf.word_wrap = True
    sp = sf.paragraphs[0]
    sp.text = deck_subtitle
    sp.font.size = Pt(16.5)
    sp.font.color.rgb = RGBColor(214, 236, 242)
    _apply_dir(sp, ar, align)

    # Keep cover slide clean & editorial — all verified references, editions, and page numbers appear ONLY on the final References slide.

    # =========================================================================
    # 2. Content Slides — 6 Dynamic NotebookLM Editorial Layouts (NO notes, NO inline citations!)
    # =========================================================================
    prev_layout = ""
    for idx, sl in enumerate(slides_data, start=1):
        theme = ordered_themes[(idx - 1) % len(ordered_themes)]
        slide = presentation.slides.add_slide(blank_layout)
        sbg = slide.background.fill
        sbg.solid()
        sbg.fore_color.rgb = CANVAS_WARM

        slide_title = _strip_inline_citations(str(sl.get("title") or f"Slide {idx}"))[:140]
        kicker = _strip_inline_citations(str(sl.get("kicker") or "").strip())
        bullets = [
            _strip_inline_citations(str(b).strip())[:max_bullet_chars]
            for b in (sl.get("bullets") or [])
            if _strip_inline_citations(str(b).strip())
        ][:max_bullets_cap]
        takeaway = _strip_inline_citations(str(sl.get("takeaway") or "").strip())[:190]
        key_stat = _strip_inline_citations(str(sl.get("key_stat") or "").strip())[:36]
        key_stat_label = _strip_inline_citations(str(sl.get("key_stat_label") or "").strip())[:60]
        raw_tbl = sl.get("table") if isinstance(sl.get("table"), dict) else None
        table_data = None
        if raw_tbl and raw_tbl.get("headers") and raw_tbl.get("rows"):
            table_data = {
                "headers": [_strip_inline_citations(str(h))[:60] for h in raw_tbl["headers"][:4]],
                "rows": [[_strip_inline_citations(str(c))[:150] for c in r[:4]] for r in raw_tbl["rows"][:6]],
            }

        motif_text = slide_title + " " + " ".join(bullets[:2])
        motif = _pick_visual_motif(motif_text, str(sl.get("visual_theme") or ""))
        layout = _choose_slide_layout(sl, idx, prev_layout)
        prev_layout = layout

        # -----------------------------------------------------------------
        # LAYOUT 0: algorithm — Clinical Decision Flowchart with Arrow Connectors
        # -----------------------------------------------------------------
        if layout == "algorithm":
            illus_mini = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker or ("خوارزمية علاجية" if ar else "CLINICAL ALGORITHM"),
                ar=ar, align=align, motif_png=illus_mini,
            )
            steps_list = bullets[:4] or [slide_title]
            n_steps = len(steps_list)
            arrow_w = 0.42
            total_w = 12.13
            box_w = (total_w - arrow_w * (n_steps - 1)) / max(1, n_steps)
            box_h = 3.85 if takeaway else 4.65
            top_y = 1.82
            for si, btxt in enumerate(steps_list):
                col_pos = (n_steps - 1 - si) if ar else si
                bx = 0.6 + col_pos * (box_w + arrow_w)
                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(bx), Inches(top_y), Inches(box_w), Inches(box_h))
                card.fill.solid()
                card.fill.fore_color.rgb = theme["soft"] if si == 0 else WHITE
                card.line.color.rgb = theme["accent"] if si in (0, n_steps - 1) else BORDER
                card.line.width = Pt(1.8 if si in (0, n_steps - 1) else 1.0)

                badge = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(bx + (box_w - 0.56) / 2), Inches(top_y + 0.2), Inches(0.56), Inches(0.56))
                badge.fill.solid()
                badge.fill.fore_color.rgb = theme["accent"] if si < n_steps - 1 else GREEN_DARK
                badge.line.fill.background()
                btf = badge.text_frame
                btf.vertical_anchor = MSO_ANCHOR.MIDDLE
                bp = btf.paragraphs[0]
                bp.text = str(si + 1)
                bp.font.size = Pt(15)
                bp.font.bold = True
                bp.font.color.rgb = WHITE
                bp.alignment = PP_ALIGN.CENTER

                tb = slide.shapes.add_textbox(Inches(bx + 0.16), Inches(top_y + 0.92), Inches(box_w - 0.32), Inches(box_h - 1.1))
                tf = tb.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.TOP
                _write_rich_bullet(
                    tf.paragraphs[0], btxt,
                    lead_color=theme["primary"], body_color=BODY_INK,
                    size_pt=13.0 if n_steps >= 4 else 14.5, ar=ar, align=align,
                )

                if si < n_steps - 1:
                    ax = (bx - arrow_w + 0.06) if ar else (bx + box_w + 0.06)
                    arrow_shape = MSO_SHAPE.LEFT_ARROW if ar else MSO_SHAPE.RIGHT_ARROW
                    arr = slide.shapes.add_shape(arrow_shape, Inches(ax), Inches(top_y + box_h / 2 - 0.2), Inches(arrow_w - 0.12), Inches(0.4))
                    arr.fill.solid()
                    arr.fill.fore_color.rgb = theme["accent"]
                    arr.line.fill.background()

            if takeaway:
                _add_takeaway_banner(slide, takeaway, theme, ar, align)

        # -----------------------------------------------------------------
        # LAYOUT A: split_visual — Stacked Editorial Insight Cards + Medical Visual & Stat Panel
        # -----------------------------------------------------------------
        elif layout == "split_visual":
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker, ar=ar, align=align,
            )
            illus_png = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])
            vis_x = Inches(0.6) if ar else Inches(8.85)
            vis_w = Inches(3.88)
            cards_x = Inches(4.78) if ar else Inches(0.6)
            cards_w = Inches(7.95)
            body_h = Inches(4.65) if takeaway else Inches(5.38)

            # Visual Panel
            vis_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, vis_x, Inches(1.64), vis_w, body_h)
            vis_card.fill.solid()
            vis_card.fill.fore_color.rgb = theme["soft"]
            vis_card.line.color.rgb = BORDER
            vis_card.line.width = Pt(1)

            pic_size = Inches(2.95) if (key_stat or takeaway) else Inches(3.25)
            slide.shapes.add_picture(
                illus_png,
                vis_x + (vis_w - pic_size) / 2,
                Inches(1.85),
                width=pic_size,
                height=pic_size,
            )

            if key_stat:
                stat_box = slide.shapes.add_shape(
                    MSO_SHAPE.ROUNDED_RECTANGLE, vis_x + Inches(0.28), Inches(1.64) + body_h - Inches(1.25), vis_w - Inches(0.56), Inches(1.05)
                )
                stat_box.fill.solid()
                stat_box.fill.fore_color.rgb = theme["primary"]
                stat_box.line.fill.background()
                stf = stat_box.text_frame
                stf.word_wrap = True
                stf.vertical_anchor = MSO_ANCHOR.MIDDLE
                sp1 = stf.paragraphs[0]
                sp1.text = key_stat
                sp1.font.size = Pt(20)
                sp1.font.bold = True
                sp1.font.color.rgb = MINT
                sp1.alignment = PP_ALIGN.CENTER
                if key_stat_label:
                    sp2 = stf.add_paragraph()
                    sp2.text = key_stat_label
                    sp2.font.size = Pt(10.5)
                    sp2.font.color.rgb = WHITE
                    sp2.alignment = PP_ALIGN.CENTER
            else:
                cap = slide.shapes.add_textbox(vis_x + Inches(0.25), Inches(1.64) + body_h - Inches(1.0), vis_w - Inches(0.5), Inches(0.85))
                ctf = cap.text_frame
                ctf.word_wrap = True
                cp = ctf.paragraphs[0]
                cp.text = slide_title[:68]
                cp.font.size = Pt(13)
                cp.font.bold = True
                cp.font.color.rgb = theme["primary"]
                cp.alignment = PP_ALIGN.CENTER

            # Stacked Editorial Insight Cards (one crisp card per bullet)
            shown = bullets[:5]
            n_cards = max(1, len(shown))
            gap_in = 0.14
            each_h = (body_h.inches - gap_in * (n_cards - 1)) / n_cards
            font_sz = 15.5 if n_cards <= 3 else (14.0 if n_cards == 4 else 12.5)
            for bi, btxt in enumerate(shown):
                cy_in = 1.64 + bi * (each_h + gap_in)
                icard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cards_x, Inches(cy_in), cards_w, Inches(each_h))
                icard.fill.solid()
                icard.fill.fore_color.rgb = WHITE
                icard.line.color.rgb = BORDER
                icard.line.width = Pt(1)

                bar_x = (cards_x + cards_w - Inches(0.11)) if ar else cards_x
                cbar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, bar_x, Inches(cy_in + 0.12), Inches(0.11), Inches(max(0.3, each_h - 0.24)))
                cbar.fill.solid()
                cbar.fill.fore_color.rgb = theme["accent"]
                cbar.line.fill.background()

                tb = slide.shapes.add_textbox(
                    cards_x + (Inches(0.22) if ar else Inches(0.3)),
                    Inches(cy_in + 0.08),
                    cards_w - Inches(0.55),
                    Inches(max(0.4, each_h - 0.16)),
                )
                tf = tb.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                _write_rich_bullet(
                    tf.paragraphs[0], btxt,
                    lead_color=theme["primary"], body_color=BODY_INK,
                    size_pt=font_sz, ar=ar, align=align,
                )
            _add_takeaway_banner(slide, takeaway, theme, ar, align)

        # -----------------------------------------------------------------
        # LAYOUT B: bento — NotebookLM 2x2 or 3-Column Bento Grid + Takeaway
        # -----------------------------------------------------------------
        elif layout == "bento":
            mini_png = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker, ar=ar, align=align, motif_png=mini_png,
            )
            # Group into 3 or 4 clean bento cards
            cards_content = list(bullets[:4])
            if len(bullets) > 4:
                cards_content[3] = cards_content[3] + "\n• " + "\n• ".join(bullets[4:])
            n = max(1, len(cards_content))
            top_y = 1.66
            total_h = 4.62 if takeaway else 5.36
            total_w = 12.133
            gap = 0.22

            if n <= 3:
                cols, rows = n, 1
            else:
                cols, rows = 2, 2

            cw = (total_w - gap * (cols - 1)) / cols
            ch = (total_h - gap * (rows - 1)) / rows
            accent_cycle = [theme["accent"], THEMES[(idx) % len(THEMES)]["accent"], THEMES[(idx + 1) % len(THEMES)]["accent"], theme["primary"]]

            for ci, btxt in enumerate(cards_content):
                r_idx = ci // cols
                c_idx = ci % cols
                if ar:
                    c_idx = (cols - 1) - c_idx
                cx_in = 0.6 + c_idx * (cw + gap)
                cy_in = top_y + r_idx * (ch + gap)

                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(cx_in), Inches(cy_in), Inches(cw), Inches(ch))
                card.fill.solid()
                card.fill.fore_color.rgb = WHITE
                card.line.color.rgb = BORDER
                card.line.width = Pt(1)

                top_c = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(cx_in), Inches(cy_in), Inches(cw), Inches(0.11))
                top_c.fill.solid()
                top_c.fill.fore_color.rgb = accent_cycle[ci % len(accent_cycle)]
                top_c.line.fill.background()

                # Editorial index badge (01, 02, ...)
                num_x = (cx_in + cw - 0.72) if ar else (cx_in + 0.24)
                nb = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(num_x), Inches(cy_in + 0.24), Inches(0.48), Inches(0.36))
                nb.fill.solid()
                nb.fill.fore_color.rgb = theme["soft"]
                nb.line.fill.background()
                ntf = nb.text_frame
                ntf.vertical_anchor = MSO_ANCHOR.MIDDLE
                np = ntf.paragraphs[0]
                np.text = f"{ci + 1:02d}"
                np.font.size = Pt(12)
                np.font.bold = True
                np.font.color.rgb = accent_cycle[ci % len(accent_cycle)]
                np.alignment = PP_ALIGN.CENTER

                lead, rest = _split_lead_bullet(btxt)
                tb = slide.shapes.add_textbox(Inches(cx_in + 0.24), Inches(cy_in + 0.7), Inches(cw - 0.48), Inches(max(0.8, ch - 0.85)))
                tf = tb.text_frame
                tf.word_wrap = True
                if lead:
                    p1 = tf.paragraphs[0]
                    p1.text = lead
                    p1.font.size = Pt(16 if rows == 1 else 15)
                    p1.font.bold = True
                    p1.font.color.rgb = theme["primary"]
                    p1.space_after = Pt(6)
                    _apply_dir(p1, ar, align)
                    p2 = tf.add_paragraph()
                    p2.text = rest
                    p2.font.size = Pt(14 if rows == 1 else 13)
                    p2.font.color.rgb = BODY_INK
                    _apply_dir(p2, ar, align)
                else:
                    p1 = tf.paragraphs[0]
                    p1.text = rest
                    p1.font.size = Pt(14.5 if rows == 1 else 13.5)
                    p1.font.color.rgb = BODY_INK
                    _apply_dir(p1, ar, align)

            _add_takeaway_banner(slide, takeaway or (f"{key_stat} — {key_stat_label}" if key_stat else ""), theme, ar, align)

        # -----------------------------------------------------------------
        # LAYOUT C: timeline — Clinical Step-by-Step Pathway Flowchart
        # -----------------------------------------------------------------
        elif layout == "timeline":
            mini_png = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker, ar=ar, align=align, motif_png=mini_png,
            )
            steps = bullets[:4] or [slide_title]
            if len(bullets) > 4:
                steps[3] = steps[3] + "\n• " + "\n• ".join(bullets[4:])
            n = len(steps)
            arrow_w = 0.34
            total_w = 12.133
            step_w = (total_w - arrow_w * (n - 1)) / n
            top_y = 2.0
            card_h = 4.22 if takeaway else 4.92

            # Connecting horizontal timeline rail behind circular step badges
            rail = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1.2), Inches(top_y + 0.36), Inches(10.9), Inches(0.06))
            rail.fill.solid()
            rail.fill.fore_color.rgb = theme["pill_bg"]
            rail.line.fill.background()

            step_colors = [theme["primary"], theme["accent"], RGBColor(37, 99, 235), RGBColor(5, 150, 105)]
            for si, stxt in enumerate(steps):
                col_pos = (n - 1 - si) if ar else si
                sx_in = 0.6 + col_pos * (step_w + arrow_w)
                scol = step_colors[si % len(step_colors)]

                # Circular numbered step node
                circ = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(sx_in + step_w / 2 - 0.36), Inches(top_y), Inches(0.72), Inches(0.72))
                circ.fill.solid()
                circ.fill.fore_color.rgb = scol
                circ.line.color.rgb = WHITE
                circ.line.width = Pt(3)
                ctf = circ.text_frame
                ctf.vertical_anchor = MSO_ANCHOR.MIDDLE
                cp = ctf.paragraphs[0]
                cp.text = str(si + 1)
                cp.font.size = Pt(18)
                cp.font.bold = True
                cp.font.color.rgb = WHITE
                cp.alignment = PP_ALIGN.CENTER

                # Step card below node
                scard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(sx_in), Inches(top_y + 0.92), Inches(step_w), Inches(card_h - 0.92))
                scard.fill.solid()
                scard.fill.fore_color.rgb = WHITE
                scard.line.color.rgb = BORDER
                scard.line.width = Pt(1)

                sbar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(sx_in), Inches(top_y + 0.92), Inches(step_w), Inches(0.09))
                sbar.fill.solid()
                sbar.fill.fore_color.rgb = scol
                sbar.line.fill.background()

                lead, rest = _split_lead_bullet(stxt)
                tb = slide.shapes.add_textbox(Inches(sx_in + 0.18), Inches(top_y + 1.12), Inches(step_w - 0.36), Inches(card_h - 1.24))
                tf = tb.text_frame
                tf.word_wrap = True
                step_lbl = tf.paragraphs[0]
                step_lbl.text = (f"الخطوة {si + 1}" if ar else f"STEP {si + 1}")
                step_lbl.font.size = Pt(10.5)
                step_lbl.font.bold = True
                step_lbl.font.color.rgb = scol
                step_lbl.space_after = Pt(4)
                _apply_dir(step_lbl, ar, align)

                if lead:
                    p_h = tf.add_paragraph()
                    p_h.text = lead
                    p_h.font.size = Pt(14.5)
                    p_h.font.bold = True
                    p_h.font.color.rgb = INK
                    p_h.space_after = Pt(5)
                    _apply_dir(p_h, ar, align)
                p_b = tf.add_paragraph()
                p_b.text = rest
                p_b.font.size = Pt(13 if n >= 4 else 14)
                p_b.font.color.rgb = BODY_INK
                _apply_dir(p_b, ar, align)

                # Directional arrow between cards
                if si < n - 1:
                    arr_x = (sx_in - arrow_w + 0.04) if ar else (sx_in + step_w + 0.04)
                    arr = slide.shapes.add_textbox(Inches(arr_x), Inches(top_y + 2.2), Inches(arrow_w - 0.08), Inches(0.5))
                    ap = arr.text_frame.paragraphs[0]
                    ap.text = "←" if ar else "→"
                    ap.font.size = Pt(20)
                    ap.font.bold = True
                    ap.font.color.rgb = theme["accent"]
                    ap.alignment = PP_ALIGN.CENTER

            _add_takeaway_banner(slide, takeaway or (f"{key_stat} — {key_stat_label}" if key_stat else ""), theme, ar, align)

        # -----------------------------------------------------------------
        # LAYOUT D: comparison — Styled Native PowerPoint Table + Medical Visual Card
        # -----------------------------------------------------------------
        elif layout == "comparison":
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker, ar=ar, align=align,
            )
            illus_png = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])
            vis_x = Inches(0.6) if ar else Inches(9.28)
            vis_w = Inches(3.45)
            tbl_x = Inches(4.32) if ar else Inches(0.6)
            tbl_w = Inches(8.41)
            body_h = Inches(4.62) if takeaway else Inches(5.32)

            # Side Medical Visual + Key Stat Card
            vis_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, vis_x, Inches(1.66), vis_w, body_h)
            vis_card.fill.solid()
            vis_card.fill.fore_color.rgb = theme["soft"]
            vis_card.line.color.rgb = BORDER
            vis_card.line.width = Pt(1)
            slide.shapes.add_picture(illus_png, vis_x + Inches(0.32), Inches(1.92), width=Inches(2.8), height=Inches(2.8))

            cap_t = slide.shapes.add_textbox(vis_x + Inches(0.22), Inches(4.85), vis_w - Inches(0.44), Inches(1.2))
            ctf = cap_t.text_frame
            ctf.word_wrap = True
            cp = ctf.paragraphs[0]
            cp.text = key_stat if key_stat else slide_title[:65]
            cp.font.size = Pt(17 if key_stat else 13)
            cp.font.bold = True
            cp.font.color.rgb = theme["primary"]
            cp.alignment = PP_ALIGN.CENTER
            if key_stat and key_stat_label:
                cp2 = ctf.add_paragraph()
                cp2.text = key_stat_label
                cp2.font.size = Pt(11.5)
                cp2.font.color.rgb = MUTED
                cp2.alignment = PP_ALIGN.CENTER

            # Build structured rows either from LLM table or auto-split bullets
            headers: list[str] = []
            rows_data: list[list[str]] = []
            if table_data and isinstance(table_data.get("headers"), list) and isinstance(table_data.get("rows"), list):
                headers = [str(h).strip()[:40] for h in table_data["headers"][:4] if str(h).strip()]
                for r in table_data["rows"][:6]:
                    if isinstance(r, list) and r:
                        row_cells = [str(c).strip()[:150] for c in r[:len(headers)]]
                        while len(row_cells) < len(headers):
                            row_cells.append("—")
                        rows_data.append(row_cells)
            if not headers or not rows_data:
                headers = (["المحور السريري", "التفاصيل والمعايير الموثّقة"] if ar else ["Clinical Feature", "Evidence-Based Details"])
                for bi, btxt in enumerate(bullets[:5], start=1):
                    lead, rest = _split_lead_bullet(btxt)
                    rows_data.append([lead or (f"المعيار {bi}" if ar else f"Criterion {bi}"), rest])

            n_rows = len(rows_data) + 1
            n_cols = len(headers)
            tbl_shape = slide.shapes.add_table(n_rows, n_cols, tbl_x, Inches(1.66), tbl_w, body_h)
            tbl = tbl_shape.table
            if n_cols == 2:
                tbl.columns[0].width = Inches(2.85)
                tbl.columns[1].width = Inches(5.56)
            else:
                col_w = int(tbl_w / n_cols)
                for ci in range(n_cols):
                    tbl.columns[ci].width = col_w

            # Header row
            for ci, htxt in enumerate(headers):
                col_idx = (n_cols - 1 - ci) if ar else ci
                cell = tbl.cell(0, col_idx)
                cell.fill.solid()
                cell.fill.fore_color.rgb = theme["primary"]
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = cell.text_frame.paragraphs[0]
                p.text = htxt
                p.font.size = Pt(13.5)
                p.font.bold = True
                p.font.color.rgb = WHITE
                _apply_dir(p, ar, align)

            # Data rows with crisp zebra tinting
            for ri, rvals in enumerate(rows_data, start=1):
                row_bg = WHITE if ri % 2 == 1 else theme["soft"]
                for ci, val in enumerate(rvals):
                    col_idx = (n_cols - 1 - ci) if ar else ci
                    cell = tbl.cell(ri, col_idx)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = row_bg
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p = cell.text_frame.paragraphs[0]
                    p.text = val
                    p.font.size = Pt(12.5 if len(rows_data) >= 5 else 13.5)
                    p.font.bold = (ci == 0)
                    p.font.color.rgb = theme["primary"] if ci == 0 else BODY_INK
                    _apply_dir(p, ar, align)

            _add_takeaway_banner(slide, takeaway, theme, ar, align)

        # -----------------------------------------------------------------
        # LAYOUT E: spotlight — High-Contrast Navy Spotlight Panel + Clinical Pearls / Red Flags
        # -----------------------------------------------------------------
        else:
            _add_slide_header(
                slide, theme=theme, idx=idx, total_slides=total_slides,
                title=slide_title, kicker=kicker, ar=ar, align=align,
            )
            illus_png = _render_medical_illustration(
                motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"], dark_bg=True
            )
            spot_x = Inches(0.6) if ar else Inches(8.6)
            spot_w = Inches(4.13)
            list_x = Inches(5.0) if ar else Inches(0.6)
            list_w = Inches(7.73)
            body_h = Inches(5.36)

            # Deep Navy Spotlight Panel
            spot = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, spot_x, Inches(1.64), spot_w, body_h)
            spot.fill.solid()
            spot.fill.fore_color.rgb = theme["primary"]
            spot.line.fill.background()

            slide.shapes.add_picture(illus_png, spot_x + Inches(0.56), Inches(1.88), width=Inches(3.0), height=Inches(3.0))

            sp_box = slide.shapes.add_textbox(spot_x + Inches(0.32), Inches(5.02), spot_w - Inches(0.64), Inches(1.8))
            stf = sp_box.text_frame
            stf.word_wrap = True
            p_stat = stf.paragraphs[0]
            p_stat.text = key_stat or ("لؤلؤة سريرية" if ar else "KEY CLINICAL PEARL")
            p_stat.font.size = Pt(22 if key_stat else 13)
            p_stat.font.bold = True
            p_stat.font.color.rgb = MINT
            p_stat.alignment = PP_ALIGN.CENTER
            p_desc = stf.add_paragraph()
            p_desc.text = (key_stat_label or takeaway or slide_title)[:130]
            p_desc.font.size = Pt(12.5)
            p_desc.font.color.rgb = WHITE
            p_desc.space_before = Pt(6)
            p_desc.alignment = PP_ALIGN.CENTER

            # Stacked Pearl / Red-Flag Cards
            shown = bullets[:5]
            n_p = max(1, len(shown))
            gap_in = 0.14
            each_h = (body_h.inches - gap_in * (n_p - 1)) / n_p
            font_sz = 15.0 if n_p <= 3 else (13.5 if n_p == 4 else 12.5)
            for bi, btxt in enumerate(shown):
                cy_in = 1.64 + bi * (each_h + gap_in)
                is_alert = any(w in btxt.lower() for w in (
                    "red flag", "contraindic", "avoid", "danger", "urgent", "emergency", "fatal",
                    "ممنوع", "خطر", "تحذير", "حرج", "مضاد استطباب",
                ))
                pcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, list_x, Inches(cy_in), list_w, Inches(each_h))
                pcard.fill.solid()
                pcard.fill.fore_color.rgb = CORAL_BG if is_alert else WHITE
                pcard.line.color.rgb = CORAL if is_alert else BORDER
                pcard.line.width = Pt(1.2 if is_alert else 1)

                badge_x = (list_x + list_w - Inches(0.62)) if ar else (list_x + Inches(0.18))
                ic_b = slide.shapes.add_shape(MSO_SHAPE.OVAL, badge_x, Inches(cy_in + each_h / 2 - 0.21), Inches(0.42), Inches(0.42))
                ic_b.fill.solid()
                ic_b.fill.fore_color.rgb = CORAL if is_alert else theme["accent"]
                ic_b.line.fill.background()
                itf = ic_b.text_frame
                itf.vertical_anchor = MSO_ANCHOR.MIDDLE
                ip = itf.paragraphs[0]
                ip.text = "!" if is_alert else "✓"
                ip.font.size = Pt(13)
                ip.font.bold = True
                ip.font.color.rgb = WHITE
                ip.alignment = PP_ALIGN.CENTER

                tb = slide.shapes.add_textbox(
                    list_x + (Inches(0.22) if ar else Inches(0.76)),
                    Inches(cy_in + 0.08),
                    list_w - Inches(0.98),
                    Inches(max(0.4, each_h - 0.16)),
                )
                tf = tb.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                _write_rich_bullet(
                    tf.paragraphs[0], btxt,
                    lead_color=CORAL if is_alert else theme["primary"],
                    body_color=BODY_INK, size_pt=font_sz, ar=ar, align=align,
                )

        # Explicitly NO speaker notes on any slide (user preference: clean slides only!)

    # =========================================================================
    # 3. Final Academic References Slide (Clean 2-Column Editorial Citations)
    # =========================================================================
    ref_slide = presentation.slides.add_slide(blank_layout)
    rbg = ref_slide.background.fill
    rbg.solid()
    rbg.fore_color.rgb = CANVAS_WARM

    _add_slide_header(
        ref_slide,
        theme=cover_theme,
        idx=len(slides_data) + 1,
        total_slides=total_slides,
        title=("المراجع والمصادر الموثّقة" if ar else "Verified References & Sources"),
        kicker=("المصادر المعتمدة" if ar else "REFERENCES"),
        ar=ar,
        align=align,
    )

    unique_citations = []
    for s in (result.get("sources") or []):
        c = s.get("citation") or f"{s.get('filename') or s['title']} · Page {s['page']}"
        if c not in unique_citations:
            unique_citations.append(c)

    ref_card = ref_slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.6), Inches(1.68), Inches(12.133), Inches(5.35))
    ref_card.fill.solid()
    ref_card.fill.fore_color.rgb = WHITE
    ref_card.line.color.rgb = BORDER
    ref_card.line.width = Pt(1)

    cites = unique_citations[:20]
    if len(cites) <= 8:
        r_body = ref_slide.shapes.add_textbox(Inches(0.95), Inches(1.96), Inches(11.4), Inches(4.85))
        rf = r_body.text_frame
        rf.word_wrap = True
        for i, c in enumerate(cites, start=1):
            p = rf.paragraphs[0] if i == 1 else rf.add_paragraph()
            p.text = f"{i}.  {c}"
            p.font.size = Pt(15)
            p.font.color.rgb = INK
            p.space_after = Pt(10)
            _apply_dir(p, ar, align)
    else:
        mid = math.ceil(len(cites) / 2)
        col_pairs = [(cites[:mid], 1), (cites[mid:], mid + 1)]
        for ci_col, (chunk, start_num) in enumerate(col_pairs):
            cx_pos = Inches(6.85) if (ar and ci_col == 0) or (not ar and ci_col == 1) else Inches(0.9)
            r_body = ref_slide.shapes.add_textbox(cx_pos, Inches(1.95), Inches(5.55), Inches(4.85))
            rf = r_body.text_frame
            rf.word_wrap = True
            for offset, c in enumerate(chunk):
                p = rf.paragraphs[0] if offset == 0 else rf.add_paragraph()
                p.text = f"{start_num + offset}.  {c}"
                p.font.size = Pt(13)
                p.font.color.rgb = INK
                p.space_after = Pt(7)
                _apply_dir(p, ar, align)

    slug = re.sub(r"[^a-zA-Z0-9]+", "-", deck_title).strip("-").lower()[:40]
    download_name = f"MedReferenceAI-{slug}.pptx" if slug else "MedReferenceAI-presentation.pptx"

    output = BytesIO()
    presentation.save(output)
    output.seek(0)
    return output, download_name


def build_clinical_case_pptx(result: dict) -> tuple[BytesIO, str]:
    """One-Click Clinical Case → Morning Meeting / Board Presentation (.pptx) builder."""
    ar = result.get("lang") == "ar" or bool(re.search(r"[\u0600-\u06FF]", result.get("title") or ""))
    align = PP_ALIGN.RIGHT if ar else PP_ALIGN.LEFT
    theme = THEMES[0]

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    blank = presentation.slide_layouts[6]

    title = str(result.get("title") or ("عرض حالة سريرية للميتنج" if ar else "Morning Meeting Case Presentation")).strip()[:130]
    prob = str(result.get("problem_representation") or "").strip()

    # 1. Cover Slide
    cover = presentation.slides.add_slide(blank)
    bg = cover.background.fill
    bg.solid()
    bg.fore_color.rgb = theme["primary"]

    bar = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.24))
    bar.fill.solid()
    bar.fill.fore_color.rgb = theme["accent"]
    bar.line.fill.background()

    hero_png = _render_medical_illustration(
        _pick_visual_motif(title + " " + prob),
        theme["rgb_primary"],
        theme["rgb_accent"],
        theme["rgb_soft"],
    )
    cover.shapes.add_picture(hero_png, Inches(0.75) if ar else Inches(8.85), Inches(1.55), width=Inches(3.75), height=Inches(3.75))

    tx = Inches(4.9) if ar else Inches(0.85)
    tw = Inches(7.6)

    eyebrow = cover.shapes.add_textbox(tx, Inches(0.95), tw, Inches(0.55))
    ep = eyebrow.text_frame.paragraphs[0]
    ep.text = "✚  MedReference AI · " + ("عرض حالة للميتنج والبورد" if ar else "Morning Meeting & Board Case")
    ep.font.size = Pt(15)
    ep.font.bold = True
    ep.font.color.rgb = MINT
    _apply_dir(ep, ar, align)

    tbox = cover.shapes.add_textbox(tx, Inches(1.85), tw, Inches(2.1))
    tbox.text_frame.word_wrap = True
    tp = tbox.text_frame.paragraphs[0]
    tp.text = title
    tp.font.size = Pt(34 if len(title) < 60 else 26)
    tp.font.bold = True
    tp.font.color.rgb = WHITE
    _apply_dir(tp, ar, align)

    if prob:
        pbox = cover.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, tx, Inches(4.2), tw, Inches(2.1))
        pbox.fill.solid()
        pbox.fill.fore_color.rgb = RGBColor(19, 77, 107)
        pbox.line.color.rgb = theme["accent"]
        pbox.line.width = Pt(1.5)
        ptf = pbox.text_frame
        ptf.word_wrap = True
        pp = ptf.paragraphs[0]
        pp.text = prob[:420]
        pp.font.size = Pt(16)
        pp.font.color.rgb = WHITE
        _apply_dir(pp, ar, align)

    def _add_header(slide, heading: str, s_theme: dict):
        sbg = slide.background.fill
        sbg.solid()
        sbg.fore_color.rgb = ICE
        hb = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.18))
        hb.fill.solid()
        hb.fill.fore_color.rgb = s_theme["primary"]
        hb.line.fill.background()
        st = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.18), Inches(13.333), Inches(0.08))
        st.fill.solid()
        st.fill.fore_color.rgb = s_theme["accent"]
        st.line.fill.background()
        tb = slide.shapes.add_textbox(Inches(0.75), Inches(0.22), Inches(11.8), Inches(0.8))
        tb.text_frame.word_wrap = True
        p = tb.text_frame.paragraphs[0]
        p.text = heading[:120]
        p.font.size = Pt(24)
        p.font.bold = True
        p.font.color.rgb = WHITE
        _apply_dir(p, ar, align)

    # 2. Abnormal Labs Table Slide (Native Editable PowerPoint Table!)
    abnormal_rows = result.get("abnormal_table") or []
    if abnormal_rows:
        s_lab = presentation.slides.add_slide(blank)
        _add_header(s_lab, "القيم المخبرية غير الطبيعية والحرجة" if ar else "Abnormal & Critical Laboratory Findings", THEMES[1])
        display_rows = abnormal_rows[:10]
        tbl_shape = s_lab.shapes.add_table(len(display_rows) + 1, 5, Inches(0.55), Inches(1.55), Inches(12.23), Inches(5.35))
        tbl = tbl_shape.table
        headers = (
            ["التفسير المختصر", "التنبيه", "المرجعي", "القيمة", "الفحص"]
            if ar
            else ["Test", "Value", "Reference", "Flag", "Interpretation"]
        )
        widths = [Inches(4.3), Inches(1.3), Inches(1.8), Inches(2.0), Inches(2.83)] if ar else [Inches(2.6), Inches(1.9), Inches(1.8), Inches(1.3), Inches(4.63)]
        for c_i, w in enumerate(widths):
            tbl.columns[c_i].width = w
        for c_i, h_text in enumerate(headers):
            cell = tbl.cell(0, c_i)
            cell.fill.solid()
            cell.fill.fore_color.rgb = THEMES[1]["primary"]
            p = cell.text_frame.paragraphs[0]
            p.text = h_text
            p.font.size = Pt(13)
            p.font.bold = True
            p.font.color.rgb = WHITE
            _apply_dir(p, ar, align)
        for r_i, row in enumerate(display_rows, start=1):
            flag = str(row.get("flag") or "ABNORMAL").upper()
            vals = (
                [row.get("interpretation") or "", flag, row.get("reference") or "—", row.get("value") or "", row.get("test") or ""]
                if ar
                else [row.get("test") or "", row.get("value") or "", row.get("reference") or "—", flag, row.get("interpretation") or ""]
            )
            for c_i, v in enumerate(vals):
                cell = tbl.cell(r_i, c_i)
                cell.fill.solid()
                is_flag_col = (c_i == 1 and ar) or (c_i == 3 and not ar)
                if is_flag_col:
                    cell.fill.fore_color.rgb = CORAL_BG if flag in ("HIGH", "CRITICAL") else AMBER_BG
                else:
                    cell.fill.fore_color.rgb = WHITE if r_i % 2 == 1 else ICE
                p = cell.text_frame.paragraphs[0]
                p.text = str(v)[:140]
                p.font.size = Pt(12)
                p.font.bold = is_flag_col
                p.font.color.rgb = CORAL if (is_flag_col and flag in ("HIGH", "CRITICAL")) else (AMBER_DARK if is_flag_col else INK)
                _apply_dir(p, ar, align)

    # 3. Serial Lab Trends Slide (if multi-date comparison present)
    trends = result.get("trends_table") or []
    if trends:
        s_tr = presentation.slides.add_slide(blank)
        _add_header(s_tr, "مقارنة الفحوصات التسلسلية (التغيّر عبر الزمن)" if ar else "Serial Laboratory Trends Comparison", THEMES[2])
        show_t = trends[:10]
        t_shape = s_tr.shapes.add_table(len(show_t) + 1, 5, Inches(0.55), Inches(1.55), Inches(12.23), Inches(5.35))
        t_tbl = t_shape.table
        t_headers = (
            ["التنبيه السريري", "التغيّر", "الحالي", "السابق", "الفحص"]
            if ar
            else ["Test", "Previous", "Current", "Delta", "Clinical Alert"]
        )
        for c_i, h_text in enumerate(t_headers):
            cell = t_tbl.cell(0, c_i)
            cell.fill.solid()
            cell.fill.fore_color.rgb = THEMES[2]["primary"]
            p = cell.text_frame.paragraphs[0]
            p.text = h_text
            p.font.size = Pt(13)
            p.font.bold = True
            p.font.color.rgb = WHITE
            _apply_dir(p, ar, align)
        for r_i, tr in enumerate(show_t, start=1):
            vals = (
                [tr.get("alert") or "", tr.get("delta") or "", tr.get("current") or "", tr.get("previous") or "", tr.get("test") or ""]
                if ar
                else [tr.get("test") or "", tr.get("previous") or "", tr.get("current") or "", tr.get("delta") or "", tr.get("alert") or ""]
            )
            for c_i, v in enumerate(vals):
                cell = t_tbl.cell(r_i, c_i)
                cell.fill.solid()
                cell.fill.fore_color.rgb = WHITE if r_i % 2 == 1 else ICE
                p = cell.text_frame.paragraphs[0]
                p.text = str(v)[:140]
                p.font.size = Pt(12)
                p.font.color.rgb = INK
                _apply_dir(p, ar, align)

    # 4. Clinical Sections Slides
    for idx, sec in enumerate(result.get("sections") or [], start=1):
        items = [str(x).strip() for x in (sec.get("items") or []) if str(x).strip()]
        if not items:
            continue
        s_theme = THEMES[idx % len(THEMES)]
        slide = presentation.slides.add_slide(blank)
        _add_header(slide, str(sec.get("heading") or f"Section {idx}"), s_theme)

        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(1.58), Inches(12.03), Inches(5.38))
        card.fill.solid()
        card.fill.fore_color.rgb = WHITE
        card.line.color.rgb = BORDER
        card.line.width = Pt(1)

        tb = slide.shapes.add_textbox(Inches(0.95), Inches(1.85), Inches(11.4), Inches(4.85))
        tf = tb.text_frame
        tf.word_wrap = True
        fs = Pt(18 if len(items) <= 5 else 15)
        for i, item in enumerate(items[:10]):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = f"▸  {item}"
            p.font.size = fs
            p.font.color.rgb = INK
            p.space_after = Pt(10)
            _apply_dir(p, ar, align)

    # 5. Renal/Hepatic Drug Dosing Safety Alerts Slide (if triggered)
    dosing = result.get("dosing_alerts") or []
    if dosing:
        s_dose = presentation.slides.add_slide(blank)
        _add_header(s_dose, "تنبيهات السلامة الدوائية وتعديل الجرعات (كلى / كبد)" if ar else "Renal & Hepatic Drug Safety Alerts", THEMES[3])
        card = s_dose.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(1.58), Inches(12.03), Inches(5.38))
        card.fill.solid()
        card.fill.fore_color.rgb = CORAL_BG
        card.line.color.rgb = CORAL
        card.line.width = Pt(1.5)
        tb = s_dose.shapes.add_textbox(Inches(0.95), Inches(1.85), Inches(11.4), Inches(4.85))
        tf = tb.text_frame
        tf.word_wrap = True
        for i, al in enumerate(dosing[:8]):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            drug = al.get("drug") or ""
            msg = al.get("message_ar") if ar else al.get("message_en")
            p.text = f"⚠  {drug}: {msg}"
            p.font.size = Pt(17)
            p.font.color.rgb = INK
            p.space_after = Pt(12)
            _apply_dir(p, ar, align)

    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower()[:40]
    download_name = f"MedReferenceAI-Case-{slug}.pptx" if slug else "MedReferenceAI-Case-Meeting.pptx"

    out = BytesIO()
    presentation.save(out)
    out.seek(0)
    return out, download_name
