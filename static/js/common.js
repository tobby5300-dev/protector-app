/* protector — 공통 유틸 & 공유 화면 (커뮤니티 · 채팅 · 고객센터 · 계정) */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const won = (n) => (Number(n || 0)).toLocaleString("ko-KR");
const wonW = (n) => won(n) + "원";
const pad = (n) => String(n).padStart(2, "0");
const todayISO = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const dtLabel = (s) => {
  if (!s) return "-";
  const d = new Date(String(s).replace(" ", "T"));
  if (isNaN(d)) return s;
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "방금";
  if (diff < 3600) return `${Math.floor(diff / 60)}분전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  if (diff < 172800) return "어제";
  return `${pad(d.getMonth() + 1)}.${pad(d.getDate())}`;
};
const stars = (n, cls = "") => {
  n = Math.round(Number(n || 0));
  return `<span class="stars ${cls}">${"★".repeat(n)}<span class="off">${"★".repeat(5 - n)}</span></span>`;
};
const statusBadge = (label, cls = "") => `<span class="badge ${cls}">${esc(label)}</span>`;
const initials = (name) => esc((name || "?").trim().slice(0, 1));

async function api(method, path, data) {
  const res = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  let j = {};
  try { j = await res.json(); } catch (e) { /* no body */ }
  if (!res.ok) {
    const e = new Error(j.message || "요청을 처리하지 못했습니다.");
    e.status = res.status; e.code = j.code;
    throw e;
  }
  return j;
}
const GET = (p) => api("GET", p);
const POST = (p, d) => api("POST", p, d || {});
const PATCH = (p, d) => api("PATCH", p, d || {});
const DEL = (p) => api("DELETE", p);

function toast(msg, ms = 2200) {
  let box = $("#toast");
  if (!box) { box = document.createElement("div"); box.id = "toast"; ($("#phone") || document.body).appendChild(box); }
  const t = document.createElement("div");
  t.className = "t"; t.textContent = msg; box.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

function overlay(html, cls = "") {
  const o = document.createElement("div");
  o.className = "overlay " + cls;
  o.innerHTML = `<div class="sheet">${cls.includes("center") ? "" : '<div class="grab"></div>'}${html}</div>`;
  o.addEventListener("click", (e) => { if (e.target === o) o.remove(); });
  ($("#phone") || document.body).appendChild(o);
  return o;
}
function closeOverlays() { $$(".overlay").forEach(o => o.remove()); }
function confirmBox(title, text, okLabel = "확인", danger = false) {
  return new Promise((resolve) => {
    const o = overlay(`<div class="h3">${esc(title)}</div><p class="muted small mt8 pre">${esc(text)}</p>
      <div class="btn-row mt16"><button class="btn" data-no>취소</button><button class="btn ${danger ? "danger" : "primary"}" data-yes>${esc(okLabel)}</button></div>`, "center");
    o.querySelector("[data-yes]").onclick = () => { o.remove(); resolve(true); };
    o.querySelector("[data-no]").onclick = () => { o.remove(); resolve(false); };
  });
}
function promptBox(title, { placeholder = "", multiline = false, okLabel = "확인", hint = "" } = {}) {
  return new Promise((resolve) => {
    const o = overlay(`<div class="h3">${esc(title)}</div>${hint ? `<p class="muted small mt8">${esc(hint)}</p>` : ""}
      ${multiline ? `<textarea class="input mt12" data-in placeholder="${esc(placeholder)}"></textarea>`
        : `<input class="input mt12" data-in placeholder="${esc(placeholder)}">`}
      <div class="btn-row mt16"><button class="btn" data-no>취소</button><button class="btn primary" data-yes disabled>${esc(okLabel)}</button></div>`, "center");
    const input = o.querySelector("[data-in]"), yes = o.querySelector("[data-yes]");
    input.oninput = () => { yes.disabled = !input.value.trim(); };
    yes.onclick = () => { const v = input.value.trim(); o.remove(); resolve(v); };
    o.querySelector("[data-no]").onclick = () => { o.remove(); resolve(null); };
    setTimeout(() => input.focus(), 80);
  });
}

/* ---------------- app shell / router ---------------- */
const demoBannerHTML = () => `<div class="demo-banner" role="note"><span class="ic">🧪</span><span><b>체험용 데모</b> · 실제 결제·본인인증·문자/알림톡·119 신고는 외부로 전송되지 않습니다.</span></div>`;
const demoBadge = (txt = "체험용") => `<span class="demo-badge">${esc(txt)}</span>`;
const App = {
  portal: document.body.classList.contains("portal-manager") ? "manager" : (document.body.classList.contains("portal-admin") ? "admin" : "guardian"),
  me: null,
  screens: {},
  after: {},
  home: "main",
  nav: [],
  def(name, fn) { this.screens[name] = fn; },
  async loadMe(force = false) {
    if (this.me && !force) return this.me;
    try { const r = await GET("/api/me"); this.me = r.user; } catch (e) { this.me = null; }
    return this.me;
  },
  go(hash) {
    if (location.hash === "#/" + hash) this.render();
    else location.hash = "#/" + hash;
  },
  async start() {
    window.addEventListener("hashchange", () => this.render());
    if (!location.hash) {
      const me = await this.loadMe();
      location.hash = me ? "#/" + this.home : "#/onboard";
    }
    await this.render();
    this.demoBar();
  },
  async render() {
    const raw = location.hash.replace(/^#\/?/, "") || "main";
    const parts = raw.split("?")[0].split("/");
    const name = parts[0] || "main";
    const args = parts.slice(1);
    const fn = this.screens[name] || this.screens[this.home];
    const host = $("#app");
    host.innerHTML = `<div class="screen"><div class="empty"><span class="ic">⏳</span>불러오는 중…</div></div>`;
    try {
      const me = await this.loadMe();
      if (!me && !["login", "findpw", "resetpw", "terms", "verify", "signup", "signupdone", "onboard"].includes(name)) {
        this.me = null; location.hash = "#/login"; return;
      }
      const html = await fn.call(this, args, raw);
      if (html === null || html === undefined) return;
      let out = html;
      if (!out.includes("demo-banner")) {
        if (/<div class="screen"[^>]*>/.test(out)) out = out.replace(/<div class="screen"[^>]*>/, (m) => m + demoBannerHTML());
        else out = demoBannerHTML() + out;
      }
      host.innerHTML = out;
      const sc = $(".scroll", host); if (sc) sc.scrollTop = 0;
      if (this.after[name]) this.after[name](args);
      this.badges();
      this.sosFab(name);
    } catch (e) {
      if (e.status === 401) { this.me = null; location.hash = "#/login"; return; }
      host.innerHTML = `<div class="screen">${topbar("오류", { back: true })}<div class="scroll"><div class="empty"><span class="ic">⚠️</span>${esc(e.message)}</div><button class="btn line block" onclick="history.back()">이전으로</button></div></div>`;
    }
  },
  sosFab(name) {
    document.querySelectorAll(".sos-fab").forEach(el => el.remove());
    if (!this.me || this.portal === "admin") return;
    if (["login", "findpw", "resetpw", "onboard", "permission"].includes(name)) return;
    const b = document.createElement("button");
    b.className = "sos-fab"; b.type = "button"; b.setAttribute("aria-label", "긴급 SOS (체험용)");
    b.innerHTML = `<span style="font-size:16px;font-weight:900">SOS</span><small>긴급</small>`;
    b.onclick = () => window.openSos();
    document.body.appendChild(b);
  },
  badges() {
    const me = this.me; if (!me) return;
    $$("[data-badge='noti']").forEach(el => el.innerHTML = me.unread_notifications ? '<span class="dot-badge"></span>' : "");
    $$("[data-badge='chat']").forEach(el => el.innerHTML = me.unread_chats ? '<span class="dot-badge"></span>' : "");
  },
  demoBar() {
    const cur = this.portal;
    const bar = document.createElement("div");
    bar.className = "demo-switch";
    bar.innerHTML = `<b>데모 역할</b>` +
      [["guardian", "보호자"], ["manager", "매니저"], ["admin", "관리자"]].map(([k, l]) =>
        `<button data-r="${k}" class="${k === cur ? "on" : ""}">${l}</button>`).join("");
    bar.onclick = async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const role = b.dataset.r;
      if (role === cur) return;
      try {
        const r = await POST("/api/demo/switch", { role });
        location.href = role === "admin" ? "/admin" : (role === "manager" ? "/manager" : "/");
      } catch (err) { toast(err.message); }
    };
    document.body.appendChild(bar);
  },
};

function topbar(title, opts = {}) {
  const { back = false, right = "", tabs = "", brand = false } = opts;
  return `<header class="topbar">
    ${back ? `<button class="icon" onclick="history.length>1?history.back():App.go('${App.home}')" aria-label="뒤로">‹</button>` : (brand ? "" : `<span class="icon" style="visibility:hidden">‹</span>`)}
    <div class="title">${esc(title)}</div>
    <div class="row" style="gap:0">${right}</div>
  </header>${tabs}`;
}
function mgrHeader(tab, title) {
  return `<header class="topbar">
    <div class="mgr-head">
      <button class="icon" onclick="App.go('menu')">☰</button>
      <div class="title" style="font-weight:900;font-size:19px;color:#08392E">protector</div>
      <button class="icon" data-badge="noti" onclick="App.go('notifications')">🔔</button>
      <button class="icon" data-badge="chat" onclick="App.go('chats')">💬</button>
    </div>
    <div class="mgr-tabs">
      <button class="${tab === "walk" ? "on" : ""}" onclick="App.go('main?type=walk')">동행</button>
      <button class="${tab === "care" ? "on" : ""}" onclick="App.go('main?type=care')">간병</button>
    </div>
  </header>`;
}
function tabbar(active) {
  if (App.portal === "manager") {
    const items = [["main", "🏠", "홈"], ["history", "📋", "이용내역"], ["schedule", "📅", "일정"], ["revenue", "💰", "수익"], ["menu", "☰", "메뉴"]];
    return `<nav class="tabbar">${items.map(([k, i, l]) => `<button class="${active === k ? "on" : ""}" onclick="App.go('${k}')"><span class="ic">${i}</span>${l}</button>`).join("")}</nav>`;
  }
  const items = [["main", "🏠", "홈"], ["history", "📋", "이용내역"], ["community", "🙋", "커뮤니티"], ["chats", "💬", "채팅"], ["menu", "☰", "메뉴"]];
  return `<nav class="tabbar">${items.map(([k, i, l]) => `<button class="${active === k ? "on" : ""}" onclick="App.go('${k}')"><span class="ic">${i}</span>${l}</button>`).join("")}</nav>`;
}
function needLoginCard() {
  return `<div class="empty"><span class="ic">🔒</span>로그인이 필요합니다.<div class="mt16"><button class="btn primary" onclick="App.go('login')">로그인</button></div></div>`;
}

/* ---------------- shared: chat ---------------- */
function chatScreens() {
  App.def("chats", async (args) => {
    const filter = App.chatFilter || "all";
    const q = App.chatQuery || "";
    const r = await GET(`/api/chats?filter=${filter}&q=${encodeURIComponent(q)}`);
    const filters = [["all", "전체"], ["unread", "안 읽음"], ["booking", "예약 중"]];
    return `<div class="screen">
      ${topbar("채팅", { back: true, right: `<button class="icon" onclick="App.go('chatedit')">편집</button>` })}
      <div class="pad" style="padding-bottom:6px">
        <input class="input" placeholder="이름으로 검색하세요" value="${esc(q)}" oninput="App.chatQuery=this.value" onkeydown="if(event.key==='Enter'){App.chatQuery=this.value;App.render()}">
        <div class="chips mt12">${filters.map(([k, l]) => `<button class="pill ${filter === k ? "on" : ""}" onclick="App.chatFilter='${k}';App.render()">${l}</button>`).join("")}</div>
      </div>
      <div class="scroll" style="padding-top:4px">${r.chats.length ? r.chats.map(c => `
        <div class="chat-row" onclick="App.go('chat/${c.id}')">
          <div class="avatar">${initials(c.other.name)}</div>
          <div class="grow">
            <div class="row between"><b>${esc(c.other.name)}</b><span class="tiny muted">${dtLabel(c.last_at)}</span></div>
            <div class="row between"><span class="small muted ellipsis" style="max-width:220px">${esc(c.last_message)}</span>${c.unread ? `<span class="unread-count">${c.unread}</span>` : ""}</div>
            ${c.booking ? `<div class="tiny pink mt8">${esc(c.booking.booking_date)} ${esc(c.booking.depart_time)} · ${esc(c.booking.status_label)}</div>` : ""}
          </div>
        </div>`).join("") : `<div class="empty"><span class="ic">💬</span>채팅이 없습니다.</div>`}
      </div>
      ${tabbar("chats")}
    </div>`;
  });

  App.def("chatedit", async () => {
    const r = await GET("/api/chats");
    return `<div class="screen">
      ${topbar("메시지 편집", { right: `<button class="icon" onclick="App.go('chats')">취소</button>` })}
      <div class="scroll">
        ${r.chats.map(c => `<label class="chat-row"><input type="checkbox" class="chat-pick" value="${c.id}" style="width:20px;height:20px;accent-color:var(--brand)">
          <div class="avatar sm">${initials(c.other.name)}</div><div class="grow"><b>${esc(c.other.name)}</b><div class="small muted ellipsis">${esc(c.last_message)}</div></div></label>`).join("")}
      </div>
      <div class="fixed-bottom"><button class="btn danger block" onclick="deleteChats()">삭제</button></div>
    </div>`;
  });

  App.def("chat", async ([cid]) => {
    const r = await GET(`/api/chats/${cid}/messages`);
    App.currentChat = Number(cid);
    const b = r.booking;
    return `<div class="screen">
      ${topbar(r.other ? r.other.name : "채팅", { back: true, right: r.is_support ? "" : `<button class="icon" onclick="toast('안심번호로 연결합니다. 050-1234-5678')">📞</button>` })}
      ${b ? `<div class="card flat brand" style="border-radius:0;border-left:0;border-right:0;cursor:pointer" onclick="App.go('booking/${b.id}')">
        <div class="row between"><b class="small">${esc(b.booking_date)} ${esc(b.depart_time)} · ${b.care_hours}시간</b><span class="badge">${esc(b.status_label)}</span></div>
        <div class="small muted ellipsis mt8">${esc(b.from_addr)} → ${esc(b.to_addr)}</div></div>` : ""}
      <div class="scroll chat-body" id="chatBody" style="padding-bottom:16px">
        ${r.messages.length ? `<div class="chat-day">${esc((r.messages[0].created_at || "").slice(0, 10))}</div>` : ""}
        ${r.messages.map(m => `<div class="bubble ${m.sender_id === App.me.id ? "me" : "other"}">${esc(m.body)}<div class="tiny" style="opacity:.6;margin-top:4px">${esc((m.created_at || "").slice(11, 16))}</div></div>`).join("")}
      </div>
      <div class="chat-input">
        <button class="btn sm" style="border-radius:50%;width:40px;height:40px;padding:0" onclick="chatPlus()">＋</button>
        <input id="chatInput" placeholder="메시지를 입력하세요." onkeydown="if(event.key==='Enter')sendChat()">
        <button onclick="sendChat()">➤</button>
      </div>
    </div>`;
  });
  App.after["chat"] = () => { const b = $("#chatBody"); if (b) b.scrollTop = b.scrollHeight; };
}

async function sendChat() {
  const input = $("#chatInput");
  const body = (input.value || "").trim();
  if (!body) return;
  input.value = "";
  try {
    await POST(`/api/chats/${App.currentChat}/messages`, { body });
    App.render();
  } catch (e) { toast(e.message); }
}
function chatPlus() {
  const o = overlay(`<div class="btn-row" style="gap:10px">
    <button class="btn" onclick="closeOverlays();toast('앨범에서 사진을 선택합니다.')">🖼 앨범</button>
    <button class="btn" onclick="closeOverlays();toast('카메라를 실행합니다.')">📷 카메라</button>
    <button class="btn primary" onclick="closeOverlays();App.go('bookingnew')">🚕 동행예약</button></div>`);
}
async function deleteChats() {
  const ids = $$(".chat-pick:checked").map(i => Number(i.value));
  if (!ids.length) return toast("삭제할 채팅을 선택해주세요.");
  if (!(await confirmBox("채팅 삭제", `${ids.length}개의 채팅방을 삭제하시겠습니까?`, "삭제", true))) return;
  try { await POST("/api/chats/delete", { ids }); toast("삭제되었습니다."); App.go("chats"); } catch (e) { toast(e.message); }
}

/* ---------------- shared: community ---------------- */
function communityScreens() {
  const CATS = ["3차병원(상급종합병원)", "2차병원(종합병원)", "1차병원"];
  App.community = { cat: "", sub: "", q: "" };

  App.def("community", async () => {
    const st = App.community;
    const qs = new URLSearchParams({ category: st.cat, sub: st.sub, q: st.q });
    const r = await GET("/api/posts?" + qs);
    const cats = r.categories || CATS;
    return `<div class="screen">
      ${topbar("커뮤니티", { back: true, right: `<button class="icon" onclick="App.go('communitysearch')">🔍</button>` })}
      <div class="pad" style="padding-bottom:6px">
        <div class="row between">
          <button class="pill on" onclick="App.go('category')">${esc(st.sub || st.cat || "전체 카테고리")} ▾</button>
          <span class="tiny muted">${r.posts.length}개의 글</span>
        </div>
        <div class="chips mt12">
          <button class="pill ${!st.cat ? "on" : ""}" onclick="App.community.cat='';App.community.sub='';App.render()">전체</button>
          ${cats.map(c => `<button class="pill ${st.cat === c ? "on" : ""}" onclick="App.community.cat=${JSON.stringify(c)};App.community.sub='';App.render()">${esc(c.replace(/\(.*\)/, ""))}</button>`).join("")}
        </div>
      </div>
      <div class="scroll" style="padding-top:8px">
        ${r.posts.length ? r.posts.map(p => `<div class="card mb12" onclick="App.go('post/${p.id}')">
          <div class="row between"><span class="badge gray">${esc(p.sub_category || p.category)}</span><span class="tiny muted">${esc((p.created_at || "").slice(5, 16).replace("-", "/"))}</span></div>
          <p class="mt12 pre" style="margin:0;line-height:1.55">${esc(p.body)}</p>
          <div class="row between mt12"><span class="tiny muted">${esc(p.author_name)} · 조회 ${p.views}</span>
            <span class="row small" style="gap:12px"><span>👍 ${p.likes}</span><span>💬 ${p.comment_count}</span></span></div>
        </div>`).join("") : `<div class="empty"><span class="ic">📝</span>아직 게시글이 없습니다. 첫 글을 남겨보세요.</div>`}
      </div>
      <button class="btn primary" style="position:absolute;right:18px;bottom:84px;width:56px;height:56px;border-radius:50%;font-size:22px;padding:0;z-index:16" onclick="writeFab()">✏️</button>
      ${tabbar("community")}
    </div>`;
  });

  App.def("category", async () => {
    const r = await GET("/api/community/categories");
    const st = App.community;
    return `<div class="screen">
      ${topbar("카테고리", { back: true })}
      <div class="scroll">
        ${r.categories.map(c => `<div class="mb16">
          <div class="h3 mb8">${esc(c.name)}</div>
          <div class="col" style="gap:6px">
            <button class="btn ${!st.sub && st.cat === c.name ? "line" : ""}" style="justify-content:flex-start" onclick="App.community.cat=${JSON.stringify(c.name)};App.community.sub='';App.go('community')">전체 보기</button>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
              ${c.subs.map(s => `<button class="btn sm" onclick="App.community.cat=${JSON.stringify(c.name)};App.community.sub=${JSON.stringify(s)};App.go('community')">${esc(s)}</button>`).join("")}
            </div>
          </div></div>`).join("")}
        <button class="btn block" onclick="App.community={cat:'',sub:'',q:''};App.go('community')">전체 카테고리 보기</button>
      </div>
    </div>`;
  });

  App.def("communitysearch", async () => {
    const st = App.community;
    return `<div class="screen">
      <div class="searchbar" style="border-bottom:1px solid var(--line)">
        <button class="icon" style="border:0;background:none;font-size:20px" onclick="App.go('community')">‹</button>
        <input id="sq" placeholder="검색어를 입력하세요" value="${esc(st.q)}" onkeydown="if(event.key==='Enter'){App.community.q=this.value;App.go('community')}">
        <button class="btn xs primary" onclick="App.community.q=$('#sq').value;App.go('community')">검색</button>
      </div>
      <div class="scroll">
        <div class="section-title">최근 검색어 <button class="tiny muted" onclick="clearSearches()">전체 삭제</button></div>
        <div id="recent" class="chips mt8"></div>
        <div class="section-title">인기 검색어</div>
        ${["#입원", "#간병인", "#강남병원", "#보호자", "#요양보호사"].map(k => `<div class="list-item" onclick="App.community.q='${k.slice(1)}';App.go('community')"><span class="grow">${k}</span><span class="muted">›</span></div>`).join("")}
      </div>
    </div>`;
  });
  App.after["communitysearch"] = async () => {
    try {
      const r = await GET("/api/searches");
      $("#recent").innerHTML = r.keywords.length ? r.keywords.map(k => `<button class="pill">${esc(k)} <span onclick="event.stopPropagation();removeSearch('${esc(k)}')" style="color:#B0B0B8">✕</span></button>`).join("") : '<span class="tiny muted">최근 검색어가 없습니다.</span>';
      $$("#recent .pill").forEach(b => b.onclick = () => { App.community.q = b.textContent.trim().replace("✕", "").trim(); App.go("community"); });
    } catch (e) { /* ignore */ }
  };

  App.def("post", async ([pid]) => {
    const r = await GET(`/api/posts/${pid}`);
    if (!r.post) return `<div class="screen">${topbar("게시글", { back: true })}<div class="empty"><span class="ic">🚫</span>${esc(r.message || "삭제된 게시물입니다.")}</div></div>`;
    const p = r.post;
    const roots = r.comments.filter(c => !c.parent_id);
    const replies = (id) => r.comments.filter(c => c.parent_id === id);
    const cHtml = (c, depth = 0) => `<div style="margin-left:${depth * 26}px" class="mt12">
        <div class="row between"><b class="small">익명${c.user_id}</b><span class="tiny muted">${dtLabel(c.created_at)}</span></div>
        <div class="small pre mt8">${esc(c.body)}</div>
        <div class="row tiny muted mt8" style="gap:12px"><span>👍 ${c.likes}</span><span onclick="replyTo(${c.id})" style="cursor:pointer">↳ 답글쓰기</span>${c.user_id === App.me.id ? `<span onclick="deleteComment(${c.id})" style="cursor:pointer">삭제</span>` : ""}</div>
      </div>${replies(c.id).map(x => cHtml(x, depth + 1)).join("")}`;
    App.replyParent = null;
    return `<div class="screen">
      ${topbar("게시글", { back: true, right: `<button class="icon" onclick="reportTarget('post',${p.id})">🚨</button>` })}
      <div class="scroll" style="padding-bottom:80px">
        <div class="row between"><span class="badge gray">${esc(p.sub_category || p.category)}</span><span class="tiny muted">${esc((p.created_at || "").slice(0, 16))}</span></div>
        <div class="row mt12" style="gap:8px"><div class="avatar sm">익</div><b>${esc(p.author_name)}</b></div>
        <p class="mt16 pre" style="line-height:1.62;margin:0">${esc(p.body)}</p>
        <div class="row mt16" style="gap:8px">
          <button class="pill" onclick="vote(${p.id},'like')">👍 추천 ${p.likes}</button>
          <button class="pill" onclick="vote(${p.id},'dislike')">👎 반대 ${p.dislikes}</button>
          <button class="pill" onclick="reportTarget('post',${p.id})">🚨 신고</button>
        </div>
        <hr class="hr">
        <div class="h3">댓글 ${r.comment_count}</div>
        ${roots.length ? roots.map(c => cHtml(c)).join("") : '<div class="muted small mt12">첫 댓글을 남겨보세요.</div>'}
      </div>
      <div class="chat-input" style="position:sticky;bottom:0">
        <input id="commentInput" placeholder="댓글 입력.." onkeydown="if(event.key==='Enter')addComment(${p.id})">
        <button onclick="addComment(${p.id})">➤</button>
      </div>
    </div>`;
  });

  App.def("postwrite", async () => {
    const st = App.community;
    const r = await GET("/api/community/categories");
    return `<div class="screen">
      ${topbar("글쓰기", { back: true, right: `<button class="btn xs primary" onclick="submitPost()">등록</button>` })}
      <div class="scroll">
        <select class="input mb12" id="wcat">${r.categories.map(c => `<option ${st.cat === c.name ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
        <select class="input mb12" id="wsub"><option value="">세부 카테고리 선택</option>${(r.categories.find(c => c.name === (st.cat || r.categories[0].name))?.subs || []).map(s => `<option ${st.sub === s ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
        <textarea class="input" id="wbody" style="min-height:220px" placeholder="안녕하세요 저는 ...">${esc(App.draftPost || "")}</textarea>
        <div class="row mt12" style="gap:8px">
          <button class="btn sm" onclick="toast('사진 첨부 (데모)')">📷 사진 추가</button>
          <span class="tiny muted">익명으로 등록됩니다.</span>
        </div>
      </div>
    </div>`;
  });

  App.def("search", async () => {
    const r = await GET("/api/searches");
    return `<div class="screen">
      <div class="searchbar"><button class="icon" style="border:0;background:none;font-size:20px" onclick="history.back()">‹</button>
        <input id="kw" placeholder="병원명, 키워드 검색"><button class="btn xs primary" onclick="App.community.q=$('#kw').value;App.go('community')">검색</button></div>
      <div class="scroll"><div class="section-title">최근 검색어</div>
        <div class="chips">${r.keywords.map(k => `<button class="pill" onclick="App.community.q='${esc(k)}';App.go('community')">${esc(k)}</button>`).join("") || '<span class="tiny muted">없음</span>'}</div>
      </div></div>`;
  });
}

async function vote(pid, kind) {
  try { const r = await POST(`/api/posts/${pid}/vote`, { kind }); toast(kind === "like" ? "추천했습니다." : "반대했습니다."); App.render(); } catch (e) { toast(e.message); }
}
function replyTo(cid) {
  App.replyParent = cid;
  const i = $("#commentInput"); if (i) { i.placeholder = "답글을 입력하세요"; i.focus(); }
}
async function addComment(pid) {
  const i = $("#commentInput"); const body = (i.value || "").trim(); if (!body) return;
  try { await POST(`/api/posts/${pid}/comments`, { body, parent_id: App.replyParent }); App.replyParent = null; App.render(); } catch (e) { toast(e.message); }
}
async function deleteComment(cid) {
  if (!(await confirmBox("댓글 삭제", "댓글을 삭제하시겠습니까?", "삭제", true))) return;
  try { await DEL(`/api/comments/${cid}`); App.render(); } catch (e) { toast(e.message); }
}
function writeFab() {
  overlay(`<div class="h3 mb12">무엇을 하시겠어요?</div>
    <div class="btn-row"><button class="btn" onclick="closeOverlays();App.go('postwrite')">✏️ 글쓰기</button>
    <button class="btn primary" onclick="closeOverlays();App.go('chats')">💬 대화방</button></div>`, "center");
}
function reportTarget(type, id) {
  App.report = { type, id };
  const reasons = ["원색적 비방, 욕설, 명예훼손이 포함", "개인정보 포함 또는 유출 위험이 포함", "광고 및 도배성 게시글", "기타"];
  overlay(`<div class="h3">신고하기</div><p class="muted small mt8">신고하신 내용으로 담당자에게 접수됩니다.</p>
    <div class="mt12">${reasons.map((r, i) => `<label class="check"><input type="radio" name="rr" value="${esc(r)}" ${i === 0 ? "checked" : ""}>${esc(r)}</label>`).join("")}</div>
    <input class="input mt8" id="rDetail" placeholder="기타 사유를 입력하세요 (선택)">
    <div class="btn-row mt16"><button class="btn" onclick="closeOverlays()">취소</button><button class="btn primary" onclick="submitReport()">신고</button></div>`);
}
async function submitReport() {
  const sel = document.querySelector("input[name=rr]:checked");
  const detail = $("#rDetail").value.trim();
  try {
    await POST("/api/reports", { target_type: App.report.type, target_id: App.report.id, reason: sel ? sel.value : "기타", detail });
    closeOverlays(); toast("신고가 접수되었습니다.");
  } catch (e) { toast(e.message); }
}
async function removeSearch(k) {
  try { await api("DELETE", "/api/searches?keyword=" + encodeURIComponent(k)); App.after["communitysearch"](); } catch (e) { toast(e.message); }
}
function clearSearches() { DEL("/api/searches").then(() => App.after["communitysearch"]()).catch(e => toast(e.message)); }
async function submitPost() {
  try {
    const body = { category: $("#wcat").value, sub_category: $("#wsub").value, body: $("#wbody").value.trim() };
    if (!body.body) return toast("내용을 입력해주세요.");
    const r = await POST("/api/posts", body);
    App.draftPost = ""; App.community = { cat: body.category, sub: "", q: "" };
    toast("등록되었습니다."); App.go(`post/${r.post.id}`);
  } catch (e) { toast(e.message); }
}

/* ---------------- shared: 고객센터 / 약관 ---------------- */
function supportScreens() {
  App.def("support", async () => `<div class="screen">
    ${topbar("고객센터", { back: true })}
    <div class="scroll">
      <div class="card brand">
        <div class="h3">${App.portal === "manager" ? "매니저 운영팀에 문의" : "보호자 운영팀에 문의"}</div>
        <p class="small muted mt8" style="margin:0">문의량이 많을 시 답변이 지연될 수 있습니다. 답변은 평일 9:30 ~ 17:00에 등록됩니다.</p>
        ${App.portal === "manager"
          ? `<button class="btn primary block mt16" onclick="toast('매니저 운영팀 1588-1234 로 연결합니다.')">1:1 문의하기</button>`
          : `<button class="btn primary block mt16" onclick="openSupportChat()">1:1 문의하기</button>`}
      </div>
      <div class="list mt16">
        <div class="list-item" onclick="App.go('notices')"><span class="icon-round">📢</span><span class="grow">공지사항</span><span class="muted">›</span></div>
        <div class="list-item" onclick="App.go('faq')"><span class="icon-round gray">❓</span><span class="grow">자주 묻는 질문</span><span class="muted">›</span></div>
        <div class="list-item" onclick="toast('대표번호 1588-1234 로 연결합니다.')"><span class="icon-round gray">📞</span><span class="grow">전화 문의 (1588-1234)</span><span class="muted">›</span></div>
      </div>
    </div></div>`);

  App.def("notices", async () => {
    const sort = App.noticeSort || "desc";
    const r = await GET("/api/notices?sort=" + sort);
    return `<div class="screen">
      ${topbar("공지사항", { back: true, right: `<button class="icon" onclick="App.noticeSort='${sort === "desc" ? "asc" : "desc"}';App.render()">${sort === "desc" ? "최신순" : "오래된순"}</button>` })}
      <div class="scroll">${r.notices.map(n => `<div class="list-item" onclick="App.go('notice/${n.id}')">
        <div class="grow"><div class="bold">${esc(n.title)}</div><div class="tiny muted mt8">${esc((n.created_at || "").slice(0, 10))} · 조회 ${n.views}</div></div><span class="muted">›</span></div>`).join("")}</div>
    </div>`;
  });

  App.def("notice", async ([nid]) => {
    const r = await GET(`/api/notices/${nid}`);
    const n = r.notice;
    return `<div class="screen">${topbar("공지사항", { back: true })}
      <div class="scroll">
        <div class="h2">${esc(n.title)}</div><div class="tiny muted mt8">${esc((n.created_at || "").slice(0, 10))}</div>
        <hr class="hr"><div class="pre" style="line-height:1.7">${esc(n.body)}</div>
        ${n.attachment ? `<div class="card soft mt16">📎 ${esc(n.attachment)}</div>` : `<div class="card soft mt16">📎 공지사항 파일첨부.jpg</div>`}
        <button class="btn block mt16" onclick="App.go('notices')">목록으로</button>
      </div></div>`;
  });

  App.def("faq", async () => {
    const q = App.faqQ || "";
    const r = await GET("/api/faqs?q=" + encodeURIComponent(q));
    return `<div class="screen">${topbar("자주묻는질문", { back: true })}
      <div class="searchbar"><input placeholder="궁금한 내용을 검색해보세요" value="${esc(q)}" oninput="App.faqQ=this.value" onkeydown="if(event.key==='Enter')App.render()"><button class="btn xs primary" onclick="App.render()">검색</button></div>
      <div class="scroll">
        ${r.faqs.map((f, i) => `<div class="card mb12">
          <div class="row between" style="cursor:pointer" onclick="this.nextElementSibling.classList.toggle('hide');this.querySelector('.ar').textContent=this.nextElementSibling.classList.contains('hide')?'＋':'－'">
            <b class="small">Q. ${esc(f.question)}</b><span class="ar">＋</span></div>
          <div class="pre small muted mt12 hide" style="border-top:1px solid var(--line);padding-top:12px">${esc(f.answer)}</div>
        </div>`).join("") || '<div class="empty">검색 결과가 없습니다.</div>'}
      </div></div>`;
  });

  App.def("terms", async () => {
    const r = await GET("/api/terms");
    return `<div class="screen">${topbar("약관 및 정책", { back: true })}
      <div class="scroll">${r.terms.map(t => `<div class="list-item" onclick="App.go('term/${t.id}')"><span class="grow">${esc(t.title)}</span><span class="muted">›</span></div>`).join("")}</div></div>`;
  });

  App.def("term", async ([tid]) => {
    const r = await GET(`/api/terms/${tid}`);
    const t = r.term;
    return `<div class="screen">${topbar(t.title, { back: true })}
      <div class="scroll"><div class="tiny muted">${esc(t.type)} · v${esc(t.version)} · ${esc((t.created_at || "").slice(0, 10))}</div>
        <div class="pre mt16" style="line-height:1.75">${esc(t.body)}</div></div></div>`;
  });
}
window.openChat = async (otherId, bid) => {
  try {
    const payload = App.portal === "manager" ? { guardian_id: otherId, booking_id: bid } : { manager_id: otherId, booking_id: bid };
    const r = await POST("/api/chats/open", payload);
    App.go(`chat/${r.chat_id}`);
  } catch (e) { toast(e.message); }
};
window.logout = async () => {
  if (!(await confirmBox("로그아웃", "로그아웃하시겠습니까?", "로그아웃"))) return;
  await POST("/api/auth/logout"); App.me = null; App.go("login");
};
async function openSupportChat() {
  try { const r = await POST("/api/support/chat"); App.go(`chat/${r.chat_id}`); } catch (e) { toast(e.message); }
}

/* ---------------- shared: 계정관리 ---------------- */
function accountScreens() {
  App.def("account", async () => {
    const me = App.me;
    const sns = App.sns || { google: false, kakao: true, naver: false };
    return `<div class="screen">${topbar("계정관리", { back: true })}
      <div class="scroll">
        <div class="field"><label>이름</label><input class="input" id="acName" value="${esc(me.name)}"></div>
        <div class="field"><label>휴대폰번호</label><div class="input-row"><input class="input" id="acPhone" value="${esc(me.phone)}" disabled><button class="btn" onclick="toast('휴대폰번호 변경은 본인인증 후 가능합니다.')">변경</button></div></div>
        <div class="field"><label>비밀번호</label><div class="input-row"><input class="input" value="••••••" disabled><button class="btn" onclick="App.go('resetpw')">변경</button></div></div>
        <div class="field"><label>이메일</label><input class="input" id="acEmail" value="${esc(me.email || "")}" placeholder="이메일 입력"></div>
        <hr class="hr">
        <div class="h3 mb8">SNS 로그인 연결</div>
        ${[["google", "구글 로그인"], ["kakao", "카카오 로그인"], ["naver", "네이버 로그인"]].map(([k, l]) => `
          <div class="row between" style="padding:12px 0;border-bottom:1px solid var(--line)">
            <span>${l}</span><button class="btn xs ${sns[k] ? "ghost" : "line"}" onclick="toggleSns('${k}')">${sns[k] ? "해제" : "연결"}</button></div>`).join("")}
        <button class="btn primary block mt24" onclick="saveAccount()">저장</button>
        <button class="btn danger block mt12" onclick="withdraw()">서비스 해지하기</button>
        <p class="tiny muted center mt16">탈퇴 시 예약·결제·커뮤니티 기록이 모두 삭제됩니다.</p>
      </div></div>`;
  });
}
async function toggleSns(k) {
  App.sns = App.sns || { google: false, kakao: true, naver: false };
  App.sns[k] = !App.sns[k];
  try { await POST("/api/me/sns", { provider: k, connect: App.sns[k] }); App.render(); } catch (e) { toast(e.message); }
}
async function saveAccount() {
  try {
    const d = { name: $("#acName").value.trim(), email: $("#acEmail").value.trim() };
    await PATCH("/api/me", d); await App.loadMe(true); toast("저장되었습니다.");
  } catch (e) { toast(e.message); }
}
async function withdraw() {
  if (!(await confirmBox("서비스 해지", "정말로 탈퇴하시겠습니까? 진행 중인 예약이 있으면 먼저 취소해주세요.", "해지하기", true))) return;
  try { await POST("/api/me/deactivate"); App.me = null; location.href = "/"; } catch (e) { toast(e.message); }
}

/* ---------------- shared: auth screens ---------------- */
function authScreens() {
  const isMgr = () => App.portal === "manager";
  App.def("login", async () => {
    App.verify = null;
    return `<div class="screen" style="background:linear-gradient(180deg,#fff, var(--brand-tint))">
      <div class="scroll no-nav" style="display:flex;flex-direction:column;justify-content:center;padding-bottom:24px">
        <div class="center mb24"><div class="mark" style="font-size:34px;font-weight:900;color:var(--brand);letter-spacing:-1.5px">protector</div>
          <div class="muted small mt8">${isMgr() ? "병원동행 매니저 · 간병인 매칭" : "병원동행 매니저, 간병인 매칭 서비스"}</div></div>
        <div class="card" style="padding:20px">
          <div class="field"><label>휴대폰번호</label><input class="input" id="lgPhone" inputmode="numeric" placeholder="010-0000-0000" oninput="fmtPhone(this)"></div>
          <div class="field"><label>비밀번호</label><input class="input" id="lgPw" type="password" placeholder="비밀번호 입력" onkeydown="if(event.key==='Enter')doLogin()"></div>
          <div class="row between"><label class="check" style="padding:4px 0"><input type="checkbox" id="lgKeep"> 로그인 상태 유지</label>
            <button class="tiny muted" style="border:0;background:none" onclick="App.go('findpw')">비밀번호를 잊어버리셨나요?</button></div>
          <button class="btn primary block mt16" id="lgBtn" onclick="doLogin()">로그인</button>
          <div class="center mt16"><span class="tiny muted">아직 계정이 없으신가요?</span> <a class="tiny bold pink" href="#/signup">회원가입</a></div>
        </div>
        <div class="center mt16"><span class="tiny muted">간편 로그인</span></div>
        <div class="col mt8" style="gap:8px">
          <button class="btn" onclick="quickLogin('naver')" style="background:#03C75A;color:#fff;border:0">네이버로 1초 로그인/회원가입 <span class="demo-badge">체험용</span></button>
          <button class="btn" onclick="quickLogin('kakao')" style="background:#FEE500;color:#3C1E1E;border:0">카카오로 1초 로그인/회원가입 <span class="demo-badge">체험용</span></button>
          <button class="btn" onclick="quickLogin('google')" style="background:#fff;border:1px solid #DADCE0">구글로 1초 로그인/회원가입 <span class="demo-badge">체험용</span></button>
        </div>
        <div class="card soft mt16"><div class="small muted"><span class="demo-badge">체험용</span> 데모 계정 · ${isMgr() ? "매니저 010-2222-3333" : "보호자 010-1234-1234"} / 비밀번호 1234<br>모의 본인인증·모의 결제만 동작합니다.</div></div>
      </div></div>`;
  });

  App.def("findpw", async () => `<div class="screen">
    ${topbar("비밀번호 찾기", { back: true })}
    <div class="scroll">
      <div class="h2">가입한 휴대폰번호로<br>인증번호를 보내드려요.</div>
      <div class="field mt16"><label>휴대폰번호</label><div class="input-row"><input class="input" id="fpPhone" placeholder="010-0000-0000" oninput="fmtPhone(this)"><button class="btn" id="fpSend" onclick="sendCode()">인증요청</button></div></div>
      <div id="codeArea" class="hide">
        <div class="field"><label>인증번호</label><div class="input-row"><input class="input" id="fpCode" inputmode="numeric" placeholder="6자리"><span class="btn" id="timer" style="pointer-events:none;min-width:84px">03:00</span></div>
          <div class="hint">데모 인증번호는 123456 입니다.</div></div>
        <button class="btn primary block" onclick="verifyCode()">인증하기</button>
      </div>
    </div></div>`);

  App.def("resetpw", async () => `<div class="screen">
    ${topbar("비밀번호 재설정", { back: true })}
    <div class="scroll">
      <div class="field"><label>새 비밀번호</label><input class="input" id="np1" type="password" placeholder="영문+숫자 6~14자"></div>
      <div class="field"><label>새 비밀번호 확인</label><input class="input" id="np2" type="password" placeholder="비밀번호 확인"><div class="hint" id="npHint"></div></div>
      <button class="btn primary block mt16" onclick="resetPw()">변경하기</button>
    </div></div>`);

  App.def("signupterms", async () => `<div class="screen">
    ${topbar("약관동의", { back: true })}
    <div class="scroll">
      <div class="h2">${isMgr() ? "매니저" : "보호자"}이용이 처음입니다.<br>약관내용에 동의해주세요.</div>
      <label class="agree-all check mt16"><input type="checkbox" id="agreeAll" onchange="toggleAll(this.checked)"><b>약관 전체동의</b></label>
      <div class="section-title">필수 약관 전체동의</div>
      ${[["t1", "[필수] 이용약관 동의"], ["t2", "[필수] 개인정보처리이용동의"], ["t3", "[필수] 제3자개인정보제공동의"]].map(([k, l]) => `<label class="check"><input type="checkbox" class="req" id="${k}">${l}</label>`).join("")}
      <div class="section-title">선택 약관 전체동의</div>
      <label class="check"><input type="checkbox" id="t4">[선택] 마케팅정보수신동의</label>
      <label class="check"><input type="checkbox" id="t5">이벤트/푸시 알림 설정</label>
      <button class="btn primary block mt24" onclick="agreeNext()">동의하기</button>
    </div></div>`);

  App.def("verify", async () => `<div class="screen">
    ${topbar("본인인증", { back: true })}
    <div class="scroll">
      <div class="h2">원활한 서비스 이용을 위해<br>본인인증이 필요합니다.</div>
      <div class="demo-note">${demoBadge()} 모의 본인인증입니다. 실제 SMS 인증번호는 발송되지 않습니다.</div>
      <div class="col mt24" style="gap:10px">
        <label class="card row" style="cursor:pointer"><input type="radio" name="vm" value="phone" checked onchange="App.vmethod='phone'"><div><b>휴대폰번호 인증</b><div class="tiny muted">PASS 앱으로 간편 인증 (체험용 모의 인증)</div></div></label>
        <label class="card row" style="cursor:pointer"><input type="radio" name="vm" value="call" onchange="App.vmethod='call';document.getElementById('callField').classList.remove('hide')"><div><b>전화번호 인증</b><div class="tiny muted">전화번호 인증의 경우, 관리자 승인이 필요합니다.</div></div></label>
      </div>
      <div id="callField" class="field mt16 hide"><label>전화번호</label><input class="input" id="vphone" placeholder="010-0000-0000" oninput="fmtPhone(this)"></div>
      <div class="field mt16"><label>휴대폰번호</label><input class="input" id="vphone2" placeholder="010-0000-0000" value="${esc(App.verify?.phone || "")}" oninput="fmtPhone(this)"></div>
      <button class="btn primary block mt24" onclick="doVerify()">체험용 모의 인증하기</button>
      <p class="tiny muted mt16">인증 정보는 본인 확인 목적으로만 사용됩니다.</p>
    </div></div>`);

  App.def("signup", async () => {
    const type = App.signType || "self";
    return `<div class="screen">
      ${topbar("회원가입", { back: true })}
      <div class="scroll">
        <div class="h3 mb8">가입 유형</div>
        <div class="seg">${[["self", "본인(환자)"], ["guardian", "보호자"], ["center", "센터"]].map(([k, l]) => `<button class="${type === k ? "on" : ""}" onclick="App.signType='${k}';App.render()">${l}</button>`).join("")}</div>
        <div class="field mt16"><label>이름</label><input class="input" id="suName" value="${esc(App.verify?.name || "")}" placeholder="이름 입력"></div>
        <div class="field"><label>휴대폰번호</label><input class="input" id="suPhone" value="${esc(App.verify?.phone || "")}" placeholder="010-1234-1234" oninput="fmtPhone(this)"></div>
        <div class="field"><label>비밀번호 *</label><input class="input" id="suPw" type="password" placeholder="영문+숫자 6~14자"><div class="hint">6~14자 입력 (대문자 사용불가)</div></div>
        <div class="field"><label>비밀번호 확인 *</label><input class="input" id="suPw2" type="password" placeholder="비밀번호 확인 입력"></div>
        ${type !== "self" ? `<div class="field"><label>보호자 이름</label><input class="input" id="suGname" placeholder="보호자 이름"></div>
          <div class="field"><label>보호자 연락처</label><input class="input" id="suGphone" placeholder="연락처 입력" oninput="fmtPhone(this)"><div class="hint">초대코드와 앱 링크를 보내드립니다.</div></div>` : ""}
        ${type === "center" ? `<div class="field"><label>센터명</label><input class="input" id="suCenter" placeholder="센터명 입력"></div>` : ""}
        <button class="btn primary block mt16" onclick="doSignup()">다음</button>
      </div></div>`;
  });

  App.def("signupdone", async () => `<div class="screen">
    <div class="scroll no-nav" style="display:flex;flex-direction:column;justify-content:center;text-align:center">
      <div style="font-size:56px">✅</div>
      <div class="h2 mt16">회원가입이 완료되었습니다.</div>
      <p class="muted mt8">${isMgr() ? "관리자 승인 후 서비스를 이용하실 수 있습니다." : "이제 병원동행을 예약할 수 있어요."}</p>
      <button class="btn primary block mt24" onclick="App.go('main')">시작하기</button>
    </div></div>`);

  App.def("profile", async () => {
    const p = App.signupProfile || { careers: [{}], educations: [{}] };
    return `<div class="screen">${topbar("매니저 프로필", { back: true })}
      <div class="scroll">
        <div class="center"><div class="avatar lg" style="margin:0 auto">${initials(App.me?.name || "M")}</div>
          <button class="btn xs mt8" onclick="toast('프로필 사진을 업로드합니다.')">프로필 사진 수정</button></div>
        <div class="field mt16"><label>매니저 활동명</label><input class="input" id="pfAct" value="${esc(App.me?.name ? App.me.name + " 매니저" : "")}" placeholder="활동명 입력"></div>
        <div class="field"><label>경력 타이틀</label><input class="input" id="pfTitle" placeholder="ex. 회사명, 직함"></div>
        <div class="field"><label>한 줄 소개 (0/80자)</label><textarea class="input" id="pfIntro" style="min-height:80px" placeholder="자신에 대한 소개 입력"></textarea></div>
        <div class="section-title">경력 <button class="tiny pink" onclick="toast('경력 항목을 추가했습니다.')">+ 추가</button></div>
        <div class="card"><div class="field"><label>경력 타이틀</label><input class="input" id="crTitle" placeholder="경력 타이틀"></div>
          <div class="row" style="gap:8px"><select class="input" id="crS"><option>2023</option><option>2022</option><option>2021</option><option>2020</option></select>
          <select class="input" id="crE"><option>현재</option><option>2024</option><option>2023</option></select></div>
          <label class="check"><input type="checkbox" checked>현재 재직 중</label></div>
        <div class="section-title">학력</div>
        <div class="card"><div class="field"><label>학교명</label><input class="input" id="edSchool" placeholder="학교명 입력"></div>
          <div class="field"><label>전공명</label><input class="input" id="edMajor" placeholder="전공명 입력"></div>
          <label class="check"><input type="checkbox">현재 재학 중</label></div>
        <div class="section-title">자격증 및 기타 서류 등록</div>
        <div class="card"><button class="btn block" onclick="toast('증빙자료를 첨부합니다.')">📎 증빙자료 첨부</button>
          <div class="hint">요양보호사·간병인 자격증, 경력 증명서 등을 첨부해주세요.</div></div>
        <button class="btn primary block mt24" id="pfDone" onclick="finishManagerSignup()">회원가입</button>
      </div></div>`;
  });
}

function fmtPhone(input) {
  const d = input.value.replace(/\D/g, "").slice(0, 11);
  let v = d;
  if (d.length > 3) v = d.slice(0, 3) + "-" + d.slice(3, d.length > 7 ? 7 : d.length) + (d.length > 7 ? "-" + d.slice(7) : "");
  input.value = v;
}
async function doLogin() {
  const phone = $("#lgPhone").value, pw = $("#lgPw").value;
  if (!phone || !pw) return toast("휴대폰번호와 비밀번호를 입력해주세요.");
  try {
    const r = await POST("/api/auth/login", { portal: App.portal, phone, password: pw, remember: $("#lgKeep")?.checked });
    App.me = r.user; location.href = r.redirect;
  } catch (e) { toast(e.message); }
}
async function quickLogin(provider) {
  toast(provider.toUpperCase() + " 간편 로그인 (데모 계정으로 로그인합니다)");
  const phone = App.portal === "manager" ? "010-2222-3333" : "010-1234-1234";
  try { const r = await POST("/api/auth/login", { portal: App.portal, phone, password: "1234" }); App.me = r.user; location.href = r.redirect; } catch (e) { toast(e.message); }
}
function toggleAll(v) { $$(".req, #t4, #t5").forEach(c => c.checked = v); }
function agreeNext() {
  if (!$$(".req").every(c => c.checked)) return toast("필수 약관에 동의해주세요.");
  App.marketing = $("#t4")?.checked; App.go("verify");
}
function doVerify() {
  const method = document.querySelector("input[name=vm]:checked").value;
  const phone = ($("#vphone2")?.value || $("#vphone")?.value || "").trim();
  if (!phone || phone.replace(/\D/g, "").length < 10) return toast("휴대폰번호를 입력해주세요.");
  POST("/api/auth/verify", { method, phone: phone || $("#suPhone")?.value || "" }).then(r => {
    App.verify = { phone: r.phone, method }; App.go("signup");
  }).catch(e => toast(e.message));
}
async function sendCode() {
  const phone = $("#fpPhone").value;
  try {
    await POST("/api/auth/find-password", { phone });
    $("#codeArea").classList.remove("hide");
    toast("인증번호를 발송했습니다. (데모: 123456)");
    let left = 180;
    clearInterval(App.timer);
    App.timer = setInterval(() => {
      left--; const t = $("#timer"); if (!t) return clearInterval(App.timer);
      t.textContent = `${pad(Math.floor(left / 60))}:${pad(left % 60)}`;
      if (left <= 0) { clearInterval(App.timer); t.textContent = "만료됨"; }
    }, 1000);
  } catch (e) { toast(e.message); }
}
function verifyCode() {
  App.resetPhone = $("#fpPhone").value; App.resetCode = $("#fpCode").value;
  if (App.resetCode !== "123456") return toast("인증번호가 올바르지 않습니다.");
  App.go("resetpw");
}
async function resetPw() {
  const p1 = $("#np1").value, p2 = $("#np2").value;
  if (p1 !== p2) return toast("비밀번호가 일치하지 않습니다.");
  try {
    await POST("/api/auth/reset-password", { phone: App.resetPhone, code: App.resetCode || "123456", password: p1 });
    toast("비밀번호가 변경되었습니다."); App.go("login");
  } catch (e) { toast(e.message); }
}
async function doSignup() {
  const d = {
    portal: App.portal, account_type: App.signType || "self",
    name: $("#suName").value.trim(), phone: $("#suPhone").value, password: $("#suPw").value,
    guardian_name: $("#suGname")?.value.trim(), guardian_phone: $("#suGphone")?.value,
    marketing: App.marketing, verify_method: App.verify?.method || "phone",
    required_terms: true,
  };
  if (d.password !== $("#suPw2").value) return toast("비밀번호가 일치하지 않습니다.");
  try {
    const r = await POST("/api/auth/signup", d);
    App.me = r.user;
    // 가입 응답의 세션 쿠키로 자동 로그인됐는지 서버에서 다시 확인
    const me = await App.loadMe(true);
    if (!me) return toast("가입은 됐지만 자동 로그인에 실패했어요. 로그인 화면에서 다시 로그인해주세요.");
    if (App.portal === "manager") { App.go("profile"); }
    else { App.go("cardreg"); }
  } catch (e) { toast(e.message); }
}
async function finishManagerSignup() {
  try {
    await PATCH("/api/manager/profile", {
      activity_name: $("#pfAct").value || "매니저",
      title: $("#pfTitle").value, intro: $("#pfIntro").value,
      careers: [{ title: $("#crTitle").value || "경력", start: $("#crS").value + "-01", end: null, current: true }],
      educations: [{ school: $("#edSchool").value, major: $("#edMajor").value, start: "2015-03", end: "2019-02" }],
    });
    await App.loadMe(true); App.go("signupdone");
  } catch (e) { toast(e.message); }
}

/* ================================================================
   v2 — SOS (긴급 호출 · 10초 유예 취소 · 전송 실패 재시도) + 위치 경고 유틸
   ================================================================ */
window.fmtAgo = (s) => {
  if (!s) return "수신 전";
  const d = new Date(String(s).replace(" ", "T"));
  if (isNaN(d)) return String(s);
  const sec = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
  if (sec < 60) return `${sec}초 전`;
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  return `${Math.floor(sec / 3600)}시간 전`;
};
window.locWarningHTML = (st) => {
  if (!st) return "";
  if (st.stale) {
    return `<div class="stale-banner ${st.level === "old" ? "old" : ""}" role="alert"><span>⚠️</span><span>${esc(st.warning || st.label || "위치 지연")}</span></div>`;
  }
  return "";
};
window.lastSeenHTML = (st) => {
  if (!st) return "";
  const at = st.updated_at || st.last_received_at;
  return `<div class="last-seen">📍 마지막 위치 수신: <b>${at ? esc(String(at).slice(0, 19)) : "수신 전"}</b>${at ? ` (${fmtAgo(at)})` : ""} · <span class="demo-inline">체험용 위치</span></div>`;
};

window.openSos = async () => {
  let bookingId = App.sosBookingId || null;
  let policy;
  try { policy = await GET("/api/sos/meta"); } catch (e) { return toast(e.message); }
  if (App.portal === "manager") {
    if (!bookingId) {
      try { const r = await GET("/api/manager/bookings?tab=active"); const it = (r.items || [])[0]; if (it) bookingId = it.id; } catch (e) { }
    }
    if (!bookingId) {
      overlay(`<div class="h3">🆘 긴급 SOS <span class="demo-badge">체험용</span></div>
        <p class="small muted mt12">담당 중인 예약이 있어야 SOS를 보낼 수 있습니다.</p>
        <button class="btn block mt16" onclick="closeOverlays()">닫기</button>`);
      return;
    }
  }
  if (App.portal === "guardian" && !bookingId) {
    try { const r = await GET("/api/main"); bookingId = (r.active || r.upcoming || {}).id || null; } catch (e) { }
  }
  const recHtml = (policy.recipients || []).map(r => `<div class="sos-recipient"><div><b>${esc(r.label)}</b><div class="tiny muted">${esc(r.desc)}</div></div><span class="demo-badge">체험용</span></div>`).join("");
  overlay(`<div class="h3">🆘 긴급 SOS <span class="demo-badge">체험용</span></div>
    <p class="small muted mt8">버튼을 누르면 아래 수신자에게 동시에 전송 기록이 남습니다. <b>10초 유예 시간</b> 동안 <b>오발송 취소</b>가 가능합니다.</p>
    <div class="card mt12" style="padding:10px 14px">${recHtml}</div>
    <div class="field mt12"><label>상황 메모 (선택)</label><input class="input" id="sosMsg" placeholder="예) 어머니가 쓰러지셨어요"></div>
    <button class="btn primary block mt16" style="background:#E03131;border-color:#E03131" onclick="sendSosNow(${bookingId || "null"})">SOS 발송</button>
    <button class="btn block mt8" onclick="closeOverlays()">닫기</button>
    <p class="tiny muted mt8">체험용: 119 등 외부 기관으로 실제 신고되지 않으며 어떤 문자도 실제 발송되지 않습니다.</p>`);
};

let sosTimer = null;
window.sendSosNow = async (bookingId) => {
  const msg = document.querySelector("#sosMsg")?.value || "";
  try {
    const r = await POST("/api/sos", { booking_id: bookingId, message: msg });
    closeOverlays();
    showSosStatus(r.sos);
  } catch (e) { toast(e.message); }
};
function showSosStatus(first) {
  if (sosTimer) { clearInterval(sosTimer); sosTimer = null; }
  let current = first;
  overlay(`<div id="sosLive"></div>`);
  const draw = (s) => {
    current = s;
    const cls = s.status;
    const left = s.can_cancel ? s.cancel_seconds_left : 0;
    const recips = (s.dispatches || []).map(d => `<div class="sos-recipient"><span>${esc(d.recipient_name || d.recipient_role)} <span class="tiny muted">${esc(d.channel || "")}${d.phone_masked ? " · " + esc(d.phone_masked) : ""}</span></span><span class="badge ${d.status === "acknowledged" ? "ok" : d.status === "failed" ? "danger" : d.status === "cancelled" ? "gray" : "warn"}">${esc(d.status_label || d.status)}</span></div>`).join("");
    const box = document.querySelector("#sosLive");
    if (!box) return;
    box.innerHTML = `
      <div class="sos-banner ${cls}">
        <div>${cls === "sending" ? `<div class="count">${left}</div><div class="tiny">초 남음</div>` : `<div style="font-size:28px">${cls === "acknowledged" ? "✅" : cls === "failed" ? "⚠️" : "↩️"}</div>`}</div>
        <div class="grow"><div style="font-size:19px">SOS 상태: ${esc(s.status_label)}</div>
          <div class="tiny" style="font-weight:600">${cls === "sending" ? "수신자에게 전송 중입니다. 오발송이면 10초 안에 취소하세요." : cls === "failed" ? esc(s.fail_reason || "전송에 실패했습니다. 재시도해주세요.") : cls === "acknowledged" ? `수신자가 확인했습니다.${s.ack_at ? " (" + esc(String(s.ack_at).slice(11, 19)) + ")" : ""}` : "오발송으로 취소되었습니다."}</div>
        </div>
      </div>
      <div class="card" style="padding:10px 14px">${recips || '<div class="muted small">수신자 정보 없음</div>'}</div>
      <div class="demo-note">체험용 SOS — 실제 119 신고·문자 발송은 이루어지지 않으며 수신자 앱 알림과 기록만 저장됩니다.</div>
      ${s.can_cancel ? `<button class="btn primary block mt12" style="background:#1D1D22;border-color:#1D1D22" onclick="cancelSosNow(${s.id})">오발송 취소 (${left}초)</button>` : ""}
      ${s.status === "failed" ? `<button class="btn primary block mt12" onclick="retrySosNow(${s.id})">전송 재시도 (${s.retry_count || 0}회 시도)</button>` : ""}
      <button class="btn block mt8" onclick="closeSosStatus()">닫기</button>`;
  };
  window.refreshSos = async (id) => { try { const r = await GET(`/api/sos/${id}`); draw(r.sos); } catch (e) { } };
  draw(first);
  sosTimer = setInterval(async () => {
    if (!document.querySelector("#sosLive")) { clearInterval(sosTimer); sosTimer = null; return; }
    try {
      const r = await GET(`/api/sos/${current.id}`);
      draw(r.sos);
      if (r.sos.status === "acknowledged" || r.sos.status === "cancelled" || (!r.sos.can_cancel && r.sos.status !== "sending")) { clearInterval(sosTimer); sosTimer = null; }
    } catch (e) { }
  }, 1000);
}
window.cancelSosNow = async (id) => { try { const r = await POST(`/api/sos/${id}/cancel`, {}); toast("오발송으로 취소되었습니다."); if (window.refreshSos) window.refreshSos(id); } catch (e) { toast(e.message); if (window.refreshSos) window.refreshSos(id); } };
window.retrySosNow = async (id) => { try { const r = await POST(`/api/sos/${id}/retry`, {}); toast(r.resent ? "SOS가 재전송되었습니다." : "아직 통신 장애가 계속됩니다. 다시 시도해주세요."); if (window.refreshSos) window.refreshSos(id); } catch (e) { toast(e.message); } };
window.closeSosStatus = () => { if (sosTimer) { clearInterval(sosTimer); sosTimer = null; } closeOverlays(); };
window.ackSos = async (id) => { try { await POST(`/api/sos/${id}/ack`, {}); toast("수신 확인 처리되었습니다."); if (window.refreshSos) window.refreshSos(id); } catch (e) { toast(e.message); } };

/* boot the shared pieces */
chatScreens();
communityScreens();
supportScreens();
accountScreens();
authScreens();

/* 큰 글씨 모드 토글 */
(function(){
  try { if (localStorage.getItem("protector_large_text")==="1") document.body.classList.add("large-text"); } catch(e){}
  const b=document.createElement("button"); b.id="largeTextToggle"; b.type="button"; b.textContent="큰 글씨";
  b.setAttribute("aria-label","큰 글씨 모드 켜기/끄기");
  b.onclick=()=>{ const on=document.body.classList.toggle("large-text");
    try{ localStorage.setItem("protector_large_text", on?"1":"0"); }catch(e){} };
  document.body.appendChild(b);
})();
