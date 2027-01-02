(() => {
  const $ = (id) => document.getElementById(id);
  function read(k) {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  }
  function save(k, v) {
    try {
      localStorage.setItem(k, v);
    } catch {}
  }
  let lang = read("mra_lang") === "en" ? "en" : "ar";
  let csrf = document.querySelector('meta[name="csrf-token"]').content;
  const text = {
    ar: {
      signIn: "دخول",
      register: "إنشاء حساب تجريبي",
      registrationClosed:
        "التسجيل مغلق حالياً. اطلب من مدير المنصة إنشاء حساب لك.",
      registrationOpen:
        "يمكن للأطباء والباحثين إنشاء حساب جديد فوراً للاستفادة من المكتبة العامة ومكتبتهم الخاصة المعزولة.",
      csrf: "انتهت صلاحية الجلسة؛ تم تحديث الصفحة، حاول مرة أخرى.",
      searching: "جارٍ البحث داخل المرجع...",
      noAnswer:
        "لم يتم العثور على إجابة مدعومة في المقاطع المسترجعة من المرجع المحدد.",
      selectBook: "يرجى اختيار مرجع طبي أولاً.",
      askError: "تعذر تنفيذ الطلب.",
      indexed: "تمت فهرسة المرجع بنجاح.",
      working: "جارٍ تنفيذ الطلب...",
      noHistory: "لا توجد محادثات محفوظة بعد.",
      deleteConfirm: "هل تريد حذف المرجع المحدد؟",
    },
    en: {
      signIn: "Sign in",
      register: "Create new account",
      registrationClosed:
        "Registration is currently closed. Ask the platform administrator for an account.",
      registrationOpen:
        "Physicians and researchers can create a new account to access the public medical library and their own isolated private library.",
      csrf: "Your session expired. The page token was refreshed; please try again.",
      searching: "Searching the selected reference...",
      noAnswer:
        "No supported answer was found in the retrieved passages from the selected reference.",
      selectBook: "Please select a medical reference first.",
      askError: "The request could not be completed.",
      indexed: "Reference indexed successfully.",
      working: "Working...",
      noHistory: "No saved conversations yet.",
      deleteConfirm: "Delete the selected reference?",
    },
  };
  function updateDepthNote() {
    const val = $("depth")?.value || "clinical";
    const note = $("depthNote");
    if (!note) return;
    if (val === "clinical") {
      note.hidden = false;
      note.textContent = lang === "ar"
        ? "ينظّم نتائج الفحوصات المرفوعة في أقسام سريرية (القيم غير الطبيعية، الطبيعية، الانطباع المبدئي، والخطوات المقترحة) مع توثيق كل رقم."
        : "Organizes uploaded lab/clinical reports into structured sections (abnormal values, normal findings, clinical synthesis & follow-up) with exact source quotes.";
    } else if (val === "board") {
      note.hidden = false;
      note.textContent = lang === "ar"
        ? "فروق التشخيص وتفسير الفحوصات وأسباب اختيار العلاج بحسب ما يورده المرجع."
        : "Compare diagnoses, interpret findings and study treatment choices supported by the source.";
    } else {
      note.hidden = true;
    }
  }
  function translate() {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    document.querySelectorAll("[data-ar]").forEach((el) => {
      el.textContent = el.dataset[lang] || el.textContent;
    });
    document.querySelectorAll("[data-ar-placeholder]").forEach((el) => {
      const ph = lang === "ar" ? el.dataset.arPlaceholder : el.dataset.enPlaceholder;
      if (ph) el.placeholder = ph;
    });
    updateDepthNote();
    $("language").textContent = lang === "ar" ? "English" : "العربية";
    $("registrationNote").textContent = window.allowRegistration
      ? text[lang].registrationOpen
      : text[lang].registrationClosed;
  }
  $("language").onclick = () => {
    lang = lang === "ar" ? "en" : "ar";
    save("mra_lang", lang);
    translate();
    render();
  };
  document.body.classList.toggle("dark", read("mra_dark") === "1");
  $("theme").onclick = () => {
    document.body.classList.toggle("dark");
    save("mra_dark", document.body.classList.contains("dark") ? "1" : "0");
  };
  async function getCsrf() {
    const response = await fetch("/api/csrf-token", {
      credentials: "same-origin",
    });
    if (!response.ok)
      throw Error("Could not refresh security token. Reload the page.");
    const data = await response.json();
    csrf = data.token;
  }
  async function api(url, method = "GET", data, retry = true, reqId = null) {
    const headers = { "X-CSRFToken": csrf };
    if (method && method.toUpperCase() !== "GET") {
      if (!reqId) {
        reqId = (typeof crypto !== "undefined" && crypto.randomUUID)
          ? crypto.randomUUID()
          : ("req-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10));
      }
      headers["X-Request-Id"] = reqId;
    }
    let body = data;
    if (data && !(data instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(data);
    }
    let response = await fetch(url, {
      method,
      headers,
      body,
      credentials: "same-origin",
    });
    let payload;
    try {
      payload = await response.json();
    } catch {
      throw Error(
        "Server returned an unreadable response (" + response.status + ").",
      );
    }
    if (
      response.status === 400 &&
      retry &&
      String(payload.error || "")
        .toLowerCase()
        .includes("csrf")
    ) {
      await getCsrf();
      return api(url, method, data, false, reqId);
    }
    if (!response.ok) throw Error(payload.error || "HTTP " + response.status);
    return payload;
  }
  function run(fn) {
    return async (event) => {
      event?.preventDefault();
      $("status").textContent = "";
      try {
        await fn(event);
      } catch (error) {
        $("status").textContent = error.message || text[lang].askError;
        $("status").scrollIntoView({ block: "nearest" });
      }
    };
  }
  function renderBoard(box,result){
    const {groups,lang:out,gaps,notice,kind,label}=result.board;
    const ar=out==="ar";
    const isClinical=kind==="clinical";
    box.classList.add("review");
    if(isClinical) box.classList.add("clinical");
    box.dir=ar?"rtl":"ltr";
    box.lang=out;
    function put(el,tag,value,cls=""){
      const node=document.createElement(tag);
      node.className=cls;node.textContent=value;el.append(node);return node;
    }
    put(box,"div",label||(ar?"مراجعة البورد":"BOARD REVIEW"),"reviewLabel");
    if(result.files?.length){
      put(box,"div",(ar?"الملفات المحلَّلة":"Analyzed files")+" · "+result.files.join(ar?"، ":", "),"small");
    } else {
      put(box,"div",(ar?"الصفحات/المقاطع المسترجعة":"Retrieved pages/sections")+" · "+(result.pages||[]).join(", "),"small");
    }
    for(const g of groups){
      put(box,"h3",g.title,g.key==="abnormal"?"sec-abnormal":"");
      for(const i of g.indices){
        const src=result.sources[i];
        put(box,"p",result.points[i].replace(/ \[\d+(?: [—-][^\]]*)?\]$/,""));
        const d=put(box,"details","","source");
        const cite=src.citation||((src.filename||src.title)+" · "+(src.section||("PDF page "+src.page)));
        put(d,"summary",(ar?"عرض الاقتباس · ":"View quote · ")+cite);
        put(d,"div",(src.scope==="private"?(ar?"[خاص] ":"[Private] "):"")+src.title,"small").dir="auto";
        put(d,"blockquote",src.quote).dir="auto";
      }
    }
    if(gaps.length) put(box,"div",(ar?"لم تُغطَّ في هذا التقرير — ":"Not covered in this report — ")+gaps.join(ar?"، ":", "),"gaps");
    if(result.warning) put(box,"div",result.warning,"warning");
    put(box,"footer",notice);
  }
  function renderSlidesPreview(box, result) {
    const slides = result.slides || [];
    const ar = (result.lang || lang) === "ar";
    box.dir = ar ? "rtl" : "ltr";
    box.lang = ar ? "ar" : "en";
    const deck = document.createElement("div");
    deck.className = "slide-deck";

    const head = document.createElement("div");
    head.className = "slide-deck-head";
    const h2 = document.createElement("h2");
    h2.textContent = result.deck_title || result.reference || (ar ? "عرض تقديمي طبي" : "Medical Presentation");
    head.append(h2);
    if (result.deck_subtitle) {
      const sub = document.createElement("p");
      sub.textContent = result.deck_subtitle;
      head.append(sub);
    }
    const meta = document.createElement("div");
    meta.className = "slide-deck-meta";
    const totalSlides = slides.length + 2;
    const countPill = document.createElement("span");
    countPill.className = "slide-meta-pill";
    countPill.textContent = ar
      ? `إجمالي الشرائح: ${totalSlides} (غلاف + ${slides.length} شريحة محتوى + مراجع)`
      : `Total slides: ${totalSlides} (Cover + ${slides.length} content + References)`;
    meta.append(countPill);
    const refs = Array.isArray(result.references_used) && result.references_used.length
      ? result.references_used
      : (result.reference ? [result.reference] : []);
    for (const refTitle of refs) {
      const rp = document.createElement("span");
      rp.className = "slide-meta-pill";
      rp.textContent = "📚 " + refTitle;
      meta.append(rp);
    }
    head.append(meta);

    if (result.id) {
      const dlTop = document.createElement("a");
      dlTop.className = "pptx-cta";
      dlTop.href = "/api/history/" + result.id + "/pptx";
      dlTop.textContent = ar
        ? "⬇ تحميل العرض التقديمي القابل للتعديل (PowerPoint .pptx)"
        : "⬇ Download Editable PowerPoint (.pptx)";
      head.append(dlTop);
    }
    deck.append(head);

    if (result.warning) {
      const warn = document.createElement("div");
      warn.className = "warning";
      warn.textContent = result.warning;
      deck.append(warn);
    }

    slides.forEach((s, idx) => {
      const card = document.createElement("div");
      card.className = "slide-card";
      const ch = document.createElement("div");
      ch.className = "slide-card-head";
      const num = document.createElement("span");
      num.className = "slide-num";
      num.textContent = (s.kicker ? `${s.kicker} · ` : "") + (ar ? `شريحة ${idx + 2}` : `Slide ${idx + 2}`);
      const title = document.createElement("h3");
      title.textContent = s.title || (ar ? `الشريحة ${idx + 2}` : `Slide ${idx + 2}`);
      ch.append(num, title);
      card.append(ch);

      if (s.key_stat) {
        const statPill = document.createElement("div");
        statPill.className = "small";
        statPill.style.cssText = "display:inline-block;padding:4px 10px;border-radius:999px;background:var(--soft,#e8f7f6);color:var(--accent);font-weight:800;margin-bottom:8px";
        statPill.textContent = s.key_stat + (s.key_stat_label ? " · " + s.key_stat_label : "");
        card.append(statPill);
      }

      const bullets = Array.isArray(s.bullets) ? s.bullets : [];
      if (bullets.length) {
        const ul = document.createElement("ul");
        for (const b of bullets) {
          const li = document.createElement("li");
          li.textContent = b;
          ul.append(li);
        }
        card.append(ul);
      }

      if (s.takeaway) {
        const tk = document.createElement("div");
        tk.className = "problem-box";
        tk.style.marginTop = "8px";
        tk.textContent = (ar ? "💡 الخلاصة السريرية: " : "💡 Clinical Takeaway: ") + s.takeaway;
        card.append(tk);
      }

      const src = (result.sources || [])[idx] || {};
      const cite = s.citation || src.citation || ((src.filename || src.title || "") + (src.page ? " · PDF p. " + src.page : ""));
      if (cite) {
        const srcDiv = document.createElement("div");
        srcDiv.className = "slide-src";
        srcDiv.textContent = (ar ? "المرجع: " : "Source: ") + cite;
        card.append(srcDiv);
      }

      const quoteText = s.quote || src.quote;
      if (quoteText) {
        const det = document.createElement("details");
        det.className = "source";
        const sum = document.createElement("summary");
        sum.textContent = ar ? "الاقتباس الموثّق من المرجع" : "Verified source quote";
        det.append(sum);
        const bq = document.createElement("blockquote");
        bq.dir = "auto";
        bq.textContent = quoteText;
        det.append(bq);
        card.append(det);
      }
      deck.append(card);
    });

    if (result.id) {
      const dlBottom = document.createElement("a");
      dlBottom.className = "pptx-cta bottom";
      dlBottom.href = "/api/history/" + result.id + "/pptx";
      dlBottom.textContent = ar
        ? "⬇ تحميل ملف PowerPoint (.pptx) القابل للتعديل بالكامل"
        : "⬇ Download Fully Editable PowerPoint (.pptx)";
      deck.append(dlBottom);
    }

    box.append(deck);
  }
  function showMessage(question, result) {
    $("messages").replaceChildren();
    const q = document.createElement("div");
    q.className = "message question";
    q.textContent =
      (result.reference ? result.reference + " · " : "") + question;
    $("messages").append(q);
    const answer = document.createElement("div");
    answer.className = "message";
    if(result.board?.groups?.length && result.points?.length) {
      renderBoard(answer,result);
      if (result.mode === "summary") window.MedRefV1?.attachSummaryPoster?.(answer, question, result);
      $("messages").append(answer);
      return;
    }
    if (result.mode === "slides" && result.slides?.length) {
      renderSlidesPreview(answer, result);
      $("messages").append(answer);
      return;
    }
    if (result.grounded === false || result.warning) {
      const warn = document.createElement("div");
      warn.className = "warning";
      warn.style.marginBottom = "10px";
      warn.textContent = result.warning || (lang === "ar"
        ? "تنبيه: لا توجد معلومة مؤكدة مدعومة بدليل مباشر في المراجع المرفوعة."
        : "Warning: No confirmed evidence was found in the uploaded references.");
      answer.append(warn);
    }
    const bodyText = document.createElement("div");
    bodyText.textContent = result.answer || text[lang].noAnswer;
    answer.append(bodyText);
    if (result.mode === "summary" && result.grounded !== false) {
      window.MedRefV1?.attachSummaryPoster?.(answer, question, result);
    }
    if (result.pages?.length) {
      const note=document.createElement("p");
      note.className="small";
      note.textContent=(lang==="ar"?"الصفحات/المقاطع التي بُحثت للتلخيص":"Pages/sections sent for summarization")+" · "+result.pages.join(", ");
      answer.append(note);
    }
    for (const [i, source] of (result.sources || []).entries()) {
      const details = document.createElement("details");
      details.className = "source";
      const summary = document.createElement("summary");
      const fileLabel = source.filename || source.title;
      const locLabel = source.section || ("PDF page " + source.page);
      const scopeTag = source.scope === "private" ? tr(" · خاص", " · Private") : tr(" · عام", " · Public");
      summary.textContent = `[${i + 1}] ${fileLabel} · ${locLabel}${scopeTag}`;
      const quote = document.createElement("p");
      quote.dir = "auto";
      quote.textContent = source.quote || "";
      details.append(summary, quote);
      answer.append(details);
    }
    if (result.mode === "slides" && result.sources?.length && result.id) {
      const link = document.createElement("a");
      link.className = "download";
      link.href = "/api/history/" + result.id + "/pptx";
      link.textContent = lang === "ar" ? "⬇ تحميل العرض التقديمي (PowerPoint .pptx)" : "⬇ Download PowerPoint (.pptx)";
      answer.append(link);
    }
    $("messages").append(answer);
  }
  const tools = [
    ["ask", "سؤال طبي", "Ask AI", "M4 4h16v13H9l-5 4z M8 10h2l2-4 2 8 2-4h1"],
    [
      "clinical",
      "الفحوصات وتقرير الحالة",
      "Labs & Case Report",
      "M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 3h6v4H9zM9 14l2 2 4-4",
    ],
    [
      "summary",
      "تلخيص وبوستر مصوّر",
      "Summary & Poster",
      "M5 3h14v18H5z M9 8h6M9 12h6M9 16h3",
    ],
    [
      "slides",
      "عرض تقديمي (.pptx)",
      "AI Presentation",
      "M3 4h18v12H3zM12 16v5M8 21h8M7 12l3-3 3 2 4-4",
    ],
    [
      "compare",
      "مقارنة المراجع",
      "Compare References",
      "M4 5h7v14H4zM13 5h7v14h-7zM11 12h2",
    ],
    [
      "mcq",
      "مولّد أسئلة وAnki",
      "Board MCQs & Anki",
      "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
    ],
    [
      "osce",
      "محاكي الشفوي OSCE",
      "Oral Board Examiner",
      "M12 2a5 5 0 0 1 5 5v3a5 5 0 0 1-10 0V7a5 5 0 0 1 5-5zM5 20a7 7 0 0 1 14 0",
    ],
    [
      "calculators",
      "الحاسبات الطبية",
      "Medical Calculators",
      "M5 3h14v18H5zM8 7h8M8 11h2M12 11h4M8 15h2M12 15h4",
    ],
    [
      "refs",
      "المراجع والكتب",
      "References & Books",
      "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    ],
    ["library", "مكتبتي", "My Library", "M4 4v16M8 4v16M12 4v16M16 5l4 14"],
    [
      "verify",
      "مراجعة المصادر",
      "Source Verification",
      "M10 3a7 7 0 1 0 .1 0M15 15l6 6M7 10l2 2 4-4",
    ],
    ["banks","النماذج وبنوك الأسئلة","Boards & Question Banks","M4 3h16v18H4zM8 8l2 2 5-5M8 14h8M8 17h6"],
  ];
  let mode = "home",
    items = [],
    drafts = {},
    books = [],
    meUser = null;
  const tr = (a, b) => (lang === "ar" ? a : b);
  const roleLabel = (role) => ({
    admin: tr("مشرف (Admin)", "Admin"),
    researcher: tr("باحث (Researcher)", "Researcher"),
    doctor: tr("طبيب (Doctor)", "Doctor"),
  }[role] || role);
  const isMultiScope = (val) => ["all", "private", "public"].includes(val);
  for (const [id, ar, en, d] of tools) {
    const b = document.createElement("button");
    b.dataset.tool = id;
    b.className = "tool";
    b.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="' +
      d +
      '"/></svg><span data-ar="' +
      ar +
      '" data-en="' +
      en +
      '">' +
      ar +
      "</span><small>" +
      en +
      "</small>";
    b.onclick = () => openTool(id);
    (["ask", "clinical", "summary", "slides", "compare", "consensus", "mcq", "osce", "calculators"].includes(id)
      ? $("tools")
      : $("resources")
    ).append(b);
  }
  $("back").onclick = () => {
    if (window.MedRefV1?.handleBack?.()) return;
    openTool("home");
    location.hash = "home";
  };
  $("filter").oninput = () => {
    for (const b of $("history").children)
      b.hidden = !b.textContent
        .toLowerCase()
        .includes($("filter").value.toLowerCase());
  };
  function selected() {
    const val = $("books").value;
    const multi = isMultiScope(val);
    const chosen = multi ? null : books.find((b) => String(b.id) === String(val));
    const canDownload = !!(chosen && chosen.can_download);
    const canDelete = !!(chosen && chosen.can_delete);
    $("selectedActions").classList.toggle("hidden", !(canDownload || canDelete));
    $("original").classList.toggle("hidden", !canDownload);
    $("original").href = canDownload ? "/api/books/" + chosen.id + "/original" : "";
    $("manage").classList.toggle("hidden", !canDelete);
    $("manage").open = false;
    $("pdfPages").disabled = multi;
    if (multi) $("pdfPages").value = "";
    const canLocate = !!(meUser && (meUser.admin || val === "private" || (chosen && chosen.scope === "private")));
    $("locate").classList.toggle("hidden", !canLocate);
  }
  $("books").onchange = () => { $("pdfPages").value=""; selected(); };
  const PRO_TOOLS = new Set(["clinical", "summary", "slides", "compare", "consensus", "mcq", "osce", "banks"]);
  let authMode = "login",
    allUsers = [];
  function proUpgradeMessage(featureAr, featureEn) {
    const email = meUser?.email || "";
    const contact = meUser?.pro_contact ? tr(" (" + meUser.pro_contact + ")", " (" + meUser.pro_contact + ")") : "";
    return tr(
      "ميزة «" + featureAr + "» متاحة لحسابات Pro فقط. يمكنك الضغط على «اطلب تفعيل Pro» أو مراسلتنا عبر الدردشة المباشرة" + contact + " لحسابك: " + email,
      featureEn + " requires a Pro account. Click Request Pro Upgrade or message us via Support Chat" + contact + " for: " + email
    );
  }
  function applyPlanUi() {
    if (!meUser) return;
    const isPro = !!meUser.is_pro;
    const lim = meUser.limits || {};
    for (const btn of document.querySelectorAll("[data-tool]")) {
      const id = btn.dataset.tool;
      const locked = !isPro && PRO_TOOLS.has(id);
      btn.classList.toggle("locked", locked);
      let tag = btn.querySelector(".lock-tag");
      if (locked && !tag) {
        tag = document.createElement("span");
        tag.className = "lock-tag";
        tag.textContent = "🔒 PRO";
        btn.append(tag);
      } else if (!locked && tag) {
        tag.remove();
      }
    }
    const banner = $("planBanner");
    if (!isPro) {
      banner.classList.remove("hidden");
      const contact = meUser.pro_contact ? " · " + meUser.pro_contact : "";
      banner.replaceChildren();
      const title = document.createElement("strong");
      title.textContent = tr(
        "باقتك الحالية: مجاني (Free) — ميزات محدودة",
        "Current plan: Free (Limited features)"
      );
      const desc = document.createElement("div");
      desc.textContent = tr(
        "المتاح مجاناً: " + (lim.daily_quota || 5) + " أسئلة طبية يومياً · الحاسبات الطبية · المكتبة العامة · رفع حتى " + (lim.max_private_files || 2) + " ملفات خاصة (" + (lim.max_upload_mb || 10) + " ميجابايت). لفتح جميع الميزات الاحترافية (تقرير الميتنج + العروض .pptx + البوستر المصوّر + مقارنة المراجع + مولّد الأسئلة + OSCE + نماذج البورد) اطلب التفعيل الآن لحسابك: " + meUser.email + contact,
        "Included in Free: " + (lim.daily_quota || 5) + " questions/day · Calculators · Public library · up to " + (lim.max_private_files || 2) + " private files. Request Pro activation for: " + meUser.email + contact
      );
      const actBar = document.createElement("div");
      actBar.className = "after-upload-bar";
      const reqBtn = document.createElement("button");
      reqBtn.type = "button";
      reqBtn.id = "requestProBtn";
      reqBtn.textContent = tr("⚡ اطلب تفعيل باقة Pro بضغطة زر", "⚡ Request Pro Activation (1-Click)");
      reqBtn.onclick = run(async () => {
        reqBtn.disabled = true;
        await api("/api/upgrade-request", "POST", { note: "Requested from dashboard" });
        reqBtn.textContent = tr("✓ تم إرسال طلب تفعيل Pro للمشرف", "✓ Pro Request Sent to Admin");
        $("status").textContent = tr("تم إرسال طلب تفعيل باقة Pro للمشرف بنجاح. يمكنك أيضاً مراسلتنا عبر زر الدردشة بالأسفل.", "Your Pro upgrade request was sent to the admin.");
      });
      actBar.append(reqBtn);
      banner.append(title, desc, actBar);
      $("quickUploadSub").textContent = tr(
        "المجاني: حتى " + (lim.max_private_files || 2) + " ملفات (PDF نصي · Word · JSON · نص حتى " + (lim.max_upload_mb || 10) + " ميجابايت) · الصور وOCR لـ Pro",
        "Free: up to " + (lim.max_private_files || 2) + " files (text PDF · Word · JSON · text up to " + (lim.max_upload_mb || 10) + " MB) · Images & OCR require Pro"
      );
      $("file").accept = ".pdf,.docx,.txt,.md,.csv,.json,.jsonl,.gz,application/pdf,application/json,application/gzip";
      $("fileLabel").textContent = tr(
        "اختر ملفاً (PDF نصي، Word .docx، JSON/JSONL.GZ، أو نص حتى " + (lim.max_upload_mb || 10) + " ميجابايت — الصور وOCR لباقة Pro)",
        "Choose a file (text PDF, Word .docx, JSON/JSONL.GZ, or text up to " + (lim.max_upload_mb || 10) + " MB — Images & OCR require Pro)"
      );
      $("enableOcr").checked = false;
      $("enableOcr").disabled = true;
      $("ocrProTag").classList.remove("hidden");
      $("clinicalProTag")?.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
      $("file").accept = ".pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.docx,.txt,.md,.csv,.json,.jsonl,.gz,application/pdf,application/json,application/gzip,image/png,image/jpeg,image/webp";
      $("enableOcr").disabled = false;
      $("ocrProTag").classList.add("hidden");
      $("clinicalProTag")?.classList.add("hidden");
    }
    $("account").textContent =
      meUser.email +
      " · " +
      roleLabel(meUser.role || (meUser.admin ? "admin" : "doctor")) +
      (meUser.admin ? "" : isPro ? " · Pro ✓" : tr(" · مجاني (Free)", " · Free"));
  }
  function openTool(id, fromHistory = false) {
    if (id === "admin" && !meUser?.admin) {
      mode = "home";
      render();
      return;
    }
    if (meUser && !meUser.is_pro && PRO_TOOLS.has(id)) {
      const entry = tools.find((t) => t[0] === id);
      $("status").textContent = proUpgradeMessage(entry ? entry[1] : id, entry ? entry[2] : id);
      $("status").scrollIntoView({ block: "nearest" });
      if (fromHistory) {
        mode = "home";
        render();
      }
      return;
    }
    if (!fromHistory && id !== "hub" && id !== mode && location.hash !== "#" + id)
      history.pushState(null, "", "#" + id);
    window.scrollTo(0, 0);
    $("filter").value = "";
    $("filter").oninput();

    clearMatches();
    drafts[mode] = $("question").value;
    mode = id;
    if(id==="banks")run(()=>loadBanks())();
    if(id==="admin" && meUser?.admin)run(()=>loadUsers())();
    $("question").value = drafts[id] || "";
    $("status").textContent = "";
    $("messages").replaceChildren();
    render();
  }
  function route() {
    const raw = location.hash.slice(1);
    if (raw.startsWith("hub:")) {
      const gid = raw.slice(4);
      if (window.MedRefV1?.openGroupById?.(gid, true)) return;
    }
    const id = raw;
    const valid = id === "admin" ? !!meUser?.admin : tools.some((t) => t[0] === id);
    openTool(valid ? id : "home", true);
  }
  window.onpopstate = route;
  function renderLibraryLists() {
    const q = ($("libSearch")?.value || "").trim().toLowerCase();
    const kindF = ($("libKindFilter")?.value || "").trim().toLowerCase();
    const favOnly = !!$("libFavOnly")?.checked;
    const matchFilter = (b) => {
      if (favOnly && !b.is_favorite) return false;
      if (kindF && String(b.content_kind || "reference").toLowerCase() !== kindF) return false;
      if (q) {
        const hay = `${b.title || ""} ${b.filename || ""} ${b.collection_name || ""} ${b.specialty || ""} ${b.content_kind || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    };
    const priv = books.filter((b) => b.scope === "private" && matchFilter(b));
    const pub = books.filter((b) => b.scope !== "private" && matchFilter(b));
    const fill = (targetId, list, emptyText) => {
      const box = $(targetId);
      box.replaceChildren();
      if (!list.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = emptyText;
        box.append(empty);
        return;
      }
      for (const b of list) {
        const item = document.createElement("div");
        item.className = "doc-item";
        const meta = document.createElement("div");
        meta.className = "doc-meta";
        const title = document.createElement("strong");
        title.textContent = (b.is_favorite ? "★ " : "") + b.title;
        const details = document.createElement("small");
        const tags = [
          (b.file_type || "pdf").toUpperCase(),
          b.specialty && b.specialty !== "General" ? b.specialty : "",
          b.content_kind && b.content_kind !== "reference" ? b.content_kind : "",
          b.pages + " " + tr("صفحة/مقطع", "p./sec."),
          b.ocr_pages ? "OCR (" + b.ocr_pages + ")" : "",
        ].filter(Boolean);
        details.textContent = (b.filename && b.filename !== b.title ? b.filename + " · " : "") + tags.join(" · ");
        meta.append(title, details);
        const actions = document.createElement("div");
        actions.className = "doc-actions";
        const favBtn = document.createElement("button");
        favBtn.type = "button";
        favBtn.className = "secondary";
        favBtn.textContent = b.is_favorite ? "★" : "☆";
        favBtn.title = tr("المفضلة", "Favorite");
        favBtn.onclick = run(async () => {
          const method = b.is_favorite ? "DELETE" : "POST";
          await api(`/api/books/${b.id}/favorite`, method, {});
          b.is_favorite = !b.is_favorite;
          renderLibraryLists();
        });
        actions.append(favBtn);
        const useBtn = document.createElement("button");
        useBtn.type = "button";
        useBtn.className = "secondary";
        useBtn.textContent = tr("استخدم للبحث", "Use");
        useBtn.onclick = () => { $("books").value = String(b.id); selected(); openTool("ask"); };
        actions.append(useBtn);
        if (b.can_download) {
          const dl = document.createElement("a");
          dl.className = "secondary";
          dl.href = "/api/books/" + b.id + "/original";
          dl.textContent = tr("تنزيل", "Download");
          actions.append(dl);
        }
        if (b.can_delete) {
          const del = document.createElement("button");
          del.type = "button";
          del.className = "danger";
          del.textContent = tr("حذف", "Delete");
          del.onclick = run(async () => {
            if (!confirm(text[lang].deleteConfirm + " " + b.title)) return;
            await api("/api/books/" + b.id, "DELETE");
            await loadBooks();
          });
          actions.append(del);
        }
        item.append(meta, actions);
        box.append(item);
      }
    };
    fill("privateDocs", priv, tr("لا توجد ملفات في مكتبتك الخاصة بعد. ارفع ملفاً أعلاه.", "No private files yet. Upload a file above."));
    fill("publicDocs", pub, tr("لا توجد مراجع في المكتبة الطبية العامة بعد.", "No public medical references yet."));
  }
  if ($("libSearch")) $("libSearch").oninput = renderLibraryLists;
  if ($("libKindFilter")) $("libKindFilter").onchange = renderLibraryLists;
  if ($("libFavOnly")) $("libFavOnly").onchange = renderLibraryLists;
  function renderUsersList() {
    const box = $("usersList");
    const q = ($("userSearch").value || "").trim().toLowerCase();
    const filtered = allUsers.filter((u) => !q || u.email.toLowerCase().includes(q));
    box.replaceChildren();
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = tr("لا يوجد مستخدم مطابق للبحث.", "No matching users.");
      box.append(empty);
      return;
    }
    for (const u of filtered) {
      const row = document.createElement("div");
      row.className = "user-row";
      const info = document.createElement("div");
      const emailEl = document.createElement("strong");
      emailEl.style.fontSize = "14px";
      emailEl.textContent = u.email + " ";
      const planBadge = document.createElement("span");
      const activePro = !!(u.paid || u.admin);
      planBadge.className = "badge " + (activePro ? "badge-pro" : "badge-free");
      planBadge.textContent = u.admin ? tr("مشرف", "Admin") : activePro ? tr("Pro مفعّل", "Pro Active") : tr("مجاني (Free)", "Free");
      info.append(emailEl, planBadge);
      if (u.disabled) {
        const disBadge = document.createElement("span");
        disBadge.className = "badge";
        disBadge.style.cssText = "background:#fdecec;color:#9b1c1c;margin-inline-start:6px";
        disBadge.textContent = tr("معطّل", "Disabled");
        info.append(disBadge);
      }
      const controls = document.createElement("div");
      controls.className = "doc-actions";
      const sel = document.createElement("select");
      for (const r of ["doctor", "researcher", "admin"]) {
        sel.add(new Option(roleLabel(r), r));
      }
      sel.value = u.role || "doctor";
      sel.onchange = run(async () => {
        await api("/api/admin/users/" + u.id, "PATCH", { role: sel.value });
        $("status").textContent = tr("تم تحديث دور المستخدم.", "User role updated.");
        await loadUsers();
      });
      controls.append(sel);
      if (!u.admin) {
        const proBtn = document.createElement("button");
        proBtn.type = "button";
        proBtn.className = u.paid ? "secondary" : "";
        proBtn.textContent = u.paid ? tr("إلغاء Pro", "Revoke Pro") : tr("تفعيل Pro", "Activate Pro");
        proBtn.onclick = run(async () => {
          await api("/api/admin/users/" + u.id, "PATCH", { paid: !u.paid });
          $("status").textContent = !u.paid
            ? tr("تم تفعيل باقة Pro بنجاح للحساب: ", "Pro activated for: ") + u.email
            : tr("تمت إعادة الحساب إلى الباقة المجانية: ", "Reverted to Free plan: ") + u.email;
          await loadUsers();
        });
        controls.append(proBtn);
      }
      if (meUser && u.id !== meUser.id) {
        const disBtn = document.createElement("button");
        disBtn.type = "button";
        disBtn.className = "secondary";
        disBtn.textContent = u.disabled ? tr("إعادة تفعيل", "Enable") : tr("تعطيل", "Disable");
        disBtn.onclick = run(async () => {
          await api("/api/admin/users/" + u.id, "PATCH", { disabled: !u.disabled });
          $("status").textContent = !u.disabled
            ? tr("تم تعطيل الحساب وإلغاء جميع جلساته: ", "Account disabled & sessions revoked: ") + u.email
            : tr("تمت إعادة تفعيل الحساب: ", "Account re-enabled: ") + u.email;
          await loadUsers();
        });
        controls.append(disBtn);
      }
      const rstBtn = document.createElement("button");
      rstBtn.type = "button";
      rstBtn.className = "secondary";
      rstBtn.textContent = tr("رمز استعادة", "Reset Code");
      rstBtn.onclick = run(async () => {
        const res = await api("/api/admin/users/" + u.id + "/reset-token", "POST", {});
        const msg = tr(
          `رمز استعادة كلمة المرور (صالح 60 دقيقة لمرة واحدة) للحساب ${u.email}:\n${res.reset_token}`,
          `One-time password reset code (valid 60 min) for ${u.email}:\n${res.reset_token}`
        );
        window.prompt(msg, res.reset_token);
        $("status").textContent = tr("تم إنشاء رمز استعادة كلمة المرور لمرة واحدة.", "One-time reset code issued.");
      });
      controls.append(rstBtn);
      row.append(info, controls);
      box.append(row);
    }
  }
  if ($("pwResetForm")) {
    $("pwResetForm").onsubmit = run(async () => {
      const res = await api("/api/auth/reset-password", "POST", {
        email: ($("resetEmail")?.value || "").trim(),
        token: ($("resetToken")?.value || "").trim(),
        new_password: $("resetNewPass")?.value || "",
      });
      $("pwResetForm").reset();
      $("status").textContent = res.message || tr("تم تحديث كلمة المرور بنجاح. يمكنك تسجيل الدخول الآن.", "Password updated. You can sign in now.");
    });
  }
  $("userSearch").oninput = renderUsersList;
  function renderAdminAiUsage(settings) {
    const box = $("adminAiUsageBox");
    if (!box) return;
    const eng = settings.ai_engine || {};
    const u = eng.usage || {};
    const lim = Number(settings.gemini_free_daily_limit || u.gemini_free_daily_limit || 1200);
    const req = Number(u.today_requests || 0);
    const rem = Number(u.today_remaining ?? Math.max(0, lim - req));
    const blk = Number(u.today_blocked || 0);
    const pct = Math.min(100, Math.max(0, Number(u.utilization_pct || 0)));
    box.replaceChildren();
    const mk = (lbl, val) => {
      const d = document.createElement("div");
      d.style.cssText = "display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap";
      const s1 = document.createElement("span");
      s1.className = "muted";
      s1.textContent = lbl;
      const s2 = document.createElement("strong");
      s2.textContent = val;
      d.append(s1, s2);
      return d;
    };
    box.append(
      mk(tr("وضع الميزانية", "Budget Mode"), eng.free_tier_only !== false ? tr("الحصة المجانية فقط ($0 · إيقاف تلقائي)", "Free Tier Only ($0 · Auto-Halt)") : tr("متعدد المزوّدين", "Multi-Provider")),
      mk(tr("استهلاك اليوم (مجاني)", "Today Usage (Free Tier)"), `${req} / ${lim} (${pct}%)`),
      mk(tr("المتبقي اليوم / المحجوب", "Remaining / Blocked"), `${rem} / ${blk}`),
      mk(tr("مراجعة OpenAI المزدوجة (مستقبلاً)", "OpenAI Dual-Review (Future)"), eng.dual_review_enabled ? tr("مفعّلة", "Enabled") : tr("جاهزة ومُعطّلة ($0)", "Ready · Disabled ($0)")),
    );
  }
  async function loadUsers() {
    if (!meUser?.admin) return;
    const [rows, settings] = await Promise.all([
      api("/api/admin/users"),
      api("/api/admin/settings"),
    ]);
    allUsers = rows;
    $("allowRegToggle").checked = !!settings.allow_registration;
    window.allowRegistration = !!settings.allow_registration;
    const am = settings.ai_models || {};
    if ($("cfgGeminiModel")) $("cfgGeminiModel").value = am.gemini_model || "";
    if ($("cfgGeminiOcrModel")) $("cfgGeminiOcrModel").value = am.gemini_ocr_model || "";
    if ($("cfgGeminiFreeLimit")) $("cfgGeminiFreeLimit").value = String(settings.gemini_free_daily_limit || 1200);
    if ($("cfgClaudeModel")) $("cfgClaudeModel").value = am.claude_model || "";
    if ($("cfgOpenaiModel")) $("cfgOpenaiModel").value = am.openai_model || "";
    renderAdminAiUsage(settings);
    renderUsersList();
  }
  $("allowRegToggle").onchange = run(async () => {
    const enabled = $("allowRegToggle").checked;
    const res = await api("/api/admin/settings", "PATCH", { allow_registration: enabled });
    window.allowRegistration = !!res.allow_registration;
    $("status").textContent = res.allow_registration
      ? tr("تم فتح التسجيل للمستخدمين الخارجيين.", "External registration enabled.")
      : tr("تم إغلاق التسجيل للمستخدمين الخارجيين.", "External registration disabled.");
  });
  if ($("saveAiModelsBtn")) {
    $("saveAiModelsBtn").onclick = run(async () => {
      const payload = {
        gemini_model: ($("cfgGeminiModel")?.value || "").trim(),
        gemini_ocr_model: ($("cfgGeminiOcrModel")?.value || "").trim(),
        claude_model: ($("cfgClaudeModel")?.value || "").trim(),
        openai_model: ($("cfgOpenaiModel")?.value || "").trim(),
      };
      const rawLim = Number($("cfgGeminiFreeLimit")?.value || 0);
      if (rawLim >= 1) payload.gemini_free_daily_limit = Math.round(rawLim);
      const res = await api("/api/admin/settings", "PATCH", payload);
      const am = res.ai_models || {};
      if ($("cfgGeminiModel")) $("cfgGeminiModel").value = am.gemini_model || "";
      if ($("cfgGeminiOcrModel")) $("cfgGeminiOcrModel").value = am.gemini_ocr_model || "";
      if ($("cfgGeminiFreeLimit")) $("cfgGeminiFreeLimit").value = String(res.gemini_free_daily_limit || 1200);
      if ($("cfgClaudeModel")) $("cfgClaudeModel").value = am.claude_model || "";
      if ($("cfgOpenaiModel")) $("cfgOpenaiModel").value = am.openai_model || "";
      renderAdminAiUsage(res);
      $("status").textContent = tr("تم حفظ إعدادات محرك الذكاء الاصطناعي بنجاح.", "AI engine settings saved.");
    });
  }
  async function loadStorageStats() {
    const box = $("adminStorageBox");
    if (!box || !meUser?.admin) return;
    const fmt = (b) => {
      const n = Number(b || 0);
      if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
      if (n >= 1048576) return (n / 1048576).toFixed(2) + " MB";
      return (n / 1024).toFixed(1) + " KB";
    };
    const st = await api("/api/admin/storage-stats");
    const pct = Math.min(100, Math.max(0, Number(st.db_usage_percent || 0)));
    box.replaceChildren();
    const mkRow = (lbl, val) => {
      const d = document.createElement("div");
      d.style.cssText = "display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-bottom:1px solid var(--line)";
      const s1 = document.createElement("span"); s1.textContent = lbl;
      const s2 = document.createElement("strong"); s2.dir = "ltr"; s2.textContent = val;
      d.append(s1, s2);
      return d;
    };
    const barWrap = document.createElement("div");
    barWrap.style.cssText = "height:8px;background:var(--line);border-radius:99px;overflow:hidden;margin:4px 0 8px";
    const bar = document.createElement("div");
    bar.style.cssText = `height:100%;width:${pct}%;background:${pct > 80 ? "#c53030" : "#0d5b56"}`;
    barWrap.append(bar);
    box.append(
      mkRow(tr("محرك التخزين النشط", "Active Storage Backend"), `${st.storage_backend}${st.storage_target ? " (" + st.storage_target + ")" : ""}`),
      mkRow(tr("سعة التخزين المتاحة (مجاني/قابل للتوسع)", "Storage Capacity"), `${st.external_quota_gb} GB${st.scalable_to_1tb ? " (→ 1 TB+)" : ""}`),
      mkRow(tr("استهلاك Supabase DB (حد 500 MB)", "Supabase DB Usage (500 MB limit)"), `${fmt(st.db_bytes)} (${pct}%)`),
      barWrap,
      mkRow(tr("المراجع (خارجي / داخل DB)", "References (External / DB)"), `${st.total_books} (${st.external_books} / ${st.postgres_books})`),
      mkRow(tr("حجم ملفات books.pdf داخل DB", "In-DB books.pdf"), fmt(st.books_pdf_bytes)),
      mkRow(tr("المقاطع المفهرسة (نص / متجهات)", "Chunks (Text / Vec)"), `${st.total_chunks} (${fmt(st.chunks_body_bytes)} / ${fmt(st.chunks_vec_bytes)})`),
      mkRow(tr("صور بنوك الأسئلة", "Bank Scans"), `${st.total_scans} (${fmt(st.scans_img_bytes)})`),
      mkRow(tr("ملفات مكررة عبر المكتبات", "Duplicate Digest Groups"), String(st.duplicate_digest_groups || 0)),
    );
  }
  if ($("refreshStorageStatsBtn")) {
    $("refreshStorageStatsBtn").onclick = run(loadStorageStats);
  }
  if ($("adminStorageDetails")) {
    $("adminStorageDetails").ontoggle = () => {
      if ($("adminStorageDetails").open) run(loadStorageStats)();
    };
  }
  const selectedSlideBookIds = new Set();
  function updateSlideRefCount() {
    const el = $("slideRefCount");
    if (!el) return;
    const groups = groupBooksByCollection(books);
    const valid = groups.filter((g) => g.items.some((b) => selectedSlideBookIds.has(String(b.id)))).length;
    el.textContent = tr(
      `محدد: ${valid} من ${groups.length}`,
      `Selected: ${valid} of ${groups.length}`,
    );
  }
  function renderSlideBooksList() {
    const box = $("slideBooksList");
    if (!box) return;
    const validIds = new Set(books.map((b) => String(b.id)));
    for (const id of Array.from(selectedSlideBookIds)) {
      if (!validIds.has(id)) selectedSlideBookIds.delete(id);
    }
    const groups = [
      ...groupBooksByCollection(books.filter((b) => b.scope === "private")),
      ...groupBooksByCollection(books.filter((b) => b.scope !== "private")),
    ];
    if (selectedSlideBookIds.size === 0 && groups.length === 1) {
      for (const b of groups[0].items) selectedSlideBookIds.add(String(b.id));
    }
    box.replaceChildren();
    $("slideGoRefs").classList.toggle("hidden", books.length > 0);
    if (!groups.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = tr(
        "لا توجد مراجع مرفوعة بعد. ارفع مرجعاً واحداً أو أكثر من صفحة «المراجع والكتب» لإنشاء عرض تقديمي منه.",
        "No references uploaded yet. Upload one or more books in References & Books to create a presentation.",
      );
      box.append(empty);
      updateSlideRefCount();
      return;
    }
    for (const g of groups) {
      const ids = g.items.map((b) => String(b.id));
      const isChecked = ids.some((sid) => selectedSlideBookIds.has(sid));
      const row = document.createElement("label");
      row.className = "ref-check-item" + (isChecked ? " checked" : "");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = ids.join(",");
      cb.checked = isChecked;
      cb.onchange = () => {
        for (const sid of ids) {
          if (cb.checked) selectedSlideBookIds.add(sid);
          else selectedSlideBookIds.delete(sid);
        }
        row.classList.toggle("checked", cb.checked);
        updateSlideRefCount();
      };
      const meta = document.createElement("span");
      meta.className = "ref-check-meta";
      const title = document.createElement("strong");
      const badge = document.createElement("span");
      badge.className = "badge " + (g.scope === "private" ? "badge-private" : "badge-public");
      badge.textContent = g.scope === "private" ? tr("خاص", "Private") : tr("عام", "Public");
      title.append(badge, document.createTextNode(g.name));
      const sub = document.createElement("small");
      const partsInfo = g.items.length > 1
        ? tr(`${g.items.length} أجزاء · `, `${g.items.length} parts · `)
        : "";
      sub.textContent = partsInfo + g.totalPages + " " + tr("صفحة/مقطع", "p./sec.");
      meta.append(title, sub);
      row.append(cb, meta);
      box.append(row);
    }
    updateSlideRefCount();
  }
  $("slideSelectAll").onclick = () => {
    for (const b of books) selectedSlideBookIds.add(String(b.id));
    renderSlideBooksList();
  };
  $("slideClearAll").onclick = () => {
    selectedSlideBookIds.clear();
    renderSlideBooksList();
  };
  $("slideGoRefs").onclick = () => openTool("refs");
  function render() {
    applyPlanUi();
    const privCount = groupBooksByCollection(books.filter((b) => b.scope === "private")).length;
    const pubCount = groupBooksByCollection(books.filter((b) => b.scope !== "private")).length;
    $("counts").textContent =
      tr("المكتبة الخاصة", "Private") +
      "  " +
      privCount +
      "   ·   " +
      tr("المكتبة العامة", "Public") +
      "  " +
      pubCount +
      "   ·   " +
      tr("الطلبات الأخيرة", "Recent requests") +
      "  " +
      items.length;
    $("inside").classList.toggle("hidden", mode === "home");
    $("home").classList.toggle("hidden", mode !== "home");
    selected();
    if ($("books").options.length)
      $("books").options[0].text = tr("اختر مرجعاً أو مكتبة", "Select reference or library");
    if (mode === "home") {
      window.MedRefV1?.onModeChange?.("home");
      return;
    }

    const entry = tools.find((t) => t[0] === mode);
    const isHub = mode === "hub";
    const task = ["ask", "summary", "slides"].includes(mode);
    const needsPicker = ["ask", "summary", "refs"].includes(mode);
    document
      .querySelectorAll("[data-tool]")
      .forEach((b) => b.setAttribute("aria-pressed", b.dataset.tool === mode));
    if (!isHub) {
      $("heading").textContent =
        mode === "admin"
          ? tr("إدارة الحسابات وتفعيل Pro", "Account Management & Pro Activation")
          : entry
            ? entry[lang === "ar" ? 1 : 2]
            : "";
    }
    $("sectionHubPage").classList.toggle("hidden", !isHub);
    $("refs").classList.toggle("hidden", mode !== "refs");
    $("adminPage").classList.toggle("hidden", mode !== "admin");
    $("clinicalPage").classList.toggle("hidden", mode !== "clinical");
    $("comparePage").classList.toggle("hidden", mode !== "compare");
    $("consensusPage").classList.toggle("hidden", mode !== "consensus");
    $("mcqPage").classList.toggle("hidden", mode !== "mcq");
    $("oscePage").classList.toggle("hidden", mode !== "osce");
    $("calculatorsPage").classList.toggle("hidden", mode !== "calculators");
    $("library").classList.toggle("hidden", mode !== "library");
    $("verify").classList.toggle("hidden", mode !== "verify");
    $("banks").classList.toggle("hidden", mode !== "banks");
    $("messages").classList.toggle("hidden", !task);
    for (const k of ["ask", "newChat"]) $(k).classList.toggle("hidden", !task);
    $("directAlgoPosterBtn").classList.toggle("hidden", mode !== "summary");
    $("picker").classList.toggle("hidden", !needsPicker);
    $("rangeBox").classList.toggle("hidden", mode !== "summary");
    $("slideOptions").classList.toggle("hidden", mode !== "slides");
    $("count").disabled = mode !== "slides";
    if (mode === "slides") $("locate").classList.add("hidden");
    $("question").placeholder =
      mode === "ask"
        ? tr("مثال: ما هو علاج Acute Severe Ulcerative Colitis؟", "What is the management of acute severe ulcerative colitis?")
        : mode === "slides"
          ? tr("موضوع العرض التقديمي (مثال: Acute Heart Failure Management أو Diabetic Ketoacidosis)", "Presentation topic (e.g. Acute Heart Failure Management or Diabetic Ketoacidosis)")
          : "Acute Heart Failure";
    const sendLabels = {
      ask: tr("إرسال السؤال", "Ask"),
      summary: tr("إنشاء ملخص وبوستر مصوّر", "Summarize & Build Poster"),
      slides: tr("إنشاء العرض التقديمي (.pptx)", "Create PowerPoint (.pptx)"),
    };
    $("send").textContent = sendLabels[mode] || "";
    $("goRefs").classList.toggle("hidden", !!books.length || !task);
    $("refInfo").textContent = books.length
      ? tr("مكتبتك الخاصة", "Private") + " · " + privCount + "  |  " + tr("المكتبة العامة", "Public") + " · " + pubCount
      : tr(
          "لا توجد ملفات بعد. يمكنك رفع مراجعك وكتبك الطبية أدناه.",
          "No files yet. Upload your medical books/references below.",
        );
    if (mode === "refs") renderLibraryLists();
    if (mode === "slides") renderSlideBooksList();
    if (mode === "verify") evidence();
    if (mode === "library" && !items.length)
      $("history").textContent = text[lang].noHistory;
    window.MedRefV1?.onModeChange?.(mode);
  }
  $("goRefs").onclick = () => openTool("refs");
  function groupBooksByCollection(list) {
    const map = new Map();
    for (const b of list) {
      const col = (b.collection_name || b.title || "").trim();
      const key = (b.scope || "public") + "::" + col;
      if (!map.has(key)) {
        map.set(key, { name: col, scope: b.scope || "public", items: [], totalPages: 0 });
      }
      const g = map.get(key);
      g.items.push(b);
      g.totalPages += Number(b.pages || 0);
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name));
  }
  async function loadBooks() {
    books = await api("/api/books");
    const select = $("books"),
      prev = select.value;
    const isPro = !!meUser?.is_pro;
    select.replaceChildren(new Option(tr("اختر مرجعاً أو مكتبة", "Select reference or library"), ""));
    const priv = books.filter((b) => b.scope === "private");
    const pub = books.filter((b) => b.scope !== "private");
    const privGroups = groupBooksByCollection(priv);
    const pubGroups = groupBooksByCollection(pub);
    const totalRefs = privGroups.length + pubGroups.length;
    if (isPro && totalRefs > 1) {
      select.add(new Option(tr("★ جميع المراجع المتاحة (" + totalRefs + ")", "★ All accessible references (" + totalRefs + ")"), "all"));
    }
    if (privGroups.length) {
      if (isPro && privGroups.length > 1) select.add(new Option(tr("🔒 مكتبتي الخاصة فقط (" + privGroups.length + ")", "🔒 My Private Library (" + privGroups.length + ")"), "private"));
      const gPriv = document.createElement("optgroup");
      gPriv.label = tr("مكتبتي الخاصة", "My Private Library");
      for (const g of privGroups) {
        const val = g.items.length === 1 ? String(g.items[0].id) : ("col:private:" + g.name);
        const label = g.items.length === 1
          ? g.name + " · " + g.totalPages + " p."
          : g.name + " (" + g.items.length + " " + tr("أجزاء", "parts") + ")";
        gPriv.append(new Option(label, val));
      }
      select.append(gPriv);
    }
    if (pubGroups.length) {
      if (isPro && pubGroups.length > 1) select.add(new Option(tr("📚 المكتبة الطبية العامة فقط (" + pubGroups.length + ")", "📚 Public Medical Library (" + pubGroups.length + ")"), "public"));
      const gPub = document.createElement("optgroup");
      gPub.label = tr("المكتبة الطبية العامة", "Public Medical Library");
      for (const g of pubGroups) {
        const val = g.items.length === 1 ? String(g.items[0].id) : ("col:public:" + g.name);
        const label = g.items.length === 1
          ? g.name + " · " + g.totalPages + " p."
          : g.name + " (" + g.items.length + " " + tr("أجزاء", "parts") + ")";
        gPub.append(new Option(label, val));
      }
      select.append(gPub);
    }
    if (prev && [...select.options].some((o) => o.value === String(prev))) {
      select.value = prev;
    } else if (privGroups.length + pubGroups.length === 1) {
      const only = privGroups[0] || pubGroups[0];
      select.value = only.items.length === 1 ? String(only.items[0].id) : ("col:" + only.scope + ":" + only.name);
    }
    renderLibraryLists();
    renderSlideBooksList();
    window.MedRefV1?.onBooksLoaded?.();
    render();
  }
  function evidence() {
    const r = items.find((x) => String(x.id) === $("records").value),
      box = $("evidence");
    box.replaceChildren();
    if (!r) {
      box.textContent = text[lang].noHistory;
      return;
    }
    showMessage(r.question, r.result);
    box.append(...$("messages").childNodes);
    if (!r.result.sources?.length)
      box.append(
        tr("لا توجد اقتباسات لهذه الإجابة.", "No quotes for this answer."),
      );
    box.querySelectorAll("details").forEach((x) => (x.open = true));
  }
  $("records").onchange = evidence;
  async function loadHistory() {
    const rows = await api("/api/history"),
      target = $("history"),
      prev = $("records").value;
    target.replaceChildren();
    $("records").replaceChildren();
    items = rows.map((row) => {
      let result;
      try {
        result = JSON.parse(row.answer);
      } catch {}
      if (!result || typeof result !== "object")
        result = { answer: row.answer, sources: [] };
      return { ...row, result: { ...result, id: row.id } };
    });
    if (!items.length) target.textContent = text[lang].noHistory;
    for (const item of items) {
      const label = (item.result.reference || "") + " · " + item.question;
      $("records").add(new Option(label, item.id));
      const b = document.createElement("button");
      b.textContent = label;
      b.onclick = () => {
        if (item.result.mode === "clinical_case") {
          openTool("clinical");
          renderClinicalReport(item.result);
          $("clinicalOutput").scrollIntoView({ behavior: "smooth", block: "start" });
          return;
        }
        openTool("verify");
        $("records").value = item.id;
        evidence();
        $("heading").scrollIntoView();
      };
      target.append(b);
    }
    if (mode === "verify" && prev && items.some((x) => String(x.id) === prev))
      $("records").value = prev;
    render();
  }
  function setAuthMode(nextMode) {
    authMode = nextMode === "register" && window.allowRegistration ? "register" : "login";
    const reg = authMode === "register";
    $("tabSignIn").classList.toggle("secondary", reg);
    $("tabSignUp").classList.toggle("secondary", !reg);
    $("roleField").classList.toggle("hidden", !reg);
    $("signIn").classList.toggle("hidden", reg);
    $("register").classList.toggle("hidden", !reg);
    $("password").autocomplete = reg ? "new-password" : "current-password";
  }
  $("tabSignIn").onclick = () => setAuthMode("login");
  $("tabSignUp").onclick = () => setAuthMode("register");
  $("login").onsubmit = run(async () => {
    const isReg = authMode === "register";
    const button = isReg ? $("register") : $("signIn");
    button.disabled = true;
    try {
      await api("/api/auth", "POST", {
        email: $("email").value,
        password: $("password").value,
        role: isReg ? $("regRole").value : undefined,
        register: isReg,
      });
      location.reload();
    } finally {
      button.disabled = false;
    }
  });
  $("register").onclick = run(async () => {
    const form = $("login");
    if (!form.reportValidity()) return;
    const button = $("register");
    button.disabled = true;
    try {
      await api("/api/auth", "POST", {
        email: $("email").value,
        password: $("password").value,
        role: $("regRole").value,
        register: true,
      });
      location.reload();
    } finally {
      button.disabled = false;
    }
  });
  $("logout").onclick = run(async () => {
    await api("/api/logout", "POST", {});
    location.replace("/");
  });
  $("newChat").onclick = () => {
    $("pdfPages").value = "";
    drafts[mode] = "";
    $("question").value = "";
    $("messages").replaceChildren();
    $("question").focus();
  };
  $("depth").onchange = updateDepthNote;
  let searchId=0;
  function clearMatches(){searchId++;$("matches").replaceChildren()}
  for(const id of ["books","question","pdfPages","depth","language"])$(id).addEventListener(id==="language"?"click":"input",clearMatches);
  $("newChat").addEventListener("click",clearMatches);
  $("locate").onclick=run(async()=>{
    if(!$("books").value)throw Error(text[lang].selectBook);
    if(!$("question").value.trim()){$("question").focus();return}
    clearMatches();
    const id=searchId,box=$("matches");
    $("locate").disabled=true;
    try{
      const data=await api("/api/ask","POST",{preview:true,question:$("question").value,book:$("books").value,mode,depth:$("depth").value,pages:mode==="summary"&&!isMultiScope($("books").value)?$("pdfPages").value.trim():""});
      if(id!==searchId)return;
      const label=document.createElement("strong");
      label.textContent=data.pages.length?tr("نتائج البحث النصّي · بدون توليد","Text matches · no AI generation"):tr("لم يُعثر على تطابق. جرّب اسم الموضوع كما في الملف.","No text match. Try the original heading.");
      box.append(label);
      for(const row of data.pages){
        const card=document.createElement("div"),heading=document.createElement("b"),excerpt=document.createElement("p");
        heading.textContent=(row.filename||row.title||"")+" · "+(row.section||(tr("صفحة ","Page ")+row.page));
        excerpt.dir="auto";excerpt.textContent=row.excerpt;
        card.append(heading,excerpt);
        if(mode==="summary"&&!isMultiScope($("books").value)){
          const pick=document.createElement("button");pick.type="button";pick.className="secondary";
          pick.textContent=tr("تلخيص هذه الصفحة فقط","Use only this page");
          pick.onclick=()=>{$("pdfPages").value=row.page;clearMatches();$("pdfPages").scrollIntoView({block:"center"})};
          card.append(pick)
        }
        box.append(card);
      }
    }finally{$("locate").disabled=false}
  });
  $("ask").onsubmit = run(async () => {
    const task = mode;
    let payload;
    if (task === "slides") {
      const pickedBooks = books
        .filter((b) => selectedSlideBookIds.has(String(b.id)))
        .map((b) => b.id);
      if (!pickedBooks.length) {
        throw Error(
          tr(
            "اختر مرجعاً واحداً على الأقل لإنشاء العرض التقديمي منه.",
            "Select at least one reference for the presentation.",
          ),
        );
      }
      payload = {
        question: $("question").value,
        lang: $("output").value,
        books: pickedBooks,
        mode: task,
        count: Number($("count").value),
      };
    } else {
      if (!$("books").value) throw Error(text[lang].selectBook);
      payload = {
        question: $("question").value,
        lang: $("output").value,
        book: $("books").value,
        mode: task,
        depth: $("depth").value,
        pages: task === "summary" && !isMultiScope($("books").value) ? $("pdfPages").value.trim() : "",
        count: Number($("count").value),
      };
    }
    clearMatches();
    const button = $("send"),
      question = $("question").value;
    button.disabled = true;
    $("status").textContent =
      task === "slides"
        ? tr(
            "جارٍ إعداد شرائح العرض التقديمي القابل للتعديل من المراجع المحددة...",
            "Building editable PowerPoint slides from your selected references...",
          )
        : text[lang].searching;
    $("messages").replaceChildren();
    try {
      const result = await api("/api/ask", "POST", payload);
      if (mode === task) {
        showMessage(question, result);
        $("messages").scrollIntoView({ block: "start" });
      }
      await loadHistory();
      $("status").textContent = "";
    } finally {
      button.disabled = false;
    }
  });
  let lastUploadedIds = [];
  $("upload").onsubmit = run(async () => {
    const files = Array.from($("file").files || []);
    if (!files.length) throw Error(tr("اختر ملفاً واحداً على الأقل.", "Select at least one file."));
    const button = $("upload").querySelector("button");
    button.disabled = true;
    $("afterUploadBar").classList.add("hidden");
    const baseTitle = $("title").value.trim();
    const ocrFlag = $("enableOcr").checked ? "1" : "0";
    const scopeVal = meUser?.admin ? $("uploadScope").value : "";
    let totalOcr = 0;
    const uploaded = [];
    try {
      for (let i = 0; i < files.length; i++) {
        const fileObj = files[i];
        $("status").textContent = files.length > 1
          ? tr(
              "جاري رفع ومعالجة الملف " + (i + 1) + " من " + files.length + " (" + fileObj.name + ")...",
              "Uploading & processing file " + (i + 1) + " of " + files.length + " (" + fileObj.name + ")..."
            )
          : text[lang].working;
        const itemTitle = baseTitle
          ? (files.length > 1 ? baseTitle + " (" + (i + 1) + ")" : baseTitle)
          : "";
        let added;
        if (fileObj.size > 8 * 1024 * 1024) {
          const CHUNK_SIZE = 4 * 1024 * 1024;
          const totalChunks = Math.ceil(fileObj.size / CHUNK_SIZE);
          let shaHex = "";
          try {
            if (crypto?.subtle && fileObj.size <= 150 * 1024 * 1024) {
              const ab = await fileObj.arrayBuffer();
              const hashBuf = await crypto.subtle.digest("SHA-256", ab);
              shaHex = [...new Uint8Array(hashBuf)].map((b) => b.toString(16).padStart(2, "0")).join("");
            }
          } catch {}
          const initRes = await api("/api/uploads/init", "POST", {
            filename: fileObj.name,
            title: itemTitle,
            scope: scopeVal || undefined,
            ocr: ocrFlag === "1",
            total_size: fileObj.size,
            total_chunks: totalChunks,
            sha256: shaHex || undefined,
          });
          const doneSet = new Set(initRes.received_chunks || []);
          for (let ci = 0; ci < totalChunks; ci++) {
            if (doneSet.has(ci)) continue;
            const pct = Math.round(((ci + 1) / totalChunks) * 100);
            $("status").textContent = tr(
              `جاري رفع ${fileObj.name} (${pct}% · جزء ${ci + 1}/${totalChunks})...`,
              `Uploading ${fileObj.name} (${pct}% · chunk ${ci + 1}/${totalChunks})...`
            );
            const slice = fileObj.slice(ci * CHUNK_SIZE, Math.min(fileObj.size, (ci + 1) * CHUNK_SIZE));
            let sent = false;
            for (let attempt = 0; attempt < 3 && !sent; attempt++) {
              const putResp = await fetch(`/api/uploads/${initRes.upload_id}/chunk/${ci}`, {
                method: "PUT",
                headers: { "X-CSRFToken": csrf, "Content-Type": "application/octet-stream" },
                body: slice,
                credentials: "same-origin",
              });
              if (putResp.ok) { sent = true; break; }
              if (putResp.status === 400 && attempt === 0) { await getCsrf(); continue; }
              if (attempt === 2) throw Error(tr("فشل رفع جزء من الملف؛ أعد المحاولة لاستكمال الرفع من نفس النقطة.", "Chunk upload failed; retry to resume."));
            }
          }
          $("status").textContent = tr("جاري تجميع وفهرسة الملف...", "Assembling & indexing file...");
          added = await api(`/api/uploads/${initRes.upload_id}/complete`, "POST", {});
        } else {
          const fd = new FormData();
          fd.append("file", fileObj);
          fd.set("ocr", ocrFlag);
          if (itemTitle) fd.set("title", itemTitle);
          if (scopeVal) fd.set("scope", scopeVal);
          added = await api("/api/books", "POST", fd);
        }
        uploaded.push(added);
        totalOcr += Number(added.ocr_pages || 0);
      }
      lastUploadedIds = uploaded.map((u) => String(u.book_id));
      await loadBooks();
      if (uploaded.length === 1) {
        $("books").value = String(uploaded[0].book_id);
      } else if (meUser?.is_pro && [...$("books").options].some((o) => o.value === "private")) {
        $("books").value = "private";
      } else if (uploaded.length) {
        $("books").value = String(uploaded[uploaded.length - 1].book_id);
      }
      selected();
      const ocrMsg = totalOcr ? tr(" · OCR: " + totalOcr + " صفحة", " · OCR: " + totalOcr + " page(s)") : "";
      $("status").textContent = uploaded.length > 1
        ? tr("تمت معالجة وفهرسة " + uploaded.length + " ملفات بنجاح" + ocrMsg, "Processed & indexed " + uploaded.length + " files" + ocrMsg)
        : text[lang].indexed + " (" + (uploaded[0].file_type || "file").toUpperCase() + ocrMsg + ")";
      if (meUser?.is_pro) $("afterUploadBar").classList.remove("hidden");
      $("upload").reset();
      $("enableOcr").checked = !!meUser?.is_pro;
    } finally {
      button.disabled = false;
    }
  });
  $("deleteBook").onclick = run(async () => {
    if (!$("books").value || isMultiScope($("books").value)) throw Error(text[lang].selectBook);
    if (
      !confirm(
        text[lang].deleteConfirm + " " + $("books").selectedOptions[0].text,
      )
    )
      return;
    await api("/api/books/" + $("books").value, "DELETE");
    await loadBooks();
  });
  $("createUserForm").onsubmit = run(async () => {
    await api("/api/admin/users", "POST", {
      email: $("newUserEmail").value,
      password: $("newUserPass").value,
      role: $("newUserRole").value,
      paid: $("newUserPaid").checked,
    });
    $("createUserForm").reset();
    $("status").textContent = tr("تم إنشاء حساب المستخدم بنجاح.", "User account created.");
    await loadUsers();
  });
  const node=(name,value='',cls='')=>{const el=document.createElement(name);el.className=cls;el.textContent=value;return el};
  const bind=(id,fn)=>{$(id).onclick=run(async()=>{
    const el=$(id),old=el.textContent;el.disabled=true;el.textContent=text[lang].working;
    try{await fn()}finally{el.disabled=false;el.textContent=old}
  })};
  let qids=[],pos=0,serial=0,edits=[],lastPage=0;
  function tab(active){
    $('readyPanel').classList.toggle('hidden',active!=='readyPanel');
    $('smartExamImportPanel').classList.toggle('hidden',active!=='smartExamImportPanel');
    $('smartImportTab').classList.toggle('secondary',active!=='smartExamImportPanel');
    $('adminMoveBankPanel')?.classList.toggle('hidden',active!=='adminMoveBankPanel');
    $('moveBankTab')?.classList.toggle('secondary',active!=='adminMoveBankPanel');
    for(const [key,section] of [['studyTab','practice'],['matchTab','matching'],['importTab','importing']]){
      $(key).classList.toggle('secondary',section!==active);
      $(section).classList.toggle('hidden',section!==active)
    }
  }
  let studyContextKey='';
  let studyAnswers={};
  function setStudyContext(key){
    studyContextKey=String(key||'');
    studyAnswers={};
    if(!studyContextKey)return;
    try{
      const raw=read('qbsess:'+studyContextKey);
      if(raw){const parsed=JSON.parse(raw);if(parsed&&typeof parsed==='object')studyAnswers=parsed;}
    }catch{}
  }
  function saveStudyAnswers(){
    if(!studyContextKey)return;
    try{
      const entries=Object.entries(studyAnswers).slice(-600);
      save('qbsess:'+studyContextKey,JSON.stringify(Object.fromEntries(entries)));
    }catch{}
  }
  function getResumeIndex(ids,key){
    if(!ids||!ids.length||!key)return 0;
    const saved=Number(read('qbpos:'+key)||0);
    if(!saved)return 0;
    const idx=ids.indexOf(saved);
    return idx>=0?idx:0;
  }

  async function quizAt(i){
    if(i<0||i>=qids.length)return;
    const rev=++serial,box=$('quiz'),id=qids[i];
    const q=await api('/api/banks/item/'+id);
    if(rev!==serial)return;
    pos=i;
    save('bankpos:'+q.bank,String(id));
    if(studyContextKey)save('qbpos:'+studyContextKey,String(id));

    const header=node('div','','qz-header');
    const topRow=node('div','','qz-top-row');
    const counter=node('span',tr('سؤال ','Question ')+(i+1)+' '+tr('من','of')+' '+qids.length,'qz-counter');
    const pct=Math.round(((i+1)/Math.max(1,qids.length))*100);
    const pctEl=node('span',pct+'%','qz-pct');
    topRow.append(counter,pctEl);
    const prog=node('div','','qz-progress');
    const fill=node('div','','qz-progress-fill');
    fill.style.width=pct+'%';
    prog.append(fill);

    // Live session score & accuracy bar
    const scoreBar=node('div','','qz-score-bar');
    const renderScoreBar=()=>{
      let rightC=0,wrongC=0;
      for(const qid of qids){
        const st=studyAnswers[String(qid)];
        if(st===1)rightC++;
        else if(st===0)wrongC++;
      }
      const totAns=rightC+wrongC;
      const acc=totAns?Math.round((rightC/totAns)*100):0;
      scoreBar.replaceChildren();
      scoreBar.append(
        node('span',tr('✓ صحيح: ','✓ Right: ')+rightC,'qz-stat qz-stat-right'),
        node('span',tr('✕ خطأ: ','✕ Wrong: ')+wrongC,'qz-stat qz-stat-wrong'),
      );
      if(totAns){
        scoreBar.append(node('span',tr('الدقة: ','Accuracy: ')+acc+'%','qz-stat qz-stat-acc'));
      }
      if(i>0||totAns>0){
        const rst=node('button',tr('↺ من البداية','↺ Restart'),'secondary qz-restart-btn');
        rst.type='button';
        rst.onclick=run(async()=>{
          if(totAns>0&&!window.confirm(tr('البدء من السؤال الأول وتصفير نتيجة هذه الجلسة؟','Restart from Question 1 and reset this session score?')))return;
          studyAnswers={};
          saveStudyAnswers();
          if(studyContextKey)save('qbpos:'+studyContextKey,String(qids[0]||''));
          await quizAt(0);
        });
        scoreBar.append(rst);
      }
    };
    renderScoreBar();

    // Quick Question Navigator strip + Jump to Q#
    const navWrap=node('div','','qz-nav-wrap');
    const navStrip=node('div','','qz-nav-strip');
    const totalQ=qids.length;
    let indices=[];
    if(totalQ<=50){
      for(let k=0;k<totalQ;k++)indices.push(k);
    }else{
      const startW=Math.max(0,i-14),endW=Math.min(totalQ-1,i+14);
      const set=new Set([0,totalQ-1]);
      for(let k=startW;k<=endW;k++)set.add(k);
      indices=Array.from(set).sort((a,b)=>a-b);
    }
    const dotByIdx=new Map();
    let prevIdx=-1;
    for(const k of indices){
      if(prevIdx>=0&&k-prevIdx>1){
        navStrip.append(node('span','…','qz-nav-ellipsis'));
      }
      const qidK=String(qids[k]);
      const st=studyAnswers[qidK];
      let cls='qz-nav-dot';
      if(k===i)cls+=' current';
      if(st===1)cls+=' right';
      else if(st===0)cls+=' wrong';
      const dot=node('button',String(k+1),cls);
      dot.type='button';
      dot.setAttribute('aria-label',tr('سؤال ','Question ')+(k+1));
      dot.onclick=run(async()=>{await quizAt(k);$('quiz').scrollIntoView({behavior:'smooth',block:'start'})});
      dotByIdx.set(k,dot);
      navStrip.append(dot);
      prevIdx=k;
    }
    navWrap.append(navStrip);
    if(totalQ>10){
      const jForm=node('form','','qz-jump-form');
      const jIn=document.createElement('input');
      jIn.type='number';jIn.min='1';jIn.max=String(totalQ);
      jIn.placeholder=tr('انتقل لرقم #','Go to #');
      jIn.className='qz-jump-input';
      jIn.setAttribute('aria-label',tr('الانتقال إلى رقم السؤال','Jump to question number'));
      const jBtn=node('button',tr('انتقال','Go'),'secondary qz-jump-btn');
      jBtn.type='submit';
      jForm.onsubmit=run(async(ev)=>{
        ev.preventDefault();
        const n=parseInt(jIn.value,10);
        if(!Number.isFinite(n)||n<1||n>totalQ)return;
        await quizAt(n-1);
        $('quiz').scrollIntoView({behavior:'smooth',block:'start'});
      });
      jForm.append(jIn,jBtn);
      navWrap.append(jForm);
    }

    const chips=node('div','','qz-meta-chips');
    const chapOrSys=q.chapter||q.system_name||q.subject;
    if(chapOrSys)chips.append(node('span',chapOrSys,'qz-chip qz-chip-accent'));
    if(q.exam_year){
      const sLbl=q.exam_session==='session1'?tr(' · الدورة الأولى',' · Session 1'):(q.exam_session==='session2'?tr(' · الدورة الثانية',' · Session 2'):(q.exam_session?' · '+q.exam_session:''));
      chips.append(node('span',String(q.exam_year)+sLbl,'qz-chip'));
    }
    if(q.bank)chips.append(node('span',q.bank,'qz-chip qz-chip-muted'));
    header.append(topRow,prog,scoreBar,navWrap,chips);

    const stemCard=node('div','','qz-stem-card');
    const stem=node('h3',q.stem,'qz-stem');stem.dir='auto';
    stemCard.append(stem);

    const options=node('div','','qz-options'),feedback=node('div'),pager=node('div','','qz-pager');
    feedback.setAttribute('aria-live','polite');
    box.replaceChildren(header,stemCard,options,feedback,pager);

    // Auto-scroll current dot into view horizontally
    const curDot=dotByIdx.get(i);
    if(curDot&&curDot.scrollIntoView){
      try{curDot.scrollIntoView({behavior:'auto',inline:'center',block:'nearest'});}catch{}
    }

    if(q.scan_count){
      const details=node('details','','qz-scan-box'),summary=node('summary',tr('عرض صفحة السؤال والرسوم','Source page and figures'));
      const img=node('img'),nav=node('div','','pair'),prev=node('button','−','secondary'),next=node('button','+','secondary'),label=node('span');
      img.style.cssText='width:100%;display:block;margin:10px 0;cursor:zoom-in;border-radius:8px';
      const wrap=node('div');wrap.style.overflow='auto';wrap.append(img);
      img.onclick=()=>img.style.width=img.style.width==='100%'?'210%':'100%';
      let pg=q.figure||q.page;
      function show(n){pg=n;label.textContent='PDF '+n;prev.disabled=n<=1;next.disabled=n>=q.scan_count;img.src='/api/banks/scan/'+id+'/'+n;img.alt='PDF '+n}
      prev.onclick=()=>show(pg-1);next.onclick=()=>show(pg+1);
      nav.append(prev,next);details.append(summary,label,wrap,nav);
      for(const n of [q.page,q.figure].filter(Boolean)){const b=node('button','PDF '+n,'secondary');b.onclick=()=>show(n);details.append(b)}
      details.ontoggle=()=>{if(details.open&&!img.src)show(pg)};
      details.open=!!q.figure||q.review||q.number>100;
      box.insertBefore(details,options);
    }

    q.choices.forEach((opt,j)=>{
      const row=node('div','','qz-choice-row');
      const btn=node('button','','secondary option qz-choice');
      btn.type='button';
      btn.dir=/^[\u0600-\u06ff]/.test(opt)?'rtl':'ltr';
      const letter=node('span',String.fromCharCode(65+j),'qz-letter');
      const txt=node('span',opt,'qz-choice-text');
      btn.append(letter,txt);
      btn.oncontextmenu=(ev)=>{ev.preventDefault();if(!btn.disabled)btn.classList.toggle('eliminated');};

      const elim=node('button','✕','secondary qz-elim-btn');
      elim.type='button';
      elim.title=tr('شطب / استبعاد الخيار','Strike out / eliminate choice');
      elim.setAttribute('aria-label',elim.title);
      elim.onclick=(ev)=>{
        ev.stopPropagation();
        if(btn.disabled)return;
        btn.classList.toggle('eliminated');
        elim.classList.toggle('active',btn.classList.contains('eliminated'));
      };

      btn.onclick=run(async()=>{
        const choiceBtns=Array.from(options.querySelectorAll('.qz-choice'));
        const elimBtns=Array.from(options.querySelectorAll('.qz-elim-btn'));
        choiceBtns.forEach(b=>b.disabled=true);
        elimBtns.forEach(b=>b.disabled=true);
        try{
          const a=await api('/api/banks/item/'+id,'POST',{index:j});
          if(a.correct<0){
            btn.classList.add('selected');
            feedback.className='qz-feedback is-neutral';
            const nt=node('p',a.note||tr('لا يوجد مفتاح واضح لهذا السؤال. لم يُحتسب اختيارك صح أو خطأ.','No clear key. This question is ungraded.'),'qz-feedback-body');
            nt.dir='auto';
            feedback.replaceChildren(node('strong',tr('اخترت ','Selected ')+String.fromCharCode(65+j),'qz-feedback-title'),nt);
            feedback.scrollIntoView({block:'nearest'});return;
          }
          choiceBtns[a.correct].classList.remove('secondary','eliminated');
          choiceBtns[a.correct].classList.add('correct');
          if(!a.right){btn.classList.remove('secondary','eliminated');btn.classList.add('wrong');}
          studyAnswers[String(id)]=a.right?1:0;
          saveStudyAnswers();
          renderScoreBar();
          if(curDot){
            curDot.classList.remove('right','wrong');
            curDot.classList.add(a.right?'right':'wrong');
          }
          const verdict=a.right
            ? tr('✓ إجابة صحيحة','✓ Correct')+' · '+String.fromCharCode(65+a.correct)
            : tr('✕ إجابة غير صحيحة','✕ Incorrect')+' · '+tr('الصحيح: ','Correct: ')+String.fromCharCode(65+a.correct);
          const note=node('p',a.note||tr('لا يوجد توضيح مرفق بهذا السؤال حالياً.','No explanation stored for this question.'),'qz-feedback-body');
          note.dir='auto';
          feedback.className='qz-feedback '+(a.right?'is-right':'is-wrong');
          feedback.replaceChildren(
            node('strong',verdict,'qz-feedback-title'),
            node('div',tr('الشرح والملاحظة:','Explanation:'),'qz-feedback-label'),
            note,
          );
          feedback.scrollIntoView({block:'nearest'});
        }catch(e){
          choiceBtns.forEach(b=>b.disabled=false);
          elimBtns.forEach(b=>b.disabled=false);
          throw e;
        }
      });
      row.append(btn,elim);
      options.append(row);
    });

    for(const [step,label] of [[-1,tr('← السابق','← Previous')],[1,tr('التالي →','Next →')]]){
      const b=node('button',label,step<0?'secondary':'');b.type='button';b.disabled=i+step<0||i+step>=qids.length;
      b.onclick=run(async()=>{await quizAt(i+step);$('quiz').scrollIntoView({behavior:'smooth',block:'start'})});pager.append(b);
    }

    const actions=node('div','','qz-footer-actions');
    const fbBtn=node('button',tr('✏ اقتراح تصحيح','✏ Suggest Edit'),'secondary qz-action-btn');
    fbBtn.type='button';
    fbBtn.onclick=()=>window.MedRefV1?.openQuestionFeedback?.(q);
    actions.append(fbBtn);
    if(meUser?.admin){
      const admBtn=node('button',tr('🛠 تعديل السؤال (أدمن)','🛠 Edit (Admin)'),'secondary qz-action-btn');
      admBtn.type='button';
      admBtn.onclick=()=>window.MedRefV1?.openAdminEditQuestion?.(q);
      actions.append(admBtn);
    }
    box.append(actions);
  }
  let prepared=null,opened='',groups=[];
  $('readyTab').onclick=()=>tab('readyPanel');
  $('readyFile').onchange=run(async()=>{
    prepared=null;opened='';
    const file=$('readyFile').files[0],panel=$('readySummary');
    $('confirmBank').classList.add('hidden');$('openBank').classList.add('hidden');panel.replaceChildren();
    if(!file)return;
    if(file.size>44*1024*1024)throw Error(tr('الحد 44 ميجابايت','Maximum 44 MB'));
    let data;
    try{data=JSON.parse(await file.text())}catch{throw Error(tr('اختر ملف JSON صالحًا','Invalid JSON'))}
    panel.textContent=text[lang].working;
    let r;
    const preview=data.pages?{...data,pages:{},page_count:Object.keys(data.pages).length}:data;
    try{r=await api('/api/banks/ready','POST',preview)}catch(err){panel.textContent='';throw err}
    if(file!==$('readyFile').files[0])return;
    prepared=data;opened=r.bank;
    const card=node('div','','box');
    card.append(node('strong',r.bank),node('p',tr('عدد الأسئلة ','Questions ')+r.total+' · '+tr('التخصصات ','Specialties ')+r.subjects),
      node('p',tr('جديد ','New ')+r.added+' · '+tr('مكرر ','Duplicates ')+r.skipped+' · '+tr('مع ملاحظات ','With notes ')+r.notes),
      node('p',tr('بدون تصحيح تلقائي ','Unscored ')+r.ungraded),node('small',tr('معاينة أول سؤال','First question')),node('p',r.sample));
    panel.replaceChildren(card);
    $(r.added?'confirmBank':'openBank').classList.remove('hidden')
  });
  bind('confirmBank',async()=>{
    if(!prepared)return;
    $('readyFile').disabled=true;
    try{
      const r=await api('/api/banks/ready?save=1','POST',prepared);
      $('readySummary').textContent=tr('تم حفظ الأسئلة الجديدة · ','New questions saved · ')+r.added+' · '+r.bank;
      $('openBank').classList.remove('hidden');$('confirmBank').classList.add('hidden');prepared=null;$('readyFile').value='';
    }finally{$('readyFile').disabled=false}
  });
  $('openBank').onclick=run(()=>loadBanks(opened));
  function optionsFor(id,title,values){
    const el=$(id);el.replaceChildren(new Option(title,''));
    for(const x of new Set(values.filter(Boolean)))el.add(new Option(x,x));
    el.classList.toggle('hidden',el.options.length<2)
  }
  function fillTopics(){
    optionsFor('topicPicker',tr('كل المواضيع','All topics'),groups.filter(g=>!$('subjectPicker').value||g.subject===$('subjectPicker').value).map(g=>g.topic))
  }
  $('subjectPicker').onchange=run(()=>{fillTopics();return selectQuiz(0,true)});
  $('topicPicker').onchange=run(()=>selectQuiz(0,true));
  async function selectQuiz(target,filtering=false){
    const rev=++serial,name=$('bankList').value;$('quiz').replaceChildren();
    if(!name)return;
    if(!filtering){
      const rows=await api('/api/banks/subjects?bank='+encodeURIComponent(name));
      if(rev!==serial)return;
      groups=rows;optionsFor('subjectPicker',tr('كل التخصصات','All specialties'),groups.map(g=>g.subject));fillTopics()
    }
    const ids=await api('/api/banks/questions?'+new URLSearchParams({bank:name,subject:$('subjectPicker').value,topic:$('topicPicker').value}));
    if(rev!==serial)return;
    qids=ids;await quizAt(Math.max(0,ids.indexOf(target||Number(read('bankpos:'+name)))))
  }
  async function loadBanks(name='',target=0){
    tab('practice');const list=$('bankList'),wanted=name||list.value;
    const rows=await api('/api/banks');list.replaceChildren();
    for(const r of rows)list.add(new Option(r.bank+' · '+r.total,r.bank));
    if(!rows.length){$('quiz').textContent=tr('لا توجد أسئلة محفوظة. يضيف المدير الأسئلة من «إضافة بنك».','No saved questions. An admin can import a bank.');return}
    if(rows.some(r=>r.bank===wanted))list.value=wanted;
    await selectQuiz(target)
  }
  $('bankList').onchange=run(()=>selectQuiz());
  $('studyTab').onclick=run(()=>loadBanks());
  $('importTab').onclick=()=>tab('importing');
  $('matchTab').onclick=()=>tab('matching');
  $('needle').oninput=()=>$('bankResults').replaceChildren();
  bind('readShot',async()=>{
    const f=$('shot').files[0];if(!f||f.size>8*1024**2)throw Error(tr('اختر صورة حتى 8 ميجابايت','Choose an image up to 8 MB'));
    const data=new FormData();data.append('image',f);data.append('consent','yes');
    $('bankResults').replaceChildren();$('needle').value='';
    const res=await api('/api/banks/image','POST',data);
    $('needle').value=res.stem;$('bankResults').textContent=res.stem?tr('راجع النص ثم اضغط مطابقة الأسئلة.','Check the text before matching.'):tr('تعذّر استخراج السؤال.','No question found.')
  });
  bind('findBank',async()=>{
    const out=$('bankResults');out.replaceChildren();
    const hits=await api('/api/banks/match','POST',{stem:$('needle').value});
    if(!hits.length)out.textContent=tr('لا توجد مطابقة كافية في البنوك المحفوظة.','No close match in saved banks.');
    for(const h of hits){
      const card=node('div','','box'),stem=node('p',h.stem),open=node('button',tr('فتح السؤال','Open question'),'secondary');
      stem.dir='auto';open.onclick=run(()=>loadBanks(h.bank,h.id));
      card.append(node('b',h.bank+' · PDF '+h.page),node('p',h.exact?tr('تطابق نصّي بعد التنسيق','Normalized text match'):tr('تشابه نصّي ','Text similarity ')+h.score+'%'),stem,open);out.append(card)
    }
  });
  function clearEdits(){
    edits=[];$('reviewRows').replaceChildren();$('approve').classList.add('hidden');$('scanView').classList.add('hidden');$('scanView').removeAttribute('src')
  }
  function addEdit(row){
    const wrap=node('details'),head=node('summary','PDF '+row.page+' · '+String(row.stem||'').slice(0,85));
    wrap.append(head);
    function field(label,value,type='textarea'){
      const f=node(type);f.value=value;f.dir='auto';wrap.append(node('label',label),f);return f
    }
    const p=field(tr('صفحة PDF','PDF page'),row.page,'input');p.type='number';
    const stem=field(tr('السؤال','Question'),row.stem||'');
    const opts=field(tr('كل اختيار في سطر منفصل بالترتيب','One choice per line in order'),row.choices.map(s=>String(s).replace(/\s+/g,' ')).join('\n'));
    const key=node('select');key.add(new Option(tr('اختر المفتاح من البنك','Choose the bank key'),'-1'));
    Array.from('ABCDEFGH').forEach((l,i)=>key.add(new Option(l,i)));
    key.value=Number.isInteger(row.correct)?String(row.correct):'-1';
    wrap.append(node('label',tr('الإجابة حسب البنك','Bank key')),key);
    const note=field(tr('التوضيح الأصلي فقط أو اتركه فارغًا','Original explanation only or leave blank'),row.note||'');
    const label=node('label',tr(' اعتمد هذا السؤال',' Approve this item')),ck=node('input');ck.type='checkbox';label.prepend(ck);wrap.append(label);
    ck.onchange=()=>head.textContent=(ck.checked?'✓ ':'')+'PDF '+p.value+' · '+stem.value.slice(0,85);
    edits.push(()=>ck.checked?{page:Number(p.value),stem:stem.value,choices:opts.value.split('\n').map(s=>s.trim()).filter(Boolean),correct:Number(key.value||-1),note:note.value}:null);
    $('reviewRows').append(wrap);$('approve').classList.remove('hidden');return wrap
  }
  $('bankFile').onchange=()=>{
    const file=$('bankFile').files[0];if(file)$('bankName').value=file.name.replace(/\.pdf$/i,'');
    lastPage=0;$('pdfReady').textContent='';clearEdits()
  };
  bind('preparePDF',async()=>{
    const f=$('bankFile').files[0];if(!f||f.size>100*1024**2)throw Error(tr('اختر PDF حتى 100 ميجابايت','Select PDF up to 100 MB'));
    const data=new FormData();data.append('pdf',f);
    const res=await api('/api/banks/pdf','POST',data);lastPage=res.pages;clearEdits();
    $('pdfReady').textContent=tr('جاهز مؤقتًا لمدة ساعة. عدد الصفحات ','Prepared for one hour. Pages ')+lastPage;
    $('begin').max=lastPage;$('report').textContent=''
  });
  async function readPages(scan){
    if(!lastPage)throw Error(tr('حضّر الملف أولًا','Prepare PDF first'));
    if(edits.length&&!confirm(tr('تجاهل المسودة السابقة؟','Discard previous draft?')))return;
    const page=Number($('begin').value);
    const res=await api('/api/banks/read','POST',{page,scan});
    clearEdits();
    if(res.preview){$('scanView').src='data:image/jpeg;base64,'+res.preview;$('scanView').classList.remove('hidden')}
    res.items.forEach(addEdit);
    $('report').textContent='PDF '+page+'–'+res.end+' · '+tr('أسئلة مبدئية ','Draft questions ')+res.items.length+
      (res.items.length?tr(' · افتح كل سؤال وراجعه وحدد اعتماده. قد لا تُقرأ بعض الأسئلة.',' · Open, check and approve each item. Some may be missing.'):tr(' · جرّب خيار الصفحات المصوّرة أو الإدخال اليدوي.',' · Try scan or manual entry.'));
    if(res.end<lastPage)$('begin').value=res.end+1
  }
  bind('textRead',()=>readPages(false));bind('scanRead',()=>readPages(true));
  $('manualQ').onclick=()=>{addEdit({page:Number($('begin').value),choices:['',''],correct:-1}).open=true};
  bind('approve',async()=>{
    const items=edits.map(f=>f()).filter(Boolean),bank=$('bankName').value.trim();
    if(!items.length||!bank)throw Error(tr('اكتب اسم البنك واعتمد سؤالًا واحدًا على الأقل','Enter a bank name and approve at least one question'));
    if(items.length<edits.length&&!confirm(tr('سيتم استبعاد الأسئلة غير المحددة. متابعة؟','Discard unselected drafts?')))return;
    await api('/api/banks/save','POST',{items,bank});clearEdits();
    $('report').textContent=tr('تم الحفظ. اضغط تدرّب أو استخرج الدفعة التالية.','Saved. Practice or import another batch.')
  });

  let selectedClinicalFiles = [];
  function renderClinicalChips() {
    const box = $("clinicalFileChips");
    box.replaceChildren();
    selectedClinicalFiles.forEach((f, idx) => {
      const chip = document.createElement("span");
      chip.className = "file-chip";
      const label = document.createElement("span");
      label.textContent = f.name + " (" + Math.max(1, Math.round(f.size / 1024)) + " KB)";
      const rm = document.createElement("button");
      rm.type = "button";
      rm.setAttribute("aria-label", "Remove file");
      rm.textContent = "×";
      rm.onclick = () => {
        selectedClinicalFiles.splice(idx, 1);
        renderClinicalChips();
      };
      chip.append(label, rm);
      box.append(chip);
    });
  }
  $("clinicalFiles").onchange = () => {
    const incoming = Array.from($("clinicalFiles").files || []);
    for (const f of incoming) {
      if (selectedClinicalFiles.length >= 10) break;
      if (!selectedClinicalFiles.some((x) => x.name === f.name && x.size === f.size)) {
        selectedClinicalFiles.push(f);
      }
    }
    $("clinicalFiles").value = "";
    renderClinicalChips();
  };
  function renderClinicalReport(report) {
    const out = $("clinicalOutput");
    out.replaceChildren();
    if (!report) return;
    const ar = (report.lang || lang) === "ar";
    const card = document.createElement("div");
    card.className = "clinical-report";
    card.dir = ar ? "rtl" : "ltr";
    card.lang = ar ? "ar" : "en";

    const head = document.createElement("div");
    head.className = "report-head";
    const titleWrap = document.createElement("div");
    const badge = document.createElement("div");
    badge.className = "reviewLabel";
    badge.textContent = report.style === "labs"
      ? (ar ? "تفسير فحوصات وتقرير طبي" : "LAB INTERPRETATION & MEDICAL REPORT")
      : (ar ? "تقرير حالة جاهز للميتنج والبورد" : "BOARD / MORNING MEETING CASE REPORT");
    const h2 = document.createElement("h2");
    h2.className = "report-title";
    h2.textContent = report.title || (ar ? "تقرير طبي سريري" : "Clinical Case Report");
    titleWrap.append(badge, h2);

    const toolbar = document.createElement("div");
    toolbar.className = "report-toolbar";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.id = "copyClinicalReport";
    copyBtn.textContent = tr("نسخ التقرير للميتنج", "Copy report for meeting");
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(report.ready_report_text || report.answer || "");
        copyBtn.textContent = tr("تم النسخ ✓", "Copied ✓");
        setTimeout(() => { copyBtn.textContent = tr("نسخ التقرير للميتنج", "Copy report for meeting"); }, 2000);
      } catch {
        $("status").textContent = tr("تعذر النسخ التلقائي — يمكنك التحديد والنسخ يدوياً.", "Clipboard copy unavailable.");
      }
    };
    const printBtn = document.createElement("button");
    printBtn.type = "button";
    printBtn.id = "printClinicalReport";
    printBtn.className = "secondary";
    printBtn.textContent = tr("طباعة / حفظ PDF", "Print / Save PDF");
    printBtn.onclick = () => window.print();
    toolbar.append(copyBtn, printBtn);
    if (report.id) {
      const pptxBtn = document.createElement("a");
      pptxBtn.id = "exportCasePptx";
      pptxBtn.className = "download";
      pptxBtn.style.marginTop = "0";
      pptxBtn.style.padding = "8px 13px";
      pptxBtn.style.fontSize = "13px";
      pptxBtn.href = "/api/history/" + report.id + "/case-pptx";
      pptxBtn.textContent = tr("⬇ تحويل الحالة إلى PowerPoint للميتنج (.pptx)", "⬇ Export Case to Meeting .pptx");
      toolbar.append(pptxBtn);
    }
    head.append(titleWrap, toolbar);
    card.append(head);

    if (report.dosing_alerts?.length) {
      const dBox = document.createElement("div");
      dBox.className = "dosing-box";
      const dTitle = document.createElement("strong");
      dTitle.textContent = ar ? "⚠ تنبيهات السلامة الدوائية وتعديل الجرعات (كلى / كبد):" : "⚠ Renal & Hepatic Drug Safety Alerts:";
      const dUl = document.createElement("ul");
      dUl.style.margin = "0";
      dUl.style.paddingInlineStart = "18px";
      for (const al of report.dosing_alerts) {
        const li = document.createElement("li");
        li.textContent = (al.drug ? al.drug + ": " : "") + (ar ? al.message_ar : al.message_en);
        dUl.append(li);
      }
      dBox.append(dTitle, dUl);
      card.append(dBox);
    }

    if (report.problem_representation) {
      const prob = document.createElement("div");
      prob.className = "problem-box";
      const strong = document.createElement("strong");
      strong.textContent = ar ? "التلخيص السريري المركّز (Problem Representation): " : "Problem Representation: ";
      prob.append(strong, document.createTextNode(report.problem_representation));
      card.append(prob);
    }

    if (report.trends_table?.length) {
      const trSec = document.createElement("div");
      trSec.className = "clinical-sec";
      const h3 = document.createElement("h3");
      h3.textContent = ar ? "مقارنة الفحوصات التسلسلية (التغيّر عبر الزمن)" : "Serial Lab Trends Comparison";
      trSec.append(h3);
      const wrap = document.createElement("div");
      wrap.className = "lab-table-wrap";
      const tbl = document.createElement("table");
      tbl.className = "lab-table";
      const thead = document.createElement("thead");
      const htr = document.createElement("tr");
      for (const col of (ar ? ["الفحص", "السابق", "الحالي", "التغيّر", "الملاحظة السريرية"] : ["Test", "Previous", "Current", "Delta", "Clinical Alert"])) {
        const th = document.createElement("th");
        th.textContent = col;
        htr.append(th);
      }
      thead.append(htr);
      const tbody = document.createElement("tbody");
      for (const r of report.trends_table) {
        const trEl = document.createElement("tr");
        for (const val of [r.test, r.previous, r.current, r.delta, r.alert]) {
          const td = document.createElement("td");
          td.textContent = val || "—";
          trEl.append(td);
        }
        tbody.append(trEl);
      }
      tbl.append(thead, tbody);
      wrap.append(tbl);
      trSec.append(wrap);
      card.append(trSec);
    }

    if (report.abnormal_table?.length) {
      const abnSec = document.createElement("div");
      abnSec.className = "clinical-sec sec-abnormal";
      const h3 = document.createElement("h3");
      h3.textContent = ar ? "القيم غير الطبيعية والنتائج الحرجة" : "Abnormal & Critical Lab Findings";
      abnSec.append(h3);
      const wrap = document.createElement("div");
      wrap.className = "lab-table-wrap";
      const table = document.createElement("table");
      table.className = "lab-table";
      const thead = document.createElement("thead");
      const htr = document.createElement("tr");
      for (const col of (ar ? ["الفحص", "النتيجة", "المجال المرجعي", "الحالة", "التفسير المختصر"] : ["Test", "Result", "Reference", "Flag", "Brief Interpretation"])) {
        const th = document.createElement("th");
        th.textContent = col;
        htr.append(th);
      }
      thead.append(htr);
      const tbody = document.createElement("tbody");
      for (const row of report.abnormal_table) {
        const trEl = document.createElement("tr");
        const cTest = document.createElement("td");
        cTest.textContent = row.test || "";
        const cVal = document.createElement("td");
        cVal.dir = "ltr";
        const bVal = document.createElement("strong");
        bVal.textContent = row.value || "";
        cVal.append(bVal);
        const cRef = document.createElement("td");
        cRef.dir = "ltr";
        cRef.textContent = row.reference || "—";
        const cFlag = document.createElement("td");
        const pill = document.createElement("span");
        const flagLow = String(row.flag || "ABNORMAL").toLowerCase();
        pill.className = "flag-pill " + (flagLow.includes("crit") ? "flag-critical" : flagLow.includes("high") ? "flag-high" : flagLow.includes("low") ? "flag-low" : "flag-abnormal");
        pill.textContent = row.flag || "ABNORMAL";
        cFlag.append(pill);
        const cInterp = document.createElement("td");
        cInterp.textContent = row.interpretation || "";
        trEl.append(cTest, cVal, cRef, cFlag, cInterp);
        tbody.append(trEl);
      }
      table.append(thead, tbody);
      wrap.append(table);
      abnSec.append(wrap);
      card.append(abnSec);
    }

    for (const sec of report.sections || []) {
      if (!sec.items?.length) continue;
      const box = document.createElement("div");
      box.className = "clinical-sec" + (sec.key === "abnormal_labs" ? " sec-abnormal" : "");
      const h3 = document.createElement("h3");
      h3.textContent = sec.heading;
      const ul = document.createElement("ul");
      for (const itemText of sec.items) {
        const li = document.createElement("li");
        li.textContent = itemText;
        ul.append(li);
      }
      box.append(h3, ul);
      card.append(box);
    }

    if (report.extracted_files?.length) {
      const det = document.createElement("details");
      det.className = "source";
      det.style.marginTop = "16px";
      const sum = document.createElement("summary");
      sum.textContent = ar
        ? "مراجعة النص المستخرج من ملفات الفحوصات (" + report.extracted_files.length + " ملف)"
        : "Verify extracted text from uploaded investigation files (" + report.extracted_files.length + ")";
      det.append(sum);
      for (const f of report.extracted_files) {
        const titleEl = document.createElement("div");
        titleEl.className = "small";
        titleEl.style.marginTop = "8px";
        titleEl.style.fontWeight = "700";
        titleEl.textContent = f.filename + " · " + (f.file_type || "file").toUpperCase() + (f.ocr_pages ? " · OCR" : "");
        const pre = document.createElement("blockquote");
        pre.dir = "auto";
        pre.style.whiteSpace = "pre-wrap";
        pre.textContent = f.text || "";
        det.append(titleEl, pre);
      }
      card.append(det);
    }

    if (report.disclaimer) {
      const disc = document.createElement("div");
      disc.className = "warning";
      disc.style.marginTop = "16px";
      disc.textContent = report.disclaimer;
      card.append(disc);
    }
    out.append(card);
  }
  $("clinicalForm").onsubmit = run(async () => {
    const notes = $("clinicalNotes").value.trim();
    if (!notes && !selectedClinicalFiles.length) {
      throw Error(tr(
        "أدخل ملاحظات الهستوري والفحص السريري أو ارفع صورة/ملف فحوصات واحد على الأقل.",
        "Enter History/Examination notes or upload at least one investigation file."
      ));
    }
    const button = $("clinicalSubmit");
    button.disabled = true;
    $("status").textContent = selectedClinicalFiles.length
      ? tr("جاري قراءة صور الفحوصات بـ OCR وتنظيم التقرير السريري للميتنج...", "Extracting lab reports via OCR & generating Board-ready clinical report...")
      : tr("جاري تنظيم الهستوري والفحص السريري وإعداد تقرير الميتنج...", "Organizing History & Examination into a Board-ready presentation...");
    $("clinicalOutput").replaceChildren();
    try {
      const fd = new FormData();
      fd.append("notes", notes);
      fd.append("style", $("clinicalStyle").value);
      fd.append("lang", $("clinicalLang").value);
      if ($("clinicalTrends")?.checked) fd.append("compare_trends", "1");
      for (const f of selectedClinicalFiles) {
        fd.append("files", f);
      }
      const report = await api("/api/clinical-case", "POST", fd);
      renderClinicalReport(report);
      $("clinicalOutput").scrollIntoView({ behavior: "smooth", block: "start" });
      await loadHistory();
      $("status").textContent = "";
    } finally {
      button.disabled = false;
    }
  });
  $("clinicalReset").onclick = () => {
    $("clinicalNotes").value = "";
    $("clinicalFiles").value = "";
    selectedClinicalFiles = [];
    renderClinicalChips();
    $("clinicalOutput").replaceChildren();
    $("status").textContent = "";
    $("clinicalNotes").focus();
  };
  $("quickUpload").onclick = () => {
    openTool("refs");
    setTimeout(() => {
      $("uploadCard").scrollIntoView({ behavior: "smooth", block: "start" });
      $("file").focus();
    }, 40);
  };
  $("quickClinical").onclick = () => openTool("clinical");
  $("afterUploadClinical").onclick = () => openTool("clinical");
  $("quickAdminUsers").onclick = () => openTool("admin");

  $("brandHome").onclick = () => { if (meUser) openTool("home"); };
  $("brandHome").onkeydown = (e) => { if ((e.key === "Enter" || e.key === " ") && meUser) { e.preventDefault(); openTool("home"); } };

  const statusEl = $("status");
  if (statusEl && typeof MutationObserver !== "undefined") {
    const busyRe = /جارٍ|يعمل|جاري|Working|Generating|Comparing|Building|Importing|Moving|Running|Preparing|Searching/i;
    new MutationObserver(() => {
      const txt = (statusEl.textContent || "").trim();
      if (txt && busyRe.test(txt)) statusEl.setAttribute("data-busy", "1");
      else statusEl.removeAttribute("data-busy");
    }).observe(statusEl, { childList: true, characterData: true, subtree: true });
  }

  window.MedRefApp = {
    $,
    api,
    run,
    tr,
    getLang: () => lang,
    getBooks: () => books,
    getUser: () => meUser,
    getMe: () => meUser,
    getMode: () => mode,
    isToolLocked: (id) => Boolean(meUser && !meUser.is_pro && PRO_TOOLS.has(id)),
    openTool,
    loadBooks,
    loadUsers,
    loadBanks,
    tab,
    quizAt,
    setStudyContext,
    getResumeIndex,
    refreshCurrentQuiz: () => quizAt(pos),
    getCurrentQuizId: () => qids[pos],
    setQids: (ids) => { qids = ids; },
    getCsrf: () => csrf,
  };

  async function start() {
    const config = await api("/api/config");
    window.allowRegistration = !!config.allow_registration;
    window.aiProviders = config.ai_providers || [];
    if (window.allowRegistration) {
      $("authTabs").classList.remove("hidden");
      setAuthMode("login");
    }
    translate();
    const result = await api("/api/me");
    if (result.user) {
      meUser = result.user;
      $("output").value = lang;
      $("clinicalLang").value = lang;
      applyPlanUi();
      route();
      $("auth").classList.add("hidden");
      $("workspace").classList.remove("hidden");
      $("chatFab").classList.remove("hidden");
      $("bottomNav").classList.remove("hidden");
      document.body.classList.add("has-bottom-nav");
      if (result.user.admin) {
        $("readyTab").classList.remove("hidden");
        $("smartImportTab").classList.remove("hidden");
        $("moveBankTab").classList.remove("hidden");
        $("importTab").classList.remove("hidden");
        $("uploadShot").classList.remove("hidden");
        $("uploadScopeBox").classList.remove("hidden");
        $("quickAdminUsers").classList.remove("hidden");
        $("locate").classList.remove("hidden");
      }
      await Promise.all([loadBooks(), loadHistory()]);
      window.MedRefV1?.onReady?.();
    }
  }
  async function loadTrashBooks() {
    const box = $("trashDocs");
    if (!box) return;
    const rows = await api("/api/books/trash");
    box.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = tr("سلة المحذوفات فارغة.", "Trash bin is empty.");
      box.append(empty);
      return;
    }
    for (const b of rows) {
      const row = document.createElement("div");
      row.className = "doc-row";
      const info = document.createElement("div");
      const ttl = document.createElement("strong");
      ttl.textContent = b.title + " ";
      const meta = document.createElement("span");
      meta.className = "muted";
      meta.style.fontSize = "12px";
      meta.textContent = `(${b.scope === "public" ? tr("عام", "Public") : tr("خاص", "Private")} · ${b.pages}p)`;
      info.append(ttl, meta);
      const actions = document.createElement("div");
      actions.className = "doc-actions";
      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.textContent = tr("استعادة", "Restore");
      restoreBtn.onclick = run(async () => {
        await api(`/api/books/${b.id}/restore`, "POST", {});
        $("status").textContent = tr("تمت استعادة المرجع بنجاح: ", "Restored reference: ") + b.title;
        await Promise.all([loadBooks(), loadTrashBooks()]);
      });
      const purgeBtn = document.createElement("button");
      purgeBtn.type = "button";
      purgeBtn.className = "danger";
      purgeBtn.textContent = tr("حذف نهائي", "Purge");
      purgeBtn.onclick = run(async () => {
        if (!window.confirm(tr("هل تريد حذف هذا المرجع نهائياً؟ لا يمكن التراجع.", "Permanently delete this reference? This cannot be undone."))) return;
        await api(`/api/books/trash/${b.id}`, "DELETE");
        $("status").textContent = tr("تم الحذف النهائي للمرجع.", "Reference permanently deleted.");
        await loadTrashBooks();
      });
      actions.append(restoreBtn, purgeBtn);
      row.append(info, actions);
      box.append(row);
    }
  }
  if ($("refreshTrashBtn")) $("refreshTrashBtn").onclick = run(loadTrashBooks);
  if ($("trashDetails")) {
    $("trashDetails").ontoggle = () => {
      if ($("trashDetails").open) run(loadTrashBooks)();
    };
  }
  run(start)();
})();


// Phase 10: Admin Platform Control (Branding, Announcements, Plan Quotas, Feature Flags, Health & Audit Log)
(function initPhase10AdminControl() {
  const details = document.getElementById("adminPlatformDetails");
  if (!details) return;
  const $id = (x) => document.getElementById(x);
  async function loadPlatformAdmin() {
    try {
      const [cfgRes, ovRes, audRes] = await Promise.all([
        fetch("/api/admin/platform-config", { credentials: "same-origin" }),
        fetch("/api/admin/system-overview", { credentials: "same-origin" }),
        fetch("/api/admin/audit-log?limit=10", { credentials: "same-origin" }),
      ]);
      if (!cfgRes.ok) return;
      const cfg = await cfgRes.json();
      const b = cfg.branding || {};
      const p = cfg.plans || {};
      const ff = cfg.feature_flags || {};
      if ($id("cfgPlatformName")) $id("cfgPlatformName").value = b.platform_name || "MedReference AI";
      if ($id("cfgAnnAr")) $id("cfgAnnAr").value = b.announcement_ar || "";
      if ($id("cfgAnnEn")) $id("cfgAnnEn").value = b.announcement_en || "";
      if ($id("cfgAnnActive")) $id("cfgAnnActive").checked = !!b.announcement_active;
      if ($id("cfgFreeQuota")) $id("cfgFreeQuota").value = String(p.free_daily_quota || 5);
      if ($id("cfgProQuota")) $id("cfgProQuota").value = String(p.pro_daily_quota || 200);
      const fbox = $id("adminFeatureFlagsBox");
      if (fbox) {
        fbox.replaceChildren();
        Object.keys(ff).forEach((k) => {
          const lbl = document.createElement("label");
          lbl.className = "check-row";
          lbl.style.cssText = "margin:0;padding:4px 8px;border:1px solid var(--line);border-radius:8px;font-size:12px";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.dataset.flagKey = k;
          cb.checked = !!ff[k];
          const sp = document.createElement("span");
          sp.textContent = k;
          lbl.append(cb, sp);
          fbox.append(lbl);
        });
      }
      if (ovRes.ok && $id("adminSystemHealthBox")) {
        const ov = await ovRes.json();
        const h = ov.health || {};
        const inv = ov.inventory || {};
        const mod = ov.moderation || {};
        $id("adminSystemHealthBox").textContent =
          `RAM: ${h.rss_memory_mb || 0} MB · Users: ${inv.users_total || 0} (Pro ${inv.users_pro || 0}) · Books: ${inv.books_active || 0} (Trash ${inv.books_trashed || 0}) · QBank: ${inv.qbank_total || 0} · Pending Reports: ${mod.pending_feedback || 0}`;
      }
      if (audRes.ok && $id("adminAuditLogBox")) {
        const aud = await audRes.json();
        const abox = $id("adminAuditLogBox");
        abox.replaceChildren();
        (aud.events || []).slice(0, 6).forEach((ev) => {
          const d = document.createElement("div");
          d.className = "muted";
          d.textContent = `• ${ev.action} (${ev.target || "-"}) — ${ev.actor_email || "admin"}`;
          abox.append(d);
        });
      }
    } catch (_e) {}
  }
  details.addEventListener("toggle", () => { if (details.open) loadPlatformAdmin(); });
  const saveBtn = $id("savePlatformCfgBtn");
  if (saveBtn) {
    saveBtn.onclick = async () => {
      const flags = {};
      document.querySelectorAll("#adminFeatureFlagsBox input[data-flag-key]").forEach((el) => {
        flags[el.dataset.flagKey] = !!el.checked;
      });
      const csrf = window.csrfToken || "";
      const res = await fetch("/api/admin/platform-config", {
        method: "PATCH",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({
          branding: {
            platform_name: ($id("cfgPlatformName")?.value || "").trim(),
            announcement_ar: ($id("cfgAnnAr")?.value || "").trim(),
            announcement_en: ($id("cfgAnnEn")?.value || "").trim(),
            announcement_active: !!$id("cfgAnnActive")?.checked,
          },
          plans: {
            free_daily_quota: Number($id("cfgFreeQuota")?.value || 5),
            pro_daily_quota: Number($id("cfgProQuota")?.value || 200),
          },
          feature_flags: flags,
        }),
      });
      if (res.ok) loadPlatformAdmin();
    };
  }
  const bkBtn = $id("runFtsBackupBtn");
  if (bkBtn) {
    bkBtn.onclick = async () => {
      const csrf = window.csrfToken || "";
      await fetch("/api/admin/backup/fts-snapshot", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: "{}",
      });
      loadPlatformAdmin();
    };
  }
})();


// Phase 11: Instant Modern / Classic UI Switcher + Live Platform Branding & Announcements
(function initPhase11UiSwitcherAndBranding() {
  const root = document.documentElement;
  const btn = document.getElementById("uiStyleToggle");
  function getLang() {
    return (root.getAttribute("lang") || "ar").toLowerCase().startsWith("en") ? "en" : "ar";
  }
  function applyUiStyle(style) {
    const mode = style === "classic" ? "classic" : "modern";
    root.setAttribute("data-ui", mode);
    try { localStorage.setItem("medref_ui_style", mode); } catch (_e) {}
    if (btn) {
      const en = getLang() === "en";
      btn.textContent = mode === "modern" ? (en ? "Classic UI" : "كلاسيكي") : (en ? "Modern UI" : "حديث");
      btn.setAttribute("aria-pressed", mode === "classic" ? "true" : "false");
    }
  }
  let saved = "modern";
  try { saved = localStorage.getItem("medref_ui_style") || "modern"; } catch (_e) {}
  applyUiStyle(saved);
  if (btn) {
    btn.addEventListener("click", () => {
      const next = root.getAttribute("data-ui") === "classic" ? "modern" : "classic";
      applyUiStyle(next);
    });
  }
  const langBtn = document.getElementById("language");
  if (langBtn) {
    langBtn.addEventListener("click", () => setTimeout(() => applyUiStyle(root.getAttribute("data-ui") || "modern"), 30));
  }
  // Load public branding & active announcement banner (lightweight, non-blocking)
  fetch("/api/platform/config", { credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : null))
    .then((cfg) => {
      if (!cfg || !cfg.branding) return;
      const b = cfg.branding;
      const nameEl = document.getElementById("brandNameText");
      if (nameEl && b.platform_name) {
        nameEl.textContent = b.platform_name;
        document.title = b.platform_name;
      }
      const bar = document.getElementById("platformAnnouncementBar");
      if (bar && b.announcement_active) {
        const txt = getLang() === "en" ? (b.announcement_en || b.announcement_ar) : (b.announcement_ar || b.announcement_en);
        if (txt) {
          bar.textContent = txt;
          bar.classList.remove("hidden");
        }
      }
    })
    .catch(() => {});
})();
