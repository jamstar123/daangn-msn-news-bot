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
                lines.append(ln)

            if len(lines) < 3:
                continue

            num_str = f"{next_num:03d}"
            txt_name = f"news_{num_str}_{cid}.txt"
            txt_path = QUEUE_DIR / txt_name

            # 기사 내 이미지 + 관련 기사 보충 이미지 최대 3장까지 다운로드 (SHA256 해시로 동일 사진 100% 중복 차단)
            import hashlib
            downloaded_imgs = []
            seen_hashes = set()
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
                    seen_hashes.add(h)
                    iname = f"news_{num_str}_{cid}_{len(downloaded_imgs)+1}.jpg"
                    (QUEUE_DIR / iname).write_bytes(img_bytes)
                    downloaded_imgs.append(iname)
                except Exception:
                    continue

            if not downloaded_imgs:
                continue

            def to_smooth_tone(sentences: list[str]) -> list[str]:
                # '~했어요' 반복 끊김 방지: 문장 위치에 따라 어미를 자연스럽게 변주
                varied_haet = ["했어요.", "했거든요.", "했더라고요.", "한 셈이에요."]
                varied_dwaet = ["됐어요.", "됐거든요.", "됐더라고요.", "된 거죠."]
                varied_it = ["있어요.", "있거든요.", "있더라고요."]
                out = []
                for idx, text in enumerate(sentences):
                    s = text.strip()
                    s = re.sub(r"밝혔다\.", "밝혔대요.", s)
                    s = re.sub(r"전했다\.", "전해졌어요.", s)
                    s = re.sub(r"말했다\.", "말했대요.", s)
                    s = re.sub(r"설명했다\.", "설명했거든요.", s)
                    s = re.sub(r"강조했다\.", "강조했대요.", s)
                    s = re.sub(r"알려졌다\.", "알려졌어요.", s)
                    s = re.sub(r"나타났다\.", "나타났더라고요.", s)
                    s = re.sub(r"드러났다\.", "드러났어요.", s)
                    s = re.sub(r"보였다\.", "보였어요.", s)
                    s = re.sub(r"됐다\.", varied_dwaet[idx % len(varied_dwaet)], s)
                    s = re.sub(r"했다\.", varied_haet[idx % len(varied_haet)], s)
                    s = re.sub(r"졌다\.", "졌어요.", s)
                    s = re.sub(r"였다\.", "였어요.", s)
                    s = re.sub(r"었다\.", "었어요.", s)
                    s = re.sub(r"았다\.", "았어요.", s)
                    s = re.sub(r"겠다\.", "겠어요.", s)
                    s = re.sub(r"있다\.", varied_it[idx % len(varied_it)], s)
                    s = re.sub(r"없다\.", "없거든요.", s)
                    s = re.sub(r"된다\.", "돼요.", s)
                    s = re.sub(r"한다\.", "해요.", s)
                    s = re.sub(r"이다\.", "이에요.", s)
                    s = re.sub(r"([가-힣])다\.", r"\1대요.", s)
                    out.append(s)
                return out

            def pick_dynamic_subheadings(full_text: str) -> tuple[str, str]:
                if re.search(r"건강|혈당|다이어트|음식|운동|암|병원|의사|수면|비만|라면", full_text):
                    return ("왜 이런 결과가 나왔을까", "일상에서 챙겨둘 부분")
                if re.search(r"월급|연봉|돈|통장|빚|상속|부동산|아파트|주식|물가|지원금|세금|금리", full_text):
                    return ("알고 보면 무서운 내막", "미리 알아두면 좋은 기준")
                if re.search(r"결혼|이혼|열애|배우|가수|방송|연예|아들|딸|근황", full_text):
                    return ("화제가 된 진짜 이유", "사람들 반응은 어떨까")
                if re.search(r"사고|사건|경찰|수사|폭로|논란|피해|사기|숨진|참사", full_text):
                    return ("사건의 전말을 들여다보니", "앞으로 어떻게 흘러갈까")
                return ("조금 더 자세히 들여다보면", "놓치면 아쉬운 핵심 정리")

            def trim_word_boundary(text: str, max_len: int = 24) -> str:
                t = text.strip()
                if len(t) <= max_len:
                    return t
                cut = t[:max_len]
                if " " in cut:
                    cut = cut.rsplit(" ", 1)[0]
                return cut.strip()

            def to_community_title(raw_t: str) -> str:
                t = re.sub(r"\[[^\]]+\]", "", raw_t)
                t = re.sub(r"[“”‘’\"']", "", t)
                # 하이픈(-)은 구분자로 쓰지 않기: F-16, U-17, MQ-1 같은 토큰이 깨짐
                # 구분자는 쉼표·말줄임표·콜론·세로줄 + 앞뒤 공백 있는 하이픈/대시만 사용
                parts = [p.strip() for p in re.split(r"[,·…:|]|\s+-\s+|\s+—\s+", t) if len(p.strip()) >= 10]
                core = next((p for p in parts if len(p) <= 26), parts[0] if parts else t.strip())
                core = re.sub(r"\s+", " ", core).strip()
                if re.search(r"(논란|충격|경악|폭로|참사|사고|사기|피해)", core):
                    core = re.sub(r"(논란|충격|경악|폭로|밝혀|공개)$", "", core).strip()
                    return f"{trim_word_boundary(core, 22)} ㄷㄷㄷ😱"
                if re.search(r"(감량|미모|몸매|근황|결혼|이혼|고백|열애)", core):
                    core = re.sub(r"(밝혀|고백|공개|눈길|화제)$", "", core).strip()
                    return f"{trim_word_boundary(core, 22)} 근황"
                if re.search(r"(월급|연봉|재산|경제력|가격|지원금|혜택|폭등|대박|성공)", core):
                    core = re.sub(r"(밝혀|공개|눈길|화제)$", "", core).strip()
                    return f"{trim_word_boundary(core, 22)} 수준 ㄷㄷ"
                if re.search(r"(주의|경고|조심|위험|실수|폭탄)", core):
                    core = re.sub(r"(경고|당부|조언|밝혀)$", "", core).strip()
                    return f"{trim_word_boundary(core, 20)}… 조심해야 할 듯😱"
                core = re.sub(r"(밝혀|공개|전해|눈길|화제|주목|강조|고백)$", "", core).strip()
                return f"{trim_word_boundary(core, 24)}…"

            def extract_sents(blocks: list[str]) -> list[str]:
                res = []
                for b in blocks:
                    for p in re.split(r"(?<=[.?!])\s+", b.strip()):
                        p = p.strip()
                        if len(p) >= 12:
                            res.append(p)
                return to_smooth_tone(res)

            def group_paragraphs(sents: list[str]) -> list[str]:
                # 한 문장씩 한 문단으로: 일반인 독자가 한눈에 읽히게 짧게 끊기
                return list(sents)

            def pick_key_sentences(all_lines: list[str], count: int = 3) -> list[str]:
                # 핵심만 먼저 던지기: 날짜 표기·소제목 조각을 건너뛰고
                # 완결된 문장(어미가 '요/죠/대요' 등)만 추려서 요약 3줄로
                sents = extract_sents(all_lines)
                keys: list[str] = []
                for s in sents:
                    s = re.sub(r"^\([^)]*\)\s*", "", s)  # (요하네스버그=연합뉴스) 같은 날짜 표기 제거
                    s = re.sub(r"^[가-힣]{2,4}\s+특파원\s*=\s*", "", s)  # '나확진 특파원 =' 제거
                    s = s.strip()
                    if len(s) < 25:
                        continue
                    if not re.search(r"(요|죠|대요|거든요|더라고요|셈이에요|이에요|예요)\.$", s):
                        continue
                    if s not in keys:
                        keys.append(s)
                    if len(keys) >= count:
                        break
                return keys

            clean_title = to_community_title(title)
            sub1, sub2 = pick_dynamic_subheadings(title + " " + raw_text)
            out_lines = [
                f"제목: {clean_title}",
                "게시판: free",
                "",
            ]
            # 핵심 요약 3줄을 맨 앞에: 일반인 독자가 한눈에 핵심을 파악하게
            key_sents = pick_key_sentences(lines)
            if key_sents:
                out_lines.append("핵심 요약")
                for ks in key_sents:
                    out_lines.extend([f"• {ks}", ""])

            out_lines.extend([f"[이미지: {downloaded_imgs[0]}]", ""])

            # 섹션 1: 동적 소제목 + 최대 3문장(한 문장씩 한 문단) -> 사진 2
            # 소제목 앞 '##' 제거: 당근 글에는 '##'가 그대로 노출됨
            sec1_sents = extract_sents(lines[1:4])[:3]
            if sec1_sents:
                out_lines.extend(["", f"[{sub1}]", ""])
                for p in group_paragraphs(sec1_sents):
                    out_lines.extend([p, ""])
                if len(downloaded_imgs) >= 2:
                    out_lines.extend([f"[이미지: {downloaded_imgs[1]}]", ""])

            # 섹션 2: 동적 소제목 + 최대 3문장(한 문장씩 한 문단) -> 사진 3
            sec2_sents = extract_sents(lines[4:8])[:3]
            if sec2_sents:
                out_lines.extend(["", f"[{sub2}]", ""])
                for p in group_paragraphs(sec2_sents):
                    out_lines.extend([p, ""])
                if len(downloaded_imgs) >= 3:
                    out_lines.extend([f"[이미지: {downloaded_imgs[2]}]", ""])

            # 출처는 글 마지막에
            out_lines.extend(["", f"출처: {provider} (MSN 뉴스)"])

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
