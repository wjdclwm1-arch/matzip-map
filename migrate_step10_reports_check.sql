-- 10) 제보 테이블(reports) 스팸 방지 CHECK 제약
-- Supabase SQL Editor에서 한 번 실행 (재실행해도 안전: drop if exists → add → validate)
-- 앱 UI는 content 5~500자, report_type 은 edit/closed/new_place 만 보내지만,
-- API 를 직접 두드리는 봇은 UI 를 거치지 않으므로 DB 에서 한 번 더 막는다.

-- 1. 내용 길이: 공백만 있는 값·너무 짧은 값·1000자 이상 스팸 거부
alter table public.reports drop constraint if exists reports_content_len_check;
alter table public.reports add constraint reports_content_len_check
  check (content is not null and char_length(btrim(content)) between 5 and 1000) not valid;
alter table public.reports validate constraint reports_content_len_check;

-- 2. 매장 이름 길이: 빈 문자열·비정상적으로 긴 이름 거부 (새 맛집 추천은 값이 있을 수 있음)
alter table public.reports drop constraint if exists reports_place_name_len_check;
alter table public.reports add constraint reports_place_name_len_check
  check (place_name is null or char_length(btrim(place_name)) between 1 and 80) not valid;
alter table public.reports validate constraint reports_place_name_len_check;

-- 3. 상태값: 검토 대기/승인/거절 외의 값 거부 (anon 은 RLS 로 'pending' 만 넣을 수 있음)
alter table public.reports drop constraint if exists reports_status_check;
alter table public.reports add constraint reports_status_check
  check (status in ('pending', 'approved', 'rejected')) not valid;
alter table public.reports validate constraint reports_status_check;

-- 참고: report_type 허용값('closed','edit','new_place','recommend')은
-- migrate_step7.sql 의 reports_report_type_check 가 이미 막고 있어 그대로 둔다.

-- 확인용
-- select conname, pg_get_constraintdef(oid) from pg_constraint where conrelid='public.reports'::regclass order by conname;
-- select count(*) from public.reports;
