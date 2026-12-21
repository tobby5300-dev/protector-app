# -*- coding: utf-8 -*-
"""protector 앱 전수 테스트 — pytest -q"""
import os
import sys
import json
import datetime as dt

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    db = tmp_path / "test.db"
    application = create_app(db_path=str(db), seed=True)
    application.config.update(TESTING=True)
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, portal="guardian", phone="010-1234-1234", pw="1234"):
    r = client.post("/api/auth/login", json={"portal": portal, "phone": phone, "password": pw})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def logout(client):
    client.post("/api/auth/logout")


def api_get(client, url):
    r = client.get(url)
    return r.status_code, r.get_json()


def api_post(client, url, data=None):
    r = client.post(url, json=data or {})
    return r.status_code, r.get_json()


# ---------------------------------------------------------------- pages


def test_pages_render(client):
    for url, word in (("/", "protector"), ("/manager", "protector"), ("/admin", "protector admin")):
        r = client.get(url)
        assert r.status_code == 200
        assert word.encode() in r.data
    assert client.get("/healthz").get_json()["status"] == "up"


def test_templates_load_assets(client):
    pairs = [("/", "js/guardian.js"), ("/manager", "js/manager.js"), ("/admin", "js/admin.js")]
    for page, asset in pairs:
        html = client.get(page).data.decode()
        assert asset in html and "css/app.css" in html or "css/admin.css" in html
        r = client.get("/static/" + asset)
        assert r.status_code == 200 and len(r.data) > 1000


def test_unknown_api_returns_json_404(client):
    r = client.get("/api/nope")
    assert r.status_code == 404
    assert r.get_json()["ok"] is False


# ---------------------------------------------------------------- auth


def test_login_success_and_session(client):
    data = login(client)
    assert data["user"]["name"] == "홍길동"
    assert data["redirect"] == "/"
    code, me = api_get(client, "/api/me")
    assert code == 200 and me["user"]["role"] == "guardian"
    assert me["user"]["patients"]


def test_login_wrong_password(client):
    r = client.post("/api/auth/login", json={"portal": "guardian", "phone": "010-1234-1234", "password": "0000"})
    assert r.status_code == 401
    assert "올바르지" in r.get_json()["message"]


def test_login_portal_mismatch(client):
    r = client.post("/api/auth/login", json={"portal": "manager", "phone": "010-1234-1234", "password": "1234"})
    assert r.status_code == 403


def test_admin_login(client):
    data = login(client, "admin", "admin", "admin123")
    assert data["user"]["role"] == "admin"
    assert data["redirect"] == "/admin"


def test_manager_login_and_pending_block(client):
    login(client, "manager", "010-2222-3333", "1234")
    logout(client)
    r = client.post("/api/auth/login", json={"portal": "manager", "phone": "010-8888-1212", "password": "1234"})
    assert r.status_code == 403
    assert r.get_json()["code"] == "pending"


def test_signup_guardian_and_duplicate(client):
    payload = {"portal": "guardian", "name": "김보호", "phone": "010-9999-0001", "password": "abc1234",
               "account_type": "guardian", "guardian_name": "김보호", "guardian_phone": "010-9999-0002", "required_terms": True}
    code, data = api_post(client, "/api/auth/signup", payload)
    assert code == 200 and data["ok"]
    assert data["user"]["role"] == "guardian"
    logout(client)
    code2, data2 = api_post(client, "/api/auth/signup", payload)
    assert code2 == 400 and data2["code"] == "duplicate"


def test_signup_manager_and_duplicate_phone_check(client):
    code, data = api_post(client, "/api/auth/signup", {
        "portal": "manager", "name": "정매니", "phone": "010-9999-0003", "password": "abc1234",
        "activity_name": "정매니 매니저", "region": "서울", "required_terms": True})
    assert code == 200 and data["status"] == "active"
    code, chk = api_get(client, "/api/auth/check-phone?phone=010-9999-0003")
    assert chk["available"] is False


def test_find_and_reset_password(client):
    code, data = api_post(client, "/api/auth/find-password", {"phone": "010-1234-1234"})
    assert code == 200 and data["found"]
    code, bad = api_post(client, "/api/auth/reset-password", {"phone": "010-1234-1234", "code": "000000", "password": "new1234"})
    assert code == 400
    code, good = api_post(client, "/api/auth/reset-password", {"phone": "010-1234-1234", "code": "123456", "password": "new1234"})
    assert code == 200
    logout(client)
    r = client.post("/api/auth/login", json={"portal": "guardian", "phone": "010-1234-1234", "password": "new1234"})
    assert r.status_code == 200


def test_unauthorized_access(client):
    r = client.get("/api/main")
    assert r.status_code == 401
    r = client.get("/api/admin/summary")
    assert r.status_code == 401


def test_demo_switch(client):
    code, data = api_post(client, "/api/demo/switch", {"role": "manager"})
    assert code == 200 and data["user"]["role"] == "manager"
    code, data = api_post(client, "/api/demo/switch", {"role": "admin"})
    assert code == 200 and data["user"]["role"] == "admin"


# ---------------------------------------------------------------- guardian main / booking


def test_main_shows_upcoming_and_active(client):
    login(client)
    code, data = api_get(client, "/api/main")
    assert code == 200
    assert data["upcoming"]["status"] == "matched"
    assert data["active"]["status"] == "in_progress"
    assert data["location"]["label"] == "아트리움"


def test_places_and_quote(client):
    login(client)
    code, data = api_get(client, "/api/places?q=삼성")
    assert code == 200 and data["results"]
    code, q = api_get(client, "/api/quote?distance_km=7.1&care_hours=3")
    assert q["quote"]["total"] == 40000
    assert q["quote"]["discount"] == 0


def test_quote_applies_coupon(client):
    login(client)
    code, coupons = api_get(client, "/api/coupons")
    cp = [c for c in coupons["coupons"] if c["code"] == "WELCOME5"][0]
    code, q = api_get(client, f"/api/quote?distance_km=7.1&care_hours=3&coupon_id={cp['id']}")
    assert q["quote"]["discount"] == 5000
    assert q["quote"]["total"] == 35000


def test_create_booking_with_coupon_and_recommended(client):
    login(client)
    code, coupons = api_get(client, "/api/coupons")
    cp = [c for c in coupons["coupons"] if c["code"] == "WELCOME5"][0]
    payload = {"booking_date": (dt.date.today() + dt.timedelta(days=4)).isoformat(), "depart_time": "10:00",
               "care_hours": 3, "treat_time": "11:00", "from_addr": "서울 강남구 언주로 211",
               "to_addr": "서울 강남구 일원로 81", "home_addr": "서울 강남구 대치동 123-12",
               "distance_km": 6.1, "coupon_id": cp["id"], "wheelchair": "없음", "request_note": "테스트"}
    code, data = api_post(client, "/api/bookings", payload)
    assert code == 200, data
    b = data["booking"]
    assert b["status"] == "received"
    assert b["discount"] == 5000
    assert b["total"] == b["amount"] - 5000
    assert len(data["recommended"]) >= 2
    code, cs = api_get(client, "/api/coupons")
    used = [c for c in cs["coupons"] if c["id"] == cp["id"]][0]
    assert used["used"] == 1


def test_booking_validation(client):
    login(client)
    code, data = api_post(client, "/api/bookings", {"booking_date": ""})
    assert code == 400


def test_cancel_booking_24h_before_refunds(client):
    login(client)
    code, data = api_get(client, "/api/bookings?tab=active")
    b = [x for x in data["bookings"] if x["status"] == "matched"][0]
    code, res = api_post(client, f"/api/bookings/{b['id']}/cancel", {"reason": "일정 변경"})
    assert code == 200
    assert res["result"]["free_cancel"] is True
    assert res["result"]["refund"] == b["total"]


def test_cancel_booking_within_24h_partial_refund(client):
    """24시간 미만 ~ 2시간 전 이상 취소는 50% 환불 (v2 3단계 경계 정책)."""
    login(client)
    when = dt.datetime.now() + dt.timedelta(hours=10)
    payload = {"booking_date": when.date().isoformat(), "depart_time": when.strftime("%H:%M"), "care_hours": 3,
               "from_addr": "A", "to_addr": "B", "home_addr": "C", "distance_km": 3}
    code, data = api_post(client, "/api/bookings", payload)
    bid = data["booking"]["id"]
    total = data["booking"]["total"]
    code, res = api_post(client, f"/api/bookings/{bid}/cancel", {"reason": "급한 일"})
    assert code == 200
    assert res["result"]["free_cancel"] is False
    assert res["result"]["refund_rate"] == 50
    assert res["result"]["refund"] == round(total * 0.5)


def test_cancel_booking_within_2h_no_refund(client):
    """2시간 전 미만 취소는 환불 불가(0%) — 경계는 '미만'."""
    login(client)
    when = dt.datetime.now() + dt.timedelta(minutes=90)
    payload = {"booking_date": when.date().isoformat(), "depart_time": when.strftime("%H:%M"), "care_hours": 3,
               "from_addr": "A", "to_addr": "B", "home_addr": "C", "distance_km": 3}
    code, data = api_post(client, "/api/bookings", payload)
    bid = data["booking"]["id"]
    code, res = api_post(client, f"/api/bookings/{bid}/cancel", {"reason": "급한 일"})
    assert code == 200
    assert res["result"]["free_cancel"] is False
    assert res["result"]["refund_rate"] == 0
    assert res["result"]["refund"] == 0


def test_hire_flow_and_chat_created(client):
    login(client)
    code, data = api_get(client, "/api/bookings?tab=active")
    b = [x for x in data["bookings"] if x["status"] == "received"][0]
    code, apps = api_get(client, f"/api/bookings/{b['id']}/applicants")
    assert len(apps["applicants"]) >= 3
    mid = apps["applicants"][1]["id"]
    code, hired = api_post(client, f"/api/bookings/{b['id']}/hire", {"manager_id": mid})
    assert code == 200
    assert hired["booking"]["status"] == "matched"
    assert hired["booking"]["manager_id"] == mid
    code, chats = api_get(client, "/api/chats")
    assert any(c["other"]["id"] == mid for c in chats["chats"])


def test_hire_requires_application(client):
    login(client)
    code, data = api_get(client, "/api/bookings?tab=active")
    b = [x for x in data["bookings"] if x["status"] == "received"][0]
    code, res = api_post(client, f"/api/bookings/{b['id']}/hire", {"manager_id": 999})
    assert code == 400 and res["code"] == "not_applicant"


def test_live_location(client):
    login(client)
    code, data = api_get(client, "/api/main")
    bid = data["active"]["id"]
    code, live = api_get(client, f"/api/live/{bid}")
    assert code == 200
    assert live["manager"]["id"] == live["booking"]["manager_id"]
    assert len(live["progress"]) == 3


def test_review_flow(client):
    login(client)
    code, data = api_get(client, "/api/bookings?tab=done")
    b = [x for x in data["bookings"] if x["status"] == "completed" and not x["has_review"]]
    if not b:
        # create a completed booking by completing the in-progress one
        b = [x for x in data["bookings"] if x["status"] == "completed"][0]
        return
    code, rv = api_post(client, f"/api/bookings/{b[0]['id']}/review", {"rating": 5, "body": "좋았습니다"})
    assert code == 200


def test_patients_add_and_link(client):
    login(client)
    code, data = api_post(client, "/api/patients", {"name": "김환자", "phone": "010-1111-2222"})
    assert code == 200 and len(data["patients"]) >= 3
    code, bad = api_post(client, "/api/patients", {"name": "김환자", "code": "NOPE"})
    assert code == 400 and bad["code"] == "invalid_code"


def test_patient_linking_by_code(client):
    login(client)
    # PT-1002 belongs to the same guardian in seed; create a new self account and link
    logout(client)
    api_post(client, "/api/auth/signup", {"portal": "guardian", "name": "환자본인", "phone": "010-9999-7777",
                                          "password": "abc1234", "account_type": "self", "required_terms": True})
    code, data = api_post(client, "/api/patients", {"name": "성춘향", "code": "PT-1001"})
    assert code == 200 and data.get("linked") is True


def test_cards_add_and_delete(client):
    login(client)
    code, data = api_post(client, "/api/cards", {"number": "5555444433332222", "exp": "09/29"})
    assert code == 200 and data["brand"] == "롯데카드"
    cid = data["card"]["id"]
    res = client.delete(f"/api/cards/{cid}")
    assert res.status_code == 200 and res.get_json()["ok"]


def test_coupon_register_invalid(client):
    login(client)
    code, data = api_post(client, "/api/coupons/register", {"code": "NOPE"})
    assert code == 400 and data["code"] == "invalid_coupon"


# ---------------------------------------------------------------- community


def test_community_post_crud_and_vote(client):
    login(client)
    code, cats = api_get(client, "/api/community/categories")
    cat = cats["categories"][0]["name"]
    code, data = api_post(client, "/api/posts", {"category": cat, "sub_category": "강북삼성", "body": "테스트 게시글입니다."})
    assert code == 200
    pid = data["post"]["id"]
    code, voted = api_post(client, f"/api/posts/{pid}/vote", {"kind": "like"})
    assert voted["likes"] == 1
    code, cm = api_post(client, f"/api/posts/{pid}/comments", {"body": "댓글"})
    assert code == 200
    cid = cm["comment"]["id"]
    code, reply = api_post(client, f"/api/posts/{pid}/comments", {"body": "대댓글", "parent_id": cid})
    assert code == 200
    code, detail = api_get(client, f"/api/posts/{pid}")
    assert len(detail["comments"]) == 2
    code, search = api_get(client, "/api/posts?q=테스트")
    assert any(p["id"] == pid for p in search["posts"])


def test_report_creates_record(client):
    login(client)
    code, data = api_post(client, "/api/reports", {"target_type": "post", "target_id": 1, "reason": "기타", "detail": "test"})
    assert code == 200 and data["report_id"]


def test_searches_record(client):
    login(client)
    api_post(client, "/api/searches", {"keyword": "간병인"})
    code, data = api_get(client, "/api/searches")
    assert "간병인" in data["keywords"]
    client.delete("/api/searches?keyword=간병인")
    code, data = api_get(client, "/api/searches")
    assert "간병인" not in data["keywords"]


def test_notices_faq_terms(client):
    login(client)
    code, n = api_get(client, "/api/notices")
    assert n["notices"]
    code, one = api_get(client, f"/api/notices/{n['notices'][0]['id']}")
    assert one["notice"]["title"]
    code, f = api_get(client, "/api/faqs?q=결제")
    assert f["faqs"]
    code, t = api_get(client, "/api/terms")
    assert len(t["terms"]) >= 4


# ---------------------------------------------------------------- chat


def test_chat_send_and_read(client):
    login(client)
    code, chats = api_get(client, "/api/chats")
    cid = chats["chats"][0]["id"]
    code, sent = api_post(client, f"/api/chats/{cid}/messages", {"body": "안녕하세요 테스트"})
    assert code == 200
    code, msgs = api_get(client, f"/api/chats/{cid}/messages")
    assert msgs["messages"][-1]["body"] == "안녕하세요 테스트"
    code, filtered = api_get(client, "/api/chats?filter=booking")
    assert all(c["in_progress"] for c in filtered["chats"])


def test_chat_delete(client):
    login(client)
    code, chats = api_get(client, "/api/chats")
    ids = [c["id"] for c in chats["chats"][:1]]
    code, res = api_post(client, "/api/chats/delete", {"ids": ids})
    assert res["deleted"] == 1
    code, after = api_get(client, "/api/chats")
    assert all(c["id"] not in ids for c in after["chats"])


# ---------------------------------------------------------------- gigs


def test_gig_create_and_hire(client):
    login(client)
    code, data = api_post(client, "/api/gigs", {
        "start_date": (dt.date.today() + dt.timedelta(days=5)).isoformat(),
        "end_date": (dt.date.today() + dt.timedelta(days=9)).isoformat(),
        "start_time": "09:00", "end_time": "18:00", "patient_name": "성춘향",
        "patient_gender": "여성", "patient_age": "80대", "place": "병원",
        "hospital": "강남세브란스병원", "address": "서울시 서초구", "daily_rate": 150000})
    assert code == 200
    gid = data["gig"]["id"]
    # other managers' applications exist only for seeded gig; apply here via manager flow later
    code, g = api_get(client, f"/api/gigs/{gid}")
    assert g["gig"]["status"] == "received"


def test_gig_rate_fixed(client):
    login(client)
    code, data = api_post(client, "/api/gigs", {
        "start_date": "2026-12-20", "end_date": "2026-12-21", "start_time": "09:00", "end_time": "18:00",
        "patient_name": "성춘향", "daily_rate": 999999})
    assert code == 400 and data["code"] == "rate_fixed"


def test_gig_hire_and_cancel(client):
    login(client)
    code, h = api_get(client, "/api/history?tab=active")
    gigs = [i for i in h["items"] if i["kind"] == "gig" and i["status"] == "received"]
    if not gigs:
        pytest.skip("no open gig")
    gid = gigs[0]["id"]
    code, g = api_get(client, f"/api/gigs/{gid}")
    mid = g["applicants"][0]["id"]
    code, hired = api_post(client, f"/api/gigs/{gid}/hire", {"manager_id": mid})
    assert code == 200 and hired["gig"]["status"] == "matched"
    code, cancelled = api_post(client, f"/api/gigs/{gid}/cancel", {"reason": "사정"})
    assert cancelled["gig"]["status"] == "cancelled"


# ---------------------------------------------------------------- manager portal


def test_manager_feed_and_apply(client):
    login(client, "manager", "010-2222-3333")
    code, feed = api_get(client, "/api/manager/feed?type=walk")
    assert code == 200 and feed["items"]
    job = [i for i in feed["items"] if not i["applied"]][0]
    code, res = api_post(client, f"/api/manager/jobs/walk/{job['id']}/apply")
    assert code == 200 and res["applied"] is True
    code, again = api_post(client, f"/api/manager/jobs/walk/{job['id']}/apply")
    assert again["code"] == "already"
    code, feed2 = api_get(client, "/api/manager/feed?type=care")
    assert feed2["items"]


def test_manager_booking_flow(client):
    login(client, "manager", "010-3333-4444")
    code, data = api_get(client, "/api/manager/bookings?tab=active")
    b = [x for x in data["items"] if x["status"] == "matched"]
    bid = b[0]["id"] if b else data["items"][0]["id"]
    code, res = api_post(client, f"/api/manager/bookings/{bid}/status", {"status": "pickup", "lat": 37.48, "lng": 126.95})
    assert code == 200
    assert res["booking"]["pickup_at"]
    code, res2 = api_post(client, f"/api/manager/bookings/{bid}/status", {"status": "arrived", "lat": 37.49, "lng": 127.06})
    assert res2["booking"]["arrive_at"]
    code, res3 = api_post(client, f"/api/manager/bookings/{bid}/status", {"status": "returned", "lat": 37.48, "lng": 126.95})
    assert res3["booking"]["return_at"]
    code, rev = api_get(client, "/api/manager/revenue")
    assert rev["settlements"]


def test_manager_cannot_touch_other_booking(client):
    login(client, "manager", "010-4444-5555")
    code, res = api_post(client, "/api/manager/bookings/2/status", {"status": "pickup"})
    assert code == 403


def test_manager_grade_schedule_revenue(client):
    login(client, "manager", "010-3333-4444")
    code, g = api_get(client, "/api/manager/grade")
    assert g["grade"] in ("일반", "프로", "베스트")
    assert "criteria" in g
    code, s = api_get(client, "/api/manager/schedule")
    assert "events" in s
    code, r = api_get(client, "/api/manager/revenue")
    assert r["available"] >= 0
    code, w = api_post(client, "/api/manager/withdraw", {"amount": 1000})
    assert code == 200 and w["requested"] == 1000


def test_manager_account_register(client):
    login(client, "manager", "010-2222-3333")
    code, data = api_post(client, "/api/manager/account", {"bank": "신한은행", "account_no": "111-222-333", "account_holder": "윤지영"})
    assert code == 200 and data["bank"]["bank"] == "신한은행"


def test_manager_region_change(client):
    login(client, "manager", "010-2222-3333")
    code, data = client.patch("/api/manager/profile", json={"region": "경기"}).get_json(), None
    code, feed = api_get(client, "/api/manager/feed")
    assert feed["my_region"] == "경기"


def test_manager_return_error(client):
    login(client, "manager", "010-3333-4444")
    code, data = api_get(client, "/api/manager/bookings?tab=active")
    bid = data["items"][0]["id"]
    code, res = api_post(client, f"/api/manager/bookings/{bid}/return-error", {"reason": "환자 위치 이탈"})
    assert code == 200 and res["received"]


def test_manager_care_start_end(client):
    login(client, "manager", "010-3333-4444")
    code, data = api_get(client, "/api/manager/bookings")
    gigs = [i for i in data["items"] if i.get("kind") == "gig"]
    if not gigs:
        pytest.skip("no gig for manager")
    gid = gigs[0]["id"]
    code, res = api_post(client, f"/api/manager/gigs/{gid}/care", {"action": "end"})
    assert code == 200


# ---------------------------------------------------------------- admin


def test_admin_summary(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_get(client, "/api/admin/summary")
    assert code == 200
    assert data["stats"]["members"] >= 3
    assert len(data["series"]) == 12
    assert data["recent_bookings"]


def test_admin_members_filter_and_status(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_get(client, "/api/admin/members?type=self")
    assert all(m["account_type"] == "self" for m in data["members"])
    uid = data["members"][0]["id"]
    code, res = api_post(client, f"/api/admin/members/{uid}/status", {"status": "suspended"})
    assert res["user"]["status"] == "suspended"


def test_admin_member_detail(client):
    login(client, "admin", "admin", "admin123")
    code, m = api_get(client, "/api/admin/members/1")
    assert m["member"]["patients"]


def test_admin_issue_coupon(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_post(client, "/api/admin/coupons", {"user_ids": [1, 2], "discount_type": "amount",
                                                         "discount_value": 3000, "min_amount": 20000, "end_date": "2027-01-01"})
    assert code == 200 and len(data["issued"]) == 2


def test_admin_manager_approve(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_get(client, "/api/admin/managers")
    pending = [m for m in data["managers"] if not m["approved"]]
    assert pending
    code, res = api_post(client, f"/api/admin/managers/{pending[0]['id']}/status", {"action": "approve"})
    assert res["manager"]["approved"] is True
    code, res2 = api_post(client, f"/api/admin/managers/{pending[0]['id']}/status", {"action": "suspend"})
    assert res2["status"] == "suspended"


def test_admin_settings_change_affects_quote(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_post(client, "/api/admin/settings", {"base_fare": 35000, "fee_rate": 12})
    assert data["settings"]["base_fare"] == "35000"
    logout(client)
    login(client)
    code, q = api_get(client, "/api/quote?distance_km=0&care_hours=3")
    assert q["quote"]["total"] == 35000


def test_admin_booking_and_gig_detail(client):
    login(client, "admin", "admin", "admin123")
    code, b = api_get(client, "/api/admin/bookings")
    assert b["bookings"]
    code, d = api_get(client, f"/api/admin/bookings/{b['bookings'][0]['id']}")
    assert d["booking"]
    code, g = api_get(client, "/api/admin/gigs")
    assert g["gigs"]
    code, gd = api_get(client, f"/api/admin/gigs/{g['gigs'][0]['id']}")
    assert gd["gig"]


def test_admin_cancel_booking(client):
    login(client, "admin", "admin", "admin123")
    code, b = api_get(client, "/api/admin/bookings?status=received")
    bid = b["bookings"][0]["id"]
    code, res = api_post(client, f"/api/admin/bookings/{bid}/cancel", {"reason": "관리자 취소"})
    assert res["cancelled"]


def test_admin_post_and_comment_delete(client):
    login(client, "admin", "admin", "admin123")
    code, p = api_get(client, "/api/admin/posts")
    pid = p["posts"][0]["id"]
    code, d = api_get(client, f"/api/admin/posts/{pid}")
    assert d["comments"] is not None
    code, res = api_post(client, f"/api/admin/posts/{pid}/delete")
    assert res["deleted"]
    logout(client)
    login(client)
    code, app_view = api_get(client, f"/api/posts/{pid}")
    assert app_view["post"] is None and app_view["deleted"]


def test_admin_review_delete(client):
    login(client, "admin", "admin", "admin123")
    code, r = api_get(client, "/api/admin/reviews")
    rid = r["reviews"][0]["id"]
    code, res = api_post(client, f"/api/admin/reviews/{rid}/delete")
    assert res["deleted"]


def test_admin_payment_cancel(client):
    login(client, "admin", "admin", "admin123")
    code, p = api_get(client, "/api/admin/payments?status=paid")
    pid = p["payments"][0]["id"]
    code, res = api_post(client, f"/api/admin/payments/{pid}/cancel", {"reason": "고객 요청"})
    assert res["cancelled"]


def test_admin_settlement_approve(client):
    login(client, "admin", "admin", "admin123")
    code, s = api_get(client, "/api/admin/settlements?status=pending")
    ids = [x["id"] for x in s["settlements"]]
    assert ids
    code, res = api_post(client, "/api/admin/settlements/approve", {"ids": ids})
    assert res["approved"] == len(ids)


def test_admin_incentive_setting_and_approve(client):
    login(client, "admin", "admin", "admin123")
    code, s = api_post(client, "/api/admin/settings", {"incentive_pro": 4, "incentive_best": 6})
    assert s["settings"]["incentive_pro"] == "4"
    code, inc = api_get(client, "/api/admin/incentives")
    ids = [x["id"] for x in inc["incentives"] if x["status"] == "pending"][:1]
    if ids:
        code, res = api_post(client, "/api/admin/incentives/approve", {"ids": ids})
        assert res["approved"] == 1


def test_admin_reports(client):
    login(client, "admin", "admin", "admin123")
    api_post(client, "/api/reports", {"target_type": "comment", "target_id": 1, "reason": "기타"})
    code, r = api_get(client, "/api/admin/reports")
    assert r["reports"]
    rid = r["reports"][0]["id"]
    code, res = api_post(client, f"/api/admin/reports/{rid}/resolve", {"status": "done"})
    assert res["resolved"]


def test_admin_content_crud(client):
    login(client, "admin", "admin", "admin123")
    code, n = api_post(client, "/api/admin/notices", {"title": "테스트 공지", "body": "내용", "visible": True})
    nid = n["notice"]["id"]
    code, n2 = api_post(client, "/api/admin/notices", {"id": nid, "title": "수정 공지", "body": "수정", "visible": False})
    assert n2["notice"]["title"] == "수정 공지"
    code, f = api_post(client, "/api/admin/faqs", {"question": "질문?", "answer": "답변", "visible": True})
    assert f["faq"]["id"]
    code, t = api_post(client, "/api/admin/terms", {"type": "서비스이용약관", "title": "약관", "body": "내용"})
    tid = t["term"]["id"]
    code, t2 = api_post(client, "/api/admin/terms", {"id": tid, "title": "약관", "body": "개정"})
    assert t2["term"]["version"] == "1.1"


def test_admin_messenger(client):
    login(client, "admin", "admin", "admin123")
    code, m = api_get(client, "/api/admin/messenger")
    assert m["chats"]
    cid = m["chats"][0]["id"]
    code, res = api_post(client, f"/api/admin/messenger/{cid}", {"body": "관리자 답변입니다."})
    assert res["message"]["body"] == "관리자 답변입니다."
    code, msgs = api_get(client, f"/api/admin/messenger/{cid}")
    assert msgs["messages"][-1]["sender_role"] == "admin"


def test_admin_accounts(client):
    login(client, "admin", "admin", "admin123")
    code, data = api_post(client, "/api/admin/accounts", {"name": "운영자2", "email": "ops2", "password": "ops1234"})
    assert code == 200
    uid = data["account"]["id"]
    code, res = api_post(client, f"/api/admin/accounts/{uid}/reset-password")
    assert res["temp_password"].startswith("temp")
    code, acc = api_get(client, "/api/admin/accounts")
    assert any(a["email"] == "ops2" for a in acc["accounts"])


def test_admin_notifications(client):
    login(client, "admin", "admin", "admin123")
    code, n = api_get(client, "/api/admin/notifications")
    assert "notifications" in n
    if n["notifications"]:
        code, res = api_post(client, f"/api/notifications/{n['notifications'][0]['id']}/read")
        assert res["ok"]


def test_admin_requires_admin_role(client):
    login(client)  # guardian
    r = client.get("/api/admin/summary")
    assert r.status_code == 401
