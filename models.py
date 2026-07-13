"""
models.py
=========
SQLAlchemy ORM models for the QEC Students Portal.

Design notes:
- Entities with a stable, well-known shape (Users, Students, Profiles,
  Dues, Fund Clearance, Culture Days, Audit Logs, Backup History, System
  Settings, Media) get proper typed columns so they're easy to query/report
  on directly in SQL later.
- Entities whose shape genuinely varies feature-to-feature in the existing
  app (Events, Event Banners, Culture Activities/Teams/Matches, Judging,
  Registrations, Feedback, Announcements) use a `data` JSONB column
  ("document" pattern) alongside a few indexed columns. This keeps every
  existing field the app already reads/writes intact without having to
  hand-guess every optional key up front, while still being real,
  permanent, queryable Postgres storage (JSONB supports indexing and
  querying via `->`, `->>`, `@>`, etc. if you want to normalize further
  later).
"""

from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, DateTime, Text, JSON, ForeignKey
)
from sqlalchemy.dialects.postgresql import JSONB
from database import Base

# Compiles as JSONB (indexable, faster) on PostgreSQL, and degrades to
# generic JSON automatically on any other backend (e.g. SQLite in tests) —
# this is the correct SQLAlchemy idiom for "Postgres-optimized but portable".
JSONType = JSON().with_variant(JSONB(), "postgresql")


# ============================================================
# AUTH / USER ACCOUNTS / ROLES
# ============================================================
class UserAccount(Base):
    __tablename__ = "user_accounts"

    username = Column(String(120), primary_key=True)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(60), nullable=False, default="Student")  # Master Sader / Admin / Finance Officer / Student
    status = Column(String(30), nullable=False, default="Active")  # Active / Blocked / Pending
    session_status = Column(String(30), nullable=False, default="⚪ Offline")
    created_at = Column(DateTime, default=datetime.utcnow)


class GeneratedToken(Base):
    __tablename__ = "generated_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    token = Column(String(80), unique=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


# ============================================================
# STUDENT RECORDS / PROFILES / PHOTOS
# ============================================================
class StudentRecord(Base):
    __tablename__ = "student_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(120))
    roll_no = Column(String(60), unique=True, nullable=False)
    name = Column(String(150))
    department = Column(String(150))
    agency = Column(String(120))
    batch = Column(String(60))
    category = Column(String(60))  # New Student / Current Student / Pass Out Students
    semester = Column(String(30))
    phone = Column(String(40))
    email = Column(String(150))


class StudentProfile(Base):
    __tablename__ = "student_profiles"

    roll_no = Column(String(60), primary_key=True)
    name = Column(String(150))
    department = Column(String(150))
    batch = Column(String(60))
    semester = Column(String(30))
    email = Column(String(150))
    phone = Column(String(40))
    agency = Column(String(120))
    cgpa = Column(String(20))
    gender = Column(String(20))
    father_name = Column(String(150))
    cnic = Column(String(40))
    date_of_birth = Column(String(20))       # stored as "YYYY-MM-DD" string, same as the app used
    address = Column(Text)
    blood_group = Column(String(10))
    emergency_contact = Column(String(40))
    linkedin = Column(String(250))
    skills = Column(Text)
    registration_date = Column(String(20))


class StudentPhoto(Base):
    __tablename__ = "student_photos"

    roll_no = Column(String(60), primary_key=True)
    photo_data = Column(Text)  # base64 string (kept identical to previous session_state behavior)


# ============================================================
# MONTHLY FUNDS / FUND LEDGER / STUDENT FUND CLEARANCE / BILLING
# ============================================================
class FundsMonthlySummary(Base):
    __tablename__ = "funds_db"

    month = Column(String(30), primary_key=True)
    collected = Column(Float, default=0)
    expenses = Column(Float, default=0)
    balance = Column(Float, default=0)


class FundLedgerEntry(Base):
    __tablename__ = "fund_ledger"

    id = Column(String(30), primary_key=True)   # e.g. REC-9001
    data = Column(JSONType, nullable=False, default=dict)  # full transaction dict, as before


class StudentFundClearance(Base):
    __tablename__ = "student_fund_clearance"

    roll_no = Column(String(60), primary_key=True)
    status = Column(String(30))
    proof_image = Column(Text)
    date = Column(String(20))
    note = Column(Text)


class MonthlyDueEntry(Base):
    __tablename__ = "monthly_dues_ledger"

    id = Column(String(30), primary_key=True)   # e.g. DUE-1001
    roll_no = Column(String(60))
    name = Column(String(150))
    department = Column(String(150))
    semester = Column(String(30))
    batch = Column(String(60))
    month = Column(String(30))
    amount = Column(Float, default=0)
    status = Column(String(30))
    method = Column(String(40))
    date = Column(String(20))
    mobile = Column(String(40))


class KeyValueSetting(Base):
    """Generic single-row-per-key store for small scalar settings such as
    funds_yearly_target, monthly_due_amount, fund_ledger_counter, and
    system_settings — avoids a proliferation of tiny one-row tables."""
    __tablename__ = "settings"

    key = Column(String(80), primary_key=True)
    value = Column(JSONType, nullable=False, default=dict)


# ============================================================
# NOTIFICATIONS (fund / event / culture — unified with a category column)
# ============================================================
class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String(20), nullable=False)  # "fund" / "event" / "culture"
    message = Column(Text, nullable=False)
    timestamp = Column(String(40))


# ============================================================
# EVENTS MANAGEMENT
# ============================================================
class Event(Base):
    __tablename__ = "events_db"

    id = Column(String(40), primary_key=True)
    title = Column(String(200))
    date = Column(String(20))
    data = Column(JSONType, nullable=False, default=dict)  # full event dict (theme, banner, etc.)


class EventBanner(Base):
    __tablename__ = "event_banners"

    id = Column(Integer, primary_key=True, autoincrement=True)
    data = Column(JSONType, nullable=False, default=dict)


class EventAnnouncement(Base):
    __tablename__ = "event_announcements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    data = Column(JSONType, nullable=False, default=dict)


class EventRegistration(Base):
    __tablename__ = "event_registrations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(40), ForeignKey("events_db.id"), index=True)
    data = Column(JSONType, nullable=False, default=dict)  # participant dict


class EventFeedback(Base):
    __tablename__ = "event_feedback"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(40), ForeignKey("events_db.id"), index=True)
    data = Column(JSONType, nullable=False, default=dict)


# ============================================================
# CULTURE & SPORTS MANAGEMENT
# ============================================================
class CultureActivity(Base):
    __tablename__ = "culture_activities"

    id = Column(String(40), primary_key=True)
    name = Column(String(200))
    date = Column(String(20))
    data = Column(JSONType, nullable=False, default=dict)


class CultureBanner(Base):
    __tablename__ = "culture_banners"

    id = Column(Integer, primary_key=True, autoincrement=True)
    data = Column(JSONType, nullable=False, default=dict)


class CultureAnnouncement(Base):
    __tablename__ = "culture_announcements"

    id = Column(Integer, primary_key=True, autoincrement=True)
    data = Column(JSONType, nullable=False, default=dict)


class CultureRegistration(Base):
    __tablename__ = "culture_registrations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(String(40), ForeignKey("culture_activities.id"), index=True)
    data = Column(JSONType, nullable=False, default=dict)


class CultureTeam(Base):
    __tablename__ = "culture_teams"

    id = Column(String(40), primary_key=True)
    data = Column(JSONType, nullable=False, default=dict)


class CultureMatch(Base):
    __tablename__ = "culture_matches"

    id = Column(String(40), primary_key=True)
    data = Column(JSONType, nullable=False, default=dict)


class CultureJudging(Base):
    __tablename__ = "culture_judging"

    id = Column(Integer, primary_key=True, autoincrement=True)
    activity_id = Column(String(40), ForeignKey("culture_activities.id"), index=True)
    data = Column(JSONType, nullable=False, default=dict)


class NationalCultureDay(Base):
    __tablename__ = "national_culture_days"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(150), nullable=False)
    month = Column(Integer, nullable=False)
    day = Column(Integer, nullable=False)


# ============================================================
# ADMIN: AUDIT LOGS / BACKUP HISTORY
# ============================================================
class AuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(20))
    time = Column(String(20))
    user = Column(String(120))
    action = Column(Text)
    ip = Column(String(60))
    status = Column(String(30))


class BackupHistory(Base):
    __tablename__ = "admin_backup_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(String(40))


# ============================================================
# MEDIA GALLERY (Cloudinary URLs/metadata only — files stay in Cloudinary)
# ============================================================
class MediaItem(Base):
    __tablename__ = "media_items"

    id = Column(String(40), primary_key=True)
    album_id = Column(String(40), index=True)
    album_name = Column(String(200))
    category = Column(String(80))
    type = Column(String(20))          # "image" / "video"
    url = Column(Text)                  # Cloudinary secure_url (or local file_path fallback)
    cloud_public_id = Column(String(200))
    storage = Column(String(20))        # "cloud" / "local"
    uploaded_by = Column(String(120))
    uploaded_at = Column(String(30))