"""Rich visual, fully editable medical PowerPoint (.pptx) generator.

Builds:
1. Evidence-based Topic Presentations (`build_topic_presentation_pptx`) with:
   - Modern medical color palettes & clean card hierarchy (NO yellow/distracting bottom strips!)
   - Topic-matched crisp vector medical illustrations rendered via Pillow (ECG/Heart, Lungs,
     Kidney, Blood Cells, Glucose Curve, Brain/Neuro, Pharmacology Rx, Lab Chart, Medical Cross)
   - Numbered visual bullet pills + 100% native editable titles, bullets, and Presenter Speaker Notes
   - Automatic Arabic RTL (`rtl="1"`) and English LTR alignment
   - Final consolidated References slide
2. One-Click Morning Meeting / Board Case Presentations (`build_clinical_case_pptx`) with:
   - Cover slide, Problem Representation callout, organized History & Exam slides,
     color-coded Abnormal Labs native PowerPoint table, Serial Lab Trends slide,
     Renal/Hepatic Dosing Safety slide, and Assessment/Management slides.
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

# Curated medical color themes (cycling cleanly across slides for visual variety)
THEMES = [
    {
        "primary": RGBColor(11, 53, 77),       # Deep Ocean Navy
        "accent": RGBColor(10, 139, 132),      # Vibrant Medical Teal
        "soft": RGBColor(232, 247, 246),       # Soft Mint
        "rgb_primary": (11, 53, 77),
        "rgb_accent": (10, 139, 132),
        "rgb_soft": (232, 247, 246),
    },
    {
        "primary": RGBColor(21, 67, 114),      # Clinical Royal Blue
        "accent": RGBColor(30, 136, 229),      # Sky Medical Blue
        "soft": RGBColor(233, 244, 255),       # Soft Sky
        "rgb_primary": (21, 67, 114),
        "rgb_accent": (30, 136, 229),
        "rgb_soft": (233, 244, 255),
    },
    {
        "primary": RGBColor(24, 78, 72),       # Deep Emerald
        "accent": RGBColor(22, 163, 127),      # Fresh Emerald
        "soft": RGBColor(232, 249, 243),       # Pale Emerald
        "rgb_primary": (24, 78, 72),
        "rgb_accent": (22, 163, 127),
        "rgb_soft": (232, 249, 243),
    },
    {
        "primary": RGBColor(63, 46, 108),      # Academic Indigo
        "accent": RGBColor(108, 92, 231),      # Modern Violet
        "soft": RGBColor(241, 239, 255),       # Soft Lavender
        "rgb_primary": (63, 46, 108),
        "rgb_accent": (108, 92, 231),
        "rgb_soft": (241, 239, 255),
    },
]

WHITE = RGBColor(255, 255, 255)
ICE = RGBColor(245, 249, 251)
INK = RGBColor(23, 43, 56)
MUTED = RGBColor(86, 108, 122)
BORDER = RGBColor(212, 226, 233)
MINT = RGBColor(186, 242, 234)
CORAL = RGBColor(214, 69, 69)
CORAL_BG = RGBColor(254, 236, 236)
AMBER_DARK = RGBColor(154, 92, 12)
AMBER_BG = RGBColor(254, 245, 225)
GREEN_DARK = RGBColor(21, 115, 71)
GREEN_BG = RGBColor(230, 247, 238)


def _apply_dir(paragraph, is_rtl: bool, alignment):
    paragraph.alignment = alignment
    if is_rtl:
        pPr = paragraph._p.get_or_add_pPr()
        pPr.set("rtl", "1")


def _pick_visual_motif(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("heart", "cardio", "ecg", "ekg", "mi", "arrhythmia", "afib", "hypertension", "bp", "القلب", "الضغط", "الذبحة", "الرجفان")):
        return "cardio"
    if any(k in low for k in ("lung", "pulm", "asthma", "copd", "pneumonia", "dyspnea", "spo2", "respir", "الصدر", "الرئة", "التنفس", "الربو")):
        return "pulmo"
    if any(k in low for k in ("kidney", "renal", "nephro", "creatinine", "egfr", "aki", "ckd", "dialysis", "urine", "الكلى", "الكرياتينين", "البول")):
        return "nephro"
    if any(k in low for k in ("blood", "hemato", "anemia", "anaemia", "cbc", "hb", "wbc", "platelet", "coag", "leukemia", "الدم", "فقر الدم", "الهيموجلوبين")):
        return "hemato"
    if any(k in low for k in ("diabet", "dka", "insulin", "glucose", "thyroid", "endocrin", "hba1c", "cortisol", "السكري", "الغدة", "الأنسولين", "الجلوكوز")):
        return "endo"
    if any(k in low for k in ("treat", "therap", "drug", "dose", "pharma", "management", "antibiotic", "diuretic", "علاج", "دواء", "جرعة", "تدبير")):
        return "pharma"
    if any(k in low for k in ("lab", "investigat", "diagnos", "test", "biomarker", "scan", "imaging", "تشخيص", "فحوص", "تحليل", "مختبر")):
        return "labs"
    if any(k in low for k in ("neuro", "stroke", "brain", "seizure", "mening", "أعصاب", "دماغ", "سكتة", "صرع")):
        return "neuro"
    return "clinical"


def _render_medical_illustration(motif: str, primary: tuple[int, int, int], accent: tuple[int, int, int], soft: tuple[int, int, int]) -> BytesIO:
    """Render a crisp 520x520 vector-style medical illustration PNG via Pillow."""
    W, H = 520, 520
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)

    # Soft decorative backdrop circle + subtle accent ring
    d.ellipse((34, 34, W - 34, H - 34), fill=(*soft, 255), outline=(*accent, 110), width=5)
    d.ellipse((68, 68, W - 68, H - 68), fill=(255, 255, 255, 235), outline=(*primary, 40), width=3)

    cx, cy = W // 2, H // 2

    if motif == "cardio":
        # Stylized heart + crisp ECG waveform across center
        r = 66
        d.ellipse((cx - 102, cy - 108, cx + 10, cy + 4), fill=(225, 76, 86, 235))
        d.ellipse((cx - 10, cy - 108, cx + 102, cy + 4), fill=(225, 76, 86, 235))
        d.polygon([(cx - 98, cy - 34), (cx + 98, cy - 34), (cx, cy + 105)], fill=(225, 76, 86, 235))
        ecg = [
            (92, cy + 6), (165, cy + 6), (190, cy - 22), (212, cy + 28),
            (242, cy - 92), (268, cy + 72), (294, cy - 12), (324, cy + 6), (428, cy + 6),
        ]
        d.line(ecg, fill=(255, 255, 255, 255), width=11, joint="curve")
        d.line(ecg, fill=(*primary, 255), width=5, joint="curve")
    elif motif == "pulmo":
        # Trachea + left & right lung lobes
        d.rounded_rectangle((cx - 14, cy - 126, cx + 14, cy - 20), radius=8, fill=(*primary, 240))
        d.line([(cx, cy - 38), (cx - 58, cy + 6)], fill=(*primary, 240), width=12)
        d.line([(cx, cy - 38), (cx + 58, cy + 6)], fill=(*primary, 240), width=12)
        d.rounded_rectangle((cx - 122, cy - 55, cx - 22, cy + 108), radius=46, fill=(*accent, 215), outline=(*primary, 255), width=5)
        d.rounded_rectangle((cx + 22, cy - 55, cx + 122, cy + 108), radius=46, fill=(*accent, 215), outline=(*primary, 255), width=5)
        for off in (-92, -62, 62, 92):
            d.ellipse((cx + off - 12, cy + 36, cx + off + 12, cy + 60), fill=(255, 255, 255, 190))
    elif motif == "nephro":
        # Bean-shaped kidneys + filtration arrow bars
        d.rounded_rectangle((cx - 116, cy - 78, cx - 24, cy + 78), radius=44, fill=(190, 74, 86, 225), outline=(*primary, 255), width=5)
        d.rounded_rectangle((cx + 24, cy - 78, cx + 116, cy + 78), radius=44, fill=(190, 74, 86, 225), outline=(*primary, 255), width=5)
        d.ellipse((cx - 46, cy - 26, cx - 8, cy + 26), fill=(255, 255, 255, 255))
        d.ellipse((cx + 8, cy - 26, cx + 46, cy + 26), fill=(255, 255, 255, 255))
        d.line([(cx - 24, cy), (cx - 14, cy + 118)], fill=(*accent, 255), width=10)
        d.line([(cx + 24, cy), (cx + 14, cy + 118)], fill=(*accent, 255), width=10)
        d.rounded_rectangle((cx - 40, cy + 102, cx + 40, cy + 132), radius=14, fill=(*primary, 235))
    elif motif == "hemato":
        # Stylized red blood cells + white blood cell cluster
        for (ox, oy, rad, col) in [
            (-58, -42, 48, (218, 68, 78, 240)),
            (58, -24, 42, (218, 68, 78, 225)),
            (-16, 60, 44, (218, 68, 78, 235)),
            (66, 66, 36, (*accent, 235)),
            (-76, 54, 24, (*primary, 220)),
        ]:
            d.ellipse((cx + ox - rad, cy + oy - rad, cx + ox + rad, cy + oy + rad), fill=col, outline=(255, 255, 255, 220), width=4)
            inner = rad // 2
            d.ellipse((cx + ox - inner, cy + oy - inner, cx + ox + inner, cy + oy + inner), fill=(255, 255, 255, 70))
    elif motif == "endo":
        # Metabolic trend chart + target zone band
        d.rounded_rectangle((cx - 115, cy - 95, cx + 115, cy + 95), radius=18, fill=(255, 255, 255, 255), outline=(*primary, 220), width=5)
        d.rectangle((cx - 108, cy - 18, cx + 108, cy + 36), fill=(*soft, 255))
        pts = [(cx - 94, cy + 62), (cx - 46, cy - 44), (cx + 4, cy + 8), (cx + 52, cy - 12), (cx + 94, cy - 52)]
        d.line(pts, fill=(*accent, 255), width=10, joint="curve")
        for px, py in pts:
            d.ellipse((px - 10, py - 10, px + 10, py + 10), fill=(*primary, 255), outline=(255, 255, 255, 255), width=3)
    elif motif == "pharma":
        # Two-tone medical capsule + shield/check
        d.rounded_rectangle((cx - 110, cy - 42, cx + 110, cy + 42), radius=42, fill=(*accent, 240), outline=(*primary, 255), width=6)
        d.rounded_rectangle((cx - 110, cy - 42, cx + 4, cy + 42), radius=42, fill=(*primary, 245))
        d.rectangle((cx - 26, cy - 40, cx + 4, cy + 40), fill=(*primary, 245))
        d.line([(cx + 4, cy - 40), (cx + 4, cy + 40)], fill=(255, 255, 255, 255), width=5)
        # Small cross badge
        d.ellipse((cx + 44, cy + 34, cx + 116, cy + 106), fill=(22, 163, 127, 255), outline=(255, 255, 255, 255), width=5)
        d.rectangle((cx + 74, cy + 50, cx + 86, cy + 90), fill=(255, 255, 255, 255))
        d.rectangle((cx + 60, cy + 64, cx + 100, cy + 76), fill=(255, 255, 255, 255))
    elif motif == "labs":
        # Test tubes & diagnostic bar chart
        d.rounded_rectangle((cx - 98, cy - 100, cx - 44, cy + 92), radius=24, fill=(255, 255, 255, 255), outline=(*primary, 255), width=6)
        d.rounded_rectangle((cx - 92, cy - 10, cx - 50, cy + 86), radius=18, fill=(*accent, 235))
        d.rectangle((cx - 106, cy - 108, cx - 36, cy - 92), fill=(*primary, 255))
        bars = [(-8, 42, 34, (*accent, 230)), (38, -28, 34, (225, 86, 86, 235)), (84, 10, 34, (*primary, 235))]
        for bx, top_off, bw, col in bars:
            d.rounded_rectangle((cx + bx, cy + top_off, cx + bx + bw, cy + 92), radius=8, fill=col)
        d.line([(cx - 20, cy + 94), (cx + 128, cy + 94)], fill=(*primary, 255), width=5)
    elif motif == "neuro":
        # Stylized brain hemispheres + neural nodes
        d.ellipse((cx - 108, cy - 86, cx + 6, cy + 76), fill=(*accent, 210), outline=(*primary, 255), width=5)
        d.ellipse((cx - 6, cy - 86, cx + 108, cy + 76), fill=(*accent, 210), outline=(*primary, 255), width=5)
        d.line([(cx, cy - 84), (cx, cy + 74)], fill=(255, 255, 255, 255), width=6)
        nodes = [(cx - 56, cy - 30), (cx - 46, cy + 28), (cx + 54, cy - 26), (cx + 46, cy + 30)]
        d.line([nodes[0], nodes[2], nodes[3], nodes[1], nodes[0]], fill=(255, 255, 255, 210), width=4)
        for nx, ny in nodes:
            d.ellipse((nx - 12, ny - 12, nx + 12, ny + 12), fill=(*primary, 255), outline=(255, 255, 255, 255), width=3)
    else:
        # Modern medical cross + pulse arc
        d.rounded_rectangle((cx - 32, cy - 104, cx + 32, cy + 104), radius=18, fill=(*accent, 240))
        d.rounded_rectangle((cx - 104, cy - 32, cx + 104, cy + 32), radius=18, fill=(*accent, 240))
        for deg in range(0, 360, 45):
            rad_a = math.radians(deg)
            px = int(cx + math.cos(rad_a) * 132)
            py = int(cy + math.sin(rad_a) * 132)
            d.ellipse((px - 8, py - 8, px + 8, py + 8), fill=(*primary, 160))

    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def build_topic_presentation_pptx(result: dict, fallback_question: str = "") -> tuple[BytesIO, str]:
    """Generate a colorful, illustrated, fully editable 16:9 PowerPoint (.pptx) without bottom yellow strips."""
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
                    "title": (f"النقطة الرئيسية {idx}" if ar else f"Key Point {idx}"),
                    "bullets": [claim[:500]],
                    "speaker_notes": source.get("quote") or "",
                    "citation": citation,
                    "quote": source.get("quote") or "",
                }
            )

    deck_title = str(result.get("deck_title") or fallback_question or "MedReference AI").strip()[:140]
    deck_subtitle = str(result.get("deck_subtitle") or "").strip() or (
        "عرض تقديمي طبي مصوّر وموثّق من المراجع المحددة"
        if ar
        else "Illustrated evidence-based medical presentation from selected references"
    )
    refs_list = result.get("references_used") or sorted(
        {
            str(s.get("title") or s.get("filename") or "").strip()
            for s in (result.get("sources") or [])
            if s.get("title") or s.get("filename")
        }
    )

    cover_theme = THEMES[0]

    # 1. Visual Cover Slide (Deep Navy + Teal Geometric Panel + Topic Illustration)
    cover = presentation.slides.add_slide(blank_layout)
    cbg = cover.background.fill
    cbg.solid()
    cbg.fore_color.rgb = cover_theme["primary"]

    top_bar = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.22))
    top_bar.fill.solid()
    top_bar.fill.fore_color.rgb = cover_theme["accent"]
    top_bar.line.fill.background()

    # Hero illustration side panel
    hero_motif = _pick_visual_motif(deck_title + " " + deck_subtitle)
    hero_png = _render_medical_illustration(
        hero_motif, cover_theme["rgb_primary"], cover_theme["rgb_accent"], cover_theme["rgb_soft"]
    )
    hero_x = Inches(0.75) if ar else Inches(8.85)
    cover.shapes.add_picture(hero_png, hero_x, Inches(1.55), width=Inches(3.75), height=Inches(3.75))

    text_x = Inches(4.9) if ar else Inches(0.85)
    text_w = Inches(7.6)

    brand_box = cover.shapes.add_textbox(text_x, Inches(0.95), text_w, Inches(0.55))
    bp = brand_box.text_frame.paragraphs[0]
    bp.text = "✚  MedReference AI"
    bp.font.size = Pt(16)
    bp.font.bold = True
    bp.font.color.rgb = MINT
    _apply_dir(bp, ar, align)

    title_box = cover.shapes.add_textbox(text_x, Inches(1.85), text_w, Inches(2.2))
    tf = title_box.text_frame
    tf.word_wrap = True
    tp = tf.paragraphs[0]
    tp.text = deck_title
    tp.font.size = Pt(36 if len(deck_title) < 60 else 28)
    tp.font.bold = True
    tp.font.color.rgb = WHITE
    _apply_dir(tp, ar, align)

    sub_box = cover.shapes.add_textbox(text_x, Inches(4.2), text_w, Inches(1.0))
    sf = sub_box.text_frame
    sf.word_wrap = True
    sp = sf.paragraphs[0]
    sp.text = deck_subtitle
    sp.font.size = Pt(17)
    sp.font.color.rgb = MINT
    _apply_dir(sp, ar, align)

    if refs_list:
        ref_cover = cover.shapes.add_textbox(text_x, Inches(5.45), text_w, Inches(1.1))
        rf = ref_cover.text_frame
        rf.word_wrap = True
        rp = rf.paragraphs[0]
        prefix = "المراجع المعتمدة: " if ar else "References: "
        rp.text = prefix + " · ".join(refs_list[:5])
        rp.font.size = Pt(13)
        rp.font.color.rgb = WHITE
        _apply_dir(rp, ar, align)

    total_slides = len(slides_data) + 2

    # 2. Illustrated Content Slides (Colorful Header + Topic Illustration + Editable Bullet Cards — NO bottom yellow strip!)
    for idx, sl in enumerate(slides_data, start=1):
        theme = THEMES[idx % len(THEMES)]
        slide = presentation.slides.add_slide(blank_layout)
        sbg = slide.background.fill
        sbg.solid()
        sbg.fore_color.rgb = ICE

        # Colorful top header band
        header_band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.22))
        header_band.fill.solid()
        header_band.fill.fore_color.rgb = theme["primary"]
        header_band.line.fill.background()

        accent_line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.22), Inches(13.333), Inches(0.09))
        accent_line.fill.solid()
        accent_line.fill.fore_color.rgb = theme["accent"]
        accent_line.line.fill.background()

        # Slide title
        title_left = Inches(1.9) if ar else Inches(0.75)
        h_box = slide.shapes.add_textbox(title_left, Inches(0.22), Inches(10.6), Inches(0.82))
        hf = h_box.text_frame
        hf.word_wrap = True
        hp = hf.paragraphs[0]
        slide_title = str(sl.get("title") or f"Slide {idx}")[:140]
        hp.text = slide_title
        hp.font.size = Pt(24)
        hp.font.bold = True
        hp.font.color.rgb = WHITE
        _apply_dir(hp, ar, align)

        # Slide counter pill
        num_left = Inches(0.45) if ar else Inches(11.65)
        num_pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, num_left, Inches(0.32), Inches(1.2), Inches(0.52))
        num_pill.fill.solid()
        num_pill.fill.fore_color.rgb = theme["accent"]
        num_pill.line.fill.background()
        np_tf = num_pill.text_frame
        np_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        np_p = np_tf.paragraphs[0]
        np_p.text = f"{idx + 1} / {total_slides}"
        np_p.font.size = Pt(13)
        np_p.font.bold = True
        np_p.font.color.rgb = WHITE
        np_p.alignment = PP_ALIGN.CENTER

        # Topic-matched crisp visual illustration card on one side
        motif_text = slide_title + " " + " ".join(str(b) for b in (sl.get("bullets") or [])[:2])
        motif = _pick_visual_motif(motif_text)
        illus_png = _render_medical_illustration(motif, theme["rgb_primary"], theme["rgb_accent"], theme["rgb_soft"])

        illus_x = Inches(0.6) if ar else Inches(9.45)
        card_x = Inches(4.15) if ar else Inches(0.6)
        card_w = Inches(8.58)

        illus_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, illus_x, Inches(1.62), Inches(3.28), Inches(5.32))
        illus_card.fill.solid()
        illus_card.fill.fore_color.rgb = theme["soft"]
        illus_card.line.color.rgb = BORDER
        illus_card.line.width = Pt(1)

        slide.shapes.add_picture(illus_png, illus_x + Inches(0.24), Inches(2.15), width=Inches(2.8), height=Inches(2.8))

        # Concise topic caption inside illustration panel
        cap_box = slide.shapes.add_textbox(illus_x + Inches(0.22), Inches(5.2), Inches(2.84), Inches(1.45))
        cap_tf = cap_box.text_frame
        cap_tf.word_wrap = True
        cap_p = cap_tf.paragraphs[0]
        cap_p.text = slide_title[:70]
        cap_p.font.size = Pt(14)
        cap_p.font.bold = True
        cap_p.font.color.rgb = theme["primary"]
        cap_p.alignment = PP_ALIGN.CENTER

        # Main White Content Card (generous height — NO bottom strip!)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, card_x, Inches(1.62), card_w, Inches(5.32))
        card.fill.solid()
        card.fill.fore_color.rgb = WHITE
        card.line.color.rgb = BORDER
        card.line.width = Pt(1)

        # Colored vertical accent edge on card
        edge_x = (card_x + card_w - Inches(0.11)) if ar else card_x
        edge = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, edge_x, Inches(1.85), Inches(0.11), Inches(4.86))
        edge.fill.solid()
        edge.fill.fore_color.rgb = theme["accent"]
        edge.line.fill.background()

        # Editable bullet text frame inside white card
        bullets = [str(b).strip() for b in (sl.get("bullets") or []) if str(b).strip()]
        body_left = card_x + (Inches(0.32) if ar else Inches(0.42))
        body_box = slide.shapes.add_textbox(body_left, Inches(1.9), card_w - Inches(0.74), Inches(4.78))
        frame = body_box.text_frame
        frame.word_wrap = True
        bullet_font_size = Pt(19 if len(bullets) <= 4 else 16)
        for b_i, bullet_text in enumerate(bullets):
            p = frame.paragraphs[0] if b_i == 0 else frame.add_paragraph()
            p.text = f"▸  {bullet_text}"
            p.font.size = bullet_font_size
            p.font.color.rgb = INK
            p.space_after = Pt(14 if len(bullets) <= 4 else 10)
            _apply_dir(p, ar, align)

        # Presenter Speaker Notes (keep full citation & verbatim quote neatly here, not cluttering the slide!)
        citation = str(sl.get("citation") or "").strip()
        notes_parts = []
        if sl.get("speaker_notes"):
            notes_parts.append(str(sl["speaker_notes"]).strip())
        if sl.get("quote"):
            notes_parts.append(("الاقتباس الموثّق:\n" if ar else "Verified Quote:\n") + str(sl["quote"]).strip())
        if citation:
            notes_parts.append(("المصدر: " if ar else "Reference: ") + citation)
        if notes_parts:
            slide.notes_slide.notes_text_frame.text = "\n\n".join(notes_parts)

    # 3. Final References Summary Slide
    ref_slide = presentation.slides.add_slide(blank_layout)
    rbg = ref_slide.background.fill
    rbg.solid()
    rbg.fore_color.rgb = ICE

    r_head = ref_slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.22))
    r_head.fill.solid()
    r_head.fill.fore_color.rgb = cover_theme["primary"]
    r_head.line.fill.background()

    r_strip = ref_slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.22), Inches(13.333), Inches(0.09))
    r_strip.fill.solid()
    r_strip.fill.fore_color.rgb = cover_theme["accent"]
    r_strip.line.fill.background()

    rh_box = ref_slide.shapes.add_textbox(Inches(0.75), Inches(0.24), Inches(11.8), Inches(0.8))
    rhp = rh_box.text_frame.paragraphs[0]
    rhp.text = "المراجع والمصادر الموثّقة" if ar else "Verified References & Sources"
    rhp.font.size = Pt(26)
    rhp.font.bold = True
    rhp.font.color.rgb = WHITE
    _apply_dir(rhp, ar, align)

    ref_card = ref_slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.65), Inches(1.62), Inches(12.03), Inches(5.32))
    ref_card.fill.solid()
    ref_card.fill.fore_color.rgb = WHITE
    ref_card.line.color.rgb = BORDER
    ref_card.line.width = Pt(1)

    unique_citations = []
    for s in (result.get("sources") or []):
        c = s.get("citation") or f"{s.get('filename') or s['title']} · Page {s['page']}"
        if c not in unique_citations:
            unique_citations.append(c)

    r_body = ref_slide.shapes.add_textbox(Inches(0.95), Inches(1.9), Inches(11.4), Inches(4.8))
    rf = r_body.text_frame
    rf.word_wrap = True
    for i, c in enumerate(unique_citations[:18], start=1):
        p = rf.paragraphs[0] if i == 1 else rf.add_paragraph()
        p.text = f"{i}. {c}"
        p.font.size = Pt(15)
        p.font.color.rgb = INK
        p.space_after = Pt(8)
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
