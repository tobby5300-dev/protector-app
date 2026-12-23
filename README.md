# protector v2 (재구축)

병원동행·간병인 매칭 보호자/매니저/관리자 체험판. 배포본 프론트엔드를 내려받아 백엔드를 새로 구현했다.

## 실행
```
pip install -r requirements.txt
ADMIN_PASSWORD='강한비밀번호' python server.py   # PORT 환경변수 지원
```
- 보호자 `/`, 매니저 `/manager`, 관리자 `/admin`
- 체험 계정: 보호자 010-1234-1234/1234, 매니저 010-2222-3333/1234
- **관리자 비밀번호는 코드에 없다.** `ADMIN_PASSWORD` 환경변수가 없으면 관리자 로그인이 비활성화된다.

## 영구 DB (재배포 초기화 방지)
- `DATABASE_URL`이 있으면 Postgres, 없으면 SQLite 파일(`protector.db`).
- Render: 대시보드 → New → PostgreSQL 생성 → Internal Database URL을 웹 서비스 환경변수 `DATABASE_URL`에 붙여넣기.
- Supabase: 프로젝트 → Settings → Database → Connection string(URI)을 `DATABASE_URL`에 설정.
- Render 무료 웹 서비스 파일시스템은 재배포 시 초기화되므로, 실제 운영은 반드시 Postgres 연결.

## 무료 플랜 슬립
Render 무료 플랜은 15분간 접속이 없으면 잠들고, 첫 화면이 수십 초 걸릴 수 있다. 유료 전환 또는 외부 핑으로 완화 가능.

## 보안 수정
- 로그인/회원 응답에서 비밀번호 해시 제거(sanitize), scrypt 해시 저장, 세션 쿠키 HttpOnly+SameSite, 토큰은 해시로 저장.
- 비로그인 API 401, 일반 회원 관리자 API 403, 관계없는 예약 접근 차단.
- 동시 수락 방지(상태+버전 체크, 409), 매니저 시간 겹침 방지, 견적 스냅샷, 환불 24h전 100%/12~24h 50%/12h미만 0%.

## 체험용 / 미연동
실제 결제·본인인증·문자/알림톡·119는 연동되지 않았고 화면에 체험용으로 표시된다.
연동 자리: `PG_API_KEY`(결제), `PASS_API_KEY`(본인인증), `SMS_API_KEY`(문자). 미설정 시 체험용으로 동작한다.

## 큰 글씨 모드
우하단 '큰 글씨' 버튼 토글, localStorage 저장.
