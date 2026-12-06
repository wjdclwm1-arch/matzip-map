-- 7) 상세 스펙 확장 + 제보 대기함(reports) + 점수 변화(prev_score)
-- Supabase SQL Editor에서 한 번 실행

-- 1. places 확장 컬럼
alter table places add column if not exists phone text;                          -- 매장 전화번호 (확인된 값만)
alter table places add column if not exists nearest_bus text;                    -- 가장 가까운 버스정류장 + 도보 시간/거리
alter table places add column if not exists is_local_only boolean;               -- 원주 로컬 단독 매장이면 true, 전국 체인/프랜차이즈면 false
alter table places add column if not exists features jsonb default '[]'::jsonb;  -- 실제 확인된 편의·식사 태그만
alter table places add column if not exists price_range integer;                 -- 대표 메뉴 기준 1인 평균 가격(원)
alter table places add column if not exists one_liner text;                      -- 확인된 특징 기반 한 줄 요약
alter table places add column if not exists prev_score integer default 0;        -- 직전 점수 (상승/하락 화살표)
alter table places add column if not exists last_order text;                     -- 라스트오더 'HH:MM' (확인된 곳만)
alter table places add column if not exists break_end text;                      -- 브레이크 종료 'HH:MM' (확인된 곳만)

update places set features = '[]'::jsonb where features is null;
update places set prev_score = 0 where prev_score is null;
-- 첫 배포 시에는 비교 대상이 없으므로 현재 점수를 기준값으로 저장
update places set prev_score = coalesce(real_score, 0) where prev_score = 0;

-- 2. 확인된 실제 정보만 입력 (2026-12-06 카카오맵 등록 영업정보 · 네이버 플레이스 메뉴 기준, 확인 안 된 값은 null 유지)

-- 까치둥지 : 원주 단일 매장. 카카오맵 영업정보 033-761-8008
update places set
  phone = '033-761-8008',
  nearest_bus = '원주중학교 정류장 · 도보 약 4분(300m)',
  is_local_only = true,
  features = '["주차가능(11~14시)","2인분부터 주문"]'::jsonb,
  price_range = 15000,
  one_liner = '동태 알탕·곤이 전문점 · 점심시간 웨이팅 있음',
  break_end = '17:00',
  last_order = null
where name = '까치둥지';

-- 평창한우마을 봉화산점 : 정육식당, 개인룸·단체석·유아의자(카카오맵 매장정보)
update places set
  phone = '033-731-8819',
  nearest_bus = null,
  is_local_only = false,
  features = '["정육식당","개인룸","단체석","유아의자","점심특선","전용주차"]'::jsonb,
  price_range = 25000,
  one_liner = '정육 코너에서 고른 한우를 구워 먹는 정육식당 · 개인룸·단체 가능',
  break_end = '15:30',
  last_order = null
where name = '평창한우마을 봉화산점';

-- 항아리보쌈돌돌이김치 본점 : 단체석·프라이빗룸·점심특선, 주차는 맞은편 유료(30분 1,500원)
update places set
  phone = '033-742-8953',
  nearest_bus = '금불사거리 정류장 · 도보 약 5분(300m)',
  is_local_only = false,
  features = '["단체석","프라이빗룸","점심특선","유료주차"]'::jsonb,
  price_range = 17000,
  one_liner = '돌돌이 김치와 수육을 함께 내는 보쌈 전문점 · 단체석·프라이빗룸',
  break_end = null,
  last_order = null
where name = '항아리보쌈돌돌이김치 본점';

-- 욜크 원주무실점 : 단체석·유아의자·채식메뉴·콜키지(카카오맵 매장정보/블로그), 2시간 무료 주차
update places set
  phone = '0503-7151-8678',
  nearest_bus = '로아노크사거리 정류장 · 도보 약 6분(400m)',
  is_local_only = true,
  features = '["단체석","유아의자","채식메뉴","콜키지부과","주차무료(2시간)","예약가능"]'::jsonb,
  price_range = 17800,
  one_liner = '빠네·크림 파스타와 스테이크 중심 유럽풍 레스토랑 · 2시간 무료 주차',
  break_end = '17:00',
  last_order = '20:15'
where name = '욜크 원주무실점';

-- 착한낙지 원주단계점 : 단체석·유아의자·키즈메뉴, 넓은 전용 주차(카카오맵 매장정보)
update places set
  phone = '033-744-7767',
  nearest_bus = null,
  is_local_only = false,
  features = '["단체석","유아의자","키즈메뉴","전용주차"]'::jsonb,
  price_range = 17000,
  one_liner = '낙지볶음·연포탕 등 낙지 요리 전문점 · 넓은 전용 주차장',
  break_end = null,
  last_order = '20:30'
where name = '착한낙지 원주단계점';

-- 3. 제보 대기함 (즉시 반영 없음 · 승인 전까지 아무도 읽을 수 없음)
create table if not exists reports (
  id bigint generated always as identity primary key,
  place_id bigint,
  place_name text,
  report_type text check (report_type in ('closed','edit','new_place','recommend')),
  content text,
  photo_name text,
  lat numeric,
  lng numeric,
  created_at timestamptz default now(),
  status text default 'pending'
);

alter table reports enable row level security;

-- anon 은 '넣기'만. 읽기/수정/삭제 정책을 만들지 않아 남의 제보 열람·조작 불가
drop policy if exists reports_anon_insert on reports;
create policy reports_anon_insert on reports
  for insert to anon, authenticated
  with check (status = 'pending');

revoke all on reports from anon, authenticated;
grant insert on reports to anon, authenticated;
grant all on reports to service_role;

-- 확인
-- select id, name, phone, nearest_bus, is_local_only, features, price_range, one_liner, prev_score from places order by id;
-- select * from reports order by id desc limit 5;
