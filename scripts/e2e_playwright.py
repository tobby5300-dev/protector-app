# -*- coding: utf-8 -*-
"""
protector-app v2 — Playwright 브라우저 E2E 검증 스크립트
실행 예:
  python3 -m playwright install chromium   # 최초 1회
  PROTECTOR_DB=/tmp/e2e.db PROTECTOR_UPLOAD_DIR=/tmp/e2e_up PORT=5055 python3 app.py
  python3 scripts/e2e_playwright.py http://127.0.0.1:5055 ../protector-app-screenshots
"""
import os
import sys
import base64
import time
import datetime as dt

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5055").rstrip("/")
OUT = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else "screenshots")
os.makedirs(OUT, exist_ok=True)

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PHOTO = os.path.join(OUT, "_test_prescription.png")
with open(PHOTO, "wb") as f:
    f.write(PNG_1PX)

RESULTS = []
ERRORS = []


def shot(page, name, full=False):
    path = os.path.join(OUT, name if name.endswith(".png") else name + ".png")
    page.screenshot(path=path, full_page=full)
    RESULTS.append(("screenshot", path))
    return path


def check(cond, label):
    RESULTS.append(("check", label, bool(cond)))
    if not cond:
        raise AssertionError("CHECK FAILED: " + label)


def attach_errors(page, who):
    page.on("pageerror", lambda e: ERRORS.append(f"[{who}] pageerror: {e}"))
    page.on("console", lambda m: ERRORS.append(f"[{who}] console.{m.type}: {m.text}") if m.type == "error" else None)


def wait_hash(page, frag, timeout=8000):
    page.wait_for_function("f => location.hash.includes(f)", arg=frag, timeout=timeout)
    page.wait_for_timeout(350)


def no_overflow(page, label):
    sw = page.evaluate("() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth)")
    iw = page.evaluate("() => window.innerWidth")
    check(sw <= iw + 2, f"가로 넘침 없음 ({label}) scrollWidth={sw} innerWidth={iw}")


def login(page, who="guardian", phone="010-1234-1234", pw="1234"):
    if who == "admin":
        page.goto(BASE + "/admin")
        page.wait_for_selector("#lgId")
        page.fill("#lgId", phone)
        page.fill("#lgPw", pw)
        page.click("button:has-text('로그인')")
        page.wait_for_selector(".sidebar", timeout=10000)
        page.wait_for_timeout(400)
        return
    if who == "manager":
        page.goto(BASE + "/manager#/login")
    else:
        page.goto(BASE + "/#/login")
    page.wait_for_selector("#lgPhone", timeout=10000)
    page.fill("#lgPhone", phone)
    page.fill("#lgPw", pw)
    page.click("#lgBtn")
    page.wait_for_selector(".tabbar", timeout=10000)
    page.wait_for_timeout(500)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # ---------- 모바일 뷰포트: 보호자 ----------
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        page = ctx.new_page()
        attach_errors(page, "guardian")

        page.goto(BASE + "/#/login")
        page.wait_for_selector("#lgPhone")
        shot(page, "01_login")
        check("체험용" in page.inner_text("body"), "로그인 화면 체험용 배지 표시")
        login(page)
        wait_hash(page, "#/main")
        shot(page, "02_guardian_main")
        no_overflow(page, "guardian main mobile")
        body = page.inner_text("body")
        check("체험용 데모" in body, "체험 배너 표시")
        check("위치 시뮬레이션" in body, "위치 시뮬레이션 체험용 라벨")
        check(page.locator(".sos-fab").count() == 1, "SOS 플로팅 버튼 표시")
        # 글씨 크기·터치 타깃 확인
        fs = page.evaluate("() => parseFloat(getComputedStyle(document.body).fontSize)")
        check(fs >= 16, f"본문 글씨 16px 이상 (실제 {fs}px)")
        btn_h = page.evaluate("() => { const b = document.querySelector('.btn'); return b ? b.getBoundingClientRect().height : 0; }")
        check(btn_h >= 48, f"버튼 최소 높이 48px (실제 {btn_h}px)")

        # ---------- 예약 스텝 위저드 (1→4) ----------
        page.evaluate("() => { App.draft = null; App.wizardStep = 1; App.go('bookingnew'); }")
        wait_hash(page, "bookingnew")
        check(page.locator(".wizard-steps .wstep").count() == 4, "스텝 위저드 4단계 표시")
        check("어떤 도움이 필요하세요" in page.inner_text("#app"), "1단계 서비스 선택")
        shot(page, "03_wizard_step1_service")
        page.click("button[data-service='walk']")
        page.wait_for_timeout(500)
        check("2단계" in page.inner_text("#app"), "2단계 일정·상세")
        shot(page, "04_wizard_step2_detail")
        no_overflow(page, "wizard step2")
        page.click("button:has-text('다음 단계')")
        page.wait_for_timeout(500)
        check("3단계" in page.inner_text("#app") and "기본료" in page.inner_text("#app"), "3단계 견적·환불 확인")
        b3 = page.inner_text("#app")
        check("24시간 전 이상" in b3 and "50% 환불" in b3 and "환불 불가" in b3, "취소·환불 3단계 경계 규정 표시")
        check("기본료" in b3 and "시간 요금" in b3 and "거리 요금" in b3 and "추가 요금" in b3 and "최종 금액" in b3, "견적 항목 분리 표시")
        shot(page, "05_wizard_step3_quote")
        page.click("button:has-text('다음 단계')")
        page.wait_for_timeout(500)
        check("4단계" in page.inner_text("#app"), "4단계 체험 예약 신청")
        shot(page, "06_wizard_step4_confirm")
        page.check("#bkAgree")
        page.click("#bkSubmitBtn")
        wait_hash(page, "bookingdone")
        check("예약신청이" in page.inner_text("#app"), "예약 신청 완료 화면")
        check("체험용" in page.inner_text("#app"), "완료 화면 체험용 안내")
        shot(page, "07_booking_done")

        # ---------- 완료 예약 상세 + 재예약 버튼 ----------
        page.evaluate("() => App.go('booking/3')")
        wait_hash(page, "booking/3")
        t = page.inner_text("#app")
        check("가족 알림 타임라인" in t and "진료 3줄 요약 리포트" in t and "이 매니저로 다시 예약" in t, "완료 예약 상세: 타임라인·리포트·재예약 버튼")
        check("현장 체크인 완료" in t, "체크인 완료 표시")
        shot(page, "08_booking_detail_completed")
        no_overflow(page, "booking detail")

        # ---------- SOS 발동 → 10초 유예 내 오발송 취소 ----------
        page.evaluate("() => App.go('main')")
        wait_hash(page, "#/main")
        page.click(".sos-fab")
        page.wait_for_selector("text=긴급 SOS")
        check("관리자 관제" in page.inner_text(".overlay") and "오발송 취소" in page.inner_text(".overlay"), "SOS 모달에 수신자·오발송 취소 안내")
        shot(page, "09_sos_modal")
        page.click("button:has-text('SOS 발송')")
        page.wait_for_selector("#sosLive")
        page.wait_for_timeout(400)
        live_txt = page.inner_text("#sosLive")
        check("전송 중" in live_txt and "오발송 취소" in live_txt, "SOS 전송 중 상태 + 오발송 취소 버튼")
        shot(page, "10_sos_sending_countdown")
        page.click("button:has-text('오발송 취소')")
        page.wait_for_timeout(1300)
        check("오발송 취소" in page.inner_text("#sosLive"), "SOS 오발송 취소 상태 표시")
        shot(page, "11_sos_cancelled")
        page.click("button:has-text('닫기')")
        page.wait_for_timeout(300)

        # ---------- 실시간 위치(지연 경고 포함) ----------
        page.evaluate("() => App.go('live/2')")
        wait_hash(page, "live/2")
        t = page.inner_text("#app")
        check("마지막 위치 수신" in t and "체험용 위치" in t, "실시간 위치: 마지막 수신 시각·체험용 라벨")
        check("현장 체크인 완료" in t, "live 화면 체크인 완료 표시")
        shot(page, "12_live_location")
        no_overflow(page, "live")

        # ---------- 매니저 포털: 체크인·5단계 진행·리포트 업로드 ----------
        page2 = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2).new_page()
        attach_errors(page2, "manager")
        login(page2, "manager", "010-3333-4444", "1234")
        wait_hash(page2, "#/main")
        shot(page2, "13_manager_main")
        no_overflow(page2, "manager main")
        check("체험용 데모" in page2.inner_text("body"), "매니저 포털 체험 배너")
        # 구인 상세(선착순 수락 버튼)
        page2.evaluate("() => App.go('main?type=care')")
        page2.wait_for_timeout(500)
        page2.locator(".card .btn:has-text('자세히 보기')").first.click()
        page2.wait_for_timeout(600)
        check("이 구인 바로 수락하기" in page2.inner_text("#app"), "매니저 구인 상세: 바로 수락 버튼")
        shot(page2, "14_manager_job_care_fields")
        no_overflow(page2, "manager job care")
        # 진행 상세(예약 6: m2 확정)
        page2.evaluate("() => App.go('progress/6')")
        wait_hash(page2, "progress/6")
        check("현장 체크인" in page2.inner_text("#app"), "진행 화면 현장 체크인 영역")
        shot(page2, "15_manager_progress_checkin")
        page2.fill("#ckCode", "2468")
        page2.click("button:has-text('코드 체크인')")
        page2.wait_for_timeout(700)
        check("체크인 완료" in page2.inner_text("#app"), "현장 인증 코드 체크인 완료")
        for label in ["환자 픽업 완료 (출발)", "병원 도착 완료", "진료 시작", "진료 완료", "귀가 완료"]:
            page2.click(f"button:has-text('{label}')")
            page2.wait_for_timeout(650)
        t2 = page2.inner_text("#app")
        check("동행이 완료되었습니다" in t2, "5단계 진행 완료")
        shot(page2, "16_manager_progress_5steps_done")
        # 진료 3줄 요약 리포트 + 사진 업로드
        page2.fill("#rpSummary", "혈압 130/85로 안정적\n처방약 3종 유지\n2주 후 재진 예정")
        page2.fill("#rpPrec", "저녁 약은 식후 30분에 복용")
        page2.fill("#rpNext", (dt.date.today() + dt.timedelta(days=12)).isoformat())
        page2.fill("#rpMedM", "08:00")
        page2.fill("#rpMedL", "12:30")
        page2.fill("#rpMedE", "19:00")
        page2.select_option("#rpKind", "prescription")
        page2.set_input_files("#rpPhotos", [PHOTO])
        page2.click("button:has-text('리포트 등록')")
        page2.wait_for_timeout(1200)
        check("리포트 수정 저장" in page2.inner_text("#app"), "리포트 등록 후 수정 모드 표시")
        shot(page2, "17_manager_report_saved")
        no_overflow(page2, "manager progress report")

        # ---------- 보호자: 리포트 확인·공유 링크 ----------
        page.evaluate("() => App.go('booking/6')")
        wait_hash(page, "booking/6")
        page.wait_for_timeout(600)
        t = page.inner_text("#app")
        check("혈압 130/85로 안정적" in t and "다음 주의사항" in t and "2026" in t, "보호자 화면에 3줄 요약·주의사항·다음 외래 표시")
        check(page.locator(".photo-thumb img").count() == 1, "처방전 사진 썸네일 표시")
        check("가족 공유용 요약 복사" in t and "공유 링크" in t, "요약 복사·공유 링크 버튼")
        check("알림톡 발송 내역" in t and "귀가 완료" in t, "가족 알림 타임라인·알림톡 내역")
        shot(page, "18_guardian_report_detail")
        page.click("button:has-text('가족 공유용 요약 복사')")
        page.wait_for_timeout(400)
        page.click("button:has-text('공유 링크')")
        page.wait_for_selector("#shareBox a", timeout=6000)
        share_href = page.get_attribute("#shareBox a", "href")
        check(share_href and share_href.startswith("/share/report/"), "공유 링크 생성")
        shot(page, "19_guardian_share_link")
        # 공유 링크(로그인 없이) 열기
        anon = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        attach_errors(anon, "share")
        anon.goto(BASE + share_href)
        anon.wait_for_timeout(500)
        at = anon.inner_text("body")
        check("진료 3줄 요약 리포트" in at and "혈압 130/85로 안정적" in at and "체험용 공유 링크" in at, "공유 페이지(비로그인) 요약·체험용 배지")
        check("성춘향" not in at and "성*향" in at, "공유 페이지 환자 이름 마스킹")
        shot(anon, "20_share_page_public")
        anon.close()

        # ---------- 원클릭 재예약 ----------
        page.evaluate("() => App.go('booking/3')")
        wait_hash(page, "booking/3")
        page.click("button:has-text('이 매니저로 다시 예약')")
        wait_hash(page, "bookingnew")
        page.wait_for_timeout(400)
        t = page.inner_text("#app")
        check("이전 매니저" in t and "미리 채워졌" in t, "원클릭 재예약: 선호 매니저·장소 미리 채움 배너")
        shot(page, "21_rebook_prefill")
        page.click("button:has-text('다음 단계')"); page.wait_for_timeout(500)
        page.click("button:has-text('다음 단계')"); page.wait_for_timeout(500)
        page.check("#bkAgree"); page.click("#bkSubmitBtn")
        wait_hash(page, "bookingdone")
        check("예약신청이" in page.inner_text("#app"), "재예약 신청 완료")

        # ---------- 다음 외래·복약 알림 카드(대시보드) ----------
        page.evaluate("() => App.go('main')")
        wait_hash(page, "#/main")
        page.wait_for_timeout(400)
        t = page.inner_text("#app")
        check("다가오는 일정 · 복약 알림" in t and "아침 복약 알림" in t, "대시보드 재진·복약 알림 목록")
        shot(page, "22_guardian_main_reminders")
        no_overflow(page, "guardian main reminders")

        # ---------- 관리자 웹 ----------
        actx = browser.new_context(viewport={"width": 1440, "height": 900})
        ap = actx.new_page()
        attach_errors(ap, "admin")
        login(ap, "admin", "admin", "admin123")
        check("체험용 데모" in ap.inner_text("body"), "관리자 체험 배너")
        shot(ap, "23_admin_dashboard")
        no_overflow(ap, "admin dashboard")

        ap.click("a:has-text('SOS 관제')")
        ap.wait_for_timeout(700)
        t = ap.inner_text(".content")
        check("SOS 관제" in ap.inner_text(".page") and "오발송 취소" in t, "관리자 SOS 관제 목록")
        shot(ap, "24_admin_sos")

        ap.click("a:has-text('감사로그')")
        ap.wait_for_timeout(700)
        t = ap.inner_text(".content")
        check("조회" in t and "홍길동" in t, "관리자 감사로그(누가·언제·조회/수정) 확인")
        shot(ap, "25_admin_audit_logs")

        ap.click("a:has-text('개인정보 보관·파기')")
        ap.wait_for_timeout(700)
        t = ap.inner_text(".content")
        check("위치정보" in t and "30일" in t and "즉시 파기" in t, "관리자 보관기간·파기 정책 화면")
        shot(ap, "26_admin_retention")

        ap.click("a:has-text('동행관리')")
        ap.wait_for_timeout(700)
        ap.goto(BASE + "/admin#/booking/6")
        ap.wait_for_timeout(800)
        t = ap.inner_text(".content")
        check("진료 3줄 요약 리포트" in t and "가족 알림 타임라인" in t and "지각·노쇼 보상 처리" in t and "현장 체크인" in t,
              "관리자 예약 상세: 리포트·타임라인·보상·체크인")
        shot(ap, "27_admin_booking_detail")

        ap.goto(BASE + "/admin#/managers")
        ap.wait_for_timeout(700)
        t = ap.inner_text(".content")
        check("자격 확인" in t and "배상책임보험" in t and "확인됨" in t, "관리자 매니저 목록: 자격·보험 배지")
        shot(ap, "28_admin_managers")
        ap.goto(BASE + "/admin#/manager/2")
        ap.wait_for_timeout(700)
        t = ap.inner_text(".content")
        check("자격 확인 상태 변경" in t and "보험 가입 확인" in t, "관리자 매니저 상세: 자격·보험 확인 버튼")
        shot(ap, "29_admin_manager_detail")

        # ---------- 데스크톱 뷰포트: 보호자/매니저 ----------
        dctx = browser.new_context(viewport={"width": 1280, "height": 900})
        dp = dctx.new_page()
        attach_errors(dp, "desktop")
        login(dp, "guardian", "010-1234-1234", "1234")
        wait_hash(dp, "#/main")
        shot(dp, "30_desktop_guardian_main")
        dp.evaluate("() => App.go('booking/6')")
        dp.wait_for_timeout(600)
        shot(dp, "31_desktop_guardian_report")
        no_overflow(dp, "desktop guardian booking")

        browser.close()

    # ---------- 요약 ----------
    checks = [r for r in RESULTS if r[0] == "check"]
    shots = [r for r in RESULTS if r[0] == "screenshot"]
    print(f"E2E checks: {len(checks)} passed, screenshots: {len(shots)}")
    for _, label, ok in checks:
        print(("  PASS " if ok else "  FAIL ") + label)
    # 로그인 전 /api/me 세션 확인(401)은 정상 동작이므로 제외
    real_errors = [e for e in ERRORS if "favicon" not in e.lower() and "401 (UNAUTHORIZED)" not in e]
    if real_errors:
        print("브라우저 콘솔/페이지 오류:")
        for e in real_errors:
            print("  -", e)
        sys.exit(2)
    print("브라우저 콘솔/페이지 오류 없음")


if __name__ == "__main__":
    main()
