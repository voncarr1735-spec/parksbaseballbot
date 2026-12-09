"""MLB·NPB 선수명을 한글 등록명으로 표시하기 위한 이름 사전.

수집 단계에서는 선수명을 ``⟦리그:선수ID|원래 이름|팀⟧`` 토큰으로 남겨 두고,
data.json을 쓰기 직전에 ``render()``가 사전(docs/player_names_ko.json)의 한글 이름으로 바꿉니다.

- NPB 일본인 선수: 스포츠나비 선수 페이지의 이름 읽기(가나)를 외래어 표기법에 따라 한글로 변환.
- MLB 선수·NPB 외국인 선수: Gemini가 국내 언론 표기 관례대로 번역 (결과는 사전에 저장해 다음부터 재사용).
- 사전에서 ``"manual": true``로 표시한 항목은 자동 갱신이 덮어쓰지 않습니다 (직접 고친 이름 보호).
- 한글 이름을 아직 모르는 선수는 원래 이름 그대로 표시됩니다.
"""

from __future__ import annotations

import copy
import html
import json
import re
import sys
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

REGISTRY_PATH = Path(__file__).resolve().parent / "docs" / "player_names_ko.json"
LEAGUES = ("mlb", "npb")
TOKEN_RE = re.compile(r"⟦(mlb|npb):(\d+)\|([^|⟧]*)(?:\|([^⟧]*))?⟧")
HANGUL_NAME_RE = re.compile(r"[가-힣]+(?:[ ·\-][가-힣]+){0,4}")
NPB_PROFILE_URL = "https://baseball.yahoo.co.jp/npb/player/{pid}/top"
NPB_PROFILE_FETCH_MAX = 160
AI_CHUNK = 90


def _clean(text: Any) -> str:
    return re.sub(r"[⟦⟧|]", "", re.sub(r"\s+", " ", str(text or ""))).strip()


def token(league: str, pid: Any, name: Any, team: Any = "") -> str:
    """Placeholder kept in collected data until render(); falls back to the plain name without an id."""
    name, pid, team = _clean(name), str(pid or "").strip(), _clean(team)
    if not name or not pid.isdigit() or league not in LEAGUES:
        return name
    return f"⟦{league}:{pid}|{name}" + (f"|{team}" if team else "") + "⟧"


# ---------------------------------------------------------------- 일본어 가나 → 한글 (외래어 표기법)

_CHO = {  # 자음 계열: (어두 초성, 어중 초성) — 초성 인덱스 ㄱ0 ㄴ2 ㄷ3 ㄹ5 ㅁ6 ㅂ7 ㅅ9 ㅆ10 ㅇ11 ㅈ12 ㅊ14 ㅋ15 ㅌ16 ㅍ17 ㅎ18
    "": (11, 11), "k": (0, 15), "g": (0, 0), "s": (9, 9), "z": (12, 12), "t": (3, 16), "d": (3, 3),
    "n": (2, 2), "h": (18, 18), "b": (7, 7), "p": (17, 17), "m": (6, 6), "r": (5, 5),
}
_ROWS = {
    "": "アイウエオ", "k": "カキクケコ", "g": "ガギグゲゴ", "s": "サシスセソ", "z": "ザジズゼゾ",
    "t": "タチツテト", "d": "ダヂヅデド", "n": "ナニヌネノ", "h": "ハヒフヘホ", "b": "バビブベボ",
    "p": "パピプペポ", "m": "マミムメモ", "r": "ラリルレロ",
}
_A, _I, _U, _E, _O, _YA, _YU, _YO, _EU = 0, 20, 13, 5, 8, 2, 17, 12, 18  # 중성 인덱스
_VOWELS = (_A, _I, _U, _E, _O)
_SMALL_VOWEL = {"ァ": _A, "ィ": _I, "ゥ": _U, "ェ": _E, "ォ": _O}
_SMALL_Y = {"ャ": (_YA, _A), "ュ": (_YU, _U), "ョ": (_YO, _O)}  # (일반, ㅈ·ㅊ 계열)

_KANA: dict[str, tuple[int, int, int]] = {}  # 가나 → (어두 초성, 어중 초성, 중성)
for _row, _chars in _ROWS.items():
    for _ch, _v in zip(_chars, _VOWELS):
        _KANA[_ch] = (*_CHO[_row], _v)
_KANA.update({
    "ス": (9, 9, _EU), "ズ": (12, 12, _EU), "ツ": (10, 10, _EU), "ヅ": (12, 12, _EU),
    "チ": (12, 14, _I), "ヂ": (12, 12, _I),
    "ヤ": (11, 11, _YA), "ユ": (11, 11, _YU), "ヨ": (11, 11, _YO),
    "ワ": (11, 11, 9), "ヲ": (11, 11, _O), "ヰ": (11, 11, _I), "ヱ": (11, 11, _E), "ヴ": (7, 7, _U),
})
_PALATAL_PLAIN = {"ジ", "チ", "ヂ"}  # ジャ→자, チャ→자/차 (ㅑ가 아닌 ㅏ)


def _syllable(cho: int, jung: int, jong: int = 0) -> str:
    return chr(0xAC00 + (cho * 21 + jung) * 28 + jong)


def _kana_word(word: str) -> str:
    sylls: list[list[int]] = []  # [초성, 중성, 종성]
    i = 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ""
        first = not sylls
        if ch == "ー":
            i += 1
            continue
        if ch == "ン":
            if sylls and not sylls[-1][2]:
                sylls[-1][2] = 4  # ㄴ 받침
            i += 1
            continue
        if ch == "ッ":
            if sylls and not sylls[-1][2]:
                sylls[-1][2] = 19  # ㅅ 받침
            i += 1
            continue
        if ch in "ウオ" and sylls and not sylls[-1][2] and nxt not in _SMALL_VOWEL and not (ch == "ウ" and nxt == "エ"):
            prev_v = sylls[-1][1]
            if prev_v in (_O, _YO) or (ch == "ウ" and prev_v == _YU):
                i += 1  # 장음(오우·오오·유우)은 적지 않음 (イノウエ의 ウエ는 장음이 아님)
                continue
        if ch in _SMALL_Y or ch in _SMALL_VOWEL:  # 앞 글자 없이 나온 작은 글자
            v = _SMALL_Y[ch][0] if ch in _SMALL_Y else _SMALL_VOWEL[ch]
            sylls.append([11, v, 0])
            i += 1
            continue
        base = _KANA.get(ch)
        if base is None:
            i += 1
            continue
        cho = base[0] if first else base[1]
        jung = base[2]
        if nxt in _SMALL_Y:
            if ch in "シジ":
                cho = 9 if ch == "シ" else 12
            jung = _SMALL_Y[nxt][1] if ch in _PALATAL_PLAIN else _SMALL_Y[nxt][0]
            i += 1
        elif nxt in _SMALL_VOWEL:
            v = _SMALL_VOWEL[nxt]
            if ch == "フ":
                cho = 17  # ファ→파
            elif ch in "テデ":
                cho = 16 if ch == "テ" else 3
            elif ch == "ウ":
                v = {_I: 16, _E: 15, _O: 14}.get(v, v)  # ウィ→위, ウェ→웨, ウォ→워
            elif ch in "シ":
                v = 7 if v == _E else v  # シェ→셰
            elif ch == "ツ":
                cho = 14  # ツァ→차
            jung = v
            i += 1
        sylls.append([cho, jung, 0])
        i += 1
    return "".join(_syllable(*s) for s in sylls)


def kana_to_hangul(reading: str) -> str:
    """'サトウ テルアキ' → '사토 데루아키' (일본어 외래어 표기법: 어두 무성음 예사소리, 장음 생략, ッ→ㅅ, ン→ㄴ)."""
    text = unicodedata.normalize("NFKC", str(reading or ""))
    text = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)  # ひらがな → カタカナ
    text = re.sub(r"[（）()]", " ", text)
    words = [w for w in re.split(r"[\s・=＝]+", text) if w]
    return " ".join(x for x in (_kana_word(w) for w in words) if x)


# ---------------------------------------------------------------- 이름 사전

class NameBook:
    def __init__(self, path: Path = REGISTRY_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.changed = False
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        self.data: dict[str, Any] = {
            "_note": raw.get("_note") or (
                "MLB·NPB 선수 한글 표기 사전 (자동 생성). 이름을 직접 고칠 때는 해당 항목의 ko를 바꾸고 "
                '"manual": true를 넣으면 자동 갱신이 덮어쓰지 않습니다.'
            ),
        }
        for lg in LEAGUES:
            entries = raw.get(lg)
            self.data[lg] = {str(k): v for k, v in entries.items() if isinstance(v, dict)} if isinstance(entries, dict) else {}
        for entry in self.data["npb"].values():  # 표기 규칙을 고치면 저장된 가나 읽기로 다시 계산
            if entry.get("src") == "kana" and entry.get("kana") and not entry.get("manual"):
                ko = kana_to_hangul(entry["kana"])
                if ko and ko != entry.get("ko"):
                    entry["ko"] = ko
                    self.changed = True

    def entry(self, league: str, pid: str) -> dict[str, Any]:
        return self.data.get(league, {}).get(str(pid)) or {}

    def ko(self, league: str, pid: str) -> str:
        return str(self.entry(league, pid).get("ko") or "")

    def set(self, league: str, pid: str, **fields: Any) -> None:
        with self._lock:
            cur = self.data[league].setdefault(str(pid), {})
            if cur.get("manual"):
                return
            new = {**cur, **{k: v for k, v in fields.items() if v not in (None, "")}}
            if new != cur:
                self.data[league][str(pid)] = new
                self.changed = True

    def save(self) -> bool:
        if not self.changed:
            return False
        def dump(v: Any) -> str:
            return json.dumps(v, ensure_ascii=False)

        parts = [f' "_note": {dump(self.data["_note"])}']
        for lg in LEAGUES:  # 한 선수 = 한 줄 (직접 고치기 쉽고 diff가 작게)
            items = sorted(self.data[lg].items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)
            body = ",\n".join(f"  {dump(k)}: {dump(v)}" for k, v in items)
            parts.append(f' {dump(lg)}: {{\n{body}\n }}' if items else f" {dump(lg)}: {{}}")
        self.path.write_text("{\n" + ",\n".join(parts) + "\n}\n", encoding="utf-8")
        self.changed = False
        return True


def collect(*objs: Any) -> dict[tuple[str, str], dict[str, str]]:
    """All player tokens in the collected data: (league, id) → {"name", "team"}."""
    found: dict[tuple[str, str], dict[str, str]] = {}

    def walk(o: Any) -> None:
        if isinstance(o, str):
            for m in TOKEN_RE.finditer(o):
                info = found.setdefault((m.group(1), m.group(2)), {"name": m.group(3), "team": m.group(4) or ""})
                if not info["team"] and m.group(4):
                    info["team"] = m.group(4)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)

    for obj in objs:
        walk(obj)
    return found


def render(obj: Any, book: NameBook | None) -> Any:
    """Deep copy of `obj` with every token replaced by the Korean name (or the original name)."""
    def sub(m: re.Match[str]) -> str:
        return (book.ko(m.group(1), m.group(2)) if book else "") or m.group(3)

    def walk(o: Any) -> Any:
        if isinstance(o, str):
            return TOKEN_RE.sub(sub, o) if "⟦" in o else o
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return type(o)(walk(v) for v in o)
        return o

    return walk(copy.deepcopy(obj))


# ---------------------------------------------------------------- NPB 선수 페이지 (이름·가나)

def parse_npb_profile(page: str) -> tuple[str, str]:
    """(full name, kana reading) from a スポーツナビ player page; reading is empty for most foreign players."""
    m = re.search(r'<ruby class="bb-profile__ruby">(.*?)</ruby>', page, re.S)
    if not m:
        return "", ""
    inner = m.group(1)
    rt = re.search(r"<rt>(.*?)</rt>", inner, re.S)
    name = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<rt>.*?</rt>", "", inner, flags=re.S)))
    reading = html.unescape(re.sub(r"<[^>]+>", "", rt.group(1))) if rt else ""
    return re.sub(r"\s+", " ", name).strip(), re.sub(r"[（）()]", "", reading).strip()


_KATAKANA_ONLY = re.compile(r"[ァ-ヶー・＝=\s]+")


def resolve_npb(book: NameBook, found: dict[tuple[str, str], dict[str, str]], get_page: Callable[[str], str]) -> int:
    """Fetch profiles of NPB players not in the book yet; Japanese players get a rule-based Korean name."""
    todo = [pid for (lg, pid) in found if lg == "npb" and not book.entry("npb", pid).get("orig")][:NPB_PROFILE_FETCH_MAX]
    if not todo:
        return 0

    def one(pid: str) -> None:
        try:
            name, reading = parse_npb_profile(get_page(NPB_PROFILE_URL.format(pid=pid)))
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] NPB player page failed ({pid}): {exc}", file=sys.stderr)
            return
        if not name:
            return
        if reading:
            book.set("npb", pid, orig=name, kana=reading, ko=kana_to_hangul(reading), src="kana")
        elif _KATAKANA_ONLY.fullmatch(name):  # 외국인 선수 (가타카나 등록명): 임시 표기 후 AI가 다듬음
            book.set("npb", pid, orig=name, ko=kana_to_hangul(name), src="kana-guess")
        else:
            book.set("npb", pid, orig=name, src="pending")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(one, todo))
    return len(todo)


# ---------------------------------------------------------------- Gemini 번역 (MLB 전원 + NPB 외국인 등)

AI_SYSTEM = (
    "너는 한국 스포츠 언론(연합뉴스·스포츠 매체)의 야구 기자다. 주어진 MLB·NPB 선수 이름을 "
    "국내 언론이 실제로 쓰는 한글 표기로 바꾼다. 규칙: "
    "1) 국내 언론에 굳어진 표기가 있으면 그것을 쓴다 (예: Shohei Ohtani→오타니 쇼헤이, Aaron Judge→애런 저지, "
    "Ha-Seong Kim→김하성, Jung Hoo Lee→이정후). "
    "2) 한국인·일본인 선수는 성+이름 순서, 그 밖의 선수는 원어 순서(이름 성)로 띄어 쓴다. "
    "3) 히스패닉 이름은 스페인어 발음대로 (Yordan Alvarez→요르단 알바레스). "
    "4) NPB 가타카나 등록명은 원래 선수 이름을 추정해 국내 표기로 쓴다 (예: サノー/中日→사노, マルティネス/巨人→마르티네스). "
    "5) 반드시 한글과 띄어쓰기만 사용하고, 알파벳·가나·한자·괄호·설명을 넣지 않는다. 모르면 발음대로 적는다."
)


def ai_targets(book: NameBook, found: dict[tuple[str, str], dict[str, str]]) -> list[dict[str, str]]:
    items = []
    for (lg, pid), info in found.items():
        e = book.entry(lg, pid)
        if e.get("manual"):
            continue
        if lg == "mlb" and not e.get("ko"):
            items.append({"key": f"mlb:{pid}", "name": info["name"], "team": info.get("team", "")})
        elif lg == "npb" and e.get("orig") and e.get("src") in ("kana-guess", "pending"):
            items.append({"key": f"npb:{pid}", "name": e["orig"], "team": info.get("team", "")})
    return items


def translate_with_ai(items: list[dict[str, str]], llm_json: Callable[[str, str, dict[str, Any]], dict[str, Any]]) -> dict[str, str]:
    """{"mlb:123": "한글 이름"} for the given items (runs chunks in parallel; invalid answers are dropped)."""
    schema = {
        "type": "object",
        "properties": {
            "names": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"key": {"type": "string"}, "ko": {"type": "string"}},
                    "required": ["key", "ko"],
                },
            }
        },
        "required": ["names"],
    }
    wanted = {it["key"] for it in items}

    def chunk(part: list[dict[str, str]]) -> dict[str, str]:
        lines = [
            f'{it["key"]}\t{it["name"]}' + (f'\t{it["team"]}' if it.get("team") else "")
            for it in part
        ]
        prompt = (
            "다음 선수들의 한글 표기를 JSON {\"names\":[{\"key\":..., \"ko\":...}]} 로만 답하라. "
            "key는 그대로 돌려준다. (형식: key<TAB>원래 이름<TAB>소속팀)\n" + "\n".join(lines)
        )
        parsed = llm_json(AI_SYSTEM, prompt, schema)
        out = {}
        for row in parsed.get("names", []) if isinstance(parsed, dict) else []:
            if not isinstance(row, dict):
                continue
            key, ko = str(row.get("key") or "").strip(), re.sub(r"\s+", " ", str(row.get("ko") or "")).strip()
            if key in wanted and HANGUL_NAME_RE.fullmatch(ko) and len(ko) <= 24:
                out[key] = ko
        return out

    parts = [items[i:i + AI_CHUNK] for i in range(0, len(items), AI_CHUNK)]
    result: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(4, len(parts)))) as pool:
        for got in pool.map(chunk, parts):
            result.update(got)
    return result


def apply_ai(book: NameBook, translated: dict[str, str], found: dict[tuple[str, str], dict[str, str]] | None = None) -> int:
    n = 0
    for key, ko in translated.items():
        lg, _, pid = key.partition(":")
        if lg in LEAGUES and pid.isdigit():
            orig = (found or {}).get((lg, pid), {}).get("name", "") if lg == "mlb" else ""
            book.set(lg, pid, ko=ko, orig=orig, src="ai")
            n += 1
    return n
