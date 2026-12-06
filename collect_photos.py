"""
네이버 이미지 검색 API(NAVER API HUB)로 식당별 사진 썸네일 주소를 모아
Supabase place_photos 테이블에 저장합니다. (이미지 파일 자체는 저장하지 않고 주소만 저장)

검색어를 '맛집/메뉴/메뉴판/후기/내부/외관'으로 나눠 조회한 뒤,
보도·시상식·인물·행사·광고·로고·지도 이미지를 걸러내고
매장명과 음식·매장 키워드가 들어간 사진을 우선해 9장을 채웁니다.

검색 결과는 서버에 임시 보관만 한다(NAVER API HUB 이용약관: 최대 21일).
  - 실행할 때마다 그 매장의 기존 사진 행을 지우고 최신 검색 결과로 바꾼다.
  - fetched_at 이 21일을 넘긴 행은 실행 끝에 함께 지운다.
  - 사진마다 원문 글 주소(post_url)를 저장해 화면에서 "출처: 네이버 검색 결과" 링크로 쓴다.

필요한 환경변수: NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY
선택 환경변수:
  PLACE_IDS=11,12   특정 식당만 처리 (지정하면 is_active 여부와 상관없이 처리)
  DRY_RUN=1         DB에 쓰지 않고 후보만 출력
  PHOTOS_DEBUG=1    제외된 후보와 이유까지 출력
"""
import os, sys, json, time, re, html, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
PHOTOS_PER_PLACE = 9
DISPLAY = 100         # 검색어당 받아오는 후보 수 (필터링 후 9장을 채우기 위해 넉넉히)
MAX_PER_HOST = 4      # 같은 블로그/사이트 사진만 잔뜩 들어가지 않게
MAX_PER_TITLE = 3     # 같은 글에서 올린 사진이 화면을 다 채우지 않게
DRY_RUN = os.environ.get("DRY_RUN") == "1"
DEBUG = os.environ.get("PHOTOS_DEBUG") == "1"

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")

# ---------------------------------------------------------------- 제외 규칙
# 제목에 들어가면 매장/음식 사진이 아니라고 보는 말 (보도·행사·인물·광고 등)
BLACKLIST_TITLE = [
    "시상", "수상", "상금", "수상식", "기부", "협약", "MOU", "인터뷰", "총회",
    "행사", "축제", "공모", "채용", "구인", "뉴스", "기자", "보도", "부동산",
    "분양", "매매", "주식", "로고", "아이콘", "배너", "쿠폰", "약도", "지도",
    "리플릿", "전단", "현수막", "공고", "모집", "개업식", "준공", "착공",
    "간담회", "세미나", "컨퍼런스", "박람회", "전시회", "당첨", "경품",
    "특가", "할인", "쿠팡", "광고", "홍보", "캠페인", "표창", "감사패",
    "현판", "위촉", "추모", "부고", "장례", "결혼", "웨딩", "졸업",
    "알바", "아르바이트", "급구", "시급",
]
# 언론사·뉴스·쇼핑몰 이미지 호스트 (원본 링크 기준)
BLACKLIST_HOST = [
    "yna.co.kr", "news", "chosun", "joongang", "donga", "kwnews", "kado.net",
    "hani.co", "hankyung", "khan.co", "ohmynews", "ytn.co", "sbs.co", "kbs.co",
    "mbc", "jtbc", "imaeil", "newsis", "newspim", "pressian", "segye", "kmib",
    "seoul.co", "hankookilbo", "etoday", "edaily", "mt.co.kr", "asiae",
    "ajunews", "tf.co.kr", "sisajournal", "sisain", "kookje", "wikitree",
    "dailian", "sports", "osen", "isplus", "heraldcorp", "topstarnews",
    "xportsnews", "spotvnews", "sportsworld", "starnews", "newsen", "tvreport",
    "slist", "mbn.co", "g1tv", "ichannela", "tvchosun", "channela",
    "shop", "shopping", "gmarket", "11st", "coupang", "auction", "interpark",
    "tmon", "wemakeprice", "ssg", "lotteon", "emart", "alba", "jobkorea",
    "saramin", "worknet", "indeed", "www.diningcode.com",
]
# 제목에 있으면 가점하는 음식·매장 키워드
FOOD_WORDS = [
    "메뉴", "메뉴판", "가격", "식당", "맛집", "먹방", "후기", "외관", "내부",
    "실내", "주차", "상차림", "음식", "한우", "육회", "보쌈", "낙지", "파스타",
    "알탕", "스테이크", "고기", "점심", "저녁", "식사", "리뷰", "방문",
    "웨이팅", "테이블", "홀", "룸", "배달",
]
BRANCH_RE = re.compile(r"^(?:[가-힣A-Za-z0-9]{1,10}점|본점|지점)$")
BRANCH_TOKEN_RE = re.compile(r"([가-힣A-Za-z0-9]{1,8}점)(?![가-힣])")
# '장점'·'시점'처럼 지점이 아닌 말은 지점명으로 보지 않는다.
BRANCH_STOP = {
    "장점", "단점", "관점", "시점", "중점", "초점", "요점", "쟁점", "이점",
    "문제점", "한계점", "특징점", "결점", "약점", "강점", "시작점", "분기점",
    "전환점", "기점", "종점", "원점", "접점", "교점", "절정점", "최고점",
    "최저점", "만점", "감점", "가점", "득점", "실점", "상점", "매점", "점점",
}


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


def clean_text(s):
    """네이버 검색 결과의 <b> 태그와 HTML 엔티티를 정리."""
    s = re.sub(r"<[^>]+>", "", s or "")
    return html.unescape(s).strip()


def norm(s):
    return re.sub(r"\s+", "", clean_text(s)).lower()


def split_name(name):
    """'평창한우마을 봉화산점' -> ('평창한우마을', '봉화산점') 처럼 지점 수식어를 분리."""
    tokens = clean_text(name).split()
    core = [t for t in tokens if not BRANCH_RE.match(t)]
    branch = [t for t in tokens if BRANCH_RE.match(t) and t != "본점"]
    return (" ".join(core) or clean_text(name), " ".join(branch))


def host_of(url):
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""


def naver_images(query):
    qs = urllib.parse.urlencode({"query": query, "display": DISPLAY, "sort": "sim", "filter": "large"})
    data = request(
        f"https://naverapihub.apigw.ntruss.com/search/v1/image?{qs}",
        {"X-NCP-APIGW-API-KEY-ID": NAVER_ID, "X-NCP-APIGW-API-KEY": NAVER_SECRET},
    )
    return data.get("items", []) or []


def to_https(u):
    u = (u or "").strip()
    if u.startswith("http://"):
        u = "https://" + u[len("http://"):]
    return u


def other_branch(title, branch, full_name):
    """제목에 다른 지점명(예: 면온점)이 있으면 그 지점 사진으로 본다."""
    tokens = {t for t in BRANCH_TOKEN_RE.findall(clean_text(title)) if t not in BRANCH_STOP}
    own = set()
    if branch:
        own.add(branch)
    if "본점" in clean_text(full_name):
        own.add("본점")
    return tokens - own


def score_item(it, core, branch, area, full_name=""):
    """채택할 사진이면 (점수, 후보 dict), 제외면 (0, None, 이유)를 돌려준다."""
    title = clean_text(it.get("title"))
    link = to_https(it.get("link"))
    thumb = to_https(it.get("thumbnail"))
    tnorm = norm(title)
    lhost = host_of(link)

    if not link.startswith("https://"):
        return 0, None, "원본 링크 없음"

    for kw in BLACKLIST_TITLE:
        if kw.lower() in tnorm:
            # '대표 메뉴'는 매장 대표 메뉴 사진이라 살린다.
            if kw == "대표" and re.search(r"대표\s*메뉴", tnorm):
                continue
            return 0, None, f"제외어 '{kw}'"
    for kw in BLACKLIST_HOST:
        if kw in lhost:
            return 0, None, f"제외 호스트 '{kw}'"

    try:
        w = int(it.get("sizewidth") or 0)
        h = int(it.get("sizeheight") or 0)
    except ValueError:
        w = h = 0
    if w < 350 or h < 350:
        return 0, None, f"너무 작음 {w}x{h}"
    if h and w / h > 2.6 or (w and h / w > 2.6):
        return 0, None, f"배너 비율 {w}x{h}"

    core_n = norm(core)
    branch_n = norm(branch)
    area_n = norm(area)
    has_core = bool(core_n) and core_n in tnorm
    has_area = bool(area_n) and area_n in tnorm
    if not (has_core or has_area):
        return 0, None, "매장명·지역 불일치"

    others = other_branch(title, branch, full_name or core)
    if others and branch:
        return 0, None, f"다른 지점 {'/'.join(sorted(others))}"

    s = 0
    if has_core:
        s += 6
    if branch_n and branch_n in tnorm:
        s += 2
    if has_area:
        s += 2
    hits = [kw for kw in FOOD_WORDS if kw in tnorm]
    s += min(len(hits), 3) * 2
    if "메뉴" in tnorm:
        s += 2
    if w >= 1000 and h >= 700:
        s += 3
    elif w >= 800 and h >= 600:
        s += 2
    elif w < 450 or h < 450:
        s -= 1
    if others:
        s -= 8

    return s, {"title": title, "link": link, "thumbnail": thumb, "host": lhost, "w": w, "h": h, "score": s}, ""


def pick_photos(candidates, limit=PHOTOS_PER_PLACE):
    """점수 순으로 뽑되 한 호스트에서 MAX_PER_HOST장까지만. 부족하면 제한을 풀어가며 채운다."""
    ordered = sorted(candidates, key=lambda c: (-c["score"], c["order"]))
    chosen = []
    for cap in (MAX_PER_HOST, MAX_PER_HOST + 2, 99):
        chosen = []
        per_host = {}
        per_title = {}
        used = set()
        for c in ordered:
            if c["link"] in used:
                continue
            if per_host.get(c["host"], 0) >= cap:
                continue
            tk = (c["host"], norm(c["title"])[:60])
            if per_title.get(tk, 0) >= MAX_PER_TITLE:
                continue
            chosen.append(c)
            used.add(c["link"])
            per_host[c["host"]] = per_host.get(c["host"], 0) + 1
            per_title[tk] = per_title.get(tk, 0) + 1
            if len(chosen) >= limit:
                break
        if len(chosen) >= limit:
            break
    return chosen[:limit]


def collect(name, area):
    core, branch = split_name(name)
    full_name = clean_text(name)
    queries = [
        f"{area} {name} 맛집",
        f"{area} {name} 메뉴",
        f"{area} {name} 메뉴판",
        f"{core} {branch} 가격".strip(),
        f"{area} {name} 후기",
        f"{area} {name} 내부",
        f"{core} {branch} 외관".strip(),
        f"{area} {name}",
    ]
    seen_links, seen_thumbs = set(), set()
    candidates = []
    for qi, q in enumerate(queries):
        try:
            items = naver_images(q)
        except Exception as e:
            print(f"    · 검색 실패 '{q}': {e}")
            continue
        for it in items:
            link = to_https(it.get("link"))
            thumb = to_https(it.get("thumbnail"))
            if not link or link in seen_links or (thumb and thumb in seen_thumbs):
                continue
            seen_links.add(link)
            seen_thumbs.add(thumb)
            score, cand, reason = score_item(it, core, branch, area, full_name)
            if DEBUG and reason:
                print(f"    ✗ {reason}: {clean_text(it.get('title'))[:60]}")
            if cand:
                cand["order"] = qi * 1000 + len(candidates)
                candidates.append(cand)
        time.sleep(0.2)
    return candidates


def prune_old_cache():
    """21일이 지난 사진 캐시 행을 지운다(약관상 임시 보관 한도)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=21)).isoformat()
    try:
        request(f"{SB_URL}/rest/v1/place_photos?fetched_at=lt.{cutoff}",
                sb_headers({"Prefer": "return=minimal"}), method="DELETE")
        print(f"21일 지난 사진 캐시 정리 완료 (기준 {cutoff[:10]})")
    except Exception as e:
        print(f"  ! 오래된 사진 정리 실패: {e}")


def main():
    only = {int(x) for x in os.environ.get("PLACE_IDS", "").replace(" ", "").split(",") if x}
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area,is_active&order=id", sb_headers())
    if only:
        places = [p for p in places if p["id"] in only]
    else:
        places = [p for p in places if p.get("is_active", True)]
    print(f"식당 {len(places)}곳 사진 수집 시작{' (DRY RUN)' if DRY_RUN else ''}")
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        area = p.get("area") or "원주"
        try:
            cands = collect(name, area)
            picked = pick_photos(cands)
            if not picked:
                print(f"  - {area} {name}: 조건에 맞는 사진 없음 (기존 사진 유지)")
                continue
            print(f"  ✓ {area} {name}: 후보 {len(cands)}장 중 {len(picked)}장")
            if DRY_RUN or DEBUG:
                for c in picked:
                    print(f"      [{c['score']:>2}] {c['title'][:70]} | {c['host']}")
            if DRY_RUN:
                continue
            # 기존 사진을 지우고 최신 검색 결과로 교체 (post_url = 원문 글 주소)
            request(f'{SB_URL}/rest/v1/place_photos?place_id=eq.{p["id"]}',
                    sb_headers({"Prefer": "return=minimal"}), method="DELETE")
            request(f"{SB_URL}/rest/v1/place_photos",
                    sb_headers({"Prefer": "return=minimal"}), method="POST",
                    body=[{"place_id": p["id"], "image_url": c["thumbnail"] or c["link"],
                           "post_url": c["link"],
                           "fetched_at": datetime.now(timezone.utc).isoformat()} for c in picked])
        except Exception as e:
            print(f"  ✗ {area} {name}: {e}")
        time.sleep(0.2)
    if not DRY_RUN:
        prune_old_cache()


if __name__ == "__main__":
    main()
