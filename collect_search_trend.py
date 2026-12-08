"""
네이버 데이터랩 '검색어 트렌드'(NAVER API HUB)로 식당별 검색 관심도를 구하고,
collect_naver.py 가 저장한 블로그 지표와 합쳐 '거품 뺀 실속 관심도(real_score)'를 계산해
Supabase places 에 저장합니다.

● 데이터랩은 호출 1번에 30일치를 받습니다(무료 한도 절약). 그중 최근 7일 평균과 30일 평균을 비교해
  '반짝 급등'인지 '꾸준한 관심'인지 판단합니다.
● 데이터랩 ratio 는 요청 안에서 최댓값=100 인 상대값이라, 같은 요청에 기준 키워드(ANCHOR)를 넣고
  식당 값 / 기준 값 으로 환산합니다. 모든 검색어에 지역명('원주')을 붙여 전국 체인 검색량 뻥튀기를 막습니다.

점수 구성 (0~100)
  검색 관심도            20  (지역 기준 키워드 대비, 1등 매장 기준 상대)
  최근 7일 실제 후기     28  (광고 글 제외, 로그 스케일)
  최근 90일 활성도       22  (지금도 사람이 가는 가게인지)
  만족 vs 불만 후기      15  (단골·재방문·내돈내산 vs 실망·불친절)
  꾸준함(7일 vs 30일)    10  (1회성 급등 감점)
  광고 청정 보너스        5
  - 광고 비율 감점(최대 -20), 판박이 체험단 제목 감점(최대 -10)
  - 표본 20건 미만이면 신뢰도 감쇠

필요한 환경변수: NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY
  (is_active = true 로 공개된 매장만 계산한다)
선택: ANCHOR_KEYWORD (기본 '원주 맛집')
"""
import os, sys, json, time, math, re, urllib.request
from datetime import datetime, timedelta, timezone

NAVER_ID = os.environ.get("NAVER_CLIENT_ID")
NAVER_SECRET = os.environ.get("NAVER_CLIENT_SECRET")
SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
ANCHOR = os.environ.get("ANCHOR_KEYWORD") or "원주 맛집"

if not all([NAVER_ID, NAVER_SECRET, SB_URL, SB_KEY]):
    sys.exit("환경변수 4개(NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, SUPABASE_URL, SUPABASE_SERVICE_KEY)를 먼저 설정하세요.")

KST = timezone(timedelta(hours=9))
end = (datetime.now(KST) - timedelta(days=1)).date()   # 어제까지 (오늘 데이터는 미완성)
start = end - timedelta(days=29)                       # 30일치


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
    out = {}
    for r in data.get("results", []):
        vals = [float(d.get("ratio", 0)) for d in r.get("data", [])]
        if not vals:
            out[r["title"]] = None
            continue
        s7 = sum(vals[-7:])            # 최근 7일 합
        s30 = sum(vals)                # 30일 합
        out[r["title"]] = {
            "avg7": s7 / min(7, len(vals)),
            "avg30": s30 / len(vals),
            "sum7": s7, "sum30": s30,
        }
    return out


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


SIBLINGS = {}          # 핵심 이름 → 같은 상호로 공개된 매장 수 (체인 지점 구분용)


def _norm(x):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", x or "")


def keywords_for(p):
    """places.search_keywords(쉼표 구분)가 있으면 그것을 그대로 쓴다(흔한 이름 보정용).
    없으면 지역명을 반드시 붙여서(전국 체인 검색량 방지) 만든다.
    같은 상호의 지점이 둘 이상이면 지점명이 들어간 검색어만 써서, 지점끼리 검색량을 나눠 갖지 않게 한다."""
    custom = [k.strip() for k in (p.get("search_keywords") or "").split(",") if k.strip()]
    if custom:
        return list(dict.fromkeys(custom))[:5]
    name = (p["name"].replace("(샘플)", "").strip())
    area = (p.get("area") or "원주").strip()
    core = core_of(name)
    br = branch_of(name)
    if br and SIBLINGS.get(_norm(core), 1) >= 2:
        stem = re.sub(r"^원주", "", br[:-1]) or br[:-1]          # 원주혁신점 → 혁신
        # 사람들이 실제로 치는 여러 표기: '쿠우쿠우 혁신점', '쿠우쿠우 혁신', '혁신 쿠우쿠우', '원주 혁신 쿠우쿠우'
        if len(stem) < 2:                                          # '본점' → 줄기 '본'은 검색어로 무의미
            kws = [f"{area} {core} {br}", f"{core} {br}", f"{area} {name}"]
        else:
            kws = [f"{area} {core} {stem}점", f"{core} {stem}점", f"{core} {stem}", f"{stem} {core}", f"{area} {stem} {core}"]
        return list(dict.fromkeys(kws))[:5]
    kws = [f"{area} {name}"]
    if core and core != name:
        kws.append(f"{area} {core}")
    return list(dict.fromkeys(kws))[:5]


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def steady_ratio(c):
    if not c or not c["avg30"]:
        return None
    return c["avg7"] / c["avg30"]


def steady_points(s):
    if s is None:
        return 3.0                       # 판단 불가 → 중간값
    if s > 1.8:
        return 5.0                       # 반짝 급등 → 거품 의심으로 절반만
    if s >= 0.85:
        return 10.0
    if s >= 0.6:
        return 7.0
    if s >= 0.4:
        return 4.0
    return 1.5


def score(p, parts, c, idx, max_idx):
    """7가지 규칙을 합산한 거품 뺀 실속 관심도(0~100)."""
    r7 = int(parts.get("recent7") or 0)
    n90 = int(parts.get("n90") or 0)
    ad = float(parts.get("ad_pct") or 0)
    sat = float(parts.get("sat_pct") or 0)
    comp = float(parts.get("comp_pct") or 0)
    pat = float(parts.get("pattern_pct") or 0)
    n = int(parts.get("sample") or 0)
    clean = bool(parts.get("is_clean"))

    s = steady_ratio(c)
    sustain_pts = steady_points(s)

    search_pts = 20 * ((idx / max_idx) ** 0.7) if max_idx else 0
    blog_pts = 28 * min(1.0, math.log1p(r7) / math.log1p(30))
    active_pts = 22 * min(1.0, math.log1p(n90) / math.log1p(60))
    taste_pts = 15 * clamp((sat - comp) / 30.0, -1, 1)
    clean_pts = 5 if clean else 0

    ad_pen = min(20.0, ad * 0.8)
    pat_pen = min(10.0, max(0.0, pat - 5) * 0.5)

    raw = search_pts + blog_pts + active_pts + taste_pts + sustain_pts + clean_pts - ad_pen - pat_pen
    if n < 20:                       # 최소 표본 안전장치: 글이 적으면 만점이 되지 않게 감쇠
        raw *= 0.7 + 0.015 * n
    return int(clamp(round(raw), 0, 100)), {
        "search": round(search_pts, 1), "blog7": round(blog_pts, 1), "active90": round(active_pts, 1),
        "taste": round(taste_pts, 1), "steady": sustain_pts, "clean": clean_pts,
        "ad_pen": round(-ad_pen, 1), "pattern_pen": round(-pat_pen, 1),
    }


def summary(p, parts, c, score_value):
    r7 = int(parts.get("recent7") or 0)
    n90 = int(parts.get("n90") or 0)
    ad = float(parts.get("ad_pct") or 0)
    sat = float(parts.get("sat_pct") or 0)
    comp = float(parts.get("comp_pct") or 0)
    pat = float(parts.get("pattern_pct") or 0)
    n = int(parts.get("sample") or 0)
    bits = []

    if r7 >= 10:
        bits.append(f"최근 7일 후기 {r7}건")
    elif r7 >= 1:
        bits.append(f"최근 7일 후기 {r7}건")
    else:
        bits.append("최근 7일 새 글 없음")

    if n90 >= 60:
        bits.append(f"90일 {n90}건으로 꾸준함")
    elif n90 >= 20:
        bits.append(f"90일 {n90}건")
    else:
        bits.append(f"90일 새 글 {n90}건뿐")

    if sat >= 10 and comp < 5:
        bits.append(f"만족 후기 {sat:.0f}%")
    elif comp >= 5:
        bits.append(f"불만 후기 {comp:.0f}%")
    else:
        bits.append("만족 후기 언급 적음")

    if ad < 5:
        bits.append(f"광고 {ad:.0f}%")
    elif ad >= 40:
        bits.append(f"광고 {ad:.0f}% · 광고 많음 주의")
    else:
        bits.append(f"광고 {ad:.0f}%로 많음")
    if pat >= 10:
        bits.append(f"비슷한 제목 글 {pat:.0f}%")
    if n < 20:
        bits.append(f"표본 {n}건으로 적음")
    return " · ".join(bits)


def main():
    places = request(f"{SB_URL}/rest/v1/places?select=id,name,area,search_keywords,score_parts,real_score&is_active=eq.true", sb_headers())
    SIBLINGS.clear()
    for _p in places:
        k = _norm(core_of(_p["name"]))
        SIBLINGS[k] = SIBLINGS.get(k, 0) + 1
    print(f"식당 {len(places)}곳, 기간 {start}~{end}(30일), 기준 키워드 '{ANCHOR}'")
    idx = {}
    trend_parts = {}
    for i in range(0, len(places), 4):            # 기준 1 + 식당 4 = 요청당 최대 5그룹
        batch = places[i:i + 4]
        groups = [{"groupName": "anchor", "keywords": [ANCHOR]}]
        groups += [{"groupName": f"p{p['id']}", "keywords": keywords_for(p)} for p in batch]
        try:
            res = trend(groups)
            anchor = res.get("anchor")
            if not anchor or anchor["avg7"] <= 0:
                print(f"  ✗ 기준 키워드 '{ANCHOR}' 검색량이 0이에요. ANCHOR_KEYWORD를 바꿔보세요.")
                continue
            for p in batch:
                c = res.get(f"p{p['id']}")
                if not c or c["avg7"] <= 0:
                    print(f"  · {p['name']}: 검색량 0 (관심도 0으로 계산)")
                    c = {"avg7": 0.0, "avg30": 0.0, "sum7": 0.0, "sum30": 0.0}
                idx[p["id"]] = round(c["avg7"] / anchor["avg7"] * 100, 2)
                trend_parts[p["id"]] = c
        except Exception as e:
            print(f"  ✗ 배치 {i // 4 + 1}: {e}")
        time.sleep(0.3)

    max_idx = max(idx.values()) if idx else 0
    for p in places:
        if p["id"] not in idx:
            continue
        parts = p.get("score_parts") or {}
        if not parts or parts.get("sample") is None:
            print(f"  ! {p['name']}: 블로그 지표가 없어 점수를 건너뜁니다(collect_naver.py 먼저 실행).")
            continue
        # sample 이 0이면 '수집은 했지만 관련 글이 없음' → 건너뛰지 않고 낮은 점수로 갱신(옛 높은 점수가 남지 않게)
        c = trend_parts[p["id"]]
        sc, detail = score(p, parts, c, idx[p["id"]], max_idx)
        s = steady_ratio(c)
        body = {
            "search_index": idx[p["id"]],
            # 점수를 덮어쓰기 전에 직전 값을 남겨 화면에서 ▲/▼로 비교한다
            "prev_score": p.get("real_score") or 0,
            "real_score": sc,
            "score_summary": summary(p, parts, c, sc),
            "score_parts": {
                **parts,
                "trend_avg7": round(c["avg7"], 3),
                "trend_avg30": round(c["avg30"], 3),
                "sustain": round(s, 2) if s is not None else None,
                "score_detail": detail,
            },
        }
        try:
            request(f'{SB_URL}/rest/v1/places?id=eq.{p["id"]}',
                    sb_headers({"Prefer": "return=minimal"}), method="PATCH", body=body)
            print(f"  ✓ {p['name']}: 실속 {sc}점 · 검색 {idx[p['id']]} · 7일평균 {c['avg7']:.2f} / 30일평균 {c['avg30']:.2f}"
                  f" · 꾸준함 {body['score_parts']['sustain']}")
        except Exception as e:
            print(f"  ✗ {p['name']} 저장: {e}")
    print("완료")


if __name__ == "__main__":
    main()
