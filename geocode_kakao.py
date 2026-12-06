"""
카카오 로컬 API로 식당 이름 -> 좌표/주소/음식 종류를 찾아 Supabase places 테이블에 채웁니다.
lat 또는 cuisine이 비어 있는(null) 식당만 처리하고, 이미 값이 있는 칸은 덮어쓰지 않습니다.

필요한 환경변수:
  KAKAO_REST_KEY        카카오 개발자 앱의 'REST API 키' (지도용 JavaScript 키와 다른 키!)
  SUPABASE_URL, SUPABASE_SERVICE_KEY
"""
import os, sys, json, time, re, urllib.request, urllib.parse

KAKAO_KEY = os.environ.get("KAKAO_REST_KEY")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

if not all([KAKAO_KEY, SB_URL, SB_KEY]):
    sys.exit("환경변수 3개(KAKAO_REST_KEY, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")


def request(url, headers, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def sb_headers(extra=None):
    h = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}
    h.update(extra or {})
    return h


# 카카오 업종(category_name) -> 앱의 음식 종류. 위에서부터 먼저 맞는 것을 사용
CUISINE_RULES = [
    ("빵·디저트", r"카페|디저트|베이커리|제과|빵|커피|아이스크림|떡|도넛"),
    ("분식", r"분식|떡볶이|김밥"),
    ("탕·찌개·국밥", r"국밥|탕|찌개|전골|해장국|순대|곰탕|설렁탕|감자탕|국수"),
    ("고기·구이", r"육류|고기|구이|갈비|삼겹|곱창|막창|한우|족발|보쌈|닭|오리"),
    ("양식·파스타", r"양식|파스타|스테이크|피자|이탈리|햄버거|브런치|샐러드"),
    ("일식·중식", r"일식|초밥|스시|돈가스|라멘|우동|중식|중국|짜장|짬뽕|마라|횟집|회"),
    ("한식", r"한식|백반|죽|쌈밥|냉면|낙지|해물|생선|찜"),
]


def cuisine_from(category_name):
    text = category_name or ""
    for label, pattern in CUISINE_RULES:
        if re.search(pattern, text):
            return label
    return None


def kakao_place(query, category=None):
    params = {"query": query, "size": 1}
    if category:
        params["category_group_code"] = category  # FD6 = 음식점
    data = request(
        "https://dapi.kakao.com/v2/local/search/keyword.json?" + urllib.parse.urlencode(params),
        {"Authorization": f"KakaoAK {KAKAO_KEY}"},
    )
    docs = data.get("documents", [])
    return docs[0] if docs else None


def main():
    places = request(
        f"{SB_URL}/rest/v1/places?select=id,name,area,lat,cuisine&or=(lat.is.null,cuisine.is.null)",
        sb_headers(),
    )
    if not places:
        print("채울 식당이 없어요. 할 일 없음.")
        return
    print(f"좌표/음식 종류를 채울 식당 {len(places)}곳")
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        query = f'{p.get("area") or ""} {name}'.strip()
        try:
            doc = kakao_place(query, "FD6") or kakao_place(query)
            if not doc:
                print(f"  - {query}: 검색 결과 없음 (이름을 더 정확히 고쳐보세요)")
                continue
            body = {}
            if p.get("lat") is None:
                body.update({"lat": float(doc["y"]), "lng": float(doc["x"]),
                             "address": doc.get("road_address_name") or doc.get("address_name")})
            cuisine = cuisine_from(doc.get("category_name"))
            if p.get("cuisine") is None and cuisine:
                body["cuisine"] = cuisine
            if not body:
                print(f"  - {query}: 채울 값 없음 (카테고리 '{doc.get('category_name')}' 분류 불가)")
                continue
            request(
                f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                sb_headers({"Prefer": "return=minimal"}),
                method="PATCH",
                body=body,
            )
            print(f"  ✓ {query} -> {doc['place_name']} | {doc.get('category_name')} -> {body.get('cuisine', '-')}")
        except Exception as e:
            print(f"  ✗ {query}: {e}")
        time.sleep(0.2)


if __name__ == "__main__":
    main()
