/* protector — 보호자/환자 앱 */
(function () {
  const G = {
    draft: null,
    get token() { return null; },
  };
  App.home = "main";

  const newDraft = () => ({
    from: null, to: null, home: null, date: addDays(3), depart: "13:00", hours: 3, treat: "14:00",
    coupon: null, card: null, pay: "카드", note: "", wheelchair: "없음", distance_km: 7.1,
    patient_id: null, patient_name: "성춘향", preferred_manager_id: null, preferred_manager: null, from_booking_code: null,
  });
  const isFresh = () => !App.draft || !App.draft.from || App.draft.__fresh;
  const timeOpts = (from = 8, to = 19) => {
    const out = [];
    for (let h = from; h <= to; h++) for (const m of [0, 30]) out.push(`${pad(h)}:${pad(m)}`);
    return out;
  };
  const hoursOpts = () => [1, 2, 3, 4, 5, 6, 8].map(h => `<option value="${h}">${h}시간</option>`).join("");
  const statusCls = (s) => ({ received: "warn", matched: "info", in_progress: "ok", completed: "gray", cancelled: "danger" }[s] || "gray");

  /* ---------- onboarding ---------- */
  App.def("onboard", async () => {
    const slide = App.slide || 0;
    const data = [
      ["🚕", "병원동행 매니저,\n간병인 매칭", "검증된 매니저와 함께 병원 가는 길을 편하게."],
      ["📍", "실시간 위치 공유", "픽업부터 귀가까지, 부모님의 이동을 실시간으로 확인하세요."],
      ["🙋", "앱 내 커뮤니티", "같은 병원, 같은 고민을 나누는 보호자 커뮤니티."],
    ];
    const [icon, title, sub] = data[slide];
    return `<div class="screen"><div class="onboard">
      <div class="art"><div class="big">${icon}</div><div style="position:absolute;top:22px;left:22px;font-weight:900;color:var(--brand);font-size:20px">protector</div></div>
      <div class="copy"><div class="h1 pre">${title}</div><p class="muted mt12">${sub}</p></div>
      <div class="dots">${data.map((_, i) => `<i class="${i === slide ? "on" : ""}"></i>`).join("")}</div>
      <div class="pad">
        <button class="btn primary block" onclick="${slide < 2 ? `App.slide=${slide + 1};App.render()` : "App.go('permission')"}">시작하기</button>
        <div class="center mt12"><button class="tiny muted" style="border:0;background:none" onclick="App.go('login')">건너뛰기</button></div>
      </div>
    </div></div>`;
  });

  App.def("permission", async () => `<div class="screen">
    <div class="scroll no-nav" style="display:flex;flex-direction:column;justify-content:center">
      <div class="center" style="font-size:46px">🔔</div>
      <div class="h2 center mt16">보호자 앱 이용을 위해<br>아래 접근 권한 허용이 필요해요</div>
      <p class="muted small center mt8">선택 접근 권한에 동의하지 않아도 서비스 이용이 가능해요.<br>권한이 필요한 시점에 다시 알려드릴게요.</p>
      <div class="card mt24">
        <div class="row between" style="padding:10px 0"><div><b>알림</b><div class="tiny muted">서비스 이용 안내 알림 제공에 필요</div></div><span class="badge gray">선택</span></div>
        <hr class="hr" style="margin:4px 0">
        <div class="row between" style="padding:10px 0"><div><b>위치</b><div class="tiny muted">보호자와 실시간 위치 공유에 필요</div></div><span class="badge gray">선택</span></div>
        <hr class="hr" style="margin:4px 0">
        <div class="row between" style="padding:10px 0"><div><b>카메라, 사진</b><div class="tiny muted">커뮤니티, 카드 스캔 등을 위한 권한 허용</div></div><span class="badge gray">선택</span></div>
      </div>
      <button class="btn primary block mt24" onclick="App.go('login')">동의하기</button>
    </div></div>`);

  /* ---------- main ---------- */
  App.def("main", async () => {
    const r = await GET("/api/main");
    const me = App.me;
    const up = r.upcoming, act = r.active;
    return `<div class="screen">
      <div style="position:absolute;top:0;left:0;right:0;z-index:20;display:flex;align-items:center;gap:4px;padding:10px 8px;color:#1A1A1C">
        <button class="icon" style="color:#1A1A1C" onclick="App.go('menu')">☰</button>
        <div style="flex:1;text-align:center;font-weight:900;color:var(--brand);letter-spacing:-.5px;font-size:19px">protector</div>
        <button class="icon" data-badge="noti" style="color:#1A1A1C" onclick="App.go('notifications')">🔔</button>
        <button class="icon" data-badge="chat" style="color:#1A1A1C" onclick="App.go('chats')">💬</button>
      </div>
      <div class="map-wrap">
        <div class="map" style="position:absolute;inset:0">
          <div class="map-label">${App.myLocation ? "실제 GPS 위치" : "기본값 · 위치 시뮬레이션 (체험용)"}</div>
          <div class="pin" style="left:48%;top:44%"><i></i><span>출발</span></div>
          <div class="pin pink" style="left:70%;top:63%"><i></i><span>도착지</span></div>
          <div class="me"></div>
          <button class="icon-round" style="position:absolute;right:14px;bottom:220px;z-index:4;background:#fff;box-shadow:var(--shadow)" title="내 위치 찾기" onclick="findMyLocation()">◎</button>
        </div>
        <div class="map-card">
          <div class="row between mb12">
            <div class="row" style="gap:8px"><span class="badge info">현위치</span><b>${App.myLocation ? "실제 GPS 위치" : esc(r.location.label)}</b>${App.myLocation ? '<span class="badge ok">실제 GPS</span>' : '<span class="demo-badge">기본값·체험용</span>'}</div>
            <button class="tiny muted" style="border:0;background:none" onclick="startRoute('from')">변경</button>
          </div>
          <div class="mb12">
            ${App.myLocation ? `<div class="small">📍 ${esc(coordText(App.myLocation))}</div><div class="mt8">${mapLinksHTML(App.myLocation.lat, App.myLocation.lng, "내 위치")}</div>`
              : `<div class="tiny muted">${esc(r.location.note || "실제 위치를 받기 전 기본값입니다.")}</div>`}
            ${App.myLocationError ? `<div class="tiny mt8" style="color:#C92A2A">⚠️ ${esc(App.myLocationError)}</div>` : ""}
            <button class="btn sm primary mt8" onclick="findMyLocation()">📍 내 위치 찾기</button>
          </div>
          ${act ? `<div class="card brand flat" style="padding:12px;margin-bottom:12px">
            <div class="row between"><span class="badge ok">병원동행 이용중</span><button class="btn xs primary" onclick="App.go('live/${act.id}')">실시간 위치보기</button></div>
            <div class="small mt8">${esc(act.manager?.activity_name || "매니저")} · ${esc(act.booking_date)} ${esc(act.depart_time)}</div></div>` : ""}
          ${up ? `<div class="card flat" style="padding:12px;margin-bottom:12px;box-shadow:none;border-color:var(--brand-soft);cursor:pointer" onclick="App.go('booking/${up.id}')">
            <div class="row between"><div class="row" style="gap:8px"><span>📅</span><b>다가오는 병원동행</b></div><span class="badge">D-${up.d_day}</span></div>
            <div class="small muted mt8">${esc(up.booking_date)} ${esc(up.depart_time)} · ${esc(up.from_addr)}</div></div>` : ""}
          <button class="row" style="width:100%;border:0;background:none;padding:12px 0;text-align:left;border-bottom:1px solid var(--line)" onclick="startRoute('to')">
            <span style="color:#2F9E44">●</span><span style="color:var(--muted);margin-left:8px">어디로 도착하시나요?</span></button>
          <button class="row" style="width:100%;border:0;background:none;padding:12px 0;text-align:left" onclick="startRoute('home')">
            <span style="color:#2F9E44">●</span><span style="color:var(--muted);margin-left:8px">어디로 귀가하시나요?</span></button>
        </div>
      </div>
      ${(r.reminders || []).length ? `<div class="pad" style="padding-top:8px;padding-bottom:84px">
        <div class="card flat" style="border-color:var(--brand-soft);text-align:left">
          <div class="row between"><b class="h3">다가오는 일정 · 복약 알림</b><span class="demo-badge">체험용</span></div>
          ${r.reminders.slice(0, 4).map(x => `<div class="reminder-item"><span class="ric">${x.type === "visit" ? "📅" : "💊"}</span><div class="grow"><b class="small">${esc(x.title)}</b><div class="tiny muted">${x.type === "visit" ? `D-${x.d_day} · ${esc(x.date)} · ${esc(x.subtitle)}` : esc(x.subtitle)}</div></div></div>`).join("")}
          ${r.reminders.length > 4 ? `<div class="tiny muted mt8">외 ${r.reminders.length - 4}건</div>` : ""}
        </div>
      </div>` : ""}
      ${tabbar("main")}
    </div>`;
  });

  window.findMyLocation = async () => {
    toast("위치를 확인하고 있어요…");
    try {
      App.myLocation = await getRealLocation();
      App.myLocationError = null;
      toast("실제 위치를 받았어요.");
    } catch (e) {
      App.myLocationError = e.message;
      toast(e.message, 3600);
    }
    App.render();
  };

  /* ---------- address flow ---------- */
  window.startRoute = (mode) => {
    App.draft = App.draft && App.draft.__fresh ? App.draft : newDraft();
    App.routeMode = mode;
    App.go(`addr?mode=${mode}`);
  };

  App.def("addr", async (args) => {
    const mode = new URLSearchParams(args[0] || "").get("mode") || App.routeMode || "to";
    App.routeMode = mode;
    const q = App.addrQ || "";
    const r = await GET("/api/places?q=" + encodeURIComponent(q));
    const label = { from: "출발지", to: "도착지", home: "귀가지" }[mode];
    return `<div class="screen">
      ${topbar("주소 검색", { back: true, right: `<button class="icon" onclick="App.go('main')">✕</button>` })}
      <div class="searchbar"><input id="addrQ" placeholder="${label} 검색" value="${esc(q)}" oninput="App.addrQ=this.value" onkeydown="if(event.key==='Enter')App.render()">
        <button class="btn xs primary" onclick="App.render()">검색</button></div>
      <div class="pad" style="padding-bottom:4px"><span class="badge">${label} 검색</span></div>
      <div class="scroll" style="padding-top:0">
        ${r.results.map(p => `<div class="addr-row" onclick="pickAddr('${encodeURIComponent(JSON.stringify(p))}')">
          <div class="icon-round gray">📍</div><div class="grow"><b class="small">${esc(p.name)}</b><div class="tiny muted mt8">${esc(p.address)}</div></div>
          <span class="tiny muted">${p.distance_km}km</span></div>`).join("")}
      </div></div>`;
  });

  window.pickAddr = (payload) => {
    const p = JSON.parse(decodeURIComponent(payload));
    App.addrPick = p;
    App.go("addrdetail");
  };

  App.def("addrdetail", async () => {
    const p = App.addrPick || { name: "강남세브란스병원", address: "서울 강남구 언주로 211", distance_km: 7.1 };
    return `<div class="screen">
      ${topbar("주소 상세", { back: true })}
      <div class="map" style="height:300px;position:relative"><div class="pin pink" style="left:50%;top:55%"><i></i><span>${esc(p.name)}</span></div></div>
      <div class="scroll">
        <div class="h3">${esc(p.name)}</div><div class="muted small mt8">${esc(p.address)}</div>
        <div class="row mt12" style="gap:8px"><span class="badge gray">거리 ${p.distance_km}km</span><span class="badge gray">도보·차량 이용</span></div>
        <button class="btn primary block mt24" onclick="chooseAddr()">선택하기</button>
      </div></div>`;
  });

  window.chooseAddr = () => {
    const p = App.addrPick;
    if (!App.draft) App.draft = newDraft();
    App.draft[App.routeMode] = p;
    App.draft.distance_km = App.routeMode === "to" ? p.distance_km : App.draft.distance_km;
    App.addrQ = "";
    const next = { from: "to", to: "home", home: null }[App.routeMode];
    if (next) { App.routeMode = next; toast(`${App.routeMode === "to" ? "도착지" : "귀가지"}를 선택해주세요.`); App.go(`addr?mode=${next}`); }
    else { App.wizardStep = 2; App.go("bookingnew"); }
  };

  /* ---------- booking ---------- */
  const WSTEP_LABELS = ["1. 서비스 선택", "2. 일정·상세", "3. 견적·환불 확인", "4. 체험 예약 신청"];
  const wizardBar = (step) => `<div class="wizard-steps" aria-label="예약 단계">${WSTEP_LABELS.map((l, i) => {
    const n = i + 1;
    return `<div class="wstep ${n === step ? "on" : n < step ? "done" : ""}"><div class="num">${n < step ? "✓" : n}</div>${esc(l.replace(/^\d+\.\s*/, ""))}</div>`;
  }).join("")}</div>`;

  App.def("bookingnew", async () => {
    if (!App.draft) { App.draft = newDraft(); App.wizardStep = 1; }
    const d = App.draft;
    if (!App.wizardStep) App.wizardStep = 1;
    const step = Math.min(4, Math.max(1, App.wizardStep));
    if (step >= 2) {
      if (!d.from) d.from = { name: "아트리움", address: "서울 강남구 언주로 211", distance_km: 0 };
      if (!d.to) d.to = { name: "서울삼성병원", address: "서울 강남구 일원로 81", distance_km: 7.1 };
      if (!d.home) d.home = { name: "서울 강남구 대치동 123-12", address: "서울 강남구 대치동 123-12", distance_km: 5.2 };
    }
    const qs = new URLSearchParams({ distance_km: (d.to && d.to.distance_km) || d.distance_km || 7.1, care_hours: d.hours, coupon_id: (d.coupon && d.coupon.id) || "", wheelchair: d.wheelchair || "없음" });
    const qr = await GET("/api/quote?" + qs);
    const qt = qr.quote;
    App.draft.quote = qt;
    App.draft.total = qt.total;
    const cards = await GET("/api/cards");
    const card = d.card || cards.cards.find(c => c.is_default) || cards.cards[0];
    let body = "";
    if (step === 1) {
      body = `
        <div class="wizard-title">어떤 도움이 필요하세요?</div>
        <div class="wizard-sub">서비스에 따라 신청 양식이 달라요.</div>
        <button class="choice-card on" onclick="App.wizardStep=2;App.render()" data-service="walk">
          <span class="big-ic">🚕</span><div class="grow"><b>병원동행</b><div class="desc">매니저가 병원 가는 길을 함께하고, 견적을 미리 보여드려요.</div></div><span style="font-size:24px">›</span>
        </button>
        <button class="choice-card" onclick="App.go('caregig')" data-service="care">
          <span class="big-ic">🧑‍⚕️</span><div class="grow"><b>간병 구인</b><div class="desc">병동·병실, 교대 시간, 돌봄 범위를 적는 <b>간병 전용 양식</b>으로 이동합니다.</div></div><span style="font-size:24px">›</span>
        </button>
        <div class="card soft mt16"><div class="small muted">${demoBadge()} 입력하신 내용은 로컬 DB(체험용)에만 저장되고 실제 결제는 이루어지지 않아요.</div></div>`;
    } else if (step === 2) {
      body = `
        <div class="wizard-title">일정과 장소를 알려주세요</div>
        <div class="wizard-sub">2단계 · 일정·상세</div>
        ${d.preferred_manager ? `<div class="rebook-banner">🔁 이전 매니저 <b>${esc(d.preferred_manager.activity_name)}</b> 선호 정보로 다시 예약 중이에요. 장소·일정이 미리 채워졌습니다.</div>` : ""}
        <div class="card flat" style="border-color:var(--brand-soft)">
          <div class="row between"><div class="row" style="gap:8px"><span style="color:#2F9E44">●</span><b class="small">출발</b></div><button class="btn xs" onclick="startRoute('from')">변경</button></div>
          <div class="small muted mt8" style="padding-left:18px">${esc(d.from && d.from.address)}</div>
          <hr class="hr">
          <div class="row between"><div class="row" style="gap:8px"><span style="color:var(--brand)">●</span><b class="small">도착(병원)</b></div><button class="btn xs" onclick="startRoute('to')">변경</button></div>
          <div class="small muted mt8" style="padding-left:18px">${esc(d.to && d.to.address)}</div>
          <hr class="hr">
          <div class="row between"><div class="row" style="gap:8px"><span style="color:#2F9E44">●</span><b class="small">귀가</b></div><button class="btn xs" onclick="startRoute('home')">변경</button></div>
          <div class="small muted mt8" style="padding-left:18px">${esc(d.home && d.home.address)}</div>
        </div>
        <div class="field mt16"><label>동행 날짜</label><input class="input" type="date" id="bkDate" value="${d.date}" min="${todayISO()}" onchange="App.draft.date=this.value"></div>
        <div class="row" style="gap:10px">
          <div class="field grow"><label>출발 시간</label><select class="input" id="bkDepart" onchange="App.draft.depart=this.value;updateQuote()">${timeOpts().map(t => `<option ${d.depart === t ? "selected" : ""}>${t}</option>`).join("")}</select></div>
          <div class="field grow"><label>진료 시간</label><select class="input" id="bkTreat" onchange="App.draft.treat=this.value">${timeOpts().map(t => `<option ${d.treat === t ? "selected" : ""}>${t}</option>`).join("")}</select></div>
        </div>
        <div class="field"><label>이용 시간</label><select class="input" id="bkHours" onchange="App.draft.hours=Number(this.value);updateQuote()">${[1, 2, 3, 4, 5, 6, 8].map(h => `<option value="${h}" ${d.hours === h ? "selected" : ""}>${h}시간</option>`).join("")}</select></div>
        <div class="field"><label>휠체어</label><div class="seg">${["없음", "있음"].map(v => `<button class="${d.wheelchair === v ? "on" : ""}" onclick="App.draft.wheelchair='${v}';App.render()">${v}</button>`).join("")}</div></div>
        <div class="field"><label>요청사항</label><textarea class="input" style="min-height:80px" placeholder="매니저에게 전달할 요청사항" oninput="App.draft.note=this.value">${esc(d.note || "")}</textarea></div>`;
    } else if (step === 3) {
      const linesHtml = qt.lines.map(l => `<div class="quote-line"><div><span class="lbl">${esc(l.label)}</span><span class="det">${esc(l.detail || "")}</span></div><b>${l.amount < 0 ? "-" : ""}${wonW(Math.abs(l.amount))}</b></div>`).join("");
      body = `
        <div class="wizard-title">견적과 환불 조건을 확인하세요</div>
        <div class="wizard-sub">3단계 · 견적·환불 확인</div>
        <div class="card">
          ${linesHtml}
          <div class="quote-total"><b>최종 금액</b><span class="amt">${wonW(qt.total)}</span></div>
          <div class="tiny muted mt8">${esc(qt.breakdown || "")}${qt.estimated_travel_label ? ` · ${esc(qt.estimated_travel_label)}` : ""}</div>
        </div>
        <div class="card soft mt12">
          <div class="row between"><span>결제수단</span><button class="btn xs" onclick="pickPay()">${card ? esc(`${card.brand} ****${card.last4}`) : "카드 선택"} ›</button></div>
          <hr class="hr">
          <div class="row between"><span>쿠폰</span><button class="btn xs pink" onclick="App.go('coupons')">${d.coupon ? esc(d.coupon.title) : "쿠폰 없음"} ›</button></div>
        </div>
        <div class="section-title">취소·환불 규정 <span class="demo-badge">체험용</span></div>
        <div class="policy-box"><ul style="margin:0;padding-left:18px">
          <li><b>24시간 전 이상</b> 취소: 결제금액 <b>100% 환불</b> (24시간 전 정각 포함)</li>
          <li><b>12시간 전 이상 ~ 24시간 전 미만</b> 취소: 결제금액 <b>50% 환불</b> (12시간 전 정각 포함)</li>
          <li><b>12시간 전 미만</b> 취소: <b>환불 불가 0%</b></li>
          <li>매니저 지각 10분 이상: 정산 10% 감액·보호자 10% 환불 / 30분 이상: 30% 감액·30% 환불</li>
          <li>매니저 노쇼·결근: <b>보호자 100% 환불</b> + 대체 매칭 우선 진행</li>
        </ul></div>
        <div class="demo-note">체험용 모의 결제입니다. 실제 카드사 청구·PG 결제는 이루어지지 않습니다.</div>`;
    } else {
      body = `
        <div class="wizard-title">신청 내용을 확인해주세요</div>
        <div class="wizard-sub">4단계 · 체험 예약 신청</div>
        <div class="card">
          <div class="kv"><span class="k">서비스</span><span class="v">병원동행</span></div>
          <div class="kv"><span class="k">일시</span><span class="v">${esc(d.date)} ${esc(d.depart)} · ${d.hours}시간</span></div>
          <div class="kv"><span class="k">출발</span><span class="v">${esc(d.from && d.from.address)}</span></div>
          <div class="kv"><span class="k">도착</span><span class="v">${esc(d.to && d.to.address)}</span></div>
          <div class="kv"><span class="k">귀가</span><span class="v">${esc(d.home && d.home.address)}</span></div>
          <div class="kv"><span class="k">휠체어</span><span class="v">${esc(d.wheelchair)}</span></div>
          <div class="kv"><span class="k">요청사항</span><span class="v">${esc(d.note || "-")}</span></div>
          ${d.preferred_manager ? `<div class="kv"><span class="k">선호 매니저</span><span class="v">${esc(d.preferred_manager.activity_name)} (다시 예약)</span></div>` : ""}
          <hr class="hr">
          <div class="quote-total"><b>최종 결제 금액</b><span class="amt">${wonW(qt.total)}</span></div>
        </div>
        <label class="check mt16" style="align-items:flex-start;gap:10px"><input type="checkbox" id="bkAgree" style="width:22px;height:22px"> <span><b>체험용 데모 예약</b>임을 확인했어요. 실제 결제·매칭·119 연동은 이루어지지 않습니다.</span></label>
        <div class="demo-note">신청 후 24시간 안에 지원자 중 매니저를 확정할 수 있어요.</div>`;
    }
    const nav = step === 1
      ? ""
      : `<div class="fixed-bottom" style="display:flex;gap:10px">
           <button class="btn" style="flex:1" onclick="wzPrev()">이전</button>
           ${step < 4
             ? `<button class="btn primary" style="flex:2" onclick="wzNext()">다음 단계</button>`
             : `<button class="btn primary" style="flex:2" id="bkSubmitBtn" onclick="submitBooking()">체험 예약 신청하기</button>`}
         </div>`;
    return `<div class="screen">
      ${topbar("병원동행 예약", { back: true })}
      ${wizardBar(step)}
      <div class="scroll" style="padding-bottom:120px">${body}</div>
      ${nav}
    </div>`;
  });

  window.wzNext = async () => { App.wizardStep = Math.min(4, (App.wizardStep || 1) + 1); App.render(); };
  window.wzPrev = async () => { App.wizardStep = Math.max(1, (App.wizardStep || 1) - 1); App.render(); };

  window.updateQuote = async () => {
    const d = App.draft;
    try {
      const qs = new URLSearchParams({ distance_km: (d.to && d.to.distance_km) || d.distance_km || 7.1, care_hours: d.hours, coupon_id: (d.coupon && d.coupon.id) || "", wheelchair: d.wheelchair || "없음" });
      const r = await GET("/api/quote?" + qs);
      App.draft.total = r.quote.total;
      App.draft.quote = r.quote;
      const el = document.querySelector(".quote-total .amt"); if (el) el.textContent = wonW(r.quote.total);
    } catch (e) { /* ignore */ }
  };

  window.pickPay = async () => {
    const r = await GET("/api/cards");
    if (!r.cards.length) { App.go("cardadd"); return; }
    const o = overlay(`<div class="h3 mb12">결제수단 <span class="demo-badge">체험용 모의 결제</span></div>
      ${r.cards.map(c => `<label class="radio-row"><span><b>${esc(c.brand)}</b><div class="tiny muted">${esc(c.number)} · ${esc(c.exp)}</div></span>
        <input type="radio" name="pay" value="${c.id}" ${(App.draft.card?.id === c.id || (!App.draft.card && c.is_default)) ? "checked" : ""} style="width:22px;height:22px;accent-color:var(--brand)"></label>`).join("")}
      <button class="btn block mt12" onclick="App.go('cardadd')">+ 카드 등록</button>
      <div class="btn-row mt16"><button class="btn" onclick="closeOverlays()">취소</button><button class="btn primary" onclick="applyPay()">체험 카드 선택</button></div>
      <p class="tiny muted mt8">실제 카드 정보가 아닌 체험용 카드입니다. 결제되지 않아요.</p>`);
  };
  window.applyPay = () => {
    const sel = document.querySelector("input[name=pay]:checked");
    if (sel) App.draft.card = { id: Number(sel.value) };
    closeOverlays(); App.render();
  };

  window.submitBooking = async () => {
    const d = App.draft;
    const ag = document.querySelector("#bkAgree");
    if (ag && !ag.checked) return toast("체험용 데모 예약임을 확인해주세요.");
    try {
      const r = await POST("/api/bookings", {
        booking_date: d.date, depart_time: d.depart, treat_time: d.treat, care_hours: d.hours,
        from_addr: d.from.address, to_addr: d.to.address, home_addr: d.home.address,
        distance_km: d.to.distance_km || 7.1, wheelchair: d.wheelchair, request_note: d.note,
        coupon_id: d.coupon?.id || null, card_id: d.card?.id || null, pay_method: d.card ? "카드" : "카드",
        patient_id: App.me.patients?.[0]?.id, patient_name: App.me.patients?.[0]?.name || "성춘향",
        preferred_manager_id: d.preferred_manager_id || null,
      });
      App.lastBooking = r.booking;
      App.recommended = r.recommended;
      App.draft = null; App.wizardStep = 1;
      App.go(`bookingdone`);
    } catch (e) { toast(e.message); }
  };

  App.def("bookingdone", async () => {
    const b = App.lastBooking || (await GET("/api/main")).upcoming;
    const rec = App.recommended || [];
    return `<div class="screen">
      <div class="scroll" style="text-align:center;padding-top:34px">
        <div style="font-size:54px">🚕</div>
        <div class="h2 mt12">병원동행 예약신청이<br>완료되었습니다.</div>
        <p class="muted small mt8">24시간 내에 지원자를 확정해주세요.</p>
        <div class="demo-note" style="text-align:left">${demoBadge()} 체험용 모의 결제로 접수되었습니다. 실제 카드 청구·매칭은 이루어지지 않습니다.${b ? `<br>예약번호 ${esc(b.code)}` : ""}</div>
        <button class="btn primary block mt16" onclick="App.go('main')">확인</button>
        <div class="section-title" style="text-align:left">추천 매니저 <span class="badge">Best</span></div>
        ${rec.length ? rec.map(m => mgrCard(m)).join("") : '<div class="muted small">추천 매니저를 불러오는 중입니다.</div>'}
      </div></div>`;
  });

  const mgrCard = (m) => `<div class="card mb12" style="text-align:left" onclick="App.go('manager/${m.id}')">
    <div class="row between"><div class="row"><div class="avatar">${initials(m.activity_name)}</div>
      <div><div class="row" style="gap:6px"><b>${esc(m.activity_name)}</b>${m.grade !== "일반" ? `<span class="badge">${esc(m.grade)}</span>` : ""}</div>
        <div class="tiny muted">${m.review_count}회 고용 · 경력 ${m.career_years || 4}년</div>
        <div class="row mt8" style="gap:4px;flex-wrap:wrap">${credBadge(m.credential_status, m.credential_label, m.credential_is_demo, "자격")}${credBadge(m.insurance_status, m.insurance_label, m.insurance_is_demo, "보험")}</div></div></div>
      <div class="right"><span class="stars" style="font-size:13px">★</span> <b class="small">${m.rating}</b></div></div>
    <div class="small muted mt8 ellipsis">${esc(m.intro || m.title)}</div>
  </div>`;

  /* ---------- booking detail (v2: 체크인·리포트·타임라인·재예약) ---------- */
  const reportHTML = (rep, bid, isGuardian) => {
    if (!rep) return `<div class="card flat"><div class="muted small">아직 진료 3줄 요약 리포트가 없어요. 동행 후 매니저가 등록하면 여기에 보여요.</div></div>`;
    const photos = (rep.photos || []).length ? `<div class="photo-grid">${rep.photos.map(p => `<div class="photo-thumb"><img src="${p.url}" alt="${esc(p.kind_label)}" onclick="window.open('${p.url}','_blank')"><div class="cap"><span>${esc(p.kind_label)}</span><span class="tiny muted">${Math.round((p.size || 0) / 1024)}KB</span></div></div>`).join("")}</div>` : "";
    return `<div class="report-card">
      <div class="row between"><b class="h3">📋 진료 3줄 요약</b><span class="demo-badge">체험용</span></div>
      <div class="mt8">${(rep.lines || []).map((l, i) => `<div class="report-line"><span class="n">${i + 1}</span><span>${esc(l)}</span></div>`).join("")}</div>
      <hr class="hr">
      <div><b class="small">다음 주의사항</b><div class="small mt8 pre">${esc(rep.precautions || "-")}</div></div>
      ${rep.next_visit_date ? `<div class="card soft mt12" style="padding:12px"><b class="small">📅 다음 외래 예약일</b> <span class="bold">${esc(rep.next_visit_date)}</span> <span class="badge">D-${rep.d_day}</span></div>` : ""}
      ${(rep.med_times || []).length ? `<div class="row mt12" style="flex-wrap:wrap;gap:6px">${rep.med_times.map(m => `<span class="badge info">💊 ${esc(m.label)} ${esc(m.time)}</span>`).join("")}</div>` : ""}
      ${photos}
      ${isGuardian ? `<div class="row mt12" style="gap:8px;flex-wrap:wrap">
        <button class="btn sm primary" onclick="copyReportSummary(${rep.id})">📋 가족 공유용 요약 복사</button>
        <button class="btn sm" onclick="shareReport(${bid})">🔗 공유 링크</button>
        <button class="btn sm danger" onclick="deleteReport(${bid})">리포트 삭제</button>
      </div>
      <div id="shareBox" class="mt8"></div>` : ""}
    </div>`;
  };
  window.reportHTMLRef = reportHTML;

  App.def("booking", async ([bid]) => {
    const r = await GET(`/api/bookings/${bid}`);
    const b = r.booking;
    if (!b) return null;
    if (b.status === "in_progress" && !b.return_at) { location.hash = `#/live/${bid}`; return null; }
    const apps = r.applications || [];
    const rep = r.report || null;
    App.currentReport = rep; App.currentBooking = b;
    const ck = r.checkin;
    const tl = r.timeline || [];
    const logs = r.alimtalk_logs || [];
    const isCancelable = ["received", "matched"].includes(b.status);
    return `<div class="screen">
      ${topbar("병원동행", { back: true, right: `<button class="icon" onclick="App.go('main')">✕</button>` })}
      <div class="scroll">
        <div class="row between"><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span><span class="tiny muted">${esc(b.code)}</span></div>
        <div class="h2 mt12">${esc(b.booking_date)} ${esc(b.depart_time)}</div>
        ${b.status === "cancelled" && b.refund && b.refund.rate > 0 ? `<div class="card soft mt12"><b class="small">취소·환불</b><div class="small muted mt8">환불률 ${b.refund.rate}% · 환불 금액 ${wonW(b.refund.amount)} (체험용 모의 환불)</div></div>` : ""}
        ${b.compensation ? `<div class="card soft mt12"><b class="small">보상 처리</b><div class="small muted mt8">${b.compensation.type === "late" ? "매니저 지각 " + b.compensation.late_minutes + "분" : b.compensation.type === "no_show" ? "매니저 노쇼·결근" : "매니저 취소"} · 환불/보상 ${wonW(b.compensation.amount)} (체험용)</div></div>` : ""}
        <div class="card mt16">
          <div class="kv"><span class="k">출발지</span><span class="v">${esc(b.from_addr)}</span></div>
          <div class="kv"><span class="k">도착지</span><span class="v">${esc(b.to_addr)}</span></div>
          <div class="kv"><span class="k">귀가지</span><span class="v">${esc(b.home_addr)}</span></div>
          <div class="kv"><span class="k">이용시간</span><span class="v">${b.care_hours}시간</span></div>
          <div class="kv"><span class="k">휠체어</span><span class="v">${esc(b.wheelchair)}</span></div>
          <div class="kv"><span class="k">요청사항</span><span class="v">${esc(b.request_note || "-")}</span></div>
          <div class="kv"><span class="k">결제금액</span><span class="v">${wonW(b.total)} <span class="demo-inline">체험용 모의 결제</span></span></div>
        </div>
        ${b.quote && b.quote.lines ? `<div class="section-title">견적 상세 <span class="demo-badge">체험용 모의 결제</span></div><div class="card">${b.quote.lines.map(l => `<div class="quote-line"><div><span class="lbl">${esc(l.label)}</span><span class="det">${esc(l.detail || "")}</span></div><b>${l.amount < 0 ? "-" : ""}${wonW(Math.abs(l.amount))}</b></div>`).join("")}<div class="quote-total"><b>최종 금액</b><span class="amt">${wonW(b.quote.total)}</span></div></div>` : ""}
        <div class="section-title">현장 체크인</div>
        ${ck ? `<div class="checkin-box">✅ 현장 체크인 완료 · ${esc(String(ck.at).slice(11, 16))} (${esc(ck.method_label)}) <span class="demo-badge">체험용</span></div>` : `<div class="checkin-box todo">🕒 아직 체크인 전이에요${r.checkin_code ? `<div class="mt8">매니저에게 알려줄 현장 인증 코드: <span class="code-chip">${esc(r.checkin_code)}</span></div>` : ""}</div>`}
        ${b.manager ? `<div class="section-title">담당 매니저</div>${mgrCard(b.manager)}
          <div class="btn-row"><button class="btn" onclick="openChat(${b.manager.id}, ${b.id})">채팅</button>
          <button class="btn" onclick="App.go('live/${b.id}')">실시간 위치</button>
          <button class="btn danger" onclick="App.sosBookingId=${b.id};openSos()">🆘 SOS</button></div>` : ""}
        ${b.status === "received" ? `<div class="section-title">지원한 매니저 (${apps.length})</div>
          ${apps.length ? apps.map(a => `<div class="card mb12" onclick="App.go('applicant/${b.id}/${a.id}')">
            <div class="row between"><div class="row"><div class="avatar">${initials(a.activity_name)}</div><div><b>${esc(a.activity_name)}</b><div class="tiny muted">${a.review_count}회 고용 · ★ ${a.rating}</div><div class="row mt8" style="gap:4px;flex-wrap:wrap">${credBadge(a.credential_status, a.credential_label, a.credential_is_demo, "자격")}${credBadge(a.insurance_status, a.insurance_label, a.insurance_is_demo, "보험")}</div></div></div><span class="muted">›</span></div></div>`).join("") : '<div class="empty"><span class="ic">👥</span>아직 지원자가 없습니다.</div>'}
          <p class="tiny muted">24시간 내에 매니저를 확정해주세요. 미확정 시 예약이 취소될 수 있습니다.</p>` : ""}
        ${b.status === "matched" ? `<div class="card brand mt16"><b class="small">도우미가 확정되었습니다.</b><div class="tiny muted mt8">동행 전날 매니저가 연락드립니다.</div>
          <button class="btn xs danger mt8" onclick="cancelHire(${b.id})">고용 취소</button></div>` : ""}
        <div class="section-title">진료 3줄 요약 리포트 <span class="demo-badge">체험용</span></div>
        ${reportHTML(rep, b.id, true)}
        <div class="section-title">가족 알림 타임라인 <span class="demo-badge">체험용 알림톡</span></div>
        <div class="card">
          ${tl.map((t, i) => `<div class="timeline-item ${t.done ? "done" : ""}"><div class="dot">${t.done ? "✓" : i + 1}</div><div class="grow"><b class="small">${esc(t.label)}</b><div class="when">${t.at ? esc(String(t.at).slice(0, 16)) : "예정"}</div></div></div>`).join("")}
          ${logs.length ? `<hr class="hr"><b class="small">알림톡 발송 내역</b>${logs.map(l => `<div class="alimtalk-item"><div>${esc(l.message)}</div><div class="meta"><span>${esc(l.event_label)} · ${esc((l.created_at || "").slice(11, 16))}</span><span>${esc(l.phone_masked || "")} · 체험용</span></div></div>`).join("")}` : '<div class="tiny muted mt8">아직 발송된 알림 내역이 없습니다.</div>'}
        </div>
        ${b.status === "completed" ? `<button class="btn primary block mt16" onclick="rebook(${b.id})">🔁 이 매니저로 다시 예약</button>` : ""}
        ${b.status === "completed" && !b.has_review ? `<button class="btn primary block mt16" onclick="App.go('review/${b.id}')">리뷰 작성하기</button>` : ""}
        <button class="btn block mt12" onclick="openChat(${b.manager?.id || 3}, ${b.id})">매니저와 채팅하기</button>
        ${isCancelable ? `<button class="btn danger block mt12" onclick="cancelBooking(${b.id})">예약 취소</button>` : ""}
      </div></div>`;
  });

  window.copyReportSummary = async (rid) => {
    const rep = (App.currentReport && App.currentReport.id === rid) ? App.currentReport : null;
    if (!rep) return toast("리포트를 불러오지 못했습니다.");
    const text = ["📋 " + (rep.patient_name || App.currentBooking?.patient_name || "") + " 진료 3줄 요약",
      ...rep.lines.map((l, i) => `${i + 1}. ${l}`), "",
      "다음 주의사항: " + (rep.precautions || "-"),
      rep.next_visit_date ? "다음 외래 예약일: " + rep.next_visit_date : null,
      (rep.med_times || []).length ? "복약 알림: " + rep.med_times.map(m => `${m.label} ${m.time}`).join(" / ") : null,
      "(protector 체험용)"].filter(Boolean).join("\n");
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
      else { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); }
      toast("가족 공유용 요약이 복사되었습니다.");
    } catch (e) { toast("복사에 실패했어요: " + e.message); }
    return text;
  };
  window.shareReport = async (bid) => {
    try {
      const r = await POST(`/api/bookings/${bid}/report/share`);
      const url = location.origin + r.share_url;
      const box = document.querySelector("#shareBox");
      if (box) box.innerHTML = `<div class="card soft" style="padding:12px"><b class="small">가족 공유 링크 <span class="demo-badge">체험용</span></b>
        <div class="tiny mt8" style="word-break:break-all"><a href="${r.share_url}" target="_blank" class="pink">${esc(url)}</a></div>
        <div class="tiny muted mt8">${esc(r.expires_at)} 까지 유효 · 링크를 아는 사람은 로그인 없이 열람할 수 있어요.</div>
        <div class="row mt8" style="gap:8px"><button class="btn xs primary" onclick="copyShareUrl('${esc(url)}')">링크 복사</button>
        <a class="btn xs" href="${r.share_url}" target="_blank">미리보기</a></div></div>`;
      toast("가족 공유 링크가 만들어졌습니다.");
    } catch (e) { toast(e.message); }
  };
  window.copyShareUrl = async (url) => { try { await navigator.clipboard.writeText(url); toast("공유 링크가 복사되었습니다."); } catch (e) { toast(url); } };
  window.deleteReport = async (bid) => {
    if (!(await confirmBox("리포트 삭제", "진료 3줄 요약 리포트와 사진 파일을 영구 삭제합니다. 계속할까요?", "삭제", true))) return;
    try { const r = await api("DELETE", `/api/bookings/${bid}/report`); toast(`리포트와 사진 ${r.removed_photos || 0}장이 삭제되었습니다.`); App.render(); } catch (e) { toast(e.message); }
  };
  window.rebook = async (bid) => {
    try {
      const r = await GET(`/api/bookings/${bid}/rebook`);
      const p = r.prefill;
      App.draft = Object.assign(newDraft(), {
        from: p.from, to: p.to, home: p.home, date: p.booking_date, depart: p.depart_time, hours: p.care_hours,
        treat: p.treat_time || p.depart_time, wheelchair: p.wheelchair, note: p.request_note, distance_km: p.distance_km,
        patient_id: p.patient_id, patient_name: p.patient_name,
        preferred_manager_id: p.preferred_manager_id, preferred_manager: p.preferred_manager, from_booking_code: p.from_booking_code,
      });
      App.wizardStep = 2;
      App.go("bookingnew");
      toast(`${p.preferred_manager ? p.preferred_manager.activity_name : "이전 매니저"} 정보로 미리 채웠어요.`);
    } catch (e) { toast(e.message); }
  };

  window.cancelBooking = async (bid) => {
    let prev = null;
    try { prev = (await GET(`/api/bookings/${bid}/cancel-preview`)).preview; } catch (e) { }
    const hint = prev ? `지금 취소하면: ${prev.tier_label} → 환불 ${wonW(prev.refund_amount)} (${prev.refund_rate}%)` : "예약 24시간 전 이상 100% · 12시간 전 이상~24시간 전 미만 50% · 12시간 전 미만 환불 불가";
    const reason = await promptBox("취소 사유", { placeholder: "취소 사유를 입력해주세요.", hint, okLabel: "예약 취소" });
    if (!reason) return;
    try {
      const r = await POST(`/api/bookings/${bid}/cancel`, { reason });
      toast(`취소 완료 · 환불 ${wonW(r.result.refund_amount)} (${r.result.refund_rate}%)`, 3200);
      App.histTab = "done"; App.go("history");
    } catch (e) { toast(e.message); }
  };

  /* ---------- live ---------- */
  App.def("live", async ([bid]) => {
    const r = await GET(`/api/live/${bid}`);
    const b = r.booking;
    const st = r.location_status || {};
    const tl = r.timeline || [];
    App.sosBookingId = b.id;
    return `<div class="screen">
      <div style="position:absolute;top:0;left:0;right:0;z-index:20;padding:10px;display:flex;justify-content:space-between">
        ${st.is_real ? '<span class="badge ok" style="align-self:flex-start">실제 GPS 위치</span>' : '<span class="demo-badge" style="align-self:flex-start">체험용 위치 시뮬레이션</span>'}
        <button class="icon round" style="background:rgba(255,255,255,.9);border-radius:50%;color:#222" onclick="App.go('main')">✕</button>
      </div>
      <div class="map-wrap">
        <div class="map" style="position:absolute;inset:0">
          <div class="pin pink" style="left:56%;top:52%"><i></i><span>매니저</span></div>
          <div class="pin blue" style="left:40%;top:38%"><i></i><span>환자</span></div>
          <div class="map-label">${st.is_real ? "실제 GPS" : "체험용 위치"} · 마지막 수신 ${esc(fmtAgo(st.updated_at))}</div>
        </div>
      </div>
      <div style="background:#fff;border-radius:20px 20px 0 0;margin-top:-18px;position:relative;z-index:6;padding:16px 18px 20px;box-shadow:0 -8px 24px rgba(0,0,0,.06);max-height:64vh;overflow-y:auto">
        ${locWarningHTML(st)}
        <div class="row between"><div class="row"><div class="avatar">${initials(r.manager?.activity_name || "매니저")}</div>
          <div><b>${esc(r.manager?.activity_name || "매니저")}</b><div class="tiny muted">${esc(b.booking_date)} ${esc(b.depart_time)}~</div></div></div>
          <span class="badge ok">${esc(b.status_label)}</span></div>
        ${lastSeenHTML(st)}
        <div class="row between mt8"><span class="tiny muted">매니저 좌표</span><b class="tiny">${esc(coordText(r.manager_location))}</b></div>
        <div class="mt8">${mapLinksHTML(r.manager_location?.lat, r.manager_location?.lng, "매니저 위치")}</div>
        <div class="mt12" style="display:flex;gap:6px">
          ${tl.map(t => `<div class="grow center card" style="padding:8px 2px;background:${t.done ? "var(--brand-tint, #FFF5FA)" : "#fff"}"><div style="font-size:15px;color:${t.done ? "var(--brand)" : "#C7C7CF"}">${t.done ? "●" : "○"}</div><div class="tiny ${t.done ? "bold" : "muted"}">${esc(t.label)}</div><div class="tiny muted">${esc((t.at || "").slice(11, 16)) || "-"}</div></div>`).join("")}
        </div>
        <div class="row between mt12"><span class="tiny muted">환자 위치</span><b class="tiny">${esc(r.patient_location.label)} · ${esc(r.patient_location.address)}</b></div>
        ${r.checkin ? `<div class="checkin-box mt12">✅ 현장 체크인 완료 · ${esc((r.checkin.at || "").slice(11, 16))} (${esc(r.checkin.method_label)})</div>` : `<div class="checkin-box todo mt12">🕒 아직 현장 체크인 전이에요</div>`}
        <div class="row mt12" style="gap:8px">
          <button class="btn sm grow" onclick="App.render()">↻ 위치 새로고침</button>
          <button class="btn sm danger grow" onclick="App.sosBookingId=${b.id};openSos()">🆘 긴급 SOS</button>
        </div>
        ${b.return_at ? `<div class="card brand mt12"><div class="row between"><b class="small">동행이 완료되었습니다.</b><span class="badge ok">귀가 완료</span></div>
          <div class="tiny muted mt8">결제금액 ${wonW(b.final_amount || 0)}</div></div>
          <button class="btn primary block mt12" onclick="completeTrip(${b.id})">동행 완료 확인</button>` : ""}
        <button class="btn block mt8" onclick="openChat(${b.manager_id}, ${b.id})">매니저와 채팅하기</button>
        <button class="btn block mt8" onclick="App.go('booking/${b.id}')">상세 보기 · 리포트</button>
      </div>
      ${tabbar("main")}
    </div>`;
  });

  window.completeTrip = async (bid) => {
    try {
      const r = await POST(`/api/bookings/${bid}/complete`, {});
      toast(`동행 완료 확인 · 최종 ${wonW(r.final_amount)}${r.extra_amount ? ` (추가금 ${wonW(r.extra_amount)} 포함)` : ""} · 체험용 모의 결제`, 3600);
      App.go(`review/${bid}`);
    } catch (e) { toast(e.message, 3200); }
  };

  /* ---------- review ---------- */
  App.def("review", async ([bid]) => {
    App.rating = App.rating || 0;
    const r = await GET(`/api/bookings/${bid}`);
    const b = r.booking;
    return `<div class="screen">
      ${topbar("리뷰 작성", { back: true })}
      <div class="scroll">
        <div class="center mt16"><div class="avatar lg" style="margin:0 auto">${initials(b.manager?.activity_name)}</div>
          <div class="h3 mt12">${esc(b.manager?.activity_name)}</div><div class="tiny muted">${esc(b.booking_date)} 방문</div></div>
        <div class="h3 mt24">동행은 어떠셨나요? 리뷰를 남겨주세요!</div>
        <p class="tiny muted mt8">후기 작성 시 개인정보 노출이나 매니저님에게 상처가 되는 욕설, 비방, 명예훼손성 표현은 사용하지 말아주세요.</p>
        <div class="stars big center mt16" style="justify-content:center">${[1, 2, 3, 4, 5].map(i => `<span onclick="App.rating=${i};App.render()" style="cursor:pointer;color:${i <= (App.rating || 0) ? "#FFB400" : "#E3E3E8"}">★</span>`).join("")}</div>
        <textarea class="input mt16" style="min-height:130px" placeholder="매니저님의 서비스는 어떠셨나요?" id="rvBody"></textarea>
        <button class="btn block mt12" onclick="toast('이미지 첨부 (데모)')">📷 이미지 추가</button>
        <button class="btn primary block mt16" onclick="saveReview(${bid})">저장</button>
        <button class="btn block mt8" onclick="App.go('main')">안 할래요</button>
      </div></div>`;
  });

  window.saveReview = async (bid) => {
    if (!App.rating) return toast("별점을 선택해주세요.");
    try {
      await POST(`/api/bookings/${bid}/review`, { rating: App.rating, body: $("#rvBody").value.trim() });
      App.rating = 0;
      const o = overlay(`<div class="center"><div style="font-size:44px">⭐</div><div class="h3 mt12">리뷰가 등록되었습니다.</div>
        <p class="small muted mt8">소중한 후기가 매니저에게 큰 힘이 됩니다.</p>
        <button class="btn primary block mt16" onclick="closeOverlays();App.go('main')">확인</button></div>`, "center");
    } catch (e) { toast(e.message); }
  };

  /* ---------- manager detail ---------- */
  App.def("manager", async ([mid], raw) => {
    const bookingId = raw.split("/")[2] || App.pendingHire;
    const m = await GET(`/api/managers/${mid}`).catch(() => null);
    let mgr;
    if (m && m.manager) mgr = m.manager;
    else {
      const b = bookingId ? await GET(`/api/bookings/${bookingId}`) : null;
      mgr = b && b.booking.manager ? b.booking.manager : null;
    }
    if (!mgr) return `<div class="screen">${topbar("매니저 상세", { back: true })}<div class="empty">매니저 정보를 불러오지 못했습니다.</div></div>`;
    App.viewMgr = mgr;
    return `<div class="screen">
      ${topbar("매니저 상세", { back: true, right: `<button class="icon" onclick="history.back()">✕</button>` })}
      <div class="scroll">
        <div class="row between"><div class="row"><div class="avatar lg">${initials(mgr.activity_name)}</div>
          <div><div class="row" style="gap:6px"><b class="h3">${esc(mgr.activity_name)}</b>${mgr.grade !== "일반" ? `<span class="badge">${esc(mgr.grade)}</span>` : ""}</div>
            <div class="small muted">${mgr.review_count}회 고용 · 경력 ${mgr.career_years || 4}년</div></div></div><div class="bold">★ ${mgr.rating}</div></div>
        <p class="small muted mt12">${esc(mgr.intro)}</p>
        <div class="card soft mt12" style="padding:12px 14px">
          <div class="row between" style="padding:4px 0"><span class="small">자격 확인 상태</span>${credBadge(mgr.credential_status, mgr.credential_label, mgr.credential_is_demo)}</div>
          <div class="tiny muted">${mgr.credential_checked_at ? "확인 시점: " + esc(String(mgr.credential_checked_at).slice(0, 10)) + " · " : ""}${mgr.credential_is_demo ? '<span class="demo-inline">체험용 예시 데이터</span>' : ""}</div>
          <hr class="hr" style="margin:8px 0">
          <div class="row between" style="padding:4px 0"><span class="small">배상책임보험</span>${credBadge(mgr.insurance_status, mgr.insurance_label, mgr.insurance_is_demo)}</div>
          <div class="tiny muted">${mgr.insurance_checked_at ? "확인 시점: " + esc(String(mgr.insurance_checked_at).slice(0, 10)) + (mgr.insurance_company ? " · " + esc(mgr.insurance_company) : "") : "보험 가입 확인 전입니다."} ${mgr.credential_is_demo ? '<span class="demo-inline">체험용 예시 데이터</span>' : ""}</div>
        </div>
        <div class="tabs" style="position:static;margin:16px -18px 0">
          <button class="${(App.mgrTab || "info") === "info" ? "on" : ""}" onclick="App.mgrTab='info';App.render()">매니저 정보</button>
          <button class="${App.mgrTab === "review" ? "on" : ""}" onclick="App.mgrTab='review';App.render()">리뷰</button>
        </div>
        ${(App.mgrTab || "info") === "info" ? `
          <div class="section-title">경력</div><div class="card"><b class="small">총 경력 ${mgr.career_years || 4}년</b>
            ${(mgr.careers || []).map(c => `<div class="kv"><span class="k">${esc(c.title)}</span><span class="v small">${esc(c.start)} ~ ${c.current ? "현재" : esc(c.end || "")}</span></div>`).join("") || '<div class="kv"><span class="k">더효도케어</span><span class="v small">2023.09 ~ 2024.09</span></div>'}</div>
          <div class="section-title">학력</div><div class="card">${(mgr.educations || []).map(e => `<div class="kv"><span class="k">${esc(e.school)} ${esc(e.major || "")}</span><span class="v small">${esc(e.start)} ~ ${esc(e.end || "")}</span></div>`).join("") || '<div class="kv"><span class="k">성신여자대학교 사회복지학과</span><span class="v small">2013.03 ~ 2020.02</span></div>'}</div>
          <div class="section-title">자격증 및 기타서류</div><div class="card">${(mgr.certs || []).map(c => `<div class="row between" style="padding:6px 0"><span>📄 ${esc(c)}</span>${credBadge(mgr.credential_status, null, mgr.credential_is_demo)}</div>`).join("") || '<div class="muted small">등록된 자격증이 없습니다.</div>'}</div>
        ` : `
          <div class="card mt16"><div class="row between"><b>리뷰 ${(m.manager?.review_count) || mgr.review_count}</b><div class="bold">★ ${mgr.rating}</div></div>
            ${(m.reviews || []).map(rv => `<hr class="hr"><div class="row between"><b class="small">익명</b><span class="tiny muted">${esc((rv.created_at || "").slice(0, 10))}</span></div>
              <div class="small mt8">${stars(rv.rating)}</div><div class="small muted mt8">${esc(rv.body)}</div>`).join("") || '<div class="muted small mt12">아직 리뷰가 없습니다.</div>'}</div>
        `}
        <div class="btn-row mt16">
          <button class="btn" onclick="openChat(${mgr.id}, ${bookingId || "null"})">채팅</button>
          ${bookingId ? `<button class="btn primary" onclick="hire(${bookingId}, ${mgr.id})">고용하기</button>` : `<button class="btn primary" onclick="toast('예약을 먼저 진행해주세요.')">고용하기</button>`}
        </div>
      </div></div>`;
  });

  window.hire = async (bid, mid) => {
    if (!(await confirmBox("매니저 고용", "이 매니저를 고용하시겠습니까? 확정 후 다른 지원자는 후보 등록됩니다.", "고용하기"))) return;
    try {
      await POST(`/api/bookings/${bid}/hire`, { manager_id: mid });
      toast("매니저가 확정되었습니다."); App.go(`booking/${bid}`);
    } catch (e) { toast(e.message); }
  };
  window.cancelHire = async (bid) => {
    const reason = await promptBox("고용 취소", { multiline: true, placeholder: "취소 사유를 입력해주세요.", okLabel: "고용 취소" });
    if (!reason) return;
    try { await POST(`/api/bookings/${bid}/hire/cancel`, { reason }); toast("고용이 취소되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  App.def("applicant", async ([bid, mid]) => {
    const r = await GET(`/api/bookings/${bid}/applicants`);
    const a = r.applicants.find(x => x.id === Number(mid));
    if (!a) return `<div class="screen">${topbar("지원자", { back: true })}<div class="empty">지원자를 찾을 수 없습니다.</div></div>`;
    const b = r.booking;
    return `<div class="screen">
      ${topbar(esc(a.activity_name), { back: true })}
      <div class="scroll">
        <div class="row between"><div class="row"><div class="avatar lg">${initials(a.activity_name)}</div><div><b class="h3">${esc(a.activity_name)}</b><div class="small muted">${a.review_count}회 고용 · 경력 ${a.career_years}년</div></div></div><div class="bold">★ ${a.rating}</div></div>
        <p class="small muted mt12">${esc(a.intro)}</p>
        <div class="card mt16"><div class="kv"><span class="k">경력</span><span class="v">${a.career_years}년</span></div>
          ${(a.careers || []).map(c => `<div class="kv"><span class="k">${esc(c.title)}</span><span class="v small">${esc(c.start)} ~ ${c.current ? "현재" : esc(c.end || "")}</span></div>`).join("")}
          <div class="kv"><span class="k">자격증</span><span class="v small">${esc((a.certs || []).join(", ") || "-")}</span></div></div>
        <div class="card brand mt12"><div class="small bold">지원한 구인</div><div class="tiny muted mt8">${esc(b.from_addr)} → ${esc(b.to_addr)} · ${esc(b.booking_date)} ${esc(b.depart_time)}</div></div>
        <div class="btn-row mt16"><button class="btn" onclick="openChat(${a.id}, ${b.id})">채팅</button>
          <button class="btn primary" onclick="hire(${b.id}, ${a.id})">고용하기</button></div>
        <button class="btn danger block mt12" onclick="reportTarget('review', ${a.id})">신고하기</button>
      </div></div>`;
  });

  /* ---------- menu / info / patients ---------- */
  App.def("menu", async () => {
    const me = App.me;
    return `<div class="screen">
      ${topbar("메뉴", { back: true, right: `<button class="icon" onclick="App.go('main')">✕</button>` })}
      <div class="scroll">
        <div class="row between" style="cursor:pointer" onclick="App.go('account')">
          <div class="row"><div class="avatar lg">${initials(me.name)}</div><div><b class="h3">${esc(me.name)}</b><div class="small muted">${esc(me.phone)}</div></div></div><span class="muted">›</span></div>
        <div class="list mt16">
          <div class="list-item" onclick="App.go('history')"><span class="icon-round">📋</span><span class="grow">이용내역</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('${me.account_type === "self" ? "guardianinfo" : "patients"}')"><span class="icon-round gray">👤</span><span class="grow">${me.account_type === "self" ? "보호자 정보" : "환자 정보"}</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('careguide')"><span class="icon-round gray">🧑‍⚕️</span><span class="grow">간병구인</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('community')"><span class="icon-round gray">🙋</span><span class="grow">커뮤니티</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('cards')"><span class="icon-round gray">💳</span><span class="grow">결제수단관리</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('support')"><span class="icon-round gray">🎧</span><span class="grow">고객센터</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('verify')"><span class="icon-round gray">🪪</span><span class="grow">본인인증</span>${me.verified ? `<span class="badge ok">${esc(me.verified_label || "인증 완료")}</span>` : `<span class="badge warn">미인증</span>`}<span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('trust')"><span class="icon-round gray">🛡️</span><span class="grow">서비스 신뢰 정보</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('terms')"><span class="icon-round gray">📄</span><span class="grow">약관 및 정책</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('recruit')"><span class="icon-round gray">🧑‍⚕️</span><span class="grow">매니저 모집 안내</span><span class="muted">›</span></div>
        </div>
        <button class="btn block mt16" onclick="logout()">Logout</button>
        <p class="tiny muted center mt16">protector v1.0.0 · 데모 버전</p>
      </div>
      ${tabbar("menu")}
    </div>`;
  });

  App.def("guardianinfo", async () => {
    const me = App.me;
    return `<div class="screen">
      ${topbar("보호자 정보", { back: true })}
      <div class="scroll">
        <div class="field"><label>보호자 이름</label><input class="input" id="gioName" value="${esc(me.guardian_name || me.name)}"></div>
        <div class="field"><label>보호자 연락처</label><input class="input" id="gioPhone" value="${esc(me.guardian_phone || me.phone)}" oninput="fmtPhone(this)">
          <div class="row between mt8"><span class="tiny muted">초대코드로 보호자를 연동할 수 있어요.</span>
            ${me.guardian_phone ? '<span class="badge ok">연동됨</span>' : '<span class="badge gray">미연동</span>'}</div></div>
        <button class="btn primary block mt16" onclick="saveGuardian()">저장</button>
        <div class="card soft mt16"><b class="small">초대코드 ${esc(me.invite_code || "GD-1234")}</b>
          <div class="tiny muted mt8">보호자가 앱에서 이 코드를 입력하면 환자와 실시간 위치가 공유됩니다.</div></div>
      </div></div>`;
  });
  window.saveGuardian = async () => {
    try {
      await PATCH("/api/me", { guardian_name: $("#gioName").value, guardian_phone: $("#gioPhone").value });
      await App.loadMe(true); toast("저장되었습니다."); App.render();
    } catch (e) { toast(e.message); }
  };

  App.def("patients", async () => {
    const r = await GET("/api/patients");
    return `<div class="screen">
      ${topbar("환자 정보", { back: true, right: `<button class="icon" onclick="App.go('patientadd')">＋</button>` })}
      <div class="scroll">
        ${r.patients.map(p => `<div class="card mb12">
          <div class="row between"><div class="row"><div class="avatar">${initials(p.name)}</div><div><b>${esc(p.name)}</b><div class="small muted">${esc(p.phone)}</div></div></div><span class="badge ok">연동됨</span></div>
          <div class="row mt12" style="gap:8px"><button class="btn sm grow" onclick="App.go('patientlocate/${p.id}')">실시간 위치보기</button>
            <button class="btn sm danger" onclick="deletePatient(${p.id})">삭제</button></div>
        </div>`).join("") || '<div class="empty"><span class="ic">👤</span>등록된 환자가 없습니다.</div>'}
        <button class="btn primary block mt12" onclick="App.go('patientadd')">환자 정보 추가</button>
      </div></div>`;
  });
  window.deletePatient = async (pid) => {
    if (!(await confirmBox("환자 정보 삭제", "삭제하면 환자와의 GPS 위치 공유도 자동으로 종료됩니다.", "삭제", true))) return;
    try { await DEL(`/api/patients/${pid}`); toast("삭제되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  App.def("patientadd", async () => `<div class="screen">
    ${topbar("환자 정보 추가", { back: true })}
    <div class="scroll">
      <div class="field"><label>환자 성함</label><input class="input" id="paName" placeholder="이름 입력"></div>
      <div class="field"><label>환자 연락처</label><input class="input" id="paPhone" placeholder="연락처 입력" oninput="fmtPhone(this)"></div>
      <div class="field"><label>환자 코드</label><input class="input" id="paCode" placeholder="전송 받은 환자 코드 입력"><div class="hint">환자가 본인(환자)으로 가입하면 받은 코드를 입력해 연동할 수 있어요. (데모 코드: PT-1002)</div></div>
      <button class="btn primary block mt16" onclick="addPatient()">저장</button>
    </div></div>`);
  window.addPatient = async () => {
    try {
      await POST("/api/patients", { name: $("#paName").value, phone: $("#paPhone").value, code: $("#paCode").value });
      toast("저장되었습니다."); App.go("patients");
    } catch (e) { toast(e.message); }
  };

  App.def("patientlocate", async ([pid]) => {
    const r = await GET("/api/patients");
    const p = r.patients.find(x => x.id === Number(pid)) || r.patients[0];
    return `<div class="screen">
      ${topbar("실시간 위치보기", { back: true, right: `<button class="icon" onclick="App.go('patients')">✕</button>` })}
      <div class="map" style="height:46%;position:relative"><div class="pin blue" style="left:52%;top:52%"><i></i><span>${esc(p?.name || "환자")}</span></div>
        <div class="map-label">30초 전 위치</div></div>
      <div class="scroll">
        <div class="row between"><div class="row"><div class="avatar">${initials(p?.name)}</div><div><b>${esc(p?.name)}</b><div class="small muted">${esc(p?.phone)}</div></div></div>
          <button class="icon-round" onclick="toast('${esc(p?.phone)} 로 전화를 겁니다.')">📞</button></div>
        <div class="card mt16"><div class="kv"><span class="k">주소</span><span class="v">${esc(p?.address || "-")}</span></div>
          <div class="kv"><span class="k">위치 공유</span><span class="v">활성</span></div>
          <div class="kv"><span class="k">마지막 확인</span><span class="v">방금 전</span></div></div>
        <div class="card brand mt12"><div class="small">환자의 위치는 30초마다 갱신됩니다. 응급 시 119에 먼저 연락하세요.</div></div>
        <button class="btn danger block mt16" onclick="deletePatient(${p?.id})">환자 정보 삭제</button>
      </div></div>`;
  });

  /* ---------- notifications ---------- */
  App.def("notifications", async () => {
    const r = await GET("/api/notifications");
    return `<div class="screen">
      ${topbar("알림", { back: true, right: `<button class="icon" onclick="readAll()">모두 읽음</button>` })}
      <div class="scroll" style="padding-top:0">
        ${r.notifications.map(n => `<div class="notice-item ${n.is_read ? "" : "unread"}" onclick="readOne(${n.id})">
          <div class="icon-round ${n.is_read ? "gray" : ""}">${n.kind === "chat" ? "💬" : n.kind === "review" ? "⭐" : n.kind === "cancel" ? "🚫" : "🔔"}</div>
          <div class="grow"><div class="bold small">${esc(n.title)}</div>${n.body ? `<div class="small muted mt8">${esc(n.body)}</div>` : ""}
            <div class="tiny muted mt8">${dtLabel(n.created_at)}</div></div>
          ${n.is_read ? "" : '<span style="width:7px;height:7px;border-radius:50%;background:var(--brand);flex:none"></span>'}
        </div>`).join("") || '<div class="empty"><span class="ic">🔔</span>알림이 없습니다.</div>'}
      </div></div>`;
  });
  window.readOne = async (nid) => { try { await POST(`/api/notifications/${nid}/read`); await App.loadMe(true); App.render(); } catch (e) { toast(e.message); } };
  window.readAll = async () => { try { await POST("/api/notifications/read-all"); await App.loadMe(true); App.render(); toast("모두 읽음 처리했습니다."); } catch (e) { toast(e.message); } };

  /* ---------- history / gigs / applicants ---------- */
  App.def("history", async () => {
    const tab = App.histTab || "active";
    const r = await GET("/api/history?tab=" + tab);
    return `<div class="screen">
      ${topbar("이용내역", { back: true })}
      <div class="tabs" style="top:0"><button class="${tab === "active" ? "on" : ""}" onclick="App.histTab='active';App.render()">이용중</button>
        <button class="${tab === "done" ? "on" : ""}" onclick="App.histTab='done';App.render()">이용완료</button></div>
      <div class="scroll">
        ${r.items.length ? r.items.map(it => it.kind === "walk" ? `
          <div class="card mb12" onclick="App.go('booking/${it.id}')">
            <div class="row between"><span class="badge ${statusCls(it.status)}">${esc(it.status_label)}</span>
              <span class="tiny muted">${it.d_day > 0 ? "D-" + it.d_day : esc(it.booking_date)}</span></div>
            <div class="h3 mt8">병원동행</div>
            <div class="small muted mt8">${esc(it.from_addr)} → ${esc(it.to_addr)}</div>
            <div class="row between mt8"><span class="tiny muted">${esc(it.booking_date)} ${esc(it.depart_time)}</span><b class="small">${wonW(it.total)}</b></div>
            ${it.applicant_count && it.status === "received" ? `<div class="badge warn mt8">지원자 ${it.applicant_count}명 · 확정 필요</div>` : ""}
            ${it.manager ? `<div class="tiny muted mt8">담당 ${esc(it.manager.activity_name)}</div>` : ""}
          </div>` : `
          <div class="card mb12" onclick="App.go('gig/${it.id}')">
            <div class="row between"><span class="badge ${statusCls(it.status)}">${esc(it.status_label)}</span><span class="tiny muted">${esc(it.start_date)} ~</span></div>
            <div class="h3 mt8">간병구인</div>
            <div class="small muted mt8">${esc(it.hospital || it.address)}</div>
            <div class="row between mt8"><span class="tiny muted">${esc(it.start_date)} ~ ${esc(it.end_date)} · ${esc(it.start_time)}~${esc(it.end_time)}</span><b class="small">일급 ${wonW(it.daily_rate)}</b></div>
            ${it.applicant_count && it.status === "received" ? `<div class="badge warn mt8">지원자 ${it.applicant_count}명</div>` : ""}
          </div>`).join("") : `<div class="empty"><span class="ic">📋</span>내역이 없습니다.<div class="mt16"><button class="btn line" onclick="startRoute('to')">병원동행 예약하기</button></div></div>`}
      </div>
      ${tabbar("history")}
    </div>`;
  });

  App.def("gig", async ([gid]) => {
    const r = await GET(`/api/gigs/${gid}`);
    const g = r.gig;
    return `<div class="screen">
      ${topbar("간병구인", { back: true })}
      <div class="scroll">
        <div class="row between"><span class="badge ${statusCls(g.status)}">${esc(g.status_label)}</span><span class="tiny muted">${esc(g.code)}</span></div>
        <div class="card mt12">
          <div class="kv"><span class="k">간병 기간</span><span class="v">${esc(g.start_date)} ~ ${esc(g.end_date)}</span></div>
          <div class="kv"><span class="k">교대 시간</span><span class="v">${esc(g.shift_label || "-")} · ${esc(g.start_time)} ~ ${esc(g.end_time)}</span></div>
          <div class="kv"><span class="k">간병 장소</span><span class="v">${esc(g.place)} ${esc(g.hospital || "")}<br>${esc(g.address)}</span></div>
          <div class="kv"><span class="k">병동 / 병실</span><span class="v">${esc(g.ward || "-")} · ${esc(g.room || "-")}</span></div>
          <div class="kv"><span class="k">돌봄 범위</span><span class="v">${(g.care_scope_labels || []).length ? g.care_scope_labels.map(x => `<span class="badge info" style="margin:2px">${esc(x)}</span>`).join("") : "-"}</span></div>
          <div class="kv"><span class="k">일급</span><span class="v">${wonW(g.daily_rate)}</span></div>
          <div class="kv"><span class="k">환자</span><span class="v">${esc(g.patient_name)} · ${esc(g.patient_gender)} ${esc(g.patient_age)}</span></div>
          <div class="kv"><span class="k">기타 주의사항</span><span class="v">${esc(g.precautions || g.note || "-")}</span></div>
        </div>
        ${g.status === "received" ? `<div class="section-title">지원한 매니저 (${r.applicants.length})</div>
          ${r.applicants.map(a => `<div class="card mb12" onclick="App.go('manager/${a.id}')">
            <div class="row between"><div class="row"><div class="avatar">${initials(a.activity_name)}</div><div><b>${esc(a.activity_name)}</b><div class="tiny muted">${a.review_count}회 고용 · ★ ${a.rating}</div><div class="row mt8" style="gap:4px;flex-wrap:wrap">${credBadge(a.credential_status, a.credential_label, a.credential_is_demo, "자격")}${credBadge(a.insurance_status, a.insurance_label, a.insurance_is_demo, "보험")}</div></div></div>
              <button class="btn xs primary" onclick="event.stopPropagation();hireGig(${g.id},${a.id})">고용하기</button></div></div>`).join("") || '<div class="empty"><span class="ic">👥</span>아직 지원자가 없습니다.</div>'}` : ""}
        ${g.manager ? `<div class="section-title">담당 매니저</div>${mgrCard(g.manager)}` : ""}
        ${["received", "matched"].includes(g.status) ? `<button class="btn danger block mt16" onclick="cancelGig(${g.id})">구인 취소</button>` : ""}
      </div></div>`;
  });
  window.hireGig = async (gid, mid) => {
    if (!(await confirmBox("매니저 고용", "이 매니저를 고용하시겠습니까?", "고용하기"))) return;
    try { await POST(`/api/gigs/${gid}/hire`, { manager_id: mid }); toast("매니저가 확정되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };
  window.cancelGig = async (gid) => {
    const reason = await promptBox("구인 취소", { placeholder: "취소 사유를 입력해주세요.", okLabel: "취소" });
    if (!reason) return;
    try { await POST(`/api/gigs/${gid}/cancel`, { reason }); toast("취소되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  App.def("careguide", async () => `<div class="screen">
    ${topbar("간병구인", { back: true })}
    <div class="scroll">
      <div class="h2">간병구인 이용 가이드</div>
      <div class="col mt16" style="gap:10px">
        ${[["📅", "필요한 기간만큼 간병일 선택", "필요한 기간만큼, 필요한 시간만큼 원하는 대로 요청할 수 있어요."],
           ["🤝", "원하시는 매니저를 직접 컨택", "지원한 매니저 중에 원하시는 매니저를 직접 선택할 수 있어요."],
           ["🏠", "병원/자택 원하는 곳에서 간병", "원하는 곳에서 간병서비스를 이용할 수 있어요."]].map(([i, t, s]) => `
          <div class="card"><div class="row"><span class="icon-round">${i}</span><div><b>${t}</b><div class="small muted mt8">${s}</div></div></div></div>`).join("")}
      </div>
      <button class="btn primary block mt24" onclick="App.go('caregig')">바로 신청하기</button>
    </div></div>`);

  /* ---------- 간병 구인 전용 스텝 위저드 (병원동행 양식과 분리) ---------- */
  const CARE_SHIFTS = [["day", "주간", "07:00~19:00"], ["night", "야간", "19:00~07:00"], ["live_in", "상주", "입원실 상주"], ["shift", "교대", "주·야 교대"]];
  const CARE_SCOPES = [["meal", "식사 보조"], ["move", "이동 보조 (휠체어·부축)"], ["hygiene", "위생 관리 (세면·배설)"], ["medication", "복약 체크"], ["position", "체위 변경"], ["vital", "활력징후 확인"], ["talk", "말벗·정서 지원"]];
  const newCG = () => ({ step: 1, start: addDays(6), end: addDays(13), start_time: "13:00", end_time: "18:00", place: "병원",
    hospital: "강남세브란스병원", address: "서울시 서초구 서초대로 12 203호", ward: "본관 7병동", room: "712호",
    shift: "day", scope: ["meal"], precautions: "", note: "", patient_name: "성춘향", patient_gender: "여성", patient_age: "80대" });
  const cgBar = (step) => `<div class="wizard-steps" aria-label="간병 구인 단계">${["1. 간병 서비스", "2. 일정·병동·교대", "3. 돌봄 범위·주의", "4. 확인·등록"].map((l, i) => {
    const n = i + 1;
    return `<div class="wstep ${n === step ? "on" : n < step ? "done" : ""}"><div class="num">${n < step ? "✓" : n}</div>${esc(l.replace(/^\d+\.\s*/, ""))}</div>`;
  }).join("")}</div>`;

  window.cgRead = () => {
    const c = App.cg || (App.cg = newCG());
    const g = (id, key) => { const el = document.getElementById(id); if (el) c[key] = el.value; };
    g("cgStart", "start"); g("cgEnd", "end"); g("cgSTime", "start_time"); g("cgETime", "end_time");
    g("cgHospital", "hospital"); g("cgAddress", "address"); g("cgWard", "ward"); g("cgRoom", "room");
    g("cgName", "patient_name"); g("cgGender", "patient_gender"); g("cgAge", "patient_age");
    g("cgPrec", "precautions"); g("cgNote", "note");
    return c;
  };
  window.cgSetShift = (k) => { cgRead(); App.cg.shift = k; if (k === "day") { App.cg.start_time = "07:00"; App.cg.end_time = "19:00"; } if (k === "night") { App.cg.start_time = "19:00"; App.cg.end_time = "07:00"; } App.render(); };
  window.cgSetPlace = (v) => { cgRead(); App.cg.place = v; App.render(); };
  window.cgToggleScope = (k) => { cgRead(); const a = App.cg.scope || []; App.cg.scope = a.includes(k) ? a.filter(x => x !== k) : a.concat([k]); App.render(); };
  window.cgNext = () => { cgRead(); App.cg.step = Math.min(4, (App.cg.step || 1) + 1); App.render(); };
  window.cgPrev = () => { cgRead(); App.cg.step = Math.max(1, (App.cg.step || 1) - 1); App.render(); };

  App.def("caregig", async () => {
    if (!App.cg) App.cg = newCG();
    const c = App.cg;
    const step = Math.min(4, Math.max(1, c.step || 1));
    const rate = 150000;
    const shiftLabel = (CARE_SHIFTS.find(x => x[0] === c.shift) || CARE_SHIFTS[0])[1];
    const scopeLabels = (c.scope || []).map(k => (CARE_SCOPES.find(x => x[0] === k) || [k, k])[1]);
    let body = "";
    if (step === 1) {
      body = `<div class="wizard-title">간병 구인을 시작합니다</div>
        <div class="wizard-sub">1단계 · 서비스 선택</div>
        <button class="choice-card" onclick="App.go('bookingnew')"><span class="big-ic">🚕</span><div class="grow"><b>병원동행</b><div class="desc">병원 가는 길 동행이 필요해요 (병원동행 전용 양식으로 이동)</div></div><span style="font-size:24px">›</span></button>
        <button class="choice-card on"><span class="big-ic">🧑‍⚕️</span><div class="grow"><b>간병 구인</b><div class="desc">병동·병실, 교대 시간, 돌봄 범위를 적는 간병 전용 양식이에요.</div></div></button>
        <div class="card soft mt16"><div class="small muted">${demoBadge()} 간병 구인은 일급이 관리자 기준으로 고정되며, 실제 계약·급여 지급은 이루어지지 않습니다.</div></div>`;
    } else if (step === 2) {
      body = `<div class="wizard-title">기간·병동·교대 시간</div>
        <div class="wizard-sub">2단계 · 일정·병동·교대</div>
        <div class="field"><label>간병 기간</label><div class="input-row"><input class="input" type="date" id="cgStart" value="${c.start}"><span style="align-self:center">~</span><input class="input" type="date" id="cgEnd" value="${c.end}"></div></div>
        <div class="field"><label>교대 시간</label><div class="seg" style="flex-wrap:wrap">${CARE_SHIFTS.map(([k, l]) => `<button class="${c.shift === k ? "on" : ""}" onclick="cgSetShift('${k}')">${l}</button>`).join("")}</div>
          <div class="hint">${esc((CARE_SHIFTS.find(x => x[0] === c.shift) || CARE_SHIFTS[0])[2])} · 교대 시간에 맞춰 시각을 조정하세요.</div></div>
        <div class="field"><label>간병 시간</label><div class="input-row"><input class="input" type="time" id="cgSTime" value="${c.start_time}"><span style="align-self:center">~</span><input class="input" type="time" id="cgETime" value="${c.end_time}"></div></div>
        <div class="field"><label>간병 장소</label><div class="seg">${[["병원", "병원"], ["자택", "자택"]].map(([v]) => `<button class="${c.place === v ? "on" : ""}" onclick="cgSetPlace('${v}')">${v}</button>`).join("")}</div></div>
        <div class="field"><label>병원명</label><input class="input" id="cgHospital" placeholder="병원명" value="${esc(c.hospital)}"></div>
        <div class="row" style="gap:10px">
          <div class="field grow"><label>병동</label><input class="input" id="cgWard" placeholder="예) 본관 7병동" value="${esc(c.ward)}"></div>
          <div class="field grow"><label>병실</label><input class="input" id="cgRoom" placeholder="예) 712호" value="${esc(c.room)}"></div>
        </div>
        <div class="field"><label>주소</label><input class="input" id="cgAddress" value="${esc(c.address)}"></div>`;
    } else if (step === 3) {
      body = `<div class="wizard-title">돌봄 범위와 주의사항</div>
        <div class="wizard-sub">3단계 · 돌봄 범위·주의사항</div>
        <div class="field"><label>필요한 돌봄 범위 (여러 개 선택)</label>
          <div class="col" style="gap:8px">${CARE_SCOPES.map(([k, l]) => `<label class="check card" style="flex-direction:row;justify-content:space-between;padding:12px 14px;margin:0;align-items:center"><span><b>${esc(l)}</b></span><input type="checkbox" ${((c.scope || []).includes(k)) ? "checked" : ""} onchange="cgToggleScope('${k}')" style="width:24px;height:24px;accent-color:var(--brand)"></label>`).join("")}</div></div>
        <div class="field"><label>기타 주의사항</label><textarea class="input" id="cgPrec" style="min-height:90px" placeholder="예) 식사 시 질식 위험, 야간 낙상 주의">${esc(c.precautions || "")}</textarea></div>
        <div class="field"><label>추가 메모 (선택)</label><textarea class="input" id="cgNote" style="min-height:70px" placeholder="그 밖에 전달할 내용">${esc(c.note || "")}</textarea></div>
        <div class="section-title">환자 정보</div>
        <div class="field"><label>환자 성함</label><input class="input" id="cgName" value="${esc(c.patient_name)}"></div>
        <div class="row" style="gap:10px"><div class="field grow"><label>성별</label><select class="input" id="cgGender">${["여성", "남성", "무관"].map(v => `<option ${c.patient_gender === v ? "selected" : ""}>${v}</option>`).join("")}</select></div>
          <div class="field grow"><label>연령대</label><select class="input" id="cgAge">${["80대", "70대", "60대", "50대 이하"].map(v => `<option ${c.patient_age === v ? "selected" : ""}>${v}</option>`).join("")}</select></div></div>`;
    } else {
      body = `<div class="wizard-title">구인 내용을 확인해주세요</div>
        <div class="wizard-sub">4단계 · 확인·등록</div>
        <div class="card">
          <div class="kv"><span class="k">서비스</span><span class="v">간병 구인</span></div>
          <div class="kv"><span class="k">기간</span><span class="v">${esc(c.start)} ~ ${esc(c.end)}</span></div>
          <div class="kv"><span class="k">교대</span><span class="v">${esc(shiftLabel)} (${esc(c.start_time)}~${esc(c.end_time)})</span></div>
          <div class="kv"><span class="k">장소</span><span class="v">${esc(c.place)} · ${esc(c.hospital)} ${esc(c.ward)} ${esc(c.room)}</span></div>
          <div class="kv"><span class="k">주소</span><span class="v">${esc(c.address)}</span></div>
          <div class="kv"><span class="k">돌봄 범위</span><span class="v">${esc(scopeLabels.join(", ") || "-")}</span></div>
          <div class="kv"><span class="k">주의사항</span><span class="v">${esc(c.precautions || "-")}</span></div>
          <div class="kv"><span class="k">환자</span><span class="v">${esc(c.patient_name)} · ${esc(c.patient_gender)} · ${esc(c.patient_age)}</span></div>
          <hr class="hr">
          <div class="quote-total"><b>일급 (고정)</b><span class="amt">${wonW(rate)}</span></div>
        </div>
        <div class="demo-note">${demoBadge()} 체험용 간병 구인입니다. 일급은 관리자 등록 기준으로 변경할 수 없습니다.</div>`;
    }
    const nav = step === 1 ? "" : `<div class="fixed-bottom" style="display:flex;gap:10px">
        <button class="btn" style="flex:1" onclick="cgPrev()">이전</button>
        ${step < 4 ? `<button class="btn primary" style="flex:2" onclick="cgNext()">다음 단계</button>`
          : `<button class="btn primary" style="flex:2" id="cgSubmitBtn" onclick="submitGig()">체험 간병 구인 등록</button>`}
      </div>`;
    return `<div class="screen">
      ${topbar("간병구인", { back: true })}
      ${cgBar(step)}
      <div class="scroll" style="padding-bottom:120px">${body}</div>
      ${nav}
    </div>`;
  });

  window.submitGig = async () => {
    const c = cgRead();
    try {
      const r = await POST("/api/gigs", {
        start_date: c.start, end_date: c.end, start_time: c.start_time, end_time: c.end_time,
        place: c.place, hospital: c.hospital, address: c.address, ward: c.ward, room: c.room,
        shift: c.shift, care_scope: c.scope, precautions: c.precautions, note: c.note,
        patient_name: c.patient_name, patient_gender: c.patient_gender, patient_age: c.patient_age, daily_rate: 150000,
      });
      App.lastGig = r.gig; App.recommended = r.recommended; App.cg = null; App.go("caregigd");
    } catch (e) { toast(e.message); }
  };

  App.def("caregigd", async () => `<div class="screen">
    <div class="scroll" style="text-align:center;padding-top:34px">
      <div style="font-size:54px">🧑‍⚕️</div>
      <div class="h2 mt12">간병구인 등록이<br>완료되었습니다.</div>
      <p class="muted small mt8">24시간 내에 지원자를 확정해주세요.</p>
      <button class="btn primary block mt16" onclick="App.go('main')">확인</button>
      <div class="section-title" style="text-align:left">추천 매니저 <span class="badge">Best</span></div>
      ${(App.recommended || []).map(m => mgrCard(m)).join("")}
    </div></div>`);

  /* ---------- cards & coupons ---------- */
  App.def("cards", async () => {
    const r = await GET("/api/cards");
    return `<div class="screen">
      ${topbar("결제수단 관리", { back: true })}
      <div class="scroll">
        <p class="muted small">카드를 등록하면 빠르고 편하게 결제가 가능합니다.</p>
        <div class="row between mt16"><b>등록 카드 ${r.cards.length}개</b><button class="btn xs primary" onclick="App.go('cardadd')">카드 등록</button></div>
        ${r.cards.map(c => `<div class="card mt12">
          <div class="row between"><div><b>${esc(c.brand)}</b><div class="small muted mt8">${esc(c.number)}</div><div class="tiny muted">${esc(c.exp)} · ${esc(c.card_type)}</div></div>
            ${c.is_default ? '<span class="badge">기본</span>' : ""}</div>
          <button class="btn xs danger mt12" onclick="deleteCard(${c.id})">삭제</button>
        </div>`).join("") || '<div class="card soft mt12">카드를 등록해주세요</div>'}
      </div></div>`;
  });
  window.deleteCard = async (cid) => {
    if (!(await confirmBox("카드 삭제", "이 카드를 삭제하시겠습니까?", "삭제", true))) return;
    try { await DEL(`/api/cards/${cid}`); toast("삭제되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  const cardForm = (next) => `<div class="card brand" style="padding:20px;border-radius:18px;background:linear-gradient(140deg,#2B2B33,#4A4A57);color:#fff;border:0">
      <div class="row between"><b style="font-size:16px" id="cardBrand">카드 선택</b><span class="tiny">${"개인"}</span></div>
      <div class="mt16" style="letter-spacing:2px;font-size:17px" id="cardNum">•••• •••• •••• ••••</div>
      <div class="row between mt16"><div><div class="tiny" style="opacity:.6">Card Holder</div><div class="small">${esc(App.me?.name || "")}</div></div>
        <div><div class="tiny" style="opacity:.6">Expired</div><div class="small" id="cardExp">MM/YY</div></div></div>
    </div>
    <div class="field mt16"><label>카드번호</label><input class="input" id="cfNum" inputmode="numeric" maxlength="19" placeholder="0000 0000 0000 0000" oninput="cardInput(this)"></div>
    <div class="field"><label>유효기간</label><input class="input" id="cfExp" placeholder="MM/YY" maxlength="5" oninput="expInput(this)"></div>
    <div class="field"><label>카드 구분</label><div class="seg"><button class="on" onclick="this.parentNode.querySelectorAll('button').forEach(b=>b.classList.remove('on'));this.classList.add('on')">개인</button>
      <button onclick="this.parentNode.querySelectorAll('button').forEach(b=>b.classList.remove('on'));this.classList.add('on')">법인</button></div></div>
    <button class="btn primary block mt16" onclick="saveCard('${next}')">카드 등록하기</button>`;

  App.def("cardreg", async () => `<div class="screen">
    ${topbar("카드 등록", { back: true })}
    <div class="scroll">
      <p class="muted small">병원동행 예약을 위해 결제수단을 등록해주세요. 나중에 등록해도 됩니다.</p>
      <div class="mt16">${cardForm("done")}</div>
      <button class="btn block mt8" onclick="App.go('signupdone')">나중에 등록하기</button>
    </div></div>`);

  App.def("cardadd", async () => `<div class="screen">${topbar("카드 등록", { back: true })}
    <div class="scroll">${cardForm("back")}</div></div>`);

  window.cardInput = (el) => {
    const d = el.value.replace(/\D/g, "").slice(0, 16);
    el.value = d.replace(/(.{4})/g, "$1 ").trim();
    const n = $("#cardNum"); if (n) n.textContent = el.value.padEnd(19, "•").replace(/•(?=.*•)/g, "•");
    const brands = { "4": "하나카드", "5": "롯데카드", "9": "ADRBank", "3": "삼성카드", "8": "국민카드" };
    const b = $("#cardBrand"); if (b && brands[d[0]]) b.textContent = brands[d[0]];
  };
  window.expInput = (el) => {
    let d = el.value.replace(/\D/g, "").slice(0, 4);
    if (d.length >= 3) d = d.slice(0, 2) + "/" + d.slice(2);
    el.value = d;
    const e = $("#cardExp"); if (e) e.textContent = d || "MM/YY";
  };
  window.saveCard = async (next) => {
    try {
      await POST("/api/cards", { number: $("#cfNum").value, exp: $("#cfExp").value, card_type: "개인" });
      await App.loadMe(true); toast("카드가 등록되었습니다.");
      if (next === "done") App.go("signupdone"); else App.go("cards");
    } catch (e) { toast(e.message); }
  };

  App.def("coupons", async () => {
    const r = await GET("/api/coupons");
    return `<div class="screen">
      ${topbar("쿠폰함", { back: true, right: `<button class="icon" onclick="App.go('bookingnew')">✕</button>` })}
      <div class="scroll">
        <div class="input-row"><input class="input" id="cpCode" placeholder="쿠폰번호를 입력하세요"><button class="btn" onclick="registerCoupon()">등록</button></div>
        <div class="section-title">보유 쿠폰 ${r.coupons.filter(c => !c.used).length}장</div>
        ${r.coupons.filter(c => !c.used).map(c => `<div class="card mb12">
          <div class="row between"><div><b>${esc(c.title)}</b><div class="tiny muted mt8">${c.discount_type === "percent" ? c.discount_value + "% 할인" : wonW(c.discount_value) + " 할인"} · 최소 ${wonW(c.min_amount)}</div>
            <div class="tiny muted">${esc(c.code)} · ${esc((c.expires_at || "").slice(0, 10))}까지</div></div>
            <button class="btn xs primary" onclick='applyCoupon(${JSON.stringify(c)})'>적용</button></div></div>`).join("") || '<div class="empty"><span class="ic">🎟</span>등록된 쿠폰이 없습니다.</div>'}
        <p class="tiny muted">데모 쿠폰번호: WELCOME5 (5,000원 할인), CARE10 (10% 할인)</p>
      </div></div>`;
  });
  window.registerCoupon = async () => {
    try { await POST("/api/coupons/register", { code: $("#cpCode").value }); toast("쿠폰이 등록되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };
  window.applyCoupon = (c) => {
    if (!App.draft) App.draft = newDraft();
    App.draft.coupon = c;
    toast("쿠폰이 적용되었습니다."); App.go("bookingnew");
  };

  App.start();
})();
