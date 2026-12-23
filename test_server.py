import os, subprocess, time, json, urllib.request, urllib.error, sys, tempfile
env = {**os.environ, "PORT":"18099", "SQLITE_PATH": tempfile.mktemp(suffix=".db")}
env.pop("ADMIN_PASSWORD", None); env.pop("DATABASE_URL", None); env.pop("KAKAO_REST_API_KEY", None)
proc = subprocess.Popen([sys.executable,"server.py"], cwd=os.path.dirname(os.path.abspath(__file__)), env=env)
for _ in range(60):  # 서버 기동(시드 해싱 포함)을 /healthz로 기다린다
    try:
        with urllib.request.urlopen("http://127.0.0.1:18099/healthz", timeout=2) as r:
            if r.status == 200: break
    except Exception:
        time.sleep(0.5)
B="http://127.0.0.1:18099"; results=[]
def req(method,path,data=None,cookie=None):
    r=urllib.request.Request(B+path,method=method,data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type":"application/json",**( {"Cookie":cookie} if cookie else {})})
    try:
        with urllib.request.urlopen(r,timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"{}"), resp.headers.get("Set-Cookie","")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), ""
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k): return None
def req_raw(path,cookie=None):
    r=urllib.request.Request(B+path,headers={**( {"Cookie":cookie} if cookie else {})})
    try:
        with urllib.request.build_opener(NoRedirect).open(r,timeout=5) as resp:
            return resp.status, resp.headers.get("Location",""), resp.headers.get("Set-Cookie","")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location",""), e.headers.get("Set-Cookie","") or ""
def check(name,cond): results.append((name,bool(cond))); print(("PASS" if cond else "FAIL"),name)
try:
    s,b,_=req("GET","/api/me"); check("비로그인 401", s==401)
    s,b,c=req("POST","/api/auth/login",{"portal":"guardian","phone":"010-1234-1234","password":"1234"})
    check("보호자 로그인", s==200 and b.get("ok"))
    check("로그인 응답에 password 없음", "password" not in json.dumps(b))
    check("쿠키 HttpOnly", "HttpOnly" in c)
    cookie=c.split(";")[0]
    s,b,_=req("POST","/api/auth/login",{"portal":"admin","phone":"admin","password":"admin123"})
    check("ADMIN_PASSWORD 없으면 관리자 로그인 불가", s in (401,403))
    s,b,_=req("POST","/api/bookings",{"booking_date":"2099-01-01","depart_time":"09:00","distance_km":12.4,"care_hours":3},cookie)
    check("예약 생성+견적 스냅샷", s==201 and b["booking"]["quote_snapshot"]["total"]==b["booking"]["amount"])
    bid=b["booking"]["id"]; ver=b["booking"]["version"]
    s2,b2,c2=req("POST","/api/auth/login",{"portal":"manager","phone":"010-2222-3333","password":"1234"})
    mcookie=c2.split(";")[0]
    s,b,_=req("POST",f"/api/manager/jobs/booking/{bid}/accept",{"version":ver},mcookie)
    check("매니저 수락", s==200 and b["booking"]["status"]=="matched")
    s,b,_=req("POST",f"/api/manager/jobs/booking/{bid}/accept",{"version":ver},mcookie)
    check("동시 수락 차단(409)", s==409)
    s,b,_=req("POST","/api/bookings",{"booking_date":"2099-01-02","depart_time":"09:00"},cookie)
    bid2=b["booking"]["id"]
    s,b,_=req("POST",f"/api/bookings/{bid2}/cancel",{},cookie)
    check("예약 취소+24h전 100% 환불", s==200 and b["booking"]["status"]=="cancelled" and b["refund_amount"]==b["booking"]["amount"])
    s,b,_=req("GET","/api/admin/summary",cookie=cookie); check("일반 회원 관리자 API 차단", s==403)
    s,b,_=req("POST","/api/sos",{"booking_id":bid},cookie); check("SOS 접수(체험용)", s==201 and b["sos"]["demo"])
    # 회원가입 직후 자동 로그인: 세션 쿠키 발급 + 그 쿠키로 /api/me, 카드등록, 홈 데이터 조회 가능
    s,b,c3=req("POST","/api/auth/signup",{"portal":"guardian","account_type":"guardian","name":"신규회원","phone":"010-9999-0001","password":"test1234"})
    check("회원가입 201+세션 쿠키 발급", s==201 and b.get("ok") and "session=" in c3 and "HttpOnly" in c3)
    check("가입 응답에 password 없음", "password" not in json.dumps(b))
    ncookie=c3.split(";")[0]
    s,b,_=req("GET","/api/me",cookie=ncookie)
    check("가입 직후 자동 로그인(/api/me)", s==200 and b["user"]["phone"]=="010-9999-0001")
    s,b,_=req("POST","/api/cards",{"number":"4111 1111 1111 1111","exp":"12/28","card_type":"개인"},ncookie)
    check("가입 직후 카드등록 가능(로그인 필요 오류 없음)", s in (200,201))
    s,b,_=req("GET","/api/main",cookie=ncookie)
    check("가입 직후 홈(/api/main) 조회 가능", s==200 and "location" in b)
    # 약관: 비로그인 열람 + launch-pack 초안 본문
    s,b,_=req("GET","/api/terms")
    titles=[t["title"] for t in b.get("terms",[])]
    check("약관 목록 비로그인 열람(4종)", s==200 and all(x in titles for x in ["이용약관","개인정보처리방침","개인정보 제3자 제공 동의","취소·환불 규정"]))
    s,b,_=req("GET","/api/terms/4")
    check("환불 규정 본문(24h 100%/12h 50%)", s==200 and "24시간" in b["term"]["body"] and "12시간" in b["term"]["body"] and "초안" in b["term"]["body"])
    s,b,_=req("GET","/api/terms/2")
    check("개인정보처리방침 본문", s==200 and "수집 항목" in b["term"]["body"])
    # 본인인증: 체험용 코드 발급 -> 틀린 코드 거부 -> 인증 -> 계정 verified 저장
    s,b,_=req("POST","/api/auth/phone/send",{"phone":"010-9999-0001"})
    check("인증번호 발급(체험용 코드 표시)", s==200 and b.get("demo") and len(b.get("demo_code",""))==6)
    code=b["demo_code"]; wrong="000000" if code!="000000" else "111111"
    s,b,_=req("POST","/api/auth/phone/verify",{"phone":"010-9999-0001","code":wrong},ncookie)
    check("틀린 인증번호 거부", s==400)
    s,b,_=req("POST","/api/auth/phone/verify",{"phone":"010-9999-0001","code":code},ncookie)
    check("인증 완료+user.verified", s==200 and b.get("verified") and b["user"]["verified"] and b["user"]["verified_demo"])
    s,b,_=req("GET","/api/me",cookie=ncookie)
    check("마이페이지 인증 상태 유지", s==200 and b["user"]["verified"] and "체험용" in b["user"]["verified_label"])
    s,b,_=req("POST","/api/auth/phone/verify",{"phone":"010-9999-0001","code":code},ncookie)
    check("사용한 인증번호 재사용 차단", s==400)
    # 가입 전 인증 -> 토큰으로 가입하면 verified 저장
    s,b,_=req("POST","/api/auth/phone/send",{"phone":"010-9999-0002"}); code2=b["demo_code"]
    s,b,_=req("POST","/api/auth/phone/verify",{"phone":"010-9999-0002","code":code2})
    tok=b.get("verify_token")
    s,b,c4=req("POST","/api/auth/signup",{"portal":"manager","name":"인증매니저","phone":"010-9999-0002","password":"test1234","phone_verify_token":tok})
    check("인증 후 가입 시 verified 저장", s==201 and b["user"]["verified"])
    # 비밀번호 재설정: 인증 토큰 필요 + 실제 변경
    s,b,_=req("POST","/api/auth/reset-password",{"phone":"010-9999-0002","password":"newpass123"})
    check("인증 없이 비밀번호 재설정 차단", s==400)
    s,b,_=req("POST","/api/auth/phone/send",{"phone":"010-9999-0002"}); code3=b["demo_code"]
    s,b,_=req("POST","/api/auth/phone/verify",{"phone":"010-9999-0002","code":code3}); tok3=b["verify_token"]
    s,b,_=req("POST","/api/auth/reset-password",{"phone":"010-9999-0002","verify_token":tok3,"password":"newpass123"})
    check("인증 후 비밀번호 재설정", s==200 and b.get("ok"))
    s,b,_=req("POST","/api/auth/login",{"portal":"manager","phone":"010-9999-0002","password":"newpass123"})
    check("새 비밀번호로 로그인", s==200 and b.get("ok"))
    # 카카오 로그인: 키 없으면 준비 중 + 가짜 로그인 금지
    s,b,_=req("GET","/api/auth/kakao/status")
    check("카카오 상태: 키 없으면 비활성", s==200 and b.get("enabled") is False and "준비 중" in b.get("label",""))
    s,loc,ck=req_raw("/api/auth/kakao?portal=guardian")
    check("카카오 시작: 키 없으면 준비 중 리다이렉트+세션 없음", s==302 and "kakao=not_ready" in loc and "session=" not in ck)
    s,loc,ck=req_raw("/api/auth/kakao/callback?code=x&state=bad")
    check("카카오 콜백: 잘못된 state 거부+세션 없음", s==302 and "kakao=" in loc and "session=" not in ck)
    s,b,_=req("POST","/api/me/sns",{"provider":"google","connect":True},cookie)
    check("가짜 SNS 연결 API 차단", s==400)
    # 신뢰 정보: 비로그인 열람, 운영자 준비 중 정직 표시
    s,b,_=req("GET","/api/trust")
    check("신뢰 정보 비로그인 열람", s==200 and b["service"]["name"]=="프로텍터")
    check("운영자 정보 준비 중 표시", b["operator"]["business_number"]["status"]=="pending" and "준비 중" in b["operator"]["business_number"]["label"])
    check("요금·환불 규정 포함", b["pricing"]["base_fare"]==30000 and b["pricing"]["refund_policy"][0]["refund_rate"]==1.0)
    check("SOS 체험용·119 미신고 명시", b["safety"]["sos_demo"] and any("119" in x for x in b["safety"]["rules"]))
    check("카카오 로그인≠본인인증 명시", "본인인증이 아닙니다" in b["safety"]["identity_note"])
    # 자격 배지 정직성: 신규 매니저는 미확인, 데모 매니저는 상태별 라벨
    s,b,c5=req("POST","/api/auth/signup",{"portal":"manager","name":"신규매니저","phone":"010-9999-0003","password":"test1234"})
    prof=b["user"]["profile"]
    check("신규 매니저 자격·보험 미확인 기본값", prof["credential_status"]=="unverified" and prof["credential_label"]=="미확인" and prof["insurance_label"]=="미확인" and prof["certs"]==[])
    check("신규 매니저 확인 시점 없음", prof["credential_checked_at"] is None and prof["insurance_company"] is None)
    s,b,_=req("GET","/api/managers/3",cookie=cookie)
    check("데모 매니저 확인완료+체험용 표시", b["manager"]["credential_label"]=="확인완료" and b["manager"]["credential_is_demo"] is True)
    s,b,_=req("GET","/api/managers/4",cookie=cookie)
    check("데모 매니저 확인중 표시", b["manager"]["credential_label"]=="확인중")
    s,b,_=req("GET","/api/managers/5",cookie=cookie)
    check("데모 매니저 미확인 표시", b["manager"]["credential_label"]=="미확인" and b["manager"]["credential_checked_at"] is None)
    # 실제 위치: 담당 매니저만 공유, 보호자 live에 실제 GPS로 표시
    s,b,_=req("POST","/api/bookings/2/location",{"lat":37.5,"lng":127.0},cookie)
    check("보호자는 매니저 위치 공유 불가(403)", s==403)
    s,b,c6=req("POST","/api/auth/login",{"portal":"manager","phone":"010-3333-4444","password":"1234"})
    kmcookie=c6.split(";")[0]
    s,b,_=req("POST","/api/bookings/2/location",{"lat":999,"lng":127.0},kmcookie)
    check("잘못된 좌표 거부(400)", s==400)
    s,b,_=req("POST","/api/bookings/2/location",{"lat":37.5123,"lng":127.0456,"accuracy":12},kmcookie)
    check("담당 매니저 실제 위치 공유", s==200 and b["manager_location"]["is_real"] and b["manager_location"]["lat"]==37.5123)
    s,b,_=req("GET","/api/live/2",None,cookie)
    check("보호자 live 실제 GPS+좌표+갱신시각", s==200 and b["location_status"]["is_real"] and b["manager_location"]["lng"]==127.0456 and b["manager_location"]["updated_at"] and not b["location_status"]["stale"])
    s,b,_=req("GET","/api/live/2",None,ncookie)
    check("무관한 회원 live 차단(403)", s==403)
    s,b,_=req("GET","/api/main",None,cookie)
    check("홈 기본 위치는 체험용 기본값 표시", b["location"]["is_demo"] and b["location"]["is_real"] is False and "기본값" in b["location"]["note"])
finally:
    proc.terminate()
passed=sum(1 for _,ok in results if ok)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"TEST_REPORT_server.md"),"w") as f:
    f.write(f"# TEST_REPORT\n\n{passed}/{len(results)} 통과\n\n"+"\n".join(f"- {'PASS' if ok else 'FAIL'} {n}" for n,ok in results)+"\n")
sys.exit(0 if passed==len(results) else 1)
