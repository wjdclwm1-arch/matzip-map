"""
네이버 블로그 검색 API(NAVER API HUB)로 식당별 블로그 반응을 모아
'거품 뺀 실속 관심도'의 근거 지표를 Supabase places 테이블에 저장합니다.
(표준 라이브러리만 사용)

계산해서 저장하는 값
  posts_total  : "지역+매장명" 블로그 누적 글 수
  recent_7d    : 최근 7일, 매장과 관련 있고 광고 문구가 없는 글 수
  ad_ratio     : 최근 표본 중 협찬·체험단 등 광고성 글 비율(%)
  is_ad_clean  : 광고 비율 5% 미만 + 표본 10건 이상이면 true ('광고 청정')
  score_parts  : 점수 계산에 쓰는 세부 지표(JSON) - 만족/불만/판박이/90일 활성도 등

점수(real_score) 최종 계산은 collect_search_trend.py 가 담당합니다.
(검색 트렌드 + 위 지표를 합산)

필요한 환경변수:
  NAVER_CLIENT_ID, NAVER_CLIENT_SECRET   NAVER API HUB(NCP) Client ID / Secret
  SUPABASE_URL                           https://xxxx.supabase.co
  SUPABASE_SERVICE_KEY                   service_role 키 (비밀)
"""
import os, sys, json, time, re, math, html, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from collections import Counter

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")

KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).date()
D7 = (TODAY - timedelta(days=6)).strftime("%Y%m%d")    # 최근 7일(오늘 포함)
D90 = TODAY - timedelta(days=89)                       # 최근 90일

MAX_PAGES = 2          # 검색어당 최신 200건까지 훑음 (호출 2회)
SAMPLE_CAP = 100       # 광고·만족·판박이 비율은 최근 관련 글 100건으로 계산

# 1) 광고성 문구
AD_RE = re.compile(r"협찬|체험단|원고료|제공받|소정의|서포터즈|지원받")
# 2) 만족 / 불만
SAT_RE = re.compile(r"재방문|또간집|또 간집|단골|현지인|내돈내산|인생맛집")
COMP_RE = re.compile(r"실망|불친절|돈아깝|돈 아깝|다시는|별로|위생")
# 관련 없는 목록·보도·집계 글 (표본 오염 제거)
NOISE_RE = re.compile(r"신규\s*음식점|보도자료|리스트|총정리|\d+\s*곳|모음|TOP\s*\d|BEST\s*\d|추천\s*모음|은빛유니콘")
BRANCH_RE = re.compile(r"([가-힣]{2,5}점)")
# '…점'으로 끝나지만 지점명이 아닌 말(정육점, 음식점, 전문점 …)
GENERIC_BRANCH_RE = re.compile(r"(전문점|음식점|판매점|가맹점|백화점|편의점|상점|대리점|직영점|체인점|프랜차이즈점|정육점|제과점|양과점|분식점|한식점|양식점|일식점|중식점)$")
SIBLINGS = {}          # 핵심 이름 → 같은 상호로 등록된 매장 수 (체인 지점 구분용)


def request(url, headers, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=25) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def sb_headers(extra=None):
    h = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}", "Content-Type": "application/json"}
    h.update(extra or {})
    return h


def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def norm(s):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", strip_tags(s))


REGION_WORDS = {"강남", "홍대", "성수", "신촌", "서울", "원주", "부산", "대전", "대구", "인천", "수원"}


BIZ_WORDS = {"카페", "이자카야", "식당", "레스토랑", "주점", "호프", "포차", "베이커리", "분식", "고깃집", "횟집"}
LOCALE_WORDS = "원주|혁신도시|혁신|반곡|무실|단계|단구|흥업|행구|중앙|명륜|우산|시청|태장|관설|개운|봉산|일산|문막|판부|지정|귀래|호저|신림|부론|소초|치악|원일"
BRANCH_TAIL_RE = re.compile(r"(본점|(?:%s)[가-힣]{0,4}점)$" % LOCALE_WORDS)


def branch_of(name):
    """이름 끝의 지점 표기. '본점', '(원주)동네…점' 은 붙여 써도 인식하고, 그 밖의 '…점'은 띄어 쓴 경우만 인식."""
    n = (name or "").replace("(샘플)", "").strip()
    m = BRANCH_TAIL_RE.search(n)
    if m:
        return m.group(1)
    toks = n.split()
    if len(toks) >= 2 and re.fullmatch(r"[가-힣]{2,5}점", toks[-1]):
        return toks[-1]
    return ""


def biz_of(name):
    """이름 앞에 붙은 업종 단어(카페, 이자카야 …). 없으면 빈 문자열."""
    n = (name or "").replace("(샘플)", "").strip()
    br = branch_of(n)
    if br and n.endswith(br):
        n = n[:-len(br)].strip() or n
    toks = n.split()
    return toks[0] if len(toks) > 1 and toks[0] in BIZ_WORDS else ""


def core_of(name):
    """매장의 핵심 이름. 지점 표기는 떼고, 앞의 지역명·업종 단어(강남, 카페, 이자카야 …)는 건너뛴다."""
    n = (name or "").replace("(샘플)", "").strip()
    br = branch_of(n)
    if br and n.endswith(br):
        n = n[:-len(br)].strip() or n
    toks = n.split() or [n]
    while len(toks) > 1 and (toks[0] in REGION_WORDS or toks[0] in BIZ_WORDS):
        toks = toks[1:]
    return toks[0] if toks else ""


# 이름이 너무 짧거나 메뉴·업종 이름뿐이면(보다, 고로, 블랑, 황태해장국 …) 다른 지역·일반 글이 섞이기 쉬움
GENERIC_SUFFIX = r"(해장국|칼국수|막국수|국밥|수제비|보쌈|족발|감자탕|순대국|갈비탕|쌀국수|냉면|찜닭|닭갈비|삼겹살|횟집|식당|분식|카페|빵집|베이커리|한우|곱창)"


LOCAL_RE = "(?:원주|단계동|무실동|관설동|개운동|태장동|명륜동|우산동|봉산동|일산동|행구동|반곡동|중앙동|문막|혁신도시|치악|흥업|지정면)"
# 다른 지역 이름(전부는 아님 — 필요하면 추가). 제목에 이게 있고 '원주'가 없으면 다른 지역 글로 봄
OTHER_REGION_RE = re.compile("서울|부산|대구|인천|광주|대전|울산|세종|수원|성남|제주|강릉|속초|춘천|양양|동해|삼척|홍천|횡성|평창|충주|제천|영월|정선|홍대|성수|강남|해운대")


def is_ambiguous(name):
    core = core_of(name)
    return len(core) <= 3 or bool(re.fullmatch(r"[가-힣]{0,2}" + GENERIC_SUFFIX, core))


def date_of(s):
    try:
        return datetime.strptime(s or "", "%Y%m%d").date()
    except Exception:
        return None


def naver_blog(query, max_pages=MAX_PAGES, sort="date"):
    """최신순으로 훑어 (전체 글 수, 글 목록) 을 반환. 90일보다 오래된 글에 닿으면 중단."""
    total, items = 0, []
    for page in range(max_pages):
        qs = urllib.parse.urlencode({"query": query, "display": 100, "sort": sort, "start": page * 100 + 1})
        data = request(
            f"https://naverapihub.apigw.ntruss.com/search/v1/blog?{qs}",
            {"X-NCP-APIGW-API-KEY-ID": NAVER_ID, "X-NCP-APIGW-API-KEY": NAVER_SECRET},
        )
        total = max(total, data.get("total", 0))
        batch = data.get("items", [])
        items += batch
        if len(batch) < 100:
            break
        oldest = date_of(batch[-1].get("postdate", "0"))
        if sort == "date" and oldest and oldest < D90 - timedelta(days=31):
            break          # 90일 지표에 더 필요 없는 구간까지 내려감
        time.sleep(0.1)
    seen, uniq = set(), []
    for it in items:
        link = it.get("link")
        if link in seen:
            continue
        seen.add(link)
        uniq.append(it)
    return total, uniq


def is_relevant(name, it):
    """매장명(핵심어)과 '원주'가 함께 나오고, 다른 지점·목록/보도 글이 아니면 관련 글."""
    txt = strip_tags(it.get("title", "")) + " " + strip_tags(it.get("description", ""))
    ntxt = norm(txt)
    core = core_of(name)
    ncore = norm(core)                      # 기호(&, - 등)를 뺀 형태로 비교
    key = ncore if len(ncore) <= 5 else ncore[:5]
    if key not in ntxt or "원주" not in ntxt:
        return False
    if is_ambiguous(name):
        # 흔한 이름은 '제목' 기준으로만 인정: 제목에 매장명이 있고, 원주(또는 원주 동네)가 매장명 바로 근처에 있어야 함
        title_s = strip_tags(it.get("title", ""))
        title = norm(title_s)
        if ncore not in title:
            return False
        # 매장명이 다른 글자에 붙은 단어의 일부(예: '허리보다')면 제외. 뒤에는 흔한 조사(에서/에/의…)만 허용
        if not re.search(r"(?<![가-힣])" + re.escape(core) + r"(?:에서|에|의|를|을|도|와)?(?![가-힣])", title_s):
            return False
        if not re.search(LOCAL_RE + r".{0,25}" + re.escape(ncore) + "|" + re.escape(ncore) + r".{0,25}" + LOCAL_RE, title):
            return False
        if OTHER_REGION_RE.search(title) and "원주" not in title:
            return False                       # 제목에 다른 지역이 있으면 제외
    if NOISE_RE.search(txt):
        return False
    found = {f for f in BRANCH_RE.findall(strip_tags(it.get("title", ""))) if not GENERIC_BRANCH_RE.search(f)}
    br = branch_of(name)
    if br:
        stem = re.sub(r"^원주", "", br[:-1]) or br[:-1]        # 원주혁신 → 혁신
        if found:
            # 제목의 지점명이 내 지점과 겹쳐야 함 (제목엔 '혁신점', 이름엔 '원주혁신점'처럼 써도 인정)
            if not any((stem in f) or (len(f) > 2 and f[:-1] in stem) for f in found):
                return False
        elif SIBLINGS.get(ncore, 1) >= 2:
            # 같은 상호의 다른 지점도 있는데 글에 지점 언급이 없으면, 내 지점의 단서(본점/동네명)가 글에 있을 때만 인정
            need = "본점" if br == "본점" else stem
            if len(need) < 2 or need not in ntxt:
                return False
    elif found:
        return False
    return True


def clean_title(name, title):
    """판박이 제목 비교용: 매장명·지역명을 빼고 글자만 남긴다."""
    t = strip_tags(title)
    for w in [name.replace(" ", ""), *name.split(), "원주"]:
        if len(w) > 1:
            t = t.replace(w, "")
    return re.sub(r"[^0-9A-Za-z가-힣]", "", t)


def pattern_ratio(name, sample):
    """비슷한 제목(앞 10자 동일 3건 이상 / 유사도 0.55 이상 3건 이상)에 묶인 글 비율(%)."""
    ct = [clean_title(name, it.get("title", "")) for it in sample]
    ct = [c for c in ct if len(c) >= 10]
    if len(ct) < 3:
        return 0.0

    def jac(a, b):
        A = {a[i:i + 2] for i in range(len(a) - 1)}
        B = {b[i:i + 2] for i in range(len(b) - 1)}
        return len(A & B) / max(1, len(A | B))

    parent = list(range(len(ct)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(ct)):
        for j in range(i + 1, len(ct)):
            if abs(len(ct[i]) - len(ct[j])) > len(ct[i]) * 0.6 + 8:
                continue
            if jac(ct[i], ct[j]) >= 0.55:
                parent[find(i)] = find(j)
    clusters = Counter(find(i) for i in range(len(ct)))
    grouped = sum(v for v in clusters.values() if v >= 3)
    prefixes = Counter(t[:10] for t in ct)
    pref = sum(v for v in prefixes.values() if v >= 3)
    return max(grouped, pref) / len(sample) * 100


def blog_metrics(name, items, scanned):
    rel = [it for it in items if is_relevant(name, it)]
    rel.sort(key=lambda it: it.get("postdate", "0"), reverse=True)
    sample = rel[:SAMPLE_CAP]
    n = len(sample)
    texts = [strip_tags(it.get("title", "")) + " " + strip_tags(it.get("description", "")) for it in sample]
    ad = sum(1 for t in texts if AD_RE.search(t))
    sat = sum(1 for t in texts if SAT_RE.search(t))
    comp = sum(1 for t in texts if COMP_RE.search(t))
    r7 = sum(1 for it in rel if (it.get("postdate", "0") >= D7))
    r7_clean = sum(1 for it in sample
                   if it.get("postdate", "0") >= D7 and not AD_RE.search(strip_tags(it.get("title", "")) + " " + strip_tags(it.get("description", ""))))
    n90 = sum(1 for it in rel if (date_of(it.get("postdate", "")) or TODAY) >= D90)
    ad_pct = ad / n * 100 if n else 0.0
    # 화면의 '광고 투명성'용: 관련 글 전체에서 협찬·체험단 문구가 있는 글 수(표본 100건 제한 없음)
    ad_all = sum(1 for it in rel
                 if AD_RE.search(strip_tags(it.get("title", "")) + " " + strip_tags(it.get("description", ""))))

    # 광고 글을 뺀 실제 후기 최신 5개 (새 API 호출 없이 이미 받은 결과에서)
    core = core_of(name)
    ncore = norm(core)                      # 기호(&, - 등)를 뺀 형태로 비교
    key = ncore if len(ncore) <= 5 else ncore[:5]
    recent_blogs, seen_titles = [], set()
    for it in rel:
        full = strip_tags(it.get("title", "")).strip()
        full = re.sub(r"\s*\.{2,}\s*$", "", full).strip()   # 네이버 제목 끝의 '....' 정리
        if not full or full in seen_titles:
            continue
        if key not in norm(full):            # 제목에 매장 이름이 있어야 진짜 후기로 본다
            continue
        if AD_RE.search(full + " " + strip_tags(it.get("description", ""))):
            continue
        seen_titles.add(full)
        d = it.get("postdate", "")
        recent_blogs.append({
            "title": full,
            "link": it.get("link", ""),
            "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else d,
        })
        if len(recent_blogs) >= 5:
            break

    return {
        "sample": n,
        "scanned": scanned,
        "rel": len(rel),
        "focus": round(len(rel) / scanned * 100, 1) if scanned else 0.0,
        "recent7": r7_clean,
        "n90": n90,
        "ad_pct": round(ad_pct, 1),
        "ad_all": ad_all,
        "noise": max(0, scanned - len(rel)),
        "sat_pct": round(sat / n * 100, 1) if n else 0.0,
        "comp_pct": round(comp / n * 100, 1) if n else 0.0,
        "pattern_pct": round(pattern_ratio(name, sample), 1),
        "is_clean": bool(n >= 10 and ad_pct < 5),
        "recent_blogs": recent_blogs,
    }


def main():
    only_active = "&is_active=eq.true" if os.environ.get("ONLY_ACTIVE") == "1" else ""   # ONLY_ACTIVE=1 이면 공개 매장만
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area,search_keywords{only_active}", sb_headers())
    SIBLINGS.clear()
    SIBLINGS.update(Counter(norm(core_of(p["name"])) for p in places))
    print(f"식당 {len(places)}곳 수집 시작 (최근 7일 기준 {D7} 이후, 90일 {D90})")
    ok = 0
    for p in places:
        name = p["name"].replace("(샘플)", "").strip()
        area = (p.get("area") or "원주").strip()
        custom = [k.strip() for k in (p.get("search_keywords") or "").split(",") if k.strip()]
        queries = [f"{area} {name}"]
        core = core_of(name)
        biz = biz_of(name)
        if biz and core:
            queries.append(f"{area} {biz} {core}")    # 블로거가 '이자카야 예주'처럼 업종과 함께 쓰는 표기
        if core and core != name:
            queries.append(f"{area} {core}")          # 지점명까지 붙이면 결과가 메마르는 가게 보완
        if custom:
            if is_ambiguous(name):
                queries = custom[:3]                  # 흔한 이름: 기본 검색어는 잡음이 많아 직접 지정한 것만 사용
            else:
                queries = custom[:2] + queries        # 보통 이름: 직접 지정 + 기본 검색어(지점 글 보존)
        queries = list(dict.fromkeys(queries))[:4]
        try:
            total, items = 0, []
            for qi, q in enumerate(queries):
                t, got = naver_blog(q)
                if qi == 0:
                    total = t          # 누적 글 수는 '지역+매장명' 검색 기준(체인 전국 검색량 제외)
                items += got
                time.sleep(0.15)
            seen, uniq = set(), []
            for it in items:
                if it.get("link") in seen:
                    continue
                seen.add(it.get("link"))
                uniq.append(it)
            # 최신순 창이 잡음으로 차서 진짜 후기가 밀린 경우를 보완: 최근 90일 관련 글이 5건 미만이면 관련도순 검색을 더한다
            def _recent_rel(lst):
                return sum(1 for it in lst if is_relevant(name, it) and (date_of(it.get("postdate")) or datetime.min.date()) >= D90)
            if _recent_rel(uniq) < 5:
                for q in queries[:2]:
                    _t, got = naver_blog(q, max_pages=1, sort="sim")
                    items += got
                    time.sleep(0.15)
                seen, uniq = set(), []
                for it in items:
                    if it.get("link") in seen:
                        continue
                    seen.add(it.get("link"))
                    uniq.append(it)
            rel_all = sum(1 for it in uniq if is_relevant(name, it))     # 훑은 글 중 관련 글 수
            if is_ambiguous(name):
                total = rel_all                                          # 흔한 이름: 확인된 관련 글 수(하한)
            elif len(uniq) >= 50 and rel_all / len(uniq) < 0.5:
                # 검색 총계에 타지역·동명 글이 많이 섞인 경우(예: 서울 강남): 관련 글 비율만큼만 인정
                total = max(rel_all, round(total * rel_all / len(uniq)))
            m = blog_metrics(name, uniq, len(uniq))
            recent_blogs = m.pop("recent_blogs", [])

            request(
                f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                sb_headers({"Prefer": "return=minimal"}),
                method="PATCH",
                body={
                    "posts_total": total,
                    "recent_7d": m["recent7"],
                    "ad_ratio": m["ad_pct"],
                    "is_ad_clean": m["is_clean"],
                    # 광고 비율 40% 이상이면 화면에서 '광고 많음 주의' 배지로 표시한다
                    "score_parts": {**m, "ad_warning": m["ad_pct"] >= 40},
                    "recent_blogs": recent_blogs,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            ok += 1
            print(f"  ✓ {area} {name}: 누적 {total:,} / 최근7일 {m['recent7']} / 90일 {m['n90']} / "
                  f"광고 {m['ad_pct']}%(전체 {m['ad_all']}건) / 만족 {m['sat_pct']}% / 불만 {m['comp_pct']}% / "
                  f"판박이 {m['pattern_pct']}% / 표본 {m['sample']}건")
            if m["ad_pct"] >= 40:
                print(f"    ⚠ 광고 많음 주의 ({m['ad_pct']}%)")
            if m["sample"] == 0:
                titles = [strip_tags(it.get("title", ""))[:30] for it in uniq[:3]]
                print(f"    · 관련 글 0건 (스캔 {len(uniq)}건, 검색어 {queries}) 스캔 예시: {titles}")
        except Exception as e:
            print(f"  ✗ {area} {name}: {e}")
        time.sleep(0.2)
    print(f"완료: {ok}/{len(places)}곳 업데이트")


if __name__ == "__main__":
    main()
