import streamlit as st
import base64
import time
import random
import os
import json
import uuid
import hashlib
import io
import pandas as pd
import plotly.express as px      
import plotly.graph_objects as go  
from datetime import datetime, timedelta  
st.set_page_config(
    page_title="QEC Students Portal",
    page_icon="🏛",
    layout="wide",
    initial_sidebar_state="expanded"
)


def hash_password(password):
    """Simple one-way password hash (sha256) for storing/checking passwords"""
    return hashlib.sha256((password or "").encode()).hexdigest()


# Active State Management
# ============================================================
# MODULE: SESSION STATE INITIALIZATION
# Temporary UI state (current login flag, active filters, which row is
# selected/being edited, carousel index, etc.) stays in st.session_state
# exactly as before. Permanent business data (users, students, funds,
# events, culture, audit logs, etc.) is now loaded from — and kept in sync
# with — PostgreSQL via crud.load_all_into_session_state(), so it's no
# longer lost when the app restarts/redeploys.
# ============================================================
import database
import crud

database.init_db()

if "_db_loaded" not in st.session_state:
    crud.load_all_into_session_state()   # loads user_db, student_records,
    st.session_state._db_loaded = True   # funds_db, events_db, culture_*, etc. from Postgres

# ---- Temporary / UI-only state (NOT persisted to the database) ----
if "logged_in_user" not in st.session_state:
    st.session_state.logged_in_user = None
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
    # Student Portals Enhanced State
if "portal_search" not in st.session_state:
    st.session_state.portal_search = ""
if "portal_filter_dept" not in st.session_state:
    st.session_state.portal_filter_dept = "All"
if "portal_filter_batch" not in st.session_state:
    st.session_state.portal_filter_batch = "All"
if "portal_filter_agency" not in st.session_state:
    st.session_state.portal_filter_agency = "All"
if "selected_student_roll" not in st.session_state:
    st.session_state.selected_student_roll = None
if "edit_student_roll" not in st.session_state:
    st.session_state.edit_student_roll = None

if "edit_fund_month" not in st.session_state:
    st.session_state.edit_fund_month = None

if "banner_slide_index" not in st.session_state:
    st.session_state.banner_slide_index = 0
if "edit_event_id" not in st.session_state:
    st.session_state.edit_event_id = None
if "view_event_id" not in st.session_state:
    st.session_state.view_event_id = None

if "culture_banner_slide_index" not in st.session_state:
    st.session_state.culture_banner_slide_index = 0
if "edit_activity_id" not in st.session_state:
    st.session_state.edit_activity_id = None
if "edit_team_id" not in st.session_state:
    st.session_state.edit_team_id = None

    # Admin Console State
if "admin_logged_in" not in st.session_state:
    st.session_state.admin_logged_in = False
if "admin_login_attempts" not in st.session_state:
    st.session_state.admin_login_attempts = 0
if "admin_last_login" not in st.session_state:
    st.session_state.admin_last_login = None

# ============================================================
# MODULE: ASSETS / LOGO HELPERS
# Converts profile image and SVG logo to base64 -> HTML
# ============================================================
# ============================================================
# MODULE: MEDIA GALLERY (Cloudinary for files, PostgreSQL for metadata)
# Photos/videos are uploaded to Cloudinary exactly as before. Only the
# metadata (URL, album, uploader, etc.) is now stored in PostgreSQL instead
# of a JSON blob on Cloudinary, so it's easy to query and never gets lost.
# ============================================================
MEDIA_METADATA_PUBLIC_ID = "qec_media_gallery_metadata"


def get_cloudinary():
    """Configures Cloudinary from st.secrets. Secrets must contain:
    [cloudinary]
    cloud_name = "..."
    api_key = "..."
    api_secret = "..."
    """
    import cloudinary
    try:
        cfg = st.secrets["cloudinary"]
        cloudinary.config(cloud_name=cfg["cloud_name"], api_key=cfg["api_key"], api_secret=cfg["api_secret"], secure=True)
        return cloudinary
    except Exception:
        return None


def ensure_media_dirs():
    """No local folders needed with Cloudinary — kept for backward compatibility."""
    pass


def load_media_metadata():
    """Returns all media entries (Cloudinary URLs + metadata) from PostgreSQL."""
    return crud.get_media_items()


def save_media_metadata(entries):
    """Permanently saves the media entries list (Cloudinary URLs + metadata) to PostgreSQL."""
    crud.save_media_items(entries)


def _save_media_items(named_byte_pairs, album_name, category, uploader):
    """Internal helper: uploads each file to Cloudinary, returns saved entries"""
    cld = get_cloudinary()
    if not cld:
        st.error("⚠️ Cloudinary is not configured — cannot upload.")
        return []
    album_id = uuid.uuid4().hex
    entries = load_media_metadata()
    saved = []
    video_exts = {"mp4", "mov", "avi", "webm"}
    for filename, file_bytes in named_byte_pairs:
        ext = filename.split(".")[-1].lower()
        media_type = "video" if ext in video_exts else "image"
        try:
            result = cld.uploader.upload(
                io.BytesIO(file_bytes),
                resource_type="video" if media_type == "video" else "image",
                folder="qec_media_gallery",
            )
            entry = {
                "id": uuid.uuid4().hex, "album_id": album_id, "album_name": album_name or "Untitled Gallery",
                "category": category, "type": media_type, "url": result["secure_url"],
                "cloud_public_id": result["public_id"],
                "uploaded_by": uploader, "uploaded_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            entries.insert(0, entry)
            saved.append(entry)
        except Exception as e:
            st.error(f"Upload error for {filename}: {str(e)}")
    save_media_metadata(entries)
    return saved


def add_media_batch(uploaded_files, album_name, category, uploader):
    """Permanently saves multiple photos/videos at once under one 'album/gallery' name on Cloudinary"""
    pairs = [(f.name, f.read()) for f in uploaded_files]
    return _save_media_items(pairs, album_name, category, uploader)


def compute_image_phash(file_bytes):
    """Computes an image's perceptual hash (phash) — used to compare how 'similar' two images look"""
    from PIL import Image
    import imagehash
    img = Image.open(io.BytesIO(file_bytes))
    return imagehash.phash(img)


def auto_group_similar_photos(uploaded_files, threshold=10):
    """
    Groups uploaded photos into clusters based on visual similarity (perceptual hash).
    Each cluster becomes its own gallery — so there's no need to manually name a gallery every time.
    NOTE: This only works on PHOTOS. True content-similarity for videos isn't practically
    possible without a heavy AI model, so videos are simply placed into one separate group.
    """
    video_exts = {"mp4", "mov", "avi", "webm"}
    photo_items, video_items = [], []
    for f in uploaded_files:
        file_bytes = f.read()
        ext = f.name.split(".")[-1].lower()
        if ext in video_exts:
            video_items.append((f.name, file_bytes))
        else:
            try:
                h = compute_image_phash(file_bytes)
            except Exception:
                h = None
            photo_items.append({"name": f.name, "bytes": file_bytes, "hash": h})

    clusters = []
    for item in photo_items:
        placed = False
        for cluster in clusters:
            rep_hash = cluster[0]["hash"]
            if item["hash"] is not None and rep_hash is not None and (item["hash"] - rep_hash) <= threshold:
                cluster.append(item)
                placed = True
                break
        if not placed:
            clusters.append([item])

    return clusters, video_items


def delete_media_entry(entry_id):
    """Removes a single photo/video from the album (Cloudinary and metadata both)"""
    cld = get_cloudinary()
    entries = load_media_metadata()
    target = next((e for e in entries if e["id"] == entry_id), None)
    if target and cld:
        try:
            cld.uploader.destroy(target["cloud_public_id"], resource_type="video" if target["type"] == "video" else "image")
        except Exception:
            pass
        entries = [e for e in entries if e["id"] != entry_id]
        save_media_metadata(entries)
    return target


def delete_media_album(album_id):
    """Permanently deletes an entire gallery/album (all its photos/videos) from Cloudinary at once"""
    cld = get_cloudinary()
    entries = load_media_metadata()
    to_delete = [e for e in entries if e.get("album_id") == album_id]
    for e in to_delete:
        if cld:
            try:
                cld.uploader.destroy(e["cloud_public_id"], resource_type="video" if e["type"] == "video" else "image")
            except Exception:
                pass
    entries = [e for e in entries if e.get("album_id") != album_id]
    save_media_metadata(entries)
    return to_delete


def get_media_albums():
    """Groups all media entries by album and returns the list (newest to oldest)"""
    entries = load_media_metadata()
    albums = {}
    order = []
    for e in entries:
        aid = e.get("album_id", e.get("id"))
        if aid not in albums:
            albums[aid] = {
                "album_id": aid, "album_name": e.get("album_name", e.get("title", "Untitled Gallery")),
                "category": e.get("category", "General"), "uploaded_by": e.get("uploaded_by", ""),
                "uploaded_at": e.get("uploaded_at", ""), "items": []
            }
            order.append(aid)
        albums[aid]["items"].append(e)
    return [albums[aid] for aid in order]


USER_IMAGE_PATH = "Rizwan_Shah.jpeg"

def get_base64_image(path):
    try:
        with open(path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode()
    except FileNotFoundError:
        return "https://cdn-icons-png.flaticon.com/512/3135/3135715.png"

SVG_LOGO = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 800" width="100%" height="100%">
  <defs>
    <radialGradient id="bg" cx="50%" cy="50%" r="70%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="60%" stop-color="#e2e2e5"/>
      <stop offset="100%" stop-color="#9c9ca4"/>
    </radialGradient>
  </defs>
  <rect width="100%" height="100%" fill="url(#bg)"/>
  <g transform="translate(0, -10)">
    <g fill="#f27a18">
      <path d="M 395,515 C 330,470 230,440 160,455 C 220,475 320,495 395,545 Z"/>
      <path d="M 395,527 C 330,482 220,455 150,472 C 210,490 320,510 395,557 Z"/>
      <path d="M 395,540 C 330,495 210,470 142,490 C 200,505 320,525 395,570 Z"/>
      <path d="M 395,552 C 330,507 200,485 134,507 C 190,520 320,540 395,582 Z"/>
    </g>
    <g fill="#8a0f7b">
      <path d="M 405,515 C 470,470 570,440 640,455 C 580,475 480,495 405,545 Z"/>
      <path d="M 405,527 C 470,482 580,455 650,472 C 590,490 480,510 405,557 Z"/>
      <path d="M 405,540 C 470,495 590,470 658,490 C 600,505 480,525 405,570 Z"/>
      <path d="M 405,552 C 470,507 600,485 666,507 C 610,520 480,540 405,582 Z"/>
    </g>
    <path d="M 345,210 L 165,340 L 140,380 L 122,410 L 132,415 L 155,385 L 182,352 L 358,225 Z" fill="#111111"/>
    <rect x="150" y="340" width="6" height="12" transform="rotate(-35, 150, 340)" fill="#111111"/>
    <path d="M 220,295 L 245,278 L 249,283 L 224,300 Z" fill="#ffffff"/>
    <path d="M 310,232 L 325,221 L 329,226 L 314,237 Z" fill="#ffffff"/>
    <path d="M 235,365 C 240,320 265,285 290,265 C 310,250 325,260 335,275 C 342,285 340,305 325,340 C 315,360 295,410 320,490 L 290,480 C 265,410 250,390 235,365 Z" fill="#111111"/>
    <path d="M 252,325 C 258,310 270,300 282,305 M 262,342 C 268,328 280,318 292,323 M 272,360 C 278,346 290,336 302,341" stroke="#ffffff" stroke-width="2.5" fill="none"/>
    <path d="M 430,195 L 490,230 L 535,240 L 570,310 L 640,375 L 685,420 L 650,450 L 610,400 L 565,345 L 530,320 L 495,250 L 420,210 Z" fill="#111111"/>
    <path d="M 475,255 C 465,268 467,282 478,290" fill="none" stroke="#111111" stroke-width="8"/>
    <path d="M 545,340 C 515,295 510,265 530,250 C 550,235 570,250 585,275 C 600,300 625,350 660,490 L 630,500 C 600,430 570,380 545,340 Z" fill="#111111"/>
    <path d="M 545,275 C 555,265 570,272 575,285 M 558,292 C 568,282 583,289 588,302 M 570,310 C 580,300 595,307 600,320" stroke="#ffffff" stroke-width="2.5" fill="none"/>
  </g>
</svg>
"""

def get_logo_html(as_sidebar=True):
    b64_svg = base64.b64encode(SVG_LOGO.encode('utf-8')).decode('utf-8')
    img_class = "sidebar-logo" if as_sidebar else "dashboard-logo"
    container_class = "sidebar-logo-container" if as_sidebar else "dashboard-logo-container"
    html = f"""
    <div class="{container_class}">
        <img src="data:image/svg+xml;base64,{b64_svg}" class="{img_class}" alt="QEC Logo">
        {"<h3 class='sidebar-title'>QEC Portal</h3><p class='sidebar-subtitle'>Student Management</p>" if as_sidebar else ""}
    </div>
    """
    return html

# ============================================================
# MODULE: GLOBAL CSS STYLING
# The whole app's look-and-feel (cards, badges, buttons, etc.)
# ============================================================
st.markdown("""
<style>
            /* ===== STUDENT PORTALS STYLES ===== */
.portal-hero {
    background: linear-gradient(135deg, #0F172A 0%, #1E293B 50%, #334155 100%);
    border-radius: 20px;
    padding: 32px;
    margin-bottom: 24px;
    text-align: center;
    position: relative;
    overflow: hidden;
}
.portal-hero h2 {
    color: #FFFFFF !important;
    font-size: 26px;
    font-weight: 800;
    margin: 0 0 8px 0;
}
.portal-hero p {
    color: #94A3B8 !important;
    font-size: 14px;
    margin: 0;
}

.portal-card {
    background: linear-gradient(145deg, #FFFFFF, #F8FAFC);
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.08);
    border: 2px solid #E2E8F0;
    text-align: center;
    cursor: pointer;
    transition: all 0.3s ease;
    height: 100%;
}
.portal-card:hover {
    transform: translateY(-6px);
    box-shadow: 0 16px 40px rgba(0,0,0,0.12);
    border-color: #3B82F6;
}
.portal-card .portal-icon {
    font-size: 40px;
    margin-bottom: 12px;
}
.portal-card .portal-title {
    font-size: 16px;
    font-weight: 700;
    color: #1E293B;
    margin: 0;
}
.portal-card .portal-count {
    font-size: 28px;
    font-weight: 800;
    color: #3B82F6;
    margin: 8px 0;
}
.portal-card .portal-desc {
    font-size: 12px;
    color: #64748B;
}

.student-profile-card {
    background: #FFFFFF;
    border-radius: 20px;
    padding: 28px;
    box-shadow: 0 8px 30px rgba(0,0,0,0.08);
    border: 1px solid #E2E8F0;
    margin-bottom: 20px;
}
.profile-header {
    display: flex;
    align-items: center;
    gap: 20px;
    margin-bottom: 20px;
    padding-bottom: 20px;
    border-bottom: 2px solid #F1F5F9;
}
.profile-avatar {
    width: 100px;
    height: 100px;
    border-radius: 50%;
    object-fit: cover;
    border: 4px solid #3B82F6;
    box-shadow: 0 4px 15px rgba(59,130,246,0.3);
}
.profile-info h3 {
    font-size: 22px;
    font-weight: 700;
    color: #1E293B;
    margin: 0;
}
.profile-info .profile-badge {
    display: inline-block;
    padding: 4px 14px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
    margin-top: 6px;
}
.badge-new { background: #DBEAFE; color: #1E40AF; }
.badge-current { background: #D1FAE5; color: #065F46; }
.badge-passout { background: #FEF3C7; color: #92400E; }

.profile-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 16px;
}
.profile-field {
    background: #F8FAFC;
    border-radius: 12px;
    padding: 14px 16px;
}
.profile-field label {
    font-size: 11px;
    color: #64748B;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    display: block;
    margin-bottom: 4px;
}
.profile-field value {
    font-size: 14px;
    font-weight: 600;
    color: #1E293B;
}

.form-card {
    background: #FFFFFF;
    border-radius: 20px;
    padding: 28px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #E2E8F0;
}
.form-section-title {
    font-size: 16px;
    font-weight: 700;
    color: #1E293B;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 2px solid #F1F5F9;
}

.search-bar-student {
    background: #FFFFFF;
    border: 2px solid #E2E8F0;
    border-radius: 14px;
    padding: 14px 20px;
    font-size: 14px;
    width: 100%;
    outline: none;
    transition: all 0.3s ease;
}
.search-bar-student:focus {
    border-color: #3B82F6;
    box-shadow: 0 0 0 4px rgba(59,130,246,0.1);
}

.student-table-row {
    background: #FFFFFF;
    border-radius: 12px;
    padding: 16px 20px;
    margin-bottom: 10px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.04);
    border: 1px solid #E2E8F0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    transition: all 0.2s ease;
}
.student-table-row:hover {
    transform: translateX(4px);
    box-shadow: 0 4px 16px rgba(0,0,0,0.08);
    border-color: #3B82F6;
}

.action-btn {
    padding: 8px 16px;
    border-radius: 10px;
    border: none;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.2s ease;
}
.btn-view { background: #DBEAFE; color: #1E40AF; }
.btn-edit { background: #FEF3C7; color: #92400E; }
.btn-delete { background: #FEE2E2; color: #991B1B; }
.btn-pdf { background: #D1FAE5; color: #065F46; }

.stats-row {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 16px;
    margin-bottom: 24px;
}
.stat-box {
    background: #FFFFFF;
    border-radius: 16px;
    padding: 20px;
    text-align: center;
    box-shadow: 0 4px 12px rgba(0,0,0,0.06);
    border: 1px solid #E2E8F0;
}
.stat-box .stat-number {
    font-size: 32px;
    font-weight: 800;
    color: #3B82F6;
}
.stat-box .stat-label {
    font-size: 12px;
    color: #64748B;
    margin-top: 4px;
}

@media (max-width: 768px) {
    .profile-grid { grid-template-columns: 1fr; }
    .stats-row { grid-template-columns: repeat(2, 1fr); }
    .profile-header { flex-direction: column; text-align: center; }
}
            /* ===== MODERN ROUTE GUIDE STYLES ===== */
.route-hero {
    background: linear-gradient(135deg, #0F172A 0%, #1E293B 50%, #334155 100%);
    border-radius: 20px;
    padding: 40px 32px;
    margin-bottom: 28px;
    position: relative;
    overflow: hidden;
    text-align: center;
}
.route-hero::before {
    content: '';
    position: absolute;
    top: -60%;
    right: -20%;
    width: 500px;
    height: 500px;
    background: rgba(56, 189, 248, 0.08);
    border-radius: 50%;
}
.route-hero::after {
    content: '';
    position: absolute;
    bottom: -40%;
    left: -10%;
    width: 350px;
    height: 350px;
    background: rgba(139, 92, 246, 0.06);
    border-radius: 50%;
}
.route-hero h2 {
    color: #FFFFFF !important;
    font-size: 28px;
    font-weight: 800;
    margin: 0 0 12px 0;
    position: relative;
    z-index: 1;
}
.route-hero p {
    color: #94A3B8 !important;
    font-size: 15px;
    margin: 0;
    position: relative;
    z-index: 1;
}
.route-hero-icon {
    font-size: 48px;
    margin-bottom: 16px;
    position: relative;
    z-index: 1;
}

.agency-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 16px;
    margin: 24px 0;
}
.agency-card {
    background: linear-gradient(145deg, #FFFFFF, #F8FAFC);
    border: 2px solid #E2E8F0;
    border-radius: 16px;
    padding: 24px 16px;
    text-align: center;
    cursor: pointer;
    transition: all 0.3s ease;
    position: relative;
    overflow: hidden;
}
.agency-card:hover {
    transform: translateY(-6px);
    box-shadow: 0 20px 40px rgba(0,0,0,0.12);
    border-color: #3B82F6;
}
.agency-card.selected {
    border-color: #3B82F6;
    background: linear-gradient(145deg, #EFF6FF, #DBEAFE);
    box-shadow: 0 8px 24px rgba(59, 130, 246, 0.2);
}
.agency-card .agency-icon {
    font-size: 36px;
    margin-bottom: 12px;
}
.agency-card .agency-name {
    font-size: 14px;
    font-weight: 700;
    color: #1E293B;
    margin: 0;
}
.agency-card .agency-desc {
    font-size: 11px;
    color: #64748B;
    margin-top: 4px;
}

.timeline-route {
    position: relative;
    padding-left: 40px;
    margin: 24px 0;
}
.timeline-route::before {
    content: '';
    position: absolute;
    left: 14px;
    top: 0;
    bottom: 0;
    width: 3px;
    background: linear-gradient(180deg, #3B82F6, #8B5CF6, #10B981);
    border-radius: 3px;
}
.route-step {
    position: relative;
    margin-bottom: 20px;
    background: #FFFFFF;
    border-radius: 14px;
    padding: 18px 20px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.06);
    border: 1px solid #E2E8F0;
}
.route-step::before {
    content: '';
    position: absolute;
    left: -33px;
    top: 22px;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: #3B82F6;
    border: 3px solid #FFFFFF;
    box-shadow: 0 0 0 3px #DBEAFE;
}
.route-step.start::before { background: #10B981; box-shadow: 0 0 0 3px #D1FAE5; }
.route-step.end::before { background: #F59E0B; box-shadow: 0 0 0 3px #FEF3C7; }
.route-step h4 {
    font-size: 15px;
    font-weight: 700;
    color: #1E293B;
    margin: 0 0 6px 0;
}
.route-step p {
    font-size: 13px;
    color: #64748B;
    margin: 0;
    line-height: 1.5;
}
.route-step .step-meta {
    display: flex;
    gap: 16px;
    margin-top: 10px;
    flex-wrap: wrap;
}
.step-badge {
    background: #F1F5F9;
    color: #475569;
    font-size: 11px;
    font-weight: 600;
    padding: 4px 12px;
    border-radius: 20px;
}

.info-card {
    background: linear-gradient(135deg, #FFFFFF, #F8FAFC);
    border-radius: 16px;
    padding: 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #E2E8F0;
    margin-bottom: 16px;
}
.info-card h4 {
    font-size: 15px;
    font-weight: 700;
    color: #1E293B;
    margin: 0 0 12px 0;
}
.info-row {
    display: flex;
    justify-content: space-between;
    padding: 10px 0;
    border-bottom: 1px solid #F1F5F9;
    font-size: 13px;
}
.info-row:last-child { border-bottom: none; }
.info-row span:first-child { color: #64748B; }
.info-row span:last-child { color: #1E293B; font-weight: 600; }

.campus-selector {
    display: flex;
    gap: 12px;
    margin: 20px 0;
}
.campus-btn {
    flex: 1;
    padding: 16px;
    border-radius: 14px;
    border: 2px solid #E2E8F0;
    background: #FFFFFF;
    text-align: center;
    cursor: pointer;
    transition: all 0.3s ease;
}
.campus-btn:hover { border-color: #3B82F6; }
.campus-btn.active {
    border-color: #3B82F6;
    background: linear-gradient(135deg, #EFF6FF, #DBEAFE);
}
.campus-btn .campus-icon { font-size: 28px; margin-bottom: 8px; }
.campus-btn .campus-name { font-size: 14px; font-weight: 700; color: #1E293B; }
.campus-btn .campus-desc { font-size: 11px; color: #64748B; margin-top: 2px; }

.facility-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 12px;
    margin-top: 16px;
}
.facility-item {
    background: #FFFFFF;
    border-radius: 12px;
    padding: 16px 12px;
    text-align: center;
    border: 1px solid #E2E8F0;
    transition: all 0.2s ease;
}
.facility-item:hover {
    transform: translateY(-3px);
    box-shadow: 0 8px 20px rgba(0,0,0,0.08);
    border-color: #3B82F6;
}
.facility-item .fac-icon { font-size: 24px; margin-bottom: 8px; }
.facility-item .fac-name { font-size: 12px; font-weight: 600; color: #1E293B; }

.search-bar {
    background: #FFFFFF;
    border: 2px solid #E2E8F0;
    border-radius: 14px;
    padding: 14px 20px;
    font-size: 14px;
    width: 100%;
    outline: none;
    transition: all 0.3s ease;
    margin-bottom: 20px;
}
.search-bar:focus { border-color: #3B82F6; box-shadow: 0 0 0 4px rgba(59,130,246,0.1); }

.filter-pills {
    display: flex;
    gap: 10px;
    margin-bottom: 20px;
    flex-wrap: wrap;
}
.filter-pill {
    padding: 8px 16px;
    border-radius: 20px;
    border: 1px solid #E2E8F0;
    background: #FFFFFF;
    font-size: 12px;
    font-weight: 600;
    color: #64748B;
    cursor: pointer;
    transition: all 0.2s ease;
}
.filter-pill:hover { border-color: #3B82F6; color: #3B82F6; }
.filter-pill.active {
    background: #3B82F6;
    color: #FFFFFF;
    border-color: #3B82F6;
}

@media (max-width: 768px) {
    .route-hero { padding: 28px 20px; }
    .route-hero h2 { font-size: 22px; }
    .agency-grid { grid-template-columns: repeat(2, 1fr); }
    .timeline-route { padding-left: 32px; }
    .route-step::before { left: -25px; width: 12px; height: 12px; }
}
html, body, [data-testid="stAppViewContainer"] {
    max-width: 100vw;
    overflow-x: hidden;
}
.stApp {
    background: #F8FAFC;
}
section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0F172A 0%, #1E293B 100%) !important;
}
section[data-testid="stSidebar"] div, 
section[data-testid="stSidebar"] span, 
section[data-testid="stSidebar"] label, 
section[data-testid="stSidebar"] p {
    color: #FFFFFF !important;
}
section[data-testid="stSidebar"] .sidebar-title {
    color: #FFFFFF !important;
    font-size: 18px;
    font-weight: 700;
    margin: 8px 0 2px 0;
}
section[data-testid="stSidebar"] .sidebar-subtitle {
    color: #38BDF8 !important;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 1px;
}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label {
    background-color: transparent !important;
    font-size: 14px !important;
    font-weight: 500 !important;
    padding: 12px 16px !important;
    border-radius: 8px !important;
    margin: 4px 0 !important;
    transition: all 0.2s ease !important;
}
section[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label[data-baseweb="radio"][aria-checked="true"] {
    background: #0284C7 !important;
}
section[data-testid="stSidebar"] .stRadio div[role="radiogroup"] [data-testid="stWidgetLabel"] + div { display: none !important; }
section[data-testid="stSidebar"] .stRadio div[role="radiogroup"] input { display: none !important; }

/* Sidebar Selectbox (Identity Testing Framework dropdown) - match dark theme */
section[data-testid="stSidebar"] div[data-baseweb="select"] > div {
    background-color: #1E293B !important;
    border: 1px solid rgba(255,255,255,0.15) !important;
    border-radius: 8px !important;
    color: #FFFFFF !important;
}
section[data-testid="stSidebar"] div[data-baseweb="select"] span,
section[data-testid="stSidebar"] div[data-baseweb="select"] div {
    color: #FFFFFF !important;
}
section[data-testid="stSidebar"] div[data-baseweb="select"] svg {
    fill: #FFFFFF !important;
}
div[data-baseweb="popover"] ul[role="listbox"] {
    background-color: #1E293B !important;
    border: 1px solid rgba(255,255,255,0.15) !important;
}
div[data-baseweb="popover"] ul[role="listbox"] li {
    color: #FFFFFF !important;
}
div[data-baseweb="popover"] ul[role="listbox"] li:hover {
    background-color: #0284C7 !important;
}

.sidebar-logo-container { text-align: center; }
.sidebar-logo { width: 85px; height: 85px; border-radius: 50%; border: 2px solid rgba(56, 189, 248, 0.3); }

.header-container {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #FFFFFF;
    padding: 16px 24px;
    border-radius: 12px;
    box-shadow: 0 1px 4px rgba(0,0,0,0.05);
    margin-bottom: 16px;
    border-left: 5px solid #0284C7;
}
.header-text h2 { color: #0F172A !important; margin: 0 !important; font-weight: 700; font-size: 22px !important; }
.header-text h4 { color: #64748B !important; margin: 3px 0 0 0 !important; font-weight: 400; font-size: 13px !important; }

.profile-section { text-align: center; }
.user-profile-avatar {
    width: 65px;
    height: 65px;
    border-radius: 50%;
    object-fit: cover;
    border: 2px solid #0284C7;
    box-shadow: 0 4px 10px rgba(0,0,0,0.1);
}
.user-profile-name { font-size: 11px; font-weight: 700; color: #0F172A; display: block; }

.action-row {
    background: #FFFFFF;
    padding: 12px;
    border-radius: 8px;
    margin-bottom: 8px;
    border: 1px solid #E2E8F0;
}

.user-badge {
    background: #0F172A;
    color: #38BDF8 !important;
    font-size: 11px;
    font-weight: bold;
    padding: 4px 12px;
    border-radius: 20px;
    display: inline-block;
    margin-bottom: 10px;
}
.footer { text-align: center; color: #94A3B8; margin-top: 40px; font-size: 11px; }
            /* ===== EXECUTIVE DASHBOARD STYLES ===== */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

.dashboard-banner {
    background: #1E1E2D;
    border-radius: 16px;
    padding: 20px 28px;
    margin-bottom: 24px;
    box-shadow: 0 10px 40px rgba(30, 30, 45, 0.25);
    position: relative;
    overflow: hidden;
}
.dashboard-banner::before {
    content: '';
    position: absolute;
    top: -50%;
    right: -10%;
    width: 400px;
    height: 400px;
    background: rgba(255,255,255,0.05);
    border-radius: 50%;
}
.dashboard-banner::after {
    content: '';
    position: absolute;
    bottom: -30%;
    left: -5%;
    width: 300px;
    height: 300px;
    background: rgba(255,255,255,0.03);
    border-radius: 50%;
}
.banner-title {
    font-size: 24px;
    font-weight: 600;
    color: white;
    margin: 0;
    letter-spacing: -0.3px;
}
.banner-subtitle {
    font-size: 16px;
    color: rgba(255,255,255,0.85);
    margin-top: 6px;
    font-weight: 400;
}
.banner-meta {
    display: flex;
    gap: 24px;
    margin-top: 12px;
    flex-wrap: wrap;
}
.banner-meta-item {
    display: flex;
    align-items: center;
    gap: 8px;
    background: rgba(255,255,255,0.15);
    padding: 8px 16px;
    border-radius: 10px;
    backdrop-filter: blur(10px);
}
.banner-meta-item span {
    color: white;
    font-size: 13px;
    font-weight: 500;
}

.kpi-card {
    background: white;
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    transition: all 0.3s ease;
    border: 1px solid rgba(226, 232, 240, 0.8);
    height: 100%;
    position: relative;
    overflow: hidden;
}
.kpi-card:hover {
    transform: translateY(-4px);
    box-shadow: 0 12px 40px rgba(0,0,0,0.12);
}
.kpi-card::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 4px;
    border-radius: 16px 16px 0 0;
}
.kpi-icon {
    width: 48px;
    height: 48px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    margin-bottom: 12px;
}
.kpi-number {
    font-size: 32px;
    font-weight: 800;
    color: #1e293b;
    margin: 0;
    line-height: 1.2;
}
.kpi-label {
    font-size: 13px;
    color: #64748b;
    margin-top: 4px;
    font-weight: 500;
}
.kpi-blue::before { background: linear-gradient(90deg, #3b82f6, #60a5fa); }
.kpi-blue .kpi-icon { background: linear-gradient(135deg, #dbeafe, #bfdbfe); }
.kpi-green::before { background: linear-gradient(90deg, #10b981, #34d399); }
.kpi-green .kpi-icon { background: linear-gradient(135deg, #d1fae5, #a7f3d0); }
.kpi-orange::before { background: linear-gradient(90deg, #f59e0b, #fbbf24); }
.kpi-orange .kpi-icon { background: linear-gradient(135deg, #fef3c7, #fde68a); }
.kpi-purple::before { background: linear-gradient(90deg, #8b5cf6, #a78bfa); }
.kpi-purple .kpi-icon { background: linear-gradient(135deg, #ede9fe, #ddd6fe); }
.kpi-red::before { background: linear-gradient(90deg, #ef4444, #f87171); }
.kpi-red .kpi-icon { background: linear-gradient(135deg, #fee2e2, #fecaca); }
.kpi-teal::before { background: linear-gradient(90deg, #14b8a6, #2dd4bf); }
.kpi-teal .kpi-icon { background: linear-gradient(135deg, #ccfbf1, #99f6e4); }

.nav-card {
    background: white;
    border-radius: 16px;
    padding: 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    transition: all 0.3s ease;
    border: 1px solid rgba(226, 232, 240, 0.8);
    cursor: pointer;
    text-align: center;
    height: 100%;
    text-decoration: none;
    display: block;
}
.nav-card:hover {
    transform: translateY(-4px);
    box-shadow: 0 12px 40px rgba(37, 99, 235, 0.15);
    border-color: #3b82f6;
}
.nav-icon {
    width: 56px;
    height: 56px;
    border-radius: 14px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 28px;
    margin: 0 auto 12px;
    background: linear-gradient(135deg, #eff6ff, #dbeafe);
}
.nav-title {
    font-size: 15px;
    font-weight: 700;
    color: #1e293b;
    margin: 0;
}
.nav-desc {
    font-size: 12px;
    color: #64748b;
    margin-top: 4px;
}

.section-header {
    display: flex;
    align-items: center;
    gap: 12px;
    margin: 32px 0 20px 0;
    padding-bottom: 12px;
    border-bottom: 2px solid #e2e8f0;
}
.section-header h3 {
    font-size: 20px;
    font-weight: 700;
    color: #1e293b;
    margin: 0;
}
.section-subtitle {
    font-size: 12.5px;
    color: #94a3b8;
    margin: 2px 0 0 0;
    font-weight: 400;
}
.section-badge {
    background: #FF8A73;
    color: white;
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
}

.chart-card {
    background: white;
    border-radius: 16px;
    padding: 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid rgba(226, 232, 240, 0.8);
    height: 100%;
}
.chart-title {
    font-size: 15px;
    font-weight: 700;
    color: #1e293b;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px solid #f1f5f9;
}

.legacy-title-bar {
    background: #10186B;
    color: #FFFFFF;
    text-align: center;
    font-size: 24px;
    font-weight: 800;
    padding: 14px 20px;
    border-radius: 8px 8px 0 0;
    letter-spacing: 0.5px;
}
.legacy-form-header {
    background: #AFCBD3;
    border: 1px solid #7FA8B5;
    border-bottom: none;
    border-radius: 0;
    padding: 10px 16px;
    font-weight: 700;
    font-size: 16px;
    color: #12303A;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.legacy-form-marker),
div[data-testid="stVerticalBlock"]:has(.legacy-form-marker) {
    background: #C7E0E6;
    border: 1px solid #7FA8B5;
    border-top: none;
    padding: 16px 20px 20px 20px;
    border-radius: 0 0 0 8px;
}
div[data-testid="stVerticalBlock"]:has(.legacy-form-marker) label {
    font-weight: 700 !important;
    color: #12303A !important;
    font-size: 13px !important;
}
div[data-testid="stVerticalBlockBorderWrapper"]:has(.legacy-table-marker),
div[data-testid="stVerticalBlock"]:has(.legacy-table-marker) {
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-top: none;
    padding: 16px;
    border-radius: 0 0 8px 0;
    min-height: 300px;
}

.dashboard-section {
    background: #EAF6F0;
    border-radius: 20px;
    padding: 24px 24px 8px 24px;
    margin-bottom: 28px;
    border: 1px solid #D7ECE3;
    box-shadow: 0 4px 20px rgba(0,0,0,0.05);
}
.dashboard-section .chart-card {
    box-shadow: none;
    border: 1px solid #EEF2F6;
    background: #FAFBFC;
}
.dashboard-section .section-header {
    margin: 0 0 20px 0;
}

/* ===== KPI & CHART CARDS — DARK HEADER STYLE ===== */
.kpi-v2-card {
    background: #FFFFFF;
    border-radius: 14px;
    overflow: hidden;
    box-shadow: 0 4px 16px rgba(0,0,0,0.06);
    height: 100%;
}
.kpi-v2-head {
    background: #1E1E2D;
    color: #FFFFFF;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    padding: 10px 16px;
}
.kpi-v2-body {
    padding: 16px;
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
}
.kpi-v2-value {
    font-size: 26px;
    font-weight: 800;
    color: #1E293B;
    line-height: 1.1;
}
.kpi-v2-caption {
    font-size: 11px;
    color: #94A3B8;
    margin-top: 8px;
    font-weight: 500;
}
.kpi-v2-icon {
    width: 42px;
    height: 42px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 17px;
    color: #FFFFFF;
    flex-shrink: 0;
}
.kpi-v2-icon.navy { background: #1E1E2D; }
.kpi-v2-icon.coral { background: #FF8A73; }
.kpi-v2-icon.green { background: #6FCF97; }
.kpi-v2-icon.blue { background: #3B82F6; }

.chart-card-v2 {
    background: #FFFFFF;
    border-radius: 14px;
    overflow: hidden;
    box-shadow: 0 4px 16px rgba(0,0,0,0.06);
    height: 100%;
}
.chart-card-v2-head {
    background: #1E1E2D;
    color: #FFFFFF;
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    padding: 10px 16px;
}
.chart-card-v2-body {
    padding: 8px 10px 0px 10px;
}
.chart-card-v2.mint .chart-card-v2-body {
    background: #DFF3E8;
}


.notice-card {
    background: white;
    border-radius: 16px;
    padding: 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid rgba(226, 232, 240, 0.8);
    transition: all 0.3s ease;
    margin-bottom: 12px;
    display: flex;
    gap: 16px;
    align-items: flex-start;
}
.notice-card:hover {
    transform: translateX(4px);
    box-shadow: 0 8px 30px rgba(0,0,0,0.1);
}
.notice-icon {
    width: 44px;
    height: 44px;
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    flex-shrink: 0;
}
.notice-content h4 {
    font-size: 14px;
    font-weight: 700;
    color: #1e293b;
    margin: 0 0 4px 0;
}
.notice-content p {
    font-size: 13px;
    color: #64748b;
    margin: 0;
    line-height: 1.5;
}
.notice-date {
    font-size: 11px;
    color: #94a3b8;
    font-weight: 500;
    margin-bottom: 4px;
}

.timeline-container {
    position: relative;
    padding-left: 32px;
}
.timeline-container::before {
    content: '';
    position: absolute;
    left: 10px;
    top: 0;
    bottom: 0;
    width: 2px;
    background: linear-gradient(180deg, #3b82f6, #8b5cf6);
    border-radius: 2px;
}
.timeline-item {
    position: relative;
    margin-bottom: 20px;
    background: white;
    border-radius: 14px;
    padding: 16px 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid rgba(226, 232, 240, 0.8);
}
.timeline-item::before {
    content: '';
    position: absolute;
    left: -28px;
    top: 20px;
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: #3b82f6;
    border: 3px solid white;
    box-shadow: 0 0 0 3px #dbeafe;
}
.timeline-time {
    font-size: 11px;
    color: #94a3b8;
    font-weight: 500;
    margin-bottom: 4px;
}
.timeline-title {
    font-size: 14px;
    font-weight: 700;
    color: #1e293b;
    margin: 0;
}
.timeline-desc {
    font-size: 13px;
    color: #64748b;
    margin-top: 4px;
}

.section-anchor {
    scroll-margin-top: 80px;
}

/* ===== ADMIN CONSOLE STYLES ===== */
.admin-login-box {
    max-width: 420px;
    margin: 60px auto;
    background: white;
    border-radius: 20px;
    padding: 40px;
    box-shadow: 0 20px 60px rgba(0,0,0,0.15);
    border: 1px solid #e2e8f0;
    text-align: center;
}
.admin-login-icon {
    width: 80px;
    height: 80px;
    background: linear-gradient(135deg, #1e3a5f, #2563eb);
    border-radius: 20px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 36px;
    margin: 0 auto 16px;
    box-shadow: 0 8px 24px rgba(37, 99, 235, 0.3);
}
.admin-denied {
    text-align: center;
    padding: 80px 40px;
    background: white;
    border-radius: 20px;
    box-shadow: 0 20px 60px rgba(0,0,0,0.1);
    max-width: 500px;
    margin: 60px auto;
}
.admin-denied-icon {
    font-size: 80px;
    margin-bottom: 20px;
}
.admin-header {
    background: linear-gradient(135deg, #0B1120 0%, #1E3A5F 45%, #1E40AF 85%, #0EA5E9 100%);
    border-radius: 18px;
    padding: 28px 34px;
    margin-bottom: 24px;
    box-shadow: 0 15px 45px rgba(15, 23, 42, 0.35);
    position: relative;
    overflow: hidden;
}
.admin-header::before {
    content: '';
    position: absolute;
    top: -60%;
    right: -10%;
    width: 320px;
    height: 320px;
    background: radial-gradient(circle, rgba(56,189,248,0.25) 0%, transparent 70%);
    border-radius: 50%;
    pointer-events: none;
}
.admin-header-title {
    font-size: 26px;
    font-weight: 800;
    letter-spacing: 0.3px;
    color: #FFFFFF !important;
    text-shadow: 0 2px 10px rgba(0,0,0,0.45);
    margin: 0;
    position: relative;
    z-index: 1;
}
.admin-header-subtitle {
    font-size: 14px;
    color: #E2E8F0 !important;
    text-shadow: 0 1px 6px rgba(0,0,0,0.35);
    margin-top: 4px;
    position: relative;
    z-index: 1;
}
.admin-header-meta {
    display: flex;
    gap: 20px;
    margin-top: 14px;
    flex-wrap: wrap;
    position: relative;
    z-index: 1;
}
.admin-header-badge {
    background: rgba(255,255,255,0.14);
    border: 1px solid rgba(255,255,255,0.22);
    padding: 6px 14px;
    border-radius: 20px;
    color: #FFFFFF !important;
    font-size: 12px;
    font-weight: 600;
    backdrop-filter: blur(10px);
}
.admin-metric-card {
    background: white;
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #e2e8f0;
    transition: all 0.3s ease;
    height: 100%;
    position: relative;
    overflow: hidden;
}
.admin-metric-card:hover {
    transform: translateY(-4px);
    box-shadow: 0 12px 40px rgba(0,0,0,0.12);
}
.admin-metric-card::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 4px;
    border-radius: 16px 16px 0 0;
}
.admin-metric-value {
    font-size: 28px;
    font-weight: 800;
    color: #1e293b;
    margin: 0;
    line-height: 1.2;
}
.admin-metric-label {
    font-size: 13px;
    color: #64748b;
    margin-top: 4px;
    font-weight: 500;
}
.admin-table-container {
    background: white;
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #e2e8f0;
}
.admin-table-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 20px;
    padding-bottom: 16px;
    border-bottom: 2px solid #f1f5f9;
}
.admin-table-title {
    font-size: 18px;
    font-weight: 700;
    color: #1e293b;
    margin: 0;
}
.status-badge {
    padding: 4px 12px;
    border-radius: 20px;
    font-size: 12px;
    font-weight: 600;
    display: inline-block;
}
.status-active {
    background: #d1fae5;
    color: #065f46;
}
.status-blocked {
    background: #fee2e2;
    color: #991b1b;
}
.status-pending {
    background: #fef3c7;
    color: #92400e;
}
.admin-form-card {
    background: white;
    border-radius: 16px;
    padding: 28px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #e2e8f0;
}
.admin-form-title {
    font-size: 18px;
    font-weight: 700;
    color: #1e293b;
    margin-bottom: 20px;
    padding-bottom: 12px;
    border-bottom: 2px solid #f1f5f9;
}
.admin-section {
    margin-bottom: 32px;
}
.admin-section-title {
    font-size: 20px;
    font-weight: 700;
    color: #1e293b;
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 10px;
}
.admin-chart-card {
    background: white;
    border-radius: 16px;
    padding: 24px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.06);
    border: 1px solid #e2e8f0;
}
.log-row {
    display: flex;
    align-items: center;
    padding: 12px 16px;
    border-bottom: 1px solid #f1f5f9;
    font-size: 13px;
}
.log-row:hover {
    background: #f8fafc;
}
.log-time {
    width: 140px;
    color: #64748b;
    font-weight: 500;
}
.log-user {
    width: 120px;
    color: #1e293b;
    font-weight: 600;
}
.log-action {
    flex: 1;
    color: #374151;
}
.log-ip {
    width: 120px;
    color: #6b7280;
    font-family: monospace;
}
.log-status {
    width: 80px;
    text-align: center;
}

@media (max-width: 768px) {
    .banner-title { font-size: 22px; }
    .kpi-number { font-size: 24px; }
    .dashboard-banner { padding: 20px; }
    .admin-login-box { margin: 20px; padding: 24px; }
    .admin-header { padding: 16px 20px; }
    .admin-header-title { font-size: 18px; }
    .admin-metric-value { font-size: 24px; }
}

/* Route Matrix Styles */
.route-card {
    background-color: #FFFFFF;
    border-left: 5px solid #0284C7;
    padding: 20px;
    border-radius: 8px;
    margin-bottom: 15px;
    box-shadow: 0 2px 5px rgba(0,0,0,0.05);
}
.map-checkpoint-box {
    background-color: #F1F5F9;
    padding: 15px;
    border-radius: 6px;
    border: 1px dashed #CBD5E1;
    margin-top: 10px;
    font-size: 14px;
    line-height: 1.6;
}
.checkpoint-arrow {
    color: #0284C7;
    font-weight: bold;
    padding: 0 8px;
}
.live-track-indicator {
    background-color: #ECFDF5;
    color: #065F46;
    font-size: 12px;
    font-weight: bold;
    padding: 4px 10px;
    border-radius: 4px;
    display: inline-block;
    margin-bottom: 8px;
}
.map-instruction-alert {
    background-color: #FFFBEB;
    border-left: 4px solid #D97706;
    padding: 12px;
    border-radius: 4px;
    margin-top: 10px;
    font-size: 13px;
    color: #92400E;
}


            
</style>
""", unsafe_allow_html=True)

encoded_user_img = get_base64_image(USER_IMAGE_PATH)
img_html_src = f"data:image/jpeg;base64,{encoded_user_img}" if not encoded_user_img.startswith("http") else encoded_user_img

# ============================================================
# MODULE: LOGIN / SIGNUP GATE
# A new student can create their own account (Sign Up).
# Admin is only a pre-seeded root account — new admins
# can only be added from Admin Console > User Management.
# ============================================================
if not st.session_state.authenticated:
    st.markdown("""
    <style>
    /* ================= AUTH GATE — HYBRID PROFESSIONAL STYLE ================= */
    div[data-testid="stAppViewContainer"] .block-container { padding-top: 2.2rem; }

    div.st-key-qec_auth_brand {
        background: linear-gradient(150deg, #0F172A 0%, #1E293B 55%, #334155 100%);
        border-radius: 20px 0 0 20px;
        padding: 46px 38px 76px 38px;
        height: 100%;
        min-height: 600px;
        color: #E2E8F0;
        position: relative;
        overflow: hidden;
    }
    div.st-key-qec_auth_brand::before {
        content: "";
        position: absolute; top: -70px; right: -70px;
        width: 220px; height: 220px; border-radius: 50%;
        background: radial-gradient(circle, rgba(2,132,199,0.35) 0%, rgba(2,132,199,0) 70%);
    }
    .qec-auth-logo-circle {
        width: 60px; height: 60px; border-radius: 16px;
        background: rgba(2,132,199,0.15); border: 1px solid rgba(2,132,199,0.4);
        display: flex; align-items: center; justify-content: center;
        font-size: 28px; margin-bottom: 22px;
    }
    .qec-auth-brand-title { color: #fff; font-size: 25px; font-weight: 800; margin: 0 0 6px 0; line-height: 1.25; }
    .qec-auth-brand-tag { color: #94A3B8; font-size: 13.5px; margin: 0 0 30px 0; }
    .qec-feature { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 16px; }
    .qec-feature-icon {
        width: 34px; height: 34px; min-width: 34px; border-radius: 10px;
        background: rgba(2,132,199,0.15); display: flex; align-items: center; justify-content: center; font-size: 15px;
    }
    .qec-feature-text b { display: block; color: #F1F5F9; font-size: 13px; font-weight: 700; }
    .qec-feature-text span { display: block; color: #94A3B8; font-size: 11.5px; margin-top: 2px; }
    .qec-auth-badge {
        position: absolute; bottom: 28px; left: 38px; right: 38px;
        border-top: 1px solid rgba(255,255,255,0.08); padding-top: 14px;
        font-size: 11px; color: #64748B;
    }

    div.st-key-qec_auth_form {
        background: #fff;
        border-radius: 0 20px 20px 0;
        padding: 34px 38px 18px 38px;
        height: 100%;
        min-height: 600px;
        box-shadow: 0 20px 50px rgba(15,23,42,0.12);
    }
    div.st-key-qec_auth_form .stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid #E2E8F0; }
    div.st-key-qec_auth_form .stTabs [data-baseweb="tab"] { font-weight: 600; font-size: 14px; color: #64748B; padding: 10px 4px; }
    div.st-key-qec_auth_form .stTabs [aria-selected="true"] { color: #0284C7 !important; }
    div.st-key-qec_auth_form .stTextInput input {
        border-radius: 10px !important; border: 1.5px solid #E2E8F0 !important; padding: 10px 14px !important;
    }
    div.st-key-qec_auth_form .stTextInput input:focus {
        border-color: #0284C7 !important; box-shadow: 0 0 0 3px rgba(2,132,199,0.12) !important;
    }
    div.st-key-qec_auth_form .stFormSubmitButton button {
        background: linear-gradient(135deg, #0284C7 0%, #0369A1 100%) !important;
        border: none !important; border-radius: 10px !important; font-weight: 700 !important;
        padding: 11px 0 !important; margin-top: 6px !important; letter-spacing: 0.2px;
        box-shadow: 0 8px 18px rgba(2,132,199,0.28);
    }
    div.st-key-qec_auth_form .stFormSubmitButton button:hover { transform: translateY(-1px); }
    @media (max-width: 900px) {
        div.st-key-qec_auth_brand { border-radius: 20px 20px 0 0; min-height: auto; padding-bottom: 30px; }
        div.st-key-qec_auth_form { border-radius: 0 0 20px 20px; min-height: auto; }
        .qec-auth-badge { position: static; margin-top: 18px; border-top: none; padding-top: 0; }
    }
    </style>
    """, unsafe_allow_html=True)

    edge1, center, edge2 = st.columns([0.4, 5, 0.4])
    with center:
        brand_col, form_col = st.columns([1, 1.15], gap="small")

        with brand_col:
            with st.container(key="qec_auth_brand", border=False):
                st.markdown("""
                <div class="qec-auth-logo-circle">🏛</div>
                <div class="qec-auth-brand-title">Qabail Educational<br>Council</div>
                <div class="qec-auth-brand-tag">Unified Student Management Portal</div>
                <div class="qec-feature">
                    <div class="qec-feature-icon">🎓</div>
                    <div class="qec-feature-text"><b>Student Records</b><span>Digital profiles &amp; roll-no tracking</span></div>
                </div>
                <div class="qec-feature">
                    <div class="qec-feature-icon">💰</div>
                    <div class="qec-feature-text"><b>Funds &amp; Dues</b><span>Transparent monthly fee tracking</span></div>
                </div>
                <div class="qec-feature">
                    <div class="qec-feature-icon">📅</div>
                    <div class="qec-feature-text"><b>Events &amp; Culture</b><span>Registrations, teams &amp; fixtures</span></div>
                </div>
                <div class="qec-feature">
                    <div class="qec-feature-icon">🎬</div>
                    <div class="qec-feature-text"><b>Media Gallery</b><span>Photos &amp; videos, cloud-saved</span></div>
                </div>
                <div class="qec-auth-badge">🔒 Secure sign-in &middot; SHA-256 encrypted credentials</div>
                """, unsafe_allow_html=True)

        with form_col:
            with st.container(key="qec_auth_form", border=False):
                st.markdown(
                    "<h3 style='margin:0 0 2px 0;color:#0F172A;'>Welcome back 👋</h3>"
                    "<p style='color:#64748B;font-size:13.5px;margin:0 0 12px 0;'>Sign in to continue to your portal</p>",
                    unsafe_allow_html=True
                )

                login_tab, signup_tab = st.tabs(["🔑 Login", "📝 Sign Up (New Student)"])

                with login_tab:
                    with st.form("main_login_form"):
                        login_username = st.text_input("👤 Username")
                        login_password = st.text_input("🔒 Password", type="password")
                        login_submit = st.form_submit_button("🔓 Login", use_container_width=True, type="primary")

                        if login_submit:
                            account = st.session_state.user_db.get(login_username)
                            if not account:
                                st.error("❌ Username not found.")
                            elif account.get("status") == "Blocked":
                                st.error("🚫 This account is blocked. Please contact the Admin.")
                            elif account.get("password") != hash_password(login_password):
                                st.error("❌ Incorrect password.")
                            else:
                                st.session_state.authenticated = True
                                st.session_state.logged_in_user = login_username
                                account["session"] = "🟢 Connected"
                                st.rerun()
                    st.caption("🔐 Trouble logging in? Contact your Admin / Sader.")

                with signup_tab:
                    st.caption("Create a new account — for Students only. After creating your account, you'll be able to fill in your student profile (Roll No, Name, Department, etc.).")
                    with st.form("main_signup_form"):
                        su_username = st.text_input("👤 Choose a Username")
                        su_password = st.text_input("🔒 Choose a Password", type="password")
                        su_password2 = st.text_input("🔒 Confirm Password", type="password")
                        signup_submit = st.form_submit_button("✅ Create Account", use_container_width=True, type="primary")

                        if signup_submit:
                            if not su_username.strip() or not su_password:
                                st.error("Both Username and Password are required.")
                            elif su_username in st.session_state.user_db:
                                st.error("This username already exists — please choose another one.")
                            elif su_password != su_password2:
                                st.error("Password and Confirm Password do not match.")
                            elif len(su_password) < 4:
                                st.error("Password must be at least 4 characters long.")
                            else:
                                st.session_state.user_db[su_username] = {
                                    "role": "Student", "status": "Active", "session": "🟢 Connected",
                                    "password": hash_password(su_password),
                                }
                                st.session_state.authenticated = True
                                st.session_state.logged_in_user = su_username
                                st.success("Account created! Now fill in your profile (Roll No, Name, etc.).")
                                time.sleep(1)
                                st.rerun()
    st.stop()

# Sidebar Navigation Setup
# ============================================================
# MODULE: SIDEBAR & NAVIGATION
# Sidebar logo, menu, logged-in user info, logout
# ============================================================
st.sidebar.markdown(get_logo_html(as_sidebar=True), unsafe_allow_html=True)
st.sidebar.markdown("<hr style='border:none; border-top:1px solid rgba(255,255,255,0.1); margin:10px 0 15px 0;'>", unsafe_allow_html=True)

menu = [
    "🏠 Dashboard",
    "⚙️ Admin Control Panel",
    "📍 Route Guide",
    "👨‍🎓 Student Records",
    "💰 Monthly Funds",
    "📅 Events",
    "🎭 Culture",
    "🎬 Media Gallery"
]
page = st.sidebar.radio("", menu, index=0, label_visibility="collapsed") # Set default to Dashboard

# ============================================================
# MODULE: LOGGED-IN USER INFO + LOGOUT
# ============================================================
st.sidebar.markdown("<br><hr style='border:none; border-top:1px solid rgba(255,255,255,0.1);'>", unsafe_allow_html=True)
st.sidebar.markdown(f"<p style='font-size:12px; margin-left:10px; color:rgba(255,255,255,0.6);'>Logged in as</p>"
                     f"<p style='font-size:14px; margin-left:10px; color:white; font-weight:600;'>👤 {st.session_state.logged_in_user}</p>",
                     unsafe_allow_html=True)
if st.sidebar.button("🔒 Logout", use_container_width=True):
    st.session_state.user_db.get(st.session_state.logged_in_user, {})["session"] = "⚪ Offline"
    st.session_state.authenticated = False
    st.session_state.logged_in_user = None
    st.rerun()

current_user = st.session_state.logged_in_user
user_role = st.session_state.user_db.get(current_user, {}).get("role", "Student")
is_admin = "sader" in user_role.lower() or "admin" in user_role.lower()
is_finance = is_admin or "finance" in user_role.lower()
display_mode_text = "ADMIN CONTROL MODE" if is_admin else "STUDENT"

# ============================================================
# TOP HEADER (with profile picture) — only shown on the Dashboard page
# ============================================================
if page == "🏠 Dashboard":
    profile_block = f'<div class="profile-section"><img src="{img_html_src}" class="user-profile-avatar" alt="Profile"><span class="user-profile-name">Rizwan Shah</span></div>'
    st.markdown(f"""
<div class="header-container">
    <div class="header-text">
        <h2>🏛 Qabail Educational Council</h2>
        <h4>Government College University Faisalabad • Management Portal</h4>
    </div>
    {profile_block}
</div>
""", unsafe_allow_html=True)

# DASHBOARD & ADMIN FUNCTIONS
# ============================================================

# ============================================================
# MODULE: CORE UTILITY FUNCTIONS
# Data fetching, validation (email/phone/duplicate), PDF export
# ============================================================
def get_student_data():
    total = len(st.session_state.student_records)
    current = len([s for s in st.session_state.student_records if s.get("Category") == "Current Student"])
    pass_out = len([s for s in st.session_state.student_records if s.get("Category") == "Pass Out Students"])
    new_students = len([s for s in st.session_state.student_records if s.get("Category") == "New Student"])
    return {'total': total, 'current': current, 'pass_out': pass_out, 'new': new_students, 'suspended': max(0, total-current-pass_out-new_students), 'on_hold': 0}
def get_enhanced_student_records(category):
    """Get students by category with full profile data"""
    records = []
    for s in st.session_state.student_records:
        if s.get("Category") == category:
            roll = s.get("Roll No", "")
            # Merge with full profile if exists
            profile = st.session_state.student_profiles.get(roll, {})
            merged = {**s, **profile}
            records.append(merged)
    return records

def validate_email(email):
    import re
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_phone(phone):
    import re
    pattern = r'^(\+92|0)[0-9]{10}$'
    return re.match(pattern, phone) is not None

def check_duplicate_roll(roll_no, exclude_roll=None):
    for s in st.session_state.student_records:
        if s.get("Roll No") == roll_no and s.get("Roll No") != exclude_roll:
            return True
    return False

def check_duplicate_email(email, exclude_roll=None):
    for roll, profile in st.session_state.student_profiles.items():
        if profile.get("Email") == email and roll != exclude_roll:
            return True
    return False


def get_clearance_status(roll_no):
    """Returns the fund clearance record for a student, with safe defaults"""
    default = {"status": "Not Submitted", "proof_image": None, "date": None, "note": ""}
    record = st.session_state.student_fund_clearance.get(roll_no, {})
    return {**default, **record}


def add_fund_notification(message):
    """Push a new notification so everyone sees the latest fund update"""
    st.session_state.fund_notifications.insert(0, {
        "message": message,
        "timestamp": datetime.now().strftime("%d %b %Y, %I:%M %p"),
    })
    st.session_state.fund_notifications = st.session_state.fund_notifications[:10]


def generate_transaction_id():
    """Generates a sequential transaction ID like REC-9001, REC-9002 ..."""
    st.session_state.fund_ledger_counter += 1
    return f"REC-{st.session_state.fund_ledger_counter}"


def compute_payment_status(net_owed, amount_paid):
    """Auto-derives Paid / Partial / Unpaid from net owed vs amount paid"""
    if net_owed <= 0:
        return "Paid"
    if amount_paid >= net_owed:
        return "Paid"
    elif amount_paid > 0:
        return "Partial"
    else:
        return "Unpaid"


def get_ledger_status_badge(status):
    return {"Paid": "✅ Paid", "Partial": "⚠️ Partial", "Unpaid": "❌ Unpaid"}.get(status, status)


def generate_clearance_report_pdf(rows):
    """rows: list of dicts with Name, Roll No, Department, Status. Returns PDF bytes."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=30)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('ClearTitle', parent=styles['Heading1'], fontSize=20, textColor=colors.HexColor('#1E40AF'), spaceAfter=16, alignment=1)

        cleared_count = sum(1 for r in rows if r["Status"] == "Cleared")
        pending_count = len(rows) - cleared_count

        story = [
            Paragraph("QEC STUDENT FUND CLEARANCE REPORT", title_style),
            Paragraph("Government College University Faisalabad", ParagraphStyle('Sub', parent=styles['Normal'], fontSize=11, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=6)),
            Paragraph(f"Cleared: {cleared_count} &nbsp;&nbsp; | &nbsp;&nbsp; Pending: {pending_count} &nbsp;&nbsp; | &nbsp;&nbsp; Total: {len(rows)}",
                      ParagraphStyle('Stats', parent=styles['Normal'], fontSize=10, textColor=colors.HexColor('#1E293B'), alignment=1, spaceAfter=16)),
            Spacer(1, 10),
        ]

        table_data = [["Name", "Roll No", "Department", "Status"]]
        for r in rows:
            table_data.append([r["Name"], r["Roll No"], r["Department"], r["Status"]])

        t = Table(table_data, colWidths=[1.7*inch, 1.5*inch, 1.7*inch, 1.2*inch])
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
        ]
        for i, r in enumerate(rows, start=1):
            color = colors.HexColor('#D1FAE5') if r["Status"] == "Cleared" else colors.HexColor('#FEE2E2')
            style_cmds.append(('BACKGROUND', (3, i), (3, i), color))
        t.setStyle(TableStyle(style_cmds))
        story.append(t)
        story.append(Spacer(1, 20))
        story.append(Paragraph(f"<i>Generated on: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}</i>",
                                ParagraphStyle('Footer', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"PDF Error: {str(e)}")
        return None


# ============================================================
# MODULE: EVENTS MANAGEMENT - HELPER FUNCTIONS
# ============================================================
EVENT_CATEGORIES = ["Conference", "Workshop", "Training", "Seminar", "Webinar", "Competition", "Meeting", "Custom"]
EVENT_STATUSES = ["Draft", "Published", "Cancelled"]  # manual states; Upcoming/Ongoing/Completed are auto-derived


def generate_ticket_id():
    return "TCK-" + uuid.uuid4().hex[:8].upper()


# ============================================================
# MODULE: BANNER THEMES (shared by Events & Culture auto-banners)
# ============================================================
BANNER_THEMES = {
    "Royal Blue": ("#1E40AF", "#8B5CF6"),
    "Sunset Blaze": ("#F59E0B", "#EF4444"),
    "Emerald Elegance": ("#059669", "#10B981"),
    "Midnight Executive": ("#0F172A", "#334155"),
    "Royal Purple": ("#7C3AED", "#DB2777"),
    "Ocean Breeze": ("#0EA5E9", "#2563EB"),
    "Crimson Gold": ("#B91C1C", "#F59E0B"),
    "Forest Prestige": ("#14532D", "#4D7C0F"),
    "Custom": ("#1E40AF", "#8B5CF6"),
}


def hex_to_rgb(hex_color):
    hex_color = (hex_color or "#1E40AF").lstrip('#')
    if len(hex_color) != 6:
        hex_color = "1E40AF"
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def get_banner_gradient(theme_name, custom_c1=None, custom_c2=None):
    """Returns (color1, color2) hex tuple for a banner theme, custom colors if theme is Custom"""
    if theme_name == "Custom":
        return (custom_c1 or "#1E40AF", custom_c2 or "#8B5CF6")
    return BANNER_THEMES.get(theme_name, BANNER_THEMES["Royal Blue"])


def build_banner_bg_style(theme_name, custom_c1, custom_c2, banner_image):
    """Builds the CSS background style string for an auto-designed banner, with theme colors"""
    c1, c2 = get_banner_gradient(theme_name, custom_c1, custom_c2)
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    if banner_image:
        return (
            f"background-image: linear-gradient(135deg, rgba({r1},{g1},{b1},0.88), rgba({r2},{g2},{b2},0.88)), "
            f"url('data:image/jpeg;base64,{banner_image}'); background-size: cover; background-position:center;"
        )
    return f"background: linear-gradient(135deg, {c1}, {c2});"


def generate_event_id():
    return "EVT-" + uuid.uuid4().hex[:8].upper()


def add_event_notification(message):
    st.session_state.event_notifications.insert(0, {
        "message": message,
        "timestamp": datetime.now().strftime("%d %b %Y, %I:%M %p"),
    })
    st.session_state.event_notifications = st.session_state.event_notifications[:10]


def get_event_status(event):
    """Auto-derives live status from dates, unless manually set to Draft/Cancelled"""
    if event.get("manual_status") in ("Draft", "Cancelled"):
        return event["manual_status"]
    now = datetime.now()
    try:
        start = datetime.strptime(event["start_datetime"], "%Y-%m-%d %H:%M")
        end = datetime.strptime(event["end_datetime"], "%Y-%m-%d %H:%M")
    except Exception:
        return "Published"
    if now < start:
        return "Upcoming"
    elif start <= now <= end:
        return "Ongoing"
    else:
        return "Completed"


def get_active_registrations(event_id):
    return [p for p in st.session_state.event_registrations.get(event_id, []) if p["status"] == "Registered"]


def get_available_seats(event):
    active = len(get_active_registrations(event["id"]))
    return max(event.get("max_participants", 0) - active, 0)


def generate_qr_base64(data_str):
    """Generates a QR code image (base64 PNG) for a given string, e.g. ticket verification data"""
    try:
        import qrcode
        import io
        img = qrcode.make(data_str)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def generate_certificate_pdf(participant, event):
    """Generates a Certificate of Participation PDF for a 'Present' participant"""
    try:
        from reportlab.lib.pagesizes import landscape, A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
        styles = getSampleStyleSheet()

        story = [
            Spacer(1, 20),
            Paragraph("CERTIFICATE OF PARTICIPATION", ParagraphStyle('CertTitle', parent=styles['Heading1'], fontSize=30, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=10)),
            Paragraph("Qabail Educational Council — Government College University Faisalabad", ParagraphStyle('CertSub', parent=styles['Normal'], fontSize=12, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=30)),
            Paragraph("This is to certify that", ParagraphStyle('CertLine', parent=styles['Normal'], fontSize=13, alignment=1, spaceAfter=10)),
            Paragraph(participant["name"], ParagraphStyle('CertName', parent=styles['Heading1'], fontSize=24, textColor=colors.HexColor('#0F172A'), alignment=1, spaceAfter=10)),
            Paragraph(f"has successfully participated in <b>{event['name']}</b>", ParagraphStyle('CertLine2', parent=styles['Normal'], fontSize=13, alignment=1, spaceAfter=6)),
            Paragraph(f"held on {event['start_datetime']} at {event.get('venue', 'N/A')}", ParagraphStyle('CertLine3', parent=styles['Normal'], fontSize=12, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=30)),
        ]

        cert_number = f"CERT-{event['id']}-{participant['ticket_id']}"
        story.append(Paragraph(f"Certificate No: {cert_number}", ParagraphStyle('CertNo', parent=styles['Normal'], fontSize=9, alignment=1, textColor=colors.HexColor('#94A3B8'))))
        story.append(Paragraph(f"Organizer: {event.get('organizer', 'QEC Admin')}  |  Issued: {datetime.now().strftime('%B %d, %Y')}",
                                ParagraphStyle('CertFooter', parent=styles['Normal'], fontSize=9, alignment=1, textColor=colors.HexColor('#94A3B8'))))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Certificate Error: {str(e)}")
        return None


def generate_event_summary_pdf(event):
    """Final Event Report: professional PDF with event details + full participant list"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        participants = st.session_state.event_registrations.get(event["id"], [])
        active = [p for p in participants if p["status"] in ("Registered", "Waitlisted")]
        present = [p for p in participants if p.get("present")]
        absent = [p for p in active if not p.get("present")]
        attendance_pct = (len(present) / len(active) * 100) if active else 0

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=45, leftMargin=45, topMargin=45, bottomMargin=30)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("QABAIL EDUCATIONAL COUNCIL", ParagraphStyle('Org', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#64748B'), alignment=1)),
            Paragraph("FINAL EVENT REPORT", ParagraphStyle('T', parent=styles['Heading1'], fontSize=22, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=16)),
            Paragraph(event["name"], ParagraphStyle('EN', parent=styles['Heading2'], fontSize=16, alignment=1, spaceAfter=16)),
        ]

        info_data = [
            ["Event Date", event["start_datetime"]], ["Venue", event.get("venue", "N/A")],
            ["Organizer", event.get("organizer", "N/A")], ["Category", event.get("category", "N/A")],
            ["Total Seats", str(event.get("max_participants", 0))], ["Total Registrations", str(len(active))],
            ["Present", str(len(present))], ["Absent", str(len(absent))],
            ["Attendance %", f"{attendance_pct:.1f}%"],
        ]
        info_table = Table(info_data, colWidths=[2.3*inch, 3.4*inch])
        info_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
            ('FONTSIZE', (0, 0), (-1, -1), 10), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story += [info_table, Spacer(1, 20), Paragraph("Participant List", styles['Heading3']), Spacer(1, 6)]

        rows = [["#", "Name", "Email", "Department", "Status", "Present"]]
        for i, p in enumerate(participants, start=1):
            rows.append([str(i), p["name"], p["email"], p.get("department", "N/A"), p["status"], "Yes" if p.get("present") else "No"])
        if len(rows) > 1:
            part_table = Table(rows, colWidths=[0.3*inch, 1.5*inch, 1.7*inch, 1.3*inch, 0.9*inch, 0.7*inch])
            part_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('FONTSIZE', (0, 0), (-1, -1), 8), ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
            ]))
            story.append(part_table)
        else:
            story.append(Paragraph("No participants registered.", styles['Normal']))

        story.append(Spacer(1, 20))
        story.append(Paragraph(f"Report Generated: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}  |  Generated By: {current_user}",
                                ParagraphStyle('Foot', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        story.append(Paragraph("Official Record — Qabail Educational Council Management Portal",
                                ParagraphStyle('Foot2', parent=styles['Normal'], fontSize=8, textColor=colors.HexColor('#CBD5E1'), alignment=1)))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Report Error: {str(e)}")
        return None


def generate_pdf_profile(student_data, category):
    """Generate PDF profile - returns bytes"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io
        
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=30)
        
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=22, textColor=colors.HexColor('#1E40AF'), spaceAfter=20, alignment=1)
        
        story = []
        
        # Header
        story.append(Paragraph("QEC STUDENT PROFILE", title_style))
        story.append(Paragraph("Government College University Faisalabad", ParagraphStyle('SubTitle', parent=styles['Normal'], fontSize=12, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=20)))
        story.append(Spacer(1, 10))
        
        # Category Badge using Table (not backColor in ParagraphStyle)
        cat_colors = {"New Student": colors.HexColor('#DBEAFE'), "Current Student": colors.HexColor('#D1FAE5'), "Pass Out Students": colors.HexColor('#FEF3C7')}
        cat_text = {"New Student": "NEW STUDENT", "Current Student": "CURRENT STUDENT", "Pass Out Students": "PASS OUT STUDENT"}
        
        badge_data = [[Paragraph(f"<b>{cat_text.get(category, 'STUDENT')}</b>", ParagraphStyle('BadgeText', parent=styles['Normal'], fontSize=11, textColor=colors.HexColor('#1E293B'), alignment=1))]]
        badge_table = Table(badge_data, colWidths=[5.7*inch])
        badge_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), cat_colors.get(category, colors.HexColor('#E2E8F0'))),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 20),
            ('RIGHTPADDING', (0, 0), (-1, -1), 20),
        ]))
        story.append(badge_table)
        story.append(Spacer(1, 20))
        
        # Student Info Table
        data = [
            ['Field', 'Information'],
            ['Full Name', str(student_data.get('Name', 'N/A'))],
            ['Roll Number', str(student_data.get('Roll No', 'N/A'))],
            ['Department', str(student_data.get('Department', 'N/A'))],
            ['Batch', str(student_data.get('Batch', 'N/A'))],
            ['Semester', str(student_data.get('Semester', 'N/A'))],
            ['Email', str(student_data.get('Email', 'N/A'))],
            ['Phone', str(student_data.get('Phone', 'N/A'))],
            ['Agency', str(student_data.get('Agency', 'N/A'))],
            ['CGPA', str(student_data.get('CGPA', 'N/A'))],
            ['Gender', str(student_data.get('Gender', 'N/A'))],
            ['Father Name', str(student_data.get('Father_Name', 'N/A'))],
            ['CNIC', str(student_data.get('CNIC', 'N/A'))],
            ['Address', str(student_data.get('Address', 'N/A'))],
            ['Blood Group', str(student_data.get('Blood_Group', 'N/A'))],
            ['Emergency Contact', str(student_data.get('Emergency_Contact', 'N/A'))],
        ]
        
        t = Table(data, colWidths=[2.2*inch, 3.5*inch])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 11),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#F8FAFC')),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#E2E8F0')),
            ('FONTNAME', (0, 1), (0, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 1), (-1, -1), 10),
            ('TOPPADDING', (0, 1), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 12),
            ('RIGHTPADDING', (0, 0), (-1, -1), 12),
        ]))
        story.append(t)
        
        # Footer
        story.append(Spacer(1, 30))
        story.append(Paragraph(f"<i>Generated on: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}</i>", ParagraphStyle('Footer', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        story.append(Paragraph("<i>QEC Student Management System | Government College University Faisalabad</i>", ParagraphStyle('Footer2', parent=styles['Normal'], fontSize=8, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        
        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"PDF Error: {str(e)}")
        return None


# ============================================================
# MODULE: STUDENT RECORDS — "HYBRID PRO" HELPERS
# Shared functions used by all 3 category tabs (New / Current / Pass Out)
# ============================================================
STUDENT_AGENCIES = ["Bajaur Agency", "Mohmand Agency", "Khyber Agency", "Orakzai Agency",
                    "Kurram Agency", "North Waziristan Agency", "South Waziristan Agency"]


def render_profile_create_form(category, cfg, admin_mode=False):
    """Clean profile-creation form. Category is fixed by whichever tab the user is on."""
    with st.form(f"create_profile_{category}_{admin_mode}", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            f_roll = st.text_input("Roll Number *", placeholder="e.g. GCUF-2026-101")
            f_name = st.text_input("Full Name *")
            f_dept = st.text_input("Department / Class *")
            f_batch = st.text_input("Batch *", placeholder="e.g. 2026-2030")
        with c2:
            f_semester = st.text_input("Semester")
            f_mobile = st.text_input("Mobile Number")
            f_email = st.text_input("Email *")
            f_agency = st.selectbox("Agency", STUDENT_AGENCIES)
        if admin_mode:
            f_username = st.text_input("Link to Username (optional)", placeholder="student's login username")
        f_photo = st.file_uploader("Profile Photo (JPG/PNG)", type=["jpg", "jpeg", "png"])

        submitted = st.form_submit_button(f"✅ Save to {category}", use_container_width=True, type="primary")
        if submitted:
            errors = []
            if not f_roll.strip(): errors.append("Roll Number is required")
            if not f_name.strip(): errors.append("Name is required")
            if not f_dept.strip(): errors.append("Department is required")
            if not f_batch.strip(): errors.append("Batch is required")
            if not f_email.strip() or not validate_email(f_email): errors.append("A valid email is required")
            if check_duplicate_roll(f_roll.strip()): errors.append("This Roll Number already exists")
            if errors:
                for e in errors:
                    st.error(e)
            else:
                linked_username = f_username.strip() if admin_mode and f_username.strip() else current_user
                st.session_state.student_records.append({
                    "Username": linked_username, "Roll No": f_roll.strip(), "Name": f_name.strip(),
                    "Department": f_dept.strip(), "Agency": f_agency, "Batch": f_batch.strip(),
                    "Semester": f_semester.strip(), "Phone": f_mobile.strip(),
                    "Category": category, "Email": f_email.strip()
                })
                if f_photo:
                    st.session_state.student_photos[f_roll.strip()] = base64.b64encode(f_photo.read()).decode("utf-8")
                add_audit_log(f"Profile created: {f_name.strip()} ({f_roll.strip()}) — {category}")
                st.success(f"🎉 Profile saved under {category}!")
                st.balloons()
                time.sleep(1)
                st.rerun()


def render_profile_view_card(student, cfg, admin_mode=False):
    """Professional profile card with details, PDF download, and edit/delete controls."""
    roll = student.get("Roll No", "")
    photo_b64 = st.session_state.student_photos.get(roll, "")
    edit_key = f"editing_pro_{roll}"

    photo_html = (
        f'<img src="data:image/jpeg;base64,{photo_b64}" style="width:80px;height:80px;border-radius:50%;object-fit:cover;border:3px solid {cfg["color"]};">'
        if photo_b64 else
        f'<div style="width:80px;height:80px;border-radius:50%;background:{cfg["bg"]};display:flex;align-items:center;justify-content:center;font-size:32px;">👤</div>'
    )

    st.markdown(f"""
    <div style="display:flex; gap:18px; align-items:center; background:white; border:1px solid #E2E8F0;
                border-radius:16px; padding:18px 22px; box-shadow:0 4px 16px rgba(0,0,0,0.04); margin-bottom:10px;">
        {photo_html}
        <div>
            <div style="font-size:19px; font-weight:800; color:#0F172A;">{student.get('Name','N/A')}</div>
            <div style="font-size:13px; color:#64748B;">🎓 {student.get('Roll No','N/A')} &nbsp;|&nbsp; 🏫 {student.get('Department','N/A')} &nbsp;|&nbsp; 📦 {student.get('Batch','N/A')}</div>
            <span style="display:inline-block; margin-top:6px; background:{cfg['bg']}; color:{cfg['color']}; font-size:11px; font-weight:700;
                        padding:3px 10px; border-radius:10px;">{cfg['icon']} {student.get('Category','N/A')}</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

    dcol1, dcol2 = st.columns(2)
    dcol1.markdown(f"**Email:** {student.get('Email','N/A')}  \n**Phone:** {student.get('Phone','N/A')}")
    dcol2.markdown(f"**Agency:** {student.get('Agency','N/A')}  \n**Semester:** {student.get('Semester','N/A')}")

    ac1, ac2, ac3 = st.columns(3)
    with ac1:
        pdf_bytes = generate_pdf_profile(student, student.get("Category", "Current Student"))
        if pdf_bytes:
            st.download_button("📄 Download PDF", pdf_bytes, file_name=f"{roll}_profile.pdf",
                                mime="application/pdf", use_container_width=True, key=f"pdf_{roll}_{admin_mode}")
    with ac2:
        if st.button("✏️ Update", use_container_width=True, key=f"upd_{roll}_{admin_mode}"):
            st.session_state[edit_key] = not st.session_state.get(edit_key, False)
            st.rerun()
    with ac3:
        confirm_key = f"confirm_del_pro_{roll}"
        if not st.session_state.get(confirm_key):
            if st.button("🗑️ Delete", use_container_width=True, key=f"del_{roll}_{admin_mode}"):
                st.session_state[confirm_key] = True
                st.rerun()
        else:
            if st.button("✅ Confirm Delete", use_container_width=True, key=f"delconf_{roll}_{admin_mode}"):
                st.session_state.student_records = [s for s in st.session_state.student_records if s.get("Roll No") != roll]
                st.session_state.student_photos.pop(roll, None)
                add_audit_log(f"Deleted profile: {student.get('Name')} ({roll})")
                st.session_state.pop(confirm_key, None)
                st.success("Deleted!")
                time.sleep(1)
                st.rerun()

    if st.session_state.get(edit_key):
        categories_list = ["New Student", "Current Student", "Pass Out Students"]
        with st.form(f"editform_pro_{roll}"):
            e_name = st.text_input("Name", value=student.get("Name", ""))
            e_dept = st.text_input("Department", value=student.get("Department", ""))
            e_batch = st.text_input("Batch", value=student.get("Batch", ""))
            e_sem = st.text_input("Semester", value=str(student.get("Semester", "")))
            e_phone = st.text_input("Phone", value=student.get("Phone", ""))
            e_email = st.text_input("Email", value=student.get("Email", ""))
            e_agency = st.selectbox("Agency", STUDENT_AGENCIES, index=STUDENT_AGENCIES.index(student.get("Agency")) if student.get("Agency") in STUDENT_AGENCIES else 0)
            e_category = st.selectbox("Category", categories_list, index=categories_list.index(student.get("Category")) if student.get("Category") in categories_list else 0)
            e_photo = st.file_uploader("Update Photo", type=["jpg", "jpeg", "png"], key=f"editphoto_{roll}")
            fs1, fs2 = st.columns(2)
            with fs1:
                save_edit = st.form_submit_button("💾 Save Changes", use_container_width=True)
            with fs2:
                cancel_edit = st.form_submit_button("❌ Cancel", use_container_width=True)
            if save_edit:
                student["Name"], student["Department"], student["Batch"] = e_name, e_dept, e_batch
                student["Semester"], student["Phone"], student["Email"] = e_sem, e_phone, e_email
                student["Agency"], student["Category"] = e_agency, e_category
                if e_photo:
                    st.session_state.student_photos[roll] = base64.b64encode(e_photo.read()).decode("utf-8")
                add_audit_log(f"Updated profile: {e_name} ({roll})")
                st.session_state[edit_key] = False
                st.success("Updated!")
                time.sleep(1)
                st.rerun()
            if cancel_edit:
                st.session_state[edit_key] = False
                st.rerun()


# ============================================================
# MODULE: MONTHLY FUNDS "HYBRID PRO" — HELPER FUNCTIONS
# ============================================================
def get_current_month_label():
    return datetime.now().strftime("%B %Y")


def get_or_create_due_entry(roll_no, name, department="", semester="", batch=""):
    """Finds the current billing month's due entry for a student, or creates a new one — with full details"""
    month = get_current_month_label()
    for entry in st.session_state.monthly_dues_ledger:
        if entry["roll_no"] == roll_no and entry["month"] == month:
            return entry
    new_entry = {
        "id": f"DUE-{len(st.session_state.monthly_dues_ledger) + 1001}",
        "roll_no": roll_no, "name": name, "department": department, "semester": semester, "batch": batch,
        "month": month, "amount": st.session_state.monthly_due_amount,
        "status": "Unpaid", "method": None, "date": None, "mobile": None,
    }
    st.session_state.monthly_dues_ledger.append(new_entry)
    return new_entry


def add_manual_due_entry(name, roll_no, department, semester, batch, amount):
    """Lets the Finance Officer directly add a billing entry with full student details —
    without needing to wait for a profile to exist in Student Records."""
    month = get_current_month_label()
    for entry in st.session_state.monthly_dues_ledger:
        if entry["roll_no"] == roll_no and entry["month"] == month:
            return entry, False   # already exists
    new_entry = {
        "id": f"DUE-{len(st.session_state.monthly_dues_ledger) + 1001}",
        "roll_no": roll_no, "name": name, "department": department, "semester": semester, "batch": batch,
        "month": month, "amount": amount,
        "status": "Unpaid", "method": None, "date": None, "mobile": None,
    }
    st.session_state.monthly_dues_ledger.append(new_entry)
    return new_entry, True


def simulate_mobile_payment(due_entry, method, mobile):
    """Mock JazzCash/Easypaisa payment — simulates a successful payment without a real gateway"""
    due_entry["status"] = "Paid"
    due_entry["method"] = method
    due_entry["mobile"] = mobile
    due_entry["date"] = datetime.now().strftime("%Y-%m-%d %H:%M")


def generate_dues_report_pdf(entries, month):
    """Professional clearance report PDF — shows whose fund is cleared and whose is not"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        paid = [e for e in entries if e["status"] == "Paid"]
        unpaid = [e for e in entries if e["status"] != "Paid"]
        total_collected = sum(e["amount"] for e in paid)

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=45, leftMargin=45, topMargin=45, bottomMargin=30)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("QABAIL EDUCATIONAL COUNCIL", ParagraphStyle('Org', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#64748B'), alignment=1)),
            Paragraph("MONTHLY FUND CLEARANCE REPORT", ParagraphStyle('T', parent=styles['Heading1'], fontSize=20, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=6)),
            Paragraph(f"Billing Month: {month}", ParagraphStyle('M', parent=styles['Normal'], fontSize=12, alignment=1, spaceAfter=16)),
        ]
        stats = [
            ["Total Students", str(len(entries))], ["✅ Cleared (Paid)", str(len(paid))],
            ["❌ Pending (Unpaid)", str(len(unpaid))], ["Total Collected", f"Rs. {total_collected:,}"],
        ]
        st_table = Table(stats, colWidths=[2.8*inch, 2.9*inch])
        st_table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                                       ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
                                       ('FONTSIZE', (0, 0), (-1, -1), 10), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [st_table, Spacer(1, 20)]

        rows = [["Name", "Roll No", "Department", "Semester", "Amount", "Status", "Method", "Date"]]
        for e in entries:
            rows.append([e["name"], e["roll_no"], e.get("department") or "-", e.get("semester") or "-",
                         f"Rs. {e['amount']:,}", e["status"], e.get("method") or "-", e.get("date") or "-"])
        t = Table(rows, colWidths=[1.1*inch, 0.9*inch, 1*inch, 0.7*inch, 0.8*inch, 0.7*inch, 0.8*inch, 0.9*inch])
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTSIZE', (0, 0), (-1, -1), 8), ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]
        for i, e in enumerate(entries, start=1):
            color = colors.HexColor('#D1FAE5') if e["status"] == "Paid" else colors.HexColor('#FEE2E2')
            style_cmds.append(('BACKGROUND', (5, i), (5, i), color))
        t.setStyle(TableStyle(style_cmds))
        story.append(t)
        story.append(Spacer(1, 20))
        story.append(Paragraph(f"Generated: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}  |  By: {current_user}",
                                ParagraphStyle('F', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Report Error: {str(e)}")
        return None


def generate_funds_report_pdf(funds_df, yearly_target):
    """Generate Monthly Funds PDF report - returns bytes"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=30)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('FundsTitle', parent=styles['Heading1'], fontSize=20, textColor=colors.HexColor('#1E40AF'), spaceAfter=16, alignment=1)

        story = [
            Paragraph("QEC FINANCIAL REGISTRY REPORT", title_style),
            Paragraph("Government College University Faisalabad", ParagraphStyle('Sub', parent=styles['Normal'], fontSize=11, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=16)),
            Spacer(1, 10),
        ]

        total_collected = int(funds_df['Collected'].sum())
        total_expenses = int(funds_df['Expenses'].sum())
        total_balance = int(funds_df['Balance'].sum())
        achieved_pct = (total_collected / yearly_target * 100) if yearly_target else 0

        summary_data = [
            ["Total Collected", f"Rs. {total_collected:,}"],
            ["Total Expenses", f"Rs. {total_expenses:,}"],
            ["Net Balance", f"Rs. {total_balance:,}"],
            ["Yearly Target", f"Rs. {yearly_target:,}"],
            ["Target Achieved", f"{achieved_pct:.1f}%"],
        ]
        summary_table = Table(summary_data, colWidths=[2.8*inch, 2.9*inch])
        summary_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor('#1E293B')),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ]))
        story.append(summary_table)
        story.append(Spacer(1, 20))

        rows = [["Month", "Collected", "Expenses", "Balance"]]
        for _, r in funds_df.iterrows():
            rows.append([r["Month"], f"Rs. {int(r['Collected']):,}", f"Rs. {int(r['Expenses']):,}", f"Rs. {int(r['Balance']):,}"])

        month_table = Table(rows, colWidths=[1.5*inch, 1.7*inch, 1.7*inch, 1.7*inch])
        month_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(month_table)
        story.append(Spacer(1, 20))
        story.append(Paragraph(f"<i>Generated on: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}</i>",
                                ParagraphStyle('Footer', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"PDF Error: {str(e)}")
        return None


# ============================================================
# MODULE: CULTURE & SPORTS MANAGEMENT - HELPER FUNCTIONS
# ============================================================
CULTURE_CATEGORIES = ["Sports", "Cultural", "Football", "Cricket", "Volleyball", "Badminton", "Table Tennis",
                       "Chess", "Athletics", "Debate", "Speech", "Drama", "Singing", "Dance", "Painting",
                       "Photography", "Quiz", "Poetry", "Talent Show", "Custom"]
SPORTS_CATEGORIES = {"Sports", "Football", "Cricket", "Volleyball", "Badminton", "Table Tennis", "Chess", "Athletics"}
ACTIVITY_MANUAL_STATUSES = ["Draft", "Published", "Cancelled"]


def get_sindhi_culture_day(year):
    """Sindhi Culture Day is observed on the first Sunday of December each year"""
    d = datetime(year, 12, 1)
    while d.weekday() != 6:  # 6 = Sunday
        d += timedelta(days=1)
    return d


def get_pakistan_culture_calendar(year):
    """Builds the full year's list of Pakistan national/cultural days, sorted by date"""
    days = []
    for entry in st.session_state.national_culture_days:
        days.append({"name": entry["name"], "date": datetime(year, entry["month"], entry["day"])})
    sindhi_day = get_sindhi_culture_day(year)
    days.append({"name": "Sindhi Culture Day", "date": sindhi_day})
    days.sort(key=lambda x: x["date"])
    return days


def generate_activity_id():
    return "ACT-" + uuid.uuid4().hex[:8].upper()


def add_culture_notification(message):
    st.session_state.culture_notifications.insert(0, {
        "message": message, "timestamp": datetime.now().strftime("%d %b %Y, %I:%M %p"),
    })
    st.session_state.culture_notifications = st.session_state.culture_notifications[:10]


def get_activity_status(activity):
    """Auto-derives live status from date/time, unless manually set to Draft/Cancelled"""
    if activity.get("manual_status") in ("Draft", "Cancelled"):
        return activity["manual_status"]
    try:
        start = datetime.strptime(f"{activity['date']} {activity['start_time']}", "%Y-%m-%d %H:%M")
        end = datetime.strptime(f"{activity['date']} {activity['end_time']}", "%Y-%m-%d %H:%M")
    except Exception:
        return "Published"
    now = datetime.now()
    if now < start:
        return "Upcoming"
    elif start <= now <= end:
        return "Ongoing"
    else:
        return "Completed"


def get_active_culture_registrations(activity_id):
    return [p for p in st.session_state.culture_registrations.get(activity_id, []) if p["status"] == "Registered"]


def get_culture_available_seats(activity):
    active = len(get_active_culture_registrations(activity["id"]))
    return max(activity.get("max_participants", 0) - active, 0)


def is_sports_category(category):
    return category in SPORTS_CATEGORIES


def generate_culture_certificate_pdf(participant, activity, position=None):
    """Generates a Certificate for a Culture/Sports activity participant, with optional position (Winner/Runner-up etc.)"""
    try:
        from reportlab.lib.pagesizes import landscape, A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        import io

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
        styles = getSampleStyleSheet()

        position_line = f"Position: <b>{position}</b>" if position else "Certificate of Participation"

        story = [
            Spacer(1, 15),
            Paragraph("CERTIFICATE", ParagraphStyle('CT', parent=styles['Heading1'], fontSize=32, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=6)),
            Paragraph(position_line, ParagraphStyle('CP', parent=styles['Normal'], fontSize=14, textColor=colors.HexColor('#B45309') if position else colors.HexColor('#64748B'), alignment=1, spaceAfter=20)),
            Paragraph("Qabail Educational Council — Culture & Sports Wing", ParagraphStyle('CO', parent=styles['Normal'], fontSize=11, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=20)),
            Paragraph("This is awarded to", ParagraphStyle('CL', parent=styles['Normal'], fontSize=13, alignment=1, spaceAfter=10)),
            Paragraph(participant["name"], ParagraphStyle('CN', parent=styles['Heading1'], fontSize=24, textColor=colors.HexColor('#0F172A'), alignment=1, spaceAfter=10)),
            Paragraph(f"for participation in <b>{activity['name']}</b> ({activity.get('category','')})", ParagraphStyle('CL2', parent=styles['Normal'], fontSize=13, alignment=1, spaceAfter=6)),
            Paragraph(f"held on {activity.get('date','')} at {activity.get('venue','N/A')}", ParagraphStyle('CL3', parent=styles['Normal'], fontSize=12, textColor=colors.HexColor('#64748B'), alignment=1, spaceAfter=30)),
        ]
        cert_number = f"CERT-{activity['id']}-{participant['ticket_id']}"
        story.append(Paragraph(f"Certificate No: {cert_number}", ParagraphStyle('CNo', parent=styles['Normal'], fontSize=9, alignment=1, textColor=colors.HexColor('#94A3B8'))))
        story.append(Paragraph(f"Organizer: {activity.get('organizer','QEC Admin')}  |  Issued: {datetime.now().strftime('%B %d, %Y')}",
                                ParagraphStyle('CF', parent=styles['Normal'], fontSize=9, alignment=1, textColor=colors.HexColor('#94A3B8'))))
        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Certificate Error: {str(e)}")
        return None


def generate_activity_report_pdf(activity):
    """Activity Report: name, organizer, venue, date, category, seats, registrations, present/absent, attendance %"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        participants = st.session_state.culture_registrations.get(activity["id"], [])
        active = [p for p in participants if p["status"] in ("Registered", "Waitlisted")]
        present = [p for p in active if p.get("attendance") == "Present"]
        absent = [p for p in active if p.get("attendance") != "Present"]
        attendance_pct = (len(present) / len(active) * 100) if active else 0

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=45, leftMargin=45, topMargin=45, bottomMargin=30)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("ACTIVITY REPORT", ParagraphStyle('T', parent=styles['Heading1'], fontSize=20, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=14)),
            Paragraph(activity["name"], ParagraphStyle('N', parent=styles['Heading2'], fontSize=15, alignment=1, spaceAfter=14)),
        ]
        info = [
            ["Organizer", activity.get("organizer", "N/A")], ["Venue", activity.get("venue", "N/A")],
            ["Date", activity.get("date", "N/A")], ["Category", activity.get("category", "N/A")],
            ["Total Seats", str(activity.get("max_participants", 0))], ["Total Registrations", str(len(active))],
            ["Present", str(len(present))], ["Absent", str(len(absent))], ["Attendance %", f"{attendance_pct:.1f}%"],
        ]
        t = Table(info, colWidths=[2.3*inch, 3.4*inch])
        t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
                                ('FONTSIZE', (0, 0), (-1, -1), 10), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [t, Spacer(1, 16)]
        story.append(Paragraph(f"Generated: {datetime.now().strftime('%B %d, %Y')}  |  By: {current_user}",
                                ParagraphStyle('F', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Report Error: {str(e)}")
        return None


def generate_annual_culture_report_pdf():
    """Annual Culture & Sports Report: org-wide stats, teams, winners, medal/trophy summary"""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        from reportlab.lib.units import inch
        import io

        activities = [a for a in st.session_state.culture_activities if not a.get("archived")]
        sports_acts = [a for a in activities if is_sports_category(a.get("category", ""))]
        cultural_acts = [a for a in activities if not is_sports_category(a.get("category", ""))]
        total_regs = sum(len(get_active_culture_registrations(a["id"])) for a in activities)
        winners = [a for a in activities if a.get("winner")]

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=45, leftMargin=45, topMargin=45, bottomMargin=30)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("QABAIL EDUCATIONAL COUNCIL", ParagraphStyle('Org', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#64748B'), alignment=1)),
            Paragraph("ANNUAL CULTURE &amp; SPORTS REPORT", ParagraphStyle('T', parent=styles['Heading1'], fontSize=22, textColor=colors.HexColor('#1E40AF'), alignment=1, spaceAfter=6)),
            Paragraph(f"Year {datetime.now().year}", ParagraphStyle('Y', parent=styles['Normal'], fontSize=12, alignment=1, spaceAfter=20)),
        ]

        stats = [
            ["Total Activities", str(len(activities))], ["Sports Activities", str(len(sports_acts))],
            ["Cultural Activities", str(len(cultural_acts))], ["Total Registrations", str(total_regs)],
            ["Total Teams", str(len(st.session_state.culture_teams))], ["Total Matches", str(len(st.session_state.culture_matches))],
            ["Winners Declared", str(len(winners))],
        ]
        st_table = Table(stats, colWidths=[2.8*inch, 2.9*inch])
        st_table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
                                       ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
                                       ('FONTSIZE', (0, 0), (-1, -1), 10), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [st_table, Spacer(1, 20), Paragraph("Winners &amp; Achievements", styles['Heading3']), Spacer(1, 6)]

        if winners:
            wrows = [["Activity", "Winner", "Runner-up", "Third"]]
            for a in winners:
                wrows.append([a["name"], a.get("winner", "-"), a.get("runner_up", "-"), a.get("third", "-")])
            wt = Table(wrows, colWidths=[2*inch, 1.6*inch, 1.6*inch, 1.6*inch])
            wt.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E40AF')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                                     ('FONTSIZE', (0, 0), (-1, -1), 9), ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
                                     ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')])]))
            story.append(wt)
        else:
            story.append(Paragraph("No winners declared yet.", styles['Normal']))

        story.append(Spacer(1, 20))
        story.append(Paragraph(f"Report Generated: {datetime.now().strftime('%B %d, %Y at %I:%M %p')}  |  Generated By: {current_user}",
                                ParagraphStyle('F', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#94A3B8'), alignment=1)))
        story.append(Paragraph("Official Record — Qabail Educational Council Management Portal",
                                ParagraphStyle('F2', parent=styles['Normal'], fontSize=8, textColor=colors.HexColor('#CBD5E1'), alignment=1)))
        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
    except Exception as e:
        st.error(f"Report Error: {str(e)}")
        return None


# ============================================================
# MODULE: STUDENT PROFILE CARD
# Renders one student's full profile (photo, badge, and detail grid)
# ============================================================
def render_student_profile_card(student, category):
    """Render a beautiful student profile card"""
    roll = student.get("Roll No", "")
    photo_b64 = st.session_state.student_photos.get(roll, "")
    photo_html = (
        f'<img src="data:image/jpeg;base64,{photo_b64}" class="profile-avatar">'
        if photo_b64
        else '<div class="profile-avatar" style="background:linear-gradient(135deg,#3B82F6,#8B5CF6);'
             'display:flex;align-items:center;justify-content:center;color:white;font-size:36px;">👤</div>'
    )

    badge_class = (
        "badge-new" if category == "New Student"
        else "badge-current" if category == "Current Student"
        else "badge-passout"
    )

    # Merge basic record with the extended profile (if it exists)
    profile = st.session_state.student_profiles.get(roll, {})
    merged = {**student, **profile}

    fields = [
        ("Roll No", merged.get("Roll No", "N/A")),
        ("Department", merged.get("Department", "N/A")),
        ("Batch", merged.get("Batch", "N/A")),
        ("Semester", merged.get("Semester", "N/A")),
        ("Email", merged.get("Email", "N/A")),
        ("Phone", merged.get("Phone", "N/A")),
        ("Agency", merged.get("Agency", "N/A")),
        ("CGPA", merged.get("CGPA", "N/A")),
        ("Gender", merged.get("Gender", "N/A")),
        ("Father Name", merged.get("Father_Name", "N/A")),
        ("CNIC / B-Form", merged.get("CNIC", "N/A")),
        ("Blood Group", merged.get("Blood_Group", "N/A")),
        ("Emergency Contact", merged.get("Emergency_Contact", "N/A")),
        ("LinkedIn", merged.get("LinkedIn", "N/A")),
    ]

    fields_html = "".join(
        f'<div class="profile-field"><label>{label}</label><value>{value}</value></div>'
        for label, value in fields
    )

    st.markdown(f"""
    <div class="student-profile-card">
        <div class="profile-header">
            {photo_html}
            <div class="profile-info">
                <h3>{merged.get("Name", "N/A")}</h3>
                <span class="profile-badge {badge_class}">{category}</span>
            </div>
        </div>
        <div class="profile-grid">
            {fields_html}
        </div>
    </div>
    """, unsafe_allow_html=True)

    if merged.get("Address"):
        st.markdown(f"**Address:** {merged.get('Address')}")
    if merged.get("Skills"):
        st.markdown(f"**Skills:** {merged.get('Skills')}")


# ============================================================
# MODULE: SELF-SERVICE STUDENT PROFILE (student enters/saves their own data)
# Classic "Student Management System" style: left = form panel, right = record table
# ============================================================
def render_my_student_profile():
    agencies = ["Kurram Agency", "Khyber Agency", "North Waziristan", "South Waziristan", "Bajaur", "Mohmand", "Orakzai"]
    my_record = next((s for s in st.session_state.student_records if s.get("Username") == current_user), None)
    roll = my_record.get("Roll No", "") if my_record else ""
    profile = st.session_state.student_profiles.get(roll, {}) if my_record else {}
    merged = {**my_record, **profile} if my_record else {}

    st.markdown('<div class="legacy-title-bar">🎓 Student Management System</div>', unsafe_allow_html=True)

    col_form, col_table = st.columns([1, 1.4])

    with col_form:
        st.markdown('<div class="legacy-form-header">📝 My Profile Details</div>', unsafe_allow_html=True)
        with st.container():
            st.markdown('<span class="legacy-form-marker"></span>', unsafe_allow_html=True)
            with st.form("my_profile_form"):
                f_roll = st.text_input("Serial No / Roll Number *", value=merged.get("Roll No", roll), disabled=bool(my_record))
                f_name = st.text_input("Name *", value=merged.get("Name", ""))
                f_dept = st.text_input("Class / Department *", value=merged.get("Department", ""))
                f_batch = st.text_input("Batch Name *", value=merged.get("Batch", ""))
                f_sem = st.text_input("Semester", value=str(merged.get("Semester", "")))
                f_mobile = st.text_input("Mobile", value=merged.get("Phone", ""))
                f_email = st.text_input("Email *", value=merged.get("Email", ""))
                f_agency = st.selectbox("Agency", agencies, index=agencies.index(merged.get("Agency")) if merged.get("Agency") in agencies else 0)
                status_options = ["Current Student", "Pass Out Students"]
                f_status = st.selectbox("Status *", status_options,
                                         index=status_options.index(merged.get("Category")) if merged.get("Category") in status_options else 0)
                f_photo = st.file_uploader("Photo (JPG/PNG)", type=["jpg", "jpeg", "png"])

                b1, b2 = st.columns(2)
                save_clicked = b1.form_submit_button("💾 " + ("Update" if my_record else "Add"), use_container_width=True, type="primary")
                delete_clicked = b2.form_submit_button("🗑️ Delete", use_container_width=True, disabled=not bool(my_record))

                if save_clicked:
                    errors = []
                    if not f_name.strip(): errors.append("Name is required")
                    if not f_roll.strip(): errors.append("Roll number is required")
                    if not f_dept.strip(): errors.append("Class/Department is required")
                    if not f_batch.strip(): errors.append("Batch is required")
                    if not f_email.strip() or not validate_email(f_email): errors.append("A valid email is required")
                    if not my_record and any(s.get("Roll No") == f_roll.strip() for s in st.session_state.student_records):
                        errors.append("This Roll Number already exists")
                    if errors:
                        for e in errors:
                            st.error(e)
                    else:
                        if my_record:
                            my_record["Name"] = f_name.strip()
                            my_record["Department"] = f_dept.strip()
                            my_record["Batch"] = f_batch.strip()
                            my_record["Email"] = f_email.strip()
                            my_record["Agency"] = f_agency
                            my_record["Category"] = f_status
                        else:
                            st.session_state.student_records.append({
                                "Username": current_user, "Roll No": f_roll.strip(), "Name": f_name.strip(),
                                "Department": f_dept.strip(), "Agency": f_agency, "Batch": f_batch.strip(),
                                "Category": f_status, "Email": f_email.strip()
                            })
                        st.session_state.student_profiles.setdefault(f_roll.strip(), {})
                        st.session_state.student_profiles[f_roll.strip()].update({"Semester": f_sem, "Phone": f_mobile, "Email": f_email.strip()})
                        if f_photo:
                            st.session_state.student_photos[f_roll.strip()] = base64.b64encode(f_photo.read()).decode("utf-8")
                        st.success("✅ Saved permanently!")
                        st.rerun()

                if delete_clicked and my_record:
                    st.session_state.student_records.remove(my_record)
                    st.session_state.student_profiles.pop(roll, None)
                    st.session_state.student_photos.pop(roll, None)
                    st.success("Record deleted.")
                    st.rerun()

    with col_table:
        st.markdown('<div class="legacy-table-header">🔍 My Record</div>', unsafe_allow_html=True)
        with st.container():
            st.markdown('<span class="legacy-table-marker"></span>', unsafe_allow_html=True)
            if my_record:
                photo_b64 = st.session_state.student_photos.get(roll, "")
                pc1, pc2 = st.columns([1, 3])
                with pc1:
                    if photo_b64:
                        st.markdown(f'<img src="data:image/jpeg;base64,{photo_b64}" style="width:70px;height:70px;border-radius:50%;object-fit:cover;">', unsafe_allow_html=True)
                    else:
                        st.markdown('<div style="width:70px;height:70px;border-radius:50%;background:linear-gradient(135deg,#3B82F6,#8B5CF6);display:flex;align-items:center;justify-content:center;color:white;font-size:28px;">👤</div>', unsafe_allow_html=True)
                with pc2:
                    st.markdown(f"**{merged.get('Name','')}**  \n{merged.get('Category','Current Student')}")
                table_rows = [{
                    "Sl.No": 1, "Name": merged.get("Name", ""), "Class": merged.get("Department", ""),
                    "Batch": merged.get("Batch", ""), "Semester": merged.get("Semester", ""),
                    "Mobile": merged.get("Phone", ""), "Agency": merged.get("Agency", "")
                }]
                st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)
            else:
                st.info("You don't have a record yet. Fill in the form on the left and click 'Add' — the record will then appear here in the table.")


# ============================================================
# MODULE: STUDENT PORTAL RENDERER (fixed - single correct version)
# Student dashboard stats, search/filter, profile view, edit form,
# student list, and add-new-student form
# ============================================================
def render_student_portal(category, icon, badge_class):
    """Render a complete student portal with dashboard, list, forms, and 
    profiles"""
    
    students = get_enhanced_student_records(category)
    
    # ===== DASHBOARD STATS =====
    st.markdown("---")
    st.markdown(f"### {icon} {category} Portal Dashboard")
    
    # Get unique values for filters
    all_depts = sorted(list(set([s.get("Department", "") for s in students if s.get("Department")]))) if students else []
    all_batches = sorted(list(set([s.get("Batch", "") for s in students if s.get("Batch")]))) if students else []
    all_agencies = sorted(list(set([s.get("Agency", "") for s in students if s.get("Agency")]))) if students else []
    
    stats_col1, stats_col2, stats_col3, stats_col4 = st.columns(4)
    stats_col1.metric("Total Students", len(students))
    stats_col2.metric("Departments", len(all_depts))
    stats_col3.metric("Batches", len(all_batches))
    stats_col4.metric("Agencies", len(all_agencies))
    
    # ===== SEARCH & FILTERS =====
    st.markdown("---")
    search_col1, search_col2, search_col3, search_col4 = st.columns([2, 1, 1, 1])
    
    with search_col1:
        search_query = st.text_input("🔍 Search by Name, Roll No, or Email", key=f"search_{category}")
    with search_col2:
        filter_dept = st.selectbox("Department", ["All"] + all_depts, key=f"dept_{category}")
    with search_col3:
        filter_batch = st.selectbox("Batch", ["All"] + all_batches, key=f"batch_{category}")
    with search_col4:
        filter_agency = st.selectbox("Agency", ["All"] + all_agencies, key=f"agency_{category}")
    
    # Filter students
    filtered = students.copy()
    if search_query:
        search_lower = search_query.lower()
        filtered = [s for s in filtered if (
            search_lower in str(s.get("Name", "")).lower() or
            search_lower in str(s.get("Roll No", "")).lower() or
            search_lower in str(s.get("Email", "")).lower()
        )]
    if filter_dept != "All":
        filtered = [s for s in filtered if s.get("Department") == filter_dept]
    if filter_batch != "All":
        filtered = [s for s in filtered if s.get("Batch") == filter_batch]
    if filter_agency != "All":
        filtered = [s for s in filtered if s.get("Agency") == filter_agency]
    
    # Sort options
    sort_col1, sort_col2 = st.columns([1, 3])
    with sort_col1:
        sort_by = st.selectbox("Sort By", ["Name A-Z", "Roll Number", "Latest Added"], key=f"sort_{category}")
    
    if sort_by == "Name A-Z":
        filtered.sort(key=lambda x: str(x.get("Name", "")).lower())
    elif sort_by == "Roll Number":
        filtered.sort(key=lambda x: str(x.get("Roll No", "")))
    # Latest Added - keep original order (append order)
    
    # ===== VIEW: STUDENT PROFILE =====
    if st.session_state.get("selected_student_roll"):
        student = next((s for s in students if s.get("Roll No") == st.session_state.selected_student_roll), None)
        if student:
            st.markdown("---")
            c1, c2 = st.columns([1, 3])
            with c1:
                if st.button("⬅️ Back to List", use_container_width=True):
                    st.session_state.selected_student_roll = None
                    st.rerun()
            with c2:
                st.markdown(f"### Profile: {student.get('Name', 'N/A')}")
                acc_status = st.session_state.user_db.get(student.get("Username", ""), {}).get("status", "N/A")
                status_emoji = "🟢" if acc_status == "Active" else ("🔴" if acc_status == "Blocked" else "⚪")
                st.caption(f"{status_emoji} Account Status: **{acc_status}**")
            
            render_student_profile_card(student, category)
            
            # Action buttons
            act_col1, act_col2, act_col3, act_col4 = st.columns(4)
            with act_col1:
                if st.button("✏️ Edit Profile", use_container_width=True, key=f"edit_{student.get('Roll No')}"):
                    st.session_state.edit_student_roll = student.get("Roll No")
                    st.rerun()
            with act_col2:
                pdf_data = generate_pdf_profile(student, category)
                if pdf_data:
                    st.download_button("📄 Download PDF", pdf_data, 
                                     file_name=f"{category.replace(' ', '_')}_{student.get('Roll No', 'N/A')}.pdf",
                                     mime="application/pdf", use_container_width=True)
                else:
                    st.button("📄 Download PDF", disabled=True, use_container_width=True)
            with act_col3:
                confirm_key = f"confirm_del_{student.get('Roll No')}"
                if not st.session_state.get(confirm_key):
                    if st.button("🗑️ Delete", use_container_width=True, key=f"del_{student.get('Roll No')}"):
                        if is_admin:
                            st.session_state[confirm_key] = True
                            st.rerun()
                        else:
                            st.error("Admin only!")
                else:
                    st.warning(f"⚠️ Confirm delete {student.get('Name')}?")
                    dc1, dc2 = st.columns(2)
                    with dc1:
                        if st.button("✅ Yes, Delete", use_container_width=True, key=f"delyes_{student.get('Roll No')}"):
                            st.session_state.student_records = [s for s in st.session_state.student_records if s.get("Roll No") != student.get("Roll No")]
                            st.session_state.student_profiles.pop(student.get("Roll No"), None)
                            add_audit_log(f"Deleted student record: {student.get('Name')} ({student.get('Roll No')})")
                            st.session_state.selected_student_roll = None
                            st.session_state.pop(confirm_key, None)
                            st.success("Student deleted!")
                            time.sleep(1)
                            st.rerun()
                    with dc2:
                        if st.button("❌ Cancel", use_container_width=True, key=f"delno_{student.get('Roll No')}"):
                            st.session_state.pop(confirm_key, None)
                            st.rerun()
            with act_col4:
                if st.button("🔄 Change Category", use_container_width=True, key=f"cat_{student.get('Roll No')}"):
                    if is_admin:
                        new_cat = st.selectbox("New Category", ["Current Student", "Pass Out Students"], key=f"newcat_{student.get('Roll No')}")
                        if st.button("Confirm Change", key=f"confirmcat_{student.get('Roll No')}"):
                            for s in st.session_state.student_records:
                                if s.get("Roll No") == student.get("Roll No"):
                                    s["Category"] = new_cat
                            add_audit_log(f"Changed category for {student.get('Name')} ({student.get('Roll No')}) to {new_cat}")
                            st.success("Category updated!")
                            st.rerun()
                    else:
                        st.error("Admin only!")
            return
        else:
            st.session_state.selected_student_roll = None
    
    # ===== VIEW: EDIT FORM =====
    if st.session_state.get("edit_student_roll"):
        student = next((s for s in students if s.get("Roll No") == st.session_state.edit_student_roll), None)
        if student and is_admin:
            st.markdown("---")
            st.markdown(f"### ✏️ Edit Student: {student.get('Name', 'N/A')}")
            
            with st.form(f"edit_form_{student.get('Roll No')}"):
                ec1, ec2 = st.columns(2)
                with ec1:
                    edit_name = st.text_input("Full Name", value=student.get("Name", ""))
                    edit_roll = st.text_input("Roll No", value=student.get("Roll No", ""), disabled=True)
                    edit_dept = st.text_input("Department", value=student.get("Department", ""))
                    edit_batch = st.text_input("Batch", value=student.get("Batch", ""))
                    edit_sem = st.text_input("Semester", value=student.get("Semester", "1"))
                with ec2:
                    edit_email = st.text_input("Email", value=student.get("Email", ""))
                    edit_phone = st.text_input("Phone", value=student.get("Phone", ""))
                    edit_agency = st.selectbox("Agency", ["Kurram Agency", "Khyber Agency", "North Waziristan", "South Waziristan", "Bajaur", "Mohmand", "Orakzai"], 
                                              index=["Kurram Agency", "Khyber Agency", "North Waziristan", "South Waziristan", "Bajaur", "Mohmand", "Orakzai"].index(student.get("Agency", "Kurram Agency")) if student.get("Agency") in ["Kurram Agency", "Khyber Agency", "North Waziristan", "South Waziristan", "Bajaur", "Mohmand", "Orakzai"] else 0)
                    edit_cgpa = st.text_input("CGPA", value=student.get("CGPA", ""))
                    edit_gender = st.selectbox("Gender", ["Male", "Female", "Other"], index=["Male", "Female", "Other"].index(student.get("Gender", "Male")) if student.get("Gender") in ["Male", "Female", "Other"] else 0)
                
                edit_father = st.text_input("Father Name", value=student.get("Father_Name", ""))
                edit_cnic = st.text_input("CNIC/B-Form", value=student.get("CNIC", ""))
                edit_address = st.text_area("Address", value=student.get("Address", ""))
                edit_blood = st.selectbox("Blood Group", ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-", "N/A"], 
                                          index=["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-", "N/A"].index(student.get("Blood_Group", "N/A")) if student.get("Blood_Group") in ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-", "N/A"] else 8)
                edit_emergency = st.text_input("Emergency Contact", value=student.get("Emergency_Contact", ""))
                
                edit_photo = st.file_uploader("Update Profile Photo (JPG/PNG)", type=["jpg", "jpeg", "png"], key=f"edit_photo_{student.get('Roll No')}")
                
                col_save, col_cancel = st.columns(2)
                with col_save:
                    save_edit = st.form_submit_button("💾 Save Changes", use_container_width=True)
                with col_cancel:
                    cancel_edit = st.form_submit_button("❌ Cancel", use_container_width=True)
                
                if save_edit:
                    # Update basic record
                    for s in st.session_state.student_records:
                        if s.get("Roll No") == student.get("Roll No"):
                            s["Name"] = edit_name
                            s["Department"] = edit_dept
                            s["Batch"] = edit_batch
                            s["Agency"] = edit_agency
                    
                    # Update full profile
                    st.session_state.student_profiles[student.get("Roll No")] = {
                        "Name": edit_name,
                        "Roll No": edit_roll,
                        "Department": edit_dept,
                        "Batch": edit_batch,
                        "Semester": edit_sem,
                        "Email": edit_email,
                        "Phone": edit_phone,
                        "Agency": edit_agency,
                        "CGPA": edit_cgpa,
                        "Gender": edit_gender,
                        "Father_Name": edit_father,
                        "CNIC": edit_cnic,
                        "Address": edit_address,
                        "Blood_Group": edit_blood,
                        "Emergency_Contact": edit_emergency,
                    }
                    
                    # Save photo
                    if edit_photo:
                        import base64
                        photo_bytes = edit_photo.read()
                        st.session_state.student_photos[student.get("Roll No")] = base64.b64encode(photo_bytes).decode()
                    
                    st.session_state.edit_student_roll = None
                    add_audit_log(f"Updated student profile: {edit_name} ({edit_roll})")
                    st.success("Profile updated successfully!")
                    time.sleep(1)
                    st.rerun()
                
                if cancel_edit:
                    st.session_state.edit_student_roll = None
                    st.rerun()
            return
        else:
            st.session_state.edit_student_roll = None
    
    # ===== VIEW: STUDENT LIST =====
    st.markdown("---")
    lc1, lc2 = st.columns([3, 1])
    with lc1:
        st.markdown(f"#### 📋 Student List ({len(filtered)} found)")
    with lc2:
        if is_admin and filtered:
            export_df = pd.DataFrame(filtered)
            csv_bytes = export_df.to_csv(index=False).encode("utf-8")
            st.download_button("⬇️ Export CSV", csv_bytes, file_name=f"{category.replace(' ', '_')}_records.csv",
                                mime="text/csv", use_container_width=True)

    if not filtered:
        st.info(f"📭 No {category.lower()} found. Add students using the form below.")
    else:
        for student in filtered:
            roll = student.get("Roll No", "N/A")
            name = student.get("Name", "N/A")
            dept = student.get("Department", "N/A")
            batch = student.get("Batch", "N/A")
            acc_status = st.session_state.user_db.get(student.get("Username", ""), {}).get("status", "N/A")
            status_emoji = "🟢" if acc_status == "Active" else ("🔴" if acc_status == "Blocked" else "⚪")

            col1, col2, col3 = st.columns([3, 2, 2])
            with col1:
                st.markdown(f"**{name}**  \n`{roll}` | {dept}")
            with col2:
                st.caption(f"Batch: {batch} | Agency: {student.get('Agency', 'N/A')}")
                st.caption(f"{status_emoji} {acc_status}")
            with col3:
                if st.button("👁️ View", key=f"view_{roll}", use_container_width=True):
                    st.session_state.selected_student_roll = roll
                    st.rerun()
    
    # ===== ADD NEW STUDENT FORM =====
    st.markdown("---")
    st.markdown(f"### ➕ Add New {category}")
    
    if not is_admin:
        st.error("🚫 Only Admin/Sader can add students.")
    else:
        with st.form(f"add_student_{category}", clear_on_submit=True):
            st.markdown('<div class="form-section-title">Required Information</div>', unsafe_allow_html=True)
            
            r1, r2 = st.columns(2)
            with r1:
                add_name = st.text_input("Full Name *", placeholder="Enter full name")
                add_roll = st.text_input("Roll Number *", placeholder="e.g. GCUF-2026-101")
                add_dept = st.text_input("Department *", placeholder="e.g. Computer Science")
                add_batch = st.text_input("Batch *", placeholder="e.g. 2026-2030")
                add_sem = st.text_input("Semester", placeholder="e.g. 1st, 2nd")
            with r2:
                add_email = st.text_input("Email Address *", placeholder="student@email.com")
                add_phone = st.text_input("Mobile Number *", placeholder="03XX-XXXXXXX")
                add_agency = st.selectbox("Agency / Origin *", ["Kurram Agency", "Khyber Agency", "North Waziristan", "South Waziristan", "Bajaur", "Mohmand", "Orakzai"])
                add_cgpa = st.text_input("CGPA", placeholder="e.g. 3.5")
                add_gender = st.selectbox("Gender", ["Male", "Female", "Other"])
            
            st.markdown('<div class="form-section-title">Optional Information</div>', unsafe_allow_html=True)
            
            o1, o2 = st.columns(2)
            with o1:
                add_father = st.text_input("Father Name", placeholder="Enter father name")
                add_cnic = st.text_input("CNIC / B-Form", placeholder="XXXXX-XXXXXXX-X")
                add_dob = st.date_input("Date of Birth", value=None)
                add_blood = st.selectbox("Blood Group", ["N/A", "A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"])
            with o2:
                add_address = st.text_area("Address", placeholder="Enter complete address")
                add_emergency = st.text_input("Emergency Contact", placeholder="03XX-XXXXXXX")
                add_linkedin = st.text_input("LinkedIn Profile", placeholder="https://linkedin.com/in/...")
                add_skills = st.text_area("Skills", placeholder="e.g. Python, Web Development, Communication")
            
            add_photo = st.file_uploader("Upload Profile Photo (JPG/PNG)", type=["jpg", "jpeg", "png"])
            
            # Validation display
            validation_errors = []
            if not add_name.strip():
                validation_errors.append("Full Name required")
            if not add_roll.strip():
                validation_errors.append("Roll Number required")
            if not add_dept.strip():
                validation_errors.append("Department required")
            if not add_batch.strip():
                validation_errors.append("Batch required")
            if add_email and not validate_email(add_email):
                validation_errors.append("Invalid email format")
            if add_phone and not validate_phone(add_phone):
                validation_errors.append("Invalid phone (use 03XX-XXXXXXX or +92XXXXXXXXXX)")
            if check_duplicate_roll(add_roll):
                validation_errors.append("Roll Number already exists")
            if add_email and check_duplicate_email(add_email):
                validation_errors.append("Email already registered")
            
            if validation_errors:
                for err in validation_errors:
                    st.error(f"❌ {err}")
            
            submitted = st.form_submit_button(f"💾 Save {category}", use_container_width=True, type="primary")
            
            if submitted:
                if validation_errors:
                    st.error("Please fix errors above before saving.")
                else:
                    # Add to records
                    st.session_state.student_records.append({
                        "Username": add_roll,
                        "Roll No": add_roll,
                        "Name": add_name,
                        "Department": add_dept,
                        "Agency": add_agency,
                        "Batch": add_batch,
                        "Category": category
                    })
                    
                    # Add full profile
                    st.session_state.student_profiles[add_roll] = {
                        "Name": add_name,
                        "Roll No": add_roll,
                        "Department": add_dept,
                        "Batch": add_batch,
                        "Semester": add_sem,
                        "Email": add_email,
                        "Phone": add_phone,
                        "Agency": add_agency,
                        "CGPA": add_cgpa,
                        "Gender": add_gender,
                        "Father_Name": add_father,
                        "CNIC": add_cnic,
                        "Address": add_address,
                        "Blood_Group": add_blood,
                        "Emergency_Contact": add_emergency,
                        "LinkedIn": add_linkedin,
                        "Skills": add_skills,
                        "Registration_Date": datetime.now().strftime("%Y-%m-%d"),
                    }
                    
                    # Save photo
                    if add_photo:
                        import base64
                        photo_bytes = add_photo.read()
                        st.session_state.student_photos[add_roll] = base64.b64encode(photo_bytes).decode()
                    
                    st.success(f"✅ {add_name} successfully registered as {category}!")
                    add_audit_log(f"Added new student: {add_name} ({add_roll}) as {category}")
                    st.balloons()
                    time.sleep(2)
                    st.rerun()


def get_agency_data():
    all_agencies = ["Bajaur Agency", "Mohmand Agency", "Khyber Agency", "Orakzai Agency", "Kurram Agency", "North Waziristan Agency", "South Waziristan Agency"]
    agencies = {a: 0 for a in all_agencies}
    for s in st.session_state.student_records:
        a = s.get("Agency", "")
        if a in agencies: agencies[a] += 1
    if sum(agencies.values()) == 0:
        agencies = {"Bajaur Agency": 156, "Mohmand Agency": 134, "Khyber Agency": 198, "Orakzai Agency": 89, "Kurram Agency": 167, "North Waziristan Agency": 145, "South Waziristan Agency": 123}
    return agencies

def get_yearly_admissions():
    years = {}
    for s in st.session_state.student_records:
        batch = s.get("Batch", "2024-2028")
        start_year = batch.split("-")[0] if "-" in batch else "2024"
        years[start_year] = years.get(start_year, 0) + 1
    return dict(sorted(years.items())) if years else {"2022": 1, "2024": 1, "2026": 1}

def get_notices():
    return [
        {'icon': '📢', 'icon_bg': '#dbeafe', 'title': 'Meeting Alert: Executive Body Meeting', 'description': 'Executive body meeting scheduled for coming Sunday at GCUF main campus. All members are requested to attend.', 'date': '2026-07-05', 'type': 'info'},
        {'icon': '🏆', 'icon_bg': '#d1fae5', 'title': 'Sports Gala: QEC Cricket Team Victory', 'description': 'Congratulations to the QEC Cricket Team for winning the intra-council trophy! A celebration dinner is planned.', 'date': '2026-06-28', 'type': 'success'},
        {'icon': '📋', 'icon_bg': '#fef3c7', 'title': 'Scholarship Application Deadline Extended', 'description': 'The deadline for Fall 2026 scholarship applications has been extended to July 15, 2026.', 'date': '2026-06-25', 'type': 'warning'},
        {'icon': '🔬', 'icon_bg': '#ede9fe', 'title': 'New Research Grant Approved', 'description': 'HEC has approved a new research grant worth PKR 5M for the Computer Science department under QEC.', 'date': '2026-06-20', 'type': 'info'},
    ]

def get_recent_activity():
    now = datetime.now()
    return [
        {'time': (now - timedelta(minutes=5)).strftime('%I:%M %p'), 'title': 'Student Added', 'description': 'Ahmad Khan (PhD - CS) was added to the scholar database by Dr. Ali.', 'color': '#3b82f6'},
        {'time': (now - timedelta(hours=1)).strftime('%I:%M %p'), 'title': 'User Login', 'description': 'Administrator logged in from IP 192.168.1.105', 'color': '#10b981'},
        {'time': (now - timedelta(hours=3)).strftime('%I:%M %p'), 'title': 'Fund Approved', 'description': 'PKR 850,000 scholarship fund approved for MPhil student Sara Malik.', 'color': '#f59e0b'},
        {'time': (now - timedelta(hours=5)).strftime('%I:%M %p'), 'title': 'New Agency Registered', 'description': 'Pakistan Science Foundation (PSF) registered as a new funding agency.', 'color': '#8b5cf6'},
        {'time': (now - timedelta(hours=8)).strftime('%I:%M %p'), 'title': 'Student Status Updated', 'description': '3 students marked as Pass Out after final thesis defense clearance.', 'color': '#ef4444'},
    ]

# ============================================================
# MODULE: ADMIN FUNCTIONS
# Login, audit logs, user/student/agency/finance/notice management,
# system settings, backup-restore, ownership transfer, admin console
# ============================================================
def add_audit_log(action, user=None, status="Success"):
    st.session_state.admin_audit_logs.insert(0, {
        "date": datetime.now().strftime("%Y-%m-%d"), "time": datetime.now().strftime("%H:%M:%S"),
        "user": user or st.session_state.logged_in_user, "action": action, "ip": "192.168.1.105", "status": status
    })

def get_status_color(status):
    return {"Active": "status-active", "Blocked": "status-blocked", "Pending": "status-pending"}.get(status, "status-offline")

def render_admin_login():
    st.markdown("""
    <div class="admin-login-box">
        <div class="admin-login-icon">🔐</div>
        <h2 style="color:#1e293b; margin:0;">Super Admin Portal</h2>
        <p style="color:#64748b; margin-top:6px;">University Student Council - Secure Access</p>
    </div>
    """, unsafe_allow_html=True)
    with st.form("admin_login"):
        username = st.text_input("👤 Username", placeholder="Enter admin username")
        password = st.text_input("🔑 Password", type="password", placeholder="Enter password")
        col1, col2 = st.columns([1,1])
        with col1: st.checkbox("Remember me", value=True)
        with col2: st.markdown("<p style='text-align:right; font-size:13px; color:#3b82f6;'>Forgot Password?</p>", unsafe_allow_html=True)
        if st.form_submit_button("🔐 Secure Login", use_container_width=True):
            if username in st.session_state.user_db:
                role = st.session_state.user_db[username].get("role", "").lower()
                if "master" in role or "sader" in role or "admin" in role:
                    if password == "admin123" or password == "":
                        st.session_state.admin_logged_in = True
                        st.session_state.admin_last_login = datetime.now()
                        add_audit_log("Admin Login", username)
                        st.success("✅ Login successful!")
                        time.sleep(1)
                        st.rerun()
                    else:
                        st.session_state.admin_login_attempts += 1
                        st.error(f"❌ Wrong password! {3-st.session_state.admin_login_attempts} attempts left")
                else:
                    st.error("🚫 Not an admin!")
            else:
                st.error("❌ User not found!")

def render_access_denied():
    st.markdown("""
    <div class="admin-denied">
        <div class="admin-denied-icon">🚫</div>
        <h2 style="color:#dc2626; margin:0 0 12px 0;">Access Denied</h2>
        <p style="color:#64748b; line-height:1.6;">
            Only the <strong>Master Administrator</strong> can access this panel.<br>
            You do not have sufficient privileges.
        </p>
    </div>
    """, unsafe_allow_html=True)

def render_admin_header():
    ct = datetime.now().strftime('%A, %B %d, %Y | %I:%M %p')
    st.markdown(f"""
    <div class="admin-header">
        <h1 class="admin-header-title">⚡ Super Admin Control Center</h1>
        <p class="admin-header-subtitle">University Student Council | Government College University Faisalabad</p>
        <div class="admin-header-meta">
            <span class="admin-header-badge">📅 {ct}</span>
            <span class="admin-header-badge">🎓 Session: 2026-2027</span>
            <span class="admin-header-badge">🟢 System Online</span>
            <span class="admin-header-badge">👤 {st.session_state.logged_in_user}</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

def render_admin_dashboard():
    qa_col1, qa_col2, qa_col3 = st.columns([3, 1, 1])
    with qa_col2:
        if st.button("➕ Add New Admin", use_container_width=True, type="primary"):
            st.session_state["show_add_user_form"] = True
            st.session_state["prefill_admin_role"] = True
            st.info("👉 Now click the '👥 Users' tab above — the 'Add New Admin' form will already be open for you.")
    with qa_col3:
        if st.button("💰 Add Finance Officer", use_container_width=True, type="primary"):
            st.session_state["show_add_user_form"] = True
            st.session_state["prefill_finance_role"] = True
            st.info("👉 Now click the '👥 Users' tab above — the 'Add Finance Officer' form will already be open for you.")
    sd = get_student_data()
    tu = len(st.session_state.user_db)
    tf = sum(f["Balance"] for f in st.session_state.funds_db)
    li = sum(1 for u in st.session_state.user_db.values() if "🟢" in u.get("session", ""))
    metrics = [('👥', f"{tu}", 'Total Users', 'kpi-blue'), ('🎓', f"{sd['total']}", 'Students', 'kpi-green'), ('⚡', f"{sd['current']}", 'Current', 'kpi-teal'), ('🎓', f"{sd['pass_out']}", 'Pass Out', 'kpi-orange'), ('🏢', '7', 'Agencies', 'kpi-purple'), ('📢', '4', 'Notices', 'kpi-red'), ('⏳', '5', 'Pending', 'kpi-blue'), ('💰', f"Rs. {tf:,}", 'Funds', 'kpi-green'), ('🔐', f"{li}", 'Online', 'kpi-teal'), ('📊', '98%', 'Health', 'kpi-purple')]
    for i in range(0, len(metrics), 5):
        cols = st.columns(5)
        for j, (icon, val, lbl, color) in enumerate(metrics[i:i+5]):
            with cols[j]:
                st.markdown(f'<div class="admin-metric-card {color}"><div class="kpi-icon">{icon}</div><div class="admin-metric-value">{val}</div><div class="admin-metric-label">{lbl}</div></div>', unsafe_allow_html=True)
    st.markdown("---")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="admin-chart-card">', unsafe_allow_html=True)
        st.markdown("#### 📈 User Growth")
        fig = go.Figure(data=[go.Scatter(x=['Jan','Feb','Mar','Apr','May','Jun'], y=[12,18,25,32,38,45], mode='lines+markers', line=dict(color='#3b82f6', width=3), fill='tozeroy', fillcolor='rgba(59,130,246,0.1)')])
        fig.update_layout(height=250, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
        st.plotly_chart(fig, use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="admin-chart-card">', unsafe_allow_html=True)
        st.markdown("#### 🎓 Student Categories")
        fig = go.Figure(data=[go.Pie(labels=['Current','Pass Out','New','Suspended'], values=[sd['current'], sd['pass_out'], sd['new'], sd['suspended']], hole=0.5, marker=dict(colors=['#3b82f6','#10b981','#f59e0b','#ef4444']))])
        fig.update_layout(height=250, showlegend=True)
        st.plotly_chart(fig, use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

def render_user_management():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">👥 User Management</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns([2, 1, 1])
    search_q = c1.text_input("🔍 Search users...", placeholder="Username, name or role", key="u_search")
    filter_role = c2.selectbox("Filter", ["All", "Master Sader", "Admin", "Finance Officer", "Student", "Blocked"], key="u_filter")
    with c3:
        st.markdown("<br>", unsafe_allow_html=True)
        add_clicked = st.button("➕ Add User", use_container_width=True, key="u_add")

    if add_clicked:
        st.session_state["show_add_user_form"] = True

    if st.session_state.get("show_add_user_form"):
        with st.form("add_user_form", clear_on_submit=True):
            st.markdown("**➕ Create New User Account**")
            nu_username = st.text_input("Username")
            nu_password = st.text_input("Password", type="password")
            role_choices = ["Student", "Finance Officer", "Admin", "Master Sader"]
            prefill_admin = st.session_state.pop("prefill_admin_role", False)
            prefill_finance = st.session_state.pop("prefill_finance_role", False)
            default_role_index = role_choices.index("Admin") if prefill_admin else (role_choices.index("Finance Officer") if prefill_finance else 0)
            nu_role = st.selectbox("Role", role_choices, index=default_role_index)
            nu_status = st.selectbox("Status", ["Active", "Blocked"])
            fc1, fc2 = st.columns(2)
            with fc1:
                create_btn = st.form_submit_button("💾 Create User", use_container_width=True)
            with fc2:
                cancel_btn = st.form_submit_button("❌ Cancel", use_container_width=True)
            if create_btn:
                if not nu_username or not nu_password:
                    st.error("Username and Password are required.")
                elif nu_username in st.session_state.user_db:
                    st.error("This username already exists.")
                else:
                    st.session_state.user_db[nu_username] = {"role": nu_role, "status": nu_status, "session": "⚪ Offline", "password": hash_password(nu_password)}
                    add_audit_log(f"Created new user: {nu_username} ({nu_role})")
                    st.success(f"User '{nu_username}' created as {nu_role}!")
                    st.session_state["show_add_user_form"] = False
                    st.rerun()
            if cancel_btn:
                st.session_state["show_add_user_form"] = False
                st.rerun()

    st.markdown('<div class="admin-table-container">', unsafe_allow_html=True)
    st.markdown('<div class="admin-table-header"><h3 class="admin-table-title">All Users</h3></div>', unsafe_allow_html=True)

    shown_users = st.session_state.user_db.items()
    if search_q:
        shown_users = [(u, d) for u, d in shown_users if search_q.lower() in u.lower() or search_q.lower() in d.get("role", "").lower()]
    if filter_role != "All":
        if filter_role == "Blocked":
            shown_users = [(u, d) for u, d in shown_users if d.get("status") == "Blocked"]
        else:
            shown_users = [(u, d) for u, d in shown_users if d.get("role") == filter_role]

    for username, data in shown_users:
        sc = get_status_color(data.get("status", "Active"))
        c1, c2, c3, c4, c5, c6 = st.columns([2, 2, 2, 2, 2, 3])
        c1.markdown(f"<b>{username}</b>", unsafe_allow_html=True)
        c2.markdown(f'<span class="status-badge {sc}">{data.get("role")}</span>', unsafe_allow_html=True)
        c3.markdown(f'<span class="status-badge {sc}">{data.get("status")}</span>', unsafe_allow_html=True)
        c4.markdown(data.get("session", "⚪"))
        c5.markdown("2026-07-02")
        b1, b2, b3 = c6.columns(3)
        if b1.button("✏️", key=f"e_{username}"):
            st.session_state[f"editing_role_{username}"] = True
            st.rerun()
        if b2.button("🚫", key=f"b_{username}"):
            st.session_state.user_db[username]["status"] = "Blocked"
            add_audit_log(f"Blocked: {username}"); st.rerun()
        if b3.button("🗑️", key=f"d_{username}"):
            if username != current_user:
                del st.session_state.user_db[username]
                add_audit_log(f"Deleted: {username}"); st.rerun()

        if st.session_state.get(f"editing_role_{username}"):
            with st.form(f"edit_role_form_{username}"):
                role_options = ["Student", "Finance Officer", "Admin", "Master Sader"]
                cur_role = data.get("role", "Student")
                new_role = st.selectbox("New Role", role_options,
                                         index=role_options.index(cur_role) if cur_role in role_options else 0,
                                         key=f"newrole_{username}")
                new_status = st.selectbox("Status", ["Active", "Blocked"],
                                           index=0 if data.get("status") == "Active" else 1, key=f"newstatus_{username}")
                sc1, sc2 = st.columns(2)
                with sc1:
                    save_role = st.form_submit_button("💾 Save", use_container_width=True)
                with sc2:
                    cancel_role = st.form_submit_button("❌ Cancel", use_container_width=True)
                if save_role:
                    st.session_state.user_db[username]["role"] = new_role
                    st.session_state.user_db[username]["status"] = new_status
                    add_audit_log(f"Updated role for {username} to {new_role}")
                    st.session_state.pop(f"editing_role_{username}", None)
                    st.success(f"{username} updated!")
                    st.rerun()
                if cancel_role:
                    st.session_state.pop(f"editing_role_{username}", None)
                    st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_student_management():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">🎓 Student Management</div>', unsafe_allow_html=True)
    df = pd.DataFrame(st.session_state.student_records)
    st.dataframe(df, use_container_width=True, hide_index=True)
    c1, c2, c3 = st.columns(3)
    if c1.button("📥 Export Excel", use_container_width=True, key="s_excel"):
        st.download_button("Download", df.to_csv(index=False), "students.csv", "text/csv", key="s_dl")
    if c2.button("📄 Print", use_container_width=True, key="s_print"): st.info("Print...")
    if c3.button("🗑️ Bulk Delete", use_container_width=True, key="s_bulk"): st.warning("Select...")
    st.markdown('</div>', unsafe_allow_html=True)

def render_agency_management():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">🏢 Agency Management</div>', unsafe_allow_html=True)
    agencies = ["Bajaur Agency", "Mohmand Agency", "Khyber Agency", "Orakzai Agency", "Kurram Agency", "North Waziristan Agency", "South Waziristan Agency"]
    cols = st.columns(3)
    for i, agency in enumerate(agencies):
        with cols[i % 3]:
            count = sum(1 for s in st.session_state.student_records if s.get("Agency") == agency)
            st.markdown(f'<div class="admin-metric-card kpi-blue" style="margin-bottom:16px;"><div class="kpi-icon">🏢</div><div class="admin-metric-value">{count}</div><div class="admin-metric-label">{agency}</div></div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_finance_management():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">💰 Finance & Scholarship</div>', unsafe_allow_html=True)
    df = pd.DataFrame(st.session_state.funds_db)
    c1, c2, c3 = st.columns(3)
    c1.metric("Collected", f"Rs. {df['Collected'].sum():,}")
    c2.metric("Expenses", f"Rs. {df['Expenses'].sum():,}")
    c3.metric("Balance", f"Rs. {df['Balance'].sum():,}")
    st.dataframe(df, use_container_width=True, hide_index=True)
    fig = go.Figure(data=[go.Pie(labels=['Cleared','Pending'], values=[df['Collected'].sum(), df['Expenses'].sum()], hole=0.55, marker=dict(colors=['#10b981','#f59e0b']))])
    fig.update_layout(height=300, showlegend=True)
    st.plotly_chart(fig, use_container_width=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_notice_management():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">📢 Notice Management</div>', unsafe_allow_html=True)
    if st.button("➕ Add Notice", key="n_add"): st.info("Add form")
    for notice in get_notices():
        c1, c2, c3 = st.columns([4,1,1])
        c1.markdown(f"**{notice['icon']} {notice['title']}**")
        c1.caption(f"{notice['date']} | {notice['description'][:60]}...")
        if c2.button("📌", key=f"pin_{notice['title']}"): st.toast("Pinned")
        if c3.button("🗑️", key=f"del_{notice['title']}"): st.toast("Deleted")
    st.markdown('</div>', unsafe_allow_html=True)

def render_audit_logs():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">📋 Audit Logs</div>', unsafe_allow_html=True)
    if not st.session_state.admin_audit_logs:
        st.session_state.admin_audit_logs = [
            {"date": "2026-07-02", "time": "14:30:15", "user": "rizwan_shah", "action": "Admin Login", "ip": "192.168.1.105", "status": "Success"},
            {"date": "2026-07-02", "time": "14:25:00", "user": "asdfghj", "action": "Student Added", "ip": "192.168.1.110", "status": "Success"},
            {"date": "2026-07-02", "time": "14:10:00", "user": "unknown", "action": "Failed Login", "ip": "192.168.1.200", "status": "Failed"},
        ]
    c1, c2 = st.columns([2,1])
    with c1: st.text_input("🔍 Search logs...", placeholder="User, action, or IP", key="l_search")
    with c2:
        if st.button("📥 Export CSV", use_container_width=True, key="l_export"):
            st.download_button("Download", pd.DataFrame(st.session_state.admin_audit_logs).to_csv(index=False), "logs.csv", "text/csv", key="l_dl")
    st.markdown('<div class="admin-table-container">', unsafe_allow_html=True)
    for log in st.session_state.admin_audit_logs[:20]:
        sc = "status-active" if log["status"] == "Success" else "status-blocked"
        st.markdown(f'<div class="log-row"><div class="log-time">{log["date"]} {log["time"]}</div><div class="log-user">{log["user"]}</div><div class="log-action">{log["action"]}</div><div class="log-ip">{log["ip"]}</div><div class="log-status"><span class="status-badge {sc}">{log["status"]}</span></div></div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_system_settings():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">⚙️ System Settings</div>', unsafe_allow_html=True)
    s = st.session_state.system_settings
    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="admin-form-card">', unsafe_allow_html=True)
        st.markdown('<div class="admin-form-title">🏛 Portal</div>', unsafe_allow_html=True)
        n1 = st.text_input("Portal Name", value=s["portal_name"], key="sn1")
        n2 = st.text_input("Academic Session", value=s["academic_session"], key="sn2")
        st.markdown('</div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="admin-form-card">', unsafe_allow_html=True)
        st.markdown('<div class="admin-form-title">🔒 Security</div>', unsafe_allow_html=True)
        t1 = st.toggle("Registration Open", value=s["registration_open"], key="st1")
        t2 = st.toggle("Maintenance Mode", value=s["maintenance_mode"], key="st2")
        t3 = st.slider("Timeout (min)", 5, 60, s["session_timeout"], key="st3")
        st.markdown('</div>', unsafe_allow_html=True)
    if st.button("💾 Save Settings", type="primary", use_container_width=True, key="ss"):
        st.session_state.system_settings.update({"portal_name": n1, "academic_session": n2, "registration_open": t1, "maintenance_mode": t2, "session_timeout": t3})
        add_audit_log("Settings Updated"); st.success("✅ Saved!")
    st.markdown('</div>', unsafe_allow_html=True)

def render_backup_restore():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">💾 Backup & Restore</div>', unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="admin-form-card">', unsafe_allow_html=True)
        st.markdown('<div class="admin-form-title">📦 Backup</div>', unsafe_allow_html=True)
        if st.button("🔧 Generate Backup", use_container_width=True, key="bk"):
            st.session_state.admin_backup_history.append({"timestamp": datetime.now().isoformat()})
            add_audit_log("Backup Created"); st.success("✅ Backup done!")
        st.markdown('</div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="admin-form-card">', unsafe_allow_html=True)
        st.markdown('<div class="admin-form-title">📤 Restore</div>', unsafe_allow_html=True)
        st.file_uploader("Upload backup", type=["json"], key="up")
        if st.button("🔄 Restore", use_container_width=True, key="rs"): st.warning("⚠️ Will overwrite!")
        st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_transfer_ownership():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">👑 Annual Admin Transition</div>', unsafe_allow_html=True)
    st.caption("The Council changes every year — so a new admin can be set either by creating a brand-new account, or by promoting an existing user.")
    st.error("⚠️ CRITICAL: This action applies immediately and cannot be reversed (no undo)!")
    st.markdown('<div class="admin-form-card" style="border:2px solid #dc2626;">', unsafe_allow_html=True)
    st.markdown('<div style="background:#fef2f2; border-left:4px solid #dc2626; padding:16px; border-radius:8px; margin-bottom:20px;"><b>🔒 Single Admin Protocol:</b><br>After the transfer, your Master Admin access will end, and you will need to log in again.</div>', unsafe_allow_html=True)

    transition_mode = st.radio("How is the new Admin joining?", ["🆕 Brand New Account", "🔄 Promote Existing User"], key="transition_mode")

    if transition_mode == "🆕 Brand New Account":
        with st.form("new_admin_account_form"):
            na_username = st.text_input("New Admin's Username")
            na_password = st.text_input("New Admin's Password", type="password")
            na_password2 = st.text_input("Confirm Password", type="password")
            your_pwd = st.text_input("Your Current Password (to confirm)", type="password", key="tp_new")
            conf = st.text_input("Type 'CONFIRM' to confirm", key="tc_new")
            execute = st.form_submit_button("💥 EXECUTE TRANSFER", type="primary", use_container_width=True)

            if execute:
                current_hash = st.session_state.user_db.get(current_user, {}).get("password")
                if not na_username or not na_password:
                    st.error("The new admin's Username and Password are required.")
                elif na_username in st.session_state.user_db:
                    st.error("This username already exists — please choose another one.")
                elif na_password != na_password2:
                    st.error("Password and Confirm Password do not match.")
                elif hash_password(your_pwd) != current_hash:
                    st.error("❌ Your current password is incorrect.")
                elif conf != "CONFIRM":
                    st.error("❌ Please type 'CONFIRM' exactly.")
                else:
                    st.session_state.user_db[na_username] = {
                        "role": "Master Sader", "status": "Active", "session": "⚪ Offline",
                        "password": hash_password(na_password),
                    }
                    st.session_state.user_db[current_user]["role"] = "Executive Member"
                    add_audit_log(f"Ownership Transfer (new account): {current_user} → {na_username}")
                    st.session_state.authenticated = False
                    st.session_state.logged_in_user = None
                    st.success(f"✅ '{na_username}' is now the new Master Admin! You will need to log in again...")
                    time.sleep(2)
                    st.rerun()

    else:
        with st.form("promote_existing_form"):
            existing_candidates = [u for u in st.session_state.user_db.keys() if u != current_user]
            new_admin = st.selectbox("Which user should become the new Master Admin?", existing_candidates, key="ta")
            your_pwd = st.text_input("Your Current Password (to confirm)", type="password", key="tp")
            conf = st.text_input("Type 'CONFIRM' to confirm", key="tc")
            execute = st.form_submit_button("💥 EXECUTE TRANSFER", type="primary", use_container_width=True)

            if execute:
                current_hash = st.session_state.user_db.get(current_user, {}).get("password")
                if hash_password(your_pwd) != current_hash:
                    st.error("❌ Your current password is incorrect.")
                elif conf != "CONFIRM" or not new_admin:
                    st.error("❌ Please type 'CONFIRM' exactly and select a user.")
                else:
                    st.session_state.user_db[new_admin]["role"] = "Master Sader"
                    st.session_state.user_db[new_admin]["status"] = "Active"
                    st.session_state.user_db[current_user]["role"] = "Executive Member"
                    add_audit_log(f"Ownership Transfer (promoted): {current_user} → {new_admin}")
                    st.session_state.authenticated = False
                    st.session_state.logged_in_user = None
                    st.success(f"✅ '{new_admin}' is now the new Master Admin! You will need to log in again...")
                    time.sleep(2)
                    st.rerun()

    st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_admin_profile():
    st.markdown('<div class="admin-section">', unsafe_allow_html=True)
    st.markdown('<div class="admin-section-title">👤 Profile</div>', unsafe_allow_html=True)
    c1, c2 = st.columns([1,2])
    with c1:
        st.markdown(f'<div style="text-align:center; padding:24px;"><div style="width:120px; height:120px; background:linear-gradient(135deg,#1e3a5f,#2563eb); border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:48px; margin:0 auto 16px;">👤</div><h3 style="margin:0; color:#1e293b;">{current_user.replace("_"," ").title()}</h3><p style="color:#64748b;">{st.session_state.user_db.get(current_user,{}).get("role","User")}</p></div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="admin-form-card">', unsafe_allow_html=True)
        st.text_input("Full Name", value=current_user.replace("_", " ").title(), key="pn")
        st.text_input("Email", value=f"{current_user}@usc.edu.pk", key="pe")
        st.text_input("Phone", value="+92 300 1234567", key="pp")
        st.markdown('<div class="admin-form-title" style="margin-top:24px;">🔐 Password</div>', unsafe_allow_html=True)
        st.text_input("Current", type="password", key="pc")
        st.text_input("New", type="password", key="pnw")
        if st.button("💾 Update", use_container_width=True, key="pu"):
            add_audit_log("Profile Updated"); st.success("✅ Updated!")
        st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_admin_console():
    if not is_admin:
        render_access_denied()
        return
    render_admin_header()

    header_col1, header_col2 = st.columns([5, 1])
    with header_col2:
        if st.button("🚪 Logout", use_container_width=True):
            st.session_state.user_db.get(current_user, {})["session"] = "⚪ Offline"
            add_audit_log("Admin Logout")
            st.session_state.authenticated = False
            st.session_state.logged_in_user = None
            st.success("👋 Logged out!"); time.sleep(1); st.rerun()

    # ============================================================
    # Admin Console's own navigation is now in the form of tabs in the
    # MAIN CONTENT AREA — the sidebar is only for the top-level app menu,
    # so the two navigation levels don't get mixed up.
    # ============================================================
    admin_tabs = st.tabs([
        "📊 Dashboard", "👥 Users", "🎓 Students", "🏢 Agencies", "💰 Finance",
        "📢 Notices", "📋 Logs", "⚙️ Settings", "💾 Backup", "👑 Transfer", "👤 Profile"
    ])
    with admin_tabs[0]: render_admin_dashboard()
    with admin_tabs[1]: render_user_management()
    with admin_tabs[2]: render_student_management()
    with admin_tabs[3]: render_agency_management()
    with admin_tabs[4]: render_finance_management()
    with admin_tabs[5]: render_notice_management()
    with admin_tabs[6]: render_audit_logs()
    with admin_tabs[7]: render_system_settings()
    with admin_tabs[8]: render_backup_restore()
    with admin_tabs[9]: render_transfer_ownership()
    with admin_tabs[10]: render_admin_profile()

# ============================================================
# MODULE: DASHBOARD COMPONENTS
# KPI section, student/financial/agency analytics (Plotly charts),
# notices, activity timeline
# ============================================================
def render_header_banner():
    ct = datetime.now().strftime('%A, %B %d, %Y | %I:%M %p')
    st.markdown(f'<div class="dashboard-banner"><h1 class="banner-title">🏛 Qabail Educational Council</h1><p class="banner-subtitle">Executive Analytics Dashboard</p><div class="banner-meta"><div class="banner-meta-item"><span>📅 {ct}</span></div><div class="banner-meta-item"><span>🎓 Academic Session: 2026-2027</span></div></div></div>', unsafe_allow_html=True)

def render_kpi_section():
    sd = get_student_data()
    ta = len(get_agency_data())
    kpis = [
        ('TOTAL STUDENTS', '🎓', f"{sd['total']:,}", 'navy', 'Academic session 2026-2027'),
        ('CURRENT', '📖', f"{sd['current']:,}", 'green', 'Actively enrolled'),
        ('PASS OUT', '🎓', f"{sd['pass_out']:,}", 'coral', 'Graduated so far'),
        ('AGENCIES', '🏢', f"{ta}", 'blue', 'Tribal agencies covered'),
    ]
    cols = st.columns(4)
    for i, (label, icon, val, color, caption) in enumerate(kpis):
        with cols[i]:
            st.markdown(f'''<div class="kpi-v2-card">
<div class="kpi-v2-head">{label}</div>
<div class="kpi-v2-body">
<div><div class="kpi-v2-value">{val}</div><div class="kpi-v2-caption">{caption}</div></div>
<div class="kpi-v2-icon {color}">{icon}</div>
</div>
</div>''', unsafe_allow_html=True)

def render_navigation():
    items = [('📊', 'Student Analytics', 'student-analytics'), ('💰', 'Financial Analytics', 'financial-analytics'), ('🏢', 'Agency Analytics', 'agency-analytics')]
    cols = st.columns(3)
    for i, (icon, title, target) in enumerate(items):
        with cols[i]:
            st.markdown(f'<a href="#{target}" class="nav-card" style="text-decoration:none;"><div class="nav-icon">{icon}</div><div class="nav-title">{title}</div></a>', unsafe_allow_html=True)

def render_student_analytics():
    st.markdown('<div id="student-analytics" class="section-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-header"><span style="font-size:24px;">📊</span><div><h3>Student Analytics</h3><p class="section-subtitle">Enrollment status, yearly trend and category breakdown</p></div><span class="section-badge" style="margin-left:auto;">Live Data</span></div>', unsafe_allow_html=True)
    sd = get_student_data()
    # NOTE: Only charts that are directly tied to actual student_records data are kept here.
    # The "Agency Wise Students" bar was removed from here because the same data already
    # exists in more detail (chart + breakdown list) in the "Agency Analytics" section — it was a duplicate.
    # The "Scholar Distribution" (MPhil/PhD/MS) pie was also removed because those were
    # hardcoded/fake numbers with no connection to any real field in the app (student_records).
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Current vs Pass Out</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        fig = go.Figure(data=[go.Pie(labels=['Current','Pass Out'], values=[sd['current'], sd['pass_out']], hole=0.6, marker=dict(colors=['#1E1E2D','#FF8A73'], line=dict(color='white', width=3)), textinfo='percent+label')])
        fig.update_layout(showlegend=True, legend=dict(orientation='h', y=-0.2, x=0.5, xanchor='center'), margin=dict(t=5,b=45,l=10,r=10), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=220)
        fig.add_annotation(text=f"<b>{sd['total']:,}</b><br>Total", showarrow=False, font=dict(size=15, color='#1e293b'), x=0.5, y=0.5)
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Status Distribution</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        fig = go.Figure(data=[go.Bar(x=['Current','Pass Out','Suspended','On Hold'], y=[sd['current'], sd['pass_out'], sd['suspended'], sd['on_hold']], marker=dict(color=['#1E1E2D','#FF8A73','#F04452','#FFC145'], line=dict(color='white', width=2)), text=[f'{int(v):,}' for v in [sd['current'], sd['pass_out'], sd['suspended'], sd['on_hold']]], textposition='outside')])
        fig.update_layout(showlegend=False, margin=dict(t=10,b=25,l=30,r=10), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=220, yaxis=dict(gridcolor='rgba(226,232,240,0.6)', zeroline=False), xaxis=dict(showgrid=False, zeroline=False, tickangle=-15))
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)
    with c3:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">New Students Per Year</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        yr = get_yearly_admissions()
        fig = go.Figure(data=[go.Scatter(x=list(yr.keys()), y=list(yr.values()), mode='lines+markers+text', line=dict(color='#FF8A73', width=3), marker=dict(size=9, color='#1E1E2D', line=dict(color='white', width=2)), text=[f'{int(v):,}' for v in yr.values()], textposition='top center', textfont=dict(size=10, color='#64748b'), fill='tozeroy', fillcolor='rgba(255,138,115,0.12)')])
        fig.update_layout(showlegend=False, margin=dict(t=15,b=25,l=30,r=10), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=220, yaxis=dict(gridcolor='rgba(226,232,240,0.6)', zeroline=False), xaxis=dict(showgrid=False, zeroline=False))
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)

def render_financial_analytics():
    st.markdown('<div id="financial-analytics" class="section-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-header"><span style="font-size:24px;">💰</span><div><h3>Financial Analytics</h3><p class="section-subtitle">Fund status, scholarship approvals and monthly release trend</p></div><span class="section-badge" style="margin-left:auto;">Real-time</span></div>', unsafe_allow_html=True)
    fd = {'funds_cleared': 18500000, 'funds_pending': 4200000, 'scholarship_approved': 145, 'scholarship_pending': 38, 'scholarship_rejected': 12, 'monthly_release': {'Jan': 28000, 'Feb': 32000, 'Mar': 29000, 'Apr': 35000, 'May': 31000, 'Jun': 38000}}
    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Fund Status</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        fig = go.Figure(data=[go.Pie(labels=['Funds Cleared','Funds Pending'], values=[fd['funds_cleared'], fd['funds_pending']], hole=0.55, marker=dict(colors=['#6FCF97','#FF8A73'], line=dict(color='white', width=3)), textinfo='percent+label')])
        fig.add_annotation(text=f"<b>PKR {sum([fd['funds_cleared'], fd['funds_pending']])/1000:.0f}K</b><br>Total", showarrow=False, font=dict(size=14, color='#1e293b'), x=0.5, y=0.5)
        fig.update_layout(showlegend=True, legend=dict(orientation='h', y=-0.15, x=0.5, xanchor='center'), margin=dict(t=5,b=45,l=20,r=20), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=240)
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Scholarship Status</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        fig = go.Figure(data=[go.Bar(x=['Approved','Pending','Rejected'], y=[fd['scholarship_approved'], fd['scholarship_pending'], fd['scholarship_rejected']], marker=dict(color=['#6FCF97','#FFC145','#F04452'], line=dict(color='white', width=2)), text=[f'{v}' for v in [fd['scholarship_approved'], fd['scholarship_pending'], fd['scholarship_rejected']]], textposition='outside')])
        fig.update_layout(showlegend=False, margin=dict(t=10,b=25,l=40,r=20), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=240, yaxis=dict(gridcolor='rgba(226,232,240,0.6)', zeroline=False), xaxis=dict(showgrid=False, zeroline=False))
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)

    st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Monthly Fund Release (PKR)</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
    fig = go.Figure(data=[go.Scatter(x=list(fd['monthly_release'].keys()), y=list(fd['monthly_release'].values()), mode='lines+markers+text', line=dict(color='#FF8A73', width=3), marker=dict(size=8, color='#1E1E2D', line=dict(color='white', width=2)), text=[f'{v/1000:.0f}K' for v in fd['monthly_release'].values()], textposition='top center', textfont=dict(size=10, color='#64748b'), fill='tozeroy', fillcolor='rgba(255,138,115,0.12)')])
    fig.update_layout(showlegend=False, margin=dict(t=15,b=25,l=60,r=20), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=260, yaxis=dict(gridcolor='rgba(226,232,240,0.6)', zeroline=False), xaxis=dict(showgrid=False, zeroline=False))
    st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
    st.markdown('</div></div>', unsafe_allow_html=True)

def render_agency_analytics():
    st.markdown('<div id="agency-analytics" class="section-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-header"><span style="font-size:24px;">🏢</span><div><h3>Agency Analytics</h3><p class="section-subtitle">Student distribution across all tribal agencies</p></div><span class="section-badge" style="margin-left:auto;">Overview</span></div>', unsafe_allow_html=True)
    ag = get_agency_data()
    names, vals = list(ag.keys()), list(ag.values())
    total = sum(vals)
    c1, c2 = st.columns([2,1])
    with c1:
        st.markdown('<div class="chart-card-v2 mint"><div class="chart-card-v2-head">Agency Wise Student Distribution</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        fig = go.Figure(data=[go.Bar(x=names, y=vals, marker=dict(color='#1E1E2D', line=dict(color='white', width=2)), text=[f'{v} ({v/total*100:.1f}%)' for v in vals], textposition='outside')])
        fig.update_layout(showlegend=False, margin=dict(t=15,b=45,l=40,r=20), paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(family='Inter'), height=300, yaxis=dict(gridcolor='rgba(255,255,255,0.5)', zeroline=False), xaxis=dict(showgrid=False, zeroline=False, tickangle=-30))
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
        st.markdown('</div></div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="chart-card-v2"><div class="chart-card-v2-head">Agency Breakdown</div><div class="chart-card-v2-body">', unsafe_allow_html=True)
        for name, value in sorted(ag.items(), key=lambda x: x[1], reverse=True):
            pct = (value / total) * 100 if total > 0 else 0
            st.markdown(f'<div style="margin-bottom:16px;"><div style="display:flex; justify-content:space-between; margin-bottom:6px;"><span style="font-size:13px; font-weight:600; color:#1e293b;">{name}</span><span style="font-size:13px; font-weight:700; color:#FF8A73;">{value:,}</span></div><div style="background:#f1f5f9; border-radius:8px; height:8px; overflow:hidden;"><div style="background:#1E1E2D; height:100%; width:{pct}%; border-radius:8px;"></div></div><span style="font-size:11px; color:#94a3b8;">{pct:.1f}% of total</span></div>', unsafe_allow_html=True)
        st.markdown('</div></div>', unsafe_allow_html=True)

def render_notices_section():
    st.markdown('<div id="notices-section" class="section-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-header"><span style="font-size:24px;">📢</span><h3>Recent Notices & Announcements</h3><span class="section-badge">Latest</span></div>', unsafe_allow_html=True)
    for notice in get_notices():
        bc = {'info': '#3b82f6', 'success': '#10b981', 'warning': '#f59e0b'}.get(notice['type'], '#3b82f6')
        st.markdown(f'<div class="notice-card" style="border-left:4px solid {bc};"><div class="notice-icon" style="background:{notice["icon_bg"]};">{notice["icon"]}</div><div class="notice-content"><div class="notice-date">📅 {notice["date"]}</div><h4>{notice["title"]}</h4><p>{notice["description"]}</p></div></div>', unsafe_allow_html=True)

def render_activity_timeline():
    st.markdown('<div id="activity-section" class="section-anchor"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-header"><span style="font-size:24px;">📋</span><h3>Recent Activity</h3><span class="section-badge">Live Feed</span></div>', unsafe_allow_html=True)
    st.markdown('<div class="timeline-container">', unsafe_allow_html=True)
    for activity in get_recent_activity():
        st.markdown(f'<div class="timeline-item"><div class="timeline-time">🕐 {activity["time"]}</div><div class="timeline-title">{activity["title"]}</div><div class="timeline-desc">{activity["description"]}</div></div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def render_dashboard():
    render_kpi_section()
    st.markdown("<div style='margin-top:20px;'></div>", unsafe_allow_html=True)
    render_student_analytics()
    render_financial_analytics()
    render_agency_analytics()
    # "Recent Notices & Announcements" and "Recent Activity" sections (below the graphs) were removed — user request.
    st.markdown('<div style="text-align:center; padding:24px; color:#94a3b8; font-size:12px; margin-top:24px;"><p>🏛 Qabail Educational Council | Executive Analytics Dashboard | © 2026</p></div>', unsafe_allow_html=True)





# ============================================================
# MODULE: MAIN PAGE ROUTER
# Decides which page to show (based on the sidebar menu selection)
# ============================================================
if page == "🏠 Dashboard":
    render_dashboard()

elif page == "⚙️ Admin Control Panel":
    render_admin_console()

elif page == "📍 Route Guide":
    st.markdown("<div style='margin-top:8px;'></div>", unsafe_allow_html=True)
    st.markdown("<h3 style='margin-bottom:4px;'>📍 Route Guide</h3><p style='color:#64748B; margin-bottom:16px;'>Government College University Faisalabad — Location Map</p>", unsafe_allow_html=True)
    st.components.v1.html(
        '<iframe src="https://maps.google.com/maps?q=Government+College+University+Faisalabad&t=&z=15&ie=UTF8&iwloc=&output=embed" width="100%" height="650" style="border:0; border-radius:16px; box-shadow:0 8px 30px rgba(0,0,0,0.12);" allowfullscreen="" loading="lazy"></iframe>',
        height=660
    )
elif page == "👨‍🎓 Student Records":
    st.markdown("### 👨‍🎓 Student Records")
    st.markdown("<p style='color:#64748B;'>Create your profile, select a category, and download a professional PDF report.</p>", unsafe_allow_html=True)

    CATEGORY_CONFIG = [
        {"name": "New Student", "icon": "🌱", "color": "#3B82F6", "bg": "#DBEAFE"},
        {"name": "Current Student", "icon": "📖", "color": "#10B981", "bg": "#D1FAE5"},
        {"name": "Pass Out Students", "icon": "🎓", "color": "#F59E0B", "bg": "#FEF3C7"},
    ]

    my_record = next((s for s in st.session_state.student_records if s.get("Username") == current_user), None)
    sr_tabs = st.tabs([f"{c['icon']} {c['name']}" for c in CATEGORY_CONFIG])

    for sr_tab, cfg in zip(sr_tabs, CATEGORY_CONFIG):
        with sr_tab:
            category = cfg["name"]
            students_in_cat = [s for s in st.session_state.student_records if s.get("Category") == category]

            st.markdown(f"""
            <div style="background:{cfg['bg']}; border-left:5px solid {cfg['color']}; border-radius:12px; padding:14px 20px; margin-bottom:18px;">
                <span style="font-size:22px; font-weight:800; color:#0F172A;">{len(students_in_cat)}</span>
                <span style="color:#475569; margin-left:8px;">student(s) in {category}</span>
            </div>
            """, unsafe_allow_html=True)

            if not is_admin:
                # ---- Student self-service ----
                if my_record and my_record.get("Category") == category:
                    st.markdown("#### 📇 Your Profile")
                    render_profile_view_card(my_record, cfg)
                elif not my_record:
                    st.markdown(f"#### 📝 Create Your Profile — {category}")
                    render_profile_create_form(category, cfg)
                else:
                    st.info(f"ℹ️ Your profile already exists under the **{my_record.get('Category')}** category.")
            else:
                # ---- Admin view: search + list + add ----
                search_q = st.text_input("🔍 Search by name or roll number", key=f"sr_search_{category}")
                filtered = students_in_cat
                if search_q:
                    filtered = [s for s in students_in_cat if search_q.lower() in s.get("Name", "").lower()
                                or search_q.lower() in s.get("Roll No", "").lower()]

                if not filtered:
                    st.info("📭 No student found.")
                for s in filtered:
                    with st.expander(f"{cfg['icon']} {s.get('Name', 'N/A')} — {s.get('Roll No', 'N/A')}"):
                        render_profile_view_card(s, cfg, admin_mode=True)

                st.markdown("---")
                with st.expander(f"➕ Add New Student to {category}"):
                    render_profile_create_form(category, cfg, admin_mode=True)

elif page == "💰 Monthly Funds":
    st.markdown("### 💰 Monthly Funds")
    month_label = get_current_month_label()
    st.markdown(f"<p style='color:#64748B;'>Billing Month: <b>{month_label}</b> — the Finance section that clears each student's monthly fund.</p>", unsafe_allow_html=True)

    is_finance_officer = "finance" in user_role.lower()

    with st.expander("📜 Finance Rules & Permissions (click here to read)"):
        st.markdown("""
        **✅ What both Admin/Sader and Finance Officer can do:**
        - Set the due amount (Rs.) for each month
        - Enter a new student's full details (Name, Roll No, Department, Semester, Batch) and add them to the billing list
        - **"✅ Mark Cleared"** or **"↩️ Reopen"** any student's fund
        - Generate and download the Clearance Report (CSV/PDF)

        **🔄 Sirf Finance Officer:**
        - Hand over charge to the next Finance Officer when their term ends

        **🎓 A Student can only do this:**
        - View their own due status, and pay via JazzCash/Easypaisa
        """)

    can_manage_finance = is_finance_officer or is_admin

    if can_manage_finance:
        # ============================================================
        # FINANCE VIEW — both Admin/Sader and Finance Officer
        # can enter full data (Hybrid Pro access).
        # ============================================================
        all_students = st.session_state.student_records
        entries = [get_or_create_due_entry(s.get("Roll No"), s.get("Name"), s.get("Department", ""), s.get("Semester", ""), s.get("Batch", "")) for s in all_students]

        paid_entries = [e for e in entries if e["status"] == "Paid"]
        unpaid_entries = [e for e in entries if e["status"] != "Paid"]
        total_collected = sum(e["amount"] for e in paid_entries)

        # ---- Set monthly due amount ----
        with st.expander("⚙️ Set Monthly Due Amount"):
            new_amount = st.number_input("Amount per student (Rs.)", min_value=0, step=50, value=int(st.session_state.monthly_due_amount))
            if st.button("💾 Save Amount"):
                st.session_state.monthly_due_amount = new_amount
                add_audit_log(f"Updated monthly due amount to Rs. {new_amount:,}")
                st.success("Amount updated! (New students will be created with this amount)")
                st.rerun()

        with st.expander("➕ Add Student for Billing (with full details)", expanded=not entries):
            st.caption("If the student hasn't created their profile in 'Student Records' yet, or you want to start billing directly from here — enter their full details below.")
            with st.form("add_billing_student_form", clear_on_submit=True):
                bc1, bc2 = st.columns(2)
                b_name = bc1.text_input("Student Name *")
                b_roll = bc2.text_input("Roll Number *", placeholder="e.g. GCUF-2026-101")
                bc3, bc4 = st.columns(2)
                b_dept = bc3.text_input("Department *")
                b_semester = bc4.text_input("Semester")
                bc5, bc6 = st.columns(2)
                b_batch = bc5.text_input("Batch", placeholder="e.g. 2026-2030")
                b_amount = bc6.number_input("Amount for this student (Rs.)", min_value=0, step=50, value=int(st.session_state.monthly_due_amount))
                add_billing_submit = st.form_submit_button("💾 Add to Billing List", use_container_width=True, type="primary")
                if add_billing_submit:
                    if not b_name.strip() or not b_roll.strip() or not b_dept.strip():
                        st.error("Name, Roll Number and Department are required.")
                    else:
                        new_e, created = add_manual_due_entry(b_name.strip(), b_roll.strip(), b_dept.strip(), b_semester.strip(), b_batch.strip(), b_amount)
                        if created:
                            add_audit_log(f"Finance added billing entry: {b_name.strip()} ({b_roll.strip()})")
                            st.success(f"✅ {b_name.strip()} has been added to the billing list!")
                            st.rerun()
                        else:
                            st.warning(f"⚠️ An entry for '{b_roll.strip()}' already exists for this month.")

        # ---- Summary metrics ----
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("👥 Total Students", len(entries))
        m2.metric("✅ Cleared", len(paid_entries))
        m3.metric("❌ Pending", len(unpaid_entries))
        m4.metric("💰 Collected", f"Rs. {total_collected:,}")

        st.markdown("---")
        st.markdown("#### 📋 Student Dues List")
        if not entries:
            st.info("📭 No student is in the billing list yet. Open the 'Add Student for Billing' expander above to get started.")
        filter_status = st.selectbox("Filter", ["All", "Paid", "Unpaid"], key="dues_filter")
        search_q = st.text_input("🔍 Search by name or roll number", key="dues_search")

        shown = entries
        if filter_status != "All":
            shown = [e for e in shown if e["status"] == filter_status]
        if search_q:
            shown = [e for e in shown if search_q.lower() in e["name"].lower() or search_q.lower() in e["roll_no"].lower()]

        for e in shown:
            rc1, rc2, rc3, rc4 = st.columns([2.7, 1.3, 1.5, 1.3])
            rc1.markdown(f"**{e['name']}**  \n`{e['roll_no']}`  \n🏫 {e.get('department','N/A')} | 📚 Sem: {e.get('semester') or 'N/A'} | 📦 {e.get('batch') or 'N/A'}")
            rc2.write(f"Rs. {e['amount']:,}")
            badge = "✅ Paid" if e["status"] == "Paid" else "❌ Unpaid"
            method_note = f" ({e['method']})" if e.get("method") else ""
            rc3.write(f"{badge}{method_note}")
            with rc4:
                if e["status"] != "Paid":
                    if st.button("✅ Mark Cleared (Cash)", key=f"clear_{e['id']}", use_container_width=True):
                        e["status"] = "Paid"
                        e["method"] = "Manual/Cash"
                        e["date"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                        add_audit_log(f"Marked cleared (manual): {e['name']} ({e['roll_no']}) - {month_label}")
                        st.rerun()
                else:
                    if st.button("↩️ Reopen", key=f"reopen_{e['id']}", use_container_width=True):
                        e["status"] = "Unpaid"
                        e["method"] = None
                        e["date"] = None
                        add_audit_log(f"Reopened due: {e['name']} ({e['roll_no']}) - {month_label}")
                        st.rerun()
            st.markdown("<hr style='margin:4px 0; border-top:1px solid #F1F5F9;'>", unsafe_allow_html=True)

        # ---- Report Generation (anyone viewing can do this) ----
        st.markdown("---")
        st.markdown("#### 📄 Generate Clearance Report")
        rep1, rep2 = st.columns(2)
        with rep1:
            csv_df = pd.DataFrame(entries)[["name", "roll_no", "department", "semester", "batch", "amount", "status", "method", "date"]]
            st.download_button("⬇️ Download CSV Report", csv_df.to_csv(index=False).encode("utf-8"),
                                file_name=f"fund_clearance_{month_label.replace(' ','_')}.csv", use_container_width=True)
        with rep2:
            pdf_bytes = generate_dues_report_pdf(entries, month_label)
            if pdf_bytes:
                st.download_button("📄 Download PDF Report", pdf_bytes,
                                    file_name=f"fund_clearance_{month_label.replace(' ','_')}.pdf", use_container_width=True)

        # ============================================================
        # FINANCE TRANSITION — jab is saal ka Finance Officer ka term
        # ends, they can hand over charge to the next Finance Officer themselves.
        # ============================================================
        if is_finance_officer:
            st.markdown("---")
            with st.expander("🔄 Finance Transition (Set New Finance Officer)"):
                st.caption("When your term ends, hand over charge to the next Finance Officer from here — either by creating a new account, or by promoting an existing user.")
                ft_mode = st.radio("How is the new Finance Officer joining?", ["🆕 Brand New Account", "🔄 Promote Existing User"], key="ft_mode")

                if ft_mode == "🆕 Brand New Account":
                    with st.form("new_finance_account_form"):
                        nf_username = st.text_input("New Finance Officer's Username")
                        nf_password = st.text_input("Password", type="password")
                        nf_password2 = st.text_input("Confirm Password", type="password")
                        your_pwd = st.text_input("Your Current Password (to confirm)", type="password", key="ft_pwd_new")
                        execute = st.form_submit_button("💥 Handover Charge", type="primary", use_container_width=True)
                        if execute:
                            current_hash = st.session_state.user_db.get(current_user, {}).get("password")
                            if not nf_username or not nf_password:
                                st.error("Username and Password are required.")
                            elif nf_username in st.session_state.user_db:
                                st.error("This username already exists.")
                            elif nf_password != nf_password2:
                                st.error("Passwords do not match.")
                            elif hash_password(your_pwd) != current_hash:
                                st.error("❌ Your current password is incorrect.")
                            else:
                                st.session_state.user_db[nf_username] = {
                                    "role": "Finance Officer", "status": "Active", "session": "⚪ Offline",
                                    "password": hash_password(nf_password),
                                }
                                st.session_state.user_db[current_user]["role"] = "Student"
                                add_audit_log(f"Finance Transition (new account): {current_user} → {nf_username}")
                                st.session_state.authenticated = False
                                st.session_state.logged_in_user = None
                                st.success(f"✅ '{nf_username}' is now the new Finance Officer! You will need to log in again...")
                                time.sleep(2)
                                st.rerun()
                else:
                    with st.form("promote_finance_form"):
                        candidates = [u for u in st.session_state.user_db.keys() if u != current_user]
                        nf_existing = st.selectbox("Which user should become the new Finance Officer?", candidates, key="ft_existing")
                        your_pwd2 = st.text_input("Your Current Password (to confirm)", type="password", key="ft_pwd_existing")
                        execute2 = st.form_submit_button("💥 Handover Charge", type="primary", use_container_width=True)
                        if execute2:
                            current_hash = st.session_state.user_db.get(current_user, {}).get("password")
                            if hash_password(your_pwd2) != current_hash:
                                st.error("❌ Your current password is incorrect.")
                            elif not nf_existing:
                                st.error("Please select a user.")
                            else:
                                st.session_state.user_db[nf_existing]["role"] = "Finance Officer"
                                st.session_state.user_db[nf_existing]["status"] = "Active"
                                st.session_state.user_db[current_user]["role"] = "Student"
                                add_audit_log(f"Finance Transition (promoted): {current_user} → {nf_existing}")
                                st.session_state.authenticated = False
                                st.session_state.logged_in_user = None
                                st.success(f"✅ '{nf_existing}' is now the new Finance Officer! You will need to log in again...")
                                time.sleep(2)
                                st.rerun()

    else:
        # ============================================================
        # STUDENT VIEW: My Dues + Mock JazzCash/Easypaisa Payment
        # ============================================================
        my_record = next((s for s in st.session_state.student_records if s.get("Username") == current_user), None)
        if not my_record:
            st.warning("⚠️ Your student profile was not found. Please create your profile in 'Student Records' first.")
        else:
            due = get_or_create_due_entry(my_record.get("Roll No"), my_record.get("Name"), my_record.get("Department", ""), my_record.get("Semester", ""), my_record.get("Batch", ""))
            st.markdown("#### 💳 My Monthly Dues")

            if due["status"] == "Paid":
                st.success(f"✅ Your **{month_label}** fund has been cleared! (Rs. {due['amount']:,} via {due.get('method','N/A')} on {due.get('date','N/A')})")
            else:
                st.warning(f"❌ Your **{month_label}** fund has not been cleared yet. Amount: **Rs. {due['amount']:,}**")

                st.markdown("##### 📱 Pay Directly via Mobile Wallet")
                st.caption("⚠️ Demo/Simulation Mode: This is not a real payment gateway (a real JazzCash/Easypaisa merchant account would be needed). Only the flow is shown here.")
                pay_method = st.radio("Payment Method", ["💰 JazzCash", "💰 Easypaisa"], horizontal=True, key="pay_method")
                with st.form("mobile_payment_form"):
                    mobile_no = st.text_input("Mobile Number", placeholder="03XX-XXXXXXX")
                    submit_pay = st.form_submit_button(f"🔐 Pay Rs. {due['amount']:,} Now", use_container_width=True, type="primary")
                    if submit_pay:
                        if not mobile_no.strip() or not validate_phone(mobile_no):
                            st.error("Please enter a valid mobile number.")
                        else:
                            method_name = "JazzCash" if "JazzCash" in pay_method else "Easypaisa"
                            simulate_mobile_payment(due, method_name, mobile_no.strip())
                            add_audit_log(f"Payment received: {my_record.get('Name')} paid Rs. {due['amount']:,} via {method_name}")
                            st.success(f"✅ Payment Successful! Rs. {due['amount']:,} paid via {method_name}. Your fund has been cleared!")
                            st.balloons()
                            time.sleep(2)
                            st.rerun()

            st.markdown("---")
            st.markdown("#### 📜 Payment History")
            my_history = [e for e in st.session_state.monthly_dues_ledger if e["roll_no"] == my_record.get("Roll No")]
            if not my_history:
                st.caption("No payment history.")
            else:
                hist_df = pd.DataFrame(my_history)[["month", "amount", "status", "method", "date"]]
                st.dataframe(hist_df, use_container_width=True, hide_index=True)

elif page == "📅 Events":
    st.markdown("### 📅 Events")
    st.markdown("<p style='color:#64748B;'>Admin enters the event details, and a professional banner is designed automatically.</p>", unsafe_allow_html=True)

    # ============================================================
    # SECTION: ADD EVENT INFORMATION (Admin Only)
    # ============================================================
    if is_admin:
        with st.expander("➕ Add New Event", expanded=not st.session_state.events_db):
            with st.form("simple_event_form", clear_on_submit=True):
                ev_name = st.text_input("Event Title")
                ev_desc = st.text_area("Description")
                dcol1, dcol2 = st.columns(2)
                ev_date = dcol1.text_input("Date", placeholder="e.g. 15 November 2026")
                ev_time = dcol2.text_input("Time", placeholder="e.g. 10:00 AM")
                ev_venue = st.text_input("Venue")
                ev_image = st.file_uploader("Background Image (optional)", type=["jpg", "jpeg", "png"])

                st.markdown("**🎨 Banner Theme**")
                ev_theme = st.selectbox("Choose a professional theme", list(BANNER_THEMES.keys()), key="ev_theme_select")
                ev_custom_c1, ev_custom_c2 = None, None
                if ev_theme == "Custom":
                    tc1, tc2 = st.columns(2)
                    ev_custom_c1 = tc1.color_picker("Color 1", "#1E40AF")
                    ev_custom_c2 = tc2.color_picker("Color 2", "#8B5CF6")

                if st.form_submit_button("✅ Create Event & Generate Banner", use_container_width=True):
                    if not ev_name or not ev_date:
                        st.error("Event Title and Date are required.")
                    else:
                        st.session_state.events_db.append({
                            "id": generate_event_id(), "name": ev_name, "description": ev_desc,
                            "date": ev_date, "time": ev_time, "venue": ev_venue,
                            "banner_image": base64.b64encode(ev_image.read()).decode() if ev_image else None,
                            "banner_theme": ev_theme, "banner_color1": ev_custom_c1, "banner_color2": ev_custom_c2,
                            "created_by": current_user, "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        })
                        add_audit_log(f"Created event: {ev_name}")
                        st.success("Event created — banner design is ready!")
                        st.rerun()
    else:
        st.caption("🔒 Only Admin/Sader can add a new event.")

    # ============================================================
    # SECTION: AUTO-DESIGNED EVENT BANNERS
    # ============================================================
    st.markdown("---")
    if not st.session_state.events_db:
        st.info("📭 No event has been created yet.")
    else:
        for event in reversed(st.session_state.events_db):
            bg_style = build_banner_bg_style(event.get("banner_theme", "Royal Blue"), event.get("banner_color1"),
                                              event.get("banner_color2"), event.get("banner_image"))

            st.markdown(f"""
            <div style="{bg_style} border-radius:26px; padding:4px; margin-bottom:28px;
                        box-shadow:0 20px 50px rgba(0,0,0,0.25); position:relative; overflow:hidden;">
                <div style="background:rgba(255,255,255,0.12); backdrop-filter:blur(22px) saturate(180%);
                            -webkit-backdrop-filter:blur(22px) saturate(180%); border:1px solid rgba(255,255,255,0.28);
                            border-radius:22px; padding:60px 52px; min-height:270px; color:white;">
                    <div style="font-size:14px; letter-spacing:2px; text-transform:uppercase; opacity:0.9; margin-bottom:14px; font-weight:600;">🎉 Event Announcement</div>
                    <div style="font-size:44px; font-weight:800; margin-bottom:16px; line-height:1.15;">{event['name']}</div>
                    <div style="font-size:17px; opacity:0.95; margin-bottom:30px; max-width:820px; line-height:1.5;">{event.get('description','')}</div>
                    <div style="display:flex; gap:36px; flex-wrap:wrap; font-size:16px;">
                        <div>📅 <b>{event.get('date','')}</b></div>
                        <div>⏰ <b>{event.get('time','') or 'N/A'}</b></div>
                        <div>📍 <b>{event.get('venue','') or 'N/A'}</b></div>
                    </div>
                </div>
            </div>
            """, unsafe_allow_html=True)

            if is_admin:
                if st.button("🗑️ Delete Event", key=f"delsimpleevt_{event['id']}"):
                    st.session_state.events_db = [e for e in st.session_state.events_db if e["id"] != event["id"]]
                    add_audit_log(f"Deleted event: {event['name']}")
                    st.rerun()

elif page == "🎭 Culture":
    st.markdown("### 🎭 Culture Activities")
    st.markdown("<p style='color:#64748B;'>Admin enters the activity details, the banner designs itself, and on the day the activity happens, a 'Today's Culture Day' alert is shown automatically.</p>", unsafe_allow_html=True)

    CULTURE_ONLY_CATEGORIES = ["Cultural", "Debate", "Speech", "Drama", "Singing", "Dance", "Painting",
                                "Photography", "Quiz", "Poetry", "Talent Show", "Custom"]

    # ============================================================
    # SECTION: AUTO "TODAY'S CULTURE DAY" DETECTION
    # If any activity's date matches today, a special alert banner
    # is automatically shown at the very top.
    # ============================================================
    today_str = datetime.now().strftime("%Y-%m-%d")
    todays_activities = [a for a in st.session_state.culture_activities if a.get("date") == today_str]

    if todays_activities:
        for act in todays_activities:
            st.markdown(f"""
            <div style="background: linear-gradient(135deg, #F59E0B, #EF4444); border-radius:18px; padding:22px 28px;
                        margin-bottom:18px; color:white; box-shadow:0 8px 24px rgba(239,68,68,0.3);
                        display:flex; align-items:center; gap:14px;">
                <div style="font-size:36px;">🎉</div>
                <div>
                    <div style="font-size:12px; letter-spacing:1px; text-transform:uppercase; opacity:0.9;">Aaj Ka Culture Day</div>
                    <div style="font-size:22px; font-weight:800;">Today is "{act['name']}"!</div>
                    <div style="font-size:14px; opacity:0.95;">{act.get('venue','') or ''} {('| ' + act.get('time','')) if act.get('time') else ''}</div>
                </div>
            </div>
            """, unsafe_allow_html=True)

    # ============================================================
    # SECTION: PAKISTAN CULTURAL DAYS CALENDAR (auto-detection)
    # A calendar of fixed national/cultural days each year, which
    # automatically detects whether today is a cultural day.
    # ============================================================
    current_year = datetime.now().year
    pk_calendar = get_pakistan_culture_calendar(current_year)
    today_month_day = (datetime.now().month, datetime.now().day)
    todays_national_days = [d for d in pk_calendar if (d["date"].month, d["date"].day) == today_month_day]

    if todays_national_days:
        for nd in todays_national_days:
            st.markdown(f"""
            <div style="background: linear-gradient(135deg, #065F46, #16A34A); border-radius:18px; padding:22px 28px;
                        margin-bottom:18px; color:white; box-shadow:0 8px 24px rgba(22,163,74,0.3);
                        display:flex; align-items:center; gap:14px;">
                <div style="font-size:36px;">🇵🇰</div>
                <div>
                    <div style="font-size:12px; letter-spacing:1px; text-transform:uppercase; opacity:0.9;">Today is a Pakistan Culture Day</div>
                    <div style="font-size:22px; font-weight:800;">Today is "{nd['name']}"!</div>
                </div>
            </div>
            """, unsafe_allow_html=True)

    with st.expander("📅 Pakistan Cultural Days Calendar (Full Year)"):
        st.caption("This is a calendar of all Pakistan's culture/national days. If any date is incorrect, the Admin can edit it below.")
        cal_df = pd.DataFrame([{"Day": d["date"].strftime("%d %B"), "Occasion": d["name"],
                                 "Today?": "🔴 Aaj" if (d["date"].month, d["date"].day) == today_month_day else ""}
                                for d in pk_calendar])
        st.dataframe(cal_df, use_container_width=True, hide_index=True)

        if is_admin:
            st.markdown("##### ⚙️ Manage Calendar Entries")
            with st.form("add_national_day_form", clear_on_submit=True):
                nd_name = st.text_input("Occasion Name")
                ndc1, ndc2 = st.columns(2)
                nd_month = ndc1.number_input("Month (1-12)", min_value=1, max_value=12, step=1)
                nd_day = ndc2.number_input("Day (1-31)", min_value=1, max_value=31, step=1)
                if st.form_submit_button("➕ Add to Calendar", use_container_width=True):
                    if not nd_name:
                        st.error("Occasion name is required.")
                    else:
                        st.session_state.national_culture_days.append({"name": nd_name, "month": int(nd_month), "day": int(nd_day)})
                        add_audit_log(f"Added national culture day: {nd_name}")
                        st.success("Calendar updated!")
                        st.rerun()

            for i, entry in enumerate(st.session_state.national_culture_days):
                rc1, rc2 = st.columns([4, 1])
                rc1.write(f"{entry['name']} — {entry['month']:02d}/{entry['day']:02d}")
                if rc2.button("🗑️", key=f"delnatday_{i}"):
                    st.session_state.national_culture_days.pop(i)
                    st.rerun()

    # ============================================================
    # SECTION: ADD CULTURE ACTIVITY (Admin Only)
    # ============================================================
    if is_admin:
        with st.expander("➕ Add New Culture Activity", expanded=not st.session_state.culture_activities):
            with st.form("simple_culture_form", clear_on_submit=True):
                a_name = st.text_input("Activity Name")
                a_cat = st.selectbox("Category", CULTURE_ONLY_CATEGORIES)
                a_desc = st.text_area("Description")
                dcol1, dcol2 = st.columns(2)
                a_date = dcol1.text_input("Date (YYYY-MM-DD)", placeholder="e.g. 2026-07-15")
                a_time = dcol2.text_input("Time", placeholder="e.g. 3:00 PM")
                a_venue = st.text_input("Venue")
                a_image = st.file_uploader("Background Image (optional)", type=["jpg", "jpeg", "png"])

                st.markdown("**🎨 Banner Theme**")
                a_theme = st.selectbox("Choose a professional theme", list(BANNER_THEMES.keys()), key="cs_theme_select")
                a_custom_c1, a_custom_c2 = None, None
                if a_theme == "Custom":
                    tc1, tc2 = st.columns(2)
                    a_custom_c1 = tc1.color_picker("Color 1", "#7C3AED", key="cs_custom_c1")
                    a_custom_c2 = tc2.color_picker("Color 2", "#DB2777", key="cs_custom_c2")

                if st.form_submit_button("✅ Create Activity & Generate Banner", use_container_width=True):
                    if not a_name or not a_date:
                        st.error("Activity Name and Date are required.")
                    else:
                        st.session_state.culture_activities.append({
                            "id": generate_activity_id(), "name": a_name, "category": a_cat, "description": a_desc,
                            "date": a_date, "time": a_time, "venue": a_venue,
                            "banner_image": base64.b64encode(a_image.read()).decode() if a_image else None,
                            "banner_theme": a_theme, "banner_color1": a_custom_c1, "banner_color2": a_custom_c2,
                            "created_by": current_user, "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        })
                        add_audit_log(f"Created culture activity: {a_name}")
                        st.success("Activity created — banner design is ready!")
                        st.rerun()
    else:
        st.caption("🔒 Only Admin/Sader can add a new activity.")

    # ============================================================
    # SECTION: AUTO-DESIGNED ACTIVITY BANNERS
    # ============================================================
    st.markdown("---")
    if not st.session_state.culture_activities:
        st.info("📭 No activity has been created yet.")
    else:
        for act in reversed(st.session_state.culture_activities):
            is_today = act.get("date") == today_str
            bg_style = build_banner_bg_style(act.get("banner_theme", "Royal Purple"), act.get("banner_color1"),
                                              act.get("banner_color2"), act.get("banner_image"))

            ring = "outline:4px solid #F59E0B;" if is_today else ""
            st.markdown(f"""
            <div style="{bg_style} {ring} border-radius:26px; padding:4px; margin-bottom:28px;
                        box-shadow:0 20px 50px rgba(0,0,0,0.25); position:relative; overflow:hidden;">
                <div style="background:rgba(255,255,255,0.12); backdrop-filter:blur(22px) saturate(180%);
                            -webkit-backdrop-filter:blur(22px) saturate(180%); border:1px solid rgba(255,255,255,0.28);
                            border-radius:22px; padding:60px 52px; min-height:270px; color:white;">
                    <div style="font-size:14px; letter-spacing:2px; text-transform:uppercase; opacity:0.9; margin-bottom:14px; font-weight:600;">🎭 {act.get('category','Cultural')} {'• 🔴 TODAY' if is_today else ''}</div>
                    <div style="font-size:44px; font-weight:800; margin-bottom:16px; line-height:1.15;">{act['name']}</div>
                    <div style="font-size:17px; opacity:0.95; margin-bottom:30px; max-width:820px; line-height:1.5;">{act.get('description','')}</div>
                    <div style="display:flex; gap:36px; flex-wrap:wrap; font-size:16px;">
                        <div>📅 <b>{act.get('date','')}</b></div>
                        <div>⏰ <b>{act.get('time','') or 'N/A'}</b></div>
                        <div>📍 <b>{act.get('venue','') or 'N/A'}</b></div>
                    </div>
                </div>
            </div>
            """, unsafe_allow_html=True)

            if is_admin:
                if st.button("🗑️ Delete Activity", key=f"delsimpleact_{act['id']}"):
                    st.session_state.culture_activities = [x for x in st.session_state.culture_activities if x["id"] != act["id"]]
                    add_audit_log(f"Deleted culture activity: {act['name']}")
                    st.rerun()

elif page == "🎬 Media Gallery":
    st.markdown("### 🎬 Media Gallery — Pictures & Videos")
    st.markdown("<p style='color:#64748B;'>Each upload creates its own 'gallery/album' — all the pictures/videos of one program in one place, permanently saved on Cloudinary (cloud).</p>", unsafe_allow_html=True)

    albums = get_media_albums()
    total_images = sum(1 for a in albums for it in a["items"] if it["type"] == "image")
    total_videos = sum(1 for a in albums for it in a["items"] if it["type"] == "video")

    mc1, mc2, mc3 = st.columns(3)
    mc1.metric("📁 Total Galleries", len(albums))
    mc2.metric("🖼️ Total Pictures", total_images)
    mc3.metric("🎥 Total Videos", total_videos)

    # ============================================================
    # SECTION: CREATE NEW GALLERY (multiple pictures/videos at once)
    # ============================================================
    if is_admin:
        with st.expander("➕ Create New Gallery (Upload Multiple Pictures/Videos)", expanded=not albums):
            auto_mode = st.checkbox("🤖 Auto-detect similar photos (the system will automatically create separate galleries)", key="gallery_auto_mode")
            st.caption("In this mode you don't need to give a name — photos that look similar to each other will automatically be grouped into one gallery. "
                       "⚠️ This only works for **photos** — visual-similarity isn't practically possible for videos, so they go into one separate simple group.")

            with st.form("upload_gallery_form", clear_on_submit=True):
                if not auto_mode:
                    gallery_name = st.text_input("Gallery / Program Name", placeholder="e.g. Annual Convocation 2026")
                else:
                    gallery_name = None
                    st.info("Auto mode ON — gallery names will be generated automatically (e.g. 'Auto Gallery 1', 'Auto Gallery 2'...)")
                gallery_category = st.selectbox("Category", ["Events", "Culture", "Academics", "General"], key="gallery_cat")
                gallery_files = st.file_uploader(
                    "Select Pictures and/or Videos (multiple allowed)",
                    type=["jpg", "jpeg", "png", "mp4", "mov", "avi", "webm"],
                    accept_multiple_files=True, key="gallery_upload"
                )
                if st.form_submit_button("💾 Save Gallery Permanently", use_container_width=True):
                    if not gallery_files:
                        st.error("Please select at least one picture or video.")
                    elif not auto_mode:
                        saved = add_media_batch(gallery_files, gallery_name, gallery_category, current_user)
                        add_audit_log(f"Uploaded gallery: {gallery_name or 'Untitled Gallery'} ({len(saved)} files)")
                        st.success(f"Gallery saved permanently with {len(saved)} file(s)!")
                        st.rerun()
                    else:
                        clusters, video_items = auto_group_similar_photos(gallery_files)
                        today_tag = datetime.now().strftime("%Y-%m-%d")
                        galleries_made = 0
                        for i, cluster in enumerate(clusters, start=1):
                            pairs = [(item["name"], item["bytes"]) for item in cluster]
                            album_name = f"{gallery_category} Auto Gallery {i} ({today_tag})"
                            _save_media_items(pairs, album_name, gallery_category, current_user)
                            galleries_made += 1
                        if video_items:
                            _save_media_items(video_items, f"{gallery_category} Videos ({today_tag})", gallery_category, current_user)
                            galleries_made += 1
                        add_audit_log(f"Auto-grouped upload created {galleries_made} galleries")
                        st.success(f"{len(clusters)} similar-photo group(s) detect hue — {galleries_made} alag galleries ban gayin!")
                        st.rerun()
    else:
        st.caption("🔒 Only Admin/Sader can upload a new gallery.")

    # ============================================================
    # SECTION: BROWSE GALLERIES
    # ============================================================
    st.markdown("---")
    if not albums:
        st.info("📭 No gallery has been uploaded yet.")
    else:
        search_gallery = st.text_input("🔍 Search gallery by name", key="gallery_search")
        shown_albums = albums
        if search_gallery:
            shown_albums = [a for a in shown_albums if search_gallery.lower() in a["album_name"].lower()]

        for album in shown_albums:
            img_count = sum(1 for it in album["items"] if it["type"] == "image")
            vid_count = sum(1 for it in album["items"] if it["type"] == "video")
            with st.expander(f"📁 {album['album_name']}  —  {img_count} pictures, {vid_count} videos  |  {album['category']}"):
                st.caption(f"Uploaded by {album['uploaded_by']} on {album['uploaded_at']}")

                pictures = [it for it in album["items"] if it["type"] == "image"]
                videos_in_album = [it for it in album["items"] if it["type"] == "video"]

                if pictures:
                    st.markdown("**🖼️ Pictures**")
                    cols = st.columns(3)
                    for i, item in enumerate(pictures):
                        with cols[i % 3]:
                            st.image(item["url"], use_container_width=True)
                            if is_admin:
                                if st.button("🗑️", key=f"delitem_{item['id']}", use_container_width=True):
                                    delete_media_entry(item["id"])
                                    add_audit_log(f"Deleted picture from gallery: {album['album_name']}")
                                    st.rerun()

                if videos_in_album:
                    st.markdown("**🎥 Videos**")
                    for item in videos_in_album:
                        st.video(item["url"])
                        if is_admin:
                            if st.button("🗑️ Delete this video", key=f"delitem_{item['id']}"):
                                delete_media_entry(item["id"])
                                add_audit_log(f"Deleted video from gallery: {album['album_name']}")
                                st.rerun()

                if is_admin:
                    st.markdown("---")
                    confirm_key = f"confirm_delalbum_{album['album_id']}"
                    if not st.session_state.get(confirm_key):
                        if st.button("🗑️ Delete Entire Gallery", key=f"delalbum_{album['album_id']}"):
                            st.session_state[confirm_key] = True
                            st.rerun()
                    else:
                        st.warning(f"Confirm deleting the entire gallery '{album['album_name']}'?")
                        dac1, dac2 = st.columns(2)
                        if dac1.button("✅ Yes, Delete Gallery", key=f"delalbumyes_{album['album_id']}"):
                            delete_media_album(album["album_id"])
                            add_audit_log(f"Deleted entire gallery: {album['album_name']}")
                            st.session_state.pop(confirm_key, None)
                            st.success("Gallery deleted!")
                            st.rerun()
                        if dac2.button("❌ Cancel", key=f"delalbumno_{album['album_id']}"):
                            st.session_state.pop(confirm_key, None)
                            st.rerun()

else:
    st.info(f"The module tab '{page}' is loaded for configuration checks.")

# Footer Area
st.markdown("""
<div class="footer">
    <hr style="border: none; border-top: 1px solid #E2E8F0; margin-bottom: 15px;">
    <p>Developed by Rizwan Ullah | QEC System Administrator Platform</p>
</div>
""", unsafe_allow_html=True)

# ============================================================
# DATABASE SYNC — persists any business-data change made during this run
# back to PostgreSQL. Skips any collection that didn't change, so this is
# a cheap no-op on most reruns. Must run last, after all page logic above.
# ============================================================
crud.sync_session_state_to_db()