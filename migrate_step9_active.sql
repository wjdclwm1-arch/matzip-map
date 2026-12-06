-- step9: 공개 여부(is_active) + 사진 21일 임시 캐시(fetched_at)
-- Supabase SQL Editor에서 한 번 실행
--
-- 1) places.is_active
--    발굴한 후보는 is_active = false 로 넣어두고,
--    점수·광고 비율 검증을 통과한 매장만 true 로 바꿔 지도에 공개한다.
--    (index.html 은 is_active=true 인 매장만 조회한다)
alter table places add column if not exists is_active boolean not null default true;
create index if not exists places_is_active_idx on places (is_active);

-- 2) place_photos.fetched_at
--    NAVER API HUB 이용약관: 검색 결과(사진)는 서버에 최대 21일까지만 임시 보관.
--    collect_photos.py 가 실행할 때마다 매장 사진을 지우고 최신 결과로 교체하며,
--    fetched_at 이 21일을 넘긴 행은 함께 삭제한다.
alter table place_photos add column if not exists fetched_at timestamptz not null default now();
create index if not exists place_photos_fetched_at_idx on place_photos (fetched_at);

-- 3) 확인
-- select is_active, count(*) from places group by is_active;
-- select count(*), min(fetched_at), max(fetched_at) from place_photos;
