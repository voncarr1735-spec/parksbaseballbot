"""Daily KBO, MLB, and NPB news collector, AI curator, parallel YouTube RSS fetcher, and web dashboard builder."""

from __future__ import annotations

import argparse
import calendar
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import feedparser
import requests
from requests.adapters import HTTPAdapter
from deep_translator import GoogleTranslator, MyMemoryTranslator

import player_names

KST = timezone(timedelta(hours=9))
try:
    from zoneinfo import ZoneInfo

    # 서머타임(3~11월 UTC-4)을 자동 반영하는 미국 동부 시간대. MLB 일정 날짜 기준입니다.
    US_ET: Any = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001 - tz 데이터가 없는 환경 대비
    US_ET = timezone(timedelta(hours=-5))
WEEKDAYS_KO = ("월", "화", "수", "목", "금", "토", "일")
RSS_TIMEOUT = 9
YOUTUBE_TIMEOUT = 8
TRANSLATE_TIMEOUT = 7
MAX_ARTICLE_AGE_HOURS = 36
MAX_WORKERS = 16
USER_AGENT = "BaseballNewsBot/8.0 (+https://github.com)"
# Gemini: low thinking keeps curation fast (and cheaper); hard caps keep a slow call from blocking the run.
GEMINI_THINKING_LEVEL_DEFAULT = "low"
GEMINI_FAST_TIMEOUT_SEC = 40.0
GEMINI_TOTAL_WAIT_SEC = 80.0


def build_http_session() -> requests.Session:
    """Create a thread-safe keep-alive HTTP session for connection reuse across RSS/YouTube hosts."""
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=20, pool_maxsize=24)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": USER_AGENT})
    return session


HTTP_SESSION = build_http_session()

DEFAULT_DASHBOARD_URL = "https://voncarr1735-spec.github.io/parksbaseballbot/"
TEAMS_CATALOG_PATH = Path("docs/teams.json")
FAVORITES_PATH = Path("docs/favorites.json")
FA2027_PATH = Path("docs/fa2027.json")
FOREIGN2027_PATH = Path("docs/foreign2027.json")
DEFAULT_DATA_OUTPUT = Path("docs/data.json")

LEAGUE_OFFICIAL_YOUTUBE: dict[str, dict[str, str]] = {
    "KBO": {"name": "KBO 공식", "handle": "@KBO_official", "channel_id": "", "lang": "ko"},
    "MLB": {
        "name": "MLB 공식",
        "handle": "@mlb",
        "channel_id": "UCoLrcjPV5PbUrUyXq5mjc_A",
        "lang": "en",
    },
    "NPB": {"name": "퍼시픽리그 TV", "handle": "@PacificLeagueTV", "channel_id": "", "lang": "ja"},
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
                # 리그 전체 (OR 검색으로 KBO 또는 프로야구 포함 기사 폭넓게 수집)
                "url": "https://news.google.com/rss/search?q=(KBO+OR+%ED%94%84%EB%A1%9C%EC%95%BC%EA%B5%AC)+when:1d&hl=ko&gl=KR&ceid=KR:ko",
                "lang": "ko",
                "default_source": "국내언론",
            },
            {
                # KBO 10개 구단명 직접 검색 (제목에 'KBO'가 없어도 SSG 외국인 영입 등 구단 소식 포착)
                "url": (
                    "https://news.google.com/rss/search?q="
                    "(%22KIA+%ED%83%80%EC%9D%B4%EA%B1%B0%EC%A6%88%22+OR+%22LG+%ED%8A%B8%EC%9C%88%EC%8A%A4%22+OR+"
                    "%22%EC%82%BC%EC%84%B1+%EB%9D%BC%EC%9D%B4%EC%98%A8%EC%A6%88%22+OR+%22%EB%91%90%EC%82%B0+%EB%B2%A0%EC%96%B4%EC%8A%A4%22+OR+"
                    "%22SSG+%EB%9E%9C%EB%8D%94%EC%8A%A4%22+OR+%22%EB%A1%AF%EB%8D%B0+%EC%9E%90%EC%9D%B4%EC%96%B8%EC%B8%A0%22+OR+"
                    "%22%ED%95%9C%ED%99%94+%EC%9D%B4%EA%B8%80%EC%8A%A4%22+OR+%22KT+%EC%9C%84%EC%A6%88%22+OR+"
                    "%22NC+%EB%8B%A4%EC%9D%B4%EB%85%B8%EC%8A%A4%22+OR+%22%ED%82%A4%EC%9B%80+%ED%9E%88%EC%96%B4%EB%A1%9C%EC%A6%88%22)+when:1d"
                    "&hl=ko&gl=KR&ceid=KR:ko"
                ),
                "lang": "ko",
                "default_source": "국내언론",
            },
            {
                # 외국인 선수·FA·트레이드·아시아쿼터 전용 쿼리 (스토브리그 핵심 영입 누락 방지)
                "url": (
                    "https://news.google.com/rss/search?q="
                    "(%EC%99%B8%EA%B5%AD%EC%9D%B8+%ED%88%AC%EC%88%98+OR+%EC%99%B8%EA%B5%AD%EC%9D%B8+%ED%83%80%EC%9E%90+OR+"
                    "FA+%EA%B3%84%EC%95%BD+OR+%EC%95%84%EC%8B%9C%EC%95%84%EC%BF%BC%ED%84%B0+OR+%ED%8A%B8%EB%A0%88%EC%9D%B4%EB%93%9C)+"
                    "(%EC%95%BC%EA%B5%AC+OR+KBO+OR+SSG+OR+KIA+OR+LG+OR+%EC%82%BC%EC%84%B1+OR+%EB%91%90%EC%82%B0+OR+%EB%A1%AF%EB%8D%B0+OR+%ED%95%9C%ED%99%94+OR+KT+OR+NC+OR+%ED%82%A4%EC%9B%80)+when:1d"
                    "&hl=ko&gl=KR&ceid=KR:ko"
                ),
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
                "url": "https://www.mlbtraderumors.com/feed",
                "lang": "en",
                "default_source": "MLBTR",
            },
            {
                "url": "https://www.mlb.com/feeds/news/rss.xml",
                "lang": "en",
                "default_source": "MLB.com",
            },
            {
                "url": "https://news.google.com/rss/search?q=(MLB+OR+%EB%A9%94%EC%9D%B4%EC%A0%80%EB%A6%AC%EA%B7%B8)+when:1d&hl=ko&gl=KR&ceid=KR:ko",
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
                # 일본 현지 프로야구 전체 (OR 검색으로 'NPB' 없는 현지 프로야구 기사도 폭넓게 수집)
                "url": "https://news.google.com/rss/search?q=(%E3%83%97%E3%83%AD%E9%87%8E%E7%90%83+OR+NPB)+when:1d&hl=ja&gl=JP&ceid=JP:ja",
                "lang": "ja",
                "default_source": "일본언론",
            },
            {
                # 일본 현지 스토브리그/계약/FA/외국인/트레이드 특화
                "url": (
                    "https://news.google.com/rss/search?q="
                    "%E3%83%97%E3%83%AD%E9%87%8E%E7%90%83+"
                    "(%E5%A5%91%E7%B4%84+OR+%E7%A7%BB%E7%B1%8D+OR+FA+OR+%E7%8D%B2%E5%BE%97+OR+"
                    "%E3%83%88%E3%83%AC%E3%83%BC%E3%83%89+OR+%E5%B9%B4%E4%BF%B8+OR+%E6%96%B0%E5%A4%96%E5%9B%BD%E4%BA%BA)+when:1d"
                    "&hl=ja&gl=JP&ceid=JP:ja"
                ),
                "lang": "ja",
                "default_source": "일본언론",
            },
            {
                "url": "https://news.google.com/rss/search?q=(NPB+OR+%EC%9D%BC%EB%B3%B8%ED%94%84%EB%A1%9C%EC%95%BC%EA%B5%AC)+when:1d&hl=ko&gl=KR&ceid=KR:ko",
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
        r"지정병원|업무협약|협약\s*체결|MOU|후원\s*협약|스폰서십|공식\s*파트너|공식\s*후원",
        r"사회공헌|봉사활동|사랑의\s*연탄|기부금|나눔\s*활동|장학금\s*전달|자선\s*행사",
        r"팬사인회|팬미팅|팬페스트|팝업스토어|콜라보\s*출시|한정판\s*출시|마스코트",
        r"\[그때\s*그\s*시절\]|\[역사\s*속\s*오늘\]|\[다시보기\]|\[아카이브\]|\d+년\s*전\s*오늘",
        r"\b(odds|parlay|betting|sportsbook|draftkings|fanduel|best bets|picks against)\b",
        r"\b(fantasy baseball|waiver wire|start/sit|mock draft promo)\b",
        r"\b(bobblehead|giveaway|merch|jersey sale|promo code|tickets? on sale|trivia|quiz)\b",
        r"グラビア|チアガール|始球式|グッズ|キャンペーン|チケット販売|クイズ|写真特集|美少女|タレント",
    )
)

NPB_EXCLUDE_KBO_PATTERN = re.compile(
    r"아시아\s*쿼터|아쿼|신아시아|アジア枠|韓国プロ野球|KBO|"
    r"SSG|랜더스|KIA\s*타이거즈|기아\s*타이거즈|LG\s*트윈스|삼성\s*라이온즈|두산\s*베어스|"
    r"KT\s*위즈|롯데\s*자이언츠|한화\s*이글스|NC\s*다이노스|키움\s*히어로즈|"
    r"한국\s*프로야구|독립리그\s*MVP.*계약",
    re.IGNORECASE,
)

NPB_CLUB_SIGNAL_PATTERN = re.compile(
    r"요미우리|巨人|ジャイアンツ|한신|阪神|히로시마|広島|カープ|"
    r"요코하마|DeNA|横浜|ベイスターズ|야쿠르트|ヤクルト|スワローズ|"
    r"주니치|中日|ドラゴンズ|소프트뱅크|ソフトバンク|ホークス|"
    r"닛폰햄|日本ハム|ファイターズ|지바\s*롯데|ロッテ|マリーンズ|"
    r"라쿠텐|楽天|イーグルス|오릭스|オリックス|バファローズ|세이부|西武|ライオンズ",
    re.IGNORECASE,
)

CATEGORY_RULES: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    (
        "이적",
        4,
        re.compile(
            r"(?<![A-Za-z])FA(?![A-Za-z])|프리에이전트|트레이드|영입|계약|재계약|포스팅|방출|옵트아웃|연봉|잔류|이적|외국인|외인|아시아\s*쿼터|"
            r"\b(trade|traded|sign|signed|signing|free agent|posting|contract|extension|deal|opt[- ]out|release|released|acquire)\b|"
            r"移籍|契約|トレード|ポスティング|年俸|獲得|戦力外|残留|更改|新外国人|助っ人",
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

DEDUP_STOPWORDS = frozenset(
    {
        "kbo", "mlb", "npb", "야구", "프로야구", "메이저리그", "일본프로야구",
        "공식", "발표", "계약", "영입", "출처", "속보", "단독", "뉴스",
        "the", "and", "for", "with", "from", "that", "this", "into", "over",
        "deal", "sign", "signs", "source", "sources", "report", "year",
    }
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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"favorite_teams": favs}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return favs

    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8")).get("favorite_teams", [])
            if isinstance(saved, list):
                return [tid for tid in saved if tid in team_index]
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
                # MIN·SEA·DET 같은 대문자 약어는 대소문자까지 일치해야 매칭("min", "sea" 등 일반 단어 제외).
                if re.fullmatch(r"[A-Z]{2,}", kw):
                    hit = re.search(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", text)
                else:
                    hit = re.search(rf"(?<![a-z0-9]){re.escape(kw.lower())}(?![a-z0-9])", lowered)
                if hit:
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
    """Normalize a headline for exact duplicate detection."""
    cleaned = re.sub(r"[^0-9a-zA-Z가-힣ぁ-んァ-ヶ一-龥]+", "", title).lower()
    return cleaned[:40]


def extract_dedup_tokens(text: str) -> set[str]:
    """Extract informative tokens from a headline for fuzzy story deduplication."""
    raw_tokens = re.findall(r"[가-힣]{2,}|[a-zA-Z]{3,}|[一-龥ァ-ヶ]{2,}", text.lower())
    return {tok for tok in raw_tokens if tok not in DEDUP_STOPWORDS}


def is_similar_story(
    tokens_a: set[str],
    tokens_b: set[str],
    same_team: bool = False,
    same_category: str = "",
) -> bool:
    """Detect whether two headlines likely describe the exact same news event."""
    if not tokens_a or not tokens_b:
        return False
    shared = tokens_a & tokens_b
    if len(shared) >= 3:
        return True
    if same_team and same_category == "이적" and len(shared) >= 2:
        return True
    smaller = min(len(tokens_a), len(tokens_b))
    if smaller >= 3 and len(shared) / smaller >= 0.6:
        return True
    return False


def contains_korean(text: str) -> bool:
    """Check whether the text already contains Hangul characters."""
    return bool(re.search(r"[가-힣]", text))


def is_noise_headline(title: str) -> bool:
    """Return True if the headline looks like low-importance fluff or promo."""
    if len(title.strip()) < 8:
        return True
    return any(pattern.search(title) for pattern in NOISE_PATTERNS)


def is_wrong_league_article(league: str, title: str) -> bool:
    """Filter out misclassified cross-league stories (e.g., KBO Asian quota under NPB)."""
    if league == "NPB":
        if NPB_EXCLUDE_KBO_PATTERN.search(title):
            if re.search(
                r"아시아\s*쿼터|아쿼|アジア枠|KBO|SSG|KIA|LG\s*트윈스|삼성|두산|롯데\s*자이언츠|한화|키움",
                title,
                re.IGNORECASE,
            ):
                return True
            if not NPB_CLUB_SIGNAL_PATTERN.search(title):
                return True
    return False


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

    if source in ("MLBTR", "MLB.com", "연합뉴스", "뉴시스", "뉴스1", "KBS", "MBC", "SBS", "ESPN"):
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
    """Translate a single non-Korean string into Korean with fallback."""
    if source_lang == "ko" or contains_korean(text):
        return text, False

    try:
        resp = HTTP_SESSION.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": source_lang,
                "tl": "ko",
                "dt": "t",
                "q": text,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=TRANSLATE_TIMEOUT,
        )
        if resp.ok:
            data = resp.json()
            translated = "".join(
                seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]
            ).strip()
            if translated:
                return translated, True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] gtx translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    try:
        lang_map = {"en": "en-US", "ja": "ja-JP"}
        mm_source = lang_map.get(source_lang, source_lang)
        translated = MyMemoryTranslator(source=mm_source, target="ko-KR").translate(text)
        if translated and translated.strip():
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] MyMemory translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    try:
        translated = GoogleTranslator(source=source_lang, target="ko").translate(text)
        if translated and translated.strip():
            return translated.strip(), True
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] GoogleTranslator failed ({source_lang}->ko): {exc}", file=sys.stderr)

    return text, False


def translate_batch_to_korean(texts: list[str], source_lang: str) -> list[tuple[str, bool]]:
    """Batch-translate a list of headlines in a single HTTP request (huge speedup)."""
    if not texts or source_lang == "ko":
        return [(t, False) for t in texts]

    results: list[tuple[str, bool]] = [(t, False) for t in texts]
    pending_indices = [i for i, t in enumerate(texts) if t and not contains_korean(t)]
    if not pending_indices:
        return results

    # Fast path: single newline-delimited batch call to Google gtx endpoint
    cleaned_inputs = [re.sub(r"[\r\n]+", " ", texts[i]).strip() for i in pending_indices]
    joined = "\n".join(cleaned_inputs)
    if len(joined) <= 3800:
        try:
            resp = HTTP_SESSION.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source_lang,
                    "tl": "ko",
                    "dt": "t",
                    "q": joined,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=TRANSLATE_TIMEOUT,
            )
            if resp.ok:
                data = resp.json()
                combined = "".join(
                    seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]
                )
                lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
                if len(lines) == len(pending_indices):
                    for idx, translated in zip(pending_indices, lines):
                        results[idx] = (translated, True)
                    return results
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Batch gtx translation failed ({source_lang}->ko): {exc}", file=sys.stderr)

    # Parallel fallback for individual items if line count mismatch or gtx failed
    with ThreadPoolExecutor(max_workers=6) as pool:
        future_map = {
            pool.submit(translate_to_korean, texts[i], source_lang): i
            for i in pending_indices
        }
        for fut in as_completed(future_map):
            i = future_map[fut]
            try:
                results[i] = fut.result()
            except Exception:  # noqa: BLE001
                pass

    return results


def fetch_feed_entries(
    league: str,
    feed_cfg: dict[str, str],
    now_utc: datetime,
    league_teams: list[dict[str, Any]],
    limit: int = 20,
    forced_team_id: str | None = None,
    primary_bonus: int = 0,
) -> list[dict[str, Any]]:
    """Fetch, filter, score, and tag RSS entries from a single feed."""
    headers = {"User-Agent": USER_AGENT}
    resp = HTTP_SESSION.get(feed_cfg["url"], headers=headers, timeout=RSS_TIMEOUT)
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

        if is_noise_headline(clean_title) or is_wrong_league_article(league, clean_title):
            continue

        pub_dt = parse_published_dt(item)
        if pub_dt is not None:
            age_hours = (now_utc - pub_dt).total_seconds() / 3600
            if age_hours > float(feed_cfg.get("max_age_hours") or MAX_ARTICLE_AGE_HOURS):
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
                "primary_bonus": primary_bonus,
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


FA_WATCH_HOURS = 72
FA_WATCH_MAX = 10
FA_WATCH_PER_PLAYER = 2
FA_WATCH_CHUNK = 8
FA_DONE_RE = re.compile(r"계약|잔류|이적|도장|사인|합의|확정|오피셜|영입")
FA_TERMS_RE = re.compile(r"\d+\s*년\s*(?:총액\s*|최대\s*)?\d+(?:\.\d+)?\s*억|\d+(?:\.\d+)?\s*억")
FA_SPECULATION_RE = re.compile(r"협상|관심|전망|노린|잡을까|어디까지|시선|무산|기류|얼마나|할까|\?|？|시간|딜레마|잠잠")


def fa_watch_score(title: str) -> int:
    """Rank FA-watch headlines: signing words and contract terms up, negotiation talk down."""
    score = 0
    if FA_DONE_RE.search(title):
        score += 3
    if FA_TERMS_RE.search(title):
        score += 3
    if re.search(r"\d+\s*년\s*(?:총액\s*|최대\s*)?\d+", title):
        score += 1
    if FA_SPECULATION_RE.search(title):
        score -= 3
    return score


def build_fa_watch_feeds(names: list[str]) -> list[dict[str, Any]]:
    """Google News queries for still-unsigned KBO FAs (last 3 days), so a signing reported
    between two manual collections is still seen by the tracker update step."""
    feeds = []
    for i in range(0, len(names), FA_WATCH_CHUNK):
        chunk = names[i:i + FA_WATCH_CHUNK]
        who = " OR ".join(f'"{n}"' for n in chunk)
        query = quote_plus(f"({who}) (계약 OR 잔류 OR 이적 OR FA) when:3d")
        feeds.append({
            "url": f"https://news.google.com/rss/search?q={query}&hl=ko&gl=KR&ceid=KR:ko",
            "lang": "ko",
            "default_source": "국내언론",
            "max_age_hours": FA_WATCH_HOURS,
        })
    return feeds


def collect_all_candidates_parallel(
    catalog: dict[str, list[dict[str, Any]]],
    favorite_ids: set[str],
    now_utc: datetime,
    pool_limit: int = 16,
    min_score: int = 2,
    fa_watch_names: list[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch ALL league RSS feeds and favorite-team feeds concurrently.

    Articles found by the unsigned-FA watch feeds are appended to the KBO pool (flagged
    `fa_watch`) as grounding for FA tracker updates only; they are not shown as news.
    """
    raw_by_league: dict[str, list[dict[str, Any]]] = {"KBO": [], "MLB": [], "NPB": []}
    fa_raw: list[dict[str, Any]] = []
    fa_watch_names = [n for n in (fa_watch_names or []) if n]
    tasks: list[tuple[str, dict[str, str], list[dict[str, Any]], int, str | None, int]] = []

    for league in ("KBO", "MLB", "NPB"):
        league_teams = catalog.get(league, [])
        for feed_idx, feed_cfg in enumerate(LEAGUE_FEEDS[league]["feeds"]):
            tasks.append((league, feed_cfg, league_teams, 20, None, 1 if feed_idx == 0 else 0))

        fav_teams = [t for t in league_teams if t["id"] in favorite_ids][:4]
        for team in fav_teams:
            tasks.append((league, build_team_rss_feed(team, league), league_teams, 6, team["id"], 0))

    fa_urls = set()
    for feed_cfg in build_fa_watch_feeds(fa_watch_names):
        fa_urls.add(feed_cfg["url"])
        tasks.append(("KBO", feed_cfg, catalog.get("KBO", []), 25, None, 0))

    # YouTube RSS 서버의 간헐적 503/404 방지를 위해 동시 요청 수를 6개로 제한합니다.
    with ThreadPoolExecutor(max_workers=6) as pool:
        future_map = {
            pool.submit(
                fetch_feed_entries,
                league,
                feed_cfg,
                now_utc,
                league_teams,
                limit,
                forced_tid,
                p_bonus,
            ): (league, feed_cfg["url"])
            for (league, feed_cfg, league_teams, limit, forced_tid, p_bonus) in tasks
        }
        for fut in as_completed(future_map):
            league, url = future_map[fut]
            try:
                (fa_raw if url in fa_urls else raw_by_league[league]).extend(fut.result())
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] Failed to fetch {league} feed ({url}): {exc}", file=sys.stderr)

    result: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        seen_titles: set[str] = set()
        seen_links: set[str] = set()
        candidates: list[dict[str, Any]] = []

        for entry in raw_by_league[league]:
            norm = normalize_title(entry["title"])
            if entry["link"] in seen_links or (norm and norm in seen_titles):
                continue
            seen_links.add(entry["link"])
            if norm:
                seen_titles.add(norm)
            if any(tid in favorite_ids for tid in entry["team_ids"]):
                entry["is_favorite"] = True
            candidates.append(entry)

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
        pool_items = important if important else candidates[: min(5, pool_limit)]
        result[league] = pool_items[:pool_limit]

    if fa_watch_names:
        pool = result["KBO"]
        in_pool_links = {x["link"] for x in pool}
        in_pool_titles = {normalize_title(x["title"]) for x in pool}
        picked: list[dict[str, Any]] = []
        per_player: dict[str, int] = {}
        fa_raw.sort(
            key=lambda x: (
                fa_watch_score(x["title"]),
                x["published_dt"].timestamp() if x["published_dt"] else 0.0,
            ),
            reverse=True,
        )
        for entry in fa_raw:
            norm = normalize_title(entry["title"])
            if entry["link"] in in_pool_links or (norm and norm in in_pool_titles):
                continue
            named = [n for n in fa_watch_names if n in entry["title"]]
            if not named or fa_watch_score(entry["title"]) < 3:
                continue
            if all(per_player.get(n, 0) >= FA_WATCH_PER_PLAYER for n in named):
                continue
            for n in named:
                per_player[n] = per_player.get(n, 0) + 1
            in_pool_links.add(entry["link"])
            if norm:
                in_pool_titles.add(norm)
            entry["fa_watch"] = True
            picked.append(entry)
            if len(picked) >= FA_WATCH_MAX:
                break
        pool.extend(picked)
        related = [x for x in pool if any(n in x["title"] for n in fa_watch_names)]
        print(
            f"[FA-WATCH] unsigned={len(fa_watch_names)} raw={len(fa_raw)} added={len(picked)}; "
            f"KBO candidates naming an unsigned FA: {len(related)}"
        )
        for x in related:
            tag = "watch" if x.get("fa_watch") else "news"
            print(f"[FA-WATCH]   ({tag}) {x['title'][:90]}")

    return result


def finalize_without_ai(
    candidates_by_league: dict[str, list[dict[str, Any]]],
    catalog: dict[str, list[dict[str, Any]]],
    favorite_ids: set[str],
    max_per_league: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Batch-translate foreign headlines and apply fuzzy story deduplication (non-AI mode)."""
    candidates_by_league = {
        lg: [x for x in items if not x.get("fa_watch")] for lg, items in candidates_by_league.items()
    }
    finalized: dict[str, list[dict[str, Any]]] = {}

    # Batch-translate every (league, language) group concurrently: one HTTP call per group.
    translate_jobs: list[tuple[str, list[int], str]] = []
    for league in ("KBO", "MLB", "NPB"):
        pool = candidates_by_league[league]
        for lang in ("en", "ja"):
            idxs = [i for i, item in enumerate(pool) if item["lang"] == lang]
            if idxs:
                translate_jobs.append((league, idxs, lang))

    if translate_jobs:
        with ThreadPoolExecutor(max_workers=len(translate_jobs)) as tr_pool:
            future_map = {
                tr_pool.submit(
                    translate_batch_to_korean,
                    [candidates_by_league[league][i]["title"] for i in idxs],
                    lang,
                ): (league, idxs)
                for league, idxs, lang in translate_jobs
            }
            for fut in as_completed(future_map):
                league, idxs = future_map[fut]
                try:
                    translated = fut.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"[WARN] Batch translation failed ({league}): {exc}", file=sys.stderr)
                    continue
                pool = candidates_by_league[league]
                for i, (tr_text, was_tr) in zip(idxs, translated):
                    pool[i]["display_title"] = tr_text
                    pool[i]["translated"] = was_tr

    for league in ("KBO", "MLB", "NPB"):
        league_teams = catalog.get(league, [])
        pool = candidates_by_league[league]

        selected: list[dict[str, Any]] = []
        selected_meta: list[tuple[set[str], set[str], str]] = []

        for item in pool:
            display_title = item["display_title"]
            if is_wrong_league_article(league, display_title):
                continue

            extra_teams = match_teams_in_text(display_title, league_teams)
            for tid in extra_teams:
                if tid not in item["team_ids"]:
                    item["team_ids"].append(tid)

            tokens = extract_dedup_tokens(display_title)
            item_teams = set(item["team_ids"])
            item_cat = str(item.get("category") or "")
            if any(
                is_similar_story(
                    tokens,
                    prev_tokens,
                    same_team=bool(item_teams and prev_teams and (item_teams & prev_teams)),
                    same_category=item_cat if item_cat == prev_cat else "",
                )
                for prev_tokens, prev_teams, prev_cat in selected_meta
            ):
                continue

            if any(tid in favorite_ids for tid in item["team_ids"]):
                item["is_favorite"] = True

            selected.append(item)
            selected_meta.append((tokens, item_teams, item_cat))
            if len(selected) >= max_per_league:
                break

        finalized[league] = selected

    return finalized


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from model output (tolerates markdown code fences)."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)
    return json.loads(cleaned)


def load_fa2027_data(path: Path = FA2027_PATH) -> dict[str, Any] | None:
    """Load the seasonal 2027 KBO FA tracker table if present."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Failed to load {path}: {exc}", file=sys.stderr)
        return None


def load_foreign2027_data(path: Path = FOREIGN2027_PATH) -> dict[str, Any] | None:
    """Load the seasonal 2027 KBO foreign & Asian quota tracker if present."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Failed to load {path}: {exc}", file=sys.stderr)
        return None


def _norm_player_key(name: str) -> str:
    """Normalize a player name for duplicate/surname comparison."""
    return re.sub(r"\s+", "", name or "").lower()


def _same_foreign_player(existing_name: str, incoming_name: str) -> bool:
    """Detect whether two foreign player strings refer to the same player (e.g., '빅터 레이예스' vs '레이예스')."""
    a = _norm_player_key(existing_name)
    b = _norm_player_key(incoming_name)
    if not a or not b or existing_name in ("물색 중", "협상 중", "미확정"):
        return False
    if a == b:
        return True
    if len(b) >= 2 and b in a:
        return True
    if len(a) >= 2 and a in b:
        return True
    return False


def _resolve_kbo_source_url(
    upd: dict[str, Any], kbo_candidates: list[dict[str, Any]] | None
) -> str | None:
    """Resolve and verify the grounded KBO article link via 1-based source_index.

    Returns the verified https:// link, or None if ungrounded (blocking hallucinated updates).
    """
    if kbo_candidates is None:
        raw_url = str(upd.get("source_url") or "").strip()
        return raw_url if raw_url.startswith(("http://", "https://")) else ""
    try:
        idx = int(upd.get("source_index", 0))
    except (TypeError, ValueError):
        return None
    if idx < 1 or idx > len(kbo_candidates):
        return None
    link = str(kbo_candidates[idx - 1].get("link") or "").strip()
    return link if link.startswith(("http://", "https://")) else None


def _is_missing_amount(value: Any) -> bool:
    return str(value or "").strip() in ("", "-", "비공개", "미공개", "미정")


def apply_foreign2027_updates(
    foreign_data: dict[str, Any] | None,
    updates: list[dict[str, Any]],
    now_kst: datetime,
    path: Path = FOREIGN2027_PATH,
    kbo_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Apply confirmed foreign/Asian-quota signing updates detected by Gemini."""
    if not foreign_data or not updates:
        return foreign_data

    clubs_lookup: dict[str, dict[str, Any]] = {}
    for c in foreign_data.get("clubs", []):
        if not isinstance(c, dict):
            continue
        for key in (c.get("short"), c.get("team")):
            if key:
                norm = re.sub(r"\s+", "", str(key)).lower()
                clubs_lookup[norm] = c
    changed = False

    for upd in updates:
        team_raw = str(upd.get("team") or "").strip()
        team_key = re.sub(r"\s+", "", team_raw).lower()
        name = str(upd.get("name") or "").strip()
        role = str(upd.get("role") or "").strip()
        raw_status = str(upd.get("status") or "").strip()
        if "재계약" in raw_status:
            status = "재계약"
        elif "신규" in raw_status or "영입" in raw_status:
            status = "신규"
        else:
            status = raw_status
        is_aq = bool(upd.get("is_asian_quota"))
        amount = str(upd.get("amount") or "").strip() or "-"
        note = str(upd.get("note") or "").strip()

        club = clubs_lookup.get(team_key)
        if not club or not name or status not in ("신규", "재계약"):
            continue

        source_url = _resolve_kbo_source_url(upd, kbo_candidates)
        if source_url is None:
            print(
                f"[WARN] Skipped ungrounded Foreign/AQ update (missing valid source_index): {team_raw} {name}",
                file=sys.stderr,
            )
            continue

        slots = club.get("slots", [])
        target_slot = None
        enriching_existing = False
        if is_aq:
            target_slot = next((s for s in slots if s.get("slot") == "아시아쿼터"), None)
            if target_slot and target_slot.get("status") in ("신규", "재계약") and _same_foreign_player(
                str(target_slot.get("name") or ""), name
            ):
                enriching_existing = True
        else:
            non_aq_slots = [s for s in slots if s.get("slot") != "아시아쿼터"]
            # 1) Match existing player by full or surname match first (prevents duplicating '레이예스' over another pitcher!)
            matched_existing = next(
                (s for s in non_aq_slots if _same_foreign_player(str(s.get("name") or ""), name)),
                None,
            )
            if matched_existing:
                target_slot = matched_existing
                if matched_existing.get("status") in ("신규", "재계약"):
                    enriching_existing = True
            else:
                # 2) Prefer truly open ('미확정') slots matching role before touching '보류·협상' slots
                for cand_status in ("미확정", "보류·협상"):
                    target_slot = next(
                        (
                            s
                            for s in non_aq_slots
                            if s.get("status") == cand_status and (not role or s.get("role") == role)
                        ),
                        None,
                    )
                    if target_slot:
                        break
                # 3) Only fall back across roles if an explicitly open ('미확정') slot is available
                if not target_slot:
                    target_slot = next(
                        (s for s in non_aq_slots if s.get("status") == "미확정"),
                        None,
                    )

        if not target_slot:
            continue

        existing_name = str(target_slot.get("name") or "").strip()
        if enriching_existing or (
            target_slot.get("status") in ("신규", "재계약") and _same_foreign_player(existing_name, name)
        ):
            # Already confirmed same player: allow enriching missing/undisclosed amount or shorter surname → full name.
            can_enrich_amount = _is_missing_amount(target_slot.get("amount")) and not _is_missing_amount(amount)
            can_enrich_name = (
                bool(existing_name)
                and _same_foreign_player(existing_name, name)
                and len(_norm_player_key(name)) > len(_norm_player_key(existing_name))
            )
            if not can_enrich_amount and not can_enrich_name:
                continue
            if can_enrich_name:
                target_slot["name"] = name
            if can_enrich_amount:
                target_slot["amount"] = amount
                if note:
                    target_slot["note"] = note
            if source_url:
                target_slot["source_url"] = source_url
            changed = True
            print(
                f"[OK] Enriched 2027 Foreign/AQ tracker: {club.get('short', team_raw)} "
                f"{target_slot['name']} ({target_slot['status']}, {target_slot['amount']})"
            )
            continue

        if (
            existing_name
            and existing_name not in ("물색 중", "협상 중", "미확정")
            and _same_foreign_player(existing_name, name)
            and len(_norm_player_key(existing_name)) > len(_norm_player_key(name))
        ):
            # Keep the fuller existing name (e.g. '앤더스 톨허스트' over '톨허스트').
            pass
        else:
            target_slot["name"] = name
        if role in ("투수", "타자"):
            target_slot["role"] = role
        target_slot["status"] = status
        target_slot["amount"] = amount
        if note:
            target_slot["note"] = note
        if source_url:
            target_slot["source_url"] = source_url
        changed = True
        print(f"[OK] Auto-updated 2027 Foreign/AQ tracker: {club.get('short', team_raw)} {name} ({status}, {amount})")

    if changed:
        weekday = WEEKDAYS_KO[now_kst.weekday()]
        foreign_data["updated_kst"] = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")
        foreign_data["updated_ts"] = int(now_kst.timestamp())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(foreign_data, ensure_ascii=False, indent=2), encoding="utf-8")

    return foreign_data


def apply_fa2027_updates(
    fa_data: dict[str, Any] | None,
    updates: list[dict[str, Any]],
    kbo_teams: list[dict[str, Any]],
    now_kst: datetime,
    path: Path = FA2027_PATH,
    kbo_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Apply confirmed FA contract updates detected by Gemini to docs/fa2027.json."""
    if not fa_data or not updates:
        return fa_data

    team_name_to_id: dict[str, str] = {}
    team_name_to_short: dict[str, str] = {}
    for team in kbo_teams:
        for key in (team["short"], team["name"], re.sub(r"\s+", "", team["name"])):
            team_name_to_id[key] = team["id"]
            team_name_to_short[key] = team["short"]

    players_by_name = {
        p["name"]: p for p in fa_data.get("players", []) if isinstance(p, dict) and p.get("name")
    }
    changed = False

    for upd in updates:
        name = str(upd.get("name") or "").strip()
        status = str(upd.get("status") or "").strip()
        raw_new_team = str(upd.get("new_team") or "").strip()
        if not name or name not in players_by_name or status not in ("잔류", "이적") or not raw_new_team:
            continue
        player = players_by_name[name]
        if player.get("status") != "미계약":
            continue

        source_url = _resolve_kbo_source_url(upd, kbo_candidates)
        if source_url is None:
            print(
                f"[WARN] Skipped ungrounded FA update (missing valid source_index): {name} -> {raw_new_team}",
                file=sys.stderr,
            )
            continue
        if kbo_candidates is not None:
            src = kbo_candidates[int(upd.get("source_index")) - 1]
            if name not in f"{src.get('title', '')} {src.get('display_title', '')}":
                print(
                    f"[WARN] Skipped FA update whose source headline does not name the player: {name} -> {raw_new_team}",
                    file=sys.stderr,
                )
                continue

        norm_team_key = re.sub(r"\s+", "", raw_new_team)
        canonical_team = (
            team_name_to_short.get(raw_new_team)
            or team_name_to_short.get(norm_team_key)
            or raw_new_team
        )
        canonical_team_id = (
            team_name_to_id.get(raw_new_team)
            or team_name_to_id.get(norm_team_key)
            or player.get("origin_team_id", "")
        )

        try:
            amount_eok = float(upd.get("amount_eok") or 0)
        except (TypeError, ValueError):
            amount_eok = 0.0
        years = str(upd.get("years") or "").strip()
        amount_text = str(upd.get("amount_text") or "").strip() or (
            f"{amount_eok:g}억" if amount_eok > 0 else "비공개"
        )
        detail = str(upd.get("detail") or "").strip()

        player["status"] = status
        player["new_team"] = canonical_team
        player["new_team_id"] = canonical_team_id
        player["years"] = years
        player["amount_eok"] = amount_eok
        player["amount_text"] = amount_text
        if detail:
            player["detail"] = detail
        if source_url:
            player["source_url"] = source_url
        player["signed_date"] = now_kst.strftime("%Y-%m-%d")
        changed = True
        print(f"[OK] Auto-updated 2027 FA tracker: {name} -> {canonical_team} ({status}, {years} {amount_text})")

    if changed:
        weekday = WEEKDAYS_KO[now_kst.weekday()]
        fa_data["updated_kst"] = now_kst.strftime(f"%Y.%m.%d ({weekday}) %H:%M KST")
        fa_data["updated_ts"] = int(now_kst.timestamp())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(fa_data, ensure_ascii=False, indent=2), encoding="utf-8")

    return fa_data


def curate_with_gemini(
    candidates_by_league: dict[str, list[dict[str, Any]]],
    catalog: dict[str, list[dict[str, Any]]],
    favorite_ids: set[str],
    api_key: str,
    model: str = "gemini-4-hydrogen",
    max_per_league: int = 8,
    unsigned_fa_names: list[str] | None = None,
    confirmed_foreign_names: list[str] | None = None,
    now_kst: datetime | None = None,
) -> tuple[list[str], dict[str, list[dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Use Gemini (google-genai) to deduplicate, polish headlines, write a 3-line briefing, and spot confirmed FA/foreign deals."""
    from google import genai

    client = genai.Client(api_key=api_key)
    valid_categories = {"이적", "캠프", "로스터", "오피셜", "경기", "주요"}
    ref_kst = now_kst or datetime.now(KST)
    today_label = ref_kst.strftime("%Y년 %m월 %d일")

    prompt_lines: list[str] = [f"=== 기준일: {today_label} (KST) ===", ""]
    for league in ("KBO", "MLB", "NPB"):
        prompt_lines.append(f"=== {league} ===")
        for idx, item in enumerate(candidates_by_league[league], start=1):
            fav_tag = " [응원구단]" if item.get("is_favorite") else ""
            fa_tag = f" [FA확인용·{item.get('age_label', '')}]" if item.get("fa_watch") else ""
            prompt_lines.append(
                f"{idx}. [{item['lang']}][{item['category']}]{fav_tag}{fa_tag} {item['title']} (출처: {item['source']})"
            )
        prompt_lines.append("")

    if unsigned_fa_names:
        prompt_lines.append("=== 현재 미계약 2027 KBO FA 선수 ===")
        prompt_lines.append(", ".join(unsigned_fa_names))
        prompt_lines.append("")

    if confirmed_foreign_names:
        prompt_lines.append("=== 이미 등록된 2027 KBO 외국인·아시아쿼터 계약 완료 선수 (중복 제외) ===")
        prompt_lines.append(", ".join(confirmed_foreign_names))
        prompt_lines.append("")

    system_instruction = (
        f"당신은 한국 야구 전문 스포츠 데스크 에디터입니다. 오늘 기준일은 {today_label}입니다. "
        "주어진 KBO, MLB, NPB 후보 기사 목록을 검수해 반드시 순수 JSON만 출력하세요.\n"
        "핵심 규칙:\n"
        "1. 중복 기사 통합: 같은 사건(예: 동일 선수의 영입·계약)을 다룬 여러 기사 중 가장 정보가 충실한 1건만 선택.\n"
        "2. 리그 오분류·홍보기사·과거 재색인 기사 제거:\n"
        "   - KBO 구단의 일본 출신 아시아쿼터 영입 기사는 NPB에서 제외.\n"
        "   - 지정병원·업무협약(MOU)·스폰서·사회공헌·봉사·팬행사 등 경기·전력과 무관한 홍보기사는 모든 리그에서 제외.\n"
        f"   - 언론사 사이트 개편 등으로 과거 연도 아카이브 기사(예: 수년 전 과거 FA 이적, 이미 과거 소속팀·은퇴 기준 기사)가 오늘({today_label}) 날짜로 재색인되어 섞여 들어올 수 있음. 현재 시점({ref_kst.year}년 {ref_kst.month}월)과 명백히 맞지 않는 과거 사건·과거 이적 기사는 반드시 제외할 것.\n"
        "3. 자연스러운 한국 스포츠 기사체 제목: 영어/일본어 기사는 직역투 대신 자연스러운 한국 야구 기자 문체로 45자 이내로 다듬고, 한국어 기사도 어그로·불필요한 언론사 꼬리표를 정리.\n"
        "4. [응원구단] 표시 기사는 중복이 아닌 한 최우선 선별.\n"
        "5. 각 리그당 최대 " + str(max_per_league) + "건까지 선별하되, 중요 기사가 적으면 억지로 채우지 말 것.\n"
        "6. briefing에는 오늘 KBO·MLB·NPB 전체를 아우르는 핵심 이슈 3줄 요약을 작성.\n"
        "7. fa_updates: 위 '미계약 2027 KBO FA 선수' 중 KBO 후보 기사(최근 며칠 내 [FA확인용] 기사 포함)에서 **계약 완료**가 명시된 선수를 모두 추가하고, 반드시 그 선수 이름이 제목에 들어간 근거 KBO 기사 번호(source_index)를 포함. "
        "기사의 주제가 다른 선수·외국인 계약이더라도 제목에 해당 FA의 계약 완료가 함께 적혀 있으면(예: 'A+B 계약', 'B 잡은 KIA', 'B와 3년 25억 잔류') 반영할 것. "
        "같은 선수 기사가 여러 개면 이번 계약의 기간·금액(예: '3년 25억')이 적힌 기사를 근거로 고르고, 제목의 금액이 통산·누적·과거 계약 금액이거나 이번 계약 금액인지 불분명하면 years·amount_text는 빈 값, amount_eok는 0으로 둘 것. 협상중·관심·루머·전망은 제외 (없으면 []).\n"
        "7-1. [FA확인용] 표시 기사는 fa_updates 근거로만 쓰고 leagues 선별에는 넣지 말 것.\n"
        "8. foreign_updates: 오늘 KBO 기사에서 10개 구단(KIA/LG/삼성/두산/KT/SSG/롯데/한화/NC/키움)의 2027 외국인·아시아쿼터 **공식 계약·재계약 발표**가 명시된 신규 건만 추가하며 반드시 근거 KBO 기사 번호(source_index)를 포함 (이미 등록된 선수·협상중·루머 제외, 없으면 []).\n"
        "category는 반드시 이적, 캠프, 로스터, 오피셜, 경기, 주요 중 하나만 사용.\n"
        '출력 JSON 형식: {"briefing":["..."],"leagues":{"KBO":[{"index":1,"title":"...","category":"이적"}],"MLB":[...],"NPB":[...]},"fa_updates":[{"source_index":1,"name":"...","status":"잔류","new_team":"삼성","years":"4년","amount_eok":80,"amount_text":"80억","detail":"..."}],"foreign_updates":[{"source_index":1,"team":"SSG","name":"...","role":"투수","status":"신규","is_asian_quota":false,"amount":"$100만","note":"..."}]}'
    )

    response_schema = {
        "type": "object",
        "properties": {
            "briefing": {"type": "array", "items": {"type": "string"}},
            "leagues": {
                "type": "object",
                "properties": {
                    lg: {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "index": {"type": "integer"},
                                "title": {"type": "string"},
                                "category": {"type": "string"},
                            },
                            "required": ["index", "title", "category"],
                        },
                    }
                    for lg in ("KBO", "MLB", "NPB")
                },
                "required": ["KBO", "MLB", "NPB"],
            },
            "fa_updates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "source_index": {"type": "integer"},
                        "name": {"type": "string"},
                        "status": {"type": "string"},
                        "new_team": {"type": "string"},
                        "years": {"type": "string"},
                        "amount_eok": {"type": "number"},
                        "amount_text": {"type": "string"},
                        "detail": {"type": "string"},
                    },
                    "required": ["source_index", "name", "status", "new_team", "years", "amount_eok", "amount_text"],
                },
            },
            "foreign_updates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "source_index": {"type": "integer"},
                        "team": {"type": "string"},
                        "name": {"type": "string"},
                        "role": {"type": "string"},
                        "status": {"type": "string"},
                        "is_asian_quota": {"type": "boolean"},
                        "amount": {"type": "string"},
                        "note": {"type": "string"},
                    },
                    "required": ["source_index", "team", "name", "role", "status", "is_asian_quota", "amount"],
                },
            },
        },
        "required": ["briefing", "leagues", "fa_updates", "foreign_updates"],
    }

    prompt_text = "\n".join(prompt_lines)
    thinking_level = os.getenv("GEMINI_THINKING_LEVEL", GEMINI_THINKING_LEVEL_DEFAULT).strip().lower()
    t_call = time.monotonic()
    try:
        # Fast path (google-genai >= 3.5 Interactions API): low thinking + polymorphic JSON response_format.
        fast_kwargs: dict[str, Any] = {
            "timeout": GEMINI_FAST_TIMEOUT_SEC,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": response_schema,
            },
        }
        if thinking_level and thinking_level != "default":
            fast_kwargs["generation_config"] = {"thinking_level": thinking_level}
        interaction = client.interactions.create(
            model=model,
            system_instruction=system_instruction,
            input=prompt_text,
            store=False,
            **fast_kwargs,
        )
    except Exception as exc:  # noqa: BLE001
        if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
            raise
        # The model/SDK rejected the fast settings: retry once with low thinking & prompt-enforced JSON.
        print(
            f"[WARN] Fast Gemini call failed after {time.monotonic() - t_call:.1f}s "
            f"({type(exc).__name__}: {str(exc)[:200]}); retrying without response_format.",
            file=sys.stderr,
        )
        fallback_kwargs: dict[str, Any] = {"timeout": GEMINI_FAST_TIMEOUT_SEC}
        if thinking_level and thinking_level != "default":
            fallback_kwargs["generation_config"] = {"thinking_level": thinking_level}
        interaction = client.interactions.create(
            model=model,
            system_instruction=system_instruction,
            input=prompt_text,
            store=False,
            **fallback_kwargs,
        )
    print(f"[TIMING] gemini_call={time.monotonic() - t_call:.1f}s (thinking={thinking_level or 'default'})")
    raw_text = (interaction.output_text or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response.")

    parsed = extract_json_object(raw_text)
    briefing = [
        str(line).strip()
        for line in parsed.get("briefing", [])
        if str(line).strip()
    ][:3]
    fa_updates = [
        item for item in parsed.get("fa_updates", []) if isinstance(item, dict)
    ]
    foreign_updates = [
        item for item in parsed.get("foreign_updates", []) if isinstance(item, dict)
    ]

    curated_leagues: dict[str, list[dict[str, Any]]] = {}
    ai_leagues = parsed.get("leagues", {})

    for league in ("KBO", "MLB", "NPB"):
        pool = candidates_by_league[league]
        league_teams = catalog.get(league, [])
        chosen: list[dict[str, Any]] = []
        used_indices: set[int] = set()

        for entry in ai_leagues.get(league, []):
            try:
                idx = int(entry.get("index", 0))
            except (TypeError, ValueError):
                continue
            if idx < 1 or idx > len(pool) or idx in used_indices or pool[idx - 1].get("fa_watch"):
                continue
            used_indices.add(idx)

            base = dict(pool[idx - 1])
            new_title = str(entry.get("title") or "").strip()
            new_cat = str(entry.get("category") or "").strip()

            if new_title:
                base["display_title"] = new_title
                if base["lang"] != "ko":
                    base["translated"] = True
            if new_cat in valid_categories:
                base["category"] = new_cat

            extra_teams = match_teams_in_text(base["display_title"], league_teams)
            for tid in extra_teams:
                if tid not in base["team_ids"]:
                    base["team_ids"].append(tid)
            if any(tid in favorite_ids for tid in base["team_ids"]):
                base["is_favorite"] = True

            chosen.append(base)
            if len(chosen) >= max_per_league:
                break

        curated_leagues[league] = chosen

    if not any(curated_leagues.values()):
        raise RuntimeError("Gemini returned no usable article selections.")

    return briefing, curated_leagues, fa_updates, foreign_updates


def resolve_youtube_channel_id(handle: str) -> str | None:
    """Resolve a public official YouTube @handle to its UC... channel ID."""
    clean_handle = handle if handle.startswith("@") else f"@{handle}"
    url = f"https://www.youtube.com/{clean_handle}"
    try:
        resp = HTTP_SESSION.get(
            url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=YOUTUBE_TIMEOUT,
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


def fetch_raw_youtube_videos(
    channel_name: str,
    handle: str,
    lang: str,
    now_utc: datetime,
    channel_id: str | None = None,
    team_id: str | None = None,
    limit: int = 1,
    max_age_days: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch latest videos from YouTube's official public Atom RSS feed (without translating yet)."""
    resolved_id = channel_id or resolve_youtube_channel_id(handle)
    if not resolved_id:
        return []

    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={resolved_id}"
    parsed = None
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = HTTP_SESSION.get(rss_url, headers={"User-Agent": USER_AGENT}, timeout=YOUTUBE_TIMEOUT)
            if resp.status_code in (404, 429, 500, 502, 503, 504):
                last_exc = RuntimeError(f"HTTP {resp.status_code}")
                if attempt < 2:
                    time.sleep(0.6 * (attempt + 1))
                    continue
                break
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < 2:
                time.sleep(0.6 * (attempt + 1))
    if parsed is None:
        print(f"[WARN] YouTube RSS fetch failed ({handle}): {last_exc}", file=sys.stderr)
        return []

    videos: list[dict[str, Any]] = []
    fallback_videos: list[dict[str, Any]] = []
    for item in parsed.entries[: limit * 3]:
        title = (item.get("title") or "").strip()
        link = (item.get("link") or "").strip()
        video_id = (item.get("yt_videoid") or "").strip()
        if not title or not link:
            continue

        pub_dt = parse_published_dt(item)
        thumb = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else ""
        entry = {
            "title": title,
            "original_title": "",
            "link": link,
            "channel": channel_name,
            "handle": handle,
            "lang": lang,
            "team_id": team_id or "",
            "thumbnail": thumb,
            "translated": False,
            "age_label": format_relative_time(pub_dt, now_utc),
            "published_ts": pub_dt.timestamp() if pub_dt else 0.0,
        }
        if max_age_days is not None and pub_dt is not None:
            age_days = (now_utc - pub_dt).total_seconds() / 86400
            if age_days > max_age_days:
                if len(fallback_videos) < limit:
                    fallback_videos.append(entry)
                continue

        videos.append(entry)
        if len(videos) >= limit:
            break

    return videos if videos else fallback_videos


def collect_all_youtube_parallel(
    catalog: dict[str, list[dict[str, Any]]],
    favorite_ids: set[str],
    now_utc: datetime,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch ALL KBO (10), NPB (12), and MLB YouTube RSS feeds concurrently + batch-translate."""
    raw_by_league: dict[str, list[dict[str, Any]]] = {"KBO": [], "MLB": [], "NPB": []}
    jobs: list[tuple[str, str, str, str, str | None, str | None, int, int | None]] = []

    for team in catalog.get("KBO", []):
        jobs.append(
            ("KBO", team["name"], team.get("youtube_handle", ""), "ko", team.get("youtube_channel_id"), team["id"], 1, 180)
        )

    for team in catalog.get("NPB", []):
        jobs.append(
            ("NPB", team["name"], team.get("youtube_handle", ""), "ja", team.get("youtube_channel_id"), team["id"], 1, 180)
        )

    fav_mlb = [
        t for t in catalog.get("MLB", []) if t["id"] in favorite_ids and t.get("youtube_handle")
    ][:4]
    for team in fav_mlb:
        jobs.append(
            ("MLB", team["name"], team["youtube_handle"], "en", team.get("youtube_channel_id"), team["id"], 2, 60)
        )
    mlb_ch = LEAGUE_OFFICIAL_YOUTUBE["MLB"]
    jobs.append(
        ("MLB", mlb_ch["name"], mlb_ch["handle"], "en", mlb_ch.get("channel_id") or None, None, 5, 60)
    )

    # YouTube RSS 서버의 간헐적 503/404 방지를 위해 동시 요청 수를 6개로 제한합니다.
    with ThreadPoolExecutor(max_workers=6) as pool:
        future_map = {
            pool.submit(
                fetch_raw_youtube_videos,
                ch_name,
                handle,
                lang,
                now_utc,
                ch_id,
                tid,
                limit,
                max_age,
            ): league
            for (league, ch_name, handle, lang, ch_id, tid, limit, max_age) in jobs
        }
        for fut in as_completed(future_map):
            league = future_map[fut]
            try:
                raw_by_league[league].extend(fut.result())
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] YouTube worker failed ({league}): {exc}", file=sys.stderr)

    limits = {"KBO": 10, "NPB": 12, "MLB": 8}
    final_by_league: dict[str, list[dict[str, Any]]] = {}
    for league in ("KBO", "MLB", "NPB"):
        items = raw_by_league[league]
        items.sort(
            key=lambda v: (1 if v["team_id"] in favorite_ids else 0, v["published_ts"]),
            reverse=True,
        )
        final_by_league[league] = items[: limits[league]]

    # Batch-translate NPB (ja) and MLB (en) video titles concurrently (2 requests total!)
    with ThreadPoolExecutor(max_workers=2) as pool:
        ja_vids = final_by_league["NPB"]
        en_vids = final_by_league["MLB"]
        ja_fut = pool.submit(translate_batch_to_korean, [v["title"] for v in ja_vids], "ja") if ja_vids else None
        en_fut = pool.submit(translate_batch_to_korean, [v["title"] for v in en_vids], "en") if en_vids else None

        if ja_fut:
            for v, (tr_title, was_tr) in zip(ja_vids, ja_fut.result()):
                if was_tr:
                    v["original_title"] = v["title"]
                    v["title"] = tr_title
                    v["translated"] = True
        if en_fut:
            for v, (tr_title, was_tr) in zip(en_vids, en_fut.result()):
                if was_tr:
                    v["original_title"] = v["title"]
                    v["title"] = tr_title
                    v["translated"] = True

    return final_by_league


def merge_with_previous_youtube(
    fresh_by_league: dict[str, list[dict[str, Any]]],
    prev_by_league: dict[str, list[dict[str, Any]]] | None,
    now_utc: datetime,
    favorite_ids: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Preserve previously collected YouTube videos per channel/league when YouTube RSS has an outage (503/404)."""
    if not prev_by_league:
        return fresh_by_league
    favorite_ids = favorite_ids or set()
    limits = {"KBO": 10, "NPB": 12, "MLB": 8}
    merged: dict[str, list[dict[str, Any]]] = {}

    for league, limit in limits.items():
        fresh = list(fresh_by_league.get(league) or [])
        prev = list(prev_by_league.get(league) or [])
        if not prev:
            merged[league] = fresh[:limit]
            continue

        # KBO/NPB는 구단별 1영상, MLB는 채널·링크 기준으로 중복 제거하면서 누락 채널만 이전 목록에서 보완
        seen_links = {str(v.get("link") or "") for v in fresh if v.get("link")}
        seen_channels = {
            (str(v.get("team_id") or ""), str(v.get("handle") or "").lower())
            for v in fresh
            if v.get("team_id") or v.get("handle")
        }
        kept_prev: list[dict[str, Any]] = []
        for item in prev:
            if not isinstance(item, dict) or not item.get("link"):
                continue
            link = str(item["link"])
            ch_key = (str(item.get("team_id") or ""), str(item.get("handle") or "").lower())
            if link in seen_links:
                continue
            if league in ("KBO", "NPB") and ch_key in seen_channels:
                continue
            # MLB는 새 영상이 이미 1건 이상 들어왔고 같은 채널이면 이전 캐시를 섞지 않음
            if league == "MLB" and fresh and ch_key in seen_channels:
                continue
            copy_item = dict(item)
            ts = float(copy_item.get("published_ts") or 0)
            if ts > 0:
                copy_item["age_label"] = format_relative_time(datetime.fromtimestamp(ts, tz=timezone.utc), now_utc)
            kept_prev.append(copy_item)
            seen_links.add(link)
            if league in ("KBO", "NPB"):
                seen_channels.add(ch_key)

        combined = fresh + kept_prev
        combined.sort(
            key=lambda v: (
                1 if v.get("team_id") in favorite_ids else 0,
                float(v.get("published_ts") or 0.0),
            ),
            reverse=True,
        )
        merged[league] = combined[:limit]
        if kept_prev:
            print(
                f"[INFO] Preserved {len(kept_prev)} previous {league} YouTube video(s) due to RSS outage "
                f"(fresh={len(fresh)}, total={len(merged[league])})."
            )
    return merged


def load_previous_youtube(path: Path = DEFAULT_DATA_OUTPUT) -> dict[str, list[dict[str, Any]]]:
    """Read previously saved YouTube lists from docs/data.json as an outage fallback."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        yt = saved.get("youtube") if isinstance(saved, dict) else None
        return yt if isinstance(yt, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# MLB Stats API 팀 ID → docs/teams.json 팀 ID (한글 팀명·응원팀 표시용)
MLB_STATSAPI_TEAM_IDS: dict[int, str] = {
    108: "mlb-laa", 109: "mlb-az", 110: "mlb-bal", 111: "mlb-bos", 112: "mlb-chc",
    113: "mlb-cin", 114: "mlb-cle", 115: "mlb-col", 116: "mlb-det", 117: "mlb-hou",
    118: "mlb-kc", 119: "mlb-lad", 120: "mlb-wsh", 121: "mlb-nym", 133: "mlb-ath",
    134: "mlb-pit", 135: "mlb-sd", 136: "mlb-sea", 137: "mlb-sf", 138: "mlb-stl",
    139: "mlb-tb", 140: "mlb-tex", 141: "mlb-tor", 142: "mlb-min", 143: "mlb-phi",
    144: "mlb-atl", 145: "mlb-cws", 146: "mlb-mia", 147: "mlb-nyy", 158: "mlb-mil",
}

# 스코어 카드 정렬: 진행중 → 종료(최근 순) → 예정(빠른 순) → 연기·취소
SCORE_STATE_ORDER = {"live": 0, "final": 1, "scheduled": 2, "cancelled": 3}


def sort_score_games(games: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order score cards so live and just-finished games come first, then upcoming ones."""
    def key(g: dict[str, Any]) -> tuple[int, float]:
        ts = float(g.get("start_ts") or 0)
        rank = SCORE_STATE_ORDER.get(str(g.get("state")), 2)
        return (rank, -ts if rank == 1 else ts)

    return sorted(games, key=key)


def _mlb_status(g: dict[str, Any]) -> tuple[str, str, str]:
    """Return (state, Korean status label, detail) for an MLB Stats API game."""
    status = g.get("status", {}) or {}
    abstract = str(status.get("abstractGameState") or "")
    detailed = str(status.get("detailedState") or "")
    linescore = g.get("linescore", {}) or {}
    inning = linescore.get("currentInning")
    half = str(linescore.get("inningState") or linescore.get("inningHalf") or "")

    if detailed.startswith("Postponed"):
        return "cancelled", "연기", ""
    if detailed.startswith("Cancelled"):
        return "cancelled", "취소", ""
    if detailed.startswith("Suspended"):
        return "live", "서스펜디드", f"{inning}회" if inning else ""
    if abstract == "Final":
        extra = f"{inning}회" if isinstance(inning, int) and inning > 9 else ""
        return "final", "종료", extra
    if abstract == "Live":
        if detailed.startswith(("Warmup", "Pre-Game")):
            return "scheduled", "경기전", ""
        half_ko = {"Top": "초", "Middle": "초 종료", "Bottom": "말", "End": "말 종료"}.get(half, "")
        detail = f"{inning}회{half_ko}" if inning else ""
        if detailed.startswith("Delayed"):
            return "live", "지연", detail
        return "live", "진행중", detail
    if detailed.startswith("Delayed"):
        return "scheduled", "지연", ""
    if detailed.startswith(("Pre-Game", "Warmup")):
        return "scheduled", "경기전", ""
    return "scheduled", "예정", ""


def _mlb_note_and_box(g: dict[str, Any], state: str, pk: Any) -> tuple[str, dict[str, Any]]:
    """Build the card note (W/L/S or probable starters) and the tap-to-open box (line score)."""
    decisions = g.get("decisions") or {}
    def person(p: Any) -> str:
        p = p if isinstance(p, dict) else {}
        return player_names.token("mlb", p.get("id"), p.get("fullName"))

    dec = [(label, person(decisions.get(key))) for key, label in (("winner", "승"), ("loser", "패"), ("save", "세"))]
    dec = [(label, name) for label, name in dec if name]
    teams = g.get("teams", {}) or {}
    away_sp = person(teams.get("away", {}).get("probablePitcher"))
    home_sp = person(teams.get("home", {}).get("probablePitcher"))

    note = ""
    if state == "final" and dec:
        note = " · ".join(f"{label} {name}" for label, name in dec)
    elif state == "scheduled" and away_sp and home_sp:
        note = f"선발 {away_sp} vs {home_sp}"

    box: dict[str, Any] = {"url": f"https://www.mlb.com/gameday/{pk}" if pk else "", "notes": []}
    linescore = g.get("linescore") or {}
    innings = linescore.get("innings") or []
    if state in ("live", "final") and innings:
        def runs(side: str, inn: dict[str, Any]) -> str:
            val = (inn.get(side) or {}).get("runs")
            if val is None:
                return "X" if side == "home" and state == "final" else ""
            return str(val)

        box["line"] = {
            "away": [runs("away", inn) for inn in innings],
            "home": [runs("home", inn) for inn in innings],
        }
        lt = linescore.get("teams") or {}
        box["rhe"] = {
            side: [str((lt.get(side) or {}).get(k, "")) for k in ("runs", "hits", "errors")]
            for side in ("away", "home")
        }
    if dec:
        box["notes"].append(["승·패·세", " · ".join(f"{label} {name}" for label, name in dec)])
    if away_sp and home_sp:
        box["notes"].append(["선발", f"{away_sp} vs {home_sp}"])
    venue = str((g.get("venue") or {}).get("name") or "").strip()
    if venue:
        box["notes"].append(["구장", venue])
    return note, box


def _format_pitcher_line(name: str, ip: str, r: int | None, er: int | None, so: int | None, dec: str = "") -> str:
    """Format a compact Korean starter line: '원태인 7이닝 무실점 7K (승)'."""
    parts = [name]
    if ip:
        parts.append(f"{ip}이닝")
    if r is not None:
        if r == 0:
            parts.append("무실점")
        elif er is not None and er != r:
            parts.append(f"{r}실점({er}자책)")
        else:
            parts.append(f"{r}실점")
    if so is not None and so > 0:
        parts.append(f"{so}K")
    if dec:
        parts.append(f"({dec})")
    return " ".join(parts)


def _format_batter_line(name: str, ab: int, h: int, hr: int, rbi: int, r: int) -> str:
    """Format a compact Korean key-batter line: '디아즈 4타수 2안타(1홈런) 3타점'."""
    hit_part = f"{ab}타수 {h}안타" if ab > 0 else f"{h}안타"
    if hr > 0:
        hit_part += f"({hr}홈런)"
    extras = []
    if rbi > 0:
        extras.append(f"{rbi}타점")
    if r > 0 and not extras:
        extras.append(f"{r}득점")
    return " ".join([name, hit_part, *extras])


def _extract_mlb_box_highlights(bx: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract starter pitcher + top 3 key batters per team from MLB /game/{pk}/boxscore."""
    teams = bx.get("teams") or {}
    out: dict[str, dict[str, Any]] = {}
    for side in ("away", "home"):
        t = teams.get(side) or {}
        players = t.get("players") or {}
        pitcher_ids = t.get("pitchers") or []
        sp_line = ""
        if pitcher_ids:
            p0 = players.get(f"ID{pitcher_ids[0]}") or {}
            person = p0.get("person") or {}
            st = (p0.get("stats") or {}).get("pitching") or {}
            ip = str(st.get("inningsPitched") or "").strip()
            pname = player_names.token("mlb", person.get("id"), person.get("fullName"))
            if pname and ip:
                dec = "승" if st.get("wins") else "패" if st.get("losses") else ""
                sp_line = _format_pitcher_line(
                    pname, ip, _to_int(st.get("runs")), _to_int(st.get("earnedRuns")), _to_int(st.get("strikeOuts")), dec
                )

        batter_scored: list[tuple[float, str]] = []
        for bid in t.get("batters") or []:
            bp = players.get(f"ID{bid}") or {}
            person = bp.get("person") or {}
            st = (bp.get("stats") or {}).get("batting") or {}
            ab = _to_int(st.get("atBats")) or 0
            h = _to_int(st.get("hits")) or 0
            hr = _to_int(st.get("homeRuns")) or 0
            rbi = _to_int(st.get("rbi")) or 0
            r = _to_int(st.get("runs")) or 0
            d2 = _to_int(st.get("doubles")) or 0
            d3 = _to_int(st.get("triples")) or 0
            if hr < 1 and h < 2 and rbi < 2:
                continue
            bname = player_names.token("mlb", person.get("id"), person.get("fullName"))
            if not bname:
                continue
            score = hr * 4.0 + rbi * 2.0 + h * 1.5 + d2 * 0.6 + d3 * 1.2 + r * 0.4
            batter_scored.append((score, _format_batter_line(bname, ab, h, hr, rbi, r)))

        batter_scored.sort(key=lambda x: -x[0])
        batters = [line for _, line in batter_scored[:3]]
        if sp_line or batters:
            out[side] = {"sp": sp_line, "batters": batters}
    return out


def attach_mlb_box(card: dict[str, Any]) -> None:
    """Attach starter pitcher + key batters summary to a live/final MLB score card."""
    pk = card.get("_mlb_pk")
    if not pk or card.get("state") not in ("live", "final"):
        return
    try:
        resp = HTTP_SESSION.get(
            f"https://statsapi.mlb.com/api/v1/game/{pk}/boxscore",
            headers={"User-Agent": USER_AGENT},
            timeout=7,
        )
        if not resp.ok:
            return
        hl = _extract_mlb_box_highlights(resp.json() or {})
        if hl:
            card.setdefault("box", {"notes": []})["highlights"] = hl
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] MLB boxscore fetch failed ({pk}): {exc}", file=sys.stderr)


def fetch_mlb_official_scores(
    now_utc: datetime, team_short_by_id: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Fetch official MLB games/scores (Spring Training, Regular, Postseason) via MLB Stats API.

    Covers yesterday, today, and tomorrow in US Eastern time (DST-aware), so last night's finals,
    today's live/upcoming games, and tomorrow's probable starters are all shown.
    """
    team_short_by_id = team_short_by_id or {}
    now_et = now_utc.astimezone(US_ET)
    dates_to_check = [
        (now_et - timedelta(days=1)).strftime("%Y-%m-%d"),
        now_et.strftime("%Y-%m-%d"),
        (now_et + timedelta(days=1)).strftime("%Y-%m-%d"),
    ]
    game_type_labels = {
        "S": "시범",
        "E": "연습",
        "A": "올스타",
        "R": "정규",
        "F": "WC",
        "D": "DS",
        "L": "CS",
        "W": "WS",
    }

    games: list[dict[str, Any]] = []
    seen_pks: set[int] = set()

    def team_info(side: dict[str, Any]) -> tuple[str, str]:
        team = side.get("team", {}) or {}
        team_id = MLB_STATSAPI_TEAM_IDS.get(int(team.get("id") or 0), "")
        name = team_short_by_id.get(team_id) or str(
            team.get("teamName") or team.get("shortName") or team.get("name") or "-"
        )
        return name, team_id

    for date_str in dates_to_check:
        try:
            resp = HTTP_SESSION.get(
                "https://statsapi.mlb.com/api/v1/schedule",
                params={"sportId": 1, "date": date_str, "hydrate": "linescore,team,decisions,probablePitcher"},
                headers={"User-Agent": USER_AGENT},
                timeout=8,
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
                away_name, away_id = team_info(away)
                home_name, home_id = team_info(home)
                state, status_label, detail = _mlb_status(g)

                start_dt = parse_iso_utc(g.get("gameDate"))
                start_kst = start_dt.astimezone(KST) if start_dt else None
                show_score = state in ("live", "final")
                note, box = _mlb_note_and_box(g, state, pk)

                games.append(
                    {
                        "_mlb_pk": pk,
                        "date": date_str,
                        "game_type": game_type_labels.get(g.get("gameType", ""), ""),
                        "away_team": away_name,
                        "home_team": home_name,
                        "away_id": away_id,
                        "home_id": home_id,
                        "away_score": away.get("score") if show_score else None,
                        "home_score": home.get("score") if show_score else None,
                        "status": status_label,
                        "state": state,
                        "detail": detail,
                        "note": note,
                        "box": box,
                        "start_kst": start_kst.strftime("%m-%d %H:%M") if start_kst else "",
                        "start_ts": int(start_dt.timestamp()) if start_dt else 0,
                    }
                )

    ordered = sort_score_games(games)[:48]
    targets = [c for c in ordered if c.get("state") in ("live", "final")]
    if targets:
        with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
            list(pool.map(attach_mlb_box, targets))
    for c in ordered:
        c.pop("_mlb_pk", None)
    return ordered


# KBO 공식 홈페이지·스포츠나비는 봇 UA를 막을 수 있어 일반 브라우저 UA로 요청합니다(수집 1회당 각 2건).
SCORE_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)

# KBO 공식 홈페이지 구단 코드 → docs/teams.json 팀 ID
KBO_TEAM_CODES: dict[str, str] = {
    "HT": "kbo-kia", "LG": "kbo-lg", "SS": "kbo-samsung", "OB": "kbo-doosan", "KT": "kbo-kt",
    "SK": "kbo-ssg", "LT": "kbo-lotte", "HH": "kbo-hanwha", "NC": "kbo-nc", "WO": "kbo-kiwoom",
}

# 스포츠나비(Yahoo! JAPAN) 팀 표기 → docs/teams.json 팀 ID
NPB_YAHOO_TEAMS: dict[str, str] = {
    "巨人": "npb-giants", "ヤクルト": "npb-swallows", "DeNA": "npb-baystars", "中日": "npb-dragons",
    "阪神": "npb-tigers", "広島": "npb-carp", "西武": "npb-lions", "日本ハム": "npb-fighters",
    "ロッテ": "npb-marines", "オリックス": "npb-buffaloes", "ソフトバンク": "npb-hawks", "楽天": "npb-eagles",
}

# 스포츠나비 섹션 제목 → 경기 구분 라벨 (앞에서부터 먼저 일치하는 항목 사용)
NPB_SECTION_TYPES: list[tuple[str, str]] = [
    ("交流戦", "교류전"), ("オープン戦", "시범"), ("クライマックス", "CS"), ("日本シリーズ", "일본S"),
    ("オールスター", "올스타"), ("セ・リーグ", "정규"), ("パ・リーグ", "정규"),
]


def _to_int(value: Any) -> int | None:
    text = str(value if value is not None else "").strip()
    return int(text) if text.isdigit() else None


def _kbo_game_to_card(g: dict[str, Any], team_short_by_id: dict[str, str]) -> dict[str, Any] | None:
    """Convert one KBO official GetKboGameList row into a dashboard score card."""
    away_code, home_code = str(g.get("AWAY_ID") or ""), str(g.get("HOME_ID") or "")
    away_id, home_id = KBO_TEAM_CODES.get(away_code, ""), KBO_TEAM_CODES.get(home_code, "")
    away_name = team_short_by_id.get(away_id) or str(g.get("AWAY_NM") or away_code).strip()
    home_name = team_short_by_id.get(home_id) or str(g.get("HOME_NM") or home_code).strip()
    if not away_name or not home_name:
        return None

    game_state = str(g.get("GAME_STATE_SC") or "").strip()
    cancel_id = str(g.get("CANCEL_SC_ID") or "0").strip()
    cancel_name = str(g.get("CANCEL_SC_NM") or "").strip()
    inning = _to_int(g.get("GAME_INN_NO"))
    half = "초" if str(g.get("GAME_TB_SC") or "") == "T" else "말"

    if game_state == "3":
        state, status = "final", "종료"
        if cancel_id not in ("", "0") and cancel_name and cancel_name != "정상경기":
            detail = cancel_name
        else:
            detail = f"{inning}회" if inning and inning > 9 else ""
    elif game_state == "4" or cancel_id not in ("", "0"):
        state, status, detail = "cancelled", (cancel_name or "취소"), ""
    elif game_state == "2":
        state, status, detail = "live", "진행중", (f"{inning}회{half}" if inning else "")
    else:
        state, status, detail = "scheduled", "예정", ""

    sc_id = _to_int(g.get("GAME_SC_ID"))
    sr_id = _to_int(g.get("SR_ID"))
    sc_name = str(g.get("GAME_SC_NM") or "").strip()
    game_type = (
        {1: "시범", 3: "PS", 4: "와카", 5: "준PO", 7: "PO", 8: "KS", 9: "올스타"}.get(sr_id if sr_id is not None else -1)
        or {0: "정규", 4: "시범"}.get(sc_id if sc_id is not None else -1)
        or sc_name.replace("경기", "")
    )
    header_no = _to_int(g.get("HEADER_NO")) or 0
    if header_no > 0:
        game_type = f"{game_type} DH{header_no}".strip()

    start_dt = None
    try:
        start_dt = datetime.strptime(f"{g.get('G_DT')} {g.get('G_TM')}", "%Y%m%d %H:%M").replace(tzinfo=KST)
    except (TypeError, ValueError):
        pass

    def nm(key: str) -> str:
        return str(g.get(key) or "").strip()

    note = ""
    if state == "final":
        parts = [f"승 {nm('W_PIT_P_NM')}" if nm("W_PIT_P_NM") else "", f"패 {nm('L_PIT_P_NM')}" if nm("L_PIT_P_NM") else "",
                 f"세 {nm('SV_PIT_P_NM')}" if nm("SV_PIT_P_NM") else ""]
        note = " · ".join(x for x in parts if x)
    elif state == "scheduled" and nm("T_PIT_P_NM") and nm("B_PIT_P_NM"):
        note = f"선발 {nm('T_PIT_P_NM')} vs {nm('B_PIT_P_NM')}"
    venue = nm("S_NM")
    if venue and state in ("scheduled", "live"):
        note = f"{note} · {venue}" if note else venue

    show_score = state in ("live", "final")
    gid = str(g.get("G_ID") or "").strip()
    gdt = str(g.get("G_DT") or "").strip()
    box: dict[str, Any] = {
        "url": (
            f"https://www.koreabaseball.com/Schedule/GameCenter/Main.aspx?gameDate={gdt}&gameId={gid}"
            + ("&section=REVIEW" if state == "final" else "")
        ) if gid and gdt else "",
        "notes": [],
    }
    if state == "scheduled" and nm("T_PIT_P_NM") and nm("B_PIT_P_NM"):
        box["notes"].append(["선발", f"{nm('T_PIT_P_NM')} vs {nm('B_PIT_P_NM')}"])
    if venue:
        box["notes"].append(["구장", venue + (f" · {nm('TV_IF')}" if nm("TV_IF") and state != "final" else "")])
    return {
        "_kbo_gid": gid,
        "_kbo_sr": str(g.get("SR_ID") if g.get("SR_ID") is not None else "0"),
        "box": box,
        "date": start_dt.strftime("%Y-%m-%d") if start_dt else gdt,
        "game_type": game_type,
        "away_team": away_name,
        "home_team": home_name,
        "away_id": away_id,
        "home_id": home_id,
        "away_score": _to_int(g.get("T_SCORE_CN")) if show_score else None,
        "home_score": _to_int(g.get("B_SCORE_CN")) if show_score else None,
        "status": status,
        "state": state,
        "detail": detail,
        "note": note,
        "start_kst": start_dt.strftime("%m-%d %H:%M") if start_dt else "",
        "start_ts": int(start_dt.timestamp()) if start_dt else 0,
    }


KBO_BOX_NOTE_LABELS = ("결승타", "홈런", "3루타", "2루타", "도루", "실책", "폭투")


def _kbo_ws_post(method: str, form: dict[str, str]) -> dict[str, Any] | None:
    resp = HTTP_SESSION.post(
        f"https://www.koreabaseball.com/ws/Schedule.asmx/{method}",
        data=form,
        headers={
            "User-Agent": SCORE_BROWSER_UA,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.koreabaseball.com/Schedule/GameCenter/Main.aspx",
            "Origin": "https://www.koreabaseball.com",
        },
        timeout=8,
    )
    if not resp.ok:
        return None
    data = json.loads(resp.content.decode("utf-8", "replace"))
    return data if isinstance(data, dict) else None


def _kbo_table_rows(raw: Any) -> list[list[str]]:
    """Rows of a KBO GameCenter table JSON ({"rows":[{"row":[{"Text":...}]}]}) as plain text."""
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    out: list[list[str]] = []
    for r in (obj or {}).get("rows", []) or []:
        cells = [_strip_tags(str(c.get("Text") or "")) for c in (r.get("row") or []) if isinstance(c, dict)]
        if cells:
            out.append(cells)
    return out


def _kbo_table_with_headers(raw: Any) -> tuple[list[str], list[list[str]]]:
    """(header cells, body rows) from a KBO GameCenter JSON table."""
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return [], []
    if not isinstance(obj, dict):
        return [], []
    headers: list[str] = []
    for h in obj.get("headers") or []:
        cells = [_strip_tags(str(c.get("Text") or "")) for c in (h.get("row") or []) if isinstance(c, dict)]
        if cells:
            headers = cells
            break
    rows = _kbo_table_rows(obj)
    return headers, rows


def _extract_kbo_box_highlights(bx: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract starter pitcher + top 3 key batters per team from KBO GetBoxScoreScroll."""
    arr_h = bx.get("arrHitter") if isinstance(bx.get("arrHitter"), list) else []
    arr_p = bx.get("arrPitcher") if isinstance(bx.get("arrPitcher"), list) else []
    out: dict[str, dict[str, Any]] = {}
    for idx, side in enumerate(("away", "home")):
        sp_line = ""
        if idx < len(arr_p) and isinstance(arr_p[idx], dict):
            phdr, prows = _kbo_table_with_headers(arr_p[idx].get("table"))
            if phdr and prows:
                col_i = {name: i for i, name in enumerate(phdr)}
                # Prefer row explicitly marked 선발, otherwise first pitcher row
                i_role = col_i.get("등판", -1)
                sp_row = next((r for r in prows if i_role >= 0 and i_role < len(r) and "선발" in r[i_role]), prows[0])
                def pget(key: str) -> str:
                    ci = col_i.get(key, -1)
                    return sp_row[ci].strip() if 0 <= ci < len(sp_row) else ""

                pname = pget("선수명")
                ip = pget("이닝")
                dec = pget("결과")
                if pname and ip:
                    sp_line = _format_pitcher_line(
                        pname, ip, _to_int(pget("실점")), _to_int(pget("자책")), _to_int(pget("삼진")), dec
                    )

        batter_scored: list[tuple[float, str]] = []
        if idx < len(arr_h) and isinstance(arr_h[idx], dict):
            t1 = _kbo_table_rows(arr_h[idx].get("table1"))
            t2 = _kbo_table_rows(arr_h[idx].get("table2"))
            t3 = _kbo_table_rows(arr_h[idx].get("table3"))
            for i in range(min(len(t1), len(t3))):
                if len(t1[i]) < 3 or len(t3[i]) < 4:
                    continue
                bname = t1[i][2].strip()
                if not bname or bname == "합계":
                    continue
                ab = _to_int(t3[i][0]) or 0
                h = _to_int(t3[i][1]) or 0
                rbi = _to_int(t3[i][2]) or 0
                r = _to_int(t3[i][3]) or 0
                hr = 0
                if i < len(t2):
                    for cell in t2[i]:
                        for tok in cell.split():
                            if re.search(r"홈$", tok):
                                hr += 1
                if hr < 1 and h < 2 and rbi < 2:
                    continue
                score = hr * 4.0 + rbi * 2.0 + h * 1.5 + r * 0.4
                batter_scored.append((score, _format_batter_line(bname, ab, h, hr, rbi, r)))

        batter_scored.sort(key=lambda x: -x[0])
        batters = [line for _, line in batter_scored[:3]]
        if sp_line or batters:
            out[side] = {"sp": sp_line, "batters": batters}
    return out


def attach_kbo_box(card: dict[str, Any]) -> None:
    """Add line score, R/H/E/B, starter/key-batter highlights, and game notes to a live/final KBO card."""
    gid = card.get("_kbo_gid") or ""
    if not gid or card.get("state") not in ("live", "final"):
        return
    form = {"leId": "1", "srId": card.get("_kbo_sr") or "0", "seasonId": gid[:4], "gameId": gid}
    box = card.setdefault("box", {"notes": []})
    try:
        sb = _kbo_ws_post("GetScoreBoardScroll", form)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] KBO scoreboard fetch failed ({gid}): {exc}", file=sys.stderr)
        sb = None
    if sb:
        inn = _kbo_table_rows(sb.get("table2"))
        rhe = _kbo_table_rows(sb.get("table3"))
        if len(inn) >= 2:
            played = max(
                (i + 1 for i in range(max(len(inn[0]), len(inn[1])))
                 if any(i < len(r) and r[i] not in ("-", "") for r in inn[:2])),
                default=0,
            )
            played = max(played, 9 if card.get("state") == "final" else played)
            away_line = [("" if v == "-" else v) for v in inn[0][:played]]
            home_line = [("" if v == "-" else v) for v in inn[1][:played]]
            # Home side didn't bat in the last inning of a finished game → "X", like the official sheet.
            if card.get("state") == "final" and home_line and home_line[-1] == "" and away_line and away_line[-1] != "":
                home_line[-1] = "X"
            box["line"] = {"away": away_line, "home": home_line}
        if len(rhe) >= 2:
            box["rhe"] = {"away": rhe[0][:3], "home": rhe[1][:3]}
            if len(rhe[0]) >= 4 and len(rhe[1]) >= 4:
                box["rhe_b"] = {"away": rhe[0][3], "home": rhe[1][3]}
        extra = []
        if str(sb.get("CROWD_CN") or "").strip():
            extra.append(f"관중 {str(sb.get('CROWD_CN')).strip()}명")
        if str(sb.get("USE_TM") or "").strip():
            extra.append(f"경기시간 {str(sb.get('USE_TM')).strip()}")
        if extra:
            box["notes"].append(["경기정보", " · ".join(extra)])
    if card.get("state") == "final" or sb:
        try:
            bx = _kbo_ws_post("GetBoxScoreScroll", form)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] KBO boxscore fetch failed ({gid}): {exc}", file=sys.stderr)
            bx = None
        if bx:
            for row in _kbo_table_rows(bx.get("tableEtc")):
                if len(row) >= 2 and row[0] in KBO_BOX_NOTE_LABELS and row[1]:
                    box["notes"].append([row[0], row[1][:160]])
            hl = _extract_kbo_box_highlights(bx)
            if hl:
                box["highlights"] = hl
    if card.get("note") and card.get("state") == "final":
        box["notes"].insert(0, ["승·패·세", card["note"]])


def fetch_kbo_scores(
    now_utc: datetime, team_short_by_id: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Fetch yesterday/today/tomorrow KBO games (시범·정규·포스트시즌) from the KBO official site.

    Returns [] in the off-season or on any failure, so the dashboard falls back to its guide banner.
    """
    team_short_by_id = team_short_by_id or {}
    now_kst = now_utc.astimezone(KST)
    games: list[dict[str, Any]] = []
    seen: set[str] = set()
    for day in (now_kst - timedelta(days=1), now_kst, now_kst + timedelta(days=1)):
        date_key = day.strftime("%Y%m%d")
        try:
            resp = HTTP_SESSION.post(
                "https://www.koreabaseball.com/ws/Main.asmx/GetKboGameList",
                data={"leId": "1", "srId": "0,1,3,4,5,6,7,8,9", "date": date_key},
                headers={
                    "User-Agent": SCORE_BROWSER_UA,
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": "https://www.koreabaseball.com/Schedule/Schedule.aspx",
                    "Origin": "https://www.koreabaseball.com",
                },
                timeout=8,
            )
            if not resp.ok:
                print(f"[WARN] KBO score fetch HTTP {resp.status_code} ({date_key})", file=sys.stderr)
                continue
            rows = json.loads(resp.content.decode("utf-8", "replace")).get("game") or []
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] KBO score fetch failed ({date_key}): {exc}", file=sys.stderr)
            continue
        for g in rows:
            if not isinstance(g, dict):
                continue
            gid = str(g.get("G_ID") or "")
            if gid and gid in seen:
                continue
            seen.add(gid)
            card = _kbo_game_to_card(g, team_short_by_id)
            if card:
                games.append(card)
    targets = [c for c in games if c.get("state") in ("live", "final")]
    if targets:
        with ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            list(pool.map(attach_kbo_box, targets))
    for c in games:
        c.pop("_kbo_gid", None)
        c.pop("_kbo_sr", None)
    return sort_score_games(games)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_npb_yahoo_schedule(page: str, day: datetime, team_short_by_id: dict[str, str]) -> list[dict[str, Any]]:
    """Parse the score cards (#gm_card) of a スポーツナビ NPB daily schedule page."""
    start = page.find('id="gm_card"')
    if start < 0:
        return []
    module = page[start:]
    end = module.find('id="gm_sch"')
    if end > 0:
        module = module[:end]

    games: list[dict[str, Any]] = []
    sections = re.split(r'<h1 class="bb-score__title">', module)[1:]
    for sec_idx, section in enumerate(sections):
        section = section.split("</section>", 1)[0]
        title = _strip_tags(section.split("</h1>", 1)[0])
        game_type = next((label for key, label in NPB_SECTION_TYPES if key in title), "")
        if "ファーム" in title:
            continue
        for card_idx, chunk in enumerate(section.split('<li class="bb-score__item">')[1:]):
            def grab(pattern: str) -> str:
                m = re.search(pattern, chunk, re.S)
                return _strip_tags(m.group(1)) if m else ""

            home_jp = grab(r'bb-score__homeLogo[^"]*">(.*?)</p>')
            away_jp = grab(r'bb-score__awayLogo[^"]*">(.*?)</p>')
            if not home_jp or not away_jp:
                continue
            home_score = _to_int(grab(r'bb-score__score--left"\s*>(.*?)</span>'))
            away_score = _to_int(grab(r'bb-score__score--right"\s*>(.*?)</span>'))
            status_jp = grab(r'bb-score__link">(.*?)</p>')
            venue = grab(r'bb-score__venue">(.*?)</span>')
            players = [_strip_tags(x) for x in re.findall(r'bb-score__player">(.*?)</li>', chunk, re.S)]
            gid_m = re.search(r"/npb/game/(\d+)/", chunk)

            start_dt = day.replace(hour=0, minute=0, second=0, microsecond=0)
            inning_m = re.search(r"(\d+)回(表|裏)", status_jp)
            time_m = re.fullmatch(r"(\d{1,2}):(\d{2})", status_jp)
            detail = ""
            if "試合終了" in status_jp:
                state, status = "final", "종료"
                ext = re.search(r"延長(\d+)回", status_jp)
                detail = f"{ext.group(1)}회" if ext else ""
            elif "中止" in status_jp or "ノーゲーム" in status_jp:
                state, status = "cancelled", ("노게임" if "ノーゲーム" in status_jp else "취소")
            elif "サスペンデッド" in status_jp:
                state, status = "live", "서스펜디드"
            elif inning_m:
                state, status = "live", "진행중"
                detail = f"{inning_m.group(1)}회{'초' if inning_m.group(2) == '表' else '말'}"
            elif "試合中" in status_jp:
                state, status = "live", "진행중"
            elif time_m:
                state, status = "scheduled", "예정"
                start_dt = start_dt.replace(hour=int(time_m.group(1)), minute=int(time_m.group(2)))
            elif home_score is not None and away_score is not None and status_jp and "前" not in status_jp:
                state, status = "live", "진행중"
            else:
                state, status = "scheduled", "예정"

            home_id, away_id = NPB_YAHOO_TEAMS.get(home_jp, ""), NPB_YAHOO_TEAMS.get(away_jp, "")
            note = ""
            if state == "final":
                marks = {"(勝)": "승", "(敗)": "패", "(Ｓ)": "세", "(S)": "세"}
                picked: dict[str, str] = {}
                for ptxt in players:
                    for mark, label in marks.items():
                        if ptxt.startswith(mark) and label not in picked:
                            picked[label] = ptxt[len(mark):].strip()
                note = " · ".join(f"{k} {picked[k]}" for k in ("승", "패", "세") if picked.get(k))
            elif venue and state in ("scheduled", "live"):
                note = venue

            show_score = state in ("live", "final")
            games.append(
                {
                    "game_id": gid_m.group(1) if gid_m else "",
                    "box": {
                        "url": (
                            f"https://baseball.yahoo.co.jp/npb/game/{gid_m.group(1)}/"
                            + ("stats" if state in ("live", "final") else "top")
                        ) if gid_m else "",
                        "notes": [["구장", venue]] if venue else [],
                    },
                    "date": day.strftime("%Y-%m-%d"),
                    "game_type": game_type,
                    "away_team": team_short_by_id.get(away_id) or away_jp,
                    "home_team": team_short_by_id.get(home_id) or home_jp,
                    "away_id": away_id,
                    "home_id": home_id,
                    "away_score": away_score if show_score else None,
                    "home_score": home_score if show_score else None,
                    "status": status,
                    "state": state,
                    "detail": detail,
                    "note": note,
                    "start_kst": start_dt.strftime("%m-%d %H:%M") if time_m else start_dt.strftime("%m-%d"),
                    # 시작 시각을 모르는 카드는 날짜 + 페이지 순서로 정렬되도록 초 단위 오프셋을 둡니다.
                    "start_ts": int(start_dt.timestamp()) + (0 if time_m else sec_idx * 100 + card_idx),
                }
            )
    return games


def _html_table_rows(table_html: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.S):
        cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        if any(cells):
            rows.append(cells)
    return rows


def parse_npb_yahoo_game(page: str, team_short_by_id: dict[str, str] | None = None) -> dict[str, Any]:
    """Line score (away first), H/E, W/L/S and home runs from a スポーツナビ game top page."""
    team_short_by_id = team_short_by_id or {}
    box: dict[str, Any] = {"notes": []}
    table = re.search(r'<table[^>]*id="ing_brd"[^>]*>(.*?)</table>', page, re.S) or re.search(
        r'<table[^>]*class="(?:[^"]*\s)?bb-gameScoreTable[\s"][^>]*>(.*?)</table>', page, re.S
    )
    if table:
        rows = _html_table_rows(table.group(1))
        header = next((r for r in rows if "計" in r), None)
        teams = [r for r in rows if r is not header and len(r) >= 4]
        if header and len(teams) >= 2:
            n_inn = sum(1 for c in header[: header.index("計")] if c.isdigit())

            def split(r: list[str]) -> tuple[list[str], list[str]]:
                vals = r[-(n_inn + 3):]
                return vals[:n_inn], vals[n_inn:n_inn + 3]

            a_line, a_rhe = split(teams[0])
            h_line, h_rhe = split(teams[1])
            box["line"] = {"away": a_line, "home": h_line}
            if len(a_rhe) == 3 and len(h_rhe) == 3:
                box["rhe"] = {"away": a_rhe, "home": h_rhe}

    def section_trs(section_id: str) -> list[tuple[str, str]]:
        """(row header text, raw <td> html) of a section's table."""
        m = re.search(rf'<section[^>]*id="{section_id}"[^>]*>(.*?)</section>', page, re.S)
        out = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1) if m else "", re.S):
            th = re.search(r"<th[^>]*>(.*?)</th>", tr, re.S)
            td = re.search(r"<td[^>]*>(.*?)</td>", tr, re.S)
            if th and td:
                out.append((_strip_tags(th.group(1)), td.group(1)))
        return out

    def players(td: str, team: str) -> list[tuple[str, str]]:
        """(name token, trailing text) for each player link in a cell."""
        found = []
        for m in re.finditer(r'<a[^>]*href="[^"]*/npb/player/(\d+)/[^"]*"[^>]*>(.*?)</a>([^<]*)', td, re.S):
            found.append((player_names.token("npb", m.group(1), _strip_tags(m.group(2)), team), _strip_tags(m.group(3))))
        if not found:  # no links: keep the plain text
            text = _strip_tags(re.sub(r'<span[^>]*bb-gameTable__team[^>]*>.*?</span>', "", td, flags=re.S))
            if text:
                name = re.split(r"\s*\(", text, 1)[0].strip()
                found.append((name, text[len(name):]))
        return found

    dec = []
    labels = {"勝利投手": "승", "敗戦投手": "패", "セーブ": "세"}
    for head, td in section_trs("pit_rec"):
        label = labels.get(head.strip())
        team_m = re.search(r'bb-gameTable__team[^>]*>(.*?)</span>', td, re.S)
        team_jp = _strip_tags(team_m.group(1)) if team_m else ""
        team = team_short_by_id.get(NPB_YAHOO_TEAMS.get(team_jp, ""), team_jp)
        found = players(td, team)
        if label and found and found[0][0]:
            dec.append(f"{label} {found[0][0]}")
    if dec:
        box["decisions"] = " · ".join(dec)
        box["notes"].append(["승·패·세", box["decisions"]])

    homers = []
    for head, td in section_trs("homerun"):
        team = team_short_by_id.get(NPB_YAHOO_TEAMS.get(head.strip(), ""), head.strip())
        hits = [f"{name} {npb_homer_detail(rest)}".strip() for name, rest in players(td, team) if name]
        if hits:
            homers.append(f"{team}: " + ", ".join(hits[:6]))
    if homers:
        box["notes"].append(["홈런", " / ".join(homers)])
    return box


def npb_homer_detail(text: str) -> str:
    """'8号(4回表ソロ)' → '8호(4회초 솔로)'."""
    t = unicodedata.normalize("NFKC", text or "").strip()
    t = re.sub(r"(\d+)号", r"\1호", t)
    t = re.sub(r"(\d+)回表", r"\1회초 ", t)
    t = re.sub(r"(\d+)回裏", r"\1회말 ", t)
    t = re.sub(r"(\d+)回", r"\1회 ", t)
    for jp, ko in (("ランニング", "러닝 "), ("満塁", "만루"), ("ソロ", "솔로"), ("2ラン", "투런"), ("3ラン", "스리런"), ("代打", "대타 "), ("サヨナラ", "끝내기 ")):
        t = t.replace(jp, ko)
    return re.sub(r"\s+\)", ")", re.sub(r"\s+", " ", t)).strip()


def attach_npb_box(card: dict[str, Any], team_short_by_id: dict[str, str] | None = None) -> None:
    gid = card.get("game_id") or ""
    if not gid or card.get("state") not in ("live", "final"):
        return
    try:
        resp = HTTP_SESSION.get(
            f"https://baseball.yahoo.co.jp/npb/game/{gid}/top",
            headers={"User-Agent": SCORE_BROWSER_UA},
            timeout=8,
        )
        if not resp.ok:
            return
        parsed = parse_npb_yahoo_game(resp.content.decode("utf-8", "replace"), team_short_by_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] NPB game box fetch failed ({gid}): {exc}", file=sys.stderr)
        return
    box = card.setdefault("box", {"notes": []})
    for key in ("line", "rhe"):
        if parsed.get(key):
            box[key] = parsed[key]
    if parsed.get("decisions") and card.get("state") == "final":
        card["note"] = parsed.pop("decisions")
    parsed.pop("decisions", None)
    innings = len((parsed.get("line") or {}).get("away") or [])
    if card.get("state") == "final" and innings > 9 and not card.get("detail"):
        card["detail"] = f"{innings}회"
    box["notes"] = parsed.get("notes", []) + box.get("notes", [])


def fetch_npb_scores(
    now_utc: datetime, team_short_by_id: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Fetch yesterday/today/tomorrow NPB 1군 games (오픈전·정규·교류전·CS·일본시리즈) from スポーツナビ.

    Japan time equals KST. Returns [] in the off-season or on any failure.
    """
    team_short_by_id = team_short_by_id or {}
    now_kst = now_utc.astimezone(KST)
    games: list[dict[str, Any]] = []
    seen: set[str] = set()
    for day in (now_kst - timedelta(days=1), now_kst, now_kst + timedelta(days=1)):
        url = f"https://baseball.yahoo.co.jp/npb/schedule/?date={day.strftime('%Y-%m-%d')}"
        try:
            resp = HTTP_SESSION.get(url, headers={"User-Agent": SCORE_BROWSER_UA}, timeout=8)
            if not resp.ok:
                print(f"[WARN] NPB score fetch HTTP {resp.status_code} ({day:%Y-%m-%d})", file=sys.stderr)
                continue
            for card in parse_npb_yahoo_schedule(resp.content.decode("utf-8", "replace"), day, team_short_by_id):
                key = card.get("game_id") or f"{card['date']}|{card['away_team']}|{card['home_team']}"
                if key in seen:
                    continue
                seen.add(key)
                games.append(card)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] NPB score fetch failed ({day:%Y-%m-%d}): {exc}", file=sys.stderr)
    targets = [c for c in games if c.get("state") in ("live", "final")]
    if targets:
        with ThreadPoolExecutor(max_workers=min(6, len(targets))) as pool:
            list(pool.map(lambda c: attach_npb_box(c, team_short_by_id), targets))
    return sort_score_games(games)


def fetch_all_scores(now_utc: datetime, catalog: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Fetch MLB/KBO/NPB score cards in parallel; a failing league just returns []."""
    shorts = {
        lg: {t["id"]: t.get("short") or t.get("name", "") for t in catalog.get(lg, [])}
        for lg in ("MLB", "KBO", "NPB")
    }
    jobs = {"MLB": fetch_mlb_official_scores, "KBO": fetch_kbo_scores, "NPB": fetch_npb_scores}
    result: dict[str, list[dict[str, Any]]] = {lg: [] for lg in jobs}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {pool.submit(fn, now_utc, shorts[lg]): lg for lg, fn in jobs.items()}
        for fut in as_completed(futures):
            lg = futures[fut]
            try:
                result[lg] = fut.result()
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] {lg} score fetch crashed: {exc}", file=sys.stderr)
    return result


# ---------------------------------------------------------------------------
# Standings + individual leaderboards (📊 순위·기록)
# ---------------------------------------------------------------------------
RECORD_TOP_N = 5


def _default_record_season() -> str:
    """Season label when a page doesn't say: Jan–Feb still shows last year's final records."""
    now = datetime.now(KST)
    return str(now.year if now.month >= 3 else now.year - 1)


def _get_page(url: str, timeout: int = 10) -> str:
    resp = HTTP_SESSION.get(url, headers={"User-Agent": SCORE_BROWSER_UA}, timeout=timeout)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.content.decode("utf-8", "replace")


def _num(value: Any) -> float | None:
    text = str(value or "").strip().replace(",", "")
    m = re.fullmatch(r"(-?\d+)\s+(\d)/3", text)  # KBO innings "146 1/3"
    if m:
        return int(m.group(1)) + int(m.group(2)) / 3
    try:
        return float(text)
    except ValueError:
        return None


def _rank_rows(rows: list[dict[str, Any]], key: str, ascending: bool = False, top: int = RECORD_TOP_N) -> list[dict[str, Any]]:
    """Sort player dicts by a numeric key and give competition ranks (1, 2, 2, 4)."""
    usable = [r for r in rows if _num(r.get(key)) is not None]
    usable.sort(key=lambda r: _num(r.get(key)) or 0.0, reverse=not ascending)
    out: list[dict[str, Any]] = []
    prev = None
    rank = 0
    for i, r in enumerate(usable):
        val = _num(r.get(key))
        if val != prev:
            rank = i + 1
            prev = val
        if rank > top or len(out) >= top + 2:
            break
        out.append({"rank": rank, "name": r["name"], "team": r["team"], "team_id": r["team_id"], "value": str(r.get(key))})
    return out


def _table_after_header(page: str, must_have: str) -> tuple[list[str], list[list[str]]]:
    """First HTML table whose header row contains `must_have`: (header, data rows of the same width)."""
    for table in re.findall(r"<table[^>]*>(.*?)</table>", page, re.S):
        rows = _html_table_rows(table)
        for i, r in enumerate(rows):
            norm = [re.sub(r"\s+", "", c) for c in r]
            if must_have in norm:
                body = [x for x in rows[i + 1:] if len(x) == len(r)]
                return norm, body
    return [], []


# ---- KBO -------------------------------------------------------------------
KBO_RECORD_BASE = "https://www.koreabaseball.com/Record"
# (label, page, sort code or "" for the official qualified default, column, ascending)
KBO_HITTING_CATS = (
    ("타율", "Player/HitterBasic/Basic1.aspx", "", "AVG", False),
    ("홈런", "Player/HitterBasic/Basic1.aspx", "HR_CN", "HR", False),
    ("타점", "Player/HitterBasic/Basic1.aspx", "RBI_CN", "RBI", False),
    ("안타", "Player/HitterBasic/Basic1.aspx", "HIT_CN", "H", False),
    ("득점", "Player/HitterBasic/Basic1.aspx", "RUN_CN", "R", False),
    ("도루", "Player/Runner/Basic.aspx", "SB_CN", "SB", False),
    ("출루율", "Player/HitterBasic/Basic2.aspx", "OBP_RT", "OBP", False),
    ("장타율", "Player/HitterBasic/Basic2.aspx", "SLG_RT", "SLG", False),
    ("OPS", "Player/HitterBasic/Basic2.aspx", "OPS_RT", "OPS", False),
    ("루타", "Player/HitterBasic/Basic1.aspx", "TB_CN", "TB", False),
    ("2루타", "Player/HitterBasic/Basic1.aspx", "H2_CN", "2B", False),
    ("볼넷", "Player/HitterBasic/Basic2.aspx", "BB_CN", "BB", False),
)
KBO_PITCHING_CATS = (
    ("평균자책", "Player/PitcherBasic/Basic1.aspx", "", "ERA", True),
    ("승리", "Player/PitcherBasic/Basic1.aspx", "W_CN", "W", False),
    ("세이브", "Player/PitcherBasic/Basic1.aspx", "SV_CN", "SV", False),
    ("홀드", "Player/PitcherBasic/Basic1.aspx", "HOLD_CN", "HLD", False),
    ("탈삼진", "Player/PitcherBasic/Basic1.aspx", "KK_CN", "SO", False),
    # The site sorts WHIP the wrong way round, so rank the qualified default list locally.
    ("WHIP", "Player/PitcherBasic/Basic1.aspx", "", "WHIP", True),
    ("승률", "Player/PitcherBasic/Basic1.aspx", "WRA_RT", "WPCT", False),
    ("이닝", "Player/PitcherBasic/Basic1.aspx", "INN2_CN", "IP", False),
    ("QS", "Player/PitcherBasic/Basic2.aspx", "QS_CN", "QS", False),
    ("피안타율", "Player/PitcherBasic/Basic2.aspx", "OAVG_RT", "AVG", True),
)


def _kbo_player_rows(page: str, team_ids: dict[str, str]) -> list[dict[str, Any]]:
    header, body = _table_after_header(page, "선수명")
    if not header:
        return []
    out = []
    for r in body:
        row = dict(zip(header, r))
        name = row.get("선수명", "")
        team = row.get("팀명", "")
        if not name:
            continue
        row.update({"name": name, "team": team, "team_id": team_ids.get(team, "")})
        out.append(row)
    return out


def fetch_kbo_records(team_short_by_id: dict[str, str]) -> dict[str, Any]:
    team_ids = {short: tid for tid, short in team_short_by_id.items()}
    pages: dict[tuple[str, str], str] = {}
    wanted = sorted({(page, code) for cats in (KBO_HITTING_CATS, KBO_PITCHING_CATS) for _, page, code, _, _ in cats})
    wanted += [("TeamRank/TeamRankDaily.aspx", ""), ("Team/Hitter/Basic1.aspx", ""), ("Team/Pitcher/Basic1.aspx", "")]

    def load(key: tuple[str, str]) -> tuple[tuple[str, str], str]:
        page, code = key
        url = f"{KBO_RECORD_BASE}/{page}" + (f"?sort={code}" if code else "")
        try:
            return key, _get_page(url)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] KBO record page failed ({page} {code}): {exc}", file=sys.stderr)
            return key, ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        for key, text in pool.map(load, wanted):
            pages[key] = text

    season = ""
    season_block = re.search(r"ddlSeason.*?</select>", pages.get(("Player/HitterBasic/Basic1.aspx", ""), ""), re.S)
    if season_block:
        opt = re.search(r"<option[^>]*selected[^>]*>", season_block.group(0))
        val = re.search(r'value="(\d{4})"', opt.group(0)) if opt else None
        season = val.group(1) if val else ""
    result: dict[str, Any] = {"season": season or _default_record_season(), "standings": [], "leaders": []}

    # Team standings (+ team AVG/HR and ERA when the team record pages parse).
    header, body = _table_after_header(pages.get(("TeamRank/TeamRankDaily.aspx", ""), ""), "팀명")
    if header and "승률" in header:
        def team_table(key: str) -> dict[str, dict[str, str]]:
            h, b = _table_after_header(pages.get((key, ""), ""), "팀명")
            return {row.get("팀명", ""): row for row in (dict(zip(h, x)) for x in b)}

        t_hit = team_table("Team/Hitter/Basic1.aspx")
        t_pit = team_table("Team/Pitcher/Basic1.aspx")
        extra = [("타율", t_hit, "AVG"), ("홈런", t_hit, "HR"), ("득점", t_hit, "R"), ("평자", t_pit, "ERA")]
        extra = [e for e in extra if any(e[2] in v for v in e[1].values())]

        def compact_l10(text: str) -> str:
            m = re.fullmatch(r"(\d+)승(\d+)무(\d+)패", text)
            if not m:
                return text
            w, d, l = m.groups()
            return f"{w}승{l}패" if d == "0" else f"{w}승{d}무{l}패"

        rows = []
        for r in body:
            row = dict(zip(header, r))
            team = row.get("팀명", "")
            if not team or team not in team_ids:
                continue
            cells = [row.get("경기", ""), row.get("승", ""), row.get("패", ""), row.get("무", ""), row.get("승률", ""),
                     row.get("게임차", ""), compact_l10(row.get("최근10경기", "")), row.get("연속", ""),
                     row.get("홈", ""), row.get("방문", "")]
            cells += [(src.get(team) or {}).get(col, "") for _, src, col in extra]
            rows.append({"rank": row.get("순위", ""), "team": team, "team_id": team_ids.get(team, ""), "cells": cells})
        if rows:
            result["standings"].append({
                "name": "KBO 리그",
                "columns": ["경기", "승", "패", "무", "승률", "게임차", "최근10", "연속", "홈", "원정"] + [e[0] for e in extra],
                "rows": rows,
            })

    section: dict[str, Any] = {"name": "", "hitting": [], "pitching": []}
    for group, cats in (("hitting", KBO_HITTING_CATS), ("pitching", KBO_PITCHING_CATS)):
        for label, page, code, col, asc in cats:
            players = _kbo_player_rows(pages.get((page, code), ""), team_ids)
            ranked = _rank_rows(players, col, ascending=asc)
            if ranked:
                section[group].append({"cat": label, "rows": ranked})
    if section["hitting"] or section["pitching"]:
        result["leaders"].append(section)
    return result


# ---- MLB -------------------------------------------------------------------
MLB_DIVISIONS = ((201, "AL 동부"), (202, "AL 중부"), (200, "AL 서부"), (204, "NL 동부"), (205, "NL 중부"), (203, "NL 서부"))
MLB_HITTING_CATS = (
    ("battingAverage", "타율"), ("homeRuns", "홈런"), ("runsBattedIn", "타점"), ("hits", "안타"), ("runs", "득점"),
    ("stolenBases", "도루"), ("onBasePercentage", "출루율"), ("sluggingPercentage", "장타율"),
    ("onBasePlusSlugging", "OPS"), ("doubles", "2루타"), ("triples", "3루타"), ("walks", "볼넷"), ("totalBases", "루타"),
)
MLB_PITCHING_CATS = (
    ("earnedRunAverage", "평균자책"), ("wins", "승리"), ("saves", "세이브"), ("holds", "홀드"), ("strikeouts", "탈삼진"),
    ("walksAndHitsPerInningPitched", "WHIP"), ("inningsPitched", "이닝"), ("strikeoutsPer9Inn", "9이닝당 탈삼진"),
    ("strikeoutWalkRatio", "K/BB"), ("winPercentage", "승률"),
)
MLB_VERIFIED_CATS = {
    "battingAverage", "homeRuns", "runsBattedIn", "hits", "runs", "stolenBases", "onBasePercentage",
    "sluggingPercentage", "onBasePlusSlugging", "doubles", "walks", "earnedRunAverage", "wins", "saves", "holds",
    "strikeouts", "walksAndHitsPerInningPitched", "inningsPitched", "strikeoutsPer9Inn",
}


def _mlb_json(url: str) -> dict[str, Any]:
    resp = HTTP_SESSION.get(url, timeout=10)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}")
    data = resp.json()
    return data if isinstance(data, dict) else {}


def _mlb_streak(streak: dict[str, Any]) -> str:
    num = streak.get("streakNumber")
    kind = {"wins": "승", "losses": "패"}.get(str(streak.get("streakType") or ""))
    return f"{num}{kind}" if num and kind else ""


def _mlb_standings(season: int, team_short_by_id: dict[str, str]) -> list[dict[str, Any]]:
    data = _mlb_json(
        "https://statsapi.mlb.com/api/v1/standings?leagueId=103,104"
        f"&season={season}&standingsTypes=regularSeason"
    )
    by_div = {(r.get("division") or {}).get("id"): r.get("teamRecords") or [] for r in data.get("records", [])}
    groups = []
    for div_id, name in MLB_DIVISIONS:
        rows = []
        for tr in by_div.get(div_id, []):
            tid = MLB_STATSAPI_TEAM_IDS.get((tr.get("team") or {}).get("id"), "")
            splits = {s.get("type"): s for s in (tr.get("records") or {}).get("splitRecords", []) if isinstance(s, dict)}
            wl = lambda key: f"{splits[key].get('wins', 0)}-{splits[key].get('losses', 0)}" if key in splits else ""  # noqa: E731
            diff = tr.get("runDifferential")
            rows.append({
                "rank": str(tr.get("divisionRank") or len(rows) + 1),
                "team": team_short_by_id.get(tid) or (tr.get("team") or {}).get("name", ""),
                "team_id": tid,
                "cells": [
                    str(tr.get("wins", "")), str(tr.get("losses", "")), str(tr.get("winningPercentage", "")),
                    str(tr.get("gamesBack", "")), str(tr.get("wildCardGamesBack", "")), wl("lastTen"),
                    _mlb_streak(tr.get("streak") or {}),
                    wl("home"), wl("away"), str(tr.get("runsScored", "")), str(tr.get("runsAllowed", "")),
                    (f"+{diff}" if isinstance(diff, int) and diff > 0 else str(diff if diff is not None else "")),
                ],
            })
        if rows:
            groups.append({
                "name": name,
                "columns": ["승", "패", "승률", "게임차", "WC차", "최근10", "연속", "홈", "원정", "득점", "실점", "득실"],
                "rows": rows,
            })
    return groups


def _mlb_leaders(season: int, group: str, cats: tuple[tuple[str, str], ...], team_short_by_id: dict[str, str]) -> list[dict[str, Any]]:
    def call(keys: list[str]) -> list[dict[str, Any]]:
        data = _mlb_json(
            "https://statsapi.mlb.com/api/v1/stats/leaders?leaderCategories=" + ",".join(keys)
            + f"&statGroup={group}&season={season}&sportId=1&limit={RECORD_TOP_N}"
        )
        return data.get("leagueLeaders") or []

    keys = [k for k, _ in cats]
    try:
        found = call(keys)
    except Exception:  # noqa: BLE001
        found = call([k for k in keys if k in MLB_VERIFIED_CATS])
    by_cat = {lc.get("leaderCategory"): lc.get("leaders") or [] for lc in found if isinstance(lc, dict)}
    out = []
    for key, label in cats:
        rows = []
        for x in by_cat.get(key, [])[:RECORD_TOP_N]:
            tid = MLB_STATSAPI_TEAM_IDS.get((x.get("team") or {}).get("id"), "")
            rows.append({
                "rank": x.get("rank", len(rows) + 1),
                "name": player_names.token(
                    "mlb", (x.get("person") or {}).get("id"), (x.get("person") or {}).get("fullName", "")
                ),
                "team": team_short_by_id.get(tid) or (x.get("team") or {}).get("name", ""),
                "team_id": tid,
                "value": str(x.get("value", "")),
            })
        if rows:
            out.append({"cat": label, "rows": rows})
    return out


def fetch_mlb_records(now_utc: datetime, team_short_by_id: dict[str, str]) -> dict[str, Any]:
    season = now_utc.astimezone(US_ET).year
    standings = _mlb_standings(season, team_short_by_id)
    played = sum(int(r["cells"][0] or 0) + int(r["cells"][1] or 0) for g in standings for r in g["rows"])
    if not played:  # off-season / before Opening Day: show last season's final table
        season -= 1
        standings = _mlb_standings(season, team_short_by_id)
    section = {
        "name": "",
        "hitting": _mlb_leaders(season, "hitting", MLB_HITTING_CATS, team_short_by_id),
        "pitching": _mlb_leaders(season, "pitching", MLB_PITCHING_CATS, team_short_by_id),
    }
    return {
        "season": str(season),
        "standings": standings,
        "leaders": [section] if section["hitting"] or section["pitching"] else [],
    }


# ---- NPB (スポーツナビ) -------------------------------------------------------
NPB_TEAM_CHARS = {
    "神": "npb-tigers", "巨": "npb-giants", "デ": "npb-baystars", "広": "npb-carp", "ヤ": "npb-swallows", "中": "npb-dragons",
    "日": "npb-fighters", "ソ": "npb-hawks", "オ": "npb-buffaloes", "ロ": "npb-marines", "楽": "npb-eagles", "西": "npb-lions",
}
NPB_CENTRAL_IDS = {"npb-tigers", "npb-giants", "npb-baystars", "npb-carp", "npb-swallows", "npb-dragons"}
# (label, page kind, Yahoo sort type or "" for the qualified default list, column, ascending)
NPB_HITTING_CATS = (
    ("타율", "batter", "", "打率", False),
    ("홈런", "batter", "hr", "本塁打", False),
    ("타점", "batter", "rbi", "打点", False),
    ("안타", "batter", "*", "安打", False),
    ("득점", "batter", "*", "得点", False),
    ("도루", "batter", "sb", "盗塁", False),
    ("출루율", "batter", "", "出塁率", False),
    ("장타율", "batter", "", "長打率", False),
    ("OPS", "batter", "", "OPS", False),
    ("2루타", "batter", "*", "二塁打", False),
    ("볼넷", "batter", "*", "四球", False),
    ("득점권 타율", "batter", "", "得点圏", False),
)
NPB_PITCHING_CATS = (
    ("평균자책", "pitcher", "", "防御率", True),
    ("승리", "pitcher", "w", "勝利", False),
    ("세이브", "pitcher", "sv", "セーブ", False),
    ("홀드", "pitcher", "hld", "ホールド", False),
    ("HP", "pitcher", "*", "HP", False),
    ("탈삼진", "pitcher", "*", "奪三振", False),
    ("WHIP", "pitcher", "", "WHIP", True),
    ("이닝", "pitcher", "*", "投球回", False),
    ("QS", "pitcher", "*", "QS", False),
    ("피안타율", "pitcher", "", "被打率", True),
    ("9이닝당 탈삼진", "pitcher", "", "奪三振率", False),
)


def _npb_player_rows(page: str, team_short_by_id: dict[str, str]) -> list[dict[str, Any]]:
    for table in re.findall(r"<table[^>]*>(.*?)</table>", page, re.S):
        raw_rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S):
            cells = [_strip_tags(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
            if any(cells):
                pid = re.search(r'href="[^"]*/npb/player/(\d+)/', tr)
                raw_rows.append((cells, pid.group(1) if pid else ""))
        if not raw_rows:
            continue
        header = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", c)) for c in raw_rows[0][0]]
        if "選手名" not in header:
            continue
        out = []
        for r, pid in raw_rows[1:]:
            if len(r) != len(header):
                continue
            row = dict(zip(header, r))
            m = re.match(r"(.+?)\s*\(\s*(\S)\s*\)\s*$", row.get("選手名", ""))
            if not m:
                continue
            tid = NPB_TEAM_CHARS.get(m.group(2), "")
            row.update({
                "name": player_names.token("npb", pid, m.group(1).strip(), team_short_by_id.get(tid, m.group(2))),
                "team_char": m.group(2),
                "team_id": tid,
                "team": team_short_by_id.get(tid, m.group(2)),
            })
            out.append(row)
        return out
    return []


def _npb_standings(page: str, team_short_by_id: dict[str, str]) -> list[dict[str, Any]]:
    groups = []
    for table in re.findall(r"<table[^>]*>(.*?)</table>", page, re.S):
        rows = _html_table_rows(table)
        header = [re.sub(r"\s+", "", c) for c in rows[0]] if rows else []
        if "チーム名" not in header or "勝率" not in header:
            continue
        out = []
        for r in rows[1:]:
            if len(r) != len(header):
                continue
            row = dict(zip(header, r))
            tid = NPB_YAHOO_TEAMS.get(row.get("チーム名", ""), "")
            if not tid:
                continue
            cells = [row.get(k, "") for k in ("試合", "勝利", "敗戦", "引分", "勝率", "勝差", "残試合", "得点", "失点", "本塁打", "盗塁", "打率", "防御率", "失策")]
            out.append({"rank": row.get("順位", "").replace("優勝", "1"), "team": team_short_by_id.get(tid, row.get("チーム名", "")), "team_id": tid, "cells": cells})
        if not out:
            continue
        ids = {r["team_id"] for r in out}
        name = "센트럴" if ids <= NPB_CENTRAL_IDS else "퍼시픽" if not ids & NPB_CENTRAL_IDS else "교류전"
        if any(g["name"] == name for g in groups):
            continue
        groups.append({
            "name": name,
            "columns": ["경기", "승", "패", "무", "승률", "게임차", "잔여", "득점", "실점", "홈런", "도루", "타율", "평자", "실책"],
            "rows": out,
            "note": "게임차는 바로 위 순위 팀과의 차이",
        })
    return groups


def fetch_npb_records(team_short_by_id: dict[str, str]) -> dict[str, Any]:
    base = "https://baseball.yahoo.co.jp/npb"
    wanted: list[tuple[str, str, str]] = [("standings", "", "")]
    for kind in ("1", "2"):
        for cats in (NPB_HITTING_CATS, NPB_PITCHING_CATS):
            for _, page, sort, _, _ in cats:
                if sort != "*" and (kind, page, sort) not in wanted:
                    wanted.append((kind, page, sort))

    def load(key: tuple[str, str, str]) -> tuple[tuple[str, str, str], str]:
        kind, page, sort = key
        url = f"{base}/standings/" if kind == "standings" else f"{base}/stats/{page}?gameKindId={kind}" + (f"&type={sort}" if sort else "")
        try:
            return key, _get_page(url)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] NPB record page failed ({url}): {exc}", file=sys.stderr)
            return key, ""

    with ThreadPoolExecutor(max_workers=6) as pool:
        pages = dict(pool.map(load, wanted))

    page0 = pages.get(("standings", "", ""), "")
    season_m = re.search(r"(20\d\d)年", page0)
    result: dict[str, Any] = {
        "season": season_m.group(1) if season_m else _default_record_season(),
        "standings": _npb_standings(page0, team_short_by_id),
        "leaders": [],
    }
    for kind, name in (("1", "센트럴"), ("2", "퍼시픽")):
        section: dict[str, Any] = {"name": name, "hitting": [], "pitching": []}
        for group, cats, page in (("hitting", NPB_HITTING_CATS, "batter"), ("pitching", NPB_PITCHING_CATS, "pitcher")):
            parsed = {
                sort: _npb_player_rows(text, team_short_by_id)
                for (k, p, sort), text in pages.items()
                if k == kind and p == page
            }
            union: dict[tuple[str, str], dict[str, Any]] = {}
            for rows in parsed.values():
                for r in rows:
                    union.setdefault((r["name"], r["team_char"]), r)
            for label, _, sort, col, asc in cats:
                pool_rows = parsed.get(sort, []) if sort != "*" else list(union.values())
                ranked = _rank_rows(pool_rows, col, ascending=asc)
                if ranked:
                    section[group].append({"cat": label, "rows": ranked})
        if section["hitting"] or section["pitching"]:
            result["leaders"].append(section)
    return result


# ---- KBO 기록실: 구단별 전체 선수 시즌 기록 (docs/kbo_stats.json) ----------------
# KBO 공식 기록실은 ASP.NET 페이지라 '구단 선택'·'페이지 넘김'이 폼 다시 보내기(postback)로 동작합니다.
# 페이지 종류마다 한 번 GET한 폼 상태로 10개 구단을 동시에 POST하고, 30명이 넘으면 다음 페이지를 이어 받습니다.
KBO_STATS_PATH = Path("docs/kbo_stats.json")
KBO_STATS_TTL_HOURS = 6  # 시즌 중: 6시간 안에 받은 기록이 있으면 재사용
KBO_STATS_OFFSEASON_TTL_HOURS = 24 * 7  # 11~2월(비시즌): 기록이 바뀌지 않으니 일주일
KBO_FORM_PREFIX = "ctl00$ctl00$ctl00$cphContents$cphContents$cphContents$"
KBO_TEAM_CODES = {"삼성": "SS", "KT": "KT", "KIA": "HT", "LG": "LG", "두산": "OB",
                  "SSG": "SK", "롯데": "LT", "NC": "NC", "한화": "HH", "키움": "WO"}
KBO_STATS_PAGES = {
    "hitters": ("Player/HitterBasic/Basic1.aspx", "Player/HitterBasic/Basic2.aspx",
                "Player/HitterBasic/Detail1.aspx", "Player/Runner/Basic.aspx"),
    "pitchers": ("Player/PitcherBasic/Basic1.aspx", "Player/PitcherBasic/Basic2.aspx",
                 "Player/PitcherBasic/Detail1.aspx", "Player/PitcherBasic/Detail2.aspx"),
}


def _kbo_form_fields(page: str) -> dict[str, str]:
    """Hidden inputs + currently selected <select> values of an ASP.NET page (what the browser would post back)."""
    fields: dict[str, str] = {}
    for tag in re.findall(r"<input[^>]*type=\"hidden\"[^>]*>", page):
        name = re.search(r'name="([^"]+)"', tag)
        if name:
            value = re.search(r'value="([^"]*)"', tag)
            fields[name.group(1)] = html.unescape(value.group(1)) if value else ""
    for name, body in re.findall(r'<select name="([^"]+)"[^>]*>(.*?)</select>', page, re.S):
        sel = re.search(r'<option selected="selected" value="([^"]*)"', body)
        fields[name] = html.unescape(sel.group(1)) if sel else ""
    return fields


def _kbo_postback(session: requests.Session, url: str, page: str, target: str, **values: str) -> str:
    form = _kbo_form_fields(page)
    form.update({"__EVENTTARGET": KBO_FORM_PREFIX + target, "__EVENTARGUMENT": ""})
    for key, val in values.items():
        form[KBO_FORM_PREFIX + key] = val
    resp = session.post(url, data=form, headers={"User-Agent": SCORE_BROWSER_UA, "Referer": url}, timeout=15)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.content.decode("utf-8", "replace")


def _kbo_stat_rows(page: str) -> tuple[list[str], list[tuple[str, str, str, list[str]]]]:
    """(stat column names, [(playerId, name, team, values)]) from a KBO player record table."""
    table = re.search(r"<table[^>]*class=\"tData01[^\"]*\"[^>]*>(.*?)</table>", page, re.S) or re.search(
        r"<table[^>]*>(.*?)</table>", page, re.S
    )
    if not table:
        return [], []
    header = [_strip_tags(h) for h in re.findall(r"<th[^>]*>(.*?)</th>", table.group(1), re.S)]
    if "선수명" not in header:
        return [], []
    i_name, i_team = header.index("선수명"), header.index("팀명") if "팀명" in header else -1
    keep = [i for i, h in enumerate(header) if h not in ("순위", "선수명", "팀명")]
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(1), re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(cells) != len(header):
            continue
        pid = re.search(r"playerId=(\d+)", cells[i_name])
        name = _strip_tags(cells[i_name])
        if not pid or not name:
            continue
        team = _strip_tags(cells[i_team]) if i_team >= 0 else ""
        rows.append((pid.group(1), name, team, [_strip_tags(cells[i]) for i in keep]))
    return [header[i] for i in keep], rows


def _kbo_pager_count(page: str) -> int:
    return len(set(re.findall(r"ucPager_btnNo(\d+)", page))) or 1


# 쪽을 나눌 때 기준으로 쓸 열(값이 고르게 퍼진 누적 기록일수록 좋음). 앞에 있는 열부터 고릅니다.
KBO_SPLIT_SORT_PREFERENCE = ("PA", "TBF", "IP", "G", "P/G", "GO", "SO")


def _kbo_sort_code(page: str) -> str:
    """Sort code (e.g. 'PA_CN') of the best column to split pages by, read from the table header links."""
    codes = {}
    for th in re.findall(r"<th[^>]*>(.*?)</th>", page, re.S):
        code = re.search(r"sort\('(\w+)'\)", th)
        if code:
            codes[_strip_tags(th)] = code.group(1)
    return next((codes[c] for c in KBO_SPLIT_SORT_PREFERENCE if c in codes), "")


def _kbo_stat_value(text: str) -> Any:
    """'0.312' → 0.312, '146 1/3' → '146 1/3' (innings stay text), '-' / '' → None."""
    t = (text or "").strip().replace(",", "")
    if t in ("", "-"):
        return None
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d*\.\d+", t):
        return float(t)
    return t


def fetch_kbo_player_stats(team_short_by_id: dict[str, str], season_hint: str = "") -> dict[str, Any]:
    """Every KBO player's regular-season record (all 10 clubs) + the official qualified lists."""
    team_ids = {short: tid for tid, short in team_short_by_id.items()}
    groups: dict[str, dict[str, Any]] = {g: {"cols": [], "players": {}} for g in KBO_STATS_PAGES}
    qualified: dict[str, list[str]] = {g: [] for g in KBO_STATS_PAGES}
    season = ""
    errors = 0

    def base_page(session: requests.Session, path: str) -> tuple[str, str]:
        url = f"{KBO_RECORD_BASE}/{path}"
        resp = session.get(url, headers={"User-Agent": SCORE_BROWSER_UA}, timeout=15)
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}")
        page = resp.content.decode("utf-8", "replace")
        if season_hint and _kbo_form_fields(page).get(KBO_FORM_PREFIX + "ddlSeason$ddlSeason") != season_hint:
            page = _kbo_postback(session, url, page, "ddlSeason$ddlSeason", **{"ddlSeason$ddlSeason": season_hint})
        return url, page

    def all_pages(session: requests.Session, url: str, first: str, split_by_sort: bool = True) -> list[str]:
        """Every row of a (possibly multi-page) list.

        KBO 사이트는 같은 기록끼리의 순서를 요청마다 섞어서, '다음 쪽'을 받으면 쪽 경계의 선수가 빠지거나 겹칠 수
        있습니다. 그래서 30명이 넘으면 한 열을 기준으로 큰 순(DESC)·작은 순(ASC) 첫 쪽을 각각 받아 합칩니다.
        60명 이하면 이 두 쪽이 모든 선수를 덮고, 더 많으면 두 순서의 모든 쪽을 받습니다.
        """
        count = _kbo_pager_count(first)
        if count == 1:
            return [first]
        code = _kbo_sort_code(first) if split_by_sort else ""
        if not code:
            pages = [first]
            for n in range(2, count + 1):
                pages.append(_kbo_postback(session, url, pages[-1], f"ucPager$btnNo{n}"))
            return pages
        pages = [first]
        for order in ("DESC", "ASC"):
            sorted_first = _kbo_postback(
                session, url, first, "lbtnOrderBy", hfOrderByCol=code, hfOrderBy=order
            )
            pages.append(sorted_first)
            if count > 2:
                for n in range(2, count + 1):
                    pages.append(_kbo_postback(session, url, pages[-1], f"ucPager$btnNo{n}"))
        return pages

    def team_job(path: str, code: str) -> list[str]:
        # 구단마다 새 접속(세션)으로 받습니다. KBO 서버는 세션별로 화면 상태를 기억해서,
        # 같은 세션으로 여러 구단을 동시에 요청하면 서로 섞여 일부 선수가 빠집니다.
        with requests.Session() as session:
            url, page = base_page(session, path)
            team_page = _kbo_postback(session, url, page, "ddlTeam$ddlTeam", **{"ddlTeam$ddlTeam": code})
            return all_pages(session, url, team_page)

    def qualified_job(group: str) -> tuple[str, list[str], str]:
        # 공식 규정타석·규정이닝 명단: 구단을 고르지 않은 기본 화면(타율·평균자책 순).
        # 다른 열로 정렬하면 전체 선수 명단으로 바뀌므로 '다음 쪽'으로만 넘깁니다.
        with requests.Session() as session:
            url, page = base_page(session, KBO_STATS_PAGES[group][0])
            found = _kbo_form_fields(page).get(KBO_FORM_PREFIX + "ddlSeason$ddlSeason", "")
            return group, all_pages(session, url, page, split_by_sort=False), found

    with ThreadPoolExecutor(max_workers=12) as pool:
        for res in pool.map(lambda g: _safe_call(qualified_job, g), ("hitters", "pitchers")):
            if res is None:
                errors += 1
                continue
            group, pages, found = res
            season = season or found
            for pg in pages:
                qualified[group] += [pid for pid, *_ in _kbo_stat_rows(pg)[1]]
        jobs = {
            pool.submit(_safe_call, team_job, path, code): (group, path)
            for group, paths in KBO_STATS_PAGES.items()
            for path in paths
            for code in KBO_TEAM_CODES.values()
        }
        for fut in as_completed(jobs):
            group, path = jobs[fut]
            pages = fut.result()
            if pages is None:
                errors += 1
                continue
            g = groups[group]
            for pg in pages:
                cols, rows = _kbo_stat_rows(pg)
                for pid, name, team, values in rows:
                    p = g["players"].setdefault(pid, {"name": name, "team": team, "stats": {}})
                    for col, val in zip(cols, values):
                        if path.endswith("Runner/Basic.aspx") and col == "G":
                            continue  # 주루 기록의 경기 수는 타격 경기 수와 같은 값이라 중복
                        if col not in g["cols"]:
                            g["cols"].append(col)
                        p["stats"].setdefault(col, _kbo_stat_value(val))

    out: dict[str, Any] = {"season": season or season_hint or _default_record_season(), "errors": errors}
    for group, g in groups.items():
        cols = g["cols"]
        out[group] = {
            "cols": cols,
            "rows": [
                [int(pid), p["name"], team_ids.get(p["team"], "")] + [p["stats"].get(c) for c in cols]
                for pid, p in sorted(g["players"].items(), key=lambda kv: (kv[1]["team"], kv[1]["name"]))
            ],
        }
        out[f"qualified_{group}"] = [int(pid) for pid in dict.fromkeys(qualified[group])]
    return out


def _safe_call(fn: Any, *args: Any, retries: int = 1) -> Any:
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return fn(*args)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                time.sleep(0.5)
    print(f"[WARN] KBO stats page failed ({getattr(fn, '__name__', 'call')}): {last_exc}", file=sys.stderr)
    return None


def kbo_stats_due(now_kst: datetime, path: Path = KBO_STATS_PATH) -> bool:
    """Refresh only when the saved file is missing or stale (6 hours in season, a week in the off-season)."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        age_h = (now_kst.timestamp() - float(saved.get("updated_ts") or 0)) / 3600
    except Exception:  # noqa: BLE001 - 없는 파일·깨진 파일이면 새로 받음
        return True
    is_offseason = now_kst.month in (11, 12, 1, 2) or (now_kst.month == 3 and now_kst.day < 20)
    ttl = KBO_STATS_OFFSEASON_TTL_HOURS if is_offseason else KBO_STATS_TTL_HOURS
    return age_h >= ttl


def update_kbo_player_stats(catalog: dict[str, list[dict[str, Any]]], now_kst: datetime) -> dict[str, Any] | None:
    """Fetch the KBO stats payload (the caller writes it). None when the fetch came back too thin to trust."""
    shorts = {t["id"]: t.get("short") or t.get("name", "") for t in catalog.get("KBO", [])}
    data = fetch_kbo_player_stats(shorts)
    hitters, pitchers = len(data["hitters"]["rows"]), len(data["pitchers"]["rows"])
    # 시즌 시작 전(새 시즌 기록이 아직 없음)이면 지난 시즌 기록으로 다시 받습니다.
    if hitters < 50 and str(data.get("season", "")).isdigit():
        prev = str(int(data["season"]) - 1)
        print(f"[INFO] KBO {data['season']} stats are empty; using {prev} season instead.")
        data = fetch_kbo_player_stats(shorts, season_hint=prev)
        hitters, pitchers = len(data["hitters"]["rows"]), len(data["pitchers"]["rows"])
    if hitters < 100 or pitchers < 100 or data.get("errors", 0) > 2:
        print(
            f"[WARN] KBO stats fetch looks incomplete (hitters={hitters}, pitchers={pitchers}, "
            f"failed pages={data.get('errors', 0)}); keeping the previous file.",
            file=sys.stderr,
        )
        return None
    data.pop("errors", None)
    data["updated_kst"] = now_kst.strftime("%Y.%m.%d (") + WEEKDAYS_KO[now_kst.weekday()] + now_kst.strftime(") %H:%M KST")
    data["updated_ts"] = int(now_kst.timestamp())
    return data


def _kbo_archived_seasons(base_path: Path = KBO_STATS_PATH) -> list[str]:
    """List archived seasons found alongside docs/kbo_stats.json (e.g. docs/kbo_stats_2026.json)."""
    found: set[str] = set()
    for p in base_path.parent.glob(f"{base_path.stem}_*.json"):
        m = re.fullmatch(rf"{re.escape(base_path.stem)}_(\d{{4}})\.json", p.name)
        if m:
            found.add(m.group(1))
    return sorted(found, reverse=True)


def write_kbo_stats(data: dict[str, Any], path: Path = KBO_STATS_PATH) -> Path | None:
    """One player per line keeps the file small and git diffs readable.

    When a newer season arrives, archives the previous season file as docs/kbo_stats_<season>.json
    so users can switch between current and prior seasons in the KBO record room.
    Returns the archive path if a new archive file was created.
    """
    archived_path: Path | None = None
    new_season = str(data.get("season") or "")
    if path.exists() and new_season.isdigit():
        try:
            old_raw = path.read_text(encoding="utf-8")
            old_season = str(json.loads(old_raw).get("season") or "")
            if old_season.isdigit() and old_season != new_season:
                cand = path.with_name(f"{path.stem}_{old_season}.json")
                if not cand.exists():
                    cand.write_text(old_raw, encoding="utf-8")
                    archived_path = cand
                    print(f"[OK] Archived prior KBO stats season to {cand}")
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Failed to archive prior KBO stats: {exc}", file=sys.stderr)

    seasons = sorted({s for s in [new_season, *_kbo_archived_seasons(path)] if s.isdigit()}, reverse=True)
    if seasons:
        data = {**data, "seasons": seasons}

    head = {k: v for k, v in data.items() if k not in ("hitters", "pitchers")}
    parts = [json.dumps(head, ensure_ascii=False)[:-1]]
    for group in ("hitters", "pitchers"):
        g = data[group]
        rows = ",\n".join("    " + json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in g["rows"])
        parts.append(f',\n"{group}": {{\n  "cols": {json.dumps(g["cols"], ensure_ascii=False)},\n  "rows": [\n{rows}\n  ]\n}}')
    path.write_text("".join(parts) + "\n}\n", encoding="utf-8")
    return archived_path


def fetch_league_records(now_utc: datetime, catalog: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Team standings + individual leaders per league for the dashboard (a failing league returns {})."""
    shorts = {
        lg: {t["id"]: t.get("short") or t.get("name", "") for t in catalog.get(lg, [])}
        for lg in ("MLB", "KBO", "NPB")
    }
    jobs = {
        "KBO": lambda: fetch_kbo_records(shorts["KBO"]),
        "MLB": lambda: fetch_mlb_records(now_utc, shorts["MLB"]),
        "NPB": lambda: fetch_npb_records(shorts["NPB"]),
    }
    result: dict[str, dict[str, Any]] = {lg: {} for lg in jobs}
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {pool.submit(fn): lg for lg, fn in jobs.items()}
        for fut in as_completed(futures):
            lg = futures[fut]
            try:
                result[lg] = fut.result()
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] {lg} records fetch crashed: {exc}", file=sys.stderr)
    return result


def parse_iso_utc(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp such as '2026-09-15T23:05:00Z' into an aware datetime."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def export_web_dashboard_data(
    news_by_league: dict[str, list[dict[str, Any]]],
    videos_by_league: dict[str, list[dict[str, Any]]],
    scores_by_league: dict[str, list[dict[str, Any]]],
    ai_briefing: list[str],
    favorite_ids: list[str],
    now_kst: datetime,
    output_path: Path = DEFAULT_DATA_OUTPUT,
    ai_status: str = "off",
    fa2027: dict[str, Any] | None = None,
    foreign2027: dict[str, Any] | None = None,
    records: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Export collected news, AI briefing, official YouTube videos, and scores for GitHub Pages.

    ai_status: "pending" (quick publish, AI still curating), "done", "failed", or "off" (no API key).
    """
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
                    item["published_dt"].astimezone(KST).isoformat(timespec="seconds")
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
                "published_iso": (
                    datetime.fromtimestamp(v["published_ts"], tz=KST).isoformat(timespec="seconds")
                    if v.get("published_ts")
                    else ""
                ),
            }
            for v in videos_by_league.get(league, [])
        ]

    payload = {
        "updated_kst": updated_label,
        "updated_iso": now_kst.isoformat(timespec="seconds"),
        "updated_ts": int(now_kst.timestamp()),
        "ai_status": ai_status,
        "ai_enabled": bool(ai_briefing),
        "ai_briefing": ai_briefing,
        "favorite_teams": favorite_ids,
        "counts": {lg: len(leagues_payload[lg]) for lg in ("KBO", "MLB", "NPB")},
        "leagues": leagues_payload,
        "youtube": youtube_payload,
        "scores": {lg: list((scores_by_league or {}).get(lg, [])) for lg in ("KBO", "MLB", "NPB")},
        "records": {lg: (records or {}).get(lg) or {} for lg in ("KBO", "MLB", "NPB")},
        "fa2027": fa2027,
        "foreign2027": foreign2027,
        "portals": PORTAL_LINKS,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return payload


def make_gemini_json_caller(api_key: str, model: str) -> Any:
    """Small JSON-only Gemini call (used for player-name translation)."""
    def call(system_instruction: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        from google import genai

        client = genai.Client(api_key=api_key)
        thinking_level = os.getenv("GEMINI_THINKING_LEVEL", GEMINI_THINKING_LEVEL_DEFAULT).strip().lower()
        kwargs: dict[str, Any] = {"timeout": GEMINI_FAST_TIMEOUT_SEC}
        if thinking_level and thinking_level != "default":
            kwargs["generation_config"] = {"thinking_level": thinking_level}
        try:
            interaction = client.interactions.create(
                model=model, system_instruction=system_instruction, input=prompt, store=False,
                response_format={"type": "text", "mime_type": "application/json", "schema": schema}, **kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
                raise
            interaction = client.interactions.create(
                model=model, system_instruction=system_instruction, input=prompt, store=False, **kwargs,
            )
        return extract_json_object((interaction.output_text or "").strip())

    return call


MLB_ROSTER_NAMES_PER_RUN = 270  # 기록실용: 아직 한글명이 없는 MLB 선수를 수집마다 이만큼씩 미리 번역


def add_mlb_roster_names(found: dict[tuple[str, str], dict[str, str]], book: Any, now_utc: datetime) -> int:
    """Queue this season's MLB players without a Korean name (for the 📈 기록실 tab) behind the players already found."""
    season = now_utc.astimezone(US_ET).year if now_utc.astimezone(US_ET).month >= 3 else now_utc.astimezone(US_ET).year - 1
    people: list[dict[str, Any]] = []
    for yr in (season, season - 1):
        try:
            data = _mlb_json(f"https://statsapi.mlb.com/api/v1/sports/1/players?season={yr}&fields=people,id,fullName")
            people = data.get("people") or []
            if people:
                break
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] MLB roster for name translation failed ({yr}): {exc}", file=sys.stderr)
    added = 0
    for p in people:
        pid, name = str(p.get("id") or ""), str(p.get("fullName") or "").strip()
        if added >= MLB_ROSTER_NAMES_PER_RUN:
            break
        if pid.isdigit() and name and ("mlb", pid) not in found and not book.ko("mlb", pid):
            found[("mlb", pid)] = {"name": name, "team": ""}
            added += 1
    return added


def translate_player_names(found: dict[tuple[str, str], dict[str, str]], book: Any, api_key: str, model: str) -> dict[str, str]:
    items = player_names.ai_targets(book, found)
    if not items:
        return {}
    t_call = time.monotonic()
    result = player_names.translate_with_ai(items, make_gemini_json_caller(api_key, model))
    print(f"[TIMING] player-name translation: {len(result)}/{len(items)} names in {time.monotonic() - t_call:.1f}s")
    return result


class BackgroundCall:
    """Run a function on a daemon thread so a hung network call can never block process exit."""

    def __init__(self, fn: Any, *args: Any, **kwargs: Any) -> None:
        self._result: Any = None
        self._error: BaseException | None = None
        self._done = threading.Event()

        def runner() -> None:
            try:
                self._result = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001
                self._error = exc
            finally:
                self._done.set()

        threading.Thread(target=runner, daemon=True).start()

    def result(self, timeout: float) -> Any:
        if not self._done.wait(timeout):
            raise TimeoutError(f"background call did not finish within {timeout:.0f}s")
        if self._error is not None:
            raise self._error
        return self._result


def git_publish(paths: list[Path], message: str, max_attempts: int = 4) -> None:
    """Commit the dashboard data files and push to the checked-out branch (GitHub Actions).

    If the remote moved meanwhile, rebase onto it (keeping our freshly generated data) and retry.
    """

    def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], check=check, capture_output=True, text=True)

    existing = [str(p) for p in paths if p.exists()]
    if not existing:
        return
    git("add", *existing)
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("[OK] No dashboard data changes to publish.")
        return
    git("commit", "-m", message)
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    for attempt in range(1, max_attempts + 1):
        push = git("push", "origin", f"HEAD:{branch}", check=False)
        if push.returncode == 0:
            return
        print(
            f"[WARN] git push rejected (attempt {attempt}/{max_attempts}): {push.stderr.strip()[:300]}",
            file=sys.stderr,
        )
        # In a rebase, "theirs" is our replayed commit, so our new data.json wins any conflict.
        pull = git("pull", "--rebase", "--autostash", "-X", "theirs", "origin", branch, check=False)
        if pull.returncode != 0:
            git("rebase", "--abort", check=False)
            print(f"[WARN] git pull --rebase failed: {pull.stderr.strip()[:300]}", file=sys.stderr)
        time.sleep(min(2 * attempt, 5))

    raise RuntimeError(f"git push failed after {max_attempts} attempts")


def main() -> int:
    t0 = time.monotonic()
    parser = argparse.ArgumentParser(
        description="Collect daily KBO, MLB, and NPB news & official YouTube videos."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Collect and write docs/data.json locally, but never git commit/push (overrides --publish).",
    )
    parser.add_argument(
        "--collect-only",
        action="store_true",
        help="Kept for backward compatibility (collecting is now the only mode); has no effect.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help=(
            "git commit & push docs/data.json as soon as it is written (used by GitHub Actions): "
            "a quick non-AI version first, then the Gemini-curated version."
        ),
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

    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()

    catalog = load_teams_catalog()
    team_index = index_teams(catalog)

    override_raw = args.favorite_teams
    if override_raw is None:
        env_override = os.getenv("DISPATCH_FAVORITE_TEAMS", "").strip()
        if env_override:
            override_raw = env_override

    favorite_ids = load_and_sync_favorites(team_index, override_raw=override_raw)
    favorite_set = set(favorite_ids)

    now_utc = datetime.now(timezone.utc)
    now_kst = now_utc.astimezone(KST)

    # Fetch news RSS, YouTube RSS (23+ channels), and MLB official scores ALL IN PARALLEL.
    # As soon as news RSS returns (~2s), immediately launch Gemini + quick translation
    # while YouTube & MLB scores finish in the background!
    t_fetch = time.monotonic()
    publish = args.publish and not args.dry_run
    publish_paths = [
        DEFAULT_DATA_OUTPUT, FAVORITES_PATH, FA2027_PATH, FOREIGN2027_PATH, player_names.REGISTRY_PATH, KBO_STATS_PATH,
    ]
    name_book = player_names.NameBook()
    # KBO 기록실(구단별 전체 선수 기록)은 수십 쪽을 받아야 해서 처음부터 뒤에서 따로 받습니다.
    # 오래된 경우에만 다시 받고, 끝나는 시점에 맞춰 함께 게시하거나 마지막에 따로 게시합니다.
    kbo_stats_call: BackgroundCall | None = (
        BackgroundCall(update_kbo_player_stats, catalog, now_kst) if kbo_stats_due(now_kst) else None
    )

    kbo_stats_written_paths: list[Path] = [KBO_STATS_PATH]

    def finish_kbo_stats(wait_sec: float) -> bool:
        """Write docs/kbo_stats.json if the background fetch is done (waiting up to wait_sec). True when written."""
        nonlocal kbo_stats_call
        if kbo_stats_call is None:
            return False
        try:
            data = kbo_stats_call.result(timeout=max(0.0, wait_sec))
        except TimeoutError:
            return False  # 아직 받는 중: 다음 게시 때 다시 확인
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] KBO player stats fetch failed: {exc}", file=sys.stderr)
            kbo_stats_call = None
            return False
        kbo_stats_call = None
        if not data:
            return False
        archived = write_kbo_stats(data)
        if archived is not None:
            if archived not in publish_paths:
                publish_paths.append(archived)
            if archived not in kbo_stats_written_paths:
                kbo_stats_written_paths.append(archived)
        print(
            f"[OK] KBO player stats saved: {data['season']} season, {len(data['hitters']['rows'])} hitters, "
            f"{len(data['pitchers']['rows'])} pitchers ({time.monotonic() - t0:.1f}s)."
        )
        return True

    fa2027_data = load_fa2027_data()
    foreign2027_data = load_foreign2027_data()
    unsigned_fa_names = (
        [
            p["name"]
            for p in fa2027_data.get("players", [])
            if isinstance(p, dict) and p.get("status") == "미계약" and p.get("name")
        ]
        if fa2027_data and fa2027_data.get("active")
        else []
    )
    confirmed_foreign_names = (
        [
            f"{c.get('short', '')}:{s.get('name', '')}"
            for c in foreign2027_data.get("clubs", [])
            if isinstance(c, dict)
            for s in c.get("slots", [])
            if isinstance(s, dict) and s.get("status") in ("신규", "재계약") and s.get("name")
        ]
        if foreign2027_data and foreign2027_data.get("active")
        else []
    )

    ai_call: BackgroundCall | None = None
    with ThreadPoolExecutor(max_workers=5) as stage_pool:
        news_fut = stage_pool.submit(
            collect_all_candidates_parallel, catalog, favorite_set, now_utc, 22, 2, unsigned_fa_names
        )
        yt_fut = stage_pool.submit(
            collect_all_youtube_parallel, catalog, favorite_set, now_utc
        )
        scores_fut = stage_pool.submit(fetch_all_scores, now_utc, catalog)
        records_fut = stage_pool.submit(fetch_league_records, now_utc, catalog)

        candidates_by_league = news_fut.result()
        news_sec = time.monotonic() - t_fetch

        quick_input = copy.deepcopy(candidates_by_league) if gemini_api_key else candidates_by_league
        if gemini_api_key:
            ai_call = BackgroundCall(
                curate_with_gemini,
                candidates_by_league,
                catalog=catalog,
                favorite_ids=favorite_set,
                api_key=gemini_api_key,
                model=gemini_model,
                max_per_league=args.max_per_league,
                unsigned_fa_names=unsigned_fa_names,
                confirmed_foreign_names=confirmed_foreign_names,
                now_kst=now_kst,
            )

        quick_fut = stage_pool.submit(
            finalize_without_ai,
            quick_input,
            catalog,
            favorite_set,
            args.max_per_league,
        )

        quick_news = quick_fut.result()
        videos_by_league = merge_with_previous_youtube(
            yt_fut.result(), load_previous_youtube(), now_utc, favorite_ids=favorite_set
        )
        scores_by_league = scores_fut.result()
        records_by_league = records_fut.result()

    # 선수명 한글화: NPB 신규 선수는 선수 페이지의 가나 읽기로 바로 변환, MLB·외국인은 Gemini가 백그라운드로 번역.
    t_names = time.monotonic()
    found_players = player_names.collect(scores_by_league, records_by_league)
    fetched_profiles = player_names.resolve_npb(name_book, found_players, _get_page)
    if gemini_api_key:
        add_mlb_roster_names(found_players, name_book, now_utc)
    name_call: BackgroundCall | None = None
    if gemini_api_key and player_names.ai_targets(name_book, found_players):
        name_call = BackgroundCall(translate_player_names, found_players, name_book, gemini_api_key, gemini_model)
    print(
        f"[TIMING] player names: {len(found_players)} players, {fetched_profiles} NPB profiles fetched, "
        f"AI translation {'started' if name_call else 'not needed'} ({time.monotonic() - t_names:.1f}s)"
    )

    def finish_names(wait_sec: float) -> None:
        nonlocal name_call
        if not name_call:
            return
        try:
            applied = player_names.apply_ai(name_book, name_call.result(timeout=wait_sec), found_players)
            print(f"[OK] Korean player names applied: {applied}")
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Player-name translation failed: {exc}", file=sys.stderr)
        name_call = None

    def localized(obj: Any) -> Any:
        return player_names.render(obj, name_book)

    fetch_sec = time.monotonic() - t_fetch

    # If Gemini already finished while YouTube/quick ran, skip the intermediate quick push!
    news_by_league = quick_news
    ai_briefing: list[str] = []
    ai_status = "off"
    quick_at = time.monotonic() - t0
    ai_wait_sec = 0.0

    if ai_call and ai_call._done.is_set():
        t_ai = time.monotonic()
        try:
            ai_briefing, news_by_league, fa_updates, foreign_updates = ai_call.result(timeout=1.0)
            fa2027_data = apply_fa2027_updates(
                fa2027_data,
                fa_updates,
                catalog.get("KBO", []),
                now_kst,
                kbo_candidates=candidates_by_league.get("KBO", []),
            )
            foreign2027_data = apply_foreign2027_updates(
                foreign2027_data,
                foreign_updates,
                now_kst,
                kbo_candidates=candidates_by_league.get("KBO", []),
            )
            ai_status = "done"
            print("[OK] Gemini finished before quick publish; publishing single final commit.")
        except Exception as exc:  # noqa: BLE001
            ai_status = "failed"
            news_by_league = quick_news
            print(f"[WARN] Gemini curation failed: {exc}", file=sys.stderr)
        ai_wait_sec = time.monotonic() - t_ai
        finish_names(20.0)
        finish_kbo_stats(0)
        export_web_dashboard_data(
            news_by_league,
            videos_by_league,
            localized(scores_by_league),
            ai_briefing=ai_briefing,
            favorite_ids=favorite_ids,
            now_kst=now_kst,
            ai_status=ai_status,
            records=localized(records_by_league),
            fa2027=fa2027_data,
            foreign2027=foreign2027_data,
        )
        name_book.save()
        if publish:
            git_publish(publish_paths, "chore: update baseball dashboard data")
    else:
        ai_status = "pending" if ai_call else "off"
        finish_kbo_stats(0)
        export_web_dashboard_data(
            quick_news,
            videos_by_league,
            localized(scores_by_league),
            ai_briefing=[],
            favorite_ids=favorite_ids,
            now_kst=now_kst,
            ai_status=ai_status,
            records=localized(records_by_league),
            fa2027=fa2027_data,
            foreign2027=foreign2027_data,
        )
        name_book.save()
        if publish:
            git_publish(
                publish_paths,
                "chore: update baseball dashboard data" + (" (quick)" if ai_call else ""),
            )
        quick_at = time.monotonic() - t0
        print(f"[TIMING] quick data {'published' if publish else 'written'} at {quick_at:.1f}s")

        # Phase 2 (AI): wait for Gemini, then publish the curated version + 3-line briefing.
        t_ai = time.monotonic()
        if ai_call:
            try:
                ai_briefing, news_by_league, fa_updates, foreign_updates = ai_call.result(
                    timeout=GEMINI_TOTAL_WAIT_SEC
                )
                fa2027_data = apply_fa2027_updates(
                    fa2027_data,
                    fa_updates,
                    catalog.get("KBO", []),
                    now_kst,
                    kbo_candidates=candidates_by_league.get("KBO", []),
                )
                foreign2027_data = apply_foreign2027_updates(
                    foreign2027_data,
                    foreign_updates,
                    now_kst,
                    kbo_candidates=candidates_by_league.get("KBO", []),
                )
                ai_status = "done"
                print("[OK] Gemini AI curation & deduplication completed.")
            except Exception as exc:  # noqa: BLE001
                ai_status = "failed"
                news_by_league = quick_news
                print(
                    f"[WARN] Gemini curation failed, keeping the standard dedup/translation result: {exc}",
                    file=sys.stderr,
                )
            finish_names(max(5.0, 30.0 - (time.monotonic() - t_ai)))
            finish_kbo_stats(0)
            export_web_dashboard_data(
                news_by_league,
                videos_by_league,
                localized(scores_by_league),
                ai_briefing=ai_briefing,
                favorite_ids=favorite_ids,
                now_kst=now_kst,
                ai_status=ai_status,
                records=localized(records_by_league),
                fa2027=fa2027_data,
                foreign2027=foreign2027_data,
            )
            name_book.save()
            if publish:
                git_publish(publish_paths, "chore: update baseball dashboard data")
        ai_wait_sec = time.monotonic() - t_ai

    if kbo_stats_call is not None:
        # 대시보드 게시는 이미 끝났고, KBO 기록만 아직 받는 중이면 조금 더 기다렸다가 따로 게시합니다.
        if finish_kbo_stats(max(5.0, 120.0 - (time.monotonic() - t0))):
            if publish:
                git_publish(kbo_stats_written_paths, "chore: update KBO player stats")
        elif kbo_stats_call is not None:
            print("[WARN] KBO player stats still loading; keeping the previous file this run.", file=sys.stderr)

    counts = ", ".join(f"{lg}={len(items)}" for lg, items in news_by_league.items())
    yt_counts = ", ".join(f"{lg}={len(v)}" for lg, v in videos_by_league.items())
    yt_counts += "; scores: " + ", ".join(f"{lg}={len(v)}" for lg, v in scores_by_league.items())
    yt_counts += "; records: " + ", ".join(
        f"{lg}={len(v.get('standings', []))}t/"
        f"{sum(len(sec.get('hitting', [])) + len(sec.get('pitching', [])) for sec in v.get('leaders', []))}c"
        for lg, v in records_by_league.items()
    )
    print(
        f"[TIMING] news={news_sec:.1f}s, fetch_all={fetch_sec:.1f}s, quick_ready={quick_at:.1f}s, "
        f"ai_wait={ai_wait_sec:.1f}s, total={time.monotonic() - t0:.1f}s ({counts}; yt: {yt_counts}; ai={ai_status})"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
