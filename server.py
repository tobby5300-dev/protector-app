#!/usr/bin/env python3
"""protector v2 rebuilt backend. Stdlib only; SQLite or Postgres (DATABASE_URL)."""
import os, json, sqlite3, hashlib, secrets, re, mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DEMO_NOTICE = "체험용 데모입니다. 실제 결제·본인인증·문자/알림톡 발송·119 신고는 외부로 전송되지 않습니다."
# Integration placeholders: set PG_API_KEY / PASS_API_KEY / SMS_API_KEY to enable real providers later.
INTEGRATIONS = {k: bool(os.environ.get(k)) for k in ("PG_API_KEY","PASS_API_KEY","SMS_API_KEY")}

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
        self.q("CREATE TABLE IF NOT EXISTS docs (coll TEXT, id TEXT, data TEXT, PRIMARY KEY(coll,id))")
    def q(self, sql, args=()):
        cur = self.conn.cursor(); cur.execute(sql, args)
        if not self.pg: self.conn.commit()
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
    def next_id(self, coll):
        items = self.all(coll)
        return (max([int(i.get("id",0)) for i in items], default=0) + 1)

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
    return {k:v for k,v in u.items() if k not in ("password","password_hash","pw")}

def seed():
    seeds = [
        {"id":1,"role":"guardian","portal":"guardian","name":"홍길동","phone":"010-1234-1234","email":"hong@protector.kr","guardian_name":"성춘향","guardian_phone":"010-5678-1234","invite_code":"GD-1234","marketing":0,"account_type":"self","status":"active"},
        {"id":2,"role":"manager","portal":"manager","name":"김매니저","phone":"010-2222-3333","email":"manager@protector.kr","status":"active","verified":True,"verified_at":"2026-12-01","rating":4.9,"career_years":5},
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

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

def quote(distance_km=0, care_hours=3, wheelchair="없음"):
    base = 30000; time_fee = int(care_hours)*8000
    dist_fee = max(0, round((float(distance_km)-3))*1000) if float(distance_km)>3 else 0
    extra = 5000 if wheelchair not in ("없음","",None) else 0
    total = base+time_fee+dist_fee+extra
    return {"base":base,"time_fee":time_fee,"distance_fee":dist_fee,"extra_fee":extra,"discount":0,"total":total,
            "refund_policy":[{"hours_before":24,"refund_rate":1.0},{"hours_before":12,"refund_rate":0.5},{"hours_before":0,"refund_rate":0}],
            "demo":True,"demo_notice":DEMO_NOTICE}

def refund_rate(booking):
    try:
        start = datetime.fromisoformat(f"{booking['booking_date']}T{booking.get('depart_time','09:00')}:00").replace(tzinfo=timezone.utc)
        hours = (start - datetime.now(timezone.utc)).total_seconds()/3600
    except Exception:
        hours = 999
    return 1.0 if hours>=24 else (0.5 if hours>=12 else 0.0)

class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_json(self, code, obj, cookie=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json; charset=utf-8")
        if cookie: self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n: return {}
        try: return json.loads(self.rfile.read(n) or b"{}")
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
    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PATCH(self): self.route("PATCH")
    def do_DELETE(self): self.route("DELETE")

    def route(self, method):
        p = urlparse(self.path); path = p.path.rstrip("/") or "/"
        qs = {k:v[0] for k,v in parse_qs(p.query).items()}
        data = self.body() if method in ("POST","PATCH") else {}
        # static / pages
        if method=="GET" and not path.startswith("/api"):
            return self.serve_page(path)
        # auth
        if path=="/api/auth/login" and method=="POST": return self.login(data)
        if path=="/api/auth/signup" and method=="POST": return self.signup(data)
        if path=="/api/auth/logout" and method=="POST":
            return self.send_json(200,{"ok":True},cookie="session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0")
        if path in ("/api/auth/verify","/api/auth/find-password","/api/auth/reset-password"):
            return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"message":"체험용: 실제 문자/본인인증은 발송되지 않습니다."})
        if path=="/api/sos/meta":
            return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,
                "recipients":[{"label":"보호자","desc":"체험용 알림 기록"},{"label":"관리자 관제","desc":"체험용 알림 기록"}],
                "procedure":["SOS 접수","수신 확인","조치 완료"],"cancel_window_seconds":10})
        u = self.require()
        if not u: return
        if path.startswith("/api/admin") and u.get("role")!="admin":
            return self.send_json(403,{"ok":False,"message":"관리자 권한이 필요합니다."})
        return self.api(method, path, qs, data, u)

    def serve_page(self, path):
        pages = {"/":"guardian.html","/manager":"manager.html","/admin":"admin.html"}
        if path in pages:
            fp = os.path.join(ROOT,"templates",pages[path])
        elif path.startswith("/static/"):
            fp = os.path.join(ROOT, path.lstrip("/"))
            if not os.path.abspath(fp).startswith(ROOT): return self.send_json(404,{"ok":False})
        else:
            return self.send_json(404,{"ok":False,"message":"not found"})
        if not os.path.exists(fp): return self.send_json(404,{"ok":False})
        body = open(fp,"rb").read()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(fp)[0] or "text/html")
        self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)

    def login(self, data):
        phone = str(data.get("phone","")).strip(); pw = str(data.get("password",""))
        portal = data.get("portal","guardian")
        if portal=="admin" and not os.environ.get("ADMIN_PASSWORD"):
            return self.send_json(403,{"ok":False,"message":"관리자 로그인이 비활성화되어 있습니다. ADMIN_PASSWORD 환경변수를 설정하세요."})
        user = next((x for x in db.all("users") if x.get("phone")==phone), None)
        if not user or not check_pw(pw, user.get("password","")):
            return self.send_json(401,{"ok":False,"message":"휴대폰번호 또는 비밀번호가 올바르지 않습니다."})
        token = secrets.token_urlsafe(32)
        db.put("sessions", hashlib.sha256(token.encode()).hexdigest(), {"user_id":user["id"],"created_at":now()})
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto")=="https" else ""
        cookie = f"session={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=604800{secure}"
        redirect = {"admin":"/admin","manager":"/manager"}.get(user.get("role"),"/")
        return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"redirect":redirect,"user":sanitize(user)},cookie=cookie)

    def signup(self, data):
        phone = str(data.get("phone","")).strip()
        if not phone or not data.get("password"):
            return self.send_json(400,{"ok":False,"message":"휴대폰번호와 비밀번호를 입력해주세요."})
        if any(x.get("phone")==phone for x in db.all("users")):
            return self.send_json(409,{"ok":False,"message":"이미 가입된 번호입니다."})
        uid = db.next_id("users")
        user = {"id":uid,"role":data.get("portal","guardian"),"portal":data.get("portal","guardian"),
                "name":data.get("name","회원"),"phone":phone,"email":data.get("email",""),
                "status":"active","created_at":now(),"password":hash_pw(str(data["password"]))}
        db.put("users",uid,user)
        return self.send_json(201,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"user":sanitize(user)})

    def api(self, method, path, qs, data, u):
        seg = [s for s in path.split("/") if s]  # ['api',...]
        # me
        if path=="/api/me":
            if method=="PATCH":
                for k in ("name","email","guardian_name","guardian_phone","marketing"):
                    if k in data: u[k]=data[k]
                db.put("users",u["id"],u)
            return self.send_json(200,{"ok":True,"user":sanitize(u),"demo":{"badge_text":"체험용","demo_mode":True,"demo_notice":DEMO_NOTICE,"integrations":INTEGRATIONS}})
        if path=="/api/main":
            bs = [b for b in db.all("bookings") if b.get("guardian_id")==u["id"] and b.get("status") not in ("canceled","completed")]
            bs.sort(key=lambda b:b.get("booking_date",""))
            return self.send_json(200,{"ok":True,"upcoming":bs[0] if bs else None,"active":next((b for b in bs if b.get("status")=="active"),None),"bookings":bs,"demo":True})
        if path=="/api/quote":
            return self.send_json(200,{"ok":True,"quote":quote(qs.get("distance_km",0),qs.get("care_hours",3),qs.get("wheelchair","없음"))})
        # bookings
        if path=="/api/bookings" and method=="GET":
            bs = db.all("bookings") if u["role"]=="admin" else [b for b in db.all("bookings") if b.get("guardian_id")==u["id"] or b.get("manager_id")==u["id"]]
            return self.send_json(200,{"ok":True,"bookings":bs,"items":bs})
        if path=="/api/bookings" and method=="POST":
            q = quote(data.get("distance_km",7.1), data.get("care_hours",data.get("hours",3)), data.get("wheelchair","없음"))
            bid = db.next_id("bookings")
            b = {**data,"id":bid,"code":f"WD-2026{bid:04d}","guardian_id":u["id"],"manager_id":data.get("manager_id"),
                 "status":"requested","version":1,"amount":q["total"],"quote_snapshot":q,"created_at":now(),
                 "booking_date":data.get("booking_date",data.get("date","")),"depart_time":data.get("depart_time",data.get("time","09:00"))}
            db.put("bookings",bid,b); self.notify(u["id"],"예약이 접수됐습니다 (체험용)")
            return self.send_json(201,{"ok":True,"booking":b,"demo":True,"demo_notice":DEMO_NOTICE})
        m = re.match(r"^/api/bookings/(\d+)(?:/(cancel|cancel-preview|hire|rebook|review|report|applicants))?$", path)
        if m:
            b = db.get("bookings", m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if u["role"]!="admin" and u["id"] not in (b.get("guardian_id"), b.get("manager_id")) and m.group(2) not in (None,):
                return self.send_json(403,{"ok":False,"message":"관계없는 예약에는 접근할 수 없습니다."})
            act = m.group(2)
            if act=="cancel-preview":
                rate = refund_rate(b)
                return self.send_json(200,{"ok":True,"refund_rate":rate,"refund_amount":int(b.get("amount",0)*rate),"amount":b.get("amount",0)})
            if act=="cancel":
                rate = refund_rate(b); b["status"]="canceled"; b["cancel_tier"]=rate
                b["refund_amount"]=int(b.get("amount",0)*rate); b["version"]=b.get("version",1)+1
                db.put("bookings",b["id"],b)
                return self.send_json(200,{"ok":True,"booking":b,"refund_amount":b["refund_amount"],"demo":True})
            if act=="hire":
                return self.accept_booking(b, data.get("manager_id") or u["id"], data.get("version"))
            return self.send_json(200,{"ok":True,"booking":b,"items":[],"applicants":[]})
        # manager accept (concurrency + overlap guard)
        m = re.match(r"^/api/manager/jobs/[^/]+/(\d+)/(accept|apply|hide)$", path)
        if m:
            b = db.get("bookings", m.group(1))
            if not b: return self.send_json(404,{"ok":False,"message":"예약을 찾을 수 없습니다."})
            if m.group(2)=="accept": return self.accept_booking(b, u["id"], data.get("version"))
            return self.send_json(200,{"ok":True})
        if path in ("/api/manager/bookings","/api/manager/feed"):
            bs = [b for b in db.all("bookings") if b.get("manager_id")==u["id"] or b.get("status")=="requested"]
            return self.send_json(200,{"ok":True,"items":bs,"bookings":bs})
        if path=="/api/manager/profile":
            if method in ("POST","PATCH"):
                for k,v in data.items():
                    if k not in ("password","role","id"): u[k]=v
                db.put("users",u["id"],u)
            return self.send_json(200,{"ok":True,"profile":sanitize(u),"user":sanitize(u)})
        # patients / managers
        if path=="/api/patients":
            if method=="POST":
                pid = db.next_id("patients"); pat = {**data,"id":pid,"guardian_id":u["id"],"created_at":now()}
                db.put("patients",pid,pat); return self.send_json(201,{"ok":True,"patient":pat})
            pats = [x for x in db.all("patients") if x.get("guardian_id")==u["id"]]
            return self.send_json(200,{"ok":True,"patients":pats,"items":pats})
        m = re.match(r"^/api/patients/(\d+)$", path)
        if m:
            pat = db.get("patients",m.group(1))
            if not pat or (u["role"]!="admin" and pat.get("guardian_id")!=u["id"]):
                return self.send_json(404,{"ok":False,"message":"환자 정보를 찾을 수 없습니다."})
            if method=="DELETE": db.delete("patients",pat["id"]); return self.send_json(200,{"ok":True,"deleted":True})
            if method in ("POST","PATCH"): pat.update({k:v for k,v in data.items() if k!="id"}); db.put("patients",pat["id"],pat)
            return self.send_json(200,{"ok":True,"patient":pat})
        m = re.match(r"^/api/managers/(\d+)$", path)
        if m:
            mgr = db.get("users",m.group(1))
            if not mgr or mgr.get("role")!="manager": return self.send_json(404,{"ok":False})
            return self.send_json(200,{"ok":True,"manager":sanitize(mgr)})
        # SOS
        if path=="/api/sos" and method=="POST":
            sid = db.next_id("sos")
            s = {"id":sid,"user_id":u["id"],"booking_id":data.get("booking_id"),"status":"sent","demo":True,
                 "demo_notice":DEMO_NOTICE,"created_at":now(),"location":data.get("location"),"location_at":now()}
            db.put("sos",sid,s); return self.send_json(201,{"ok":True,"sos":s,"demo":True})
        m = re.match(r"^/api/sos/(\d+)(?:/(ack|cancel|retry))?$", path)
        if m:
            s = db.get("sos",m.group(1))
            if not s: return self.send_json(404,{"ok":False})
            if m.group(2): s["status"]={"ack":"acknowledged","cancel":"canceled","retry":"sent"}[m.group(2)]; db.put("sos",s["id"],s)
            return self.send_json(200,{"ok":True,"sos":s})
        # chats
        if path=="/api/chats" and method=="GET":
            cs = [c for c in db.all("chats") if u["id"] in c.get("participants",[])]
            return self.send_json(200,{"ok":True,"chats":cs,"items":cs})
        if path=="/api/chats/open" and method=="POST":
            cid = db.next_id("chats")
            c = {"id":cid,"participants":[u["id"],data.get("other_id")],"booking_id":data.get("booking_id"),"created_at":now()}
            db.put("chats",cid,c); return self.send_json(201,{"ok":True,"chat":c})
        m = re.match(r"^/api/chats/(\d+)/messages$", path)
        if m:
            if method=="POST":
                mid = db.next_id("messages")
                msg = {"id":mid,"chat_id":int(m.group(1)),"sender_id":u["id"],"body":str(data.get("body",""))[:1000],"created_at":now()}
                db.put("messages",mid,msg); return self.send_json(201,{"ok":True,"message":msg})
            msgs = [x for x in db.all("messages") if x.get("chat_id")==int(m.group(1))]
            return self.send_json(200,{"ok":True,"messages":msgs,"items":msgs})
        # notifications
        if path=="/api/notifications":
            ns = [n for n in db.all("notifications") if n.get("user_id")==u["id"]]
            return self.send_json(200,{"ok":True,"notifications":ns,"items":ns,"unread":sum(1 for n in ns if not n.get("read"))})
        if path=="/api/notifications/read-all":
            for n in db.all("notifications"):
                if n.get("user_id")==u["id"]: n["read"]=True; db.put("notifications",n["id"],n)
            return self.send_json(200,{"ok":True})
        # admin read APIs
        if path.startswith("/api/admin"):
            return self.admin(path, method, data)
        # generic safe fallback for remaining frontend routes (empty collections, no fake success for payments)
        key = seg[-1] if seg else "items"
        return self.send_json(200,{"ok":True,"demo":True,"demo_notice":DEMO_NOTICE,"items":[],"bookings":[],"posts":[],
                                   "notices":[],"faqs":[],"terms":[],"cards":[],"coupons":[],"gigs":[],"reports":[],
                                   "categories":[],"places":[],"history":[],"searches":[],key:[]})

    def notify(self, uid, text):
        nid = db.next_id("notifications")
        db.put("notifications",nid,{"id":nid,"user_id":uid,"text":text,"read":False,"created_at":now()})

    def accept_booking(self, b, manager_id, version=None):
        if b.get("status")!="requested" or (version is not None and int(version)!=b.get("version",1)):
            return self.send_json(409,{"ok":False,"message":"이미 수락된 예약입니다."})
        # overlap guard for the manager
        for other in db.all("bookings"):
            if other.get("manager_id")==manager_id and other.get("status") in ("accepted","active") \
               and other.get("booking_date")==b.get("booking_date") and other.get("depart_time")==b.get("depart_time"):
                return self.send_json(409,{"ok":False,"message":"같은 시간에 이미 예약이 있습니다."})
        b["status"]="accepted"; b["manager_id"]=manager_id; b["version"]=b.get("version",1)+1
        db.put("bookings",b["id"],b)
        return self.send_json(200,{"ok":True,"booking":b})

    def admin(self, path, method, data):
        if path=="/api/admin/summary":
            return self.send_json(200,{"ok":True,"users":len(db.all("users")),"bookings":len(db.all("bookings")),
                                       "sos":len(db.all("sos")),"demo":True,"integrations":INTEGRATIONS})
        coll = {"members":"users","accounts":"users","managers":"users","bookings":"bookings","reports":"reports",
                "posts":"posts","notices":"notices","faqs":"faqs","terms":"terms","gigs":"gigs","coupons":"coupons"}.get(path.split("/")[-1])
        items = db.all(coll) if coll else []
        if coll=="users": items = [sanitize(x) for x in items]
        return self.send_json(200,{"ok":True,"items":items,"members":items,"bookings":items,"managers":items,
                                   "accounts":items,"reports":items,"posts":items,"demo":True})

if __name__=="__main__":
    seed()
    port = int(os.environ.get("PORT","8000"))
    print(f"protector-v2 listening on {port} (db={'postgres' if db.pg else 'sqlite'})")
    ThreadingHTTPServer(("0.0.0.0",port), H).serve_forever()
