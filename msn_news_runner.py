#!/usr/bin/env python3
"""
MSN 코리아 실시간 고클릭 뉴스 수집·요약 및 당근 카페 자동 발행 봇 (어머니 계정용)
- 정치 기사 완벽 배제
- MSN 홈페이지에서 클릭률 폭발하는 주제(건강/다이어트, 충격 사건·사고, 연예인 고백·근황, 밀리터리·해외토픽, 상속·생활정보) 자동 선별
- 고화질 대표 사진 다운로드 + 서사체 반말 요약 + 당근 카페 자동 업로드

글 형식 (2026-11-22 김장훈 스타일, 사용자 확정):
- 반말 (해요체 '요' 금지), 서사 도입, 소제목 **볼드** '｢...｣',
  문단 2~4문장씩 묶기, 본문 짧게 (~350자, ~7문장), 사진 맨 위 + 2장,
  마무리 가벼운 질문 한 줄, 출처 맨 끝 간단히, '핵심 요약' 불릿 금지
- 다중출처: Google News RSS로 타 매체 제목·출처 수집, 클릭 점수 최고 제목 사용
- 장르별 제목 후킹: 건강='이렇게 ~하면'+구체적 리스크, 돈=구체적 숫자,
  인물/교육=인물+행동+결과
"""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
QUEUE_DIR = BASE_DIR / "manuscripts" / "queue"
PUB_DIR = BASE_DIR / "manuscripts" / "published"
MSN_API_KEY = "0QfOX3Vn51YCzitbLaRkTTBadtWpgTN8NZLW0C1SEM"

POLITICS_KEYWORDS = [
    "대통령", "이재명", "윤석열", "한동훈", "조국", "오세훈", "김민석", "장동혁",
    "국민의힘", "민주당", "더불어민주당", "조국혁신당", "개혁신당", "여당", "야당",
    "국회", "의원", "특검", "탄핵", "총선", "대선", "지방선거", "지지율", "정권",
    "청문회", "김건희", "명태균", "공천", "원내대표", "당대표", "정치"
]

HIGH_CLICK_KEYWORDS = [
    "감량", "살 빼", "다이어트", "위고비", "마운자로", "비만", "단백질", "식습관",
    "당뇨", "암", "내시경", "응급실", "혼수", "수명", "음식", "의사", "병원", "치매",
    "단독", "충격", "논란", "살해", "경찰", "체불", "피소", "절도", "구속", "추락", "사망",
    "고백", "사이비", "이단", "재혼", "이혼", "별거", "결혼", "근황", "재산", "수익",
    "신무기", "미사일", "전차", "K2", "미군", "군사", "지하",
    "상속", "통장", "빚", "배당금", "세입자", "칠순", "동창회", "장례"
]

HIGH_CLICK_PROVIDERS = [
    "헬스조선", "뷰어스", "논현일보", "스포츠조선", "중앙일보", "JTBC", "동아일보",
    "아시아경제", "톱스타뉴스", "MHN스포츠", "TV리포트", "SBS 뉴스", "뉴스1", "문화일보"
]

RSS_BASE = "https://news.google.com/rss/search"
RSS_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0"}
RSS_STOPWORDS = {
    "뉴스", "속보", "단독", "오늘", "최근", "관련", "기자", "사진", "영상",
    "이슈", "화제", "논란", "충격", "공개", "밝혀", "전해", "주목",
}
# 제목·본문 불일치 방지용 일반어 — 인물·주제어가 아니라 어떤 기사에도
# 붙는 말이라, 공유 토큰으로 세면 다른 사람 기사가 같은 주제로 둔갑한다.
# 실례: 미노 몬타 본문에 '송해 별세' 제목이 붙음 (2026-11-24 19:52 KST
# 발행, postId 31196885, 원고 news_029_AA2i1sti.txt). '별세·사망·가족사·
# 상속·자녀' 같은 일반어 2개만 공유해도 min_req를 통과하고, '향년 95세'의
# 숫자 가산점(+15)이 원문 제목을 이겼다.
TITLE_GENERIC_TOKENS = {
    "별세", "사망", "향년", "상속", "가족", "가족사", "재조명", "자녀",
    "장남", "장녀", "유족", "고인", "부고", "추모", "애도",
    "사건", "사고", "논란", "이슈", "화제", "공개", "밝혀", "전해",
    "결과", "이유", "지금", "현재",
}
# 클릭 점수: 구체적 숫자·결과 + 궁금증 후킹 + '?' — 말줄임표로 잘린 제목 감점
TITLE_SIGNALS = [
    (r"\d+\s*(kg|㎏|살|세|억|만\s*원|%)", 15),
    (r"→|->", 10),
    (r"딱\s*\S+\s*만|이것|이\s*한\s*가지|두\s*가지", 8),
    (r"\?", 6),
    (r"처음|최초|역대|무려|파격", 5),
    (r"…|\.\.\.", -4),
]


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def _perceptual_hash(img_bytes: bytes) -> int | None:
    """평균 해시(aHash): 이미지를 8x8 그레이스케일로 줄여 64비트 해시를 만든다.
    2026-11-26 중복 사진 버그 수정 — SHA256은 바이트가 같아야 잡히는데, MSN은
    같은 사진을 서로 다른 entity ID(URL)로, 조금씩 다르게 인코딩해서 준다.
    그래서 SHA256으로는 못 잡고, 눈으로 봐야 같은 사진인 걸 알 수 있다.
    aHash는 크기·압축이 달라도 같은 사진이면 같은 해시가 나온다.
    Pillow가 없으면 None을 돌려주고 SHA256만으로 검사한다."""
    try:
        from PIL import Image
        import io
    except ImportError:
        return None
    try:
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
    """두 해시의 해밍 거리 — 다른 비트 수. 0이면 같은 사진."""
    return bin(a ^ b).count("1")


USED_PHOTOS_PATH = BASE_DIR / "manuscripts" / "used_photos.json"


def _load_used_photos() -> list[dict]:
    """이전에 발행한 글의 사진 기록을 읽는다. 없으면 빈 목록.
    2026-11-27 패치: 글 간 사진 재사용 방지 — 션 글 3번째 사진이 전날
    윤은혜 글 사진과 똑같은 파일이었던 문제 (postId 31311736, 2026-11-26).
    글 안 중복은 지각 해시로 막히지만, 이전 글에 쓴 사진은 기억하지 못했다."""
    try:
        if USED_PHOTOS_PATH.exists():
            data = json.loads(USED_PHOTOS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def _save_used_photos(records: list[dict]) -> None:
    """사진 기록 저장 — 최근 30일치만 유지, 최대 60건(20편 x 3장)."""
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    records = [r for r in records if r.get("date", "") >= cutoff]
    records = records[-60:]
    USED_PHOTOS_PATH.parent.mkdir(parents=True, exist_ok=True)
    USED_PHOTOS_PATH.write_text(
        json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8"
    )


def clean_html_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    t = re.sub(r'<p class="caption">.*?</p>', "", raw_html, flags=re.DOTALL)
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.DOTALL)
    t = re.sub(r"</p>|<br\s*/?>", "\n", t, flags=re.IGNORECASE)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t)


# ---------------------------------------------------------------------------
# 다중출처 (Google News RSS — 제목·출처만, 본문 fetch는 구글 중간 페이지라 불가)
# ---------------------------------------------------------------------------
def extract_search_query(msn_title: str) -> str:
    t = re.sub(r"\[[^\]]+\]", "", msn_title)
    t = re.sub(r"[“”‘’\"']", "", t)
    tokens = re.findall(r"[가-힣]{2,}|[A-Za-z]+-?\d+|[A-Za-z]{2,}", t)
    kept = [w for w in tokens if w not in RSS_STOPWORDS]
    return " ".join(kept[:4]).strip()


def search_google_news_rss(query: str, max_results: int = 8) -> list[dict]:
    if not query:
        return []
    url = RSS_BASE + "?q=" + urllib.parse.quote(query) + "&hl=ko&gl=KR&ceid=KR:ko"
    req = urllib.request.Request(url, headers=RSS_UA)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
    except Exception:
        return []
    try:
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
        link = (item.findtext("link") or "").strip()
        if title and link:
            out.append({"title": title, "link": link, "source": source})
    return out


def pick_best_title(candidates: list[dict], msn_title: str = "", body_text: str = "") -> str | None:
    """모든 매체 제목 중 클릭 점수가 가장 높은 원본 헤드라인 1개.
    원문 제목과 핵심 토큰(인물·주제어)을 하나도 공유하지 않는 제목은 제외 —
    관련은 있지만 주제가 다른 기사(예: 이시원 기사에 6월 모평 제목)가
    뽑히는 것을 막는다. 공유 토큰이 많을수록 가산점 (+15/개) — 원문 제목
    자체가 토큰을 전부 공유하므로, 관련성 낮은 제목이 클릭 점수만으로
    이기는 일을 막는다."""
    # 원문 제목의 핵심 토큰 (2글자 이상 한글 단어, 불용어 제외)
    key_tokens = set()
    if msn_title:
        key_tokens = {
            w for w in re.findall(r"[가-힣]{2,}", msn_title)
            if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS
        }
    best, best_score = None, -10**9
    for c in candidates:
        title = (c.get("title") or "").strip()
        if not title or len(title) < 10 or len(title) > 60:
            continue
        # 본문 대조: 후보 제목의 고유 토큰(일반어 제외)이 본문에 하나도
        # 안 나오면 다른 사람/다른 사건 기사 제목이다. 원문 제목은 예외.
        # 고유 토큰이 하나도 없는 제목(예: '이렇게 먹으면 큰일 난다')은
        # 대조할 게 없어 그대로 둔다. 본문에 안 맞는 제목은 탈락하고,
        # 전부 탈락하면 None을 돌려줘 원문 제목으로 폴백한다.
        if body_text and title != msn_title:
            distinct = [w for w in re.findall(r"[가-힣]{2,}", title)
                        if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS]
            if distinct and not any(w in body_text for w in distinct):
                continue
        # 관련성: 원문 핵심 토큰을 공유해야 같은 주제 기사로 인정
        shared = 0
        if key_tokens and title != msn_title:
            shared = sum(1 for tok in key_tokens if tok in title)
            min_req = 2 if len(key_tokens) >= 3 else 1
            if shared < min_req:
                continue
        elif key_tokens and title == msn_title:
            shared = min(len(key_tokens), 2)
        # 관련성 가산점은 최대 +20으로 상한을 두어, 타 매체(헬스조선·매일경제 등)의
        # 클릭률 높은 제목("딱 두 가지만" 등)이 공정하게 원문 제목을 이길 수 있게 함
        score = min(shared, 2) * 10
        for pattern, pts in TITLE_SIGNALS:
            if re.search(pattern, title):
                score += pts
        # 따옴표 인용 훅("...", '...') + 구체적 숫자 조합에 가산점
        if re.search(r"[“\"‘'].{3,20}[”\"’']", title):
            score += 12
        if title.endswith(("…", "...")) and len(title) < 20:
            score -= 8
        if score > best_score:
            best, best_score = title, score
    return best


def enrich_topic(msn_title: str, msn_provider: str, max_sources: int = 8, body_text: str = ""):
    """다중출처 종합 — (최고 클릭 제목 or None, 출처 한 줄 or None).
    RSS 실패·타 매체 0건이면 (None, None) → 기존 단일 출처 흐름 그대로."""
    query = extract_search_query(msn_title)
    results = search_google_news_rss(query, max_results=max_sources + 2)
    others = [r for r in results if r["source"] and r["source"] != msn_provider]
    if len(others) < 1:
        return None, None
    used_sources = [msn_provider] + [r["source"] for r in others[:max_sources - 1]]
    used_sources = list(dict.fromkeys(used_sources))
    all_titles = [{"title": msn_title}] + others
    best_title = pick_best_title(all_titles, msn_title=msn_title, body_text=body_text)
    sources_line = "출처: " + "·".join(used_sources) + " (MSN 뉴스)"
    return best_title, sources_line


# ---------------------------------------------------------------------------
# 반말 변환 (뉴스체 → 서사 반말). 해요체 '요' 금지.
# ---------------------------------------------------------------------------
def _has_batchim(ch: str) -> bool:
    """한글 음절에 받침(종성)이 있는지."""
    code = ord(ch) - 0xAC00
    return 0 <= code <= 11171 and (code % 28) != 0


def _syllable_parts(ch: str):
    """한글 음절을 (초성idx, 중성idx, 종성idx)로 분해. 한글이 아니면 None.
    중성: 0=ㅏ 6=ㅗ 13=ㅘ 14=ㅙ 20=ㅣ 5=ㅕ. 종성: 0=없음 4=ㄴ 17=ㅂ."""
    code = ord(ch) - 0xAC00
    if not (0 <= code <= 11171):
        return None
    return (code // 588, (code // 28) % 21, code % 28)


def _compose(cho: int, jung: int, jong: int) -> str:
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def _banmal_ending(stem: str) -> str:
    """마지막 음절 모음에 따라 아/어 선택 (ㅏ=0·ㅗ=8·ㅘ=9·ㅙ=10 → 아, 그 외 → 어)."""
    for ch in reversed(stem):
        parts = _syllable_parts(ch)
        if parts:
            return "아" if parts[1] in (0, 8, 9, 10) else "어"
    return "어"


def _stem_plus_ending(stem: str) -> str:
    """어간 + 반말 어미. ㅡ(중성 18)로 끝나는 어간은 ㅓ(중성 4)로 축약 (크+어→커)."""
    parts = _syllable_parts(stem[-1])
    if parts and parts[1] == 18:
        return stem[:-1] + _compose(parts[0], 4, parts[2])
    return stem + _banmal_ending(stem)


def _ida_to_banmal(m):
    """'이다.' → 받침 있으면 '이야.', 없으면 '야.' (인물이다→인물이야, 의사다→의사야)."""
    stem = m.group(1)
    return stem + ("이야." if _has_batchim(stem[-1]) else "야.")


def to_banmal(sentences: list[str]) -> list[str]:
    out = []
    for text in sentences:
        s = text.strip()
        # 인용·전달 동사는 '~대' (밝혔대·말했대·전했대)
        s = re.sub(r"밝혔다\.", "밝혔대.", s)
        s = re.sub(r"말했다\.", "말했대.", s)
        s = re.sub(r"전했다\.", "전했대.", s)
        s = re.sub(r"설명했다\.", "설명했대.", s)
        s = re.sub(r"강조했다\.", "강조했대.", s)
        s = re.sub(r"덧붙였다\.", "덧붙였대.", s)
        s = re.sub(r"전해졌다\.", "전해졌어.", s)
        s = re.sub(r"알려졌다\.", "알려졌어.", s)
        s = re.sub(r"드러났다\.", "드러났어.", s)
        s = re.sub(r"나타났다\.", "나타났어.", s)
        s = re.sub(r"보였다\.", "보였어.", s)
        # 과거형: 했다→했어, 됐다→됐어, 였다→였어, 졌다→졌어, 었다→었어, 았다→았어
        s = re.sub(r"했다\.", "했어.", s)
        s = re.sub(r"됐다\.", "됐어.", s)
        s = re.sub(r"였다\.", "였어.", s)
        s = re.sub(r"졌다\.", "졌어.", s)
        s = re.sub(r"겠다\.", "겠어.", s)
        s = re.sub(r"었다\.", "었어.", s)
        s = re.sub(r"았다\.", "았어.", s)
        # 현재형: 하다→해 (필요하다→필요해, 중요하다→중요해) — 일반 '다.' 규칙보다 먼저
        s = re.sub(r"하다\.", "해.", s)
        # 현재형: 이다→야/이야 (받침 여부에 따라)
        s = re.sub(r"([가-힣]+)이다\.", _ida_to_banmal, s)
        s = re.sub(r"있다\.", "있어.", s)
        s = re.sub(r"없다\.", "없어.", s)
        s = re.sub(r"한다\.", "해.", s)
        s = re.sub(r"된다\.", "돼.", s)
        s = re.sub(r"간다\.", "가.", s)
        s = re.sub(r"온다\.", "와.", s)
        # 명사+이다 축약형 ('상태다'='상태이다' → '상태야', '문제다'→'문제야')
        s = re.sub(r"상태다\.", "상태야.", s)
        s = re.sub(r"문제다\.", "문제야.", s)
        s = re.sub(r"때다\.", "때야.", s)
        # 격식체 '-습니다/-ㅂ니다' → 반말 (있습니다→있어, 드러납니다→드러나,
        # 알아차립니다→알아차려). 일반 '다.' 규칙보다 먼저 처리해야
        # '있습니+다'로 잘못 쪼개지는 것을 막는다.
        def _seumnida_to_banmal(m):
            stem = m.group(1)
            return _stem_plus_ending(stem) + "."
        s = re.sub(r"([가-힣]+)습니다\.", _seumnida_to_banmal, s)

        def _change_vowel_to_yeo(syllable: str) -> str:
            """음절의 모음을 ㅣ(중성 20)→ㅕ(중성 6)로 바꾼다 (다니→다녀, 알아차리→알아차려)."""
            parts = _syllable_parts(syllable)
            if parts and parts[1] == 20:  # 중성 ㅣ
                return _compose(parts[0], 6, parts[2])  # 중성 ㅕ
            return syllable

        def _bnida_surface_to_banmal(m):
            """'-ㅂ니다' 표면형 (달라집니다·드러납니다·아닙니다·갑니다) → 반말.
            어간 끝 음절의 받침 ㅂ(종성 17)을 떼어 원형 어간을 복원한 뒤 변환한다.
            받침 ㅂ이 아니면 원문을 그대로 돌려줘 일반 규칙이 처리하게 한다."""
            stem = m.group(1)  # 예: '달라집' (달라집니다), '아닙' (아닙니다)
            parts = _syllable_parts(stem[-1])
            if not parts or parts[2] != 17:  # 종성 ㅂ이 아님
                return m.group(0)
            base = stem[:-1] + _compose(parts[0], parts[1], 0)
            if base.endswith("하"):
                return base[:-1] + "해."
            if base.endswith("오"):
                return base[:-1] + "와."
            if base.endswith("보"):
                return base[:-1] + "봐."
            if base.endswith("주"):
                return base[:-1] + "줘."
            if base in ("아니", "이"):
                # 아니다·이다 계열 → '야' (아니야, 이야)
                return base + "야."
            if base.endswith(("나", "가", "와", "봐", "줘")):
                return base + "."
            last_parts = _syllable_parts(base[-1])
            if last_parts and last_parts[1] == 20:  # 중성 ㅣ → ㅕ로 축약
                return base[:-1] + _change_vowel_to_yeo(base[-1]) + "."
            return _stem_plus_ending(base) + "."
        s = re.sub(r"([가-힣]+)니다\.", _bnida_surface_to_banmal, s)
        s = re.sub(r"본다\.", "봐.", s)
        s = re.sub(r"준다\.", "줘.", s)
        s = re.sub(r"선다\.", "서.", s)
        s = re.sub(r"잔다\.", "자.", s)
        # 일반 'V-는다.' → 'V-아/어.' (먹는다→먹어, 떨어진다→떨어져)
        # '지'로 끝나는 어간은 '져'로 축약 (떨어지+어→떨어져)
        def _neunda_to_banmal(m):
            stem = m.group(1)
            if stem.endswith("지"):
                return stem[:-1] + "져."
            return _stem_plus_ending(stem) + "."
        s = re.sub(r"([가-힣]+)는다\.", _neunda_to_banmal, s)
        # 문장 중간 'V-다,' 도 같은 규칙으로 (준다,→줘, / 간다,→가, / 떨어진다,→떨어져,)
        s = re.sub(r"준다,", "줘,", s)
        s = re.sub(r"간다,", "가,", s)
        s = re.sub(r"온다,", "와,", s)
        s = re.sub(r"한다,", "해,", s)
        s = re.sub(r"된다,", "돼,", s)
        s = re.sub(r"떨어진다,", "떨어져,", s)
        s = re.sub(r"본다,", "봐,", s)
        # ㄹ-불규칙 동사 현재형 (산다→살아, 안다→알아, 만든다→만들어)
        s = re.sub(r"산다\.", "살아.", s)
        s = re.sub(r"안다\.", "알아.", s)
        s = re.sub(r"논다\.", "놀아.", s)
        s = re.sub(r"운다\.", "울어.", s)
        s = re.sub(r"판다\.", "팔아.", s)
        s = re.sub(r"만든다\.", "만들어.", s)
        s = re.sub(r"든다\.", "들어.", s)
        # 일반 'V-다.' → 'V-아/어.' (모음 조화)
        # 모음 어간 현재형 'ㄴ다' 잔재: 어간 끝 음절이 종성 ㄴ이면 받침을 떼고
        # 원형 어간으로 복원한 뒤 변환 (마신→마시→마셔, 쓴→쓰→써, 간→가)
        def _da_to_banmal(m):
            stem = m.group(1)
            parts = _syllable_parts(stem[-1])
            if parts and parts[2] == 20:  # 종성 ㅆ (과거형: 봤다→봤어, 났다→났어, 갔다→갔어)
                return stem + "어."
            if parts and parts[2] == 4:  # 종성 ㄴ (현재형 표지)
                base = stem[:-1] + _compose(parts[0], parts[1], 0)
                if base.endswith(("나", "가", "와", "봐", "줘")):
                    return base + "."
                last_parts = _syllable_parts(base[-1])
                if last_parts and last_parts[1] == 20:  # ㅣ → ㅕ
                    return base[:-1] + _change_vowel_to_yeo(base[-1]) + "."
                if last_parts and last_parts[1] == 18:  # ㅡ → ㅓ
                    return base[:-1] + _compose(last_parts[0], 4, last_parts[2]) + "."
                return _stem_plus_ending(base) + "."
            return _stem_plus_ending(stem) + "."
        s = re.sub(r"([가-힣]+)다\.", _da_to_banmal, s)
        # 문장 중간 'V-다,' → 'V-아/어,' 도 동일 처리 (과거형 ㅆ받침은 무조건 '어,')
        def _da_comma_to_banmal(m):
            stem = m.group(1)
            parts = _syllable_parts(stem[-1])
            if parts and parts[2] == 20:
                return stem + "어,"
            return _stem_plus_ending(stem) + ","
        s = re.sub(r"([가-힣]+)다,", _da_comma_to_banmal, s)
        out.append(s)
    return out


def fetch_msn_articles(max_articles: int = 5, min_score: int = 0) -> int:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    existing_ids = set()
    for p in list(QUEUE_DIR.glob("news_*.txt")) + list(PUB_DIR.glob("news_*.txt")):
        m = re.match(r"news_\d+_([A-Za-z0-9]+)\.txt", p.name)
        if m:
            existing_ids.add(m.group(1))

    # 차단 목록 (2026-11-22): 대기열 원고를 지우면 파일이 사라져 중복 검사에서도
    # 빠져 다시 수집됨 (이진우 기사 AA2hUj2x가 세 번 재유입). 삭제한 cid는
    # blocked_cids.txt에 남겨 두어 대기열·발행 폴더와 무관하게 영구 차단한다.
    # 원고 삭제 시 그 cid를 같은 커밋으로 이 파일에 추가할 것.
    blocked_ids = set()
    blocklist_path = BASE_DIR / "blocked_cids.txt"
    if blocklist_path.exists():
        blocked_ids = {
            ln.strip()
            for ln in blocklist_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        }

    # 글 간 사진 재사용 방지 (2026-11-27 패치): 이전 발행 글에 쓴 사진의
    # 지각 해시를 읽어 둔다. 이 목록은 이번 수집 중 새로 받은 사진도
    # 더해져서 같은 수집 회차 안에서도 재사용을 막는다.
    used_photos = _load_used_photos()
    used_phashes = [r["phash"] for r in used_photos if isinstance(r.get("phash"), int)]

    # 화제의 뉴스 토픽 채널에서만 가져오기 (사용자 지시 2026-11-22)
    feed_url = f"https://assets.msn.com/service/news/feed/pages/channelfeed?apikey={MSN_API_KEY}&cm=ko-kr&it=web&channelId=tp-Y_08e2dfa5-fc63-4143-a127-2c4963904232"
    all_cards = []
    curr_url = feed_url

    for _ in range(4):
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
        if next_url:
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
        if any(pk in title for pk in POLITICS_KEYWORDS):
            continue

        score = 10
        for hk in HIGH_CLICK_KEYWORDS:
            if hk in title:
                score += 15
        for hp in HIGH_CLICK_PROVIDERS:
            if hp in provider:
                score += 10
        if any(ch in title for ch in ("...", "…", "?")):
            score += 8
        candidates.append((score, cid, title, provider))

    candidates.sort(key=lambda x: x[0], reverse=True)
    next_num = len(list(QUEUE_DIR.glob("news_*.txt"))) + len(list(PUB_DIR.glob("news_*.txt"))) + 1
    saved = 0

    # 연예 기사 비중 제한: 최근 10편 기준 최대 3편(30%)까지만 허용
    ENT_PROVIDERS = (
        "톱스타뉴스", "엑스포츠뉴스", "OSEN", "마이데일리", "스포츠조선",
        "티브이데일리", "뉴스엔", "스타뉴스", "헤럴드POP", "텐아시아",
        "MHN", "일간스포츠", "조이뉴스24", "TV리포트", "스포츠동아", "MK스포츠",
    )
    ENT_KEYWORDS = (
        "배우", "가수", "아이돌", "예능", "드라마", "열애", "컴백", "데뷔",
        "소속사", "개그맨", "개그우먼", "유튜버", "방송인", "아나운서",
        "트로트", "걸그룹", "보이그룹", "영화", "시청률", "화보", "팬미팅",
        "결혼", "이혼", "근황", "미모", "몸매", "임신", "출산",
    )

    def _is_ent(t_str: str, p_str: str = "") -> bool:
        if any(ep in p_str for ep in ENT_PROVIDERS):
            return True
        if any(ek in t_str for ek in ENT_KEYWORDS):
            return True
        return False

    recent_files = sorted(
        list(PUB_DIR.glob("news_*.txt")) + list(QUEUE_DIR.glob("news_*.txt")),
        key=lambda p: p.name,
    )[-9:]
    recent_ent_count = 0
    for rf in recent_files:
        try:
            rf_txt = rf.read_text(encoding="utf-8", errors="ignore")
            if _is_ent(rf_txt[:200], rf_txt[-200:]):
                recent_ent_count += 1
        except Exception:
            pass
    ent_saved = 0

    for score, cid, title, provider in candidates:
        if saved >= max_articles:
            break
        if score < min_score:
            continue
        is_ent_item = _is_ent(title, provider)
        if is_ent_item and (recent_ent_count + ent_saved) >= 3:
            continue
        try:
            detail = http_get_json(f"https://assets.msn.com/content/view/v2/Detail/ko-kr/{cid}")
            body_html = detail.get("body", "")
            imgs = detail.get("imageResources", [])
            unique_img_urls = []
            for img_obj in imgs:
                u = (img_obj.get("url") or "").strip()
                if u and u not in unique_img_urls:
                    unique_img_urls.append(u)
            if not body_html or len(unique_img_urls) < 1:
                continue

            # 사진이 3장 미만이면, 같은 피드의 관련 기사에서 키워드가 겹치는 추가 사진 자동 보충
            if len(unique_img_urls) < 3:
                title_tokens = [w for w in re.findall(r"[가-힣]{2,}", title) if w not in ("뉴스", "속보", "단독", "오늘", "최근", "관련", "기자")]
                if title_tokens:
                    for _, other_cid, other_title, _ in candidates:
                        if len(unique_img_urls) >= 3:
                            break
                        if other_cid == cid:
                            continue
                        overlap = sum(1 for tk in title_tokens if tk in other_title)
                        if overlap >= 2 or (len(title_tokens) == 1 and overlap == 1):
                            try:
                                od = http_get_json(f"https://assets.msn.com/content/view/v2/Detail/ko-kr/{other_cid}")
                                for oimg in od.get("imageResources", []):
                                    ou = (oimg.get("url") or "").strip()
                                    if ou and ou not in unique_img_urls:
                                        unique_img_urls.append(ou)
                                        if len(unique_img_urls) >= 3:
                                            break
                            except Exception:
                                continue

            raw_text = clean_html_text(body_html)
            pol_hits = sum(1 for pk in ("대통령", "국민의힘", "더불어민주당", "국회의원", "탄핵", "특검") if pk in raw_text)
            if pol_hits >= 2:
                continue

            lines = []
            for ln in raw_text.splitlines():
                ln = ln.strip()
                if len(ln) < 20:
                    continue
                if re.search(r"무단\s*전재|재배포\s*금지|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|^\[.*기자\]|^사진\s*=", ln):
                    continue
                # 관련 기사 추천 섹션 제거 ('당신을 위한 추천' 이후, '▶'로 시작하는 줄)
                if "당신을 위한 추천" in ln:
                    break
                if ln.startswith("▶") or "▶" in ln[:3]:
                    continue
                lines.append(ln)

            if len(lines) < 3:
                continue

            num_str = f"{next_num:03d}"
            txt_name = f"news_{num_str}_{cid}.txt"
            txt_path = QUEUE_DIR / txt_name

            # 기사 내 이미지 + 관련 기사 보충 이미지 최대 3장까지 다운로드.
            # 중복 차단 2단: ① SHA256(바이트 완전 동일) ② 지각 해시(눈으로 같은 사진).
            # SHA256만으론 부족하다 — MSN이 같은 사진을 서로 다른 URL로,
            # 조금씩 다르게 인코딩해서 주기 때문이다 (2026-11-26 서경석·유연석·이승환 글에서
            # 1·2번 이미지가 같은 사진인 채로 발행됨). 지각 해시는 해밍 거리 ≤5면 중복으로 본다.
            import hashlib
            downloaded_imgs = []
            seen_hashes = set()
            seen_phashes: list[int] = []
            for u in unique_img_urls:
                if len(downloaded_imgs) >= 3:
                    break
                try:
                    img_req = urllib.request.Request(
                        f"{u}?w=1080&q=85",
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    with urllib.request.urlopen(img_req, timeout=20) as ir:
                        img_bytes = ir.read()
                    if len(img_bytes) < 5000:
                        continue
                    h = hashlib.sha256(img_bytes).hexdigest()
                    if h in seen_hashes:
                        continue
                    ph = _perceptual_hash(img_bytes)
                    if ph is not None and any(_hamming(ph, prev) <= 5 for prev in seen_phashes):
                        print(f"  [중복 사진 제외] {u.split('/')[-1]} (지각 해시 거리 ≤5)")
                        continue
                    if ph is not None and any(_hamming(ph, prev) <= 5 for prev in used_phashes):
                        print(f"  [이전 글 사진 제외] {u.split('/')[-1]} (지각 해시 거리 ≤5)")
                        continue
                    seen_hashes.add(h)
                    if ph is not None:
                        seen_phashes.append(ph)
                        used_phashes.append(ph)
                    iname = f"news_{num_str}_{cid}_{len(downloaded_imgs)+1}.jpg"
                    (QUEUE_DIR / iname).write_bytes(img_bytes)
                    downloaded_imgs.append(iname)
                except Exception:
                    continue

            if not downloaded_imgs:
                continue

            def extract_sents(blocks: list[str]) -> list[str]:
                res = []
                for b in blocks:
                    for p in re.split(r"(?<=[.?!])\s+", b.strip()):
                        p = p.strip()
                        if len(p) >= 12:
                            res.append(p)
                return to_banmal(res)

            def detect_genre(title_text: str, body_text: str) -> str:
                """장르 판정 — 제목 우선, 제목에 단서가 없으면 본문으로.
                '돈'은 본문에 자주 등장하므로 연예·건강보다 뒤에 둔다.
                '독립운동' 같은 사회 운동은 건강 '운동'이 아님 — 판정 전에 지운다.
                '정형돈' 같은 이름 속 '돈', 장소로만 나온 '아파트'는 돈 장르가 아니다."""
                MOVEMENTS = r"독립운동|민주화운동|노동운동|시민운동|학생운동|여성운동|환경운동|사회운동|민족운동|인권운동"
                title_text = re.sub(MOVEMENTS, " ", title_text)
                body_text = re.sub(MOVEMENTS, " ", body_text)
                GENRES = [
                    ("ent", r"결혼|이혼|열애|배우|가수|방송|연예|근황"),
                    ("health", r"건강|혈당|다이어트|음식(?!점)|운동|암(?![살시장기호시울흑초])|병원|의사|수면|비만|라면"),
                    ("phone", r"스마트폰|폰|게임|공부|수능|성적|학교|학생"),
                    ("money", r"월급|연봉|(?<![가-힣])돈|통장|빚|상속|부동산|주식|물가|지원금|세금|금리|재산|연금|생활비|매매|전세|월세|분양|시세|억(?!울)"),
                    ("accident", r"사고|사건|경찰|수사|폭로|논란|피해|사기|숨진|숨졌|숨져|숨지|사망|살해|살인|피격|추락|참사"),
                ]
                for name, pat in GENRES:
                    if re.search(pat, title_text):
                        return name
                for name, pat in GENRES:
                    if re.search(pat, body_text):
                        return name
                return "general"

            # --- 본문에서 주제어 추출 (소제목·마무리에 본문 내용을 반영) ---
            # 2026-11-23 사용자 지적: 고정 소제목('그래서 뭐가 달라졌을까')과
            # 고정 마무리('한 번쯤 생각해보는 건 어때?')가 모든 글에 반복돼 부자연스러움.
            # 소제목·마무리는 본문을 읽고(가장 자주 나오는 내용어) 그 글에 맞게 만든다.
            TOPIC_STOPWORDS = {
                "이번", "당시", "오늘", "현재", "최근", "지난", "다음", "이날", "당일",
                "올해", "작년", "내년", "사람", "사람들", "것", "수", "경우", "문제",
                "상황", "결과", "이유", "방법", "내용", "이야기", "소식", "기사", "보도",
                "발표", "주장", "설명", "분석", "조사", "연구", "설문", "통계", "자료",
                "현장", "관계자", "전문가", "당국", "이후", "이전", "처음", "마지막",
                "전체", "부분", "모두", "각각", "또한", "하지만", "그리고", "그런데",
                "그래서", "이것", "그것", "저것", "무엇", "어디", "언제", "어떻게", "왜",
                "무슨", "어떤", "어느", "여러", "다양한", "많은", "적은", "큰", "작은",
                "이는", "이건", "그건", "저건", "이곳", "그곳", "저곳",
                "이런", "그런", "저런", "이렇게", "그렇게", "저렇게",
                "결국", "이미", "아직", "먼저", "마침내", "드디어",
                "새로운", "중요한", "필요한", "가능한", "지금", "여기", "거기", "저기",
                "그날", "그때", "이때", "그동안", "동안", "사이", "가운데", "중", "내",
                "외", "상", "하", "전", "후", "앞", "뒤", "위", "아래", "옆", "쪽", "곳",
                "데", "곳곳", "일부", "대부분", "절반", "하나", "둘",
                # 너무 흔해 주제어가 못 되는 말 ('것으로'→'것으' 같은 조사 제거 잔재 포함)
                "사건", "사고", "발생", "경위", "원인", "전말", "것으", "수으", "데으",
                "기준", "남성", "여성", "기자",
                # 시간·요일 말 ('오전 사건' 같은 시간어가 주제어로 뽑히는 것을 막음)
                "오전", "오후", "아침", "점심", "저녁", "밤", "새벽", "낮",
                "주말", "평일", "어제", "내일", "모레", "그제",
                "지난주", "이번주", "다음주", "지난달", "이번달", "다음달",
                "월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일",
                "분쯤", "시쯤", "쯤", "분", "초", "시간", "년도",
                "개월", "연간", "월간", "주간", "일주일", "한달", "일년",
                "하루", "이틀", "사흘", "나흘",
                # 보도 매체명 ('뉴시스에 따르면' 같은 출처 언급이 주제어로 뽑히는 것을 막음)
                "뉴시스", "연합뉴스", "조선일보", "중앙일보", "동아일보", "한국경제",
                "매일경제", "서울경제", "헤럴드경제", "머니투데이", "이데일리",
                "파이낸셜뉴스", "아이뉴스24", "YTN", "KBS", "MBC", "SBS", "JTBC",
                "TV조선", "채널A", "MBN", "오마이뉴스", "한겨레", "경향신문",
                "국민일보", "세계일보", "문화일보", "스포츠조선", "스포츠동아",
                "스포츠서울", "OSEN", "뉴스엔", "스타뉴스", "엑스포츠뉴스",
                "MHN스포츠", "위키트리", "뷰어스", "리포테라", "코메디닷컴",
                "헬스조선", "베이비뉴스", "경기일보", "스포티비뉴스", "아시아경제",
                "이코노미스트", "머니투데이방송", "MTN", "Chosunbiz", "연합뉴스TV",
                "한국일보", "서울신문", "데일리안", "노컷뉴스", "쿠키뉴스", "헤럴드",
                "일간스포츠", "뉴데일리", "미디어오늘", "프레시안", "시사저널",
                "KBC광주방송", "진일보", "전남일보", "케이트렌디뉴스", "SPOTV",
            }
            PARTICLES = ("에서", "에게", "한테", "부터", "까지", "보다", "처럼", "같이",
                         "만큼", "으로", "이나", "로", "와", "과", "의", "에", "이", "가", "은",
                         "는", "을", "를", "도", "만", "하고", "이랑", "랑", "이다", "이야", "나", "서")
            VERB_TAILS = ("했", "됐", "있", "없", "같", "싶", "하", "되", "보", "다", "요",
                          "어", "아", "지", "고", "면", "서", "대", "래", "네", "데", "던")
            # 흔한 한 글자 명사 — '돈이'(돈+조사)와 '유이'(그 자체가 이름)를 구분하는 데 쓴다
            ONE_CHAR_NOUNS = {"돈", "폰", "집", "차", "술", "밥", "물", "불", "꽃", "별",
                              "달", "해", "산", "강", "눈", "귀", "코", "입", "손", "발",
                              "몸", "맘", "꿈", "길", "빛", "봄", "약", "독", "칼", "총",
                              "배", "떡", "빵", "국", "김", "돼", "소", "말", "개", "씨", "양", "군"}

            def extract_topic(text: str, exclude: set | None = None, boost_text: str = "") -> str | None:
                """본문에서 가장 자주 나오는 내용어(2~6자 명사)를 주제어로 뽑는다.
                제목에 나온 말은 가산점(+2)을 준다 — 제목의 주어가 글의 진짜 주제인 경우가 많아서."""
                stop = TOPIC_STOPWORDS | (exclude or set())
                counts: dict[str, int] = {}

                def add_tokens(t: str, weight: int) -> None:
                    for tok in re.findall(r"[가-힣]+", t):
                        w = tok
                        for p in PARTICLES:
                            if w.endswith(p) and len(w) - len(p) >= 2:
                                w = w[: -len(p)]
                                break
                        # 2자 토큰이 조사로 끝나는 경우: 앞 한 글자가 흔한 명사면
                        # 명사+조사('돈이')라서 버리고, 아니면 그 자체가 단어('유이')라서 둔다
                        if len(w) == 2 and any(w.endswith(p) for p in PARTICLES):
                            if w[0] in ONE_CHAR_NOUNS:
                                continue
                        if not (2 <= len(w) <= 6):
                            continue
                        if w in stop:
                            continue
                        if w.endswith(VERB_TAILS):
                            continue
                        counts[w] = counts.get(w, 0) + weight

                add_tokens(text, 1)
                if boost_text:
                    add_tokens(boost_text, 2)
                if not counts:
                    return None
                return max(counts.items(), key=lambda kv: kv[1])[0]

            def pick_subheadings(title_text: str, body_text: str, sec1_text: str = "", sec2_text: str = "") -> tuple[str, str]:
                """ga-jeon.kr 스타일의 자연스러운 명사구 소제목 2개 생성 (어색한 한 단어 소제목 금지)."""
                genre = detect_genre(title_text, body_text)
                topic = (
                    extract_topic(title_text)
                    or extract_topic(sec1_text, boost_text=title_text)
                    or extract_topic(body_text)
                    or ""
                )
                prefix = f"{topic} " if (topic and len(topic) >= 2) else ""
                if genre == "health":
                    return (f"{prefix}핵심 원리와 건강 영향", "일상에서 챙겨둘 관리 포인트")
                if genre == "money":
                    return (f"{prefix}현황과 핵심 배경", "앞으로 주목할 변화와 기준")
                if genre == "ent":
                    return (f"{prefix}화제가 된 배경", "사람들 반응과 뒷이야기")
                if genre == "accident":
                    return (f"{prefix}사건 경위와 현장 상황", "핵심 쟁점과 향후 전망")
                if genre == "phone":
                    return (f"{prefix}핵심 변화와 특징", "실생활에서 체감될 포인트")
                return (f"{prefix}핵심 배경과 상황 정리", "앞으로 주목할 핵심 포인트")

            def closing_question(title_text: str, body_text: str) -> str:
                """마무리 한 줄 — 장르·주제별로 돌려 쓴다.
                2026-11-27 패치: 되묻는 마무리('~어때?', '~어떻게 생각해?')는
                사용자가 어색하다고 지적한 패턴이라 전부 서술형 한 줄로 교체.
                '한 번쯤 생각해보는 건 어때?' 같은 고정 마무리는 모든 글에 쓰지 않는다."""
                genre = detect_genre(title_text, body_text)
                topic = extract_topic(body_text, boost_text=title_text) or extract_topic(title_text)
                variant = int(hashlib.md5(title_text.encode()).hexdigest()[2:4], 16) % 3
                t = f"이 {topic} 얘기, " if topic else "이 얘기, "
                pools = {
                    "health": ["오늘부터 한 가지라도 바꿔보는 것도 방법이야.",
                               "작은 습관 하나가 쌓이면 달라져.",
                               "건강은 매일의 선택에서 갈려."],
                    "money": ["지금 가진 돈, 한 번 정리해보는 것도 좋아.",
                              "숫자를 알면 다음 선택이 쉬워져.",
                              "돈 얘기는 결국 내 얘기야."],
                    "ent": [f"{t}다음 소식도 궁금해지네.",
                            "이 얘기, 오래 기억에 남을 것 같아.",
                            "연예계는 늘 다음 이야기가 있어."],
                    "accident": ["사건은 아직 끝나지 않았어.",
                                 f"{t}다음 소식이 나오면 또 전할게.",
                                 "이런 일은 반복되지 않길 바랄 뿐이야."],
                    "phone": ["스마트폰, 가끔은 내려놓는 것도 좋아.",
                              "하루 한 번쯤은 화면 밖을 보는 것도 방법이야.",
                              "폰 없는 시간도 생각보다 괜찮아."],
                }
                pool = pools.get(genre, [f"{t}다음 소식도 챙겨볼게.",
                                         "오늘 소식은 여기까지야.",
                                         "이 얘기는 여기서 마칠게."])
                return pool[variant]

            def trim_title(t: str, max_len: int = 48) -> str:
                t = re.sub(r"\s+", " ", t).strip()
                t = re.sub(r"\.{2,}", ".", t)  # '..' 같은 이중 마침표 정리
                return t if len(t) <= max_len else t[:max_len].strip()

            # --- 다중출처 제목·출처 (RSS 실패 시 단일 출처로 폴백) ---
            best_title, sources_line = enrich_topic(title, provider, body_text=raw_text)
            if best_title:
                clean_title = trim_title(best_title)
            else:
                clean_title = trim_title(re.sub(r"\[[^\]]+\]", "", title))
            if not sources_line:
                sources_line = f"출처: {provider} (MSN 뉴스)"

            # 본문: 도입 2문장 + 섹션1 (2~3문장) + 섹션2 (2문장) = 최대 7문장, ~400자
            # '핵심 요약' 불릿 없음. 문단은 2~4문장씩 묶음. 반말. 볼드 소제목.
            # 기자 크레딧 괄호(예: '(MHN 한지영 기자)')는 문장 분리 전에 제거
            clean_lines = []
            for ln in lines:
                ln2 = re.sub(r"\([^)]*기자\)", "", ln)
                ln2 = re.sub(r"^\s*[가-힣]{2,}\s+[가-힣]{2,4}\s+기자\s*=\s*", "", ln2)
                # 기사 앞부분 dateline 제거 (예: '(서울=뉴스1) 장용석 기자 = ')
                ln2 = re.sub(r"^\([^)]*\)\s*[가-힣]{2,4}\s+기자\s*=\s*", "", ln2)
                ln2 = ln2.strip()
                if len(ln2) >= 20:
                    clean_lines.append(ln2)
            all_sents = extract_sents(clean_lines)
            # 소제목성 짧은 줄(예: '수능 수리 만점 받은 서울대 출신 배우')은 문장에서 제외
            all_sents = [s for s in all_sents if 20 <= len(s) <= 110]
            if len(all_sents) < 4:
                # 너무 짧은 문장만 남았으면 110자 제한을 풀고 다시 선택
                all_sents = [s for s in extract_sents(clean_lines) if len(s) >= 20]
            if len(all_sents) < 4:
                continue
            intro_sents = all_sents[:2]
            sec1_sents = all_sents[2:5]
            sec2_sents = all_sents[5:7]
            # 전체 본문 길이 제한 (~400자)
            body_chars = sum(len(s) for s in intro_sents + sec1_sents + sec2_sents)
            if body_chars > 420:
                # 섹션2부터 줄임
                while body_chars > 420 and sec2_sents:
                    body_chars -= len(sec2_sents.pop())
                while body_chars > 420 and sec1_sents:
                    body_chars -= len(sec1_sents.pop())

            # 소제목·마무리는 실제로 글에 들어가는 문장(도입+섹션1+섹션2)을 읽고 그 글에 맞게 만든다
            # (버려지는 문장까지 쓰면 장르가 엉뚱하게 잡힘 — 2026-11-23 야구 글에 폰 마무리 붙은 사례)
            used_text = " ".join(intro_sents + sec1_sents + sec2_sents)
            # 제목·발췌본 대조 (2026-11-25): 제목의 고유 토큰이 실제로
            # 들어가는 발췌본(used_text)에 안 맞으면, 제목과 본문이
            # 다른 사건이다. 전체 본문 기준 패치로는 안 잡히는 경우 —
            # 긴 시리즈 특집에서 제목은 뒤쪽 사건, 발췌본은 앞쪽 사건인
            # 경우 — 를 막기 위해 이 기사를 아예 건너뛴다. 고유 토큰이
            # 하나도 없는 제목은 대조할 게 없어 그대로 둔다. '여성' 같은
            # 흔한 말 1개만 겹치는 건 다른 사건일 수 있으니, 토큰이 2개
            # 이상이면 2개 이상이 발췌본에 나와야 통과한다.
            _title_tokens = [w for w in re.findall(r"[가-힣]{2,}", clean_title)
                             if w not in RSS_STOPWORDS and w not in TITLE_GENERIC_TOKENS]
            _hits = [w for w in _title_tokens if w in used_text]
            _need = min(2, len(_title_tokens))
            if _title_tokens and len(_hits) < _need:
                print(f"제목·발췌본 불일치로 건너뜀: {clean_title} / {cid} (일치 {_hits})")
                continue
            sub1, sub2 = pick_subheadings(clean_title, used_text, " ".join(sec1_sents), " ".join(sec2_sents))
            closing = closing_question(clean_title, used_text)

            out_lines = [
                f"제목: {clean_title}",
                "게시판: free",
                "",
                f"[이미지: {downloaded_imgs[0]}]",
                "",
            ]
            # 도입 (2문장 한 문단)
            out_lines.extend([" ".join(intro_sents), ""])
            # 대소제목 ｢...｣ + 사진 2 + ○ 소제목 1 + 문단
            if sec1_sents:
                out_lines.extend([f"**｢{sub1}｣**", ""])
                if len(downloaded_imgs) >= 2:
                    out_lines.extend([f"[이미지: {downloaded_imgs[1]}]", ""])
                out_lines.extend([f"**○ {sub1}**" if len(sec2_sents) == 0 else f"**○ 핵심**", " ".join(sec1_sents), ""])
            # 사진 3 + ○ 소제목 2 + 문단
            if sec2_sents:
                if len(downloaded_imgs) >= 3:
                    out_lines.extend([f"[이미지: {downloaded_imgs[2]}]", ""])
                out_lines.extend([f"**○ {sub2}**", " ".join(sec2_sents), ""])
            # 마무리 질문 한 줄 + 출처 맨 끝
            out_lines.extend(["", closing, "", sources_line])

            txt_path.write_text("\n".join(out_lines).strip() + "\n", encoding="utf-8")
            saved += 1
            if is_ent_item:
                ent_saved += 1
            next_num += 1
        except Exception:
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

    from datetime import datetime, timezone, timedelta
    import time

    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    queued = sorted(QUEUE_DIR.glob("news_*.txt"))
    if len(queued) < args.count:
        fetch_msn_articles(max_articles=max(6, args.count + 2), min_score=0)
        queued = sorted(QUEUE_DIR.glob("news_*.txt"))

    if args.fetch_only:
        print(f"총 {len(queued)}건 대기 중")
        sys.exit(0)

    if not queued:
        print("발행할 원고가 없습니다.")
        sys.exit(0)

    from daangn_cafe import DaangnCafeClient, parse_manuscript_items

    client = DaangnCafeClient(slug=args.slug)
    to_publish = queued[:args.count]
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

