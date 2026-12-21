-- Protector (병원동행·간병 매칭 플랫폼) Supabase 초기 설정 SQL
-- Supabase Dashboard > SQL Editor > New query 에 붙여 넣고 Run 하세요.

create table if not exists public.protector_app_state (
  id text primary key,
  payload jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

-- Realtime 구독 활성화 (여러 기기 실시간 동기화용)
alter publication supabase_realtime add table public.protector_app_state;

-- Row Level Security 활성화
alter table public.protector_app_state enable row level security;

-- [프로토타입 테스트용 정책]
-- 로그인 없는 데모 공유를 위해 anon 키로 읽기/쓰기를 허용합니다.
-- 정식 서비스 출시 전에는 반드시 Supabase Auth 로그인 기반으로 정책을 강화하세요!
drop policy if exists "allow_prototype_read" on public.protector_app_state;
create policy "allow_prototype_read"
  on public.protector_app_state
  for select
  using (true);

drop policy if exists "allow_prototype_insert" on public.protector_app_state;
create policy "allow_prototype_insert"
  on public.protector_app_state
  for insert
  with check (true);

drop policy if exists "allow_prototype_update" on public.protector_app_state;
create policy "allow_prototype_update"
  on public.protector_app_state
  for update
  using (true)
  with check (true);
