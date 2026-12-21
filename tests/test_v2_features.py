# -*- coding: utf-8 -*-
"""protector v2 고도화 10대 항목 검증 테스트 — pytest -q"""
import os
import io
import sys
import json
import time
import sqlite3
import datetime as dt
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app  # noqa: E402
import policy  # noqa: E402

GUARDIAN = ("010-1234-1234", "1234")
G1 = ("guardian", "010-1234-1234", "1234")   # 홍길동 (user id 1)
M1 = ("manager", "010-2222-3333", "1234")    # 윤지영 (user id 2)
M2 = ("manager", "010-3333-4444", "1234")    # 김미희 (user id 3)
M3 = ("manager", "010-4444-5555", "1234")    # 오미자 (user id 4)
M4 = ("manager", "010-5555-6666", "1234")    # 김수원 (user id 5)
ADMIN = ("admin", "admin", "admin123")

# 유효한 1x1 PNG (매직 바이트 검증용)
PNG_1PX = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
           b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82")
JPG_FAKE = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


@pytest.fixture()
def env(tmp_path):
    db = tmp_path / "test.db"
    uploads = tmp_path / "uploads"
    application = create_app(db_path=str(db), seed=True, upload_dir=str(uploads))
    application.config.update(TESTING=True)
    return {"app": application, "db": str(db), "uploads": str(uploads)}


@pytest.fixture()
def app(env):
    return env["app"]


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, who=G1):
    portal, ident, pw = who
    r = client.post("/api/auth/login", json={"portal": portal, "phone": ident, "password": pw})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def new_client(app, who):
    c = app.test_client()
    login(c, who)
    return c


def dbinfo(env):
    conn = sqlite3.connect(env["db"])
    conn.row_factory = sqlite3.Row
    return conn


def make_booking(client, days=20, depart="10:00", hours=3, dist=7.1, **extra):
    payload = {"booking_date": (dt.date.today() + dt.timedelta(days=days)).isoformat(), "depart_time": depart,
               "care_hours": hours, "treat_time": "11:00", "from_addr": "서울 강남구 언주로 211",
               "to_addr": "서울 강남구 일원로 81", "home_addr": "서울 강남구 대치동 123-12",
               "distance_km": dist, "wheelchair": "없음", "request_note": "테스트"}
    payload.update(extra)
    r = client.post("/api/bookings", json=payload)
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def signup_guardian(app, phone="010-9999-0001"):
    c = app.test_client()
    r = c.post("/api/auth/signup", json={"portal": "guardian", "name": "김보호", "phone": phone, "password": "abc1234",
                                          "account_type": "guardian", "guardian_name": "김보호",
                                          "guardian_phone": "010-9999-0002", "required_terms": True})
    assert r.status_code == 200, r.get_data(as_text=True)
    return c


# ===================================================================== 1. 데모 vs 실제 구분

def test_01_meta_demo_flags(client):
    r = client.get("/api/meta")
    assert r.status_code == 200
    d = r.get_json()
    assert d["demo_mode"] is True
    assert d["badge_text"] == "체험용"
    assert "실제" in d["demo_notice"] or "체험용" in d["demo_notice"]
    for key in ("payment", "identity_verification", "location", "accounts", "sos", "alimtalk"):
        assert d["features"][key]["demo"] is True
        assert "체험용" in d["features"][key]["label"]
    assert d["features"]["sos"]["external_dispatch"] is False
    assert [x["key"] for x in d["pricing_lines"]] == ["base_fare", "time_fee", "distance_fee", "extra_fee", "discount", "total"]


def test_02_verify_login_booking_marked_demo(client):
    r = client.post("/api/auth/verify", json={"method": "phone", "phone": "010-1234-1234"})
    assert r.status_code == 200 and r.get_json()["demo"] is True
    assert "모의" in r.get_json()["demo_notice"]

    data = login(client)
    assert data["demo"] is True and "체험용" in data["demo_notice"]

    res = make_booking(client)
    assert res["demo"] is True
    assert "모의 결제" in res["demo_notice"] or "체험용" in res["demo_notice"]
    assert res["booking"]["quote"] is not None
    assert res["booking"]["quote"]["is_demo"] is True


# ===================================================================== 2. SOS · 위치 안정성

def test_10_sos_create_dispatch_ack_and_permission(env, app, client):
    login(client)
    r = client.post("/api/sos", json={"booking_id": 2, "message": "어머니가 쓰러지셨어요", "lat": 37.48, "lng": 126.95})
    assert r.status_code == 200, r.get_data(as_text=True)
    d = r.get_json()
    sos = d["sos"]
    assert sos["status"] == "sending" and sos["status_label"] == "전송 중"
    assert sos["can_cancel"] is True and sos["cancel_seconds_left"] > 0
    roles = {rc["role"] for rc in d["recipients"]}
    assert "admin" in roles and "manager" in roles and "emergency" in roles
    assert len(sos["dispatches"]) == len(d["recipients"])
    assert all(dp["status"] == "sending" for dp in sos["dispatches"])
    sid = sos["id"]

    # 무관한 사용자(다른 보호자)는 열람 불가
    other = signup_guardian(app, "010-9999-0011")
    assert other.get(f"/api/sos/{sid}").status_code == 403
    assert other.post(f"/api/sos/{sid}/ack").status_code == 403

    # 관리자 관제에서 목록 확인 + 수신 확인
    admin = new_client(app, ADMIN)
    lst = admin.get("/api/sos").get_json()["events"]
    assert any(e["id"] == sid for e in lst)
    ack = admin.post(f"/api/sos/{sid}/ack")
    assert ack.status_code == 200
    acked = ack.get_json()["sos"]
    assert acked["status"] == "acknowledged" and acked["status_label"] == "수신 확인"
    assert acked["ack_at"] and acked["ack_by_name"]
    # 수신 확인 후에는 취소 불가
    c = client.post(f"/api/sos/{sid}/cancel")
    assert c.status_code == 409 and c.get_json()["code"] == "already_acknowledged"

    # 보호자에게 수신 확인 알림이 감
    notes = client.get("/api/notifications").get_json()["notifications"]
    assert any("수신 확인" in n["title"] for n in notes)


def test_11_sos_cancel_within_grace_and_window_closed(env, app, client):
    login(client)
    d = client.post("/api/sos", json={"booking_id": 2}).get_json()
    sid = d["sos"]["id"]
    c = client.post(f"/api/sos/{sid}/cancel", json={})
    assert c.status_code == 200
    s = c.get_json()["sos"]
    assert s["status"] == "cancelled" and s["status_label"] == "오발송 취소"
    assert s["cancelled_at"] and s["can_cancel"] is False
    assert all(dp["status"] == "cancelled" for dp in s["dispatches"])

    # 유예 시간 경과 후 취소 시도 → 차단
    d2 = client.post("/api/sos", json={"booking_id": 2}).get_json()
    sid2 = d2["sos"]["id"]
    conn = dbinfo(env)
    past = (dt.datetime.now() - dt.timedelta(seconds=30)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE sos_events SET cancel_deadline=? WHERE id=?", (past, sid2))
    conn.commit(); conn.close()
    r = client.post(f"/api/sos/{sid2}/cancel", json={})
    assert r.status_code == 409 and r.get_json()["code"] == "cancel_window_closed"
    assert "10초" in r.get_json()["message"]


def test_12_sos_failure_and_retry_flow(env, app, client):
    login(client)
    d = client.post("/api/sos", json={"booking_id": 2, "simulate_fail": True}).get_json()
    s = d["sos"]
    sid = s["id"]
    assert s["status"] == "failed" and s["status_label"] == "전송 실패"
    assert s["retry_available"] is True and s["retry_count"] == 0
    assert "재시도" in s["fail_reason"]
    assert all(dp["status"] == "failed" for dp in s["dispatches"])
    # 실패 상태에서는 수신 확인 불가
    admin = new_client(app, ADMIN)
    ack = admin.post(f"/api/sos/{sid}/ack")
    assert ack.status_code == 400 and ack.get_json()["code"] == "failed"

    # 재시도(여전히 장애) → 여전히 실패, 재시도 횟수 증가
    r1 = client.post(f"/api/sos/{sid}/retry", json={"simulate_fail": True})
    assert r1.status_code == 200 and r1.get_json()["resent"] is False
    assert r1.get_json()["retry_count"] == 1 and r1.get_json()["sos"]["status"] == "failed"

    # 재시도(정상 복구) → 전송 중으로 전환 후 수신 확인 가능
    r2 = client.post(f"/api/sos/{sid}/retry", json={})
    assert r2.status_code == 200 and r2.get_json()["resent"] is True
    assert r2.get_json()["sos"]["status"] == "sending" and r2.get_json()["retry_count"] == 2
    ack2 = admin.post(f"/api/sos/{sid}/ack")
    assert ack2.status_code == 200 and ack2.get_json()["sos"]["status"] == "acknowledged"


def test_13_sos_meta_policy(client):
    login(client)
    d = client.get("/api/sos/meta").get_json()
    assert d["cancel_grace_seconds"] == 10
    assert len(d["recipients"]) >= 4 and any("119" in p for p in d["procedure"])
    assert "sending" in d["status_labels"] and "failed" in d["status_labels"]


def test_14_location_staleness_levels_and_permissions(env, app, client):
    login(client)
    r = client.get("/api/live/2")
    assert r.status_code == 200
    fresh = r.get_json()
    assert fresh["location_status"]["level"] == "ok" and fresh["location_status"]["stale"] is False
    assert fresh["location_status"]["updated_at"]
    assert len(fresh["progress"]) == 3 and len(fresh["timeline"]) == 5

    conn = dbinfo(env)
    t3 = (dt.datetime.now() - dt.timedelta(minutes=3)).strftime("%Y-%m-%d %H:%M:%S")
    t6 = (dt.datetime.now() - dt.timedelta(minutes=6)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE bookings SET manager_loc_at=? WHERE id=2", (t3,)); conn.commit()
    d3 = client.get("/api/live/2").get_json()
    assert d3["location_status"]["level"] == "delay" and d3["location_status"]["stale"] is True
    assert "연결 지연" in d3["location_status"]["warning"]
    assert "연결 지연" in d3["manager_location"]["stale_label"]
    assert d3["manager_location"]["age_seconds"] >= 180

    conn.execute("UPDATE bookings SET manager_loc_at=? WHERE id=2", (t6,)); conn.commit()
    conn.close()
    d6 = client.get("/api/live/2").get_json()
    assert d6["location_status"]["level"] == "old" and "오래된 위치" in d6["location_status"]["warning"]

    # 매니저가 위치를 보내면 최신으로 갱신
    m2 = new_client(app, M2)
    up = m2.post("/api/manager/bookings/2/location", json={"lat": 37.49, "lng": 127.06})
    assert up.status_code == 200 and up.get_json()["staleness"]["level"] == "ok"
    assert client.get("/api/live/2").get_json()["location_status"]["level"] == "ok"

    # 무관한 사용자 차단
    other = signup_guardian(app, "010-9999-0012")
    assert other.get("/api/live/2").status_code == 403
    m4 = new_client(app, M4)  # b2 담당 아님
    assert m4.get("/api/live/2").status_code == 403


# ===================================================================== 3. RBAC · 감사로그 · 파기

def test_20_rbac_guardian_and_manager_blocks(env, app, client):
    login(client)
    other = signup_guardian(app, "010-9999-0020")
    # 무관한 보호자: 타인 예약/위치/지원자/리뷰/취소/재예약 모두 차단
    for url in ("/api/bookings/1", "/api/live/2", "/api/bookings/1/applicants", "/api/bookings/3/report",
                "/api/bookings/3/cancel-preview", "/api/bookings/3/rebook", "/api/gigs/1"):
        assert other.get(url).status_code in (403, 404), url
    assert other.get("/api/bookings/1").status_code == 403
    assert other.get("/api/live/2").status_code == 403
    assert other.get("/api/bookings/3/report").status_code == 403
    assert other.get("/api/gigs/1").status_code == 403
    assert other.post("/api/bookings/1/cancel", json={"reason": "x"}).status_code == 404
    assert other.post("/api/bookings/1/review", json={"rating": 5}).status_code == 404
    assert other.get("/api/bookings/99999").status_code == 404

    # 무관한 매니저(m4: 어떤 예약에도 지원/배정되지 않음)
    m4 = new_client(app, M4)
    assert m4.get("/api/bookings/1").status_code == 403
    assert m4.get("/api/live/1").status_code == 403
    assert m4.post("/api/manager/bookings/1/status", json={"status": "pickup"}).status_code == 403
    assert m4.post("/api/manager/bookings/1/checkin", json={"code": "4821"}).status_code == 403
    assert m4.post("/api/manager/bookings/3/report", json={"summary": "x"}).status_code == 403
    assert m4.get("/api/manager/jobs/walk/1").status_code == 403   # 이미 매칭된 타인 예약
    assert m4.get("/api/gigs/2").status_code == 403                 # 확정된 타인 구인
    # 관리자 API는 보호자/매니저 차단
    admin_urls = ("/api/admin/audit-logs", "/api/admin/retention", "/api/admin/summary")
    for url in admin_urls:
        assert client.get(url).status_code == 401, url
        assert m4.get(url).status_code == 401, url


def test_21_audit_log_records_and_admin_view(env, app, client):
    login(client)
    client.get("/api/bookings/1")           # view
    client.post("/api/bookings/2/cancel", json={"reason": "감사로그 테스트"})   # update
    client.get("/api/patients")              # view patients
    conn = dbinfo(env)
    rows = conn.execute("SELECT * FROM audit_logs").fetchall()
    conn.close()
    assert any(r["action"] == "view" and r["resource_type"] == "booking" and r["resource_id"] == "1" and r["actor_role"] == "guardian" for r in rows)
    assert any(r["action"] == "update" and r["resource_type"] == "booking" and r["resource_id"] == "2" and "취소" in (r["detail"] or "") for r in rows)

    admin = new_client(app, ADMIN)
    r = admin.get("/api/admin/audit-logs?action=view&resource_type=booking")
    assert r.status_code == 200
    d = r.get_json()
    assert d["total"] >= 1 and all(l["action"] == "view" and l["resource_type"] == "booking" for l in d["logs"])
    assert "view" in d["facets"]["actions"]
    assert d["logs"][0]["actor_name"] == "홍길동"


def test_22_patient_delete_removes_row_and_blocks_other_guardian(env, app, client):
    login(client)
    r = client.post("/api/patients", json={"name": "삭제대상", "phone": "010-2222-0001"})
    pid = [p for p in r.get_json()["patients"] if p["name"] == "삭제대상"][0]["id"]
    other = signup_guardian(app, "010-9999-0022")
    assert other.delete(f"/api/patients/{pid}").status_code == 403
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM patients WHERE id=?", (pid,)).fetchone() is not None
    conn.close()
    d = client.delete(f"/api/patients/{pid}")
    assert d.status_code == 200 and d.get_json()["purged"] is True
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM patients WHERE id=?", (pid,)).fetchone() is None
    assert conn.execute("SELECT 1 FROM audit_logs WHERE action='delete' AND resource_type='patient' AND resource_id=?", (str(pid),)).fetchone() is not None
    conn.close()


def test_23_retention_policy_counts_and_purge(env, app, client):
    admin = new_client(app, ADMIN)
    r = admin.get("/api/admin/retention")
    assert r.status_code == 200
    d = r.get_json()
    keys = {p["key"] for p in d["policy"]}
    assert {"location", "care_reports", "report_photos", "sos", "audit_logs"} <= keys
    assert all(p["retention_days"] > 0 for p in d["policy"])
    loc = [p for p in d["policy"] if p["key"] == "location"][0]
    assert loc["retention_days"] == 30

    conn = dbinfo(env)
    old = (dt.datetime.now() - dt.timedelta(days=400)).strftime("%Y-%m-%d %H:%M:%S")
    fresh = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # 오래된 검색어 1건 + 최신 검색어 1건, 오래된 위치(40일 전)
    conn.execute("INSERT INTO searches(user_id,keyword,created_at) VALUES(1,'old-search',?)", (old,))
    conn.execute("INSERT INTO searches(user_id,keyword,created_at) VALUES(1,'fresh-search',?)", (fresh,))
    loc_old = (dt.datetime.now() - dt.timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE bookings SET manager_loc_at=? WHERE id=1", (loc_old,))
    conn.commit(); conn.close()

    dry = admin.post("/api/admin/retention/purge", json={"dry_run": True}).get_json()
    assert dry["purged"]["searches"] >= 1 and dry["purged"]["location"] >= 1
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM searches WHERE keyword='old-search'").fetchone() is not None
    conn.close()

    real = admin.post("/api/admin/retention/purge", json={}).get_json()
    assert real["purged"]["searches"] >= 1 and real["purged"]["location"] >= 1
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM searches WHERE keyword='old-search'").fetchone() is None
    assert conn.execute("SELECT 1 FROM searches WHERE keyword='fresh-search'").fetchone() is not None
    assert conn.execute("SELECT manager_loc_at FROM bookings WHERE id=1").fetchone()[0] is None
    assert conn.execute("SELECT 1 FROM retention_runs").fetchone() is not None
    assert conn.execute("SELECT 1 FROM audit_logs WHERE action='purge'").fetchone() is not None
    conn.close()


# ===================================================================== 4. 양식 분리 · 자격확인 · 동시성

def test_30_form_schemas_separated(client):
    d = client.get("/api/meta").get_json()
    walk_keys = {f["key"] for f in d["form_schemas"]["walk"]}
    care_keys = {f["key"] for f in d["form_schemas"]["care"]}
    assert {"from_addr", "to_addr", "home_addr", "wheelchair", "booking_date"} <= walk_keys
    assert {"ward", "room", "shift", "care_scope", "precautions", "start_date", "end_date"} <= care_keys
    assert "ward" not in walk_keys and "from_addr" not in care_keys
    assert [s["label"] for s in d["form_schemas"]["care_shifts"]] == ["주간", "야간", "상주(입원실 상주)", "교대(주·야 교대)"]
    assert any(c["label"] == "식사 보조" for c in d["form_schemas"]["care_scopes"])


def test_31_gig_care_fields_and_validation(client):
    login(client)
    payload = {"start_date": (dt.date.today() + dt.timedelta(days=9)).isoformat(),
               "end_date": (dt.date.today() + dt.timedelta(days=11)).isoformat(),
               "start_time": "19:00", "end_time": "07:00", "patient_name": "성춘향",
               "patient_gender": "여성", "patient_age": "80대", "place": "병원",
               "hospital": "강남세브란스병원", "address": "서울시 서초구", "daily_rate": 150000,
               "ward": "본관 7병동", "room": "712호", "shift": "야간",
               "care_scope": ["meal", "위생 관리 (세면·배설)", "medication"], "precautions": "야간에 낙상 주의"}
    r = client.post("/api/gigs", json=payload)
    assert r.status_code == 200, r.get_data(as_text=True)
    g = r.get_json()["gig"]
    assert g["ward"] == "본관 7병동" and g["room"] == "712호"
    assert g["shift"] == "night" and g["shift_label"] == "야간"
    assert g["care_scope"] == ["meal", "hygiene", "medication"]
    assert g["care_scope_labels"] == ["식사 보조", "위생 관리 (세면·배설)", "복약 체크"]
    assert g["precautions"] == "야간에 낙상 주의"
    assert g["form_type"] == "care" and g["kind"] == "care"

    bad = dict(payload, shift="오전반")
    assert client.post("/api/gigs", json=bad).status_code == 400
    bad2 = dict(payload, care_scope=["우주여행"])
    r2 = client.post("/api/gigs", json=bad2)
    assert r2.status_code == 400 and r2.get_json()["code"] == "invalid_care_scope"


def test_32_credential_status_and_admin_verify(env, app, client):
    login(client)
    m = client.get("/api/managers/2").get_json()["manager"]   # 윤지영: verified
    assert m["credential_status"] == "verified" and m["credential_label"] == "확인됨"
    assert m["credential_checked_at"] and m["credential_is_demo"] is True
    m4 = client.get("/api/managers/5").get_json()["manager"]  # 김수원: unverified
    assert m4["credential_status"] == "unverified" and m4["credential_label"] == "체험용·미확인"
    assert m4["credential_checked_at"] is None

    admin = new_client(app, ADMIN)
    r = admin.post("/api/admin/managers/5/verify", json={"status": "verified", "note": "요양보호사증 확인(체험용)"})
    assert r.status_code == 200
    mgr = r.get_json()["manager"]
    assert mgr["credential_status"] == "verified" and mgr["credential_label"] == "확인됨" and mgr["credential_checked_at"]
    assert admin.post("/api/admin/managers/5/verify", json={"status": "bogus"}).status_code == 400
    # 감사로그 기록
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM audit_logs WHERE action='update' AND resource_type='manager' AND resource_id='5'").fetchone() is not None
    conn.close()


def _seed_open_booking(client, days):
    res = make_booking(client, days=days, depart="10:00", hours=3)
    return res["booking"]["id"]


def test_33_booking_accept_concurrent_only_one_winner(env):
    """멀티스레드 동시 수락: 오직 1명만 성공(200), 나머지는 409 already_taken."""
    app0 = create_app(db_path=env["db"], seed=True, upload_dir=env["uploads"])
    g = app0.test_client()
    login(g)
    bid = _seed_open_booking(g, 25)
    conn = dbinfo(env)
    # 신청자 4명 (m1..m4)이 동시에 수락 시도하도록 신청 행 준비(수락은 지원 여부와 무관하게 가능)
    conn.close()

    managers = [M1, M2, M3, M4]
    barrier = threading.Barrier(len(managers))
    results = []
    lock = threading.Lock()

    def worker(who):
        app_t = create_app(db_path=env["db"], seed=False, upload_dir=env["uploads"])
        c = app_t.test_client()
        login(c, who)
        barrier.wait(timeout=10)
        r = c.post(f"/api/manager/jobs/walk/{bid}/accept")
        with lock:
            results.append((r.status_code, (r.get_json() or {}).get("code"), (r.get_json() or {}).get("booking", {}).get("manager_id") if r.status_code == 200 else None))

    threads = [threading.Thread(target=worker, args=(who,)) for who in managers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=40)

    ok = [x for x in results if x[0] == 200]
    conflicts = [x for x in results if x[0] == 409]
    assert len(ok) == 1, results
    assert len(conflicts) == len(managers) - 1, results
    assert all(x[1] == "already_taken" for x in conflicts), results
    winner_id = ok[0][2]
    conn = dbinfo(env)
    row = conn.execute("SELECT manager_id, status FROM bookings WHERE id=?", (bid,)).fetchone()
    apps = conn.execute("SELECT manager_id, status FROM applications WHERE booking_id=?", (bid,)).fetchall()
    conn.close()
    assert row["manager_id"] == winner_id and row["status"] == "matched"
    assert sum(1 for a in apps if a["status"] == "hired") == 1


def test_34_accept_schedule_overlap_blocked(env, app, client):
    """동일 매니저의 시간대 겹침 차단: b1(윤지영 m1, T+3 13:00 3시간)과 겹치는 새 구인은 수락 불가."""
    login(client)
    same_slot = make_booking(client, days=3, depart="14:00", hours=2)["booking"]
    m1 = new_client(app, M1)
    r = m1.post(f"/api/manager/jobs/walk/{same_slot['id']}/accept")
    assert r.status_code == 409 and r.get_json()["code"] == "schedule_conflict"
    assert "일정" in r.get_json()["message"]
    # 겹치지 않는 시간대는 수락 가능
    free_slot = make_booking(client, days=3, depart="17:00", hours=2)["booking"]
    r2 = m1.post(f"/api/manager/jobs/walk/{free_slot['id']}/accept")
    assert r2.status_code == 200 and r2.get_json()["accepted"] is True


def test_35_gig_accept_concurrent_only_one_winner(env, app, client):
    login(client)
    gid = client.post("/api/gigs", json={
        "start_date": (dt.date.today() + dt.timedelta(days=30)).isoformat(),
        "end_date": (dt.date.today() + dt.timedelta(days=32)).isoformat(),
        "start_time": "09:00", "end_time": "18:00", "patient_name": "성춘향",
        "daily_rate": 150000, "ward": "6병동", "room": "601호", "shift": "주간",
        "care_scope": ["meal"]}).get_json()["gig"]["id"]
    barrier = threading.Barrier(3)
    results = []
    lock = threading.Lock()

    def worker(who):
        app_t = create_app(db_path=env["db"], seed=False, upload_dir=env["uploads"])
        c = app_t.test_client()
        login(c, who)
        barrier.wait(timeout=10)
        r = c.post(f"/api/manager/jobs/care/{gid}/accept")
        with lock:
            results.append((r.status_code, (r.get_json() or {}).get("code")))

    ts = [threading.Thread(target=worker, args=(who,)) for who in (M1, M2, M3)]
    [t.start() for t in ts]; [t.join(timeout=40) for t in ts]
    assert sum(1 for x in results if x[0] == 200) == 1, results
    assert sum(1 for x in results if x[1] == "already_taken") == 2, results


# ===================================================================== 5. 견적 · 취소 SSOT

def test_40_quote_breakdown_lines_sum_to_total(client):
    login(client)
    q = client.get("/api/quote?distance_km=7.1&care_hours=3").get_json()["quote"]
    assert q["base_fare"] == 30000 and q["time_fee"] == 0 and q["distance_fee"] == 10000 and q["extra_fee"] == 0
    assert q["total"] == 40000
    assert sum(l["amount"] for l in q["lines"]) == q["total"]
    q2 = client.get("/api/quote?distance_km=12.4&care_hours=5").get_json()["quote"]
    assert q2["base_fare"] == 30000 and q2["time_fee"] == 20000 and q2["distance_fee"] == 12400
    assert q2["total"] == 62400 == sum(l["amount"] for l in q2["lines"])
    # 휠체어 추가요금 설정 시 '추가 요금' 줄에 반영
    admin = new_client(client.application, ADMIN)
    admin.post("/api/admin/settings", json={"wheelchair_fee": 5000})
    q3 = client.get("/api/quote?distance_km=7.1&care_hours=3&wheelchair=있음").get_json()["quote"]
    assert q3["extra_fee"] == 5000 and q3["total"] == 45000
    q4 = client.get("/api/quote?distance_km=7.1&care_hours=3&wheelchair=없음").get_json()["quote"]
    assert q4["extra_fee"] == 0 and q4["total"] == 40000


def test_41_cancel_policy_boundary_unit():
    # 경계: 24시간 정각 → 100%, 2시간 정각 → 50%, 그 미만 → 0%
    assert policy.cancel_refund_rate(24.0) == 100
    assert policy.cancel_refund_rate(24.0001) == 100
    assert policy.cancel_refund_rate(23.9999) == 50
    assert policy.cancel_refund_rate(2.0) == 50
    assert policy.cancel_refund_rate(2.0001) == 50
    assert policy.cancel_refund_rate(1.9999) == 0
    assert policy.cancel_refund_rate(0) == 0
    assert policy.cancel_refund_rate(-5) == 0

    c24 = policy.cancel_quote(40000, 24.0)
    assert c24["refund_rate"] == 100 and c24["refund_amount"] == 40000 and c24["tier"] == "full" and c24["free_cancel"] is True
    c2 = policy.cancel_quote(40000, 2.0)
    assert c2["refund_rate"] == 50 and c2["refund_amount"] == 20000 and c2["tier"] == "partial" and c2["free_cancel"] is False
    c1 = policy.cancel_quote(40000, 1.99)
    assert c1["refund_rate"] == 0 and c1["refund_amount"] == 0 and c1["tier"] == "none"
    # 경계 문구에 '이상/미만' 명시
    assert "이상" in " ".join(c1["policy_text"]) and "미만" in " ".join(c1["policy_text"])
    assert "24시간 전 시각 포함" in c1["policy_text"][0] and "24시간 전 시각 미포함" in c1["policy_text"][1]


def test_42_quote_booking_cancel_refund_consistency(env, app, client):
    login(client)
    coupons = client.get("/api/coupons").get_json()["coupons"]
    cp = [c for c in coupons if c["code"] == "WELCOME5"][0]
    q = client.get(f"/api/quote?distance_km=12.4&care_hours=5&coupon_id={cp['id']}").get_json()["quote"]
    res = make_booking(client, days=5, hours=5, dist=12.4, coupon_id=cp["id"])
    b = res["booking"]
    # 예약 전 견적 == 예약 생성 견적 == 저장된 견적 스냅샷
    assert q["total"] == res["quote"]["total"] == b["total"] == b["quote"]["total"]
    assert b["amount"] == 62400 and b["discount"] == 5000 and b["total"] == 57400
    # 취소 미리보기 == 실제 취소 결과
    prev = client.get(f"/api/bookings/{b['id']}/cancel-preview").get_json()["preview"]
    assert prev["refund_rate"] == 100 and prev["refund_amount"] == 57400 and prev["tier"] == "full"
    c = client.post(f"/api/bookings/{b['id']}/cancel", json={"reason": "일정 변경"}).get_json()["result"]
    assert c["refund_amount"] == prev["refund_amount"] and c["refund"] == prev["refund"] == 57400
    assert c["refund_rate"] == prev["refund_rate"] == 100 and c["tier"] == "full"
    conn = dbinfo(env)
    row = conn.execute("SELECT status, refund_amount, refund_rate, cancel_tier, payment_status FROM bookings WHERE id=?", (b["id"],)).fetchone()
    pay = conn.execute("SELECT status FROM payments WHERE booking_id=?", (b["id"],)).fetchone()
    conn.close()
    assert row["status"] == "cancelled" and row["refund_amount"] == 57400 and row["refund_rate"] == 100
    assert row["cancel_tier"] == "full" and row["payment_status"] == "refunded" and pay["status"] == "refunded"


def test_43_partial_and_no_refund_cancel_db_consistency(env, app, client):
    login(client)
    # 10시간 뒤 → 50% 부분 환불
    w1 = dt.datetime.now() + dt.timedelta(hours=10)
    r1 = make_booking(client, days=0, depart=w1.strftime("%H:%M"), hours=3, dist=3,
                      booking_date=w1.date().isoformat())
    b1 = r1["booking"]
    c1 = client.post(f"/api/bookings/{b1['id']}/cancel", json={"reason": "x"}).get_json()["result"]
    assert c1["refund_rate"] == 50 and c1["refund"] == round(b1["total"] * 0.5) and c1["tier"] == "partial"
    conn = dbinfo(env)
    assert conn.execute("SELECT payment_status, refund_rate FROM bookings WHERE id=?", (b1["id"],)).fetchone()[:] == ("partial_refunded", 50)
    assert conn.execute("SELECT status FROM payments WHERE booking_id=?", (b1["id"],)).fetchone()[0] == "partial_refunded"
    conn.close()

    # 1시간 뒤 → 0% (환불 없음)
    w2 = dt.datetime.now() + dt.timedelta(minutes=60)
    r2 = make_booking(client, days=0, depart=w2.strftime("%H:%M"), hours=3, dist=3,
                      booking_date=w2.date().isoformat())
    c2 = client.post(f"/api/bookings/{r2['booking']['id']}/cancel", json={"reason": "x"}).get_json()["result"]
    assert c2["refund_rate"] == 0 and c2["refund"] == 0 and c2["tier"] == "none"


# ===================================================================== 6. 접근성 · 쉬운 용어

def test_50_friendly_status_labels_and_accessible_assets(client, app):
    login(client)
    bs = client.get("/api/bookings?tab=all").get_json()["bookings"]
    labels = {b["status"]: b["status_label"] for b in bs}
    assert labels["received"] == "도우미 찾는 중"
    assert labels["matched"] == "도우미 확정"
    assert labels["in_progress"] == "동행 중"
    assert labels["completed"] == "이용 완료"
    d = client.get("/api/meta").get_json()
    assert d["status_labels"]["received"] == "도우미 찾는 중"

    css = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "css", "app.css"), encoding="utf-8").read()
    assert "--font-body" in css or "font-size: 17px" in css or "font-size:17px" in css
    assert "min-height: 48px" in css or "min-height:48px" in css
    assert ".demo-badge" in css and ".wizard-steps" in css and ".sos-fab" in css
    g = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "js", "guardian.js"), encoding="utf-8").read()
    cjs = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "js", "common.js"), encoding="utf-8").read()
    assert "wizard" in g.lower() and "wizard-steps" in g
    assert "체험용" in g and "이 매니저로 다시 예약" in g and "긴급 SOS" in g
    assert "openSos" in cjs and "오발송 취소" in cjs and "전송 재시도" in cjs and "demo-banner" in cjs


# ===================================================================== 7. 3줄 리포트 · 사진 · 공유

def _multipart(fields, files):
    data = dict(fields)
    for k, v in files:
        data.setdefault(k, []).append(v)
    return data


def test_70_report_validation(client):
    login(client, M2)  # b2(in_progress) 담당
    r = client.post("/api/manager/bookings/2/report", json={"summary": "1줄\n2줄\n3줄\n4줄"})
    assert r.status_code == 400 and r.get_json()["code"] == "too_many_lines"
    r = client.post("/api/manager/bookings/2/report", json={"summary": "   "})
    assert r.status_code == 400 and r.get_json()["code"] == "summary_required"
    r = client.post("/api/manager/bookings/2/report", json={"summary": "진료", "med_morning": "8시"})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_time"
    r = client.post("/api/manager/bookings/2/report", json={"summary": "진료", "next_visit_date": "2020-01-01"})
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_date"
    # 할당되지 않은 매니저(m4)는 403
    m4 = client.application.test_client(); login(m4, M4)
    assert m4.post("/api/manager/bookings/2/report", json={"summary": "x"}).status_code == 403


def test_71_report_photos_share_and_delete_with_rbac(env, app, client):
    m2 = new_client(app, M2)
    next_visit = (dt.date.today() + dt.timedelta(days=12)).isoformat()
    fields = {"summary": "혈압 130/85로 안정적\n처방약 3종 유지\n2주 후 재진 예정",
              "precautions": "저녁 약은 식후 30분에 복용", "next_visit_date": next_visit,
              "med_morning": "08:00", "med_lunch": "12:30", "med_evening": "19:00",
              "photo_kinds": "prescription,receipt"}
    r = m2.post("/api/manager/bookings/2/report", data=_multipart(fields, [
        ("photos", (io.BytesIO(PNG_1PX), "처방전.png")), ("photos", (io.BytesIO(JPG_FAKE), "영수증.jpg"))]),
        content_type="multipart/form-data")
    assert r.status_code == 200, r.get_data(as_text=True)
    rep = r.get_json()["report"]
    assert len(rep["lines"]) == 3 and rep["lines"][0] == "혈압 130/85로 안정적"
    assert rep["summary_text"].startswith("1. 혈압 130/85로 안정적")
    assert len(rep["photos"]) == 2
    assert [p["kind"] for p in rep["photos"]] == ["prescription", "receipt"]
    assert [p["kind_label"] for p in rep["photos"]] == ["처방전", "영수증"]
    assert rep["next_visit_date"] == next_visit and rep["d_day"] == 12
    assert [m["time"] for m in rep["med_times"]] == ["08:00", "12:30", "19:00"]
    photo_ids = [p["id"] for p in rep["photos"]]
    stored = []
    conn = dbinfo(env)
    for p in rep["photos"]:
        row = conn.execute("SELECT stored_name, size, sha256 FROM report_photos WHERE id=?", (p["id"],)).fetchone()
        path = os.path.join(env["uploads"], row["stored_name"])
        assert os.path.exists(path) and row["size"] > 0 and len(row["sha256"]) == 64
        stored.append(path)
    conn.close()

    # 잘못된 이미지·용량 초과 검증
    bad = m2.post("/api/manager/bookings/2/report", data=_multipart({"summary": "x"}, [("photos", (io.BytesIO(b"not an image"), "fake.png"))]),
                  content_type="multipart/form-data")
    assert bad.status_code == 400 and bad.get_json()["code"] == "invalid_image"
    big = m2.post("/api/manager/bookings/2/report", data=_multipart({"summary": "x"}, [("photos", (io.BytesIO(PNG_1PX + b"0" * (5 * 1024 * 1024)), "big.png"))]),
                  content_type="multipart/form-data")
    assert big.status_code == 413 and big.get_json()["code"] == "file_too_large"

    # 보호자(본인) 열람 + 사진 파일 다운로드
    g = new_client(app, G1)
    got = g.get("/api/bookings/2/report")
    assert got.status_code == 200 and got.get_json()["report"]["id"] == rep["id"]
    f0 = g.get(f"/api/report-photos/{photo_ids[0]}/file")
    assert f0.status_code == 200 and f0.data == PNG_1PX
    assert g.get("/api/bookings/2/report").get_json()["report"]["share_url"] is None

    # 가족 공유: 1회 클릭 요약 복사용 데이터 + 공유 링크
    sh = g.post("/api/bookings/2/report/share")
    assert sh.status_code == 200
    share_url = sh.get_json()["share_url"]
    assert share_url.startswith("/share/report/")
    token = share_url.rsplit("/", 1)[-1]
    assert sh.get_json()["share_url_abs"].endswith(share_url)
    page = app.test_client().get(share_url)      # 로그인 없는 방문자
    assert page.status_code == 200
    html = page.data.decode()
    assert "혈압 130/85로 안정적" in html and "처방전" in html and "체험용 공유 링크" in html
    assert "성*향" in html and "성춘향" not in html     # 이름 마스킹
    api_share = app.test_client().get(f"/api/share/report/{token}")
    assert api_share.status_code == 200 and api_share.get_json()["report"]["lines"][0] == "혈압 130/85로 안정적"
    assert app.test_client().get(f"/api/share/report/{token}/photos/{photo_ids[0]}").status_code == 200

    # RBAC: 타 보호자·타 매니저는 리포트·사진 파일 접근 403
    other = signup_guardian(app, "010-9999-0071")
    assert other.get("/api/bookings/2/report").status_code == 403
    assert other.get(f"/api/report-photos/{photo_ids[0]}/file").status_code == 403
    assert other.delete("/api/bookings/2/report").status_code == 403
    m4 = new_client(app, M4)
    assert m4.get("/api/bookings/2/report").status_code == 403
    assert m4.get(f"/api/report-photos/{photo_ids[0]}/file").status_code == 403
    assert m4.delete("/api/bookings/2/report").status_code == 403
    # 로그인 없이는 사진 접근 불가
    assert app.test_client().get(f"/api/report-photos/{photo_ids[0]}/file").status_code == 401

    # 관리자 열람 가능
    admin = new_client(app, ADMIN)
    assert admin.get(f"/api/report-photos/{photo_ids[0]}/file").status_code == 200

    # 공유 링크 해제/만료
    conn = dbinfo(env)
    conn.execute("UPDATE care_reports SET share_expires_at=? WHERE id=?", ((dt.datetime.now() - dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"), rep["id"]))
    conn.commit(); conn.close()
    assert app.test_client().get(f"/api/share/report/{token}").status_code == 404
    assert g.delete("/api/bookings/2/report/share").status_code == 200

    # 삭제: 리포트·사진 파일·DB 행 모두 제거(잔존 데이터 없음)
    d = g.delete("/api/bookings/2/report")
    assert d.status_code == 200 and d.get_json()["removed_photos"] == 2
    conn = dbinfo(env)
    assert conn.execute("SELECT 1 FROM care_reports WHERE booking_id=2").fetchone() is None
    assert conn.execute("SELECT 1 FROM report_photos WHERE booking_id=2").fetchone() is None
    conn.close()
    assert all(not os.path.exists(p) for p in stored)
    assert g.get("/api/bookings/2/report").get_json()["report"] is None
    assert g.get(f"/api/report-photos/{photo_ids[0]}/file").status_code == 404


def test_72_report_update_keeps_single_report_and_photo_delete(env, app, client):
    m2 = new_client(app, M2)
    r1 = m2.post("/api/manager/bookings/2/report", data=_multipart({"summary": "1차 요약"}, [("photos", (io.BytesIO(PNG_1PX), "a.png"))]),
                 content_type="multipart/form-data")
    assert r1.status_code == 200
    rep1 = r1.get_json()["report"]
    pid = rep1["photos"][0]["id"]
    r2 = m2.post("/api/manager/bookings/2/report", json={"summary": "수정 1줄\n수정 2줄", "precautions": "주의"})
    assert r2.status_code == 200
    rep2 = r2.get_json()["report"]
    assert rep2["id"] == rep1["id"] and rep2["lines"] == ["수정 1줄", "수정 2줄"] and len(rep2["photos"]) == 1
    conn = dbinfo(env)
    path = os.path.join(env["uploads"], conn.execute("SELECT stored_name FROM report_photos WHERE id=?", (pid,)).fetchone()[0])
    assert os.path.exists(path)
    d = m2.delete(f"/api/report-photos/{pid}")
    assert d.status_code == 200
    assert not os.path.exists(path)
    conn2 = dbinfo(env)
    assert conn2.execute("SELECT COUNT(*) FROM report_photos WHERE report_id=?", (rep1["id"],)).fetchone()[0] == 0
    assert conn2.execute("SELECT COUNT(*) FROM care_reports WHERE id=?", (rep1["id"],)).fetchone()[0] == 1
    conn.close(); conn2.close()


# ===================================================================== 8. 재진·복약 알림 · 원클릭 재예약

def test_80_reminders_on_dashboard(env, app, client):
    m2 = new_client(app, M2)
    next_visit = (dt.date.today() + dt.timedelta(days=10)).isoformat()
    r = m2.post("/api/manager/bookings/2/report", json={
        "summary": "요약", "next_visit_date": next_visit, "med_morning": "08:00", "med_lunch": "12:30", "med_evening": "19:00"})
    assert r.status_code == 200
    g = new_client(app, G1)
    main = g.get("/api/main").get_json()
    rems = main["reminders"]
    visits = [x for x in rems if x["type"] == "visit"]
    meds = [x for x in rems if x["type"] == "medication"]
    assert visits and visits[0]["date"] == next_visit and visits[0]["d_day"] == 10
    assert [m["label"] for m in meds] == ["아침", "점심", "저녁"]
    assert [m["time"] for m in meds] == ["08:00", "12:30", "19:00"]
    api = g.get("/api/guardian/reminders").get_json()
    assert len(api["reminders"]) == len(rems)


def test_81_rebook_prefill_and_preferred_manager(env, app, client):
    g = new_client(app, G1)
    pre = g.get("/api/bookings/3/rebook")
    assert pre.status_code == 200
    p = pre.get_json()["prefill"]
    assert p["care_hours"] == 3 and "관악구 봉천동" in p["from"]["address"] and "대치동" in p["to"]["address"]
    assert p["preferred_manager_id"] == 3 and p["preferred_manager"]["activity_name"] == "김미희 매니저"
    assert p["from_booking_id"] == 3

    res = g.post("/api/bookings", json={
        "booking_date": p["booking_date"], "depart_time": p["depart_time"], "treat_time": p["treat_time"],
        "care_hours": p["care_hours"], "from_addr": p["from"]["address"], "to_addr": p["to"]["address"],
        "home_addr": p["home"]["address"], "distance_km": p["distance_km"], "wheelchair": p["wheelchair"],
        "request_note": p["request_note"], "preferred_manager_id": p["preferred_manager_id"],
        "patient_id": p["patient_id"], "patient_name": p["patient_name"]})
    assert res.status_code == 200
    data = res.get_json()
    assert data["booking"]["preferred_manager_id"] == 3
    assert data["preferred_manager"]["id"] == 3
    bid = data["booking"]["id"]
    conn = dbinfo(env)
    app_row = conn.execute("SELECT status FROM applications WHERE booking_id=? AND manager_id=3", (bid,)).fetchone()
    notif_row = conn.execute("SELECT 1 FROM notifications WHERE user_id=3 AND kind='rebook' AND title LIKE '%재예약%'").fetchone()
    conn.close()
    assert app_row is not None and app_row["status"] == "applied"
    assert notif_row is not None

    # 완료되지 않은 예약 / 타인 예약은 재예약 불가
    assert g.get("/api/bookings/2/rebook").status_code == 400
    other = signup_guardian(app, "010-9999-0081")
    assert other.get("/api/bookings/3/rebook").status_code == 404


# ===================================================================== 9. 배포 설정 · 알림 타임라인

def test_90_status_timeline_and_alimtalk_logs(env, app, client):
    m2 = new_client(app, M2)
    for step in ("pickup", "arrived", "exam_start", "exam_end", "returned"):
        r = m2.post("/api/manager/bookings/6/status", json={"status": step, "lat": 37.49, "lng": 127.06})
        assert r.status_code == 200, (step, r.get_data(as_text=True))
    g = new_client(app, G1)
    d = g.get("/api/bookings/6").get_json()
    tl = d["timeline"]
    assert [t["label"] for t in tl] == ["출발", "병원 도착", "진료 시작", "진료 완료", "귀가 완료"]
    assert all(t["done"] and t["at"] for t in tl)
    logs = d["alimtalk_logs"]
    assert [l["event_label"] for l in logs] == ["출발", "병원 도착", "진료 시작", "진료 완료", "귀가 완료"]
    assert all(l["is_demo"] == 1 and "체험용 알림톡" in l["message"] for l in logs)
    tl_api = g.get("/api/bookings/6/timeline").get_json()
    assert len(tl_api["alimtalk_logs"]) == 5
    # 타인은 타임라인 접근 불가
    other = signup_guardian(app, "010-9999-0090")
    assert other.get("/api/bookings/6/timeline").status_code == 403


def test_91_deployment_files_present_and_consistent():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for fn in ("Dockerfile", "render.yaml", "Procfile", ".env.example", "DEPLOYMENT.md", ".dockerignore"):
        assert os.path.exists(os.path.join(root, fn)), fn
    docker = open(os.path.join(root, "Dockerfile"), encoding="utf-8").read()
    assert "python:3.12-slim" in docker and "gunicorn" in docker and "/healthz" in docker and "PROTECTOR_DB" in docker
    render = open(os.path.join(root, "render.yaml"), encoding="utf-8").read()
    assert "gunicorn" in render and "healthCheckPath: /healthz" in render and "PROTECTOR_DB" in render and "SECRET_KEY" in render
    dep = open(os.path.join(root, "DEPLOYMENT.md"), encoding="utf-8").read()
    assert "GitHub Pages" in dep and "정적" in dep and "Render" in dep and "Railway" in dep and "500" in dep
    env = open(os.path.join(root, ".env.example"), encoding="utf-8").read()
    assert "SECRET_KEY" in env and "PROTECTOR_DB" in env and "PROTECTOR_UPLOAD_DIR" in env


# ===================================================================== 10. 보험 · 노쇼/지각 · 현장 체크인

def test_100_insurance_badge_and_admin_update(env, app, client):
    login(client)
    m2 = client.get("/api/managers/3").get_json()["manager"]
    assert m2["insurance_status"] == "verified"
    assert m2["insurance_label"] == "체험용·가입 확인됨"
    assert m2["insurance_checked_at"] and m2["insurance_is_demo"] is True
    m4 = client.get("/api/managers/5").get_json()["manager"]
    assert m4["insurance_status"] == "unverified" and m4["insurance_label"] == "체험용·미확인"

    admin = new_client(app, ADMIN)
    r = admin.post("/api/admin/managers/5/insurance", json={"status": "verified", "company": "한화손해보험(체험용)"})
    assert r.status_code == 200
    mgr = r.get_json()["manager"]
    assert mgr["insurance_status"] == "verified" and mgr["insurance_label"] == "체험용·가입 확인됨"
    assert mgr["insurance_checked_at"] and mgr["insurance_company"] == "한화손해보험(체험용)"
    assert admin.post("/api/admin/managers/5/insurance", json={"status": "nope"}).status_code == 400
    # 소개 화면(매니저 상세)에도 배지 정보가 노출됨
    mm = client.get("/api/managers/5").get_json()["manager"]
    assert mm["insurance_label"] == "체험용·가입 확인됨"


def test_101_compensation_policy_unit():
    c0 = policy.calc_compensation("late", 40000, 9)
    assert c0["deduction_rate"] == 0 and c0["refund_rate"] == 0 and c0["refund_amount"] == 0
    c10 = policy.calc_compensation("late", 40000, 10)
    assert c10["deduction_rate"] == 10 and c10["refund_rate"] == 10
    assert c10["refund_amount"] == 4000 and c10["manager_deduction"] == 4000 and c10["replacement_required"] is False
    c29 = policy.calc_compensation("late", 40000, 29)
    assert c29["refund_rate"] == 10
    c30 = policy.calc_compensation("late", 40000, 30)
    assert c30["deduction_rate"] == 30 and c30["refund_rate"] == 30 and c30["refund_amount"] == 12000
    ns = policy.calc_compensation("no_show", 40000, 0)
    assert ns["deduction_rate"] == 100 and ns["refund_rate"] == 100 and ns["refund_amount"] == 40000
    assert ns["manager_deduction"] == 40000 and ns["replacement_required"] is True
    mc = policy.calc_compensation("manager_cancel", 40000)
    assert mc["refund_rate"] == 100 and mc["refund_amount"] == 40000 and mc["deduction_rate"] == 0
    assert any("노쇼" in t for t in policy.COMPENSATION_POLICY_TEXT)


def test_102_admin_late_and_noshow_compensation(env, app, client):
    g = new_client(app, G1)
    # 매니저 m2가 수락한 예약(완료 전) → 지각 15분 보상
    b = make_booking(g, days=2, depart="10:00", hours=3)["booking"]
    m2 = new_client(app, M2)
    acc = m2.post(f"/api/manager/jobs/walk/{b['id']}/accept")
    assert acc.status_code == 200
    # 반환 완료까지 진행해 정산 생성 (대체 매칭/감액 확인용)
    for step in ("pickup", "arrived", "returned"):
        assert m2.post(f"/api/manager/bookings/{b['id']}/status", json={"status": step, "lat": 37.48, "lng": 126.95}).status_code == 200
    conn = dbinfo(env)
    st_before = conn.execute("SELECT id, net, status FROM settlements WHERE booking_id=? ORDER BY id DESC", (b["id"],)).fetchone()
    conn.close()
    assert st_before is not None and st_before["net"] > 0

    admin = new_client(app, ADMIN)
    r = admin.post(f"/api/admin/bookings/{b['id']}/compensation", json={"kind": "late", "late_minutes": 15, "note": "15분 지각"})
    assert r.status_code == 200, r.get_data(as_text=True)
    comp = r.get_json()["compensation"]
    assert comp["refund_rate"] == 10 and comp["refund_amount"] == round(b["total"] * 0.1)
    conn = dbinfo(env)
    row = conn.execute("SELECT compensation_type, compensation_amount, manager_late_minutes, refund_amount, payment_status FROM bookings WHERE id=?", (b["id"],)).fetchone()
    st_after = conn.execute("SELECT net FROM settlements WHERE id=?", (st_before["id"],)).fetchone()
    clog = conn.execute("SELECT * FROM compensation_logs WHERE booking_id=?", (b["id"],)).fetchone()
    conn.close()
    assert row["compensation_type"] == "late" and row["manager_late_minutes"] == 15
    assert row["compensation_amount"] == comp["refund_amount"] and row["payment_status"] == "partial_refunded"
    assert st_after["net"] == st_before["net"] - comp["manager_deduction"]
    assert clog is not None and clog["kind"] == "late" and clog["late_minutes"] == 15

    # 노쇼: 새 예약을 m3가 수락 → 관리자가 노쇼 처리 → 전액 환불 + 정산 몰수 + 대체 매칭 재오픈
    b2 = make_booking(g, days=2, depart="15:00", hours=2)["booking"]
    m3 = new_client(app, M3)
    assert m3.post(f"/api/manager/jobs/walk/{b2['id']}/accept").status_code == 200
    penalty_before = dbinfo(env).execute("SELECT penalty FROM manager_profiles WHERE user_id=4").fetchone()[0]
    r2 = admin.post(f"/api/admin/bookings/{b2['id']}/compensation", json={"kind": "no_show"})
    assert r2.status_code == 200
    c2 = r2.get_json()["compensation"]
    assert c2["refund_rate"] == 100 and c2["refund_amount"] == b2["total"] and c2["replacement_required"] is True
    conn = dbinfo(env)
    row2 = conn.execute("SELECT status, manager_id, replacement_needed, payment_status, refund_amount FROM bookings WHERE id=?", (b2["id"],)).fetchone()
    penalty_after = conn.execute("SELECT penalty FROM manager_profiles WHERE user_id=4").fetchone()[0]
    conn.close()
    assert row2["status"] == "received" and row2["manager_id"] is None and row2["replacement_needed"] == 1
    assert row2["payment_status"] == "refunded" and row2["refund_amount"] == b2["total"]
    assert penalty_after == penalty_before + 1
    # 잘못된 요청
    assert admin.post(f"/api/admin/bookings/{b2['id']}/compensation", json={"kind": "bogus"}).status_code == 400
    # 관리자 예약 상세에 보상·규정 정보 노출
    det = admin.get(f"/api/admin/bookings/{b2['id']}").get_json()
    assert det["compensation_logs"] and det["compensation_policy"]["no_show"]["refund_rate"] == 100


def test_103_checkin_code_and_gps(env, app, client):
    # b6: 매니저 m2, 코드 2468
    m2 = new_client(app, M2)
    bad = m2.post("/api/manager/bookings/6/checkin", json={"code": "0000"})
    assert bad.status_code == 400 and bad.get_json()["code"] == "invalid_code"
    ok = m2.post("/api/manager/bookings/6/checkin", json={"code": "2468"})
    assert ok.status_code == 200
    ck = ok.get_json()["checkin"]
    assert ck["method"] == "code" and ck["method_label"] == "현장 인증 코드" and ck["at"]
    again = m2.post("/api/manager/bookings/6/checkin", json={"code": "2468"})
    assert again.get_json()["already"] is True

    g = new_client(app, G1)
    d = g.get("/api/bookings/6").get_json()
    assert d["checkin"]["method"] == "code" and d["booking"]["has_checkin"] is True
    assert d["checkin_code"] == "2468"      # 보호자에게 코드 표시(매니저에게는 비공개)

    # GPS 체크인: b1 (매니저 m1, 환자 p1 위치 37.4784, 126.9516)
    m1 = new_client(app, M1)
    far = m1.post("/api/manager/bookings/1/checkin", json={"method": "gps", "lat": 37.55, "lng": 127.05})
    assert far.status_code == 400 and far.get_json()["code"] == "too_far"
    near = m1.post("/api/manager/bookings/1/checkin", json={"method": "gps", "lat": 37.4785, "lng": 126.9517})
    assert near.status_code == 200
    gps = near.get_json()["checkin"]
    assert gps["method"] == "gps" and "GPS" in gps["method_label"]
    conn = dbinfo(env)
    row = conn.execute("SELECT method, distance_m, verified FROM checkins WHERE booking_id=1").fetchone()
    conn.close()
    assert row["method"] == "gps" and row["distance_m"] < 200 and row["verified"] == 1
    # 담당 매니저 API에는 현장 인증 코드가 노출되지 않음(보호자가 구두로 전달)
    mb = m1.get("/api/bookings/1").get_json()
    assert "checkin_code" not in mb
    # 반면 보호자·관리자에게는 표시
    assert g.get("/api/bookings/1").get_json()["checkin_code"] == "4821"
    admin = new_client(app, ADMIN)
    assert admin.get("/api/bookings/1").get_json()["checkin_code"] == "4821"
