"""
원주 시내 맛집 후보 발굴 (카카오 로컬 API) → Supabase places 에 is_active=false 로 적재

동작
 1) 원주 주요 동네/상권 14곳(무실·단계·단구·명륜·중앙·반곡·관설·행구·흥업·태장·우산·개운·일산·봉산)을
    거점 좌표 + 반경 800m(일부 상권은 거점 2개)로 나눠 카카오 카테고리 검색을 돌린다.
      FD6 = 음식점(술집 포함), CE7 = 카페
 2) 대형 프랜차이즈·패스트푸드·편의점·대형마트 등을 거르고, 같은 가게(카카오 id/이름) 중복을 제거한다.
 3) 카카오 category_name 을 앱의 category(음식점/카페/술집)·cuisine(한식/고기·구이/탕·찌개·국밥/
    양식·파스타/일식·중식/분식/빵·디저트)으로 자동 매핑한다.
 4) 동네마다 음식점 8곳·카페 3곳까지(가까운 순) 골라 DB에 is_active=false 로 넣는다.
    → 공개 전환은 점수(collect_naver/collect_search_trend) 확인 후 별도로 한다.
    기존 매장(이미 DB에 있는 이름)은 건드리지 않는다.

환경변수
  KAKAO_REST_KEY                카카오 개발자 앱의 REST API 키 (필수, 코드에 하드코딩하지 않음)
  SUPABASE_URL                  https://xxxx.supabase.co
  SUPABASE_SERVICE_KEY          service_role 키 (있으면 DB에 바로 적재)
  선택: FOOD_PER_DISTRICT(기본 8), CAFE_PER_DISTRICT(기본 3), OUT_DIR(기본 .),
        DRY_RUN=1 (파일만 만들고 DB에 쓰지 않음), MAX_CANDIDATES(기본 200)

SUPABASE_SERVICE_KEY 가 없으면 DB에 쓰지 않고
  {OUT_DIR}/wonju_candidates.json  (후보 목록)
  {OUT_DIR}/wonju_insert.sql       (SQL Editor에서 실행할 insert 문)
을 만든다.
"""
import os, sys, json, time, re, urllib.request, urllib.parse
from collections import OrderedDict

KAKAO_KEY = os.environ.get("KAKAO_REST_KEY")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
FOOD_PER_DISTRICT = int(os.environ.get("FOOD_PER_DISTRICT", "8"))
CAFE_PER_DISTRICT = int(os.environ.get("CAFE_PER_DISTRICT", "3"))
MAX_CANDIDATES = int(os.environ.get("MAX_CANDIDATES", "200"))
OUT_DIR = os.environ.get("OUT_DIR", ".")
DRY_RUN = os.environ.get("DRY_RUN") == "1"

if not KAKAO_KEY:
    sys.exit("환경변수 KAKAO_REST_KEY(카카오 REST API 키)를 먼저 설정하세요.")

# ---------------------------------------------------------------- 거점(동네/상권)
# 좌표는 카카오 카테고리 검색을 돌려 상권 한가운데가 잡히는지 확인한 값.
# 상권이 넓거나 밀집한 곳은 거점을 2개 두어 45건(3페이지) 제한을 피한다.
DISTRICTS = [
    ("무실동", [(127.9202, 37.3422), (127.9283, 37.3389)], 800),
    ("단계동", [(127.9290, 37.3486), (127.9235, 37.3445)], 800),
    ("단구동", [(127.9455, 37.3235), (127.9505, 37.3290)], 800),
    ("명륜동", [(127.9440, 37.3355), (127.9500, 37.3380)], 800),
    ("중앙동", [(127.9490, 37.3440), (127.9445, 37.3480)], 800),
    ("반곡혁신도시", [(127.9680, 37.3260), (127.9630, 37.3320)], 800),
    ("관설동", [(127.9300, 37.3180)], 900),
    ("행구동", [(127.9650, 37.3360)], 900),
    ("흥업면", [(127.8875, 37.3327)], 1000),
    ("태장동", [(127.9430, 37.3720), (127.9475, 37.3760)], 800),
    ("우산동", [(127.9450, 37.3560), (127.9405, 37.3600)], 800),
    ("개운동", [(127.9550, 37.3390)], 800),
    ("일산동", [(127.9420, 37.3460), (127.9450, 37.3430)], 800),
    ("봉산동", [(127.9600, 37.3500)], 800),
]

# ---------------------------------------------------------------- 제외: 대형 프랜차이즈 등
CHAIN_WORDS = [
    # 패스트푸드·버거
    "맥도날드", "롯데리아", "버거킹", "KFC", "맘스터치", "서브웨이", "써브웨이",
    "노브랜드버거", "이삭토스트", "한솔", "퀴즈노스", "파이브가이즈", "쉐이크쉑",
    # 치킨 프랜차이즈
    "처갓집", "호식이", "굽네", "교촌", "BBQ", "비비큐", "BHC", "노랑통닭", "60계",
    "페리카나", "멕시카나", "지코바", "또래오래", "네네치킨", "푸라닭", "바른치킨",
    "가마로", "원할머니", "자담", "봉구스", "또봉이", "치킨플러스",
    # 피자
    "도미노", "피자헛", "미스터피자", "파파존스", "반올림피자", "피자스쿨", "알볼로", "피자스쿨",
    # 커피·베이커리·디저트 프랜차이즈
    "스타벅스", "투썸", "메가MGC", "메가커피", "컴포즈커피", "이디야", "빽다방", "커피빈",
    "폴바셋", "커피에반하다", "달콤커피", "더벤티", "매머드", "하삼동", "와이퍼스",
    "탐앤탐스", "엔제리너스", "할리스", "파스쿠찌", "카페베네", "커피명가", "커피베이",
    "파리바게뜨", "뚜레쥬르", "던킨", "배스킨", "크리스피크림", "설빙", "요거트",
    "나뚜루", "베스킨", "매일유업", "우지커피", "천씨씨커피", "커피스미스",
    # 편의점·대형마트
    "GS25", "CU편의점", "세븐일레븐", "이마트", "홈플러스", "롯데마트", "코스트코",
    "하나로마트", "롯데슈퍼", "노브랜드",
    # 분식·김밥·한식 프랜차이즈
    "김밥천국", "김가네", "바르다김선생", "본죽", "본도시락", "엽기떡볶이", "신전떡볶이",
    "명랑핫도그", "두끼", "홍콩반점", "백채", "한신포차", "김家네", "죽이야기",
    "고봉민김밥", "청년다방", "응급실떡볶이", "삼첩분식", "미스터떡볶이", "떡볶이참잘하는집",
    "맥주창고", "역전할머니", "호프잔", "훕훕",
    # 그 밖에 지점을 여럿 둔 프랜차이즈
    "7번가피자", "투다리", "간이역", "찐이야", "수백당", "밥풀릭스", "오공김밥",
    "탕참", "고기듬뿍", "쭈꾸미협동조합", "조선명가", "경성꽈배기", "명륜진사갈비",
]
# 음식점·카페로 보기 어려운 업종(놀이시설·골프연습장·병원 구내식당 등)
NON_FOOD_WORDS = [
    "골프", "스크린", "병원", "델라코트", "키즈", "놀이", "웰스토리", "마트",
    "백화점", "휴게소", "구내식당", "요양", "어린이집", "학원", "부동산", "은행",
    "약국", "주유소", "세차", "동물병원", "사우나", "찜질방", "노래방",
]
# 카카오 업종으로 바로 거르는 것
CHAIN_CATEGORY = re.compile(r"편의점|대형마트|패스트푸드|대형\s*프랜차이즈")

# ---------------------------------------------------------------- 업종 → 분류
CUISINE_RULES = [
    ("빵·디저트", r"카페|디저트|베이커리|제과|빵|커피|아이스크림|떡|도넛|브런치"),
    ("분식", r"분식|떡볶이|김밥"),
    ("탕·찌개·국밥", r"국밥|탕|찌개|전골|해장국|순대|곰탕|설렁탕|감자탕|국수|칼국수|막국수"),
    ("고기·구이", r"육류|고기|구이|갈비|삼겹|곱창|막창|한우|족발|보쌈|닭|오리|치킨"),
    ("양식·파스타", r"양식|파스타|스테이크|피자|이탈리|햄버거|브런치|샐러드|호프"),
    ("일식·중식", r"일식|초밥|스시|돈가스|돈까스|라멘|우동|중식|중국|짜장|짬뽕|마라|횟집|회|아시아"),
    ("한식", r"한식|백반|죽|쌈밥|냉면|낙지|해물|생선|찜|포장마차|주점|술집|뷔페|야식"),
]


def cuisine_from(category_name):
    text = category_name or ""
    for label, pattern in CUISINE_RULES:
        if re.search(pattern, text):
            return label
    return None


def category_from(code, category_name):
    name = category_name or ""
    if "술집" in name or "주점" in name or "포차" in name:
        return "술집"
    if code == "CE7" or re.search(r"카페|제과|베이커리|디저트", name):
        return "카페"
    return "음식점"


def request(url, headers=None, method="GET", body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def kakao_page(x, y, code, radius, page):
    qs = urllib.parse.urlencode({
        "category_group_code": code, "x": x, "y": y, "radius": radius,
        "size": 15, "page": page, "sort": "distance",
    })
    return request(
        f"https://dapi.kakao.com/v2/local/search/category.json?{qs}",
        {"Authorization": f"KakaoAK {KAKAO_KEY}"},
    )


def norm_name(s):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s or "").lower()


def is_chain(doc):
    name = doc.get("place_name") or ""
    cat = doc.get("category_name") or ""
    if CHAIN_CATEGORY.search(cat):
        return True
    up = name.upper()
    for w in CHAIN_WORDS:
        if w.upper() in up:
            return True
    for w in NON_FOOD_WORDS:
        if w in name or w in cat:
            return True
    return False


def in_wonju(doc):
    addr = f"{doc.get('road_address_name') or ''} {doc.get('address_name') or ''}"
    return "원주시" in addr


def collect_raw():
    """거점별로 카카오 카테고리 검색을 돌려 (거리, 문서) 목록을 모은다."""
    seen = {}
    for dname, points, radius in DISTRICTS:
        for (x, y) in points:
            for code in ("FD6", "CE7"):
                for page in (1, 2, 3):
                    try:
                        data = kakao_page(x, y, code, radius, page)
                    except Exception as e:
                        print(f"  ! {dname} {code} p{page}: {e}")
                        break
                    docs = data.get("documents") or []
                    for doc in docs:
                        pid = doc.get("id")
                        dist = int(doc.get("distance") or 99999)
                        prev = seen.get(pid)
                        if prev is None or dist < prev["distance"]:
                            seen[pid] = {"doc": doc, "district": dname,
                                         "distance": dist, "code": code}
                    if len(docs) < 15 or (data.get("meta") or {}).get("is_end"):
                        break
                    time.sleep(0.05)
                time.sleep(0.05)
    return list(seen.values())


def main():
    print(f"원주 {len(DISTRICTS)}개 상권 카카오 로컬 검색 시작 (동네별 음식점 {FOOD_PER_DISTRICT}·카페 {CAFE_PER_DISTRICT})")
    raw = collect_raw()
    print(f"  수집 {len(raw)}곳 (중복 제거 후)")

    # 이미 DB에 있는 이름은 다시 넣지 않는다
    existing = set()
    if SB_URL and SB_KEY:
        try:
            rows = request(f"{SB_URL}/rest/v1/places?select=name", {
                "apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}"})
            existing = {norm_name(r["name"]) for r in rows}
        except Exception as e:
            print(f"  ! 기존 매장 조회 실패(무시하고 진행): {e}")
    elif os.path.exists(os.path.join(OUT_DIR, "wonju_existing_names.json")):
        with open(os.path.join(OUT_DIR, "wonju_existing_names.json"), encoding="utf-8") as f:
            existing = {norm_name(n) for n in json.load(f)}

    cand = [r for r in raw if in_wonju(r["doc"]) and not is_chain(r["doc"])]
    print(f"  원주 소재·프랜차이즈 제외 후 {len(cand)}곳")

    # 동네별로 음식점/카페를 나눠 가까운 순으로 상한까지 고른다
    picked, used_names, per_district = [], set(), {}
    for dname, _points, _r in DISTRICTS:
        rows = sorted([c for c in cand if c["district"] == dname], key=lambda c: c["distance"])
        food = cafe = 0
        for c in rows:
            doc = c["doc"]
            nn = norm_name(doc["place_name"])
            if not nn or nn in existing or nn in used_names:
                continue
            cat = category_from(c["code"], doc.get("category_name"))
            if cat == "카페":
                if cafe >= CAFE_PER_DISTRICT:
                    continue
                cafe += 1
            else:
                if food >= FOOD_PER_DISTRICT:
                    continue
                food += 1
            used_names.add(nn)
            lat, lng = float(doc["y"]), float(doc["x"])
            picked.append({
                "name": doc["place_name"].strip(),
                "area": "원주",
                "category": cat,
                "cuisine": cuisine_from(doc.get("category_name")),
                "lat": round(lat, 7),
                "lng": round(lng, 7),
                "address": doc.get("road_address_name") or doc.get("address_name") or None,
                "phone": (doc.get("phone") or "").strip() or None,
                "is_active": False,
                "kakao_category": doc.get("category_name"),
                "district": dname,
                "distance": c["distance"],
            })
        per_district[dname] = (food, cafe)

    picked.sort(key=lambda p: (list(d[0] for d in DISTRICTS).index(p["district"]), -1))
    picked = picked[:MAX_CANDIDATES]

    for dname, (food, cafe) in per_district.items():
        print(f"  · {dname}: 음식점 {food} · 카페 {cafe}")

    cols = ["name", "area", "category", "cuisine", "lat", "lng", "address", "phone", "is_active"]
    rows = [{k: p[k] for k in cols} for p in picked]

    with open(os.path.join(OUT_DIR, "wonju_candidates.json"), "w", encoding="utf-8") as f:
        json.dump(picked, f, ensure_ascii=False, indent=1)

    if SB_URL and SB_KEY and not DRY_RUN:
        req = urllib.request.Request(
            f"{SB_URL}/rest/v1/places",
            data=json.dumps(rows).encode(),
            headers={"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}",
                     "Content-Type": "application/json", "Prefer": "return=minimal"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as res:
            print(f"  ✓ Supabase places 에 {len(rows)}곳 적재 (is_active=false)")
        print("완료")
        return

    sql = (
        "-- discover_wonju.py 결과: 후보를 is_active=false 로 넣는다 (SQL Editor에서 실행)\n"
        "insert into places (name, area, category, cuisine, lat, lng, address, phone, is_active)\n"
        "select x.name, x.area, x.category, x.cuisine, x.lat, x.lng, x.address, x.phone, false\n"
        "from jsonb_to_recordset($cand$" + json.dumps(rows, ensure_ascii=False) + "$cand$::jsonb) "
        "as x(name text, area text, category text, cuisine text, lat double precision, "
        "lng double precision, address text, phone text);\n"
    )
    with open(os.path.join(OUT_DIR, "wonju_insert.sql"), "w", encoding="utf-8") as f:
        f.write(sql)
    print(f"  ✓ {OUT_DIR}/wonju_candidates.json · wonju_insert.sql ({len(rows)}곳)")
    print("완료 (SUPABASE_SERVICE_KEY 없음 → DB에 직접 쓰지 않고 SQL 파일 생성)")


if __name__ == "__main__":
    main()
