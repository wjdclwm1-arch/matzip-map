-- 매장 상세 정보 확장 (영업시간·휴무일·주차·메뉴판)
-- Supabase SQL Editor에서 한 번 실행

alter table places add column if not exists category text default '음식점';  -- 음식점 / 카페 / 술집
alter table places add column if not exists hours text;         -- 영업시간
alter table places add column if not exists closed_days text;   -- 휴무일
alter table places add column if not exists parking text;       -- 주차 안내
alter table places add column if not exists menus jsonb default '[]'::jsonb;  -- 대표 메뉴 [{name, price}]

-- 현재 원주 5곳은 모두 음식점
update places set category = '음식점' where name in ('까치둥지','평창한우마을 봉화산점','항아리보쌈돌돌이김치 본점','욜크 원주무실점','착한낙지 원주단계점');

-- 권한 확인 (anon/authenticated 는 읽기, service_role 은 전체)
grant select on places to anon, authenticated;
grant all on places to service_role;

-- 1) 까치둥지 — 카카오맵 등록 영업정보(2026-12-06), 메뉴는 네이버 플레이스 등록(2026-10)
update places set
  hours = '화~일 11:00 ~ 22:00 (브레이크 14:30 ~ 17:00)',
  closed_days = '매주 월요일',
  parking = '식당 앞 11:00~14:00 몇 대 · 바오로어린이집 앞 주차장, 원주고등학교 앞 공영주차장 이용',
  menus = '[
    {"name": "알탕 (1인)", "price": "15,000원"},
    {"name": "알 추가", "price": "9,000원"},
    {"name": "곤이 추가", "price": "8,000원"},
    {"name": "공기밥", "price": "1,000원"},
    {"name": "음료수", "price": "2,000원"},
    {"name": "소주·맥주", "price": "5,000원"}
  ]'::jsonb
where name = '까치둥지';

-- 2) 평창한우마을 봉화산점 — 카카오맵·네이버 플레이스(2026-10) 등록 정보
update places set
  hours = '매일 11:00 ~ 21:40 (브레이크 14:30 ~ 15:30 · 점심특선 11:00 ~ 14:30)',
  closed_days = '연중무휴',
  parking = '매장 전용 주차장 (약 80대 동시 주차)',
  menus = '[
    {"name": "상차림비 (1인, 7세 이하 무료)", "price": "4,000원"},
    {"name": "한우 육회 (200g)", "price": "25,000원"},
    {"name": "한우 육사시미 (150g)", "price": "27,000원"},
    {"name": "한우 장국밥 (점심특선)", "price": "9,000원"},
    {"name": "한우 육회비빔밥 (점심특선)", "price": "11,000원"},
    {"name": "한우맑은곰탕 (점심특선)", "price": "11,000원"},
    {"name": "한우 생불고기 (점심특선)", "price": "13,000원"},
    {"name": "한우물회 (점심특선)", "price": "13,000원"},
    {"name": "물냉면 (후식)", "price": "6,000원"}
  ]'::jsonb
where name = '평창한우마을 봉화산점';

-- 3) 항아리보쌈돌돌이김치 본점 — 네이버 플레이스 등록(2026-10) + 겨울메뉴는 카카오맵 등록
update places set
  hours = '매일 11:00 ~ 22:30',
  closed_days = '연중무휴',
  parking = '전용 주차장 없음 · 매장 앞 몇 대 / 맞은편 사설 유료주차장(30분 1,500원)',
  menus = '[
    {"name": "돌돌이보쌈 (소)", "price": "36,000원"},
    {"name": "돌돌이보쌈 (중)", "price": "43,000원"},
    {"name": "돌돌이보쌈 (대)", "price": "50,000원"},
    {"name": "회보쌈 (중)", "price": "52,000원"},
    {"name": "마늘보쌈 (중)", "price": "48,000원"},
    {"name": "생굴보쌈 (중, 겨울메뉴)", "price": "51,000원"},
    {"name": "쟁반국수 (소)", "price": "8,000원"},
    {"name": "물막국수", "price": "8,000원"}
  ]'::jsonb
where name = '항아리보쌈돌돌이김치 본점';

-- 4) 욜크 원주무실점 — 카카오맵 등록 메뉴(현재가)
update places set
  hours = '매일 11:00 ~ 21:00 (브레이크 15:00 ~ 17:00 · 라스트오더 20:15)',
  closed_days = '연중무휴',
  parking = '건물 주차장 무료 (2시간 지원)',
  menus = '[
    {"name": "김치 필라프", "price": "12,800원"},
    {"name": "스노우 크림 치즈 파스타", "price": "17,800원"},
    {"name": "홀 갈릭 오일 파스타", "price": "17,800원"},
    {"name": "스노우 빠네 파스타", "price": "19,800원"},
    {"name": "스파이시 비프 로제 파스타", "price": "23,800원"},
    {"name": "목살 스테이크", "price": "27,800원"},
    {"name": "채끝 스테이크", "price": "55,800원"},
    {"name": "2인 세트", "price": "51,000원"}
  ]'::jsonb
where name = '욜크 원주무실점';

-- 5) 착한낙지 원주단계점 — 카카오맵 등록 메뉴
update places set
  hours = '매일 11:00 ~ 21:00 (라스트오더 20:30)',
  closed_days = '연중무휴',
  parking = '매장 앞·옆 전용 주차장 (넓음, 무료)',
  menus = '[
    {"name": "낙지볶음덮밥", "price": "17,000원"},
    {"name": "황제갈낙탕", "price": "17,000원"},
    {"name": "산낙지", "price": "36,000원"},
    {"name": "연포탕 (소)", "price": "39,000원"},
    {"name": "낙지전골 (소)", "price": "39,000원"},
    {"name": "낙지해물파전", "price": "19,000원"},
    {"name": "왕새우튀김", "price": "12,000원"},
    {"name": "착한낙지모듬세트 (4인)", "price": "93,000원"}
  ]'::jsonb
where name = '착한낙지 원주단계점';
