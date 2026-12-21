# -*- coding: utf-8 -*-
"""
protector — 병원동행 매니저 · 간병인 매칭 서비스 (풀스택 데모)
보호자/환자 앱 · 매니저 앱 · 관리자 웹의 3개 포털과 REST API, SQLite DB를 포함한다.
"""
import os
import re
import io
import json
import math
import uuid
import random
import hashlib
import secrets
import sqlite3
import datetime as dt
from functools import wraps
from contextlib import contextmanager

from flask import (Flask, g, jsonify, request, session, render_template, redirect, send_file,
                   Response, abort, has_request_context, current_app)
from markupsafe import escape as html_escape
from werkzeug.security import generate_password_hash, check_password_hash

import policy

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "protector.db")
DEFAULT_UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")

# ---------------------------------------------------------------- app factory


def create_app(db_path=None, seed=True, upload_dir=None):
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "protector-demo-secret-key")
    app.config["DB_PATH"] = db_path or os.environ.get("PROTECTOR_DB", DEFAULT_DB)
    app.config["UPLOAD_DIR"] = upload_dir or os.environ.get("PROTECTOR_UPLOAD_DIR", DEFAULT_UPLOAD_DIR)
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False

    @app.before_request
    def _db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DB_PATH"], timeout=30)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
            g.db.execute("PRAGMA busy_timeout = 30000")

    @app.teardown_appcontext
    def _close(exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    init_db(app)
    if seed:
        seed_db(app)
    register_routes(app)
    return app


# ---------------------------------------------------------------- db helpers


def db():
    return g.db


def q(sql, args=()):
    return db().execute(sql, args).fetchall()


def q1(sql, args=()):
    return db().execute(sql, args).fetchone()


def x(sql, args=()):
    cur = db().execute(sql, args)
    db().commit()
    return cur.lastrowid


def rowdict(row):
    return {k: row[k] for k in row.keys()} if row is not None else None


def rows(sql, args=()):
    return [rowdict(r) for r in q(sql, args)]


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return dt.date.today()


def setting(key, default=None):
    r = q1("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else default


def setting_int(key, default=0):
    try:
        return int(float(setting(key, default)))
    except (TypeError, ValueError):
        return default


def set_setting(key, value):
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, str(value)))


@contextmanager
def tx():
    """BEGIN IMMEDIATE 트랜잭션 (동시성 직렬화). 내부에서는 x() 대신 conn.execute 사용."""
    conn = db()
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    g._tx = True
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        g._tx = False


def audit(action, resource_type, resource_id=None, detail=None, actor=None):
    """누가/언제/어떤 리소스를 조회(view)·수정(update)·생성(create)·삭제(delete)·인증(login)했는지 저장."""
    try:
        u = actor
        if u is None:
            try:
                u = current_user()
            except Exception:
                u = None
        ip = request.remote_addr if has_request_context() else None
        args = (u["id"] if u else None, u["role"] if u else "anonymous", u["name"] if u else None,
                action, resource_type, str(resource_id) if resource_id is not None else None,
                detail if isinstance(detail, str) or detail is None else json.dumps(detail, ensure_ascii=False),
                ip, now())
        sql = ("INSERT INTO audit_logs(actor_id,actor_role,actor_name,action,resource_type,resource_id,detail,ip,created_at)"
               " VALUES(?,?,?,?,?,?,?,?,?)")
        conn = db()
        conn.execute(sql, args)
        if not g.get("_tx"):
            conn.commit()
    except Exception:
        pass


def haversine_m(lat1, lng1, lat2, lng2):
    try:
        lat1, lng1, lat2, lng2 = float(lat1), float(lng1), float(lat2), float(lng2)
    except (TypeError, ValueError):
        return None
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def parse_dt(s):
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(str(s).replace("T", " ")[:19])
    except Exception:
        try:
            return dt.datetime.fromisoformat(str(s)[:10])
        except Exception:
            return None


def age_seconds(since, at=None):
    t = parse_dt(since)
    if not t:
        return None
    return max(0.0, ((at or dt.datetime.now()) - t).total_seconds())


IMAGE_MAGIC = [(b"\xff\xd8\xff", "image/jpeg", "jpg"), (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
               (b"GIF87a", "image/gif", "gif"), (b"GIF89a", "image/gif", "gif")]
MAX_PHOTO_BYTES = int(float(os.environ.get("PROTECTOR_MAX_PHOTO_MB", "5")) * 1024 * 1024)
MAX_PHOTOS_PER_REPORT = 6


def detect_image(data):
    """파일 시그니처(매직 바이트)로 실제 이미지인지 검증. (확장자만 믿지 않음)"""
    if not data:
        return None
    for magic, mime, ext in IMAGE_MAGIC:
        if data.startswith(magic):
            return mime, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT NOT NULL DEFAULT 'guardian',
  account_type TEXT DEFAULT 'self',
  name TEXT, phone TEXT UNIQUE, password TEXT,
  email TEXT, status TEXT DEFAULT 'active',
  guardian_name TEXT, guardian_phone TEXT, invite_code TEXT,
  marketing INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS manager_profiles(
  user_id INTEGER PRIMARY KEY,
  activity_name TEXT, title TEXT, intro TEXT,
  careers TEXT DEFAULT '[]', educations TEXT DEFAULT '[]', certs TEXT DEFAULT '[]',
  rating REAL DEFAULT 0, review_count INTEGER DEFAULT 0,
  grade TEXT DEFAULT '일반', approved INTEGER DEFAULT 1, region TEXT DEFAULT '서울',
  region_change_allowed INTEGER DEFAULT 1,
  penalty INTEGER DEFAULT 0, bank TEXT, account_no TEXT, account_holder TEXT,
  total_earned INTEGER DEFAULT 0, photo TEXT,
  credential_status TEXT DEFAULT 'unverified', credential_checked_at TEXT, credential_note TEXT,
  insurance_status TEXT DEFAULT 'unverified', insurance_checked_at TEXT, insurance_company TEXT
);
CREATE TABLE IF NOT EXISTS patients(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  guardian_id INTEGER, name TEXT, phone TEXT, code TEXT UNIQUE,
  address TEXT, lat REAL, lng REAL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS cards(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, brand TEXT, number TEXT, last4 TEXT, exp TEXT,
  card_type TEXT DEFAULT '개인', is_default INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS coupons(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE, user_id INTEGER, title TEXT,
  discount_type TEXT DEFAULT 'amount', discount_value INTEGER DEFAULT 0,
  min_amount INTEGER DEFAULT 0, expires_at TEXT, used INTEGER DEFAULT 0,
  used_booking_id INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS bookings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE, guardian_id INTEGER, patient_id INTEGER, patient_name TEXT,
  manager_id INTEGER, service TEXT DEFAULT 'walk',
  status TEXT DEFAULT 'received',
  booking_date TEXT, depart_time TEXT, care_hours INTEGER DEFAULT 3, treat_time TEXT,
  from_addr TEXT, to_addr TEXT, home_addr TEXT, distance_km REAL DEFAULT 0,
  wheelchair TEXT DEFAULT '없음', request_note TEXT,
  amount INTEGER DEFAULT 0, coupon_id INTEGER, discount INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
  pay_method TEXT, card_id INTEGER, payment_status TEXT DEFAULT 'paid',
  pickup_at TEXT, arrive_at TEXT, return_at TEXT, clinical_note TEXT,
  started_at TEXT, ended_at TEXT, extra_amount INTEGER DEFAULT 0, final_amount INTEGER DEFAULT 0,
  cancel_reason TEXT, canceled_by TEXT, manager_lat REAL, manager_lng REAL,
  manager_loc_at TEXT, manager_loc_source TEXT,
  quote_json TEXT, preferred_manager_id INTEGER,
  refund_amount INTEGER DEFAULT 0, refund_rate INTEGER DEFAULT 0, cancel_tier TEXT,
  checkin_code TEXT, checkin_at TEXT, checkin_method TEXT,
  compensation_amount INTEGER DEFAULT 0, compensation_type TEXT, manager_late_minutes INTEGER DEFAULT 0,
  replacement_needed INTEGER DEFAULT 0, exam_start_at TEXT, exam_end_at TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS applications(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, manager_id INTEGER,
  status TEXT DEFAULT 'applied', created_at TEXT
);
CREATE TABLE IF NOT EXISTS gigs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE, guardian_id INTEGER, patient_name TEXT, patient_gender TEXT, patient_age TEXT,
  start_date TEXT, end_date TEXT, start_time TEXT, end_time TEXT,
  place TEXT DEFAULT '병원', hospital TEXT, address TEXT,
  daily_rate INTEGER DEFAULT 150000, note TEXT,
  ward TEXT, room TEXT, shift TEXT DEFAULT 'day', shift_start TEXT, shift_end TEXT,
  care_scope TEXT DEFAULT '[]', precautions TEXT,
  checkin_code TEXT, checkin_at TEXT, checkin_method TEXT,
  status TEXT DEFAULT 'received', manager_id INTEGER, cancel_reason TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS gig_applications(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  gig_id INTEGER, manager_id INTEGER, status TEXT DEFAULT 'applied', created_at TEXT
);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, gig_id INTEGER, user_id INTEGER, manager_id INTEGER,
  amount INTEGER DEFAULT 0, discount INTEGER DEFAULT 0, method TEXT, card_label TEXT,
  status TEXT DEFAULT 'paid', cancel_reason TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS settlements(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  manager_id INTEGER, booking_id INTEGER, gig_id INTEGER,
  gross INTEGER DEFAULT 0, fee_rate REAL DEFAULT 10, fee INTEGER DEFAULT 0,
  incentive_rate REAL DEFAULT 0, incentive INTEGER DEFAULT 0, net INTEGER DEFAULT 0,
  status TEXT DEFAULT 'pending', created_at TEXT, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS withdrawals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  manager_id INTEGER, amount INTEGER, bank TEXT, account_no TEXT,
  status TEXT DEFAULT 'requested', created_at TEXT
);
CREATE TABLE IF NOT EXISTS chats(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  guardian_id INTEGER, manager_id INTEGER, booking_id INTEGER,
  is_support INTEGER DEFAULT 0, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id INTEGER, sender_id INTEGER, sender_role TEXT, body TEXT,
  is_read INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, kind TEXT, title TEXT, body TEXT,
  is_read INTEGER DEFAULT 0, link TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS posts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, author_name TEXT, role TEXT,
  category TEXT, sub_category TEXT, title TEXT, body TEXT,
  likes INTEGER DEFAULT 0, dislikes INTEGER DEFAULT 0, views INTEGER DEFAULT 0,
  deleted INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id INTEGER, user_id INTEGER, parent_id INTEGER, body TEXT,
  likes INTEGER DEFAULT 0, deleted INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reporter_id INTEGER, target_type TEXT, target_id INTEGER, reason TEXT, detail TEXT,
  status TEXT DEFAULT 'received', created_at TEXT
);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, gig_id INTEGER, guardian_id INTEGER, manager_id INTEGER, rating INTEGER,
  body TEXT, deleted INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS notices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT, body TEXT, visible INTEGER DEFAULT 1, views INTEGER DEFAULT 0,
  attachment TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS faqs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  question TEXT, answer TEXT, visible INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS terms(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT, title TEXT, body TEXT, version TEXT DEFAULT '1.0',
  visible INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS searches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, keyword TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id INTEGER, actor_role TEXT, actor_name TEXT,
  action TEXT, resource_type TEXT, resource_id TEXT, detail TEXT, ip TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
CREATE TABLE IF NOT EXISTS sos_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, sender_id INTEGER, sender_role TEXT, sender_name TEXT,
  status TEXT DEFAULT 'sending', message TEXT, lat REAL, lng REAL,
  created_at TEXT, updated_at TEXT, cancel_deadline TEXT,
  ack_at TEXT, ack_by INTEGER, ack_role TEXT, cancelled_at TEXT,
  fail_reason TEXT, retry_count INTEGER DEFAULT 0, is_demo INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sos_dispatches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sos_id INTEGER, recipient_role TEXT, recipient_id INTEGER, recipient_name TEXT,
  phone_masked TEXT, channel TEXT, status TEXT DEFAULT 'sending', sent_at TEXT, ack_at TEXT
);
CREATE TABLE IF NOT EXISTS care_reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER UNIQUE, manager_id INTEGER, guardian_id INTEGER,
  summary TEXT, line1 TEXT, line2 TEXT, line3 TEXT, precautions TEXT,
  next_visit_date TEXT, med_morning TEXT, med_lunch TEXT, med_evening TEXT,
  share_token TEXT, share_expires_at TEXT, share_created_at TEXT,
  created_at TEXT, updated_at TEXT, deleted INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS report_photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  report_id INTEGER, booking_id INTEGER, kind TEXT DEFAULT 'prescription',
  original_name TEXT, stored_name TEXT, mime TEXT, size INTEGER, sha256 TEXT,
  uploaded_by INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS alimtalk_logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, guardian_id INTEGER, event_key TEXT, event_label TEXT,
  message TEXT, phone_masked TEXT, channel TEXT DEFAULT 'alimtalk', status TEXT DEFAULT 'simulated',
  is_demo INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS compensation_logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, manager_id INTEGER, kind TEXT, late_minutes INTEGER DEFAULT 0,
  deduction_rate INTEGER DEFAULT 0, refund_rate INTEGER DEFAULT 0,
  refund_amount INTEGER DEFAULT 0, manager_deduction INTEGER DEFAULT 0,
  replacement_required INTEGER DEFAULT 0, note TEXT, created_by INTEGER, created_at TEXT
);
CREATE TABLE IF NOT EXISTS checkins(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  booking_id INTEGER, manager_id INTEGER, method TEXT, code_ok INTEGER DEFAULT 0,
  lat REAL, lng REAL, distance_m REAL, verified INTEGER DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS retention_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_by INTEGER, run_at TEXT, result_json TEXT
);
"""


def init_db(app):
    conn = sqlite3.connect(app.config["DB_PATH"], timeout=30)
    conn.executescript(SCHEMA)
    migrate_db(conn)
    conn.commit()
    conn.close()


# 기존 DB(이전 버전)에서도 새 컬럼이 자동 추가되도록 하는 마이그레이션 목록
MIGRATIONS = {
    "bookings": [
        ("manager_loc_at", "TEXT"), ("manager_loc_source", "TEXT"), ("quote_json", "TEXT"),
        ("preferred_manager_id", "INTEGER"), ("refund_amount", "INTEGER DEFAULT 0"),
        ("refund_rate", "INTEGER DEFAULT 0"), ("cancel_tier", "TEXT"),
        ("checkin_code", "TEXT"), ("checkin_at", "TEXT"), ("checkin_method", "TEXT"),
        ("compensation_amount", "INTEGER DEFAULT 0"), ("compensation_type", "TEXT"),
        ("manager_late_minutes", "INTEGER DEFAULT 0"), ("replacement_needed", "INTEGER DEFAULT 0"),
        ("exam_start_at", "TEXT"), ("exam_end_at", "TEXT"),
    ],
    "gigs": [
        ("ward", "TEXT"), ("room", "TEXT"), ("shift", "TEXT DEFAULT 'day'"),
        ("shift_start", "TEXT"), ("shift_end", "TEXT"), ("care_scope", "TEXT DEFAULT '[]'"),
        ("precautions", "TEXT"), ("checkin_code", "TEXT"), ("checkin_at", "TEXT"), ("checkin_method", "TEXT"),
    ],
    "manager_profiles": [
        ("credential_status", "TEXT DEFAULT 'unverified'"), ("credential_checked_at", "TEXT"),
        ("credential_note", "TEXT"), ("insurance_status", "TEXT DEFAULT 'unverified'"),
        ("insurance_checked_at", "TEXT"), ("insurance_company", "TEXT"),
    ],
}


def migrate_db(conn):
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, decl in cols:
            if name not in have:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                except sqlite3.OperationalError:
                    pass


# ---------------------------------------------------------------- utilities


def phone_norm(v):
    d = re.sub(r"[^0-9]", "", v or "")
    if len(d) == 11:
        return f"{d[:3]}-{d[3:7]}-{d[7:]}"
    if len(d) == 10:
        return f"{d[:3]}-{d[3:6]}-{d[6:]}"
    return v or ""


def mask_phone(v):
    n = phone_norm(v)
    m = re.match(r"(\d{2,3}-\d{3,4})-(\d{4})", n)
    return f"{m.group(1)}-****" if m else n


def money(n):
    return int(round(n or 0))


def d_day(date_str):
    try:
        d = dt.date.fromisoformat(str(date_str)[:10])
        return (d - today()).days
    except Exception:
        return 0


def add_days_iso(n, base=None):
    return ((base or today()) + dt.timedelta(days=n)).isoformat()


def notif(user_id, kind, title, body=None, link=None):
    if not user_id:
        return
    x("INSERT INTO notifications(user_id,kind,title,body,is_read,link,created_at) VALUES(?,?,?,?,0,?,?)",
      (user_id, kind, title, body, link, now()))


def user_by_id(uid):
    return rowdict(q1("SELECT * FROM users WHERE id=?", (uid,)))


def manager_public(uid):
    u = q1("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        return None
    p = q1("SELECT * FROM manager_profiles WHERE user_id=?", (uid,))
    d = {
        "id": u["id"], "name": u["name"], "phone": mask_phone(u["phone"]),
        "activity_name": p["activity_name"] if p else u["name"],
        "title": p["title"] if p else "", "intro": p["intro"] if p else "",
        "rating": round(p["rating"], 1) if p else 0,
        "review_count": p["review_count"] if p else 0,
        "grade": p["grade"] if p else "일반",
        "approved": bool(p["approved"]) if p else False,
        "region": p["region"] if p else "서울",
        "careers": json.loads(p["careers"]) if p else [],
        "educations": json.loads(p["educations"]) if p else [],
        "certs": json.loads(p["certs"]) if p else [],
        "photo": p["photo"] if p else None,
        "penalty": p["penalty"] if p else 0,
        "credential_status": (p["credential_status"] if p and p["credential_status"] else "unverified"),
        "credential_label": policy.CREDENTIAL_STATUS_LABELS.get((p["credential_status"] if p and p["credential_status"] else "unverified"), "체험용·미확인"),
        "credential_checked_at": p["credential_checked_at"] if p else None,
        "credential_note": p["credential_note"] if p else None,
        "credential_is_demo": True,
        "insurance_status": (p["insurance_status"] if p and p["insurance_status"] else "unverified"),
        "insurance_label": policy.INSURANCE_STATUS_LABELS.get((p["insurance_status"] if p and p["insurance_status"] else "unverified"), "체험용·미확인"),
        "insurance_checked_at": p["insurance_checked_at"] if p else None,
        "insurance_company": p["insurance_company"] if p else None,
        "insurance_is_demo": True,
    }
    d["career_years"] = career_years(d["careers"])
    return d


def career_years(careers):
    if not careers:
        return 0
    months = 0
    for c in careers:
        try:
            s = dt.date(int(c["start"][:4]), int(c["start"][5:7]), 1)
            e = dt.date(int(c["end"][:4]), int(c["end"][5:7]), 1) if c.get("end") else today()
            months += max(1, (e.year - s.year) * 12 + e.month - s.month)
        except Exception:
            continue
    return round(months / 12) if months else 0


def chat_for(guardian_id, manager_id, booking_id=None, is_support=0):
    row = q1("SELECT * FROM chats WHERE guardian_id=? AND manager_id IS ? AND is_support=?",
             (guardian_id, manager_id, is_support))
    if row:
        if booking_id and not row["booking_id"]:
            x("UPDATE chats SET booking_id=? WHERE id=?", (booking_id, row["id"]))
        return row["id"]
    cid = x("INSERT INTO chats(guardian_id,manager_id,booking_id,is_support,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (guardian_id, manager_id, booking_id, is_support, now(), now()))
    return cid


def post_message(chat_id, sender_id, role, body):
    x("INSERT INTO messages(chat_id,sender_id,sender_role,body,is_read,created_at) VALUES(?,?,?,?,0,?)",
      (chat_id, sender_id, role, body, now()))
    x("UPDATE chats SET updated_at=? WHERE id=?", (now(), chat_id))
    return q1("SELECT * FROM messages WHERE id=(SELECT MAX(id) FROM messages WHERE chat_id=?)", (chat_id,))


def fare_quote(distance_km, hours, coupon_id=None, guardian_id=None, wheelchair="없음"):
    """요금 견적 — policy.calc_quote(SSOT)에 위임."""
    pricing = policy.pricing_from_settings(setting)
    coupon = None
    if coupon_id:
        c = q1("SELECT * FROM coupons WHERE id=? AND used=0", (coupon_id,))
        if c and (not guardian_id or c["user_id"] == guardian_id):
            coupon = rowdict(c)
    return policy.calc_quote(float(distance_km or 0), float(hours or pricing["min_hours"]),
                             pricing=pricing, coupon=coupon, wheelchair=wheelchair)


def cancel_quote_for(b, now_dt=None):
    """예약 건의 취소 시점 기준 환불 견적(미리보기·실행 공용)."""
    start = policy.booking_start_at(b["booking_date"], b["depart_time"])
    now_dt = now_dt or dt.datetime.now()
    hours_left = ((start - now_dt).total_seconds() / 3600.0) if start else 0.0
    pricing = policy.pricing_from_settings(setting)
    return policy.cancel_quote(int(b["total"] or 0), hours_left, pricing, now=now_dt, start_at=start)


def booking_fee_breakdown(b):
    return {
        "amount": b["amount"], "discount": b["discount"], "total": b["total"],
        "extra_amount": b["extra_amount"], "final_amount": b["final_amount"],
    }


def manager_grade(uid):
    p = q1("SELECT * FROM manager_profiles WHERE user_id=?", (uid,))
    if not p:
        return "일반"
    recent = q("SELECT rating FROM reviews WHERE manager_id=? AND deleted=0 ORDER BY id DESC LIMIT 10", (uid,))
    high = [r for r in recent if r["rating"] >= 4.5]
    if len(recent) >= 10 and len(high) >= 10:
        return "베스트"
    if len(recent) >= 5 and len(high) >= 5:
        return "프로"
    return "일반"


def recalc_manager(uid):
    p = q1("SELECT * FROM manager_profiles WHERE user_id=?", (uid,))
    if not p:
        return
    revs = q("SELECT rating FROM reviews WHERE manager_id=? AND deleted=0", (uid,))
    rating = round(sum(r["rating"] for r in revs) / len(revs), 2) if revs else 0
    grade = manager_grade(uid)
    x("UPDATE manager_profiles SET rating=?, review_count=?, grade=? WHERE user_id=?",
      (rating, len(revs), grade, uid))


ALLOWED_STATUS = {"received", "matched", "in_progress", "completed", "cancelled"}


def booking_dict(b, with_people=True):
    d = rowdict(b)
    if not d:
        return None
    d["kind"] = "walk"
    d["form_type"] = "walk"
    d["d_day"] = d_day(d["booking_date"])
    d["status_label"] = policy.STATUS_LABELS.get(d["status"], d["status"])
    d["has_checkin"] = bool(d.get("checkin_at"))
    if d.get("checkin_at"):
        d["checkin"] = {"at": d["checkin_at"], "method": d.get("checkin_method") or "code",
                        "method_label": "현장 인증 코드" if (d.get("checkin_method") or "code") == "code" else "체험용 GPS 체크인",
                        "verified": True, "is_demo": True}
    else:
        d["checkin"] = None
    quote = None
    if d.get("quote_json"):
        try:
            quote = json.loads(d["quote_json"])
        except Exception:
            quote = None
    d["quote"] = quote
    d["refund"] = {"amount": d.get("refund_amount") or 0, "rate": d.get("refund_rate") or 0, "tier": d.get("cancel_tier")}
    if d.get("compensation_type"):
        d["compensation"] = {"type": d["compensation_type"], "amount": d.get("compensation_amount") or 0,
                              "late_minutes": d.get("manager_late_minutes") or 0}
    if with_people:
        d["manager"] = manager_public(d["manager_id"]) if d["manager_id"] else None
        d["patient"] = rowdict(q1("SELECT * FROM patients WHERE id=?", (d["patient_id"],))) if d.get("patient_id") else None
        d["guardian"] = rowdict(q1("SELECT id,name,phone,account_type FROM users WHERE id=?", (d["guardian_id"],)))
        d["applicant_count"] = q1("SELECT COUNT(*) c FROM applications WHERE booking_id=?", (b["id"],))["c"]
        d["has_review"] = bool(q1("SELECT 1 FROM reviews WHERE booking_id=? AND deleted=0", (b["id"],)))
        d["preferred_manager"] = manager_public(d["preferred_manager_id"]) if d.get("preferred_manager_id") else None
        d["has_report"] = bool(q1("SELECT 1 FROM care_reports WHERE booking_id=? AND deleted=0", (b["id"],)))
    return d


def gig_dict(g, with_people=True):
    d = rowdict(g)
    if not d:
        return None
    d["kind"] = "care"
    d["form_type"] = "care"
    d["status_label"] = policy.GIG_STATUS_LABELS.get(d["status"], d["status"])
    shift = d.get("shift") or "day"
    d["shift_label"] = next((s["label"] for s in policy.CARE_SHIFTS if s["key"] == shift), shift)
    try:
        scopes = json.loads(d.get("care_scope") or "[]")
    except Exception:
        scopes = []
    if not isinstance(scopes, list):
        scopes = []
    labels = {c["key"]: c["label"] for c in policy.CARE_SCOPES}
    d["care_scope"] = scopes
    d["care_scope_labels"] = [labels.get(s, s) for s in scopes]
    d["has_checkin"] = bool(d.get("checkin_at"))
    if with_people:
        d["manager"] = manager_public(d["manager_id"]) if d["manager_id"] else None
        d["guardian"] = rowdict(q1("SELECT id,name,phone FROM users WHERE id=?", (d["guardian_id"],)))
        d["applicant_count"] = q1("SELECT COUNT(*) c FROM gig_applications WHERE gig_id=?", (g["id"],))["c"]
    return d


# ---------------------------------------------------------------- v2 helpers: timeline / reminders / schedules

def guardian_reminders(guardian_id):
    """보호자 대시보드: 다음 외래 예약일 + 복약 알림 시간 목록(체험용)."""
    items = []
    rs = q("""SELECT cr.*, b.patient_name, b.code bk_code, u.name mgr_name
                 FROM care_reports cr JOIN bookings b ON b.id=cr.booking_id
                 LEFT JOIN users u ON u.id=cr.manager_id
                 WHERE cr.deleted=0 AND b.guardian_id=? ORDER BY cr.id DESC""", (guardian_id,))
    for r in rs:
        if r["next_visit_date"]:
            items.append({"type": "visit", "kind": "다음 외래 예약", "date": r["next_visit_date"],
                          "d_day": d_day(r["next_visit_date"]),
                          "title": f"{r['patient_name']} 님 다음 외래 예약",
                          "subtitle": f"{r['mgr_name'] or '담당 매니저'} 동행 · 예약 {r['bk_code']}",
                          "booking_id": r["booking_id"], "report_id": r["id"], "is_demo": True})
        for key, label in (("med_morning", "아침"), ("med_lunch", "점심"), ("med_evening", "저녁")):
            t = r[key]
            if t:
                items.append({"type": "medication", "kind": f"{label} 복약 알림", "time": t, "label": label,
                              "title": f"{r['patient_name']} 님 {label} 복약 알림",
                              "subtitle": f"매일 {t} · 체험용 알림",
                              "booking_id": r["booking_id"], "report_id": r["id"], "is_demo": True})
    visits = sorted([i for i in items if i["type"] == "visit"], key=lambda x: x["date"])
    meds = sorted([i for i in items if i["type"] == "medication"], key=lambda x: x["time"])
    return visits + meds


def timeline_for_booking(b):
    """출발 → 병원 도착 → 진료 시작 → 진료 완료 → 귀가 완료 (5단계)."""
    return [
        {"key": "depart", "label": "출발", "at": b["pickup_at"] or b["started_at"],
         "done": bool(b["pickup_at"] or b["started_at"])},
        {"key": "arrive", "label": "병원 도착", "at": b["arrive_at"], "done": bool(b["arrive_at"])},
        {"key": "exam_start", "label": "진료 시작", "at": b["exam_start_at"], "done": bool(b["exam_start_at"])},
        {"key": "exam_end", "label": "진료 완료", "at": b["exam_end_at"], "done": bool(b["exam_end_at"])},
        {"key": "return", "label": "귀가 완료", "at": b["return_at"], "done": bool(b["return_at"])},
    ]


def record_alimtalk(b, event_key, event_label, message):
    """가족 알림 타임라인: 알림톡 발송 내역(체험용 — 실제 카카오톡 발송 없음)."""
    g_user = q1("SELECT phone FROM users WHERE id=?", (b["guardian_id"],))
    phone = mask_phone(g_user["phone"]) if g_user else ""
    full = f"[protector · 체험용 알림톡] {message}"
    lid = x("""INSERT INTO alimtalk_logs(booking_id,guardian_id,event_key,event_label,message,phone_masked,channel,status,is_demo,created_at)
               VALUES(?,?,?,?,?,?,'alimtalk','simulated',1,?)""",
            (b["id"], b["guardian_id"], event_key, event_label, full, phone, now()))
    return rowdict(q1("SELECT * FROM alimtalk_logs WHERE id=?", (lid,)))


def alimtalk_for_booking(bid):
    return rows("SELECT * FROM alimtalk_logs WHERE booking_id=? ORDER BY id", (bid,))


def _gig_intervals(g):
    g = rowdict(g) if g is not None and not isinstance(g, dict) else g
    try:
        sd = dt.date.fromisoformat(str(g["start_date"])[:10])
        ed = dt.date.fromisoformat(str(g["end_date"])[:10])
    except Exception:
        return
    if ed < sd:
        ed = sd
    if g.get("shift") == "live_in":
        st, et = "00:00", "23:59"
    else:
        st = str(g.get("shift_start") or g.get("start_time") or "00:00")[:5]
        et = str(g.get("shift_end") or g.get("end_time") or "23:59")[:5]
    day = sd
    guard = 0
    while day <= ed and guard < 120:
        try:
            s = dt.datetime.combine(day, dt.time.fromisoformat(st))
            e = dt.datetime.combine(day, dt.time.fromisoformat(et))
        except Exception:
            s = dt.datetime.combine(day, dt.time(0, 0))
            e = dt.datetime.combine(day, dt.time(23, 59))
        if e <= s:
            e += dt.timedelta(days=1)
        yield s, e
        day += dt.timedelta(days=1)
        guard += 1


def manager_conflict(manager_id, start_dt, end_dt, exclude_booking_id=None, exclude_gig_id=None):
    """동일 매니저의 시간대 겹침(병원동행 + 간병 구인) 검증."""
    for b in q("SELECT * FROM bookings WHERE manager_id=? AND status IN ('matched','in_progress')", (manager_id,)):
        if exclude_booking_id and b["id"] == exclude_booking_id:
            continue
        s = policy.booking_start_at(b["booking_date"], b["depart_time"])
        if not s:
            continue
        e = s + dt.timedelta(hours=float(b["care_hours"] or 3))
        if start_dt < e and s < end_dt:
            return {"kind": "booking", "id": b["id"], "code": b["code"], "label": "이미 확정된 병원동행 예약",
                    "when": f"{b['booking_date']} {b['depart_time']}~{e.strftime('%H:%M')}"}
    for g in q("SELECT * FROM gigs WHERE manager_id=? AND status IN ('matched','in_progress')", (manager_id,)):
        if exclude_gig_id and g["id"] == exclude_gig_id:
            continue
        for s, e in _gig_intervals(g):
            if start_dt < e and s < end_dt:
                return {"kind": "gig", "id": g["id"], "code": g["code"], "label": "이미 확정된 간병 구인",
                        "when": f"{g['start_date']}~{g['end_date']} {s.strftime('%H:%M')}~{e.strftime('%H:%M')}"}
    return None


def booking_window(b):
    s = policy.booking_start_at(b["booking_date"], b["depart_time"])
    if not s:
        return None, None
    return s, s + dt.timedelta(hours=float(b["care_hours"] or 3))


def sos_dict(row, now_dt=None):
    d = rowdict(row)
    if not d:
        return None
    now_dt = now_dt or dt.datetime.now()
    deadline = parse_dt(d.get("cancel_deadline"))
    seconds_left = max(0, int((deadline - now_dt).total_seconds())) if deadline else 0
    d["status_label"] = policy.SOS_STATUS_LABELS.get(d["status"], d["status"])
    d["can_cancel"] = d["status"] in ("sending", "failed") and seconds_left > 0
    d["cancel_seconds_left"] = seconds_left
    d["retry_available"] = d["status"] == "failed"
    d["dispatches"] = rows("SELECT * FROM sos_dispatches WHERE sos_id=? ORDER BY id", (d["id"],))
    for dp in d["dispatches"]:
        dp["status_label"] = {"sending": "전송 중", "acknowledged": "수신 확인", "failed": "전송 실패",
                             "cancelled": "오발송 취소"}.get(dp["status"], dp["status"])
    d["ack_by_name"] = None
    if d.get("ack_by"):
        au = q1("SELECT name FROM users WHERE id=?", (d["ack_by"],))
        d["ack_by_name"] = au["name"] if au else None
    d["is_demo"] = True
    d["demo_note"] = "체험용 SOS — 119 등 외부 기관으로 실제 신고가 전송되지 않습니다."
    d["sender_name"] = d.get("sender_name") or None
    return d


def report_dict(r, with_photos=True):
    d = rowdict(r)
    if not d:
        return None
    d["lines"] = [x for x in (d.get("line1"), d.get("line2"), d.get("line3")) if x]
    d["summary_text"] = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(d["lines"]))
    d["med_times"] = [{"key": k, "label": lab, "time": d.get(f"med_{k}")}
                      for k, lab in (("morning", "아침"), ("lunch", "점심"), ("evening", "저녁")) if d.get(f"med_{k}")]
    d["d_day"] = d_day(d["next_visit_date"]) if d.get("next_visit_date") else None
    d["photos"] = []
    if with_photos:
        kinds = {k["key"]: k["label"] for k in policy.REPORT_PHOTO_KINDS}
        for p in rows("SELECT * FROM report_photos WHERE report_id=? ORDER BY id", (d["id"],)):
            p["url"] = f"/api/report-photos/{p['id']}/file"
            p["kind_label"] = kinds.get(p["kind"], p["kind"])
            d["photos"].append(p)
    exp = parse_dt(d.get("share_expires_at"))
    share_active = bool(d.get("share_token") and exp and exp > dt.datetime.now())
    d["share_active"] = share_active
    d["share_url"] = f"/share/report/{d['share_token']}" if share_active else None
    d["share_expires_at"] = d.get("share_expires_at") if share_active else None
    d.pop("share_token", None)
    d["is_demo"] = True
    # 다음 외래 예약·복약 알림을 위한 뱁지
    d["alerts"] = ([f"다음 외래 예약 D-{d['d_day']}"] if d.get("next_visit_date") else []) + \
                   [f"{m['label']} 복약 {m['time']}" for m in d["med_times"]]
    return d


def checkin_summary(b):
    b = rowdict(b) if b is not None and not isinstance(b, dict) else b
    if not b or not b.get("checkin_at"):
        return None
    return {"at": b["checkin_at"], "method": b.get("checkin_method") or "code",
            "method_label": "현장 인증 코드" if (b.get("checkin_method") or "code") == "code" else "체험용 GPS 체크인",
            "verified": True, "is_demo": True}


# ---------------------------------------------------------------- seed


def seed_db(app):
    conn = sqlite3.connect(app.config["DB_PATH"])
    conn.row_factory = sqlite3.Row
    cur = conn.execute("SELECT COUNT(*) c FROM users")
    if cur.fetchone()["c"] > 0:
        conn.close()
        return

    def ins(sql, args=()):
        return conn.execute(sql, args).lastrowid

    pw = generate_password_hash("1234")
    T = today()
    iso = lambda d: d.isoformat()
    stamp = now()

    # settings
    defaults = {
        "base_fare": 30000, "min_hours": 3, "hourly_rate": 10000, "per_km": 1000,
        "min_amount": 30000, "fee_rate": 10, "incentive_pro": 3, "incentive_best": 5,
        "daily_rate": 150000, "region_change_allowed": 1, "auto_approve_manager": 0,
        "cancel_free_hours": 24, "service_name": "protector",
        "cancel_partial_hours": 2, "cancel_partial_rate": 50,
        "extra_fee": 0, "wheelchair_fee": 0, "sos_cancel_grace_seconds": 10,
        "checkin_radius_m": 200,
    }
    for k, v in defaults.items():
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?)", (k, str(v)))

    # users
    g1 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,guardian_name,guardian_phone,invite_code,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
             ("guardian", "self", "홍길동", "010-1234-1234", pw, "hong@protector.kr", "active", "성춘향", "010-5678-1234", "GD-1234", stamp))
    m1 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("manager", "manager", "윤지영", "010-2222-3333", pw, "yoon@protector.kr", "active", stamp))
    m2 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("manager", "manager", "김미희", "010-3333-4444", pw, "kim@protector.kr", "active", stamp))
    m3 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("manager", "manager", "오미자", "010-4444-5555", pw, "oh@protector.kr", "active", stamp))
    m4 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("manager", "manager", "김수원", "010-5555-6666", pw, "kimsw@protector.kr", "active", stamp))
    admin = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ("admin", "admin", "홍길동", "010-0000-0000", generate_password_hash("admin123"), "admin", "active", stamp))
    g2 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("guardian", "guardian", "이제규", "010-7777-6666", pw, "lee@protector.kr", "active", stamp))
    g3 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("guardian", "center", "두레간병센터", "02-111-2222", pw, "dure@protector.kr", "pending", stamp))

    # manager profiles
    profiles = [
        (m1, "윤지영 매니저", "더효도케어 · 요양보호사", "안녕하세요 고객님, 편하게 모시는 윤지영입니다. 고객님의 가족을 내 가족처럼 소중히 모시겠습니다.",
         [{"title": "더효도케어", "start": "2023-09", "end": "2024-09", "current": False},
          {"title": "두레간병", "start": "2020-03", "end": "2023-08", "current": False}],
         [{"school": "성신여자대학교", "major": "사회복지학과", "start": "2013-03", "end": "2020-02"}],
         ["요양보호사 1급", "사회복지사 2급"], 4.3, 23, "프로", "서울 강남구"),
        (m2, "김미희 매니저", "온정케어 · 간병인", "온정과 전문성으로 여러분의 소중한 가족을 모시겠습니다.",
         [{"title": "온정케어", "start": "2021-01", "end": None, "current": True}],
         [{"school": "서울사이버대학교", "major": "케어복지학과", "start": "2015-03", "end": "2019-02"}],
         ["간병인 교육 이수", "응급처치 자격"], 4.8, 41, "베스트", "서울 관악구"),
        (m3, "오미자 매니저", "실버케어 · 요양보호사", "실버/간병/요양보호사 도우미 서비스",
         [{"title": "실버케어", "start": "2019-05", "end": "2024-05", "current": False}],
         [{"school": "동작대학", "major": "사회복지학과", "start": "2012-03", "end": "2015-02"}],
         ["요양보호사 1급"], 4.5, 17, "일반", "서울 동작구"),
        (m4, "김수원 매니저", "두레간병", "정확하고 꼼꼼한 동행 도와드립니다.",
         [{"title": "두레간병", "start": "2022-02", "end": None, "current": True}],
         [], ["간병인 교육 이수"], 4.1, 9, "일반", "서울 서초구"),
    ]
    for uid, act, title, intro, careers, edus, certs, rating, rc, grade, region in profiles:
        conn.execute("""INSERT INTO manager_profiles(user_id,activity_name,title,intro,careers,educations,certs,rating,review_count,
                        grade,approved,region,region_change_allowed,bank,account_no,account_holder,total_earned)
                        VALUES(?,?,?,?,?,?,?,?,?,?,1,?,1,'국민은행','123-456-789012','김지영',0)""",
                     (uid, act, title, intro, json.dumps(careers, ensure_ascii=False), json.dumps(edus, ensure_ascii=False),
                      json.dumps(certs, ensure_ascii=False), rating, rc, grade, region))
    # pending manager for admin approval demo
    m5 = ins("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
             ("manager", "manager", "박선영", "010-8888-1212", pw, "park@protector.kr", "pending", stamp))
    conn.execute("""INSERT INTO manager_profiles(user_id,activity_name,title,intro,careers,educations,certs,rating,review_count,
                    grade,approved,region) VALUES(?,?,?,?,?,?,?,0,0,'일반',0,'인천')""",
                 (m5, "박선영 매니저", "프리랜서 간병인", "성실하게 돌보겠습니다.", "[]", "[]", "[]"))
    # 자격 확인 상태 / 배상책임보험 가입 상태 (체험용 · 관리자 수기 확인)
    for uid, cs, csa, ins_, insa, insco in [
        (m1, "verified", (T - dt.timedelta(days=12)).isoformat(), "verified", (T - dt.timedelta(days=12)).isoformat(), "한국배상책임보험(체험용)"),
        (m2, "verified", (T - dt.timedelta(days=5)).isoformat(), "verified", (T - dt.timedelta(days=5)).isoformat(), "삼성화재 간병인배상(체험용)"),
        (m3, "pending", None, "verified", (T - dt.timedelta(days=20)).isoformat(), "DB손해보험(체험용)"),
        (m4, "unverified", None, "unverified", None, None),
    ]:
        conn.execute("UPDATE manager_profiles SET credential_status=?, credential_checked_at=?, insurance_status=?, insurance_checked_at=?, insurance_company=? WHERE user_id=?",
                     (cs, csa, ins_, insa, insco, uid))

    # patients linked to guardian1
    p1 = ins("INSERT INTO patients(guardian_id,name,phone,code,address,lat,lng,created_at) VALUES(?,?,?,?,?,?,?,?)",
             (g1, "성춘향", "010-1234-5678", "PT-1001", "서울특별시 관악구 봉천동 1234-12", 37.4784, 126.9516, stamp))
    ins("INSERT INTO patients(guardian_id,name,phone,code,address,lat,lng,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (g1, "홍판서", "010-8765-4321", "PT-1002", "서울특별시 강남구 대치동 123-12", 37.4948, 127.0630, stamp))

    # cards
    c1 = ins("INSERT INTO cards(user_id,brand,number,last4,exp,card_type,is_default,created_at) VALUES(?,?,?,?,?,?,?,?)",
             (g1, "롯데카드", "123123*****123*", "1234", "10/28", "개인", 1, stamp))
    ins("INSERT INTO cards(user_id,brand,number,last4,exp,card_type,is_default,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (g1, "하나카드", "4321*****9876", "9876", "07/29", "개인", 0, stamp))

    # coupons
    ins("INSERT INTO coupons(code,user_id,title,discount_type,discount_value,min_amount,expires_at,used,created_at) VALUES(?,?,?,?,?,?,?,0,?)",
        ("WELCOME5", g1, "신규가입 5,000원 할인", "amount", 5000, 30000, iso(T + dt.timedelta(days=60)), stamp))
    ins("INSERT INTO coupons(code,user_id,title,discount_type,discount_value,min_amount,expires_at,used,created_at) VALUES(?,?,?,?,?,?,?,0,?)",
        ("CARE10", g1, "병원동행 10% 할인", "percent", 10, 30000, iso(T + dt.timedelta(days=30)), stamp))

    # bookings
    b1 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,manager_id,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,coupon_id,discount,total,
               pay_method,card_id,payment_status,created_at,manager_lat,manager_lng)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026001), g1, p1, "성춘향", m1, "walk", "matched", iso(T + dt.timedelta(days=3)), "13:00",
              3, "14:00", "서울 강남구 언주로 211 아트리움", "서울 강남구 일원로 81 서울삼성병원",
              "서울 강남구 대치동 123-12", 7.1, "없음", "아버지가 거동이 불편하십니다. 부축해주셔야 됩니다.",
              40000, None, 0, 40000, "롯데카드", c1, "paid", stamp, 37.4882, 127.0856))
    b2 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,manager_id,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,coupon_id,discount,total,
               pay_method,card_id,payment_status,started_at,created_at,manager_lat,manager_lng)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026002), g1, p1, "성춘향", m2, "walk", "in_progress", iso(T), "13:00",
              3, "14:00", "서울특별시 관악구 봉천동 1234-12", "서울특별시 강남구 대치동 123-12",
              "서울특별시 관악구 봉천동 1234-12", 12.4, "있음", "-",
              54000, None, 0, 54000, "하나카드", None, "paid", iso(T) + " 12:50:00", stamp, 37.4801, 126.9520))
    b3 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,manager_id,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,coupon_id,discount,total,
               pay_method,card_id,payment_status,pickup_at,arrive_at,return_at,clinical_note,started_at,ended_at,extra_amount,final_amount,
               created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026003), g1, p1, "성춘향", m2, "walk", "completed", iso(T - dt.timedelta(days=2)), "13:00",
              3, "14:00", "서울특별시 관악구 봉천동 1234-12", "서울특별시 강남구 대치동 123-12",
              "서울특별시 관악구 봉천동 1234-12", 12.4, "없음", "-",
              40000, None, 0, 40000, "롯데카드", c1, "paid",
              iso(T - dt.timedelta(days=2)) + " 12:50", iso(T - dt.timedelta(days=2)) + " 13:20",
              iso(T - dt.timedelta(days=2)) + " 14:00",
              "의사 선생님께서 3주후 다시 뵙자고 하셔서, 3주후 10/15 날짜로 진료 일정 잡아뒀습니다.",
              iso(T - dt.timedelta(days=2)) + " 12:50", iso(T - dt.timedelta(days=2)) + " 16:26", 13000, 13000, stamp))
    b4 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,total,
               payment_status,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026004), g1, p1, "성춘향", "walk", "received", iso(T + dt.timedelta(days=5)), "09:30",
              4, "10:30", "서울 강남구 테헤란로 123-23", "서울 강남구 일원로 81 서울삼성병원",
              "서울 강남구 테헤란로 123-23", 8.2, "있음", "휠체어 대여 필요합니다.",
              48000, 48000, "unpaid", stamp))
    b5 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,total,
               payment_status,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026005), g1, p1, "성춘향", "walk", "received", iso(T + dt.timedelta(days=7)), "10:00",
              2, "11:00", "서울 송파구 올림픽로 300", "서울 송파구 올림픽로43길 88 서울아산병원",
              "서울 송파구 올림픽로 300", 4.2, "없음", "보호자 동행 없이 매니저만 방문합니다.",
              43000, 43000, "unpaid", stamp))
    b6 = ins("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,manager_id,service,status,booking_date,depart_time,
               care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,amount,total,
               pay_method,payment_status,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
             ("WD-%d" % (2026006), g1, p1, "성춘향", m2, "walk", "matched", iso(T + dt.timedelta(days=1)), "15:00",
              3, "16:00", "서울특별시 관악구 봉천동 1234-12", "서울 서초구 반포대로 222 서울성모병원",
              "서울특별시 관악구 봉천동 1234-12", 9.6, "없음", "-",
              40000, 40000, "롯데카드", "paid", stamp))
    conn.execute("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,?,?)", (b6, m2, "hired", stamp))
    # applications for b4
    for mid in (m1, m2, m3):
        conn.execute("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,?,?)",
                     (b4, mid, "applied", stamp))
    # applications for b1 (hired m1)
    conn.execute("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,?,?)", (b1, m1, "hired", stamp))
    # b2 진행중: 마지막 위치 수신 시각 = 현재(시드 시점)
    conn.execute("UPDATE bookings SET manager_loc_at=?, manager_loc_source='체험용 위치 시뮬레이션', checkin_code='7315', checkin_at=?, checkin_method='code', exam_start_at=? WHERE id=?",
                 (stamp, stamp, iso(T) + " 14:05:00", b2))
    conn.execute("UPDATE bookings SET checkin_code='4821' WHERE id=?", (b1,))
    conn.execute("UPDATE bookings SET checkin_code='2468' WHERE id=?", (b6,))
    conn.execute("UPDATE bookings SET checkin_code='9024', checkin_at=?, checkin_method='gps', exam_start_at=?, exam_end_at=? WHERE id=?",
                 (iso(T - dt.timedelta(days=2)) + " 12:55:00", iso(T - dt.timedelta(days=2)) + " 13:00:00", iso(T - dt.timedelta(days=2)) + " 13:50:00", b3))
    conn.execute("UPDATE bookings SET quote_json=? WHERE id=?", (json.dumps(policy.calc_quote(7.1, 3), ensure_ascii=False), b1))

    # gigs
    gid1 = ins("""INSERT INTO gigs(code,guardian_id,patient_name,patient_gender,patient_age,start_date,end_date,start_time,end_time,
                 place,hospital,address,daily_rate,note,ward,room,shift,shift_start,shift_end,care_scope,precautions,status,created_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               ("CG-26001", g1, "성춘향", "여성", "80대", iso(T + dt.timedelta(days=6)), iso(T + dt.timedelta(days=13)),
                "13:00", "18:00", "병원", "강남세브란스병원", "서울시 서초구 서초대로 12 203호", 150000,
                "거동이 불편하시고 치매 초기 증상이 있습니다.", "본관 7병동", "712호", "day", "07:00", "19:00",
                json.dumps(["meal", "move", "medication"], ensure_ascii=False), "식사 시 질식 위험이 있어 작은 숟가락으로 천천히 드셔야 합니다.",
                "received", stamp))
    for mid in (m1, m2, m3):
        conn.execute("INSERT INTO gig_applications(gig_id,manager_id,status,created_at) VALUES(?,?,?,?)", (gid1, mid, "applied", stamp))
    gid2 = ins("""INSERT INTO gigs(code,guardian_id,patient_name,patient_gender,patient_age,start_date,end_date,start_time,end_time,
                 place,hospital,address,daily_rate,note,ward,room,shift,shift_start,shift_end,care_scope,precautions,status,manager_id,created_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               ("CG-26002", g2, "이제규", "남성", "70대", iso(T - dt.timedelta(days=1)), iso(T),
                "09:00", "18:00", "자택", "", "서울시 동작구 사당동 123-22", 160000, "식사 보조 필요", "", "", "day", "09:00", "18:00",
                json.dumps(["meal", "hygiene"], ensure_ascii=False), "욕실 이동 시 목욕 의자가 필요합니다.", "in_progress", m2, stamp))

    # payments & settlements
    for b, gross, status in ((b1, 40000, "pending"), (b2, 54000, "pending"), (b3, 40000, "pending")):
        conn.execute("""INSERT INTO payments(booking_id,user_id,manager_id,amount,discount,method,card_label,status,created_at)
                        VALUES(?,?,?,?,0,'롯데카드','롯데카드 ****1234','paid',?)""", (b, g1, m2, gross, stamp))
    # history settlements for revenue
    for i, (gross, st, days) in enumerate([(40000, "approved", 40), (54000, "approved", 32), (30000, "approved", 25),
                                           (45000, "approved", 18), (54000, "approved", 9)]):
        conn.execute("""INSERT INTO settlements(manager_id,booking_id,gross,fee_rate,fee,incentive_rate,incentive,net,status,created_at,approved_at)
                        VALUES(?,?,?,10,?,3,?,?,?,?,?)""",
                     (m2, b3, gross, gross * 0.1, gross * 0.03, gross - gross * 0.1 + gross * 0.03, st,
                      (T - dt.timedelta(days=days)).isoformat() + " 18:00:00", (T - dt.timedelta(days=days)).isoformat() + " 18:10:00"))
    conn.execute("""INSERT INTO settlements(manager_id,booking_id,gross,fee_rate,fee,incentive_rate,incentive,net,status,created_at)
                    VALUES(?,?,?,10,?,3,?,?,'pending',?)""",
                 (m2, b3, 40000, 4000, 1200, 37200, stamp))
    conn.execute("INSERT INTO withdrawals(manager_id,amount,bank,account_no,status,created_at) VALUES(?,?,?,?,?,?)",
                 (m2, 30000, "국민은행", "123-456-789012", "paid", (T - dt.timedelta(days=12)).isoformat()))

    # reviews
    conn.execute("INSERT INTO reviews(booking_id,guardian_id,manager_id,rating,body,created_at) VALUES(?,?,?,?,?,?)",
                 (b3, g1, m2, 5, "매니저님이 참 친절하셔서 좋았습니다.", (T - dt.timedelta(days=2)).isoformat() + " 18:00:00"))
    conn.execute("UPDATE manager_profiles SET total_earned=(SELECT COALESCE(SUM(net),0) FROM settlements WHERE manager_id=? AND status!='pending') WHERE user_id=?", (m2, m2))

    # chats & messages
    def mchat(gid, mid, bid=None, support=0):
        return conn.execute("INSERT INTO chats(guardian_id,manager_id,booking_id,is_support,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                            (gid, mid, bid, support, stamp, stamp)).lastrowid

    def mmsg(cid, sender, role, text):
        conn.execute("INSERT INTO messages(chat_id,sender_id,sender_role,body,is_read,created_at) VALUES(?,?,?,?,0,?)",
                     (cid, sender, role, text, stamp))

    ch1 = mchat(g1, m1, b1)
    mmsg(ch1, m1, "manager", "안녕하세요 고객님, 윤지영 매니저입니다. 동행 관련해서 문의 있으시면 편하게 말씀 주세요.")
    mmsg(ch1, g1, "guardian", "네 감사합니다. 당일 13시에 뵙겠습니다.")
    ch2 = mchat(g1, m2, b2)
    mmsg(ch2, g1, "guardian", "안녕하세요, 혹시 지금 진료중일까요?")
    mmsg(ch2, m2, "manager", "네 고객님, 지금 접수하고 대기중입니다. 걱정 마세요.")
    ch3 = mchat(g1, m3, None)
    mmsg(ch3, m3, "manager", "안녕하세요 고객님. 오미자 매니저입니다.")
    support = mchat(g1, None, None, 1)
    mmsg(support, g1, "guardian", "예약 변경 문의드립니다.")
    mmsg(support, admin, "admin", "보호자 운영팀입니다. 무엇을 도와드릴까요?")

    # notifications
    notes = [
        (g1, "review", "김소영 매니저와의 동행은 어떠셨나요?", "리뷰를 남겨주세요.", None),
        (g1, "apply", "이재헌 매니저가 간병인을 지원했습니다.", None, None),
        (g1, "apply", "이재원 매니저가 간병인을 지원했습니다.", None, None),
        (g1, "apply", "김소영 매니저가 간병인을 지원했습니다.", None, None),
        (g1, "booking", "병원동행 요청이 등록 되었습니다.", None, None),
        (g1, "gig", "간병구인 게시물이 등록되었습니다.", None, None),
        (m1, "job", "서울시 강남구 병원동행 구인이 등록되었습니다.", "지금 확인해보세요.", None),
        (m2, "booking", "홍길동 님과의 동행이 시작되었습니다.", None, None),
        (m2, "comment", "내 게시물에 댓글이 달렸습니다. \"이건...\"", None, None),
        (m2, "apply", "이재원 님의 병원동행에 지원했습니다.", None, None),
    ]
    for uid, kind, title, body, link in notes:
        conn.execute("INSERT INTO notifications(user_id,kind,title,body,is_read,link,created_at) VALUES(?,?,?,?,0,?,?)",
                     (uid, kind, title, body, link, stamp))

    # community
    posts = [
        (g1, "익명", "guardian", "3차병원(상급종합병원)", "강북삼성", "새벽에 자다가 매일 화장실때문에 깨는데요 이게 그냥 가고싶은게 아니고 아랫배에 살짝 통증이 있으면서 아파서 깨요 혹시 이런 경험 있으신 분 계신가요?", 87, 3),
        (g2, "익명", "guardian", "3차병원(상급종합병원)", "삼성서울", "어머니 대장내시경 검사 받으러 가는데 동행 매니저님 어떤 분이 좋을까요? 경력자분 추천 부탁드립니다.", 42, 5),
        (m2, "익명", "manager", "2차병원(종합병원)", "경희대", "간병 일하면서 가장 보람찼던 순간 공유해요. 환자분이 퇴원하실 때 손잡아 주셨을 때가 생각납니다.", 65, 8),
        (g1, "익명", "guardian", "1차병원", "서울", "동네 의원 잘 다녀오셨나요? 보호자 입장에서 꿀팁 있으면 공유해요.", 23, 2),
        (m3, "익명", "manager", "3차병원(상급종합병원)", "건국대", "건국대학교병원 주차장 동선이 복잡해서 픽업 시간 여유 있게 잡으시는 게 좋아요.", 31, 4),
    ]
    post_ids = []
    for i, (uid, nm, role, cat, sub, body, likes, dislikes) in enumerate(posts):
        pid = ins("""INSERT INTO posts(user_id,author_name,role,category,sub_category,title,body,likes,dislikes,views,deleted,created_at)
                     VALUES(?,?,?,?,?,?,?,?,?,?,0,?)""",
                  (uid, nm, role, cat, sub, body[:22], body, likes, dislikes, 120 + i * 37,
                   (T - dt.timedelta(days=i)).isoformat() + " 21:47:00"))
        post_ids.append(pid)
    c1_ = ins("INSERT INTO comments(post_id,user_id,parent_id,body,likes,deleted,created_at) VALUES(?,?,?,?,?,0,?)",
              (post_ids[0], g2, None, "저도 그래요 ㅜㅜ 아시는분?", 1, stamp))
    conn.execute("INSERT INTO comments(post_id,user_id,parent_id,body,likes,deleted,created_at) VALUES(?,?,?,?,?,0,?)",
                 (post_ids[0], m3, c1_, "저는 병원 한번 가보시는 것 추천드려요.", 0, stamp))
    conn.execute("INSERT INTO comments(post_id,user_id,parent_id,body,likes,deleted,created_at) VALUES(?,?,?,?,?,0,?)",
                 (post_ids[0], g1, None, "방광염 아닌가..? 저도 비슷했어요.", 1, stamp))
    conn.execute("INSERT INTO comments(post_id,user_id,parent_id,body,likes,deleted,created_at) VALUES(?,?,?,?,?,0,?)",
                 (post_ids[1], m1, None, "경력자분은 윤지영 매니저님 추천합니다!", 2, stamp))

    # notices / faqs / terms
    conn.execute("INSERT INTO notices(title,body,visible,views,created_at) VALUES(?,?,1,?,?)",
                 ("보호자 앱이 오픈되었습니다.", "보호자 앱이 오픈되었습니다.\n서비스 이용 시 도움이 필요하신 분들은 문의 주시기 바랍니다.\n\n문의 안내 : 02-111-1111", 340,
                  (T - dt.timedelta(days=20)).isoformat() + " 10:00:00"))
    conn.execute("INSERT INTO notices(title,body,visible,views,created_at) VALUES(?,?,1,?,?)",
                 ("※ 설 연휴 휴무 안내 ※", "설 연휴 기간 동안 고객센터 운영이 중단됩니다. 예약은 정상 진행됩니다.", 128,
                  (T - dt.timedelta(days=45)).isoformat() + " 09:30:00"))
    conn.execute("INSERT INTO notices(title,body,visible,views,created_at) VALUES(?,?,1,?,?)",
                 ("보호자 개인정보처리방침 개정 안내", "개인정보처리방침이 2026년 12월 1일자로 개정됩니다. 자세한 내용은 약관 및 정책에서 확인해주세요.", 96,
                  (T - dt.timedelta(days=7)).isoformat() + " 11:20:00"))
    faqs = [
        ("결제 취소는 어떻게 하나요?", "안녕하세요. 보호자 운영팀 입니다.\n결제취소는 메뉴 > 이용내역 > 결제취소 해주시면 됩니다.\n다른 문의가 있을 경우, 1588-1234 로 연락바랍니다."),
        ("예약 확정은 언제 되나요?", "예약 신청 후 24시간 내에 지원자 중 매니저를 확정해주세요. 확정 시 매니저에게 알림이 발송됩니다."),
        ("매칭이 안돼요!", "구인 등록 후 24시간이 지나도 지원자가 없으면 고객센터로 연락주시면 추가 매칭을 도와드립니다."),
        ("동행 취소 시 환불 규정이 궁금해요.", "예약 24시간 전 이상 취소는 결제금액 100% 환불, 24시간 전 미만~2시간 전 이상 취소는 50% 환불, 2시간 전 미만 취소는 환불되지 않습니다. (24시간 전·2시간 전 정각은 '이상' 구간에 포함)"),
        ("간병구인 일급은 어떻게 정해지나요?", "관리자가 등록한 일급 기준으로 자동 적용되며, 변경이 불가합니다."),
        ("매니저가 지각하거나 노쇼하면 어떻게 되나요?", "지각 10분 이상 30분 미만은 매니저 정산 10% 감액·보호자 10% 환불, 30분 이상은 30% 감액·30% 환불, 노쇼·결근은 보호자 100% 환불·매니저 정산 100% 몰수 및 대체 매칭이 진행됩니다."),
    ]
    for q_, a_ in faqs:
        conn.execute("INSERT INTO faqs(question,answer,visible,created_at) VALUES(?,?,1,?)", (q_, a_, stamp))
    terms = [
        ("서비스이용약관", "보호자앱 이용약관", "제1조 (목적) 본 약관은 protector(이하 '회사')가 제공하는 병원동행 및 간병 매칭 서비스의 이용 조건과 절차를 규정합니다.\n\n제2조 (용어의 정의) '보호자'란 환자를 대신하여 서비스를 신청하는 자를 말합니다."),
        ("개인정보처리방침", "개인정보처리방침", "1. 수집하는 개인정보 항목: 이름, 휴대폰번호, 주소, 결제정보\n2. 수집 목적: 서비스 제공 및 본인 확인\n3. 보유 기간: 회원 탈퇴 시까지"),
        ("개인정보제3자제공동의", "개인정보 제3자 제공 동의", "매칭된 매니저에게 환자의 성명, 연락처, 주소, 요청사항을 제공합니다."),
        ("마케팅수신동의", "마케팅 정보 수신 활용 동의", "이벤트, 혜택, 신규 서비스 안내를 앱 푸시 및 문자로 받을 수 있습니다."),
        ("취소및보상규정", "취소·환불 및 지각·노쇼 보상 규정",
         "1. 예약 취소·환불 (이용 시작 시각까지 남은 시간 기준)\n"
         " - 24시간 전 이상: 결제금액 100% 환불 (24시간 전 정각 포함)\n"
         " - 24시간 전 미만 ~ 2시간 전 이상: 결제금액 50% 환불 (2시간 전 정각 포함)\n"
         " - 2시간 전 미만: 환불 불가 0%\n\n"
         "2. 매니저 지각·노쇼·결근 보상\n"
         " - 지각 10분 이상 30분 미만: 매니저 정산 자동 10% 감액 · 보호자 결제금액 10% 환불\n"
         " - 지각 30분 이상: 매니저 정산 자동 30% 감액 · 보호자 결제금액 30% 환불\n"
         " - 노쇼·결근(무단 미출근): 보호자 결제금액 100% 환불 · 매니저 정산 100% 몰수 · 대체 매칭 우선 진행\n"
         " - 매니저 사정으로 예약 취소: 시점과 무관하게 보호자 100% 환불 · 매니저 패널티 1회\n"
         " - 경계: 지각 10분 정각·30분 정각은 '이상' 구간에 포함\n\n"
         "3. 본 규정은 체험용 데모 기준이며 실제 정산·환불은 PG 연동 후 적용됩니다."),
        ("개인정보보관파기", "개인정보 보관 기간 및 파기 정책",
         "1. 위치정보(마지막 수신 위치): 30일 보관 후 자동 파기\n"
         "2. 진료 3줄 요약 리포트·처방전/영수증/예약증 사진: 365일 보관, 삭제 요청 시 파일·DB 즉시 삭제\n"
         "3. SOS 긴급호출 기록: 365일 보관 후 자동 파기\n"
         "4. 알림톡(체험용) 발송 내역: 180일\n"
         "5. 앱 알림: 90일 / 검색어 기록: 30일\n"
         "6. 개인정보 접근 감사로그(누가·언제·무엇을 조회/수정/삭제): 3년 보관\n"
         "7. 환자 정보 삭제·리포트 삭제·회원 탈퇴 시 관련 개인정보는 즉시 파기합니다."),
        ("오픈라이선스", "오픈라이선스", "This application is Copyright © cosmo. All rights reserved.\n\nSnapKit — MIT License\nMoya/RxSwift — MIT License\nKingfisher — MIT License\nCocoaLumberjack — BSD 3-Clause License\nR.swift — MIT License\nFirebase — Apache License 2.0"),
    ]
    for t_, title, body in terms:
        conn.execute("INSERT INTO terms(type,title,body,version,visible,created_at) VALUES(?,?,?,'1.0',1,?)", (t_, title, body, stamp))

    conn.commit()
    conn.close()


# ---------------------------------------------------------------- auth helpers


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    u = user_by_id(uid)
    if not u or u["status"] in ("withdrawn",):
        session.clear()
        return None
    return u


def login_required(roles=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            u = current_user()
            if not u or (roles and u["role"] not in roles):
                return jsonify(ok=False, code="unauthorized", message="로그인이 필요합니다."), 401
            return fn(*a, **kw)
        return wrapper
    return deco


def body():
    return request.get_json(silent=True) or {}


def ok(**kw):
    d = {"ok": True}
    d.update(kw)
    return jsonify(d)


def err(message, code="bad_request", status=400):
    return jsonify(ok=False, code=code, message=message), status


# ---------------------------------------------------------------- routes


def register_routes(app):
    # ---------- pages ----------
    @app.get("/")
    def page_guardian():
        return render_template("guardian.html")

    @app.get("/manager")
    def page_manager():
        return render_template("manager.html")

    @app.get("/admin")
    def page_admin():
        return render_template("admin.html")

    @app.get("/healthz")
    def healthz():
        return ok(status="up", time=now())

    # ---------- meta / demo / policy ----------
    @app.get("/api/meta")
    def meta():
        p = policy.pricing_from_settings(setting)
        return ok(**policy.demo_payload(),
                  version="v2.0.0",
                  pricing=p,
                  pricing_lines=[{"key": "base_fare", "label": "기본료"}, {"key": "time_fee", "label": "시간 요금"},
                                 {"key": "distance_fee", "label": "거리 요금"}, {"key": "extra_fee", "label": "추가 요금"},
                                 {"key": "discount", "label": "쿠폰 할인"}, {"key": "total", "label": "최종 금액"}],
                  status_labels=policy.STATUS_LABELS, gig_status_labels=policy.GIG_STATUS_LABELS,
                  cancel_policy=policy.CANCEL_POLICY, cancel_policy_text=policy.CANCEL_POLICY_TEXT,
                  cancel_partial_hours=p.get("cancel_partial_hours", 2), cancel_partial_rate=p.get("cancel_partial_rate", 50),
                  late_policy=policy.LATE_POLICY, noshow_policy=policy.NOSHOW_POLICY,
                  manager_cancel_policy=policy.MANAGER_CANCEL_POLICY,
                  compensation_policy_text=policy.COMPENSATION_POLICY_TEXT,
                  sos={"recipients": policy.SOS_RECIPIENTS, "procedure": policy.SOS_PROCEDURE,
                       "status_labels": policy.SOS_STATUS_LABELS,
                       "cancel_grace_seconds": setting_int("sos_cancel_grace_seconds", policy.SOS_CANCEL_GRACE_SECONDS),
                       "location_policy": policy.LOCATION_POLICY},
                  retention=policy.RETENTION_POLICY, retention_immediate=policy.RETENTION_IMMEDIATE,
                  rbac=policy.RBAC_MATRIX,
                  form_schemas={"walk": policy.WALK_FORM_FIELDS, "care": policy.CARE_FORM_FIELDS,
                                "care_shifts": policy.CARE_SHIFTS, "care_scopes": policy.CARE_SCOPES,
                                "report_photo_kinds": policy.REPORT_PHOTO_KINDS, "med_slots": policy.MED_SLOTS},
                  credential_labels=policy.CREDENTIAL_STATUS_LABELS,
                  insurance_labels=policy.INSURANCE_STATUS_LABELS,
                  report_photo_max_mb=int(MAX_PHOTO_BYTES / 1024 / 1024),
                  report_photo_max_count=MAX_PHOTOS_PER_REPORT,
                  checkin_radius_m=setting_int("checkin_radius_m", 200))

    @app.get("/api/policies")
    def policies():
        return ok(cancel_policy=policy.CANCEL_POLICY, cancel_policy_text=policy.CANCEL_POLICY_TEXT,
                  late_policy=policy.LATE_POLICY, noshow_policy=policy.NOSHOW_POLICY,
                  manager_cancel_policy=policy.MANAGER_CANCEL_POLICY,
                  compensation_policy_text=policy.COMPENSATION_POLICY_TEXT,
                  retention=policy.RETENTION_POLICY, retention_immediate=policy.RETENTION_IMMEDIATE,
                  rbac=policy.RBAC_MATRIX, demo_notice=policy.DEMO_NOTICE)
    # ---------- auth ----------
    @app.post("/api/auth/login")
    def auth_login():
        d = body()
        portal = d.get("portal", "guardian")
        ident = phone_norm(d.get("phone") or d.get("id") or "")
        raw = d.get("password") or ""
        if portal == "admin":
            u = q1("SELECT * FROM users WHERE role='admin' AND (email=? OR phone=?)", (d.get("phone") or d.get("id"), phone_norm(d.get("phone"))))
        else:
            u = q1("SELECT * FROM users WHERE phone=?", (ident,))
        if not u or not u["password"] or not check_password_hash(u["password"], raw):
            return err("로그인 정보가 올바르지 않습니다.", "invalid_credentials", 401)
        if portal != "admin" and u["role"] != "guardian" and portal == "guardian":
            return err("보호자 계정이 아닙니다.", "wrong_portal", 403)
        if portal == "manager" and u["role"] != "manager":
            return err("매니저 계정이 아닙니다.", "wrong_portal", 403)
        if portal == "admin" and u["role"] != "admin":
            return err("관리자 계정이 아닙니다.", "wrong_portal", 403)
        if u["status"] == "suspended":
            return err("이용이 정지된 계정입니다. 고객센터에 문의해주세요.", "suspended", 403)
        if u["status"] == "pending":
            return err("관리자 승인 후 이용 가능합니다.", "pending", 403)
        if u["status"] == "withdrawn":
            return err("탈퇴한 계정입니다.", "withdrawn", 403)
        session.clear()
        session["uid"] = u["id"]
        session["role"] = u["role"]
        session.permanent = bool(d.get("remember"))
        audit("login", "session", u["id"], f"{u['role']} 로그인", actor=u)
        return ok(user=user_by_id(u["id"]), redirect=("/admin" if u["role"] == "admin" else ("/manager" if u["role"] == "manager" else "/")),
                  demo=True, demo_notice=policy.DEMO_NOTICE)

    @app.post("/api/auth/logout")
    def auth_logout():
        session.clear()
        return ok()

    @app.get("/api/auth/check-phone")
    def auth_check_phone():
        p = phone_norm(request.args.get("phone", ""))
        exists = bool(q1("SELECT 1 FROM users WHERE phone=?", (p,)))
        return ok(available=not exists, phone=p)

    @app.post("/api/auth/verify")
    def auth_verify():
        d = body()
        method = d.get("method", "phone")
        phone = phone_norm(d.get("phone", ""))
        if method == "phone" and len(re.sub(r"\D", "", phone)) < 10:
            return err("휴대폰번호를 정확히 입력해주세요.")
        return ok(verified=True, method=method, phone=phone, token="demo-verify-token",
                  demo=True, demo_notice="체험용 모의 본인인증입니다. 실제 SMS 인증번호는 발송되지 않습니다.")

    @app.post("/api/auth/signup")
    def auth_signup():
        d = body()
        portal = d.get("portal", "guardian")
        name = (d.get("name") or "").strip()
        phone = phone_norm(d.get("phone") or "")
        password = d.get("password") or ""
        if not name or len(re.sub(r"\D", "", phone)) < 10:
            return err("이름과 휴대폰번호를 정확히 입력해주세요.")
        if len(password) < 6 or len(password) > 14:
            return err("비밀번호는 영문+숫자 6~14자를 입력해주세요.")
        if q1("SELECT 1 FROM users WHERE phone=?", (phone,)):
            return err("이미 가입된 휴대폰번호입니다.", "duplicate")
        if d.get("required_terms") is False:
            return err("필수 약관에 동의해주세요.")
        role = "manager" if portal == "manager" else "guardian"
        account_type = d.get("account_type") or ("manager" if role == "manager" else "self")
        status = "active"
        if role == "manager" and not setting_int("auto_approve_manager", 0):
            status = "pending" if d.get("verify_method", "phone") != "phone" else "active"
        invite = "GD-%04d" % random.randint(1000, 9999) if role == "guardian" else None
        uid = x("""INSERT INTO users(role,account_type,name,phone,password,email,status,guardian_name,guardian_phone,invite_code,marketing,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (role, account_type, name, phone, generate_password_hash(password), d.get("email"),
                 status, d.get("guardian_name"), phone_norm(d.get("guardian_phone") or ""), invite,
                 1 if d.get("marketing") else 0, now()))
        if role == "manager":
            x("""INSERT INTO manager_profiles(user_id,activity_name,title,intro,careers,educations,certs,grade,approved,region)
                 VALUES(?,?,?,?,?,?,?,?,?,?)""",
              (uid, d.get("activity_name") or f"{name} 매니저", d.get("title") or "", d.get("intro") or "",
               json.dumps(d.get("careers") or [], ensure_ascii=False),
               json.dumps(d.get("educations") or [], ensure_ascii=False),
               json.dumps(d.get("certs") or [], ensure_ascii=False),
               "일반", 1 if status == "active" else 0, d.get("region") or "서울"))
            notif(uid, "welcome", "protector 매니저 가입을 환영합니다.", "구인 피드에서 지원 가능한 일정을 확인해보세요.")
            for a in q("SELECT id FROM users WHERE role='admin'"):
                notif(a["id"], "admin", f"새 매니저 가입 신청: {name}", "매니저 관리에서 승인해주세요.")
        else:
            # self / guardian account gets a patient code of its own
            if account_type == "self":
                code = "PT-%04d" % random.randint(1000, 9999)
                x("INSERT INTO patients(guardian_id,name,phone,code,address,created_at) VALUES(?,?,?,?,?,?)",
                  (uid, name, phone, code, d.get("address") or "", now()))
            notif(uid, "welcome", "protector 가입을 환영합니다.", "병원동행 예약을 시작해보세요.")
        session.clear()
        session["uid"] = uid
        session["role"] = role
        return ok(user=user_by_id(uid), status=status, signup_done=True, account_type=account_type)

    @app.post("/api/auth/find-password")
    def auth_find_password():
        d = body()
        phone = phone_norm(d.get("phone") or "")
        u = q1("SELECT * FROM users WHERE phone=?", (phone,))
        if not u:
            return err("가입된 휴대폰번호를 찾을 수 없습니다.")
        # demo: verification code is always 123456
        return ok(found=True, phone=mask_phone(phone), code_hint="인증번호 6자리를 입력해주세요. (데모 인증번호: 123456)")

    @app.post("/api/auth/reset-password")
    def auth_reset_password():
        d = body()
        phone = phone_norm(d.get("phone") or "")
        code = (d.get("code") or "").strip()
        pw = d.get("password") or ""
        u = q1("SELECT * FROM users WHERE phone=?", (phone,))
        if not u:
            return err("가입된 휴대폰번호를 찾을 수 없습니다.")
        if code != "123456":
            return err("인증번호가 올바르지 않습니다.", "invalid_code")
        if len(pw) < 6 or len(pw) > 14:
            return err("비밀번호는 영문+숫자 6~14자를 입력해주세요.")
        x("UPDATE users SET password=? WHERE id=?", (generate_password_hash(pw), u["id"]))
        return ok(changed=True)

    @app.get("/api/me")
    @login_required()
    def me():
        u = current_user()
        d = user_by_id(u["id"])
        d.pop("password", None)
        d["phone"] = d["phone"]
        d["unread_notifications"] = q1("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0", (u["id"],))["c"]
        if u["role"] == "manager":
            d["unread_chats"] = q1("SELECT COUNT(*) c FROM messages m JOIN chats c2 ON c2.id=m.chat_id WHERE c2.manager_id=? AND m.is_read=0 AND m.sender_role='guardian'", (u["id"],))["c"]
            d["profile"] = manager_public(u["id"])
        else:
            d["unread_chats"] = q1("SELECT COUNT(*) c FROM messages m JOIN chats c2 ON c2.id=m.chat_id WHERE c2.guardian_id=? AND m.is_read=0 AND m.sender_role!='guardian'", (u["id"],))["c"]
            d["patients"] = rows("SELECT * FROM patients WHERE guardian_id=? ORDER BY id", (u["id"],))
            d["cards"] = rows("SELECT * FROM cards WHERE user_id=? ORDER BY is_default DESC, id", (u["id"],))
            d["coupons"] = rows("SELECT * FROM coupons WHERE user_id=? AND used=0", (u["id"],))
        d["demo_mode"] = policy.DEMO_MODE
        d["demo_notice"] = policy.DEMO_NOTICE
        return ok(user=d, demo=policy.demo_payload())

    @app.patch("/api/me")
    @login_required()
    def update_me():
        u = current_user()
        d = body()
        fields, args = [], []
        for k in ("name", "email", "guardian_name"):
            if k in d:
                fields.append(f"{k}=?")
                args.append(d[k])
        if "guardian_phone" in d:
            fields.append("guardian_phone=?")
            args.append(phone_norm(d["guardian_phone"]))
        if "marketing" in d:
            fields.append("marketing=?")
            args.append(1 if d["marketing"] else 0)
        if d.get("password"):
            if len(d["password"]) < 6:
                return err("비밀번호는 6자 이상이어야 합니다.")
            fields.append("password=?")
            args.append(generate_password_hash(d["password"]))
        if fields:
            args.append(u["id"])
            x(f"UPDATE users SET {', '.join(fields)} WHERE id=?", args)
        # guardian phone change ends location sharing (per APP_024)
        if "guardian_phone" in d and u["role"] == "guardian":
            notif(u["id"], "link", "보호자 연락처가 변경되었습니다.", "기존 연락처와의 GPS 위치 공유가 종료되었습니다.")
        return ok(user=user_by_id(u["id"]))

    @app.post("/api/me/deactivate")
    @login_required()
    def deactivate():
        u = current_user()
        if u["role"] == "admin":
            return err("관리자 계정은 해지할 수 없습니다.")
        # 회원 탈퇴 시 개인 식별 정보 즉시 파기(비식별화) + 위치정보 삭제
        x("UPDATE users SET status='withdrawn', name='탈퇴회원', email=NULL, guardian_name=NULL, guardian_phone=NULL WHERE id=?", (u["id"],))
        x("UPDATE bookings SET manager_lat=NULL, manager_lng=NULL, manager_loc_at=NULL, manager_loc_source=NULL WHERE guardian_id=? OR manager_id=?", (u["id"], u["id"]))
        audit("delete", "account", u["id"], "회원 탈퇴 — 개인 식별 정보 비식별화 및 위치정보 삭제")
        session.clear()
        return ok(withdrawn=True, purged=True)

    @app.post("/api/me/sns")
    @login_required()
    def sns_connect():
        d = body()
        provider = d.get("provider")
        if provider not in ("google", "kakao", "naver"):
            return err("지원하지 않는 SNS입니다.")
        return ok(provider=provider, connected=bool(d.get("connect", True)))

    @app.post("/api/demo/switch")
    def demo_switch():
        role = body().get("role", "guardian")
        phone = {"guardian": "010-1234-1234", "manager": "010-2222-3333", "admin": "admin"}[role]
        u = q1("SELECT * FROM users WHERE (role=? AND phone=?) OR (role='admin' AND email=?)", (role, phone, phone))
        if not u and role == "admin":
            u = q1("SELECT * FROM users WHERE role='admin'")
        if not u:
            return err("데모 계정을 찾을 수 없습니다.")
        session.clear()
        session["uid"] = u["id"]
        session["role"] = u["role"]
        return ok(user=user_by_id(u["id"]), redirect={"/admin": "/admin", "/manager": "/manager"}.get("/" + role, "/"))

    # ---------- guardian: main / addresses ----------
    @app.get("/api/main")
    @login_required(["guardian"])
    def guardian_main():
        u = current_user()
        today_iso = today().isoformat()
        upcoming = q1("""SELECT * FROM bookings WHERE guardian_id=? AND status IN ('received','matched')
                         AND booking_date>=? ORDER BY booking_date ASC, depart_time ASC LIMIT 1""", (u["id"], today_iso))
        active = q1("""SELECT * FROM bookings WHERE guardian_id=? AND status='in_progress' ORDER BY id DESC LIMIT 1""", (u["id"],))
        recent = q1("""SELECT * FROM bookings WHERE guardian_id=? ORDER BY id DESC LIMIT 1""", (u["id"],))
        return ok(
            location={"label": "아트리움", "address": "서울 강남구 언주로 211", "lat": 37.4882, "lng": 127.0856, "is_demo": True},
            upcoming=booking_dict(upcoming) if upcoming else None,
            active=booking_dict(active) if active else None,
            recent=booking_dict(recent) if recent else None,
            patients=rows("SELECT * FROM patients WHERE guardian_id=? ORDER BY id", (u["id"],)),
            is_self=(u["account_type"] == "self"),
            reminders=guardian_reminders(u["id"]),
            demo=True, demo_notice=policy.DEMO_NOTICE,
            unread_notifications=q1("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0", (u["id"],))["c"],
            unread_chats=q1("SELECT COUNT(*) c FROM messages m JOIN chats c2 ON c2.id=m.chat_id WHERE c2.guardian_id=? AND m.is_read=0 AND m.sender_role!='guardian'", (u["id"],))["c"],
        )

    @app.get("/api/guardian/reminders")
    @login_required(["guardian"])
    def guardian_reminders_api_v2():
        u = current_user()
        return ok(reminders=guardian_reminders(u["id"]), demo_notice="체험용 알림 목록 — 실제 알림톡/푸시는 발송되지 않습니다.")

    @app.get("/api/places")
    @login_required()
    def places_search():
        kw = (request.args.get("q") or "").strip()
        seed_places = [
            ("강남세브란스병원", "서울 강남구 언주로 211", 7.1),
            ("서울삼성병원", "서울 강남구 일원로 81", 9.4),
            ("서울아산병원", "서울 송파구 올림픽로43길 88", 14.8),
            ("아트리움", "서울 강남구 언주로 211", 0.0),
            ("서울특별시 관악구 봉천동 1234-12", "서울특별시 관악구 봉천동 1234-12", 12.4),
            ("서울특별시 강남구 대치동 123-12", "서울특별시 강남구 대치동 123-12", 9.2),
            ("서울 강남구 테헤란로 123-23", "서울 강남구 테헤란로 123-23", 3.0),
            ("서울성모병원", "서울 서초구 반포대로 222", 6.3),
            ("경희대학교병원", "서울 동대문구 경희대로 23", 11.2),
            ("건국대학교병원", "서울 광진구 능동로 120-1", 10.6),
        ]
        results = [{"name": n, "address": a, "distance_km": dm} for n, a, dm in seed_places
                   if not kw or kw.replace(" ", "") in (n + a).replace(" ", "")]
        if not results:
            results = [{"name": kw, "address": kw, "distance_km": 5.0}]
        if kw:
            x("INSERT INTO searches(user_id,keyword,created_at) VALUES(?,?,?)", (current_user()["id"], kw, now()))
        return ok(results=results[:8])

    @app.get("/api/quote")
    @login_required(["guardian"])
    def quote():
        u = current_user()
        dist = float(request.args.get("distance_km") or 0)
        hours = int(request.args.get("care_hours") or setting_int("min_hours", 3))
        coupon_id = request.args.get("coupon_id")
        wheelchair = request.args.get("wheelchair") or "없음"
        qt = fare_quote(dist, hours, int(coupon_id) if coupon_id else None, u["id"], wheelchair=wheelchair)
        return ok(quote=qt, demo_notice="체험용 견적 — 실제 결제·청구는 이루어지지 않습니다.")

    # ---------- guardian: bookings ----------
    @app.get("/api/bookings")
    @login_required(["guardian"])
    def bookings_list():
        u = current_user()
        tab = request.args.get("tab", "active")
        if tab == "done":
            rs = q("SELECT * FROM bookings WHERE guardian_id=? AND status IN ('completed','cancelled') ORDER BY booking_date DESC", (u["id"],))
        elif tab == "all":
            rs = q("SELECT * FROM bookings WHERE guardian_id=? ORDER BY id DESC", (u["id"],))
        else:
            rs = q("""SELECT * FROM bookings WHERE guardian_id=? AND status IN ('received','matched','in_progress')
                      ORDER BY booking_date ASC""", (u["id"],))
        return ok(bookings=[booking_dict(r) for r in rs])

    @app.post("/api/bookings")
    @login_required(["guardian"])
    def booking_create():
        u = current_user()
        d = body()
        need = ["booking_date", "depart_time", "from_addr", "to_addr", "home_addr"]
        for k in need:
            if not d.get(k):
                return err(f"{k} 값이 필요합니다.")
        hours = int(d.get("care_hours") or setting_int("min_hours", 3))
        dist = float(d.get("distance_km") or 0)
        wheelchair = d.get("wheelchair") or "없음"
        coupon = q1("SELECT * FROM coupons WHERE id=? AND user_id=? AND used=0", (d.get("coupon_id") or -1, u["id"]))
        qt = fare_quote(dist, hours, coupon["id"] if coupon else None, u["id"], wheelchair=wheelchair)
        code = "WD-%d" % random.randint(100000, 999999)
        while q1("SELECT 1 FROM bookings WHERE code=?", (code,)):
            code = "WD-%d" % random.randint(100000, 999999)
        checkin_code = "%04d" % random.randint(0, 9999)
        pref_id = int(d.get("preferred_manager_id") or 0) or None
        pref = None
        if pref_id:
            mu = q1("SELECT * FROM users WHERE id=? AND role='manager' AND status='active'", (pref_id,))
            mp = q1("SELECT * FROM manager_profiles WHERE user_id=? AND approved=1", (pref_id,)) if mu else None
            if mu and mp:
                pref = mu
            else:
                pref_id = None
        bid = x("""INSERT INTO bookings(code,guardian_id,patient_id,patient_name,service,status,booking_date,depart_time,
                   care_hours,treat_time,from_addr,to_addr,home_addr,distance_km,wheelchair,request_note,
                   amount,coupon_id,discount,total,pay_method,card_id,payment_status,created_at,
                   quote_json, checkin_code, preferred_manager_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (code, u["id"], d.get("patient_id"), d.get("patient_name") or "성춘향", "walk", "received",
                 d["booking_date"], d["depart_time"], hours, d.get("treat_time") or "",
                 d["from_addr"], d["to_addr"], d["home_addr"], dist,
                 wheelchair, d.get("request_note") or "",
                 qt["amount"], qt["coupon"]["id"] if qt["coupon"] else None, qt["discount"], qt["total"],
                 d.get("pay_method") or "카드", d.get("card_id"), "paid" if qt["total"] > 0 else "unpaid", now(),
                 json.dumps(qt, ensure_ascii=False), checkin_code, pref_id))
        if qt["coupon"]:
            x("UPDATE coupons SET used=1, used_booking_id=? WHERE id=?", (bid, qt["coupon"]["id"]))
        x("""INSERT INTO payments(booking_id,user_id,amount,discount,method,card_label,status,created_at)
             VALUES(?,?,?,?,?,?,'paid',?)""",
          (bid, u["id"], qt["total"], qt["discount"], d.get("pay_method") or "카드", d.get("pay_method") or "카드", now()))
        b_row = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        win_s, win_e = booking_window(b_row)
        pref_conflict = None
        if pref_id and win_s:
            pref_conflict = manager_conflict(pref_id, win_s, win_e, exclude_booking_id=bid)
        for m in q("SELECT id FROM users WHERE role='manager' AND status='active' AND id!=?", (pref_id or 0,)):
            notif(m["id"], "job", "새 병원동행 구인이 등록되었습니다.", f"{d['from_addr']} → {d['to_addr']} / {d['booking_date']} {d['depart_time']}")
        if pref_id and not pref_conflict:
            x("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,'applied',?)", (bid, pref_id, now()))
            notif(pref_id, "rebook", "이전 매니저로 재예약 요청이 도착했습니다.",
                  f"{d['booking_date']} {d['depart_time']} · {d['from_addr']} → {d['to_addr']}")
            post_message(chat_for(u["id"], pref_id, bid), u["id"], "guardian",
                         "이전에 함께한 매니저님으로 다시 예약을 신청했습니다. 확인 부탁드립니다.")
        notif(u["id"], "booking", "병원동행 예약신청이 완료되었습니다.",
              "24시간 내에 지원자를 확정해주세요. (체험용 모의 결제로 처리되었습니다)")
        record_alimtalk(b_row, "booked", "예약 접수", "병원동행 예약이 접수되었습니다. 도우미를 찾는 중입니다.")
        audit("create", "booking", bid, f"병원동행 예약 생성 · 결제(체험용) {qt['total']:,}원")
        rec = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        mgrs = rows("""SELECT mp.user_id FROM manager_profiles mp JOIN users mu ON mu.id=mp.user_id
                       WHERE mp.approved=1 AND mu.status='active' ORDER BY mp.rating DESC LIMIT 3""")
        rec_d = booking_dict(rec)
        rec_d["checkin_code"] = checkin_code
        return ok(booking=rec_d, recommended=[manager_public(m["user_id"]) for m in mgrs],
                  quote=qt, hire_deadline="24시간",
                  preferred_manager=manager_public(pref_id) if pref_id else None,
                  preferred_conflict=pref_conflict,
                  demo=True, demo_notice="체험용 모의 결제로 접수되었습니다. 실제 카드 청구·PG 결제는 없습니다.")

    @app.get("/api/bookings/<int:bid>")
    @login_required()
    def booking_get(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if u["role"] == "guardian" and b["guardian_id"] != u["id"]:
            audit("denied", "booking", bid, "무관한 보호자의 예약 상세 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if u["role"] == "manager" and b["manager_id"] != u["id"]:
            applied = q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (bid, u["id"]))
            if not applied:
                audit("denied", "booking", bid, "무관한 매니저의 예약 상세 접근 차단(403)")
                return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        audit("view", "booking", bid, f"예약 상세 조회 ({u['role']})")
        rep = q1("SELECT * FROM care_reports WHERE booking_id=? AND deleted=0", (bid,))
        out = dict(booking=booking_dict(b),
                   applications=[manager_public(a["manager_id"]) for a in q("SELECT * FROM applications WHERE booking_id=?", (bid,))],
                   review=rowdict(q1("SELECT * FROM reviews WHERE booking_id=? AND deleted=0", (bid,))),
                   timeline=timeline_for_booking(b),
                   alimtalk_logs=alimtalk_for_booking(bid),
                   compensation_logs=rows("SELECT * FROM compensation_logs WHERE booking_id=? ORDER BY id DESC", (bid,)),
                   sos=[sos_dict(s) for s in q("SELECT * FROM sos_events WHERE booking_id=? ORDER BY id DESC LIMIT 5", (bid,))],
                   report=report_dict(rep) if rep else None,
                   checkin=checkin_summary(b),
                   demo_notice=policy.DEMO_NOTICE)
        if u["role"] == "guardian" and b["guardian_id"] == u["id"]:
            out["checkin_code"] = b["checkin_code"]
        if u["role"] == "admin":
            out["checkin_code"] = b["checkin_code"]
        return ok(**out)

    @app.get("/api/bookings/<int:bid>/cancel-preview")
    @login_required(["guardian"])
    def booking_cancel_preview_v2(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        cq = cancel_quote_for(b)
        cq["non_refund_amount"] = int(b["total"] or 0) - cq["refund_amount"]
        cq["total"] = int(b["total"] or 0)
        return ok(preview=cq, booking=booking_dict(b))

    def _cancel_booking(b, reason, by):
        cq = cancel_quote_for(b)
        rate = cq["refund_rate"]
        refund = cq["refund_amount"]
        pay_status = "refunded" if rate == 100 else ("partial_refunded" if rate > 0 else "cancelled")
        new_payment_status = "refunded" if rate == 100 else ("partial_refunded" if rate > 0 else b["payment_status"])
        x("""UPDATE bookings SET status='cancelled', cancel_reason=?, canceled_by=?, refund_amount=?, refund_rate=?,
                 cancel_tier=?, payment_status=? WHERE id=?""",
          (reason, by, refund, rate, cq["tier"], new_payment_status, b["id"]))
        x("UPDATE payments SET status=?, cancel_reason=? WHERE booking_id=?", (pay_status, reason, b["id"]))
        if b["coupon_id"]:
            x("UPDATE coupons SET used=0, used_booking_id=NULL WHERE id=?", (b["coupon_id"],))
        if b["manager_id"]:
            notif(b["manager_id"], "cancel", "예약이 취소되었습니다.", f"{b['booking_date']} {b['depart_time']} 동행 예약이 취소되었습니다. 사유: {reason}")
        refund_text = {"full": f"결제금액 100% ({refund:,}원) 환불",
                       "partial": f"결제금액 50% ({refund:,}원) 부분 환불",
                       "none": "환불 불가 (이용 2시간 전 미만)"}[cq["tier"]]
        notif(b["guardian_id"], "cancel", "예약이 취소되었습니다." if by != "guardian" else "예약 취소가 완료되었습니다.",
              f"환불: {refund_text} (체험용 모의 환불)")
        record_alimtalk(b, "cancel", "예약 취소", f"예약이 취소되었습니다. 환불: {refund_text}")
        audit("update", "booking", b["id"], f"예약 취소 (by={by}) · 환불 {rate}% {refund:,}원 · 사유: {reason}")
        res = dict(cq)
        res.update({"refund": refund, "free_cancel": rate == 100, "hours_left": cq["hours_left"], "status": "cancelled",
                    "refund_text": refund_text})
        return res

    @app.post("/api/bookings/<int:bid>/cancel")
    @login_required(["guardian"])
    def booking_cancel(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if b["status"] in ("completed", "cancelled"):
            return err("취소할 수 없는 상태입니다.")
        reason = (body().get("reason") or "").strip()
        if not reason:
            return err("취소 사유를 입력해주세요.")
        return ok(result=_cancel_booking(b, reason, "guardian"))

    @app.get("/api/bookings/<int:bid>/rebook")
    @login_required(["guardian"])
    def booking_rebook_v2(bid):
        """‘이 매니저로 다시 예약’ — 이전 예약의 서비스 유형·장소·매니저를 미리채워 스텝 위저드로 이동."""
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if b["status"] != "completed":
            return err("이용 완료된 예약에서만 다시 예약할 수 있습니다.")
        pref = manager_public(b["manager_id"]) if b["manager_id"] else None
        prefill = {
            "service": "walk", "booking_date": add_days_iso(14), "depart_time": b["depart_time"],
            "treat_time": b["treat_time"] or "", "care_hours": b["care_hours"],
            "wheelchair": b["wheelchair"] or "없음", "request_note": b["request_note"] or "",
            "from": {"name": b["from_addr"], "address": b["from_addr"], "distance_km": 0},
            "to": {"name": b["to_addr"], "address": b["to_addr"], "distance_km": b["distance_km"] or 0},
            "home": {"name": b["home_addr"], "address": b["home_addr"], "distance_km": 0},
            "distance_km": b["distance_km"] or 0,
            "patient_id": b["patient_id"], "patient_name": b["patient_name"],
            "preferred_manager_id": b["manager_id"], "preferred_manager": pref,
            "from_booking_id": b["id"], "from_booking_code": b["code"],
        }
        audit("view", "booking", bid, "재예약 원클릭 정보 조회")
        return ok(prefill=prefill, demo_notice="체험용 — 이전 예약 정보가 미리 입력된 스텝 위저드로 이동합니다.")

    @app.post("/api/bookings/<int:bid>/hire")
    @login_required(["guardian"])
    def booking_hire(bid):
        u = current_user()
        d = body()
        mid = int(d.get("manager_id") or 0)
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if not q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (bid, mid)):
            return err("해당 예약에 지원하지 않은 매니저입니다.", "not_applicant")
        if not q1("SELECT 1 FROM users WHERE id=? AND role='manager' AND status='active'", (mid,)):
            return err("배정할 수 없는 매니저입니다.")
        win_s, win_e = booking_window(b)
        if win_s:
            conflict = manager_conflict(mid, win_s, win_e, exclude_booking_id=bid)
            if conflict:
                return err(f"해당 매니저는 같은 시간대에 다른 예약({conflict['label']} · {conflict['when']})이 있어 확정할 수 없습니다.",
                           "schedule_conflict", 409)
        # 동시 수락 Race Condition 방지: BEGIN IMMEDIATE + 조건부 UPDATE
        try:
            with tx() as conn:
                cur = conn.execute("UPDATE bookings SET manager_id=?, status='matched' WHERE id=? AND status='received' AND manager_id IS NULL", (mid, bid))
                if cur.rowcount != 1:
                    raise ValueError("already_taken")
        except ValueError:
            return err("이미 다른 매니저가 확정한 예약입니다. 목록을 새로고침 해주세요.", "already_taken", 409)
        x("UPDATE applications SET status='hired' WHERE booking_id=? AND manager_id=?", (bid, mid))
        x("UPDATE applications SET status='candidate' WHERE booking_id=? AND manager_id!=?", (bid, mid))
        cid = chat_for(u["id"], mid, bid)
        post_message(cid, u["id"], "guardian",
                     f"동행 예약이 확정되었습니다.\n동행일 : {b['booking_date']}\n동행시간 : {b['depart_time']}\n이용시간 : {b['care_hours']}시간\n출발지 : {b['from_addr']}")
        notif(mid, "hired", "병원동행 매니저로 확정되었습니다.", f"{b['booking_date']} {b['depart_time']} · {b['from_addr']}")
        notif(u["id"], "hired", "도우미가 확정되었습니다.", f"현장 인증 코드: {b['checkin_code'] or '-'} (당일 매니저에게 알려주세요)")
        record_alimtalk(b, "matched", "도우미 확정", f"{b['booking_date']} {b['depart_time']} 동행 매니저가 확정되었습니다.")
        for a in q("SELECT manager_id FROM applications WHERE booking_id=? AND manager_id!=?", (bid, mid)):
            notif(a["manager_id"], "candidate", "지원 결과 안내", "해당 건은 다른 매니저가 확정되었습니다. 후보 등록되었습니다.")
        audit("update", "booking", bid, f"매니저 {mid} 확정(hire)")
        return ok(booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))))

    @app.post("/api/bookings/<int:bid>/hire/cancel")
    @login_required(["guardian"])
    def booking_hire_cancel(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b or not b["manager_id"]:
            return err("확정된 매니저가 없습니다.")
        reason = (body().get("reason") or "").strip()
        if not reason:
            return err("취소 사유를 입력해주세요.")
        mid = b["manager_id"]
        x("UPDATE bookings SET manager_id=NULL, status='received' WHERE id=?", (bid,))
        x("UPDATE applications SET status='applied' WHERE booking_id=? AND manager_id=?", (bid, mid))
        notif(mid, "hire_cancel", "고용이 취소되었습니다.", f"사유: {reason}")
        audit("update", "booking", bid, f"매니저 {mid} 고용 취소: {reason}")
        return ok(cancelled=True)

    @app.get("/api/bookings/<int:bid>/applicants")
    @login_required(["guardian"])
    def booking_applicants(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        apps = q("SELECT * FROM applications WHERE booking_id=?", (bid,))
        out = []
        for a in apps:
            m = manager_public(a["manager_id"])
            m["application_status"] = a["status"]
            m["hired"] = (b["manager_id"] == a["manager_id"])
            out.append(m)
        return ok(booking=booking_dict(b), applicants=out)

    @app.post("/api/bookings/<int:bid>/review")
    @login_required(["guardian"])
    def booking_review(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        d = body()
        rating = int(d.get("rating") or 0)
        if not 1 <= rating <= 5:
            return err("별점을 선택해주세요.")
        if q1("SELECT 1 FROM reviews WHERE booking_id=? AND deleted=0", (bid,)):
            return err("이미 리뷰를 등록했습니다.")
        rid = x("INSERT INTO reviews(booking_id,guardian_id,manager_id,rating,body,deleted,created_at) VALUES(?,?,?,?,?,0,?)",
                (bid, u["id"], b["manager_id"], rating, (d.get("body") or "").strip(), now()))
        if b["manager_id"]:
            recalc_manager(b["manager_id"])
            notif(b["manager_id"], "review", "새 리뷰가 등록되었습니다.", f"{rating}점 · {(d.get('body') or '')[:30]}")
        return ok(review=rowdict(q1("SELECT * FROM reviews WHERE id=?", (rid,))))

    @app.post("/api/bookings/<int:bid>/complete")
    @login_required(["guardian"])
    def booking_complete(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND guardian_id=?", (bid, u["id"]))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if b["status"] not in ("in_progress", "completed"):
            return err("완료할 수 있는 상태가 아닙니다.")
        extra = b["extra_amount"] or 0
        x("UPDATE bookings SET status='completed', final_amount=?, payment_status=? WHERE id=?",
          (extra, "paid" if extra else b["payment_status"], bid))
        if extra and not q1("SELECT 1 FROM payments WHERE booking_id=? AND amount=?", (bid, extra)):
            x("INSERT INTO payments(booking_id,user_id,manager_id,amount,discount,method,card_label,status,created_at) VALUES(?,?,?,?,0,?,?,'paid',?)",
              (bid, u["id"], b["manager_id"], extra, b["pay_method"] or "카드", b["pay_method"] or "카드", now()))
        if b["manager_id"] and not q1("SELECT 1 FROM settlements WHERE booking_id=? AND status!='rejected'", (bid,)):
            gross = (b["amount"] or 0) + extra
            fee_rate = float(setting("fee_rate", 10))
            fee = money(gross * fee_rate / 100)
            prof = q1("SELECT grade FROM manager_profiles WHERE user_id=?", (b["manager_id"],))
            grade = prof["grade"] if prof else "일반"
            inc_rate = 0.0
            if grade == "프로":
                inc_rate = float(setting("incentive_pro", 3))
            elif grade == "베스트":
                inc_rate = float(setting("incentive_best", 5))
            incentive = money(gross * inc_rate / 100)
            x("""INSERT INTO settlements(manager_id,booking_id,gross,fee_rate,fee,incentive_rate,incentive,net,status,created_at)
                 VALUES(?,?,?,?,?,?,?,?,'pending',?)""",
              (b["manager_id"], bid, gross, fee_rate, fee, inc_rate, incentive, gross - fee + incentive, now()))
            notif(b["manager_id"], "settlement", "보호자가 동행 완료를 확인했습니다.", "수익금 정산 대기 상태로 전환되었습니다.")
        notif(u["id"], "review", "동행은 어떠셨나요? 리뷰를 남겨주세요.", "소중한 후기가 매니저에게 큰 힘이 됩니다.")
        return ok(booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))), extra_amount=extra)

    @app.get("/api/managers/<int:mid>")
    @login_required()
    def manager_detail(mid):
        m = manager_public(mid)
        if not m:
            return err("매니저를 찾을 수 없습니다.", "not_found", 404)
        revs = rows("SELECT rating, body, created_at FROM reviews WHERE manager_id=? AND deleted=0 ORDER BY id DESC LIMIT 20", (mid,))
        return ok(manager=m, reviews=revs)

    # ---------- guardian: live location ----------
    @app.get("/api/live/<int:bid>")
    @login_required()
    def live(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if u["role"] == "guardian" and b["guardian_id"] != u["id"]:
            audit("denied", "location", bid, "무관한 보호자의 실시간 위치 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if u["role"] == "manager" and b["manager_id"] != u["id"]:
            audit("denied", "location", bid, "무관한 매니저의 실시간 위치 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        audit("view", "location", bid, f"실시간 위치 조회 ({u['role']})")
        pat = q1("SELECT * FROM patients WHERE id=?", (b["patient_id"],)) if b["patient_id"] else None
        loc_at = b["manager_loc_at"]
        age = age_seconds(loc_at)
        stale = policy.location_staleness(age)
        stale["updated_at"] = loc_at
        stale["last_received_at"] = loc_at
        stale["source"] = b["manager_loc_source"] or "체험용 위치 시뮬레이션"
        stale["is_demo"] = True
        return ok(
            booking=booking_dict(b),
            manager=manager_public(b["manager_id"]) if b["manager_id"] else None,
            manager_location={"lat": b["manager_lat"] or 37.4801, "lng": b["manager_lng"] or 126.9520,
                              "label": "매니저 현재 위치", "updated_at": loc_at, "age_seconds": stale.get("age_seconds"),
                              "stale": stale["stale"], "stale_level": stale["level"], "stale_label": stale["label"],
                              "warning": stale["warning"], "source": stale["source"], "is_demo": True},
            location_status=stale,
            patient_location={"lat": pat["lat"] if pat else 37.4784, "lng": pat["lng"] if pat else 126.9516,
                              "label": pat["name"] if pat else "환자", "address": pat["address"] if pat else ""},
            progress=[{"key": "pickup", "label": "픽업완료", "at": b["pickup_at"], "done": bool(b["pickup_at"])},
                      {"key": "arrive", "label": "병원도착", "at": b["arrive_at"], "done": bool(b["arrive_at"])},
                      {"key": "return", "label": "귀가완료", "at": b["return_at"], "done": bool(b["return_at"])}],
            timeline=timeline_for_booking(b),
            checkin=checkin_summary(b),
            demo_notice=policy.DEMO_NOTICE,
        )

    # ---------- guardian: patients ----------
    @app.get("/api/patients")
    @login_required(["guardian"])
    def patients():
        u = current_user()
        audit("view", "patient", None, "환자 정보 목록 조회")
        return ok(patients=rows("SELECT * FROM patients WHERE guardian_id=? ORDER BY id", (u["id"],)))

    @app.post("/api/patients")
    @login_required(["guardian"])
    def patient_add():
        u = current_user()
        d = body()
        name = (d.get("name") or "").strip()
        code = (d.get("code") or "").strip().upper()
        if not name:
            return err("환자 성함을 입력해주세요.")
        if code:
            target = q1("SELECT * FROM patients WHERE code=?", (code,))
            if not target:
                return err("유효하지 않은 환자 코드입니다.", "invalid_code")
            if target["guardian_id"] == u["id"]:
                return err("이미 연동된 환자입니다.")
            new_pid = x("INSERT INTO patients(guardian_id,name,phone,code,address,lat,lng,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (u["id"], target["name"], target["phone"], target["code"] + "-L%d" % u["id"], target["address"], target["lat"], target["lng"], now()))
            notif(u["id"], "link", "환자 정보가 연동되었습니다.", f"{target['name']} 님의 실시간 위치를 확인할 수 있습니다.")
            audit("create", "patient", new_pid, f"환자 정보 연동(코드 {code})")
            return ok(linked=True, patients=rows("SELECT * FROM patients WHERE guardian_id=?", (u["id"],)))
        code = "PT-%04d" % random.randint(1000, 9999)
        new_pid = x("INSERT INTO patients(guardian_id,name,phone,code,address,lat,lng,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (u["id"], name, phone_norm(d.get("phone") or ""), code, d.get("address") or "", 37.4784, 126.9516, now()))
        audit("create", "patient", new_pid, f"환자 정보 등록 · 건강/위치정보 수집")
        return ok(patients=rows("SELECT * FROM patients WHERE guardian_id=?", (u["id"],)))

    @app.delete("/api/patients/<int:pid>")
    @login_required(["guardian"])
    def patient_delete(pid):
        u = current_user()
        p = q1("SELECT * FROM patients WHERE id=?", (pid,))
        if not p:
            return err("환자를 찾을 수 없습니다.", "not_found", 404)
        if p["guardian_id"] != u["id"]:
            audit("denied", "patient", pid, "무관한 보호자의 환자 정보 삭제 시도 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        # 실제 삭제: 환자 행 + 연결된 위치정보 + 관련 예약의 위치기록 파기
        with tx() as conn:
            conn.execute("UPDATE bookings SET manager_lat=NULL, manager_lng=NULL, manager_loc_at=NULL, manager_loc_source=NULL, patient_id=NULL, patient_name='(삭제된 환자)' WHERE patient_id=?", (pid,))
            conn.execute("DELETE FROM patients WHERE id=?", (pid,))
        audit("delete", "patient", pid, f"환자 정보 영구 삭제: {p['name']} · 위치정보 파기 완료")
        return ok(patients=rows("SELECT * FROM patients WHERE guardian_id=?", (u["id"],)), purged=True)

    # ---------- guardian: cards & coupons ----------
    @app.get("/api/cards")
    @login_required()
    def cards():
        u = current_user()
        return ok(cards=rows("SELECT * FROM cards WHERE user_id=? ORDER BY is_default DESC, id", (u["id"],)))

    @app.post("/api/cards")
    @login_required()
    def card_add():
        u = current_user()
        d = body()
        num = re.sub(r"\D", "", d.get("number") or "")
        exp = (d.get("exp") or "").replace(" ", "")
        if len(num) < 15 or not re.match(r"^\d{2}/\d{2}$", exp):
            return err("카드번호 16자리와 유효기간(MM/YY)을 정확히 입력해주세요.")
        brands = {"4": "하나카드", "5": "롯데카드", "9": "ADRBank", "3": "삼성카드", "8": "국민카드"}
        brand = brands.get(num[0], "국민카드")
        masked = num[:4] + "*****" + num[-4:]
        cid = x("INSERT INTO cards(user_id,brand,number,last4,exp,card_type,is_default,created_at) VALUES(?,?,?,?,?,?,0,?)",
                (u["id"], brand, masked, num[-4:], exp, d.get("card_type") or "개인", now()))
        if not q1("SELECT 1 FROM cards WHERE user_id=? AND is_default=1", (u["id"],)):
            x("UPDATE cards SET is_default=1 WHERE id=?", (cid,))
        return ok(card=rowdict(q1("SELECT * FROM cards WHERE id=?", (cid,))), brand=brand,
                  cards=rows("SELECT * FROM cards WHERE user_id=?", (u["id"],)))

    @app.delete("/api/cards/<int:cid>")
    @login_required()
    def card_delete(cid):
        u = current_user()
        x("DELETE FROM cards WHERE id=? AND user_id=?", (cid, u["id"]))
        return ok(cards=rows("SELECT * FROM cards WHERE user_id=?", (u["id"],)))

    @app.get("/api/coupons")
    @login_required(["guardian"])
    def coupon_list():
        u = current_user()
        return ok(coupons=rows("SELECT * FROM coupons WHERE user_id=? ORDER BY used, id DESC", (u["id"],)))

    @app.post("/api/coupons/register")
    @login_required(["guardian"])
    def coupon_register():
        u = current_user()
        code = (body().get("code") or "").strip().upper()
        cp = q1("SELECT * FROM coupons WHERE code=?", (code,))
        if not cp:
            return err("유효하지 않은 쿠폰 번호입니다.", "invalid_coupon")
        if cp["user_id"] and cp["user_id"] != u["id"]:
            return err("이미 사용된 쿠폰 번호입니다.", "used_coupon")
        if cp["user_id"] == u["id"]:
            return err("이미 등록된 쿠폰입니다.", "already")
        x("UPDATE coupons SET user_id=? WHERE id=?", (u["id"], cp["id"]))
        return ok(coupons=rows("SELECT * FROM coupons WHERE user_id=?", (u["id"],)))

    # ---------- notifications ----------
    @app.get("/api/notifications")
    @login_required()
    def notifications():
        u = current_user()
        rs = rows("SELECT * FROM notifications WHERE user_id=? ORDER BY is_read ASC, id DESC LIMIT 60", (u["id"],))
        return ok(notifications=rs, unread=sum(1 for r in rs if not r["is_read"]))

    @app.post("/api/notifications/<int:nid>/read")
    @login_required()
    def notif_read(nid):
        u = current_user()
        x("UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?", (nid, u["id"]))
        return ok()

    @app.post("/api/notifications/read-all")
    @login_required()
    def notif_read_all():
        u = current_user()
        x("UPDATE notifications SET is_read=1 WHERE user_id=?", (u["id"],))
        return ok()

    # ---------- chat ----------
    def chat_preview(c, uid, role):
        other_id = c["guardian_id"] if role == "manager" else c["manager_id"]
        if c["is_support"]:
            other = {"id": None, "name": "보호자 운영팀", "role": "admin", "photo": None}
        else:
            ou = q1("SELECT * FROM users WHERE id=?", (other_id,))
            if not ou:
                other = {"id": None, "name": "알 수 없음", "role": "unknown"}
            elif ou["role"] == "manager":
                mp = manager_public(ou["id"])
                other = {"id": ou["id"], "name": mp["activity_name"], "role": "manager", "rating": mp["rating"], "photo": mp["photo"], "grade": mp["grade"]}
            else:
                other = {"id": ou["id"], "name": ou["name"], "role": "guardian", "phone": mask_phone(ou["phone"])}
        last = q1("SELECT * FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 1", (c["id"],))
        unread = q1("SELECT COUNT(*) n FROM messages WHERE chat_id=? AND is_read=0 AND sender_role!=?", (c["id"], role))["n"]
        booking = q1("SELECT * FROM bookings WHERE id=?", (c["booking_id"],)) if c["booking_id"] else None
        return {"id": c["id"], "other": other, "last_message": last["body"] if last else "",
                "last_at": last["created_at"] if last else c["created_at"], "unread": unread,
                "booking": booking_dict(booking, with_people=False) if booking else None,
                "is_support": bool(c["is_support"]),
                "in_progress": bool(booking and booking["status"] in ("matched", "in_progress"))}

    @app.get("/api/chats")
    @login_required()
    def chats_list():
        u = current_user()
        flt = request.args.get("filter", "all")
        kw = (request.args.get("q") or "").strip()
        col = "manager_id" if u["role"] == "manager" else "guardian_id"
        rs = q(f"SELECT * FROM chats WHERE {col}=? ORDER BY updated_at DESC", (u["id"],))
        out = []
        for c in rs:
            p = chat_preview(c, u["id"], u["role"])
            if flt == "unread" and not p["unread"]:
                continue
            if flt == "booking" and not p["in_progress"]:
                continue
            if kw and kw not in p["other"]["name"]:
                continue
            out.append(p)
        return ok(chats=out, total=len(out))

    @app.post("/api/chats/open")
    @login_required()
    def chat_open():
        u = current_user()
        d = body()
        if u["role"] == "guardian":
            mid = int(d.get("manager_id") or 0)
            if not q1("SELECT 1 FROM users WHERE id=? AND role='manager'", (mid,)):
                return err("매니저를 찾을 수 없습니다.", "not_found", 404)
            cid = chat_for(u["id"], mid, d.get("booking_id"))
        else:
            gid = int(d.get("guardian_id") or 0)
            if not gid:
                return err("보호자를 찾을 수 없습니다.", "not_found", 404)
            cid = chat_for(gid, u["id"], d.get("booking_id"))
        return ok(chat_id=cid)

    @app.get("/api/chats/<int:cid>/messages")
    @login_required()
    def chat_messages(cid):
        u = current_user()
        c = q1("SELECT * FROM chats WHERE id=?", (cid,))
        if not c:
            return err("채팅방을 찾을 수 없습니다.", "not_found", 404)
        if u["id"] not in (c["guardian_id"], c["manager_id"]) and u["role"] != "admin":
            return err("권한이 없습니다.", "forbidden", 403)
        msgs = rows("SELECT * FROM messages WHERE chat_id=? ORDER BY id", (cid,))
        x("UPDATE messages SET is_read=1 WHERE chat_id=? AND sender_id!=?", (cid, u["id"]))
        booking = q1("SELECT * FROM bookings WHERE id=?", (c["booking_id"],)) if c["booking_id"] else None
        other = None
        if c["is_support"]:
            other = {"id": None, "name": "보호자 운영팀", "role": "admin"}
        else:
            other_id = c["manager_id"] if u["role"] == "guardian" else c["guardian_id"]
            other = manager_public(other_id) if u["role"] == "guardian" else rowdict(q1("SELECT id,name,phone FROM users WHERE id=?", (other_id,)))
        return ok(messages=msgs, other=other, booking=booking_dict(booking) if booking else None,
                  is_support=bool(c["is_support"]), chat_id=cid)

    @app.post("/api/chats/<int:cid>/messages")
    @login_required()
    def chat_send(cid):
        u = current_user()
        c = q1("SELECT * FROM chats WHERE id=?", (cid,))
        if not c:
            return err("채팅방을 찾을 수 없습니다.", "not_found", 404)
        if u["id"] not in (c["guardian_id"], c["manager_id"]) and u["role"] != "admin":
            return err("권한이 없습니다.", "forbidden", 403)
        text = (body().get("body") or "").strip()
        if not text:
            return err("메시지를 입력해주세요.")
        if len(text) > 2000:
            return err("메시지는 2000자 이내로 입력해주세요.")
        msg = post_message(cid, u["id"], u["role"], text)
        target = c["manager_id"] if u["role"] == "guardian" else c["guardian_id"]
        if target:
            notif(target, "chat", "새 메시지가 도착했습니다.", text[:40])
        return ok(message=rowdict(msg))

    @app.post("/api/chats/delete")
    @login_required()
    def chat_delete():
        u = current_user()
        ids = body().get("ids") or []
        col = "manager_id" if u["role"] == "manager" else "guardian_id"
        for cid in ids:
            x(f"DELETE FROM messages WHERE chat_id=? AND chat_id IN (SELECT id FROM chats WHERE {col}=?)", (cid, u["id"]))
            x(f"DELETE FROM chats WHERE id=? AND {col}=?", (cid, u["id"]))
        return ok(deleted=len(ids))

    # ---------- community ----------
    CATEGORIES = ["3차병원(상급종합병원)", "2차병원(종합병원)", "1차병원"]
    SUB = {
        "3차병원(상급종합병원)": ["강북삼성", "건국대", "경희대", "고대구로", "삼성서울", "서울아산", "서울성모", "세브란스"],
        "2차병원(종합병원)": ["경희대", "건국대", "삼성서울", "고대구로"],
        "1차병원": ["서울", "경기", "인천", "부산", "대구", "광주", "대전", "강원", "충북", "전북", "경북", "경남", "제주"],
    }

    @app.get("/api/community/categories")
    @login_required()
    def community_categories():
        return ok(categories=[{"name": c, "subs": SUB[c]} for c in CATEGORIES])

    @app.get("/api/posts")
    @login_required()
    def posts_list():
        cat = request.args.get("category", "")
        sub = request.args.get("sub", "")
        kw = (request.args.get("q") or "").strip()
        sql = "SELECT * FROM posts WHERE deleted=0"
        args = []
        if cat:
            sql += " AND category=?"
            args.append(cat)
        if sub:
            sql += " AND sub_category=?"
            args.append(sub)
        if kw:
            sql += " AND (body LIKE ? OR title LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql += " ORDER BY id DESC"
        out = []
        for p in q(sql, args):
            d = rowdict(p)
            d["comment_count"] = q1("SELECT COUNT(*) c FROM comments WHERE post_id=? AND deleted=0", (p["id"],))["c"]
            out.append(d)
        return ok(posts=out, categories=CATEGORIES)

    @app.post("/api/posts")
    @login_required()
    def post_create():
        u = current_user()
        d = body()
        text = (d.get("body") or "").strip()
        cat = d.get("category") or CATEGORIES[0]
        if not text:
            return err("내용을 입력해주세요.")
        if cat not in CATEGORIES:
            return err("카테고리를 선택해주세요.")
        title = (d.get("title") or text[:30]).strip()
        pid = x("""INSERT INTO posts(user_id,author_name,role,category,sub_category,title,body,likes,dislikes,views,deleted,created_at)
                   VALUES(?,?,?,?,?,?,?,0,0,0,0,?)""",
                (u["id"], "익명", u["role"], cat, d.get("sub_category") or "", title, text, now()))
        return ok(post=rowdict(q1("SELECT * FROM posts WHERE id=?", (pid,))))

    @app.get("/api/posts/<int:pid>")
    @login_required()
    def post_detail(pid):
        u = current_user()
        p = q1("SELECT * FROM posts WHERE id=?", (pid,))
        if not p or p["deleted"]:
            return ok(post=None, deleted=True, message="관리자에 의해 삭제된 게시물입니다.")
        x("UPDATE posts SET views=views+1 WHERE id=?", (pid,))
        p = q1("SELECT * FROM posts WHERE id=?", (pid,))
        cs = rows("SELECT * FROM comments WHERE post_id=? AND deleted=0 ORDER BY id", (pid,))
        return ok(post=rowdict(p), comments=cs,
                  comment_count=len(cs),
                  my_vote=None)

    @app.post("/api/posts/<int:pid>/vote")
    @login_required()
    def post_vote(pid):
        kind = body().get("kind", "like")
        p = q1("SELECT * FROM posts WHERE id=? AND deleted=0", (pid,))
        if not p:
            return err("게시글을 찾을 수 없습니다.", "not_found", 404)
        col = "likes" if kind == "like" else "dislikes"
        x(f"UPDATE posts SET {col}={col}+1 WHERE id=?", (pid,))
        p = q1("SELECT * FROM posts WHERE id=?", (pid,))
        return ok(likes=p["likes"], dislikes=p["dislikes"])

    @app.post("/api/posts/<int:pid>/comments")
    @login_required()
    def comment_add(pid):
        u = current_user()
        d = body()
        text = (d.get("body") or "").strip()
        if not text:
            return err("댓글을 입력해주세요.")
        parent = d.get("parent_id")
        if parent and not q1("SELECT 1 FROM comments WHERE id=? AND post_id=?", (parent, pid)):
            return err("원 댓글을 찾을 수 없습니다.", "not_found", 404)
        cid = x("INSERT INTO comments(post_id,user_id,parent_id,body,likes,deleted,created_at) VALUES(?,?,?,?,0,0,?)",
                (pid, u["id"], parent, text, now()))
        post = q1("SELECT user_id FROM posts WHERE id=?", (pid,))
        if post and post["user_id"] != u["id"]:
            notif(post["user_id"], "comment", "내 게시물에 댓글이 달렸습니다.", text[:40])
        return ok(comment=rowdict(q1("SELECT * FROM comments WHERE id=?", (cid,))))

    @app.delete("/api/comments/<int:cid>")
    @login_required()
    def comment_delete(cid):
        u = current_user()
        c = q1("SELECT * FROM comments WHERE id=?", (cid,))
        if not c:
            return err("댓글을 찾을 수 없습니다.", "not_found", 404)
        if c["user_id"] != u["id"] and u["role"] != "admin":
            return err("권한이 없습니다.", "forbidden", 403)
        x("UPDATE comments SET deleted=1 WHERE id=?", (cid,))
        return ok(deleted=True)

    @app.post("/api/reports")
    @login_required()
    def report_create():
        u = current_user()
        d = body()
        ttype = d.get("target_type")
        tid = int(d.get("target_id") or 0)
        reason = d.get("reason") or ""
        if ttype not in ("post", "comment", "review"):
            return err("신고 대상을 선택해주세요.")
        if not reason:
            return err("신고 사유를 선택해주세요.")
        if not tid:
            return err("신고 대상이 없습니다.")
        rid = x("INSERT INTO reports(reporter_id,target_type,target_id,reason,detail,status,created_at) VALUES(?,?,?,?,?,'received',?)",
                (u["id"], ttype, tid, reason, d.get("detail") or "", now()))
        for a in q("SELECT id FROM users WHERE role='admin'"):
            notif(a["id"], "admin", "새 신고가 접수되었습니다.", f"{ttype} · {reason}")
        return ok(report_id=rid, message="신고하신 내용으로 담당자에게 접수됩니다.")

    @app.get("/api/searches")
    @login_required()
    def searches_list():
        u = current_user()
        rs = q("SELECT keyword, MAX(created_at) c FROM searches WHERE user_id=? GROUP BY keyword ORDER BY c DESC LIMIT 8", (u["id"],))
        return ok(keywords=[r["keyword"] for r in rs])

    @app.post("/api/searches")
    @login_required()
    def searches_add():
        u = current_user()
        kw = (body().get("keyword") or "").strip()
        if kw:
            x("INSERT INTO searches(user_id,keyword,created_at) VALUES(?,?,?)", (u["id"], kw, now()))
        return ok()

    @app.delete("/api/searches")
    @login_required()
    def searches_delete():
        u = current_user()
        kw = request.args.get("keyword")
        if kw:
            x("DELETE FROM searches WHERE user_id=? AND keyword=?", (u["id"], kw))
        else:
            x("DELETE FROM searches WHERE user_id=?", (u["id"],))
        return ok()

    # ---------- support / notices / faq / terms ----------
    @app.get("/api/notices")
    @login_required()
    def notices_list():
        order = "DESC" if request.args.get("sort", "desc") == "desc" else "ASC"
        kw = (request.args.get("q") or "").strip()
        sql = "SELECT * FROM notices WHERE visible=1"
        args = []
        if kw:
            sql += " AND title LIKE ?"
            args.append(f"%{kw}%")
        sql += f" ORDER BY created_at {order}"
        return ok(notices=rows(sql, args))

    @app.get("/api/notices/<int:nid>")
    @login_required()
    def notice_detail(nid):
        n = q1("SELECT * FROM notices WHERE id=?", (nid,))
        if not n:
            return err("공지사항을 찾을 수 없습니다.", "not_found", 404)
        x("UPDATE notices SET views=views+1 WHERE id=?", (nid,))
        return ok(notice=rowdict(q1("SELECT * FROM notices WHERE id=?", (nid,))))

    @app.get("/api/faqs")
    @login_required()
    def faqs_list():
        kw = (request.args.get("q") or "").strip()
        sql = "SELECT * FROM faqs WHERE visible=1"
        args = []
        if kw:
            sql += " AND (question LIKE ? OR answer LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql += " ORDER BY id"
        return ok(faqs=rows(sql, args))

    @app.get("/api/terms")
    @login_required()
    def terms_list():
        return ok(terms=rows("SELECT * FROM terms WHERE visible=1 ORDER BY id"))

    @app.get("/api/terms/<int:tid>")
    @login_required()
    def term_detail(tid):
        t = q1("SELECT * FROM terms WHERE id=?", (tid,))
        if not t:
            return err("약관을 찾을 수 없습니다.", "not_found", 404)
        return ok(term=rowdict(t))

    @app.post("/api/support/chat")
    @login_required(["guardian"])
    def support_chat():
        u = current_user()
        cid = chat_for(u["id"], None, None, 1)
        if not q1("SELECT 1 FROM messages WHERE chat_id=?", (cid,)):
            post_message(cid, u["id"], "guardian", "1:1 문의를 남기겠습니다.")
        return ok(chat_id=cid)

    # ---------- gigs (간병구인) ----------
    @app.post("/api/gigs")
    @login_required(["guardian"])
    def gig_create():
        u = current_user()
        d = body()
        for k in ("start_date", "end_date", "start_time", "end_time", "patient_name"):
            if not d.get(k):
                return err(f"{k} 값을 입력해주세요.")
        rate = int(d.get("daily_rate") or setting_int("daily_rate", 150000))
        if rate != setting_int("daily_rate", 150000):
            return err("일급은 관리자가 등록한 기준으로 자동 적용됩니다.", "rate_fixed")
        # 간병 구인 전용 필드: 교대 시간 · 돌봄 범위 · 병동/병실 · 주의사항
        shift_keys = {s["key"]: s["key"] for s in policy.CARE_SHIFTS}
        shift_labels = {s["label"]: s["key"] for s in policy.CARE_SHIFTS}
        raw_shift = (d.get("shift") or "day").strip()
        shift = shift_keys.get(raw_shift) or shift_labels.get(raw_shift)
        if raw_shift.startswith("주간"):
            shift = "day"
        elif raw_shift.startswith("야간"):
            shift = "night"
        elif raw_shift.startswith("상주"):
            shift = "live_in"
        elif raw_shift.startswith("교대"):
            shift = "shift"
        if not shift:
            return err("교대 시간은 주간/야간/상주/교대 중에서 선택해주세요.", "invalid_shift")
        scope_keys = {c["key"] for c in policy.CARE_SCOPES}
        scope_labels = {c["label"]: c["key"] for c in policy.CARE_SCOPES}
        raw_scope = d.get("care_scope") or []
        if isinstance(raw_scope, str):
            raw_scope = [s.strip() for s in raw_scope.split(",") if s.strip()]
        care_scope = []
        for s in raw_scope:
            k = s if s in scope_keys else scope_labels.get(s)
            if not k:
                return err(f"알 수 없는 돌봄 범위 항목입니다: {s}", "invalid_care_scope")
            if k not in care_scope:
                care_scope.append(k)
        code = "CG-%d" % random.randint(10000, 99999)
        while q1("SELECT 1 FROM gigs WHERE code=?", (code,)):
            code = "CG-%d" % random.randint(10000, 99999)
        checkin_code = "%04d" % random.randint(0, 9999)
        gid = x("""INSERT INTO gigs(code,guardian_id,patient_name,patient_gender,patient_age,start_date,end_date,
                   start_time,end_time,place,hospital,address,daily_rate,note,ward,room,shift,shift_start,shift_end,
                   care_scope,precautions,checkin_code,status,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'received',?)""",
                (code, u["id"], d["patient_name"], d.get("patient_gender") or "무관", d.get("patient_age") or "",
                 d["start_date"], d["end_date"], d["start_time"], d["end_time"],
                 d.get("place") or "병원", d.get("hospital") or "", d.get("address") or "",
                 rate, d.get("note") or "", d.get("ward") or "", d.get("room") or "", shift,
                 d.get("shift_start") or d["start_time"], d.get("shift_end") or d["end_time"],
                 json.dumps(care_scope, ensure_ascii=False), d.get("precautions") or d.get("note") or "",
                 checkin_code, now()))
        for m in q("SELECT id FROM users WHERE role='manager' AND status='active'"):
            notif(m["id"], "gig", "새 간병구인 게시물이 등록되었습니다.", f"{d['start_date']} ~ {d['end_date']} · {d.get('address') or d.get('hospital')}")
        notif(u["id"], "gig", "간병구인 등록이 완료되었습니다.", "24시간 내에 지원자를 확정해주세요.")
        audit("create", "gig", gid, f"간병 구인 등록 · {d['start_date']}~{d['end_date']} · {shift}")
        mgrs = rows("""SELECT mp.user_id FROM manager_profiles mp JOIN users mu ON mu.id=mp.user_id
                       WHERE mp.approved=1 AND mu.status='active' ORDER BY mp.rating DESC LIMIT 3""")
        return ok(gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (gid,))),
                  recommended=[manager_public(m["user_id"]) for m in mgrs],
                  demo_notice="체험용 간병 구인입니다. 실제 계약·급여 지급은 이루어지지 않습니다.")

    @app.get("/api/gigs/<int:gid>")
    @login_required()
    def gig_get(gid):
        u = current_user()
        g = q1("SELECT * FROM gigs WHERE id=?", (gid,))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        if u["role"] == "guardian" and g["guardian_id"] != u["id"]:
            audit("denied", "gig", gid, "무관한 보호자의 구인 상세 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if u["role"] == "manager" and g["manager_id"] != u["id"]:
            applied = q1("SELECT 1 FROM gig_applications WHERE gig_id=? AND manager_id=?", (gid, u["id"]))
            if g["status"] != "received" and not applied:
                audit("denied", "gig", gid, "무관한 매니저의 구인 상세 접근 차단(403)")
                return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        audit("view", "gig", gid, f"구인 상세 조회 ({u['role']})")
        apps = []
        for a in q("SELECT * FROM gig_applications WHERE gig_id=?", (gid,)):
            m = manager_public(a["manager_id"])
            m["application_status"] = a["status"]
            m["hired"] = (g["manager_id"] == a["manager_id"])
            apps.append(m)
        return ok(gig=gig_dict(g), applicants=apps,
                  review=rowdict(q1("SELECT * FROM reviews WHERE gig_id=? AND deleted=0", (gid,))))

    def _gig_window(g):
        try:
            sd = dt.date.fromisoformat(str(g["start_date"])[:10])
            ed = dt.date.fromisoformat(str(g["end_date"])[:10])
            st = policy_time(g["start_time"])
            et = policy_time(g["end_time"])
        except Exception:
            return None, None
        s = dt.datetime.combine(sd, st)
        e = dt.datetime.combine(ed, et)
        if e <= s:
            e += dt.timedelta(days=1)
        return s, e

    def policy_time(v):
        return dt.time.fromisoformat(str(v)[:5])

    @app.post("/api/gigs/<int:gid>/hire")
    @login_required(["guardian"])
    def gig_hire(gid):
        u = current_user()
        g = q1("SELECT * FROM gigs WHERE id=? AND guardian_id=?", (gid, u["id"]))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        mid = int(body().get("manager_id") or 0)
        if not q1("SELECT 1 FROM gig_applications WHERE gig_id=? AND manager_id=?", (gid, mid)):
            return err("해당 구인에 지원하지 않은 매니저입니다.", "not_applicant")
        gs, ge = _gig_window(g)
        if gs:
            conflict = manager_conflict(mid, gs, ge, exclude_gig_id=gid)
            if conflict:
                return err(f"해당 매니저는 같은 시간대에 다른 예약({conflict['label']} · {conflict['when']})이 있어 확정할 수 없습니다.",
                           "schedule_conflict", 409)
        try:
            with tx() as conn:
                cur = conn.execute("UPDATE gigs SET manager_id=?, status='matched' WHERE id=? AND status='received' AND manager_id IS NULL", (mid, gid))
                if cur.rowcount != 1:
                    raise ValueError("already_taken")
        except ValueError:
            return err("이미 다른 매니저가 확정한 구인입니다.", "already_taken", 409)
        x("UPDATE gig_applications SET status='hired' WHERE gig_id=? AND manager_id=?", (gid, mid))
        x("UPDATE gig_applications SET status='candidate' WHERE gig_id=? AND manager_id!=?", (gid, mid))
        cid = chat_for(u["id"], mid, None)
        post_message(cid, u["id"], "guardian", f"간병 구인이 확정되었습니다.\n기간 : {g['start_date']} ~ {g['end_date']}\n시간 : {g['start_time']} ~ {g['end_time']}")
        notif(mid, "hired", "간병 매니저로 확정되었습니다.", f"{g['start_date']} ~ {g['end_date']} · {g['address'] or g['hospital']}")
        notif(u["id"], "hired", "간병 도우미가 확정되었습니다.", f"현장 인증 코드: {g['checkin_code'] or '-'}")
        audit("update", "gig", gid, f"간병 매니저 {mid} 확정(hire)")
        return ok(gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (gid,))))

    @app.post("/api/gigs/<int:gid>/cancel")
    @login_required(["guardian"])
    def gig_cancel(gid):
        u = current_user()
        g = q1("SELECT * FROM gigs WHERE id=? AND guardian_id=?", (gid, u["id"]))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        reason = (body().get("reason") or "").strip()
        if not reason:
            return err("취소 사유를 입력해주세요.")
        x("UPDATE gigs SET status='cancelled', cancel_reason=? WHERE id=?", (reason, gid))
        if g["manager_id"]:
            notif(g["manager_id"], "cancel", "간병 구인이 취소되었습니다.", reason)
        audit("update", "gig", gid, f"간병 구인 취소 · 사유: {reason}")
        return ok(gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (gid,))))

    @app.post("/api/gigs/<int:gid>/review")
    @login_required(["guardian"])
    def gig_review(gid):
        u = current_user()
        g = q1("SELECT * FROM gigs WHERE id=? AND guardian_id=?", (gid, u["id"]))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        d = body()
        rating = int(d.get("rating") or 0)
        if not 1 <= rating <= 5:
            return err("별점을 선택해주세요.")
        if not g["manager_id"]:
            return err("매칭된 매니저가 없습니다.")
        x("INSERT INTO reviews(booking_id,gig_id,guardian_id,manager_id,rating,body,deleted,created_at) VALUES(NULL,?,?,?,?,?,0,?)",
          (gid, u["id"], g["manager_id"], rating, (d.get("body") or "").strip(), now()))
        recalc_manager(g["manager_id"])
        return ok(reviewed=True)

    @app.get("/api/history")
    @login_required(["guardian"])
    def history():
        u = current_user()
        tab = request.args.get("tab", "active")
        if tab == "done":
            bs = q("SELECT * FROM bookings WHERE guardian_id=? AND status IN ('completed','cancelled') ORDER BY booking_date DESC", (u["id"],))
            gs = q("SELECT * FROM gigs WHERE guardian_id=? AND status IN ('completed','cancelled') ORDER BY start_date DESC", (u["id"],))
        else:
            bs = q("SELECT * FROM bookings WHERE guardian_id=? AND status IN ('received','matched','in_progress') ORDER BY booking_date", (u["id"],))
            gs = q("SELECT * FROM gigs WHERE guardian_id=? AND status IN ('received','matched','in_progress') ORDER BY start_date", (u["id"],))
        items = [dict(booking_dict(b), kind="walk") for b in bs] + [dict(gig_dict(g), kind="gig") for g in gs]
        return ok(items=items, tab=tab)

    # ================= MANAGER PORTAL =================
    def manager_profile_row(uid):
        p = q1("SELECT * FROM manager_profiles WHERE user_id=?", (uid,))
        if not p:
            x("INSERT INTO manager_profiles(user_id,activity_name,grade,approved) VALUES(?,?,'일반',0)",
              (uid, user_by_id(uid)["name"]))
            p = q1("SELECT * FROM manager_profiles WHERE user_id=?", (uid,))
        return p

    @app.get("/api/manager/feed")
    @login_required(["manager"])
    def manager_feed():
        u = current_user()
        typ = request.args.get("type", "walk")
        region = request.args.get("region") or ""
        p = manager_profile_row(u["id"])
        applied_walk = {r["booking_id"] for r in q("SELECT booking_id FROM applications WHERE manager_id=?", (u["id"],))}
        applied_gig = {r["gig_id"] for r in q("SELECT gig_id FROM gig_applications WHERE manager_id=?", (u["id"],))}
        hidden = {r["target_id"] for r in q("SELECT target_id FROM reports WHERE reporter_id=? AND target_type='hide_job'", (u["id"],))}
        if typ == "care":
            gs = q("SELECT * FROM gigs WHERE status='received' ORDER BY id DESC")
            items = []
            for g in gs:
                if g["id"] in hidden:
                    continue
                if region and region not in (g["address"] or "") and region not in (g["hospital"] or ""):
                    continue
                d = gig_dict(g)
                d["applied"] = g["id"] in applied_gig
                d["distance_km"] = round(1.3 + (g["id"] % 5) * 0.4, 1)
                items.append(d)
        else:
            bs = q("SELECT * FROM bookings WHERE status='received' ORDER BY booking_date")
            items = []
            for b in bs:
                if b["id"] in hidden:
                    continue
                if region and region not in (b["from_addr"] or ""):
                    continue
                d = booking_dict(b)
                d["applied"] = b["id"] in applied_walk
                d["distance_km"] = round(1.3 + (b["id"] % 4) * 0.5, 1)
                d["estimated_income"] = money((b["amount"] or 0) * (1 - float(setting("fee_rate", 10)) / 100))
                items.append(d)
        active = q1("SELECT * FROM bookings WHERE manager_id=? AND status='in_progress' ORDER BY id DESC LIMIT 1", (u["id"],))
        upcoming = q1("SELECT * FROM bookings WHERE manager_id=? AND status='matched' ORDER BY booking_date LIMIT 1", (u["id"],))
        return ok(items=items, type=typ, region=region or p["region"],
                  my_region=p["region"], region_change_allowed=bool(p["region_change_allowed"]),
                  active=booking_dict(active) if active else None,
                  upcoming=booking_dict(upcoming) if upcoming else None,
                  unread_notifications=q1("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0", (u["id"],))["c"],
                  unread_chats=q1("SELECT COUNT(*) c FROM messages m JOIN chats c2 ON c2.id=m.chat_id WHERE c2.manager_id=? AND m.is_read=0 AND m.sender_role='guardian'", (u["id"],))["c"])

    @app.get("/api/manager/jobs/<kind>/<int:jid>")
    @login_required(["manager"])
    def manager_job(kind, jid):
        u = current_user()
        if kind == "walk":
            b = q1("SELECT * FROM bookings WHERE id=?", (jid,))
            if not b:
                return err("구인을 찾을 수 없습니다.", "not_found", 404)
            applied = bool(q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (jid, u["id"])))
            if b["status"] != "received" and b["manager_id"] != u["id"] and not applied:
                audit("denied", "booking", jid, "무관한 매니저의 구인 상세 접근 차단(403)")
                return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
            audit("view", "booking", jid, "매니저 구인 상세 조회")
            d = booking_dict(b)
            d["applied"] = applied
            d["estimated_income"] = money((b["amount"] or 0) * (1 - float(setting("fee_rate", 10)) / 100))
            return ok(kind="walk", job=d)
        g = q1("SELECT * FROM gigs WHERE id=?", (jid,))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        applied = bool(q1("SELECT 1 FROM gig_applications WHERE gig_id=? AND manager_id=?", (jid, u["id"])))
        if g["status"] != "received" and g["manager_id"] != u["id"] and not applied:
            audit("denied", "gig", jid, "무관한 매니저의 구인 상세 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        audit("view", "gig", jid, "매니저 구인 상세 조회")
        d = gig_dict(g)
        d["applied"] = applied
        return ok(kind="care", job=d)

    @app.post("/api/manager/jobs/<kind>/<int:jid>/accept")
    @login_required(["manager"])
    def manager_accept_v2(kind, jid):
        """매니저가 열린 구인을 바로 수락(선착순). 동시 수락 시 오직 1명만 성공(BEGIN IMMEDIATE + 조건부 UPDATE)."""
        u = current_user()
        p = manager_profile_row(u["id"])
        if not p["approved"]:
            return err("관리자 승인 후 수락할 수 있습니다.", "pending_approval", 403)
        if kind == "walk":
            b = q1("SELECT * FROM bookings WHERE id=?", (jid,))
            if not b:
                return err("구인을 찾을 수 없습니다.", "not_found", 404)
            if b["status"] != "received" or b["manager_id"] is not None:
                return err("이미 다른 매니저가 수락한 구인입니다.", "already_taken", 409)
            win_s, win_e = booking_window(b)
            if win_s:
                conflict = manager_conflict(u["id"], win_s, win_e, exclude_booking_id=jid)
                if conflict:
                    return err(f"같은 시간대에 이미 확정된 일정({conflict['label']} · {conflict['when']})이 있어 수락할 수 없습니다.",
                               "schedule_conflict", 409)
            try:
                with tx() as conn:
                    cur = conn.execute("UPDATE bookings SET manager_id=?, status='matched' WHERE id=? AND status='received' AND manager_id IS NULL", (u["id"], jid))
                    if cur.rowcount != 1:
                        raise ValueError("already_taken")
            except ValueError:
                return err("이미 다른 매니저가 수락한 구인입니다.", "already_taken", 409)
            if q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (jid, u["id"])):
                x("UPDATE applications SET status='hired' WHERE booking_id=? AND manager_id=?", (jid, u["id"]))
            else:
                x("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,'hired',?)", (jid, u["id"], now()))
            x("UPDATE applications SET status='candidate' WHERE booking_id=? AND manager_id!=?", (jid, u["id"]))
            cid = chat_for(b["guardian_id"], u["id"], jid)
            post_message(cid, u["id"], "manager", "구인을 수락했습니다. 일정 확인 부탁드립니다.")
            notif(b["guardian_id"], "hired", f"{u['name']} 매니저가 구인을 수락했습니다.",
                  f"현장 인증 코드: {b['checkin_code'] or '-'} (당일 매니저에게 알려주세요)")
            record_alimtalk(b, "matched", "도우미 확정", f"{u['name']} 매니저가 {b['booking_date']} {b['depart_time']} 동행을 수락했습니다.")
            audit("update", "booking", jid, f"매니저 {u['id']} 선착순 수락(accept)")
            return ok(accepted=True, booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (jid,))))
        g = q1("SELECT * FROM gigs WHERE id=?", (jid,))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        if g["status"] != "received" or g["manager_id"] is not None:
            return err("이미 다른 매니저가 수락한 구인입니다.", "already_taken", 409)
        gs, ge = _gig_window(g)
        if gs:
            conflict = manager_conflict(u["id"], gs, ge, exclude_gig_id=jid)
            if conflict:
                return err(f"같은 시간대에 이미 확정된 일정({conflict['label']} · {conflict['when']})이 있어 수락할 수 없습니다.",
                           "schedule_conflict", 409)
        try:
            with tx() as conn:
                cur = conn.execute("UPDATE gigs SET manager_id=?, status='matched' WHERE id=? AND status='received' AND manager_id IS NULL", (u["id"], jid))
                if cur.rowcount != 1:
                    raise ValueError("already_taken")
        except ValueError:
            return err("이미 다른 매니저가 수락한 구인입니다.", "already_taken", 409)
        if q1("SELECT 1 FROM gig_applications WHERE gig_id=? AND manager_id=?", (jid, u["id"])):
            x("UPDATE gig_applications SET status='hired' WHERE gig_id=? AND manager_id=?", (jid, u["id"]))
        else:
            x("INSERT INTO gig_applications(gig_id,manager_id,status,created_at) VALUES(?,?,'hired',?)", (jid, u["id"], now()))
        x("UPDATE gig_applications SET status='candidate' WHERE gig_id=? AND manager_id!=?", (jid, u["id"]))
        cid = chat_for(g["guardian_id"], u["id"], None)
        post_message(cid, u["id"], "manager", "간병 구인을 수락했습니다. 일정 확인 부탁드립니다.")
        notif(g["guardian_id"], "hired", f"{u['name']} 매니저가 간병 구인을 수락했습니다.", f"현장 인증 코드: {g['checkin_code'] or '-'}")
        audit("update", "gig", jid, f"매니저 {u['id']} 선착순 수락(accept)")
        return ok(accepted=True, gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (jid,))))

    @app.post("/api/manager/jobs/<kind>/<int:jid>/apply")
    @login_required(["manager"])
    def manager_apply(kind, jid):
        u = current_user()
        p = manager_profile_row(u["id"])
        if not p["approved"]:
            return err("관리자 승인 후 지원할 수 있습니다.", "pending_approval", 403)
        if kind == "walk":
            b = q1("SELECT * FROM bookings WHERE id=?", (jid,))
            if not b:
                return err("구인을 찾을 수 없습니다.", "not_found", 404)
            if b["status"] != "received":
                return err("이미 매칭이 완료된 구인입니다.")
            if q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (jid, u["id"])):
                return err("이미 지원한 구인입니다.", "already")
            x("INSERT INTO applications(booking_id,manager_id,status,created_at) VALUES(?,?,'applied',?)", (jid, u["id"], now()))
            notif(b["guardian_id"], "apply", f"{u['name']} 매니저가 병원동행을 지원했습니다.", f"{b['booking_date']} {b['depart_time']} · {b['from_addr']}")
            cid = chat_for(b["guardian_id"], u["id"], jid)
            post_message(cid, u["id"], "manager", "안녕하세요, 구인에 지원했습니다. 잘 부탁드립니다.")
            return ok(applied=True, booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (jid,))))
        g = q1("SELECT * FROM gigs WHERE id=?", (jid,))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        if g["status"] != "received":
            return err("이미 매칭이 완료된 구인입니다.")
        if q1("SELECT 1 FROM gig_applications WHERE gig_id=? AND manager_id=?", (jid, u["id"])):
            return err("이미 지원한 구인입니다.", "already")
        x("INSERT INTO gig_applications(gig_id,manager_id,status,created_at) VALUES(?,?,'applied',?)", (jid, u["id"], now()))
        notif(g["guardian_id"], "apply", f"{u['name']} 매니저가 간병인을 지원했습니다.", f"{g['start_date']} ~ {g['end_date']}")
        cid = chat_for(g["guardian_id"], u["id"], None)
        post_message(cid, u["id"], "manager", "안녕하세요, 간병 구인에 지원했습니다.")
        return ok(applied=True, gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (jid,))))

    @app.post("/api/manager/jobs/<kind>/<int:jid>/hide")
    @login_required(["manager"])
    def manager_hide(kind, jid):
        u = current_user()
        x("INSERT INTO reports(reporter_id,target_type,target_id,reason,detail,status,created_at) VALUES(?,?,?,?,?,'hidden',?)",
          (u["id"], "hide_job", jid, "다시 보지 않기", kind, now()))
        return ok(hidden=True)

    @app.get("/api/manager/bookings")
    @login_required(["manager"])
    def manager_bookings():
        u = current_user()
        tab = request.args.get("tab", "active")
        if tab == "applications":
            bs = q("""SELECT b.*, a.status astatus FROM applications a JOIN bookings b ON b.id=a.booking_id
                      WHERE a.manager_id=? ORDER BY b.booking_date DESC""", (u["id"],))
            items = []
            for b in bs:
                d = booking_dict(b)
                d["application_status"] = b["astatus"]
                items.append(d)
            gs = q("""SELECT g.*, ga.status astatus FROM gig_applications ga JOIN gigs g ON g.id=ga.gig_id
                      WHERE ga.manager_id=? ORDER BY g.start_date DESC""", (u["id"],))
            for g in gs:
                d = gig_dict(g)
                d["application_status"] = g["astatus"]
                d["kind"] = "gig"
                items.append(d)
            return ok(items=items, tab=tab)
        if tab == "done":
            bs = q("SELECT * FROM bookings WHERE manager_id=? AND status IN ('completed','cancelled') ORDER BY booking_date DESC", (u["id"],))
            gs = q("SELECT * FROM gigs WHERE manager_id=? AND status IN ('completed','cancelled') ORDER BY start_date DESC", (u["id"],))
        else:
            bs = q("SELECT * FROM bookings WHERE manager_id=? AND status IN ('matched','in_progress') ORDER BY booking_date", (u["id"],))
            gs = q("SELECT * FROM gigs WHERE manager_id=? AND status IN ('matched','in_progress') ORDER BY start_date", (u["id"],))
        items = [dict(booking_dict(b), kind="walk") for b in bs] + [dict(gig_dict(g), kind="gig") for g in gs]
        return ok(items=items, tab=tab)

    @app.post("/api/manager/bookings/<int:bid>/status")
    @login_required(["manager"])
    def manager_status(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        d = body()
        step = d.get("status")
        lat, lng = d.get("lat"), d.get("lng")
        stamp = now()
        loc_src = "앱 GPS (체험용)"
        if step == "pickup":
            if b["status"] != "matched":
                return err("예약중 상태에서만 픽업할 수 있습니다.")
            x("UPDATE bookings SET status='in_progress', pickup_at=?, started_at=?, manager_lat=COALESCE(?, manager_lat), manager_lng=COALESCE(?, manager_lng), manager_loc_at=?, manager_loc_source=? WHERE id=?",
              (stamp, stamp, lat, lng, stamp, loc_src, bid))
            notif(b["guardian_id"], "live", "매니저가 출발했습니다.", "실시간 위치에서 이동 상황을 확인하세요.")
            record_alimtalk(b, "depart", "출발", f"{b['patient_name']}님 동행이 출발했습니다. ({stamp[11:16]})")
        elif step == "arrived":
            if not b["pickup_at"] and b["status"] != "in_progress":
                return err("출발(픽업) 완료 후 진행할 수 있습니다.")
            x("UPDATE bookings SET arrive_at=?, manager_lat=COALESCE(?, manager_lat), manager_lng=COALESCE(?, manager_lng), manager_loc_at=?, manager_loc_source=? WHERE id=?",
              (stamp, lat, lng, stamp, loc_src, bid))
            notif(b["guardian_id"], "live", "병원에 도착했습니다.", "진료가 시작됩니다.")
            record_alimtalk(b, "arrive", "병원 도착", f"{b['patient_name']}님 병원에 도착했습니다. ({stamp[11:16]})")
        elif step == "exam_start":
            x("UPDATE bookings SET exam_start_at=? WHERE id=?", (stamp, bid))
            notif(b["guardian_id"], "live", "진료가 시작되었습니다.", "진료가 끝나면 알려드릴게요.")
            record_alimtalk(b, "exam_start", "진료 시작", f"{b['patient_name']}님 진료가 시작되었습니다. ({stamp[11:16]})")
        elif step == "exam_end":
            if not b["exam_start_at"]:
                return err("진료 시작 후 진행할 수 있습니다.")
            x("UPDATE bookings SET exam_end_at=? WHERE id=?", (stamp, bid))
            notif(b["guardian_id"], "live", "진료가 끝났습니다.", "진료 리포트를 확인해보세요.")
            record_alimtalk(b, "exam_end", "진료 완료", f"{b['patient_name']}님 진료가 끝났습니다. ({stamp[11:16]})")
        elif step == "returned":
            if not b["pickup_at"]:
                return err("픽업 완료 후 진행할 수 있습니다.")
            x("UPDATE bookings SET return_at=?, ended_at=?, manager_lat=COALESCE(?, manager_lat), manager_lng=COALESCE(?, manager_lng), manager_loc_at=?, manager_loc_source=? WHERE id=?",
              (stamp, stamp, lat, lng, stamp, loc_src, bid))
            notif(b["guardian_id"], "complete", "환자가 귀가 완료되었습니다.", "동행 완료를 확인해주세요.")
            record_alimtalk(b, "return", "귀가 완료", f"{b['patient_name']}님 귀가가 완료되었습니다. ({stamp[11:16]})")
            # provisional settlement pending guardian confirmation
            if not q1("SELECT 1 FROM settlements WHERE booking_id=? AND status!='rejected'", (bid,)):
                gross = b["amount"] or 0
                fee_rate = float(setting("fee_rate", 10))
                grade = (q1("SELECT grade FROM manager_profiles WHERE user_id=?", (u["id"],)) or {"grade": "일반"})["grade"]
                inc_rate = float(setting("incentive_pro", 3)) if grade == "프로" else (float(setting("incentive_best", 5)) if grade == "베스트" else 0)
                fee = money(gross * fee_rate / 100)
                incentive = money(gross * inc_rate / 100)
                x("""INSERT INTO settlements(manager_id,booking_id,gross,fee_rate,fee,incentive_rate,incentive,net,status,created_at)
                     VALUES(?,?,?,?,?,?,?,?,'pending',?)""", (u["id"], bid, gross, fee_rate, fee, inc_rate, incentive, gross - fee + incentive, now()))
        elif step == "note":
            x("UPDATE bookings SET clinical_note=? WHERE id=?", (d.get("note") or "", bid))
            audit("update", "booking", bid, "진료 특이사항 저장")
            return ok(booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))))
        else:
            return err("알 수 없는 상태 변경입니다.")
        audit("update", "booking", bid, f"진행 상태 변경: {step}")
        return ok(booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))),
                  timeline=timeline_for_booking(q1("SELECT * FROM bookings WHERE id=?", (bid,))))

    @app.post("/api/manager/bookings/<int:bid>/return-error")
    @login_required(["manager"])
    def manager_return_error(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        reason = (body().get("reason") or "").strip()
        if not reason:
            return err("귀가 오류 사유를 입력해주세요.")
        x("INSERT INTO reports(reporter_id,target_type,target_id,reason,detail,status,created_at) VALUES(?,?,?,?,?,'received',?)",
          (u["id"], "return_error", bid, "귀가 오류", reason, now()))
        for a in q("SELECT id FROM users WHERE role='admin'"):
            notif(a["id"], "admin", "귀가 오류가 접수되었습니다.", f"예약 #{bid} · {reason}")
        return ok(received=True)

    @app.post("/api/manager/bookings/<int:bid>/cancel")
    @login_required(["manager"])
    def manager_booking_cancel(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        reason = (body().get("reason") or "").strip()
        if not reason:
            return err("취소 사유를 입력해주세요.")
        # 매니저 사정으로 취소: 시점과 무관하게 보호자 100% 환불 + 패널티 1회 + 대체 매칭 우선
        comp = policy.calc_compensation("manager_cancel", b["total"])
        x("""UPDATE bookings SET status='received', manager_id=NULL, cancel_reason=?, preferred_manager_id=NULL,
                 refund_amount=?, refund_rate=100, cancel_tier='manager_cancel', payment_status='refunded',
                 replacement_needed=1, compensation_type='manager_cancel', compensation_amount=? WHERE id=?""",
          (reason, comp["refund_amount"], comp["refund_amount"], bid))
        x("UPDATE payments SET status='refunded', cancel_reason=? WHERE booking_id=?", (reason, bid))
        x("INSERT INTO compensation_logs(booking_id,manager_id,kind,late_minutes,deduction_rate,refund_rate,refund_amount,manager_deduction,replacement_required,note,created_by,created_at) VALUES(?,?,?,0,?,?,?,?,1,?,?,?)",
          (bid, u["id"], "manager_cancel", comp["deduction_rate"], comp["refund_rate"], comp["refund_amount"],
           comp["manager_deduction"], reason, u["id"], now()))
        x("UPDATE manager_profiles SET penalty=COALESCE(penalty,0)+1 WHERE user_id=?", (u["id"],))
        x("UPDATE settlements SET status='rejected', net=0 WHERE booking_id=? AND status='pending'", (bid,))
        x("UPDATE applications SET status='applied' WHERE booking_id=? AND manager_id=?", (bid, u["id"]))
        notif(b["guardian_id"], "cancel", "매니저 사정으로 예약이 취소되었습니다.",
              f"보호자님은 결제금액 100% ({comp['refund_amount']:,}원) 환불되며, 대체 매칭을 우선 진행합니다. (체험용)")
        record_alimtalk(b, "manager_cancel", "매니저 취소·전액 환불", "매니저 사정으로 취소되어 전액 환불 및 대체 매칭을 진행합니다.")
        for a in q("SELECT id FROM users WHERE role='admin'"):
            notif(a["id"], "admin", "매니저가 예약을 취소했습니다.", f"예약 #{bid} · 사유: {reason} · 대체 매칭 필요")
        for m in q("SELECT id FROM users WHERE role='manager' AND status='active' AND id!=?", (u["id"],)):
            notif(m["id"], "job", "대체 매칭 긴급 구인이 등록되었습니다.", f"{b['booking_date']} {b['depart_time']} · {b['from_addr']}")
        audit("update", "booking", bid, f"매니저 취소(전액 환불·대체매칭) · 사유: {reason}")
        return ok(cancelled=True, compensation=comp, refund_amount=comp["refund_amount"],
                  booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))))

    @app.post("/api/manager/bookings/<int:bid>/care")
    @login_required(["manager"])
    def manager_care(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        action = body().get("action", "start")
        stamp = now()
        if action == "start":
            x("UPDATE bookings SET status='in_progress', started_at=? WHERE id=?", (stamp, bid))
            notif(b["guardian_id"], "care", "간병이 시작되었습니다.", f"{stamp} 시작")
        else:
            x("UPDATE bookings SET ended_at=? WHERE id=?", (stamp, bid))
            notif(b["guardian_id"], "care", "간병이 종료되었습니다.", f"{stamp} 종료")
        return ok(booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))))

    @app.post("/api/manager/gigs/<int:gid>/care")
    @login_required(["manager"])
    def manager_gig_care(gid):
        u = current_user()
        g = q1("SELECT * FROM gigs WHERE id=? AND manager_id=?", (gid, u["id"]))
        if not g:
            return err("배정된 구인이 아닙니다.", "forbidden", 403)
        action = body().get("action", "start")
        stamp = now()
        if action == "start":
            x("UPDATE gigs SET status='in_progress' WHERE id=?", (gid,))
            notif(g["guardian_id"], "care", "간병이 시작되었습니다.", f"{stamp} 시작")
        else:
            x("UPDATE gigs SET status='completed' WHERE id=?", (gid,))
            notif(g["guardian_id"], "care", "간병이 종료되었습니다.", "이용 내역에서 확인해주세요.")
        audit("update", "gig", gid, f"간병 상태 변경: {action}")
        return ok(gig=gig_dict(q1("SELECT * FROM gigs WHERE id=?", (gid,))))

    # ---------- manager: 현장 체크인 / 위치 수신 ----------
    @app.post("/api/manager/bookings/<int:bid>/checkin")
    @login_required(["manager"])
    def manager_checkin_v2(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        if b["checkin_at"]:
            return ok(checkin=checkin_summary(b), already=True, booking=booking_dict(b))
        d = body()
        method = d.get("method") or ("code" if d.get("code") is not None else "gps")
        stamp = now()
        if method == "code":
            code = str(d.get("code") or "").strip()
            if not b["checkin_code"] or code != str(b["checkin_code"]):
                audit("denied", "checkin", bid, "현장 인증 코드 불일치(체크인 실패)")
                return err("현장 인증 코드가 일치하지 않습니다. 보호자에게 4자리 코드를 확인해주세요.", "invalid_code", 400)
            x("INSERT INTO checkins(booking_id,manager_id,method,code_ok,verified,created_at) VALUES(?,?,?,1,1,?)", (bid, u["id"], "code", stamp))
            x("UPDATE bookings SET checkin_at=?, checkin_method='code' WHERE id=?", (stamp, bid))
            label = "현장 인증 코드"
        elif method == "gps":
            lat, lng = d.get("lat"), d.get("lng")
            if lat is None or lng is None:
                return err("GPS 체크인에는 위도/경도(lat, lng)가 필요합니다.", "gps_required", 400)
            pat = q1("SELECT * FROM patients WHERE id=?", (b["patient_id"],)) if b["patient_id"] else None
            ref_lat = pat["lat"] if pat and pat["lat"] else 37.4784
            ref_lng = pat["lng"] if pat and pat["lng"] else 126.9516
            dist_m = haversine_m(lat, lng, ref_lat, ref_lng)
            radius = setting_int("checkin_radius_m", 200)
            if dist_m is None or dist_m > radius:
                return err(f"현장에서 너무 멉니다(약 {int(dist_m or 0)}m). 현장 인증 코드로 체크인해주세요.", "too_far", 400)
            x("INSERT INTO checkins(booking_id,manager_id,method,code_ok,lat,lng,distance_m,verified,created_at) VALUES(?,?,?,0,?,?,?,1,?)",
              (bid, u["id"], "gps", lat, lng, dist_m, stamp))
            x("UPDATE bookings SET checkin_at=?, checkin_method='gps' WHERE id=?", (stamp, bid))
            label = "체험용 GPS 체크인"
        else:
            return err("알 수 없는 체크인 방식입니다.")
        notif(b["guardian_id"], "checkin", "매니저가 현장 체크인을 완료했습니다.", f"{stamp[11:16]} · {label} (체험용)")
        audit("create", "checkin", bid, f"현장 체크인 완료 ({label})")
        b2 = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        return ok(checkin=checkin_summary(b2), booking=booking_dict(b2), demo_notice="체험용 체크인입니다.")

    @app.post("/api/manager/bookings/<int:bid>/location")
    @login_required(["manager"])
    def manager_location_update_v2(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            return err("배정된 예약이 아닙니다.", "forbidden", 403)
        d = body()
        lat, lng = d.get("lat"), d.get("lng")
        if lat is None or lng is None:
            return err("lat, lng 값이 필요합니다.")
        stamp = now()
        x("UPDATE bookings SET manager_lat=?, manager_lng=?, manager_loc_at=?, manager_loc_source=? WHERE id=?",
          (lat, lng, stamp, d.get("source") or "앱 GPS (체험용)", bid))
        return ok(updated=True, updated_at=stamp, staleness=policy.location_staleness(0))

    @app.get("/api/manager/grade")
    @login_required(["manager"])
    def manager_grade_api():
        u = current_user()
        p = manager_profile_row(u["id"])
        revs = q("SELECT rating FROM reviews WHERE manager_id=? AND deleted=0", (u["id"],))
        done = q1("SELECT COUNT(*) c FROM bookings WHERE manager_id=? AND status='completed'", (u["id"],))["c"]
        earned = q1("SELECT COALESCE(SUM(net),0) s FROM settlements WHERE manager_id=? AND status!='pending'", (u["id"],))["s"]
        recent = q("SELECT rating FROM reviews WHERE manager_id=? AND deleted=0 ORDER BY id DESC LIMIT 10", (u["id"],))
        return ok(
            grade=manager_grade(u["id"]), rating=round(sum(r["rating"] for r in revs) / len(revs), 1) if revs else 0,
            reviews=len(revs), completed=done, earned=earned,
            high_reviews=len([r for r in recent if r["rating"] >= 4.5]),
            next_review=(today() + dt.timedelta(days=1)).replace(day=1).isoformat(),
            last_updated=now()[:10] + " 00:00",
            criteria=[{"grade": "프로", "condition": "최근 5건 이상 평점 4.5 이상", "incentive": setting_int("incentive_pro", 3)},
                      {"grade": "베스트", "condition": "최근 10건 이상 평점 4.5 이상", "incentive": setting_int("incentive_best", 5)}],
        )

    @app.get("/api/manager/schedule")
    @login_required(["manager"])
    def manager_schedule():
        u = current_user()
        month = request.args.get("month") or today().strftime("%Y-%m")
        bs = q("SELECT * FROM bookings WHERE manager_id=? AND substr(booking_date,1,7)=? AND status NOT IN ('cancelled')",
               (u["id"], month))
        gs = q("SELECT * FROM gigs WHERE manager_id=? AND (substr(start_date,1,7)=? OR substr(end_date,1,7)=?) AND status NOT IN ('cancelled')",
               (u["id"], month, month))
        events = []
        for b in bs:
            events.append({"date": b["booking_date"], "time": f"{b['depart_time']}~{b['care_hours']}시간",
                           "name": (b["patient_name"] or "") + " 님", "type": "동행예약", "booking_id": b["id"], "status": b["status"]})
        for g in gs:
            events.append({"date": g["start_date"], "time": f"{g['start_time']}~{g['end_time']}", "name": g["patient_name"] + " 님",
                           "type": "간병", "gig_id": g["id"], "status": g["status"]})
        return ok(month=month, events=events)

    @app.get("/api/manager/revenue")
    @login_required(["manager"])
    def manager_revenue():
        u = current_user()
        available = q1("SELECT COALESCE(SUM(net),0) s FROM settlements WHERE manager_id=? AND status='pending'", (u["id"],))["s"]
        approved = q1("SELECT COALESCE(SUM(net),0) s FROM settlements WHERE manager_id=? AND status='approved'", (u["id"],))["s"]
        withdrawn = q1("SELECT COALESCE(SUM(amount),0) s FROM withdrawals WHERE manager_id=? AND status='paid'", (u["id"],))["s"]
        expected = q1("""SELECT COALESCE(SUM(amount),0) s FROM bookings WHERE manager_id=? AND status IN ('matched','in_progress')""", (u["id"],))["s"]
        fee_rate = float(setting("fee_rate", 10))
        expected = money(expected * (1 - fee_rate / 100))
        settlements = rows("""SELECT s.*, b.code, b.booking_date, u.name guardian_name FROM settlements s
                              LEFT JOIN bookings b ON b.id=s.booking_id LEFT JOIN users u ON u.id=b.guardian_id
                              WHERE s.manager_id=? ORDER BY s.id DESC""", (u["id"],))
        withdrawals = rows("SELECT * FROM withdrawals WHERE manager_id=? ORDER BY id DESC", (u["id"],))
        for s in settlements:
            s["status_label"] = {"pending": "진행중", "approved": "완료", "paid": "완료"}.get(s["status"], s["status"])
        p = manager_profile_row(u["id"])
        return ok(available=available, approved=approved, withdrawn=withdrawn, expected=expected,
                  settlements=settlements, withdrawals=withdrawals,
                  bank={"bank": p["bank"], "account_no": p["account_no"], "account_holder": p["account_holder"]},
                  month=today().strftime("%Y년 %m월"))

    @app.post("/api/manager/withdraw")
    @login_required(["manager"])
    def manager_withdraw():
        u = current_user()
        p = manager_profile_row(u["id"])
        available = q1("SELECT COALESCE(SUM(net),0) s FROM settlements WHERE manager_id=? AND status='pending'", (u["id"],))["s"]
        amount = int(body().get("amount") or available)
        if amount <= 0:
            return err("출금 가능한 수익금이 없습니다.")
        if amount > available:
            return err("출금 가능 금액을 초과했습니다.", "over_amount")
        if not p["account_no"]:
            return err("계좌를 먼저 등록해주세요.", "no_account")
        x("INSERT INTO withdrawals(manager_id,amount,bank,account_no,status,created_at) VALUES(?,?,?,?,'requested',?)",
          (u["id"], amount, p["bank"], p["account_no"], now()))
        # pending settlements become approved (requested for payout)
        rows_ = q("SELECT id FROM settlements WHERE manager_id=? AND status='pending'", (u["id"],))
        for r in rows_:
            x("UPDATE settlements SET status='approved', approved_at=? WHERE id=?", (now(), r["id"]))
        for a in q("SELECT id FROM users WHERE role='admin'"):
            notif(a["id"], "admin", f"{u['name']} 님이 정산을 요청했습니다.", f"{amount:,}원 · {p['bank']} {p['account_no']}")
        return ok(requested=amount, message="출금 신청이 완료되었습니다. 영업일 기준 1~3일 내 입금됩니다.")

    @app.post("/api/manager/account")
    @login_required(["manager"])
    def manager_account():
        u = current_user()
        d = body()
        if not d.get("bank") or not d.get("account_no"):
            return err("은행명과 계좌번호를 입력해주세요.")
        x("UPDATE manager_profiles SET bank=?, account_no=?, account_holder=? WHERE user_id=?",
          (d["bank"], d["account_no"], d.get("account_holder") or u["name"], u["id"]))
        return ok(bank={"bank": d["bank"], "account_no": d["account_no"], "account_holder": d.get("account_holder") or u["name"]})

    @app.patch("/api/manager/profile")
    @login_required(["manager"])
    def manager_profile_update():
        u = current_user()
        d = body()
        manager_profile_row(u["id"])
        fields, args = [], []
        for k in ("activity_name", "title", "intro", "region"):
            if k in d:
                fields.append(f"{k}=?")
                args.append(d[k])
        for k in ("careers", "educations", "certs"):
            if k in d:
                fields.append(f"{k}=?")
                args.append(json.dumps(d[k], ensure_ascii=False))
        if fields:
            args.append(u["id"])
            x(f"UPDATE manager_profiles SET {', '.join(fields)} WHERE user_id=?", args)
        return ok(profile=manager_public(u["id"]))

    # ================= REPORTS (진료 3줄 요약·사진·공유) + TIMELINE + SOS =================
    def _can_view_report(u, b):
        if u["role"] == "admin":
            return True
        if u["role"] == "guardian" and b["guardian_id"] == u["id"]:
            return True
        if u["role"] == "manager" and b["manager_id"] == u["id"]:
            return True
        return False

    def _report_deny(action, bid, u):
        audit("denied", "report", bid, f"무관한 사용자({u['role']})의 진료 리포트 {action} 접근 차단(403)")
        return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)

    def _photo_abs(p):
        return os.path.join(current_app.config["UPLOAD_DIR"], p["stored_name"])

    def _mask_name(name):
        name = name or ""
        if len(name) <= 1:
            return name
        if len(name) == 2:
            return name[0] + "*"
        return name[0] + "*" * (len(name) - 2) + name[-1]

    @app.get("/api/bookings/<int:bid>/report")
    @login_required()
    def care_report_get(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if not _can_view_report(u, b):
            return _report_deny("view", bid, u)
        rep = q1("SELECT * FROM care_reports WHERE booking_id=? AND deleted=0", (bid,))
        if rep:
            audit("view", "report", rep["id"], f"진료 리포트 조회 ({u['role']}) · 예약 #{bid}")
        return ok(report=report_dict(rep) if rep else None, booking=booking_dict(b),
                  photo_kinds=policy.REPORT_PHOTO_KINDS, med_slots=policy.MED_SLOTS, is_demo=True)

    @app.post("/api/manager/bookings/<int:bid>/report")
    @login_required(["manager"])
    def care_report_create(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=? AND manager_id=?", (bid, u["id"]))
        if not b:
            if not q1("SELECT 1 FROM bookings WHERE id=?", (bid,)):
                return err("예약을 찾을 수 없습니다.", "not_found", 404)
            return _report_deny("create", bid, u)
        if b["status"] not in ("matched", "in_progress", "completed"):
            return err("확정된 예약에서만 진료 리포트를 작성할 수 있습니다.")
        is_multipart = bool(request.files) or request.mimetype == "multipart/form-data"
        files = request.files.getlist("photos") if is_multipart else []
        if is_multipart:
            d = request.form.to_dict()
            kinds_raw = request.form.getlist("photo_kinds")
            if len(kinds_raw) == 1 and "," in kinds_raw[0]:
                kinds_raw = [k.strip() for k in kinds_raw[0].split(",")]
        else:
            d = body()
            kinds_raw = d.get("photo_kinds") or []
            if isinstance(kinds_raw, str):
                kinds_raw = [kinds_raw]
        lines_raw = d.get("summary") or "\n".join(str(d.get(f"line{i}") or "") for i in (1, 2, 3))
        lines = [ln.strip() for ln in str(lines_raw).splitlines() if ln.strip()]
        if len(lines) > 3:
            return err("진료 핵심 메모는 최대 3줄까지 입력할 수 있습니다. (3줄 요약)", "too_many_lines", 400)
        if not lines:
            return err("진료 핵심 메모를 1줄 이상 입력해주세요.", "summary_required", 400)
        if any(len(ln) > 200 for ln in lines):
            return err("진료 핵심 메모 각 줄은 200자 이내로 입력해주세요.", "line_too_long", 400)
        precautions = str(d.get("precautions") or "").strip()
        if len(precautions) > 1000:
            return err("다음 주의사항은 1000자 이내로 입력해주세요.", "precautions_too_long", 400)
        next_visit = str(d.get("next_visit_date") or "").strip() or None
        if next_visit:
            try:
                nv = dt.date.fromisoformat(next_visit[:10])
            except Exception:
                return err("다음 외래 예약일 형식이 올바르지 않습니다. (YYYY-MM-DD)", "invalid_date", 400)
            if nv < today():
                return err("다음 외래 예약일은 오늘 이후 날짜여야 합니다.", "invalid_date", 400)
            next_visit = nv.isoformat()
        med = {}
        for k in ("med_morning", "med_lunch", "med_evening"):
            v = str(d.get(k) or "").strip()
            if v:
                if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", v):
                    return err(f"복약 알림 시각은 HH:MM 형식으로 입력해주세요. ({k})", "invalid_time", 400)
                med[k] = v
            else:
                med[k] = None
        # 파일 검증(저장 전 전부 검증)
        pending = []
        for f in files:
            if not f or not f.filename:
                continue
            data = f.read()
            if len(data) > MAX_PHOTO_BYTES:
                return err(f"사진 1장은 최대 {MAX_PHOTO_BYTES // (1024 * 1024)}MB까지 업로드할 수 있습니다.", "file_too_large", 413)
            det = detect_image(data)
            if not det:
                return err(f"이미지 파일(JPG/PNG/GIF/WEBP)만 업로드할 수 있습니다: {f.filename}", "invalid_image", 400)
            pending.append((f, data, det[0], det[1]))
        valid_kinds = {k["key"] for k in policy.REPORT_PHOTO_KINDS}
        existing = q1("SELECT * FROM care_reports WHERE booking_id=?", (bid,))
        existing_photo_count = q1("SELECT COUNT(*) c FROM report_photos WHERE report_id=?", (existing["id"],))["c"] if (existing and not existing["deleted"]) else 0
        if existing_photo_count + len(pending) > MAX_PHOTOS_PER_REPORT:
            return err(f"사진은 리포트당 최대 {MAX_PHOTOS_PER_REPORT}장까지 등록할 수 있습니다.", "too_many_photos", 400)
        stamp = now()
        l1, l2, l3 = (lines + [None, None, None])[:3]
        summary = "\n".join(lines)
        if existing and not existing["deleted"]:
            rid = existing["id"]
            x("""UPDATE care_reports SET line1=?, line2=?, line3=?, summary=?, precautions=?, next_visit_date=?,
                     med_morning=?, med_lunch=?, med_evening=?, manager_id=?, updated_at=? WHERE id=?""",
              (l1, l2, l3, summary, precautions, next_visit, med["med_morning"], med["med_lunch"], med["med_evening"], u["id"], stamp, rid))
            action = "update"
        elif existing:
            rid = existing["id"]
            x("""UPDATE care_reports SET line1=?, line2=?, line3=?, summary=?, precautions=?, next_visit_date=?,
                     med_morning=?, med_lunch=?, med_evening=?, manager_id=?, guardian_id=?, deleted=0,
                     share_token=NULL, share_expires_at=NULL, share_created_at=NULL, created_at=?, updated_at=? WHERE id=?""",
              (l1, l2, l3, summary, precautions, next_visit, med["med_morning"], med["med_lunch"], med["med_evening"],
               u["id"], b["guardian_id"], stamp, stamp, rid))
            action = "create"
        else:
            rid = x("""INSERT INTO care_reports(booking_id,manager_id,guardian_id,summary,line1,line2,line3,precautions,
                     next_visit_date,med_morning,med_lunch,med_evening,created_at,updated_at,deleted)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
                  (bid, u["id"], b["guardian_id"], summary, l1, l2, l3, precautions,
                   next_visit, med["med_morning"], med["med_lunch"], med["med_evening"], stamp, stamp))
            action = "create"
        saved = 0
        for idx, (f, data, mime, ext) in enumerate(pending):
            kind = kinds_raw[idx] if idx < len(kinds_raw) and kinds_raw[idx] in valid_kinds else "prescription"
            stored = uuid.uuid4().hex[:12] + "." + ext
            rel = f"reports/{bid}/{stored}"
            abs_path = os.path.join(current_app.config["UPLOAD_DIR"], "reports", str(bid), stored)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "wb") as fp:
                fp.write(data)
            x("""INSERT INTO report_photos(report_id,booking_id,kind,original_name,stored_name,mime,size,sha256,uploaded_by,created_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?)""",
              (rid, bid, kind, f.filename, rel, mime, len(data), hashlib.sha256(data).hexdigest(), u["id"], stamp))
            saved += 1
        notif(b["guardian_id"], "report", "진료 3줄 요약 리포트가 등록되었습니다.", f"{b['patient_name']} 님 · {b['booking_date']} · 사진 {saved}장")
        if next_visit:
            notif(b["guardian_id"], "reminder", "다음 외래 예약일이 등록되었습니다.", f"{next_visit} · {b['patient_name']} 님")
        audit(action, "report", rid, f"진료 리포트 {action}: {len(lines)}줄 · 사진 {saved}장 · 예약 #{bid}")
        return ok(report=report_dict(q1("SELECT * FROM care_reports WHERE id=?", (rid,))),
                  demo_notice="체험용 리포트입니다. 사진은 로컬 uploads 폴더에만 저장됩니다.")

    @app.get("/api/report-photos/<int:pid>/file")
    @login_required()
    def care_report_photo_file(pid):
        u = current_user()
        p = q1("SELECT * FROM report_photos WHERE id=?", (pid,))
        if not p:
            return err("사진을 찾을 수 없습니다.", "not_found", 404)
        rep = q1("SELECT * FROM care_reports WHERE id=?", (p["report_id"],))
        b = q1("SELECT * FROM bookings WHERE id=?", (p["booking_id"],))
        if not rep or not b or rep["deleted"] or not _can_view_report(u, b):
            audit("denied", "report_photo", pid, f"무관한 사용자({u['role']})의 진료 사진 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        path = _photo_abs(p)
        if not os.path.exists(path):
            return err("사진 파일이 존재하지 않습니다.", "file_missing", 404)
        audit("view", "report_photo", pid, f"진료 사진 열람 ({u['role']})")
        return send_file(path, mimetype=p["mime"], download_name=p["original_name"] or os.path.basename(path))

    @app.delete("/api/report-photos/<int:pid>")
    @login_required()
    def care_report_photo_delete(pid):
        u = current_user()
        p = q1("SELECT * FROM report_photos WHERE id=?", (pid,))
        if not p:
            return err("사진을 찾을 수 없습니다.", "not_found", 404)
        b = q1("SELECT * FROM bookings WHERE id=?", (p["booking_id"],))
        if not b or not _can_view_report(u, b):
            return _report_deny("delete", p["booking_id"], u)
        path = _photo_abs(p)
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        x("DELETE FROM report_photos WHERE id=?", (pid,))
        audit("delete", "report_photo", pid, f"진료 사진 삭제: {p['original_name']} · 파일·DB 행 제거")
        rid = p["report_id"]
        rep = q1("SELECT * FROM care_reports WHERE id=?", (rid,))
        return ok(deleted=True, report=report_dict(rep) if rep else None)

    @app.delete("/api/bookings/<int:bid>/report")
    @login_required()
    def care_report_delete(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if not _can_view_report(u, b):
            return _report_deny("delete", bid, u)
        rep = q1("SELECT * FROM care_reports WHERE booking_id=?", (bid,))
        if not rep:
            return err("리포트를 찾을 수 없습니다.", "not_found", 404)
        photos = q("SELECT * FROM report_photos WHERE report_id=?", (rep["id"],))
        for p in photos:
            path = _photo_abs(p)
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        with tx() as conn:
            conn.execute("DELETE FROM report_photos WHERE report_id=?", (rep["id"],))
            conn.execute("DELETE FROM care_reports WHERE id=?", (rep["id"],))
        audit("delete", "report", rep["id"], f"진료 리포트·사진 {len(photos)}장 영구 삭제(파일·DB 행 모두 제거) · 예약 #{bid}")
        return ok(deleted=True, removed_photos=len(photos), booking_id=bid)

    @app.post("/api/bookings/<int:bid>/report/share")
    @login_required()
    def care_report_share(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if not _can_view_report(u, b):
            return _report_deny("share", bid, u)
        rep = q1("SELECT * FROM care_reports WHERE booking_id=? AND deleted=0", (bid,))
        if not rep:
            return err("공유할 진료 리포트가 없습니다.", "not_found", 404)
        token = secrets.token_urlsafe(24)
        expires = (dt.datetime.now() + dt.timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        x("UPDATE care_reports SET share_token=?, share_expires_at=?, share_created_at=? WHERE id=?", (token, expires, now(), rep["id"]))
        audit("create", "report_share", rep["id"], "가족 공유 링크 생성 (7일 유효)")
        url = f"/share/report/{token}"
        return ok(share_url=url, share_url_abs=request.host_url.rstrip("/") + url, expires_at=expires,
                  demo_notice="체험용 공유 링크 — 링크를 아는 사람은 로그인 없이 요약을 열람할 수 있으며 7일 후 만료됩니다.")

    @app.delete("/api/bookings/<int:bid>/report/share")
    @login_required()
    def care_report_share_revoke(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if not _can_view_report(u, b):
            return _report_deny("share", bid, u)
        rep = q1("SELECT * FROM care_reports WHERE booking_id=? AND deleted=0", (bid,))
        if not rep:
            return err("리포트를 찾을 수 없습니다.", "not_found", 404)
        x("UPDATE care_reports SET share_token=NULL, share_expires_at=NULL, share_created_at=NULL WHERE id=?", (rep["id"],))
        audit("delete", "report_share", rep["id"], "가족 공유 링크 해제")
        return ok(revoked=True)

    def _report_by_token(token):
        rep = q1("SELECT * FROM care_reports WHERE share_token=? AND deleted=0", (token,))
        if not rep:
            return None, None, "not_found"
        exp = parse_dt(rep["share_expires_at"])
        if not exp or exp <= dt.datetime.now():
            return rep, None, "expired"
        b = q1("SELECT * FROM bookings WHERE id=?", (rep["booking_id"],))
        return rep, b, None

    @app.get("/api/share/report/<token>")
    def care_report_share_api(token):
        rep, b, why = _report_by_token(token)
        if not rep or not b:
            return err("공유 링크가 만료되었거나 존재하지 않습니다.", why or "not_found", 404)
        audit("view", "report_share", rep["id"], "공유 링크로 진료 리포트 열람",
              actor={"id": None, "role": "anonymous", "name": "공유링크 방문자"})
        d = report_dict(rep)
        d["summary_text"] = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(d["lines"]))
        d["photos"] = [{"id": p["id"], "kind_label": p["kind_label"],
                         "url": f"/api/share/report/{token}/photos/{p['id']}"} for p in d["photos"]]
        d["patient_name_masked"] = _mask_name(b["patient_name"])
        d["booking_date"] = b["booking_date"]
        d["demo_notice"] = "체험용 공유 링크입니다."
        return ok(report=d)

    @app.get("/api/share/report/<token>/photos/<int:pid>")
    def care_report_share_photo(token, pid):
        rep, b, why = _report_by_token(token)
        if not rep or not b:
            return err("공유 링크가 만료되었거나 존재하지 않습니다.", why or "not_found", 404)
        p = q1("SELECT * FROM report_photos WHERE id=? AND report_id=?", (pid, rep["id"]))
        if not p:
            return err("사진을 찾을 수 없습니다.", "not_found", 404)
        path = _photo_abs(p)
        if not os.path.exists(path):
            return err("사진 파일이 존재하지 않습니다.", "file_missing", 404)
        return send_file(path, mimetype=p["mime"], download_name=p["original_name"] or os.path.basename(path))

    @app.get("/share/report/<token>")
    def care_report_share_page(token):
        rep, b, why = _report_by_token(token)
        if not rep or not b:
            body = "<h3>공유 링크가 만료되었거나 존재하지 않습니다.</h3><p>보호자에게 새 링크를 요청해주세요.</p>"
            return Response(f"<!doctype html><html lang='ko'><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><body style='font-family:sans-serif;padding:24px'>{body}</body></html>",
                            status=404, mimetype="text/html")
        d = report_dict(rep)
        audit("view", "report_share", rep["id"], "공유 링크 페이지 열람",
              actor={"id": None, "role": "anonymous", "name": "공유링크 방문자"})
        e = lambda s: str(html_escape(s or ""))
        lines_html = "".join(f"<li style='margin:6px 0;font-size:18px'>{e(x)}</li>" for x in d["lines"])
        meds = "".join(f"<span style='display:inline-block;margin:4px 8px 4px 0;padding:6px 12px;border-radius:999px;background:#0f766e14;color:#0f766e;font-weight:700'>{e(m['label'])} {e(m['time'])}</span>" for m in d["med_times"])
        photos_html = "".join(f"<div style='margin:10px 0'><div style='font-size:14px;color:#555;margin-bottom:4px'>{e(p['kind_label'])}</div><img src='/api/share/report/{e(token)}/photos/{p['id']}' alt='{e(p['kind_label'])}' style='max-width:100%;border-radius:12px;border:1px solid #ddd'></div>" for p in d["photos"])
        next_html = f"<div style='margin-top:14px;padding:12px;border-radius:12px;background:#fff7ed;border:1px solid #fed7aa'><b>다음 외래 예약일</b> · {e(d['next_visit_date'])} (D-{d['d_day']})</div>" if d.get("next_visit_date") else ""
        med_html = f"<div style='margin-top:14px'><b>복약 알림</b><div style='margin-top:6px'>{meds}</div></div>" if meds else ""
        html_doc = f"""<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>protector 진료 3줄 요약 (체험용 공유)</title></head>
<body style='font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo",sans-serif;background:#f1f5f9;color:#0f172a;margin:0;padding:20px'>
<div style='max-width:640px;margin:0 auto;background:#fff;border-radius:20px;padding:24px;box-shadow:0 10px 30px rgba(15,23,42,.08)'>
  <div style='display:inline-block;padding:4px 10px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-weight:800;font-size:13px'>체험용 공유 링크</div>
  <h1 style='font-size:24px;margin:12px 0 4px'>진료 3줄 요약 리포트</h1>
  <div style='color:#64748b;font-size:15px'>{e(_mask_name(b['patient_name']))} 님 · {e(b['booking_date'])} 동행 · protector</div>
  <h2 style='font-size:18px;margin:20px 0 6px'>진료 핵심 메모</h2>
  <ol style='padding-left:22px;margin:0'>{lines_html}</ol>
  <div style='margin-top:16px'><b>다음 주의사항</b><p style='font-size:18px;margin:6px 0 0;white-space:pre-wrap'>{e(d.get('precautions') or '-')}</p></div>
  {next_html}{med_html}
  {('<h2 style="font-size:18px;margin:20px 0 6px">처방전·영수증·예약증 사진</h2>' + photos_html) if photos_html else ''}
  <p style='margin-top:20px;font-size:13px;color:#64748b'>본 링크는 체험용 데모로 생성된 공유 링크이며 7일 후 자동 만료됩니다. 개인정보 보호를 위해 환자 성함 일부를 가렸습니다.</p>
</div></body></html>"""
        return Response(html_doc, mimetype="text/html")

    @app.get("/api/bookings/<int:bid>/timeline")
    @login_required()
    def care_booking_timeline(bid):
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if u["role"] == "guardian" and b["guardian_id"] != u["id"]:
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if u["role"] == "manager" and b["manager_id"] != u["id"] and not q1("SELECT 1 FROM applications WHERE booking_id=? AND manager_id=?", (bid, u["id"])):
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        return ok(timeline=timeline_for_booking(b), alimtalk_logs=alimtalk_for_booking(bid),
                  checkin=checkin_summary(b), is_demo=True,
                  demo_notice="체험용 알림톡 발송 내역입니다. 실제 카카오톡은 발송되지 않습니다.")

    # ---------- SOS ----------
    def build_sos_recipients(u, b):
        out, seen = [], set()
        def add(role, rid, name, phone, channel):
            key = (role, rid, phone)
            if key in seen:
                return
            seen.add(key)
            out.append({"role": role, "recipient_id": rid, "name": name, "phone_masked": mask_phone(phone) if phone else None,
                        "channel": channel})
        for a in q("SELECT id, name, phone FROM users WHERE role='admin'"):
            add("admin", a["id"], "관리자 관제", a["phone"], "앱 경보")
        if b:
            if u["role"] == "guardian" and b["manager_id"]:
                m = q1("SELECT id,name,phone FROM users WHERE id=?", (b["manager_id"],))
                if m:
                    add("manager", m["id"], m["name"] + " 매니저", m["phone"], "앱 알림 + 문자(체험용)")
            if u["role"] == "manager" and b["guardian_id"]:
                gu = q1("SELECT id,name,phone,guardian_phone,guardian_name FROM users WHERE id=?", (b["guardian_id"],))
                if gu:
                    add("guardian", gu["id"], gu["name"] + " 보호자", gu["phone"], "앱 알림 + 문자(체험용)")
                    if gu["guardian_phone"]:
                        add("emergency", gu["id"], (gu["guardian_name"] or "지정 비상연락망"), gu["guardian_phone"], "문자(체험용)")
        if u["role"] == "guardian":
            gu = q1("SELECT guardian_phone, guardian_name FROM users WHERE id=?", (u["id"],))
            if gu and gu["guardian_phone"]:
                add("emergency", u["id"], gu["guardian_name"] or "지정 비상연락망", gu["guardian_phone"], "문자(체험용)")
        return out

    def _sos_visible(u, s):
        if u["role"] == "admin":
            return True
        if s["sender_id"] == u["id"]:
            return True
        if s["booking_id"]:
            b = q1("SELECT * FROM bookings WHERE id=?", (s["booking_id"],))
            if b and ((u["role"] == "guardian" and b["guardian_id"] == u["id"]) or (u["role"] == "manager" and b["manager_id"] == u["id"])):
                return True
        return False

    @app.get("/api/sos/meta")
    @login_required()
    def care_sos_meta():
        u = current_user()
        if u["role"] == "admin":
            rs = q("SELECT * FROM sos_events ORDER BY id DESC LIMIT 30")
        else:
            rs = q("SELECT * FROM sos_events WHERE sender_id=? ORDER BY id DESC LIMIT 20", (u["id"],))
        return ok(recipients=policy.SOS_RECIPIENTS, procedure=policy.SOS_PROCEDURE,
                  status_labels=policy.SOS_STATUS_LABELS,
                  cancel_grace_seconds=setting_int("sos_cancel_grace_seconds", policy.SOS_CANCEL_GRACE_SECONDS),
                  location_policy=policy.LOCATION_POLICY, my_events=[sos_dict(r) for r in rs],
                  demo_notice="체험용 SOS — 119 등 외부 기관으로 실제 신고가 전송되지 않습니다.")

    @app.get("/api/sos")
    @login_required(["guardian", "manager", "admin"])
    def care_sos_list():
        u = current_user()
        if u["role"] == "admin":
            rs = q("SELECT * FROM sos_events ORDER BY id DESC LIMIT 100")
        elif u["role"] == "guardian":
            rs = q("SELECT * FROM sos_events WHERE sender_id=? OR booking_id IN (SELECT id FROM bookings WHERE guardian_id=?) ORDER BY id DESC LIMIT 50", (u["id"], u["id"]))
        else:
            rs = q("SELECT * FROM sos_events WHERE sender_id=? OR booking_id IN (SELECT id FROM bookings WHERE manager_id=?) ORDER BY id DESC LIMIT 50", (u["id"], u["id"]))
        return ok(events=[sos_dict(r) for r in rs], status_labels=policy.SOS_STATUS_LABELS,
                  cancel_grace_seconds=setting_int("sos_cancel_grace_seconds", policy.SOS_CANCEL_GRACE_SECONDS),
                  demo_notice="체험용 SOS 기록입니다.")

    @app.post("/api/sos")
    @login_required(["guardian", "manager"])
    def care_sos_create():
        u = current_user()
        d = body()
        bid = d.get("booking_id")
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,)) if bid else None
        if bid and not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if b:
            if u["role"] == "guardian" and b["guardian_id"] != u["id"]:
                return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
            if u["role"] == "manager" and b["manager_id"] != u["id"]:
                return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if u["role"] == "manager" and not b:
            return err("담당 예약을 선택해 SOS를 보내주세요.", "booking_required", 400)
        grace = setting_int("sos_cancel_grace_seconds", policy.SOS_CANCEL_GRACE_SECONDS)
        created_dt = dt.datetime.now()
        created = created_dt.strftime("%Y-%m-%d %H:%M:%S")
        deadline = (created_dt + dt.timedelta(seconds=grace)).strftime("%Y-%m-%d %H:%M:%S")
        simulate_fail = bool(d.get("simulate_fail")) or str(setting("sos_network_down", "0")) == "1"
        status = "failed" if simulate_fail else "sending"
        fail_reason = ("통신 장애(체험용 시뮬레이션): 수신자에게 전송하지 못했습니다. '재시도'를 눌러 다시 전송해주세요."
                       if simulate_fail else None)
        lat, lng = d.get("lat"), d.get("lng")
        if lat is None and b:
            lat, lng = b["manager_lat"], b["manager_lng"]
        message = (d.get("message") or "").strip() or ("보호자 긴급 도움 요청 — 즉시 확인 필요" if u["role"] == "guardian" else "매니저 긴급 도움 요청 — 즉시 확인 필요")
        sid = x("""INSERT INTO sos_events(booking_id,sender_id,sender_role,sender_name,status,message,lat,lng,created_at,updated_at,
                 cancel_deadline,fail_reason,retry_count,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0,1)""",
                (bid, u["id"], u["role"], u["name"], status, message, lat, lng, created, created, deadline, fail_reason))
        recipients = build_sos_recipients(u, b)
        for rc in recipients:
            x("INSERT INTO sos_dispatches(sos_id,recipient_role,recipient_id,recipient_name,phone_masked,channel,status,sent_at) VALUES(?,?,?,?,?,?,?,?)",
              (sid, rc["role"], rc["recipient_id"], rc["name"], rc["phone_masked"], rc["channel"],
               "failed" if simulate_fail else "sending", None if simulate_fail else created))
            if not simulate_fail and rc["role"] in ("admin", "manager", "guardian"):
                notif(rc["recipient_id"], "sos", f"[SOS] {u['name']}님 긴급 도움 요청", f"{message} · 예약 #{bid or '-'}")
        audit("create", "sos", sid, f"SOS 발동 ({u['role']}) · 수신자 {len(recipients)}명 · 상태 {policy.SOS_STATUS_LABELS[status]}")
        return ok(sos=sos_dict(q1("SELECT * FROM sos_events WHERE id=?", (sid,))), recipients=recipients,
                  cancel_grace_seconds=grace,
                  demo_notice="체험용 SOS — 수신자 앱 알림/기록만 저장되며 119 등 외부 기관으로 실제 신고되지 않습니다.")

    @app.get("/api/sos/<int:sid>")
    @login_required(["guardian", "manager", "admin"])
    def care_sos_get(sid):
        u = current_user()
        s = q1("SELECT * FROM sos_events WHERE id=?", (sid,))
        if not s:
            return err("SOS 기록을 찾을 수 없습니다.", "not_found", 404)
        if not _sos_visible(u, s):
            audit("denied", "sos", sid, "무관한 사용자의 SOS 기록 접근 차단(403)")
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        return ok(sos=sos_dict(s), location_policy=policy.LOCATION_POLICY)

    @app.post("/api/sos/<int:sid>/cancel")
    @login_required(["guardian", "manager"])
    def care_sos_cancel(sid):
        u = current_user()
        s = q1("SELECT * FROM sos_events WHERE id=?", (sid,))
        if not s:
            return err("SOS 기록을 찾을 수 없습니다.", "not_found", 404)
        if s["sender_id"] != u["id"]:
            return err("SOS를 발동한 본인만 취소할 수 있습니다.", "forbidden", 403)
        if s["status"] == "cancelled":
            return ok(sos=sos_dict(s), already=True)
        if s["status"] == "acknowledged":
            return err("이미 수신 확인된 SOS는 취소할 수 없습니다.", "already_acknowledged", 409)
        deadline = parse_dt(s["cancel_deadline"])
        if not deadline or dt.datetime.now() > deadline:
            audit("denied", "sos", sid, "취소 유예 시간 경과 후 오발송 취소 시도 차단")
            return err("취소 가능 시간(10초)이 지났습니다. 수신자에게 이미 전달되었습니다.", "cancel_window_closed", 409)
        stamp = now()
        x("UPDATE sos_events SET status='cancelled', cancelled_at=?, updated_at=? WHERE id=?", (stamp, stamp, sid))
        x("UPDATE sos_dispatches SET status='cancelled' WHERE sos_id=?", (sid,))
        for rc in q("SELECT recipient_role, recipient_id FROM sos_dispatches WHERE sos_id=?", (sid,)):
            if rc["recipient_role"] in ("admin", "manager", "guardian"):
                notif(rc["recipient_id"], "sos", f"[SOS 취소] {u['name']}님 오발송 취소", "방금 전송된 SOS가 오발송으로 취소되었습니다.")
        audit("update", "sos", sid, "오발송 취소 (10초 유예 시간 내)")
        return ok(sos=sos_dict(q1("SELECT * FROM sos_events WHERE id=?", (sid,))), cancelled=True)

    @app.post("/api/sos/<int:sid>/ack")
    @login_required(["guardian", "manager", "admin"])
    def care_sos_ack(sid):
        u = current_user()
        s = q1("SELECT * FROM sos_events WHERE id=?", (sid,))
        if not s:
            return err("SOS 기록을 찾을 수 없습니다.", "not_found", 404)
        if not _sos_visible(u, s):
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if s["status"] == "cancelled":
            return err("취소된 SOS는 수신 확인할 수 없습니다.", "cancelled", 400)
        if s["status"] == "failed":
            return err("전송 실패한 SOS는 수신 확인할 수 없습니다. 먼저 재시도해주세요.", "failed", 400)
        if s["status"] == "acknowledged":
            return ok(sos=sos_dict(s), already=True)
        stamp = now()
        x("UPDATE sos_events SET status='acknowledged', ack_at=?, ack_by=?, ack_role=?, updated_at=? WHERE id=?", (stamp, u["id"], u["role"], stamp, sid))
        x("UPDATE sos_dispatches SET status='acknowledged', ack_at=? WHERE sos_id=?", (stamp, sid))
        if s["sender_id"] and s["sender_id"] != u["id"]:
            notif(s["sender_id"], "sos", f"SOS가 수신 확인되었습니다.", f"{u['name']}({u['role']}) 님이 확인했습니다.")
        audit("update", "sos", sid, f"SOS 수신 확인 ({u['role']})")
        return ok(sos=sos_dict(q1("SELECT * FROM sos_events WHERE id=?", (sid,))))

    @app.post("/api/sos/<int:sid>/retry")
    @login_required(["guardian", "manager", "admin"])
    def care_sos_retry(sid):
        u = current_user()
        s = q1("SELECT * FROM sos_events WHERE id=?", (sid,))
        if not s:
            return err("SOS 기록을 찾을 수 없습니다.", "not_found", 404)
        if not _sos_visible(u, s):
            return err(policy.RBAC_DENIED_MESSAGE, "forbidden", 403)
        if s["status"] != "failed":
            return err("전송 실패 상태에서만 재시도할 수 있습니다.", "not_failed", 400)
        d = body()
        simulate_fail = bool(d.get("simulate_fail")) or str(setting("sos_network_down", "0")) == "1"
        stamp = now()
        retries = (s["retry_count"] or 0) + 1
        if simulate_fail:
            x("UPDATE sos_events SET retry_count=?, updated_at=?, fail_reason=? WHERE id=?",
              (retries, stamp, "통신 장애(체험용 시뮬레이션): 재시도 실패. 잠시 후 다시 시도해주세요.", sid))
            audit("update", "sos", sid, f"SOS 재시도 {retries}회 실패(통신 장애 시뮬레이션)")
            return ok(sos=sos_dict(q1("SELECT * FROM sos_events WHERE id=?", (sid,))), resent=False, retry_count=retries)
        x("UPDATE sos_events SET status='sending', retry_count=?, updated_at=?, fail_reason=NULL WHERE id=?", (retries, stamp, sid))
        x("UPDATE sos_dispatches SET status='sending', sent_at=? WHERE sos_id=?", (stamp, sid))
        for rc in q("SELECT recipient_role, recipient_id FROM sos_dispatches WHERE sos_id=?", (sid,)):
            if rc["recipient_role"] in ("admin", "manager", "guardian"):
                notif(rc["recipient_id"], "sos", f"[SOS 재전송] {s['sender_name'] or '사용자'}님 긴급 도움 요청", s["message"] or "긴급 도움 요청")
        audit("update", "sos", sid, f"SOS 재시도 {retries}회 성공(전송 중)")
        return ok(sos=sos_dict(q1("SELECT * FROM sos_events WHERE id=?", (sid,))), resent=True, retry_count=retries)

    # ================= ADMIN PORTAL =================
    def admin_only():
        u = current_user()
        if not u or u["role"] != "admin":
            return None
        return u

    def date_filter(sql, args, col, frm, to):
        if frm:
            sql += f" AND substr({col},1,10) >= ?"
            args.append(frm)
        if to:
            sql += f" AND substr({col},1,10) <= ?"
            args.append(to)
        return sql, args

    @app.get("/api/admin/summary")
    @login_required(["admin"])
    def admin_summary():
        u = current_user()
        month = today().strftime("%Y-%m")
        members = {r["account_type"] if r["role"] == "guardian" else r["role"]: 0 for r in []}
        total_members = q1("SELECT COUNT(*) c FROM users WHERE role='guardian'")["c"]
        total_managers = q1("SELECT COUNT(*) c FROM users WHERE role='manager'")["c"]
        pending_managers = q1("SELECT COUNT(*) c FROM manager_profiles WHERE approved=0")["c"]
        month_bookings = q1("SELECT COUNT(*) c FROM bookings WHERE substr(created_at,1,7)=?", (month,))["c"]
        month_gigs = q1("SELECT COUNT(*) c FROM gigs WHERE substr(created_at,1,7)=?", (month,))["c"]
        revenue = q1("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE status='paid' AND substr(created_at,1,7)=?", (month,))["s"]
        fee = q1("SELECT COALESCE(SUM(fee),0) s FROM settlements WHERE substr(created_at,1,7)=?", (month,))["s"]
        pending_settle = q1("SELECT COUNT(*) c, COALESCE(SUM(net),0) s FROM settlements WHERE status='pending'")
        reports_today = q1("SELECT COUNT(*) c FROM reports WHERE substr(created_at,1,10)=?", (today().isoformat(),))["c"]
        series = []
        for i in range(11, -1, -1):
            d = today() - dt.timedelta(days=i * 3)
            r = q1("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE status='paid' AND substr(created_at,1,10)=?", (d.isoformat(),))
            series.append({"date": d.strftime("%m.%d"), "amount": r["s"]})
        recent = [booking_dict(b) for b in q("SELECT * FROM bookings ORDER BY id DESC LIMIT 5")]
        recent_gigs = [gig_dict(g) for g in q("SELECT * FROM gigs ORDER BY id DESC LIMIT 5")]
        return ok(stats={"members": total_members, "managers": total_managers, "pending_managers": pending_managers,
                         "month_bookings": month_bookings, "month_gigs": month_gigs,
                         "month_revenue": revenue, "month_fee": fee,
                         "pending_settlements": pending_settle["c"], "pending_settlement_amount": pending_settle["s"],
                         "reports_today": reports_today,
                         "total_settlement": q1("SELECT COALESCE(SUM(net),0) s FROM settlements WHERE status!='pending'")["s"],
                         "total_fee": q1("SELECT COALESCE(SUM(fee),0) s FROM settlements")["s"]},
                  series=series, recent_bookings=recent, recent_gigs=recent_gigs,
                  unread=q1("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND is_read=0", (u["id"],))["c"])

    @app.get("/api/admin/members")
    @login_required(["admin"])
    def admin_members():
        frm, to = request.args.get("from"), request.args.get("to")
        kw = (request.args.get("q") or "").strip()
        typ = request.args.get("type", "all")
        status = request.args.get("status", "all")
        sql = "SELECT * FROM users WHERE role='guardian'"
        args = []
        if typ != "all":
            sql += " AND account_type=?"
            args.append(typ)
        if status != "all":
            sql += " AND status=?"
            args.append(status)
        if kw:
            sql += " AND (name LIKE ? OR phone LIKE ? OR email LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "created_at", frm, to)
        sql += " ORDER BY id DESC"
        members = rows(sql, args)
        for m in members:
            m["type_label"] = {"self": "본인(환자)", "guardian": "보호자", "center": "센터"}.get(m["account_type"], m["account_type"])
            m["linked_to"] = (q1("SELECT name FROM users WHERE id=(SELECT guardian_id FROM patients WHERE code LIKE ? LIMIT 1)", ("%",)) or {"name": "-"})["name"] if False else "-"
            m["status_label"] = {"active": "정상", "pending": "신청", "suspended": "정지", "withdrawn": "해지"}.get(m["status"], m["status"])
        counts = {
            "total": len(members),
            "active": sum(1 for m in members if m["status"] == "active"),
            "pending": sum(1 for m in members if m["status"] == "pending"),
            "suspended": sum(1 for m in members if m["status"] == "suspended"),
            "withdrawn": sum(1 for m in members if m["status"] == "withdrawn"),
        }
        return ok(members=members, counts=counts)

    @app.get("/api/admin/members/<int:uid>")
    @login_required(["admin"])
    def admin_member_detail(uid):
        m = q1("SELECT * FROM users WHERE id=?", (uid,))
        if not m:
            return err("회원을 찾을 수 없습니다.", "not_found", 404)
        d = rowdict(m)
        d.pop("password", None)
        d["patients"] = rows("SELECT * FROM patients WHERE guardian_id=?", (uid,))
        d["bookings"] = [booking_dict(b) for b in q("SELECT * FROM bookings WHERE guardian_id=? ORDER BY id DESC LIMIT 10", (uid,))]
        d["gigs"] = [gig_dict(g) for g in q("SELECT * FROM gigs WHERE guardian_id=? ORDER BY id DESC LIMIT 10", (uid,))]
        d["coupons"] = rows("SELECT * FROM coupons WHERE user_id=?", (uid,))
        return ok(member=d)

    @app.post("/api/admin/members/<int:uid>/status")
    @login_required(["admin"])
    def admin_member_status(uid):
        st = body().get("status")
        if st not in ("active", "pending", "suspended", "withdrawn"):
            return err("상태 값이 올바르지 않습니다.")
        x("UPDATE users SET status=? WHERE id=?", (st, uid))
        notif(uid, "admin", "계정 상태가 변경되었습니다.", f"현재 상태: {st}")
        return ok(user=user_by_id(uid))

    @app.post("/api/admin/coupons")
    @login_required(["admin"])
    def admin_coupon_issue():
        d = body()
        ids = d.get("user_ids") or []
        typ = d.get("discount_type", "amount")
        value = int(d.get("discount_value") or 0)
        mn = int(d.get("min_amount") or 0)
        if not ids:
            return err("쿠폰을 지급할 회원을 선택해주세요.")
        if typ not in ("amount", "percent") or value <= 0:
            return err("할인 유형과 할인 값을 정확히 입력해주세요.")
        issued = []
        for uid in ids:
            code = "CP-%s-%d" % (dt.datetime.now().strftime("%m%d"), random.randint(1000, 9999))
            title = (f"{value:,}원 할인 쿠폰" if typ == "amount" else f"{value}% 할인 쿠폰")
            x("""INSERT INTO coupons(code,user_id,title,discount_type,discount_value,min_amount,expires_at,used,created_at)
                 VALUES(?,?,?,?,?,?,?,0,?)""",
              (code, uid, title, typ, value, mn, d.get("end_date") or (today() + dt.timedelta(days=30)).isoformat(), now()))
            notif(uid, "coupon", "쿠폰이 도착했습니다.", title)
            issued.append(code)
        return ok(issued=issued)

    @app.get("/api/admin/managers")
    @login_required(["admin"])
    def admin_managers():
        kw = (request.args.get("q") or "").strip()
        grade = request.args.get("grade", "all")
        frm, to = request.args.get("from"), request.args.get("to")
        sql = """SELECT u.*, p.grade, p.rating, p.penalty, p.approved, p.region, p.activity_name,
                        p.credential_status, p.credential_checked_at, p.insurance_status, p.insurance_checked_at
                 FROM users u JOIN manager_profiles p ON p.user_id=u.id WHERE u.role='manager'"""
        args = []
        if grade != "all":
            sql += " AND p.grade=?"
            args.append(grade)
        if kw:
            sql += " AND (u.name LIKE ? OR u.phone LIKE ? OR p.activity_name LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "u.created_at", frm, to)
        sql += " ORDER BY u.id DESC"
        ms = rows(sql, args)
        for m in ms:
            m["status_label"] = {"active": "정상", "pending": "승인대기", "suspended": "정지", "withdrawn": "해지"}.get(m["status"], m["status"])
            m["approved"] = bool(m["approved"])
            m["credential_label"] = policy.CREDENTIAL_STATUS_LABELS.get(m.get("credential_status") or "unverified")
            m["insurance_label"] = policy.INSURANCE_STATUS_LABELS.get(m.get("insurance_status") or "unverified")
        counts = {"total": len(ms), "active": sum(1 for m in ms if m["status"] == "active"),
                  "pending": sum(1 for m in ms if not m["approved"] or m["status"] == "pending"),
                  "withdrawn": sum(1 for m in ms if m["status"] == "withdrawn")}
        return ok(managers=ms, counts=counts)

    @app.get("/api/admin/managers/<int:uid>")
    @login_required(["admin"])
    def admin_manager_detail(uid):
        m = manager_public(uid)
        if not m:
            return err("매니저를 찾을 수 없습니다.", "not_found", 404)
        mm = q1("SELECT * FROM users WHERE id=?", (uid,))
        m["status"] = mm["status"]
        m["email"] = mm["email"]
        m["phone"] = mm["phone"]
        m["bookings"] = [booking_dict(b) for b in q("SELECT * FROM bookings WHERE manager_id=? ORDER BY id DESC LIMIT 10", (uid,))]
        m["settlements"] = rows("SELECT * FROM settlements WHERE manager_id=? ORDER BY id DESC LIMIT 10", (uid,))
        m["reviews"] = rows("SELECT * FROM reviews WHERE manager_id=? AND deleted=0 ORDER BY id DESC", (uid,))
        audit("view", "manager", uid, "매니저 상세(자격·보험·계약) 조회")
        return ok(manager=m,
                  credential_labels=policy.CREDENTIAL_STATUS_LABELS,
                  insurance_labels=policy.INSURANCE_STATUS_LABELS)

    @app.post("/api/admin/managers/<int:uid>/verify")
    @login_required(["admin"])
    def admin_manager_verify_v2(uid):
        d = body()
        status = d.get("status") or d.get("credential_status") or "verified"
        if status not in policy.CREDENTIAL_STATUS_LABELS:
            return err("알 수 없는 자격 확인 상태입니다.")
        if not q1("SELECT 1 FROM manager_profiles WHERE user_id=?", (uid,)):
            return err("매니저를 찾을 수 없습니다.", "not_found", 404)
        checked = now() if status in ("verified", "pending") else None
        x("UPDATE manager_profiles SET credential_status=?, credential_checked_at=?, credential_note=? WHERE user_id=?",
          (status, checked, d.get("note"), uid))
        if status == "verified":
            notif(uid, "admin", "자격 확인이 완료되었습니다.", f"확인 시점: {checked} (체험용 수기 확인)")
        audit("update", "manager", uid, f"자격 확인 상태 변경: {status} · 확인 시점 {checked}")
        return ok(manager=manager_public(uid))

    @app.post("/api/admin/managers/<int:uid>/insurance")
    @login_required(["admin"])
    def admin_manager_insurance_v2(uid):
        d = body()
        status = d.get("status") or d.get("insurance_status") or "verified"
        if status not in policy.INSURANCE_STATUS_LABELS:
            return err("알 수 없는 보험 가입 확인 상태입니다.")
        if not q1("SELECT 1 FROM manager_profiles WHERE user_id=?", (uid,)):
            return err("매니저를 찾을 수 없습니다.", "not_found", 404)
        checked = now() if status in ("verified", "pending") else None
        x("UPDATE manager_profiles SET insurance_status=?, insurance_checked_at=?, insurance_company=? WHERE user_id=?",
          (status, checked, d.get("company"), uid))
        if status == "verified":
            notif(uid, "admin", "배상책임보험 가입 확인이 완료되었습니다.", f"확인 시점: {checked} (체험용 수기 확인)")
        audit("update", "manager", uid, f"배상책임보험 상태 변경: {status} · 확인 시점 {checked}")
        return ok(manager=manager_public(uid))

    @app.post("/api/admin/managers/<int:uid>/status")
    @login_required(["admin"])
    def admin_manager_status(uid):
        d = body()
        action = d.get("action", "approve")
        if action == "approve":
            x("UPDATE manager_profiles SET approved=1 WHERE user_id=?", (uid,))
            x("UPDATE users SET status='active' WHERE id=? AND status='pending'", (uid,))
            notif(uid, "admin", "매니저 가입이 승인되었습니다.", "지금부터 구인에 지원할 수 있습니다.")
        elif action == "suspend":
            x("UPDATE users SET status='suspended' WHERE id=?", (uid,))
            notif(uid, "admin", "이용이 정지되었습니다.", d.get("reason") or "관리자에 의해 정지되었습니다.")
        elif action == "unsuspend":
            x("UPDATE users SET status='active' WHERE id=?", (uid,))
        elif action == "penalty":
            x("UPDATE manager_profiles SET penalty=? WHERE user_id=?", (int(d.get("penalty") or 0), uid))
        else:
            return err("알 수 없는 요청입니다.")
        return ok(manager=manager_public(uid), status=user_by_id(uid)["status"])

    @app.get("/api/admin/settings")
    @login_required(["admin"])
    def admin_settings():
        keys = ["base_fare", "min_hours", "hourly_rate", "per_km", "min_amount", "fee_rate",
                "incentive_pro", "incentive_best", "daily_rate", "region_change_allowed",
                "auto_approve_manager", "cancel_free_hours", "cancel_partial_hours", "cancel_partial_rate",
                "extra_fee", "wheelchair_fee", "sos_cancel_grace_seconds", "checkin_radius_m"]
        return ok(settings={k: setting(k) for k in keys},
                  compensation_policy={"late": policy.LATE_POLICY, "no_show": policy.NOSHOW_POLICY,
                                       "manager_cancel": policy.MANAGER_CANCEL_POLICY},
                  compensation_policy_text=policy.COMPENSATION_POLICY_TEXT)

    @app.post("/api/admin/settings")
    @login_required(["admin"])
    def admin_settings_save():
        d = body()
        allowed = {"base_fare", "min_hours", "hourly_rate", "per_km", "min_amount", "fee_rate",
                   "incentive_pro", "incentive_best", "daily_rate", "region_change_allowed",
                   "auto_approve_manager", "cancel_free_hours", "cancel_partial_hours", "cancel_partial_rate",
                   "extra_fee", "wheelchair_fee", "sos_cancel_grace_seconds", "checkin_radius_m"}
        for k, v in d.items():
            if k in allowed:
                set_setting(k, v)
        if "fee_rate" in d:
            for m in q("SELECT user_id FROM manager_profiles WHERE grade IN ('프로','베스트')"):
                recalc_manager(m["user_id"])
        audit("update", "settings", None, f"관리자 설정 변경: {', '.join(sorted(set(d.keys()) & allowed))}")
        return ok(settings={k: setting(k) for k in allowed})

    @app.get("/api/admin/bookings")
    @login_required(["admin"])
    def admin_bookings():
        frm, to = request.args.get("from"), request.args.get("to")
        status = request.args.get("status", "all")
        matched = request.args.get("matched", "all")
        kw = (request.args.get("q") or "").strip()
        sql = "SELECT * FROM bookings WHERE 1=1"
        args = []
        if status != "all":
            sql += " AND status=?"
            args.append(status)
        if matched == "yes":
            sql += " AND manager_id IS NOT NULL"
        elif matched == "no":
            sql += " AND manager_id IS NULL"
        if kw:
            sql += " AND (code LIKE ? OR from_addr LIKE ? OR to_addr LIKE ? OR patient_name LIKE ?)"
            args += [f"%{kw}%"] * 4
        sql, args = date_filter(sql, args, "booking_date", frm, to)
        sql += " ORDER BY booking_date DESC, depart_time DESC"
        return ok(bookings=[booking_dict(b) for b in q(sql, args)])

    @app.get("/api/admin/bookings/<int:bid>")
    @login_required(["admin"])
    def admin_booking_detail(bid):
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        rep = q1("SELECT * FROM care_reports WHERE booking_id=? AND deleted=0", (bid,))
        audit("view", "booking", bid, "관리자 예약 상세 조회")
        return ok(booking=booking_dict(b),
                  payments=rows("SELECT * FROM payments WHERE booking_id=?", (bid,)),
                  settlement=rowdict(q1("SELECT * FROM settlements WHERE booking_id=? ORDER BY id DESC", (bid,))),
                  timeline=timeline_for_booking(b),
                  alimtalk_logs=alimtalk_for_booking(bid),
                  compensation_logs=rows("SELECT * FROM compensation_logs WHERE booking_id=? ORDER BY id DESC", (bid,)),
                  report=report_dict(rep) if rep else None,
                  sos=[sos_dict(s) for s in q("SELECT * FROM sos_events WHERE booking_id=? ORDER BY id DESC", (bid,))],
                  checkin=checkin_summary(b), checkin_code=b["checkin_code"],
                  cancel_preview=cancel_quote_for(b) if b["status"] not in ("completed", "cancelled") else None,
                  compensation_policy={"late": policy.LATE_POLICY, "no_show": policy.NOSHOW_POLICY,
                                       "manager_cancel": policy.MANAGER_CANCEL_POLICY})

    @app.post("/api/admin/bookings/<int:bid>/cancel")
    @login_required(["admin"])
    def admin_booking_cancel(bid):
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        if b["status"] in ("completed", "cancelled"):
            return err("취소할 수 없는 상태입니다.")
        reason = (body().get("reason") or "관리자 취소").strip()
        result = _cancel_booking(b, reason, "admin")
        if b["manager_id"]:
            notif(b["manager_id"], "cancel", "예약이 관리자에 의해 취소되었습니다.", reason)
        return ok(cancelled=True, result=result)

    @app.post("/api/admin/bookings/<int:bid>/compensation")
    @login_required(["admin"])
    def admin_booking_compensation_v2(bid):
        """지각/노쇼/결근 보상 처리: 보호자 환불 + 매니저 정산 감액 + 대체 매칭."""
        u = current_user()
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        d = body()
        kind = d.get("kind")
        if kind not in ("late", "no_show"):
            return err("보상 유형은 late(지각) 또는 no_show(노쇼·결근)이어야 합니다.", "invalid_kind", 400)
        try:
            late_minutes = int(d.get("late_minutes") or 0)
        except (TypeError, ValueError):
            return err("지각 시간(분)이 올바르지 않습니다.", "invalid_minutes", 400)
        if kind == "late" and late_minutes < 0:
            return err("지각 시간(분)이 올바르지 않습니다.", "invalid_minutes", 400)
        comp = policy.calc_compensation(kind, b["total"], late_minutes)
        stamp = now()
        new_pay = "refunded" if comp["refund_rate"] == 100 else ("partial_refunded" if comp["refund_rate"] > 0 else b["payment_status"])
        x("""UPDATE bookings SET compensation_type=?, compensation_amount=compensation_amount+?, manager_late_minutes=?,
                 refund_amount=refund_amount+?, refund_rate=?, cancel_tier=?, payment_status=? WHERE id=?""",
          (kind, comp["refund_amount"], comp["late_minutes"], comp["refund_amount"], comp["refund_rate"],
           comp["key"], new_pay, bid))
        if comp["refund_amount"] > 0:
            x("UPDATE payments SET status=?, cancel_reason=? WHERE booking_id=?",
              ("refunded" if comp["refund_rate"] == 100 else "partial_refunded", f"{comp['label']} 보상", bid))
        cid_ = x("""INSERT INTO compensation_logs(booking_id,manager_id,kind,late_minutes,deduction_rate,refund_rate,
                 refund_amount,manager_deduction,replacement_required,note,created_by,created_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
               (bid, b["manager_id"], kind, comp["late_minutes"], comp["deduction_rate"], comp["refund_rate"],
                comp["refund_amount"], comp["manager_deduction"], 1 if comp["replacement_required"] else 0,
                (d.get("note") or comp["rule"]), u["id"], stamp))
        # 매니저 정산 자동 감액 / 노쇼 전액 몰수
        st = q1("SELECT * FROM settlements WHERE booking_id=? ORDER BY id DESC", (bid,))
        if st and comp["manager_deduction"] > 0:
            if comp["deduction_rate"] >= 100:
                x("UPDATE settlements SET net=0, status='rejected', incentive=0 WHERE id=?", (st["id"],))
            else:
                x("UPDATE settlements SET net=MAX(0, net-?), incentive=MAX(0, incentive-?) WHERE id=?",
                  (comp["manager_deduction"], money(comp["manager_deduction"] * 0.3), st["id"]))
        if b["manager_id"] and comp["deduction_rate"] >= 30:
            x("UPDATE manager_profiles SET penalty=COALESCE(penalty,0)+1 WHERE user_id=?", (b["manager_id"],))
        if comp["replacement_required"]:
            # 대체 매칭 우선: 매니저 배정 해제 + 긴급 구인 재노출
            x("UPDATE bookings SET manager_id=NULL, status='received', replacement_needed=1 WHERE id=?", (bid,))
            for m in q("SELECT id FROM users WHERE role='manager' AND status='active' AND id!=?", (b["manager_id"] or 0,)):
                notif(m["id"], "job", "대체 매칭 긴급 구인이 등록되었습니다.", f"{b['booking_date']} {b['depart_time']} · {b['from_addr']}")
        notif(b["guardian_id"], "compensation", f"{comp['label']} 보상 처리 안내",
              f"보호자 환불 {comp['refund_rate']}% ({comp['refund_amount']:,}원) · {comp['rule']} (체험용)")
        if b["manager_id"]:
            notif(b["manager_id"], "compensation", f"{comp['label']} 정산 감액 안내",
                  f"정산 {comp['deduction_rate']}% 감액 ({comp['manager_deduction']:,}원) · {comp['rule']}")
        record_alimtalk(b, f"comp_{kind}", f"{comp['label']} 보상", f"{comp['label']}으로 보호자 {comp['refund_rate']}% 환불이 처리되었습니다.")
        for a in q("SELECT id FROM users WHERE role='admin'"):
            notif(a["id"], "admin", f"{comp['label']} 보상 처리됨", f"예약 #{bid} · 환불 {comp['refund_amount']:,}원 · 감액 {comp['manager_deduction']:,}원")
        audit("update", "booking", bid, f"보상 처리: {comp['label']} · 지각 {comp['late_minutes']}분 · 환불 {comp['refund_amount']:,}원 · 감액 {comp['manager_deduction']:,}원")
        return ok(compensation=comp, log=rowdict(q1("SELECT * FROM compensation_logs WHERE id=?", (cid_,))),
                  booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (bid,))))

    @app.get("/api/admin/gigs")
    @login_required(["admin"])
    def admin_gigs():
        status = request.args.get("status", "all")
        matched = request.args.get("matched", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = "SELECT * FROM gigs WHERE 1=1"
        args = []
        if status != "all":
            sql += " AND status=?"
            args.append(status)
        if matched == "yes":
            sql += " AND manager_id IS NOT NULL"
        elif matched == "no":
            sql += " AND manager_id IS NULL"
        if kw:
            sql += " AND (code LIKE ? OR patient_name LIKE ? OR hospital LIKE ? OR address LIKE ?)"
            args += [f"%{kw}%"] * 4
        sql, args = date_filter(sql, args, "created_at", frm, to)
        sql += " ORDER BY id DESC"
        return ok(gigs=[gig_dict(g) for g in q(sql, args)])

    @app.get("/api/admin/gigs/<int:gid>")
    @login_required(["admin"])
    def admin_gig_detail(gid):
        g = q1("SELECT * FROM gigs WHERE id=?", (gid,))
        if not g:
            return err("구인을 찾을 수 없습니다.", "not_found", 404)
        return ok(gig=gig_dict(g), applicants=[manager_public(a["manager_id"]) for a in q("SELECT * FROM gig_applications WHERE gig_id=?", (gid,))])

    @app.get("/api/admin/posts")
    @login_required(["admin"])
    def admin_posts():
        cat = request.args.get("category", "all")
        sub = request.args.get("sub", "")
        typ = request.args.get("type", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = "SELECT * FROM posts WHERE 1=1"
        args = []
        if cat != "all":
            sql += " AND category=?"
            args.append(cat)
        if sub:
            sql += " AND sub_category=?"
            args.append(sub)
        if typ != "all":
            sql += " AND role=?"
            args.append(typ)
        if kw:
            sql += " AND (body LIKE ? OR title LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "created_at", frm, to)
        sql += " ORDER BY id DESC"
        out = []
        for p in q(sql, args):
            d = rowdict(p)
            d["comment_count"] = q1("SELECT COUNT(*) c FROM comments WHERE post_id=? AND deleted=0", (p["id"],))["c"]
            out.append(d)
        return ok(posts=out)

    @app.post("/api/admin/posts/<int:pid>/delete")
    @login_required(["admin"])
    def admin_post_delete(pid):
        x("UPDATE posts SET deleted=1 WHERE id=?", (pid,))
        return ok(deleted=True, message="관리자에의해 삭제된 게시물입니다.")

    @app.get("/api/admin/posts/<int:pid>")
    @login_required(["admin"])
    def admin_post_detail(pid):
        p = q1("SELECT * FROM posts WHERE id=?", (pid,))
        if not p:
            return err("게시글을 찾을 수 없습니다.", "not_found", 404)
        return ok(post=rowdict(p), comments=rows("SELECT * FROM comments WHERE post_id=? ORDER BY id", (pid,)))

    @app.post("/api/admin/comments/<int:cid>/delete")
    @login_required(["admin"])
    def admin_comment_delete(cid):
        x("UPDATE comments SET deleted=1 WHERE id=?", (cid,))
        return ok(deleted=True)

    @app.get("/api/admin/reviews")
    @login_required(["admin"])
    def admin_reviews():
        rating = request.args.get("rating", "all")
        typ = request.args.get("type", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = """SELECT r.*, u.name guardian_name, m.name manager_name,
                 CASE WHEN r.gig_id IS NULL THEN '병원동행' ELSE '간병구인' END type_label
                 FROM reviews r JOIN users u ON u.id=r.guardian_id JOIN users m ON m.id=r.manager_id WHERE 1=1"""
        args = []
        if rating != "all":
            sql += " AND r.rating=?"
            args.append(int(rating))
        if typ == "walk":
            sql += " AND r.gig_id IS NULL"
        elif typ == "care":
            sql += " AND r.gig_id IS NOT NULL"
        if kw:
            sql += " AND (r.body LIKE ? OR m.name LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "r.created_at", frm, to)
        sql += " ORDER BY r.id DESC"
        return ok(reviews=rows(sql, args))

    @app.post("/api/admin/reviews/<int:rid>/delete")
    @login_required(["admin"])
    def admin_review_delete(rid):
        r = q1("SELECT * FROM reviews WHERE id=?", (rid,))
        x("UPDATE reviews SET deleted=1 WHERE id=?", (rid,))
        if r:
            recalc_manager(r["manager_id"])
        return ok(deleted=True)

    @app.get("/api/admin/payments")
    @login_required(["admin"])
    def admin_payments():
        status = request.args.get("status", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = """SELECT p.*, u.name member_name, u.phone, m.name manager_name FROM payments p
                 LEFT JOIN users u ON u.id=p.user_id LEFT JOIN users m ON m.id=p.manager_id WHERE 1=1"""
        args = []
        if status != "all":
            sql += " AND p.status=?"
            args.append(status)
        if kw:
            sql += " AND (u.name LIKE ? OR u.phone LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "p.created_at", frm, to)
        sql += " ORDER BY p.id DESC"
        ps = rows(sql, args)
        summary = {"count": len(ps), "paid": sum(p["amount"] for p in ps if p["status"] == "paid"),
                   "cancelled": sum(p["amount"] for p in ps if p["status"] != "paid")}
        return ok(payments=ps, summary=summary)

    @app.get("/api/admin/payments/<int:pid>")
    @login_required(["admin"])
    def admin_payment_detail(pid):
        p = q1("SELECT * FROM payments WHERE id=?", (pid,))
        if not p:
            return err("결제를 찾을 수 없습니다.", "not_found", 404)
        return ok(payment=rowdict(p), booking=booking_dict(q1("SELECT * FROM bookings WHERE id=?", (p["booking_id"],))) if p["booking_id"] else None)

    @app.post("/api/admin/payments/<int:pid>/cancel")
    @login_required(["admin"])
    def admin_payment_cancel(pid):
        p = q1("SELECT * FROM payments WHERE id=?", (pid,))
        if not p:
            return err("결제를 찾을 수 없습니다.", "not_found", 404)
        d = body()
        x("UPDATE payments SET status='cancelled', cancel_reason=? WHERE id=?",
          (f"{d.get('reason','관리자 취소')} {d.get('memo','')}".strip(), pid))
        if p["booking_id"]:
            x("UPDATE bookings SET payment_status='refunded' WHERE id=?", (p["booking_id"],))
            notif(q1("SELECT guardian_id FROM bookings WHERE id=?", (p["booking_id"],))["guardian_id"],
                  "refund", "결제가 취소되었습니다.", d.get("reason") or "관리자 취소")
        return ok(cancelled=True)

    @app.get("/api/admin/settlements")
    @login_required(["admin"])
    def admin_settlements():
        status = request.args.get("status", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = """SELECT s.*, u.name manager_name, u.phone, p.activity_name, b.code FROM settlements s
                 JOIN users u ON u.id=s.manager_id LEFT JOIN manager_profiles p ON p.user_id=u.id
                 LEFT JOIN bookings b ON b.id=s.booking_id WHERE 1=1"""
        args = []
        if status != "all":
            sql += " AND s.status=?"
            args.append(status)
        if kw:
            sql += " AND (u.name LIKE ? OR u.phone LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "s.created_at", frm, to)
        sql += " ORDER BY s.id DESC"
        ss = rows(sql, args)
        for s in ss:
            s["status_label"] = {"pending": "정산 예정", "approved": "정산 요청", "paid": "정산 완료"}.get(s["status"], s["status"])
        summary = {"pending": sum(s["net"] for s in ss if s["status"] == "pending"),
                   "approved": sum(s["net"] for s in ss if s["status"] == "approved"),
                   "paid": sum(s["net"] for s in ss if s["status"] == "paid"),
                   "fee": sum(s["fee"] for s in ss)}
        return ok(settlements=ss, summary=summary)

    @app.post("/api/admin/settlements/approve")
    @login_required(["admin"])
    def admin_settle_approve():
        ids = body().get("ids") or []
        if not ids:
            return err("정산 승인할 항목을 선택해주세요.")
        done = 0
        for sid in ids:
            s = q1("SELECT * FROM settlements WHERE id=?", (sid,))
            if not s or s["status"] == "paid":
                continue
            x("UPDATE settlements SET status='paid', approved_at=? WHERE id=?", (now(), sid))
            notif(s["manager_id"], "settlement", "정산이 완료되었습니다.", f"{s['net']:,}원이 지급 처리되었습니다.")
            done += 1
        return ok(approved=done)

    @app.get("/api/admin/incentives")
    @login_required(["admin"])
    def admin_incentives():
        status = request.args.get("status", "all")
        kw = (request.args.get("q") or "").strip()
        sql = """SELECT s.*, u.name manager_name, p.grade, p.activity_name FROM settlements s
                 JOIN users u ON u.id=s.manager_id JOIN manager_profiles p ON p.user_id=u.id
                 WHERE s.incentive>0"""
        args = []
        if kw:
            sql += " AND (u.name LIKE ? OR p.activity_name LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        if status == "pending":
            sql += " AND s.status='pending'"
        elif status == "paid":
            sql += " AND s.status!='pending'"
        sql += " ORDER BY s.id DESC"
        return ok(incentives=rows(sql, args),
                  rates={"pro": setting_int("incentive_pro", 3), "best": setting_int("incentive_best", 5)})

    @app.post("/api/admin/incentives/approve")
    @login_required(["admin"])
    def admin_incentive_approve():
        ids = body().get("ids") or []
        n = 0
        for sid in ids:
            s = q1("SELECT * FROM settlements WHERE id=?", (sid,))
            if not s or s["incentive"] <= 0:
                continue
            x("UPDATE settlements SET status='approved', approved_at=? WHERE id=?", (now(), sid))
            notif(s["manager_id"], "incentive", "인센티브가 지급되었습니다.", f"{s['incentive']:,}원")
            n += 1
        return ok(approved=n)

    @app.get("/api/admin/reports")
    @login_required(["admin"])
    def admin_reports():
        typ = request.args.get("type", "all")
        kw = (request.args.get("q") or "").strip()
        frm, to = request.args.get("from"), request.args.get("to")
        sql = """SELECT r.*, u.name reporter_name FROM reports r LEFT JOIN users u ON u.id=r.reporter_id WHERE 1=1"""
        args = []
        if typ != "all":
            sql += " AND r.target_type=?"
            args.append(typ)
        if kw:
            sql += " AND (u.name LIKE ? OR r.reason LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql, args = date_filter(sql, args, "r.created_at", frm, to)
        sql += " ORDER BY r.id DESC"
        rs = rows(sql, args)
        for r in rs:
            r["type_label"] = {"post": "커뮤니티신고", "comment": "댓글신고", "review": "리뷰신고",
                               "return_error": "귀가오류", "hide_job": "구인숨김"}.get(r["target_type"], r["target_type"])
        return ok(reports=rs, counts={"today": sum(1 for r in rs if r["created_at"][:10] == today().isoformat())})

    @app.post("/api/admin/reports/<int:rid>/resolve")
    @login_required(["admin"])
    def admin_report_resolve(rid):
        x("UPDATE reports SET status=? WHERE id=?", (body().get("status") or "done", rid))
        return ok(resolved=True)

    # --- notices / faqs / terms CRUD ---
    @app.get("/api/admin/notices")
    @login_required(["admin"])
    def admin_notices():
        return ok(notices=rows("SELECT * FROM notices ORDER BY id DESC"))

    @app.post("/api/admin/notices")
    @login_required(["admin"])
    def admin_notice_save():
        d = body()
        if not d.get("title"):
            return err("제목을 입력해주세요.")
        if d.get("id"):
            x("UPDATE notices SET title=?, body=?, visible=?, attachment=? WHERE id=?",
              (d["title"], d.get("body") or "", 1 if d.get("visible", True) else 0, d.get("attachment") or "", d["id"]))
            nid = d["id"]
        else:
            nid = x("INSERT INTO notices(title,body,visible,views,attachment,created_at) VALUES(?,?,?,0,?,?)",
                    (d["title"], d.get("body") or "", 1 if d.get("visible", True) else 0, d.get("attachment") or "", now()))
        return ok(notice=rowdict(q1("SELECT * FROM notices WHERE id=?", (nid,))))

    @app.get("/api/admin/faqs")
    @login_required(["admin"])
    def admin_faqs():
        return ok(faqs=rows("SELECT * FROM faqs ORDER BY id DESC"))

    @app.post("/api/admin/faqs")
    @login_required(["admin"])
    def admin_faq_save():
        d = body()
        if not d.get("question"):
            return err("질문을 입력해주세요.")
        if d.get("id"):
            x("UPDATE faqs SET question=?, answer=?, visible=? WHERE id=?",
              (d["question"], d.get("answer") or "", 1 if d.get("visible", True) else 0, d["id"]))
            fid = d["id"]
        else:
            fid = x("INSERT INTO faqs(question,answer,visible,created_at) VALUES(?,?,?,?)",
                    (d["question"], d.get("answer") or "", 1 if d.get("visible", True) else 0, now()))
        return ok(faq=rowdict(q1("SELECT * FROM faqs WHERE id=?", (fid,))))

    @app.get("/api/admin/terms")
    @login_required(["admin"])
    def admin_terms():
        return ok(terms=rows("SELECT * FROM terms ORDER BY id DESC"))

    @app.post("/api/admin/terms")
    @login_required(["admin"])
    def admin_term_save():
        d = body()
        if not d.get("title"):
            return err("제목을 입력해주세요.")
        if d.get("id"):
            cur = q1("SELECT version FROM terms WHERE id=?", (d["id"],))
            try:
                ver = "%.1f" % (float(cur["version"]) + 0.1)
            except Exception:
                ver = "1.1"
            x("UPDATE terms SET type=?, title=?, body=?, visible=?, version=? WHERE id=?",
              (d.get("type") or "서비스이용약관", d["title"], d.get("body") or "",
               1 if d.get("visible", True) else 0, ver, d["id"]))
            tid = d["id"]
        else:
            tid = x("INSERT INTO terms(type,title,body,version,visible,created_at) VALUES(?,?,?,?,?,?)",
                    (d.get("type") or "서비스이용약관", d["title"], d.get("body") or "", "1.0",
                     1 if d.get("visible", True) else 0, now()))
        return ok(term=rowdict(q1("SELECT * FROM terms WHERE id=?", (tid,))))

    # --- messenger ---
    @app.get("/api/admin/messenger")
    @login_required(["admin"])
    def admin_messenger():
        rs = q("""SELECT c.*, g.name guardian_name, m.name manager_name FROM chats c
                  LEFT JOIN users g ON g.id=c.guardian_id LEFT JOIN users m ON m.id=c.manager_id
                  ORDER BY c.updated_at DESC""")
        out = []
        for c in rs:
            last = q1("SELECT * FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 1", (c["id"],))
            out.append({"id": c["id"], "is_support": bool(c["is_support"]),
                        "name": "보호자 운영팀" if c["is_support"] else (c["guardian_name"] or "") + " · " + (c["manager_name"] or ""),
                        "guardian_name": c["guardian_name"], "manager_name": c["manager_name"],
                        "last_message": last["body"] if last else "", "last_at": c["updated_at"],
                        "unread": q1("SELECT COUNT(*) n FROM messages WHERE chat_id=? AND is_read=0 AND sender_role!='admin'", (c["id"],))["n"]})
        return ok(chats=out)

    @app.get("/api/admin/messenger/<int:cid>")
    @login_required(["admin"])
    def admin_messenger_chat(cid):
        c = q1("SELECT * FROM chats WHERE id=?", (cid,))
        if not c:
            return err("채팅방을 찾을 수 없습니다.", "not_found", 404)
        x("UPDATE messages SET is_read=1 WHERE chat_id=? AND sender_role!='admin'", (cid,))
        return ok(messages=rows("SELECT * FROM messages WHERE chat_id=? ORDER BY id", (cid,)), chat=rowdict(c))

    @app.post("/api/admin/messenger/<int:cid>")
    @login_required(["admin"])
    def admin_messenger_send(cid):
        u = current_user()
        text = (body().get("body") or "").strip()
        if not text:
            return err("메시지를 입력해주세요.")
        msg = post_message(cid, u["id"], "admin", text)
        c = q1("SELECT * FROM chats WHERE id=?", (cid,))
        for target in (c["guardian_id"], c["manager_id"]):
            if target:
                notif(target, "chat", "보호자 운영팀에서 메시지가 도착했습니다.", text[:40])
        return ok(message=rowdict(msg))

    # --- admin accounts ---
    @app.get("/api/admin/accounts")
    @login_required(["admin"])
    def admin_accounts():
        typ = request.args.get("type", "all")
        status = request.args.get("status", "all")
        kw = (request.args.get("q") or "").strip()
        sql = "SELECT id,name,email,phone,role,status,created_at FROM users WHERE role='admin'"
        args = []
        if status != "all":
            sql += " AND status=?"
            args.append(status)
        if kw:
            sql += " AND (name LIKE ? OR email LIKE ?)"
            args += [f"%{kw}%", f"%{kw}%"]
        sql += " ORDER BY id"
        return ok(accounts=rows(sql, args))

    @app.post("/api/admin/accounts")
    @login_required(["admin"])
    def admin_account_save():
        d = body()
        if d.get("id"):
            fields, args = [], []
            for k in ("name", "email", "status"):
                if k in d:
                    fields.append(f"{k}=?")
                    args.append(d[k])
            if d.get("password"):
                fields.append("password=?")
                args.append(generate_password_hash(d["password"]))
            if fields:
                args.append(d["id"])
                x(f"UPDATE users SET {', '.join(fields)} WHERE id=? AND role='admin'", args)
            return ok(account=rowdict(q1("SELECT id,name,email,status FROM users WHERE id=?", (d["id"],))))
        if not d.get("name") or not d.get("email") or not d.get("password"):
            return err("이름, 아이디, 비밀번호를 입력해주세요.")
        if q1("SELECT 1 FROM users WHERE email=?", (d["email"],)):
            return err("이미 사용 중인 아이디입니다.")
        uid = x("INSERT INTO users(role,account_type,name,phone,password,email,status,created_at) VALUES('admin','admin',?,?,?,?,?,?)",
                (d["name"], phone_norm(d.get("phone") or ""), generate_password_hash(d["password"]), d["email"],
                 d.get("status") or "active", now()))
        return ok(account=rowdict(q1("SELECT id,name,email,status FROM users WHERE id=?", (uid,))))

    @app.post("/api/admin/accounts/<int:uid>/reset-password")
    @login_required(["admin"])
    def admin_account_reset(uid):
        temp = "temp%d" % random.randint(1000, 9999)
        x("UPDATE users SET password=? WHERE id=? AND role='admin'", (generate_password_hash(temp), uid))
        return ok(temp_password=temp)

    # --- admin notifications ---
    @app.get("/api/admin/notifications")
    @login_required(["admin"])
    def admin_notifications():
        u = current_user()
        return ok(notifications=rows("SELECT * FROM notifications WHERE user_id=? ORDER BY is_read ASC, id DESC LIMIT 60", (u["id"],)))

    # --- admin live tracking ---
    @app.get("/api/admin/live/<int:bid>")
    @login_required(["admin"])
    def admin_live(bid):
        b = q1("SELECT * FROM bookings WHERE id=?", (bid,))
        if not b:
            return err("예약을 찾을 수 없습니다.", "not_found", 404)
        pat = q1("SELECT * FROM patients WHERE id=?", (b["patient_id"],)) if b["patient_id"] else None
        age = age_seconds(b["manager_loc_at"])
        stale = policy.location_staleness(age)
        stale["updated_at"] = b["manager_loc_at"]
        audit("view", "location", bid, "관리자 실시간 동행 조회")
        return ok(booking=booking_dict(b), manager=manager_public(b["manager_id"]) if b["manager_id"] else None,
                  manager_location={"lat": b["manager_lat"] or 37.4801, "lng": b["manager_lng"] or 126.9520,
                                    "updated_at": b["manager_loc_at"], "stale": stale["stale"], "stale_level": stale["level"],
                                    "stale_label": stale["label"], "warning": stale["warning"], "age_seconds": stale.get("age_seconds"),
                                    "is_demo": True},
                  location_status=stale,
                  patient_location={"lat": pat["lat"] if pat else 37.4784, "lng": pat["lng"] if pat else 126.9516, "address": pat["address"] if pat else ""},
                  progress=[{"label": "픽업완료", "at": b["pickup_at"]}, {"label": "병원도착", "at": b["arrive_at"]}, {"label": "귀가완료", "at": b["return_at"]}],
                  timeline=timeline_for_booking(b), checkin=checkin_summary(b))

    # ---------- admin: 감사로그 / 보관·파기 ----------
    @app.get("/api/admin/audit-logs")
    @login_required(["admin"])
    def admin_audit_logs_v2():
        frm, to = request.args.get("from"), request.args.get("to")
        actor_role = request.args.get("actor_role", "all")
        action = request.args.get("action", "all")
        resource_type = request.args.get("resource_type", "all")
        kw = (request.args.get("q") or "").strip()
        try:
            limit = min(500, max(1, int(request.args.get("limit") or 100)))
            offset = max(0, int(request.args.get("offset") or 0))
        except ValueError:
            limit, offset = 100, 0
        sql = "SELECT * FROM audit_logs WHERE 1=1"
        args = []
        if actor_role != "all":
            sql += " AND actor_role=?"
            args.append(actor_role)
        if action != "all":
            sql += " AND action=?"
            args.append(action)
        if resource_type != "all":
            sql += " AND resource_type=?"
            args.append(resource_type)
        if kw:
            sql += " AND (actor_name LIKE ? OR detail LIKE ? OR resource_id LIKE ?)"
            args += [f"%{kw}%"] * 3
        if frm:
            sql += " AND substr(created_at,1,10)>=?"
            args.append(frm)
        if to:
            sql += " AND substr(created_at,1,10)<=?"
            args.append(to)
        total = q1("SELECT COUNT(*) c FROM " + "(" + sql + ")", args)["c"]
        logs = rows(sql + " ORDER BY id DESC LIMIT ? OFFSET ?", args + [limit, offset])
        for lg in logs:
            lg["action_label"] = {"view": "조회", "create": "생성", "update": "수정", "delete": "삭제", "login": "로그인",
                                  "denied": "접근 차단", "purge": "파기", "export": "내보내기"}.get(lg["action"], lg["action"])
        facets = {
            "actions": [r["action"] for r in q("SELECT DISTINCT action FROM audit_logs ORDER BY action")],
            "resource_types": [r["resource_type"] for r in q("SELECT DISTINCT resource_type FROM audit_logs ORDER BY resource_type")],
            "actor_roles": [r["actor_role"] for r in q("SELECT DISTINCT actor_role FROM audit_logs ORDER BY actor_role")],
        }
        return ok(logs=logs, total=total, limit=limit, offset=offset, facets=facets)

    @app.get("/api/admin/retention")
    @login_required(["admin"])
    def admin_retention_v2():
        counts = {
            "location": q1("SELECT COUNT(*) c FROM bookings WHERE manager_loc_at IS NOT NULL")["c"],
            "care_reports": q1("SELECT COUNT(*) c FROM care_reports WHERE deleted=0")["c"],
            "report_photos": q1("SELECT COUNT(*) c FROM report_photos")["c"],
            "sos": q1("SELECT COUNT(*) c FROM sos_events")["c"],
            "alimtalk": q1("SELECT COUNT(*) c FROM alimtalk_logs")["c"],
            "notifications": q1("SELECT COUNT(*) c FROM notifications")["c"],
            "searches": q1("SELECT COUNT(*) c FROM searches")["c"],
            "audit_logs": q1("SELECT COUNT(*) c FROM audit_logs")["c"],
        }
        last = q1("SELECT * FROM retention_runs ORDER BY id DESC LIMIT 1")
        return ok(policy=policy.RETENTION_POLICY, immediate=policy.RETENTION_IMMEDIATE, counts=counts,
                  last_run=rowdict(last) if last else None,
                  demo_notice="체험용 — 로컬 SQLite와 uploads 폴더에만 저장된 데이터를 대상으로 파기합니다.")

    @app.post("/api/admin/retention/purge")
    @login_required(["admin"])
    def admin_retention_purge_v2():
        d = body()
        dry_run = bool(d.get("dry_run"))
        now_dt = dt.datetime.now()
        result = {}
        cut = lambda days: (now_dt - dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        days = {r["key"]: r["retention_days"] for r in policy.RETENTION_POLICY}
        # 1) 위치정보
        c_loc = q1("SELECT COUNT(*) c FROM bookings WHERE manager_loc_at IS NOT NULL AND manager_loc_at < ?", (cut(days["location"]),))["c"]
        if not dry_run:
            x("UPDATE bookings SET manager_lat=NULL, manager_lng=NULL, manager_loc_at=NULL, manager_loc_source=NULL WHERE manager_loc_at IS NOT NULL AND manager_loc_at < ?", (cut(days["location"]),))
        result["location"] = c_loc
        # 2) 리포트·사진 (파일 포함)
        old_reps = q("SELECT * FROM care_reports WHERE updated_at < ? OR created_at < ?", (cut(days["care_reports"]), cut(days["care_reports"])))
        old_photos = q("SELECT * FROM report_photos WHERE created_at < ?", (cut(days["report_photos"]),))
        photo_ids = {p["id"] for p in old_photos}
        for rp in old_reps:
            for p in q("SELECT id FROM report_photos WHERE report_id=?", (rp["id"],)):
                photo_ids.add(p["id"])
        result["care_reports"] = len(old_reps)
        result["report_photos"] = len(photo_ids)
        if not dry_run:
            for pid in photo_ids:
                p = q1("SELECT * FROM report_photos WHERE id=?", (pid,))
                if p:
                    path = _photo_abs(p)
                    if os.path.exists(path):
                        try:
                            os.remove(path)
                        except OSError:
                            pass
            with tx() as conn:
                for pid in photo_ids:
                    conn.execute("DELETE FROM report_photos WHERE id=?", (pid,))
                for rp in old_reps:
                    conn.execute("DELETE FROM report_photos WHERE report_id=?", (rp["id"],))
                    conn.execute("DELETE FROM care_reports WHERE id=?", (rp["id"],))
        # 3) SOS
        result["sos"] = q1("SELECT COUNT(*) c FROM sos_events WHERE created_at < ?", (cut(days["sos"]),))["c"]
        if not dry_run:
            x("DELETE FROM sos_dispatches WHERE sos_id IN (SELECT id FROM sos_events WHERE created_at < ?)", (cut(days["sos"]),))
            x("DELETE FROM sos_events WHERE created_at < ?", (cut(days["sos"]),))
        # 4) 알림톡 / 앱 알림 / 검색어 / 감사로그
        for key, table in (("alimtalk", "alimtalk_logs"), ("notifications", "notifications"),
                           ("searches", "searches"), ("audit_logs", "audit_logs")):
            result[key] = q1(f"SELECT COUNT(*) c FROM {table} WHERE created_at < ?", (cut(days[key]),))["c"]
            if not dry_run:
                x(f"DELETE FROM {table} WHERE created_at < ?", (cut(days[key]),))
        if not dry_run:
            x("INSERT INTO retention_runs(run_by,run_at,result_json) VALUES(?,?,?)", (current_user()["id"], now(), json.dumps(result, ensure_ascii=False)))
            audit("purge", "retention", None, f"보관기간 경과 데이터 파기(체험용): {result}")
        return ok(dry_run=dry_run, purged=result, policy=policy.RETENTION_POLICY,
                  demo_notice="보관기간이 지난 데이터만 실제 삭제합니다.")

    @app.errorhandler(404)
    def not_found(e):
        if request.path.startswith("/api/"):
            return err("요청한 리소스를 찾을 수 없습니다.", "not_found", 404)
        return redirect("/")

    @app.errorhandler(405)
    def bad_method(e):
        if request.path.startswith("/api/"):
            return err("허용되지 않은 메서드입니다.", "method_not_allowed", 405)
        return redirect("/")


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
