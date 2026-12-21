# protector-app v2 — 병원동행 · 간병인 매칭 풀스택 (Flask + SQLite, 3개 포털)

139쪽 화면설계서(`보호자_화면설계서.pdf`)를 기반으로 만든 **보호자 앱 · 매니저 앱 · 관리자 웹** 통합 애플리케이션입니다.
v2에서는 실서비스 고도화 10대 항목(체험용/실제 구분, SOS·위치 안정성, RBAC·감사로그·파기, 양식 분리·동시성,
견적·취소 SSOT, 접근성·스텝 위저드, 3줄 진료 리포트·사진·공유, 재진·복약 알림·원클릭 재예약, 배포 설정·알림 타임라인,
보험·노쇼/지각 보상·현장 체크인)을 추가했습니다.

> ⚠️ **체험용 데모입니다.** 실제 결제·본인인증·문자/알림톡 발송·119 신고는 외부로 전송되지 않으며, 모든 데이터는 로컬 SQLite와 `uploads/` 폴더에만 저장됩니다.
> 모든 화면 상단에 `체험용 데모` 배너와 `체험용` 배지가 표시됩니다.

---

## 1. 실행 방법

```bash
cd protector-app
python3 -m pip install -r requirements.txt
python3 app.py                 # http://127.0.0.1:5000  (앱 실행 시 protector.db 자동 생성 + 한국어 데모 데이터 시드)
```

- 운영 실행: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60` (Procfile / Dockerfile / render.yaml 포함)
- 환경변수(`.env.example` 참고): `SECRET_KEY`, `PROTECTOR_DB`, `PROTECTOR_UPLOAD_DIR`, `PROTECTOR_MAX_PHOTO_MB`, `PROTECTOR_DEMO_MODE`, `PORT`
- 초기화: `protector.db`(및 `uploads/`)를 삭제하고 다시 실행
- 배포: **[DEPLOYMENT.md](DEPLOYMENT.md)** (Render · Railway · Docker · GitHub Pages 500 원인/해결)

### 포털 주소

| 포털 | URL | 설명 |
|---|---|---|
| 보호자/환자 앱 | `/` | 모바일 뷰포트(데스크톱에서는 폰 프레임) |
| 매니저 앱 | `/manager` | 모바일 뷰포트(민트 테마) |
| 관리자 웹 | `/admin` | 풀 데스크톱 대시보드 |
| 가족 공유 리포트 | `/share/report/<token>` | 로그인 없이 열람하는 체험용 공유 링크(7일 만료) |

모든 화면 하단(관리자는 상단)에 **데모 역할 전환 바**(보호자/매니저/관리자)가 있습니다.

### 데모 계정 (기존과 동일)

| 역할 | 아이디(휴대폰) | 비밀번호 |
|---|---|---|
| 보호자 홍길동 | `010-1234-1234` | `1234` |
| 매니저 윤지영 (자격·보험 확인됨) | `010-2222-3333` | `1234` |
| 매니저 김미희 (자격·보험 확인됨) | `010-3333-4444` | `1234` |
| 매니저 오미자 (자격 확인 대기) | `010-4444-5555` | `1234` |
| 매니저 김수원 (체험용·미확인) | `010-5555-6666` | `1234` |
| 관리자 | `admin` | `admin123` |

- 비밀번호 찾기 인증번호: `123456` (데모 고정) · 쿠폰: `WELCOME5`(5,000원), `CARE10`(10%) · 환자 연동 코드: `PT-1001`, `PT-1002`
- 데모 예약의 **현장 인증 코드**: 예약 #1 `4821`, #2 `7315`, #3 `9024`, #6 `2468`

---

## 2. v2 고도화 10대 항목

| # | 항목 | 핵심 구현 | 대표 API / 화면 |
|---|---|---|---|
| 1 | **체험용 vs 실제 기능 구분** | `GET /api/meta`의 `demo_mode`·`features`·`demo_notice`, 상단 `체험용 데모` 배너, 각 기능 `체험용` 배지, 버튼·문구 정비("체험 예약 신청하기", "체험용 모의 인증하기", "체험 카드 선택", "위치 시뮬레이션 · 체험용") | `/api/meta`, 전 화면 |
| 2 | **SOS·위치 추적 안정성** | SOS 상태 `전송 중(sending)` / `수신 확인(acknowledged)` / `전송 실패(failed, 재시도)` / `오발송 취소(cancelled)`, 발동 후 **10초 유예 카운트다운 + 오발송 취소**, 수신자(관리자 관제·담당 매니저/보호자·지정 비상연락망)와 처리 절차 정의, 위치 **마지막 수신 시각** + 2분 `연결 지연` / 5분 `오래된 위치` 경고 | `POST /api/sos`, `/api/sos/<id>/{ack,cancel,retry}`, `GET /api/live/<bid>`, `POST /api/manager/bookings/<bid>/location`, 관리자 `SOS 관제` |
| 3 | **개인정보 보호·RBAC·감사로그·파기** | 역할별 접근 범위(`RBAC_MATRIX`), 서버 API 권한 강제(무관한 예약·위치·구인·리포트 접근 `403`/`404`), `audit_logs`(누가·언제·어떤 리소스를 조회/생성/수정/삭제/차단), 보관기간 정책 + `POST /api/admin/retention/purge`(자동/수동 파기), 환자·리포트 즉시 삭제(파일+DB 행) | `GET /api/admin/audit-logs`, `/api/admin/retention`, `/api/admin/retention/purge`, `DELETE /api/patients/<id>`, `DELETE /api/bookings/<id>/report`, 관리자 `감사로그`·`개인정보 보관·파기` |
| 4 | **병원동행 vs 간병 구인 양식 분리 · 동시성** | `walk`/`care` 스키마 분리(`GET /api/meta` `form_schemas`), 간병 전용 필드(병동·병실·교대 시간 주간/야간/상주/교대·돌봄 범위 체크박스·기타 주의사항), 매니저 **자격 확인 상태·확인 시점**(`체험용·미확인`/`확인 대기`/`확인됨`), **선착순 수락 `accept`**: `BEGIN IMMEDIATE` + 조건부 `UPDATE ... WHERE status='received' AND manager_id IS NULL` + 동일 매니저 시간대 겹침 검증 | `POST /api/gigs`, `POST /api/manager/jobs/<kind>/<id>/accept`, `POST /api/bookings/<id>/hire`, `POST /api/admin/managers/<id>/verify` |
| 5 | **견적·취소 조건 투명성·정합성** | `policy.py` 단일 진실원본(SSOT): 기본료/시간 요금/거리 요금/추가 요금/할인/최종 금액 `lines`, 취소·환불 경계 **≥24h 100% / 2h≤남은시간<24h 50% / <2h 0%**(경계 시각 `이상/미만` 명시), 견적 미리보기 ↔ 예약 저장 스냅샷 ↔ 취소/환불 결과 금액 일치 | `GET /api/quote`, `GET /api/bookings/<id>/cancel-preview`, `POST /api/bookings/<id>/cancel`, `/api/meta` |
| 6 | **어르신·보호자 친화 UX** | 본문 17px(최소 16px)·제목 22px·금액 28px, 버튼 최소 48px 터치 타깃, 고대비 팔레트, 쉬운 용어(`도우미 찾는 중`/`도우미 확정`/`동행 중`/`이용 완료`), **스텝 위저드**(1.서비스 선택 → 2.일정·상세 → 3.견적·환불 확인 → 4.체험 예약 신청), 간병 구인 전용 4단계 위저드 | `static/css/app.css`, `static/js/guardian.js` (`wizard-steps`), 스크린샷 `03~07`, `21` |
| 7 | **진료 3줄 요약 리포트 + 사진 첨부·공유** | 매니저가 ① 진료 핵심 메모(최대 3줄, 4줄 이상 거부) ② 다음 주의사항 ③ 처방전·영수증·예약증 사진(매직바이트 이미지 검증·장당 5MB·최대 6장) 등록, 보호자는 상세 화면에서 열람, **가족 공유용 요약 1클릭 복사**, **공유 링크(체험용·7일 만료·이름 마스킹)**, 타 보호자/타 매니저 `403`, 삭제 시 파일·DB 행 모두 제거 | `POST /api/manager/bookings/<id>/report`(multipart), `GET /api/bookings/<id>/report`, `GET /api/report-photos/<id>/file`, `POST /api/bookings/<id>/report/share`, `GET /share/report/<token>`, `DELETE /api/bookings/<id>/report` |
| 8 | **재진·복약 알림 + 원클릭 재예약** | 리포트에 다음 외래 예약일·복약 알림 시각(아침/점심/저녁) 기록 → 보호자 대시보드 `다가오는 일정 · 복약 알림` 카드, 완료 예약에서 **`이 매니저로 다시 예약`** 1클릭 → 서비스·장소·매니저 선호 정보가 미리 채워진 스텝 위저드(2단계)로 이동 + 선호 매니저 자동 지원 | `GET /api/main`(`reminders`), `GET /api/guardian/reminders`, `GET /api/bookings/<id>/rebook`, `POST /api/bookings`(`preferred_manager_id`) |
| 9 | **배포 설정 + 알림 타임라인(알림톡 체험용)** | `Dockerfile`, `render.yaml`, `Procfile`, `.env.example`, `.dockerignore`, `DEPLOYMENT.md`; 상태 변경 `출발 → 병원 도착 → 진료 시작 → 진료 완료 → 귀가 완료` 시 `alimtalk_logs`(체험용 알림톡) 기록·표시 | `POST /api/manager/bookings/<id>/status`, `GET /api/bookings/<id>/timeline`, 보호자 상세 `가족 알림 타임라인` |
| 10 | **신뢰·보험·노쇼/지각 보상 + 현장 체크인** | 매니저 **배상책임보험 상태**(`체험용·가입 확인됨/미확인` + 확인 시점) 배지, 지각(10분↑ 10% 감액·10% 환불 / 30분↑ 30%·30%)·노쇼/결근(100% 환불·정산 몰수·대체 매칭)·매니저 취소(100% 환불·패널티) 규정·계산 SSOT, 관리자 보상 처리, **현장 체크인**(4자리 인증 코드 또는 체험용 GPS 체크인 + 타임스탬프) | `/api/meta`·약관·`POST /api/admin/bookings/<id>/compensation`, `POST /api/manager/bookings/<id>/checkin`, `POST /api/admin/managers/<id>/insurance` |

> 정책·기준은 모두 **`policy.py`** 한 곳에 정의되어 API·화면·테스트가 같은 값을 사용합니다.

---

## 3. 프로젝트 구조

```
protector-app/
├── app.py                 # Flask 앱 (스키마·마이그레이션·시드·3포털 API)
├── policy.py              # SSOT: 요금/취소·환불/지각·노쇼 보상/보관·파기/RBAC/SOS/라벨/양식
├── requirements.txt · Procfile · Dockerfile · render.yaml · .env.example · .dockerignore
├── DEPLOYMENT.md          # Render/Railway/Docker 배포 + GitHub Pages 500 원인·해결
├── templates/{guardian,manager,admin}.html
├── static/css/{app,admin}.css      # 접근성(17px·48px)·체험 배지·위저드·SOS·리포트 스타일
├── static/js/{common,guardian,manager,admin}.js
├── tests/test_app.py               # 기존 65개 (v2 정책에 맞춰 취소 테스트 2건 갱신)
├── tests/test_v2_features.py       # v2 10대 항목 33개 (멀티스레드 동시 수락·경계·RBAC·삭제 포함)
├── scripts/e2e_playwright.py       # 브라우저 E2E (55개 체크 + 스크린샷 31장)
└── docs/screenshots/               # E2E 스크린샷 (모바일 390×844 · 데스크톱 1280/1440)
```

### 데이터 모델 (v2 추가)

- 신규 테이블: `audit_logs`, `sos_events`, `sos_dispatches`, `care_reports`, `report_photos`, `alimtalk_logs`, `compensation_logs`, `checkins`, `retention_runs`
- 컬럼 추가(자동 마이그레이션 `MIGRATIONS`): `bookings`(quote_json·refund_amount/rate/tier·checkin_code/at/method·manager_loc_at/source·compensation_*·preferred_manager_id·exam_start/end_at·replacement_needed), `gigs`(ward·room·shift·shift_start/end·care_scope·precautions·checkin_code/at/method), `manager_profiles`(credential_*·insurance_*)
- 기존 DB 파일도 `init_db()` 실행 시 빠진 컬럼이 자동 추가됩니다.

---

## 4. 테스트

```bash
python3 -m pytest -q                      # 98 passed (기존 65 + v2 33)
```

- `tests/test_v2_features.py` 주요 검증:
  - SOS: 생성→수신확인, 10초 유예 취소, 유예 경과 차단(409), 전송 실패→재시도→수신확인, 권한 격리
  - 위치: 정상/2분 `연결 지연`/5분 `오래된 위치`, 매니저 위치 갱신, 무관한 사용자 403
  - RBAC: 타 보호자·타 매니저 403/404, 관리자 API 401, 감사로그 기록·필터, 환자 삭제 DB 행 제거, 보관기간 파기
  - 동시성: **멀티스레드 4명 동시 수락 → 정확히 1명 200 / 3명 409 `already_taken`**, 시간대 겹침 409, 간병 구인 동시 수락 3스레드
  - 견적/취소: 24h·2h 경계 단위 테스트(24.0→100%, 23.9999→50%, 2.0→50%, 1.9999→0%), 견적↔예약↔취소 미리보기↔실행 금액 일치
  - 리포트: 4줄 거부, 잘못된 이미지(400), 5MB 초과(413), RBAC 403, 공유 링크(비로그인·마스킹·만료), 삭제 시 파일·DB 행 잔존 없음
  - 알림/재예약: 대시보드 알림 목록, 재예약 prefill + 선호 매니저 자동 지원
  - 타임라인/배포: 5단계 상태 → 알림톡 5건, Dockerfile/render.yaml/DEPLOYMENT.md 검증
  - 보험·보상·체크인: 보험 배지·관리자 확인, 지각·노쇼 계산 경계, 보상 처리(환불·감액·대체 매칭·패널티), 코드/GPS 체크인

### 브라우저 E2E (Playwright, 스크린샷 31장)

```bash
# 별도 터미널에서 서버 실행
PROTECTOR_DB=/tmp/e2e.db PROTECTOR_UPLOAD_DIR=/tmp/e2e_up PORT=5055 python3 app.py
python3 scripts/e2e_playwright.py http://127.0.0.1:5055 docs/screenshots
```

- 검증 흐름: 로그인(체험 배지) → 메인(글씨 17px·버튼 48px·가로 넘침 없음) → 예약 스텝 위저드 1→4 → 예약 완료
  → 완료 예약 상세(리포트·타임라인·재예약) → SOS 발동·10초 카운트다운·오발송 취소 → 실시간 위치(마지막 수신 시각)
  → 매니저: 간병 구인 양식 확인 → 현장 인증 코드 체크인 → 5단계 진행 → 3줄 리포트+처방전 사진 업로드
  → 보호자: 리포트·사진·공유 링크 → 비로그인 공유 페이지 → 원클릭 재예약 → 대시보드 재진·복약 알림
  → 관리자: SOS 관제·감사로그·보관·파기·예약 상세·매니저 자격/보험 → 데스크톱 뷰포트 확인
- 결과: **55 checks passed, 스크린샷 31장, 콘솔/페이지 오류 0건**

---

## 5. 기존 기능 (v1 그대로 유지)

보호자 앱(온보딩·인증·회원가입·메인 지도·주소검색·예약·매니저 상세·실시간 위치·리뷰·간병구인·이용내역·환자관리·알림·채팅·커뮤니티·결제수단·쿠폰·고객센터·계정),
매니저 앱(구인 피드·지원·진행·등급·일정·수익·계정·메뉴),
관리자 웹(대시보드·회원·매니저·동행·구인·커뮤니티·리뷰·결제·정산·인센티브·신고·공지·FAQ·약관·메신저·계정) 모두 유지되며 v2 항목과 통합되어 있습니다.

---

## 6. GitHub / 배포 상태

- 정적 체험 랜딩: `https://tobby5300-dev.github.io/protector-app/` (저장소 `main` 루트의 `index.html`, 정적 전용)
- v2 풀스택: 이 코드가 **`v2-fullstack` 브랜치**에 있습니다. GitHub Pages 에서는 Flask 를 실행할 수 없으므로 Render/Railway/Docker 로 배포하세요 → `DEPLOYMENT.md`
