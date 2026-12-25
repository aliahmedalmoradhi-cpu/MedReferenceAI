---
title: MedReference AI
emoji: 🩺
colorFrom: blue
colorTo: green
sdk: docker
app_port: 8080
pinned: false
---

# MedReference AI

منصة بحث طبي موثّق مبنية بـ **Flask (Python)** و**PostgreSQL** و**Gemini API** مع دعم **Google Cloud Storage** والنشر على **Hugging Face Spaces** و**Google Cloud Run**.

## المزايا الرئيسية
1. **دعم جميع أنواع الملفات + OCR عبر Gemini:**
   - ملفات **PDF** (النصية والممسوحة ضوئياً عبر Gemini Vision OCR).
   - **الصور الطبية والتقارير** (`PNG`, `JPG`, `JPEG`, `WEBP`, `TIFF`, `BMP`).
   - مستندات **Word** (`.docx` — الفقرات والعناوين والجداول).
   - الملفات النصية (`.txt`, `.md`, `.csv`).
2. **تعدد المستخدمين والأدوار وعزل الملفات:**
   - دعم الأدوار في قاعدة البيانات: **طبيب (`doctor`)**، **باحث (`researcher`)**، و**مشرف (`admin`)**.
   - فصل **المكتبة الخاصة** لكل مستخدم (`scope='private'`) بعزل تام لا يراها أي مستخدم آخر عن **المكتبة الطبية العامة** (`scope='public'`) التي يديرها المشرفون.
   - واجهة وواجهات برمجية (`/api/admin/users`) لإدارة المستخدمين والأدوار.
3. **توثيق عالي الدقة (High-Accuracy RAG):**
   - التحقق الحرفي من الاقتباسات وتوثيق كل إجابة بـ **(اسم الملف + رقم الصفحة/المقطع)**.
   - إظهار **تنبيه صريح** (`grounded: false` / `warning`) عند عدم توفر معلومة مؤكدة مدعومة بدليل في المراجع المرفوعة.
4. **التخزين الدائم والنشر على Google Cloud:**
   - ربط **Google Cloud Storage** عبر المتغير `GCS_BUCKET` لحفظ الملفات الأصلية بشكل دائم، مع توافق كامل للخلف مع الملفات المخزّنة مسبقاً في PostgreSQL دون فقدان أي بيانات.
   - ملف [`Dockerfile`](Dockerfile) جاهز للنشر مباشرةً على **Google Cloud Run**.

## التشغيل المحلي
1. Python 3.11+؛ أنشئ بيئة افتراضية ثم:
   ```bash
   pip install -r requirements.txt
   ```
2. انسخ `.env.example` إلى `.env` واضبط `SECRET_KEY` و`DATABASE_URL` و`ADMIN_EMAIL` و`ADMIN_PASSWORD` و`GEMINI_API_KEY`.
3. شغّل التطبيق:
   ```bash
   python app.py
   ```
   أو عبر Gunicorn:
   ```bash
   gunicorn -w 1 --threads 4 --timeout 300 -b 0.0.0.0:8000 app:app
   ```

## النشر على Google Cloud Run + Google Cloud Storage
1. أنشئ Bucket في Google Cloud Storage واضبط المتغير `GCS_BUCKET=<bucket-name>` (واختيارياً `GCS_PREFIX=medref-uploads`) وامنح حساب الخدمة (Service Account) الخاص بـ Cloud Run صلاحية `roles/storage.objectAdmin` على هذا الـ Bucket.
2. ابنِ وانشر الصورة باستخدام `Dockerfile`:
   ```bash
   gcloud run deploy medreference-ai \
     --source . \
     --region us-central1 \
     --set-env-vars "GCS_BUCKET=<bucket-name>,AI_PROVIDER=gemini,COOKIE_SECURE=1"
   ```
   *(مرّر الأسرار مثل `SECRET_KEY` و`DATABASE_URL` و`GEMINI_API_KEY` و`ADMIN_PASSWORD` عبر Secret Manager).*

## الاختبارات
```bash
pytest -v
```

## تنبيهات طبية وأمنية
- المنصة للتعليم والبحث الطبي فقط وليست بديلاً عن التقييم السريري. لا تدخل بيانات تعريفية للمرضى.
- لا تضع المفاتيح السرية في المستودع.

