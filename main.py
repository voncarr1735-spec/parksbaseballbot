"""Daily KBO, MLB, and NPB news dashboard collector and Telegram notifier."""

from __future__ import annotations

import argparse
import html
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
WEEKDAYS_KO = ("월", "화", "수", "목", "금", "토", "일")
TELEGRAM_MAX_LENGTH = 4000
REQUEST_TIMEOUT = 20
USER_AGENT = "BaseballNewsBot/2.0 (+https://github.com)"

# RSS feed definitions per league.
# MLB and NPB prioritize original-language feeds (English / Japanese) so major
# local stories are always captured and translated into Korean.
LEAGUE_FEEDS: dict[str, dict[str, Any]] = {
    "KBO": {
        "flag": "🇰🇷",
        "title": "KBO 리그",
        "portal_url": "https://www.koreabaseball.com/",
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
        "portal_url": "https://www.mlb.com/news",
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
        "portal_url": "https://npb.jp/",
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


def translate_to_korean(text: str, source_lang: str) -> tuple[str, bool]:
    """Translate non-Korean text into Korean with multi-provider fallback."""
    if source_lang == "ko" or contains_korean(text):
        return text, False

    # 1) Google Translate gtx endpoint (lightweight JSON, works well on GitHub runners)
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
                time.sleep(0.25)
                return translated, True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] gtx translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    # 2) MyMemory fallback (independent server, avoids Google runner IP rate-limits)
    try:
        lang_map = {"en": "en-US", "ja": "ja-JP"}
        mm_source = lang_map.get(source_lang, source_lang)
        translated = MyMemoryTranslator(source=mm_source, target="ko-KR").translate(text)
        if translated and translated.strip():
            time.sleep(0.25)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] MyMemory translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    # 3) deep-translator GoogleTranslator final fallback
    try:
        translated = GoogleTranslator(source=source_lang, target="ko").translate(text)
        if translated and translated.strip():
            time.sleep(0.3)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] GoogleTranslator failed ({source_lang}->ko): {exc}", file=sys.stderr)

    return text, False


def fetch_feed_entries(feed_cfg: dict[str, str], limit: int = 10) -> list[dict[str, Any]]:
    """Fetch and parse RSS entries from a single feed."""
    headers = {"User-Agent": USER_AGENT}
    resp = requests.get(feed_cfg["url"], headers=headers, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)

    entries: list[dict[str, Any]] = []
    for item in parsed.entries[:limit]:
        raw_title = (item.get("title") or "").strip()
        link = (item.get("link") or "").strip()
        source = ""
        if isinstance(item.get("source"), dict):
            source = (item["source"].get("title") or "").strip()
        clean_title, extracted_source = split_title_and_source(
            raw_title, source or feed_cfg["default_source"]
        )
        if clean_title and link:
            entries.append(
                {
                    "title": clean_title,
                    "link": link,
                    "source": source or extracted_source,
                    "lang": feed_cfg["lang"],
                    "translated": False,
                }
            )
    return entries


def collect_league_news(league: str, max_items: int = 5) -> list[dict[str, Any]]:
    """Collect deduplicated news entries for a given league."""
    feeds = LEAGUE_FEEDS[league]["feeds"]
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    collected: list[dict[str, Any]] = []

    for feed_cfg in feeds:
        try:
            entries = fetch_feed_entries(feed_cfg, limit=max_items * 2)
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
            collected.append(entry)
            if len(collected) >= max_items:
                return collected

    return collected


def build_dashboard_digest(
    news_by_league: dict[str, list[dict[str, Any]]],
    now_kst: datetime,
    max_per_league: int = 5,
) -> str:
    """Translate foreign headlines and build a structured Telegram HTML dashboard."""
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    date_str = now_kst.strftime(f"%Y-%m-%d ({weekday}) %H:%M KST")

    counts = {
        league: min(len(items), max_per_league)
        for league, items in news_by_league.items()
    }
    divider = "━━━━━━━━━━━━━━━━━━"

    lines = [
        "⚾ <b>야구 일일 뉴스 대시보드</b>",
        f"📅 {date_str}",
        f"📊 <code>KBO {counts['KBO']}건 │ MLB {counts['MLB']}건 │ NPB {counts['NPB']}건</code>",
    ]

    for league in ("KBO", "MLB", "NPB"):
        cfg = LEAGUE_FEEDS[league]
        items = news_by_league[league][:max_per_league]
        lines.extend(["", divider, f"{cfg['flag']} <b>{cfg['title']}</b>"])

        if not items:
            lines.append("• 최근 24시간 내 수집된 주요 뉴스가 없습니다.")
            continue

        for idx, item in enumerate(items, start=1):
            display_title, was_translated = translate_to_korean(
                item["title"], item["lang"]
            )
            safe_title = html.escape(display_title)
            safe_link = html.escape(item["link"], quote=True)
            safe_source = html.escape(item["source"])
            tag = f"{safe_source} · 번역" if was_translated else safe_source
            lines.append(f'{idx}. <a href="{safe_link}">{safe_title}</a> <i>({tag})</i>')

    lines.extend(["", divider, "💡 <i>매일 오전 7시(KST) 자동 업데이트</i>"])
    return "\n".join(lines).strip()


def summarize_with_gemini(
    news_by_league: dict[str, list[dict[str, Any]]],
    now_kst: datetime,
    api_key: str,
    model: str = "gemini-4-hydrogen",
) -> str:
    """Use Gemini API (google-genai) to translate, curate, and summarize into a dashboard."""
    from google import genai

    client = genai.Client(api_key=api_key)
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    date_str = now_kst.strftime(f"%Y-%m-%d ({weekday}) %H:%M KST")

    payload_lines: list[str] = []
    for league in ("KBO", "MLB", "NPB"):
        payload_lines.append(f"=== {league} ===")
        items = news_by_league[league]
        if not items:
            payload_lines.append("(수집된 기사 없음)")
            continue
        for idx, item in enumerate(items, start=1):
            payload_lines.append(
                f"{idx}. [{item['lang']}] 제목: {item['title']} | 출처: {item['source']} | 링크: {item['link']}"
            )
        payload_lines.append("")

    system_instruction = (
        "당신은 한국 야구팬을 위한 전문 스포츠 뉴스 에디터입니다. "
        "주어진 KBO, MLB, NPB 최신 기사 목록을 분석해 중복을 제거하고, "
        "각 리그별 가장 중요한 핵심 뉴스 4~5건을 선별해 텔레그램 HTML 대시보드 형식으로 작성하세요.\n"
        "규칙:\n"
        "1. 허용되는 HTML 태그만 사용: <b>, <i>, <code>, <a href=\"...\"> (마크다운 **, ## 사용 금지)\n"
        "2. 영어(en)와 일본어(ja) 기사는 반드시 자연스러운 한국어로 번역·요약하고 출처 뒤에 '· 번역' 표기\n"
        "3. 섹션 구분선으로 `━━━━━━━━━━━━━━━━━━` 사용\n"
        "4. 각 항목은 번호(1. 2. 3...) + 핵심 요약 + 원문 링크(<a href=\"URL\">제목</a>) 형태로 간결하게 작성\n"
        "5. 기사에 없는 사실을 지어내지 말 것\n"
        "6. 전체 길이는 3600자 이내로 유지"
    )

    prompt = (
        f"현재 시각: {date_str}\n"
        "아래 기사 목록으로 오늘의 텔레그램 야구 뉴스 대시보드를 작성해 주세요.\n"
        "상단 헤더:\n"
        "⚾ <b>야구 일일 뉴스 대시보드</b>\n"
        f"📅 {date_str}\n"
        "섹션 헤더는 `🇰🇷 <b>KBO 리그</b>`, `🇺🇸 <b>MLB 메이저리그</b>`, `🇯🇵 <b>NPB 일본프로야구</b>`로 구분해 주세요.\n\n"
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


def build_portal_keyboard() -> dict[str, Any]:
    """Create inline keyboard buttons for quick access to league portals."""
    return {
        "inline_keyboard": [
            [
                {"text": "🇰🇷 KBO 공식", "url": LEAGUE_FEEDS["KBO"]["portal_url"]},
                {"text": "🇺🇸 MLB 뉴스", "url": LEAGUE_FEEDS["MLB"]["portal_url"]},
                {"text": "🇯🇵 NPB 공식", "url": LEAGUE_FEEDS["NPB"]["portal_url"]},
            ]
        ]
    }


def split_message(text: str, max_length: int = TELEGRAM_MAX_LENGTH) -> list[str]:
    """Split a long Telegram message cleanly on line boundaries."""
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines():
        line_len = len(line) + 1
        if current_lines and current_len + line_len > max_length:
            chunks.append("\n".join(current_lines))
            current_lines = [line]
            current_len = line_len
        else:
            current_lines.append(line)
            current_len += line_len

    if current_lines:
        chunks.append("\n".join(current_lines))

    return chunks


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    """Send a dashboard message to Telegram using Bot API (HTML parse mode)."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    chunks = split_message(text)
    keyboard = build_portal_keyboard()

    for idx, chunk in enumerate(chunks):
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if idx == len(chunks) - 1:
            payload["reply_markup"] = keyboard

        resp = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        if not resp.ok:
            raise RuntimeError(
                f"Telegram API error ({resp.status_code}): {resp.text}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect daily KBO, MLB, and NPB news and send a Telegram dashboard."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Collect and format news without sending to Telegram.",
    )
    parser.add_argument(
        "--max-per-league",
        type=int,
        default=5,
        help="Maximum headlines per league in standard mode (default: 5).",
    )
    args = parser.parse_args()

    load_local_env()

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()

    if not args.dry_run and (not bot_token or not chat_id):
        print(
            "[ERROR] TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables are required.",
            file=sys.stderr,
        )
        return 1

    now_kst = datetime.now(KST)
    use_ai = bool(gemini_api_key)

    news_by_league: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        news_by_league[league] = collect_league_news(
            league,
            max_items=12 if use_ai else args.max_per_league,
        )

    if use_ai:
        try:
            message = summarize_with_gemini(
                news_by_league,
                now_kst=now_kst,
                api_key=gemini_api_key,
                model=gemini_model,
            )
        except Exception as exc:  # noqa: BLE001
            print(
                f"[WARN] Gemini summary failed, falling back to translated dashboard: {exc}",
                file=sys.stderr,
            )
            message = build_dashboard_digest(
                news_by_league,
                now_kst=now_kst,
                max_per_league=args.max_per_league,
            )
    else:
        message = build_dashboard_digest(
            news_by_league,
            now_kst=now_kst,
            max_per_league=args.max_per_league,
        )

    if args.dry_run:
        print(message)
        return 0

    send_telegram_message(bot_token, chat_id, message)
    print(f"[OK] Sent daily baseball dashboard for {now_kst.strftime('%Y-%m-%d')} to Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
