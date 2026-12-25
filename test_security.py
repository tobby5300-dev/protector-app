"""protector-app 무료 보안·정합성 업그레이드 자동 시험 (로컬 전용, 배포 주소 아님).

검증 범위:
- 보안 응답 헤더 / CSP
- 데모 개인정보 입력 금지 안내
- 사칭 이름(관리자·admin·운영자 등) 가입·수정 차단
- 매니저 자격·보험·평점 자기 위조 차단
- 금액 조작·타인 환자/카드/쿠폰 참조 차단, 서버 금액 저장
- 고용 전 환자 정보·정확한 주소 마스킹 (예약·구인·지원 응답)
- 타인 주문 승인(고용·완료·취소·리뷰) 거절
- 중복 승인 멱등성(예약 생성·고용·완료) + 결제 원장 1건 + 알림 1회
- 동시 고용 요청에도 1회만 처리(트랜잭션 직렬화)
- 정지 회원의 기존 세션·로그인·예약·지원·고용 차단
- 데모 역할 전환으로 관리자 승격 차단
- 리뷰·첨부 사진 소유권 및 사용자별 업로드 개수 제한
"""
import os, subprocess, time, json, urllib.request, urllib.error, sys, tempfile, sqlite3, threading
HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = tempfile.mktemp(suffix=".db")
PORT = "18107"
env = {**os.environ, "PORT": PORT, "SQLITE_PATH": DB_PATH}
env["ADMIN_PASSWORD"] = "local-test-only"
env.pop("DATABASE_URL", None); env.pop("KAKAO_REST_API_KEY", None)
proc = subprocess.Popen([sys.executable, "server.py"], cwd=HERE, env=env)
B = f"http://127.0.0.1:{PORT}"
results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name)


def req(method, path, data=None, cookie=None, raw=False, headers=None):
    h = {"Content-Type": "application/json", "Accept-Encoding": "identity", **(headers or {})}
    if cookie: h["Cookie"] = cookie
    r = urllib.request.Request(B + path, method=method,
        data=json.dumps(data).encode() if data is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            body = resp.read()
            return resp.status, (body if raw else json.loads(body or b"{}")), resp.headers
    except urllib.error.HTTPError as e:
        body = e.read()
        try: parsed = body if raw else json.loads(body or b"{}")
        except Exception: parsed = body
        return e.code, parsed, e.headers


def req_multipart(path, fields, files, cookie):
    boundary = "----protectorTestBoundary7MA4YWxk"
    chunks = []
    for k, v in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for name, filename, content, ctype in files:
        chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                       f"Content-Type: {ctype}\r\n\r\n").encode() + content + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    r = urllib.request.Request(B + path, method="POST", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Cookie": cookie})
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def login(phone, password="1234", portal=None):
    d = {"phone": phone, "password": password}
    if portal: d["portal"] = portal
    s, b, h = req("POST", "/api/auth/login", d)
    return s, h.get("Set-Cookie", "").split(";")[0], b


def docs(coll):
    con = sqlite3.connect(DB_PATH)
    try:
        rows = con.execute("SELECT id, data FROM docs WHERE coll=?", (coll,)).fetchall()
        return [json.loads(r[1]) for r in rows]
    finally:
        con.close()


def order_payments(order_id):
    return [p for p in docs("payments") if p.get("order_type") == "booking" and str(p.get("order_id")) == str(order_id)]


def notif_count(user_id, title):
    return sum(1 for n in docs("notifications") if n.get("user_id") == user_id and n.get("title") == title)


try:
    for _ in range(60):
        try:
            with urllib.request.urlopen(B + "/healthz", timeout=2) as r:
                if r.status == 200: break
        except Exception:
            time.sleep(0.5)

    # ---------- 1) 보안 응답 헤더 / CSP ----------
    s, body, h = req("GET", "/", raw=True)
    csp = h.get("Content-Security-Policy", "")
    check("보안 헤더: nosniff", h.get("X-Content-Type-Options") == "nosniff")
    check("보안 헤더: X-Frame-Options", h.get("X-Frame-Options") in ("SAMEORIGIN", "DENY"))
    check("보안 헤더: Referrer-Policy strict-origin-when-cross-origin",
          h.get("Referrer-Policy") == "strict-origin-when-cross-origin")
    check("보안 헤더: CSP(default-src 'self'·frame-ancestors)",
          "default-src 'self'" in csp and "frame-ancestors 'self'" in csp and "object-src 'none'" in csp)
    check("보안 헤더: CSP에 unsafe-eval 없음", "unsafe-eval" not in csp and "script-src 'self'" in csp)
    s, body, h = req("GET", "/api/me")
    check("API 401 응답에도 보안 헤더·CSP 적용", s == 401 and h.get("X-Content-Type-Options") == "nosniff"
          and "Content-Security-Policy" in h)
    s, body, h = req("POST", "/api/auth/login", {"phone": "bad", "password": "x"})
    check("로그인 응답에도 보안 헤더 적용", h.get("X-Frame-Options") in ("SAMEORIGIN", "DENY")
          and "Content-Security-Policy" in h)
    s, body, h = req("GET", "/", raw=True, headers={"X-Forwarded-Proto": "https"})
    check("HTTPS(X-Forwarded-Proto) 시 HSTS", "max-age=31536000" in (h.get("Strict-Transport-Security") or ""))

    # ---------- 2) 데모 개인정보 입력 금지 안내 ----------
    s, g1, b = login("010-1234-1234")
    check("보호자 로그인", s == 200 and g1)
    check("로그인 응답에 개인정보 입력 금지 안내", "실제 이름·병명·주소" in (b.get("demo_notice") or ""))
    s, b, _ = req("GET", "/api/trust")
    check("신뢰 정보에 데모 개인정보 안내", "실제 이름·병명·주소" in (b.get("demo_privacy_notice") or ""))
    s, js, _ = req("GET", "/static/js/common.js", raw=True)
    check("로그인/배너 문구에 개인정보 입력 금지 안내(common.js)",
          "실제 이름·병명·주소" in js.decode("utf-8", "ignore") and "입력하지 마세요" in js.decode("utf-8", "ignore"))
    s, js, _ = req("GET", "/static/js/admin.js", raw=True)
    check("관리자 배너에도 개인정보 입력 금지 안내", "실제 이름·병명·주소" in js.decode("utf-8", "ignore"))

    # ---------- 3) 사칭 이름 가입·수정 제한 ----------
    bad_names = ["관리자", "admin", "운영자", "Admin", "관 리 자", "프로텍터", "system", "어드민", "root", "고객센터"]
    for i, nm in enumerate(bad_names):
        s, b, _ = req("POST", "/api/auth/signup",
                      {"portal": "guardian", "name": nm, "phone": f"010-5550-{i:04d}", "password": "test1234"})
        check(f"사칭 이름 가입 거부: {nm}", s == 400)
    s, b, _ = req("POST", "/api/auth/signup",
                  {"portal": "guardian", "name": "정상이름", "guardian_name": "관리자", "phone": "010-5550-9001", "password": "test1234"})
    check("보호자명에 사칭 이름 거부", s == 400)
    s, b, h = req("POST", "/api/auth/signup",
                  {"portal": "guardian", "name": "김철수", "phone": "010-5550-9002", "password": "test1234"})
    check("정상 이름 가입 허용", s == 201 and h.get("Set-Cookie"))
    new_cookie = h.get("Set-Cookie", "").split(";")[0]
    s, b, _ = req("PATCH", "/api/me", {"name": "운영자"}, new_cookie)
    check("이름 수정 시 사칭 이름 거부", s == 400)
    s, b, _ = req("PATCH", "/api/me", {"guardian_name": "admin"}, new_cookie)
    check("보호자명 수정 시 사칭 이름 거부", s == 400)
    s, b, _ = req("PATCH", "/api/me", {"name": "김철수2"}, new_cookie)
    check("정상 이름 수정 허용", s == 200)

    # ---------- 4) 매니저 프로필 자기 위조(자격·보험·평점) 차단 ----------
    s, m5, _ = login("010-5555-6666")
    check("매니저5 로그인", s == 200 and m5)
    s, b, _ = req("PATCH", "/api/manager/profile",
                  {"credential_status": "verified", "insurance_status": "verified", "approved": True, "rating": 5, "penalty": 0}, m5)
    check("매니저 자격·보험·평점 자기 위조 거부", s == 400)
    s, b, _ = req("GET", "/api/me", cookie=m5)
    prof = b["user"]["profile"]
    check("위조 시도 후 자격·평점 그대로", prof["credential_status"] == "unverified" and prof["insurance_status"] == "unverified"
          and prof["rating"] == 4.1)
    s, b, _ = req("PATCH", "/api/manager/profile", {"activity_name": "관리자"}, m5)
    check("활동명에 사칭 이름 거부", s == 400)
    s, b, _ = req("PATCH", "/api/manager/profile", {"intro": "친절하게 모시겠습니다."}, m5)
    check("허용된 프로필 항목 수정", s == 200 and b["profile"]["intro"] == "친절하게 모시겠습니다.")

    s, m2, _ = login("010-2222-3333")
    check("매니저2 로그인", s == 200 and m2)
    s, m3, _ = login("010-3333-4444")
    check("매니저3 로그인", s == 200 and m3)
    s, adm, _ = login("admin", "local-test-only", "admin")
    check("관리자 로그인", s == 200 and adm)
    s, g7, _ = login("010-7777-6666")
    check("보호자7 로그인", s == 200 and g7)

    # ---------- 5) 금액 조작·타인 자원 참조 차단 ----------
    base_payload = {"booking_date": "2099-02-01", "depart_time": "09:00", "distance_km": 12.4, "care_hours": 3}
    s, qr, _ = req("GET", "/api/quote?distance_km=12.4&care_hours=3", cookie=g1)
    quote_total = qr["quote"]["total"]
    check("견적 조회", s == 200 and quote_total > 0)
    for bad_amt in (100, "abc", -1, quote_total + 1, 100.5):
        s, b, _ = req("POST", "/api/bookings", {**base_payload, "amount": bad_amt}, g1)
        check(f"금액 조작 결제 거부(amount={bad_amt!r})", s == 400)
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "patient_id": 99999}, g1)
    check("없는 환자 ID 예약 거부", s == 403)
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "card_id": 99999}, g1)
    check("본인 카드 아님 거부", s == 400)
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "coupon_id": 99999}, g1)
    check("본인 쿠폰 아님 거부", s == 400)
    # 보호자7이 만든 환자를 보호자1이 예약에 끌어쓰기 시도
    s, b, _ = req("POST", "/api/patients", {"name": "타인환자", "address": "서울 강남구 테헤란로 1"}, g7)
    other_pid = b["patient"]["id"]
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "patient_id": other_pid, "amount": quote_total}, g1)
    check("타인 환자 ID 예약 차단(개인정보 접근 방지)", s == 403)
    # 보호자1 소유 쿠폰 id=1을 보호자7이 사용 시도
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "coupon_id": 1, "amount": quote_total}, g7)
    check("타인 쿠폰 사용 차단", s == 400)

    # 정상 예약 생성: 서버 견적 금액과 일치해야 통과
    payload = {**base_payload, "amount": quote_total, "patient_id": 2, "patient_name": "홍판서", "from_addr": "서울특별시 관악구 봉천동 9876-54",
               "home_addr": "서울특별시 관악구 봉천동 9876-54", "to_addr": "서울 서초구 반포대로 222 서울성모병원",
               "request_note": "휠체어 필요", "idempotency_key": "sec-idem-1"}
    s, b, _ = req("POST", "/api/bookings", payload, g1)
    B1 = b.get("booking", {}); pay1 = b.get("payment", {})
    bid = B1.get("id")
    check("정상 예약(서버 금액 저장)", s == 201 and B1.get("amount") == quote_total
          and B1.get("amount") == B1.get("quote_snapshot", {}).get("total"))
    check("예약 생성 시 결제 원장 1건 생성(승인)", pay1.get("status") == "approved" and pay1.get("amount") == quote_total
          and len(order_payments(bid)) == 1)
    s, b, _ = req("POST", "/api/bookings", payload, g1)
    check("같은 idempotency_key 재전송: 중복 주문·결제 없음",
          s == 200 and b.get("duplicate") is True and b["booking"]["id"] == bid and len(order_payments(bid)) == 1)

    # ---------- 6) 고용 전 환자 정보·정확한 주소 비공개 ----------
    s, feed, _ = req("GET", "/api/manager/feed", cookie=m2)
    item = next((x for x in feed.get("items", []) if x["id"] == bid), {})
    raw_item = json.dumps(item, ensure_ascii=False)
    check("피드: 고용 전 마스킹 표시", item.get("privacy_masked") is True)
    check("피드: 환자 이름 마스킹", item.get("patient_name") == "홍○○" and item.get("patient", {}).get("name") == "홍○○" and "홍판서" not in raw_item)
    check("피드: 정확한 주소 비공개", "9876-54" not in raw_item and "대치동 123-12" not in raw_item
          and "상세 주소는 고용 후 공개" in (item.get("from_addr") or ""))
    check("피드: 환자 전화번호·좌표 비공개", item.get("patient", {}).get("phone") == ""
          and item.get("patient", {}).get("lat") is None and "010-8765-4321" not in raw_item)
    check("피드: 주의사항·체크인 코드 비공개", item.get("request_note") == "고용 후 공개"
          and item.get("clinical_note") is None and item.get("checkin_code") is None)
    check("피드: 보호자 연락처 마스킹", "****" in (item.get("guardian", {}).get("phone") or ""))
    seed5 = next((x for x in feed.get("items", []) if x["id"] == 5), {})
    check("피드: 시드 예약(김환자)도 이름·주소 마스킹", "김환자" not in json.dumps(seed5, ensure_ascii=False)
          and "올림픽로 300" not in json.dumps(seed5, ensure_ascii=False) and seed5.get("patient_name") == "김○○")
    s, b, _ = req("GET", f"/api/bookings/{bid}", cookie=m2)
    check("고용 전 매니저의 남의 예약 상세 조회 차단", s == 403)
    s, b, _ = req("GET", f"/api/manager/jobs/booking/{bid}", cookie=m2)
    check("고용 전 지원 화면 응답도 마스킹", s == 200 and b["booking"].get("privacy_masked") is True
          and "9876-54" not in json.dumps(b, ensure_ascii=False))

    # 구인(간병) 고용 전 마스킹
    s, b, _ = req("POST", "/api/gigs",
                  {"start_date": "2099-05-01", "end_date": "2099-05-03", "patient_name": "홍판서",
                   "address": "서울특별시 송파구 백제고분로 123-45", "room": "1203호",
                   "precautions": "치매 약 주의", "note": "현관문 비밀번호 4321", "daily_rate": 160000}, g1)
    gid = b["gig"]["id"]
    s, gl, _ = req("GET", "/api/gigs", cookie=m2)
    gitem = next((x for x in gl.get("gigs", []) if x["id"] == gid), {})
    graw = json.dumps(gitem, ensure_ascii=False)
    check("구인 목록: 고용 전 이름·주소·메모 마스킹", gitem.get("privacy_masked") is True and "홍판서" not in graw
          and "123-45" not in graw and "4321" not in graw and gitem.get("room") == "고용 후 공개"
          and gitem.get("precautions") == "고용 후 공개" and gitem.get("note") == "고용 후 공개")
    s, b, _ = req("GET", f"/api/gigs/{gid}", cookie=m2)
    check("구인 상세: 고용 전 마스킹", s == 200 and b["gig"].get("privacy_masked") is True
          and "123-45" not in json.dumps(b, ensure_ascii=False))
    s, b, _ = req("POST", f"/api/gigs/{gid}/hire", {"manager_id": 2}, g1)
    check("구인 고용", s == 200 and b["gig"]["status"] == "matched")
    s, b, _ = req("POST", f"/api/gigs/{gid}/hire", {"manager_id": 2}, g1)
    check("구인 중복 고용 멱등", s == 200 and b.get("duplicate") is True)
    s, b, _ = req("GET", f"/api/gigs/{gid}", cookie=m2)
    check("고용 확정 후에는 상세 정보 공개", s == 200 and not b["gig"].get("privacy_masked") and b["gig"].get("room") == "1203호")

    # ---------- 7) 타인 주문 승인 거절 ----------
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, g7)
    check("타인 주문 고용(승인) 거절", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {}, g7)
    check("타인 주문 완료 승인 거절", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid}/cancel", {}, g7)
    check("타인 주문 취소 거절", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, m2)
    check("매니저가 직접 고용 승인 불가", s == 403)

    # ---------- 8) 중복 승인 멱등성 + 동시성 ----------
    n_before = notif_count(2, "매니저로 확정됐습니다")
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, g1)
    check("보호자 고용 승인", s == 200 and b["booking"]["status"] == "matched" and b["booking"]["manager_id"] == 2
          and not b.get("duplicate"))
    s, b, _ = req("POST", f"/api/bookings/{bid}/hire", {"manager_id": 2}, g1)
    check("같은 주문 중복 고용 승인은 1회만 처리(멱등 200)",
          s == 200 and b.get("duplicate") is True and b["booking"]["version"] == 2
          and notif_count(2, "매니저로 확정됐습니다") == n_before + 1)
    s, b, _ = req("POST", f"/api/manager/jobs/booking/{bid}/accept", {"version": 2}, m3)
    check("이미 매칭된 예약 다른 매니저 수락 409", s == 409)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {}, g1)
    check("귀가 완료 전 완료 승인 거부", s == 409)
    s, b, _ = req("POST", f"/api/manager/bookings/{bid}/status", {"status": "pickup"}, g1)
    check("보호자는 진행 단계 변경 불가", s == 403)
    for step in ("pickup", "arrived", "exam_start", "exam_end", "returned"):
        s, b, _ = req("POST", f"/api/manager/bookings/{bid}/status", {"status": step}, m2)
    final_amount = b.get("booking", {}).get("final_amount")
    check("매니저 진행 단계 완료", s == 200 and b["booking"]["status"] == "completed")
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {"amount": 1}, g1)
    check("완료 승인 금액 조작 거부", s == 400)
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {"amount": "abc"}, g1)
    check("완료 승인 비숫자 금액 거부", s == 400)
    n_done_before = notif_count(2, "동행 완료가 확인됐습니다")
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {"amount": final_amount}, g1)
    check("보호자 완료 승인(서버 최종 금액 일치)", s == 200 and b["booking"]["status"] == "completed"
          and not b.get("duplicate") and b.get("payment", {}).get("status") == "captured")
    confirmed_at = b["booking"].get("guardian_confirmed_at")
    s, b, _ = req("POST", f"/api/bookings/{bid}/complete", {"amount": final_amount}, g1)
    check("완료 승인 중복 재전송 멱등(결제·알림 1회)", s == 200 and b.get("duplicate") is True
          and b["booking"].get("guardian_confirmed_at") == confirmed_at
          and notif_count(2, "동행 완료가 확인됐습니다") == n_done_before + 1)
    pays = order_payments(bid)
    check("결제 원장: 주문당 1건·캡처 완료", len(pays) == 1 and pays[0].get("status") == "captured"
          and pays[0].get("final_amount") == final_amount)

    # 동시 고용 요청 2건 → 1회만 처리(버전 1회 증가, 알림 1회)
    s, b, _ = req("POST", "/api/bookings",
                  {"booking_date": "2099-02-02", "depart_time": "09:00", "distance_km": 7.1, "care_hours": 3,
                   "idempotency_key": "sec-conc-1"}, g1)
    bid2 = b["booking"]["id"]
    s, b, _ = req("POST", "/api/bookings", {"booking_date": "2099-02-03", "depart_time": "10:00", "distance_km": 7.1,
                                            "care_hours": 3, "idempotency_key": "sec-conc-2"}, g1)
    bid3 = b["booking"]["id"]
    conc_res = []
    n_conc_before = notif_count(2, "매니저로 확정됐습니다")
    def do_hire(bid_):
        conc_res.append(req("POST", f"/api/bookings/{bid_}/hire", {"manager_id": 2}, g1)[0])
    th = [threading.Thread(target=do_hire, args=(bid2,)), threading.Thread(target=do_hire, args=(bid2,))]
    [t.start() for t in th]; [t.join() for t in th]
    b2 = next(x for x in docs("bookings") if x.get("id") == bid2)
    check("동시 고용 요청 2건 모두 200·1회만 처리", conc_res == [200, 200] and b2.get("status") == "matched"
          and b2.get("version") == 2 and notif_count(2, "매니저로 확정됐습니다") == n_conc_before + 1)

    # ---------- 9) 리뷰 소유권 ----------
    s, b, _ = req("POST", f"/api/bookings/{bid}/review", {"rating": 5, "body": "좋았습니다"}, g7)
    check("타인 예약 리뷰 작성 거부", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid3}/review", {"rating": 5}, g1)
    check("완료 전 예약 리뷰 거부", s == 409)
    s, b, _ = req("POST", f"/api/bookings/{bid}/review", {"rating": 5, "body": "좋았습니다"}, g1)
    check("본인 완료 예약 리뷰 등록", s == 201)
    s, b, _ = req("POST", f"/api/bookings/{bid}/review", {"rating": 1}, g1)
    check("같은 예약 리뷰 중복 거부", s == 409)

    # ---------- 10) 첨부 사진 소유권·개수 제한 ----------
    s, b = req_multipart(f"/api/manager/bookings/{bid2}/report", {"summary": "진료 완료"}, [
        ("photos", "x.txt", b"not-an-image", "text/plain")], m2)
    check("이미지가 아닌 첨부 거부", s == 400)
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 32
    s, b = req_multipart(f"/api/manager/bookings/{bid2}/report", {"summary": "진료 완료"},
                         [("photos", f"p{i}.jpg", fake_jpg, "image/jpeg") for i in range(7)], m2)
    check("리포트 사진 7장 거부", s == 400)
    s, b = req_multipart(f"/api/manager/bookings/{bid2}/report", {"summary": "진료 완료", "photo_kinds": "prescription"},
                         [("photos", "p1.jpg", fake_jpg, "image/jpeg")], m3)
    check("담당 매니저 아닌 리포트 등록 거부", s == 403)
    s, b = req_multipart(f"/api/manager/bookings/{bid2}/report", {"summary": "진료 완료", "photo_kinds": "prescription"},
                         [("photos", "p1.jpg", fake_jpg, "image/jpeg")], m2)
    ph = (b.get("report", {}).get("photos") or [{}])[0]
    check("본인 리포트 사진 등록+소유자 기록", s == 201 and ph.get("uploaded_by") == 2 and ph.get("owner_id") == 2)
    # 사용자별 업로드 누적 한도(100장): 16건 × 6장 = 96 + 기존 1 = 97, 다음 6장 → 초과 429
    ok_until_limit = True; over_status = None
    for i in range(17):
        s, b, _ = req("POST", "/api/bookings", {"booking_date": f"2099-04-{i+1:02d}", "depart_time": "08:00",
                                                "distance_km": 7.1, "care_hours": 3}, g1)
        if s != 201: ok_until_limit = False; break
        bkid = b["booking"]["id"]
        s, b, _ = req("POST", f"/api/bookings/{bkid}/hire", {"manager_id": 2}, g1)
        if s != 200: ok_until_limit = False; break
        s, b = req_multipart(f"/api/manager/bookings/{bkid}/report", {"summary": "진료 완료", "photo_kinds": "prescription"},
                             [("photos", f"p{k}.jpg", fake_jpg, "image/jpeg") for k in range(6)], m2)
        if s != 201:
            over_status = s; break
    check("사용자(매니저)별 첨부 사진 누적 한도 100장 제한", ok_until_limit and over_status == 429)
    total_photos = sum(len(r.get("photos") or []) for r in docs("reports_care") if r.get("manager_id") == 2)
    check("한도 내 저장 사진 수 확인(≤100)", total_photos <= 100)

    # ---------- 11) 데모 역할 전환 관리자 승격 차단 ----------
    s, b, _ = req("POST", "/api/demo/switch", {"role": "admin"}, g1)
    check("일반 회원이 데모 역할 전환으로 관리자 승격 불가", s == 403)
    s, b, h = req("POST", "/api/demo/switch", {"role": "admin"}, adm)
    check("관리자는 데모 역할 전환 가능(관리자)", s == 200 and b.get("user", {}).get("role") == "admin")

    # ---------- 12) 정지 회원 차단 ----------
    s, b, _ = req("POST", "/api/admin/members/7/status", {"status": "bogus"}, adm)
    check("알 수 없는 회원 상태 변경 거부", s == 400)
    s, b, _ = req("POST", "/api/admin/members/7/status", {"status": "suspended"}, adm)
    check("관리자 회원 정지 처리", s == 200 and b["member"]["status"] == "suspended")
    s, b, _ = req("GET", "/api/bookings", cookie=g7)
    check("정지 회원 기존 세션 차단", s in (401, 403))
    s, b, _ = req("POST", "/api/bookings", {**base_payload, "booking_date": "2099-06-01"}, g7)
    check("정지 회원 예약 생성 차단", s in (401, 403))
    s, _, _ = login("010-7777-6666")
    check("정지 회원 재로그인 차단", s == 403)
    s, b, _ = req("POST", "/api/admin/members/7/status", {"status": "active"}, adm)
    s, g7, _ = login("010-7777-6666")
    check("정지 해제 후 로그인 복구", s == 200 and g7)
    s, b, _ = req("POST", "/api/admin/managers/2/status", {"status": "suspended"}, adm)
    check("관리자 매니저 정지 처리", s == 200 and b["manager"]["status"] == "suspended")
    s, _, _ = login("010-2222-3333")
    check("정지된 매니저 로그인 차단", s == 403)
    s, b, _ = req("POST", f"/api/bookings/{bid3}/hire", {"manager_id": 2}, g1)
    check("정지된 매니저 고용 차단", s == 403)
    s, b, _ = req("POST", "/api/manager/jobs/booking/4/apply", {}, m2)
    check("정지된 매니저 지원 차단", s in (401, 403))
    s, b, _ = req("POST", "/api/admin/managers/2/status", {"status": "active"}, adm)
    check("매니저 정지 해제", s == 200 and b["manager"]["status"] == "active")
    s, m2, _ = login("010-2222-3333")
    check("매니저 정지 해제 후 로그인 복구", s == 200 and m2)

    print(f"\n{sum(1 for _, ok in results if ok)}/{len(results)} PASS")
finally:
    proc.terminate()
    try: proc.wait(timeout=5)
    except Exception: proc.kill()

with open(os.path.join(HERE, "TEST_REPORT_security.md"), "w") as f:
    passed = sum(1 for _, ok in results if ok)
    f.write(f"# 보안·정합성 시험 결과\n\n{passed}/{len(results)} 통과\n\n" +
            "\n".join(f"- {'PASS' if ok else 'FAIL'} {n}" for n, ok in results) + "\n")
try: os.remove(DB_PATH)
except Exception: pass
sys.exit(0 if all(ok for _, ok in results) else 1)
