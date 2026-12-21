# protector-app v2 배포 가이드 (Render · Railway · Docker · GitHub Pages 안내)

이 문서는 **protector-app v2 (Flask + SQLite 3포털)** 을 실제 인터넷에 올리는 방법과,
**GitHub Pages** 에서 왜 동적 Flask 앱이 돌지 않는지(그리고 이전에 Pages URL 이 500/빈 응답이었던 원인과 해결책)를 정리합니다.

---

## 0. 먼저 확인: 지금 무엇이 배포되어 있나?

| 대상 | 내용 | 상태 (2026-12-22 08:02 KST 확인) |
|---|---|---|
| GitHub `tobby5300-dev/protector-app` `main` | 정적 단일 HTML 프로토타입 `index.html` + `schema.sql` (Supabase 동기화용) | 정상 |
| GitHub Pages `https://tobby5300-dev.github.io/protector-app/` | `main` 루트의 `index.html` 을 정적 호스팅 (build_type: legacy) | **HTTP 200** (165,269 bytes) — 2026-12-22 08:02 KST `curl -L` 로 재확인 |
| GitHub `v2-fullstack` 브랜치 | 이 문서가 들어 있는 **Flask + SQLite 풀스택 v2** (Dockerfile · render.yaml 포함) | 푸시됨 |

### 이전에 GitHub Pages 가 HTTP 500 / 빈 응답이었던 이유
GitHub Pages 는 **정적 파일(HTML/CSS/JS)만** 호스팅합니다. Flask 의 `app.py`·SQLite·`/api/*` 는 실행되지 않습니다.
Pages 가 500 또는 빈 화면을 내는 전형적인 원인은 다음입니다.

1. **Pages 빌드 미완료/실패**: 첫 배포 직후 또는 `index.html` 을 방금 올린 직후에는 빌드가 끝날 때까지 404/500 이 잠깐 뜹니다. (Settings → Pages 의 상태 표시가 초록이 될 때까지 1~3분 대기)
2. **Jekyll 빌드 실패**: 정적 HTML 에 Jekyll 이 해석하는 `{{ }}` / `{% %}` 문법(예: 템플릿 문자열)이 섞여 있으면 Jekyll 빌드가 실패해 500 이 납니다. 해결: 저장소 루트에 `.nojekyll` 파일을 두거나, 템플릿 문법을 `&#123;&#123;` 로 이스케이프합니다.
3. **Pages Source 미설정/브랜치 불일치**: Settings → Pages → Source 가 `Deploy from a branch` → `main` / `(root)` 가 아니면 404/500.
4. **Flask 앱을 Pages 에 올리려 한 경우**: `python app.py` 는 Pages 에서 실행될 수 없으므로, 정적 `index.html` 이 있어도 API 호출(`/api/*`)이 전부 실패하며 빈 화면/오류가 됩니다. → 아래 Render/Railway/Docker 로 배포해야 합니다.

현재는 `main` 의 `index.html` 이 정상적으로 배포되어 **200** 응답을 확인했습니다. v2 풀스택 앱은 `v2-fullstack` 브랜치에 있으며 **GitHub Pages 에서 동적 실행은 불가**합니다. 정적 체험 랜딩은 기존 `main` 의 `index.html` 을 그대로 쓰고, 실제 기능은 아래 호스팅에 올립니다.

---

## 1. Render 에 배포하기 (가장 간단)

준비물: GitHub 저장소, Render 계정.

1. Render 대시보드 → **New → Blueprint** → `tobby5300-dev/protector-app` 선택.
2. Blueprint 파일(`render.yaml`)이 자동 인식됩니다. 브랜치가 `v2-fullstack` 로 되어 있는지 확인합니다.
3. **Apply** → 빌드(`pip install -r requirements.txt`) → 시작(`gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60`).
4. 헬스체크: `GET /healthz` → `{"ok": true, "status": "up"}`.
5. 배포 완료 후 주소 `https://protector-app.onrender.com/` (보호자), `/manager` (매니저), `/admin` (관리자).

> **무료 플랜 주의**: Render 무료 플랜은 Persistent Disk 미지원 → `disk` 블록을 빼면 배포/재시작 때마다 SQLite 가 초기화됩니다(체험용 데모에는 충분). 유지하려면 Starter 플랜 + `disk` 블록 유지.
> 무료 플랜은 15분 비활성 시 슬립 → 첫 요청이 수 초 걸릴 수 있습니다.

### render.yaml 주요 값
| 키 | 값 | 설명 |
|---|---|---|
| `SECRET_KEY` | `generateValue: true` | 세션 서명 키 자동 생성 |
| `PROTECTOR_DB` | `/var/data/protector.db` | SQLite DB 경로(영구 디스크) |
| `PROTECTOR_UPLOAD_DIR` | `/var/data/uploads` | 리포트 사진 저장 폴더 |
| `PROTECTOR_MAX_PHOTO_MB` | `5` | 사진 1장 최대 용량 |
| `PROTECTOR_DEMO_MODE` | `1` | 체험용 모드 표시 |
| `healthCheckPath` | `/healthz` | 헬스체크 |

---

## 2. Railway 에 배포하기

1. Railway → **New Project → Deploy from GitHub repo** → `tobby5300-dev/protector-app` → 브랜치 `v2-fullstack`.
2. Railway 가 루트의 **`Dockerfile`** 을 자동 감지해 빌드합니다. (별도 설정 불필요)
3. **Variables** 에서 아래를 추가:
   - `SECRET_KEY` = 길고 무작위인 문자열
   - `PROTECTOR_DB` = `/data/protector.db`
   - `PROTECTOR_UPLOAD_DIR` = `/data/uploads`
4. **Settings → Volumes** → Mount path `/data` (DB·사진 영구 보관). 없으면 재배포 시 초기화.
5. **Settings → Networking → Generate Domain** → 공개 URL 생성. `PORT` 는 Railway 가 자동 주입합니다.
6. 헬스체크 경로 `/healthz`.

---

## 3. Docker 로 직접 실행하기

```bash
docker build -t protector-app-v2 .
docker run -d --name protector -p 8000:8000 \
  -e SECRET_KEY="$(openssl rand -hex 32)" \
  -e PROTECTOR_DB=/data/protector.db \
  -e PROTECTOR_UPLOAD_DIR=/data/uploads \
  -v protector-data:/data \
  protector-app-v2
# → http://localhost:8000 (보호자) · /manager · /admin
```

로컬(Python) 실행:

```bash
python3 -m pip install -r requirements.txt
PROTECTOR_DB=./protector.db PROTECTOR_UPLOAD_DIR=./uploads python3 app.py
# 또는 운영 모드: gunicorn app:app --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 60
```

---

## 4. 환경변수 목록 (.env.example 참고)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `SECRET_KEY` | `protector-demo-secret-key` | Flask 세션 서명 키 — **운영에서는 반드시 교체** |
| `PROTECTOR_DB` | `./protector.db` | SQLite DB 파일 경로 |
| `PROTECTOR_UPLOAD_DIR` | `./uploads` | 진료 리포트 사진 저장 폴더 |
| `PROTECTOR_MAX_PHOTO_MB` | `5` | 사진 1장 최대 크기(MB) |
| `PROTECTOR_DEMO_MODE` | `1` | 체험용 데모 모드 표시 |
| `PORT` | `8000` | 서버 포트 (Render/Railway 자동 주입) |

---

## 5. 배포 후 확인 체크리스트

- [ ] `GET /healthz` → `{"ok": true, "status": "up"}`
- [ ] `GET /api/meta` → `"demo_mode": true`, `"demo_notice"` 에 체험용 안내 포함
- [ ] 보호자 로그인 `010-1234-1234` / `1234` → 메인 화면 "체험용" 배지 표시
- [ ] 매니저 로그인 `010-2222-3333` / `1234`, 관리자 `admin` / `admin123`
- [ ] 예약 스텝 위저드(1→4) → 견적·환불 규칙 → 체험 예약 신청
- [ ] SOS 발동 → 10초 유예 내 "오발송 취소" → 관리자 화면에서 SOS 확인
- [ ] 진료 리포트 사진 업로드(`/data/uploads` 또는 `PROTECTOR_UPLOAD_DIR` 에 파일 생성) → 공유 링크 열기
- [ ] 관리자 → 감사로그 / 보관·파기 화면 정상 표시

---

## 6. SQLite 운용 주의사항 (실서비스 전환 시)

- **단일 인스턴스** 권장: SQLite + 업로드 파일은 로컬 디스크에 있으므로 서버를 2대 이상으로 늘리면 DB 가 갈라집니다. Gunicorn 은 `--workers 2 --threads 4` 처럼 **같은 컨테이너 안** 에서만 늘리세요.
- 동시 수락(accept)·고용(hire)은 `BEGIN IMMEDIATE` + 조건부 `UPDATE ... WHERE status='received' AND manager_id IS NULL` 로 보호되어 있습니다.
- 실서비스 규모가 되면 PostgreSQL/Supabase 등 외부 DB 와 오브젝트 스토리지(S3 등)로 이전하고, `PROTECTOR_DB` 대신 DB URL 을 쓰도록 `app.py` 의 연결부만 교체하면 됩니다.

## 7. 체험용(데모) vs 실제 연동 구분

| 기능 | 현재(체험용) | 실서비스 전환 시 필요한 것 |
|---|---|---|
| 본인인증 | 모의 인증(토큰 `demo-verify-token`) | PASS/토스 본인인증 API 계약 |
| 결제·환불 | 모의 결제/모의 환불 레코드 | PG(토스페이먼츠/포트원) 계약·웹훅 검증 |
| 위치 | 체험용 위치 시뮬레이션 + 수신 시각/지연 경고 | 지도 API 키, 앱 백그라운드 GPS |
| SOS | 수신자 앱 알림·기록만 (119 자동 신고 없음) | 119/응급 연계는 별도 법적·기술 검토 필요 |
| 알림톡 | 발송 내역만 기록(체험용) | 카카오 알림톡 발신 프로필·템플릿 심사 |
| 자격·보험 확인 | 관리자 수기 확인(체험용 배지) | 자격증 진위확인 API, 보험사 증권 검증 |
| 공유 링크 | 토큰 링크(7일 만료), 체험용 안내 배지 | 공개 범위·접근 로그 정책 법률 검토 |

## 8. GitHub Pages 정적 체험 랜딩과의 관계

- `main` 브랜치의 `index.html` 은 **정적 체험용 프로토타입**으로 GitHub Pages (`https://tobby5300-dev.github.io/protector-app/`) 에서 계속 열립니다.
- v2 Flask 앱은 `v2-fullstack` 브랜치에 있으며, GitHub Pages 로는 실행되지 않습니다. 정적 랜딩에서 v2 로 연결하려면 배포된 Render/Railway URL 로 링크하거나, `index.html` 상단에 "실제 동작 앱은 OO 링크" 안내를 추가하세요.
- Pages 빌드가 다시 500 이 나면: 저장소 루트에 `.nojekyll` 추가 → Settings → Pages Source 가 `main / (root)` 인지 확인 → Actions/Pages 빌드 로그 확인.
