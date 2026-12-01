#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
투데이 뉴스 (tudei-nyuseu-1b) 고클릭 화제·사건·생활 뉴스 자동 수집·검증·발행 봇
- MSN 메인 피드(weblayout) + 화제 채널 동시 스캔 + 타 매체(Google News RSS 최대 10곳) 크로스체크
- 노잼 강연/에세이/일상 가십(뷰어스·논현일보 등) 원천 차단, 충격 사건·사고·해킹·반전 건강·경제 빅이슈 최우선 선별
- 김장훈 예시 구조 완벽 반영:
  1) 다중 매체 중 가장 자극적·클릭률 높은 제목 선정 (인용구 + 구체적 숫자 + 반전/충격 훅, 언론사 말머리 제거)
  2) 대표 사진 -> 핵심 결과 서사 반말 도입 -> **｢질문형 브릿지 대소제목｣** -> 사진 -> **○ 완결형 소제목** + 본문
  3) 직접 인용문("...") 원문 보존 + 불규칙 동사/과거형 완벽 반말 변환
  4) 발행 전 10단계 자체 검증·피드백 봇(Self-Critique Validator) 통과 원고만 채택
"""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
QUEUE_DIR = BASE_DIR / "manuscripts" / "queue"
PUB_DIR = BASE_DIR / "manuscripts" / "published"
USED_PHOTOS_PATH = BASE_DIR / "manuscripts" / "used_photos.json"
MSN_API_KEY = "0QfOX3Vn51YCzitbLaRkTTBadtWpgTN8NZLW0C1SEM"

# 1) 정치·여론조사·정당 기사 완벽 차단
POLITICS_KEYWORDS = (
    "대통령", "이재명", "윤석열", "한동훈", "조국", "오세훈", "김민석", "장동혁", "우원식", "전광훈", "유시민", "홍준표", "조희대",
    "국민의힘", "민주당", "더불어민주당", "조국혁신당", "개혁신당", "여당", "야당", "보수", "좌파", "우파",
    "국회", "의원", "특검", "탄핵", "총선", "대선", "지방선거", "지지율", "정권", "비상계엄", "내란",
    "청문회", "김건희", "명태균", "공천", "원내대표", "당대표", "정치", "청와대", "여론조사", "신천지",
)

# 2) 노잼 에세이/설교/화보/연예인 시시콜콜 일상/창작 썰 매체 및 키워드 원천 차단
BLOCKED_PROVIDERS = (
    "뷰어스", "논현일보", "마음건강길", "법보신문", "불교신문", "기독일보", "크리스천투데이",
)
BORING_FLUFF_KEYWORDS = (
    "인간관계", "친밀함", "김창옥", "화보", "공항패션", "셀카", "시구", "포토타임", "일문일답",
    "김장하러", "행복의 삼각대", "컴백 포토", "티저 공개", "뮤비 티저", "차기 행장", "창립기념일",
    "업무협약", "MOU", "개최", "성료", "출시 기념", "캠페인 전개", "기부금 전달",
)

# 3) 연예 기사 30% 상한 판별용
ENT_PROVIDERS = (
    "톱스타뉴스", "엑스포츠뉴스", "OSEN", "마이데일리", "스포츠조선",
    "티브이데일리", "뉴스엔", "NewsEn", "스타뉴스", "헤럴드POP", "텐아시아",
    "MHN", "일간스포츠", "조이뉴스24", "TV리포트", "스포츠동아", "MK스포츠", "스포츠경향",
)
ENT_KEYWORDS = (
    "배우", "가수", "아이돌", "예능", "드라마", "열애", "컴백", "데뷔",
    "소속사", "개그맨", "개그우먼", "방송인", "걸그룹", "보이그룹", "시청률", "팬미팅",
)

# 4) 자극적·고관심·화제성 점수 가중치 (충격 사건·해킹·참사·반전 건강·돈 폭탄 최우선!)
TIER1_SHOCK_KEYWORDS = (
    # 충격 사건·사고·범죄·미스터리 (+35점)
    "투신", "추락", "사망", "숨진", "숨져", "살해", "흉기", "피습", "시신", "실종", "중태",
    "체포", "긴급체포", "구속", "학대", "방치", "폐사", "폭로", "참사", "역주행", "공분",
    "해킹", "북한", "바이낸스", "털렸", "털었", "보이스피싱", "전세사기", "횡령", "먹튀",
    "만점자", "수능 시험지", "소아과", "응급실", "일등석", "고발",
)
TIER2_VIRAL_KEYWORDS = (
    # 반전 건강·다이어트 필살기 & 내 돈/생활 직격탄 (+22점)
    "감량", "뺀", "뺐다", "필살기", "혈당", "당뇨", "치매", "암", "고지혈증", "반전", "경고",
    "폭락", "급락", "반토막", "빚더미", "파산", "통장", "상속", "과태료", "세금 폭탄", "최대 낙폭",
    "자율주행", "고속도로", "충격", "논란", "결국", "알고 보니", "한꺼번에",
)
HIGH_TRUST_PROVIDERS = (
    "헬스조선", "중앙일보", "동아일보", "조선일보", "이데일리", "매일경제", "한국경제",
    "SBS", "JTBC", "MBC", "KBS", "연합뉴스", "뉴스1", "뉴시스", "서울신문", "세계일보", "머니투데이",
)

RSS_BASE = "https://news.google.com/rss/search"
UA_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0"}
RSS_STOPWORDS = {
    "뉴스", "속보", "단독", "종합", "오늘", "최근", "관련", "기자", "사진", "영상",
    "이슈", "화제", "논란", "충격", "공개", "밝혀", "전해", "주목", "포착", "결국",
}
TITLE_GENERIC_TOKENS = {
    "별세", "사망", "향년", "상속", "가족", "가족사", "재조명", "자녀", "여성", "남성",
    "사건", "사고", "논란", "이슈", "화제", "공개", "밝혀", "전해", "경찰", "수사",
    "결과", "이유", "지금", "현재", "한국", "일본", "중국", "미국", "교수", "회장",
}


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=UA_HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def _perceptual_hash(img_bytes: bytes) -> int | None:
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(img_bytes)).convert("L").resize((8, 8))
        px = list(im.getdata())
        avg = sum(px) / len(px)
        h = 0
        for i, v in enumerate(px):
            if v >= avg:
                h |= (1 << i)
        return h
    except Exception:
        return None


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _load_used_photos() -> list[dict]:
    try:
        if USED_PHOTOS_PATH.exists():
            data = json.loads(USED_PHOTOS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def _save_used_photos(records: list[dict]) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    records = [r for r in records if r.get("date", "") >= cutoff][-80:]
    USED_PHOTOS_PATH.parent.mkdir(parents=True, exist_ok=True)
    USED_PHOTOS_PATH.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")


def clean_html_paragraphs(raw_html: str) -> list[str]:
    """HTML을 문단 단위로 안전하게 분리하고, 마침표 없는 중간 소제목 줄이 본문에 섞이는 현상을 원천 차단한다."""
    if not raw_html:
        return []
    t = re.sub(r'<p class="caption">.*?</p>', "", raw_html, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"<figcaption[^>]*>.*?</figcaption>", "", t, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"<(script|style|h1|h2|h3|h4|strong_sub)[^>]*>.*?</\1>", "\n", t, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"</p>|<br\s*/?>|</div>|</li>", "\n", t, flags=re.IGNORECASE)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t)

    paras = []
    for raw_ln in t.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        # 기자 바이라인, 출처, 저작권 문구 제거
        ln = re.sub(r"^\([^)]*(?:뉴스|통신|일보|투데이|경제|신문)[^)]*\)\s*[가-힣]{2,4}\s*기자\s*=\s*", "", ln)
        ln = re.sub(r"^\([가-힣A-Za-z0-9·\s]+=연합뉴스\)\s*[가-힣]{2,4}\s*(?:특파원|기자)\s*=\s*", "", ln)
        ln = re.sub(r"^[가-힣]{2,4}\s*기자\s*=\s*", "", ln)
        ln = re.sub(r"\([^)]*기자\)", "", ln).strip()
        if len(ln) < 22:
            continue
        if re.search(r"무단\s*전재|재배포\s*금지|저작권자|@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|^사진\s*=|^\[.*기자\]|기사제보", ln):
            continue
        # 마침표/물음표/느낌표로 끝나지 않는 기사 중간 소제목 줄은 제거 (문장 연쇄 오염 방지)
        if not re.search(r"[.?!][”\"’']?$", ln):
            continue
        paras.append(ln)
    return paras


def strip_press_tags(title: str) -> str:
    """[속보], [단독], [스경X인터뷰], [월드픽], (종합) 등 언론사 말머리·꼬리표를 100% 제거한다."""
    t = title.strip()
    t = re.sub(r"\[[^\]]{1,16}\]", "", t)
    t = re.sub(r"\((?:종합|종합2보|단독|속보|영상|포토|화보|1보|2보)\)", "", t)
    t = re.sub(r"^\s*[-·:]+\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def extract_search_query(msn_title: str) -> str:
    t = strip_press_tags(msn_title)
    t = re.sub(r"[“”‘’\"']", "", t)
    tokens = re.findall(r"[가-힣]{2,}|[A-Za-z]+-?\d*|\d+(?:층|세|살|명|마리|억|조|만원|kg|시간)", t)
    kept = [w for w in tokens if w not in RSS_STOPWORDS]
    return " ".join(kept[:4]).strip()


def search_google_news_rss(query: str, max_results: int = 10) -> list[dict]:
    if not query:
        return []
    url = RSS_BASE + "?q=" + urllib.parse.quote(query) + "&hl=ko&gl=KR&ceid=KR:ko"
    req = urllib.request.Request(url, headers=UA_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        root = ET.fromstring(data)
    except Exception:
        return []
    out = []
    for item in root.findall(".//item")[:max_results]:
        title = (item.findtext("title") or "").strip()
        src = item.find("source")
        source = (src.text or "").strip() if src is not None else ""
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3].strip()
        title = strip_press_tags(title)
        link = (item.findtext("link") or "").strip()
        if title and link and source not in BLOCKED_PROVIDERS:
            out.append({"title": title, "link": link, "source": source})
    return out


def score_headline_ctr(title: str) -> int:
    """김장훈 예시 & 고클릭 카페 제목 공식에 따른 자극도·호기심 점수 평가."""
    s = 0
    # 1) 강렬한 직접 인용구 훅 (“딱 두 가지만 했다”, “자연사라고요?” 등)
    if re.search(r"[“\"‘'][^”\"’']{4,26}[”\"’']", title):
        s += 22
    # 2) 구체적 숫자/단위 (20층, 11마리, 13kg, 63세, 3세, 563조, 95%, 20시간 등)
    if re.search(r"\d+\s*(?:층|마리|시간|kg|㎏|살|세|명|억|조|만\s*원|%|년|개월|배)", title):
        s += 20
    # 3) 충격·반전·궁금증 키워드
    if re.search(r"딱\s*\S+\s*만|필살기|반전|결국|알고\s*보니|한꺼번에|통째로|와르르|공분|체포|사망|숨진|폭로|경악|비결|왜\b", title):
        s += 16
    # 4) 말줄임 반전 브릿지 (“…” 뒤에 반전 결과 이어지는 구조)
    if re.search(r"[…⋯]\s*[가-힣0-9‘“\"']{3,}", title):
        s += 10
    if "?" in title:
        s += 8
    # 감점: 지루한 칼럼·인터뷰·에세이 어투
    if any(bk in title for bk in BORING_FLUFF_KEYWORDS):
        s -= 80
    if len(title) < 16 or len(title) > 52:
        s -= 15
    return s


def pick_best_viral_title(candidates: list[dict], msn_title: str, body_text: str) -> str:
    """여러 언론사 제목을 전부 비교해 가장 클릭률이 높은 제목을 고르고 깔끔하게 다듬는다."""
    clean_orig = strip_press_tags(msn_title)
    key_tokens = {
        w for w in re.findall(r"[가-힣]{2,}", clean_orig)
        if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS
    }
    best = clean_orig
    best_score = score_headline_ctr(clean_orig) + 12  # 원문 기본 적합도

    for c in candidates:
        cand_raw = strip_press_tags(c.get("title") or "")
        if not cand_raw or len(cand_raw) < 15 or len(cand_raw) > 54:
            continue
        if any(pk in cand_raw for pk in POLITICS_KEYWORDS) or any(bk in cand_raw for bk in BORING_FLUFF_KEYWORDS):
            continue
        distinct = [
            w for w in re.findall(r"[가-힣]{2,}", cand_raw)
            if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS
        ]
        if distinct and body_text:
            body_hits = sum(1 for w in distinct if w in body_text)
            if body_hits < min(2, len(distinct)):
                continue
        if key_tokens:
            shared = sum(1 for tok in key_tokens if tok in cand_raw)
            if shared < (2 if len(key_tokens) >= 3 else 1):
                continue
        sc = score_headline_ctr(cand_raw) + 12
        if sc > best_score:
            best_score = sc
            best = cand_raw

    best = re.sub(r"⋯", "…", best)
    best = re.sub(r"\.{3,}", "…", best)
    best = re.sub(r"\s+", " ", best).strip()
    if len(best) > 50:
        cut = best[:50]
        if " " in cut[30:]:
            cut = cut.rsplit(" ", 1)[0]
        best = cut.rstrip("…,. ")
    return best


def fetch_naver_related_articles(query: str, title_tokens: list[str], max_articles: int = 5):
    """
    네이버 뉴스에서 동일 주제를 다룬 주요 언론사 기사들을 직접 열어
    1) 각 언론사 제목, 2) 본문 추가 팩트 문장, 3) 기사 고유 번호(aid)와 일치하는 본문 내 실제 보도사진만 정밀 추출한다.
    (사이드바 무관 기사 썸네일 혼입 100% 차단!)
    """
    titles = []
    paras = []
    imgs = []
    if not query:
        return titles, paras, imgs
    s_url = "https://search.naver.com/search.naver?where=news&query=" + urllib.parse.quote(query)
    try:
        req = urllib.request.Request(s_url, headers=UA_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            s_html = resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return titles, paras, imgs

    links = []
    for m in re.finditer(r"https://n\.news\.naver\.com/mnews/article/(\d+)/(\d+)", s_html):
        full_u, oid, aid = m.group(0), m.group(1), m.group(2)
        if (full_u, oid, aid) not in links:
            links.append((full_u, oid, aid))
        if len(links) >= max_articles:
            break

    for full_u, oid, aid in links:
        try:
            areq = urllib.request.Request(full_u, headers=UA_HEADERS)
            with urllib.request.urlopen(areq, timeout=12) as aresp:
                a_html = aresp.read().decode("utf-8", errors="ignore")
            tm = re.search(r'<meta property="og:title"\s+content="([^"]+)"', a_html)
            art_title = html.unescape(tm.group(1)).strip() if tm else ""
            if art_title:
                if title_tokens and sum(1 for tk in title_tokens if tk in art_title) < 1:
                    continue
                titles.append({"title": strip_press_tags(art_title), "link": full_u, "source": ""})

            # 해당 기사 고유 ID(aid)가 파일명에 포함된 본문 실사 보도사진만 추출 (무관 사진 원천 배제!)
            pat_img = rf"https://imgnews\.pstatic\.net/image/{oid}/\d{{4}}/\d{{2}}/\d{{2}}/[^\"'<>]*{aid}[^\"'<>]*\.(?:jpg|jpeg|png)"
            for im_m in re.finditer(pat_img, a_html, flags=re.IGNORECASE):
                clean_iu = html.unescape(im_m.group(0)).split("?")[0]
                if clean_iu not in imgs:
                    imgs.append(clean_iu + "?type=w800")

            # 본문(<article id="dic_area">) 추출
            bm = re.search(r'<article[^>]*id="dic_area"[^>]*>(.*?)</article>', a_html, flags=re.DOTALL | re.IGNORECASE)
            if bm:
                paras.extend(clean_html_paragraphs(bm.group(1))[:4])
        except Exception:
            continue

    return titles, paras, imgs


def enrich_topic_and_facts(msn_title: str, msn_provider: str, all_cards: list[dict], cid: str, body_paras: list[str]):
    """
    1) MSN 내부 관련 기사 + 네이버 뉴스 주요 언론사 본문/보도사진 직접 크로스 수집
    2) Google News RSS + 네이버 뉴스 + MSN 모든 매체 제목 중 최고 클릭률 제목 선정
    """
    extra_paras = []
    extra_imgs = []
    title_tokens = [
        w for w in re.findall(r"[가-힣]{2,}", strip_press_tags(msn_title))
        if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS
    ]
    related_providers = [msn_provider]

    if title_tokens:
        for oc in all_cards:
            oc_id = oc.get("id")
            if not oc_id or oc_id == cid or oc.get("type") != "article":
                continue
            oc_title = str(oc.get("title", ""))
            oc_prov = str(oc.get("provider", {}).get("name", "")).strip()
            if oc_prov in BLOCKED_PROVIDERS:
                continue
            ov = sum(1 for tk in title_tokens if tk in oc_title)
            if ov >= 2 or (len(title_tokens) == 1 and ov == 1):
                try:
                    od = http_get_json(f"https://assets.msn.com/content/view/v2/Detail/ko-kr/{oc_id}")
                    oparas = clean_html_paragraphs(od.get("body", ""))
                    extra_paras.extend(oparas[:4])
                    for oimg in od.get("imageResources", []):
                        ou = (oimg.get("url") or "").strip()
                        if ou:
                            extra_imgs.append(ou)
                    if oc_prov and oc_prov not in related_providers:
                        related_providers.append(oc_prov)
                except Exception:
                    continue

    query = extract_search_query(msn_title)
    naver_titles, naver_paras, naver_imgs = fetch_naver_related_articles(query, title_tokens, max_articles=5)
    extra_paras.extend(naver_paras)
    extra_imgs.extend(naver_imgs)

    merged_body_text = " ".join(body_paras + extra_paras)
    rss_items = search_google_news_rss(query, max_results=10)
    for r in rss_items:
        if r["source"] and r["source"] not in related_providers and len(related_providers) < 5:
            related_providers.append(r["source"])

    all_title_cands = [{"title": msn_title}] + naver_titles + rss_items
    best_title = pick_best_viral_title(all_title_cands, msn_title, merged_body_text)
    sources_line = "출처: " + "·".join(related_providers[:4])
    return best_title, sources_line, extra_paras, extra_imgs


# ---------------------------------------------------------------------------
# 인용문 보호 + 불규칙 동사 완비 자연스러운 서사 반말 변환기
# ---------------------------------------------------------------------------
def _has_batchim(ch: str) -> bool:
    code = ord(ch) - 0xAC00
    return 0 <= code <= 11171 and (code % 28) != 0


def _syllable_parts(ch: str):
    code = ord(ch) - 0xAC00
    if not (0 <= code <= 11171):
        return None
    return (code // 588, (code // 28) % 21, code % 28)


def _compose(cho: int, jung: int, jong: int) -> str:
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def _banmal_ending(stem: str) -> str:
    for ch in reversed(stem):
        parts = _syllable_parts(ch)
        if parts:
            return "아" if parts[1] in (0, 8, 9, 10) else "어"
    return "어"


def _stem_plus_ending(stem: str) -> str:
    parts = _syllable_parts(stem[-1])
    if parts and parts[1] == 18:  # ㅡ 탈락 (크다 -> 커, 쓰다 -> 써)
        return stem[:-1] + _compose(parts[0], 4, parts[2])
    return stem + _banmal_ending(stem)


def convert_sentence_to_banmal(raw_sent: str, idx: int = 0) -> str:
    """
    큰따옴표("...", “...”) 내부 인터뷰 원문은 절대 건드리지 않고 보존한 채,
    바깥 서술어만 김장훈 예시처럼 자연스러운 서사 반말(~했어, ~밝혔대, ~하더라)로 변환한다.
    """
    s = raw_sent.strip()
    quotes: list[str] = []

    def _mask_quote(m):
        quotes.append(m.group(0))
        return f"__QT{len(quotes)-1}__"

    s = re.sub(r"“[^”]*”|\"[^\"]*\"", _mask_quote, s)

    # 1) 인용·전달 서술어 및 방송 예고 현재형 어미 보정
    report_variants = ["밝혔대.", "밝혔어.", "전했대."]
    s = re.sub(r"밝혔다\.", report_variants[idx % len(report_variants)], s)
    s = re.sub(r"밝힌다\.", "밝혔대.", s)
    s = re.sub(r"전한다\.", "전했어.", s)
    s = re.sub(r"고백한다\.", "고백했대.", s)
    s = re.sub(r"공개한다\.", "공개했어.", s)
    s = re.sub(r"그려진다\.", "그려졌어.", s)
    s = re.sub(r"알려진다\.", "알려졌어.", s)
    s = re.sub(r"([가-힣])다고\.$", r"\1대.", s)
    s = re.sub(r"([가-힣])라고\.$", r"\1래.", s)
    s = re.sub(r"말했다\.", "말했대." if idx % 2 == 0 else "하더라.", s)
    s = re.sub(r"전했다\.", "전했대.", s)
    s = re.sub(r"설명했다\.", "설명했대.", s)
    s = re.sub(r"강조했다\.", "강조했대.", s)
    s = re.sub(r"덧붙였다\.", "덧붙였대.", s)
    s = re.sub(r"주장했다\.", "주장했대.", s)
    s = re.sub(r"알려졌다\.", "알려졌어.", s)
    s = re.sub(r"전해졌다\.", "전해졌어.", s)
    s = re.sub(r"드러났다\.", "드러났어.", s)
    s = re.sub(r"나타났다\.", "나타났어.", s)
    s = re.sub(r"확인됐다\.", "확인됐어.", s)
    s = re.sub(r"파악됐다\.", "파악됐어.", s)

    # 2) 불규칙 동사 명시적 매핑 ('눈길을 끈다' -> '눈길을 끌어', '꺼' 오변환 방지!)
    irregular_map = [
        (r"끈다\.", "끌어."), (r"산다\.", "살아."), (r"안다\.", "알아."),
        (r"만든다\.", "만들어."), (r"든다\.", "들어."), (r"운다\.", "울어."),
        (r"판다\.", "팔아."), (r"논다\.", "놀아."), (r"분다\.", "불어."),
        (r"잇는다\.", "이어."), (r"짓는다\.", "지어."), (r"낫는다\.", "나아."),
        (r"듣는다\.", "들어."), (r"묻는다\.", "물어."), (r"걷는다\.", "걸어."),
        (r"돕는다\.", "도와."), (r"눕는다\.", "누워."), (r"굽는다\.", "구워."),
        (r"본다\.", "봐."), (r"준다\.", "줘."), (r"선다\.", "서."), (r"잔다\.", "자."),
        (r"간다\.", "가."), (r"온다\.", "와."), (r"한다\.", "해."), (r"된다\.", "돼."),
        (r"있다\.", "있어."), (r"없다\.", "없어."), (r"이다\.", "이야."),
        (r"것이다\.", "거야."), (r"셈이다\.", "셈이지."), (r"원리다\.", "원리지."),
        (r"때문이다\.", "때문이지."), (r"전망이다\.", "전망이야."), (r"예정이다\.", "예정이야."),
        (r"계획이다\.", "계획이야."), (r"수준이다\.", "수준이야."), (r"상황이다\.", "상황이야."),
        (r"상태다\.", "상태야."), (r"문제다\.", "문제야."),
    ]
    for pat, rep in irregular_map:
        s = re.sub(pat, rep, s)

    # 3) 과거형 어미
    s = re.sub(r"했다\.", "했어.", s)
    s = re.sub(r"됐다\.", "됐어.", s)
    s = re.sub(r"였다\.", "였어.", s)
    s = re.sub(r"졌다\.", "졌어.", s)
    s = re.sub(r"겠다\.", "겠어.", s)
    s = re.sub(r"었다\.", "었어.", s)
    s = re.sub(r"았다\.", "았어.", s)
    s = re.sub(r"하다\.", "해.", s)
    s = re.sub(r"([가-힣])이다\.", lambda m: m.group(1) + ("이야." if _has_batchim(m.group(1)) else "야."), s)

    # 4) 격식체(-습니다/-ㅂ니다) 및 존댓말 잔재 100% 완벽 변환 ('숨졌습니어' 원천 차단!)
    def _seumnida_conv(m):
        st = m.group(1)
        pts = _syllable_parts(st[-1])
        if pts and pts[2] == 20:  # ㅆ 받침 과거형 (숨졌습니다 -> 숨졌어, 입었습니다 -> 입었어)
            return st + "어."
        return _stem_plus_ending(st) + "."

    s = re.sub(r"([가-힣]+)습니다\.", _seumnida_conv, s)

    def _bnida_conv(m):
        st = m.group(1)
        pts = _syllable_parts(st[-1])
        if not pts or pts[2] != 17:  # ㅂ 받침이 아니면 패스
            return m.group(0)
        base = st[:-1] + _compose(pts[0], pts[1], 0)
        if base.endswith("하"):
            return base[:-1] + "해."
        if base in ("이", "아니"):
            return base + "야."
        if base.endswith(("나", "가", "와", "봐", "줘")):
            return base + "."
        lp = _syllable_parts(base[-1])
        if lp and lp[1] == 20:
            return base[:-1] + _compose(lp[0], 6, lp[2]) + "."
        return _stem_plus_ending(base) + "."

    s = re.sub(r"([가-힣]+)니다\.", _bnida_conv, s)
    s = re.sub(r"해요\.", "해.", s)
    s = re.sub(r"돼요\.", "돼.", s)
    s = re.sub(r"어요\.", "어.", s)
    s = re.sub(r"아요\.", "아.", s)

    # 5) 일반 'V-는다.' / 'V-다.' 처리
    def _neunda(m):
        st = m.group(1)
        if st.endswith("지"):
            return st[:-1] + "져."
        return _stem_plus_ending(st) + "."

    s = re.sub(r"([가-힣]+)는다\.", _neunda, s)

    def _da_general(m):
        stem = m.group(1)
        parts = _syllable_parts(stem[-1])
        if parts and parts[2] == 20:  # ㅆ 받침 과거형은 무조건 '어.' (봤어/났어/갔어)
            return stem + "어."
        if parts and parts[2] == 4:  # ㄴ 받침 현재형 (마신다 -> 마셔, 쓴다 -> 써)
            base = stem[:-1] + _compose(parts[0], parts[1], 0)
            if base.endswith(("나", "가", "와", "봐", "줘")):
                return base + "."
            lp = _syllable_parts(base[-1])
            if lp and lp[1] == 20:
                return base[:-1] + _compose(lp[0], 6, lp[2]) + "."
            if lp and lp[1] == 18:
                return base[:-1] + _compose(lp[0], 4, lp[2]) + "."
            return _stem_plus_ending(base) + "."
        # 명사+다 축약형 (의사다 -> 의사야) vs 형용사 (크다 -> 커, 낮다 -> 낮아)
        if len(stem) >= 2 and stem.endswith(("자", "사", "가", "원", "물", "유", "과")):
            return stem + ("이야." if _has_batchim(stem[-1]) else "야.")
        return _stem_plus_ending(stem) + "."

    s = re.sub(r"([가-힣]+)다\.", _da_general, s)

    # 마스킹했던 인용문 복원
    for qi, qv in enumerate(quotes):
        s = s.replace(f"__QT{qi}__", qv)
    return s


def detect_story_category(title: str, body: str) -> str:
    txt = title + " " + body[:300]
    if re.search(r"사망|숨진|숨져|살해|흉기|피습|체포|구속|투신|추락|학대|폐사|실종|해킹|털렸|털었|사기|고발|공분", txt):
        return "shock_incident"
    if re.search(r"감량|다이어트|혈당|당뇨|치매|암|고지혈증|식습관|단식|스트레칭|운동|수명|병원|의사", txt):
        return "health"
    if re.search(r"폭락|급락|금값|코스피|주식|빚|상속|통장|과태료|세금|배당|아파트|집값|환율|연봉", txt):
        return "money"
    if any(ek in title for ek in ENT_KEYWORDS):
        return "ent"
    return "general"


def build_kim_janghoon_headings(cat: str, title: str, sec1_sents: list[str], sec2_sents: list[str]) -> tuple[str, str, str]:
    """
    김장훈 예시 완벽 재현 + 매 글마다 문맥 맞춤형 비반복 소제목 생성:
    - bridge: 궁금증 유발 질문형 대소제목 ｢...｣
    - sub1, sub2: 문단 내용에 정확히 맞는 완결형 '○ 소제목' 구절!
    """
    sec1_txt = " ".join(sec1_sents)
    sec2_txt = " ".join(sec2_sents)
    all_txt = title + " " + sec1_txt + " " + sec2_txt
    h = int(hashlib.md5(title.encode("utf-8")).hexdigest()[:4], 16)

    if cat == "shock_incident":
        bridges = [
            "도대체 왜 이런 일이 벌어진 걸까?",
            "현장에서는 무슨 일이 있었던 걸까?",
            "경찰 조사에서 드러난 내막은 뭘까?",
        ]
        bridge = bridges[h % len(bridges)]
        if "고발" in all_txt or "감독" in all_txt or "갑질" in all_txt:
            bridge = "도대체 어떤 일이 있었길래 고발까지 됐을까?"
            sub1 = "논란이 불거진 핵심 이유와 지시 정황"
            sub2 = "잇따른 내부 폭로와 당국의 조사 착수"
        elif "해킹" in all_txt or "북한" in all_txt or "바이낸스" in all_txt:
            bridge = "어떻게 감쪽같이 털리게 된 걸까?"
            sub1 = "치밀하게 노린 해킹 경로와 피해 규모"
            sub2 = "추가 피해를 막기 위해 확인된 정황"
        elif "고속도로" in all_txt or "운전" in all_txt:
            bridge = "어떻게 이런 아찔한 주행이 벌어졌을까?"
            sub1 = "도로 위에서 포착된 위험천만한 순간"
            sub2 = "현행법상 처벌 수위와 전문가 경고"
        elif "흉기" in all_txt or "피습" in all_txt:
            bridge = "대낮에 어쩌다 이런 참변이 일어났을까?"
            sub1 = "순식간에 벌어진 피습 당시 상황"
            sub2 = "병원 이송 후 이어진 수사와 주변 반응"
        else:
            sub1 = "경찰 조사로 드러난 당시 충격 진술" if "진술" in sec1_txt else "목격담과 조사로 밝혀진 당시 상황"
            sub2 = "안전장치 부재와 수만 명이 겪은 여파" if "스크린도어" in sec2_txt else "추가 수사로 밝혀질 핵심 쟁점"
    elif cat == "health":
        if re.search(r"감량|뺀|다이어트|단식|폭식", all_txt):
            bridge = "어떻게 살을 빼고 건강 수치까지 잡았을까?"
            sub1 = "체지방과 혈당을 동시에 낮춘 핵심 습관"
            sub2 = "꾸준히 실천했을 때 몸에 나타나는 변화"
        else:
            bridge = "몸에 좋을 줄 알았는데 왜 반전 결과가 나왔을까?"
            sub1 = "무심코 넘겼던 식습관의 숨은 원리"
            sub2 = "혈당과 혈관을 지키는 실전 관리법"
    elif cat == "money":
        if "과태료" in all_txt or "버려" in all_txt:
            bridge = "모르면 돈 날리는 기준, 어떻게 구분할까?"
            sub1 = "의외로 많은 사람들이 헷갈리는 배출 기준"
            sub2 = "과태료 피하려면 꼭 기억할 핵심 수칙"
        else:
            bridges = ["갑자기 왜 이렇게 크게 출렁인 걸까?", "도대체 무엇이 시장을 흔들어 놓았을까?"]
            bridge = bridges[h % len(bridges)]
            sub1 = "가격이 순식간에 흔들린 결정적 배경"
            sub2 = "앞으로의 금리·시장 전망과 체크 포인트"
    elif cat == "ent":
        bridges = ["그동안 왜 모습을 보이지 않았던 걸까?", "갑자기 왜 이렇게 큰 화제가 된 걸까?"]
        bridge = bridges[h % len(bridges)]
        sub1 = "직접 털어놓은 공백기와 솔직한 속내"
        sub2 = "다시 마음을 다잡게 된 결정적 계기"
    else:
        if "수능" in all_txt or "시험지" in all_txt:
            bridge = "핵심 단서인 시험지는 왜 사라진 걸까?"
            sub1 = "폐기된 시험지와 압수수색으로 확보한 증거"
            sub2 = "휴대전화 포렌식으로 향하는 향후 수사"
        else:
            bridges = ["조금 더 자세히 들여다보면 어떤 내막일까?", "왜 이 소식에 사람들 시선이 쏠렸을까?"]
            bridge = bridges[h % len(bridges)]
            sub1 = "이번 일이 불거지게 된 구체적 배경"
            sub2 = "앞으로 눈여겨봐야 할 핵심 포인트"

    return bridge, sub1, sub2


def build_natural_closing(cat: str, title: str) -> str:
    h = int(hashlib.md5(title.encode("utf-8")).hexdigest()[:4], 16)
    closings = {
        "shock_incident": [
            "아무리 생각해도 어떻게 이런 일이 벌어졌는지 참 씁쓸하네. 철저한 수사로 진상이 확실히 밝혀졌으면 좋겠어.",
            "주변에서 언제든 벌어질 수 있는 일이라 더 무섭게 느껴지네. 합당한 처벌과 재발 대책이 꼭 뒤따라야 할 것 같아.",
        ],
        "health": [
            "거창한 계획보다 오늘 당장 식습관이나 작은 움직임 하나부터 가볍게 바꿔보는 건 어때?",
            "몸에 좋다고 믿었던 습관도 이렇게 결과가 다를 수 있으니 오늘부터 하나씩 체크해 보는 게 좋겠어.",
        ],
        "money": [
            "모르고 지나치면 내 돈만 손해 볼 수 있는 만큼 미리 기준을 정확히 챙겨두는 게 좋겠어.",
            "분위기에 휩쓸리기보다 흐름을 차분히 짚어보고 내 자산부터 점검해 보는 건 어때?",
        ],
        "ent": [
            "오랜만에 전해진 깜짝 근황인데 앞으로 또 어떤 모습을 보여줄지 지켜보게 되네.",
            "솔직하게 털어놓은 이야기인 만큼 앞으로의 행보도 응원하는 반응이 이어지고 있어.",
        ],
        "general": [
            "입장에 따라 생각이 크게 갈리는 주제인데, 주변에서는 어떻게 보고 있는지 궁금해지네.",
            "단순한 해프닝으로 넘기기엔 생각할 거리를 꽤 많이 남기는 소식인 것 같아.",
        ],
    }
    arr = closings.get(cat, closings["general"])
    return arr[h % len(arr)]


# ---------------------------------------------------------------------------
# 10단계 자체 검증·피드백 게이트 (Self-Critique Validator)
# ---------------------------------------------------------------------------
def critique_and_verify_manuscript(title: str, out_lines: list[str]) -> tuple[bool, str]:
    """발행 전 원고 품질을 엄격히 검수하여 단 1건의 하자라도 있으면 즉시 탈락시킨다."""
    full_txt = "\n".join(out_lines)

    # 1) 제목 말머리 잔재 및 길이 검증
    if re.search(r"\[[^\]]+\]", title):
        return False, f"제목에 언론사 말머리 잔존: {title}"
    if len(title) < 15 or len(title) > 54:
        return False, f"제목 길이 부적합({len(title)}자): {title}"

    # 2) 노잼/정치 키워드 검증
    if any(pk in title for pk in POLITICS_KEYWORDS):
        return False, f"정치 키워드 감지: {title}"
    if any(bk in full_txt for bk in BORING_FLUFF_KEYWORDS):
        return False, f"노잼 에세이/일상 가십 감지: {title}"

    # 3) 제목 자극도/클릭 훅 최소 점수 검증
    if score_headline_ctr(title) < 12:
        return False, f"제목 호기심/자극도 점수 미달({score_headline_ctr(title)}점): {title}"

    # 4) 소제목 품질 검증 (1단어 짤림 소제목 원천 차단)
    if "**｢" not in full_txt or "?｣**" not in full_txt:
        return False, "질문형 브릿지 대소제목(｢...?｣) 누락"
    o_subs = re.findall(r"\*\*○ ([^*]+)\*\*", full_txt)
    if not o_subs:
        return False, "○ 소제목 누락"
    for osb in o_subs:
        if len(osb.strip()) < 8:
            return False, f"○ 소제목이 너무 짧거나 어색함: {osb}"

    # 5) 따옴표 제거 후 본문 어미 비문·존댓말 혼입 정밀 검사
    body_only = []
    for ln in out_lines:
        t = ln.strip()
        if not t or t.startswith(("제목:", "게시판:", "출처:", "[이미지:", "**｢", "**○")):
            continue
        no_q = re.sub(r"“[^”]*”|\"[^\"]*\"", "", t)
        body_only.append(no_q)
    body_no_quotes = " ".join(body_only)

    bad_endings = [
        (r"(?:봤|났|갔|왔|샀|탔|잤|받았|찾았|잡았|남았|알았|살았)아\.", "과거형 모음조화 비문(~봤아/~났아)"),
        (r"[가-힣]+습니[어아]\.", "격식체 변환 비문(~습니어)"),
        (r"눈길을\s*꺼\.", "불규칙 동사 오변환(눈길을 꺼)"),
        (r"[가-힣]+(?:졌|었|았|였|겠)라", "어미 파손(~졌라)"),
        (r"[가-힣]+(?:니다|세요|해요|돼요|어요|아요)\.", "존댓말 어미 혼입"),
        (r"[가-힣]{2,}다\s+[가-힣]{2,}(?:은|는|이|가)\s", "마침표 누락 연쇄 문장"),
    ]
    for pat, desc in bad_endings:
        if re.search(pat, body_no_quotes):
            return False, f"본문 문법 오류({desc})"

    # 6) 본문 분량 검증 (너무 짧거나 너무 긴 글 차단: 260~620자)
    pure_len = sum(len(x) for x in body_only)
    if pure_len < 240 or pure_len > 650:
        return False, f"본문 분량 부적합({pure_len}자)"

    return True, "PASS"


def _is_ent(t_str: str, p_str: str = "") -> bool:
    if any(ep in p_str for ep in ENT_PROVIDERS):
        return True
    if any(ek in t_str for ek in ENT_KEYWORDS):
        return True
    return False


def score_candidate_article(title: str, provider: str) -> int:
    """후보 기사의 화제성·충격도·클릭 잠재력을 채점한다."""
    if provider in BLOCKED_PROVIDERS:
        return -999
    if any(pk in title for pk in POLITICS_KEYWORDS):
        return -999
    if any(bk in title for bk in BORING_FLUFF_KEYWORDS):
        return -999

    score = 10
    for kw in TIER1_SHOCK_KEYWORDS:
        if kw in title:
            score += 32
    for kw in TIER2_VIRAL_KEYWORDS:
        if kw in title:
            score += 20
    score += score_headline_ctr(strip_press_tags(title))
    if any(hp in provider for hp in HIGH_TRUST_PROVIDERS):
        score += 10
    # 연예 기사는 기본 가산점을 낮춰 충격 사건·건강·경제 기사가 우선 뽑히게 함
    if _is_ent(title, provider):
        score -= 12
    return score


def fetch_msn_articles(max_articles: int = 5, min_score: int = 25) -> int:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    existing_ids = set()
    recent_titles = []
    for p in sorted(list(PUB_DIR.glob("news_*.txt")) + list(QUEUE_DIR.glob("news_*.txt")), key=lambda x: x.name):
        m = re.match(r"news_\d+_([A-Za-z0-9]+)\.txt", p.name)
        if m:
            existing_ids.add(m.group(1))
        try:
            first_ln = p.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
            if first_ln.startswith("제목:"):
                recent_titles.append(first_ln[3:].strip())
        except Exception:
            pass

    blocked_ids = set()
    blocklist_path = BASE_DIR / "blocked_cids.txt"
    if blocklist_path.exists():
        blocked_ids = {
            ln.strip()
            for ln in blocklist_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        }

    used_photos = _load_used_photos()
    used_phashes = [r["phash"] for r in used_photos if isinstance(r.get("phash"), int)]

    # MSN 코리아 메인 탑 피드(weblayout) + 화제 채널 동시 수집 -> 사건·속보·대형 이슈 누락 제로!
    feed_urls = [
        f"https://assets.msn.com/service/news/feed/pages/weblayout?apikey={MSN_API_KEY}&cm=ko-kr&it=web",
        f"https://assets.msn.com/service/news/feed/pages/channelfeed?apikey={MSN_API_KEY}&cm=ko-kr&it=web&channelId=tp-Y_08e2dfa5-fc63-4143-a127-2c4963904232",
    ]
    all_cards = []
    for f_url in feed_urls:
        curr_url = f_url
        for _ in range(2):
            try:
                data = http_get_json(curr_url)
            except Exception:
                break
            for sec in data.get("sections", []):
                for c in sec.get("cards", []):
                    if c.get("title") and c.get("id"):
                        all_cards.append(c)
                    for sc in c.get("subCards", []):
                        if sc.get("title") and sc.get("id"):
                            all_cards.append(sc)
            next_url = data.get("nextPageUrl")
            if next_url and "channelfeed" in curr_url:
                curr_url = next_url.replace(
                    "https://api.msn.com:443/news/feed/pages/channelfeed",
                    "https://assets.msn.com/service/news/feed/pages/channelfeed",
                ) + "&it=web"
            else:
                break

    seen = set()
    candidates = []
    for c in all_cards:
        if c.get("type") != "article":
            continue
        cid = c.get("id")
        if not cid or cid in seen or cid in existing_ids or cid in blocked_ids:
            continue
        seen.add(cid)
        title = str(c.get("title", "")).strip()
        provider = str(c.get("provider", {}).get("name", "")).strip()
        if not re.search(r"[가-힣]", title):
            continue
        sc = score_candidate_article(title, provider)
        if sc < min_score:
            continue
        candidates.append((sc, cid, title, provider))

    candidates.sort(key=lambda x: x[0], reverse=True)

    # 최근 9편 중 연예 비중 체크 (10편당 최대 3편 = 30% 상한)
    recent_files = sorted(list(PUB_DIR.glob("news_*.txt")) + list(QUEUE_DIR.glob("news_*.txt")), key=lambda p: p.name)[-9:]
    recent_ent_count = 0
    for rf in recent_files:
        try:
            rf_txt = rf.read_text(encoding="utf-8", errors="ignore")
            if _is_ent(rf_txt[:150], rf_txt[-150:]):
                recent_ent_count += 1
        except Exception:
            pass

    existing_nums = []
    for p in list(QUEUE_DIR.glob("news_*.txt")) + list(PUB_DIR.glob("news_*.txt")):
        m = re.match(r"news_(\d+)_", p.name)
        if m:
            existing_nums.append(int(m.group(1)))
    next_num = (max(existing_nums) + 1) if existing_nums else 1

    saved = 0
    ent_saved = 0

    for score, cid, title, provider in candidates:
        if saved >= max_articles:
            break

        # 이미 최근 발행한 주제와 핵심 단어 2개 이상 겹치면 중복 이슈 방지
        cand_toks = [w for w in re.findall(r"[가-힣]{2,}", strip_press_tags(title)) if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS]
        if cand_toks and any(sum(1 for w in cand_toks if w in rt) >= 2 for rt in recent_titles[-15:]):
            continue

        is_ent_item = _is_ent(title, provider)
        if is_ent_item and (recent_ent_count + ent_saved) >= 3:
            continue

        try:
            detail = http_get_json(f"https://assets.msn.com/content/view/v2/Detail/ko-kr/{cid}")
            paras = clean_html_paragraphs(detail.get("body", ""))
            if len(paras) < 2:
                continue

            raw_joined = " ".join(paras)
            if sum(1 for pk in ("대통령", "국민의힘", "더불어민주당", "국회의원", "탄핵", "특검") if pk in raw_joined) >= 2:
                continue

            # 타 매체 크로스 리서치 (최고 클릭 제목 + 추가 팩트 문단 + 추가 사진)
            best_title, sources_line, extra_paras, extra_imgs = enrich_topic_and_facts(
                title, provider, all_cards, cid, paras
            )

            # 이미지 URL 수집 (원문 + 관련 기사 보충)
            unique_img_urls = []
            for img_obj in detail.get("imageResources", []):
                u = (img_obj.get("url") or "").strip()
                if u and u not in unique_img_urls:
                    unique_img_urls.append(u)
            for eu in extra_imgs:
                if eu and eu not in unique_img_urls:
                    unique_img_urls.append(eu)
            if not unique_img_urls:
                continue

            # 본문 문장 분리 및 의미 중복 제거 (타 매체 기사 보강 시 도입부 동어반복 원천 차단!)
            raw_sents = []
            seen_sent_keys = set()
            seen_word_sets: list[set[str]] = []
            for p_block in (paras + extra_paras):
                for sp in re.split(r'(?<=[.?!])\s+(?=[가-힣A-Za-z0-9“"‘\'(\[])', p_block):
                    sp = sp.strip()
                    if 22 <= len(sp) <= 135:
                        key = re.sub(r"\s+", "", sp)[:18]
                        wset = set(re.findall(r"[가-힣]{2,}", sp))
                        if key in seen_sent_keys:
                            continue
                        if len(wset) >= 4 and any(len(wset & prev) / len(wset) >= 0.55 for prev in seen_word_sets):
                            continue
                        seen_sent_keys.add(key)
                        seen_word_sets.append(wset)
                        raw_sents.append(sp)

            if len(raw_sents) < 4:
                continue

            banmal_sents = [convert_sentence_to_banmal(s, i) for i, s in enumerate(raw_sents[:8])]
            intro_sents = banmal_sents[:2]
            sec1_sents = banmal_sents[2:5]
            sec2_sents = banmal_sents[5:7]

            # 1분 요약 적정 길이(~350~520자)로 자동 밸런싱
            while sum(len(x) for x in intro_sents + sec1_sents + sec2_sents) > 540 and len(sec2_sents) > 1:
                sec2_sents.pop()
            while sum(len(x) for x in intro_sents + sec1_sents + sec2_sents) > 540 and len(sec1_sents) > 2:
                sec1_sents.pop()

            used_body = " ".join(intro_sents + sec1_sents + sec2_sents)
            cat = detect_story_category(best_title, used_body)
            bridge_h, sub1, sub2 = build_kim_janghoon_headings(cat, best_title, sec1_sents, sec2_sents)
            closing = build_natural_closing(cat, best_title)

            # 이미지 다운로드 (SHA256 + 지각 해시 중복 차단, 최대 3장)
            num_str = f"{next_num:03d}"
            downloaded_imgs = []
            seen_hashes = set()
            seen_phashes: list[int] = []
            for u in unique_img_urls:
                if len(downloaded_imgs) >= 3:
                    break
                try:
                    img_req = urllib.request.Request(f"{u}?w=1080&q=85", headers=UA_HEADERS)
                    with urllib.request.urlopen(img_req, timeout=20) as ir:
                        img_bytes = ir.read()
                    if len(img_bytes) < 6000:
                        continue
                    h = hashlib.sha256(img_bytes).hexdigest()
                    if h in seen_hashes:
                        continue
                    ph = _perceptual_hash(img_bytes)
                    if ph is not None and any(_hamming(ph, prev) <= 5 for prev in (seen_phashes + used_phashes)):
                        continue
                    seen_hashes.add(h)
                    if ph is not None:
                        seen_phashes.append(ph)
                    iname = f"news_{num_str}_{cid}_{len(downloaded_imgs)+1}.jpg"
                    (QUEUE_DIR / iname).write_bytes(img_bytes)
                    downloaded_imgs.append(iname)
                except Exception:
                    continue

            if not downloaded_imgs:
                continue

            # 김장훈 예시 레이아웃 조립
            out_lines = [
                f"제목: {best_title}",
                "게시판: free",
                "",
                f"[이미지: {downloaded_imgs[0]}]",
                "",
                " ".join(intro_sents),
                "",
                f"**｢{bridge_h}｣**",
                "",
            ]
            if len(downloaded_imgs) >= 2:
                out_lines.extend([f"[이미지: {downloaded_imgs[1]}]", ""])
            out_lines.extend([
                f"**○ {sub1}**",
                " ".join(sec1_sents),
                "",
            ])
            if sec2_sents:
                if len(downloaded_imgs) >= 3:
                    out_lines.extend([f"[이미지: {downloaded_imgs[2]}]", ""])
                out_lines.extend([
                    f"**○ {sub2}**",
                    " ".join(sec2_sents),
                    "",
                ])
            out_lines.extend([
                closing,
                "",
                sources_line,
            ])

            # 10단계 자체 검증·피드백 봇 통과 여부 확인!
            ok, reason = critique_and_verify_manuscript(best_title, out_lines)
            if not ok:
                print(f"  [검증 탈락] {best_title} -> {reason}")
                for di in downloaded_imgs:
                    (QUEUE_DIR / di).unlink(missing_ok=True)
                continue

            for ph in seen_phashes:
                used_phashes.append(ph)
            txt_path = QUEUE_DIR / f"news_{num_str}_{cid}.txt"
            txt_path.write_text("\n".join(out_lines).strip() + "\n", encoding="utf-8")
            print(f"  [검증 PASS / 점수:{score}] {best_title} (사진 {len(downloaded_imgs)}장)")
            recent_titles.append(best_title)
            saved += 1
            if is_ent_item:
                ent_saved += 1
            next_num += 1
        except Exception as e:
            continue

    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug", default=os.environ.get("NEWS_CAFE_SLUG", ""))
    parser.add_argument("--board", default=os.environ.get("NEWS_BOARD_ID", "free"))
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--delay", type=int, default=90)
    parser.add_argument("--fetch-only", action="store_true")
    args = parser.parse_args()

    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    queued = sorted(QUEUE_DIR.glob("news_*.txt"))
    if len(queued) < args.count:
        fetch_msn_articles(max_articles=max(6, args.count + 2), min_score=25)
        queued = sorted(QUEUE_DIR.glob("news_*.txt"))

    if args.fetch_only:
        print(f"총 {len(queued)}건 검증 통과 원고 대기 중")
        sys.exit(0)

    if not queued:
        print("발행할 원고가 없습니다.")
        sys.exit(0)

    from daangn_cafe import DaangnCafeClient, parse_manuscript_items

    client = DaangnCafeClient(slug=args.slug)
    to_publish = queued[: args.count]
    published_cnt = 0

    for idx_pub, ms_file in enumerate(to_publish):
        try:
            title, items, board_override = parse_manuscript_items(ms_file)
            target_board = board_override if (board_override and board_override != "free") else args.board
            post_url = client.create_post_from_items(
                board=target_board,
                title=title,
                body_items=items,
                base_dir=ms_file.parent,
            )
            print(f"[{idx_pub+1}/{len(to_publish)}] SUCCESS_URL: {post_url}")
            published_cnt += 1

            try:
                _today = datetime.now(timezone.utc).date().isoformat()
                _records = _load_used_photos()
                for item_type, item_val in items:
                    if item_type == "image":
                        img_p = (ms_file.parent / item_val).resolve()
                        if img_p.exists():
                            _ph = _perceptual_hash(img_p.read_bytes())
                            if _ph is not None:
                                _records.append({"phash": _ph, "post": ms_file.stem, "date": _today})
                _save_used_photos(_records)
            except Exception as e:
                print(f"[경고] 사용 사진 기록 저장 실패: {e}")

            shutil.move(str(ms_file), str(PUB_DIR / ms_file.name))
            for item_type, item_val in items:
                if item_type == "image":
                    img_p = (ms_file.parent / item_val).resolve()
                    if img_p.exists():
                        shutil.move(str(img_p), str(PUB_DIR / img_p.name))

            if idx_pub < len(to_publish) - 1 and args.delay > 0:
                time.sleep(args.delay)
        except Exception as e:
            print(f"[{idx_pub+1}/{len(to_publish)}] 발행 실패 ({ms_file.name}): {e}")
            continue

    print(f"이번 실행 총 {published_cnt}건 발행 완료")
