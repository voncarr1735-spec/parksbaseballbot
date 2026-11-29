"""Daily KBO, MLB, and NPB news collector, official YouTube RSS fetcher, Telegram card bot, and Web Dashboard builder."""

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
from urllib.parse import quote_plus

import feedparser
import requests
from deep_translator import GoogleTranslator, MyMemoryTranslator

KST = timezone(timedelta(hours=9))
US_ET = timezone(timedelta(hours=-5))
WEEKDAYS_KO = ("월", "화", "수", "목", "금", "토", "일")
TELEGRAM_VISIBLE_MAX = 3600
REQUEST_TIMEOUT = 20
MAX_ARTICLE_AGE_HOURS = 36
MAX_VIDEO_AGE_DAYS = 7
USER_AGENT = "BaseballNewsBot/5.0 (+https://github.com)"

DEFAULT_DASHBOARD_URL = "https://voncarr1735-spec.github.io/parksbaseballbot/"
TEAMS_CATALOG_PATH = Path("docs/teams.json")
FAVORITES_PATH = Path("docs/favorites.json")
DEFAULT_DATA_OUTPUT = Path("docs/data.json")

# Official league fallback YouTube handles (used when no favorite team is set for a league).
LEAGUE_OFFICIAL_YOUTUBE: dict[str, dict[str, str]] = {
    "KBO": {"name": "KBO 공식", "handle": "@KBO_official", "lang": "ko"},
    "MLB": {"name": "MLB 공식", "handle": "@mlb", "lang": "en"},
    "NPB": {"name": "퍼시픽리그 TV", "handle": "@PacificLeagueTV", "lang": "ja"},
}

PORTAL_LINKS: dict[str, str] = {
    "dashboard": DEFAULT_DASHBOARD_URL,
    "statiz": "https://statiz.co.kr/",
    "naver": "https://m.sports.naver.com/kbaseball/index",
    "kbo": "https://www.koreabaseball.com/",
    "mlb": "https://www.mlb.com/news",
    "npb": "https://npb.jp/",
}

LEAGUE_FEEDS: dict[str, dict[str, Any]] = {
    "KBO": {
        "flag": "🇰🇷",
        "title": "KBO 리그",
        "lang": "ko",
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
        "lang": "en",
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
        "lang": "ja",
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


def load_teams_catalog(path: Path = TEAMS_CATALOG_PATH) -> dict[str, list[dict[str, Any]]]:
    """Load the 52-team catalog (KBO 10, MLB 30, NPB 12)."""
    if not path.exists():
        return {"KBO": [], "MLB": [], "NPB": []}
    return json.loads(path.read_text(encoding="utf-8"))


def index_teams(catalog: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Create a lookup map from team ID -> team object with league field."""
    by_id: dict[str, dict[str, Any]] = {}
    for league, teams in catalog.items():
        for team in teams:
            entry = dict(team)
            entry["league"] = league
            by_id[team["id"]] = entry
    return by_id


def load_and_sync_favorites(
    team_index: dict[str, dict[str, Any]],
    override_raw: str | None = None,
    path: Path = FAVORITES_PATH,
) -> list[str]:
    """Resolve favorite team IDs from dispatch override, env var, or docs/favorites.json."""
    if override_raw is not None:
        cleaned_raw = override_raw.strip()
        if cleaned_raw == "__CLEAR__":
            favs: list[str] = []
        else:
            favs = [
                tid.strip()
                for tid in cleaned_raw.split(",")
                if tid.strip() in team_index
            ]
        # Persist synced favorite teams for future scheduled 07:00 KST runs.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"favorite_teams": favs}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return favs

    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8")).get("favorite_teams", [])
            valid = [tid for tid in saved if tid in team_index]
            if valid:
                return valid
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Failed to read {path}: {exc}", file=sys.stderr)

    env_favs = os.getenv("FAVORITE_TEAMS", "").strip()
    if env_favs:
        return [tid.strip() for tid in env_favs.split(",") if tid.strip() in team_index]

    return []


def match_teams_in_text(text: str, league_teams: list[dict[str, Any]]) -> list[str]:
    """Return IDs of teams whose keywords appear in the given headline."""
    matched: list[str] = []
    lowered = text.lower()
    for team in league_teams:
        for kw in team.get("keywords", []):
            if kw.isascii():
                if re.search(rf"\b{re.escape(kw.lower())}\b", lowered):
                    matched.append(team["id"])
                    break
            else:
                if kw in text:
                    matched.append(team["id"])
                    break
    return matched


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
                time.sleep(0.18)
                return translated, True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] gtx translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    try:
        lang_map = {"en": "en-US", "ja": "ja-JP"}
        mm_source = lang_map.get(source_lang, source_lang)
        translated = MyMemoryTranslator(source=mm_source, target="ko-KR").translate(text)
        if translated and translated.strip():
            time.sleep(0.18)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] MyMemory translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    try:
        translated = GoogleTranslator(source=source_lang, target="ko").translate(text)
        if translated and translated.strip():
            time.sleep(0.22)
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] GoogleTranslator failed ({source_lang}->ko): {exc}", file=sys.stderr)

    return text, False


def fetch_feed_entries(
    feed_cfg: dict[str, str],
    now_utc: datetime,
    league_teams: list[dict[str, Any]],
    limit: int = 20,
    forced_team_id: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch, filter, score, and tag RSS entries from a single feed."""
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
        team_ids = match_teams_in_text(clean_title, league_teams)
        if forced_team_id and forced_team_id not in team_ids:
            team_ids.append(forced_team_id)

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
                "team_ids": team_ids,
                "is_favorite": False,
                "published_dt": pub_dt,
                "age_label": format_relative_time(pub_dt, now_utc),
                "feed_rank": rank,
            }
        )
    return entries


def build_team_rss_feed(team: dict[str, Any], league: str) -> dict[str, str]:
    """Build a Google News RSS query URL specifically for a favorite team."""
    query = quote_plus(f"{team['name']} 야구 when:2d")
    if league == "MLB":
        query = quote_plus(f"{team['name']} MLB when:2d")
    elif league == "NPB":
        query = quote_plus(f"{team['name']} NPB when:2d")
    return {
        "url": f"https://news.google.com/rss/search?q={query}&hl=ko&gl=KR&ceid=KR:ko",
        "lang": "ko",
        "default_source": "국내언론",
    }


def collect_league_news(
    league: str,
    now_utc: datetime,
    league_teams: list[dict[str, Any]],
    favorite_ids: set[str],
    max_items: int = 8,
    min_score: int = 2,
) -> list[dict[str, Any]]:
    """Collect deduplicated, importance-filtered news entries with favorite-team boost."""
    feeds = list(LEAGUE_FEEDS[league]["feeds"])
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    candidates: list[dict[str, Any]] = []

    for feed_idx, feed_cfg in enumerate(feeds):
        try:
            entries = fetch_feed_entries(
                feed_cfg, now_utc=now_utc, league_teams=league_teams, limit=20
            )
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

    # Fetch extra targeted news for favorite teams in this league (up to 4 teams)
    fav_teams_in_league = [t for t in league_teams if t["id"] in favorite_ids][:4]
    for team in fav_teams_in_league:
        team_feed = build_team_rss_feed(team, league)
        try:
            team_entries = fetch_feed_entries(
                team_feed,
                now_utc=now_utc,
                league_teams=league_teams,
                limit=6,
                forced_team_id=team["id"],
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Team feed failed ({team['id']}): {exc}", file=sys.stderr)
            continue

        for entry in team_entries:
            norm = normalize_title(entry["title"])
            if entry["link"] in seen_links or (norm and norm in seen_titles):
                continue
            seen_links.add(entry["link"])
            if norm:
                seen_titles.add(norm)
            entry["primary_bonus"] = 0
            candidates.append(entry)

    # Mark favorite-team matches and boost their priority
    for entry in candidates:
        if any(tid in favorite_ids for tid in entry["team_ids"]):
            entry["is_favorite"] = True

    candidates.sort(
        key=lambda x: (
            1 if x["is_favorite"] else 0,
            x["score"] + x["primary_bonus"],
            x["published_dt"].timestamp() if x["published_dt"] else 0.0,
            -x["feed_rank"],
        ),
        reverse=True,
    )

    important = [
        item for item in candidates if item["is_favorite"] or item["score"] >= min_score
    ]
    selected = important[:max_items] if important else candidates[: min(3, max_items)]

    for item in selected:
        display_title, was_translated = translate_to_korean(item["title"], item["lang"])
        item["display_title"] = display_title
        item["translated"] = was_translated
        # Re-match teams on translated Korean title as well for accurate filtering
        extra_teams = match_teams_in_text(display_title, league_teams)
        for tid in extra_teams:
            if tid not in item["team_ids"]:
                item["team_ids"].append(tid)
        if any(tid in favorite_ids for tid in item["team_ids"]):
            item["is_favorite"] = True

    return selected


def resolve_youtube_channel_id(handle: str) -> str | None:
    """Resolve a public official YouTube @handle to its UC... channel ID."""
    clean_handle = handle if handle.startswith("@") else f"@{handle}"
    url = f"https://www.youtube.com/{clean_handle}"
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=12,
        )
        if not resp.ok:
            return None
        text = resp.text
        for pattern in (
            r'https://www\.youtube\.com/channel/(UC[0-9A-Za-z_-]{20,})',
            r'"externalId":"(UC[0-9A-Za-z_-]{20,})"',
            r'"channelId":"(UC[0-9A-Za-z_-]{20,})"',
        ):
            match = re.search(pattern, text)
            if match:
                return match.group(1)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Failed to resolve YouTube handle {clean_handle}: {exc}", file=sys.stderr)
    return None


def fetch_official_youtube_videos(
    channel_name: str,
    handle: str,
    lang: str,
    now_utc: datetime,
    channel_id: str | None = None,
    team_id: str | None = None,
    limit: int = 1,
    max_age_days: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch latest videos from YouTube's official public Atom RSS feed."""
    resolved_id = channel_id or resolve_youtube_channel_id(handle)
    if not resolved_id:
        return []

    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={resolved_id}"
    try:
        resp = requests.get(rss_url, headers={"User-Agent": USER_AGENT}, timeout=12)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] YouTube RSS fetch failed ({handle}): {exc}", file=sys.stderr)
        return []

    videos: list[dict[str, Any]] = []
    for item in parsed.entries[: limit * 3]:
        title = (item.get("title") or "").strip()
        link = (item.get("link") or "").strip()
        video_id = (item.get("yt_videoid") or "").strip()
        if not title or not link:
            continue

        pub_dt = parse_published_dt(item)
        if max_age_days is not None and pub_dt is not None:
            age_days = (now_utc - pub_dt).total_seconds() / 86400
            if age_days > max_age_days:
                continue

        display_title, was_translated = translate_to_korean(title, lang)
        thumb = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else ""
        videos.append(
            {
                "title": display_title,
                "original_title": title if was_translated else "",
                "link": link,
                "channel": channel_name,
                "handle": handle,
                "team_id": team_id or "",
                "thumbnail": thumb,
                "translated": was_translated,
                "age_label": format_relative_time(pub_dt, now_utc),
                "published_ts": pub_dt.timestamp() if pub_dt else 0.0,
            }
        )
        if len(videos) >= limit:
            break

    return videos


def collect_league_youtube(
    league: str,
    league_teams: list[dict[str, Any]],
    favorite_ids: set[str],
    now_utc: datetime,
) -> list[dict[str, Any]]:
    """Collect latest official YouTube videos per league.

    - KBO: Always fetches the most recent video from ALL 10 KBO clubs.
    - NPB: Fetches the most recent video from clubs with verified official channel IDs.
    - MLB: Fetches latest videos from favorite MLB clubs (if any) plus @mlb official.
    """
    lang = LEAGUE_FEEDS[league]["lang"]
    videos: list[dict[str, Any]] = []

    if league == "KBO":
        # Collect #1 latest video from every single one of the 10 KBO clubs.
        for team in league_teams:
            videos.extend(
                fetch_official_youtube_videos(
                    channel_name=team["name"],
                    handle=team.get("youtube_handle", ""),
                    channel_id=team.get("youtube_channel_id"),
                    lang="ko",
                    now_utc=now_utc,
                    team_id=team["id"],
                    limit=1,
                    max_age_days=None,
                )
            )
        videos.sort(
            key=lambda v: (1 if v["team_id"] in favorite_ids else 0, v["published_ts"]),
            reverse=True,
        )
        return videos[:10]

    if league == "NPB":
        target_teams = [t for t in league_teams if t.get("youtube_channel_id")]
        for team in target_teams:
            videos.extend(
                fetch_official_youtube_videos(
                    channel_name=team["name"],
                    handle=team.get("youtube_handle", ""),
                    channel_id=team.get("youtube_channel_id"),
                    lang="ja",
                    now_utc=now_utc,
                    team_id=team["id"],
                    limit=1,
                    max_age_days=None,
                )
            )
        videos.sort(
            key=lambda v: (1 if v["team_id"] in favorite_ids else 0, v["published_ts"]),
            reverse=True,
        )
        return videos[:10]

    # MLB: favorite clubs + official @mlb channel
    fav_teams = [t for t in league_teams if t["id"] in favorite_ids and t.get("youtube_handle")][:4]
    for team in fav_teams:
        videos.extend(
            fetch_official_youtube_videos(
                channel_name=team["name"],
                handle=team["youtube_handle"],
                channel_id=team.get("youtube_channel_id"),
                lang=lang,
                now_utc=now_utc,
                team_id=team["id"],
                limit=2,
                max_age_days=14,
            )
        )
    default_ch = LEAGUE_OFFICIAL_YOUTUBE["MLB"]
    videos.extend(
        fetch_official_youtube_videos(
            channel_name=default_ch["name"],
            handle=default_ch["handle"],
            lang=default_ch["lang"],
            now_utc=now_utc,
            limit=5,
            max_age_days=7,
        )
    )
    videos.sort(
        key=lambda v: (1 if v["team_id"] in favorite_ids else 0, v["published_ts"]),
        reverse=True,
    )
    return videos[:8]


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
                raw_status = g.get("status", {}).get("detailedState", "")

                games.append(
                    {
                        "date": date_str,
                        "game_type": game_type_labels.get(g.get("gameType", ""), ""),
                        "away_team": away_name.split()[-1],
                        "home_team": home_name.split()[-1],
                        "away_score": away.get("score"),
                        "home_score": home.get("score"),
                        "status": status_map.get(raw_status, raw_status or "예정"),
                    }
                )

    return games[:12]


def shorten_for_telegram(title: str, max_chars: int = 60) -> str:
    """Keep Telegram headlines crisp and scannable on mobile screens."""
    cleaned = re.sub(r"\s+", " ", title).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + "…"


def render_league_card(league: str, items: list[dict[str, Any]]) -> str:
    """Render a league as an expandable Telegram blockquote card with favorite markers."""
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
        star = "⭐ " if item.get("is_favorite") else ""

        meta_parts = [safe_source]
        if item["translated"]:
            meta_parts.append("번역")
        if item["age_label"]:
            meta_parts.append(item["age_label"])
        meta_str = " · ".join(meta_parts)

        body_lines.append(
            f'{star}<b>{idx:02d}</b> <b>[{safe_cat}]</b> {safe_title} <a href="{safe_link}">[기사↗]</a>\n'
            f"└ <i>{meta_str}</i>"
        )

    return f"{header}\n<blockquote expandable>{chr(10).join(body_lines)}</blockquote>"


def render_youtube_card(videos_by_league: dict[str, list[dict[str, Any]]]) -> str | None:
    """Render an expandable Telegram card for KBO 10-club & MLB/NPB latest official videos."""
    combined: list[tuple[str, dict[str, Any]]] = []
    for v in videos_by_league.get("KBO", [])[:10]:
        combined.append(("KBO", v))
    for v in videos_by_league.get("MLB", [])[:2]:
        combined.append(("MLB", v))
    for v in videos_by_league.get("NPB", [])[:2]:
        combined.append(("NPB", v))
    if not combined:
        return None

    lines: list[str] = []
    for idx, (league, v) in enumerate(combined, start=1):
        safe_title = html.escape(shorten_for_telegram(v["title"], max_chars=48))
        safe_link = html.escape(v["link"], quote=True)
        safe_ch = html.escape(v["channel"])
        age = f" · {html.escape(v['age_label'])}" if v.get("age_label") else ""
        lines.append(
            f'<b>{idx:02d}</b> [{league}] {safe_title} <a href="{safe_link}">[영상↗]</a>\n'
            f"└ <i>{safe_ch}{age}</i>"
        )

    return (
        f"🎥 <b>구단 공식 유튜브 최신 영상</b>  <code>{len(lines)}건</code>\n"
        f"<blockquote expandable>{chr(10).join(lines)}</blockquote>"
    )


def build_dashboard_sections(
    news_by_league: dict[str, list[dict[str, Any]]],
    videos_by_league: dict[str, list[dict[str, Any]]],
    favorite_names: list[str],
    now_kst: datetime,
) -> list[str]:
    """Build structured HTML sections (header + league cards + YouTube card + footer)."""
    weekday = WEEKDAYS_KO[now_kst.weekday()]
    date_str = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")
    total_count = sum(len(items) for items in news_by_league.values())
    counts_bar = (
        f"KBO {len(news_by_league['KBO'])} · "
        f"MLB {len(news_by_league['MLB'])} · "
        f"NPB {len(news_by_league['NPB'])}"
    )

    header_lines = [
        "⚾ <b>BASEBALL DAILY BRIEFING</b>",
        f"<code>{date_str} │ 총 {total_count}건 ({counts_bar})</code>",
    ]
    if favorite_names:
        safe_favs = html.escape(", ".join(favorite_names[:6]))
        header_lines.append(f"⭐ <b>응원 구단</b>: {safe_favs}")

    sections = ["\n".join(header_lines)]
    for league in ("KBO", "MLB", "NPB"):
        sections.append(render_league_card(league, news_by_league[league]))

    yt_card = render_youtube_card(videos_by_league)
    if yt_card:
        sections.append(yt_card)

    sections.append("<i>※ 각 카드를 탭하면 전체 목록이 펼쳐집니다 (매일 07:00 KST)</i>")
    return sections


def export_web_dashboard_data(
    news_by_league: dict[str, list[dict[str, Any]]],
    videos_by_league: dict[str, list[dict[str, Any]]],
    mlb_scores: list[dict[str, Any]],
    favorite_ids: list[str],
    now_kst: datetime,
    output_path: Path = DEFAULT_DATA_OUTPUT,
) -> None:
    """Export collected news, official YouTube videos, and scores for GitHub Pages."""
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
                "team_ids": item["team_ids"],
                "is_favorite": item["is_favorite"],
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

    youtube_payload: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        youtube_payload[league] = [
            {
                "title": v["title"],
                "link": v["link"],
                "channel": v["channel"],
                "team_id": v["team_id"],
                "thumbnail": v["thumbnail"],
                "translated": v["translated"],
                "age_label": v["age_label"],
            }
            for v in videos_by_league.get(league, [])
        ]

    payload = {
        "updated_kst": updated_label,
        "updated_iso": now_kst.isoformat(),
        "favorite_teams": favorite_ids,
        "counts": {lg: len(leagues_payload[lg]) for lg in ("KBO", "MLB", "NPB")},
        "leagues": leagues_payload,
        "youtube": youtube_payload,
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
        description="Collect daily KBO, MLB, and NPB news & official YouTube videos."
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
    parser.add_argument(
        "--favorite-teams",
        type=str,
        default=None,
        help="Comma-separated favorite team IDs (persisted to docs/favorites.json).",
    )
    args = parser.parse_args()

    load_local_env()

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    dashboard_url = os.getenv("DASHBOARD_URL", DEFAULT_DASHBOARD_URL).strip()

    if not args.dry_run and (not bot_token or not chat_id):
        print(
            "[ERROR] TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables are required.",
            file=sys.stderr,
        )
        return 1

    catalog = load_teams_catalog()
    team_index = index_teams(catalog)

    override_raw = args.favorite_teams
    if override_raw is None:
        env_override = os.getenv("DISPATCH_FAVORITE_TEAMS", "").strip()
        if env_override:
            override_raw = env_override

    favorite_ids = load_and_sync_favorites(team_index, override_raw=override_raw)
    favorite_set = set(favorite_ids)
    favorite_names = [team_index[tid]["short"] for tid in favorite_ids if tid in team_index]

    now_utc = datetime.now(timezone.utc)
    now_kst = now_utc.astimezone(KST)

    news_by_league: dict[str, list[dict[str, Any]]] = {}
    videos_by_league: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        league_teams = catalog.get(league, [])
        news_by_league[league] = collect_league_news(
            league,
            now_utc=now_utc,
            league_teams=league_teams,
            favorite_ids=favorite_set,
            max_items=args.max_per_league,
        )
        videos_by_league[league] = collect_league_youtube(
            league,
            league_teams=league_teams,
            favorite_ids=favorite_set,
            now_utc=now_utc,
        )

    mlb_scores = fetch_mlb_official_scores(now_utc)
    export_web_dashboard_data(
        news_by_league,
        videos_by_league,
        mlb_scores,
        favorite_ids=favorite_ids,
        now_kst=now_kst,
    )

    sections = build_dashboard_sections(
        news_by_league,
        videos_by_league,
        favorite_names=favorite_names,
        now_kst=now_kst,
    )
    messages = pack_sections(sections)

    if args.dry_run:
        for i, msg in enumerate(messages, start=1):
            print(f"--- MESSAGE {i} (visible={visible_length(msg)} chars) ---")
            print(msg)
        return 0

    send_telegram_messages(bot_token, chat_id, messages, dashboard_url=dashboard_url)
    counts = ", ".join(f"{lg}={len(items)}" for lg, items in news_by_league.items())
    yt_counts = ", ".join(f"{lg}={len(v)}" for lg, v in videos_by_league.items())
    print(
        f"[OK] Sent briefing ({counts}; yt: {yt_counts}; favs={len(favorite_ids)}) "
        f"for {now_kst.strftime('%Y-%m-%d')}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
