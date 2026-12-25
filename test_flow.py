"""단계 1 전체 흐름 + 보안 자동 시험 (로컬 전용, 배포 주소 아님)."""
import os, subprocess, time, json, urllib.request, urllib.error, sys, tempfile
env = {**os.environ, "PORT": "18101", "SQLITE_PATH": tempfile.mktemp(suffix=".db")}
env["ADMIN_PASSWORD"]="local-test-only"; env.pop("DATABASE_URL", None)
proc = subprocess.Popen([sys.executable, "server.py"], cwd=os.path.dirname(os.path.abspath(__file__)), env=env)
B = "http://127.0.0.1:18101"; results = []
def req(method, path, data=None, cookie=None, raw=False):
    r = urllib.request.Request(B + path, method=method,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            body = resp.read()
            return resp.status, (body if raw else json.loads(body or b"{}")), resp.headers
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, (body if raw else json.loads(body or b"{}")), e.headers
def check(name, cond): results.append(bool(cond)); print(("PASS" if cond else "FAIL"), name)
def login(phone):
    s, b, h = req("POST", "/api/auth/login", {"phone": phone, "password": "1234"})
    return h.get("Set-Cookie", "").split(";")[0]
try:
    for _ in range(60):
        try:
            with urllib.request.urlopen(B + "/healthz", timeout=2) as r:
                if r.status == 200: break
        except Exception: time.sleep(0.5)
    # 보안 헤더
    s, b, h = req("GET", "/", raw=True)
    check("보안 헤더", h.get("X-Content-Type-Options") == "nosniff" and h.get("X-Frame-Options"))
    g = login("010-1234-1234"); m = login("010-2222-3333")
    # 사칭 이름 가입 거부
    s, b, _ = req("POST", "/api/auth/signup", {"name": "관리자", "phone": "010-7777-0001", "password": "test1234"})
    check("사칭 이름 가입 거부", s == 400)
    # 금액 조작 거부 + 서버 금액
    s, b, _ = req("POST", "/api/bookings", {"booking_date": "2099-02-01", "distance_km": 7.1, "care_hours": 3, "amount": 100}, g)
    check("금액 조작 결제 거부", s == 400)
    payload = {"booking_date": "2099-02-01", "depart_time": "09:00", "distance_km": 7.1, "care_hours": 3,
               "from_addr": "서울특별시 관악구 봉천동 1234-12", "to_addr": "서울 서초구 반포대로 222 서울성모병원",
               "home_addr": "서울특별시 관악구 봉천동 1234-12", "patient_name": "성춘향",
               "manager_id": 2, "status": "completed", "idempotency_key": "flow-1"}
    s, b, _ = req("POST", "/api/bookings", payload, g)
    bid = b["booking"]["id"]
    check("예약 생성(서버 금액·상태 강제)", s == 201 and b["booking"]["status"] == "received"
          and b["booking"]["manager_id"] is None and b["booking"]["amount"] == b["booking"]["quote_snapshot"]["total"])
    check("추천 매니저 반환", len(b.get("recommended") or []) > 0)
    s, b2, _ = req("POST", "/api/bookings", payload, g)
    check("같은 요청 재전송 시 중복 생성 없음", b2["booking"]["id"] == bid)
    # 고용 전 매니저 피드 마스킹
    s, b, _ = req("GET", "/api/manager/feed", cookie=m)
    item = next((x for x in b["items"] if x["id"] == bid), {})
    check("고용 전 환자·주소 마스킹", item.get("privacy_masked") and "1234-12" not in json.dumps(item, ensure_ascii=False)
          and item.get("patient", {}).get("phone") == "")
    # 다른 보호자 접근 차단
    s, b, h = req("POST", "/api/auth/signup", {"name": "다른보호자", "phone": "010-7777-0002", "password": "test1234"})
    g2 = h.get("Set-Cookie", "").split(";")[0]
    s, b, _ = req("GET", f"/api/bookings/{bid}", cookie=g2); check("남의 예약 조회 차단", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid}/cancel", {}, g2); check("남의 예약 취소 차단", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, g2); check("남의 예약 고용 차단", s == 403)
    # 지원(중복 방지) -> 보호자 지원자 확인 -> 고용 -> 다른 지원자 마감
    s, b, _ = req("POST", f"/api/manager/jobs/booking/{bid}/apply", {}, m); check("매니저 지원", s == 200)
    s, b, _ = req("POST", f"/api/manager/jobs/booking/{bid}/apply", {}, m)
    s, b, _ = req("GET", f"/api/bookings/{bid}", cookie=g)
    check("지원자 목록 표시(중복 없음)", len(b.get("applications") or []) == 1)
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, g)
    check("보호자 고용", s == 200 and b["booking"]["status"] == "matched")
    s, b, _ = req("GET", f"/api/bookings/{bid}/applicants", cookie=g)
    check("고용 후 지원 상태 hired", b["applicants"] and b["applicants"][0]["application_status"] == "hired")
    # 진행 단계
    for step in ("pickup", "arrived", "exam_start", "exam_end", "returned"):
        s, b, _ = req("POST", f"/api/manager/bookings/{bid}/status", {"status": step}, m)
    check("픽업→귀가 단계·완료·최종금액", s == 200 and b["booking"]["status"] == "completed"
          and b["booking"]["pickup_at"] and b["booking"]["return_at"] and b["booking"]["final_amount"] >= b["booking"]["amount"])
    s, b, _ = req("POST", f"/api/manager/bookings/{bid}/status", {"status": "returned"}, m)
    check("같은 단계 재전송 멱등", s == 200)
    # 완료 확인 금액 조작 거부 + 정상 확인(멱등)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {"amount": 1}, g)
    check("완료 확인 금액 조작 거부", s == 400)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {}, g); check("보호자 완료 확인", s == 200)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {}, g); check("완료 확인 재전송 멱등", s == 200)
    # 리뷰 + 평점 반영 + 중복 거부
    s, b, _ = req("POST", f"/api/bookings/{bid}/review", {"rating": 5, "body": "좋았어요"}, g)
    check("리뷰 등록", s == 201)
    s, b, _ = req("POST", f"/api/bookings/{bid}/review", {"rating": 1}, g)
    check("리뷰 중복 거부", s == 409)
    s, b, _ = req("GET", "/api/managers/2", cookie=g)
    check("평점 반영", b["manager"]["review_count"] >= 1 and b["manager"]["rating"] > 0)
    s, b, _ = req("POST", f"/api/manager/bookings/{bid}/report", {"summary": "진료 완료\n다음 외래 예약", "precautions": "복약 주의"}, m)
    check("진료 리포트 저장", s == 201 and b["report"]["lines"])
    s, b, _ = req("GET", f"/api/bookings/{bid}", cookie=g)
    check("보호자 리포트 열람", bool(b.get("report")))
    # 채팅 참여자 검사
    s, b, _ = req("POST", "/api/chats/open", {"other_id": 2, "booking_id": bid}, g)
    cid = b["chat_id"]
    s, b, _ = req("GET", f"/api/chats/{cid}/messages", cookie=g2)
    check("남의 채팅 차단", s == 403)
    # 관리자 요금 설정 저장 (데모 스위치 불가 환경이면 건너뜀 표시)
    s, b, h = req("POST", "/api/auth/login", {"portal": "admin", "phone": "admin", "password": "local-test-only"})
    adm = h.get("Set-Cookie", "").split(";")[0]
    req("POST", "/api/admin/settings", {"base_fare": "31000"}, adm)
    s, b, _ = req("GET", "/api/admin/settings", cookie=adm)
    check("관리자 요금 설정 저장", b["settings"]["base_fare"] == "31000")
    s, b, _ = req("GET", "/api/quote?distance_km=0&care_hours=3", cookie=g)
    check("견적에 설정 요금 반영", b["quote"]["base_fare"] == 31000)
    print(f"\n{sum(results)}/{len(results)} PASS")
    sys.exit(0 if all(results) else 1)
finally:
    proc.terminate()
