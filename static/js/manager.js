/* protector — 매니저 앱 */
(function () {
  App.home = "main";
  const statusCls = (s) => ({ received: "warn", matched: "info", in_progress: "ok", completed: "gray", cancelled: "danger" }[s] || "gray");

  /* ---------- onboarding ---------- */
  App.def("onboard", async () => {
    const slide = App.slide || 0;
    const data = [
      ["🤝", "나에게 맞는 매칭 서비스", "내 지역, 내 일정에 맞는 병원동행·간병 구인을 받아보세요."],
      ["💰", "정확한 보상 제공", "수수료와 인센티브가 투명하게 정산됩니다."],
      ["🙋", "앱 내 커뮤니티", "매니저끼리 노하우를 나누는 커뮤니티."],
    ];
    const [icon, title, sub] = data[slide];
    return `<div class="screen"><div class="onboard">
      <div class="art"><div class="big">${icon}</div><div style="position:absolute;top:22px;left:22px;font-weight:900;color:var(--brand);font-size:20px">protector</div></div>
      <div class="copy"><div class="h1 pre">${title}</div><p class="muted mt12">${sub}</p></div>
      <div class="dots">${data.map((_, i) => `<i class="${i === slide ? "on" : ""}"></i>`).join("")}</div>
      <div class="pad"><button class="btn primary block" onclick="${slide < 2 ? `App.slide=${slide + 1};App.render()` : "App.go('permission')"}">시작하기</button>
        <div class="center mt12"><button class="tiny muted" style="border:0;background:none" onclick="App.go('login')">건너뛰기</button></div></div>
    </div></div>`;
  });

  App.def("permission", async () => `<div class="screen">
    <div class="scroll no-nav" style="display:flex;flex-direction:column;justify-content:center">
      <div class="center" style="font-size:46px">📍</div>
      <div class="h2 center mt16">매니저 앱 이용을 위해<br>아래 접근 권한 허용이 필요해요</div>
      <p class="muted small center mt8">선택 접근 권한에 동의하지 않아도 서비스 이용이 가능해요.</p>
      <div class="card mt24">
        <div class="row between" style="padding:10px 0"><div><b>알림</b><div class="tiny muted">서비스 이용안내 알림 제공에 필요</div></div><span class="badge gray">선택</span></div>
        <hr class="hr" style="margin:4px 0">
        <div class="row between" style="padding:10px 0"><div><b>위치</b><div class="tiny muted">동행 서비스 제공 시에 필요</div></div><span class="badge gray">선택</span></div>
        <hr class="hr" style="margin:4px 0">
        <div class="row between" style="padding:10px 0"><div><b>카메라, 사진</b><div class="tiny muted">커뮤니티, 서류 촬영을 위한 권한 허용</div></div><span class="badge gray">선택</span></div>
      </div>
      <button class="btn primary block mt24" onclick="App.go('login')">동의하기</button>
    </div></div>`);

  /* ---------- main feed ---------- */
  App.def("main", async (args, raw) => {
    const type = new URLSearchParams((raw.split("?")[1]) || "").get("type") || App.feedType || "walk";
    App.feedType = type;
    const r = await GET(`/api/manager/feed?type=${type}`);
    const me = App.me;
    return `<div class="screen">
      ${mgrHeader(type)}
      <div class="scroll" style="padding:0 0 96px">
        <div class="pad" style="padding-bottom:8px">
          <div class="row between">
            <div class="row" style="gap:6px"><span class="badge info">현위치</span><b class="small">${esc(r.my_region || "서울시 동작구")}</b></div>
            <button class="tiny" style="border:0;background:none;color:var(--brand);font-weight:700" onclick="changeRegion()">변경</button>
          </div>
          ${r.active ? `<div class="card mt12" style="border-color:var(--brand-soft);cursor:pointer" onclick="App.go('progress/${r.active.id}')">
            <div class="row between"><span class="badge ok">병원동행 이용중</span><span class="tiny muted">${esc(r.active.patient?.name || "성춘향")} 님</span></div>
            <b class="small mt8" style="display:block">${esc(r.active.booking_date)} ${esc(r.active.depart_time)} · ${esc(r.active.from_addr)}</b></div>` : ""}
          ${r.upcoming ? `<div class="card mt12" style="cursor:pointer" onclick="App.go('mbooking/${r.upcoming.id}')">
            <div class="row between"><span class="badge">다가오는 병원동행</span><span class="badge gray">D-${r.upcoming.d_day}</span></div>
            <b class="small mt8" style="display:block">${esc(r.upcoming.booking_date)} ${esc(r.upcoming.depart_time)} · ${esc(r.upcoming.patient?.name || "")} 님</b></div>` : ""}
        </div>
        <div class="pad" style="padding-top:4px">
          ${r.items.length ? r.items.map(it => type === "care" ? `
            <div class="card mb12" onclick="App.go('job/care/${it.id}')">
              <div class="row between"><span class="badge gray">간병구인</span><span class="tiny muted">${it.distance_km}km</span></div>
              <b class="small mt8" style="display:block">${esc(it.patient_name)} 님 · ${esc(it.patient_gender)} ${esc(it.patient_age)}</b>
              <div class="row small muted mt8" style="gap:6px">📍 ${esc(it.address || it.hospital)}</div>
              <div class="row small muted mt8" style="gap:6px">📅 ${esc(it.start_date)} ~ ${esc(it.end_date)}</div>
              <div class="row small muted mt8" style="gap:6px">⏰ ${esc(it.start_time)} ~ ${esc(it.end_time)} · 일급 ${won(it.daily_rate)}원</div>
              <hr class="hr"><div class="row between"><button class="tiny" style="border:0;background:none" onclick="event.stopPropagation();hideJob('care',${it.id})">다시 보지 않기</button>
                <div class="row" style="gap:8px">${it.applied ? '<span class="badge ok">지원완료</span>' : ""}<button class="btn xs line" onclick="event.stopPropagation();App.go('job/care/${it.id}')">자세히 보기</button></div></div>
            </div>` : `
            <div class="card mb12" onclick="App.go('job/walk/${it.id}')">
              <div class="row between"><span class="badge gray">병원동행</span><span class="tiny muted">${it.distance_km}km</span></div>
              <b class="small mt8" style="display:block">${esc(it.patient_name)} 님</b>
              <div class="row small muted mt8" style="gap:6px">📍 ${esc(it.from_addr)}</div>
              <div class="row small muted mt8" style="gap:6px">📅 ${esc(it.booking_date)}</div>
              <div class="row small muted mt8" style="gap:6px">⏰ ${esc(it.depart_time)} · ${it.care_hours}시간 · 예상수익 ${won(it.estimated_income)}원</div>
              <hr class="hr"><div class="row between"><button class="tiny" style="border:0;background:none" onclick="event.stopPropagation();hideJob('walk',${it.id})">다시 보지 않기</button>
                <div class="row" style="gap:8px">${it.applied ? '<span class="badge ok">지원완료</span>' : ""}<button class="btn xs line" onclick="event.stopPropagation();App.go('job/walk/${it.id}')">자세히 보기</button></div></div>
            </div>`).join("") : `<div class="empty"><span class="ic">🔍</span>${esc(r.my_region)} 지역에 지원 가능한 구인이 없습니다.</div>`}
        </div>
      </div>
      ${tabbar("main")}
    </div>`;
  });

  window.changeRegion = async () => {
    if (!(await GET("/api/manager/feed")).region_change_allowed) return toast("활동 지역 변경이 관리자에 의해 제한되었습니다.");
    const regions = ["서울", "경기", "인천", "부산", "대구", "광주", "대전", "강원", "충북", "전북", "경북", "경남", "제주"];
    const o = overlay(`<div class="h3 mb12">활동 지역 변경</div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px">${regions.map(rg => `<button class="btn sm" onclick="setRegion('${rg}')">${rg}</button>`).join("")}</div>
      <button class="btn block mt16" onclick="closeOverlays()">취소</button>`, "center");
  };
  window.setRegion = async (region) => {
    try { await PATCH("/api/manager/profile", { region }); closeOverlays(); toast(region + " 지역으로 변경되었습니다."); App.render(); } catch (e) { toast(e.message); }
  };
  window.hideJob = async (kind, id) => {
    try { await POST(`/api/manager/jobs/${kind}/${id}/hide`); toast("목록에서 숨겼습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  /* ---------- job detail ---------- */
  const mgrCredBadges = (m) => m ? `${credBadge(m.credential_status, m.credential_label, m.credential_is_demo, "자격")}${credBadge(m.insurance_status, m.insurance_label, m.insurance_is_demo, "보험")}` : "";
  App.def("job", async ([kind, jid]) => {
    const r = await GET(`/api/manager/jobs/${kind}/${jid}`);
    const j = r.job;
    if (kind === "care") {
      return `<div class="screen">
        ${mgrHeader("care")}
        <div class="scroll">
          <div class="row between"><span class="badge gray">간병 구인</span><span class="tiny muted">${esc(j.code)}</span></div>
          <div class="h2 mt8">${esc(j.patient_name)} 님 간병</div>
          <div class="card mt16">
            <div class="kv"><span class="k">간병 기간</span><span class="v">${esc(j.start_date)} ~ ${esc(j.end_date)}</span></div>
            <div class="kv"><span class="k">교대 시간</span><span class="v">${esc(j.shift_label || "-")} · ${esc(j.start_time)} ~ ${esc(j.end_time)}</span></div>
            <div class="kv"><span class="k">병동 / 병실</span><span class="v">${esc(j.ward || "-")} · ${esc(j.room || "-")}</span></div>
            <div class="kv"><span class="k">간병 장소</span><span class="v">${esc(j.place)} ${esc(j.hospital || "")}<br>${esc(j.address)}</span></div>
            <div class="kv"><span class="k">돌봄 범위</span><span class="v">${(j.care_scope_labels || []).length ? j.care_scope_labels.map(x => `<span class="badge info" style="margin:2px">${esc(x)}</span>`).join("") : "-"}</span></div>
            <div class="kv"><span class="k">급여</span><span class="v">${wonW(j.daily_rate)} / 일</span></div>
            <div class="kv"><span class="k">환자 정보</span><span class="v">${esc(j.patient_gender)} · ${esc(j.patient_age)}</span></div>
            <div class="kv"><span class="k">기타 주의사항</span><span class="v">${esc(j.precautions || j.note || "-")}</span></div>
          </div>
          <div class="card brand mt12"><div class="tiny muted">예상 수익금은 정산 시 수수료가 차감된 금액으로 지급됩니다. <span class="demo-badge">체험용</span></div></div>
          <div class="demo-note">선착순 바로 수락 — 여러 명이 동시에 수락하면 <b>한 명만</b> 확정됩니다. 같은 시간대에 다른 확정 일정이 있으면 수락할 수 없어요.</div>
          <button class="btn primary block mt16" ${j.applied && j.status !== "received" ? "disabled" : ""} onclick="acceptJob('care', ${j.id})">이 구인 바로 수락하기</button>
          <button class="btn block mt8" ${j.applied ? "disabled" : ""} onclick="applyJob('care', ${j.id})">${j.applied ? "지원 완료" : "지원하기 (보호자가 선택)"}</button>
          <button class="btn block mt8" onclick="openChat(${j.guardian?.id}, null)">채팅</button>
        </div>
        ${tabbar("main")}
      </div>`;
    }
    return `<div class="screen">
      ${mgrHeader("walk")}
      <div class="scroll">
        <div class="row between"><span class="badge gray">동행 구인</span><span class="tiny muted">${esc(j.code)}</span></div>
        <div class="h2 mt8">${esc(j.patient_name)} 님 병원동행</div>
        <div class="card mt16">
          <div class="kv"><span class="k">출발지</span><span class="v">${esc(j.from_addr)}</span></div>
          <div class="kv"><span class="k">도착지</span><span class="v">${esc(j.to_addr)}</span></div>
          <div class="kv"><span class="k">귀가지</span><span class="v">${esc(j.home_addr)}</span></div>
          <div class="kv"><span class="k">예약일시</span><span class="v">${esc(j.booking_date)} ${esc(j.depart_time)}</span></div>
          <div class="kv"><span class="k">이용시간</span><span class="v">${j.care_hours}시간</span></div>
          <div class="kv"><span class="k">휠체어</span><span class="v">${esc(j.wheelchair)}</span></div>
          <div class="kv"><span class="k">요청사항</span><span class="v">${esc(j.request_note || "-")}</span></div>
          <div class="kv"><span class="k">예상 수익금</span><span class="v pink">${wonW(j.estimated_income)}</span></div>
        </div>
        <div class="demo-note">선착순 바로 수락 — 여러 명이 동시에 수락하면 <b>한 명만</b> 확정됩니다. 같은 시간대에 다른 확정 일정이 있으면 수락할 수 없어요.</div>
        <button class="btn primary block mt16" ${j.applied && j.status !== "received" ? "disabled" : ""} onclick="acceptJob('walk', ${j.id})">이 구인 바로 수락하기</button>
        <button class="btn block mt8" ${j.applied ? "disabled" : ""} onclick="applyJob('walk', ${j.id})">${j.applied ? "지원 완료" : "지원하기 (보호자가 선택)"}</button>
        <button class="btn block mt8" onclick="openChat(${j.guardian?.id}, null)">채팅</button>
      </div>
      ${tabbar("main")}
    </div>`;
  });

  window.applyJob = async (kind, id) => {
    if (!(await confirmBox("지원하기", "이 구인에 지원하시겠습니까? 지원 후 보호자가 확정하면 예약이 확정됩니다.", "지원하기"))) return;
    try { await POST(`/api/manager/jobs/${kind}/${id}/apply`); toast("지원이 완료되었습니다."); App.go("history"); } catch (e) { toast(e.message); }
  };
  window.acceptJob = async (kind, id) => {
    if (!(await confirmBox("바로 수락", "이 구인을 바로 수락하시겠습니까?\n동시에 여러 명이 수락하면 한 명만 확정됩니다.", "수락하기"))) return;
    try {
      await POST(`/api/manager/jobs/${kind}/${id}/accept`);
      toast("구인을 수락했습니다. 도우미가 확정되었어요.");
      App.go("history");
    } catch (e) { toast(e.message, 3200); App.render(); }
  };

  /* ---------- booking detail / progress ---------- */
  App.def("mbooking", async ([bid]) => {
    const r = await GET(`/api/bookings/${bid}`);
    const b = r.booking;
    const ck = r.checkin;
    const tl = r.timeline || [];
    return `<div class="screen">
      ${mgrHeader("walk")}
      <div class="scroll">
        <div class="row between"><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span><span class="tiny muted">${esc(b.code)}</span></div>
        <div class="h2 mt8">${esc(b.patient_name)} 님 예약정보</div>
        <div class="card mt16">
          <div class="kv"><span class="k">출발지</span><span class="v">${esc(b.from_addr)}</span></div>
          <div class="kv"><span class="k">도착지</span><span class="v">${esc(b.to_addr)}</span></div>
          <div class="kv"><span class="k">예약일시</span><span class="v">${esc(b.booking_date)} ${esc(b.depart_time)}</span></div>
          <div class="kv"><span class="k">이용시간</span><span class="v">${b.care_hours}시간</span></div>
          <div class="kv"><span class="k">휠체어</span><span class="v">${esc(b.wheelchair)}</span></div>
          <div class="kv"><span class="k">요청사항</span><span class="v">${esc(b.request_note || "-")}</span></div>
          <div class="kv"><span class="k">예상 수익금</span><span class="v pink">${wonW(Math.round(b.amount * 0.9))}</span></div>
          <div class="kv"><span class="k">보호자</span><span class="v">${esc(b.guardian?.name || "")} ${esc(b.guardian?.phone || "")}</span></div>
        </div>
        ${ck ? `<div class="checkin-box mt12">✅ 현장 체크인 완료 · ${esc(String(ck.at).slice(11, 16))} (${esc(ck.method_label)})</div>` : `<div class="checkin-box todo mt12">🕒 현장 체크인이 필요해요. 진행 화면에서 코드/GPS로 체크인하세요.</div>`}
        ${b.status === "matched" ? `<div class="card brand mt12"><b class="small">동행 당일 ${esc(b.depart_time)}까지 출발지로 이동해주세요.</b>
          <div class="tiny muted mt8">도착하면 아래 '현장 체크인' 후 '진행 시작'을 눌러주세요.</div></div>
          <button class="btn primary block mt16" onclick="App.go('progress/${b.id}')">진행 시작 · 현장 체크인</button>` : ""}
        ${b.status === "in_progress" ? `<button class="btn primary block mt16" onclick="App.go('progress/${b.id}')">진행 상세</button>
        <button class="btn block mt8" onclick="shareLocation(${b.id})">📍 내 실제 위치 공유하기</button>
        <div class="tiny muted mt8" id="locShareMsg">${App.lastSharedLoc && App.lastSharedLoc.bid === b.id ? "마지막 공유: " + esc(coordText(App.lastSharedLoc)) : "보호자가 실시간 화면에서 확인할 수 있어요."}</div>` : ""}
        ${b.status === "completed" ? `<div class="card mt12"><b class="small">가족 알림 타임라인</b>${tl.map(t => `<div class="timeline-item ${t.done ? "done" : ""}"><div class="dot">${t.done ? "✓" : "○"}</div><div class="grow"><b class="small">${esc(t.label)}</b><div class="when">${t.at ? esc(String(t.at).slice(0, 16)) : "예정"}</div></div></div>`).join("")}</div>
          <button class="btn block mt12" onclick="App.go('progress/${b.id}')">진료 리포트 작성 · 보기</button>` : ""}
        <button class="btn block mt8" onclick="openChat(${b.guardian_id}, ${b.id})">채팅</button>
        <button class="btn danger block mt12" onclick="App.sosBookingId=${b.id};openSos()">🆘 긴급 SOS (체험용)</button>
        ${["matched"].includes(b.status) ? `<button class="btn danger block mt12" onclick="managerCancel(${b.id})">예약 취소</button>` : ""}
      </div>
      ${tabbar("history")}
    </div>`;
  });

  App.def("progress", async ([bid]) => {
    const r = await GET(`/api/bookings/${bid}`);
    const b = r.booking;
    const ck = r.checkin;
    const rep = r.report;
    const steps = [["pickup", "출발(픽업)", b.pickup_at], ["arrived", "병원 도착", b.arrive_at], ["exam_start", "진료 시작", b.exam_start_at], ["exam_end", "진료 완료", b.exam_end_at], ["returned", "귀가 완료", b.return_at]];
    const next = steps.find(s => !s[2]);
    const step = !next ? "done" : next[0];
    App.sosBookingId = b.id;
    const med = (k) => (rep && rep[k]) || "";
    return `<div class="screen">
      <div class="topbar" style="background:linear-gradient(180deg,#8ADDC8,#74D3BB);color:#08392E">
        <button class="icon" style="color:#08392E" onclick="App.go('mbooking/${b.id}')">‹</button><div class="title" style="color:#08392E">진행상세</div>
        <button class="icon" onclick="openChat(${b.guardian_id}, ${b.id})">💬</button></div>
      <div class="scroll" style="padding-top:14px">
        <div class="row between"><b>${esc(b.patient_name)} 님</b><span class="badge ${statusCls(b.status)}">${esc(b.status_label)}</span></div>
        <div class="small muted mt8">${esc(b.booking_date)} ${esc(b.depart_time)} · ${b.care_hours}시간</div>
        <div class="card mt12">
          <div class="kv"><span class="k">출발지</span><span class="v">${esc(b.from_addr)}</span></div>
          <div class="kv"><span class="k">도착지</span><span class="v">${esc(b.to_addr)}</span></div>
          <div class="kv"><span class="k">요청사항</span><span class="v">${esc(b.request_note || "-")}</span></div>
        </div>
        <div class="section-title">현장 체크인 <span class="demo-badge">체험용</span></div>
        ${ck ? `<div class="checkin-box">✅ 체크인 완료 · ${esc(String(ck.at).slice(11, 16))} (${esc(ck.method_label)})</div>`
          : `<div class="card"><div class="field" style="margin:0"><label>보호자가 알려준 현장 인증 코드 (4자리)</label><div class="input-row"><input class="input" id="ckCode" inputmode="numeric" maxlength="4" placeholder="0000"><button class="btn primary" onclick="doCheckin(${b.id},'code')">코드 체크인</button></div></div>
             <button class="btn block mt12" onclick="doCheckin(${b.id},'gps')">📍 실제 GPS 체크인 (현재 위치)</button></div>`}
        <div class="section-title">실제 위치 공유</div>
        <div class="card">
          <div class="small muted">브라우저 GPS로 받은 실제 좌표를 보호자에게 보냅니다. 허용을 눌러주세요.</div>
          <div class="row mt12" style="gap:8px">
            <button class="btn primary grow" onclick="shareLocation(${b.id})">📍 지금 위치 공유</button>
            <button class="btn grow" onclick="toggleLocationWatch(${b.id})">${App.locWatch ? "자동 공유 중지" : "자동 공유 시작"}</button>
          </div>
          <div class="tiny muted mt8" id="locShareMsg">${App.lastSharedLoc && App.lastSharedLoc.bid === b.id ? "마지막 공유: " + esc(coordText(App.lastSharedLoc)) : "아직 공유한 위치가 없어요."}</div>
        </div>
        <div class="section-title">진행 단계 <span class="demo-badge">체험용 알림톡</span></div>
        <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:4px">
          ${steps.map(([k, l, t]) => `<div class="center card" style="padding:8px 2px;background:${t ? "var(--brand-tint, #F1FBF7)" : "#fff"}">
              <div style="font-size:13px;color:${t ? "var(--brand)" : "#CCC"}">${t ? "●" : "○"}</div><div class="tiny ${t ? "bold" : ""}">${l}</div>
              <div class="tiny muted">${esc((t || "").slice(11, 16)) || "-"}</div></div>`).join("")}
        </div>
        ${step === "pickup" ? `<button class="btn primary block mt12" onclick="setStep(${b.id},'pickup')">환자 픽업 완료 (출발)</button>` : ""}
        ${step === "arrived" ? `<button class="btn primary block mt12" onclick="setStep(${b.id},'arrived')">병원 도착 완료</button>` : ""}
        ${step === "exam_start" ? `<button class="btn primary block mt12" onclick="setStep(${b.id},'exam_start')">진료 시작</button>` : ""}
        ${step === "exam_end" ? `<button class="btn primary block mt12" onclick="setStep(${b.id},'exam_end')">진료 완료</button>` : ""}
        ${step === "returned" ? `<button class="btn primary block mt12" onclick="setStep(${b.id},'returned')">귀가 완료</button>
          <button class="btn block mt8" onclick="returnError(${b.id})">귀가 오류 접수</button>` : ""}
        ${step === "done" ? `<div class="card brand mt12"><b>동행이 완료되었습니다.</b><div class="tiny muted mt8">보호자 확인 후 수익금이 지급됩니다.</div></div>` : ""}
        <div class="field mt16"><label>진료 특이사항 (간단 메모)</label><textarea class="input" id="clinicalNote" style="min-height:70px" placeholder="특이사항을 입력해주세요." onblur="saveNote(${b.id})">${esc(b.clinical_note || "")}</textarea></div>

        <div class="section-title">진료 3줄 요약 리포트 <span class="demo-badge">체험용</span></div>
        <div class="card">
          <div class="field"><label>① 진료 핵심 메모 (최대 3줄)</label><textarea class="input" id="rpSummary" style="min-height:96px" placeholder="1줄에 하나씩, 최대 3줄까지 입력하세요.">${esc((rep && rep.lines || []).join("\n"))}</textarea></div>
          <div class="field"><label>② 다음 주의사항</label><textarea class="input" id="rpPrec" style="min-height:70px" placeholder="복약·식사·주의사항">${esc((rep && rep.precautions) || "")}</textarea></div>
          <div class="row" style="gap:10px">
            <div class="field grow"><label>다음 외래 예약일</label><input class="input" type="date" id="rpNext" value="${esc((rep && rep.next_visit_date) || "")}"></div>
          </div>
          <div class="row" style="gap:8px">
            <div class="field grow"><label>아침 복약</label><input class="input" type="time" id="rpMedM" value="${esc(med("med_morning"))}"></div>
            <div class="field grow"><label>점심 복약</label><input class="input" type="time" id="rpMedL" value="${esc(med("med_lunch"))}"></div>
            <div class="field grow"><label>저녁 복약</label><input class="input" type="time" id="rpMedE" value="${esc(med("med_evening"))}"></div>
          </div>
          <div class="field"><label>③ 처방전·영수증·예약증 사진 (최대 6장 · 장당 5MB)</label>
            <input class="input" type="file" id="rpPhotos" accept="image/jpeg,image/png,image/webp,image/gif" multiple>
            <div class="input-row mt8"><select class="input" id="rpKind" style="max-width:160px"><option value="prescription">처방전</option><option value="receipt">영수증</option><option value="appointment">예약증</option></select>
              <span class="tiny muted">선택한 종류로 올려요</span></div>
            <div class="tiny muted mt8">JPG·PNG·GIF·WEBP 이미지 파일만 업로드됩니다. (실제 이미지인지 서버에서 검증)</div></div>
          <button class="btn primary block" onclick="submitReport(${b.id})">${rep ? "리포트 수정 저장" : "리포트 등록"}</button>
          <div class="demo-note">체험용 리포트 — 로컬 uploads 폴더에만 저장되며 실제 병원/약국 연동은 없습니다.</div>
        </div>
        <button class="btn danger block mt12" onclick="openSos()">🆘 긴급 SOS (체험용)</button>
        <button class="btn block mt8" onclick="openChat(${b.guardian_id}, ${b.id})">보호자와 채팅</button>
      </div>
    </div>`;
  });

  window.doCheckin = async (bid, method) => {
    try {
      let payload = { method };
      if (method === "code") payload = { method: "code", code: ($("#ckCode")?.value || "").trim() };
      if (method === "gps") { const loc = await getRealLocation(); payload = { method: "gps", lat: loc.lat, lng: loc.lng, accuracy: loc.accuracy }; }
      await POST(`/api/manager/bookings/${bid}/checkin`, payload);
      toast("현장 체크인 완료되었습니다."); App.render();
    } catch (e) { toast(e.message, 3000); }
  };
  window.submitReport = async (bid) => {
    const lines = ($("#rpSummary")?.value || "").split("\n").map(x => x.trim()).filter(Boolean);
    if (!lines.length) return toast("진료 핵심 메모를 1줄 이상 입력해주세요.");
    if (lines.length > 3) return toast("진료 핵심 메모는 최대 3줄까지 입력할 수 있어요.");
    const fd = new FormData();
    fd.append("summary", lines.join("\n"));
    fd.append("precautions", $("#rpPrec")?.value || "");
    if ($("#rpNext")?.value) fd.append("next_visit_date", $("#rpNext").value);
    if ($("#rpMedM")?.value) fd.append("med_morning", $("#rpMedM").value);
    if ($("#rpMedL")?.value) fd.append("med_lunch", $("#rpMedL").value);
    if ($("#rpMedE")?.value) fd.append("med_evening", $("#rpMedE").value);
    const files = Array.from($("#rpPhotos")?.files || []);
    const kind = $("#rpKind")?.value || "prescription";
    files.forEach(f => { fd.append("photos", f, f.name); fd.append("photo_kinds", kind); });
    try {
      const res = await fetch(`/api/manager/bookings/${bid}/report`, { method: "POST", body: fd, credentials: "same-origin" });
      const j = await res.json();
      if (!res.ok || !j.ok) throw new Error(j.message || "리포트 저장에 실패했습니다.");
      toast("진료 요약 리포트가 저장되었습니다."); App.render();
    } catch (e) { toast(e.message, 3000); }
  };

  window.setStep = async (bid, step) => {
    const note = $("#clinicalNote")?.value;
    const labels = { pickup: "출발(픽업) 완료", arrived: "병원 도착 완료", exam_start: "진료 시작 처리", exam_end: "진료 완료 처리", returned: "귀가 완료 처리" };
    try {
      if (note !== undefined) await POST(`/api/manager/bookings/${bid}/status`, { status: "note", note });
      await POST(`/api/manager/bookings/${bid}/status`, { status: step });
      shareLocation(bid, true).catch(() => {}); // 단계 변경 시 실제 위치도 함께 공유(실패해도 진행은 유지)
      toast((labels[step] || "처리되었습니다.") + " · 가족 알림톡(체험용) 기록됨");
      App.render();
    } catch (e) { toast(e.message); }
  };
  window.saveNote = async (bid) => {
    try { await POST(`/api/manager/bookings/${bid}/status`, { status: "note", note: $("#clinicalNote").value }); toast("특이사항이 저장되었습니다."); } catch (e) { toast(e.message); }
  };
  window.returnError = async (bid) => {
    const reason = await promptBox("귀가 오류 접수", { multiline: true, placeholder: "귀가 오류 사유를 입력해주세요.", okLabel: "접수" });
    if (!reason) return;
    try { await POST(`/api/manager/bookings/${bid}/return-error`, { reason }); toast("접수되었습니다."); App.go("main"); } catch (e) { toast(e.message); }
  };
  window.managerCancel = async (bid) => {
    const reason = await promptBox("예약 취소", { multiline: true, placeholder: "취소 사유를 입력해주세요.", hint: "매니저 사정으로 취소하면 보호자에게 100% 환불되고 패널티 1회가 부과됩니다.", okLabel: "예약 취소" });
    if (!reason) return;
    try { await POST(`/api/manager/bookings/${bid}/cancel`, { reason }); toast("취소되었습니다. 보호자 전액 환불 및 대체 매칭이 진행됩니다."); App.go("history"); } catch (e) { toast(e.message); }
  };

  /* ---------- care detail ---------- */
  App.def("care", async ([gid]) => {
    const r = await GET(`/api/gigs/${gid}`);
    const g = r.gig;
    return `<div class="screen">
      ${mgrHeader("care")}
      <div class="scroll">
        <div class="row between"><span class="badge ${statusCls(g.status)}">${esc(g.status_label)}</span><span class="tiny muted">${esc(g.code)}</span></div>
        <div class="h2 mt8">간병 상세</div>
        <div class="card mt16">
          <div class="kv"><span class="k">간병 기간</span><span class="v">${esc(g.start_date)} ~ ${esc(g.end_date)}</span></div>
          <div class="kv"><span class="k">교대 시간</span><span class="v">${esc(g.shift_label || "-")} · ${esc(g.start_time)} ~ ${esc(g.end_time)}</span></div>
          <div class="kv"><span class="k">병동 / 병실</span><span class="v">${esc(g.ward || "-")} · ${esc(g.room || "-")}</span></div>
          <div class="kv"><span class="k">간병 장소</span><span class="v">${esc(g.place)} ${esc(g.hospital || "")}</span></div>
          <div class="kv"><span class="k">돌봄 범위</span><span class="v">${(g.care_scope_labels || []).length ? g.care_scope_labels.map(x => `<span class="badge info" style="margin:2px">${esc(x)}</span>`).join("") : "-"}</span></div>
          <div class="kv"><span class="k">일급</span><span class="v">${wonW(g.daily_rate)}</span></div>
          <div class="kv"><span class="k">환자</span><span class="v">${esc(g.patient_name)} · ${esc(g.patient_gender)} ${esc(g.patient_age)}</span></div>
          <div class="kv"><span class="k">기타 주의사항</span><span class="v">${esc(g.precautions || "-")}</span></div>
        </div>
        <div class="card mt12">
          <div class="row between"><span class="muted small">시작 시간</span><b>${esc((g.started_at || "미시작"))}</b></div>
          <hr class="hr"><div class="row between"><span class="muted small">종료 시간</span><b>${esc((g.ended_at || "미종료"))}</b></div>
        </div>
        ${g.status === "in_progress" ? `<button class="btn primary block mt16" onclick="careAction(${g.id},'end')">간병 종료</button>` : (g.status === "matched" ? `<button class="btn primary block mt16" onclick="careAction(${g.id},'start')">간병 시작</button>` : "")}
        <button class="btn block mt8" onclick="openChat(${g.guardian_id}, null)">채팅</button>
      </div></div>`;
  });
  window.careAction = async (gid, action) => {
    try { await POST(`/api/manager/gigs/${gid}/care`, { action }); toast(action === "start" ? "간병을 시작했습니다." : "간병을 종료했습니다."); App.render(); } catch (e) { toast(e.message); }
  };

  /* ---------- history ---------- */
  App.def("history", async () => {
    const tab = App.mgrHistTab || "applications";
    const r = await GET("/api/manager/bookings?tab=" + tab);
    const tabs = [["applications", "지원내역"], ["active", "이용중"], ["done", "이용완료"]];
    return `<div class="screen">
      ${mgrHeader("")}
      <div class="tabs" style="top:auto"><div class="pad" style="width:100%;padding:8px 0 0">
        <div class="row between" style="padding:0 16px"><b class="h3">이용내역</b><button class="btn xs" onclick="App.go('schedule')">일정관리</button></div>
        <div class="row" style="padding:8px 0 0">${tabs.map(([k, l]) => `<button class="${tab === k ? "on" : ""}" style="height:44px" onclick="App.mgrHistTab='${k}';App.render()">${l}</button>`).join("")}</div>
      </div></div>
      <div class="scroll">
        ${r.items.length ? r.items.map(it => `
          <div class="card mb12" onclick="App.go('${it.kind === "gig" ? "care" : (it.status === "in_progress" || it.status === "matched" ? "mbooking" : "mbooking")}/${it.id}')">
            <div class="row between"><span class="badge gray">${it.kind === "gig" ? "간병구인" : "병원동행"}</span>
              <span class="badge ${statusCls(it.status)}">${esc(it.status_label)}${it.application_status ? " · " + ({ applied: "지원", hired: "확정", candidate: "후보", not_hired: "미선정" }[it.application_status] || it.application_status) : ""}</span></div>
            <b class="small mt8" style="display:block">${esc(it.patient_name)} 님</b>
            <div class="tiny muted mt8">${it.kind === "gig" ? esc(it.start_date) + " ~ " + esc(it.end_date) + " · " + esc(it.start_time) + "~" + esc(it.end_time) : esc(it.booking_date) + " " + esc(it.depart_time) + " · " + it.care_hours + "시간"}</div>
            <div class="tiny muted mt8 ellipsis">${it.kind === "gig" ? esc(it.address || it.hospital) : esc(it.from_addr) + " → " + esc(it.to_addr)}</div>
          </div>`).join("") : `<div class="empty"><span class="ic">📋</span>내역이 없습니다.</div>`}
      </div>
      ${tabbar("history")}
    </div>`;
  });

  /* ---------- grade ---------- */
  App.def("grade", async () => {
    const r = await GET("/api/manager/grade");
    return `<div class="screen">
      ${topbar("매니저 등급", { back: true })}
      <div class="scroll">
        <div class="stat-hero">
          <div class="small" style="opacity:.85">${esc(App.me.name)} 님은</div>
          <div style="font-size:30px;font-weight:900;margin:4px 0">${esc(r.grade)} 등급</div>
          <div class="tiny" style="opacity:.85">${esc(r.next_review)} 다음 등급 심사 · 등급은 매일 00시 업데이트</div>
        </div>
        <div class="stat-grid mt12">
          <div class="card"><div class="tiny muted">만족도</div><div class="stat-num">${r.rating}</div><div class="stars" style="font-size:12px">★</div></div>
          <div class="card"><div class="tiny muted">누적 이용 건수</div><div class="stat-num">${r.completed}회</div></div>
          <div class="card"><div class="tiny muted">누적 정산 금액</div><div class="stat-num">${wonW(r.earned)}</div></div>
          <div class="card"><div class="tiny muted">평점 4.5 이상</div><div class="stat-num">${r.high_reviews}회</div></div>
        </div>
        <div class="card mt12">
          <b class="small">등급 기준</b>
          ${r.criteria.map(c => `<div class="kv"><span class="k">${esc(c.grade)}</span><span class="v small">${esc(c.condition)} · 인센티브 ${c.incentive}%</span></div>`).join("")}
          <hr class="hr"><div class="tiny muted">최근 10번 이상 병원동행에서 평점 4.5 이상일 경우 베스트 매니저가 됩니다. 등급 심사일로부터 2개월 이내 패널티 상태였다면 일반 등급이 적용됩니다.</div>
        </div>
        <div class="card soft mt12"><div class="tiny muted">마지막 업데이트 ${esc(r.last_updated)}</div></div>
      </div></div>`;
  });

  /* ---------- schedule ---------- */
  App.def("schedule", async () => {
    const month = App.calMonth || todayISO().slice(0, 7);
    const r = await GET("/api/manager/schedule?month=" + month);
    const [y, m] = month.split("-").map(Number);
    const first = new Date(y, m - 1, 1);
    const startDay = first.getDay();
    const days = new Date(y, m, 0).getDate();
    const events = r.events;
    const byDate = {};
    events.forEach(e => { (byDate[e.date] = byDate[e.date] || []).push(e); });
    App.selectedDate = App.selectedDate || todayISO();
    const selEvents = byDate[App.selectedDate] || [];
    const cells = [];
    for (let i = 0; i < startDay; i++) cells.push(`<div class="day other"></div>`);
    for (let d = 1; d <= days; d++) {
      const iso = `${y}-${pad(m)}-${pad(d)}`;
      cells.push(`<div class="day ${iso === todayISO() ? "today" : ""} ${App.selectedDate === iso ? "sel" : ""}" onclick="App.selectedDate='${iso}';App.render()">
        ${d}${byDate[iso] ? '<span class="dot"></span>' : ""}</div>`);
    }
    return `<div class="screen">
      ${topbar("일정관리", { back: true })}
      <div class="scroll">
        <div class="row between">
          <button class="icon" style="color:var(--ink)" onclick="shiftMonth(-1)">‹</button>
          <b class="h3">${y}.${pad(m)}</b>
          <button class="icon" style="color:var(--ink)" onclick="shiftMonth(1)">›</button>
        </div>
        <div class="cal mt8">${["일", "월", "화", "수", "목", "금", "토"].map(d => `<div class="dow">${d}</div>`).join("")}${cells.join("")}</div>
        <div class="section-title">${esc(App.selectedDate)} 일정</div>
        ${selEvents.length ? selEvents.map(e => `<div class="card mb12">
          <div class="row between"><span class="badge">${esc(e.type)}</span><span class="tiny muted">${esc(e.time)}</span></div>
          <b class="small mt8" style="display:block">${esc(e.name)}</b>
          <div class="tiny muted mt8">${e.booking_id ? "예약 #" + e.booking_id : "구인 #" + e.gig_id} · ${esc(e.status)}</div>
          <button class="btn xs line mt8" onclick="App.go('${e.booking_id ? "mbooking/" + e.booking_id : "care/" + e.gig_id}')">상세보기</button>
        </div>`).join("") : `<div class="empty"><span class="ic">📅</span>선택한 날짜에 일정이 없습니다.</div>`}
      </div>
      ${tabbar("schedule")}
    </div>`;
  });
  window.shiftMonth = (n) => {
    const [y, m] = (App.calMonth || todayISO().slice(0, 7)).split("-").map(Number);
    const d = new Date(y, m - 1 + n, 1);
    App.calMonth = `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
    App.render();
  };

  /* ---------- revenue ---------- */
  App.def("revenue", async () => {
    const r = await GET("/api/manager/revenue");
    const tab = App.revTab || "settle";
    return `<div class="screen">
      ${topbar("수익관리", { back: true })}
      <div class="scroll">
        <div class="stat-hero">
          <div class="row between"><div class="small" style="opacity:.9">출금 가능 수익금</div><button class="btn xs" style="background:rgba(255,255,255,.2);border:0;color:#fff" onclick="App.go('accountreg')">계좌관리</button></div>
          <div style="font-size:30px;font-weight:900;margin:6px 0">${wonW(r.available)}</div>
          <div class="tiny" style="opacity:.85">${esc(r.month)} · 예상 수익금 ${wonW(r.expected)}</div>
          <button class="btn block mt16" style="background:#fff;color:var(--brand);border:0" onclick="requestWithdraw(${r.available})">출금 신청</button>
        </div>
        <div class="stat-grid mt12">
          <div class="card"><div class="tiny muted">예상 수익금</div><div class="stat-num">${wonW(r.expected)}</div></div>
          <div class="card"><div class="tiny muted">출금 완료 수익금</div><div class="stat-num">${wonW(r.withdrawn)}</div></div>
        </div>
        <div class="seg mt16"><button class="${tab === "settle" ? "on" : ""}" onclick="App.revTab='settle';App.render()">수익금 내역</button>
          <button class="${tab === "withdraw" ? "on" : ""}" onclick="App.revTab='withdraw';App.render()">출금 내역</button></div>
        <div class="mt12">
          ${tab === "settle" ? (r.settlements.map(s => `<div class="card mb12">
            <div class="row between"><span class="badge ${s.status === "pending" ? "warn" : "ok"}">${esc(s.status_label)}</span><span class="tiny muted">${esc((s.created_at || "").slice(0, 10))}</span></div>
            <div class="row between mt8"><b class="small">${esc(s.guardian_name || "홍길동")} | 실 거래 금액 : ${wonW(s.gross)}</b><b>${wonW(s.net)}</b></div>
            <div class="tiny muted mt8">수수료 ${wonW(s.fee)} (${s.fee_rate}%) · 인센티브 ${wonW(s.incentive)} (${s.incentive_rate}%)</div>
          </div>`).join("") || '<div class="empty">수익금 내역이 없습니다.</div>')
          : (r.withdrawals.map(w => `<div class="card mb12"><div class="row between"><span class="badge ${w.status === "paid" ? "ok" : "warn"}">${w.status === "paid" ? "입금완료" : "신청됨"}</span><b>${wonW(w.amount)}</b></div>
            <div class="tiny muted mt8">${esc((w.created_at || "").slice(0, 10))} · ${esc(w.bank)} ${esc(w.account_no)}</div></div>`).join("") || '<div class="empty">출금 내역이 없습니다.</div>')}
        </div>
        <div class="card soft mt12"><div class="tiny muted">수익금은 출금 신청 후 영업일 기준 1~3일 내에 입금됩니다. 수수료율은 관리자 설정에 따라 적용됩니다.</div></div>
      </div>
      ${tabbar("revenue")}
    </div>`;
  });
  window.requestWithdraw = async (available) => {
    if (!available) return toast("출금 가능한 수익금이 없습니다.");
    if (!(await confirmBox("출금 신청", `${wonW(available)}을 등록된 계좌로 출금 신청하시겠습니까?`, "신청"))) return;
    try { const r = await POST("/api/manager/withdraw", { amount: available }); toast(r.message); App.render(); } catch (e) { toast(e.message); }
  };

  App.def("accountreg", async () => {
    const r = await GET("/api/manager/revenue");
    const banks = ["국민은행", "신한은행", "우리은행", "하나은행", "농협은행", "기업은행", "카카오뱅크", "토스뱅크"];
    return `<div class="screen">
      ${topbar("계좌관리", { back: true })}
      <div class="scroll">
        <div class="card brand"><b class="small">입력한 정보로 수익금액이 입금됩니다.</b><div class="tiny muted mt8">수익금은 출금신청 후 영업일 기준 1~3일 내에 입금됩니다.</div></div>
        <div class="field mt16"><label>예금주</label><input class="input" id="acHolder" value="${esc(r.bank?.account_holder || App.me.name)}"></div>
        <div class="field"><label>은행명</label><select class="input" id="acBank">${banks.map(b => `<option ${r.bank?.bank === b ? "selected" : ""}>${b}</option>`).join("")}</select></div>
        <div class="field"><label>계좌번호</label><input class="input" id="acNo" inputmode="numeric" placeholder="계좌번호 입력" value="${esc(r.bank?.account_no || "")}"></div>
        <button class="btn primary block mt16" onclick="saveBank()">저장</button>
      </div></div>`;
  });
  window.saveBank = async () => {
    try {
      await POST("/api/manager/account", { bank: $("#acBank").value, account_no: $("#acNo").value, account_holder: $("#acHolder").value });
      toast("저장되었습니다."); App.go("revenue");
    } catch (e) { toast(e.message); }
  };

  /* ---------- menu / profile ---------- */
  App.def("menu", async () => {
    const me = App.me;
    return `<div class="screen">
      ${topbar("메뉴", { back: true, right: `<button class="icon" onclick="App.go('main')">✕</button>` })}
      <div class="scroll">
        <div class="row between" onclick="App.go('account')" style="cursor:pointer">
          <div class="row"><div class="avatar lg">${initials(me.name)}</div><div><div class="row" style="gap:6px"><b class="h3">${esc(me.name)}</b>
            ${me.profile?.grade !== "일반" ? `<span class="badge">${esc(me.profile?.grade || "")}</span>` : ""}</div><div class="small muted">${esc(me.phone)}</div></div></div><span class="muted">›</span></div>
        <div class="list mt16">
          <div class="list-item" onclick="App.go('mprofile')"><span class="icon-round">👤</span><span class="grow">매니저 프로필</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('history')"><span class="icon-round gray">📋</span><span class="grow">이용내역</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('grade')"><span class="icon-round gray">🏅</span><span class="grow">매니저 등급</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('community')"><span class="icon-round gray">🙋</span><span class="grow">커뮤니티</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('revenue')"><span class="icon-round gray">💰</span><span class="grow">수익관리</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('support')"><span class="icon-round gray">🎧</span><span class="grow">고객센터</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('verify')"><span class="icon-round gray">🪪</span><span class="grow">본인인증</span>${me.verified ? `<span class="badge ok">${esc(me.verified_label || "인증 완료")}</span>` : `<span class="badge warn">미인증</span>`}<span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('trust')"><span class="icon-round gray">🛡️</span><span class="grow">서비스 신뢰 정보</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('terms')"><span class="icon-round gray">📄</span><span class="grow">약관 및 정책</span><span class="muted">›</span></div>
          <div class="list-item" onclick="App.go('recruit')"><span class="icon-round gray">🧑‍⚕️</span><span class="grow">매니저 모집 안내</span><span class="muted">›</span></div>
        </div>
        <button class="btn block mt16" onclick="logout()">Logout</button>
      </div>
      ${tabbar("menu")}
    </div>`;
  });

  App.def("mprofile", async () => {
    const p = App.me.profile;
    return `<div class="screen">
      ${topbar("매니저 프로필", { back: true })}
      <div class="scroll">
        <div class="row"><div class="avatar lg">${initials(p.activity_name)}</div><div><b class="h3">${esc(p.activity_name)}</b><div class="small muted">${esc(p.title)}</div>
          <div class="row mt8" style="gap:6px">${p.grade !== "일반" ? `<span class="badge">${esc(p.grade)}</span>` : `<span class="badge gray">일반</span>`}<span class="tiny muted">★ ${p.rating} (${p.review_count})</span></div>
          <div class="row mt8" style="gap:4px;flex-wrap:wrap">${credBadge(p.credential_status, p.credential_label, p.credential_is_demo, "자격")}${credBadge(p.insurance_status, p.insurance_label, p.insurance_is_demo, "보험")}</div></div></div>
        <p class="small muted mt12">${esc(p.intro)}</p>
        <div class="card soft mt12" style="padding:12px 14px">
          <div class="row between" style="padding:4px 0"><span class="small">자격 확인 상태</span>${credBadge(p.credential_status, p.credential_label, p.credential_is_demo)}</div>
          <div class="tiny muted">${p.credential_checked_at ? "확인 시점: " + esc(String(p.credential_checked_at).slice(0, 10)) : "관리자 확인 전입니다."} ${p.credential_is_demo ? '<span class="demo-inline">체험용 예시 데이터</span>' : ""}</div>
          <hr class="hr" style="margin:8px 0">
          <div class="row between" style="padding:4px 0"><span class="small">배상책임보험 가입</span>${credBadge(p.insurance_status, p.insurance_label, p.insurance_is_demo)}</div>
          <div class="tiny muted">${p.insurance_checked_at ? "확인 시점: " + esc(String(p.insurance_checked_at).slice(0, 10)) + (p.insurance_company ? " · " + esc(p.insurance_company) : "") : "보험 가입 확인 전입니다."} ${p.credential_is_demo ? '<span class="demo-inline">체험용 예시 데이터</span>' : ""}</div>
        </div>
        <div class="section-title">경력</div><div class="card">${(p.careers || []).map(c => `<div class="kv"><span class="k">${esc(c.title)}</span><span class="v small">${esc(c.start)} ~ ${c.current ? "현재" : esc(c.end || "")}</span></div>`).join("") || '<div class="muted small">등록된 경력이 없습니다.</div>'}</div>
        <div class="section-title">학력</div><div class="card">${(p.educations || []).map(e => `<div class="kv"><span class="k">${esc(e.school)}</span><span class="v small">${esc(e.major || "")}</span></div>`).join("") || '<div class="muted small">등록된 학력이 없습니다.</div>'}</div>
        <div class="section-title">자격증</div><div class="card">${(p.certs || []).map(c => `<div class="row between" style="padding:6px 0"><span>📄 ${esc(c)}</span>${credBadge(p.credential_status, null, p.credential_is_demo)}</div>`).join("") || '<div class="muted small">등록된 자격증이 없습니다.</div>'}</div>
        <button class="btn primary block mt16" onclick="editProfile()">프로필 수정</button>
      </div></div>`;
  });
  window.editProfile = async () => {
    const p = App.me.profile;
    const o = overlay(`<div class="h3 mb12">프로필 수정</div>
      <div class="field"><label>활동명</label><input class="input" id="epAct" value="${esc(p.activity_name)}"></div>
      <div class="field"><label>한 줄 소개</label><textarea class="input" id="epIntro" style="min-height:80px">${esc(p.intro)}</textarea></div>
      <div class="btn-row mt16"><button class="btn" onclick="closeOverlays()">취소</button><button class="btn primary" onclick="saveProfile()">저장</button></div>`);
  };
  window.saveProfile = async () => {
    try {
      await PATCH("/api/manager/profile", { activity_name: $("#epAct").value, intro: $("#epIntro").value });
      await App.loadMe(true); closeOverlays(); toast("저장되었습니다."); App.render();
    } catch (e) { toast(e.message); }
  };

  /* ---------- notifications ---------- */
  App.def("notifications", async () => {
    const r = await GET("/api/notifications");
    return `<div class="screen">
      ${topbar("알림", { back: true, right: `<button class="icon" onclick="readAll()">모두 읽음</button>` })}
      <div class="scroll" style="padding-top:0">
        ${r.notifications.map(n => `<div class="notice-item ${n.is_read ? "" : "unread"}" onclick="readOne(${n.id})">
          <div class="icon-round ${n.is_read ? "gray" : ""}">${n.kind === "chat" ? "💬" : n.kind === "settlement" ? "💰" : n.kind === "review" ? "⭐" : "🔔"}</div>
          <div class="grow"><div class="bold small">${esc(n.title)}</div>${n.body ? `<div class="small muted mt8">${esc(n.body)}</div>` : ""}<div class="tiny muted mt8">${dtLabel(n.created_at)}</div></div>
          ${n.is_read ? "" : '<span style="width:7px;height:7px;border-radius:50%;background:var(--brand);flex:none"></span>'}</div>`).join("") || '<div class="empty">알림이 없습니다.</div>'}
      </div></div>`;
  });
  window.readOne = async (nid) => { try { await POST(`/api/notifications/${nid}/read`); await App.loadMe(true); App.render(); } catch (e) { toast(e.message); } };
  window.readAll = async () => { try { await POST("/api/notifications/read-all"); await App.loadMe(true); App.render(); } catch (e) { toast(e.message); } };

  App.start();
})();

  /* ---------- 실제 위치 공유 ---------- */
  window.shareLocation = async (bid, quiet = false) => {
    try {
      const loc = await getRealLocation();
      const r = await POST(`/api/bookings/${bid}/location`, { lat: loc.lat, lng: loc.lng, accuracy: loc.accuracy });
      App.lastSharedLoc = { bid, ...loc };
      const el = document.querySelector("#locShareMsg");
      if (el) el.textContent = "마지막 공유: " + coordText(loc) + " · 보호자에게 전송됐어요.";
      if (!quiet) toast("실제 위치를 보호자에게 공유했어요.");
      return r;
    } catch (e) {
      const el = document.querySelector("#locShareMsg");
      if (el) el.textContent = "⚠️ " + e.message;
      if (!quiet) toast(e.message, 3600);
      throw e;
    }
  };
  window.toggleLocationWatch = (bid) => {
    if (App.locWatch) {
      navigator.geolocation.clearWatch(App.locWatch); App.locWatch = null;
      toast("자동 위치 공유를 중지했어요."); App.render(); return;
    }
    if (!navigator.geolocation) return toast("이 브라우저는 위치 기능을 지원하지 않아요.", 3600);
    let lastSent = 0;
    App.locWatch = navigator.geolocation.watchPosition(async (pos) => {
      if (Date.now() - lastSent < 10000) return; // 10초 간격으로만 전송
      lastSent = Date.now();
      try {
        await POST(`/api/bookings/${bid}/location`, { lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy });
        App.lastSharedLoc = { bid, lat: pos.coords.latitude, lng: pos.coords.longitude, accuracy: pos.coords.accuracy };
        const el = document.querySelector("#locShareMsg");
        if (el) el.textContent = "자동 공유 중 · 마지막 공유: " + coordText(App.lastSharedLoc);
      } catch (e) { /* 다음 주기에 재시도 */ }
    }, (err) => {
      toast(err.code === 1 ? "위치 권한이 거부됐어요. 브라우저 설정에서 허용해주세요." : "위치를 확인할 수 없어요.", 3600);
      if (App.locWatch) { navigator.geolocation.clearWatch(App.locWatch); App.locWatch = null; App.render(); }
    }, { enableHighAccuracy: true, maximumAge: 10000 });
    toast("자동 위치 공유를 시작했어요. (10초 간격)");
    App.render();
  };
