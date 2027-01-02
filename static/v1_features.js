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
  // 4. Shared Multi-Reference Grouping & Checklist Helper
  // =========================================================================
  function groupBooks(books) {
    const map = new Map();
    for (const b of books || []) {
      const col = (b.collection_name || b.title || "").trim() || b.title || "Reference";
      const key = `${b.scope || "public"}||${col}`;
      if (!map.has(key)) {
        map.set(key, {
          key,
          scope: b.scope || "public",
          name: col,
          books: [],
          ids: [],
          totalPages: 0,
        });
      }
      const g = map.get(key);
      g.books.push(b);
      g.ids.push(String(b.id));
      g.totalPages += Number(b.pages || 0);
    }
    return Array.from(map.values());
  }

  const pickerSets = { compare: new Set(), consensus: new Set(), mcq: new Set(), osce: new Set() };
  function renderRefChecklist(containerId, key) {
    const box = $(containerId);
    if (!box) return;
    const books = A()?.getBooks?.() || [];
    const groups = groupBooks(books);
    const set = pickerSets[key];
    const valid = new Set(books.map((b) => String(b.id)));
    for (const id of Array.from(set)) if (!valid.has(id)) set.delete(id);
    if (set.size === 0 && groups.length === 1) {
      for (const id of groups[0].ids) set.add(id);
    }
    box.replaceChildren();
    if (!groups.length) {
      const e = document.createElement("div");
      e.className = "empty";
      e.textContent = tr("لا توجد مراجع بعد. ارفع مراجعك من «المكتبة والمراجع».", "No references yet. Upload books first.");
      box.append(e);
      return;
    }
    for (const g of groups) {
      const checked = g.ids.some((id) => set.has(id));
      const row = document.createElement("label");
      row.className = "ref-check-item" + (checked ? " checked" : "");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = checked;
      cb.onchange = () => {
        for (const id of g.ids) {
          if (cb.checked) set.add(id);
          else set.delete(id);
        }
        row.classList.toggle("checked", cb.checked);
      };
      const meta = document.createElement("span");
      meta.className = "ref-check-meta";
      const st = document.createElement("strong");
      const partsTag = g.books.length > 1 ? ` (${g.books.length} ${tr("أجزاء", "parts")})` : "";
      st.textContent = (g.scope === "private" ? "[خاص] " : "[عام] ") + g.name + partsTag;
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
  // 8. Step-by-Step Boards (Arab/Yemeni Part 1 & Part 2) & Question Banks UI
  // =========================================================================
  let examCategory = "arab_board";
  let examPart = "part2"; // "part1" | "part2"
  let examViewMode = "year"; // "year" | "system"
  let activeBankName = "";
  let currentQbPage = "qbankStepRoot";
  let qbankSummaryCache = null;
  let practiceBackTarget = "root"; // "detail" | "chapters" | "banksGrid" | "root"
  let currentFeedbackQ = null;

  const QB_PAGES = [
    "qbankStepRoot",
    "qbankStepParts",
    "qbankStepBoardDetail",
    "qbankStepBanksGrid",
    "qbankStepBankChapters",
    "practice",
    "matching",
    "smartExamImportPanel",
    "adminMoveBankPanel",
    "readyPanel",
    "importing",
  ];

  function showQBankPage(activeId) {
    currentQbPage = activeId;
    for (const id of QB_PAGES) {
      $(id)?.classList.toggle("hidden", id !== activeId);
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function _isAdminUser() {
    return Boolean(A().getUser?.()?.admin);
  }

  function _sessionLabel(sess) {
    if (sess === "session1") return tr("الدورة الأولى", "Session 1");
    if (sess === "session2") return tr("الدورة الثانية", "Session 2");
    return sess || "";
  }

  let uploadReturn = null;
  function openUploadFor(ctx, returnFn) {
    uploadReturn = returnFn || null;
    const cat = ctx.category || examCategory;
    if ($("impCategory")) $("impCategory").value = cat;
    if ($("impPart")) $("impPart").value = cat === "bank" ? "" : (ctx.part || examPart || "part2");
    if ($("impYear")) $("impYear").value = ctx.year || "";
    if ($("impSession")) $("impSession").value = ctx.session || "";
    const sel = $("impSystem");
    if (sel) {
      const v = ctx.chapter || ctx.system || "auto";
      if (![...sel.options].some((o) => o.value === v)) {
        const o = document.createElement("option");
        o.value = v; o.textContent = v; sel.append(o);
      }
      sel.value = v;
    }
    if ($("impBankName")) $("impBankName").value = ctx.bank || "";
    const parts = [_boardLabel(cat)];
    if (cat !== "bank" && (ctx.part || examPart)) parts.push(_partLabel(ctx.part || examPart));
    if (ctx.year) parts.push(tr("سنة ", "Year ") + ctx.year);
    if (ctx.session) parts.push(_sessionLabel(ctx.session));
    if (ctx.system) parts.push(ctx.system);
    if (ctx.bank) parts.push(ctx.bank);
    if (ctx.chapter) parts.push(ctx.chapter);
    const banner = $("smartImportContext");
    if (banner) banner.textContent = tr("الرفع إلى: ", "Uploading to: ") + parts.join(" · ");
    showQBankPage("smartExamImportPanel");
  }
  function _addFilesBtn(ctx, returnFn) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "secondary qb-add-files-btn";
    b.textContent = tr("+ ملفات", "+ Files");
    b.onclick = (e) => { e.stopPropagation(); openUploadFor(ctx, returnFn); };
    return b;
  }
  function _deleteCardBtn(ctx, returnFn) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "secondary qb-delete-btn";
    b.textContent = tr("🗑 حذف", "🗑 Delete");
    b.onclick = A().run(async (e) => {
      e.stopPropagation();
      const sessTxt = ctx.session ? ` · ${_sessionLabel(ctx.session)}` : "";
      const targetName = (ctx.bank && ctx.chapter ? `${ctx.bank} · ${ctx.chapter}` : "")
        || ctx.bank
        || (ctx.year ? `${_boardLabel(ctx.category)} · ${_partLabel(ctx.part)} · ${tr("سنة ", "Year ")}${ctx.year}${sessTxt}` : "")
        || (ctx.system ? `${_boardLabel(ctx.category)} · ${_partLabel(ctx.part)} · ${ctx.system}` : "");
      if (!targetName) return;
      const msg = tr(
        `هل أنت متأكد من حذف «${targetName}» وجميع أسئلته نهائياً؟ لا يمكن التراجع عن هذه العملية.`,
        `Are you sure you want to permanently delete "${targetName}" and all its questions? This cannot be undone.`,
      );
      if (!window.confirm(msg)) return;
      b.disabled = true;
      try {
        const payload = {
          category: ctx.category || examCategory,
          exam_part: ctx.category === "bank" ? "" : (ctx.part || examPart || ""),
          exam_year: ctx.year || "",
          system_name: ctx.system || "",
          bank: ctx.bank || "",
          chapter: ctx.chapter || "",
        };
        if (ctx.year && ctx.session !== undefined) payload.exam_session = ctx.session;
        await A().api("/api/admin/exams/delete-bank", "POST", payload);
        await refreshQBankSummary();
        if (returnFn) await returnFn();
      } finally {
        b.disabled = false;
      }
    });
    return b;
  }
  function _wrapCard(card, ctx, returnFn) {
    if (!_isAdminUser()) return card;
    const w = document.createElement("div");
    w.className = "qb-card-wrap";
    const actions = document.createElement("div");
    actions.className = "qb-card-actions";
    actions.append(_addFilesBtn(ctx, returnFn), _deleteCardBtn(ctx, returnFn));
    w.append(card, actions);
    return w;
  }

  function _boardLabel(cat) {
    if (cat === "arab_board") return tr("البورد العربي", "Arab Board");
    if (cat === "yemeni_board") return tr("البورد اليمني", "Yemeni Board");
    return tr("بنوك الأسئلة", "Question Banks");
  }

  function _partLabel(part) {
    return part === "part1" ? tr("Part 1 — الجزء الأول", "Part 1") : tr("Part 2 — الجزء الثاني", "Part 2");
  }

  function _qLabel(n) {
    return tr(`${n} سؤال`, `${n} Qs`);
  }

  async function refreshQBankSummary() {
    qbankSummaryCache = await A().api("/api/exams/summary");
    const ab = qbankSummaryCache.arab_board || { total: 0, part1: 0, part2: 0 };
    const yb = qbankSummaryCache.yemeni_board || { total: 0, part1: 0, part2: 0 };
    const bk = qbankSummaryCache.bank || { total: 0, banks_count: 0, banks: [] };
    if ($("qbCountArab")) $("qbCountArab").textContent = _qLabel(ab.total);
    if ($("qbCountYemeni")) $("qbCountYemeni").textContent = _qLabel(yb.total);
    if ($("qbCountBanks")) {
      $("qbCountBanks").textContent = tr(
        `${bk.banks_count} بنك · ${bk.total} سؤال`,
        `${bk.banks_count} banks · ${bk.total} Qs`,
      );
    }
    return qbankSummaryCache;
  }

  async function openQBankRoot() {
    showQBankPage("qbankStepRoot");
    try {
      await refreshQBankSummary();
    } catch (_) {}
  }

  async function openBoardParts(cat) {
    examCategory = cat;
    const sum = qbankSummaryCache || (await refreshQBankSummary());
    const info = sum[cat] || { total: 0, part1: 0, part2: 0 };
    if ($("qbPartsTitle")) $("qbPartsTitle").textContent = _boardLabel(cat);
    for (const n of [1, 2]) $("qbAddPart" + n)?.classList.toggle("hidden", !_isAdminUser());
    if ($("qbCountPart1")) $("qbCountPart1").textContent = _qLabel(info.part1 || 0);
    if ($("qbCountPart2")) $("qbCountPart2").textContent = _qLabel(info.part2 || 0);
    showQBankPage("qbankStepParts");
  }

  async function openPracticeForQuestions(title, ids, backTarget, resumeKey) {
    practiceBackTarget = backTarget || "root";
    if ($("qbPracticeTitle")) $("qbPracticeTitle").textContent = title;
    showQBankPage("practice");
    $("quiz").replaceChildren();
    const ctxKey = resumeKey || title || "default";
    A().setStudyContext?.(ctxKey);
    A().setQids(ids);
    if (!ids.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = tr("لا توجد أسئلة مطابقة في هذا القسم.", "No matching questions in this section.");
      $("quiz").append(empty);
    } else {
      const startIdx = A().getResumeIndex ? A().getResumeIndex(ids, ctxKey) : 0;
      await A().quizAt(startIdx);
    }
  }

  async function openBoardPartDetail(cat, part, preferredMode) {
    examCategory = cat || examCategory;
    examPart = part || examPart;
    if (preferredMode) examViewMode = preferredMode;
    if ($("qbDetailTitle")) {
      $("qbDetailTitle").textContent = `${_boardLabel(examCategory)} · ${_partLabel(examPart)}`;
    }
    if ($("qbDetailAdminImport")) {
      $("qbDetailAdminImport").classList.toggle("hidden", !_isAdminUser());
    }
    showQBankPage("qbankStepBoardDetail");

    const catData = await A().api(
      `/api/exams/catalog?category=${encodeURIComponent(examCategory)}&part=${encodeURIComponent(examPart)}`,
    );
    const years = catData.years || [];
    const systems = catData.systems || [];
    if (!preferredMode && examViewMode === "year" && !years.length && systems.length) {
      examViewMode = "system";
    }
    $("examByYear")?.classList.toggle("secondary", examViewMode !== "year");
    $("examBySystem")?.classList.toggle("secondary", examViewMode !== "system");

    const grid = $("examFilterChips");
    grid.replaceChildren();
    const list = examViewMode === "year" ? years : systems;
    if (!list.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.style.gridColumn = "1 / -1";
      empty.textContent = tr(
        "لا توجد أسئلة في هذا الجزء بعد. يمكن للمشرف رفع الأسئلة أو نقل بنك إليه.",
        "No questions in this part yet. Admins can upload or move a bank here.",
      );
      grid.append(empty);
    }

    list.forEach((entry) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "qb-item-card";
      const val = examViewMode === "year" ? String(entry.year) : entry.system;
      const sess = examViewMode === "year" ? String(entry.session || "") : "";
      const titleEl = document.createElement("strong");
      titleEl.textContent = examViewMode === "year" ? tr(`سنة ${val}`, `Year ${val}`) : val;
      card.append(titleEl);
      if (sess) {
        const sessEl = document.createElement("span");
        sessEl.className = "qb-session-badge";
        sessEl.textContent = _sessionLabel(sess);
        card.append(sessEl);
      }
      const pill = document.createElement("span");
      pill.className = "qb-count-pill";
      pill.textContent = _qLabel(entry.total);
      card.append(pill);
      card.onclick = A().run(async () => {
        const params = { category: examCategory, part: examPart };
        if (examViewMode === "year") {
          params.year = val;
          params.session = sess;
        } else {
          params.system = val;
        }
        const ids = await A().api("/api/exams/questions?" + new URLSearchParams(params));
        const sessPart = sess ? ` · ${_sessionLabel(sess)}` : "";
        const label = `${_boardLabel(examCategory)} · ${examPart === "part1" ? "Part 1" : "Part 2"} · ${val}${sessPart}`;
        const rKey = `${examCategory}:${examPart}:${examViewMode}:${val}:${sess}`;
        await openPracticeForQuestions(label, ids, "detail", rKey);
      });
      const ctx = { category: examCategory, part: examPart };
      if (examViewMode === "year") {
        ctx.year = val;
        ctx.session = sess;
      } else {
        ctx.system = val;
      }
      grid.append(_wrapCard(card, ctx, () => openBoardPartDetail(examCategory, examPart)));
    });

    if (_isAdminUser()) {
      const addCard = document.createElement("button");
      addCard.type = "button";
      addCard.className = "qb-item-card qb-add-bank-card";
      const plus = document.createElement("span");
      plus.style.fontSize = "28px";
      plus.textContent = "＋";
      const lbl = document.createElement("strong");
      lbl.textContent = tr("إضافة نماذج", "Add Models");
      const sub = document.createElement("small");
      sub.className = "muted";
      sub.textContent = tr("JSON / JSONL.GZ / PDF / صور", "JSON / JSONL.GZ / PDF / Images");
      addCard.append(plus, lbl, sub);
      addCard.onclick = () => {
        if ($("qbDetailInlineAdd")) {
          $("qbDetailInlineAdd").classList.remove("hidden");
          $("qbDetailInlineAdd").scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      };
      grid.append(addCard);
    }

    if ($("qbDetailInlineAddTitle")) {
      const modeLbl = examViewMode === "year" ? tr("حسب السنوات والدورات", "By Years & Sessions") : tr("حسب المواضيع", "By Topics");
      $("qbDetailInlineAddTitle").textContent = `${tr("إضافة نماذج", "Add Models")} · ${_boardLabel(examCategory)} · ${_partLabel(examPart)} · ${modeLbl}`;
    }
  }

  async function openBankChapters(bankName) {
    examCategory = "bank";
    activeBankName = bankName || activeBankName;
    if (!activeBankName) return openQuestionBanksGrid();
    if ($("qbChaptersTitle")) $("qbChaptersTitle").textContent = activeBankName;
    if ($("qbChaptersAdminImport")) {
      $("qbChaptersAdminImport").classList.toggle("hidden", !_isAdminUser());
    }
    const data = await A().api(
      "/api/exams/bank-chapters?" + new URLSearchParams({ category: "bank", bank: activeBankName }),
    );
    const chapters = data.chapters || [];
    if ($("qbChaptersTotal")) {
      $("qbChaptersTotal").textContent = tr(
        `${chapters.length} شبتر · ${data.total || 0} سؤال`,
        `${chapters.length} Chapters · ${data.total || 0} Qs`,
      );
    }
    const grid = $("qbankChaptersCards");
    grid.replaceChildren();
    if (!chapters.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.style.gridColumn = "1 / -1";
      empty.textContent = tr("لا توجد شباتر أو أسئلة في هذا البنك حالياً.", "No chapters or questions in this bank yet.");
      grid.append(empty);
    } else {
      chapters.forEach((entry) => {
        const card = document.createElement("button");
        card.type = "button";
        card.className = "qb-item-card qb-chapter-card";
        const icon = document.createElement("span");
        icon.style.fontSize = "22px";
        icon.textContent = "📑";
        const titleEl = document.createElement("strong");
        titleEl.textContent = entry.chapter;
        const pill = document.createElement("span");
        pill.className = "qb-count-pill";
        pill.textContent = _qLabel(entry.total);
        card.append(icon, titleEl, pill);
        card.onclick = A().run(async () => {
          const ids = await A().api(
            "/api/exams/questions?" + new URLSearchParams({
              category: "bank",
              bank: activeBankName,
              chapter: entry.chapter,
            }),
          );
          await openPracticeForQuestions(
            `${activeBankName} · ${entry.chapter}`,
            ids,
            "chapters",
            `bank:${activeBankName}:chap:${entry.chapter}`,
          );
        });
        grid.append(_wrapCard(
          card,
          { category: "bank", bank: activeBankName, chapter: entry.chapter },
          () => openBankChapters(activeBankName),
        ));
      });
    }
    showQBankPage("qbankStepBankChapters");
  }

  async function openQuestionBanksGrid() {
    examCategory = "bank";
    if ($("qbBanksAdminImport")) {
      $("qbBanksAdminImport").classList.toggle("hidden", !_isAdminUser());
    }
    const sum = await refreshQBankSummary();
    const banks = (sum.bank && sum.bank.banks) || [];
    const grid = $("qbankBanksCards");
    grid.replaceChildren();

    banks.forEach((entry) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "qb-item-card";
      const icon = document.createElement("span");
      icon.style.fontSize = "22px";
      icon.textContent = "📘";
      const titleEl = document.createElement("strong");
      titleEl.textContent = entry.bank;
      const hint = document.createElement("small");
      hint.className = "muted";
      hint.textContent = tr("تصفح الشباتر المنظمة ←", "Browse Chapters →");
      const pill = document.createElement("span");
      pill.className = "qb-count-pill";
      pill.textContent = _qLabel(entry.total);
      card.append(icon, titleEl, hint, pill);
      card.onclick = A().run(() => openBankChapters(entry.bank));
      grid.append(_wrapCard(card, { category: "bank", bank: entry.bank }, () => openQuestionBanksGrid()));
    });

    if (!banks.length && !_isAdminUser()) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.style.gridColumn = "1 / -1";
      empty.textContent = tr("لا توجد بنوك أسئلة مضافة حالياً.", "No question banks available yet.");
      grid.append(empty);
    }

    // Admin-only "+ Add Bank" card
    if (_isAdminUser()) {
      const addCard = document.createElement("button");
      addCard.type = "button";
      addCard.id = "qbankAddBankCard";
      addCard.className = "qb-item-card qb-add-bank-card";
      const plus = document.createElement("span");
      plus.style.fontSize = "28px";
      plus.textContent = "＋";
      const lbl = document.createElement("strong");
      lbl.textContent = tr("أضف بنك", "Add Bank");
      const sub = document.createElement("small");
      sub.className = "muted";
      sub.textContent = tr("رفع ملف كامل وتوزيعه على الشباتر", "Upload full bank & auto-split chapters");
      addCard.append(plus, lbl, sub);
      addCard.onclick = () => openUploadFor({ category: "bank" }, () => openQuestionBanksGrid());
      grid.append(addCard);
    }

    showQBankPage("qbankStepBanksGrid");
  }

  async function goQBankBack() {
    if (currentQbPage === "practice") {
      if (practiceBackTarget === "chapters") return openBankChapters(activeBankName);
      if (practiceBackTarget === "detail") return openBoardPartDetail(examCategory, examPart);
      if (practiceBackTarget === "banksGrid") return openQuestionBanksGrid();
      return openQBankRoot();
    }
    if (currentQbPage === "qbankStepBankChapters") return openQuestionBanksGrid();
    if (currentQbPage === "qbankStepBoardDetail") return openBoardParts(examCategory);
    if (currentQbPage === "qbankStepParts" || currentQbPage === "qbankStepBanksGrid") return openQBankRoot();
    if (currentQbPage === "smartExamImportPanel") {
      const f = uploadReturn;
      uploadReturn = null;
      return f ? f() : openQBankRoot();
    }
    return openQBankRoot();
  }

  async function loadExamCategory(cat) {
    if (!cat || cat === "root") return openQBankRoot();
    if (cat === "bank") return openQuestionBanksGrid();
    return openBoardParts(cat);
  }

  function initExamsAndFeedback() {
    // Root 3 main cards
    if ($("qbankCardArab")) $("qbankCardArab").onclick = A().run(() => openBoardParts("arab_board"));
    if ($("qbankCardYemeni")) $("qbankCardYemeni").onclick = A().run(() => openBoardParts("yemeni_board"));
    if ($("qbankCardBanks")) $("qbankCardBanks").onclick = A().run(() => openQuestionBanksGrid());

    // Board Part 1 / Part 2 cards
    if ($("qbBtnPart1")) $("qbBtnPart1").onclick = A().run(() => openBoardPartDetail(examCategory, "part1", "year"));
    if ($("qbBtnPart2")) $("qbBtnPart2").onclick = A().run(() => openBoardPartDetail(examCategory, "part2", "year"));

    // Back buttons (always return to exact previous page)
    if ($("qbBackFromParts")) $("qbBackFromParts").onclick = A().run(() => openQBankRoot());
    if ($("qbBackFromBanks")) $("qbBackFromBanks").onclick = A().run(() => openQBankRoot());
    if ($("qbBackFromChapters")) $("qbBackFromChapters").onclick = A().run(() => openQuestionBanksGrid());
    if ($("qbBackFromDetail")) $("qbBackFromDetail").onclick = A().run(() => openBoardParts(examCategory));
    if ($("qbBackFromPractice")) {
      $("qbBackFromPractice").onclick = A().run(() => goQBankBack());
    }
    if ($("qbBackFromImport")) {
      $("qbBackFromImport").onclick = A().run(() => goQBankBack());
    }
    if ($("qbChaptersAdminImport")) {
      $("qbChaptersAdminImport").onclick = () =>
        openUploadFor({ category: "bank", bank: activeBankName }, () => openBankChapters(activeBankName));
    }
    if ($("qbChaptersStudyAll")) {
      $("qbChaptersStudyAll").onclick = A().run(async () => {
        const ids = await A().api(
          "/api/exams/questions?" + new URLSearchParams({ category: "bank", bank: activeBankName }),
        );
        await openPracticeForQuestions(activeBankName, ids, "chapters", `bank:${activeBankName}:ALL`);
      });
    }
    for (const n of [1, 2]) {
      const b = $("qbAddPart" + n);
      if (b) b.onclick = () => openUploadFor({ category: examCategory, part: "part" + n }, () => openBoardParts(examCategory));
    }
    document.querySelectorAll('[data-qb-home="1"]').forEach((btn) => {
      btn.onclick = A().run(() => openQBankRoot());
    });

    // Detail Admin quick upload (inline inside current Board/Part/Mode)
    if ($("qbDetailAdminImport")) {
      $("qbDetailAdminImport").onclick = () => {
        if ($("qbDetailInlineAdd")) {
          $("qbDetailInlineAdd").classList.toggle("hidden");
        }
      };
    }
    if ($("qbDetailInlineAddClose")) {
      $("qbDetailInlineAddClose").onclick = () => {
        if ($("qbDetailInlineAdd")) $("qbDetailInlineAdd").classList.add("hidden");
      };
    }
    if ($("qbBanksAdminImport")) {
      $("qbBanksAdminImport").onclick = () =>
        openUploadFor({ category: "bank" }, () => openQuestionBanksGrid());
    }
    if ($("qbDetailInlineForm")) {
      $("qbDetailInlineForm").onsubmit = A().run(async () => {
        const files = Array.from($("qbInlineFiles").files || []);
        if (!files.length) throw Error(tr("اختر ملفاً واحداً على الأقل.", "Select at least one file."));
        const btn = $("qbInlineSubmitBtn");
        btn.disabled = true;
        $("qbInlineStatus").textContent = tr("جارٍ رفع وتصنيف النموذج...", "Uploading & classifying model...");
        try {
          const fd = new FormData();
          fd.append("category", examCategory);
          fd.append("exam_part", examPart);
          fd.append("exam_year", ($("qbInlineYear")?.value || "").trim());
          fd.append("exam_session", ($("qbInlineSession")?.value || "").trim());
          fd.append("system_name", $("qbInlineSystem")?.value || "auto");
          fd.append("bank", ($("qbInlineBankName")?.value || "").trim());
          for (const f of files) fd.append("files", f);
          const res = await A().api("/api/exams/import", "POST", fd);
          const breakdown = Object.entries(res.by_system || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
          $("qbInlineStatus").textContent = tr(
            `✓ تم استيراد ${res.imported} سؤالاً بنجاح (تم تخطي ${res.skipped}). التوزيع: ${breakdown}`,
            `✓ Imported ${res.imported} question(s) (skipped ${res.skipped}). Breakdown: ${breakdown}`,
          );
          $("qbDetailInlineForm").reset();
          await refreshQBankSummary();
          await openBoardPartDetail(examCategory, examPart, examViewMode);
        } finally {
          btn.disabled = false;
        }
      });
    }

    // Legacy tab buttons (kept functional)
    for (const [id, c] of [["examCatArab", "arab_board"], ["examCatYemeni", "yemeni_board"], ["examCatBanks", "bank"]]) {
      const el = $(id);
      if (el) el.onclick = A().run(() => loadExamCategory(c));
    }
    if ($("examByYear")) {
      $("examByYear").onclick = A().run(() => openBoardPartDetail(examCategory, examPart, "year"));
    }
    if ($("examBySystem")) {
      $("examBySystem").onclick = A().run(() => openBoardPartDetail(examCategory, examPart, "system"));
    }
    if ($("matchTab")) {
      $("matchTab").onclick = () => showQBankPage("matching");
    }
    if ($("smartImportTab")) {
      $("smartImportTab").onclick = () => {
        showQBankPage("smartExamImportPanel");
        if ($("impCategory")) $("impCategory").value = examCategory;
        if ($("impPart")) $("impPart").value = examCategory === "bank" ? "" : examPart;
      };
    }
    if ($("moveBankTab")) {
      $("moveBankTab").onclick = A().run(async () => {
        showQBankPage("adminMoveBankPanel");
        const banks = await A().api("/api/banks");
        const sel = $("moveBankSelect");
        if (sel) {
          sel.replaceChildren();
          (banks || []).forEach((b) => {
            const opt = document.createElement("option");
            opt.value = b.bank;
            opt.textContent = `${b.bank} (${b.total})`;
            sel.append(opt);
          });
        }
      });
    }
    if ($("readyTab")) {
      $("readyTab").onclick = () => showQBankPage("readyPanel");
    }
    if ($("importTab")) {
      $("importTab").onclick = () => showQBankPage("importing");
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
          fd.append("exam_part", $("impPart") ? $("impPart").value : "");
          fd.append("exam_year", $("impYear").value.trim());
          fd.append("exam_session", ($("impSession")?.value || "").trim());
          fd.append("system_name", $("impSystem").value);
          fd.append("bank", $("impBankName").value.trim());
          for (const f of files) fd.append("files", f);
          const res = await A().api("/api/exams/import", "POST", fd);
          const breakdown = Object.entries(res.by_system || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
          $("smartImportStatus").textContent = tr(
            `✓ تم استيراد ${res.imported} سؤالاً بنجاح (تم تخطي ${res.skipped}). التوزيع على الشباتر/السيستمات: ${breakdown}`,
            `✓ Imported ${res.imported} question(s) (skipped ${res.skipped}). Chapters/Systems: ${breakdown}`,
          );
          $("smartExamImportForm").reset();
          await refreshQBankSummary();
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
  const selectedConsensusAgents = new Set(["medref_ai"]);
  function renderConsensusAgents() {
    const box = $("consensusAgentsBox");
    if (!box) return;
    box.replaceChildren();
    const badge = document.createElement("span");
    badge.className = "exam-chip active";
    badge.textContent = tr("✓ محرك MedReference AI الموحّد (مراجعة سريرية متعددة المنظور)", "✓ MedReference AI Unified Engine (Multi-Perspective Clinical Review)");
    box.append(badge);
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
  // 12. 5 Square Home Icons + Section Hub of Square Sub-Icons + Bottom Nav
  // =========================================================================
  const isAdminUser = () => Boolean(A()?.getUser?.()?.admin || A()?.getMe?.()?.admin);
  let activeHubGroupId = null;

  const NAV_GROUPS = [
    {
      id: "ai",
      icon: "🔬",
      ar: "البحث والذكاء",
      en: "AI & Search",
      shortAr: "البحث والذكاء",
      shortEn: "AI Search",
      descAr: "4 أدوات ذكية للمراجع",
      descEn: "4 smart reference tools",
      modes: [
        { id: "ask", icon: "🔍", ar: "بحث موثّق", en: "Ask", descAr: "إجابة موثّقة بالصفحة", descEn: "Page-cited answers" },
        { id: "summary", icon: "🧬", ar: "ملخص وبوستر", en: "Summary & Poster", descAr: "تلخيص وبوستر خوارزمي", descEn: "Summary & flowchart poster" },
        { id: "compare", icon: "⚖️", ar: "مقارنة المراجع", en: "Compare Refs", descAr: "اتفاق واختلاف الكتب", descEn: "Guideline vs textbook diff" },
        { id: "slides", icon: "📊", ar: "عرض تقديمي", en: "Slides PPTX", descAr: "بوربوينت مصوّر احترافي", descEn: "Notebook-style visual PPTX" },
      ],
    },
    {
      id: "clinical",
      icon: "🩺",
      ar: "الحالات والفحوصات",
      en: "Clinical & Labs",
      shortAr: "الحالات",
      shortEn: "Clinical",
      descAr: "التقارير والحاسبات",
      descEn: "Reports & calculators",
      modes: [
        { id: "clinical", icon: "📋", ar: "الفحوصات والميتنج", en: "Case & Labs", descAr: "تفسير صور وتقرير حالة", descEn: "Labs & meeting report" },
        { id: "calculators", icon: "🧮", ar: "الحاسبات السريرية", en: "Calculators", descAr: "8 حاسبات طبية دقيقة", descEn: "8 clinical calculators" },
      ],
    },
    {
      id: "boards",
      icon: "🎯",
      ar: "النماذج والبورد",
      en: "Boards & Exams",
      shortAr: "البورد",
      shortEn: "Boards",
      descAr: "عربي · يمني · بنوك",
      descEn: "Arab · Yemeni · Banks",
      modes: [
        { id: "banks", icon: "🏆", ar: "البورد والبنوك", en: "Boards & Banks", descAr: "عربي ويمني وسنوات وأجهزة", descEn: "Arab, Yemeni & banks" },
        { id: "mcq", icon: "📝", ar: "مولّد MCQ", en: "MCQ & Anki", descAr: "أسئلة مع تكرار متباعد", descEn: "MCQs + Anki export" },
        { id: "osce", icon: "🎙️", ar: "ممتحن OSCE", en: "OSCE Examiner", descAr: "محاكاة اختبار عملي", descEn: "Interactive OSCE station" },
      ],
    },
    {
      id: "library",
      icon: "📚",
      ar: "المكتبة والمراجع",
      en: "Library & Refs",
      shortAr: "المكتبة",
      shortEn: "Library",
      descAr: "الكتب والمحفوظات",
      descEn: "Books & saved items",
      modes: [
        { id: "refs", icon: "📘", ar: "المراجع والكتب", en: "References", descAr: "هاريسون، دافيدسون وكتبك", descEn: "Grouped textbooks & uploads" },
        { id: "library", icon: "🗂️", ar: "سجل المحفوظات", en: "Saved History", descAr: "آخر 100 بحث وتقرير", descEn: "Last 100 answers & reports" },
        { id: "verify", icon: "✅", ar: "تحقق من معلومة", en: "Verify Quotes", descAr: "مطابقة الاقتباس بالأصل", descEn: "Verify quotes against PDF" },
      ],
    },
    {
      id: "account",
      icon: "⚙️",
      ar: "الإدارة / حسابي",
      en: "Admin / Account",
      shortAr: "حسابي",
      shortEn: "Account",
      descAr: "الحساب والباقة والدعم",
      descEn: "Account, plan & support",
      modes: [
        { id: "admin", icon: "👥", ar: "إدارة الحسابات", en: "Accounts & Pro", descAr: "تفعيل Pro والأدوار", descEn: "Manage users & Pro", adminTab: "adminUsersBox" },
        { id: "admin", icon: "📊", ar: "التحليلات والترقيات", en: "Analytics & Pro", descAr: "الإحصائيات وطلبات Pro", descEn: "Analytics & upgrades", adminTab: "adminAnalyticsBox" },
        { id: "admin", icon: "🛠️", ar: "تصحيح الأسئلة", en: "Question Edits", descAr: "ملاحظات وتعديلات البنوك", descEn: "Reported corrections", adminTab: "adminFeedbackBox" },
        { id: "admin", icon: "💬", ar: "دعم المستخدمين", en: "Support Inbox", descAr: "الرد على رسائل الأطباء", descEn: "Reply to user chats", adminTab: "adminSupportBox" },
      ],
      userModes: [
        { id: "plan", icon: "⭐", ar: "باقتي وطلب Pro", en: "My Plan & Pro", descAr: "حالة الحساب والترقية", descEn: "Plan status & Pro upgrade" },
        { id: "support", icon: "💬", ar: "تواصل مع الإدارة", en: "Support Chat", descAr: "دردشة مباشرة مع المشرف", descEn: "Direct chat with admin" },
      ],
    },
  ];

  function findGroupForMode(mode) {
    if (!mode || mode === "home") return null;
    if (mode === "hub" && activeHubGroupId) {
      return NAV_GROUPS.find((g) => g.id === activeHubGroupId) || null;
    }
    for (const g of NAV_GROUPS) {
      if (g.modes.some((m) => m.id === mode)) return g;
    }
    return null;
  }

  function renderSectionHub(group) {
    const grid = $("sectionHubGrid");
    const sub = $("sectionHubSub");
    const heading = $("heading");
    if (!grid || !group) return;
    const isAdmin = isAdminUser();
    if (heading) {
      heading.textContent = group.id === "account"
        ? (isAdmin ? tr("لوحة الإدارة والحسابات", "Admin Dashboard") : tr("حسابي والدعم", "My Account & Support"))
        : tr(group.ar, group.en);
    }
    if (sub) {
      sub.textContent = tr("اختر القسم الفرعي المطلوب:", "Choose a section to open:");
    }
    grid.replaceChildren();
    const items = group.id === "account" && !isAdmin ? (group.userModes || []) : group.modes;
    for (const item of items) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "hub-card";
      card.dataset.tone = group.id;
      const locked = Boolean(A()?.isToolLocked?.(item.id));
      if (locked) {
        card.classList.add("locked");
        const tag = document.createElement("span");
        tag.className = "lock-tag";
        tag.textContent = "🔒 PRO";
        card.append(tag);
      }
      const ic = document.createElement("span");
      ic.className = "h5-icon";
      ic.textContent = item.icon || group.icon;
      const title = document.createElement("strong");
      title.textContent = tr(item.ar, item.en);
      const desc = document.createElement("small");
      desc.textContent = tr(item.descAr || "", item.descEn || "");
      card.append(ic, title, desc);
      card.onclick = () => {
        if (item.id === "plan") {
          A().openTool("home");
          const target = $("planBanner") && !$("planBanner").classList.contains("hidden") ? $("planBanner") : $("account");
          target?.scrollIntoView?.({ behavior: "smooth", block: "start" });
          return;
        }
        if (item.id === "support") {
          const drawer = $("chatDrawer");
          if (drawer) {
            drawer.classList.remove("hidden");
            loadUserChat().catch(() => {});
          }
          return;
        }
        A().openTool(item.id);
        if (item.adminTab) {
          setTimeout(() => {
            if (item.adminTab === "adminAnalyticsBox") $("admTabAnalytics")?.click();
            else if (item.adminTab === "adminFeedbackBox") $("admTabFeedback")?.click();
            else if (item.adminTab === "adminSupportBox") $("admTabSupport")?.click();
            else $("admTabUsers")?.click();
          }, 30);
        }
      };
      grid.append(card);
    }
  }

  function openNavGroup(group, fromHistory = false) {
    activeHubGroupId = group.id;
    const targetHash = "#hub:" + group.id;
    if (!fromHistory && location.hash !== targetHash) {
      history.pushState(null, "", targetHash);
    }
    A().openTool("hub", true);
    renderSectionHub(group);
  }

  function openGroupById(gid, fromHistory = false) {
    const g = NAV_GROUPS.find((x) => x.id === gid);
    if (!g) return false;
    openNavGroup(g, fromHistory);
    return true;
  }

  function handleBack() {
    const curMode = A()?.getMode?.();
    if (!curMode || curMode === "home" || curMode === "hub") {
      activeHubGroupId = null;
      return false;
    }
    if (curMode === "banks" && currentQbPage && currentQbPage !== "qbankStepRoot") {
      A().run(() => goQBankBack())();
      return true;
    }
    const g = findGroupForMode(curMode);
    if (g) {
      openNavGroup(g);
      return true;
    }
    return false;
  }

  function render5TabHomeAndBottomNav(activeMode) {
    const isAdmin = isAdminUser();
    const activeGroup = findGroupForMode(activeMode);

    // 1. Render Home 5 Square Icon Tiles
    const grid = $("home5Grid");
    if (grid) {
      grid.replaceChildren();
      for (const g of NAV_GROUPS) {
        const card = document.createElement("button");
        card.type = "button";
        card.className = "home-5card";
        card.dataset.group = g.id;
        const ic = document.createElement("span");
        ic.className = "h5-icon";
        ic.textContent = g.icon;
        const title = document.createElement("strong");
        title.textContent = g.id === "account"
          ? (isAdmin ? tr("الإدارة", "Admin") : tr("حسابي", "Account"))
          : tr(g.ar, g.en);
        const desc = document.createElement("small");
        desc.textContent = tr(g.descAr, g.descEn);
        card.append(ic, title, desc);
        card.onclick = () => openNavGroup(g);
        grid.append(card);
      }
    }

    // 2. Render Fixed Bottom Navigation Bar (5 compact single-line tabs)
    const bnav = $("bottomNav");
    if (bnav) {
      bnav.replaceChildren();
      for (const g of NAV_GROUPS) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "bnav-btn" + (activeGroup?.id === g.id ? " active" : "");
        btn.dataset.group = g.id;
        const ic = document.createElement("span");
        ic.className = "bnav-ic";
        ic.textContent = g.icon;
        const lbl = document.createElement("span");
        lbl.textContent = g.id === "account"
          ? (isAdmin ? tr("الإدارة", "Admin") : tr("حسابي", "Account"))
          : tr(g.shortAr || g.ar, g.shortEn || g.en);
        btn.append(ic, lbl);
        btn.onclick = () => openNavGroup(g);
        bnav.append(btn);
      }
    }

    // 3. Update Back button label & Section Sub-Nav pills (hidden inside Boards/Banks to remove OSCE/MCQ clutter)
    const backBtn = $("back");
    if (backBtn) {
      if (activeMode === "banks") {
        backBtn.textContent = tr("→  رجوع", "←  Back");
      } else if (activeMode && activeMode !== "home" && activeMode !== "hub" && activeGroup) {
        const grpLabel = activeGroup.id === "account"
          ? (isAdmin ? tr("أقسام الإدارة", "Admin Menu") : tr("حسابي", "Account"))
          : tr(activeGroup.ar, activeGroup.en);
        backBtn.textContent = tr(`→  ${grpLabel}`, `←  ${grpLabel}`);
      } else {
        backBtn.textContent = tr("→  الرئيسية", "←  Home");
      }
    }

    const subNav = $("sectionSubNav");
    if (subNav) {
      subNav.replaceChildren();
      if (activeMode && activeMode !== "hub" && activeMode !== "banks" && activeGroup && activeGroup.id !== "account" && activeGroup.modes.length > 1) {
        subNav.classList.remove("hidden");
        for (const m of activeGroup.modes) {
          const pill = document.createElement("button");
          pill.type = "button";
          pill.className = "subnav-pill" + (activeMode === m.id ? " active" : "");
          pill.textContent = tr(m.ar, m.en);
          pill.onclick = () => A().openTool(m.id);
          subNav.append(pill);
        }
      } else {
        subNav.classList.add("hidden");
      }
    }

    if (activeMode === "hub" && activeGroup) {
      renderSectionHub(activeGroup);
    }
  }

  // =========================================================================
  // 13. Organized Grouped Reference Library (#refs) & Admin Collection Manager
  // =========================================================================
  function renderGroupedScope(boxId, groups, scope) {
    const box = $(boxId);
    if (!box) return;
    const isAdmin = isAdminUser();
    box.replaceChildren();
    if (!groups.length) {
      const e = document.createElement("div");
      e.className = "empty";
      e.textContent = scope === "private"
        ? tr("لا توجد مراجع خاصة بعد. ارفع ملف PDF أو JSON من الأعلى.", "No private references yet.")
        : tr("لا توجد مراجع عامة متاحة بعد.", "No public references yet.");
      box.append(e);
      return;
    }
    for (const g of groups) {
      const card = document.createElement("div");
      card.className = "col-card";

      const head = document.createElement("div");
      head.className = "col-head";
      const left = document.createElement("div");
      const title = document.createElement("strong");
      title.style.fontSize = "15px";
      title.textContent = "📘 " + g.name;
      const meta = document.createElement("div");
      meta.className = "col-meta";
      meta.textContent = g.books.length > 1
        ? tr(`${g.books.length} أجزاء مجمّعة · ${g.totalPages} صفحة`, `${g.books.length} grouped parts · ${g.totalPages} pages`)
        : tr(`${g.totalPages} صفحة · مرجع موثّق`, `${g.totalPages} pages · Verified reference`);
      left.append(title, meta);

      const actions = document.createElement("div");
      actions.className = "doc-actions";

      const useBtn = document.createElement("button");
      useBtn.type = "button";
      useBtn.textContent = tr("🔍 ابحث في هذا المرجع", "🔍 Search This Reference");
      useBtn.onclick = () => {
        const sel = $("books");
        if (sel) {
          const val = `col:${g.scope}:${g.name}`;
          if (Array.from(sel.options).some((o) => o.value === val)) sel.value = val;
        }
        A().openTool("ask");
      };
      actions.append(useBtn);

      if (isAdmin) {
        const renBtn = document.createElement("button");
        renBtn.type = "button";
        renBtn.className = "secondary";
        renBtn.textContent = tr("✏️ اسم المجموعة", "✏️ Rename Group");
        renBtn.onclick = A().run(async () => {
          const nextName = window.prompt(tr("أدخل الاسم الموحّد لهذا المرجع (مثلاً: Harrison's Principles of Internal Medicine):", "Enter unified collection name:"), g.name);
          if (!nextName || !nextName.trim()) return;
          await A().api("/api/admin/books/collection", "PATCH", {
            book_ids: g.books.map((b) => b.id),
            collection_name: nextName.trim(),
          });
          await A().loadBooks?.();
        });
        actions.append(renBtn);
      }

      head.append(left, actions);
      card.append(head);

      // Admin or Private Owner can expand parts to download/delete individual files
      if (isAdmin || scope === "private") {
        const det = document.createElement("details");
        det.className = "col-parts";
        const sum = document.createElement("summary");
        sum.textContent = g.books.length > 1
          ? tr(`عرض وإدارة الأجزاء (${g.books.length})`, `View & manage parts (${g.books.length})`)
          : tr("خيارات الملف (تحميل / حذف)", "File actions (Download / Delete)");
        det.append(sum);
        for (const b of g.books) {
          const row = document.createElement("div");
          row.className = "col-part-row";
          const nm = document.createElement("span");
          nm.textContent = `${b.title} (${b.pages || 0} p)`;
          const rowBtns = document.createElement("div");
          rowBtns.className = "doc-actions";
          if (b.can_download || b.downloadable) {
            const dl = document.createElement("a");
            dl.className = "link-btn";
            dl.href = `/api/books/${b.id}/original`;
            dl.textContent = tr("تحميل", "Download");
            rowBtns.append(dl);
          }
          if (b.can_delete) {
            const del = document.createElement("button");
            del.type = "button";
            del.className = "secondary";
            del.textContent = tr("حذف", "Delete");
            del.onclick = A().run(async () => {
              if (!window.confirm(tr(`حذف «${b.title}»؟`, `Delete "${b.title}"?`))) return;
              await A().api(`/api/books/${b.id}`, "DELETE");
              await A().loadBooks?.();
            });
            rowBtns.append(del);
          }
          row.append(nm, rowBtns);
          det.append(row);
        }
        card.append(det);
      }
      box.append(card);
    }
  }

  function renderGroupedLibrary() {
    const books = A()?.getBooks?.() || [];
    const priv = groupBooks(books.filter((b) => b.scope === "private"));
    const pub = groupBooks(books.filter((b) => b.scope !== "private"));
    renderGroupedScope("privateDocs", priv, "private");
    renderGroupedScope("publicDocs", pub, "public");
  }

  // =========================================================================
  // 14. Admin Bank Mover & Direct Admin Question Editor
  // =========================================================================
  async function loadMoveBankOptions() {
    const sel = $("moveBankSelect");
    if (!sel) return;
    const banks = await A().api("/api/banks");
    sel.replaceChildren();
    if (!banks.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = tr("لا توجد بنوك حالياً", "No banks available");
      sel.append(o);
      return;
    }
    for (const b of banks) {
      const o = document.createElement("option");
      o.value = b.name;
      o.textContent = `${b.name} (${b.total} ${tr("سؤال", "Q")})`;
      sel.append(o);
    }
  }

  function initAdminBankMoverAndQEditor() {
    const moveTab = $("moveBankTab");
    if (moveTab) {
      moveTab.onclick = A().run(async () => {
        A().tab?.("adminMoveBankPanel");
        await loadMoveBankOptions();
      });
    }
    const moveForm = $("adminMoveBankForm");
    if (moveForm) {
      moveForm.onsubmit = A().run(async () => {
        const bank = $("moveBankSelect")?.value || "";
        if (!bank) throw Error(tr("اختر البنك المراد نقله.", "Select a bank to move."));
        const target_category = $("moveTargetCat")?.value || "arab_board";
        const exam_part = $("moveTargetPart")?.value || "";
        const exam_year = ($("moveExamYear")?.value || "").trim();
        const auto_classify = Boolean($("moveAutoClassify")?.checked);
        const msg = $("moveBankStatus");
        const submitBtn = $("moveBankSubmitBtn");
        if (submitBtn) submitBtn.disabled = true;
        if (msg) msg.textContent = tr("جارٍ نقل البنك وتصنيف الأسئلة...", "Moving bank and classifying questions...");
        $("status").textContent = tr("جارٍ نقل البنك وتصنيف الأسئلة...", "Moving bank and classifying questions...");
        try {
          const res = await A().api("/api/admin/exams/move-bank", "POST", {
            bank,
            target_category,
            exam_part,
            exam_year,
            auto_classify,
          });
          const doneTxt = tr(
            `✓ تم نقل ${res.moved} سؤال من «${res.bank}» إلى قسم ${res.target_category}${res.exam_part ? " (" + res.exam_part.toUpperCase() + ")" : ""} بنجاح.`,
            `✓ Moved ${res.moved} questions from "${res.bank}" to ${res.target_category}${res.exam_part ? " (" + res.exam_part.toUpperCase() + ")" : ""}.`,
          );
          if (msg) msg.textContent = doneTxt;
          $("status").textContent = doneTxt;
          await refreshQBankSummary();
        } finally {
          if (submitBtn) submitBtn.disabled = false;
        }
      });
    }

    const editModal = $("adminEditQModal");
    const closeBtn = $("admQCloseBtn");
    if (closeBtn) closeBtn.onclick = () => editModal?.classList.add("hidden");
    if (editModal) {
      editModal.addEventListener("click", (e) => {
        if (e.target === editModal) editModal.classList.add("hidden");
      });
    }
    const fbModal = $("feedbackModal");
    if (fbModal) {
      fbModal.addEventListener("click", (e) => {
        if (e.target === fbModal) fbModal.classList.add("hidden");
      });
    }

    const qForm = $("admQForm");
    if (qForm) {
      qForm.onsubmit = A().run(async () => {
        const qid = Number($("admQId")?.value);
        if (!qid) return;
        const payload = {
          stem: ($("admQStem")?.value || "").trim(),
          correct: Number($("admQCorrect")?.value ?? 0),
          exam_year: ($("admQYear")?.value || "").trim(),
          category: $("admQCat")?.value || "bank",
          system_name: ($("admQSys")?.value || "").trim(),
          note: ($("admQNote")?.value || "").trim(),
        };
        const updated = await A().api(`/api/admin/exams/item/${qid}`, "PATCH", payload);
        editModal?.classList.add("hidden");
        $("status").textContent = tr("✓ تم حفظ تعديل السؤال والإجابة بنجاح.", "✓ Question & answer saved.");
        if (A().getCurrentQuizId?.() === qid) {
          await A().refreshCurrentQuiz?.();
        }
        return updated;
      });
    }
  }

  function openAdminEditQuestion(q) {
    const modal = $("adminEditQModal");
    if (!modal || !q) return;
    if ($("admQId")) $("admQId").value = q.id || "";
    if ($("admQStem")) $("admQStem").value = q.stem || "";
    if ($("admQCorrect")) $("admQCorrect").value = String(q.correct != null && q.correct >= 0 ? q.correct : 0);
    if ($("admQYear")) $("admQYear").value = q.exam_year || "";
    if ($("admQCat")) $("admQCat").value = q.category || "bank";
    const sysSel = $("admQSys");
    if (sysSel) {
      const targetSys = q.system_name || "General Internal Medicine";
      if (!Array.from(sysSel.options).some((o) => o.value === targetSys)) {
        sysSel.add(new Option(targetSys, targetSys));
      }
      sysSel.value = targetSys;
    }
    if ($("admQNote")) $("admQNote").value = q.note || "";
    modal.classList.remove("hidden");
  }

  // =========================================================================
  // 15. Clinical Algorithm Flowchart Poster (Modeled on ICU Algorithm Style)
  // =========================================================================
  function downloadAlgorithmPosterPng(data) {
    const W = 1800;
    const pad = 44;
    const font = '"Segoe UI","Arial","Noto Sans Arabic",sans-serif';
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d");

    // Pre-calculate height cleanly
    const branches = (data.branches || []).slice(0, 5);
    const colCount = Math.max(1, branches.length);
    const gap = 18;
    const colW = (W - pad * 2 - gap * (colCount - 1)) / colCount;
    const branchH = 260;
    const safetyH = 145;
    const initH = 165;
    const survH = 155;
    const decH = 175;
    const transH = 120;
    const H = 190 + 82 + branchH + 46 + safetyH + 46 + initH + 46 + survH + 46 + decH + 46 + transH + 64;

    canvas.width = W;
    canvas.height = H;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, W, H);

    // Helper: draw rounded rect
    const box = (x, y, w, h, fill, stroke, lw = 2.2, r = 12) => {
      ctx.save();
      ctx.fillStyle = fill;
      ctx.strokeStyle = stroke;
      ctx.lineWidth = lw;
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, r);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    };
    const arrowDown = (cx, y1, y2, color = "#64748b") => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(cx, y1);
      ctx.lineTo(cx, y2 - 8);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(cx - 7, y2 - 10);
      ctx.lineTo(cx + 7, y2 - 10);
      ctx.lineTo(cx, y2);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    };

    // 1. Header: Title left + Red-Pink NOT INDICATED callout right
    ctx.textAlign = "left";
    ctx.fillStyle = "#0f172a";
    ctx.font = `800 38px ${font}`;
    ctx.fillText(String(data.title || "Clinical Management Algorithm").slice(0, 56), pad, 66);
    ctx.fillStyle = "#475569";
    ctx.font = `600 19px ${font}`;
    ctx.fillText(String(data.subtitle || data.reference || "MedReference AI Clinical Flowchart").slice(0, 90), pad, 102);

    if (data.not_indicated?.items?.length) {
      const niW = 470;
      const niX = W - pad - niW;
      box(niX, 26, niW, 118, "#fff1f2", "#e11d48", 2.4, 12);
      ctx.fillStyle = "#be123c";
      ctx.font = `800 17px ${font}`;
      ctx.fillText("⛔ " + String(data.not_indicated.title || "NOT INDICATED").slice(0, 44), niX + 16, 54);
      ctx.fillStyle = "#881337";
      ctx.font = `600 15px ${font}`;
      data.not_indicated.items.slice(0, 3).forEach((it, i) => {
        ctx.fillText("• " + String(it).slice(0, 56), niX + 16, 80 + i * 22);
      });
    }

    // 2. Green Entry Banner
    let y = 166;
    const entryW = 740;
    const entryX = (W - entryW) / 2;
    box(entryX, y, entryW, 66, "#ecfdf5", "#059669", 2.5, 12);
    ctx.textAlign = "center";
    ctx.fillStyle = "#065f46";
    ctx.font = `800 22px ${font}`;
    ctx.fillText(String(data.entry_step || "1. Evaluate Clinical Presentation").slice(0, 64), W / 2, y + 41);
    arrowDown(W / 2, y + 66, y + 98);

    // 3. Branch Columns
    y += 100;
    branches.forEach((br, idx) => {
      const bx = pad + idx * (colW + gap);
      const isDanger = br.kind === "contraindicated";
      box(bx, y, colW, branchH, isDanger ? "#fff1f2" : "#f8fafc", isDanger ? "#e11d48" : "#cbd5e1", isDanger ? 2.6 : 2, 12);
      ctx.textAlign = "left";
      ctx.fillStyle = isDanger ? "#be123c" : "#0f172a";
      ctx.font = `800 18px ${font}`;
      const headLines = wrapCanvasLines(ctx, br.title || "", colW - 28).slice(0, 2);
      headLines.forEach((ln, li) => ctx.fillText(ln, bx + 14, y + 30 + li * 22));
      ctx.fillStyle = "#334155";
      ctx.font = `500 15px ${font}`;
      let ly = y + 84;
      for (const pt of (br.points || []).slice(0, 4)) {
        const ls = wrapCanvasLines(ctx, "• " + pt, colW - 28).slice(0, 2);
        for (const l of ls) {
          if (ly < y + branchH - 14) ctx.fillText(l, bx + 14, ly);
          ly += 21;
        }
        ly += 4;
      }
    });
    arrowDown(W / 2, y + branchH, y + branchH + 42);

    // 4. Full-Width Green Safety Gate
    y += branchH + 44;
    box(pad, y, W - pad * 2, safetyH, "#ecfdf5", "#059669", 2.5, 12);
    ctx.textAlign = "left";
    ctx.fillStyle = "#065f46";
    ctx.font = `800 21px ${font}`;
    ctx.fillText("🛡️ " + String(data.safety_gate?.title || "PRE-TREATMENT SAFETY GATE"), pad + 20, y + 36);
    const gateItems = (data.safety_gate?.items || []).slice(0, 6);
    const half = Math.ceil(gateItems.length / 2);
    ctx.fillStyle = "#064e3b";
    ctx.font = `600 16px ${font}`;
    gateItems.forEach((it, i) => {
      const col = i < half ? 0 : 1;
      const row = i < half ? i : i - half;
      ctx.fillText("✓ " + String(it).slice(0, 74), pad + 24 + col * ((W - pad * 2) / 2), y + 72 + row * 28);
    });
    arrowDown(W / 2, y + safetyH, y + safetyH + 42);

    // 5. Initiation 2-Col Row
    y += safetyH + 44;
    const inits = (data.initiations || []).slice(0, 2);
    const initW = (W - pad * 2 - gap) / 2;
    inits.forEach((ini, i) => {
      const ix = pad + i * (initW + gap);
      box(ix, y, initW, initH, "#f0f9ff", "#0284c7", 2.2, 12);
      ctx.fillStyle = "#0369a1";
      ctx.font = `800 19px ${font}`;
      ctx.fillText(String(ini.title || "").slice(0, 60), ix + 18, y + 34);
      ctx.fillStyle = "#1e293b";
      ctx.font = `500 16px ${font}`;
      (ini.points || []).slice(0, 4).forEach((p, pi) => {
        ctx.fillText("• " + String(p).slice(0, 82), ix + 18, y + 66 + pi * 25);
      });
    });
    arrowDown(W / 2, y + initH, y + initH + 42);

    // 6. Daily Surveillance 3-Col Row
    y += initH + 44;
    const survs = (data.surveillance || []).slice(0, 3);
    const survW = (W - pad * 2 - gap * 2) / 3;
    survs.forEach((sv, i) => {
      const sx = pad + i * (survW + gap);
      box(sx, y, survW, survH, "#f8fafc", "#94a3b8", 2, 12);
      ctx.fillStyle = "#0f172a";
      ctx.font = `800 18px ${font}`;
      ctx.fillText(String(sv.title || "").slice(0, 42), sx + 16, y + 32);
      ctx.fillStyle = "#334155";
      ctx.font = `500 15px ${font}`;
      (sv.points || []).slice(0, 4).forEach((p, pi) => {
        ctx.fillText("• " + String(p).slice(0, 56), sx + 16, y + 62 + pi * 23);
      });
    });
    arrowDown(W / 2, y + survH, y + survH + 42);

    // 7. Response Decision (Green Left | Diamond Center | Red Right)
    y += survH + 44;
    const sideW = (W - pad * 2 - 260) / 2;
    const rd = data.response_decision || {};
    box(pad, y, sideW, decH, "#ecfdf5", "#16a34a", 2.4, 12);
    ctx.fillStyle = "#15803d";
    ctx.font = `800 19px ${font}`;
    ctx.fillText("✓ " + String(rd.improving_title || "IMPROVING").slice(0, 46), pad + 18, y + 34);
    ctx.fillStyle = "#14532d";
    ctx.font = `500 16px ${font}`;
    (rd.improving_points || []).slice(0, 4).forEach((p, pi) => {
      ctx.fillText("• " + String(p).slice(0, 62), pad + 18, y + 66 + pi * 26);
    });

    // Center diamond badge
    const dcx = W / 2;
    const dcy = y + decH / 2;
    ctx.save();
    ctx.fillStyle = "#fef9c3";
    ctx.strokeStyle = "#ca8a04";
    ctx.lineWidth = 2.6;
    ctx.beginPath();
    ctx.moveTo(dcx, dcy - 68);
    ctx.lineTo(dcx + 110, dcy);
    ctx.lineTo(dcx, dcy + 68);
    ctx.lineTo(dcx - 110, dcy);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#854d0e";
    ctx.font = `800 16px ${font}`;
    ctx.textAlign = "center";
    const dLines = wrapCanvasLines(ctx, rd.question || "Clinical Response?", 150).slice(0, 2);
    dLines.forEach((ln, li) => ctx.fillText(ln, dcx, dcy - 4 + li * 20));
    ctx.restore();

    const rx = W - pad - sideW;
    box(rx, y, sideW, decH, "#fff1f2", "#e11d48", 2.4, 12);
    ctx.textAlign = "left";
    ctx.fillStyle = "#be123c";
    ctx.font = `800 19px ${font}`;
    ctx.fillText("⚠ " + String(rd.failing_title || "FAILING / DETERIORATING").slice(0, 46), rx + 18, y + 34);
    ctx.fillStyle = "#881337";
    ctx.font = `500 16px ${font}`;
    (rd.failing_points || []).slice(0, 4).forEach((p, pi) => {
      ctx.fillText("• " + String(p).slice(0, 62), rx + 18, y + 66 + pi * 26);
    });
    arrowDown(W / 2, y + decH, y + decH + 42);

    // 8. Bottom Transition Box
    y += decH + 44;
    box(pad, y, W - pad * 2, transH, "#f8fafc", "#0f172a", 2.4, 12);
    ctx.fillStyle = "#0f172a";
    ctx.font = `800 19px ${font}`;
    ctx.fillText("🔄 " + String(data.transition?.title || "TRANSITION, TAPER & DISCHARGE"), pad + 20, y + 34);
    ctx.fillStyle = "#334155";
    ctx.font = `600 16px ${font}`;
    (data.transition?.points || []).slice(0, 3).forEach((p, pi) => {
      ctx.fillText("• " + String(p).slice(0, 140), pad + 20, y + 64 + pi * 24);
    });

    // Footer
    ctx.fillStyle = "#64748b";
    ctx.font = `600 15px ${font}`;
    ctx.textAlign = "center";
    ctx.fillText("MedReference AI · Structured Clinical Algorithm Poster · Grounded in " + String(data.reference || "Selected Reference"), W / 2, H - 22);

    const a = document.createElement("a");
    a.download = "MedReferenceAI-Clinical-Algorithm-Poster.png";
    a.href = canvas.toDataURL("image/png");
    a.click();
  }

  function renderAlgorithmPoster(container, data) {
    const root = document.createElement("div");
    root.className = "algo-poster";
    root.dir = "ltr";

    const top = document.createElement("div");
    top.className = "algo-top";
    const tLeft = document.createElement("div");
    const h2 = document.createElement("h2");
    h2.textContent = data.title || "Clinical Management Algorithm";
    const sub = document.createElement("p");
    sub.className = "small";
    sub.textContent = (data.subtitle || "") + (data.reference ? ` · Source: ${data.reference}` : "");
    tLeft.append(h2, sub);

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.textContent = tr("⬇ تحميل البوستر الخوارزمي (.png)", "⬇ Download Algorithm Poster (.png)");
    dlBtn.onclick = () => downloadAlgorithmPosterPng(data);
    tLeft.append(dlBtn);
    top.append(tLeft);

    if (data.not_indicated?.items?.length) {
      const ni = document.createElement("div");
      ni.className = "algo-not-ind";
      const nih = document.createElement("strong");
      nih.textContent = "⛔ " + (data.not_indicated.title || "NOT INDICATED");
      const ul = document.createElement("ul");
      for (const it of data.not_indicated.items) {
        const li = document.createElement("li");
        li.textContent = it;
        ul.append(li);
      }
      ni.append(nih, ul);
      top.append(ni);
    }
    root.append(top);

    const entry = document.createElement("div");
    entry.className = "algo-entry";
    entry.textContent = data.entry_step || "Evaluate Clinical Presentation";
    root.append(entry);

    const mkArrow = () => Object.assign(document.createElement("div"), { className: "algo-arrow", textContent: "↓" });
    root.append(mkArrow());

    // Branches
    const brGrid = document.createElement("div");
    brGrid.className = "algo-branches";
    for (const br of data.branches || []) {
      const col = document.createElement("div");
      col.className = "algo-branch" + (br.kind === "contraindicated" ? " danger" : "");
      const h4 = document.createElement("h4");
      h4.textContent = br.title;
      const ul = document.createElement("ul");
      for (const p of br.points || []) {
        const li = document.createElement("li");
        li.textContent = p;
        ul.append(li);
      }
      col.append(h4, ul);
      brGrid.append(col);
    }
    root.append(brGrid, mkArrow());

    // Safety Gate
    if (data.safety_gate?.items?.length) {
      const sg = document.createElement("div");
      sg.className = "algo-safety";
      const sgh = document.createElement("h4");
      sgh.textContent = "🛡️ " + (data.safety_gate.title || "PRE-TREATMENT SAFETY GATE");
      const ul = document.createElement("ul");
      for (const it of data.safety_gate.items) {
        const li = document.createElement("li");
        li.textContent = it;
        ul.append(li);
      }
      sg.append(sgh, ul);
      root.append(sg, mkArrow());
    }

    // Initiations
    if (data.initiations?.length) {
      const r2 = document.createElement("div");
      r2.className = "algo-row-2";
      for (const ini of data.initiations) {
        const box = document.createElement("div");
        box.className = "algo-box";
        const h4 = document.createElement("h4");
        h4.textContent = ini.title;
        const ul = document.createElement("ul");
        for (const p of ini.points || []) {
          const li = document.createElement("li");
          li.textContent = p;
          ul.append(li);
        }
        box.append(h4, ul);
        r2.append(box);
      }
      root.append(r2, mkArrow());
    }

    // Surveillance
    if (data.surveillance?.length) {
      const r3 = document.createElement("div");
      r3.className = "algo-row-3";
      for (const sv of data.surveillance) {
        const box = document.createElement("div");
        box.className = "algo-box";
        const h4 = document.createElement("h4");
        h4.textContent = sv.title;
        const ul = document.createElement("ul");
        for (const p of sv.points || []) {
          const li = document.createElement("li");
          li.textContent = p;
          ul.append(li);
        }
        box.append(h4, ul);
        r3.append(box);
      }
      root.append(r3, mkArrow());
    }

    // Decision Row
    if (data.response_decision) {
      const dec = document.createElement("div");
      dec.className = "algo-decision";
      const left = document.createElement("div");
      left.className = "algo-dec-ok";
      const lh4 = document.createElement("h4");
      lh4.textContent = "✓ " + (data.response_decision.improving_title || "IMPROVING");
      const lul = document.createElement("ul");
      for (const p of data.response_decision.improving_points || []) {
        const li = document.createElement("li");
        li.textContent = p;
        lul.append(li);
      }
      left.append(lh4, lul);

      const mid = document.createElement("div");
      mid.className = "algo-diamond";
      mid.textContent = data.response_decision.question || "Clinical Response?";

      const right = document.createElement("div");
      right.className = "algo-dec-fail";
      const rh4 = document.createElement("h4");
      rh4.textContent = "⚠ " + (data.response_decision.failing_title || "FAILING");
      const rul = document.createElement("ul");
      for (const p of data.response_decision.failing_points || []) {
        const li = document.createElement("li");
        li.textContent = p;
        rul.append(li);
      }
      right.append(rh4, rul);
      dec.append(left, mid, right);
      root.append(dec, mkArrow());
    }

    // Transition
    if (data.transition?.points?.length) {
      const trBox = document.createElement("div");
      trBox.className = "algo-transition";
      const th4 = document.createElement("h4");
      th4.textContent = "🔄 " + (data.transition.title || "TRANSITION & DISCHARGE");
      const ul = document.createElement("ul");
      for (const p of data.transition.points) {
        const li = document.createElement("li");
        li.textContent = p;
        ul.append(li);
      }
      trBox.append(th4, ul);
      root.append(trBox);
    }

    container.replaceChildren(root);
  }

  function normalizeAlgoPoster(rawP, fallbackTitle, fallbackRef) {
    const sg = rawP.safety_gate;
    const sgItems = sg
      ? [
          ...(sg.items || []),
          ...(sg.checks || []),
          ...(sg.left_items || []),
          ...(sg.right_items || []),
        ].filter(Boolean)
      : [];
    const ni = rawP.not_indicated;
    return {
      title: rawP.title || fallbackTitle || "Clinical Management Algorithm",
      subtitle: rawP.subtitle || "",
      reference: (rawP.references_used || []).join(" · ") || fallbackRef || "",
      not_indicated: ni
        ? { title: ni.title || ni.heading || "NOT INDICATED", items: ni.items || [] }
        : (rawP.not_indicated_items ? { title: "NOT INDICATED", items: rawP.not_indicated_items } : null),
      entry_step: rawP.entry_step || rawP.entry_banner || "1. Evaluate Clinical Presentation",
      branches: (rawP.branches || []).map((b) => ({
        title: (b.number ? `${b.number}. ` : "") + (b.title || b.heading || ""),
        kind: b.is_warning || b.kind === "contraindicated" ? "contraindicated" : "indicated",
        points: b.points || b.bullets || [],
      })),
      safety_gate: sgItems.length
        ? { title: sg.title || sg.heading || "PRE-TREATMENT SAFETY GATE", items: sgItems }
        : null,
      initiations: (rawP.initiations || []).map((x) => ({ title: x.title || "", points: x.points || x.bullets || [] })),
      surveillance: (rawP.surveillance || []).map((x) => ({ title: x.title || "", points: x.points || x.bullets || [] })),
      response_decision: rawP.response_decision ? {
        question: rawP.response_decision.question || rawP.response_decision.diamond || "Clinical Response?",
        improving_title: rawP.response_decision.improving_title || "IMPROVING",
        improving_points: rawP.response_decision.improving_points || rawP.response_decision.improving_bullets || [],
        failing_title: rawP.response_decision.failing_title || "FAILING",
        failing_points: rawP.response_decision.failing_points || rawP.response_decision.failing_bullets || [],
      } : null,
      transition: rawP.transition ? {
        title: rawP.transition.title || rawP.transition.heading || "TRANSITION & DISCHARGE",
        points: rawP.transition.points || (rawP.transition.rows || []).map((r) => `${r.from} → ${r.to}`),
      } : null,
    };
  }

  function initDirectAlgoPosterButton() {
    const btn = $("directAlgoPosterBtn");
    if (!btn) return;
    btn.onclick = A().run(async () => {
      const bookVal = $("books")?.value || "";
      const topic = $("question")?.value?.trim() || "";
      if (!bookVal) throw Error(tr("اختر مرجعاً أو مكتبة أولاً.", "Select a reference or library first."));
      if (!topic) throw Error(tr("أدخل اسم الموضوع الطبي أولاً.", "Enter a medical topic first."));
      btn.disabled = true;
      $("status").textContent = tr("جارٍ تصميم البوستر الخوارزمي السريري من المرجع المحدد...", "Generating Clinical Algorithm Flowchart Poster...");
      try {
        const res = await A().api("/api/summary-poster", "POST", {
          book: bookVal,
          topic,
          lang: $("output")?.value || "en",
        });
        const normP = normalizeAlgoPoster(res.poster || res, topic, "");
        const msgs = $("messages");
        if (msgs) {
          msgs.classList.remove("hidden");
          const card = document.createElement("div");
          renderAlgorithmPoster(card, normP);
          msgs.prepend(card);
          card.scrollIntoView({ behavior: "smooth", block: "start" });
        }
        $("status").textContent = "";
      } finally {
        btn.disabled = false;
      }
    });
  }

  // Enhance attachSummaryPoster to also include a 1-click button for the Clinical Algorithm Flowchart Poster
  const _origAttachSummaryPoster = attachSummaryPoster;
  function attachEnhancedSummaryPoster(container, question, result) {
    _origAttachSummaryPoster(container, question, result);
    const algoWrap = document.createElement("div");
    algoWrap.style.marginTop = "14px";
    const bar = document.createElement("div");
    bar.className = "after-upload-bar";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = tr("🧬 توليد بوستر خوارزمي احترافي (Clinical Algorithm Poster)", "🧬 Generate Clinical Algorithm Flowchart Poster");
    const slot = document.createElement("div");
    slot.style.marginTop = "12px";
    btn.onclick = A().run(async () => {
      btn.disabled = true;
      $("status").textContent = tr("جارٍ تصميم البوستر الخوارزمي السريري بدقة عالية...", "Building Clinical Algorithm Flowchart Poster...");
      try {
        const bookVal = $("books")?.value || "all";
        const res = await A().api("/api/summary-poster", "POST", {
          book: bookVal,
          topic: question || result?.reference || "Clinical Management Algorithm",
          lang: $("output")?.value || "en",
        });
        const normP = normalizeAlgoPoster(res.poster || res, question, result?.reference || "");
        renderAlgorithmPoster(slot, normP);
        slot.scrollIntoView({ behavior: "smooth", block: "start" });
        $("status").textContent = "";
      } finally {
        btn.disabled = false;
      }
    });
    bar.append(btn);
    algoWrap.append(bar, slot);
    container.append(algoWrap);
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
    initAdminBankMoverAndQEditor();
    initDirectAlgoPosterButton();
    renderCalculators();
  }

  window.MedRefV1 = {
    attachSummaryPoster: attachEnhancedSummaryPoster,
    openQuestionFeedback,
    openAdminEditQuestion,
    openGroupById,
    handleBack,
    onReady: () => {
      bootstrap();
      if (location.hash.startsWith("#hub:")) {
        openGroupById(location.hash.slice(5), true);
      } else {
        render5TabHomeAndBottomNav("home");
      }
      renderConsensusAgents();
      renderGroupedLibrary();
      renderRefChecklist("compareRefList", "compare");
      renderRefChecklist("consensusRefList", "consensus");
      renderRefChecklist("mcqRefList", "mcq");
      renderRefChecklist("osceRefList", "osce");
    },
    onBooksLoaded: () => {
      renderGroupedLibrary();
      renderRefChecklist("compareRefList", "compare");
      renderRefChecklist("consensusRefList", "consensus");
      renderRefChecklist("mcqRefList", "mcq");
      renderRefChecklist("osceRefList", "osce");
    },
    onModeChange: (m) => {
      bootstrap();
      render5TabHomeAndBottomNav(m);
      if (m === "refs") renderGroupedLibrary();
      if (m === "compare") renderRefChecklist("compareRefList", "compare");
      if (m === "consensus") {
        renderConsensusAgents();
        renderRefChecklist("consensusRefList", "consensus");
      }
      if (m === "mcq") renderRefChecklist("mcqRefList", "mcq");
      if (m === "osce") renderRefChecklist("osceRefList", "osce");
      if (m === "calculators") renderCalculators();
      if (m === "banks") A().run(() => openQBankRoot())();
    },
  };
})();
