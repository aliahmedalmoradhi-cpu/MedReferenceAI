(() => {
  "use strict";
  const A = () => window.MedRefApp;
  const $ = (id) => document.getElementById(id);
  const tr = (ar, en) => (A()?.getLang?.() === "en" ? en : ar);

  // =========================================================================
  // 1. Visual Medical Summary Infographic Poster + HiDPI PNG Downloader
  // =========================================================================
  const POSTER_COLORS = [
    { bar: "#0a8b84", bg: "#e8f7f6", icon: "heart" },
    { bar: "#1e88e5", bg: "#e9f4ff", icon: "lab" },
    { bar: "#16a34a", bg: "#e8f9ef", icon: "rx" },
    { bar: "#7c3aed", bg: "#f3efff", icon: "shield" },
    { bar: "#dc2626", bg: "#feecec", icon: "alert" },
    { bar: "#d97706", bg: "#fef5e1", icon: "scope" },
  ];

  function posterSvg(kind) {
    const paths = {
      heart: '<path d="M12 21s-7-4.5-9-9a5 5 0 0 1 9-3 5 5 0 0 1 9 3c-2 4.5-9 9-9 9z"/>',
      lab: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6A2 2 0 0 0 19 18l-5-9V3"/>',
      rx: '<rect x="3" y="8" width="18" height="8" rx="4"/><line x1="12" y1="8" x2="12" y2="16"/>',
      shield: '<path d="M12 2l8 4v6c0 5-3.5 9-8 10-4.5-1-8-5-8-10V6l8-4z"/><path d="M9 12l2 2 4-4"/>',
      alert: '<path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
      scope: '<circle cx="12" cy="12" r="8"/><path d="M8 12h2l2-3 2 6 2-3h2"/>',
    };
    return `<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${paths[kind] || paths.scope}</svg>`;
  }

  function extractPosterSections(question, result) {
    const ar = (result.lang || result.board?.lang || A()?.getLang?.()) === "ar";
    const sections = [];
    if (result.board?.groups?.length && result.points?.length) {
      for (const g of result.board.groups) {
        const bullets = g.indices
          .map((idx) => (result.points[idx] || "").replace(/ \[\d+(?: [—-][^\]]*)?\]$/, "").trim())
          .filter(Boolean);
        if (bullets.length) sections.push({ heading: g.title, bullets });
      }
    } else if (result.answer) {
      const paras = String(result.answer).split(/\n+/).map((s) => s.trim()).filter(Boolean);
      const chunkSize = Math.max(2, Math.ceil(paras.length / 4));
      const labels = ar
        ? ["النقاط المحورية", "التشخيص والتقييم", "التدبير والعلاج", "ملاحظات ختامية"]
        : ["Core Highlights", "Diagnosis & Findings", "Management", "Key Takeaways"];
      for (let i = 0; i < paras.length; i += chunkSize) {
        sections.push({
          heading: labels[sections.length % labels.length],
          bullets: paras.slice(i, i + chunkSize),
        });
      }
    }
    return {
      ar,
      title: String(question || result.reference || (ar ? "ملخص طبي مصوّر" : "Medical Summary Poster")).slice(0, 110),
      reference: result.reference || (result.sources?.[0]?.title || "MedReference AI"),
      sections: sections.slice(0, 8),
    };
  }

  function wrapCanvasLines(ctx, text, maxW) {
    const words = String(text || "").split(/\s+/);
    const lines = [];
    let cur = "";
    for (const w of words) {
      const test = cur ? cur + " " + w : w;
      if (ctx.measureText(test).width > maxW && cur) {
        lines.push(cur);
        cur = w;
      } else {
        cur = test;
      }
    }
    if (cur) lines.push(cur);
    return lines;
  }

  function drawCanvasIcon(ctx, kind, cx, cy, color) {
    ctx.save();
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(cx, cy, 22, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#ffffff";
    ctx.fillStyle = "#ffffff";
    ctx.lineWidth = 2.6;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (kind === "heart") {
      ctx.beginPath();
      ctx.moveTo(cx, cy + 10);
      ctx.bezierCurveTo(cx - 14, cy, cx - 12, cy - 11, cx, cy - 3);
      ctx.bezierCurveTo(cx + 12, cy - 11, cx + 14, cy, cx, cy + 10);
      ctx.fill();
    } else if (kind === "lab") {
      ctx.beginPath();
      ctx.moveTo(cx - 4, cy - 10);
      ctx.lineTo(cx - 4, cy - 1);
      ctx.lineTo(cx - 10, cy + 10);
      ctx.lineTo(cx + 10, cy + 10);
      ctx.lineTo(cx + 4, cy - 1);
      ctx.lineTo(cx + 4, cy - 10);
      ctx.stroke();
    } else if (kind === "rx") {
      ctx.strokeRect(cx - 11, cy - 5, 22, 10);
      ctx.beginPath();
      ctx.moveTo(cx, cy - 5);
      ctx.lineTo(cx, cy + 5);
      ctx.stroke();
    } else if (kind === "alert") {
      ctx.beginPath();
      ctx.moveTo(cx, cy - 11);
      ctx.lineTo(cx - 11, cy + 9);
      ctx.lineTo(cx + 11, cy + 9);
      ctx.closePath();
      ctx.stroke();
    } else {
      ctx.fillRect(cx - 3, cy - 10, 6, 20);
      ctx.fillRect(cx - 10, cy - 3, 20, 6);
    }
    ctx.restore();
  }

  function downloadPosterPng(data) {
    const W = 1600;
    const pad = 48;
    const colGap = 28;
    const cols = data.sections.length >= 2 ? 2 : 1;
    const colW = (W - pad * 2 - colGap * (cols - 1)) / cols;
    const tmpCanvas = document.createElement("canvas");
    const tctx = tmpCanvas.getContext("2d");
    const fontFamily = '"Segoe UI","Noto Sans Arabic","Tahoma",sans-serif';

    // Measure card heights first
    const cards = data.sections.map((sec, idx) => {
      const palette = POSTER_COLORS[idx % POSTER_COLORS.length];
      tctx.font = `500 22px ${fontFamily}`;
      const wrappedBullets = sec.bullets.slice(0, 6).map((b) => wrapCanvasLines(tctx, "•  " + b, colW - 60));
      const linesTotal = wrappedBullets.reduce((acc, ls) => acc + ls.length, 0);
      const h = 98 + linesTotal * 33 + wrappedBullets.length * 10 + 24;
      return { ...sec, palette, wrappedBullets, h };
    });

    // Arrange into columns greedily
    const colHeights = Array(cols).fill(0);
    const placed = [];
    for (const c of cards) {
      let bestCol = 0;
      for (let i = 1; i < cols; i++) if (colHeights[i] < colHeights[bestCol]) bestCol = i;
      const x = pad + bestCol * (colW + colGap);
      const y = 220 + colHeights[bestCol];
      placed.push({ ...c, x, y });
      colHeights[bestCol] += c.h + 24;
    }
    const H = Math.max(900, 220 + Math.max(...colHeights, 200) + 95);

    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");
    ctx.direction = data.ar ? "rtl" : "ltr";

    // Soft medical background
    ctx.fillStyle = "#eef6f7";
    ctx.fillRect(0, 0, W, H);

    // Header gradient banner
    const grad = ctx.createLinearGradient(0, 0, W, 190);
    grad.addColorStop(0, "#0b354d");
    grad.addColorStop(1, "#0a8b84");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, 185);

    // Decorative medical cross emblem in header
    drawCanvasIcon(ctx, "scope", data.ar ? 95 : W - 95, 92, "#16a39a");

    ctx.textAlign = data.ar ? "right" : "left";
    const hTextX = data.ar ? W - 56 : 56;
    ctx.fillStyle = "#b8f2eb";
    ctx.font = `700 20px ${fontFamily}`;
    ctx.fillText("✚  MedReference AI  ·  " + (data.ar ? "بوستر ملخص طبي موثّق" : "Verified Medical Summary Poster"), hTextX, 58);

    ctx.fillStyle = "#ffffff";
    ctx.font = `800 36px ${fontFamily}`;
    ctx.fillText(data.title.slice(0, 68), hTextX, 114);

    ctx.fillStyle = "#d9f7f3";
    ctx.font = `500 21px ${fontFamily}`;
    ctx.fillText((data.ar ? "المرجع المعتمد: " : "Source Reference: ") + String(data.reference).slice(0, 90), hTextX, 155);

    // Draw cards
    for (const c of placed) {
      ctx.save();
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "#cde0e6";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.roundRect(c.x, c.y, colW, c.h, 18);
      ctx.fill();
      ctx.stroke();

      // Top colored accent strip
      ctx.fillStyle = c.palette.bar;
      ctx.beginPath();
      ctx.roundRect(c.x, c.y, colW, 10, [18, 18, 0, 0]);
      ctx.fill();

      // Small illustrative icon + heading
      const iconX = data.ar ? c.x + colW - 44 : c.x + 44;
      drawCanvasIcon(ctx, c.palette.icon, iconX, c.y + 52, c.palette.bar);

      ctx.fillStyle = "#0b354d";
      ctx.font = `800 25px ${fontFamily}`;
      ctx.textAlign = data.ar ? "right" : "left";
      const headX = data.ar ? c.x + colW - 80 : c.x + 80;
      ctx.fillText(c.heading.slice(0, 52), headX, c.y + 60);

      // Bullets
      ctx.fillStyle = "#1d3845";
      ctx.font = `500 22px ${fontFamily}`;
      const bX = data.ar ? c.x + colW - 28 : c.x + 28;
      let curY = c.y + 104;
      for (const lines of c.wrappedBullets) {
        for (const ln of lines) {
          ctx.fillText(ln, bX, curY);
          curY += 33;
        }
        curY += 10;
      }
      ctx.restore();
    }

    // Clean footer bar
    ctx.fillStyle = "#0b354d";
    ctx.fillRect(0, H - 64, W, 64);
    ctx.fillStyle = "#d9f7f3";
    ctx.font = `600 18px ${fontFamily}`;
    ctx.textAlign = "center";
    ctx.fillText(
      data.ar
        ? "MedReference AI — ملخص تعليمي مصوّر مستخرج من المرجع المحدد · يُرجى التحقق السريري قبل التطبيق"
        : "MedReference AI — Evidence-grounded educational poster · Verify clinically before practice",
      W / 2,
      H - 25,
    );

    const a = document.createElement("a");
    a.download = "MedReferenceAI-Summary-Poster.png";
    a.href = canvas.toDataURL("image/png");
    a.click();
  }

  function attachSummaryPoster(container, question, result) {
    const data = extractPosterSections(question, result);
    if (!data.sections.length) return;
    const wrap = document.createElement("div");
    wrap.className = "poster-box";
    wrap.dir = data.ar ? "rtl" : "ltr";

    const hero = document.createElement("div");
    hero.className = "poster-hero";
    const hLeft = document.createElement("div");
    const h2 = document.createElement("h2");
    h2.textContent = (data.ar ? "🖼 بوستر الملخص المصوّر: " : "🖼 Visual Summary Poster: ") + data.title;
    const sm = document.createElement("small");
    sm.textContent = (data.ar ? "مستخرج وموثّق من: " : "Grounded in: ") + data.reference;
    hLeft.append(h2, sm);

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.id = "downloadPosterPng";
    dlBtn.style.background = "#ffffff";
    dlBtn.style.color = "#0b354d";
    dlBtn.textContent = data.ar ? "⬇ تحميل البوستر كصورة (.png)" : "⬇ Download Poster Image (.png)";
    dlBtn.onclick = () => downloadPosterPng(data);
    hero.append(hLeft, dlBtn);
    wrap.append(hero);

    const grid = document.createElement("div");
    grid.className = "poster-grid";
    data.sections.forEach((sec, idx) => {
      const pal = POSTER_COLORS[idx % POSTER_COLORS.length];
      const card = document.createElement("div");
      card.className = "poster-sec";
      card.style.borderTopColor = pal.bar;
      const sh = document.createElement("div");
      sh.className = "poster-sec-head";
      const ic = document.createElement("span");
      ic.className = "poster-icon";
      ic.style.background = pal.bar;
      ic.innerHTML = posterSvg(pal.icon);
      const h4 = document.createElement("h4");
      h4.textContent = sec.heading;
      sh.append(ic, h4);
      const ul = document.createElement("ul");
      for (const b of sec.bullets.slice(0, 6)) {
        const li = document.createElement("li");
        li.textContent = b;
        ul.append(li);
      }
      card.append(sh, ul);
      grid.append(card);
    });
    wrap.append(grid);

    const foot = document.createElement("div");
    foot.className = "poster-foot";
    foot.textContent = data.ar
      ? "✚ MedReference AI · ملخص تعليمي مصوّر جاهز للحفظ والمراجعة السريعة"
      : "✚ MedReference AI · Illustrated educational summary poster";
    wrap.append(foot);

    container.prepend(wrap);
  }

  // =========================================================================
  // 2. Voice-to-Board History Dictation (Web Speech API)
  // =========================================================================
  let recognition = null;
  let isRecording = false;
  function initVoiceDictation() {
    const btn = $("voiceDictateBtn");
    if (!btn) return;
    btn.onclick = () => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        $("status").textContent = tr(
          "متصفحك لا يدعم الإملاء الصوتي المباشر (جرّب Chrome أو Edge).",
          "Speech recognition is not supported in this browser (try Chrome or Edge).",
        );
        return;
      }
      if (isRecording && recognition) {
        recognition.stop();
        return;
      }
      recognition = new SR();
      recognition.lang = ($("clinicalLang")?.value || "ar") === "ar" ? "ar-SA" : "en-US";
      recognition.continuous = true;
      recognition.interimResults = false;
      recognition.onstart = () => {
        isRecording = true;
        btn.classList.add("recording");
        btn.textContent = tr("⏹ إيقاف التسجيل الصوتي", "⏹ Stop Dictation");
      };
      recognition.onresult = (ev) => {
        let added = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) added += ev.results[i][0].transcript + " ";
        }
        if (added.trim()) {
          const box = $("clinicalNotes");
          box.value = (box.value.trim() ? box.value.trim() + " " : "") + added.trim();
        }
      };
      recognition.onerror = () => {
        $("status").textContent = tr("تعذر التقاط الصوت — تأكد من السماح بالميكروفون.", "Microphone capture error — verify permission.");
      };
      recognition.onend = () => {
        isRecording = false;
        btn.classList.remove("recording");
        btn.textContent = tr("🎙️ إملاء صوتي", "🎙️ Voice Dictate");
      };
      recognition.start();
    };
  }

  // =========================================================================
  // 3. Deterministic Medical Calculators
  // =========================================================================
  const CALC_DEFS = [
    {
      id: "anion_gap",
      ar: "Anion Gap + Winter's",
      en: "Anion Gap + Winter's",
      fields: [
        { k: "na", ar: "الصوديوم Na (mEq/L)", en: "Sodium Na (mEq/L)", type: "number", step: "0.1", val: "140" },
        { k: "cl", ar: "الكلور Cl (mEq/L)", en: "Chloride Cl (mEq/L)", type: "number", step: "0.1", val: "102" },
        { k: "hco3", ar: "البيكربونات HCO3 (mEq/L)", en: "Bicarbonate HCO3 (mEq/L)", type: "number", step: "0.1", val: "14" },
        { k: "albumin", ar: "الألبومين Albumin (g/dL)", en: "Albumin (g/dL)", type: "number", step: "0.1", val: "4.0" },
      ],
    },
    {
      id: "egfr",
      ar: "eGFR (CKD-EPI 2021)",
      en: "eGFR (CKD-EPI 2021)",
      fields: [
        { k: "creatinine", ar: "الكرياتينين Cr (mg/dL)", en: "Creatinine (mg/dL)", type: "number", step: "0.01", val: "1.6" },
        { k: "age", ar: "العمر (سنة)", en: "Age (years)", type: "number", step: "1", val: "58" },
        { k: "sex", ar: "الجنس", en: "Sex", type: "select", opts: [["male", "ذكر / Male"], ["female", "أنثى / Female"]] },
      ],
    },
    {
      id: "corrected_calcium",
      ar: "الكالسيوم المصحّح",
      en: "Corrected Calcium",
      fields: [
        { k: "calcium", ar: "الكالسيوم الكلي (mg/dL)", en: "Total Calcium (mg/dL)", type: "number", step: "0.1", val: "8.2" },
        { k: "albumin", ar: "الألبومين (g/dL)", en: "Albumin (g/dL)", type: "number", step: "0.1", val: "2.5" },
      ],
    },
    {
      id: "corrected_sodium",
      ar: "الصوديوم المصحّح (DKA)",
      en: "Corrected Sodium",
      fields: [
        { k: "na", ar: "الصوديوم المقاس (mEq/L)", en: "Measured Na (mEq/L)", type: "number", step: "0.1", val: "130" },
        { k: "glucose", ar: "السكر Glucose (mg/dL)", en: "Glucose (mg/dL)", type: "number", step: "1", val: "450" },
      ],
    },
    {
      id: "cha2ds2_vasc",
      ar: "CHA2DS2-VASc (AFib)",
      en: "CHA2DS2-VASc (AFib)",
      fields: [
        { k: "chf", ar: "قصور القلب (CHF) +1", en: "CHF +1", type: "checkbox" },
        { k: "htn", ar: "ارتفاع الضغط (HTN) +1", en: "Hypertension +1", type: "checkbox" },
        { k: "age75", ar: "العمر ≥ 75 سنة (+2)", en: "Age >= 75 (+2)", type: "checkbox" },
        { k: "age65", ar: "العمر 65–74 سنة (+1)", en: "Age 65–74 (+1)", type: "checkbox" },
        { k: "dm", ar: "السكري (DM) +1", en: "Diabetes +1", type: "checkbox" },
        { k: "stroke", ar: "سكتة دماغية / TIA سابقة (+2)", en: "Prior Stroke / TIA (+2)", type: "checkbox" },
        { k: "vascular", ar: "مرض وعائي (MI/PAD) +1", en: "Vascular Disease +1", type: "checkbox" },
        { k: "female", ar: "أنثى (+1)", en: "Female (+1)", type: "checkbox" },
      ],
    },
    {
      id: "wells_pe",
      ar: "Wells PE (الانصمام الرئوي)",
      en: "Wells PE",
      fields: [
        { k: "dvt_signs", ar: "علامات سريرية لـ DVT (+3)", en: "Clinical signs of DVT (+3)", type: "checkbox" },
        { k: "pe_likely", ar: "PE التشخيص الأرجح (+3)", en: "PE #1 diagnosis (+3)", type: "checkbox" },
        { k: "hr_gt_100", ar: "النبض > 100 (+1.5)", en: "Heart rate > 100 (+1.5)", type: "checkbox" },
        { k: "immob_surg", ar: "عدم حركة ≥ 3 أيام أو جراحة (+1.5)", en: "Immobilization / surgery (+1.5)", type: "checkbox" },
        { k: "prev_vte", ar: "DVT/PE سابق (+1.5)", en: "Previous DVT/PE (+1.5)", type: "checkbox" },
        { k: "hemoptysis", ar: "نفث دموي (+1)", en: "Hemoptysis (+1)", type: "checkbox" },
        { k: "malignancy", ar: "ورم خبيث نشط (+1)", en: "Active malignancy (+1)", type: "checkbox" },
      ],
    },
    {
      id: "curb65",
      ar: "CURB-65 (الالتهاب الرئوي)",
      en: "CURB-65 (CAP)",
      fields: [
        { k: "confusion", ar: "تخليط ذهني (Confusion)", en: "Confusion", type: "checkbox" },
        { k: "bun_gt_19", ar: "BUN > 19 mg/dL (Urea > 7)", en: "BUN > 19 mg/dL", type: "checkbox" },
        { k: "rr_ge_30", ar: "معدل التنفس ≥ 30", en: "Respiratory rate >= 30", type: "checkbox" },
        { k: "low_bp", ar: "الضغط < 90/60 mmHg", en: "BP < 90/60 mmHg", type: "checkbox" },
        { k: "age_ge_65", ar: "العمر ≥ 65 سنة", en: "Age >= 65", type: "checkbox" },
      ],
    },
    {
      id: "meld_na",
      ar: "MELD-Na (تشمع الكبد)",
      en: "MELD-Na (Cirrhosis)",
      fields: [
        { k: "bilirubin", ar: "البيليروبين (mg/dL)", en: "Bilirubin (mg/dL)", type: "number", step: "0.1", val: "2.4" },
        { k: "inr", ar: "INR", en: "INR", type: "number", step: "0.1", val: "1.6" },
        { k: "creatinine", ar: "الكرياتينين (mg/dL)", en: "Creatinine (mg/dL)", type: "number", step: "0.1", val: "1.4" },
        { k: "na", ar: "الصوديوم Na (mEq/L)", en: "Sodium Na (mEq/L)", type: "number", step: "1", val: "132" },
        { k: "dialysis", ar: "غسيل كلى مرتين آخر أسبوع", en: "Dialysis >= 2x past week", type: "checkbox" },
      ],
    },
  ];
  let activeCalc = CALC_DEFS[0];

  function renderCalculators() {
    const btns = $("calcButtons");
    const form = $("calcForm");
    if (!btns || !form) return;
    btns.replaceChildren();
    for (const def of CALC_DEFS) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = def.id === activeCalc.id ? "" : "secondary";
      b.textContent = tr(def.ar, def.en);
      b.onclick = () => {
        activeCalc = def;
        $("calcOutput").replaceChildren();
        renderCalculators();
      };
      btns.append(b);
    }
    form.replaceChildren();
    for (const f of activeCalc.fields) {
      if (f.type === "checkbox") {
        const lbl = document.createElement("label");
        lbl.className = "check-row";
        const inp = document.createElement("input");
        inp.type = "checkbox";
        inp.name = f.k;
        const sp = document.createElement("span");
        sp.textContent = tr(f.ar, f.en);
        lbl.append(inp, sp);
        form.append(lbl);
      } else if (f.type === "select") {
        const wrap = document.createElement("div");
        wrap.className = "field";
        const lbl = document.createElement("label");
        lbl.textContent = tr(f.ar, f.en);
        const sel = document.createElement("select");
        sel.name = f.k;
        for (const [v, t] of f.opts) sel.add(new Option(t, v));
        wrap.append(lbl, sel);
        form.append(wrap);
      } else {
        const wrap = document.createElement("div");
        wrap.className = "field";
        const lbl = document.createElement("label");
        lbl.textContent = tr(f.ar, f.en);
        const inp = document.createElement("input");
        inp.type = "number";
        inp.step = f.step || "any";
        inp.name = f.k;
        inp.value = f.val || "";
        inp.required = true;
        wrap.append(lbl, inp);
        form.append(wrap);
      }
    }
    const submit = document.createElement("button");
    submit.type = "submit";
    submit.textContent = tr("احسب النتيجة الدقيقة", "Calculate Exact Score");
    form.append(submit);
    form.onsubmit = A().run(async () => {
      const params = {};
      for (const f of activeCalc.fields) {
        const el = form.elements[f.k];
        params[f.k] = f.type === "checkbox" ? !!el.checked : el.value;
      }
      const res = await A().api("/api/calculators", "POST", { id: activeCalc.id, params });
      const out = $("calcOutput");
      out.replaceChildren();
      const box = document.createElement("div");
      box.className = "calc-result";
      const valEl = document.createElement("strong");
      valEl.style.fontSize = "22px";
      valEl.textContent = `${res.value} ${res.unit || ""}`;
      const desc = document.createElement("p");
      desc.style.margin = "8px 0";
      desc.textContent = tr(res.interpretation_ar, res.interpretation_en);
      const bar = document.createElement("div");
      bar.className = "after-upload-bar";
      const insBtn = document.createElement("button");
      insBtn.type = "button";
      insBtn.textContent = tr("إدراج النتيجة في تقرير الحالة", "Insert into Clinical Case Notes");
      insBtn.onclick = () => {
        const notes = $("clinicalNotes");
        notes.value = (notes.value.trim() ? notes.value.trim() + "\n" : "") + res.summary_note;
        A().openTool("clinical");
      };
      bar.append(insBtn);
      box.append(valEl, desc, bar);
      out.append(box);
    });
  }

  // =========================================================================
  // 4. Shared Multi-Reference Checklist Helper (Compare, MCQ, OSCE)
  // =========================================================================
  const pickerSets = { compare: new Set(), consensus: new Set(), mcq: new Set(), osce: new Set() };
  function renderRefChecklist(containerId, key) {
    const box = $(containerId);
    if (!box) return;
    const books = A()?.getBooks?.() || [];
    const set = pickerSets[key];
    const valid = new Set(books.map((b) => String(b.id)));
    for (const id of Array.from(set)) if (!valid.has(id)) set.delete(id);
    if (set.size === 0 && books.length === 1) set.add(String(books[0].id));
    box.replaceChildren();
    if (!books.length) {
      const e = document.createElement("div");
      e.className = "empty";
      e.textContent = tr("لا توجد مراجع بعد. ارفع مراجعك من «المراجع والكتب».", "No references yet. Upload books first.");
      box.append(e);
      return;
    }
    for (const b of books) {
      const sid = String(b.id);
      const checked = set.has(sid);
      const row = document.createElement("label");
      row.className = "ref-check-item" + (checked ? " checked" : "");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = checked;
      cb.onchange = () => {
        if (cb.checked) set.add(sid);
        else set.delete(sid);
        row.classList.toggle("checked", cb.checked);
      };
      const meta = document.createElement("span");
      meta.className = "ref-check-meta";
      const st = document.createElement("strong");
      st.textContent = (b.scope === "private" ? "[خاص] " : "[عام] ") + b.title;
      meta.append(st);
      row.append(cb, meta);
      box.append(row);
    }
  }

  // =========================================================================
  // 5. Compare References Side-by-Side (Guideline vs Textbook Diff)
  // =========================================================================
  function initCompare() {
    const btn = $("compareRunBtn");
    if (!btn) return;
    btn.onclick = A().run(async () => {
      const ids = Array.from(pickerSets.compare);
      const topic = $("compareTopic").value.trim();
      if (ids.length < 2) throw Error(tr("اختر مرجعين على الأقل للمقارنة.", "Select at least 2 references."));
      if (!topic) throw Error(tr("أدخل موضوع المقارنة.", "Enter a comparison topic."));
      btn.disabled = true;
      $("status").textContent = tr("جارٍ مقارنة المراجع واستخراج نقاط الاتفاق والاختلاف...", "Comparing references side-by-side...");
      try {
        const res = await A().api("/api/compare-references", "POST", {
          books: ids,
          topic,
          lang: $("compareLang").value,
        });
        const out = $("compareOutput");
        out.replaceChildren();
        if (res.summary) {
          const sum = document.createElement("div");
          sum.className = "problem-box";
          sum.textContent = res.summary;
          out.append(sum);
        }
        if (res.agreements?.length) {
          const c = document.createElement("div");
          c.className = "diff-card";
          const h = document.createElement("h3");
          h.style.margin = "0 0 8px";
          h.textContent = tr("✓ نقاط الاتفاق بين المراجع", "✓ Consensus / Agreements");
          const ul = document.createElement("ul");
          for (const ag of res.agreements) {
            const li = document.createElement("li");
            li.textContent = ag.point + (ag.citations?.length ? " (" + ag.citations.join(" · ") + ")" : "");
            ul.append(li);
          }
          c.append(h, ul);
          out.append(c);
        }
        if (res.differences?.length) {
          for (const d of res.differences) {
            const c = document.createElement("div");
            c.className = "diff-card";
            const h = document.createElement("h3");
            h.style.margin = "0 0 6px";
            h.textContent = "⚖ " + d.aspect;
            const grid = document.createElement("div");
            grid.className = "diff-positions";
            for (const p of d.positions || []) {
              const box = document.createElement("div");
              box.className = "diff-pos";
              const st = document.createElement("strong");
              st.textContent = p.reference;
              const txt = document.createElement("p");
              txt.style.margin = "4px 0";
              txt.textContent = p.stance;
              const sm = document.createElement("small");
              sm.className = "muted";
              sm.textContent = p.citation || "";
              box.append(st, txt, sm);
              grid.append(box);
            }
            c.append(h, grid);
            if (d.exam_pearl) {
              const pearl = document.createElement("div");
              pearl.className = "small";
              pearl.style.marginTop = "8px";
              pearl.textContent = tr("💡 لؤلؤة بورد: ", "💡 Board Pearl: ") + d.exam_pearl;
              c.append(pearl);
            }
            out.append(c);
          }
        }
        $("status").textContent = "";
      } finally {
        btn.disabled = false;
      }
    });
  }

  // =========================================================================
  // 6. AI Board MCQ Generator + Spaced Repetition + Anki CSV Export
  // =========================================================================
  let lastGeneratedMcqs = [];
  function renderMcqCards(container, list) {
    container.replaceChildren();
    if (!list.length) {
      container.textContent = tr("لا توجد أسئلة للعرض حالياً.", "No MCQs available.");
      return;
    }
    list.forEach((q, idx) => {
      const card = document.createElement("div");
      card.className = "mcq-card";
      const meta = document.createElement("small");
      meta.className = "muted";
      meta.textContent = `${tr("سؤال", "Q")} ${idx + 1} · ${q.system || ""} · ${q.citation || ""}`;
      const stem = document.createElement("h3");
      stem.style.margin = "6px 0 10px";
      stem.dir = "auto";
      stem.textContent = q.stem;
      const optsWrap = document.createElement("div");
      optsWrap.className = "stack";
      const fb = document.createElement("div");
      fb.style.marginTop = "10px";

      (q.choices || []).forEach((opt, j) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "secondary";
        btn.style.textAlign = "start";
        btn.textContent = `${String.fromCharCode(65 + j)}. ${opt}`;
        btn.onclick = A().run(async () => {
          Array.from(optsWrap.children).forEach((b) => (b.disabled = true));
          const right = j === q.correct;
          optsWrap.children[q.correct].style.background = "#12684e";
          optsWrap.children[q.correct].style.color = "#fff";
          if (!right) {
            btn.style.background = "#9a3742";
            btn.style.color = "#fff";
          }
          fb.className = "problem-box";
          fb.textContent =
            (right ? tr("✓ إجابة صحيحة! ", "✓ Correct! ") : tr("✗ إجابة خاطئة — الصحيح: " + String.fromCharCode(65 + q.correct) + ". ", "✗ Incorrect — Correct: " + String.fromCharCode(65 + q.correct) + ". ")) +
            (q.explanation || "") +
            (q.quote ? `\n«${q.quote}»` : "");
          await A().api("/api/mcq/review", "POST", { mcq: q, correct: right });
        });
        optsWrap.append(btn);
      });
      card.append(meta, stem, optsWrap, fb);
      container.append(card);
    });
  }

  function initMcqGenerator() {
    const genBtn = $("mcqRunBtn");
    const ankiBtn = $("mcqAnkiBtn");
    const tabGen = $("mcqTabGen");
    const tabDue = $("mcqTabDue");
    if (!genBtn) return;

    tabGen.onclick = () => {
      tabGen.classList.remove("secondary");
      tabDue.classList.add("secondary");
      $("mcqGenPane").classList.remove("hidden");
      $("mcqDuePane").classList.add("hidden");
    };
    tabDue.onclick = A().run(async () => {
      tabDue.classList.remove("secondary");
      tabGen.classList.add("secondary");
      $("mcqGenPane").classList.add("hidden");
      $("mcqDuePane").classList.remove("hidden");
      const res = await A().api("/api/mcq/due");
      renderMcqCards($("mcqDuePane"), res.due || []);
    });

    genBtn.onclick = A().run(async () => {
      const ids = Array.from(pickerSets.mcq);
      const topic = $("mcqTopic").value.trim();
      if (!ids.length) throw Error(tr("اختر مرجعاً واحداً على الأقل.", "Select at least one reference."));
      if (!topic) throw Error(tr("أدخل الموضوع الطبي.", "Enter a medical topic."));
      genBtn.disabled = true;
      $("status").textContent = tr("جارٍ توليد أسئلة بورد سريرية من مراجعك...", "Generating Clinical Vignette MCQs...");
      try {
        const res = await A().api("/api/mcq/generate", "POST", {
          books: ids,
          topic,
          count: Number($("mcqCount").value || 5),
          lang: A().getLang(),
        });
        lastGeneratedMcqs = res.mcqs || [];
        renderMcqCards($("mcqOutput"), lastGeneratedMcqs);
        ankiBtn.classList.toggle("hidden", !lastGeneratedMcqs.length);
        $("status").textContent = "";
      } finally {
        genBtn.disabled = false;
      }
    });

    ankiBtn.onclick = A().run(async () => {
      if (!lastGeneratedMcqs.length) return;
      const resp = await fetch("/api/mcq/anki-export", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": A().getCsrf() },
        body: JSON.stringify({ mcqs: lastGeneratedMcqs }),
        credentials: "same-origin",
      });
      if (!resp.ok) throw Error(tr("تعذّر تصدير ملف Anki.", "Anki export failed."));
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "MedReferenceAI-Anki-Deck.csv";
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  // =========================================================================
  // 7. AI Board Oral / OSCE Examiner
  // =========================================================================
  let osceState = { step: 1, history: [], topic: "", books: [], lang: "ar" };
  function appendOsceMsg(who, text) {
    const box = document.createElement("div");
    box.className = "osce-msg " + (who === "examiner" ? "osce-examiner" : "osce-candidate");
    box.dir = "auto";
    const strong = document.createElement("strong");
    strong.textContent = who === "examiner" ? tr("الممتحِن: ", "Examiner: ") : tr("أنت: ", "Candidate: ");
    box.append(strong, document.createTextNode(text));
    $("osceLog").append(box);
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function initOsce() {
    const startBtn = $("osceStartBtn");
    if (!startBtn) return;
    startBtn.onclick = A().run(async () => {
      const ids = Array.from(pickerSets.osce);
      const topic = $("osceTopic").value.trim();
      if (!ids.length) throw Error(tr("اختر مرجعاً واحداً على الأقل.", "Select at least one reference."));
      if (!topic) throw Error(tr("أدخل موضوع الحالة.", "Enter a case topic."));
      startBtn.disabled = true;
      $("status").textContent = tr("جارٍ تجهيز محطة الامتحان الشفوي...", "Preparing Oral Board station...");
      try {
        const res = await A().api("/api/osce/session", "POST", {
          action: "start",
          books: ids,
          topic,
          lang: $("osceLang").value,
        });
        osceState = { step: 1, history: [], topic, books: ids, lang: $("osceLang").value };
        $("osceSetup").classList.add("hidden");
        $("osceActive").classList.remove("hidden");
        $("osceLog").replaceChildren();
        $("osceGradeOut").replaceChildren();
        const intro = `${res.case_title}\n${res.vignette}\n\n${res.examiner_prompt}`;
        appendOsceMsg("examiner", intro);
        osceState.history.push({ role: "examiner", text: intro });
        $("status").textContent = "";
      } finally {
        startBtn.disabled = false;
      }
    });

    $("osceSendBtn").onclick = A().run(async () => {
      const reply = $("osceReply").value.trim();
      if (!reply) return;
      appendOsceMsg("candidate", reply);
      osceState.history.push({ role: "candidate", text: reply });
      $("osceReply").value = "";
      $("osceSendBtn").disabled = true;
      try {
        const res = await A().api("/api/osce/session", "POST", {
          action: "reply",
          books: osceState.books,
          topic: osceState.topic,
          lang: osceState.lang,
          step: osceState.step,
          history: osceState.history,
          reply,
        });
        osceState.step = res.step;
        const msg = [
          `${tr("التقييم", "Feedback")} (${res.step_score}/${res.step_max}): ${res.feedback}`,
          res.new_clinical_data ? `${tr("معطيات جديدة:", "New Findings:")} ${res.new_clinical_data}` : "",
          res.next_prompt || tr("انتهت المراحل — اضغط «إنهاء وإصدار التقييم والدرجة».", "All stages complete — click Finish & Grade."),
        ].filter(Boolean).join("\n\n");
        appendOsceMsg("examiner", msg);
        osceState.history.push({ role: "examiner", text: msg });
      } finally {
        $("osceSendBtn").disabled = false;
      }
    });

    $("osceFinishBtn").onclick = A().run(async () => {
      $("osceFinishBtn").disabled = true;
      try {
        const res = await A().api("/api/osce/session", "POST", {
          action: "finish",
          books: osceState.books,
          topic: osceState.topic,
          lang: osceState.lang,
          history: osceState.history,
        });
        const out = $("osceGradeOut");
        out.replaceChildren();
        const card = document.createElement("div");
        card.className = "clinical-report";
        const h = document.createElement("h2");
        h.textContent = `${tr("النتيجة النهائية:", "Final Score:")} ${res.score_percent}% · ${res.grade}`;
        card.append(h);
        for (const [title, arr] of [
          [tr("✓ النقاط التي أتقنتها", "✓ Passed Checklist Items"), res.passed_items],
          [tr("⚠ النقاط الفائتة (للمراجعة)", "⚠ Missed Items"), res.missed_items],
          [tr("💡 لآلئ البورد من المرجع", "💡 High-Yield Board Pearls"), res.key_pearls],
        ]) {
          if (!arr?.length) continue;
          const sh = document.createElement("h3");
          sh.textContent = title;
          const ul = document.createElement("ul");
          for (const x of arr) {
            const li = document.createElement("li");
            li.textContent = x;
            ul.append(li);
          }
          card.append(sh, ul);
        }
        out.append(card);
      } finally {
        $("osceFinishBtn").disabled = false;
      }
    });

    $("osceResetBtn").onclick = () => {
      $("osceSetup").classList.remove("hidden");
      $("osceActive").classList.add("hidden");
      $("osceLog").replaceChildren();
      $("osceGradeOut").replaceChildren();
    };
  }

  // =========================================================================
  // 8. Redesigned 3-Tab Exams (Arab Board / Yemeni Board / Banks) + Smart Import + Feedback
  // =========================================================================
  let examCategory = "arab_board";
  let examViewMode = "year"; // "year" | "system"
  let currentFeedbackQ = null;

  async function loadExamCategory(cat) {
    examCategory = cat || examCategory;
    for (const [id, c] of [["examCatArab", "arab_board"], ["examCatYemeni", "yemeni_board"], ["examCatBanks", "bank"]]) {
      $(id)?.classList.toggle("secondary", c !== examCategory);
    }
    const isBoard = examCategory !== "bank";
    $("boardBrowseControls").classList.toggle("hidden", !isBoard);
    $("bankBrowseControls").classList.toggle("hidden", isBoard);
    $("quiz").replaceChildren();

    if (!isBoard) {
      await A().loadBanks();
      return;
    }
    A().tab("practice");
    const catData = await A().api("/api/exams/catalog?category=" + encodeURIComponent(examCategory));
    const chips = $("examFilterChips");
    chips.replaceChildren();
    const list = examViewMode === "year" ? (catData.years || []) : (catData.systems || []);
    if (!list.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = tr(
        "لا توجد أسئلة مرفوعة في هذا القسم بعد. يمكن للمشرف رفع الأسئلة من زر «رفع أسئلة / نماذج».",
        "No questions uploaded in this board yet. Admins can upload from Smart Import.",
      );
      chips.append(empty);
      return;
    }
    const loadFiltered = async (chipBtn, params) => {
      chips.querySelectorAll(".exam-chip").forEach((b) => b.classList.remove("active"));
      chipBtn.classList.add("active");
      const ids = await A().api("/api/exams/questions?" + new URLSearchParams({ category: examCategory, ...params }));
      A().setQids(ids);
      if (!ids.length) {
        $("quiz").textContent = tr("لا توجد أسئلة مطابقة.", "No matching questions.");
      } else {
        await A().quizAt(0);
      }
    };
    list.forEach((entry, idx) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "exam-chip";
      const val = examViewMode === "year" ? String(entry.year) : entry.system;
      b.textContent = `${val} (${entry.total})`;
      b.onclick = A().run(() => loadFiltered(b, examViewMode === "year" ? { year: val } : { system: val }));
      chips.append(b);
      if (idx === 0) b.click();
    });
  }

  function initExamsAndFeedback() {
    for (const [id, c] of [["examCatArab", "arab_board"], ["examCatYemeni", "yemeni_board"], ["examCatBanks", "bank"]]) {
      const el = $(id);
      if (el) el.onclick = A().run(() => loadExamCategory(c));
    }
    if ($("examByYear")) {
      $("examByYear").onclick = A().run(async () => {
        examViewMode = "year";
        $("examByYear").classList.remove("secondary");
        $("examBySystem").classList.add("secondary");
        await loadExamCategory(examCategory);
      });
    }
    if ($("examBySystem")) {
      $("examBySystem").onclick = A().run(async () => {
        examViewMode = "system";
        $("examBySystem").classList.remove("secondary");
        $("examByYear").classList.add("secondary");
        await loadExamCategory(examCategory);
      });
    }
    if ($("smartImportTab")) {
      $("smartImportTab").onclick = () => {
        A().tab("smartExamImportPanel");
        if ($("impCategory")) $("impCategory").value = examCategory;
      };
    }
    if ($("smartExamImportForm")) {
      $("smartExamImportForm").onsubmit = A().run(async () => {
        const files = Array.from($("impFiles").files || []);
        if (!files.length) throw Error(tr("اختر ملفاً واحداً على الأقل.", "Select at least one file."));
        const btn = $("impSubmitBtn");
        btn.disabled = true;
        $("smartImportStatus").textContent = tr("جارٍ قراءة وتصنيف الأسئلة...", "Importing & classifying questions...");
        try {
          const fd = new FormData();
          fd.append("category", $("impCategory").value);
          fd.append("exam_year", $("impYear").value.trim());
          fd.append("system_name", $("impSystem").value);
          fd.append("bank", $("impBankName").value.trim());
          for (const f of files) fd.append("files", f);
          const res = await A().api("/api/exams/import", "POST", fd);
          const breakdown = Object.entries(res.by_system || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
          $("smartImportStatus").textContent = tr(
            `✓ تم استيراد ${res.imported} سؤالاً بنجاح (تم تخطي ${res.skipped}). التوزيع على السيستمات: ${breakdown}`,
            `✓ Imported ${res.imported} question(s) (skipped ${res.skipped}). Breakdown: ${breakdown}`,
          );
          $("smartExamImportForm").reset();
        } finally {
          btn.disabled = false;
        }
      });
    }

    // Per-question correction modal
    if ($("fbCloseBtn")) $("fbCloseBtn").onclick = () => $("feedbackModal").classList.add("hidden");
    if ($("fbForm")) {
      $("fbForm").onsubmit = A().run(async () => {
        if (!currentFeedbackQ) return;
        const sc = $("fbCorrect").value;
        await A().api(`/api/banks/item/${currentFeedbackQ.id}/feedback`, "POST", {
          type: $("fbType").value,
          suggested_correct: sc === "" ? null : Number(sc),
          message: $("fbMessage").value.trim(),
        });
        $("fbForm").reset();
        $("feedbackModal").classList.add("hidden");
        $("status").textContent = tr("✓ تم إرسال التعديل المقترح للمشرف بنجاح.", "✓ Your correction was sent to the admin.");
      });
    }
  }

  function openQuestionFeedback(q) {
    currentFeedbackQ = q;
    $("fbQuestionPreview").textContent = (q.stem || "").slice(0, 140) + "...";
    $("feedbackModal").classList.remove("hidden");
  }

  // =========================================================================
  // 9. Admin Dashboard Tabs (Analytics + Pro Requests + Feedback + Support Chat)
  // =========================================================================
  let adminSupportUid = null;
  function switchAdminTab(which) {
    const map = [
      ["admTabUsers", "adminUsersBox"],
      ["admTabAnalytics", "adminAnalyticsBox"],
      ["admTabFeedback", "adminFeedbackBox"],
      ["admTabSupport", "adminSupportBox"],
    ];
    for (const [btnId, boxId] of map) {
      $(btnId)?.classList.toggle("secondary", boxId !== which);
      $(boxId)?.classList.toggle("hidden", boxId !== which);
    }
  }

  async function loadAdminAnalytics() {
    const box = $("adminAnalyticsBox");
    const [an, reqs] = await Promise.all([
      A().api("/api/admin/analytics"),
      A().api("/api/admin/upgrade-requests"),
    ]);
    box.replaceChildren();
    const kpis = document.createElement("div");
    kpis.className = "kpi-grid";
    for (const [val, lbl] of [
      [an.total_users, tr("إجمالي المستخدمين", "Total Users")],
      [an.pro_users, tr("مستخدمو Pro", "Pro Users")],
      [an.free_users, tr("مستخدمو Free", "Free Users")],
      [an.active_today, tr("نشطون اليوم", "Active Today")],
      [an.today_requests, tr("طلبات اليوم", "Today Requests")],
      [an.total_books, tr("المراجع المرفوعة", "References")],
      [an.total_questions, tr("أسئلة النماذج", "Exam Questions")],
      [an.pending_upgrades, tr("طلبات Pro المعلقة", "Pending Pro")],
    ]) {
      const c = document.createElement("div");
      c.className = "kpi-card";
      const s = document.createElement("strong");
      s.textContent = String(val ?? 0);
      const sm = document.createElement("small");
      sm.textContent = lbl;
      c.append(s, sm);
      kpis.append(c);
    }
    box.append(kpis);

    const hReq = document.createElement("h3");
    hReq.textContent = tr("طلبات تفعيل باقة Pro", "Pro Upgrade Requests");
    box.append(hReq);
    const list = reqs.requests || [];
    if (!list.length) {
      box.append(Object.assign(document.createElement("div"), { className: "empty", textContent: tr("لا توجد طلبات ترقية حالياً.", "No upgrade requests yet.") }));
    } else {
      for (const r of list) {
        const row = document.createElement("div");
        row.className = "user-row";
        const info = document.createElement("div");
        info.textContent = `${r.user_email} · ${r.status}` + (r.note ? ` · ${r.note}` : "");
        row.append(info);
        if (r.status === "pending") {
          const acts = document.createElement("div");
          acts.className = "doc-actions";
          const ok = document.createElement("button");
          ok.type = "button";
          ok.textContent = tr("✓ تفعيل Pro", "✓ Approve Pro");
          ok.onclick = A().run(async () => {
            await A().api(`/api/admin/upgrade-requests/${r.id}`, "PATCH", { action: "approve" });
            await loadAdminAnalytics();
            await A().loadUsers();
          });
          const no = document.createElement("button");
          no.type = "button";
          no.className = "secondary";
          no.textContent = tr("تجاهل", "Dismiss");
          no.onclick = A().run(async () => {
            await A().api(`/api/admin/upgrade-requests/${r.id}`, "PATCH", { action: "dismiss" });
            await loadAdminAnalytics();
          });
          acts.append(ok, no);
          row.append(acts);
        }
        box.append(row);
      }
    }
  }

  async function loadAdminFeedback() {
    const box = $("adminFeedbackBox");
    const rows = await A().api("/api/admin/feedback");
    box.replaceChildren();
    if (!rows.length) {
      box.append(Object.assign(document.createElement("div"), { className: "empty", textContent: tr("لا توجد ملاحظات تصحيح على الأسئلة.", "No question corrections reported.") }));
      return;
    }
    for (const f of rows) {
      const card = document.createElement("div");
      card.className = "diff-card";
      const top = document.createElement("strong");
      top.textContent = `[${f.status}] ${f.user_email} · ${f.category} · ${f.bank || ""}`;
      const stem = document.createElement("p");
      stem.className = "small";
      stem.textContent = (f.stem || "").slice(0, 160);
      const msg = document.createElement("p");
      msg.textContent = f.message + (f.suggested_correct != null ? ` (${tr("المقترح:", "Suggested:")} ${String.fromCharCode(65 + f.suggested_correct)})` : "");
      card.append(top, stem, msg);
      if (f.status === "pending") {
        const bar = document.createElement("div");
        bar.className = "doc-actions";
        if (f.suggested_correct != null) {
          const applyBtn = document.createElement("button");
          applyBtn.type = "button";
          applyBtn.textContent = tr("✓ تطبيق التعديل وإغلاق", "✓ Apply Edit & Resolve");
          applyBtn.onclick = A().run(async () => {
            await A().api(`/api/admin/feedback/${f.id}`, "PATCH", { status: "resolved", apply_edit: true });
            await loadAdminFeedback();
          });
          bar.append(applyBtn);
        }
        const doneBtn = document.createElement("button");
        doneBtn.type = "button";
        doneBtn.className = "secondary";
        doneBtn.textContent = tr("تحديد كمراجَع", "Mark Resolved");
        doneBtn.onclick = A().run(async () => {
          await A().api(`/api/admin/feedback/${f.id}`, "PATCH", { status: "resolved", apply_edit: false });
          await loadAdminFeedback();
        });
        bar.append(doneBtn);
        card.append(bar);
      }
      box.append(card);
    }
  }

  async function loadAdminSupport() {
    const box = $("adminSupportBox");
    const res = await A().api("/api/admin/chat/threads");
    box.replaceChildren();
    const threads = res.threads || [];
    if (!threads.length) {
      box.append(Object.assign(document.createElement("div"), { className: "empty", textContent: tr("لا توجد رسائل دعم من المستخدمين بعد.", "No support chat messages yet.") }));
      return;
    }
    const listWrap = document.createElement("div");
    listWrap.className = "exam-chips";
    const threadView = document.createElement("div");
    for (const th of threads) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "exam-chip" + (adminSupportUid === th.user_id ? " active" : "");
      b.textContent = `${th.user_email} (${th.total}${th.unread ? " · " + th.unread + " جديد" : ""})`;
      b.onclick = A().run(async () => {
        adminSupportUid = th.user_id;
        listWrap.querySelectorAll(".exam-chip").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        const detail = await A().api(`/api/admin/chat/threads/${th.user_id}`);
        threadView.replaceChildren();
        const body = document.createElement("div");
        body.className = "chat-body";
        body.style.border = "1px solid var(--line)";
        body.style.borderRadius = "12px";
        for (const m of detail.messages || []) {
          const bub = document.createElement("div");
          bub.className = "chat-bubble " + (m.sender_role === "admin" ? "chat-admin" : "chat-user");
          bub.textContent = m.body;
          body.append(bub);
        }
        const form = document.createElement("form");
        form.className = "chat-form";
        const inp = document.createElement("input");
        inp.required = true;
        inp.placeholder = tr("اكتب رد الإدارة هنا...", "Write admin reply...");
        const send = document.createElement("button");
        send.type = "submit";
        send.textContent = tr("إرسال الرد", "Reply");
        form.append(inp, send);
        form.onsubmit = A().run(async () => {
          await A().api(`/api/admin/chat/threads/${th.user_id}`, "POST", { body: inp.value.trim() });
          inp.value = "";
          b.click();
        });
        threadView.append(body, form);
      });
      listWrap.append(b);
    }
    box.append(listWrap, threadView);
  }

  function initAdminTabs() {
    $("admTabUsers") && ($("admTabUsers").onclick = () => switchAdminTab("adminUsersBox"));
    $("admTabAnalytics") && ($("admTabAnalytics").onclick = A().run(async () => {
      switchAdminTab("adminAnalyticsBox");
      await loadAdminAnalytics();
    }));
    $("admTabFeedback") && ($("admTabFeedback").onclick = A().run(async () => {
      switchAdminTab("adminFeedbackBox");
      await loadAdminFeedback();
    }));
    $("admTabSupport") && ($("admTabSupport").onclick = A().run(async () => {
      switchAdminTab("adminSupportBox");
      await loadAdminSupport();
    }));
  }

  // =========================================================================
  // 10. Floating User Support Chat Drawer
  // =========================================================================
  async function loadUserChat() {
    const res = await A().api("/api/chat/messages");
    const body = $("chatBody");
    body.replaceChildren();
    const msgs = res.messages || [];
    if (!msgs.length) {
      const e = document.createElement("div");
      e.className = "small";
      e.textContent = tr("مرحباً بك! اكتب رسالتك أو طلب تفعيل Pro وسيرد عليك المشرف هنا مباشرةً.", "Welcome! Send your question or Pro request and the admin will reply right here.");
      body.append(e);
      return;
    }
    for (const m of msgs) {
      const b = document.createElement("div");
      b.className = "chat-bubble " + (m.sender_role === "admin" ? "chat-admin" : "chat-user");
      b.textContent = m.body;
      body.append(b);
    }
    body.scrollTop = body.scrollHeight;
  }

  function initSupportChat() {
    const fab = $("chatFab");
    const drawer = $("chatDrawer");
    if (!fab || !drawer) return;
    fab.onclick = A().run(async () => {
      const opening = drawer.classList.contains("hidden");
      drawer.classList.toggle("hidden");
      if (opening) await loadUserChat();
    });
    $("chatCloseBtn").onclick = () => drawer.classList.add("hidden");
    $("chatForm").onsubmit = A().run(async () => {
      const inp = $("chatInput");
      const text = inp.value.trim();
      if (!text) return;
      await A().api("/api/chat/messages", "POST", { body: text });
      inp.value = "";
      await loadUserChat();
    });
  }

  // =========================================================================
  // 11. Multi-Agent Second Opinion / Consensus Deep Medical Summary (LTR)
  // =========================================================================
  const selectedConsensusAgents = new Set(["gemini", "openai", "claude"]);
  function renderConsensusAgents() {
    const box = $("consensusAgentsBox");
    if (!box) return;
    box.replaceChildren();
    const configured = (window.aiProviders || []).map((p) => p.id);
    const catalog = [
      ["gemini", "Gemini"],
      ["openai", "ChatGPT (OpenAI)"],
      ["claude", "Claude (Anthropic)"],
    ];
    for (const [id, name] of catalog) {
      const isAvail = configured.includes(id);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "exam-chip" + (isAvail && selectedConsensusAgents.has(id) ? " active" : "");
      btn.disabled = !isAvail;
      btn.textContent = isAvail ? `✓ ${name}` : `${name} (${tr("أضف المفتاح", "Add API key")})`;
      btn.onclick = () => {
        if (selectedConsensusAgents.has(id)) selectedConsensusAgents.delete(id);
        else selectedConsensusAgents.add(id);
        renderConsensusAgents();
      };
      box.append(btn);
    }
  }

  function renderConsensusSummary(res) {
    const out = $("consensusOutput");
    out.replaceChildren();
    const doc = document.createElement("article");
    doc.className = "consensus-doc";
    doc.dir = "ltr";

    const head = document.createElement("div");
    head.className = "cons-header";
    const topRow = document.createElement("div");
    topRow.style.cssText = "display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap";
    const hWrap = document.createElement("div");
    const h1 = document.createElement("h1");
    h1.textContent = res.title || res.topic || "Deep Medical Consensus Summary";
    hWrap.append(h1);
    if (res.subtitle) {
      const sub = document.createElement("p");
      sub.className = "cons-sub";
      sub.textContent = res.subtitle;
      hWrap.append(sub);
    }
    const toolbar = document.createElement("div");
    toolbar.className = "report-toolbar";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.textContent = "Copy Summary";
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(doc.innerText);
        copyBtn.textContent = "Copied ✓";
        setTimeout(() => { copyBtn.textContent = "Copy Summary"; }, 2000);
      } catch {}
    };
    const printBtn = document.createElement("button");
    printBtn.type = "button";
    printBtn.className = "secondary";
    printBtn.textContent = "Print / PDF";
    printBtn.onclick = () => window.print();
    toolbar.append(copyBtn, printBtn);
    topRow.append(hWrap, toolbar);
    head.append(topRow);

    const agentsRow = document.createElement("div");
    agentsRow.className = "cons-agents";
    const modePill = document.createElement("span");
    modePill.className = "cons-agent-pill";
    modePill.textContent = res.consensus_mode === "multi_provider" ? "Multi-AI Consensus" : "3-Specialist Consensus";
    agentsRow.append(modePill);
    for (const ag of res.agents_used || []) {
      const p = document.createElement("span");
      p.className = "cons-agent-pill";
      p.textContent = "✦ " + ag;
      agentsRow.append(p);
    }
    head.append(agentsRow);
    doc.append(head);

    if (res.executive_summary) {
      const exec = document.createElement("div");
      exec.className = "cons-exec";
      const st = document.createElement("strong");
      st.textContent = "Executive Clinical Summary: ";
      exec.append(st, document.createTextNode(res.executive_summary));
      doc.append(exec);
    }

    for (const sec of res.sections || []) {
      const secEl = document.createElement("section");
      secEl.className = "cons-section";
      const h2 = document.createElement("h2");
      h2.className = "cons-h2";
      h2.textContent = sec.heading;
      secEl.append(h2);

      for (const sub of sec.subheadings || []) {
        const subBox = document.createElement("div");
        subBox.className = "cons-subblock";
        if (sub.title) {
          const h3 = document.createElement("h3");
          h3.className = "cons-h3";
          h3.textContent = sub.title;
          subBox.append(h3);
        }
        if (sub.bullets?.length) {
          const ul = document.createElement("ul");
          for (const b of sub.bullets) {
            const li = document.createElement("li");
            li.textContent = b;
            ul.append(li);
          }
          subBox.append(ul);
        }
        if (sub.pearl) {
          const pearl = document.createElement("div");
          pearl.className = "cons-pearl";
          pearl.textContent = "Clinical Pearl: " + sub.pearl;
          subBox.append(pearl);
        }
        if (sub.citation) {
          const cite = document.createElement("div");
          cite.className = "cons-cite";
          cite.textContent = "Source: " + sub.citation;
          subBox.append(cite);
        }
        secEl.append(subBox);
      }
      doc.append(secEl);
    }

    if (res.consensus_points?.length || res.second_opinion_notes?.length) {
      const grid = document.createElement("div");
      grid.className = "cons-grid-2";
      if (res.consensus_points?.length) {
        const ag = document.createElement("div");
        ag.className = "cons-agree";
        const h3 = document.createElement("h3");
        h3.textContent = "✓ High-Confidence Consensus Points";
        const ul = document.createElement("ul");
        for (const p of res.consensus_points) {
          const li = document.createElement("li");
          li.textContent = p;
          ul.append(li);
        }
        ag.append(h3, ul);
        grid.append(ag);
      }
      if (res.second_opinion_notes?.length) {
        const nt = document.createElement("div");
        nt.className = "cons-notes";
        const h3 = document.createElement("h3");
        h3.textContent = "⚖ Second-Opinion Caveats & Pitfalls";
        const ul = document.createElement("ul");
        for (const p of res.second_opinion_notes) {
          const li = document.createElement("li");
          li.textContent = p;
          ul.append(li);
        }
        nt.append(h3, ul);
        grid.append(nt);
      }
      doc.append(grid);
    }

    out.append(doc);
  }

  function initConsensus() {
    const btn = $("consensusRunBtn");
    if (!btn) return;
    btn.onclick = A().run(async () => {
      const ids = Array.from(pickerSets.consensus);
      const topic = $("consensusTopic").value.trim();
      if (!ids.length) throw Error(tr("اختر مرجعاً واحداً على الأقل.", "Select at least one reference."));
      if (!topic) throw Error(tr("أدخل الموضوع الطبي.", "Enter a medical topic."));
      btn.disabled = true;
      $("status").textContent = tr("جارٍ استشارة الوكلاء وإعداد الملخص الطبي العميق والمنظّم...", "Running Multi-Agent Second Opinion Consensus...");
      try {
        const res = await A().api("/api/consensus-summary", "POST", {
          books: ids,
          topic,
          agents: Array.from(selectedConsensusAgents),
          lang: $("consensusLang").value,
        });
        renderConsensusSummary(res);
        $("consensusOutput").scrollIntoView({ behavior: "smooth", block: "start" });
        $("status").textContent = "";
      } finally {
        btn.disabled = false;
      }
    });
  }

  // =========================================================================
  // Bootstrap & Hooks
  // =========================================================================
  let initialized = false;
  function bootstrap() {
    if (initialized) return;
    initialized = true;
    initVoiceDictation();
    initCompare();
    initConsensus();
    initMcqGenerator();
    initOsce();
    initExamsAndFeedback();
    initAdminTabs();
    initSupportChat();
    renderCalculators();
  }

  window.MedRefV1 = {
    attachSummaryPoster,
    openQuestionFeedback,
    onReady: () => {
      bootstrap();
      renderConsensusAgents();
      renderRefChecklist("compareRefList", "compare");
      renderRefChecklist("consensusRefList", "consensus");
      renderRefChecklist("mcqRefList", "mcq");
      renderRefChecklist("osceRefList", "osce");
    },
    onBooksLoaded: () => {
      renderRefChecklist("compareRefList", "compare");
      renderRefChecklist("consensusRefList", "consensus");
      renderRefChecklist("mcqRefList", "mcq");
      renderRefChecklist("osceRefList", "osce");
    },
    onModeChange: (m) => {
      bootstrap();
      if (m === "compare") renderRefChecklist("compareRefList", "compare");
      if (m === "consensus") {
        renderConsensusAgents();
        renderRefChecklist("consensusRefList", "consensus");
      }
      if (m === "mcq") renderRefChecklist("mcqRefList", "mcq");
      if (m === "osce") renderRefChecklist("osceRefList", "osce");
      if (m === "calculators") renderCalculators();
      if (m === "banks") A().run(() => loadExamCategory(examCategory))();
    },
  };
})();
