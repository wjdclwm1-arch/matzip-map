-- 7) 거품 뺀 실속 관심도 (7가지 규칙 합산)
-- Supabase SQL Editor에서 한 번 실행

alter table places add column if not exists ad_ratio numeric;                        -- 광고성 글 비율(%)
alter table places add column if not exists is_ad_clean boolean default false;       -- 광고 청정 (5% 미만 + 표본 10건 이상)
alter table places add column if not exists real_score integer default 0;            -- 거품 뺀 실속 관심도 0~100
alter table places add column if not exists score_summary text;                      -- 한 줄 근거
alter table places add column if not exists score_parts jsonb default '{}'::jsonb;   -- 점수 세부 지표(계산용)
alter table places add column if not exists recent_blogs jsonb default '[]'::jsonb;  -- 광고 거른 최신 후기 [{title,link,date}]

update places set is_ad_clean = false where is_ad_clean is null;
update places set score_parts = '{}'::jsonb where score_parts is null;
update places set recent_blogs = '[]'::jsonb where recent_blogs is null;

-- 읽기 권한 (anon/authenticated 는 읽기, service_role 은 전체)
grant select on places to anon, authenticated;
grant all on places to service_role;

-- 확인
-- select id, name, real_score, ad_ratio, is_ad_clean, score_summary from places order by real_score desc;
