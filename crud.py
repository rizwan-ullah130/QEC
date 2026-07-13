"""
crud.py
=======
CRUD operations for the QEC Students Portal, backed by PostgreSQL.

HOW THIS IS WIRED INTO App.py
------------------------------
Rather than hunting down every single ".append()" / dict-mutation call
site scattered across a 5000+ line file (which would mean touching dozens
of unrelated pages/forms and risking regressions), this module exposes two
orchestrator functions that App.py calls exactly twice:

    crud.load_all_into_session_state()   -> called once per browser session,
                                             right after `database.init_db()`
    crud.sync_session_state_to_db()      -> called once at the very end of
                                             every script run (every rerun)

Because Streamlit reruns the whole script top-to-bottom on every
interaction, calling sync_session_state_to_db() at the bottom of the
script guarantees that ANY change made anywhere during that run (whichever
button/form triggered it) gets persisted — without changing the business
logic in each individual page/handler. Each table's sync function is
skipped if that collection's content hasn't changed since the last
successful sync (tracked via a cheap hash), so this does not hammer the
database on every rerun.

Individual get_*/add_*/update_*/delete_* functions are also provided below
for every module, in case you want to call the database directly from new
code instead of going through session_state.
"""

import hashlib
import json

from sqlalchemy import delete

import models
from database import get_session

# ============================================================
# Generic helpers
# ============================================================

def _hash_of(value):
    """Cheap content hash used to decide whether a session_state collection
    changed since the last sync, so we don't rewrite unchanged tables."""
    try:
        blob = json.dumps(value, sort_keys=True, default=str)
    except Exception:
        blob = str(value)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _replace_table(db, model, rows):
    """Simplest, safest sync strategy for a retrofit like this one: replace
    the table's contents with the current in-memory list on every sync.
    Fine for the data volumes involved here (a student council portal, not
    a high-traffic multi-tenant system). Wrapped in a transaction so a
    failure never leaves the table half-written."""
    db.execute(delete(model))
    if rows:
        db.bulk_save_objects(rows)


# ============================================================
# AUTH / USER ACCOUNTS
# ============================================================

def get_user_db():
    """Returns dict shaped exactly like the old st.session_state.user_db:
    { username: {"role":..., "status":..., "session":..., "password":...} }"""
    db = get_session()
    try:
        out = {}
        for u in db.query(models.UserAccount).all():
            out[u.username] = {
                "role": u.role, "status": u.status,
                "session": u.session_status, "password": u.password_hash,
            }
        return out
    finally:
        db.close()


def save_user_db(user_db_dict):
    db = get_session()
    try:
        rows = []
        for username, info in user_db_dict.items():
            rows.append(models.UserAccount(
                username=username,
                password_hash=info.get("password", ""),
                role=info.get("role", "Student"),
                status=info.get("status", "Active"),
                session_status=info.get("session", "⚪ Offline"),
            ))
        _replace_table(db, models.UserAccount, rows)
        db.commit()
    finally:
        db.close()


def get_generated_tokens():
    db = get_session()
    try:
        return [t.token for t in db.query(models.GeneratedToken).all()]
    finally:
        db.close()


def save_generated_tokens(tokens):
    db = get_session()
    try:
        rows = [models.GeneratedToken(token=t) for t in tokens]
        _replace_table(db, models.GeneratedToken, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# STUDENT RECORDS / PROFILES / PHOTOS
# ============================================================

def get_student_records():
    db = get_session()
    try:
        out = []
        for s in db.query(models.StudentRecord).all():
            out.append({
                "Username": s.username, "Roll No": s.roll_no, "Name": s.name,
                "Department": s.department, "Agency": s.agency,
                "Batch": s.batch, "Category": s.category,
                "Semester": s.semester, "Phone": s.phone, "Email": s.email,
            })
        return out
    finally:
        db.close()


def save_student_records(records):
    db = get_session()
    try:
        rows = [models.StudentRecord(
            username=r.get("Username"), roll_no=r.get("Roll No"), name=r.get("Name"),
            department=r.get("Department"), agency=r.get("Agency"),
            batch=r.get("Batch"), category=r.get("Category"),
            semester=r.get("Semester"), phone=r.get("Phone"), email=r.get("Email"),
        ) for r in records]
        _replace_table(db, models.StudentRecord, rows)
        db.commit()
    finally:
        db.close()


_PROFILE_FIELD_MAP = [
    ("Name", "name"), ("Department", "department"), ("Batch", "batch"),
    ("Semester", "semester"), ("Email", "email"), ("Phone", "phone"),
    ("Agency", "agency"), ("CGPA", "cgpa"), ("Gender", "gender"),
    ("Father_Name", "father_name"), ("CNIC", "cnic"),
    ("Date_of_Birth", "date_of_birth"), ("Address", "address"),
    ("Blood_Group", "blood_group"), ("Emergency_Contact", "emergency_contact"),
    ("LinkedIn", "linkedin"), ("Skills", "skills"),
    ("Registration_Date", "registration_date"),
]


def get_student_profiles():
    db = get_session()
    try:
        out = {}
        for p in db.query(models.StudentProfile).all():
            profile = {"Roll No": p.roll_no}
            for dict_key, col in _PROFILE_FIELD_MAP:
                profile[dict_key] = getattr(p, col)
            out[p.roll_no] = profile
        return out
    finally:
        db.close()


def save_student_profiles(profiles_dict):
    db = get_session()
    try:
        rows = []
        for roll_no, profile in profiles_dict.items():
            kwargs = {"roll_no": roll_no}
            for dict_key, col in _PROFILE_FIELD_MAP:
                kwargs[col] = profile.get(dict_key)
            rows.append(models.StudentProfile(**kwargs))
        _replace_table(db, models.StudentProfile, rows)
        db.commit()
    finally:
        db.close()


def get_student_photos():
    db = get_session()
    try:
        return {p.roll_no: p.photo_data for p in db.query(models.StudentPhoto).all()}
    finally:
        db.close()


def save_student_photos(photos_dict):
    db = get_session()
    try:
        rows = [models.StudentPhoto(roll_no=roll, photo_data=data) for roll, data in photos_dict.items()]
        _replace_table(db, models.StudentPhoto, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# MONTHLY FUNDS / LEDGER / CLEARANCE / DUES / SETTINGS
# ============================================================

def get_funds_db():
    db = get_session()
    try:
        return [{"Month": f.month, "Collected": f.collected, "Expenses": f.expenses, "Balance": f.balance}
                for f in db.query(models.FundsMonthlySummary).all()]
    finally:
        db.close()


def save_funds_db(funds_list):
    db = get_session()
    try:
        rows = [models.FundsMonthlySummary(
            month=f.get("Month"), collected=f.get("Collected", 0),
            expenses=f.get("Expenses", 0), balance=f.get("Balance", 0),
        ) for f in funds_list]
        _replace_table(db, models.FundsMonthlySummary, rows)
        db.commit()
    finally:
        db.close()


def get_fund_ledger():
    db = get_session()
    try:
        return [e.data for e in db.query(models.FundLedgerEntry).all()]
    finally:
        db.close()


def save_fund_ledger(ledger_list):
    db = get_session()
    try:
        rows = [models.FundLedgerEntry(id=e.get("id") or e.get("Transaction ID") or str(i), data=e)
                for i, e in enumerate(ledger_list)]
        _replace_table(db, models.FundLedgerEntry, rows)
        db.commit()
    finally:
        db.close()


def get_student_fund_clearance():
    db = get_session()
    try:
        return {c.roll_no: {"status": c.status, "proof_image": c.proof_image, "date": c.date, "note": c.note}
                for c in db.query(models.StudentFundClearance).all()}
    finally:
        db.close()


def save_student_fund_clearance(clearance_dict):
    db = get_session()
    try:
        rows = [models.StudentFundClearance(
            roll_no=roll, status=info.get("status"), proof_image=info.get("proof_image"),
            date=info.get("date"), note=info.get("note"),
        ) for roll, info in clearance_dict.items()]
        _replace_table(db, models.StudentFundClearance, rows)
        db.commit()
    finally:
        db.close()


def get_monthly_dues_ledger():
    db = get_session()
    try:
        return [{"id": d.id, "roll_no": d.roll_no, "name": d.name,
                  "department": d.department, "semester": d.semester, "batch": d.batch,
                  "month": d.month, "amount": d.amount, "status": d.status, "method": d.method,
                  "date": d.date, "mobile": d.mobile}
                for d in db.query(models.MonthlyDueEntry).all()]
    finally:
        db.close()


def save_monthly_dues_ledger(dues_list):
    db = get_session()
    try:
        rows = [models.MonthlyDueEntry(
            id=d.get("id"), roll_no=d.get("roll_no"), name=d.get("name"),
            department=d.get("department"), semester=d.get("semester"), batch=d.get("batch"),
            month=d.get("month"), amount=d.get("amount", 0), status=d.get("status"), method=d.get("method"),
            date=d.get("date"), mobile=d.get("mobile"),
        ) for d in dues_list]
        _replace_table(db, models.MonthlyDueEntry, rows)
        db.commit()
    finally:
        db.close()


def get_setting(key, default=None):
    db = get_session()
    try:
        row = db.query(models.KeyValueSetting).filter_by(key=key).first()
        return row.value if row else default
    finally:
        db.close()


def save_setting(key, value):
    db = get_session()
    try:
        row = db.query(models.KeyValueSetting).filter_by(key=key).first()
        if row:
            row.value = value
        else:
            db.add(models.KeyValueSetting(key=key, value=value))
        db.commit()
    finally:
        db.close()


# ============================================================
# NOTIFICATIONS (fund / event / culture)
# ============================================================

def get_notifications(category):
    db = get_session()
    try:
        rows = (db.query(models.Notification)
                .filter_by(category=category)
                .order_by(models.Notification.id.desc())
                .all())
        return [{"message": r.message, "timestamp": r.timestamp} for r in rows]
    finally:
        db.close()


def save_notifications(category, notifications_list):
    db = get_session()
    try:
        db.execute(delete(models.Notification).where(models.Notification.category == category))
        rows = [models.Notification(category=category, message=n.get("message"), timestamp=n.get("timestamp"))
                for n in notifications_list]
        if rows:
            db.bulk_save_objects(rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# EVENTS MANAGEMENT
# ============================================================

def get_events_db():
    db = get_session()
    try:
        return [e.data for e in db.query(models.Event).all()]
    finally:
        db.close()


def save_events_db(events_list):
    db = get_session()
    try:
        rows = [models.Event(id=e.get("id") or e.get("event_id"), title=e.get("title"),
                              date=e.get("date"), data=e) for e in events_list]
        _replace_table(db, models.Event, rows)
        db.commit()
    finally:
        db.close()


def _generic_json_list_get(model):
    db = get_session()
    try:
        return [r.data for r in db.query(model).all()]
    finally:
        db.close()


def _generic_json_list_save(model, items):
    db = get_session()
    try:
        rows = [model(data=item) for item in items]
        _replace_table(db, model, rows)
        db.commit()
    finally:
        db.close()


def get_event_banners():
    return _generic_json_list_get(models.EventBanner)


def save_event_banners(items):
    _generic_json_list_save(models.EventBanner, items)


def get_event_announcements():
    return _generic_json_list_get(models.EventAnnouncement)


def save_event_announcements(items):
    _generic_json_list_save(models.EventAnnouncement, items)


def get_event_registrations():
    """Returns dict shaped like session_state: {event_id: [participant, ...]}"""
    db = get_session()
    try:
        out = {}
        for r in db.query(models.EventRegistration).all():
            out.setdefault(r.event_id, []).append(r.data)
        return out
    finally:
        db.close()


def save_event_registrations(registrations_dict):
    db = get_session()
    try:
        rows = []
        for event_id, participants in registrations_dict.items():
            for p in participants:
                rows.append(models.EventRegistration(event_id=event_id, data=p))
        _replace_table(db, models.EventRegistration, rows)
        db.commit()
    finally:
        db.close()


def get_event_feedback():
    db = get_session()
    try:
        out = {}
        for r in db.query(models.EventFeedback).all():
            out.setdefault(r.event_id, []).append(r.data)
        return out
    finally:
        db.close()


def save_event_feedback(feedback_dict):
    db = get_session()
    try:
        rows = []
        for event_id, items in feedback_dict.items():
            for f in items:
                rows.append(models.EventFeedback(event_id=event_id, data=f))
        _replace_table(db, models.EventFeedback, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# CULTURE & SPORTS MANAGEMENT
# ============================================================

def get_culture_activities():
    db = get_session()
    try:
        return [a.data for a in db.query(models.CultureActivity).all()]
    finally:
        db.close()


def save_culture_activities(items):
    db = get_session()
    try:
        rows = [models.CultureActivity(id=a.get("id"), name=a.get("name"), date=a.get("date"), data=a)
                for a in items]
        _replace_table(db, models.CultureActivity, rows)
        db.commit()
    finally:
        db.close()


def get_culture_banners():
    return _generic_json_list_get(models.CultureBanner)


def save_culture_banners(items):
    _generic_json_list_save(models.CultureBanner, items)


def get_culture_announcements():
    return _generic_json_list_get(models.CultureAnnouncement)


def save_culture_announcements(items):
    _generic_json_list_save(models.CultureAnnouncement, items)


def get_culture_registrations():
    db = get_session()
    try:
        out = {}
        for r in db.query(models.CultureRegistration).all():
            out.setdefault(r.activity_id, []).append(r.data)
        return out
    finally:
        db.close()


def save_culture_registrations(registrations_dict):
    db = get_session()
    try:
        rows = []
        for activity_id, participants in registrations_dict.items():
            for p in participants:
                rows.append(models.CultureRegistration(activity_id=activity_id, data=p))
        _replace_table(db, models.CultureRegistration, rows)
        db.commit()
    finally:
        db.close()


def get_culture_teams():
    db = get_session()
    try:
        return [t.data for t in db.query(models.CultureTeam).all()]
    finally:
        db.close()


def save_culture_teams(items):
    db = get_session()
    try:
        rows = [models.CultureTeam(id=t.get("id"), data=t) for t in items]
        _replace_table(db, models.CultureTeam, rows)
        db.commit()
    finally:
        db.close()


def get_culture_matches():
    db = get_session()
    try:
        return [m.data for m in db.query(models.CultureMatch).all()]
    finally:
        db.close()


def save_culture_matches(items):
    db = get_session()
    try:
        rows = [models.CultureMatch(id=m.get("id"), data=m) for m in items]
        _replace_table(db, models.CultureMatch, rows)
        db.commit()
    finally:
        db.close()


def get_culture_judging():
    db = get_session()
    try:
        out = {}
        for r in db.query(models.CultureJudging).all():
            out.setdefault(r.activity_id, []).append(r.data)
        return out
    finally:
        db.close()


def save_culture_judging(judging_dict):
    db = get_session()
    try:
        rows = []
        for activity_id, entries in judging_dict.items():
            for e in entries:
                rows.append(models.CultureJudging(activity_id=activity_id, data=e))
        _replace_table(db, models.CultureJudging, rows)
        db.commit()
    finally:
        db.close()


def get_national_culture_days():
    db = get_session()
    try:
        return [{"name": d.name, "month": d.month, "day": d.day}
                for d in db.query(models.NationalCultureDay).all()]
    finally:
        db.close()


def save_national_culture_days(items):
    db = get_session()
    try:
        rows = [models.NationalCultureDay(name=d.get("name"), month=d.get("month"), day=d.get("day"))
                for d in items]
        _replace_table(db, models.NationalCultureDay, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# ADMIN: AUDIT LOGS / BACKUP HISTORY
# ============================================================

def get_audit_logs():
    db = get_session()
    try:
        rows = db.query(models.AuditLog).order_by(models.AuditLog.id.desc()).all()
        return [{"date": r.date, "time": r.time, "user": r.user, "action": r.action,
                 "ip": r.ip, "status": r.status} for r in rows]
    finally:
        db.close()


def save_audit_logs(logs_list):
    db = get_session()
    try:
        rows = [models.AuditLog(date=l.get("date"), time=l.get("time"), user=l.get("user"),
                                 action=l.get("action"), ip=l.get("ip"), status=l.get("status"))
                for l in logs_list]
        _replace_table(db, models.AuditLog, rows)
        db.commit()
    finally:
        db.close()


def get_backup_history():
    db = get_session()
    try:
        rows = db.query(models.BackupHistory).order_by(models.BackupHistory.id.desc()).all()
        return [{"timestamp": r.timestamp} for r in rows]
    finally:
        db.close()


def save_backup_history(history_list):
    db = get_session()
    try:
        rows = [models.BackupHistory(timestamp=h.get("timestamp")) for h in history_list]
        _replace_table(db, models.BackupHistory, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# MEDIA GALLERY (Cloudinary metadata — files remain in Cloudinary)
# ============================================================

def get_media_items():
    db = get_session()
    try:
        rows = db.query(models.MediaItem).all()
        return [{
            "id": m.id, "album_id": m.album_id, "album_name": m.album_name,
            "category": m.category, "type": m.type, "url": m.url,
            "cloud_public_id": m.cloud_public_id, "storage": m.storage,
            "uploaded_by": m.uploaded_by, "uploaded_at": m.uploaded_at,
        } for m in rows]
    finally:
        db.close()


def save_media_items(items):
    db = get_session()
    try:
        rows = [models.MediaItem(
            id=m.get("id"), album_id=m.get("album_id"), album_name=m.get("album_name"),
            category=m.get("category"), type=m.get("type"),
            url=m.get("url") or m.get("file_path"), cloud_public_id=m.get("cloud_public_id"),
            storage=m.get("storage", "cloud"), uploaded_by=m.get("uploaded_by"),
            uploaded_at=m.get("uploaded_at"),
        ) for m in items]
        _replace_table(db, models.MediaItem, rows)
        db.commit()
    finally:
        db.close()


# ============================================================
# ORCHESTRATORS — the only two functions App.py needs to call
# ============================================================

# Registry: session_state key -> (loader, saver, default_factory)
# `default_factory` supplies the original seed/demo data ONLY the very
# first time the app runs against a brand-new empty database, so behaviour
# on a fresh install matches what the app used to ship with.
def _hash_password(password):
    """Same one-way sha256 hash as App.py's hash_password() — duplicated
    here (rather than imported back from App.py) to avoid re-executing the
    whole Streamlit script via a circular import."""
    return hashlib.sha256((password or "").encode()).hexdigest()


def _default_user_db():
    return {
        "rizwan_shah": {"role": "Master Sader", "status": "Active", "session": "⚪ Offline", "password": _hash_password("rizwan123")},
        "asdfghj": {"role": "Testing Admin", "status": "Active", "session": "⚪ Offline", "password": _hash_password("admin123")},
        "ali_khan": {"role": "Student", "status": "Active", "session": "⚪ Offline", "password": _hash_password("student123")},
        "kamran_fata": {"role": "Student", "status": "Blocked", "session": "⚪ Offline", "password": _hash_password("student123")},
    }


def _default_student_records():
    return [
        {"Username": "ali_khan", "Roll No": "GCUF-2026-101", "Name": "Ali Khan", "Department": "Computer Science", "Agency": "Kurram Agency", "Batch": "2026-2030", "Category": "Current Student"},
        {"Username": "rizwan_shah", "Roll No": "GCUF-2024-402", "Name": "Rizwan Shah", "Department": "Software Engineering", "Agency": "Khyber Agency", "Batch": "2024-2028", "Category": "Current Student"},
        {"Username": "kamran_fata", "Roll No": "GCUF-2022-905", "Name": "Kamran Ahmad", "Department": "Electrical Engineering", "Agency": "South Waziristan", "Batch": "2022-2026", "Category": "Pass Out Students"},
    ]


def _default_funds_db():
    return [
        {"Month": "January", "Collected": 45000, "Expenses": 32000, "Balance": 13000},
        {"Month": "February", "Collected": 50000, "Expenses": 41000, "Balance": 9000},
        {"Month": "March", "Collected": 48000, "Expenses": 35000, "Balance": 13000},
    ]


def _default_national_culture_days():
    return [
        {"name": "Kashmir Solidarity Day", "month": 2, "day": 5},
        {"name": "Balochistan Culture Day", "month": 3, "day": 2},
        {"name": "Pakistan Day (Resolution Day)", "month": 3, "day": 23},
        {"name": "Minorities Day", "month": 8, "day": 11},
        {"name": "Independence Day", "month": 8, "day": 14},
        {"name": "Defence Day", "month": 9, "day": 6},
        {"name": "Pashtun Culture Day", "month": 9, "day": 17},
        {"name": "Iqbal Day", "month": 11, "day": 9},
        {"name": "Quaid-e-Azam Day", "month": 12, "day": 25},
    ]


def _default_system_settings():
    return {
        "portal_name": "Qabail Educational Council",
        "academic_session": "2026-2027",
        "registration_open": True,
        "maintenance_mode": False,
        "session_timeout": 30,
    }


# Simple scalar settings that used to be plain session_state values.
_SCALAR_SETTINGS = {
    "funds_yearly_target": 600000,
    "monthly_due_amount": 500,
    "fund_ledger_counter": 9000,
    "system_settings": _default_system_settings,
}

# Collections: session_state key -> (loader_fn, saver_fn, default_factory_or_value)
_COLLECTIONS = {
    "user_db": (get_user_db, save_user_db, _default_user_db),
    "generated_tokens": (get_generated_tokens, save_generated_tokens, lambda: ["QEC-G-9842", "QEC-G-1105"]),
    "student_records": (get_student_records, save_student_records, _default_student_records),
    "student_profiles": (get_student_profiles, save_student_profiles, dict),
    "student_photos": (get_student_photos, save_student_photos, dict),
    "funds_db": (get_funds_db, save_funds_db, _default_funds_db),
    "fund_ledger": (get_fund_ledger, save_fund_ledger, list),
    "student_fund_clearance": (get_student_fund_clearance, save_student_fund_clearance, dict),
    "monthly_dues_ledger": (get_monthly_dues_ledger, save_monthly_dues_ledger, list),
    "fund_notifications": (lambda: get_notifications("fund"), lambda v: save_notifications("fund", v), list),
    "event_notifications": (lambda: get_notifications("event"), lambda v: save_notifications("event", v), list),
    "culture_notifications": (lambda: get_notifications("culture"), lambda v: save_notifications("culture", v), list),
    "events_db": (get_events_db, save_events_db, list),
    "event_banners": (get_event_banners, save_event_banners, list),
    "event_announcements": (get_event_announcements, save_event_announcements, list),
    "event_registrations": (get_event_registrations, save_event_registrations, dict),
    "event_feedback": (get_event_feedback, save_event_feedback, dict),
    "culture_activities": (get_culture_activities, save_culture_activities, list),
    "culture_banners": (get_culture_banners, save_culture_banners, list),
    "culture_announcements": (get_culture_announcements, save_culture_announcements, list),
    "culture_registrations": (get_culture_registrations, save_culture_registrations, dict),
    "culture_teams": (get_culture_teams, save_culture_teams, list),
    "culture_matches": (get_culture_matches, save_culture_matches, list),
    "culture_judging": (get_culture_judging, save_culture_judging, dict),
    "national_culture_days": (get_national_culture_days, save_national_culture_days, _default_national_culture_days),
    "admin_audit_logs": (get_audit_logs, save_audit_logs, list),
    "admin_backup_history": (get_backup_history, save_backup_history, list),
}


def load_all_into_session_state():
    """
    Call once per browser session (guarded by a flag in App.py), right after
    database.init_db(). Loads every persistent module from Postgres into
    st.session_state using the exact same keys/shapes the app already
    expects, so every existing read (`st.session_state.student_records`,
    etc.) keeps working unmodified.

    If a table is empty (fresh database), seeds it with the same demo data
    the app used to ship with in session_state, so first-run behaviour is
    identical to before.
    """
    import streamlit as st

    for key, (loader, saver, default_factory) in _COLLECTIONS.items():
        data = loader()
        if not data:
            default = default_factory() if callable(default_factory) else default_factory
            if default:
                saver(default)
                data = default
        st.session_state[key] = data

    for key, default in _SCALAR_SETTINGS.items():
        value = get_setting(key)
        if value is None:
            value = default() if callable(default) else default
            save_setting(key, value)
        st.session_state[key] = value

    st.session_state["_db_sync_hashes"] = {
        key: _hash_of(st.session_state[key]) for key in _COLLECTIONS
    }
    st.session_state["_db_sync_hashes"].update({
        key: _hash_of(st.session_state[key]) for key in _SCALAR_SETTINGS
    })


def sync_session_state_to_db():
    """
    Call once at the very end of every script run. Persists every tracked
    collection whose content changed since the last sync back to Postgres.
    Cheap no-op for anything that didn't change (most reruns only touch one
    or two collections, e.g. a single form submission).
    """
    import streamlit as st

    if "_db_sync_hashes" not in st.session_state:
        return  # load_all_into_session_state() hasn't run yet (shouldn't happen)

    hashes = st.session_state["_db_sync_hashes"]

    for key, (loader, saver, _default) in _COLLECTIONS.items():
        current = st.session_state.get(key)
        h = _hash_of(current)
        if hashes.get(key) != h:
            saver(current)
            hashes[key] = h

    for key in _SCALAR_SETTINGS:
        current = st.session_state.get(key)
        h = _hash_of(current)
        if hashes.get(key) != h:
            save_setting(key, current)
            hashes[key] = h