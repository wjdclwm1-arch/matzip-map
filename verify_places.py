"""
DB의 위치·전화번호가 카카오 로컬 검색 결과와 맞는지 점검합니다. (DB는 수정하지 않고, 의심 목록만 출력)
- 위치: 카카오 검색 상위 5곳 중 DB 좌표에서 150m 안에 있는 곳이 없으면 '위치 의심'
- 전화: 같은 곳으로 보이는 결과의 전화번호와 DB 전화번호가 다르면 '전화 의심'
  (0507로 시작하는 네이버 안심번호는 실제 번호와 달라서 비교에서 제외하고 따로 표시)

필요한 환경변수: KAKAO_REST_KEY, SUPABASE_URL, SUPABASE_SERVICE_KEY
"""
import os, sys, json, time, re, math, urllib.request, urllib.parse

KAKAO_KEY = os.environ.get("KAKAO_REST_KEY")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
NEAR_M = 150


def request(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.loads(res.read())


def digits(s):
    return re.sub(r"\D", "", s or "")


def dist_m(lat1, lng1, lat2, lng2):
    R = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def check_place(place, docs):
    """반환: (상태, 설명). 상태: ok / loc / phone / virtual / nodata"""
    if not docs:
        return "nodata", "카카오 검색 결과 없음"
    lat, lng = place.get("lat"), place.get("lng")
    if lat is None or lng is None:
        return "nodata", "DB 좌표 없음"
    best = min(docs, key=lambda d: dist_m(lat, lng, float(d["y"]), float(d["x"])))
    d = dist_m(lat, lng, float(best["y"]), float(best["x"]))
    if d > NEAR_M:
        return "loc", f"가장 가까운 검색 결과 '{best['place_name']}'도 {int(d)}m 떨어짐 (카카오 주소: {best.get('road_address_name') or best.get('address_name')})"
    db_phone, kk_phone = digits(place.get("phone")), digits(best.get("phone"))
    if db_phone.startswith("0507"):
        return "virtual", f"DB 전화는 안심번호({place.get('phone')}) / 카카오 전화: {best.get('phone') or '없음'}"
    if db_phone and kk_phone and db_phone != kk_phone:
        return "phone", f"DB {place.get('phone')} ≠ 카카오 {best.get('phone')} ('{best['place_name']}')"
    return "ok", ""


def main():
    if not all([KAKAO_KEY, SB_URL, SB_KEY]):
        sys.exit("환경변수 3개(KAKAO_REST_KEY, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")
    sbh = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}"}
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area,lat,lng,phone,address&is_active=eq.true&order=id", sbh)
    print(f"공개 매장 {len(places)}곳 점검 (카카오 검색 상위 5곳과 비교)")
    buckets = {"loc": [], "phone": [], "virtual": [], "nodata": [], "ok": []}
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        q = f'{p.get("area") or ""} {name}'.strip()
        try:
            data = request("https://dapi.kakao.com/v2/local/search/keyword.json?" +
                           urllib.parse.urlencode({"query": q, "size": 5}), {"Authorization": f"KakaoAK {KAKAO_KEY}"})
            status, why = check_place(p, data.get("documents", []))
        except Exception as e:
            status, why = "nodata", f"조회 실패: {e}"
        buckets[status].append((p, why))
        time.sleep(0.15)
    labels = {"loc": "⚠ 위치 의심 (엉뚱한 가게로 등록됐을 가능성)", "phone": "⚠ 전화번호 의심",
              "virtual": "ℹ 네이버 안심번호(0507) 사용 — 실제 번호와 다른 것이 정상", "nodata": "· 비교 불가"}
    for k in ["loc", "phone", "virtual", "nodata"]:
        if buckets[k]:
            print(f"\n[{labels[k]}] {len(buckets[k])}곳")
            for p, why in buckets[k]:
                print(f"  - id {p['id']} {p['name']}: {why}")
    print(f"\n문제 없음 {len(buckets['ok'])}곳 / 위치 의심 {len(buckets['loc'])} / 전화 의심 {len(buckets['phone'])}")


if __name__ == "__main__":
    main()
