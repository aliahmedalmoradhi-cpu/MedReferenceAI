"""Unified Admin Dashboard Engine for MedReference AI — Phase 10 ($0 Budget).

Provides server-side Admin-only control over:
1. Platform Branding (name, tagline, logo), Announcements, and Plan Limits (Free/Pro quotas & upload caps)
   without modifying code.
2. Dynamic Feature Flags to enable/disable platform tools without code edits.
3. Live System Health & Resource Monitoring (RSS memory, DB pool, Free Storage, FTS5 snapshots, AI Free Quota,
   Library/QBank/Encyclopedia inventory, and pending reports/feedback).
4. Immutable Security & Admin Audit Log (`admin_audit_log`) + on-demand compressed FTS5 backup snapshot trigger.
"""
from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import time
from typing import Any


DEFAULT_FEATURE_FLAGS: dict[str, bool] = {
    "clinical_cases": True,
    "lab_interpretation": True,
    "calculators": True,
    "abg_ecg": True,
    "osce": True,
    "clinical_notes": True,
    "pptx_generator": True,
    "summary_poster": True,
    "consensus_summary": True,
    "board_qbanks": True,
    "encyclopedias": True,
    "voice_dictation": True,
}

DEFAULT_BRANDING: dict[str, Any] = {
    "platform_name": "MedReference AI",
    "platform_tagline_ar": "منصة البحث الطبي الموثّق وإعداد البورد العربي وMRCP",
    "platform_tagline_en": "Evidence-Based Medical Reference & Arab Board / MRCP Platform",
    "logo_badge": "🩺",
    "announcement_active": False,
    "announcement_ar": "",
    "announcement_en": "",
}

DEFAULT_PLAN_CONFIG: dict[str, int] = {
    "free_daily_quota": 5,
    "pro_daily_quota": 200,
    "free_max_private_files": 2,
    "free_max_upload_mb": 10,
    "pro_max_upload_mb": 50,
}


def _read_setting_json(conn, key: str, defaults: dict[str, Any]) -> dict[str, Any]:
    out = dict(defaults)
    if conn is None:
        return out
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key=%s", (key,)).fetchone()
        if row and row["value"]:
            parsed = json.loads(str(row["value"]))
            if isinstance(parsed, dict):
                for k in defaults:
                    if k in parsed:
                        out[k] = parsed[k]
    except Exception:
        pass
    return out


def _write_setting_json(conn, key: str, value: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO app_settings(key,value) VALUES(%s,%s) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def get_feature_flags(conn=None) -> dict[str, bool]:
    raw = _read_setting_json(conn, "platform_feature_flags", DEFAULT_FEATURE_FLAGS)
    return {k: bool(raw.get(k, DEFAULT_FEATURE_FLAGS[k])) for k in DEFAULT_FEATURE_FLAGS}


def get_platform_branding(conn=None) -> dict[str, Any]:
    raw = _read_setting_json(conn, "platform_branding", DEFAULT_BRANDING)
    return {
        "platform_name": str(raw.get("platform_name") or DEFAULT_BRANDING["platform_name"])[:80],
        "platform_tagline_ar": str(raw.get("platform_tagline_ar") or DEFAULT_BRANDING["platform_tagline_ar"])[:180],
        "platform_tagline_en": str(raw.get("platform_tagline_en") or DEFAULT_BRANDING["platform_tagline_en"])[:180],
        "logo_badge": str(raw.get("logo_badge") or DEFAULT_BRANDING["logo_badge"])[:16],
        "announcement_active": bool(raw.get("announcement_active", False)),
        "announcement_ar": str(raw.get("announcement_ar") or "")[:300],
        "announcement_en": str(raw.get("announcement_en") or "")[:300],
    }


def get_plan_config(conn=None) -> dict[str, int]:
    raw = _read_setting_json(conn, "platform_plan_config", DEFAULT_PLAN_CONFIG)
    bounds = {
        "free_daily_quota": (1, 500),
        "pro_daily_quota": (10, 5000),
        "free_max_private_files": (1, 200),
        "free_max_upload_mb": (1, 100),
        "pro_max_upload_mb": (10, 200),
    }
    out: dict[str, int] = {}
    for k, (lo, hi) in bounds.items():
        try:
            v = int(raw.get(k, DEFAULT_PLAN_CONFIG[k]))
        except (ValueError, TypeError):
            v = DEFAULT_PLAN_CONFIG[k]
        out[k] = max(lo, min(hi, v))
    return out


def log_admin_audit(
    conn,
    *,
    actor_row: dict[str, Any] | None,
    action: str,
    target: str = "",
    details: dict[str, Any] | None = None,
    remote_addr: str = "",
) -> None:
    """Append an immutable security/admin audit record without storing raw IP or secrets."""
    if conn is None:
        return
    ip_hash = hashlib.sha256((remote_addr or "unknown").encode("utf-8")).hexdigest()[:16]
    try:
        conn.execute(
            """INSERT INTO admin_audit_log(actor_id, actor_email, action, target, details_json, ip_hash, created_at)
               VALUES(%s, %s, %s, %s, %s::jsonb, %s, %s)""",
            (
                int(actor_row["id"]) if actor_row and actor_row.get("id") else None,
                str(actor_row.get("email") or "")[:180] if actor_row else "system",
                str(action)[:80],
                str(target)[:160],
                json.dumps(details or {}, ensure_ascii=False)[:2000],
                ip_hash,
                int(time.time()),
            ),
        )
    except Exception:
        pass


def get_process_memory_mb() -> float:
    """Return current worker resident memory (RSS) in MB using stdlib resource (Linux: KB)."""
    try:
        rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return round(rss_kb / (1024 * 1024), 2)
        return round(rss_kb / 1024.0, 2)
    except Exception:
        return 0.0


def register_admin_dashboard_routes(
    app,
    *,
    db_fn,
    require_auth,
    get_json_object_fn,
    storage,
    external_fts,
    clinical_db,
    build_ai_status_fn,
) -> None:
    """Register unified Phase 10 Admin Dashboard routes (100% server-side admin-protected)."""
    from flask import jsonify, request

    @app.get("/api/platform/config")
    def public_platform_config():
        """Public read-only branding, active announcements, plan summary, and enabled feature flags (zero secrets)."""
        with db_fn() as conn:
            return jsonify(
                branding=get_platform_branding(conn),
                plans=get_plan_config(conn),
                feature_flags=get_feature_flags(conn),
            )

    @app.route("/api/admin/platform-config", methods=["GET", "PATCH"])
    @require_auth(admin=True)
    def admin_platform_config(user_row):
        """Admin-only control over platform branding, announcements, plan quotas, and feature flags."""
        with db_fn() as conn:
            if request.method == "PATCH":
                data = get_json_object_fn()
                changed: dict[str, Any] = {}
                if isinstance(data.get("branding"), dict):
                    cur_b = get_platform_branding(conn)
                    b_in = data["branding"]
                    for k in DEFAULT_BRANDING:
                        if k in b_in:
                            cur_b[k] = bool(b_in[k]) if k == "announcement_active" else str(b_in[k] or "").strip()[:300]
                    _write_setting_json(conn, "platform_branding", cur_b)
                    changed["branding"] = True
                if isinstance(data.get("plans"), dict):
                    cur_p = get_plan_config(conn)
                    p_in = data["plans"]
                    for k in DEFAULT_PLAN_CONFIG:
                        if k in p_in:
                            try:
                                cur_p[k] = int(p_in[k])
                            except (ValueError, TypeError):
                                return jsonify(error=f"Invalid plan numeric value for {k}"), 400
                    _write_setting_json(conn, "platform_plan_config", cur_p)
                    changed["plans"] = cur_p
                if isinstance(data.get("feature_flags"), dict):
                    cur_f = get_feature_flags(conn)
                    f_in = data["feature_flags"]
                    for k in DEFAULT_FEATURE_FLAGS:
                        if k in f_in:
                            cur_f[k] = bool(f_in[k])
                    _write_setting_json(conn, "platform_feature_flags", cur_f)
                    changed["feature_flags"] = cur_f
                if changed:
                    log_admin_audit(
                        conn,
                        actor_row=user_row,
                        action="update_platform_config",
                        target="platform_config",
                        details=changed,
                        remote_addr=request.remote_addr or "",
                    )
            return jsonify(
                branding=get_platform_branding(conn),
                plans=get_plan_config(conn),
                feature_flags=get_feature_flags(conn),
            )

    @app.get("/api/admin/system-overview")
    @require_auth(admin=True)
    def admin_system_overview(user_row):
        """Unified Admin health, memory, performance, storage, inventory, AI free quota, and backup overview."""
        ext_idx = external_fts() if callable(external_fts) else external_fts
        with db_fn() as conn:
            def _count(sql_q: str) -> int:
                try:
                    r = conn.execute(sql_q).fetchone()
                    return int((r or {}).get("n") or 0)
                except Exception:
                    return 0

            users_total = _count("SELECT count(*) AS n FROM users")
            users_pro = _count("SELECT count(*) AS n FROM users WHERE paid=1")
            users_disabled = _count("SELECT count(*) AS n FROM users WHERE COALESCE(disabled,0)=1")
            books_active = _count("SELECT count(*) AS n FROM books WHERE COALESCE(deleted_at,0)=0")
            books_trashed = _count("SELECT count(*) AS n FROM books WHERE COALESCE(deleted_at,0)>0")
            qbank_total = _count("SELECT count(*) AS n FROM bank_items")
            qbank_verified = _count("SELECT count(*) AS n FROM bank_items WHERE verification_status IN ('verified_by_reference','admin_verified')")
            pending_feedback = _count("SELECT count(*) AS n FROM question_feedback WHERE status='pending'")
            pending_upgrades = _count("SELECT count(*) AS n FROM upgrade_requests WHERE status='pending'")
            unread_support = _count("SELECT count(*) AS n FROM support_messages WHERE sender_role='user' AND is_read=0")
            chats_today = _count("SELECT count(*) AS n FROM chats WHERE created >= CURRENT_DATE")
            audit_total = _count("SELECT count(*) AS n FROM admin_audit_log")

            db_bytes = 0
            try:
                db_bytes = int((conn.execute("SELECT pg_database_size(current_database()) AS sz").fetchone() or {}).get("sz") or 0)
            except Exception:
                db_bytes = 0

            ai_status = build_ai_status_fn(conn)
            return jsonify(
                health={
                    "status": "ok",
                    "rss_memory_mb": get_process_memory_mb(),
                    "python_version": sys.version.split()[0],
                    "workers_configured": int(os.getenv("GUNICORN_WORKERS", "2")),
                    "threads_configured": int(os.getenv("GUNICORN_THREADS", "4")),
                },
                inventory={
                    "users_total": users_total,
                    "users_pro": users_pro,
                    "users_disabled": users_disabled,
                    "books_active": books_active,
                    "books_trashed": books_trashed,
                    "qbank_total": qbank_total,
                    "qbank_verified": qbank_verified,
                    "chats_today": chats_today,
                },
                moderation={
                    "pending_feedback": pending_feedback,
                    "pending_upgrades": pending_upgrades,
                    "unread_support": unread_support,
                    "audit_events": audit_total,
                },
                storage={
                    "db_size_bytes": db_bytes,
                    "db_free_limit_bytes": 500 * 1024 * 1024,
                    "db_usage_pct": round((db_bytes / (500 * 1024 * 1024)) * 100.0, 2) if db_bytes else 0.0,
                    "external": storage.capacity_details(),
                    "fts5_external": ext_idx.stats() if ext_idx is not None else {},
                    "fts5_encyclopedias": clinical_db.status() if clinical_db is not None else {},
                },
                ai_engine=ai_status,
                backup={
                    "destructive_restore_guard": True,
                    "backup_script": "scripts/backup_supabase_db.sh",
                    "restore_script": "scripts/restore_supabase_db.sh",
                    "external_fts_snapshot_supported": True,
                },
            )

    @app.get("/api/admin/audit-log")
    @require_auth(admin=True)
    def admin_audit_log_list(user_row):
        """Return recent security and administrative audit entries."""
        limit = max(1, min(200, int(request.args.get("limit") or 50)))
        with db_fn() as conn:
            rows = conn.execute(
                """SELECT id, actor_id, actor_email, action, target, details_json, ip_hash, created_at
                   FROM admin_audit_log ORDER BY id DESC LIMIT %s""",
                (limit,),
            ).fetchall()
        return jsonify(events=[dict(r) for r in rows], count=len(rows))

    @app.post("/api/admin/backup/fts-snapshot")
    @require_auth(admin=True)
    def admin_trigger_fts_snapshot(user_row):
        """On-demand compressed external FTS5 snapshot backup ($0) logged in admin_audit_log."""
        ext_idx = external_fts() if callable(external_fts) else external_fts
        if ext_idx is None or not ext_idx.enabled:
            return jsonify(ok=False, error="External FTS5 index is not enabled in this environment."), 400
        with db_fn() as conn:
            snap = ext_idx.save_compressed_snapshot(storage, pg_conn=conn)
            log_admin_audit(
                conn,
                actor_row=user_row,
                action="fts5_snapshot_backup",
                target="external_fts",
                details=snap,
                remote_addr=request.remote_addr or "",
            )
        return jsonify(ok=bool(snap.get("saved")), snapshot=snap)
