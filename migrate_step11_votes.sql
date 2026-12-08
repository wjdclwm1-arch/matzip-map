-- 11) v29: '가봤어요' 한 번 탭 투표 (place_votes) + 집계 뷰
-- Supabase SQL Editor에서 한 번 실행 (재실행해도 안전)

create table if not exists public.place_votes (
  place_id   bigint  not null,
  client_id  text    not null,          -- 앱이 만든 익명 기기 id (uuid). 개인정보 아님
  week_key   text    not null,          -- ISO 주차 'YYYY-Www' — 매장·기기별 주 1회 제한
  vote       smallint not null check (vote in (-1, 1)),   -- 1 = 가봤어요, -1 = 아쉬워요
  created_at timestamptz not null default now(),
  primary key (place_id, client_id, week_key)             -- 같은 주에 두 번 넣으면 409
);

create index if not exists place_votes_place_idx on public.place_votes (place_id);

alter table public.place_votes enable row level security;

-- anon 은 '넣기'만. 읽기/수정/삭제 정책을 만들지 않아 남의 투표 기록을 볼 수 없다.
drop policy if exists place_votes_anon_insert on public.place_votes;
create policy place_votes_anon_insert on public.place_votes
  for insert to anon, authenticated
  with check (
    vote in (-1, 1)
    and place_id > 0
    and char_length(client_id) between 8 and 40
    and week_key ~ '^[0-9]{4}-W[0-9]{2}$'
  );

revoke all on public.place_votes from anon, authenticated;
grant insert on public.place_votes to anon, authenticated;
grant all on public.place_votes to service_role;

-- 집계는 뷰로만 공개 (개별 행은 비공개). 뷰는 소유자(postgres) 권한으로 RLS를 지나간다.
create or replace view public.place_vote_counts as
  select place_id,
         count(*) filter (where vote = 1)::int  as up,
         count(*) filter (where vote = -1)::int as down
  from public.place_votes
  group by place_id;

revoke all on public.place_vote_counts from anon, authenticated;
grant select on public.place_vote_counts to anon, authenticated;
grant select on public.place_vote_counts to service_role;

-- 확인용
-- select * from public.place_vote_counts order by place_id limit 10;
-- select count(*) from public.place_votes;
