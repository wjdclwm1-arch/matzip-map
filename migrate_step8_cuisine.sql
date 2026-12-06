-- Supabase SQL Editor에서 한 번 실행 (이미 있으면 건너뜀)
alter table places add column if not exists cuisine text;                    -- 한식 / 고기·구이 / 탕·찌개·국밥 / 양식·파스타 / 일식·중식 / 분식 / 빵·디저트
alter table places add column if not exists situations text[] default '{}';  -- 혼밥 / 데이트·분위기 / 가족 외식 / 회식·단체 / 아이 동반

-- 예시: 직접 지정하고 싶을 때 (이름은 실제 식당으로 바꾸세요)
-- update places set cuisine = '고기·구이', situations = '{가족 외식,회식·단체}' where name like '%평창한우마을%';
