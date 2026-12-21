# Protector (병원동행·간병 통합 앱) 배포 가이드

이 패키지 하나로 **GitHub Pages 무료 웹 배포**와 **Supabase 실시간 DB 연동**을 바로 시작할 수 있습니다.

## 포함된 파일
- `index.html` : 보호자 앱 · 매니저 앱 · 관리자 웹 통합 프로토타입 (Supabase 실시간 동기화 내장)
- `schema.sql` : Supabase SQL Editor에 1회 실행할 테이블/실시간 구독 생성 스크립트
- `README.md` : 배포 및 연결 안내서

## 1. GitHub Pages로 남에게 보여주기 (약 2분)
1. GitHub에 로그인 후 새 저장소(예: `protector-app`, Public)를 만듭니다.
2. `index.html` 파일을 업로드하고 Commit 합니다.
3. 저장소 상단 **Settings → Pages**로 이동합니다.
4. Source를 `Deploy from a branch`, Branch를 `main` / `(root)`로 저장합니다.
5. 약 1분 뒤 생성되는 `https://본인아이디.github.io/protector-app/` 링크를 공유하면 누구나 접속할 수 있습니다.

## 2. Supabase 실시간 DB 연결하기 (약 3분)
1. [Supabase](https://supabase.com/)에서 새 프로젝트를 생성합니다.
2. 좌측 메뉴 **SQL Editor → New query**에 `schema.sql` 내용을 붙여 넣고 **Run** 합니다.
3. 좌측 메뉴 **Project Settings → API**에서 아래 **2가지 공개 값만** 복사합니다.
   - `Project URL` (예: `https://xxxx.supabase.co`)
   - `anon public key` (⚠️ **`service_role` 비밀 키는 절대 사용하지 마세요!**)
4. 배포된 웹 페이지 우측 상단 **`로컬 모드` 버튼**을 누르고 두 값을 붙여 넣은 뒤 **저장 및 연결 테스트**를 누릅니다.
5. 상태 점이 초록색 **`실시간 DB`**로 바뀌면, 다른 휴대폰·PC에서도 같은 변경 사항이 실시간으로 동기화됩니다.

## 보안 체크 (실서비스 전환 시)
- 현재 `schema.sql`은 데모/테스트 편의를 위해 로그인 없이 공유되도록 설정되어 있습니다.
- 실제 고객 개인정보·결제 데이터를 다루기 전에는 **Supabase Auth(카카오/구글/이메일 로그인)**, 사용자별 RLS 권한 정책, 정식 PG·본인인증 서버 API를 반드시 적용하세요.
