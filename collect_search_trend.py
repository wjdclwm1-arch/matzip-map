"""
네이버 데이터랩 '검색어 트렌드'(NAVER API HUB)로 식당별 최근 7일 검색 관심도를 구해
Supabase places.search_index 에 저장합니다.

주의: 데이터랩 ratio 는 '한 번의 요청 안에서 최댓값 = 100'인 상대값이라 요청끼리 직접 비교할 수 없어요.
그래서 모든 요청에 같은 기준 키워드(ANCHOR)를 함께 넣고, 식당 값 / 기준 키워드 값 으로 환산합니다.

필요한 환경변수: NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY
선택: ANCHOR_KEYWORD (기본 '원주 맛집')
※ NAVER API HUB 애플리케이션에 '검색어 트렌드' API를 추가해야 해요.
"""
import os, sys, json, time, urllib.request
from datetime import datetime, timedelta, timezone

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
ANCHOR = os.environ.get("ANCHOR_KEYWORD") or "원주 맛집"

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")

KST = timezone(timedelta(hours=9))
end = (datetime.now(KST) - timedelta(days=1)).date()      # 어제까지 (오늘 데이터는 미완성)
start = end - timedelta(days=6)                            # 7일치


def request(url, headers, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def sb_headers(extra=None):
    h = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}
    h.update(extra or {})
    return h


def trend(groups):
    body = {"startDate": start.isoformat(), "endDate": end.isoformat(),
            "timeUnit": "date", "keywordGroups": groups}
    data = request(
        "https://naverapihub.apigw.ntruss.com/search-trend/v1/search",
        {"X-NCP-APIGW-API-KEY-ID": NAVER_ID, "X-NCP-APIGW-API-KEY": NAVER_SECRET,
         "Content-Type": "application/json"},
        method="POST", body=body,
    )
    sums = {}
    for r in data.get("results", []):
        sums[r["title"]] = sum(float(d.get("ratio", 0)) for d in r.get("data", []))
    return sums


def keywords_for(p):
    name = p["name"].replace("(샘플)", "").strip()
    custom = [k.strip() for k in (p.get("search_keywords") or "").split(",") if k.strip()]
    if custom:
        return custom[:20]
    area = (p.get("area") or "").strip()
    return list(dict.fromkeys([f"{area} {name}".strip(), name]))


def main():
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area,search_keywords", sb_headers())
    print(f"식당 {len(places)}곳, 기간 {start}~{end}, 기준 키워드 '{ANCHOR}'")
    for i in range(0, len(places), 4):           # 기준 1 + 식당 4 = 요청당 최대 5그룹
        batch = places[i:i + 4]
        groups = [{"groupName": "anchor", "keywords": [ANCHOR]}]
        groups += [{"groupName": f"p{p['id']}", "keywords": keywords_for(p)} for p in batch]
        try:
            sums = trend(groups)
            anchor_sum = sums.get("anchor", 0)
            if anchor_sum <= 0:
                print(f"  ✗ 기준 키워드 '{ANCHOR}' 검색량이 0이에요. ANCHOR_KEYWORD를 바꿔보세요.")
                continue
            for p in batch:
                idx = round(sums.get(f"p{p['id']}", 0) / anchor_sum * 100, 2)
                request(f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                        sb_headers({"Prefer": "return=minimal"}), method="PATCH",
                        body={"search_index": idx})
                print(f"  ✓ {p['name']}: 관심도 {idx} (기준 대비 %)")
        except Exception as e:
            print(f"  ✗ 배치 {i // 4 + 1}: {e}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
