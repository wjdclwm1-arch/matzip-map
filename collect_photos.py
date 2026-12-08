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
    # 2026-12-08 추가: 핀터레스트·무료 스톡·펀딩·커뮤니티·유튜브 채널아트는
    # 음식점 사진이 아닌 그림·인물·상품 사진이 섞여 들어온다.
    "pinimg.com", "pinterest", "pexels.com", "unsplash.com", "pixabay",
    "wadiz.kr", "ruliweb.com", "ezmember.co.kr", "namu.wiki",
    "googleusercontent.com", "ytimg.com", "dcinside", "clien.net",
]

# ---------------------------------------------------------------------------
# 2026-12-08 추가: 음식점이 아닌 업종·홍보물·인물 사진을 제목 단계에서 거른다.
#   (휴대폰 매장 사진이 섞인 원인은 아래 두 가지였다.
#    ① 제목에 지역명(예: '원주')만 있어도 통과시키던 조건
#    ② '휴대폰성지'처럼 다른 업종 낱말을 막는 규칙이 없던 점)
NONFOOD_TITLE = [
    # 휴대폰·통신
    "휴대폰", "핸드폰", "휴대전화", "스마트폰", "휴대기기", "대리점", "직영점",
    "통신사", "알뜰폰", "자급제", "개통", "요금제", "공시지원", "성지", "아이폰",
    "갤럭시", "lg유플러스", "유플러스", "skt", "lgu", "폰마트", "폰매장",
    # 병원·약국
    "병원", "의원", "한의원", "치과", "약국", "정형외과", "내과", "피부과",
    "안과", "이비인후과", "산부인과", "소아과", "한방", "진료", "검진", "요양",
    # 부동산·주거
    "부동산", "원룸", "투룸", "오피스텔", "아파트", "모델하우스", "분양",
    "임대", "전세", "월세", "매물", "공인중개",
    # 미용·뷰티
    "미용실", "헤어샵", "헤어살롱", "네일", "왁싱", "에스테틱", "피부관리",
    "속눈썹", "반영구", "타투", "이발",
    # 자동차·정비
    "자동차", "정비소", "카센터", "렌트카", "렌터카", "타이어", "판금", "도색",
    # 교육·학원
    "학원", "공부방", "교습소", "과외", "독서실", "스터디카페",
    # 숙박·관광시설
    "호텔", "리조트", "펜션", "풀빌라", "모텔", "게스트하우스", "객실",
    "스키장", "워터파크", "캠핑장", "글램핑",
    # 판매·생활 서비스
    "마트", "편의점", "슈퍼마켓", "아울렛", "이삿짐", "이사짐", "청소업체",
    "인테리어", "가구점", "침구", "다이소", "무인매장", "코인노래방", "노래방",
    "피시방", "pc방", "헬스장", "요가", "필라테스", "사우나", "찜질방",
    "장례", "상조", "은행", "보험", "세무", "법무", "노무",
    # 홍보물·방송·인물 사진
    "캡처", "스크린샷", "방송", "콘서트", "팬미팅", "아이돌", "화보", "셀카",
    "증명사진", "주민센터", "공지사항", "안내문", "모집안내", "이벤트안내",
    "당첨자", "리뷰이벤트", "설문", "앱다운", "다운로드", "바로가기",
]
# 짧은 영문 낱말은 단어 단위로만 본다(예: 'kt'가 'market'에 걸리지 않게).
SHORT_EN = {"kt", "lg", "pc", "sk", "skt", "u+"}

# 2026-12-08 추가: 상호가 흔한 낱말(예: '투모로우')일 때 아이돌·연예·패션·부동산 글이 섞이므로
#  제목에 음식·매장 낱말이 있거나, 음식점 정보를 다루는 호스트일 때만 채택한다.
TRUSTED_HOST_PARTS = [
    "pstatic.net", "siksinhot.com", "tripadvisor", "ezday.co.kr", "bluer.co.kr",
    "diningcode", "d2uja84sd90jmv", "d12zq4w4guyljn", "yogiyo", "baemin",
    "mangoplate", "siksin", "naver.me",
]
# 음식점 정보 페이지·예약 플랫폼 이미지 호스트: 블로그 글과 달리 해당 매장 페이지에서 바로 오는 사진
PLACE_HOST_PARTS = [
    "ldb-phinf", "naverbooking-phinf", "siksinhot.com", "tripadvisor", "ezday.co.kr",
    "d2uja84sd90jmv", "d12zq4w4guyljn", "bluer.co.kr", "diningcode", "mangoplate",
    "yogiyo", "baemin",
]
# 연예·패션·굿즈·부동산 등 음식점과 상관없는 글에 자주 나오는 낱말
NOISE_TITLE = [
    "멤버", "데뷔", "컴백", "웰컴백", "팬사인회", "팬미팅", "굿즈", "앨범",
    "포스터", "나눔", "방청", "카테고리", "무신사", "카디건", "스웨터", "후드",
    "보증금", "임대료", "평수", "매매가", "전세자금", "방구하기", "룸메이트",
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


def bad_title_word(title):
    """제목에 음식점과 무관한 업종·홍보물 낱말이 있으면 그 낱말을 돌려준다."""
    tnorm = norm(title)
    tlower = clean_text(title).lower()
    for kw in NONFOOD_TITLE:
        k = kw.lower()
        if k in SHORT_EN:
            if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", tlower):
                return kw
        elif k in tnorm:
            return kw
    return None


def image_available(url, timeout=10):
    """이미지 주소가 실제로 열리는지 확인한다(깨진 사진 방지)."""
    if not url or not url.startswith("https://"):
        return False
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Range": "bytes=0-2048"})
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return 200 <= res.status < 400
    except Exception:
        return False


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
    hit = bad_title_word(title)
    if hit:
        return 0, None, f"비음식점 낱말 '{hit}'"
    for kw in NOISE_TITLE:
        if kw in tnorm:
            return 0, None, f"잡음 낱말 '{kw}'"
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
    # 매장명에 지역명이 섞여 있는 경우('달빛에구운고등어 원주')를 위해 지역명을 뺀 이름도 본다.
    core_wo_area = norm(core.replace(area, "")) if area else ""
    has_core = core_in_title(title, core, core_wo_area, area, branch)
    has_area = bool(area_n) and area_n in tnorm
    # 2026-12-08: 지역명만 겹치는 사진(예: '원주휴대폰성지 우산점')은 다른 가게 사진이므로
    #              매장명이 제목에 없는 사진은 채택하지 않는다.
    if not has_core:
        return 0, None, "매장명 불일치"
    # 음식·매장 낱말도 없고 신뢰 호스트도 아니면 연예·패션·부동산 글일 가능성이 크다.
    if not any(kw in tnorm for kw in FOOD_WORDS) and not any(h in lhost for h in TRUSTED_HOST_PARTS):
        return 0, None, "음식 관련 근거 없음"
    # 상호가 흔한 낱말이면 다른 지역 같은 이름 매장·다른 업종이 섞이므로 지역명(또는 지점명)을 함께 요구한다.
    # (매장 정보·예약 플랫폼 이미지라도 제목이 매장명과 꼭 같은 경우만 예외)
    title_is_exact = norm(title) == norm(full_name or core)
    if (not has_area and not (branch_n and branch_n in tnorm)
            and not (title_is_exact and any(h in lhost for h in PLACE_HOST_PARTS))):
        return 0, None, "지역·지점 불일치"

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


def core_in_title(title, core, core_wo_area, area="", branch=""):
    """상호가 제목에 '한 낱말로' 들어 있는지 본다.

    '디자인투모로우'(다른 업체), '투모로우짐'(헬스장), '투모로우앤컴퍼니'처럼
    상호가 긴 다른 낱말 안에 붙은 경우를 걸러낸다.
    '원주 치악녹각삼계탕 메뉴'처럼 앞뒤가 띄어져 있거나,
    '달빛에구운고등어우산점'처럼 지점명이 붙은 경우는 살린다.
    (상호 안의 띄어쓰기는 무시한다: '달빛에 구운 고등어')
    """
    raw = clean_text(title)
    area_txt = clean_text(area)
    branch_n = norm(branch)
    for c in (core, core_wo_area):
        c = clean_text(c)
        chars = [ch for ch in c if not ch.isspace()]
        if len(chars) < 2:
            continue
        pat = r"\s*".join(re.escape(ch) for ch in chars)
        for m in re.finditer(pat, raw):
            i, j = m.span()
            prev = raw[i - 1] if i > 0 else ""
            nxt = raw[j:j + 1]
            before_ok = (not prev) or not ("가" <= prev <= "힣")
            if not before_ok and area_txt and raw[:i].rstrip().endswith(area_txt):
                before_ok = True
            after_ok = (not nxt) or not ("가" <= nxt <= "힣")
            if not after_ok:
                rest = raw[j:].lstrip()
                if branch_n and norm(rest).startswith(branch_n):
                    after_ok = True
                elif not branch_n and re.match(r"(?:본점|지점)", rest):
                    after_ok = True
            if before_ok and after_ok:
                return True
    return False


def pick_available(candidates, limit=PHOTOS_PER_PLACE):
    """점수 순 후보 중 실제로 열리는 이미지만 골라 채운다(깨진 주소 제외)."""
    tried = pick_photos(candidates, limit=limit + 4)
    ok, broken = [], []
    for c in tried:
        if len(ok) >= limit:
            break
        if image_available(c["thumbnail"] or c["link"]):
            ok.append(c)
        else:
            broken.append(c)
    for c in broken:
        print(f"      · 깨진 이미지 제외: {c['title'][:50]}")
    return ok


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
    cutoff = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%SZ")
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
            picked = pick_available(cands) if not DRY_RUN else pick_photos(cands)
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
