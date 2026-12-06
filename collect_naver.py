"""
네이버 블로그 검색 API(NAVER API HUB)로 식당별 '최근 7일 게시물 수'와 '누적 게시물 수'를 모아
Supabase places 테이블에 저장합니다. (표준 라이브러리만 사용, 설치할 것 없음)

필요한 환경변수:
  NAVER_CLIENT_ID, NAVER_CLIENT_SECRET   NAVER API HUB(NCP)에서 발급한 Client ID / Secret
  SUPABASE_URL                           https://xxxx.supabase.co
  SUPABASE_SERVICE_KEY                   service_role 키 (비밀! 코드/채팅/HTML에 넣지 마세요)
"""
import os, sys, json, time, re, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")

KST = timezone(timedelta(hours=9))
cutoff = (datetime.now(KST) - timedelta(days=7)).strftime("%Y%m%d")
# 제목/요약에 이런 말이 들어간 글은 광고성으로 보고 최근 7일 건수에서 제외 (요약만 보므로 완벽하진 않음)
AD_PATTERN = re.compile(r"협찬|광고|체험단|원고료|제공받|소정의|지원받|서포터즈")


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


def naver_blog(query, max_pages=5):
    """최신순으로 100건씩 최대 max_pages장을 넘기며 (누적 총계, 최근 7일 건수)를 반환. 최대 500건까지 셈."""
    total, recent = 0, 0
    for page in range(max_pages):
        qs = urllib.parse.urlencode({"query": query, "display": 100, "sort": "date", "start": page * 100 + 1})
        data = request(
            f"https://naverapihub.apigw.ntruss.com/search/v1/blog?{qs}",
            {"X-NCP-APIGW-API-KEY-ID": NAVER_ID, "X-NCP-APIGW-API-KEY": NAVER_SECRET},
        )
        total = data.get("total", 0)
        items = data.get("items", [])
        recent += sum(
            1 for it in items
            if it.get("postdate", "0") >= cutoff
            and not AD_PATTERN.search(it.get("title", "") + " " + it.get("description", ""))
        )
        # 마지막 글이 이미 7일보다 오래됐거나 더 가져올 글이 없으면 중단
        if len(items) < 100 or items[-1].get("postdate", "0") < cutoff:
            break
        time.sleep(0.1)
    return total, recent


def main():
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area", sb_headers())
    print(f"식당 {len(places)}곳 수집 시작 (기준일 {cutoff} 이후 = 최근 7일)")
    ok = 0
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        query = f'{p.get("area") or ""} {name}'.strip()
        try:
            total, recent = naver_blog(query)
            request(
                f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                sb_headers({"Prefer": "return=minimal"}),
                method="PATCH",
                body={"posts_total": total, "recent_7d": recent,
                      "updated_at": datetime.now(timezone.utc).isoformat()},
            )
            ok += 1
            print(f"  ✓ {query}: 누적 {total:,} / 최근7일 {recent}")
        except Exception as e:
            print(f"  ✗ {query}: {e}")
        time.sleep(0.2)  # 호출 간격
    print(f"완료: {ok}/{len(places)}곳 업데이트")


if __name__ == "__main__":
    main()
