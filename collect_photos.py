"""
네이버 이미지 검색 API(NAVER API HUB)로 식당별 사진 썸네일 주소를 모아
Supabase place_photos 테이블에 저장합니다. (이미지 파일 자체는 저장하지 않고 주소만 저장)

필요한 환경변수: NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY
"""
import os, sys, json, time, re, urllib.request, urllib.parse

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
PHOTOS_PER_PLACE = 9

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")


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


def naver_images(query):
    qs = urllib.parse.urlencode({"query": query, "display": 30, "sort": "sim", "filter": "large"})
    data = request(
        f"https://naverapihub.apigw.ntruss.com/search/v1/image?{qs}",
        {"X-NCP-APIGW-API-KEY-ID": NAVER_ID, "X-NCP-APIGW-API-KEY": NAVER_SECRET},
    )
    urls, seen = [], set()
    for it in data.get("items", []):
        u = (it.get("thumbnail") or "").strip()
        if u.startswith("http://"):
            u = "https://" + u[len("http://"):]
        if u.startswith("https://") and u not in seen:
            seen.add(u)
            urls.append(u)
        if len(urls) >= PHOTOS_PER_PLACE:
            break
    return urls


def main():
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area", sb_headers())
    print(f"식당 {len(places)}곳 사진 수집 시작")
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        query = f'{p.get("area") or ""} {name} 맛집'.strip()
        try:
            urls = naver_images(query)
            if not urls:
                print(f"  - {query}: 사진 없음 (기존 사진 유지)")
                continue
            # 기존 사진을 지우고 새로 저장
            request(f'{SB_URL}/rest/v1/place_photos?place_id=eq.{p["id"]}',
                    sb_headers({"Prefer": "return=minimal"}), method="DELETE")
            request(f"{SB_URL}/rest/v1/place_photos",
                    sb_headers({"Prefer": "return=minimal"}), method="POST",
                    body=[{"place_id": p["id"], "image_url": u} for u in urls])
            print(f"  ✓ {query}: 사진 {len(urls)}장")
        except Exception as e:
            print(f"  ✗ {query}: {e}")
        time.sleep(0.2)


if __name__ == "__main__":
    main()
