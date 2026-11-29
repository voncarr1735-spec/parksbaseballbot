"""Daily KBO, MLB, and NPB news collector, Telegram card bot, and Web Dashboard data builder."""

from __future__ import annotations

import argparse
import calendar
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import requests
from deep_translator import GoogleTranslator, MyMemoryTranslator

KST = timezone(timedelta(hours=9))
US_ET = timezone(timedelta(hours=-5))
WEEKDAYS_KO = ("월", "화", "수", "목", "금", "토", "일")
TELEGRAM_VISIBLE_MAX = 3600
REQUEST_TIMEOUT = 20
MAX_ARTICLE_AGE_HOURS = 36
USER_AGENT = "BaseballNewsBot/4.0 (+https://github.com)"

DEFAULT_DASHBOARD_URL = "https://voncarr1735-spec.github.io/parksbaseballbot/"
DEFAULT_DATA_OUTPUT = Path("docs/data.json")

# Portal URLs for Telegram 6-button layout and Web Dashboard quick links.
PORTAL_LINKS: dict[str, str] = {
    "dashboard": DEFAULT_DASHBOARD_URL,
    "statiz": "https://statiz.sporki.com/",
    "naver": "https://m.sports.naver.com/kbaseball/index",
    "kbo": "https://www.koreabaseball.com/",
    "mlb": "https://www.mlb.com/news",
    "npb": "https://npb.jp/",
}

# RSS feed definitions per league (no web scraping; official/Google RSS only).
LEAGUE_FEEDS: dict[str, dict[str, Any]] = {
    "KBO": {
        "flag": "🇰🇷",
        "title": "KBO 리그",
        "feeds": [
            {
                "url": "https://news.google.com/rss/search?q=KBO+%ED%94%84%EB%A1%9C%EC%95%BC%EA%B5%AC+when:1d&hl=ko&gl=KR&ceid=KR:ko",
                "lang": "ko",
                "default_source": "국내언론",
            },
        ],
    },
    "MLB": {
        "flag": "🇺🇸",
        "title": "MLB 메이저리그",
        "feeds": [
            {
                "url": "https://www.mlb.com/feeds/news/rss.xml",
                "lang": "en",
                "default_source": "MLB.com",
            },
            {
                "url": "https://news.google.com/rss/search?q=MLB+%EB%A9%94%EC%9D%B4%EC%A0%80%EB%A6%AC%EA%B7%B8+when:1d&hl=ko&gl=KR&ceid=KR:ko",
                "lang": "ko",
                "default_source": "국내언론",
            },
        ],
    },
    "NPB": {
        "flag": "🇯🇵",
        "title": "NPB 일본프로야구",
        "feeds": [
            {
                "url": "https://news.google.com/rss/search?q=NPB+%E3%83%97%E3%83%AD%E9%87%8E%E7%90%83+when:1d&hl=ja&gl=JP&ceid=JP:ja",
                "lang": "ja",
                "default_source": "일본언론",
            },
            {
                "url": "https://news.google.com/rss/search?q=NPB+%EC%9D%BC%EB%B3%B8%ED%94%84%EB%A1%9C%EC%95%BC%EA%B5%AC+when:1d&hl=ko&gl=KR&ceid=KR:ko",
                "lang": "ko",
                "default_source": "국내언론",
            },
        ],
    },
}

# Low-importance / clickbait / promotional noise patterns to exclude.
NOISE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pat, re.IGNORECASE)
    for pat in (
        r"\[포토\]|\[사진\]|\[영상\]|\[화보\]|포토뉴스|움짤",
        r"치어리더|시구|시타|인스타|SNS\s*화제|미모|몸매|여신",
        r"프로토|스포츠토토|배당률|승부예측|토토|베팅",
        r"굿즈|할인|프로모션|이벤트\s*진행|경품|사은품|티켓\s*예매|퀴즈|운세",
        r"\b(odds|parlay|betting|sportsbook|draftkings|fanduel|best bets|picks against)\b",
        r"\b(fantasy baseball|waiver wire|start/sit|mock draft promo)\b",
        r"\b(bobblehead|giveaway|merch|jersey sale|promo code|tickets? on sale|trivia|quiz)\b",
        r"グラビア|チアガール|始球式|グッズ|キャンペーン|チケット販売|クイズ|写真特集|美少女|タレント",
    )
)

# Category & importance rules: (category_label, score_bonus, regex_pattern)
CATEGORY_RULES: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    (
        "이적",
        4,
        re.compile(
            r"FA|프리에이전트|트레이드|영입|계약|재계약|포스팅|방출|옵트아웃|연봉|잔류|이적|"
            r"\b(trade|traded|sign|signed|signing|free agent|posting|contract|extension|deal|opt[- ]out|release|released|acquire)\b|"
            r"移籍|契約|トレード|ポスティング|年俸|獲得|戦力外|残留|更改",
            re.IGNORECASE,
        ),
    ),
    (
        "캠프",
        3,
        re.compile(
            r"스프링캠프|연습경기|청백전|시범경기|평가전|교육리그|오키나와\s*캠프|애리조나\s*캠프|"
            r"\b(spring training|cactus league|grapefruit league|exhibition game|scrimmage|camp)\b|"
            r"春季キャンプ|練習試合|紅白戦|オープン戦|対外試合",
            re.IGNORECASE,
        ),
    ),
    (
        "로스터",
        3,
        re.compile(
            r"부상|수술|토미존|재활|부상자명단|복귀|콜업|말소|엔트리|징계|출장정지|방출대기|"
            r"\b(injur\w*|surgery|tommy john|IL|injured list|rehab|recall\w*|DFA|designated|suspend\w*|roster)\b|"
            r"負傷|故障|手術|復帰|登録|抹消|出場停止|リハビリ",
            re.IGNORECASE,
        ),
    ),
    (
        "오피셜",
        3,
        re.compile(
            r"감독|선임|경질|사퇴|코치|단장|드래프트|공식\s*발표|확정|WBC|대표팀|프리미어12|"
            r"\b(manager|hire[ds]?|fired|resign\w*|coach|GM|draft|official|WBC|Hall of Fame|HOF)\b|"
            r"監督|就任|退任|解任|コーチ|ドラフト|公式発表|侍ジャパン",
            re.IGNORECASE,
        ),
    ),
    (
        "경기",
        3,
        re.compile(
            r"홈런|만루포|끝내기|결승타|역전승|완봉|완투|노히트|퍼펙트|연승|연패|우승|시리즈|MVP|사이영|골든글러브|개막전|데뷔|"
            r"\b(homer\w*|home run|grand slam|walk-off|shutout|no-hitter|perfect game|win streak|clinch|MVP|Cy Young|World Series|Opening Day|debut|record)\b|"
            r"本塁打|ホームラン|サヨナラ|逆転|完封|完投|ノーヒット|連勝|連敗|優勝|日本シリーズ|開幕|MVP|新記録",
            re.IGNORECASE,
        ),
    ),
)

STAR_BONUS_PATTERN = re.compile(
    r"이정후|김하성|김혜성|배지환|고우석|류현진|김광현|양현종|김도영|안우진|문동주|원태인|"
    r"오타니|야마모토|사사키|다르빗슈|저지|소토|베츠|프리먼|트라웃|"
    r"\b(Jung Hoo Lee|Ha-Seong Kim|Hyeseong Kim|Ohtani|Yamamoto|Sasaki|Judge|Soto|Betts|Freeman|Trout|Skubal|Skenes)\b|"
    r"大谷|山本|佐々木|村上|岡本|ダルビッシュ|今永|鈴木誠也",
    re.IGNORECASE,
)


def load_local_env(env_path: Path = Path(".env")) -> None:
    """Load key=value pairs from a local .env file if present."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def split_title_and_source(raw_title: str, fallback_source: str) -> tuple[str, str]:
    """Separate Google News trailing ' - Publisher' suffix from headline."""
    if " - " in raw_title:
        head, tail = raw_title.rsplit(" - ", 1)
        if 1 <= len(tail.strip()) <= 30:
            return head.strip(), tail.strip()
    return raw_title.strip(), fallback_source


def normalize_title(title: str) -> str:
    """Normalize a headline for duplicate detection."""
    cleaned = re.sub(r"[^0-9a-zA-Z가-힣ぁ-んァ-ヶ一-龥]+", "", title).lower()
    return cleaned[:40]


def contains_korean(text: str) -> bool:
    """Check whether the text already contains Hangul characters."""
    return bool(re.search(r"[가-힣]", text))


def is_noise_headline(title: str) -> bool:
    """Return True if the headline looks like low-importance fluff or promo."""
    if len(title.strip()) < 8:
        return True
    return any(pattern.search(title) for pattern in NOISE_PATTERNS)


def classify_and_score(title: str, source: str, feed_rank: int) -> tuple[str, int]:
    """Assign a category badge and importance score to an article."""
    best_category = "주요"
    score = 0

    for label, bonus, pattern in CATEGORY_RULES:
        if pattern.search(title):
            if best_category == "주요":
                best_category = label
            score += bonus

    if STAR_BONUS_PATTERN.search(title):
        score += 2

    if source in ("MLB.com", "연합뉴스", "뉴시스", "뉴스1", "KBS", "MBC", "SBS", "ESPN"):
        score += 1

    if feed_rank < 5:
        score += 2
    elif feed_rank < 10:
        score += 1

    return best_category, score


def parse_published_dt(item: Any) -> datetime | None:
    """Parse feedparser entry timestamp into a UTC datetime."""
    parsed_time = item.get("published_parsed") or item.get("updated_parsed")
    if not parsed_time:
        return None
    try:
        ts = calendar.timegm(parsed_time)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def format_relative_time(published_dt: datetime | None, now_utc: datetime) -> str:
    """Format elapsed time since publication in compact Korean."""
    if not published_dt:
        return ""
    delta_sec = int((now_utc - published_dt).total_seconds())
    if delta_sec < 0:
        return "방금 전"
    if delta_sec < 3600:
        mins = max(1, delta_sec // 60)
        return f"{mins}분 전"
    hours = delta_sec // 3600
    if hours < 24:
        return f"{hours}시간 전"
    days = hours // 24
    return f"{days}일 전"


def translate_to_korean(text: str, source_lang: str) -> tuple[str, bool]:
    """Translate non-Korean text into Korean with multi-provider fallback."""
    if source_lang == "ko" or contains_korean(text):
        return text, False

    # 1) Google Translate gtx endpoint
    try:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": source_lang,
                "tl": "ko",
                "dt": "t",
                "q": text,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=10,
        )
        if resp.ok:
            data = resp.json()
            translated = "".join(
                seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]
            ).strip()
            if translated:
                time.sleep(0.2)
                return translated, True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] gtx translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    # 2) MyMemory fallback
    try:
        lang_map = {"en": "en-US", "ja": "ja-JP"}
        mm_source = lang_map.get(source_lang, source_lang)
        translated = MyMemoryTranslator(source=mm_source, target="ko-KR").translate(text)
        if translated and translated.strip():
            time.sleep(0.2)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] MyMemory translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    # 3) deep-translator GoogleTranslator fallback
    try:
        translated = GoogleTranslator(source=source_lang, target="ko").translate(text)
        if translated and translated.strip():
            time.sleep(0.25)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] GoogleTranslator failed ({source_lang}->ko): {exc}", file=sys.stderr)

    return text, False


def fetch_feed_entries(
    feed_cfg: dict[str, str], now_utc: datetime, limit: int = 20
) -> list[dict[str, Any]]:
    """Fetch, filter, and score RSS entries from a single feed."""
    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(feed_cfg["url"], headers=headers, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)

    entries: list[dict[str, Any]] = []
    for rank, item in enumerate(parsed.entries[:limit]):
        raw_title = (item.get("title") or "").strip()
        link = (item.get("link") or "").strip()
        if not raw_title or not link:
            continue

        source = ""
        if isinstance(item.get("source"), dict):
            source = (item["source"].get("title") or "").strip()
        clean_title, extracted_source = split_title_and_source(
            raw_title, source or feed_cfg["default_source"]
        )
        final_source = source or extracted_source

        if is_noise_headline(clean_title):
            continue

        pub_dt = parse_published_dt(item)
        if pub_dt is not None:
            age_hours = (now_utc - pub_dt).total_seconds() / 3600
            if age_hours > MAX_ARTICLE_AGE_HOURS:
                continue

        category, score = classify_and_score(clean_title, final_source, rank)
        entries.append(
            {
                "title": clean_title,
                "display_title": clean_title,
                "translated": False,
                "link": link,
                "source": final_source,
                "lang": feed_cfg["lang"],
                "category": category,
                "score": score,
                "published_dt": pub_dt,
                "age_label": format_relative_time(pub_dt, now_utc),
                "feed_rank": rank,
            }
        )
    return entries


def collect_league_news(
    league: str,
    now_utc: datetime,
    max_items: int = 8,
    min_score: int = 2,
) -> list[dict[str, Any]]:
    """Collect deduplicated, importance-filtered news entries for a league."""
    feeds = LEAGUE_FEEDS[league]["feeds"]
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    candidates: list[dict[str, Any]] = []

    for feed_idx, feed_cfg in enumerate(feeds):
        try:
            entries = fetch_feed_entries(feed_cfg, now_utc=now_utc, limit=20)
        except Exception as exc:  # noqa: BLE001
            print(
                f"[WARN] Failed to fetch {league} feed ({feed_cfg['url']}): {exc}",
                file=sys.stderr,
            )
            continue

        for entry in entries:
            norm = normalize_title(entry["title"])
            if entry["link"] in seen_links or (norm and norm in seen_titles):
                continue
            seen_links.add(entry["link"])
            if norm:
                seen_titles.add(norm)
            entry["primary_bonus"] = 1 if feed_idx == 0 else 0
            candidates.append(entry)

    candidates.sort(
        key=lambda x: (
            x["score"] + x["primary_bonus"],
            x["published_dt"].timestamp() if x["published_dt"] else 0.0,
            -x["feed_rank"],
        ),
        reverse=True,
    )

    important = [item for item in candidates if item["score"] >= min_score]
    selected = important[:max_items] if important else candidates[: min(3, max_items)]

    # Translate foreign headlines once so Telegram and Web Dashboard share results.
    for item in selected:
        display_title, was_translated = translate_to_korean(item["title"], item["lang"])
        item["display_title"] = display_title
        item["translated"] = was_translated

    return selected


def fetch_mlb_official_scores(now_utc: datetime) -> list[dict[str, Any]]:
    """Fetch official MLB games/scores (Spring Training, Regular, Postseason) via MLB Stats API."""
    now_et = now_utc.astimezone(US_ET)
    dates_to_check = [
        (now_et - timedelta(days=1)).strftime("%Y-%m-%d"),
        now_et.strftime("%Y-%m-%d"),
    ]
    game_type_labels = {
        "S": "시범",
        "E": "연습",
        "R": "정규",
        "F": "WC",
        "D": "DS",
        "L": "CS",
        "W": "WS",
    }
    status_map = {
        "Final": "종료",
        "Game Over": "종료",
        "Completed Early": "종료",
        "In Progress": "진행중",
        "Scheduled": "예정",
        "Pre-Game": "경기전",
        "Warmup": "워밍업",
        "Postponed": "연기",
        "Cancelled": "취소",
    }

    games: list[dict[str, Any]] = []
    seen_pks: set[int] = set()

    for date_str in dates_to_check:
        try:
            resp = requests.get(
                "https://statsapi.mlb.com/api/v1/schedule",
                params={"sportId": 1, "date": date_str},
                headers={"User-Agent": USER_AGENT},
                timeout=12,
            )
            if not resp.ok:
                continue
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] MLB Stats API fetch failed ({date_str}): {exc}", file=sys.stderr)
            continue

        for date_block in payload.get("dates", []):
            for g in date_block.get("games", []):
                pk = g.get("gamePk")
                if pk in seen_pks:
                    continue
                seen_pks.add(pk)

                away = g.get("teams", {}).get("away", {})
                home = g.get("teams", {}).get("home", {})
                away_name = away.get("team", {}).get("name", "AWAY")
                home_name = home.get("team", {}).get("name", "HOME")
                away_score = away.get("score")
                home_score = home.get("score")
                raw_status = g.get("status", {}).get("detailedState", "")
                status_ko = status_map.get(raw_status, raw_status or "예정")
                gtype = game_type_labels.get(g.get("gameType", ""), "")

                games.append(
                    {
                        "date": date_str,
                        "game_type": gtype,
                        "away_team": away_name.split()[-1],
                        "home_team": home_name.split()[-1],
                        "away_score": away_score,
                        "home_score": home_score,
                        "status": status_ko,
                    }
                )

    return games[:12]


def shorten_for_telegram(title: str, max_chars: int = 62) -> str:
    """Keep Telegram headlines crisp and scannable on mobile screens."""
    cleaned = re.sub(r"\s+", " ", title).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + "…"


def render_league_card(league: str, items: list[dict[str, Any]]) -> str:
    """Render a league as an expandable Telegram blockquote card with separate link tag."""
    cfg = LEAGUE_FEEDS[league]
    header = f"{cfg['flag']} <b>{cfg['title']}</b>  <code>{len(items)}건</code>"

    if not items:
        return f"{header}\n<blockquote>선별된 주요 뉴스가 없습니다.</blockquote>"

    body_lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        safe_title = html.escape(shorten_for_telegram(item["display_title"]))
        safe_link = html.escape(item["link"], quote=True)
        safe_source = html.escape(item["source"])
        safe_cat = html.escape(item["category"])

        meta_parts = [safe_source]
        if item["translated"]:
            meta_parts.append("번역")
        if item["age_label"]:
            meta_parts.append(item["age_label"])
        meta_str = " · ".join(meta_parts)

        body_lines.append(
            f'<b>{idx:02d}</b> <b>[{safe_cat}]</b> {safe_title} <a href="{safe_link}">[기사↗]</a>\n'
            f"└ <i>{meta_str}</i>"
        )

    card_body = "\n".join(body_lines)
    return f"{header}\n<blockquote expandable>{card_body}</blockquote>"


def build_dashboard_sections(
    news_by_league: dict[str, list[dict[str, Any]]],
    now_kst: datetime,
) -> list[str]:
    """Build structured HTML sections (header + expandable league cards + footer)."""
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    date_str = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")
    total_count = sum(len(items) for items in news_by_league.values())
    counts_bar = (
        f"KBO {len(news_by_league['KBO'])} · "
        f"MLB {len(news_by_league['MLB'])} · "
        f"NPB {len(news_by_league['NPB'])}"
    )

    header = (
        "⚾ <b>BASEBALL DAILY BRIEFING</b>\n"
        f"<code>{date_str} │ 총 {total_count}건 ({counts_bar})</code>"
    )
    cards = [
        render_league_card(league, news_by_league[league])
        for league in ("KBO", "MLB", "NPB")
    ]
    footer = "<i>※ 각 리그 카드를 탭하면 전체 기사가 펼쳐집니다 (매일 07:00 KST)</i>"
    return [header, *cards, footer]


def summarize_with_gemini(
    news_by_league: dict[str, list[dict[str, Any]]],
    now_kst: datetime,
    api_key: str,
    model: str = "gemini-4-hydrogen",
) -> str:
    """Use Gemini API (google-genai) to curate and summarize into expandable cards."""
    from google import genai

    client = genai.Client(api_key=api_key)
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    date_str = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")

    payload_lines: list[str] = []
    for league in ("KBO", "MLB", "NPB"):
        payload_lines.append(f"=== {league} ===")
        items = news_by_league[league]
        if not items:
            payload_lines.append("(수집된 기사 없음)")
            continue
        for idx, item in enumerate(items, start=1):
            payload_lines.append(
                f"{idx}. [{item['lang']}] [{item['category']}] 제목: {item['title']} "
                f"| 출처: {item['source']} | 시간: {item['age_label'] or '최근'} | 링크: {item['link']}"
            )
        payload_lines.append("")

    system_instruction = (
        "당신은 한국 야구팬을 위한 전문 스포츠 뉴스 에디터입니다. "
        "주어진 KBO, MLB, NPB 최신 기사 목록에서 중요도가 낮거나 중복되는 기사는 제외하고, "
        "각 리그별 핵심 뉴스만 최대 8건까지 선별해 텔레그램 HTML 카드 대시보드로 작성하세요.\n"
        "규칙:\n"
        "1. 허용되는 HTML 태그만 사용: <b>, <i>, <code>, <blockquote expandable>, <a href=\"...\">\n"
        "2. 각 리그 목록 전체는 반드시 <blockquote expandable>...</blockquote >로 감싸기\n"
        "3. 제목은 일반 텍스트로 깔끔하게 30자 이내로 요약하고, 끝에만 <a href=\"URL\">[기사↗]</a> 링크 추가\n"
        "4. 각 항목 형식: `<b>01</b> <b>[이적]</b> 핵심 요약 문장 <a href=\"URL\">[기사↗]</a>\\n└ <i>출처 · 번역 · 시간</i>`\n"
        "5. 기사에 없는 사실을 지어내지 말 것"
    )

    prompt = (
        f"현재 시각: {date_str}\n"
        "아래 기사 목록으로 오늘의 텔레그램 야구 뉴스 대시보드를 작성해 주세요.\n\n"
        + "\n".join(payload_lines)
    )

    interaction = client.interactions.create(
        model=model,
        system_instruction=system_instruction,
        input=prompt,
        store=False,
    )
    text = (interaction.output_text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response.")
    return text


def export_web_dashboard_data(
    news_by_league: dict[str, list[dict[str, Any]]],
    mlb_scores: list[dict[str, Any]],
    now_kst: datetime,
    output_path: Path = DEFAULT_DATA_OUTPUT,
) -> None:
    """Export collected news and official scores as JSON for GitHub Pages dashboard."""
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    updated_label = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")

    leagues_payload: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        leagues_payload[league] = [
            {
                "title": item["display_title"],
                "original_title": item["title"] if item["translated"] else "",
                "link": item["link"],
                "source": item["source"],
                "category": item["category"],
                "translated": item["translated"],
                "age_label": item["age_label"],
                "published_iso": (
                    item["published_dt"].astimezone(KST).isoformat()
                    if item["published_dt"]
                    else ""
                ),
            }
            for item in news_by_league[league]
        ]

    payload = {
        "updated_kst": updated_label,
        "updated_iso": now_kst.isoformat(),
        "counts": {lg: len(leagues_payload[lg]) for lg in ("KBO", "MLB", "NPB")},
        "leagues": leagues_payload,
        "scores": {
            "MLB": mlb_scores,
            "KBO": [],
            "NPB": [],
        },
        "portals": PORTAL_LINKS,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def visible_length(html_text: str) -> int:
    """Calculate approximate Telegram rendered text length (excluding HTML tags)."""
    without_tags = re.sub(r"<[^>]+>", "", html_text)
    return len(html.unescape(without_tags))


def pack_sections(sections: list[str], max_visible: int = TELEGRAM_VISIBLE_MAX) -> list[str]:
    """Pack complete HTML sections into Telegram messages without splitting cards."""
    messages: list[str] = []
    current: list[str] = []
    current_len = 0

    for section in sections:
        sec_len = visible_length(section) + 2
        if current and current_len + sec_len > max_visible:
            messages.append("\n\n".join(current))
            current = [section]
            current_len = sec_len
        else:
            current.append(section)
            current_len += sec_len

    if current:
        messages.append("\n\n".join(current))

    return messages


def build_portal_keyboard(dashboard_url: str) -> dict[str, Any]:
    """Create the requested 6-button (2x3) inline keyboard."""
    return {
        "inline_keyboard": [
            [
                {"text": "📊 웹대시보드", "url": dashboard_url},
                {"text": "📈 스탯티즈", "url": PORTAL_LINKS["statiz"]},
                {"text": "⚾ 네이버스포츠", "url": PORTAL_LINKS["naver"]},
            ],
            [
                {"text": "🇰🇷 KBO공식", "url": PORTAL_LINKS["kbo"]},
                {"text": "🇺🇸 MLB공식", "url": PORTAL_LINKS["mlb"]},
                {"text": "🇯🇵 NPB공식", "url": PORTAL_LINKS["npb"]},
            ],
        ]
    }


def send_telegram_messages(
    bot_token: str, chat_id: str, messages: list[str], dashboard_url: str
) -> None:
    """Send one or more dashboard card messages to Telegram (HTML parse mode)."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    keyboard = build_portal_keyboard(dashboard_url)

    for idx, text in enumerate(messages):
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if idx == len(messages) - 1:
            payload["reply_markup"] = keyboard

        resp = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        if not resp.ok:
            raise RuntimeError(
                f"Telegram API error ({resp.status_code}): {resp.text}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect daily KBO, MLB, and NPB news for Telegram & Web Dashboard."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Collect news and update docs/data.json without sending to Telegram.",
    )
    parser.add_argument(
        "--max-per-league",
        type=int,
        default=8,
        help="Maximum important headlines per league (default: 8).",
    )
    args = parser.parse_args()

    load_local_env()

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
    dashboard_url = os.getenv("DASHBOARD_URL", DEFAULT_DASHBOARD_URL).strip()

    if not args.dry_run and (not bot_token or not chat_id):
        print(
            "[ERROR] TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables are required.",
            file=sys.stderr,
        )
        return 1

    now_utc = datetime.now(timezone.utc)
    now_kst = now_utc.astimezone(KST)
    use_ai = bool(gemini_api_key)

    news_by_league: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        news_by_league[league] = collect_league_news(
            league,
            now_utc=now_utc,
            max_items=args.max_per_league,
        )

    mlb_scores = fetch_mlb_official_scores(now_utc)
    export_web_dashboard_data(news_by_league, mlb_scores, now_kst)

    if use_ai:
        try:
            ai_message = summarize_with_gemini(
                news_by_league,
                now_kst=now_kst,
                api_key=gemini_api_key,
                model=gemini_model,
            )
            messages = [ai_message]
        except Exception as exc:  # noqa: BLE001
            print(
                f"[WARN] Gemini summary failed, falling back to card dashboard: {exc}",
                file=sys.stderr,
            )
            messages = pack_sections(build_dashboard_sections(news_by_league, now_kst))
    else:
        messages = pack_sections(build_dashboard_sections(news_by_league, now_kst))

    if args.dry_run:
        for i, msg in enumerate(messages, start=1):
            print(f"--- MESSAGE {i} (visible={visible_length(msg)} chars) ---")
            print(msg)
        return 0

    send_telegram_messages(bot_token, chat_id, messages, dashboard_url=dashboard_url)
    counts = ", ".join(f"{lg}={len(items)}" for lg, items in news_by_league.items())
    print(
        f"[OK] Sent baseball card dashboard ({counts}, mlb_scores={len(mlb_scores)}) "
        f"for {now_kst.strftime('%Y-%m-%d')}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
