#!/usr/bin/env python3
"""
MSN 코리아 실시간 고클릭 뉴스 수집·요약 및 당근 카페 자동 발행 봇 (어머니 계정용)
- 정치 기사 완벽 배제
- MSN 홈페이지에서 클릭률 폭발하는 주제(건강/다이어트, 충격 사건·사고, 연예인 고백·근황, 밀리터리·해외토픽, 상속·생활정보) 자동 선별
- 고화질 대표 사진 다운로드 + 핵심 3줄 요약 + 상세 내용 정리 후 당근 카페 자동 업로드
"""
import argparse
import html
import json
import os
import re
import shutil
import sys
import urllib.request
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


def http_get_json(url: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def clean_html_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    t = re.sub(r'<p class="caption">.*?</p>', "", raw_html, flags=re.DOTALL)
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.DOTALL)
    t = re.sub(r"</p>|<br\s*/?>", "\n", t, flags=re.IGNORECASE)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t)


def fetch_msn_articles(max_articles: int = 5, min_score: int = 0) -> int:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    existing_ids = set()
    for p in list(QUEUE_DIR.glob("news_*.txt")) + list(PUB_DIR.glob("news_*.txt")):
        m = re.match(r"news_\d+_([A-Za-z0-9]+)\.txt", p.name)
        if m:
            existing_ids.add(m.group(1))

    feed_url = f"https://assets.msn.com/service/news/feed/pages/channelfeed?apikey={MSN_API_KEY}&cm=ko-kr&it=web"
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
        if not cid or cid in seen or cid in existing_ids:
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

    for score, cid, title, provider in candidates:
        if saved >= max_articles:
            break
        if score < min_score:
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
                        if len(unique_img_urls) >= 1:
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
                                        if len(unique_img_urls) >= 1:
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
                lines.append(ln)

            if len(lines) < 3:
                continue

            num_str = f"{next_num:03d}"
            txt_name = f"news_{num_str}_{cid}.txt"
            txt_path = QUEUE_DIR / txt_name

            # 기사 대표 이미지 1장만 다운로드 (SHA256 해시로 동일 사진 100% 중복 차단)
            import hashlib
            downloaded_imgs = []
            seen_hashes = set()
            for u in unique_img_urls:
                if len(downloaded_imgs) >= 1:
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
                    seen_hashes.add(h)
                    iname = f"news_{num_str}_{cid}_{len(downloaded_imgs)+1}.jpg"
                    (QUEUE_DIR / iname).write_bytes(img_bytes)
                    downloaded_imgs.append(iname)
                except Exception:
                    continue

            if not downloaded_imgs:
                continue

            def to_ham_style(s: str) -> str:
                # 뉴스 요약체: '~했어요'가 아니라 '~했음'으로 끝내기
                # (벤치마크 카페 '오늘의 이슈' 스타일: 번호 목록 + ~함/~임 어미)
                s = s.strip()
                if s.endswith("어요."):
                    return s[:-3] + "음."
                if s.endswith("해요."):
                    return s[:-3] + "함."
                if s.endswith("돼요."):
                    return s[:-3] + "됨."
                if s.endswith("이에요."):
                    return s[:-4] + "임."
                if s.endswith("대요."):
                    return s[:-3] + "음."
                if s.endswith("거든요."):
                    return s[:-4] + "음."
                if s.endswith("더라고요."):
                    return s[:-5] + "음."
                if s.endswith("거죠."):
                    return s[:-3] + "것임."
                if s.endswith("습니다."):
                    return s[:-4] + "음."
                if s.endswith("입니다."):
                    return s[:-4] + "임."
                if s.endswith("합니다."):
                    return s[:-4] + "함."
                if s.endswith("한다."):
                    return s[:-3] + "함."
                if s.endswith("이다."):
                    return s[:-3] + "임."
                if s.endswith("다."):
                    # 자소 단위 명사형: '만든다'->'만듦', '나빠진다'->'나빠짐',
                    # '필요하다'->'필요함', '크다'->'큼', '길다'->'김'
                    # (받침 ㄴ/없음은 ㅁ으로, 받침 ㄹ과 '든'은 겹받침 ㄻ으로)
                    ch = s[-3]
                    c = ord(ch) - 0xAC00
                    if 0 <= c < 11172:
                        cho = c // 588
                        jung = (c % 588) // 28
                        jong = c % 28
                        if ch == "든":
                            new_jong = 10  # ㄻ -> 듦
                        elif jong == 8:
                            new_jong = 10  # ㄹ -> ㄻ (김, 멂, 름)
                        elif jong in (0, 4):
                            new_jong = 16  # ㅁ
                        else:
                            new_jong = None
                        if new_jong is not None:
                            new_ch = chr(0xAC00 + (cho * 21 + jung) * 28 + new_jong)
                            return s[:-3] + new_ch + "."
                    return s[:-2] + "음."
                if s.endswith("다"):
                    return s[:-1] + "음"
                return s

            def trim_word_boundary(text: str, max_len: int = 44) -> str:
                t = text.strip()
                if len(t) <= max_len:
                    return t
                cut = t[:max_len]
                if " " in cut:
                    cut = cut.rsplit(" ", 1)[0]
                return cut.strip()

            def to_clean_headline(raw_t: str) -> str:
                # 제목은 헤드라인 그대로: [속보] 같은 대괄호 태그만 빼고
                # 'ㄷㄷㄷ😱' 같은 커뮤니티 후킹은 붙이지 않음
                t = re.sub(r"\[[^\]]+\]", "", raw_t)
                t = re.sub(r"\s+", " ", t).strip()
                if len(t) > 44:
                    return trim_word_boundary(t, 44) + "…"
                return t

            def extract_sents(blocks: list[str]) -> list[str]:
                res = []
                for b in blocks:
                    for p in re.split(r"(?<=[.?!])\s+", b.strip()):
                        p = p.strip()
                        if len(p) >= 12:
                            res.append(p)
                return res

            def pick_numbered_items(all_lines: list[str], count: int = 5) -> list[str]:
                # 핵심만 번호 목록으로: 날짜 표기·소제목 조각을 건너뛰고
                # 완결된 문장만 추려서 ~함체로 바꿔 1~5번으로
                sents = extract_sents(all_lines)
                items: list[str] = []

                def _try_add(s: str, require_da: bool) -> None:
                    s = re.sub(r"^\([^)]*\)\s*", "", s)
                    s = re.sub(r"^[가-힣]{2,4}\s+특파원\s*=\s*", "", s)
                    s = s.strip()
                    if len(s) < 20:
                        return
                    if require_da and not s.endswith("다."):
                        return
                    s = to_ham_style(s)
                    if s not in items:
                        items.append(s)

                for s in sents:
                    if len(items) >= count:
                        break
                    _try_add(s, require_da=True)
                if len(items) < 3:
                    for s in sents:
                        if len(items) >= count:
                            break
                        _try_add(s, require_da=False)
                return items

            clean_title = to_clean_headline(title)
            items = pick_numbered_items(lines)
            out_lines = [
                f"제목: {clean_title}",
                "게시판: free",
                "",
            ]
            # 사진 1장만 맨 위에 (벤치마크 카페 형식)
            out_lines.extend([f"[이미지: {downloaded_imgs[0]}]", ""])
            # 번호 목록: 1~5번, 한 줄에 한 문장
            for idx, item in enumerate(items, 1):
                out_lines.extend([f"{idx}.  {item}", ""])
            # 출처는 본문 맨 아래, 언론사 이름만
            out_lines.extend([f"출처 : {provider}", ""])
            # 카페 고정 푸터
            out_lines.extend(["투데이 뉴스 ➡️ 오늘의 이슈를 1분 정리로 전해요!!", ""])
            out_lines.extend(["https://cafe.daangn.com/tudei-nyuseu-1b", ""])

            txt_path.write_text("\n".join(out_lines).strip() + "\n", encoding="utf-8")
            saved += 1
            next_num += 1
        except Exception:
            continue

    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug", default=os.environ.get("NEWS_CAFE_SLUG", ""))
    parser.add_argument("--board", default=os.environ.get("NEWS_BOARD_ID", "free"))
    parser.add_argument("--fetch-only", action="store_true")
    args = parser.parse_args()

    from datetime import datetime, timezone, timedelta

    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    PUB_DIR.mkdir(parents=True, exist_ok=True)

    kst_now = datetime.now(timezone(timedelta(hours=9)))
    REGULAR_KST_HOURS = {7, 9, 10, 12, 13, 15, 17, 19, 21, 22}
    is_manual = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    is_regular_slot = is_manual or (kst_now.hour in REGULAR_KST_HOURS)

    queued = sorted(QUEUE_DIR.glob("news_*.txt"))
    if is_regular_slot:
        if len(queued) < 3:
            fetch_msn_articles(max_articles=5, min_score=0)
            queued = sorted(QUEUE_DIR.glob("news_*.txt"))
        if args.fetch_only:
            print(f"총 {len(queued)}건 대기 중")
            sys.exit(0)
        if not queued:
            print("발행할 원고가 없습니다.")
            sys.exit(0)
        ms_file = queued[0]
    else:
        # 비정기 시간대: 초고관심 화제 기사(점수 50+) 감지 시 하루 10개 제한과 무관하게 즉시 추가 발행
        added = fetch_msn_articles(max_articles=1, min_score=50)
        if added <= 0:
            print(f"[KST {kst_now.strftime('%H:%M')}] 비정기 시간대 - 초고관심(50점+) 신규 화제 기사 없음 -> 대기")
            sys.exit(0)
        queued = sorted(QUEUE_DIR.glob("news_*.txt"))
        ms_file = queued[-1]
        print(f"[KST {kst_now.strftime('%H:%M')}] 초고관심 화제 기사 감지! 즉시 추가 발행: {ms_file.name}")

    from daangn_cafe import DaangnCafeClient, parse_manuscript_items

    title, items, board_override = parse_manuscript_items(ms_file)
    target_board = board_override if (board_override and board_override != "free") else args.board
    client = DaangnCafeClient(slug=args.slug)
    post_url = client.create_post_from_items(
        board=target_board,
        title=title,
        body_items=items,
        base_dir=ms_file.parent,
    )
    print(f"SUCCESS_URL: {post_url}")

    shutil.move(str(ms_file), str(PUB_DIR / ms_file.name))
    for item_type, item_val in items:
        if item_type == "image":
            img_p = (ms_file.parent / item_val).resolve()
            if img_p.exists():
                shutil.move(str(img_p), str(PUB_DIR / img_p.name))
