/* protector admin — 관리자 웹 SPA */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const won = (n) => Number(n || 0).toLocaleString("ko-KR");
const wonW = (n) => won(n) + "원";
const pad = (n) => String(n).padStart(2, "0");
const todayISO = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const monthStart = () => todayISO().slice(0, 8) + "01";
const dt = (s) => (s ? String(s).slice(0, 16) : "-");
const statusCls = (s) => ({ received: "warn", matched: "info", in_progress: "ok", completed: "gray", cancelled: "danger" }[s] || "gray");

async function api(method, path, data) {
  const res = await fetch(path, { method, headers: { "Content-Type": "application/json" }, credentials: "same-origin", body: data === undefined ? undefined : JSON.stringify(data) });
  let j = {};
  try { j = await res.json(); } catch (e) { }
  if (!res.ok) { const er = new Error(j.message || "요청 실패"); er.status = res.status; throw er; }
  return j;
}
const GET = (p) => api("GET", p), POST = (p, d) => api("POST", p, d || {}), PATCH = (p, d) => api("PATCH", p, d || {}), DEL = (p) => api("DELETE", p);

function toast(msg, ms = 2400) {
  const box = $("#toast"); const t = document.createElement("div");
  t.className = "t"; t.textContent = msg; box.appendChild(t); setTimeout(() => t.remove(), ms);
}
function modal(html, wide) {
  const o = document.createElement("div"); o.className = "overlay";
  o.innerHTML = `<div class="modal ${wide ? "wide" : ""}" onclick="event.stopPropagation()">${html}</div>`;
  o.addEventListener("click", () => o.remove());
  document.body.appendChild(o);
  return o;
}
function closeModal() { $$(".overlay").forEach(o => o.remove()); }
function mHead(title) { return `<div class="m-head"><div class="h3">${esc(title)}</div><button class="close" onclick="closeModal()">✕</button></div>`; }

const A = {
  me: null, page: "dashboard", params: [], f: {}, cache: {},
  nav: [
    ["", "Dashboard", "📊", "dashboard"],
    ["회원", "회원관리", "👥", "members"],
    ["회원", "매니저관리", "🧑‍⚕️", "managers"],
    ["운영", "동행관리", "🚕", "bookings"],
    ["운영", "구인관리", "📋", "gigs"],
    ["운영", "커뮤니티관리", "💬", "posts"],
    ["운영", "리뷰관리", "⭐", "reviews"],
    ["정산", "결제내역관리", "💳", "payments"],
    ["정산", "정산관리", "💰", "settlements"],
    ["정산", "인센티브관리", "🎁", "incentives"],
    ["정산", "신고내역", "🚨", "reports"],
    ["콘텐츠", "공지사항관리", "📢", "notices"],
    ["콘텐츠", "FAQ관리", "❓", "faqs"],
    ["콘텐츠", "약관 및 정책관리", "📄", "terms"],
    ["소통", "메신저", "✉️", "messenger"],
    ["소통", "계정관리", "🔑", "accounts"],
    ["안전", "SOS 관제", "🆘", "sos"],
    ["보안", "감사로그", "📜", "audit"],
    ["보안", "개인정보 보관·파기", "🔐", "retention"],
  ],
};

function shell(title, body) {
  const groups = [];
  A.nav.forEach(([g, l, i, k]) => { if (!groups.length || groups[groups.length - 1].g !== g) groups.push({ g, items: [] }); groups[groups.length - 1].items.push([l, i, k]); });
  const activeRoot = A.page === "member" ? "members" : A.page === "manager" ? "managers" : A.page === "booking" ? "bookings" : A.page === "gig" ? "gigs" : A.page === "post" ? "posts" : A.page;
  return `<div class="shell">
    <aside class="sidebar">
      <div class="brand">Protector</div>
      <nav class="nav">
        ${groups.map((gr, gi) => `${gr.g && gi > 0 ? `<div class="group">${esc(gr.g)}</div>` : ""}${gr.items.map(([l, i, k]) => `<a class="${activeRoot === k ? "on" : ""}" href="#/${k}"><span class="ic">${i}</span>${esc(l)}</a>`).join("")}`).join("")}
      </nav>
      <div class="logout"><button class="btn block" onclick="logout()">Logout</button></div>
    </aside>
    <div class="main">
      <div class="demo-banner" role="note">🧪 <b>체험용 데모</b> · 실제 결제·본인인증·알림톡·119 신고는 외부로 전송되지 않으며 로컬 DB에만 저장됩니다. 실제 이름·병명·주소 등 개인정보는 입력하지 마세요.</div>
      <div class="top">
        <div class="page">${esc(title)}</div><div class="spacer"></div>
        <button class="bell" onclick="openNotifications()">🔔<span class="dot" id="bellDot" style="display:none"></span></button>
        <div class="user-chip" onclick="location.hash='#/accounts'"><div class="av">${esc((A.me.name || "관")[0])}</div><b>${esc(A.me.name)} 님(${esc(A.me.email || "admin")})</b></div>
      </div>
      <div class="content">${body}</div>
    </div>
    <div class="demo-switch"><b>데모 역할</b><button onclick="switchRole('guardian')">보호자</button><button onclick="switchRole('manager')">매니저</button><button class="on">관리자</button></div>
  </div>`;
}
window.switchRole = async (role) => {
  try { await POST("/api/demo/switch", { role }); location.href = role === "manager" ? "/manager" : "/"; } catch (e) { toast(e.message); }
};
async function logout() {
  await POST("/api/auth/logout"); A.me = null; location.hash = ""; location.reload();
}

function table(headers, rows, empty = "데이터가 없습니다.") {
  return `<div class="tbl-wrap"><table><thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.length ? rows.join("") : `<tr><td colspan="${headers.length}"><div class="empty">${empty}</div></td></tr>`}</tbody></table></div>`;
}
function dateRange(f) {
  return `<div class="f"><label>기간</label><div class="date-range"><input class="input" type="date" id="fFrom" value="${f.from || monthStart()}"><span>~</span><input class="input" type="date" id="fTo" value="${f.to || todayISO()}"></div></div>`;
}
function readFilters(extra = {}) {
  const out = {};
  ["from", "to", "q", "type", "status", "grade", "matched", "rating", "category", "sub"].forEach(k => {
    const el = $("#f_" + k); if (el) out[k] = el.value;
  });
  A.f[A.page] = { ...(A.f[A.page] || {}), ...out, ...extra };
  return A.f[A.page];
}
function fv(k, d = "") { return (A.f[A.page] || {})[k] ?? d; }
const qs = (obj) => "?" + Object.entries(obj).filter(([, v]) => v !== "" && v !== undefined && v !== null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");

/* ================== dashboard ================== */
async function pageDashboard() {
  const r = await GET("/api/admin/summary");
  const s = r.stats;
  const max = Math.max(...r.series.map(x => x.amount), 1);
  const points = r.series.map((x, i) => `${i * (600 / (r.series.length - 1))},${160 - (x.amount / max) * 130}`).join(" ");
  return shell("Dashboard", `
    <div class="row between mb16"><div><div class="h2">지난 3개월간 정산현황</div><div class="tiny muted mt8">${monthStart()} ~ ${todayISO()}</div></div>
      <div class="row"><a class="btn" href="#/settlements">정산관리</a><a class="btn primary" href="#/bookings">동행관리</a></div></div>
    <div class="grid g4">
      <div class="stat hero"><div class="lbl">이번 달 매출</div><div class="num">${wonW(s.month_revenue)}</div><div class="sub">이번 달 예약 ${s.month_bookings}건 · 구인 ${s.month_gigs}건</div></div>
      <div class="stat"><div class="lbl">이번 달 수수료 수익</div><div class="num">${wonW(s.month_fee)}</div><div class="sub">누적 수수료 ${wonW(s.total_fee)}</div></div>
      <div class="stat"><div class="lbl">총 정산 금액</div><div class="num">${wonW(s.total_settlement)}</div><div class="sub">정산 예정 ${s.pending_settlements}건 · ${wonW(s.pending_settlement_amount)}</div></div>
      <div class="stat"><div class="lbl">회원 / 매니저</div><div class="num">${s.members} / ${s.managers}</div><div class="sub">승인 대기 매니저 ${s.pending_managers}명</div></div>
    </div>
    <div class="grid g2 mt16" style="grid-template-columns:1.55fr 1fr">
      <div class="card">
        <div class="row between"><div class="h3">수수료 통계</div><span class="search-chip">최근 36일</span></div>
        <svg class="chart" viewBox="0 0 600 180" preserveAspectRatio="none">
          <defs><linearGradient id="g1" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0FA97F" stop-opacity=".28"/><stop offset="1" stop-color="#0FA97F" stop-opacity="0"/></linearGradient></defs>
          ${[0, 1, 2, 3, 4].map(i => `<line x1="0" y1="${i * 40}" x2="600" y2="${i * 40}" stroke="#EFF3F5"/>`).join("")}
          <polyline points="${points}" fill="none" stroke="#0FA97F" stroke-width="2.5"/>
          <polygon points="0,180 ${points} 600,180" fill="url(#g1)" stroke="none"/>
          ${r.series.map((x, i) => `<circle cx="${i * (600 / (r.series.length - 1))}" cy="${160 - (x.amount / max) * 130}" r="3" fill="#0FA97F"/>`).join("")}
        </svg>
        <div class="row between tiny muted"><span>${r.series[0].date}</span><span>${r.series[Math.floor(r.series.length / 2)].date}</span><span>${r.series[r.series.length - 1].date}</span></div>
      </div>
      <div class="card">
        <div class="h3 mb12">바로가기</div>
        <div class="quick" style="flex-direction:column">
          <a href="#/settlements"><span><span class="ic">💰</span> 정산 요청</span><b>${s.pending_settlements}건</b></a>
          <a href="#/reports"><span><span class="ic">🚨</span> 오늘 신고 접수</span><b>${s.reports_today}건</b></a>
          <a href="#/managers"><span><span class="ic">🧑‍⚕️</span> 매니저 승인 대기</span><b>${s.pending_managers}명</b></a>
          <a href="#/bookings"><span><span class="ic">🚕</span> 이번 달 동행</span><b>${s.month_bookings}건</b></a>
        </div>
      </div>
    </div>
    <div class="grid g2 mt16">
      <div class="card tight"><div class="pad" style="padding:14px 16px"><b class="h3">최근 동행 예약</b></div>${table(["예약번호", "환자", "일시", "상태", "금액"], r.recent_bookings.map(b => `<tr class="clickable" onclick="location.hash='#/booking/${b.id}'"><td>${esc(b.code)}</td><td>${esc(b.patient_name)}</td><td>${esc(b.booking_date)} ${esc(b.depart_time)}</td><td><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span></td><td class="num">${wonW(b.total)}</td></tr>`))}</div>
      <div class="card tight"><div class="pad" style="padding:14px 16px"><b class="h3">최근 간병 구인</b></div>${table(["구인번호", "환자", "기간", "상태", "일급"], r.recent_gigs.map(g => `<tr class="clickable" onclick="location.hash='#/gig/${g.id}'"><td>${esc(g.code)}</td><td>${esc(g.patient_name)}</td><td>${esc(g.start_date)} ~ ${esc(g.end_date)}</td><td><span class="badge ${statusCls(g.status)}">${esc(g.status_label)}</span></td><td class="num">${wonW(g.daily_rate)}</td></tr>`))}</div>
    </div>`);
}

/* ================== members ================== */
async function pageMembers() {
  const f = A.f.members || { from: monthStart(), to: todayISO(), q: "", type: "all", status: "all" };
  A.f.members = f;
  const r = await GET("/api/admin/members" + qs(f));
  return shell("회원관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>가입 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="이름, ID, 연락처" value="${esc(f.q)}"></div>
      <div class="f"><label>타입</label><select class="input" id="f_type">${[["all", "전체"], ["self", "본인(환자)"], ["guardian", "보호자"], ["center", "센터"]].map(([k, l]) => `<option value="${k}" ${f.type === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["active", "정상"], ["pending", "신청"], ["suspended", "정지"], ["withdrawn", "해지"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div>
      <button class="btn" onclick="exportCsv('members')">엑셀 다운로드</button>
      <button class="btn dark" onclick="couponModal()">쿠폰 지급</button>
    </div></div>
    <div class="summary-bar mb16">
      <span>총 회원<b>${r.counts.total}</b></span><span>정상<b>${r.counts.active}</b></span><span>신청<b>${r.counts.pending}</b></span><span>정지<b>${r.counts.suspended}</b></span><span>해지<b>${r.counts.withdrawn}</b></span>
    </div>
    <div class="card tight">${table(["<input type='checkbox' onclick='toggleAll(this)'>", "타입", "이름", "연동", "ID", "전화번호", "가입일시", "상태"], r.members.map(m => `<tr class="clickable">
      <td><input type="checkbox" class="pick" value="${m.id}" onclick="event.stopPropagation()"></td>
      <td><span class="badge ${m.account_type === "center" ? "pink" : "gray"}">${esc(m.type_label)}</span></td>
      <td onclick="location.hash='#/member/${m.id}'"><b>${esc(m.name)}</b></td>
      <td onclick="location.hash='#/member/${m.id}'">${m.account_type === "self" ? "-" : esc(m.guardian_name || "-")}</td>
      <td onclick="location.hash='#/member/${m.id}'">${esc(m.email || m.phone)}</td>
      <td onclick="location.hash='#/member/${m.id}'">${esc(m.phone)}</td>
      <td onclick="location.hash='#/member/${m.id}'">${dt(m.created_at)}</td>
      <td onclick="location.hash='#/member/${m.id}'"><span class="badge ${m.status === "active" ? "" : m.status === "suspended" ? "danger" : "gray"}">${esc(m.status_label)}</span></td>
    </tr>`))}</div>`);
}

async function pageMember(id) {
  const r = await GET(`/api/admin/members/${id}`);
  const m = r.member;
  return shell("회원관리", `
    <a class="btn sm mb16" href="#/members">← 목록으로</a>
    <div class="grid g2" style="grid-template-columns:1fr 1.6fr">
      <div class="card">
        <div class="row"><div class="avatar lg">${esc(m.name[0])}</div><div><div class="h3">${esc(m.name)}</div><div class="tiny muted">${esc(m.email || "")}</div></div></div>
        <hr class="hr">
        <div class="kv"><span class="k">회원번호</span><span class="v">#${m.id}</span></div>
        <div class="kv"><span class="k">타입</span><span class="v">${{ self: "본인(환자)", guardian: "보호자", center: "센터" }[m.account_type] || m.account_type}</span></div>
        <div class="kv"><span class="k">휴대폰</span><span class="v">${esc(m.phone)}</span></div>
        <div class="kv"><span class="k">보호자</span><span class="v">${esc(m.guardian_name || "-")} ${esc(m.guardian_phone || "")}</span></div>
        <div class="kv"><span class="k">초대코드</span><span class="v">${esc(m.invite_code || "-")}</span></div>
        <div class="kv"><span class="k">마케팅 동의</span><span class="v">${m.marketing ? "동의" : "미동의"}</span></div>
        <div class="kv"><span class="k">가입일시</span><span class="v">${dt(m.created_at)}</span></div>
        <div class="kv"><span class="k">상태</span><span class="v">${esc(m.status)}</span></div>
        <div class="row mt16" style="gap:6px">
          <button class="btn sm" onclick="setMemberStatus(${m.id},'active')">정상</button>
          <button class="btn sm" onclick="setMemberStatus(${m.id},'suspended')">정지</button>
          <button class="btn sm danger" onclick="setMemberStatus(${m.id},'withdrawn')">해지</button>
          <button class="btn sm dark" onclick="couponModal([${m.id}])">쿠폰 지급</button>
        </div>
      </div>
      <div>
        <div class="card mb16"><div class="h3 mb12">연동 환자</div>
          ${m.patients.map(p => `<div class="kv"><span class="k">${esc(p.name)}</span><span class="v">${esc(p.phone)} · ${esc(p.code)}</span></div>`).join("") || '<div class="muted small">연동된 환자가 없습니다.</div>'}
        </div>
        <div class="card tight mb16"><div style="padding:14px 16px"><b class="h3">동행 예약</b></div>
          ${table(["예약번호", "일시", "상태", "금액"], m.bookings.map(b => `<tr class="clickable" onclick="location.hash='#/booking/${b.id}'"><td>${esc(b.code)}</td><td>${esc(b.booking_date)} ${esc(b.depart_time)}</td><td>${esc(b.status_label)}</td><td class="num">${wonW(b.total)}</td></tr>`))}
        </div>
        <div class="card tight"><div style="padding:14px 16px"><b class="h3">쿠폰</b></div>
          ${table(["쿠폰번호", "내용", "사용", "만료"], m.coupons.map(c => `<tr><td>${esc(c.code)}</td><td>${esc(c.title)}</td><td>${c.used ? "사용" : "미사용"}</td><td>${esc((c.expires_at || "").slice(0, 10))}</td></tr>`))}
        </div>
      </div>
    </div>`);
}

window.setMemberStatus = async (id, status) => {
  try { await POST(`/api/admin/members/${id}/status`, { status }); toast("변경되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.toggleAll = (el) => $$(".pick").forEach(c => c.checked = el.checked);
window.applyFilter = () => {
  const f = {};
  ["from", "to", "q", "type", "status", "grade", "matched", "rating", "category", "sub"].forEach(k => {
    const el = document.getElementById("f_" + k); if (el) f[k] = el.value;
  });
  A.f[A.page] = f; render();
};

function couponModal(ids) {
  const picked = ids || $$(".pick:checked").map(c => Number(c.value));
  if (!picked.length) return toast("쿠폰을 지급할 회원을 선택해주세요.");
  modal(`${mHead("쿠폰 지급")}
    <div class="field"><label>쿠폰명</label><input class="input" id="cpTitle" value="감사 쿠폰" placeholder="쿠폰명"></div>
    <div class="row" style="gap:10px">
      <div class="field grow"><label>할인 유형</label><select class="input" id="cpType"><option value="amount">금액 할인</option><option value="percent">할인율</option></select></div>
      <div class="field grow"><label>할인 값</label><input class="input" id="cpValue" type="number" value="5000"></div>
    </div>
    <div class="field"><label>최소 결제 금액</label><input class="input" id="cpMin" type="number" value="30000"></div>
    <div class="field"><label>사용기한</label><input class="input" id="cpEnd" type="date" value="${todayISO()}"></div>
    <div class="tiny muted">선택 회원 ${picked.length}명에게 발급됩니다.</div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="issueCoupon('${picked.join(",")}')">발송</button></div>`);
}
window.issueCoupon = async (ids) => {
  const user_ids = String(ids).split(",").map(Number);
  try {
    const r = await POST("/api/admin/coupons", {
      user_ids, discount_type: $("#cpType").value, discount_value: Number($("#cpValue").value),
      min_amount: Number($("#cpMin").value), end_date: $("#cpEnd").value, title: $("#cpTitle").value,
    });
    closeModal(); toast(`${r.issued.length}명에게 쿠폰을 발급했습니다.`);
  } catch (e) { toast(e.message); }
};

/* ================== managers ================== */
async function pageManagers() {
  const f = A.f.managers || { from: monthStart(), to: todayISO(), q: "", grade: "all" };
  A.f.managers = f;
  const r = await GET("/api/admin/managers" + qs(f));
  return shell("매니저관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>가입 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="이름, ID, 전화번호" value="${esc(f.q)}"></div>
      <div class="f"><label>등급</label><select class="input" id="f_grade">${[["all", "전체"], ["일반", "일반"], ["프로", "프로"], ["베스트", "베스트"]].map(([k, l]) => `<option value="${k}" ${f.grade === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div>
      <button class="btn" onclick="regionSetting()">지역 설정</button>
      <button class="btn" onclick="exportCsv('managers')">엑셀 다운로드</button>
    </div></div>
    <div class="summary-bar mb16"><span>총 매니저<b>${r.counts.total}</b></span><span>정상<b>${r.counts.active}</b></span><span>승인대기<b>${r.counts.pending}</b></span><span>해지<b>${r.counts.withdrawn}</b></span></div>
    <div class="card tight">${table(["등급", "이름", "ID", "전화번호", "평점", "자격 확인", "배상책임보험", "패널티", "가입일시", "상태"], r.managers.map(m => `
      <tr class="clickable" onclick="location.hash='#/manager/${m.id}'">
        <td><span class="badge ${m.grade === "베스트" ? "pink" : m.grade === "프로" ? "" : "gray"}">${esc(m.grade)}</span></td>
        <td><b>${esc(m.activity_name || m.name)}</b><div class="tiny muted">${esc(m.name)}</div></td>
        <td>${esc(m.email || "-")}</td><td>${esc(m.phone)}</td><td>★ ${m.rating}</td>
        <td><span class="badge ${m.credential_status === "verified" ? "" : m.credential_status === "pending" ? "warn" : "gray"}">${esc(m.credential_label || "미확인")}</span></td>
        <td><span class="badge ${m.insurance_status === "verified" ? "" : "gray"}">${esc(m.insurance_label || "미확인")}</span></td>
        <td>${m.penalty}회</td>
        <td>${dt(m.created_at)}</td>
        <td>${m.approved ? `<span class="badge">정상</span>` : `<span class="badge warn">승인대기</span>`}</td>
      </tr>`))}</div>`);
}

async function pageManager(id) {
  const r = await GET(`/api/admin/managers/${id}`);
  const m = r.manager;
  return shell("매니저관리", `
    <a class="btn sm mb16" href="#/managers">← 목록으로</a>
    <div class="grid g2" style="grid-template-columns:1fr 1.5fr">
      <div class="card">
        <div class="row"><div class="avatar lg">${esc((m.activity_name || m.name)[0])}</div><div><div class="h3">${esc(m.activity_name)}</div><div class="tiny muted">${esc(m.title)}</div>
          <div class="row mt8" style="gap:6px"><span class="badge ${m.grade === "일반" ? "gray" : ""}">${esc(m.grade)}</span><span class="badge gray">★ ${m.rating}</span><span class="badge ${m.approved ? "" : "warn"}">${m.approved ? "승인완료" : "승인대기"}</span></div></div></div>
        <p class="small muted mt12">${esc(m.intro)}</p>
        <hr class="hr">
        <div class="kv"><span class="k">매니저 ID</span><span class="v">#${m.id} ${esc(m.email || "")}</span></div>
        <div class="kv"><span class="k">전화번호</span><span class="v">${esc(m.phone)}</span></div>
        <div class="kv"><span class="k">활동지역</span><span class="v">${esc(m.region)}</span></div>
        <div class="kv"><span class="k">경력</span><span class="v">${m.career_years}년</span></div>
        <div class="kv"><span class="k">누적 리뷰</span><span class="v">${m.review_count}건</span></div>
        <div class="kv"><span class="k">패널티</span><span class="v">${m.penalty}회</span></div>
        <div class="kv"><span class="k">자격 확인 상태</span><span class="v"><span class="badge ${m.credential_status === "verified" ? "" : m.credential_status === "pending" ? "warn" : "gray"}">${esc(m.credential_label || "미확인")}</span> <span class="badge demo">체험용</span></span></div>
        <div class="kv"><span class="k">자격 확인 시점</span><span class="v">${m.credential_checked_at ? dt(m.credential_checked_at) : "-"}</span></div>
        <div class="kv"><span class="k">배상책임보험</span><span class="v"><span class="badge ${m.insurance_status === "verified" ? "" : "gray"}">${esc(m.insurance_label || "미확인")}</span> <span class="badge demo">체험용</span></span></div>
        <div class="kv"><span class="k">보험 확인 시점</span><span class="v">${m.insurance_checked_at ? dt(m.insurance_checked_at) + (m.insurance_company ? " · " + esc(m.insurance_company) : "") : "-"}</span></div>
        <div class="row mt16" style="gap:6px;flex-wrap:wrap">
          <button class="btn sm primary" onclick="credentialModal(${m.id}, '${esc(m.credential_status || "unverified")}')">자격 확인 상태 변경</button>
          <button class="btn sm primary" onclick="insuranceModal(${m.id}, '${esc(m.insurance_status || "unverified")}')">보험 가입 확인</button>
        </div>
        <div class="row mt16" style="gap:6px;flex-wrap:wrap">
          ${m.approved ? "" : `<button class="btn sm primary" onclick="managerAction(${m.id},'approve')">가입 승인</button>`}
          <button class="btn sm" onclick="managerAction(${m.id},'suspend')">이용 정지</button>
          <button class="btn sm" onclick="managerAction(${m.id},'unsuspend')">정지 해제</button>
          <button class="btn sm" onclick="penaltyModal(${m.id},${m.penalty})">패널티</button>
          <button class="btn sm dark" onclick="certModal(${m.id})">증빙 파일 보기</button>
        </div>
        <hr class="hr">
        <div class="h3 mb8">경력 / 학력 / 자격증</div>
        ${(m.careers || []).map(c => `<div class="kv"><span class="k">${esc(c.title)}</span><span class="v">${esc(c.start)} ~ ${c.current ? "현재" : esc(c.end || "")}</span></div>`).join("")}
        ${(m.educations || []).map(e => `<div class="kv"><span class="k">${esc(e.school)}</span><span class="v">${esc(e.major || "")}</span></div>`).join("")}
        ${(m.certs || []).map(c => `<div class="kv"><span class="k">자격증</span><span class="v">${esc(c)}</span></div>`).join("") || '<div class="tiny muted">등록된 자격증이 없습니다.</div>'}
      </div>
      <div>
        <div class="card tight mb16"><div style="padding:14px 16px"><b class="h3">최근 동행</b></div>
          ${table(["예약번호", "일시", "상태", "금액"], m.bookings.map(b => `<tr class="clickable" onclick="location.hash='#/booking/${b.id}'"><td>${esc(b.code)}</td><td>${esc(b.booking_date)}</td><td>${esc(b.status_label)}</td><td class="num">${wonW(b.total)}</td></tr>`))}</div>
        <div class="card tight mb16"><div style="padding:14px 16px"><b class="h3">정산 내역</b></div>
          ${table(["정산번호", "총액", "수수료", "지급액", "상태"], m.settlements.map(s => `<tr><td>#${s.id}</td><td class="num">${wonW(s.gross)}</td><td class="num">${wonW(s.fee)}</td><td class="num">${wonW(s.net)}</td><td>${s.status}</td></tr>`))}</div>
        <div class="card tight"><div style="padding:14px 16px"><b class="h3">리뷰</b></div>
          ${table(["별점", "내용", "등록일"], m.reviews.map(rv => `<tr><td>★ ${rv.rating}</td><td>${esc(rv.body)}</td><td>${dt(rv.created_at)}</td></tr>`))}</div>
      </div>
    </div>`);
}

window.managerAction = async (id, action) => {
  try { await POST(`/api/admin/managers/${id}/status`, { action }); toast("처리되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.penaltyModal = (id, cur) => {
  modal(`${mHead("패널티 부여")}<div class="field"><label>패널티 횟수</label><input class="input" id="pn" type="number" value="${cur}"></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="savePenalty(${id})">저장</button></div>`);
};
window.savePenalty = async (id) => {
  try { await POST(`/api/admin/managers/${id}/status`, { action: "penalty", penalty: Number($("#pn").value) }); closeModal(); toast("저장되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.credentialModal = (id, cur) => modal(`${mHead("자격 확인 상태 (체험용 · 관리자 수기 확인)")}
  <div class="field"><label>상태</label><select class="input" id="credSt">${[["verified", "확인됨"], ["pending", "확인 대기"], ["unverified", "체험용·미확인"]].map(([k, l]) => `<option value="${k}" ${cur === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
  <div class="field"><label>메모</label><input class="input" id="credNote" placeholder="예) 요양보호사증 원본 확인(체험용)"></div>
  <p class="tiny muted">체험용입니다. 실제 자격증 진위확인 API는 연동되어 있지 않습니다.</p>
  <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveCredential(${id})">저장</button></div>`);
window.saveCredential = async (id) => {
  try { await POST(`/api/admin/managers/${id}/verify`, { status: $("#credSt").value, note: $("#credNote").value }); closeModal(); toast("자격 확인 상태가 저장되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.insuranceModal = (id, cur) => modal(`${mHead("배상책임보험 가입 확인 (체험용)")}
  <div class="field"><label>상태</label><select class="input" id="insSt">${[["verified", "체험용·가입 확인됨"], ["pending", "확인 대기"], ["unverified", "체험용·미확인"]].map(([k, l]) => `<option value="${k}" ${cur === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
  <div class="field"><label>보험사 (선택)</label><input class="input" id="insCo" placeholder="예) 삼성화재 간병인배상(체험용)"></div>
  <p class="tiny muted">체험용입니다. 실제 보험 증권 검증은 연동되어 있지 않습니다.</p>
  <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveInsurance(${id})">저장</button></div>`);
window.saveInsurance = async (id) => {
  try { await POST(`/api/admin/managers/${id}/insurance`, { status: $("#insSt").value, company: $("#insCo").value }); closeModal(); toast("보험 가입 상태가 저장되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.certModal = () => modal(`${mHead("증빙 파일")}
  <div class="col">${["요양보호사_자격증.pdf", "경력증명서_더효도케어.pdf", "간병인교육_수료증.jpg"].map(f => `<div class="between card" style="padding:12px"><span>📄 ${f}</span><button class="btn sm" onclick="toast('파일을 다운로드합니다.')">다운로드</button></div>`).join("")}</div>`);

window.regionSetting = async () => {
  const r = await GET("/api/admin/settings");
  modal(`${mHead("매니저 지역 설정")}
    <p class="small muted">매니저 앱에서 활동 지역을 직접 변경할 수 있는지 설정합니다.</p>
    <label class="between card mt16" style="padding:14px"><b>활동지역 변경 허용</b><input type="checkbox" id="rgAllow" ${r.settings.region_change_allowed === "1" ? "checked" : ""} style="width:20px;height:20px;accent-color:#0FA97F"></label>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveRegionSetting()">저장</button></div>`);
};
window.saveRegionSetting = async () => {
  try { await POST("/api/admin/settings", { region_change_allowed: $("#rgAllow").checked ? 1 : 0 }); closeModal(); toast("저장되었습니다."); } catch (e) { toast(e.message); }
};

/* ================== bookings ================== */
async function pageBookings() {
  const f = A.f.bookings || { from: "", to: "", status: "all", matched: "all", q: "" };
  A.f.bookings = f;
  const r = await GET("/api/admin/bookings" + qs(f));
  return shell("동행관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>동행 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="예약번호, 주소, 환자명" value="${esc(f.q)}"></div>
      <div class="f"><label>매칭 여부</label><select class="input" id="f_matched">${[["all", "전체"], ["yes", "매칭완료"], ["no", "미매칭"]].map(([k, l]) => `<option value="${k}" ${f.matched === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["received", "접수"], ["matched", "예약중"], ["in_progress", "진행중"], ["completed", "동행완료"], ["cancelled", "취소"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div>
      <button class="btn" onclick="walkSetting()">동행근무설정</button>
    </div></div>
    <div class="card tight">${table(["예약번호", "환자", "출발지", "도착지", "동행일시", "이용시간", "매칭", "상태", "결제금액"], r.bookings.map(b => `
      <tr class="clickable" onclick="location.hash='#/booking/${b.id}'">
        <td>${esc(b.code)}</td><td>${esc(b.patient_name)}</td><td class="ellipsis" style="max-width:180px">${esc(b.from_addr)}</td>
        <td class="ellipsis" style="max-width:180px">${esc(b.to_addr)}</td><td>${esc(b.booking_date)} ${esc(b.depart_time)}</td><td>${b.care_hours}시간</td>
        <td>${b.manager ? `<span class="badge">${esc(b.manager.name)}</span>` : '<span class="badge gray">미매칭</span>'}</td>
        <td><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span></td>
        <td class="num">${wonW(b.total)}</td></tr>`))}</div>`);
}

async function pageBooking(id) {
  const r = await GET(`/api/admin/bookings/${id}`);
  const b = r.booking;
  return shell("동행관리", `
    <a class="btn sm mb16" href="#/bookings">← 목록으로</a>
    <div class="grid g2" style="grid-template-columns:1.4fr 1fr">
      <div class="card">
        <div class="between"><div class="h3">동행 정보</div><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span></div>
        <hr class="hr">
        <div class="kv"><span class="k">예약번호</span><span class="v">${esc(b.code)}</span></div>
        <div class="kv"><span class="k">신청자</span><span class="v">${esc(b.guardian?.name || "")} · ${esc(b.guardian?.phone || "")}</span></div>
        <div class="kv"><span class="k">환자</span><span class="v">${esc(b.patient_name)}</span></div>
        <div class="kv"><span class="k">출발지</span><span class="v">${esc(b.from_addr)}</span></div>
        <div class="kv"><span class="k">도착지</span><span class="v">${esc(b.to_addr)}</span></div>
        <div class="kv"><span class="k">귀가지</span><span class="v">${esc(b.home_addr)}</span></div>
        <div class="kv"><span class="k">동행일시</span><span class="v">${esc(b.booking_date)} ${esc(b.depart_time)} ~ ${b.care_hours}시간</span></div>
        <div class="kv"><span class="k">진료시간</span><span class="v">${esc(b.treat_time || "-")}</span></div>
        <div class="kv"><span class="k">휠체어</span><span class="v">${esc(b.wheelchair)}</span></div>
        <div class="kv"><span class="k">요청사항</span><span class="v">${esc(b.request_note || "-")}</span></div>
        <div class="kv"><span class="k">등록일</span><span class="v">${dt(b.created_at)}</span></div>
        <div class="kv"><span class="k">결제금액</span><span class="v">${wonW(b.total)} ${b.discount ? `(할인 ${wonW(b.discount)})` : ""}</span></div>
        <div class="kv"><span class="k">추가 결제</span><span class="v">${wonW(b.extra_amount)}</span></div>
        <div class="kv"><span class="k">진료 특이사항</span><span class="v pre">${esc(b.clinical_note || "-")}</span></div>
      </div>
      <div>
        <div class="card mb16"><div class="h3 mb8">매칭 매니저</div>
          ${b.manager ? `<div class="row"><div class="avatar">${esc(b.manager.activity_name[0])}</div><div><b>${esc(b.manager.activity_name)}</b><div class="tiny muted">★ ${b.manager.rating} · ${esc(b.manager.phone)}</div></div></div>
            <div class="row mt12"><button class="btn sm" onclick="openMessenger(${b.manager.id})">메시지</button></div>`
      : `<div class="muted small">아직 매칭된 매니저가 없습니다.</div>`}
        </div>
        <div class="card mb16"><div class="h3 mb8">진행 정보</div>
          <div class="kv"><span class="k">픽업완료</span><span class="v">${dt(b.pickup_at)}</span></div>
          <div class="kv"><span class="k">병원도착</span><span class="v">${dt(b.arrive_at)}</span></div>
          <div class="kv"><span class="k">귀가완료</span><span class="v">${dt(b.return_at)}</span></div>
          <div class="row mt12"><button class="btn sm" onclick="liveModal(${b.id})">실시간 동행 정보</button></div>
        </div>
        <div class="card mb16"><div class="h3 mb8">결제 / 정산</div>
          ${r.payments.map(p => `<div class="kv"><span class="k">결제 #${p.id}</span><span class="v">${wonW(p.amount)} · ${esc(p.status)}</span></div>`).join("")}
          ${r.settlement ? `<div class="kv"><span class="k">정산</span><span class="v">${wonW(r.settlement.net)} · ${esc(r.settlement.status)}</span></div>` : '<div class="tiny muted mt8">정산 내역이 없습니다.</div>'}
          ${r.cancel_preview ? `<div class="kv"><span class="k">지금 취소 시 환불</span><span class="v">${r.cancel_preview.refund_rate}% · ${wonW(r.cancel_preview.refund_amount)} (${esc(r.cancel_preview.tier_label)})</span></div>` : ""}
        </div>
        <div class="card mb16"><div class="h3 mb8">현장 체크인 / 신뢰 정보</div>
          <div class="kv"><span class="k">체크인</span><span class="v">${r.checkin ? `✅ ${dt(r.checkin.at)} · ${esc(r.checkin.method_label)}` : "미체크인"}${r.checkin_code ? ` · 코드 ${esc(r.checkin_code)}` : ""}</span></div>
          ${b.manager ? `<div class="kv"><span class="k">매니저 자격</span><span class="v"><span class="badge ${b.manager.credential_status === "verified" ? "" : "gray"}">${esc(b.manager.credential_label)}</span> ${b.manager.credential_checked_at ? dt(b.manager.credential_checked_at) : "-"}</span></div>
          <div class="kv"><span class="k">배상책임보험</span><span class="v"><span class="badge ${b.manager.insurance_status === "verified" ? "" : "gray"}">${esc(b.manager.insurance_label)}</span> ${b.manager.insurance_checked_at ? dt(b.manager.insurance_checked_at) : "-"}</span></div>` : ""}
        </div>
        ${r.report ? `<div class="card mb16"><div class="h3 mb8">진료 3줄 요약 리포트 <span class="badge demo">체험용</span></div>
          ${r.report.lines.map((l, i) => `<div class="kv"><span class="k">${i + 1}줄</span><span class="v">${esc(l)}</span></div>`).join("")}
          <div class="kv"><span class="k">주의사항</span><span class="v pre">${esc(r.report.precautions || "-")}</span></div>
          ${r.report.next_visit_date ? `<div class="kv"><span class="k">다음 외래</span><span class="v">${esc(r.report.next_visit_date)} (D-${r.report.d_day})</span></div>` : ""}
          ${(r.report.med_times || []).map(m => `<div class="kv"><span class="k">${esc(m.label)} 복약</span><span class="v">${esc(m.time)}</span></div>`).join("")}
          <div class="kv"><span class="k">사진</span><span class="v">${r.report.photos.length}장 (${r.report.photos.map(p => esc(p.kind_label)).join(", ") || "-"})</span></div>
        </div>` : `<div class="card mb16"><div class="h3 mb8">진료 3줄 요약 리포트</div><div class="tiny muted">아직 등록된 리포트가 없습니다.</div></div>`}
        <div class="card mb16"><div class="h3 mb8">가족 알림 타임라인 <span class="badge demo">체험용 알림톡</span></div>
          ${(r.timeline || []).map(t => `<div class="kv"><span class="k">${esc(t.label)}</span><span class="v">${t.at ? dt(t.at) : "예정"}</span></div>`).join("")}
          ${(r.alimtalk_logs || []).map(l => `<div class="alimtalk-item"><div>${esc(l.message)}</div><div class="meta"><span>${esc(l.event_label)} · ${dt(l.created_at)}</span><span>${esc(l.phone_masked || "")} · 체험용</span></div></div>`).join("") || '<div class="tiny muted mt8">알림톡 발송 내역이 없습니다.</div>'}
        </div>
        ${(r.sos || []).length ? `<div class="card mb16"><div class="h3 mb8">SOS 기록</div>${r.sos.map(s => `<div class="kv"><span class="k">#${s.id} · ${dt(s.created_at)}</span><span class="v">${esc(s.status_label)} · ${esc(s.message || "")}</span></div>`).join("")}</div>` : ""}
        <div class="card mb16"><div class="h3 mb8">지각·노쇼 보상 처리</div>
          <div class="policy-list" style="margin-bottom:8px">${(r.compensation_policy ? ["late", "no_show", "manager_cancel"] : []).join("") ? "지각 10분↑ 정산 10% 감액·보호자 10% 환불 / 30분↑ 30%·30% / 노쇼·결근 보호자 100% 환불·정산 몰수·대체 매칭" : ""}</div>
          ${(r.compensation_logs || []).map(c => `<div class="kv"><span class="k">${esc(c.kind)} ${c.late_minutes ? c.late_minutes + "분" : ""}</span><span class="v">환불 ${c.refund_rate}% ${wonW(c.refund_amount)} · 감액 ${c.deduction_rate}%</span></div>`).join("")}
          <div class="row mt8" style="gap:6px;flex-wrap:wrap">
            <button class="btn sm" onclick="compModal(${b.id}, 'late')">지각 보상</button>
            <button class="btn sm danger" onclick="compModal(${b.id}, 'no_show')">노쇼·결근 처리</button>
          </div>
        </div>
        ${!["completed", "cancelled"].includes(b.status) ? `<button class="btn danger block" onclick="adminCancelBooking(${b.id})">예약 취소</button>` : ""}
      </div>
    </div>`);
}

window.walkSetting = async () => {
  const r = await GET("/api/admin/settings");
  modal(`${mHead("동행 근무 설정")}
    <div class="field"><label>최소 근무시간</label><select class="input" id="wsMin">${[1, 2, 3, 4, 5].map(h => `<option value="${h}" ${r.settings.min_hours == h ? "selected" : ""}>${h}시간</option>`).join("")}</select></div>
    <div class="field"><label>최소 예약금 (기본요금)</label><input class="input" id="wsBase" type="number" value="${r.settings.base_fare}"></div>
    <div class="field"><label>시간당 추가 요금</label><input class="input" id="wsHour" type="number" value="${r.settings.hourly_rate}"></div>
    <div class="field"><label>거리 요금 (km당)</label><input class="input" id="wsKm" type="number" value="${r.settings.per_km}"></div>
    <div class="field"><label>간병 일급 (원)</label><input class="input" id="wsDaily" type="number" value="${r.settings.daily_rate}">
      <div class="tiny muted mt8">간병구인 등록 시 자동 적용되며 매니저·보호자는 변경할 수 없습니다.</div></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveWalk()">저장</button></div>`);
};
window.saveWalk = async () => {
  try {
    await POST("/api/admin/settings", { min_hours: $("#wsMin").value, base_fare: $("#wsBase").value, hourly_rate: $("#wsHour").value, per_km: $("#wsKm").value, daily_rate: $("#wsDaily").value, min_amount: $("#wsBase").value });
    closeModal(); toast("저장되었습니다.");
  } catch (e) { toast(e.message); }
};
window.liveModal = async (bid) => {
  const r = await GET(`/api/admin/live/${bid}`);
  const o = modal(`${mHead("실시간 동행 정보")}
    <div style="height:240px;border-radius:12px;position:relative;overflow:hidden;background:repeating-linear-gradient(0deg,#F1F3F1 0 1px,transparent 1px 40px),repeating-linear-gradient(90deg,#F1F3F1 0 1px,transparent 1px 40px),linear-gradient(160deg,#F7FAF6,#EDF3EE)">
      <div style="position:absolute;left:44%;top:46%;transform:translate(-50%,-100%)">📍</div>
      <div style="position:absolute;left:58%;top:62%;transform:translate(-50%,-100%)">🚕</div>
      <div class="badge" style="position:absolute;right:10px;top:10px">실시간</div>
    </div>
    <div class="kv mt12"><span class="k">매니저</span><span class="v">${esc(r.manager?.activity_name || "-")}</span></div>
    <div class="kv"><span class="k">환자 위치</span><span class="v">${esc(r.patient_location.address || "-")}</span></div>
    ${r.progress.map(p => `<div class="kv"><span class="k">${p.label}</span><span class="v">${dt(p.at)}</span></div>`).join("")}
    <div class="m-foot"><button class="btn" onclick="closeModal()">닫기</button><button class="btn primary" onclick="closeModal();openMessenger(${r.booking.manager_id})">매니저와 채팅</button></div>`, true);
};
window.adminCancelBooking = async (bid) => {
  const reason = prompt("취소 사유를 입력하세요.", "관리자 취소");
  if (!reason) return;
  try { await POST(`/api/admin/bookings/${bid}/cancel`, { reason }); toast("취소되었습니다. 취소 시점 기준 환불 규정이 적용됩니다."); render(); } catch (e) { toast(e.message); }
};
window.compModal = (bid, kind) => {
  const isLate = kind === "late";
  modal(`${mHead(isLate ? "매니저 지각 보상 처리" : "매니저 노쇼·결근 처리")}
    <p class="small muted">${isLate ? "지각 시간에 따라 매니저 정산이 자동 감액되고 보호자에게 같은 비율이 환불됩니다. (10~29분 10%, 30분 이상 30%)" : "보호자 결제금액 100% 환불, 매니저 정산 100% 몰수, 대체 매칭을 우선 진행합니다."}</p>
    ${isLate ? `<div class="field"><label>지각 시간(분)</label><input class="input" id="compMin" type="number" min="0" value="15"></div>` : ""}
    <div class="field"><label>메모</label><input class="input" id="compNote" placeholder="예) 15분 지각 확인"></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveComp(${bid}, '${kind}')">처리</button></div>`);
};
window.saveComp = async (bid, kind) => {
  try {
    await POST(`/api/admin/bookings/${bid}/compensation`, { kind, late_minutes: kind === "late" ? Number($("#compMin").value || 0) : 0, note: $("#compNote").value });
    closeModal(); toast("보상 처리가 완료되었습니다."); render();
  } catch (e) { toast(e.message); }
};

/* ================== SOS 관제 ================== */
async function pageSos() {
  const r = await GET("/api/sos");
  const ev = r.events || [];
  const open = ev.filter(e => ["sending", "failed"].includes(e.status)).length;
  return shell("SOS 관제", `
    <div class="summary-bar mb16"><span>전체 SOS<b>${ev.length}</b></span><span>진행/실패<b>${open}</b></span><span>수신 확인<b>${ev.filter(e => e.status === "acknowledged").length}</b></span><span>오발송 취소<b>${ev.filter(e => e.status === "cancelled").length}</b></span></div>
    <div class="card mb16"><div class="between"><span class="small muted">체험용 SOS 관제 — 실제 119 신고는 전송되지 않습니다. 수신 확인·재시도를 처리할 수 있어요.</span><button class="btn sm" onclick="render()">↻ 새로고침</button></div></div>
    ${ev.length ? ev.map(e => `<div class="sos-card ${esc(e.status)}">
      <div class="between"><div class="t">#${e.id} · ${esc(e.sender_name || "")} (${e.sender_role === "guardian" ? "보호자" : e.sender_role === "manager" ? "매니저" : "관리자"}) · 예약 #${e.booking_id || "-"}</div><span class="badge ${e.status === "acknowledged" ? "" : e.status === "failed" ? "warn" : e.status === "cancelled" ? "gray" : "danger"}">${esc(e.status_label)}</span></div>
      <div class="small muted mt8">${esc(e.message || "")} · ${dt(e.created_at)}${e.ack_at ? " · 수신확인 " + dt(e.ack_at) + " (" + esc(e.ack_by_name || "") + ")" : ""}${e.fail_reason ? " · " + esc(e.fail_reason) : ""}</div>
      <div class="mt8">${(e.dispatches || []).map(d => `<div class="kv2"><span>${esc(d.recipient_name)} <span class="tiny muted">${esc(d.channel || "")} ${esc(d.phone_masked || "")}</span></span><span class="badge ${d.status === "acknowledged" ? "" : d.status === "failed" ? "warn" : d.status === "cancelled" ? "gray" : "danger"}">${esc(d.status_label || d.status)}</span></div>`).join("")}</div>
      <div class="row mt12" style="gap:8px">
        ${["sending", "failed"].includes(e.status) ? `<button class="btn sm primary" ${e.status === "failed" ? "disabled" : ""} onclick="sosAck(${e.id})">수신 확인</button>` : ""}
        ${e.status === "failed" ? `<button class="btn sm" onclick="sosRetry(${e.id})">전송 재시도 (${e.retry_count || 0}회)</button>` : ""}
        ${e.booking_id ? `<a class="btn sm" href="#/booking/${e.booking_id}">예약 보기</a>` : ""}
      </div>
    </div>`).join("") : '<div class="card"><div class="empty">SOS 기록이 없습니다.</div></div>'}`);
}
window.sosAck = async (id) => { try { await POST(`/api/sos/${id}/ack`, {}); toast("수신 확인 처리되었습니다."); render(); } catch (e) { toast(e.message); } };
window.sosRetry = async (id) => { try { const r = await POST(`/api/sos/${id}/retry`, {}); toast(r.resent ? "재전송되었습니다." : "통신 장애가 계속됩니다."); render(); } catch (e) { toast(e.message); } };

/* ================== 감사로그 ================== */
async function pageAudit() {
  const f = A.f.audit || { actor_role: "all", action: "all", resource_type: "all", q: "", from: "", to: "" };
  A.f.audit = f;
  const r = await GET("/api/admin/audit-logs" + qs({ ...f, limit: 200 }));
  const sel = (id, key, opts) => `<select class="input" id="f_${key}">${opts.map(o => `<option value="${o[0]}" ${f[key] === o[0] ? "selected" : ""}>${o[1]}</option>`).join("")}</select>`;
  const actLbl = { view: "조회", create: "생성", update: "수정", delete: "삭제", login: "로그인", denied: "접근차단", purge: "파기" };
  return shell("감사로그", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>역할</label>${sel("role", "actor_role", [["all", "전체"], ...(r.facets.actor_roles || []).map(x => [x, x])])}</div>
      <div class="f"><label>행위</label>${sel("act", "action", [["all", "전체"], ...(r.facets.actions || []).map(x => [x, (actLbl[x] || x) + " (" + x + ")"])])}</div>
      <div class="f"><label>리소스</label>${sel("res", "resource_type", [["all", "전체"], ...(r.facets.resource_types || []).map(x => [x, x])])}</div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="이름, 내용, ID" value="${esc(f.q)}"></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
    </div></div>
    <div class="summary-bar mb16"><span>조건에 맞는 기록<b>${r.total}</b></span><span>표시<b>${r.logs.length}</b></span><span>보관기간<b>3년</b></span></div>
    <div class="card tight">${table(["시각", "행위자", "행위", "리소스", "대상 ID", "내용", "IP"], r.logs.map(l => `
      <tr><td style="white-space:nowrap">${dt(l.created_at)}</td>
        <td>${esc(l.actor_name || "-")}<div class="tiny muted">${esc(l.actor_role)}</div></td>
        <td><span class="badge ${l.action === "denied" ? "warn" : l.action === "delete" || l.action === "purge" ? "danger" : l.action === "view" ? "gray" : ""}">${esc(l.action_label || l.action)}</span></td>
        <td>${esc(l.resource_type)}</td><td>#${esc(l.resource_id || "-")}</td>
        <td class="audit-detail">${esc(l.detail || "")}</td><td class="tiny muted">${esc(l.ip || "-")}</td></tr>`))}</div>`);
}

/* ================== 개인정보 보관·파기 ================== */
async function pageRetention() {
  const r = await GET("/api/admin/retention");
  return shell("개인정보 보관·파기", `
    <div class="card mb16"><div class="between"><div><b class="h3">보관 기간이 지난 데이터 자동/수동 파기</b><div class="tiny muted mt8">${esc(r.demo_notice)}</div></div>
      <div class="row" style="gap:8px"><button class="btn sm" onclick="purgePreview()">미리보기(삭제 안 함)</button><button class="btn sm danger" onclick="purgeNow()">지금 파기 실행</button></div></div>
      ${r.last_run ? `<div class="tiny muted mt12">마지막 파기 실행: ${dt(r.last_run.run_at)} · ${esc(r.last_run.result_json)}</div>` : ""}
    </div>
    <div class="card tight mb16"><div style="padding:14px 16px"><b class="h3">보관 기간 정책</b></div>
      ${table(["항목", "보관 기간", "근거", "대상", "파기 시점", "현재 건수"], r.policy.map(p => `
        <tr><td><b>${esc(p.label)}</b></td><td>${p.retention_days}일</td><td class="tiny">${esc(p.basis)}</td><td class="audit-detail">${esc(p.scope)}</td><td class="tiny">${esc(p.trigger)}</td><td class="num">${r.counts[p.key] ?? "-"}</td></tr>`))}</div>
    <div class="card mb16"><b class="h3">즉시 파기(삭제 요청 시)</b><ul class="policy-list mt8">${r.immediate.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
    <div id="purgeResult"></div>`);
}
window.purgePreview = async () => {
  try { const r = await POST("/api/admin/retention/purge", { dry_run: true }); $("#purgeResult").innerHTML = `<div class="card"><b class="h3">파기 미리보기 (삭제 안 함)</b><pre class="small mt8">${esc(JSON.stringify(r.purged, null, 2))}</pre></div>`; toast("미리보기 결과입니다. 실제 삭제는 되지 않았습니다."); } catch (e) { toast(e.message); }
};
window.purgeNow = async () => {
  if (!confirm("보관 기간이 지난 데이터를 실제로 삭제합니다. 계속할까요?")) return;
  try { const r = await POST("/api/admin/retention/purge", {}); $("#purgeResult").innerHTML = `<div class="card"><b class="h3">파기 실행 완료</b><pre class="small mt8">${esc(JSON.stringify(r.purged, null, 2))}</pre></div>`; toast("보관 기간이 지난 데이터를 파기했습니다."); } catch (e) { toast(e.message); }
};

/* ================== gigs ================== */
async function pageGigs() {
  const f = A.f.gigs || { from: "", to: "", status: "all", matched: "all", q: "" };
  A.f.gigs = f;
  const r = await GET("/api/admin/gigs" + qs(f));
  return shell("구인관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>등록 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="구인번호, 환자명, 병원" value="${esc(f.q)}"></div>
      <div class="f"><label>매칭 여부</label><select class="input" id="f_matched">${[["all", "전체"], ["yes", "매칭완료"], ["no", "미매칭"]].map(([k, l]) => `<option value="${k}" ${f.matched === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["received", "접수"], ["matched", "매칭완료"], ["in_progress", "진행중"], ["completed", "진행완료"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
    </div></div>
    <div class="card tight">${table(["구인번호", "환자", "간병기간", "간병시간", "장소", "일급", "매칭", "상태", "등록일"], r.gigs.map(g => `
      <tr class="clickable" onclick="location.hash='#/gig/${g.id}'"><td>${esc(g.code)}</td><td>${esc(g.patient_name)}</td>
        <td>${esc(g.start_date)} ~ ${esc(g.end_date)}</td><td>${esc(g.start_time)}~${esc(g.end_time)}</td><td>${esc(g.hospital || g.address)}</td>
        <td class="num">${wonW(g.daily_rate)}</td><td>${g.manager ? esc(g.manager.name) : "-"}</td><td><span class="badge ${statusCls(g.status)}">${esc(g.status_label)}</span></td><td>${dt(g.created_at)}</td></tr>`))}</div>`);
}

async function pageGig(id) {
  const r = await GET(`/api/admin/gigs/${id}`);
  const g = r.gig;
  return shell("구인관리", `<a class="btn sm mb16" href="#/gigs">← 목록으로</a>
    <div class="grid g2" style="grid-template-columns:1.3fr 1fr">
      <div class="card"><div class="between"><div class="h3">구인정보</div><span class="badge ${statusCls(g.status)}">${esc(g.status_label)}</span></div><hr class="hr">
        <div class="kv"><span class="k">구인번호</span><span class="v">${esc(g.code)}</span></div>
        <div class="kv"><span class="k">신청자</span><span class="v">${esc(g.guardian?.name || "")} ${esc(g.guardian?.phone || "")}</span></div>
        <div class="kv"><span class="k">환자</span><span class="v">${esc(g.patient_name)} · ${esc(g.patient_gender)} ${esc(g.patient_age)}</span></div>
        <div class="kv"><span class="k">간병기간</span><span class="v">${esc(g.start_date)} ~ ${esc(g.end_date)}</span></div>
        <div class="kv"><span class="k">간병시간</span><span class="v">${esc(g.start_time)} ~ ${esc(g.end_time)}</span></div>
        <div class="kv"><span class="k">장소</span><span class="v">${esc(g.place)} ${esc(g.hospital || "")}<br>${esc(g.address)}</span></div>
        <div class="kv"><span class="k">일급</span><span class="v">${wonW(g.daily_rate)}</span></div>
        <div class="kv"><span class="k">기타사항</span><span class="v pre">${esc(g.note || "-")}</span></div>
        <div class="kv"><span class="k">등록일</span><span class="v">${dt(g.created_at)}</span></div>
      </div>
      <div class="card"><div class="h3 mb8">매칭된 매니저</div>
        ${g.manager ? `<div class="row"><div class="avatar">${esc(g.manager.activity_name[0])}</div><div><b>${esc(g.manager.activity_name)}</b><div class="tiny muted">${esc(g.manager.phone)} · ★ ${g.manager.rating}</div></div></div>
          <button class="btn sm mt12" onclick="openMessenger(${g.manager.id})">메시지</button>` : '<div class="muted small">미매칭</div>'}
        <hr class="hr"><div class="h3 mb8">지원자 (${r.applicants.length})</div>
        ${r.applicants.map(a => `<div class="kv"><span class="k">${esc(a.activity_name)}</span><span class="v">★ ${a.rating} · ${esc(a.phone)}</span></div>`).join("") || '<div class="muted small">지원자가 없습니다.</div>'}
      </div>
    </div>`);
}

/* ================== posts / reviews ================== */
async function pagePosts() {
  const f = A.f.posts || { from: "", to: "", category: "all", sub: "", type: "all", q: "" };
  A.f.posts = f;
  const r = await GET("/api/admin/posts" + qs(f));
  return shell("커뮤니티관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>등록 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>카테고리</label><select class="input" id="f_category">${[["all", "전체"], ["3차병원(상급종합병원)", "3차병원"], ["2차병원(종합병원)", "2차병원"], ["1차병원", "1차병원"]].map(([k, l]) => `<option value="${k}" ${f.category === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>세부 카테고리</label><input class="input" id="f_sub" placeholder="병원명/도시" value="${esc(f.sub)}"></div>
      <div class="f"><label>작성자</label><select class="input" id="f_type">${[["all", "타입 전체"], ["guardian", "보호자"], ["manager", "매니저"]].map(([k, l]) => `<option value="${k}" ${f.type === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>검색어</label><input class="input" id="f_q" placeholder="제목/내용" value="${esc(f.q)}"></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div><button class="btn" onclick="exportCsv('posts')">엑셀 다운로드</button>
    </div></div>
    <div class="card tight">${table(["번호", "제목", "카테고리", "세부", "댓글", "추천", "조회", "작성자", "등록일시"], r.posts.map(p => `
      <tr class="clickable" onclick="location.hash='#/post/${p.id}'"><td>${p.id}</td><td class="ellipsis" style="max-width:300px">${esc(p.title)}</td>
        <td>${esc(p.category.replace(/\(.*\)/, ""))}</td><td>${esc(p.sub_category || "-")}</td><td>${p.comment_count}</td><td>${p.likes}</td><td>${p.views}</td>
        <td>${esc(p.author_name)} (${p.role === "manager" ? "매니저" : "보호자"})</td><td>${dt(p.created_at)}</td></tr>`))}</div>`);
}
async function pagePost(id) {
  const r = await GET(`/api/admin/posts/${id}`);
  const p = r.post;
  return shell("커뮤니티관리", `<a class="btn sm mb16" href="#/posts">← 목록으로</a>
    <div class="card mb16"><div class="between"><span class="badge">${esc(p.category)} · ${esc(p.sub_category || "")}</span>
      <div class="row"><button class="btn sm danger" onclick="deletePost(${p.id})">게시글 삭제</button></div></div>
      <div class="h2 mt12">${esc(p.title)}</div><div class="tiny muted mt8">${esc(p.author_name)} · ${dt(p.created_at)} · 조회 ${p.views} · 추천 ${p.likes} · 반대 ${p.dislikes}</div>
      <p class="pre mt16" style="line-height:1.7">${esc(p.body)}</p></div>
    <div class="card tight"><div style="padding:14px 16px"><b class="h3">댓글 ${r.comments.length}</b></div>
      ${table(["번호", "댓글", "작성자", "등록일", "관리"], r.comments.map(c => `<tr><td>${c.id}</td><td class="pre">${esc(c.body)}${c.parent_id ? ` <span class="badge gray">답글</span>` : ""}</td><td>${c.user_id}</td><td>${dt(c.created_at)}</td>
        <td>${c.deleted ? "삭제됨" : `<button class="btn xs danger" onclick="deleteComment(${c.id})">삭제</button>`}</td></tr>`))}</div>`);
}
window.deletePost = async (id) => {
  if (!confirm("이 게시글을 삭제하시겠습니까? 앱에는 '관리자에의해 삭제된 게시물입니다.'로 표시됩니다.")) return;
  try { await POST(`/api/admin/posts/${id}/delete`); toast("삭제되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.deleteComment = async (id) => {
  if (!confirm("댓글을 삭제하시겠습니까?")) return;
  try { await POST(`/api/admin/comments/${id}/delete`); toast("삭제되었습니다."); render(); } catch (e) { toast(e.message); }
};

async function pageReviews() {
  const f = A.f.reviews || { from: "", to: "", rating: "all", type: "all", q: "" };
  A.f.reviews = f;
  const r = await GET("/api/admin/reviews" + qs(f));
  return shell("리뷰관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>작성 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>별점</label><select class="input" id="f_rating">${[["all", "전체"], ["5", "5점"], ["4", "4점"], ["3", "3점"], ["2", "2점"], ["1", "1점"]].map(([k, l]) => `<option value="${k}" ${f.rating === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>유형</label><select class="input" id="f_type">${[["all", "전체"], ["walk", "병원동행"], ["care", "간병구인"]].map(([k, l]) => `<option value="${k}" ${f.type === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="f"><label>검색어</label><input class="input" id="f_q" placeholder="내용, 매니저명" value="${esc(f.q)}"></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
    </div></div>
    <div class="card tight">${table(["리뷰번호", "유형", "내용", "별점", "매니저", "작성자", "등록일", "관리"], r.reviews.map(rv => `
      <tr><td>${rv.id}</td><td>${esc(rv.type_label)}</td><td class="ellipsis" style="max-width:340px">${esc(rv.body)}</td><td>★ ${rv.rating}</td>
        <td>${esc(rv.manager_name)}</td><td>${esc(rv.guardian_name)}</td><td>${dt(rv.created_at)}</td>
        <td><button class="btn xs danger" onclick="deleteReview(${rv.id})">삭제</button></td></tr>`))}</div>`);
}
window.deleteReview = async (id) => {
  if (!confirm("이 리뷰를 삭제하시겠습니까?")) return;
  try { await POST(`/api/admin/reviews/${id}/delete`); toast("삭제되었습니다."); render(); } catch (e) { toast(e.message); }
};

/* ================== payments / settlements ================== */
async function pagePayments() {
  const f = A.f.payments || { from: "", to: "", status: "all", q: "" };
  A.f.payments = f;
  const r = await GET("/api/admin/payments" + qs(f));
  return shell("결제내역관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>결제 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="이름, ID" value="${esc(f.q)}"></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["paid", "결제완료"], ["cancelled", "결제취소"], ["refunded", "환불"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div><button class="btn" onclick="exportCsv('payments')">엑셀 다운로드</button>
    </div></div>
    <div class="summary-bar mb16"><span>결제 건수<b>${r.summary.count}</b></span><span>총 결제 금액<b>${wonW(r.summary.paid)}</b></span><span>취소 금액<b>${wonW(r.summary.cancelled)}</b></span></div>
    <div class="card tight">${table(["결제번호", "회원", "매니저", "결제수단", "금액", "상태", "결제일시", "관리"], r.payments.map(p => `
      <tr><td>${p.id}</td><td>${esc(p.member_name || "-")}<div class="tiny muted">${esc(p.phone || "")}</div></td><td>${esc(p.manager_name || "-")}</td><td>${esc(p.card_label || p.method || "-")}</td>
        <td class="num">${wonW(p.amount)}</td><td><span class="badge ${p.status === "paid" ? "" : "danger"}">${p.status === "paid" ? "결제완료" : p.status === "refunded" ? "환불" : "결제취소"}</span></td>
        <td>${dt(p.created_at)}</td><td>${p.status === "paid" ? `<button class="btn xs danger" onclick="cancelPaymentModal(${p.id})">결제취소</button>` : "-"}</td></tr>`))}</div>`);
}
window.cancelPaymentModal = (pid) => {
  modal(`${mHead("결제 취소")}
    <div class="field"><label>취소 사유</label><select class="input" id="ccReason"><option>고객 요청</option><option>중복 결제</option><option>서비스 미이용</option><option>관리자 판단</option></select></div>
    <div class="field"><label>비고</label><textarea class="input" id="ccMemo" placeholder="비고 입력"></textarea></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn danger" onclick="cancelPayment(${pid})">저장</button></div>`);
};
window.cancelPayment = async (pid) => {
  try { await POST(`/api/admin/payments/${pid}/cancel`, { reason: $("#ccReason").value, memo: $("#ccMemo").value }); closeModal(); toast("결제가 취소되었습니다."); render(); } catch (e) { toast(e.message); }
};

async function pageSettlements() {
  const f = A.f.settlements || { from: "", to: "", status: "all", q: "" };
  A.f.settlements = f;
  const r = await GET("/api/admin/settlements" + qs(f));
  return shell("정산관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>정산 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="매니저 이름, ID" value="${esc(f.q)}"></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["pending", "정산 예정"], ["approved", "정산 요청"], ["paid", "정산 완료"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div><button class="btn" onclick="feeModal()">수수료 설정</button><button class="btn" onclick="exportCsv('settlements')">엑셀 다운로드</button>
      <button class="btn dark" onclick="approveSettlements()">정산 승인</button>
    </div></div>
    <div class="summary-bar mb16"><span>정산 예정<b>${wonW(r.summary.pending)}</b></span><span>정산 요청<b>${wonW(r.summary.approved)}</b></span><span>정산 완료<b>${wonW(r.summary.paid)}</b></span><span>수수료<b>${wonW(r.summary.fee)}</b></span></div>
    <div class="card tight">${table(["<input type='checkbox' onclick='toggleAll(this)'>", "정산번호", "매니저", "예약", "총 금액", "수수료", "인센티브", "지급액", "상태", "요청일"], r.settlements.map(s => `
      <tr><td><input type="checkbox" class="pick" value="${s.id}" ${s.status === "paid" ? "disabled" : ""}></td><td>${s.id}</td>
        <td><b>${esc(s.manager_name)}</b><div class="tiny muted">${esc(s.activity_name || "")}</div></td><td>${esc(s.code || "-")}</td>
        <td class="num">${wonW(s.gross)}</td><td class="num">${wonW(s.fee)} (${s.fee_rate}%)</td><td class="num">${wonW(s.incentive)}</td>
        <td class="num"><b>${wonW(s.net)}</b></td><td><span class="badge ${s.status === "paid" ? "" : s.status === "approved" ? "info" : "warn"}">${esc(s.status_label)}</span></td><td>${dt(s.created_at)}</td></tr>`))}</div>`);
}
window.feeModal = async () => {
  const r = await GET("/api/admin/settings");
  modal(`${mHead("수수료 설정")}
    <div class="field"><label>수수료율 (%)</label><input class="input" id="feeRate" type="number" step="0.5" value="${r.settings.fee_rate}">
      <div class="tiny muted mt8">정산 시 총 금액에서 입력된 비율만큼 수수료를 차감합니다.</div></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveFee()">저장</button></div>`);
};
window.saveFee = async () => {
  try { await POST("/api/admin/settings", { fee_rate: $("#feeRate").value }); closeModal(); toast("저장되었습니다."); } catch (e) { toast(e.message); }
};
window.approveSettlements = async () => {
  const ids = $$(".pick:checked").map(c => Number(c.value));
  if (!ids.length) return toast("정산 승인할 항목을 선택해주세요.");
  if (!confirm(`${ids.length}건의 정산을 승인하시겠습니까?`)) return;
  try { const r = await POST("/api/admin/settlements/approve", { ids }); toast(`${r.approved}건 승인 완료`); render(); } catch (e) { toast(e.message); }
};

async function pageIncentives() {
  const f = A.f.incentives || { q: "", status: "all" };
  A.f.incentives = f;
  const r = await GET("/api/admin/incentives" + qs(f));
  return shell("인센티브관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>검색어</label><input class="input wide" id="f_q" placeholder="매니저 이름, ID" value="${esc(f.q)}"></div>
      <div class="f"><label>상태</label><select class="input" id="f_status">${[["all", "전체"], ["pending", "지급전"], ["paid", "지급완료"]].map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
      <div style="flex:1"></div><button class="btn" onclick="incentiveSetting()">인센티브 설정</button><button class="btn dark" onclick="approveIncentives()">지급 승인</button>
    </div></div>
    <div class="summary-bar mb16"><span>프로 매니저 인센티브<b>${r.rates.pro}%</b></span><span>베스트 매니저 인센티브<b>${r.rates.best}%</b></span></div>
    <div class="card tight">${table(["<input type='checkbox' onclick='toggleAll(this)'>", "정산번호", "매니저", "등급", "정산 금액", "인센티브율", "인센티브", "지급 상태"], r.incentives.map(s => `
      <tr><td><input type="checkbox" class="pick" value="${s.id}" ${s.status !== "pending" ? "disabled" : ""}></td><td>${s.id}</td>
        <td><b>${esc(s.manager_name)}</b></td><td><span class="badge ${s.grade === "베스트" ? "pink" : "gray"}">${esc(s.grade)}</span></td>
        <td class="num">${wonW(s.gross)}</td><td class="num">${s.incentive_rate}%</td><td class="num">${wonW(s.incentive)}</td>
        <td><span class="badge ${s.status === "pending" ? "warn" : ""}">${s.status === "pending" ? "지급전" : "지급완료"}</span></td></tr>`))}</div>`);
}
window.incentiveSetting = async () => {
  const r = await GET("/api/admin/settings");
  modal(`${mHead("인센티브 설정")}
    <div class="field"><label>프로 매니저 인센티브 (%)</label><input class="input" id="incPro" type="number" step="0.5" value="${r.settings.incentive_pro}"></div>
    <div class="field"><label>베스트 매니저 인센티브 (%)</label><input class="input" id="incBest" type="number" step="0.5" value="${r.settings.incentive_best}"></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveIncentive()">저장</button></div>`);
};
window.saveIncentive = async () => {
  try { await POST("/api/admin/settings", { incentive_pro: $("#incPro").value, incentive_best: $("#incBest").value }); closeModal(); toast("저장되었습니다."); render(); } catch (e) { toast(e.message); }
};
window.approveIncentives = async () => {
  const ids = $$(".pick:checked").map(c => Number(c.value));
  if (!ids.length) return toast("지급 승인할 항목을 선택해주세요.");
  try { const r = await POST("/api/admin/incentives/approve", { ids }); toast(`${r.approved}건 승인 완료`); render(); } catch (e) { toast(e.message); }
};

async function pageReports() {
  const f = A.f.reports || { from: "", to: "", type: "all", q: "" };
  A.f.reports = f;
  const r = await GET("/api/admin/reports" + qs(f));
  return shell("신고내역", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>신고 기간</label><div class="date-range"><input class="input" id="f_from" type="date" value="${f.from}"><span>~</span><input class="input" id="f_to" type="date" value="${f.to}"></div></div>
      <div class="f"><label>신고자</label><input class="input" id="f_q" placeholder="신고자 이름" value="${esc(f.q)}"></div>
      <div class="f"><label>유형</label><select class="input" id="f_type">${[["all", "전체"], ["post", "커뮤니티신고"], ["comment", "댓글신고"], ["review", "리뷰신고"], ["return_error", "귀가오류"]].map(([k, l]) => `<option value="${k}" ${f.type === k ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <button class="btn primary" onclick="applyFilter()">검색</button>
    </div></div>
    <div class="summary-bar mb16"><span>오늘 접수<b>${r.counts.today}건</b></span><span>전체<b>${r.reports.length}건</b></span></div>
    <div class="card tight">${table(["신고번호", "유형", "내용", "신고자", "신고일", "상태", "관리"], r.reports.map(x => `
      <tr><td>${x.id}</td><td>${esc(x.type_label)}</td><td>${esc(x.reason)} ${x.detail ? `<div class="tiny muted">${esc(x.detail)}</div>` : ""}</td>
        <td>${esc(x.reporter_name || "-")}</td><td>${dt(x.created_at)}</td><td><span class="badge ${x.status === "received" ? "warn" : ""}">${x.status === "received" ? "접수" : "처리완료"}</span></td>
        <td><button class="btn xs" onclick="resolveReport(${x.id})">처리</button>${x.target_type === "post" ? ` <a class="btn xs" href="#/post/${x.target_id}">원문</a>` : ""}</td></tr>`))}</div>`);
}
window.resolveReport = async (id) => {
  try { await POST(`/api/admin/reports/${id}/resolve`, { status: "done" }); toast("처리되었습니다."); render(); } catch (e) { toast(e.message); }
};

/* ================== content ================== */
async function pageNotices() {
  const r = await GET("/api/admin/notices");
  return shell("공지사항관리", `
    <div class="card mb16"><div class="filters"><div class="f"><label>기간</label><div class="date-range"><input class="input" type="date" value="${monthStart()}"><span>~</span><input class="input" type="date" value="${todayISO()}"></div></div>
      <div class="f"><label>상태</label><select class="input"><option>전체</option><option>노출</option><option>미노출</option></select></div>
      <div style="flex:1"></div><button class="btn primary" onclick="noticeModal()">공지 등록</button></div></div>
    <div class="card tight">${table(["번호", "제목", "상태", "조회수", "등록일", "관리"], r.notices.map(n => `<tr><td>${n.id}</td><td>${esc(n.title)}</td>
      <td><span class="badge ${n.visible ? "" : "gray"}">${n.visible ? "노출" : "미노출"}</span></td><td>${n.views}</td><td>${dt(n.created_at)}</td>
      <td><button class="btn xs" onclick="noticeModal(${n.id})">수정</button></td></tr>`))}</div>`);
}
window.noticeModal = async (id) => {
  const r = await GET("/api/admin/notices");
  const n = id ? r.notices.find(x => x.id === id) : { title: "", body: "", visible: 1, attachment: "" };
  modal(`${mHead(id ? "공지사항 수정" : "공지사항 등록")}
    <div class="field"><label>제목</label><input class="input" id="ntTitle" value="${esc(n.title)}"></div>
    <div class="field"><label>내용</label><textarea class="input" id="ntBody" style="min-height:160px">${esc(n.body)}</textarea></div>
    <div class="field"><label>첨부파일</label><div class="row"><input class="input" id="ntFile" placeholder="파일명" value="${esc(n.attachment || "")}"><button class="btn" onclick="toast('파일 탐색기를 엽니다.')">파일첨부</button></div></div>
    <div class="field"><label>상태</label><div class="row"><label><input type="radio" name="ntVis" value="1" ${n.visible ? "checked" : ""}> 노출</label>
      <label><input type="radio" name="ntVis" value="0" ${n.visible ? "" : "checked"}> 미노출</label></div></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveNotice(${id || "null"})">저장</button></div>`, true);
};
window.saveNotice = async (id) => {
  try {
    await POST("/api/admin/notices", { id, title: $("#ntTitle").value, body: $("#ntBody").value, attachment: $("#ntFile").value, visible: $("input[name=ntVis]:checked").value === "1" });
    closeModal(); toast("저장되었습니다."); render();
  } catch (e) { toast(e.message); }
};

async function pageFaqs() {
  const r = await GET("/api/admin/faqs");
  return shell("FAQ관리", `
    <div class="card mb16"><div class="filters"><div class="f"><label>검색</label><input class="input wide" placeholder="질문/답변"></div>
      <div class="f"><label>상태</label><select class="input"><option>전체</option><option>노출</option><option>미노출</option></select></div>
      <div style="flex:1"></div><button class="btn primary" onclick="faqModal()">FAQ 등록</button></div></div>
    <div class="card tight">${table(["번호", "질문", "답변", "상태", "등록일", "관리"], r.faqs.map(f => `<tr><td>${f.id}</td><td>${esc(f.question)}</td>
      <td class="ellipsis" style="max-width:420px">${esc(f.answer)}</td><td><span class="badge ${f.visible ? "" : "gray"}">${f.visible ? "노출" : "미노출"}</span></td>
      <td>${dt(f.created_at)}</td><td><button class="btn xs" onclick="faqModal(${f.id})">수정</button></td></tr>`))}</div>`);
}
window.faqModal = async (id) => {
  const r = await GET("/api/admin/faqs");
  const f = id ? r.faqs.find(x => x.id === id) : { question: "", answer: "", visible: 1 };
  modal(`${mHead(id ? "FAQ 수정" : "FAQ 등록")}
    <div class="field"><label>질문</label><input class="input" id="fqQ" value="${esc(f.question)}"></div>
    <div class="field"><label>답변</label><textarea class="input" id="fqA" style="min-height:150px">${esc(f.answer)}</textarea></div>
    <div class="field"><label>상태</label><div class="row"><label><input type="radio" name="fqVis" value="1" ${f.visible ? "checked" : ""}> 노출</label>
      <label><input type="radio" name="fqVis" value="0" ${f.visible ? "" : "checked"}> 미노출</label></div></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveFaq(${id || "null"})">저장</button></div>`, true);
};
window.saveFaq = async (id) => {
  try { await POST("/api/admin/faqs", { id, question: $("#fqQ").value, answer: $("#fqA").value, visible: $("input[name=fqVis]:checked").value === "1" }); closeModal(); toast("저장되었습니다."); render(); } catch (e) { toast(e.message); }
};

async function pageTerms() {
  const r = await GET("/api/admin/terms");
  return shell("약관 및 정책관리", `
    <div class="card mb16"><div class="filters"><div class="f"><label>기간</label><div class="date-range"><input class="input" type="date"><span>~</span><input class="input" type="date"></div></div>
      <div class="f"><label>유형</label><select class="input"><option>전체</option><option>서비스이용약관</option><option>개인정보처리방침</option><option>개인정보제3자제공동의</option><option>마케팅수신동의</option></select></div>
      <div style="flex:1"></div><button class="btn primary" onclick="termModal()">약관 등록</button></div></div>
    <div class="card tight">${table(["번호", "유형", "제목", "버전", "상태", "등록일", "관리"], r.terms.map(t => `<tr><td>${t.id}</td><td>${esc(t.type)}</td><td>${esc(t.title)}</td>
      <td>v${esc(t.version)}</td><td><span class="badge ${t.visible ? "" : "gray"}">${t.visible ? "노출" : "미노출"}</span></td><td>${dt(t.created_at)}</td>
      <td><button class="btn xs" onclick="termModal(${t.id})">수정</button></td></tr>`))}</div>`);
}
window.termModal = async (id) => {
  const r = await GET("/api/admin/terms");
  const t = id ? r.terms.find(x => x.id === id) : { type: "서비스이용약관", title: "", body: "", version: "1.0" };
  modal(`${mHead(id ? "약관 수정" : "약관 등록")}
    <div class="field"><label>유형</label><select class="input" id="tmType">${["서비스이용약관", "개인정보처리방침", "개인정보제3자제공동의", "마케팅수신동의", "오픈라이선스"].map(x => `<option ${t.type === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
    <div class="field"><label>제목</label><input class="input" id="tmTitle" value="${esc(t.title)}"></div>
    <div class="field"><label>내용</label><textarea class="input" id="tmBody" style="min-height:220px">${esc(t.body)}</textarea></div>
    <div class="kv"><span class="k">현재 버전</span><span class="v">v${esc(t.version)} (저장 시 자동 업데이트)</span></div>
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveTerm(${id || "null"})">저장</button></div>`, true);
};
window.saveTerm = async (id) => {
  try { await POST("/api/admin/terms", { id, type: $("#tmType").value, title: $("#tmTitle").value, body: $("#tmBody").value, visible: true }); closeModal(); toast("저장되었습니다."); render(); } catch (e) { toast(e.message); }
};

/* ================== messenger / accounts ================== */
async function pageMessenger() {
  const r = await GET("/api/admin/messenger");
  A.chats = r.chats;
  const first = r.chats[0];
  return shell("메신저", `
    <div class="card" style="padding:0">
      <div class="chat-box">
        <div class="chat-list">${r.chats.map(c => `<div class="ci ${first && c.id === first.id ? "on" : ""}" onclick="loadChat(${c.id}, this)">
          <div class="between"><b class="small">${esc(c.name)}</b>${c.unread ? `<span class="badge pink">${c.unread}</span>` : ""}</div>
          <div class="tiny muted mt8 ellipsis">${esc(c.last_message || "대화 없음")}</div>
          <div class="tiny muted">${dt(c.last_at)}</div></div>`).join("") || '<div class="empty">채팅이 없습니다.</div>'}</div>
        <div class="chat-main">
          <div class="row" style="padding:12px 16px;border-bottom:1px solid var(--line)"><b id="chatTitle">${esc(first ? first.name : "대화 선택")}</b>
            <div class="spacer" style="flex:1"></div><span class="tiny muted">파일 · 이미지 첨부 가능</span></div>
          <div class="chat-msgs" id="chatMsgs"></div>
          <div class="chat-input"><button class="btn sm" onclick="toast('파일 첨부')">📎</button><button class="btn sm" onclick="toast('이미지 첨부')">🖼</button>
            <input id="adminMsg" placeholder="메시지를 입력하고 Enter" onkeydown="if(event.key==='Enter')sendAdminMsg()"><button class="btn primary" onclick="sendAdminMsg()">보내기</button></div>
        </div>
      </div>
    </div>`);
}
window.loadChat = async (cid, el) => {
  $$(".ci").forEach(x => x.classList.remove("on")); el && el.classList.add("on");
  A.chatId = cid;
  const r = await GET(`/api/admin/messenger/${cid}`);
  const c = A.chats.find(x => x.id === cid);
  if (c) $("#chatTitle").textContent = c.name;
  $("#chatMsgs").innerHTML = r.messages.map(m => `<div class="bubble ${m.sender_role === "admin" ? "me" : "other"}">${esc(m.body)}<div class="tiny" style="opacity:.55;margin-top:4px">${dt(m.created_at)}</div></div>`).join("") || '<div class="empty">메시지가 없습니다.</div>';
  $("#chatMsgs").scrollTop = 99999;
};
window.sendAdminMsg = async () => {
  const body = $("#adminMsg").value.trim(); if (!body) return;
  if (!A.chatId) return toast("대화를 선택해주세요.");
  try { await POST(`/api/admin/messenger/${A.chatId}`, { body }); $("#adminMsg").value = ""; loadChat(A.chatId, $(".ci.on")); } catch (e) { toast(e.message); }
};
window.openMessenger = (uid) => { location.hash = "#/messenger"; };

async function pageAccounts() {
  const r = await GET("/api/admin/accounts");
  return shell("계정관리", `
    <div class="card mb16"><div class="filters">
      <div class="f"><label>검색어</label><input class="input wide" placeholder="이름, ID"></div>
      <div class="f"><label>상태</label><select class="input"><option>전체</option><option>Active</option><option>Inactive</option><option>Locked</option></select></div>
      <div class="f"><label>타입</label><select class="input"><option>전체</option><option>Admin</option><option>User</option></select></div>
      <button class="btn primary" onclick="render()">검색</button><div style="flex:1"></div>
      <button class="btn dark" onclick="accountModal()">계정 등록</button></div></div>
    <div class="card tight">${table(["번호", "이름", "ID", "상태", "타입", "관리"], r.accounts.map(a => `<tr><td>${a.id}</td><td>${esc(a.name)}</td><td>${esc(a.email)}</td>
      <td><span class="badge ${a.status === "active" ? "" : "gray"}">${a.status === "active" ? "Active" : a.status}</span></td><td><span class="badge gray">Admin</span></td>
      <td><button class="btn xs" onclick="accountModal(${a.id})">상세</button> <button class="btn xs" onclick="resetAccount(${a.id})">비밀번호 초기화</button></td></tr>`))}</div>`);
}
window.accountModal = async (id) => {
  const r = await GET("/api/admin/accounts");
  const a = id ? r.accounts.find(x => x.id === id) : { name: "", email: "", status: "active" };
  modal(`${mHead(id ? "계정 상세" : "계정 등록")}
    <div class="field"><label>이름</label><input class="input" id="acName" value="${esc(a.name)}"></div>
    <div class="field"><label>ID</label><input class="input" id="acEmail" value="${esc(a.email)}" ${id ? "disabled" : ""}></div>
    ${id ? "" : `<div class="field"><label>비밀번호</label><input class="input" id="acPw" type="password" placeholder="비밀번호"></div>`}
    <div class="row" style="gap:10px"><div class="field grow"><label>타입</label><select class="input"><option>Admin</option><option>User</option></select></div>
      <div class="field grow"><label>상태</label><select class="input" id="acStatus">${["active", "inactive", "locked"].map(s => `<option value="${s}" ${a.status === s ? "selected" : ""}>${s}</option>`).join("")}</select></div></div>
    ${id ? `<button class="btn danger" onclick="resetAccount(${id})">비밀번호 초기화</button>` : ""}
    <div class="m-foot"><button class="btn" onclick="closeModal()">취소</button><button class="btn primary" onclick="saveAccount(${id || "null"})">저장</button></div>`);
};
window.saveAccount = async (id) => {
  try {
    const d = { id, name: $("#acName").value, email: $("#acEmail").value, status: $("#acStatus").value };
    if (!id) d.password = $("#acPw").value;
    await POST("/api/admin/accounts", d); closeModal(); toast("저장되었습니다."); render();
  } catch (e) { toast(e.message); }
};
window.resetAccount = async (id) => {
  if (!confirm("비밀번호를 초기화하시겠습니까? 임시 비밀번호가 발급됩니다.")) return;
  try { const r = await POST(`/api/admin/accounts/${id}/reset-password`); alert("임시 비밀번호: " + r.temp_password); } catch (e) { toast(e.message); }
};

/* ================== notifications / misc ================== */
window.openNotifications = async () => {
  const r = await GET("/api/admin/notifications");
  modal(`${mHead("알림")}
    <div style="max-height:60vh;overflow:auto">${r.notifications.map(n => `<div class="between" style="padding:12px 0;border-bottom:1px solid var(--line)">
      <div><b class="small">${esc(n.title)}</b><div class="tiny muted">${esc(n.body || "")}</div></div><span class="tiny muted">${dt(n.created_at)}</span></div>`).join("") || '<div class="empty">알림이 없습니다.</div>'}</div>
    <div class="m-foot"><button class="btn" onclick="markAllRead()">모두 읽음</button><button class="btn primary" onclick="closeModal()">닫기</button></div>`);
};
window.markAllRead = async () => {
  const r = await GET("/api/admin/notifications");
  // admin uses same notification read API
  for (const n of r.notifications.filter(x => !x.is_read)) await POST(`/api/notifications/${n.id}/read`);
  closeModal(); toast("모두 읽음 처리했습니다."); updateBell();
};
async function updateBell() {
  try { const r = await GET("/api/admin/notifications"); const dot = $("#bellDot"); if (dot) dot.style.display = r.notifications.some(n => !n.is_read) ? "block" : "none"; } catch (e) { }
}
window.exportCsv = (kind) => toast("엑셀 파일을 준비합니다. (데모)");

/* ================== router ================== */
const PAGES = {
  dashboard: pageDashboard, members: pageMembers, member: pageMember, managers: pageManagers, manager: pageManager,
  bookings: pageBookings, booking: pageBooking, gigs: pageGigs, gig: pageGig, posts: pagePosts, post: pagePost,
  reviews: pageReviews, payments: pagePayments, settlements: pageSettlements, incentives: pageIncentives,
  reports: pageReports, notices: pageNotices, faqs: pageFaqs, terms: pageTerms, messenger: pageMessenger, accounts: pageAccounts,
  sos: pageSos, audit: pageAudit, retention: pageRetention,
};

async function render() {
  const raw = location.hash.replace(/^#\/?/, "") || "dashboard";
  const [page, ...params] = raw.split("/");
  A.page = page; A.params = params;
  const root = $("#root");
  try {
    const me = await GET("/api/me");
    if (!me.ok || me.user.role !== "admin") throw new Error("admin required");
    A.me = me.user;
    const fn = PAGES[page] || pageDashboard;
    root.innerHTML = await fn(...params);
    updateBell();
    if (page === "messenger") {
      const r = await GET("/api/admin/messenger");
      A.chats = r.chats;
      if (r.chats[0]) loadChat(r.chats[0].id, $(".ci"));
    }
  } catch (e) {
    if (e.status === 401 || e.message === "admin required") {
      root.innerHTML = `<div class="login-wrap"><div class="login-card">
        <div class="logo">Protector</div><div class="sub">protector 관리자</div>
        <div class="field mt16"><label>아이디</label><input class="input" id="lgId" value="admin" placeholder="admin"></div>
        <div class="field"><label>비밀번호</label><input class="input" id="lgPw" type="password" placeholder="비밀번호" onkeydown="if(event.key==='Enter')doAdminLogin()"></div>
        <label class="check small muted"><input type="checkbox" checked> 비밀번호 저장</label>
        <button class="btn primary block mt12" onclick="doAdminLogin()">로그인</button>
        <div class="foot">ⓒ LOGINNETWORK.CO., LTD. ALL RIGHTS RESERVED.<br><span class="tiny"><span class="demo-badge">체험용</span> 데모 관리자: admin / admin123 — 로컬 DB·모의 결제만 동작합니다.</span></div>
      </div></div>`;
    } else {
      root.innerHTML = shell("오류", `<div class="empty">${esc(e.message)}</div>`);
    }
  }
}
window.doAdminLogin = async () => {
  try {
    const id = $("#lgId").value.trim(), pw = $("#lgPw").value;
    await POST("/api/auth/login", { portal: "admin", phone: id, password: pw });
    render();
  } catch (e) { toast(e.message); }
};
window.render = render;
window.addEventListener("hashchange", render);
render();
