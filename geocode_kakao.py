"""
카카오 로컬 API로 식당 이름 -> 좌표/주소를 찾아 Supabase places 테이블에 채웁니다.
lat이 비어 있는(null) 식당만 처리하므로, Table Editor에서 name(과 area)만 넣으면 됩니다.

필요한 환경변수:
  KAKAO_REST_KEY        카카오 개발자 앱의 'REST API 키' (지도용 JavaScript 키와 다른 키!)
  SUPABASE_URL, SUPABASE_SERVICE_KEY
"""
import os, sys, json, time, urllib.request, urllib.parse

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
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area&lat=is.null", sb_headers())
    if not places:
        print("좌표가 비어 있는 식당이 없어요. 할 일 없음.")
        return
    print(f"좌표 채울 식당 {len(places)}곳")
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        query = f'{p.get("area") or ""} {name}'.strip()
        try:
            doc = kakao_place(query, "FD6") or kakao_place(query)
            if not doc:
                print(f"  - {query}: 검색 결과 없음 (이름을 더 정확히 고쳐보세요)")
                continue
            request(
                f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                sb_headers({"Prefer": "return=minimal"}),
                method="PATCH",
                body={"lat": float(doc["y"]), "lng": float(doc["x"]),
                      "address": doc.get("road_address_name") or doc.get("address_name")},
            )
            print(f"  ✓ {query} -> {doc['place_name']} ({doc['y']}, {doc['x']})")
        except Exception as e:
            print(f"  ✗ {query}: {e}")
        time.sleep(0.2)


if __name__ == "__main__":
    main()
