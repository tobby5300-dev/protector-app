#!/usr/bin/env python3
"""protector v2 rebuilt backend. Stdlib only; SQLite or Postgres (DATABASE_URL)."""
import os, json, sqlite3, hashlib, secrets, re, mimetypes, gzip, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
import urllib.request, urllib.error, time as _time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DEMO_NOTICE = "체험용 데모입니다. 실제 결제·본인인증·문자/알림톡 발송·119 신고는 외부로 전송되지 않습니다. 실제 이름·병명·주소 등 개인정보는 입력하지 마세요."
DEMO_PRIVACY_NOTICE = "체험용 데모입니다. 실제 이름·병명·주소 등 개인정보를 입력하지 마세요."
# Integration placeholders: set PG_API_KEY / PASS_API_KEY / SMS_API_KEY to enable real providers later.
INTEGRATIONS = {k: bool(os.environ.get(k)) for k in ("PG_API_KEY","PASS_API_KEY","SMS_API_KEY","KAKAO_REST_API_KEY")}

# ---------- storage: JSON documents in one table (SQLite or Postgres) ----------
class DB:
    def __init__(self):
        url = os.environ.get("DATABASE_URL","")
        self.pg = url.startswith(("postgres://","postgresql://"))
        if self.pg:
            import psycopg  # psycopg[binary] in requirements
            self.conn = psycopg.connect(url, autocommit=True)
            self.ph = "%s"
        else:
            path = os.environ.get("SQLITE_PATH", os.path.join(ROOT,"protector.db"))
            self.conn = sqlite3.connect(path, check_same_thread=False)
            self.ph = "?"
        self._lock = threading.RLock()  # 단일 커넥션을 스레드 간에 직렬화
        self._tx_depth = 0
        self.q("CREATE TABLE IF NOT EXISTS docs (coll TEXT, id TEXT, data TEXT, PRIMARY KEY(coll,id))")
    def q(self, sql, args=()):
        with self._lock:
            cur = self.conn.cursor(); cur.execute(sql, args)
            if not self.pg and self._tx_depth == 0: self.conn.commit()
            return cur
    def put(self, coll, id, data):
        self.q(f"INSERT INTO docs(coll,id,data) VALUES({self.ph},{self.ph},{self.ph}) "
               f"ON CONFLICT(coll,id) DO UPDATE SET data=excluded.data", (coll,str(id),json.dumps(data,ensure_ascii=False)))
    def get(self, coll, id):
        r = self.q(f"SELECT data FROM docs WHERE coll={self.ph} AND id={self.ph}",(coll,str(id))).fetchone()
        return json.loads(r[0]) if r else None
    def all(self, coll):
        return [json.loads(r[0]) for r in self.q(f"SELECT data FROM docs WHERE coll={self.ph}",(coll,)).fetchall()]
    def delete(self, coll, id):
        self.q(f"DELETE FROM docs WHERE coll={self.ph} AND id={self.ph}",(coll,str(id)))
    def delete_user_sessions(self, uid):
        rows = self.q(f"SELECT id, data FROM docs WHERE coll={self.ph}",("sessions",)).fetchall()
        for rid, raw in rows:
            try:
                if json.loads(raw).get("user_id")==uid: self.delete("sessions", rid)
            except Exception:
                pass
    def next_id(self, coll):
        items = self.all(coll)
        return (max([int(i.get("id",0)) for i in items], default=0) + 1)
    def tx(self):
        """여러 문서 쓰기를 하나의 DB 트랜잭션으로 묶는다 (중첩 시 바깥 트랜잭션에 합류)."""
        return _Tx(self)
    def _begin(self):
        if self.pg:
            self.conn.cursor().execute("BEGIN")
    def _commit_tx(self):
        if self.pg: self.conn.cursor().execute("COMMIT")
        else: self.conn.commit()
    def _rollback_tx(self):
        try:
            if self.pg: self.conn.cursor().execute("ROLLBACK")
            else: self.conn.rollback()
        except Exception:
            pass

class _Tx:
    def __init__(self, db): self.db = db
    def __enter__(self):
        self.db._lock.acquire()
        try:
            if self.db._tx_depth == 0: self.db._begin()
            self.db._tx_depth += 1
        except Exception:
            self.db._lock.release(); raise
        return self.db
    def __exit__(self, exc_type, exc, tb):
        self.db._tx_depth -= 1
        try:
            if self.db._tx_depth == 0:
                if exc_type is None: self.db._commit_tx()
                else: self.db._rollback_tx()
        finally:
            self.db._lock.release()
        return False

db = DB()

def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=32768, r=8, p=1, maxmem=128*1024*1024)
    return f"scrypt$32768$8$1${salt.hex()}${h.hex()}"
def check_pw(pw, stored):
    try:
        _,n,r,p,salt,h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), maxmem=128*1024*1024)
        return secrets.compare_digest(calc.hex(), h)
    except Exception:
        return False

def sanitize(u):
    if not u: return None
    return {k:v for k,v in u.items() if k not in ("password","password_hash","pw","kakao_id")}

def seed():
    seeds = [
        {"id":1,"role":"guardian","portal":"guardian","name":"홍길동","phone":"010-1234-1234","email":"hong@protector.kr","guardian_name":"성춘향","guardian_phone":"010-5678-1234","invite_code":"GD-1234","marketing":0,"account_type":"self","status":"active"},
        {"id":2,"role":"manager","portal":"manager","name":"윤지영","phone":"010-2222-3333","email":"manager@protector.kr","status":"active","verified":True,"verified_at":"2026-12-01","rating":4.9,"career_years":5},
    ]
    for s in seeds:
        if not db.get("users", s["id"]):
            s["password"] = hash_pw("1234"); s["created_at"] = now(); db.put("users", s["id"], s)
    admin_pw = os.environ.get("ADMIN_PASSWORD")
    if admin_pw:  # admin exists ONLY when env is set; never a public default
        a = db.get("users", 999) or {"id":999,"role":"admin","portal":"admin","name":"관리자","phone":"admin","status":"active","created_at":now()}
        a["password"] = hash_pw(admin_pw); db.put("users", 999, a)
    elif db.get("users", 999):
        db.delete("users", 999)
    seed_demo()

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

def location_status(b):
    """실제 GPS(gps)와 체험용 시뮬레이션을 구분하고 오래된 위치를 경고한다."""
    loc_at = b.get("manager_loc_at")
    is_real = b.get("manager_loc_source") == "gps" and b.get("manager_lat") is not None
    age = None
    if loc_at:
        try:
            age = max(0, int((datetime.now(timezone.utc) - datetime.strptime(str(loc_at), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds()))
        except Exception:
            age = None
    stale = age is None or age > 120
    level = "unknown" if age is None else ("old" if age > 300 else ("stale" if age > 120 else "ok"))
    label = "위치 미수신" if age is None else ("위치 오래됨" if age > 300 else ("위치 지연" if age > 120 else "위치 수신 중"))
    warning = "" if not stale else ("위치 정보가 아직 수신되지 않았습니다." if age is None else f"마지막 위치가 {age//60}분 전 정보입니다. 매니저에게 위치 공유를 요청해주세요.")
    return {"age_seconds":age,"is_demo":not is_real,"is_real":is_real,"label":label,
            "last_received_at":loc_at,"level":level,
            "source":"실제 GPS" if is_real else "체험용 위치 시뮬레이션",
            "stale":stale,"updated_at":loc_at,"warning":warning}

def quote(distance_km=0, care_hours=3, wheelchair="없음"):
    try: dist=float(distance_km)
    except Exception: dist=0
    try: hours=float(care_hours)
    except Exception: hours=3
    st=load_settings()
    base=int(float(st["base_fare"])); min_h=float(st["min_hours"]); hourly=int(float(st["hourly_rate"])); per_km=int(float(st["per_km"]))
    extra_hours=max(0.0,hours-min_h); time_fee=int(extra_hours*hourly)
    dist_fee=int(max(10000, round(dist)*per_km)) if dist>0 else 0
    wheelchair_fee=int(float(st["wheelchair_fee"])) if wheelchair not in ("없음","",None) else 0
    total=base+time_fee+dist_fee+wheelchair_fee
    lines=[{"key":"base_fare","label":"기본료","amount":base,"detail":f"{min_h:g}시간 포함"},
           {"key":"time_fee","label":"시간 요금","amount":time_fee,"detail":f"{extra_hours:g}시간 × {hourly:,}원"},
           {"key":"distance_fee","label":"거리 요금","amount":dist_fee,"detail":f"{dist:g}km × {per_km:,}원(최소 10,000원)"},
           {"key":"extra_fee","label":"추가 요금","amount":wheelchair_fee,"detail":"휠체어" if wheelchair_fee else "해당 없음"}]
    return {"amount":total,"total":total,"subtotal":total,"base":base,"base_fare":base,"time_fee":time_fee,
            "distance_fee":dist_fee,"extra_fee":wheelchair_fee,"wheelchair_fee":wheelchair_fee,"discount":0,
            "distance_km":dist,"hours":hours,"extra_hours":extra_hours,"hourly_rate":hourly,"min_hours":min_h,
            "per_km":per_km,"coupon":None,"lines":lines,"is_demo":True,"demo":True,
            "breakdown":f"기본료 {base:,}원 + 시간 요금 {time_fee:,}원 + 거리 요금 {dist_fee:,}원",
            "demo_notice":"체험용 모의 결제 — 실제 카드사 청구는 없습니다.",
            "estimated_travel_minutes":int(round(dist*3)) if dist>0 else 0,"estimated_travel_label":f"예상 이동 약 {int(round(dist*3))}분 (체험용 추정)",
            "refund_policy":[{"hours_before":24,"refund_rate":1.0},{"hours_before":12,"refund_rate":0.5},{"hours_before":0,"refund_rate":0}]}

def refund_rate(booking):
    try:
        start = datetime.fromisoformat(f"{booking['booking_date']}T{booking.get('depart_time','09:00')}:00").replace(tzinfo=timezone.utc)
        hours = (start - datetime.now(timezone.utc)).total_seconds()/3600
    except Exception:
        hours = 999
    return 1.0 if hours>=24 else (0.5 if hours>=12 else 0.0)

# ---------- 참고 계획 반영: 보안/권한 헬퍼 ----------
RESERVED_NAMES = ("관리자","운영자","운영진","고객센터","고객지원","상담센터","본사","공식",
                  "protector","프로텍터","admin","administrator","system","시스템","root","superuser",
                  "sysadmin","어드민","official","support")
BLOCKED_STATUSES = ("suspended","withdrawn","inactive","banned","disabled","blocked")
ALLOWED_USER_STATUSES = ("active","pending","suspended","withdrawn")
MANAGER_PROFILE_EDITABLE = ("activity_name","title","intro","careers","educations","certs","career_years",
                            "region","available_regions","specialties","bio","schedule")
MANAGER_PROFILE_PROTECTED = ("approved","credential_status","credential_is_demo","credential_checked_at","credential_note",
                             "insurance_status","insurance_is_demo","insurance_checked_at","insurance_company",
                             "rating","review_count","penalty","grade","phone_masked","id","role","status")
def reserved_name(name):
    n = re.sub(r"[\s\W_]+","",str(name or "")).lower()
    return any(r.lower() in n for r in RESERVED_NAMES)
def is_blocked_status(status):
    return str(status or "").lower() in BLOCKED_STATUSES
def parse_amount(v):
    """클라이언트가 보낸 금액을 정수로 안전 번역. 숫자가 아니면 None."""
    if v is None or isinstance(v, bool): return None
    try:
        f = float(v)
    except Exception:
        return None
    if f != f or f in (float("inf"), float("-inf")) or not f.is_integer(): return None
    return int(f)
def find_payment(order_id):
    return next((p for p in db.all("payments") if p.get("order_type")=="booking" and str(p.get("order_id"))==str(order_id)), None)
def record_payment(booking, uid, status, amount, idem=None, final_amount=None):
    """예약 결제 원장(1건 1레코드). 같은 예약의 중복 승인은 새 레코드를 만들지 않는다."""
    pay = find_payment(booking["id"])
    if pay:
        if status=="captured" and pay.get("status")!="captured":
            pay.update({"status":"captured","captured_at":now(),"final_amount":final_amount if final_amount is not None else amount,
                        "extra_amount":int(booking.get("extra_amount") or 0)})
            db.put("payments",pay["id"],pay)
        return pay, False
    pid = db.next_id("payments")
    pay = {"id":pid,"order_type":"booking","order_id":booking["id"],"user_id":uid,"amount":amount,
           "final_amount":final_amount if final_amount is not None else amount,"status":status,
           "method":booking.get("pay_method") or "체험용 카드","idempotency_key":idem or None,
           "demo":True,"created_at":now(),"approved_at":now()}
    if status=="captured": pay["captured_at"]=now()
    db.put("payments",pid,pay)
    return pay, True
def mask_person_name(name):
    n=str(name or "환자").strip()
    return (n[0]+"○"*(len(n)-1)) if len(n)>1 else "○"
def mask_addr(addr):
    parts=str(addr or "").split()
    return " ".join(parts[:2])+" (상세 주소는 고용 후 공개)" if parts else "고용 후 공개"
def mask_phone(ph):
    d=re.sub(r"\D","",str(ph or ""))
    return f"{d[:3]}-****-{d[-4:]}" if len(d)>=7 else ""
def mask_booking_pre_hire(eb):
    """고용 전 매니저에게는 환자 정보·정확한 주소를 숨긴다."""
    out=dict(eb)
    out["patient_name"]=mask_person_name(eb.get("patient_name"))
    out["from_addr"]=mask_addr(eb.get("from_addr")); out["home_addr"]=mask_addr(eb.get("home_addr"))
    out["request_note"]="고용 후 공개"; out["clinical_note"]=None; out["checkin_code"]=None
    pat=dict(eb.get("patient") or {})
    pat.update({"name":out["patient_name"],"address":mask_addr(pat.get("address")),"phone":"","lat":None,"lng":None})
    out["patient"]=pat
    g=dict(eb.get("guardian") or {}); g["phone"]=mask_phone(g.get("phone")); out["guardian"]=g
    out["privacy_masked"]=True
    return out
def mask_gig_pre_hire(eg):
    out=dict(eg)
    out["patient_name"]=mask_person_name(eg.get("patient_name"))
    out["address"]=mask_addr(eg.get("address")); out["room"]="고용 후 공개"; out["precautions"]="고용 후 공개"
    out["note"]="고용 후 공개"
    g=dict(eg.get("guardian") or {}); g["phone"]=mask_phone(g.get("phone")); out["guardian"]=g
    out["privacy_masked"]=True
    return out
SETTINGS_DEFAULTS = {"auto_approve_manager":"0","base_fare":"30000","cancel_free_hours":"24","cancel_partial_hours":"12",
    "cancel_partial_rate":"50","checkin_radius_m":"200","daily_rate":"150000","extra_fee":"5000",
    "fee_rate":"10","hourly_rate":"10000","incentive_best":"5","incentive_pro":"3",
    "min_amount":"30000","min_hours":"3","per_km":"1000","region_change_allowed":"1",
    "sos_cancel_grace_seconds":"10","wheelchair_fee":"5000"}
def load_settings():
    cur=db.get("settings",1) or {}
    return {**SETTINGS_DEFAULTS, **{k:str(v) for k,v in cur.items() if k in SETTINGS_DEFAULTS}}
def close_applications(manager_id, booking_id=None, gig_id=None):
    for a in db.all("applications"):
        if booking_id is not None and a.get("booking_id")!=booking_id: continue
        if gig_id is not None and a.get("gig_id")!=gig_id: continue
        a["status"]="hired" if a.get("manager_id")==manager_id else "closed"
        db.put("applications",a["id"],a)

# ---------- response shapes (matched to frontend JS / original deployment) ----------
DEMO_FEATURES = {
 "accounts":{"demo":True,"label":"체험용 계정 · 데모 비밀번호 1234"},
 "alimtalk":{"demo":True,"label":"체험용 · 알림톡 발송 내역만 기록 (실제 카카오톡 미발송)","simulated":True},
 "credential":{"demo":True,"label":"체험용 · 자격 확인 상태는 관리자 수기 확인값"},
 "identity_verification":{"demo":True,"label":"체험용 · 모의 본인인증 (실제 SMS 미발송)"},
 "insurance":{"demo":True,"label":"체험용 · 보험 가입 상태는 관리자 수기 확인값"},
 "location":{"demo":True,"label":"체험용 · 위치 시뮬레이션 (실제 GPS 아님)"},
 "payment":{"demo":True,"label":"체험용 · 모의 결제 (카드사 청구 없음)"},
 "share_link":{"demo":True,"label":"체험용 · 공유 링크는 링크를 아는 사람이면 누구나 열람"},
 "sos":{"demo":True,"external_dispatch":False,"label":"체험용 · SOS는 수신자 앱 알림만 기록 (119 자동 신고 없음)"},
 "storage":{"demo":True,"label":"체험용 · 서버 DB에만 저장"}}
DEMO_OBJ = {"badge_text":"체험용","demo_mode":True,"demo_notice":DEMO_NOTICE,"privacy_notice":DEMO_PRIVACY_NOTICE,"features":DEMO_FEATURES}

# ---------- launch-pack 약관·정책 초안 (실서비스 전 변호사 검토 필요) ----------
TERMS_DRAFT_NOTICE = "초안입니다. 실제 서비스 개시 전 변호사 검토가 필요합니다."
TERMS_DOCS = [
 {"id":1,"title":"이용약관","type":"service","version":"0.1-초안","visible":1,
  "body":"[초안] 실제 서비스 개시 전 변호사 검토가 필요합니다.\n\n1. 목적\n프로텍터(이하 \"회사\")가 제공하는 병원동행·간병 매칭 서비스의 이용 조건을 정합니다.\n\n2. 서비스 성격\n회사는 보호자와 매니저를 연결하는 중개 플랫폼이며, 의료행위를 제공하지 않습니다. 매니저는 의료인이 아니며 진단·치료·투약 지시를 할 수 없습니다.\n\n3. 회원\n만 19세 이상 가입할 수 있습니다. 허위 정보로 가입하면 이용이 제한될 수 있습니다.\n\n4. 예약·매칭\n보호자의 예약 신청 후 매니저가 수락하면 매칭이 확정됩니다. 매칭 전 취소는 자유롭습니다.\n\n5. 금지행위\n플랫폼 밖 직접 거래 유도, 허위 예약, 매니저·환자에 대한 폭언·성희롱, 개인정보 무단 수집을 금지합니다.\n\n6. 책임 제한\n천재지변, 병원 사정 등 회사의 귀책이 아닌 사유로 인한 지연·취소에 대해 회사는 책임을 지지 않습니다. 단, 고의·중과실은 제외합니다.\n\n7. 분쟁\n협의로 해결하는 것을 우선하며, 협의가 안 되면 관할 법원은 회사 소재지 법원으로 합니다."},
 {"id":2,"title":"개인정보처리방침","type":"privacy","version":"0.1-초안","visible":1,
  "body":"[초안] 실제 서비스 개시 전 변호사 검토가 필요합니다.\n\n■ 수집 항목\n이름, 휴대폰번호, 환자 정보(성별·연령대·거동 상태·병원명·진료 일정), 예약 내역, 채팅 내용\n\n■ 수집 목적\n매칭, 예약 이행, 고객 상담, 분쟁 대응\n\n■ 보유 기간\n회원 탈퇴 시 지체 없이 파기합니다. 단, 전자상거래법 등 관련 법령에 따라 계약·결제 기록은 5년, 소비자 불만 기록은 3년 보관합니다.\n\n■ 제3자 제공\n매칭된 매니저에게 예약 이행에 필요한 범위만 제공합니다(환자 이름·병원·일정·주의사항).\n\n■ 민감정보\n건강 관련 정보는 별도 동의 후 수집하며, 목적 외로 사용하지 않습니다.\n\n■ 이용자 권리\n개인정보 열람·정정·삭제·처리정지를 요청할 수 있습니다. (운영자 연락처는 정식 서비스 시 기재)\n\n■ 안전조치\n비밀번호 암호화 저장, 접근 권한 분리, 접속 기록 보관을 적용합니다."},
 {"id":3,"title":"개인정보 제3자 제공 동의","type":"third_party","version":"0.1-초안","visible":1,
  "body":"[초안] 실제 서비스 개시 전 변호사 검토가 필요합니다.\n\n예약 이행(병원동행·간병 매칭)을 위해 아래 정보를 매칭된 매니저에게 제공합니다.\n\n■ 제공받는 자: 매칭이 확정된 매니저\n■ 제공 항목: 환자 이름, 병원명, 진료 일정, 거동 상태·주의사항 등 예약 이행에 필요한 정보\n■ 제공 목적: 병원동행·간병 예약 이행\n■ 보유·이용 기간: 예약 완료 후 지체 없이 파기 (관련 법령상 보관 의무가 있는 경우 그 기간까지)\n\n동의를 거부할 수 있으나, 거부 시 매칭 서비스를 이용할 수 없습니다."},
 {"id":4,"title":"취소·환불 규정","type":"refund","version":"0.1-초안","visible":1,
  "body":"[초안] 실제 서비스 개시 전 변호사 검토가 필요합니다.\n\n■ 보호자 취소 시 환불\n- 예약 시작 24시간 전 이상 취소: 100% 환불 (24시간 전 정각 포함)\n- 시작 12시간 전 이상 ~ 24시간 전 미만 취소: 50% 환불 (12시간 전 정각 포함)\n- 시작 12시간 전 미만 취소: 환불 없음 (매니저 일정 확보 비용)\n\n■ 회사·매니저 사정 취소\n- 매니저 노쇼·회사 사정으로 취소된 경우: 100% 환불 + 재매칭 우선 진행\n\n■ 경계 기준\n취소 접수 시각을 기준으로, 예약 시작 시각까지 남은 시간으로 판정합니다."},
]
def terms_list():
    """DB에 저장된 약관 중 초안 본문이 비어 있거나 체험용 자리표시인 항목은 launch-pack 초안으로 채운다."""
    out = []
    for doc in TERMS_DOCS:
        cur = db.get("terms", doc["id"])
        if not cur or str(cur.get("body","")).startswith("체험용"):
            cur = {**doc, "created_at": (cur or {}).get("created_at") or now()}
            db.put("terms", doc["id"], cur)
        out.append(cur)
    # 관리자가 추가한 다른 약관도 함께 노출
    known = {d["id"] for d in TERMS_DOCS}
    out += [t for t in db.all("terms") if t.get("id") not in known]
    return sorted(out, key=lambda t: t.get("id", 0))

# ---------- 휴대폰 본인인증 (인증번호) ----------
PHONE_CODE_TTL = 180          # 인증번호 유효시간(초)
PHONE_CODE_MAX_ATTEMPTS = 5   # 코드 입력 시도 제한
PHONE_TOKEN_TTL = 1800        # 인증 완료 토큰 유효시간(초, 가입/비밀번호 재설정용)
def norm_phone(v):
    return re.sub(r"\D", "", str(v or ""))
def send_sms(phone_digits, code):
    """실제 SMS 발송 연동 지점.

    SMS_API_KEY 환경변수가 설정되면 여기로 들어온다. 정식 서비스에서는
    계약한 문자 발송 업체(예: 알리고·NHN Cloud SMS·Twilio 등)의 API를
    이 함수 안에서 호출하도록 구현하고, 발송 실패 시 예외를 던진다.
    업체 계약 전에는 키를 설정하지 않는다 — 키가 없으면 체험용으로
    인증번호를 화면에 표시한다.
    """
    raise NotImplementedError("SMS 발송 업체 연동이 아직 구현되지 않았습니다. SMS_API_KEY를 해제하면 체험용으로 동작합니다.")
STATUS_LABEL = {"received":"접수","requested":"접수","matched":"도우미 확정","accepted":"도우미 확정",
 "in_progress":"동행 중","active":"동행 중","completed":"완료","cancelled":"취소","canceled":"취소","pending":"승인대기"}

CREDENTIAL_LABELS = {"verified":"확인완료","pending":"확인중","unverified":"미확인"}
def _cred_status(v):
    return v if v in CREDENTIAL_LABELS else "unverified"
def manager_profile(u):
    if not u: return None
    p = u.get("profile") or {}
    cs = _cred_status(p.get("credential_status"))
    ins = _cred_status(p.get("insurance_status"))
    base = {"id":u["id"],"name":u.get("name","매니저"),"activity_name":p.get("activity_name",f"{u.get('name','매니저')} 매니저"),
     "approved":p.get("approved",u.get("status")=="active"),"career_years":p.get("career_years",u.get("career_years",0)),
     "careers":p.get("careers",[]),
     "certs":p.get("certs",[]),
     "credential_checked_at":p.get("credential_checked_at") if cs=="verified" else None,
     "credential_is_demo":bool(p.get("credential_is_demo")),
     "credential_label":CREDENTIAL_LABELS[cs],"credential_note":p.get("credential_note"),
     "credential_status":cs,
     "educations":p.get("educations",[]),
     "grade":p.get("grade","일반"),"insurance_checked_at":p.get("insurance_checked_at") if ins=="verified" else None,
     "insurance_company":p.get("insurance_company") if ins=="verified" else None,
     "insurance_is_demo":bool(p.get("insurance_is_demo")),
     "insurance_label":CREDENTIAL_LABELS[ins],"insurance_status":ins,
     "intro":p.get("intro",""),"penalty":p.get("penalty",0),
     "phone":p.get("phone_masked",""),"photo":None,"rating":p.get("rating",u.get("rating",0)),
     "region":p.get("region",""),"review_count":p.get("review_count",0),
     "title":p.get("title","")}
    return base

def public_user(u):
    if not u: return None
    out = sanitize(u)
    out.setdefault("account_type", "manager" if u.get("role")=="manager" else "self")
    out.setdefault("guardian_name", None); out.setdefault("guardian_phone", None)
    out.setdefault("invite_code", None); out.setdefault("marketing", 0); out.setdefault("email","")
    out["kakao_linked"] = bool(u.get("kakao_id"))
    out["auth_provider"] = u.get("auth_provider") or ("kakao" if u.get("kakao_id") else "phone")
    out["verified"] = bool(u.get("verified")); out.setdefault("verified_at", None)
    out["verified_demo"] = bool(u.get("verified_demo")) if u.get("verified") else False
    out["verified_label"] = ("본인인증 완료" + (" (체험용)" if out["verified_demo"] else "")) if out["verified"] else "본인인증 미완료"
    out["demo_mode"] = True; out["demo_notice"] = DEMO_NOTICE
    out["status_label"] = {"active":"정상","pending":"승인대기","withdrawn":"탈퇴","suspended":"정지"}.get(u.get("status"),"정상")
    out["type_label"] = {"center":"센터","guardian":"보호자","self":"본인","manager":"매니저"}.get(out.get("account_type"),"보호자")
    out["linked_to"] = "-"
    if u.get("role")=="manager":
        prof = manager_profile(u); out["profile"] = prof
        for k in ("activity_name","approved","grade","rating","region","credential_status","credential_label",
                  "credential_checked_at","insurance_status","insurance_label","insurance_checked_at","penalty"):
            out[k] = prof.get(k)
    return out

def enrich_patient(p):
    if not p: return None
    out = dict(p)
    out.setdefault("code", f"PT-{1000+int(p.get('id',1))}")
    out.setdefault("address","서울특별시 관악구 봉천동 1234-12")
    out.setdefault("lat",37.4784); out.setdefault("lng",126.9516)
    out.setdefault("phone","010-1234-5678"); out.setdefault("created_at",now())
    return out

def enrich_booking(b):
    if not b: return None
    out = dict(b)
    gid = out.get("guardian_id"); mid = out.get("manager_id"); pid = out.get("patient_id")
    g = db.get("users",gid) if gid else None
    m = db.get("users",mid) if mid else None
    pat = db.get("patients",pid) if pid else None
    today = datetime.now().date()
    try: dday = (datetime.fromisoformat(out.get("booking_date","")).date()-today).days
    except Exception: dday = 0
    amt = int(out.get("amount") or out.get("total") or 40000)
    defaults = {"applicant_count":0,"arrive_at":None,"cancel_reason":None,"cancel_tier":None,"canceled_by":None,
     "card_id":None,"care_hours":3,"checkin":None,"checkin_at":None,"checkin_code":"2468","checkin_method":None,
     "clinical_note":None,"code":f"WD-2026{int(out.get('id',1)):04d}","compensation_amount":0,"compensation_type":None,
     "coupon_id":None,"created_at":now(),"d_day":dday,"depart_time":"13:00","discount":0,"distance_km":7.1,
     "ended_at":None,"exam_end_at":None,"exam_start_at":None,"extra_amount":0,"final_amount":0,"form_type":"walk",
     "from_addr":"서울특별시 관악구 봉천동 1234-12","has_checkin":False,"has_report":False,"has_review":False,
     "home_addr":"서울특별시 관악구 봉천동 1234-12","kind":"walk","manager_lat":None,"manager_late_minutes":0,
     "manager_lng":None,"manager_loc_at":None,"manager_loc_source":None,"manager_loc_accuracy":None,"patient_name":"성춘향","pay_method":"롯데카드",
     "payment_status":"paid","pickup_at":None,"preferred_manager":None,"preferred_manager_id":None,"quote":None,
     "quote_json":None,"refund":{"amount":0,"rate":0,"tier":None},"refund_amount":0,"refund_rate":0,
     "replacement_needed":0,"request_note":"-","return_at":None,"service":"walk","started_at":None,
     "status":"received","to_addr":"서울 서초구 반포대로 222 서울성모병원","treat_time":"14:00","wheelchair":"없음",
     "version":1}
    for k,v in defaults.items(): out.setdefault(k,v)
    out["d_day"] = dday; out["amount"] = amt; out["total"] = amt
    out["status_label"] = STATUS_LABEL.get(out.get("status"), out.get("status",""))
    out["guardian"] = {"account_type":(g or {}).get("account_type","self"),"id":gid,
                       "name":(g or {}).get("name","홍길동"),"phone":(g or {}).get("phone","010-1234-1234")} if gid else None
    out["manager"] = manager_profile(m) if m else None
    out["patient"] = enrich_patient(pat) if pat else {"id":pid or 1,"name":out.get("patient_name","성춘향"),
        "address":out.get("from_addr"),"code":"PT-1001","guardian_id":gid,"lat":37.4784,"lng":126.9516,
        "phone":"010-1234-5678","created_at":now()}
    if out.get("checkin_at") and not out.get("checkin"):
        out["checkin"] = {"at":out["checkin_at"],"is_demo":True,"method":out.get("checkin_method") or "code",
                          "method_label":"현장 인증 코드","verified":True}
        out["has_checkin"] = True
    return out

def enrich_gig(g):
    if not g: return None
    out = dict(g)
    defaults = {"address":"서울특별시 관악구 봉천동 1234-12","applicant_count":0,"cancel_reason":None,
     "care_scope":["식사 보조","이동 보조"],"care_scope_labels":["식사 보조","이동 보조"],"checkin_at":None,
     "checkin_code":None,"checkin_method":None,"code":f"CG-2026{int(out.get('id',1)):04d}","created_at":now(),
     "daily_rate":150000,"end_date":out.get("start_date",""),"end_time":"20:00","form_type":"care",
     "has_checkin":False,"hospital":"서울성모병원","kind":"care","manager":None,"manager_id":None,"note":"-",
     "patient_age":"70대","patient_gender":"여성","patient_name":"성춘향","place":"서울성모병원","precautions":"-",
     "room":"501호","shift":"day","shift_end":"20:00","shift_label":"주간","shift_start":"08:00",
     "start_date":"","start_time":"08:00","status":"received","ward":"5병동"}
    for k,v in defaults.items(): out.setdefault(k,v)
    out["status_label"] = STATUS_LABEL.get(out.get("status"), out.get("status",""))
    gid = out.get("guardian_id"); guser = db.get("users",gid) if gid else None
    out["guardian"] = {"id":gid,"name":(guser or {}).get("name","홍길동"),"phone":(guser or {}).get("phone","010-1234-1234")}
    if out.get("manager_id"):
        m = db.get("users",out["manager_id"]); out["manager"] = manager_profile(m) if m else None
    return out

def timeline(b):
    b = b or {}
    return [{"key":"depart","label":"출발","at":b.get("started_at"),"done":bool(b.get("started_at"))},
            {"key":"arrive","label":"병원 도착","at":b.get("arrive_at"),"done":bool(b.get("arrive_at"))},
            {"key":"exam_start","label":"진료 시작","at":b.get("exam_start_at"),"done":bool(b.get("exam_start_at"))},
            {"key":"exam_end","label":"진료 완료","at":b.get("exam_end_at"),"done":bool(b.get("exam_end_at"))},
            {"key":"return","label":"귀가 완료","at":b.get("return_at"),"done":bool(b.get("return_at"))}]

def unread_counts(uid):
    chats = [c for c in db.all("chats") if uid in c.get("participants",[])]
    uc = sum(1 for msg in db.all("messages") if msg.get("chat_id") in [c["id"] for c in chats]
             and msg.get("sender_id")!=uid and not msg.get("is_read"))
    un = sum(1 for n in db.all("notifications") if n.get("user_id")==uid and not n.get("is_read") and not n.get("read"))
    return uc, un

def enrich_chat(c, uid):
    out = dict(c)
    others = [p for p in c.get("participants",[]) if p!=uid]
    other = db.get("users",others[0]) if others and others[0] else None
    msgs = sorted([m for m in db.all("messages") if m.get("chat_id")==c["id"]], key=lambda x:x.get("id",0))
    b = db.get("bookings",c.get("booking_id")) if c.get("booking_id") else None
    out["other"] = manager_profile(other) if other and other.get("role")=="manager" else (
        {"id":other["id"],"name":other.get("name","상대"),"activity_name":other.get("name","상대")} if other else
        {"id":0,"name":"protector 고객센터","activity_name":"protector 고객센터"})
    out["booking"] = enrich_booking(b) if b else None
    out["is_support"] = bool(c.get("is_support"))
    out["in_progress"] = bool(b and b.get("status") in ("in_progress","matched","accepted"))
    out["last_message"] = msgs[-1]["body"] if msgs else ""
    out["last_at"] = msgs[-1]["created_at"] if msgs else c.get("created_at",now())
    out["unread"] = sum(1 for m in msgs if m.get("sender_id")!=uid and not m.get("is_read"))
    return out

def sos_shape(s):
    out = dict(s)
    labels = {"sending":"전송 중","acknowledged":"수신 확인","failed":"전송 실패","cancelled":"취소됨","canceled":"취소됨","sent":"전송 중"}
    st = out.get("status","sending")
    if st=="sent": st="sending"
    if st=="canceled": st="cancelled"
    out["status"] = st; out["status_label"] = labels.get(st,st)
    created = out.get("created_ts") or 0
    import time as _t
    left = max(0, 10-int(_t.time()-created)) if created else 0
    out["can_cancel"] = st=="sending" and left>0
    out["cancel_seconds_left"] = left
    out.setdefault("retry_count",0); out.setdefault("fail_reason",None); out.setdefault("ack_at",None)
    out.setdefault("dispatches",[
        {"recipient_name":"보호자","recipient_role":"guardian","channel":"앱 알림(체험용)","phone_masked":"010-****-1234",
         "status":"acknowledged" if st=="acknowledged" else st,"status_label":labels.get(st,st)},
        {"recipient_name":"관리자 관제","recipient_role":"admin","channel":"앱 알림(체험용)","phone_masked":"",
         "status":"acknowledged" if st=="acknowledged" else st,"status_label":labels.get(st,st)}])
    out["demo"] = True; out["demo_notice"] = DEMO_NOTICE
    return out


def seed_demo():
    """Rich demo data so every screen has the fields the frontend reads. Idempotent."""
    from datetime import date, timedelta as _td
    today = date.today()
    def d(off): return (today+_td(days=off)).isoformat()
    managers = [
        (2,"윤지영","010-2222-3333","yoon@protector.kr",{"activity_name":"윤지영 매니저","career_years":4,"rating":4.3,"review_count":23,"region":"서울 강남구","grade":"프로","title":"더효도케어 · 요양보호사","certs":["요양보호사 1급","사회복지사 2급"],"intro":"부모님처럼 모시겠습니다.","credential_status":"verified","credential_is_demo":True,"credential_checked_at":"2026-12-18","insurance_status":"verified","insurance_is_demo":True,"insurance_checked_at":"2026-12-18","insurance_company":"삼성화재 간병인배상(체험용)"}),
        (3,"김미희","010-3333-4444","kim@protector.kr",{"activity_name":"김미희 매니저","career_years":6,"rating":4.8,"review_count":41,"region":"서울 관악구","grade":"베스트","certs":["간병인 교육 이수","응급처치 자격"],"credential_status":"verified","credential_is_demo":True,"credential_checked_at":"2026-12-18","insurance_status":"verified","insurance_is_demo":True,"insurance_checked_at":"2026-12-18","insurance_company":"삼성화재 간병인배상(체험용)"}),
        (4,"박정호","010-4444-5555","parkjh@protector.kr",{"activity_name":"박정호 매니저","career_years":3,"rating":4.6,"review_count":18,"region":"서울 서초구","grade":"프로","credential_status":"pending","credential_is_demo":True,"insurance_status":"pending","insurance_is_demo":True}),
        (5,"김수원","010-5555-6666","kimsw@protector.kr",{"activity_name":"김수원 매니저","career_years":2,"rating":4.1,"review_count":7,"region":"서울 송파구","grade":"일반","credential_status":"unverified","credential_is_demo":True,"insurance_status":"unverified","insurance_is_demo":True}),
        (9,"박선영","010-8888-1212","park@protector.kr",{"activity_name":"박선영 매니저","career_years":1,"rating":0,"review_count":0,"region":"인천","grade":"일반","approved":False,"credential_status":"unverified","credential_is_demo":True,"insurance_status":"unverified","insurance_is_demo":True}),
    ]
    for uid,name,phone,email,prof in managers:
        if not db.get("users",uid):
            db.put("users",uid,{"id":uid,"role":"manager","portal":"manager","name":name,"phone":phone,"email":email,
                "account_type":"manager","status":"pending" if uid==9 else "active","marketing":0,
                "guardian_name":None,"guardian_phone":None,"invite_code":None,"profile":prof,
                "password":hash_pw("1234"),"created_at":now()})
    for uid,name,phone,email,atype,status in [
            (7,"이제규","010-7777-6666","lee@protector.kr","guardian","active"),
            (8,"두레간병센터","02-111-2222","dure@protector.kr","center","pending")]:
        if not db.get("users",uid):
            db.put("users",uid,{"id":uid,"role":"guardian","portal":"guardian","name":name,"phone":phone,"email":email,
                "account_type":atype,"status":status,"marketing":0,"guardian_name":None,"guardian_phone":None,
                "invite_code":None,"password":hash_pw("1234"),"created_at":now()})
    if not db.all("patients"):
        for pat in [
            {"id":1,"guardian_id":1,"name":"성춘향","code":"PT-1001","address":"서울특별시 관악구 봉천동 1234-12","phone":"010-1234-5678","lat":37.4784,"lng":126.9516,"created_at":now()},
            {"id":2,"guardian_id":1,"name":"홍판서","code":"PT-1002","address":"서울특별시 강남구 대치동 123-12","phone":"010-8765-4321","lat":37.4948,"lng":127.063,"created_at":now()}]:
            db.put("patients",pat["id"],pat)
    if not db.all("bookings"):
        rows = [
            {"id":1,"guardian_id":1,"manager_id":2,"patient_id":1,"status":"matched","booking_date":d(3),"depart_time":"13:00","treat_time":"14:00","amount":40000,"distance_km":7.1,"card_id":1,"checkin_code":"2468"},
            {"id":2,"guardian_id":1,"manager_id":3,"patient_id":1,"status":"in_progress","booking_date":d(0),"depart_time":"13:00","treat_time":"14:00","amount":54000,"distance_km":12.4,"checkin_code":"7315","checkin_at":now(),"checkin_method":"code","started_at":now(),"exam_start_at":now(),"manager_lat":37.4801,"manager_lng":126.952,"manager_loc_at":now(),"manager_loc_source":"체험용 위치 시뮬레이션"},
            {"id":4,"guardian_id":1,"manager_id":None,"patient_id":2,"status":"received","booking_date":d(5),"depart_time":"10:00","treat_time":"11:00","amount":40000,"distance_km":7.1},
            {"id":5,"guardian_id":7,"manager_id":None,"patient_id":None,"patient_name":"김환자","status":"received","booking_date":d(2),"depart_time":"09:00","treat_time":"10:00","amount":45000,"distance_km":9.0,"from_addr":"서울특별시 송파구 올림픽로 300","home_addr":"서울특별시 송파구 올림픽로 300","to_addr":"서울아산병원"},
            {"id":6,"guardian_id":1,"manager_id":3,"patient_id":1,"status":"matched","booking_date":d(1),"depart_time":"15:00","treat_time":"16:00","amount":40000,"distance_km":9.6,"applicant_count":1},
            {"id":7,"guardian_id":1,"manager_id":2,"patient_id":1,"status":"completed","booking_date":d(-7),"depart_time":"13:00","treat_time":"14:00","amount":40000,"distance_km":7.1,"has_review":True,"has_report":True},
        ]
        for b in rows:
            b.setdefault("version",1); b.setdefault("created_at",now()); db.put("bookings",b["id"],b)
    if not db.all("gigs"):
        for g in [
            {"id":1,"guardian_id":1,"status":"received","start_date":d(4),"end_date":d(10),"patient_name":"성춘향","applicant_count":3,"daily_rate":150000},
            {"id":2,"guardian_id":1,"status":"matched","start_date":d(-2),"end_date":d(5),"patient_name":"홍판서","manager_id":3,"daily_rate":160000,"hospital":"삼성서울병원","ward":"7병동","room":"702호"}]:
            g.setdefault("created_at",now()); db.put("gigs",g["id"],g)
        db.put("applications",1,{"id":1,"gig_id":1,"manager_id":2,"status":"applied"})
        db.put("applications",2,{"id":2,"gig_id":1,"manager_id":4,"status":"applied"})
    if not db.all("chats"):
        chats = [(1,[1,2],1),(2,[1,3],2),(3,[1,3],6),(4,[1,0],None)]
        for cid,parts,bid in chats:
            db.put("chats",cid,{"id":cid,"participants":parts,"booking_id":bid,"is_support":cid==4,"created_at":now()})
        msgs = [(1,1,2,"안녕하세요 고객님, 윤지영 매니저입니다. 동행 관련해서 문의 있으시면 편하게 말씀 주세요."),
                (2,1,1,"네 감사합니다. 당일 13시에 뵙겠습니다."),
                (3,2,3,"지금 병원으로 이동 중입니다. 도착하면 알려드릴게요."),
                (4,4,0,"안녕하세요, protector 고객센터입니다. 무엇을 도와드릴까요?")]
        for mid,cid,sender,body in msgs:
            db.put("messages",mid,{"id":mid,"chat_id":cid,"sender_id":sender,"sender_role":"manager" if sender in (2,3) else "guardian",
                                   "body":body,"is_read":0,"created_at":now()})
    if not db.all("notifications"):
        notes = [(1,1,"예약이 확정됐습니다","김미희 매니저가 배정됐습니다."),(2,1,"동행이 시작됐습니다","실시간 위치를 확인하세요."),
                 (3,2,"새 예약이 도착했습니다","서울 강남구 동행 요청입니다.")]
        for nid,uid,title,body in notes:
            db.put("notifications",nid,{"id":nid,"user_id":uid,"kind":"booking","title":title,"body":body,"link":None,"is_read":0,"read":False,"created_at":now()})
    seeds = {
     "faqs":[{"id":1,"question":"병원동행은 어떻게 예약하나요?","answer":"보호자 화면에서 출발지·병원·날짜를 고르면 매니저가 배정됩니다. (체험용)","visible":1,"created_at":now()},
             {"id":2,"question":"취소하면 환불되나요?","answer":"24시간 전 100%, 12~24시간 50% 환불 기준을 체험용으로 보여줍니다.","visible":1,"created_at":now()}],
     "notices":[{"id":1,"title":"protector 체험판 안내","body":"실제 결제·본인인증·119 신고는 이루어지지 않는 체험판입니다.","views":341,"visible":1,"attachment":None,"created_at":now()}],
     "terms":[{**t,"created_at":now()} for t in TERMS_DOCS],
     "cards":[{"id":1,"user_id":1,"brand":"롯데카드","card_type":"개인","last4":"1234","number":"123123*****123*","exp":"10/28","is_default":1,"created_at":now()}],
     "coupons":[{"id":1,"user_id":1,"code":"WELCOME","title":"첫 예약 5,000원 할인","discount_type":"amount","discount_value":5000,"min_amount":30000,"used":0,"used_booking_id":None,"expires_at":d(30),"created_at":now()}],
     "posts":[{"id":1,"user_id":1,"author_name":"홍길동","role":"guardian","category":"병원동행","sub_category":"후기","title":"부모님 병원동행 후기","body":"매니저님이 친절하셨어요.","likes":87,"dislikes":3,"views":121,"comment_count":1,"deleted":0,"created_at":now()}],
     "comments":[{"id":1,"post_id":1,"user_id":7,"parent_id":None,"body":"저도 이용해보고 싶네요.","likes":1,"deleted":0,"created_at":now()}],
     "reviews":[{"id":1,"booking_id":7,"manager_id":2,"guardian_id":1,"rating":5,"body":"정말 친절하고 꼼꼼하셨어요.","created_at":now()}],
    }
    for coll,items in seeds.items():
        if not db.all(coll):
            for it in items: db.put(coll,it["id"],it)



# ---------- 신뢰 정보 (계약 없이 정직하게 공개 가능한 범위) ----------
def _env_or_pending(key):
    v = (os.environ.get(key) or "").strip()
    return {"value": v or None, "status": "registered" if v else "pending",
            "label": v if v else "준비 중 (사업자등록 후 공개)"}
def trust_info():
    q = quote()
    return {"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"demo_privacy_notice":DEMO_PRIVACY_NOTICE,
     "service":{"name":"프로텍터","summary":"병원동행·간병 매니저 매칭 서비스",
       "description":"보호자가 앱으로 병원동행·간병을 예약하면 매니저가 일감을 확인하고 수락하는 중개 플랫폼입니다. 의료행위를 제공하지 않으며, 매니저는 진단·치료·투약 지시를 할 수 없습니다.",
       "status":"체험판 운영 중 — 실제 예약·결제는 정식 서비스 개시 후 가능합니다."},
     "operator":{"business_name":_env_or_pending("OPERATOR_BUSINESS_NAME"),
       "representative":_env_or_pending("OPERATOR_REPRESENTATIVE"),
       "business_number":_env_or_pending("OPERATOR_BUSINESS_NUMBER"),
       "address":_env_or_pending("OPERATOR_ADDRESS"),
       "note":"사업자등록 전이라 운영자 정보를 공개할 수 없습니다. 등록이 완료되면 이 화면에 상호·대표자·사업자등록번호·주소를 공개합니다."},
     "manager_verification":{"steps":[
        "1. 매니저 회원가입 후 자격증·경력 정보 입력",
        "2. 운영자가 자격증 사본과 경력을 수기로 확인",
        "3. 확인 결과에 따라 프로필 배지가 미확인 → 확인중 → 확인완료로 바뀜",
        "4. 확인완료 배지가 없는 매니저는 자격이 검증되지 않은 상태임"],
       "badge_labels":CREDENTIAL_LABELS,
       "note":"배지는 운영자 수기 확인 결과입니다. 체험판의 예시 매니저 배지는 체험용 표시가 함께 붙습니다."},
     "pricing":{"base_fare":q["base_fare"],"base_hours":3,"hourly_rate":q["hourly_rate"],
       "per_km":q["per_km"],"wheelchair_fee":5000,"is_demo":True,
       "note":"체험판 모의 요금입니다. 실제 결제는 이루어지지 않으며, 확정 요금은 정식 서비스 시 안내합니다.",
       "refund_policy":[{"when":"예약 시작 24시간 전 이상 취소","refund_rate":1.0},
                        {"when":"시작 12시간 전 이상 ~ 24시간 전 미만 취소","refund_rate":0.5},
                        {"when":"시작 12시간 전 미만 취소","refund_rate":0.0},
                        {"when":"매니저 노쇼·회사 사정 취소","refund_rate":1.0}]},
     "support":{"email":_env_or_pending("SUPPORT_EMAIL"),"phone":_env_or_pending("SUPPORT_PHONE"),
       "hours":"평일 9:30 ~ 17:00 (체험판: 앱 내 1:1 문의)",
       "note":"정식 고객센터 연락처는 사업자등록 후 공개합니다. 지금은 앱 내 고객센터 1:1 문의를 이용해주세요."},
     "safety":{"sos_demo":True,
       "rules":["SOS 버튼은 체험용입니다. 119로 자동 신고되지 않으니 응급 상황에서는 직접 119에 전화하세요.",
                "매니저와 플랫폼 밖에서 직접 거래하지 마세요. 분쟁 시 도움을 드릴 수 없습니다.",
                "환자 정보는 매칭된 매니저에게만, 예약 이행에 필요한 범위만 제공됩니다.",
                "자격 확인완료 배지가 없는 매니저는 자격이 검증되지 않았습니다."],
       "identity_note":"카카오 로그인은 카카오 계정 확인일 뿐 실명 본인인증이 아닙니다. 본인인증은 별도 절차로 진행됩니다."},
     "kakao_login":{"enabled":bool(os.environ.get("KAKAO_REST_API_KEY")),
       "label":"카카오 로그인" if os.environ.get("KAKAO_REST_API_KEY") else "카카오 로그인 준비 중"}}

# ---------- 카카오 로그인 (OAuth, 계약 불필요 · 개발자 앱 키만 필요) ----------
KAKAO_STATE_TTL = 600
def kakao_redirect_uri(headers):
    env = (os.environ.get("KAKAO_REDIRECT_URI") or "").strip()
    if env: return env
    proto = headers.get("X-Forwarded-Proto") or "http"
    host = headers.get("Host") or "localhost"
    return f"{proto}://{host}/api/auth/kakao/callback"
def kakao_http(url, data=None, token=None):
    req = urllib.request.Request(url, data=urlencode(data).encode() if data else None,
        headers={"Content-Type":"application/x-www-form-urlencoded",
                 **({"Authorization":f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}")

_FILE_CACHE = {}  # path -> (mtime_ns, size, body, etag)
_COMPRESSIBLE = ("text/", "application/json", "application/javascript", "image/svg+xml")

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive: 자산 여러 개를 한 연결로 받는다
    def log_message(self,*a): pass
    def _accepts_gzip(self):
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
    def _maybe_gzip(self, body, content_type):
        if len(body) >= 512 and self._accepts_gzip() and content_type.startswith(_COMPRESSIBLE):
            return gzip.compress(body, compresslevel=6), True
        return body, False
    def _sec_headers(self):
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","SAMEORIGIN")
        self.send_header("Referrer-Policy","strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy","geolocation=(self), camera=(), microphone=()")
        # 인라인 onclick/style을 쓰는 기존 화면을 깨지 않으면서 외부 스크립트·객체·프레임 탑재를 막는다.
        self.send_header("Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
        if self.headers.get("X-Forwarded-Proto")=="https":
            self.send_header("Strict-Transport-Security","max-age=31536000; includeSubDomains")
    def send_json(self, code, obj, cookie=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        body, gz = self._maybe_gzip(body, "application/json")
        self.send_response(code)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Cache-Control","no-store"); self._sec_headers()
        self.send_header("Vary","Accept-Encoding")
        if gz: self.send_header("Content-Encoding","gzip")
        if cookie: self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)
    def send_redirect(self, location, cookie=None):
        self.send_response(302)
        self.send_header("Location", location); self._sec_headers()
        if cookie: self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length","0"); self.end_headers()
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        self._raw_body = self.rfile.read(n) if n else b""
        if not n: return {}
        try: return json.loads(self._raw_body or b"{}")
        except Exception: return {}
    def session_user(self):
        m = re.search(r"session=([A-Za-z0-9_-]+)", self.headers.get("Cookie",""))
        if not m: return None
        s = db.get("sessions", hashlib.sha256(m.group(1).encode()).hexdigest())
        return db.get("users", s["user_id"]) if s else None
    def require(self, roles=None):
        u = self.session_user()
        if not u: self.send_json(401, {"ok":False,"message":"로그인이 필요합니다."}); return None
        if roles and u.get("role") not in roles:
            self.send_json(403, {"ok":False,"message":"권한이 없습니다."}); return None
        return u
    def do_HEAD(self): self.route("GET")
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PATCH(self): self.route("PATCH")
    def do_DELETE(self): self.route("DELETE")

    def route(self, method):
        p = urlparse(self.path); path = p.path.rstrip("/") or "/"
        qs = {k:v[0] for k,v in parse_qs(p.query).items()}
        data = self.body() if method in ("POST","PATCH") else {}
        if path=="/healthz" and method=="GET":  # DB 조회 없이 즉시 응답 (keepalive/상태 확인용)
            return self.send_json(200,{"ok":True})
        # static / pages
        if method=="GET" and not path.startswith("/api"):
            return self.serve_page(path)
        # auth
        if path=="/api/auth/login" and method=="POST": return self.login(data)
        if path=="/api/auth/signup" and method=="POST": return self.signup(data)
        if path=="/api/auth/logout" and method=="POST":
            return self.send_json(200,{"ok":True},cookie="session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0")
        if path=="/api/terms" and method=="GET":  # 약관은 비로그인(가입 전)에도 열람 가능
            items = terms_list()
            return self.send_json(200,{"ok":True,"terms":items,"items":items,"draft_notice":TERMS_DRAFT_NOTICE})
        m = re.match(r"^/api/terms/(\d+)$", path)
        if m and method=="GET":
            item = next((t for t in terms_list() if str(t.get("id"))==m.group(1)), None)
            if not item: return self.send_json(404,{"ok":False,"message":"찾을 수 없습니다."})
            return self.send_json(200,{"ok":True,"term":item,"draft_notice":TERMS_DRAFT_NOTICE})
        if path=="/api/trust" and method=="GET": return self.send_json(200, trust_info())
        if path=="/api/auth/kakao/status" and method=="GET":
            return self.send_json(200,{"ok":True,"enabled":bool(os.environ.get("KAKAO_REST_API_KEY")),
                "label":"카카오로 로그인" if os.environ.get("KAKAO_REST_API_KEY") else "카카오 로그인 준비 중"})
        if path=="/api/auth/kakao" and method=="GET": return self.kakao_start(qs)
        if path=="/api/auth/kakao/callback" and method=="GET": return self.kakao_callback(qs)
        if path=="/api/auth/phone/send" and method=="POST": return self.phone_send(data)
        if path=="/api/auth/phone/verify" and method=="POST": return self.phone_verify(data)
        if path=="/api/auth/reset-password" and method=="POST": return self.reset_password(data)
        if path in ("/api/auth/verify","/api/auth/find-password"):
            return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"message":"체험용: 실제 문자/본인인증은 발송되지 않습니다."})
        if path=="/api/sos/meta":
            u0 = self.session_user()
            return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,
                "cancel_grace_seconds":10,"cancel_window_seconds":10,
                "recipients":[{"key":"guardian","label":"보호자","desc":"체험용 앱 알림 기록"},
                              {"key":"admin","label":"관리자 관제","desc":"체험용 앱 알림 기록"}],
                "procedure":["SOS 접수","수신자에게 전송","수신 확인","조치 완료"],
                "status_labels":{"sending":"전송 중","acknowledged":"수신 확인","failed":"전송 실패","cancelled":"취소됨"},
                "location_policy":{"old_after_seconds":300,"stale_after_seconds":120,
                    "labels":{"ok":"위치 수신 중","delay":"위치 지연","old":"오래된 위치","unknown":"위치 미수신"},
                    "note":"체험용 위치 시뮬레이션입니다."},
                "my_events":[sos_shape(x) for x in db.all("sos") if u0 and x.get("user_id")==u0["id"]]})
        u = self.require()
        if not u: return
        if is_blocked_status(u.get("status")) and path not in ("/api/me",):
            return self.send_json(403,{"ok":False,"message":"이용이 정지된 계정입니다."})
        if path.startswith("/api/admin") and u.get("role")!="admin":
            return self.send_json(403,{"ok":False,"message":"관리자 권한이 필요합니다."})
        return self.api(method, path, qs, data, u)

    def serve_page(self, path):
        pages = {"/":"guardian.html","/manager":"manager.html","/admin":"admin.html"}
        if path == "/sw.js":
            # 서비스워커는 루트에서 서빙해야 전체 경로를 제어할 수 있다
            fp = os.path.join(ROOT,"static","sw.js")
        elif path in pages:
            fp = os.path.join(ROOT,"templates",pages[path])
        elif path.startswith("/static/"):
            fp = os.path.join(ROOT, path.lstrip("/"))
            if not os.path.abspath(fp).startswith(ROOT): return self.send_json(404,{"ok":False})
        else:
            return self.send_json(404,{"ok":False,"message":"not found"})
        if not os.path.exists(fp): return self.send_json(404,{"ok":False})
        st = os.stat(fp)
        cached = _FILE_CACHE.get(fp)
        if cached and cached[0]==st.st_mtime_ns and cached[1]==st.st_size:
            body, etag_base = cached[2], cached[3]
        else:
            body = open(fp,"rb").read()
            etag_base = hashlib.sha256(body).hexdigest()[:24]
            _FILE_CACHE[fp] = (st.st_mtime_ns, st.st_size, body, etag_base)
        ctype = mimetypes.guess_type(fp)[0] or "text/html"
        if fp.endswith(".html") or os.path.basename(fp)=="sw.js":
            cache_control = "no-cache"  # HTML/서비스워커는 항상 재검증(ETag로 304)
        else:
            cache_control = "public, max-age=86400"  # JS/CSS/아이콘 등은 하루 캐시
        out, gz = self._maybe_gzip(body, ctype)
        etag = f'"{etag_base}-gz"' if gz else f'"{etag_base}"'
        if etag in (self.headers.get("If-None-Match") or ""):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control); self._sec_headers()
            self.send_header("Vary","Accept-Encoding")
            self.send_header("Content-Length","0"); self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache_control); self._sec_headers()
        if os.path.basename(fp)=="sw.js":
            self.send_header("Service-Worker-Allowed", "/")
        self.send_header("ETag", etag)
        self.send_header("Vary","Accept-Encoding")
        if gz: self.send_header("Content-Encoding","gzip")
        self.send_header("Content-Length",str(len(out))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(out)

    def session_cookie(self, user):
        token = secrets.token_urlsafe(32)
        db.put("sessions", hashlib.sha256(token.encode()).hexdigest(), {"user_id":user["id"],"created_at":now()})
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto")=="https" else ""
        return f"session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=604800{secure}"

    def login(self, data):
        phone = str(data.get("phone","")).strip(); pw = str(data.get("password",""))
        portal = data.get("portal","guardian")
        if portal=="admin" and not os.environ.get("ADMIN_PASSWORD"):
            return self.send_json(403,{"ok":False,"message":"관리자 로그인이 비활성화되어 있습니다. ADMIN_PASSWORD 환경변수를 설정하세요."})
        user = next((x for x in db.all("users") if x.get("phone")==phone), None)
        if not user or not check_pw(pw, user.get("password","")):
            return self.send_json(401,{"ok":False,"message":"휴대폰번호 또는 비밀번호가 올바르지 않습니다."})
        if is_blocked_status(user.get("status")):
            return self.send_json(403,{"ok":False,"message":"이용이 정지된 계정입니다. 고객센터에 문의해주세요."})
        cookie = self.session_cookie(user)
        redirect = {"admin":"/admin","manager":"/manager"}.get(user.get("role"),"/")
        return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"privacy_notice":DEMO_PRIVACY_NOTICE,"redirect":redirect,"user":public_user(user)},cookie=cookie)

    def kakao_start(self, qs):
        portal = qs.get("portal") if qs.get("portal") in ("guardian","manager") else "guardian"
        home = "/manager" if portal=="manager" else "/"
        key = os.environ.get("KAKAO_REST_API_KEY")
        if not key:  # 키 없으면 가짜 로그인 금지: 준비 중 안내로 되돌림
            return self.send_redirect(f"{home}?kakao=not_ready#/login")
        state = secrets.token_urlsafe(24)
        me = self.session_user()
        db.put("oauth_states", hashlib.sha256(state.encode()).hexdigest(),
               {"portal":portal,"link_user_id":me["id"] if me else None,
                "expires_ts":_time.time()+KAKAO_STATE_TTL,"used":False})
        params = {"client_id":key,"redirect_uri":kakao_redirect_uri(self.headers),
                  "response_type":"code","state":state,"scope":"profile_nickname"}
        return self.send_redirect("https://kauth.kakao.com/oauth/authorize?" + urlencode(params))

    def kakao_callback(self, qs):
        code, state = qs.get("code"), qs.get("state")
        rec = db.get("oauth_states", hashlib.sha256(str(state).encode()).hexdigest()) if state else None
        portal = (rec or {}).get("portal","guardian")
        home = "/manager" if portal=="manager" else "/"
        def fail(reason):
            return self.send_redirect(f"{home}?kakao={reason}#/login")
        if not os.environ.get("KAKAO_REST_API_KEY"): return fail("not_ready")
        if not code or not rec or rec.get("used") or _time.time() > rec.get("expires_ts",0):
            return fail("error")
        rec["used"] = True
        db.put("oauth_states", hashlib.sha256(str(state).encode()).hexdigest(), rec)
        try:
            tok_data = {"grant_type":"authorization_code","client_id":os.environ["KAKAO_REST_API_KEY"],
                        "redirect_uri":kakao_redirect_uri(self.headers),"code":code}
            if os.environ.get("KAKAO_CLIENT_SECRET"):
                tok_data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]
            tok = kakao_http("https://kauth.kakao.com/oauth/token", tok_data)
            me_info = kakao_http("https://kapi.kakao.com/v2/user/me", token=tok["access_token"])
        except Exception:
            return fail("error")
        kakao_id = str(me_info.get("id") or "")
        if not kakao_id: return fail("error")
        nickname = ((me_info.get("kakao_account") or {}).get("profile") or {}).get("nickname") or "카카오 회원"
        email = (me_info.get("kakao_account") or {}).get("email") or ""
        user = next((x for x in db.all("users") if str(x.get("kakao_id") or "")==kakao_id), None)
        link_id = rec.get("link_user_id")
        if link_id and (not user or user["id"]==link_id):
            user = db.get("users", link_id) or user
            if user:
                user["kakao_id"] = kakao_id; db.put("users", user["id"], user)
                return self.send_redirect(f"{home}?kakao=linked#/account", cookie=self.session_cookie(user))
        if not user:
            uid = db.next_id("users")
            user = {"id":uid,"role":portal,"portal":portal,"account_type":"manager" if portal=="manager" else "self",
                    "name":nickname,"phone":"","email":email,"kakao_id":kakao_id,"auth_provider":"kakao",
                    "status":"pending" if portal=="manager" else "active","marketing":0,
                    "guardian_name":None,"guardian_phone":None,"invite_code":None,
                    "verified":False,  # 카카오 로그인은 실명 본인인증이 아님
                    "password":hash_pw(secrets.token_urlsafe(24)),"created_at":now()}
            db.put("users", uid, user)
        dest = "/manager#/main" if user.get("role")=="manager" else "/#/main"
        return self.send_redirect(dest, cookie=self.session_cookie(user))

    def phone_send(self, data):
        import time as _t
        digits = norm_phone(data.get("phone"))
        if len(digits) < 10:
            return self.send_json(400,{"ok":False,"message":"휴대폰번호를 정확히 입력해주세요."})
        prev = db.get("phone_codes", digits)
        if prev and not prev.get("used") and _t.time() - prev.get("sent_ts",0) < 10:
            return self.send_json(429,{"ok":False,"message":"잠시 후 다시 요청해주세요."})
        code = f"{secrets.randbelow(1000000):06d}"
        demo = not os.environ.get("SMS_API_KEY")
        if not demo:
            try:
                send_sms(digits, code)  # 실제 발송 연동 지점 (위 send_sms 참고)
            except NotImplementedError as e:
                return self.send_json(501,{"ok":False,"message":str(e)})
            except Exception:
                return self.send_json(502,{"ok":False,"message":"인증번호 발송에 실패했습니다."})
        db.put("phone_codes", digits, {"phone":digits,"code_hash":hashlib.sha256(code.encode()).hexdigest(),
            "sent_ts":_t.time(),"expires_ts":_t.time()+PHONE_CODE_TTL,"attempts":0,"used":False,"demo":demo})
        out = {"ok":True,"demo":demo,"expires_in":PHONE_CODE_TTL,
               "message":"인증번호를 발송했습니다." if not demo else "체험용 인증번호가 발급됐습니다. 실제 문자는 발송되지 않습니다."}
        if demo: out["demo_code"] = code  # 체험용: 화면 표시용 (실연동 시 제거됨)
        return self.send_json(200,out)

    def phone_verify(self, data):
        import time as _t
        digits = norm_phone(data.get("phone")); code = str(data.get("code","")).strip()
        rec = db.get("phone_codes", digits)
        if not rec or rec.get("used"):
            return self.send_json(400,{"ok":False,"message":"인증번호를 먼저 요청해주세요."})
        if _t.time() > rec.get("expires_ts",0):
            return self.send_json(400,{"ok":False,"message":"인증번호가 만료됐습니다. 다시 요청해주세요."})
        if rec.get("attempts",0) >= PHONE_CODE_MAX_ATTEMPTS:
            return self.send_json(429,{"ok":False,"message":"인증 시도 횟수를 초과했습니다. 인증번호를 다시 요청해주세요."})
        if not secrets.compare_digest(hashlib.sha256(code.encode()).hexdigest(), rec.get("code_hash","")):
            rec["attempts"] = rec.get("attempts",0)+1; db.put("phone_codes", digits, rec)
            return self.send_json(400,{"ok":False,"message":"인증번호가 올바르지 않습니다."})
        rec["used"] = True; db.put("phone_codes", digits, rec)
        token = secrets.token_urlsafe(24)
        db.put("phone_tokens", hashlib.sha256(token.encode()).hexdigest(),
               {"phone":digits,"demo":bool(rec.get("demo")),"expires_ts":_t.time()+PHONE_TOKEN_TTL,"used":False})
        out = {"ok":True,"demo":bool(rec.get("demo")),"verified":True,"phone":data.get("phone"),
               "verify_token":token,
               "message":"본인인증이 완료됐습니다." + (" (체험용)" if rec.get("demo") else "")}
        u = self.session_user()  # 로그인 상태면 계정에 인증 완료 저장
        if u:
            u["verified"] = True; u["verified_at"] = now(); u["verified_demo"] = bool(rec.get("demo"))
            u["verified_phone"] = data.get("phone"); db.put("users", u["id"], u)
            out["user"] = public_user(u)
        return self.send_json(200,out)

    def consume_phone_token(self, token, phone):
        """가입/비밀번호 재설정 시 인증 토큰 검증·소모. (demo 여부) 또는 None."""
        import time as _t
        if not token: return None
        key = hashlib.sha256(str(token).encode()).hexdigest()
        rec = db.get("phone_tokens", key)
        if not rec or rec.get("used") or _t.time() > rec.get("expires_ts",0): return None
        if rec.get("phone") != norm_phone(phone): return None
        rec["used"] = True; db.put("phone_tokens", key, rec)
        return bool(rec.get("demo"))

    def reset_password(self, data):
        phone = str(data.get("phone","")).strip(); pw = str(data.get("password",""))
        if len(pw) < 6:
            return self.send_json(400,{"ok":False,"message":"비밀번호는 6자 이상 입력해주세요."})
        demo = self.consume_phone_token(data.get("verify_token"), phone)
        if demo is None:
            return self.send_json(400,{"ok":False,"message":"휴대폰 인증을 먼저 완료해주세요."})
        user = next((x for x in db.all("users") if norm_phone(x.get("phone"))==norm_phone(phone)), None)
        if not user:
            return self.send_json(404,{"ok":False,"message":"가입된 번호가 없습니다."})
        user["password"] = hash_pw(pw); db.put("users", user["id"], user)
        return self.send_json(200,{"ok":True,"demo":demo,"message":"비밀번호가 변경되었습니다."})

    def signup(self, data):
        phone = str(data.get("phone","")).strip()
        if not phone or not data.get("password"):
            return self.send_json(400,{"ok":False,"message":"휴대폰번호와 비밀번호를 입력해주세요."})
        if reserved_name(data.get("name")) or reserved_name(data.get("guardian_name")) or reserved_name(data.get("activity_name")):
            return self.send_json(400,{"ok":False,"message":"사용할 수 없는 이름입니다. 다른 이름을 입력해주세요."})
        if any(x.get("phone")==phone for x in db.all("users")):
            return self.send_json(409,{"ok":False,"message":"이미 가입된 번호입니다."})
        uid = db.next_id("users")
        portal = data.get("portal") if data.get("portal") in ("guardian","manager") else "guardian"
        user = {"id":uid,"role":portal,"portal":portal,
                "account_type":data.get("account_type","self"),
                "guardian_name":data.get("guardian_name"),"guardian_phone":data.get("guardian_phone"),
                "marketing":1 if data.get("marketing") else 0,
                "name":data.get("name","회원"),"phone":phone,"email":data.get("email",""),
                "status":"pending" if portal=="manager" else "active","created_at":now(),"password":hash_pw(str(data["password"]))}
        demo_v = self.consume_phone_token(data.get("phone_verify_token"), phone)
        if demo_v is not None:
            user.update({"verified":True,"verified_at":now(),"verified_demo":demo_v,"verified_phone":phone})
        db.put("users",uid,user)
        # 가입 직후 자동 로그인: 세션 쿠키 발급 (카드등록 등 다음 단계가 로그인 상태로 이어짐)
        cookie = self.session_cookie(user)
        redirect = "/manager" if user.get("role")=="manager" else "/"
        return self.send_json(201,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"privacy_notice":DEMO_PRIVACY_NOTICE,"redirect":redirect,"user":public_user(user)},cookie=cookie)

    def api(self, method, path, qs, data, u):
        seg = [s for s in path.split("/") if s]
        uid = u["id"]
        # demo role switch (관리자 계정만 관리자 역할로 전환 가능)
        if path=="/api/demo/switch" and method=="POST":
            role = data.get("role","guardian")
            target = {"guardian":1,"manager":2}.get(role)
            if role=="admin":
                if u.get("role")!="admin":
                    return self.send_json(403,{"ok":False,"message":"관리자 역할은 관리자만 전환할 수 있습니다."})
                if not os.environ.get("ADMIN_PASSWORD"):
                    return self.send_json(403,{"ok":False,"message":"관리자 로그인이 비활성화되어 있습니다. ADMIN_PASSWORD 환경변수를 설정하세요."})
                target = 999
            tuser = db.get("users",target) if target else None
            if not tuser: return self.send_json(404,{"ok":False,"message":"데모 계정을 찾을 수 없습니다."})
            token = secrets.token_urlsafe(32)
            db.put("sessions", hashlib.sha256(token.encode()).hexdigest(), {"user_id":tuser["id"],"created_at":now()})
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto")=="https" else ""
            cookie = f"session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=604800{secure}"
            return self.send_json(200,{"ok":True,"demo":True,"user":public_user(tuser)},cookie=cookie)
        if path=="/api/me":
            if method=="PATCH":
                if "name" in data and reserved_name(data.get("name")):
                    return self.send_json(400,{"ok":False,"message":"사용할 수 없는 이름입니다."})
                if "guardian_name" in data and reserved_name(data.get("guardian_name")):
                    return self.send_json(400,{"ok":False,"message":"사용할 수 없는 이름입니다."})
                for k in ("name","email","guardian_name","guardian_phone","marketing","account_type"):
                    if k in data: u[k]=data[k]
                db.put("users",uid,u)
            out = public_user(u)
            uc,un = unread_counts(uid)
            out["unread_chats"]=uc; out["unread_notifications"]=un
            out["cards"]=[c for c in db.all("cards") if c.get("user_id")==uid]
            out["coupons"]=[c for c in db.all("coupons") if c.get("user_id")==uid]
            out["patients"]=[enrich_patient(p) for p in db.all("patients") if p.get("guardian_id")==uid]
            return self.send_json(200,{"ok":True,"user":out,"demo":DEMO_OBJ})
        if path=="/api/me/sns":
            return self.send_json(400,{"ok":False,"message":"지원하지 않는 연결 방식입니다. 카카오 연결은 계정관리에서 진행해주세요."})
        if path=="/api/me/kakao/disconnect" and method=="POST":
            if u.get("auth_provider")=="kakao" and not u.get("phone"):
                return self.send_json(400,{"ok":False,"message":"카카오로 가입한 계정은 연결을 해제하면 로그인할 수 없습니다."})
            u.pop("kakao_id", None); db.put("users", u["id"], u)
            return self.send_json(200,{"ok":True,"user":public_user(u)})
        if path=="/api/me/deactivate":
            return self.send_json(200,{"ok":True,"demo":True,"message":"체험용: 실제 탈퇴 처리는 하지 않았습니다."})
        if path=="/api/main":
            bs = sorted([enrich_booking(b) for b in db.all("bookings") if b.get("guardian_id")==uid],
                        key=lambda b:b.get("booking_date",""))
            active = next((b for b in bs if b.get("status")=="in_progress"),None)
            upcoming = next((b for b in bs if b.get("status") in ("matched","accepted","received","requested")),None)
            recent = next((b for b in reversed(bs) if b.get("status") in ("matched","accepted","completed")),upcoming)
            uc,un = unread_counts(uid)
            pats = [enrich_patient(p) for p in db.all("patients") if p.get("guardian_id")==uid]
            return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"is_self":u.get("account_type")=="self",
                "location":{"address":"서울 강남구 언주로 211","is_demo":True,"is_real":False,"source":"체험용 위치 시뮬레이션","label":"아트리움 (기본값)","lat":37.4882,"lng":127.0856,"note":"실제 위치를 받기 전 기본값입니다. '내 위치 찾기'를 눌러주세요."},
                "patients":pats,"active":active,"upcoming":upcoming,"recent":recent,"reminders":[],
                "bookings":bs,"unread_chats":uc,"unread_notifications":un})
        if path=="/api/quote":
            q = quote(qs.get("distance_km",data.get("distance_km",7.1)), qs.get("care_hours",qs.get("hours",3)),
                      qs.get("wheelchair","없음"))
            return self.send_json(200,{"ok":True,"demo_notice":"체험용 견적 — 실제 결제·청구는 이루어지지 않습니다.","quote":q})
        if path=="/api/places":
            q = qs.get("q","")
            base = [{"name":"서울성모병원","address":"서울 서초구 반포대로 222","distance_km":7.1},
                    {"name":"삼성서울병원","address":"서울 강남구 일원로 81","distance_km":9.6},
                    {"name":"서울아산병원","address":"서울 송파구 올림픽로43길 88","distance_km":12.4},
                    {"name":"분당서울대학교병원","address":"경기 성남시 분당구 구미로173번길 82","distance_km":18.0}]
            res = [p for p in base if q in p["name"] or q in p["address"]] or base
            return self.send_json(200,{"ok":True,"results":res,"places":res})
        if path=="/api/searches":
            return self.send_json(200,{"ok":True,"keywords":[]})
        # bookings
        if path=="/api/bookings" and method=="GET":
            bs = db.all("bookings") if u["role"]=="admin" else [b for b in db.all("bookings") if b.get("guardian_id")==uid or b.get("manager_id")==uid]
            items = [enrich_booking(b) for b in bs]
            return self.send_json(200,{"ok":True,"bookings":items,"items":items})
        if path=="/api/bookings" and method=="POST":
            if u.get("role") not in ("guardian","admin"):
                return self.send_json(403,{"ok":False,"message":"보호자 계정으로 예약해주세요."})
            if u.get("role")=="guardian" and u.get("status")!="active":
                return self.send_json(403,{"ok":False,"message":"승인된 계정만 예약할 수 있습니다."})
            idem = str(data.get("idempotency_key") or "")
            # 환자·카드·쿠폰은 본인 소유만 사용 가능 (타인 자원 참조 차단)
            if data.get("patient_id") is not None:
                pat = db.get("patients", data.get("patient_id"))
                if not pat or (pat.get("guardian_id")!=uid and u.get("role")!="admin"):
                    return self.send_json(403,{"ok":False,"message":"본인 환자 정보만 예약에 사용할 수 있습니다."})
            if data.get("card_id") is not None:
                card = db.get("cards", data.get("card_id"))
                if not card or card.get("user_id")!=uid:
                    return self.send_json(400,{"ok":False,"message":"본인 카드만 사용할 수 있습니다."})
            if data.get("coupon_id") is not None:
                cp = db.get("coupons", data.get("coupon_id"))
                if not cp or cp.get("user_id")!=uid:
                    return self.send_json(400,{"ok":False,"message":"본인 쿠폰만 사용할 수 있습니다."})
                if cp.get("used"):
                    return self.send_json(409,{"ok":False,"message":"이미 사용한 쿠폰입니다."})
            # 금액·상태·매니저 등 서버 결정 항목은 클라이언트 값을 받지 않는다 (금액 조작 방지)
            q = quote(data.get("distance_km",7.1), data.get("care_hours",data.get("hours",3)), data.get("wheelchair","없음"))
            if data.get("amount") is not None:
                amt_in = parse_amount(data["amount"])
                if amt_in is None or amt_in != q["total"]:
                    return self.send_json(400,{"ok":False,"message":"결제 금액이 견적과 다릅니다. 견적을 다시 확인해주세요.","quote":q})
            allow = ("booking_date","depart_time","treat_time","care_hours","wheelchair","request_note",
                     "from_addr","to_addr","home_addr","distance_km","patient_id","patient_name",
                     "preferred_manager_id","coupon_id","card_id","pay_method","form_type","service","kind")
            with db.tx():  # 주문·결제(승인)·알림을 한 트랜잭션으로
                if idem:
                    prev = next((b for b in db.all("bookings") if b.get("guardian_id")==uid and b.get("idempotency_key")==idem), None)
                    if prev:
                        return self.send_json(200,{"ok":True,"booking":enrich_booking(prev),"duplicate":True,
                            "recommended":self.recommended_managers(),"demo":True,"demo_notice":DEMO_NOTICE})
                bid = db.next_id("bookings")
                b = {k:data[k] for k in allow if k in data}
                b.update({"id":bid,"code":f"WD-2026{bid:04d}","guardian_id":uid,"manager_id":None,
                     "patient_id":data.get("patient_id"),"patient_name":data.get("patient_name","성춘향"),
                     "status":"received","version":1,"amount":q["total"],"total":q["total"],"quote_snapshot":q,
                     "quote":q,"quote_json":json.dumps(q,ensure_ascii=False),"created_at":now(),
                     "payment_status":"paid","payment_demo":True,"extra_amount":0,"final_amount":q["total"],
                     "idempotency_key":idem or None,
                     "booking_date":data.get("booking_date",data.get("date","")),"depart_time":data.get("depart_time",data.get("time","13:00")),
                     "from_addr":data.get("from_addr",(data.get("from") or {}).get("address","") if isinstance(data.get("from"),dict) else data.get("from","")),
                     "to_addr":data.get("to_addr",(data.get("to") or {}).get("address","") if isinstance(data.get("to"),dict) else data.get("to",""))})
                db.put("bookings",bid,b)
                pay, _ = record_payment(b, uid, "approved", q["total"], idem=idem or None)
                self.notify(uid,"예약이 접수됐습니다","체험용 예약 접수입니다.")
            return self.send_json(201,{"ok":True,"booking":enrich_booking(b),"payment":pay,"recommended":self.recommended_managers(),
                "demo":True,"demo_notice":DEMO_NOTICE})
        if path=="/api/history":
            bs = [enrich_booking(b) for b in db.all("bookings") if b.get("guardian_id")==uid]
            return self.send_json(200,{"ok":True,"items":bs,"bookings":bs,"tab":qs.get("tab","all")})
        m = re.match(r"^/api/bookings/(\d+)(?:/(cancel|cancel-preview|hire|rebook|review|report|applicants|location|complete))?(?:/(share|cancel))?$", path)
        if m:
            b = db.get("bookings", m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            act = m.group(2); sub = m.group(3)
            is_owner = b.get("guardian_id")==uid; is_mgr = b.get("manager_id")==uid; is_admin = u["role"]=="admin"
            if act in ("cancel","cancel-preview","hire","rebook","review","applicants","complete") and not (is_owner or is_admin):
                return self.send_json(403,{"ok":False,"message":"본인 예약만 처리할 수 있습니다."})
            if act in (None,"report") and not (is_owner or is_mgr or is_admin):
                return self.send_json(403,{"ok":False,"message":"해당 예약의 보호자·매니저만 볼 수 있습니다."})
            if act=="complete":
                err = None; duplicate = False
                with db.tx():  # 결제 캡처·예약 상태·알림을 한 트랜잭션으로
                    fresh = db.get("bookings", b["id"]) or b
                    final = int(fresh.get("final_amount") or fresh.get("amount",0))
                    if fresh.get("status")=="cancelled":
                        err = (409, {"ok":False,"message":"취소된 예약은 완료 확인할 수 없습니다."})
                    elif fresh.get("status") not in ("completed",) and not fresh.get("return_at"):
                        err = (409, {"ok":False,"message":"귀가 완료 후 확인할 수 있습니다."})
                    elif data.get("amount") is not None and parse_amount(data["amount"]) != final:
                        err = (400, {"ok":False,"message":"결제 금액이 최종 금액과 다릅니다.","final_amount":final})
                    if err is None:
                        duplicate = bool(fresh.get("guardian_confirmed_at"))
                        if not duplicate:  # 같은 승인 재전송은 결제·알림을 한 번만 처리
                            fresh["guardian_confirmed_at"]=now(); fresh["status"]="completed"; fresh["payment_status"]="paid"
                            db.put("bookings",fresh["id"],fresh)
                            record_payment(fresh, fresh.get("guardian_id"), "captured", int(fresh.get("amount",0)), final_amount=final)
                            if fresh.get("manager_id"): self.notify(fresh["manager_id"],"동행 완료가 확인됐습니다","체험용 정산 예정입니다.")
                        b = fresh
                if err: return self.send_json(err[0], err[1])
                final = int(b.get("final_amount") or b.get("amount",0))
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"final_amount":final,
                    "extra_amount":int(b.get("extra_amount") or 0),"duplicate":duplicate,"payment":find_payment(b["id"]),
                    "demo":True,"message":"동행 완료가 확인됐습니다. (체험용 모의 결제)"})
            if act=="location":
                if method!="POST": return self.send_json(405,{"ok":False,"message":"POST만 지원합니다."})
                if b.get("manager_id")!=uid:
                    return self.send_json(403,{"ok":False,"message":"해당 예약의 담당 매니저만 위치를 공유할 수 있습니다."})
                if b.get("status") not in ("matched","in_progress"):
                    return self.send_json(409,{"ok":False,"message":"진행 중(또는 매칭 완료) 예약에서만 위치를 공유할 수 있습니다."})
                try:
                    lat=float(data.get("lat")); lng=float(data.get("lng"))
                    acc=float(data["accuracy"]) if data.get("accuracy") is not None else None
                except Exception:
                    return self.send_json(400,{"ok":False,"message":"위도·경도 숫자가 필요합니다."})
                if not (-90<=lat<=90 and -180<=lng<=180):
                    return self.send_json(400,{"ok":False,"message":"위도·경도 범위가 올바르지 않습니다."})
                b["manager_lat"]=lat; b["manager_lng"]=lng; b["manager_loc_at"]=now()
                b["manager_loc_source"]="gps"; b["manager_loc_accuracy"]=acc
                db.put("bookings",b["id"],b)
                st=location_status(b)
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"location_status":st,
                    "manager_location":{"lat":lat,"lng":lng,"accuracy":acc,"is_real":True,"is_demo":False,
                    "source":"실제 GPS","updated_at":b["manager_loc_at"],"age_seconds":st["age_seconds"],"stale":st["stale"]}})
            if act=="cancel-preview":
                rate = refund_rate(b); pct = int(rate*100)
                preview = {"tier_label":"24시간 전 이상" if pct==100 else ("12~24시간 전" if pct==50 else "12시간 미만"),
                           "refund_rate":pct,"refund_amount":int(b.get("amount",0)*rate),"amount":b.get("amount",0)}
                return self.send_json(200,{"ok":True,"preview":preview,**preview})
            if act in ("cancel","cancel-preview") and b.get("status")=="cancelled":
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"duplicate":True,"demo":True})
            if act=="cancel":
                if b.get("status") in ("completed","in_progress"):
                    return self.send_json(409,{"ok":False,"message":"진행 중이거나 완료된 예약은 취소할 수 없습니다."})
                with db.tx():
                    fresh = db.get("bookings", b["id"]) or b
                    rate = refund_rate(fresh); pct=int(rate*100)
                    fresh["status"]="cancelled"; fresh["cancel_tier"]=pct; fresh["cancel_reason"]=data.get("reason")
                    fresh["refund_rate"]=pct; fresh["refund_amount"]=int(fresh.get("amount",0)*rate)
                    fresh["refund"]={"amount":fresh["refund_amount"],"rate":pct,"tier":pct}
                    fresh["version"]=fresh.get("version",1)+1; db.put("bookings",fresh["id"],fresh)
                    b = fresh
                result = {"refund_amount":b["refund_amount"],"refund_rate":pct}
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"result":result,**result,"demo":True})
            if act=="hire" and sub=="cancel":
                b["manager_id"]=None; b["status"]="received"; db.put("bookings",b["id"],b)
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b)})
            if act=="hire":
                mid = data.get("manager_id")
                mgr = db.get("users",mid) if mid else None
                if not mgr or mgr.get("role")!="manager":
                    return self.send_json(400,{"ok":False,"message":"고용할 매니저를 선택해주세요."})
                return self.accept_booking(b, mid, data.get("version"), repeat_ok=True)
            if act=="rebook":
                with db.tx():
                    nb = dict(b); nb["id"]=db.next_id("bookings"); nb["status"]="received"; nb["manager_id"]=None
                    for k in ("guardian_confirmed_at","has_review","has_report","checkin_at","checkin_method","has_checkin",
                              "started_at","arrive_at","exam_start_at","exam_end_at","pickup_at","return_at","ended_at",
                              "clinical_note","extra_amount","version","idempotency_key","payment_status","manager_lat",
                              "manager_lng","manager_loc_at","manager_loc_source","manager_loc_accuracy","cancel_reason",
                              "cancel_tier","canceled_by","refund","refund_amount","refund_rate","created_at"):
                        nb.pop(k, None)
                    nb["created_at"]=now(); nb["version"]=1; nb["payment_status"]="paid"; nb["final_amount"]=nb.get("amount",0)
                    db.put("bookings",nb["id"],nb)
                    record_payment(nb, nb.get("guardian_id"), "approved", int(nb.get("amount",0)))
                return self.send_json(201,{"ok":True,"booking":enrich_booking(nb),
                    "recommended":self.recommended_managers(),"demo":True,"demo_notice":DEMO_NOTICE})
            if act=="review":
                if b.get("status")!="completed":
                    return self.send_json(409,{"ok":False,"message":"완료된 동행에만 리뷰를 남길 수 있습니다."})
                try: rating=int(data.get("rating",5))
                except Exception: rating=0
                if not (1<=rating<=5):
                    return self.send_json(400,{"ok":False,"message":"별점은 1~5 사이로 선택해주세요."})
                if any(r.get("booking_id")==b["id"] for r in db.all("reviews")):
                    return self.send_json(409,{"ok":False,"message":"이미 리뷰를 작성했습니다."})
                with db.tx():
                    rid = db.next_id("reviews")
                    rv = {"id":rid,"booking_id":b["id"],"manager_id":b.get("manager_id"),"guardian_id":uid,
                          "rating":rating,"body":str(data.get("body",""))[:1000],"created_at":now()}
                    db.put("reviews",rid,rv); b["has_review"]=True; db.put("bookings",b["id"],b)
                    mgr = db.get("users",b.get("manager_id")) if b.get("manager_id") else None
                    if mgr:
                        revs=[r for r in db.all("reviews") if r.get("manager_id")==mgr["id"]]
                        prof=dict(mgr.get("profile") or {})
                        prof["rating"]=round(sum(r.get("rating",0) for r in revs)/len(revs),1)
                        prof["review_count"]=len(revs); mgr["profile"]=prof; db.put("users",mgr["id"],mgr)
                return self.send_json(201,{"ok":True,"review":rv})
            if act=="report":
                return self.send_json(200,{"ok":True,"demo":True,"share_url":f"/#/report/{b['id']}",
                    "report":{"booking_id":b["id"],"summary":"체험용 진료 리포트입니다.","created_at":now()}})
            if act=="applicants":
                apps = [a for a in db.all("applications") if a.get("booking_id")==b["id"]]
                return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"applicants":self.applicant_list(apps)})
            eb = enrich_booking(b)
            return self.send_json(200,{"ok":True,"booking":eb,"checkin":eb.get("checkin"),"checkin_code":eb.get("checkin_code"),
                "timeline":timeline(eb),
                "applications":self.applicant_list([a for a in db.all("applications") if a.get("booking_id")==b["id"]]) if (is_owner or is_admin) else [],
                "alimtalk_logs":[],"compensation_logs":[],
                "report":next((r for r in db.all("reports_care") if r.get("booking_id")==b["id"]),None),"review":next((r for r in db.all("reviews") if r.get("booking_id")==b["id"]),None),
                "sos":[sos_shape(s) for s in db.all("sos") if s.get("booking_id")==b["id"]],
                "demo_notice":DEMO_NOTICE})
        m = re.match(r"^/api/live/(\d+)$", path)
        if m:
            b = db.get("bookings",m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if u["role"]!="admin" and uid not in (b.get("guardian_id"), b.get("manager_id")):
                return self.send_json(403,{"ok":False,"message":"해당 예약의 보호자·매니저만 위치를 볼 수 있습니다."})
            eb = enrich_booking(b)
            loc_at = eb.get("manager_loc_at")
            status = location_status(eb)
            return self.send_json(200,{"ok":True,"booking":eb,"manager":eb.get("manager"),"checkin":eb.get("checkin"),
                "location_status":status,
                "manager_location":{"age_seconds":status["age_seconds"],"is_demo":status["is_demo"],"is_real":status["is_real"],
                    "label":"매니저 현재 위치","accuracy":eb.get("manager_loc_accuracy"),
                    "lat":eb.get("manager_lat") if eb.get("manager_lat") is not None else 37.4882,
                    "lng":eb.get("manager_lng") if eb.get("manager_lng") is not None else 127.0856,
                    "source":status["source"],"stale":status["stale"],
                    "stale_label":status["label"],"stale_level":status["level"],"updated_at":loc_at,
                    "warning":status["warning"]},
                "patient_location":{"address":eb["patient"]["address"],"label":eb["patient"]["name"],
                    "lat":eb["patient"]["lat"],"lng":eb["patient"]["lng"]},
                "progress":[{"key":"pickup","label":"픽업완료","at":eb.get("pickup_at"),"done":bool(eb.get("pickup_at"))},
                            {"key":"arrive","label":"병원도착","at":eb.get("arrive_at"),"done":bool(eb.get("arrive_at"))},
                            {"key":"return","label":"귀가완료","at":eb.get("return_at"),"done":bool(eb.get("return_at"))}],
                "timeline":timeline(eb),"demo_notice":DEMO_NOTICE})
        # gigs (간병 구인)
        if path=="/api/gigs" and method=="POST":
            if u.get("role") not in ("guardian","admin"):
                return self.send_json(403,{"ok":False,"message":"보호자 계정으로 구인해주세요."})
            if u.get("role")=="guardian" and u.get("status")!="active":
                return self.send_json(403,{"ok":False,"message":"승인된 계정만 구인할 수 있습니다."})
            allow=("start_date","end_date","start_time","end_time","shift","shift_start","shift_end","ward","room",
                   "place","hospital","address","care_scope","care_scope_labels","daily_rate","patient_name",
                   "patient_gender","patient_age","precautions","note","form_type","kind")
            with db.tx():
                gid = db.next_id("gigs")
                g = {k:data[k] for k in allow if k in data}
                g.update({"id":gid,"guardian_id":uid,"manager_id":None,"status":"received","created_at":now()})
                db.put("gigs",gid,g)
            return self.send_json(201,{"ok":True,"gig":enrich_gig(g),"recommended":self.recommended_managers(),
                "demo":True,"demo_notice":DEMO_NOTICE})
        if path=="/api/gigs" and method=="GET":
            if u["role"]=="admin": raw=db.all("gigs")
            elif u["role"]=="manager": raw=[g for g in db.all("gigs") if g.get("status")=="received" or g.get("manager_id")==uid]
            else: raw=[g for g in db.all("gigs") if g.get("guardian_id")==uid]
            gs=[]
            for g in raw:
                eg=enrich_gig(g)
                if u["role"]=="manager" and g.get("manager_id")!=uid: eg=mask_gig_pre_hire(eg)
                gs.append(eg)
            return self.send_json(200,{"ok":True,"gigs":gs,"items":gs})
        m = re.match(r"^/api/gigs/(\d+)(?:/(hire|cancel))?$", path)
        if m:
            g = db.get("gigs",m.group(1))
            if not g: return self.send_json(404,{"ok":False,"message":"구인을 찾을 수 없습니다."})
            is_owner=g.get("guardian_id")==uid; is_mgr=g.get("manager_id")==uid; is_admin=u["role"]=="admin"
            if m.group(2) in ("hire","cancel") and not (is_owner or is_admin):
                return self.send_json(403,{"ok":False,"message":"본인 구인만 처리할 수 있습니다."})
            if m.group(2)=="hire":
                mgr=db.get("users",data.get("manager_id")) if data.get("manager_id") else None
                if not mgr or mgr.get("role")!="manager" or mgr.get("status")!="active":
                    return self.send_json(403,{"ok":False,"message":"활동 중인 매니저만 고용할 수 있습니다."})
                with db.tx():
                    fresh = db.get("gigs", g["id"]) or g
                    if fresh.get("status")=="matched" and fresh.get("manager_id")==mgr["id"]:
                        return self.send_json(200,{"ok":True,"gig":enrich_gig(fresh),"duplicate":True,
                            "applicants":self.applicant_list([a for a in db.all("applications") if a.get("gig_id")==fresh["id"]])})
                    if fresh.get("status")!="received":
                        return self.send_json(409,{"ok":False,"message":"이미 마감된 구인입니다."})
                    fresh["manager_id"]=mgr["id"]; fresh["status"]="matched"; db.put("gigs",fresh["id"],fresh)
                    close_applications(mgr["id"], gig_id=fresh["id"]); self.notify(mgr["id"],"간병 매니저로 확정됐습니다","구인 상세를 확인해주세요.")
                    g = fresh
            elif m.group(2)=="cancel":
                with db.tx():
                    fresh = db.get("gigs", g["id"]) or g
                    fresh["status"]="cancelled"; fresh["cancel_reason"]=data.get("reason"); db.put("gigs",fresh["id"],fresh)
                    g = fresh
            elif not (is_owner or is_mgr or is_admin or (u["role"]=="manager" and g.get("status")=="received")):
                return self.send_json(403,{"ok":False,"message":"볼 수 없는 구인입니다."})
            apps = [a for a in db.all("applications") if a.get("gig_id")==g["id"]]
            eg=enrich_gig(g)
            if u["role"]=="manager" and g.get("manager_id")!=uid: eg=mask_gig_pre_hire(eg)
            return self.send_json(200,{"ok":True,"gig":eg,
                "applicants":self.applicant_list(apps) if (is_owner or is_admin) else [],"review":None})
        # manager
        if path in ("/api/manager/bookings","/api/manager/feed"):
            tab = qs.get("tab","all")
            allb = [enrich_booking(b) for b in db.all("bookings")]
            if path.endswith("feed"):
                items = [mask_booking_pre_hire(b) for b in allb if b.get("status")=="received"]
                for b in items:
                    b["applied"] = any(a.get("booking_id")==b["id"] and a.get("manager_id")==uid for a in db.all("applications"))
                    b["estimated_income"] = int(b.get("amount",0)*0.9)
                active = next((b for b in allb if b.get("manager_id")==uid and b.get("status")=="in_progress"),None)
                upcoming = next((b for b in allb if b.get("manager_id")==uid and b.get("status") in ("matched","accepted")),None)
                uc,un = unread_counts(uid)
                region = (manager_profile(u) or {}).get("region","서울 강남구")
                return self.send_json(200,{"ok":True,"items":items,"active":active,"upcoming":upcoming,
                    "my_region":region,"region":region,"region_change_allowed":True,"type":qs.get("type","walk"),
                    "unread_chats":uc,"unread_notifications":un})
            items = [b for b in allb if b.get("manager_id")==uid]
            if tab=="active": items = [b for b in items if b.get("status") in ("in_progress","matched","accepted")]
            return self.send_json(200,{"ok":True,"items":items,"bookings":items,"tab":tab})
        if path=="/api/manager/profile":
            if method in ("POST","PATCH"):
                if u.get("role")!="manager":
                    return self.send_json(403,{"ok":False,"message":"매니저 계정만 프로필을 수정할 수 있습니다."})
                if any(k in data for k in MANAGER_PROFILE_PROTECTED):  # 자격·보험·평점·승인 등 관리자 확인 항목 위조 차단
                    return self.send_json(400,{"ok":False,"message":"수정할 수 없는 항목이 포함되어 있습니다."})
                if reserved_name(data.get("activity_name")):
                    return self.send_json(400,{"ok":False,"message":"사용할 수 없는 활동명입니다."})
                prof = dict(u.get("profile") or {})
                for k,v in data.items():
                    if k in MANAGER_PROFILE_EDITABLE: prof[k]=v
                u["profile"]=prof; db.put("users",uid,u)
            return self.send_json(200,{"ok":True,"profile":manager_profile(u),"user":public_user(u)})
        if path=="/api/manager/account":
            if method=="POST":
                u["bank"]={"bank":data.get("bank",""),"account_no":data.get("account_no",""),"account_holder":data.get("account_holder","")}
                db.put("users",uid,u)
            return self.send_json(200,{"ok":True,"bank":u.get("bank") or {"bank":"","account_no":"","account_holder":""}})
        if path=="/api/manager/revenue":
            mine = [b for b in db.all("bookings") if b.get("manager_id")==uid]
            expected = int(sum(b.get("amount",0) for b in mine)*0.9)
            return self.send_json(200,{"ok":True,"month":datetime.now().strftime("%Y-%m"),"expected":expected,
                "approved":0,"available":0,"withdrawn":0,"settlements":[],"withdrawals":[],
                "bank":u.get("bank") or {"bank":"국민은행","account_no":"123456-**-****","account_holder":u.get("name","")}})
        if path=="/api/manager/withdraw":
            return self.send_json(200,{"ok":True,"demo":True,"message":"체험용: 실제 출금은 이루어지지 않습니다."})
        if path=="/api/manager/grade":
            prof = manager_profile(u) or {}
            return self.send_json(200,{"ok":True,"grade":prof.get("grade","일반"),"rating":prof.get("rating",0),
                "reviews":prof.get("review_count",0),"completed":0,"earned":0,"high_reviews":0,
                "last_updated":now()[:10],"next_review":now()[:10],
                "criteria":[{"grade":"프로","condition":"평점 4.5 이상","incentive":3},
                            {"grade":"베스트","condition":"평점 4.8 이상","incentive":5}]})
        if path=="/api/manager/schedule":
            month = qs.get("month",datetime.now().strftime("%Y-%m"))
            events = [{"booking_id":b["id"],"date":b.get("booking_date",""),"time":b.get("depart_time",""),
                       "name":b.get("patient_name","환자"),"status":b.get("status",""),"type":"walk"}
                      for b in db.all("bookings") if b.get("manager_id")==uid and str(b.get("booking_date","")).startswith(month)]
            return self.send_json(200,{"ok":True,"month":month,"events":events})
        m = re.match(r"^/api/manager/bookings/(\d+)/report$", path)
        if m and method=="POST":
            b = db.get("bookings",m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if b.get("manager_id")!=uid:
                return self.send_json(403,{"ok":False,"message":"담당 매니저만 리포트를 등록할 수 있습니다."})
            # multipart(사진 포함) / JSON 모두 허용. 사진은 메타데이터만 저장(체험용), 개수·크기·형식 제한.
            fields={}; photos=[]
            ctype=self.headers.get("Content-Type","")
            if "multipart/form-data" in ctype:
                raw=self._raw_body or b""
                boundary=ctype.split("boundary=")[-1].strip().strip('"')
                for part in raw.split(("--"+boundary).encode()):
                    if b"\r\n\r\n" not in part: continue
                    head,content=part.split(b"\r\n\r\n",1)
                    content=content.rstrip(b"\r\n-")
                    nm=re.search(rb'name="([^"]+)"',head)
                    if not nm: continue
                    name=nm.group(1).decode()
                    fn=re.search(rb'filename="([^"]*)"',head)
                    if fn and fn.group(1):
                        photos.append({"filename":fn.group(1).decode(errors="ignore")[:80],"size":len(content),
                                       "magic":content[:8]})
                    else:
                        fields.setdefault(name,[]).append(content.decode(errors="ignore"))
            else:
                fields={k:[str(v)] for k,v in data.items()}
            lines=[x.strip() for x in (fields.get("summary",[""])[0]).split("\n") if x.strip()]
            if not lines or len(lines)>3:
                return self.send_json(400,{"ok":False,"message":"진료 핵심 메모는 1~3줄로 입력해주세요."})
            if len(photos)>6:
                return self.send_json(400,{"ok":False,"message":"사진은 최대 6장까지 올릴 수 있습니다."})
            mine=[r for r in db.all("reports_care") if r.get("manager_id")==uid]
            if sum(len(r.get("photos") or []) for r in mine)+len(photos)>100:
                return self.send_json(429,{"ok":False,"message":"업로드 한도를 초과했습니다."})
            kinds=fields.get("photo_kinds",[])
            photo_meta=[]
            for i,ph in enumerate(photos):
                if ph["size"]>5*1024*1024:
                    return self.send_json(400,{"ok":False,"message":"사진은 장당 5MB 이하만 올릴 수 있습니다."})
                magic=ph["magic"]
                is_img=magic.startswith(b"\xff\xd8") or magic.startswith(b"\x89PNG") or magic.startswith(b"GIF8") or magic[4:8]==b"ftyp" or b"WEBP" in magic
                if not is_img:
                    return self.send_json(400,{"ok":False,"message":"이미지 파일만 업로드할 수 있습니다."})
                photo_meta.append({"kind":kinds[i] if i<len(kinds) else "prescription",
                    "kind_label":{"prescription":"처방전","receipt":"영수증","appointment":"예약증"}.get(kinds[i] if i<len(kinds) else "","처방전"),
                    "size":ph["size"],"url":"","demo":True,"uploaded_by":uid,"owner_id":uid})
            existing=next((r for r in db.all("reports_care") if r.get("booking_id")==b["id"]),None)
            if existing and existing.get("manager_id")!=uid:  # 본인(담당 매니저)이 올린 리포트만 수정
                return self.send_json(403,{"ok":False,"message":"본인이 등록한 리포트만 수정할 수 있습니다."})
            with db.tx():
                rid=existing["id"] if existing else db.next_id("reports_care")
                rep={"id":rid,"booking_id":b["id"],"manager_id":uid,"patient_name":b.get("patient_name"),
                     "lines":lines,"precautions":fields.get("precautions",[""])[0][:1000],
                     "next_visit_date":fields.get("next_visit_date",[""])[0],
                     "med_times":[{"label":l,"time":fields[k][0]} for k,l in
                         (("med_morning","아침"),("med_lunch","점심"),("med_evening","저녁")) if fields.get(k,[""])[0]],
                     "photos":photo_meta,"demo":True,"created_at":now()}
                db.put("reports_care",rid,rep); b["has_report"]=True; db.put("bookings",b["id"],b)
                self.notify(b.get("guardian_id"),"진료 리포트가 등록됐습니다","체험용 리포트입니다.")
            return self.send_json(201,{"ok":True,"report":rep,"demo":True})
        m = re.match(r"^/api/manager/bookings/(\d+)/(cancel|checkin|return-error|status)$", path)
        if m:
            b = db.get("bookings",m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if b.get("manager_id")!=uid:
                return self.send_json(403,{"ok":False,"message":"담당 매니저만 처리할 수 있습니다."})
            act = m.group(2)
            if act=="cancel":
                b["status"]="cancelled"; b["cancel_reason"]=data.get("reason"); b["canceled_by"]="manager"
                b["refund_rate"]=100; b["refund_amount"]=int(b.get("amount",0))
                b["refund"]={"amount":b["refund_amount"],"rate":100,"tier":100}
                self.notify(b.get("guardian_id"),"매니저 사정으로 취소됐습니다","전액 환불(체험용) 처리됩니다.")
            elif act=="checkin":
                if data.get("method")=="code" and str(data.get("code","")) != str(b.get("checkin_code") or "2468"):
                    return self.send_json(400,{"ok":False,"message":"현장 인증 코드가 올바르지 않습니다."})
                b["checkin_at"]=now(); b["checkin_method"]=data.get("method","code"); b["has_checkin"]=True
            elif act=="return-error":
                b["return_error_reason"]=data.get("reason"); b["return_error_at"]=now()
                self.notify(b.get("guardian_id"),"귀가 오류가 접수됐습니다",str(data.get("reason") or ""))
            elif act=="status":
                step=data.get("status")
                if step=="note":
                    b["clinical_note"]=str(data.get("note") or "")[:2000]
                elif step in ("pickup","arrived","exam_start","exam_end","returned"):
                    field={"pickup":"pickup_at","arrived":"arrive_at","exam_start":"exam_start_at",
                           "exam_end":"exam_end_at","returned":"return_at"}[step]
                    if not b.get(field): b[field]=now()  # 같은 단계 재전송은 한 번만 기록
                    if step=="pickup":
                        b["started_at"]=b.get("started_at") or b[field]; b["status"]="in_progress"
                    elif step=="returned":
                        b["status"]="completed"; b["ended_at"]=b[field]
                        # 추가금: 실제 소요가 예약 시간을 넘으면 30분 단위 올림 × 시간요금 (서버 계산)
                        try:
                            t0=datetime.strptime(str(b.get("pickup_at") or b.get("started_at")),"%Y-%m-%d %H:%M:%S")
                            t1=datetime.strptime(str(b[field]),"%Y-%m-%d %H:%M:%S")
                            elapsed_h=(t1-t0).total_seconds()/3600
                        except Exception: elapsed_h=0
                        over=max(0.0, elapsed_h-float(b.get("care_hours") or 3))
                        import math as _math
                        extra=int(_math.ceil(over*2)/2*int(float(load_settings()["hourly_rate"]))) if over>0 else 0
                        b["extra_amount"]=extra; b["final_amount"]=int(b.get("amount",0))+extra
                    else:
                        b["status"]="in_progress"
                    labels={"pickup":"환자 픽업 완료","arrived":"병원 도착","exam_start":"진료 시작",
                            "exam_end":"진료 완료","returned":"귀가 완료"}
                    self.notify(b.get("guardian_id"),labels[step],"체험용 알림입니다.")
                else:
                    return self.send_json(400,{"ok":False,"message":"알 수 없는 진행 단계입니다."})
            db.put("bookings",b["id"],b)
            return self.send_json(200,{"ok":True,"booking":enrich_booking(b),"demo":True})
        m = re.match(r"^/api/manager/gigs/(\d+)/care$", path)
        if m:
            g = db.get("gigs",m.group(1))
            if not g: return self.send_json(404,{"ok":False})
            if g.get("manager_id")!=uid:
                return self.send_json(403,{"ok":False,"message":"담당 매니저만 처리할 수 있습니다."})
            g["status"]="in_progress" if data.get("action")=="start" else "completed"
            db.put("gigs",g["id"],g)
            return self.send_json(200,{"ok":True,"gig":enrich_gig(g)})
        m = re.match(r"^/api/manager/jobs/([^/]+)/(\d+)(?:/(accept|apply|hide))?$", path)
        if m:
            kind, jid, act = m.group(1), int(m.group(2)), m.group(3)
            if u.get("role")!="manager":
                return self.send_json(403,{"ok":False,"message":"매니저 계정만 지원할 수 있습니다."})
            if act in ("accept","apply") and u.get("status")!="active":
                return self.send_json(403,{"ok":False,"message":"승인된 매니저만 지원할 수 있습니다."})
            if kind=="care":
                g = db.get("gigs",jid)
                if not g: return self.send_json(404,{"ok":False,"message":"구인을 찾을 수 없습니다."})
                if act in ("accept","apply"):
                    if g.get("status")!="received":
                        return self.send_json(409,{"ok":False,"message":"이미 마감된 구인입니다."})
                    if not any(a.get("gig_id")==jid and a.get("manager_id")==uid for a in db.all("applications")):
                        aid = db.next_id("applications")
                        db.put("applications",aid,{"id":aid,"gig_id":jid,"manager_id":uid,"status":"applied","created_at":now()})
                        self.notify(g.get("guardian_id"),"간병 지원자가 생겼습니다","지원자를 확인해주세요.")
                    if act=="accept":
                        g["manager_id"]=uid; g["status"]="matched"; db.put("gigs",jid,g)
                        close_applications(uid, gig_id=jid)
                eg=enrich_gig(g)
                if g.get("manager_id")!=uid: eg=mask_gig_pre_hire(eg)
                return self.send_json(200,{"ok":True,"gig":eg,"applicants":[]})
            b = db.get("bookings",jid)
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if act=="accept": return self.accept_booking(b, uid, data.get("version"))
            if act=="apply":
                if b.get("status")!="received":
                    return self.send_json(409,{"ok":False,"message":"이미 마감된 예약입니다."})
                if not any(a.get("booking_id")==jid and a.get("manager_id")==uid for a in db.all("applications")):
                    aid = db.next_id("applications")
                    db.put("applications",aid,{"id":aid,"booking_id":jid,"manager_id":uid,"status":"applied","created_at":now()})
                    b["applicant_count"]=sum(1 for a in db.all("applications") if a.get("booking_id")==jid and a.get("status")=="applied")
                    db.put("bookings",jid,b)
                    self.notify(b.get("guardian_id"),"지원한 매니저가 생겼습니다","지원자를 확인해주세요.")
            eb=enrich_booking(b)
            if b.get("manager_id")!=uid: eb=mask_booking_pre_hire(eb)
            return self.send_json(200,{"ok":True,"booking":eb})
        # patients / managers
        if path=="/api/patients":
            if method=="POST":
                pid = db.next_id("patients"); pat = {**data,"id":pid,"guardian_id":uid,"created_at":now()}
                db.put("patients",pid,pat); return self.send_json(201,{"ok":True,"patient":enrich_patient(pat)})
            pats = [enrich_patient(p) for p in db.all("patients") if p.get("guardian_id")==uid]
            return self.send_json(200,{"ok":True,"patients":pats,"items":pats})
        m = re.match(r"^/api/patients/(\d+)$", path)
        if m:
            pat = db.get("patients",m.group(1))
            if not pat or (u["role"]!="admin" and pat.get("guardian_id")!=uid):
                return self.send_json(404,{"ok":False,"message":"환자 정보를 찾을 수 없습니다."})
            if method=="DELETE": db.delete("patients",pat["id"]); return self.send_json(200,{"ok":True,"deleted":True})
            if method in ("POST","PATCH"): pat.update({k:v for k,v in data.items() if k not in ("id","guardian_id")}); db.put("patients",pat["id"],pat)
            return self.send_json(200,{"ok":True,"patient":enrich_patient(pat)})
        m = re.match(r"^/api/managers/(\d+)$", path)
        if m:
            mgr = db.get("users",m.group(1))
            if not mgr or mgr.get("role")!="manager": return self.send_json(404,{"ok":False,"message":"매니저를 찾을 수 없습니다."})
            revs = [{"body":r.get("body",""),"created_at":r.get("created_at",now()),"rating":r.get("rating",5)}
                    for r in db.all("reviews") if r.get("manager_id")==mgr["id"]]
            return self.send_json(200,{"ok":True,"manager":manager_profile(mgr),"reviews":revs})
        # cards / coupons
        if path=="/api/cards":
            if method=="POST":
                cid = db.next_id("cards")
                card = {"id":cid,"user_id":uid,"brand":data.get("brand","체험용 카드"),"card_type":"개인",
                        "last4":str(data.get("number","1234"))[-4:],"number":"****-****-****-"+str(data.get("number","1234"))[-4:],
                        "exp":data.get("exp",""),"is_default":0,"created_at":now(),"demo":True}
                db.put("cards",cid,card); return self.send_json(201,{"ok":True,"card":card,"demo":True})
            cards = [c for c in db.all("cards") if c.get("user_id")==uid]
            return self.send_json(200,{"ok":True,"cards":cards})
        m = re.match(r"^/api/cards/(\d+)$", path)
        if m:
            card=db.get("cards",m.group(1))
            if not card or card.get("user_id")!=uid:
                return self.send_json(404,{"ok":False,"message":"카드를 찾을 수 없습니다."})
            if method=="DELETE": db.delete("cards",m.group(1))
            return self.send_json(200,{"ok":True})
        if path=="/api/coupons":
            cs = [c for c in db.all("coupons") if c.get("user_id")==uid]
            return self.send_json(200,{"ok":True,"coupons":cs})
        if path=="/api/coupons/register":
            return self.send_json(200,{"ok":True,"demo":True,"message":"체험용 쿠폰이 등록됐습니다."})
        # SOS
        if path=="/api/sos" and method=="POST":
            import time as _t
            sid = db.next_id("sos")
            s = {"id":sid,"user_id":uid,"booking_id":data.get("booking_id"),"message":data.get("message",""),
                 "status":"sending","demo":True,"demo_notice":DEMO_NOTICE,"created_at":now(),"created_ts":_t.time(),
                 "location":data.get("location"),"location_at":now(),"retry_count":0}
            db.put("sos",sid,s); self.notify(uid,"SOS가 접수됐습니다","체험용 SOS 기록입니다.")
            return self.send_json(201,{"ok":True,"sos":sos_shape(s),"demo":True})
        m = re.match(r"^/api/sos/(\d+)(?:/(ack|cancel|retry))?$", path)
        if m:
            s = db.get("sos",m.group(1))
            if not s: return self.send_json(404,{"ok":False,"message":"SOS를 찾을 수 없습니다."})
            if s.get("user_id")!=uid and u["role"]!="admin":
                return self.send_json(403,{"ok":False,"message":"본인 SOS만 처리할 수 있습니다."})
            act = m.group(2)
            if act=="ack": s["status"]="acknowledged"; s["ack_at"]=now()
            elif act=="cancel": s["status"]="cancelled"
            elif act=="retry": s["retry_count"]=s.get("retry_count",0)+1; s["status"]="sending"
            if act: db.put("sos",s["id"],s)
            return self.send_json(200,{"ok":True,"sos":sos_shape(s),"resent":act=="retry"})
        # chats
        if path=="/api/chats" and method=="GET":
            cs = [enrich_chat(c,uid) for c in db.all("chats") if uid in c.get("participants",[])]
            return self.send_json(200,{"ok":True,"chats":cs,"items":cs,"total":len(cs)})
        if path=="/api/chats/open" and method=="POST":
            other = data.get("other_id") or data.get("manager_id") or data.get("user_id")
            cid = db.next_id("chats")
            c = {"id":cid,"participants":[uid,other],"booking_id":data.get("booking_id"),"created_at":now()}
            db.put("chats",cid,c)
            return self.send_json(201,{"ok":True,"chat":enrich_chat(c,uid),"chat_id":cid})
        if path=="/api/chats/delete" and method=="POST":
            for cid in data.get("ids",[]):
                c=db.get("chats",cid)
                if c and uid in c.get("participants",[]): db.delete("chats",cid)
            return self.send_json(200,{"ok":True})
        if path=="/api/support/chat" and method=="POST":
            existing = next((c for c in db.all("chats") if c.get("is_support") and uid in c.get("participants",[])),None)
            if existing: return self.send_json(200,{"ok":True,"chat_id":existing["id"],"chat":enrich_chat(existing,uid)})
            cid = db.next_id("chats")
            c = {"id":cid,"participants":[uid,0],"booking_id":None,"is_support":True,"created_at":now()}
            db.put("chats",cid,c)
            return self.send_json(201,{"ok":True,"chat_id":cid,"chat":enrich_chat(c,uid)})
        m = re.match(r"^/api/chats/(\d+)/messages$", path)
        if m:
            cid = int(m.group(1)); chat = db.get("chats",cid)
            if not chat or (uid not in chat.get("participants",[]) and u["role"]!="admin"):
                return self.send_json(403,{"ok":False,"message":"참여 중인 채팅만 볼 수 있습니다."})
            if method=="POST":
                mid = db.next_id("messages")
                msg = {"id":mid,"chat_id":cid,"sender_id":uid,"sender_role":u.get("role"),
                       "body":str(data.get("body",data.get("message","")))[:1000],"is_read":0,"created_at":now()}
                db.put("messages",mid,msg); return self.send_json(201,{"ok":True,"message":msg})
            msgs = sorted([x for x in db.all("messages") if x.get("chat_id")==cid], key=lambda x:x.get("id",0))
            ec = enrich_chat(chat,uid) if chat else {"other":{"id":0,"name":"상대","activity_name":"상대"},"booking":None,"is_support":False}
            return self.send_json(200,{"ok":True,"chat_id":cid,"is_support":ec["is_support"],"other":ec["other"],
                                       "booking":ec["booking"],"messages":msgs,"items":msgs})
        # notifications
        if path=="/api/notifications":
            ns = [n for n in db.all("notifications") if n.get("user_id")==uid]
            return self.send_json(200,{"ok":True,"notifications":ns,"items":ns,
                "unread":sum(1 for n in ns if not n.get("is_read") and not n.get("read"))})
        if path=="/api/notifications/read-all":
            for n in db.all("notifications"):
                if n.get("user_id")==uid: n["read"]=True; n["is_read"]=1; db.put("notifications",n["id"],n)
            return self.send_json(200,{"ok":True})
        m = re.match(r"^/api/notifications/(\d+)/read$", path)
        if m:
            n = db.get("notifications",m.group(1))
            if n and n.get("user_id")==uid: n["read"]=True; n["is_read"]=1; db.put("notifications",n["id"],n)
            return self.send_json(200,{"ok":True})
        # community / support content
        if path=="/api/community/categories":
            cats = [{"name":"병원동행","subs":["후기","질문","정보"]},{"name":"간병","subs":["후기","질문","구인"]},
                    {"name":"자유","subs":["일상","고민"]}]
            return self.send_json(200,{"ok":True,"categories":cats})
        if path=="/api/posts":
            if method=="POST":
                pid = db.next_id("posts")
                post = {"id":pid,"user_id":uid,"author_name":u.get("name","회원"),"role":u.get("role"),
                        "category":data.get("category","자유"),"sub_category":data.get("sub_category",""),
                        "title":data.get("title",""),"body":data.get("body",""),"likes":0,"dislikes":0,"views":0,
                        "comment_count":0,"deleted":0,"created_at":now()}
                db.put("posts",pid,post); return self.send_json(201,{"ok":True,"post":post})
            posts = [p for p in db.all("posts") if not p.get("deleted")]
            cats = sorted({p.get("category","자유") for p in posts}) or ["병원동행","간병","자유"]
            return self.send_json(200,{"ok":True,"posts":posts,"items":posts,"categories":cats})
        m = re.match(r"^/api/posts/(\d+)(?:/(comments|vote))?$", path)
        if m:
            post = db.get("posts",m.group(1))
            if not post: return self.send_json(404,{"ok":False,"message":"게시글을 찾을 수 없습니다."})
            if m.group(2)=="comments" and method=="POST":
                cid = db.next_id("comments")
                cm = {"id":cid,"post_id":post["id"],"user_id":uid,"parent_id":data.get("parent_id"),
                      "body":data.get("body",""),"likes":0,"deleted":0,"created_at":now()}
                db.put("comments",cid,cm); return self.send_json(201,{"ok":True,"comment":cm})
            if m.group(2)=="vote":
                return self.send_json(200,{"ok":True,"my_vote":data.get("vote")})
            comments = [c for c in db.all("comments") if c.get("post_id")==post["id"]]
            return self.send_json(200,{"ok":True,"post":post,"comments":comments,
                                       "comment_count":len(comments),"my_vote":None})
        if path=="/api/reports":
            if method=="POST":
                rid = db.next_id("reports")
                rep = {"id":rid,"user_id":uid,**data,"status":"received","created_at":now()}
                db.put("reports",rid,rep); return self.send_json(201,{"ok":True,"report":rep})
            reps = [r for r in db.all("reports") if r.get("user_id")==uid]
            return self.send_json(200,{"ok":True,"reports":reps,"items":reps,"counts":{"today":0}})
        for coll,key in (("faqs","faqs"),("notices","notices"),("terms","terms")):
            if path==f"/api/{coll}":
                items = terms_list() if coll=="terms" else db.all(coll)
                return self.send_json(200,{"ok":True,key:items,"items":items})
            m = re.match(rf"^/api/{coll}/(\d+)$", path)
            if m:
                item = db.get(coll,m.group(1))
                if not item: return self.send_json(404,{"ok":False,"message":"찾을 수 없습니다."})
                singular = {"faqs":"faq","notices":"notice","terms":"term"}[coll]
                return self.send_json(200,{"ok":True,singular:item})
        if path.startswith("/api/admin"):
            return self.admin(path, method, data, qs)
        key = seg[-1] if seg else "items"
        return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"items":[],"bookings":[],"posts":[],
                                   "notices":[],"faqs":[],"terms":[],"cards":[],"coupons":[],"gigs":[],"reports":[],
                                   "categories":[],"places":[],"results":[],"history":[],"searches":[],"keywords":[],key:[]})

    def recommended_managers(self, limit=3):
        mgrs=[m for m in db.all("users") if m.get("role")=="manager" and m.get("status")=="active"]
        mgrs.sort(key=lambda m:-((m.get("profile") or {}).get("rating",0)))
        return [manager_profile(m) for m in mgrs[:limit]]
    def applicant_list(self, apps):
        out = []
        for a in apps:
            mgr = db.get("users",a.get("manager_id"))
            if not mgr: continue
            prof = manager_profile(mgr)
            prof["application_status"] = a.get("status","applied")
            prof["hired"] = a.get("status")=="hired"
            out.append(prof)
        return out

    def notify(self, uid, title, body=""):
        nid = db.next_id("notifications")
        db.put("notifications",nid,{"id":nid,"user_id":uid,"kind":"booking","title":title,"body":body,
                                    "text":title,"link":None,"is_read":0,"read":False,"created_at":now()})

    def accept_booking(self, b, manager_id, version=None, repeat_ok=False):
        mgr = db.get("users",manager_id)
        if not mgr or mgr.get("role")!="manager" or mgr.get("status")!="active":
            return self.send_json(403,{"ok":False,"message":"활동 중인 매니저만 고용할 수 있습니다."})
        duplicate = False; err = None
        with db.tx():  # 예약 배정·지원 마감·알림을 한 트랜잭션으로 (동시 수락 직렬화)
            fresh = db.get("bookings", b["id"]) or b
            if fresh.get("status") in ("matched","accepted") and fresh.get("manager_id")==manager_id and repeat_ok:
                duplicate = True; b = fresh  # 같은 고용 요청 재전송: 부수효과 없이 기존 결과 반환
            elif fresh.get("status") not in ("requested","received") or (version is not None and int(version)!=fresh.get("version",1)):
                err = (409, {"ok":False,"message":"이미 수락된 예약입니다."})
            else:
                for other in db.all("bookings"):
                    if other.get("id")==fresh.get("id"): continue
                    if other.get("manager_id")==manager_id and other.get("status") in ("matched","accepted","in_progress","active") \
                       and other.get("booking_date")==fresh.get("booking_date") and other.get("depart_time")==fresh.get("depart_time"):
                        err = (409, {"ok":False,"message":"같은 시간에 이미 예약이 있습니다."}); break
                if err is None:
                    fresh["status"]="matched"; fresh["manager_id"]=manager_id; fresh["version"]=fresh.get("version",1)+1
                    db.put("bookings",fresh["id"],fresh); close_applications(manager_id, booking_id=fresh["id"])
                    self.notify(manager_id,"매니저로 확정됐습니다","예약 상세를 확인해주세요.")
                    self.notify(fresh.get("guardian_id"),"도우미가 확정되었습니다","체험용 매칭입니다.")
                    b = fresh
        if err: return self.send_json(err[0], err[1])
        out = {"ok":True,"booking":enrich_booking(b)}
        if duplicate: out["duplicate"] = True
        return self.send_json(200, out)

    def admin(self, path, method, data, qs=None):
        qs = qs or {}
        users = db.all("users")
        members = [public_user(x) for x in users if x.get("role")=="guardian"]
        managers = [public_user(x) for x in users if x.get("role")=="manager"]
        bookings = [enrich_booking(b) for b in db.all("bookings")]
        gigs = [enrich_gig(g) for g in db.all("gigs")]
        if path=="/api/admin/summary":
            revenue = sum(b.get("amount",0) for b in bookings if b.get("status")!="cancelled")
            return self.send_json(200,{"ok":True,"unread":0,
                "stats":{"members":len(members),"managers":len(managers),"month_bookings":len(bookings),
                         "month_gigs":len(gigs),"month_revenue":revenue,"month_fee":int(revenue*0.1),
                         "pending_managers":sum(1 for m in managers if m.get("status")=="pending"),
                         "pending_settlements":0,"pending_settlement_amount":0,"reports_today":0,
                         "total_fee":int(revenue*0.1),"total_settlement":int(revenue*0.9)},
                "recent_bookings":bookings[:5],"recent_gigs":gigs[:5],
                "series":[{"label":f"{i}일","revenue":0,"bookings":0} for i in range(1,8)],"demo":True})
        if path=="/api/admin/members":
            counts = {"total":len(members),"active":sum(1 for m in members if m.get("status")=="active"),
                      "pending":sum(1 for m in members if m.get("status")=="pending"),
                      "suspended":0,"withdrawn":0}
            return self.send_json(200,{"ok":True,"members":members,"items":members,"counts":counts})
        if path=="/api/admin/managers":
            counts = {"total":len(managers),"active":sum(1 for m in managers if m.get("status")=="active"),
                      "pending":sum(1 for m in managers if m.get("status")=="pending"),"withdrawn":0}
            return self.send_json(200,{"ok":True,"managers":managers,"items":managers,"counts":counts})
        if path=="/api/admin/accounts":
            accts = [public_user(x) for x in users if x.get("role")=="admin"]
            return self.send_json(200,{"ok":True,"accounts":accts,"items":accts})
        if path=="/api/admin/bookings":
            return self.send_json(200,{"ok":True,"bookings":bookings,"items":bookings})
        if path=="/api/admin/gigs":
            return self.send_json(200,{"ok":True,"gigs":gigs,"items":gigs})
        if path=="/api/admin/posts":
            posts = db.all("posts"); return self.send_json(200,{"ok":True,"posts":posts,"items":posts})
        if path=="/api/admin/reports":
            reps = db.all("reports")
            return self.send_json(200,{"ok":True,"reports":reps,"items":reps,"counts":{"today":0}})
        if path=="/api/admin/reviews":
            revs = db.all("reviews"); return self.send_json(200,{"ok":True,"reviews":revs,"items":revs})
        if path=="/api/admin/payments":
            pays = [{"id":b["id"],"booking_id":b["id"],"code":b.get("code"),"amount":b.get("amount",0),
                     "status":b.get("payment_status","paid"),"method":b.get("pay_method","카드"),
                     "created_at":b.get("created_at",now())} for b in bookings]
            return self.send_json(200,{"ok":True,"payments":pays,"items":pays,
                "summary":{"count":len(pays),"paid":sum(p["amount"] for p in pays),"cancelled":0}})
        if path=="/api/admin/settlements":
            return self.send_json(200,{"ok":True,"settlements":[],"items":[],
                "summary":{"approved":0,"fee":0,"paid":0,"pending":0}})
        if path=="/api/admin/incentives":
            return self.send_json(200,{"ok":True,"incentives":[],"items":[],"rates":{"best":5,"pro":3}})
        if path=="/api/admin/messenger":
            chats = [enrich_chat(c,999) for c in db.all("chats")]
            return self.send_json(200,{"ok":True,"chats":chats,"items":chats})
        if path=="/api/admin/notifications":
            return self.send_json(200,{"ok":True,"notifications":[],"items":[]})
        if path=="/api/admin/audit-logs":
            return self.send_json(200,{"ok":True,"logs":[],"items":[],"total":0,"limit":100,"offset":0,
                "facets":{"actions":[],"actor_roles":[],"resource_types":[]}})
        if path=="/api/admin/retention":
            return self.send_json(200,{"ok":True,"demo_notice":"체험용 — 서버 DB에 저장된 데이터를 대상으로 합니다.",
                "counts":{"alimtalk":0,"audit_logs":0,"care_reports":0,"location":0,"notifications":len(db.all("notifications")),
                          "report_photos":0,"searches":0,"sos":len(db.all("sos"))},
                "immediate":["환자 정보 삭제 요청 시 즉시 삭제","회원 탈퇴 시 개인 식별 정보 비식별화/삭제"],
                "last_run":None,
                "policy":[{"key":"location","label":"위치정보 (마지막 수신 위치)","retention_days":30,"auto":True,
                           "basis":"위치정보의 보호 및 이용 등에 관한 법률","scope":"bookings.manager_lat/lng","trigger":"보관기간 경과 시 자동 파기"},
                          {"key":"sos","label":"SOS 기록","retention_days":365,"auto":True,
                           "basis":"안전사고 대응 기록","scope":"sos","trigger":"보관기간 경과 시 자동 파기"}]})
        if path=="/api/admin/settings":
            settings = load_settings()
            if method in ("POST","PATCH"):
                for k in settings:
                    if k in data: settings[k]=str(data[k])
                db.put("settings",1,settings)
            return self.send_json(200,{"ok":True,"settings":settings,
                "compensation_policy":{"late":[
                    {"key":"on_time","label":"정시 또는 10분 미만 지각","min_late":None,"max_late":10,"deduction_rate":0,"refund_rate":0,"rule":"10분 미만 지각은 감액·환불 없음"},
                    {"key":"late_minor","label":"10분 이상 ~ 30분 미만 지각","min_late":10,"max_late":30,"deduction_rate":10,"refund_rate":10,"rule":"매니저 정산 10% 감액, 보호자 10% 환불"},
                    {"key":"late_major","label":"30분 이상 지각","min_late":30,"max_late":None,"deduction_rate":30,"refund_rate":30,"rule":"매니저 정산 30% 감액, 보호자 30% 환불"}],
                    "manager_cancel":{"key":"manager_cancel","label":"매니저 사정으로 예약 취소","deduction_rate":0,"refund_rate":100,"replacement":True,"rule":"100% 환불, 대체 매칭 우선"},
                    "no_show":{"key":"no_show","label":"노쇼 · 결근 (무단 미출근)","deduction_rate":100,"refund_rate":100,"replacement":True,"rule":"100% 환불, 정산 몰수, 대체 매칭 우선"}},
                "compensation_policy_text":["매니저 지각 10분 이상 30분 미만: 정산 10% 감액 · 보호자 10% 환불",
                                            "노쇼·결근: 보호자 100% 환불 · 정산 100% 몰수"]})
        for coll in ("notices","faqs","terms","coupons"):
            if path==f"/api/admin/{coll}":
                items = db.all(coll)
                return self.send_json(200,{"ok":True,coll:items,"items":items})
        # detail / action endpoints: return enriched object or ok
        m = re.match(r"^/api/admin/(members|managers|bookings|gigs|posts|live)/(\d+)(?:/(status|verify|insurance|cancel|compensation|delete))?$", path)
        if m:
            kind, oid, act = m.group(1), int(m.group(2)), m.group(3)
            if kind in ("members","managers"):
                target = db.get("users",oid)
                if not target: return self.send_json(404,{"ok":False,"message":"회원을 찾을 수 없습니다."})
                if act=="status" and method in ("POST","PATCH"):
                    new_status = data.get("status",target.get("status"))
                    if new_status not in ALLOWED_USER_STATUSES:
                        return self.send_json(400,{"ok":False,"message":"알 수 없는 회원 상태입니다."})
                    target["status"]=new_status; db.put("users",oid,target)
                    if is_blocked_status(new_status):  # 정지·해지 시 기존 세션도 즉시 무효화
                        db.delete_user_sessions(oid)
                if act in ("verify","insurance"):
                    prof=dict(target.get("profile") or {})
                    if act=="verify":
                        prof["credential_status"]="verified"; prof["credential_checked_at"]=now()[:10]; prof["credential_is_demo"]=False
                    else:
                        prof["insurance_status"]="verified"; prof["insurance_checked_at"]=now()[:10]; prof["insurance_is_demo"]=False
                    target["profile"]=prof; db.put("users",oid,target)
                return self.send_json(200,{"ok":True,"member":public_user(target),"manager":public_user(target),"user":public_user(target)})
            if kind in ("bookings","live"):
                b = db.get("bookings",oid)
                if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
                if act=="cancel": b["status"]="cancelled"; db.put("bookings",oid,b)
                eb = enrich_booking(b)
                return self.send_json(200,{"ok":True,"booking":eb,"manager":eb.get("manager"),
                    "timeline":timeline(eb),"demo_notice":DEMO_NOTICE,
                    "manager_location":{"label":"매니저 현재 위치","lat":eb.get("manager_lat") or 37.4882,
                                        "lng":eb.get("manager_lng") or 127.0856,"is_demo":True,"stale":not eb.get("manager_loc_at"),
                                        "stale_label":"위치 수신 중" if eb.get("manager_loc_at") else "위치 미수신",
                                        "updated_at":eb.get("manager_loc_at"),"warning":""},
                    "patient_location":{"label":eb["patient"]["name"],"address":eb["patient"]["address"],
                                        "lat":eb["patient"]["lat"],"lng":eb["patient"]["lng"]},
                    "location_status":{"label":"위치 수신 중" if eb.get("manager_loc_at") else "위치 미수신",
                                       "level":"ok" if eb.get("manager_loc_at") else "unknown","is_demo":True,
                                       "stale":not eb.get("manager_loc_at"),"warning":""}})
            if kind=="gigs":
                g = db.get("gigs",oid)
                if not g: return self.send_json(404,{"ok":False,"message":"구인을 찾을 수 없습니다."})
                return self.send_json(200,{"ok":True,"gig":enrich_gig(g),
                    "applicants":self.applicant_list([a for a in db.all("applications") if a.get("gig_id")==oid])})
            if kind=="posts":
                post = db.get("posts",oid)
                if act=="delete" and post: post["deleted"]=1; db.put("posts",oid,post)
                return self.send_json(200,{"ok":True,"post":post,
                    "comments":[c for c in db.all("comments") if c.get("post_id")==oid]})
        m = re.match(r"^/api/admin/messenger/(\d+)$", path)
        if m:
            cid=int(m.group(1)); chat=db.get("chats",cid)
            msgs=sorted([x for x in db.all("messages") if x.get("chat_id")==cid],key=lambda x:x.get("id",0))
            return self.send_json(200,{"ok":True,"chat":enrich_chat(chat,999) if chat else None,"messages":msgs})
        # remaining admin actions (approve/resolve/purge/reset-password/cancel payment/delete comment·review)
        return self.send_json(200,{"ok":True,"demo":True,"items":[],"demo_notice":DEMO_NOTICE})


if __name__=="__main__":
    seed()
    port = int(os.environ.get("PORT","8000"))
    print(f"protector-v2 listening on {port} (db={'postgres' if db.pg else 'sqlite'})")
    ThreadingHTTPServer(("0.0.0.0",port), H).serve_forever()
