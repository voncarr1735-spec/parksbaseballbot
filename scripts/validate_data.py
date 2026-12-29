"""Automated CI validator for baseball-news-bot data integrity and core logic."""

from __future__ import annotations

import copy
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KST = timezone(timedelta(hours=9))
UC_CHANNEL_RE = re.compile(r"^UC[0-9A-Za-z_-]{20,}$")


def load_json(rel_path: str) -> object:
    path = ROOT / rel_path
    assert path.exists(), f"Missing required file: {rel_path}"
    return json.loads(path.read_text(encoding="utf-8"))


def validate_teams() -> dict[str, set[str]]:
    data = load_json("docs/teams.json")
    assert isinstance(data, dict), "docs/teams.json must be an object"
    expected_counts = {"KBO": 10, "MLB": 30, "NPB": 12}
    seen_ids: set[str] = set()
    ids_by_league: dict[str, set[str]] = {}

    for league, expected in expected_counts.items():
        teams = data.get(league)
        assert isinstance(teams, list), f"{league} must be a list"
        assert len(teams) == expected, f"{league} expected {expected} teams, got {len(teams)}"
        league_ids: set[str] = set()
        for team in teams:
            tid = team.get("id", "")
            assert tid and tid not in seen_ids, f"Duplicate or empty team id: {tid}"
            assert team.get("name") and team.get("short"), f"Missing name/short for {tid}"
            assert isinstance(team.get("keywords"), list) and team["keywords"], f"Missing keywords for {tid}"
            if league in ("KBO", "NPB"):
                cid = str(team.get("youtube_channel_id") or "")
                assert UC_CHANNEL_RE.match(cid), f"Invalid YouTube channel_id for {tid}: {cid!r}"
            seen_ids.add(tid)
            league_ids.add(tid)
        ids_by_league[league] = league_ids

    print(f"[OK] docs/teams.json validated (KBO=10, MLB=30, NPB=12, 22 KBO/NPB UC channel IDs)")
    return ids_by_league


def validate_fa2027(kbo_ids: set[str]) -> None:
    data = load_json("docs/fa2027.json")
    assert isinstance(data, dict), "docs/fa2027.json must be an object"
    assert isinstance(data.get("updated_ts"), int), "docs/fa2027.json missing integer updated_ts"
    players = data.get("players")
    assert isinstance(players, list) and players, "docs/fa2027.json players must be a non-empty list"

    seen_names: set[str] = set()
    for p in players:
        name = p.get("name", "")
        assert name and name not in seen_names, f"Duplicate or empty FA player: {name}"
        seen_names.add(name)
        assert p.get("grade") in ("A", "B", "C"), f"Invalid grade for {name}: {p.get('grade')}"
        assert p.get("status") in ("미계약", "잔류", "이적"), f"Invalid status for {name}: {p.get('status')}"
        assert p.get("origin_team_id") in kbo_ids, f"Unknown origin_team_id for {name}: {p.get('origin_team_id')}"
        if p["status"] in ("잔류", "이적"):
            assert p.get("new_team_id") in kbo_ids, f"Invalid new_team_id for signed FA {name}"
            assert p.get("new_team"), f"Missing new_team for signed FA {name}"
        amount_eok = p.get("amount_eok", 0)
        assert isinstance(amount_eok, (int, float)) and amount_eok >= 0, f"Invalid amount_eok for {name}"
        if p.get("source_url"):
            assert str(p["source_url"]).startswith(("http://", "https://")), f"Invalid source_url for {name}"

    print(f"[OK] docs/fa2027.json validated ({len(players)} players, unique names & valid team IDs)")


def validate_foreign2027(kbo_ids: set[str]) -> None:
    data = load_json("docs/foreign2027.json")
    assert isinstance(data, dict), "docs/foreign2027.json must be an object"
    assert isinstance(data.get("updated_ts"), int), "docs/foreign2027.json missing integer updated_ts"
    clubs = data.get("clubs")
    assert isinstance(clubs, list) and len(clubs) == 10, "docs/foreign2027.json must have 10 KBO clubs"

    seen_clubs: set[str] = set()
    valid_statuses = {"신규", "재계약", "보류·협상", "미확정"}
    total_slots = 0

    for club in clubs:
        tid = club.get("team_id", "")
        assert tid in kbo_ids and tid not in seen_clubs, f"Invalid or duplicate club team_id: {tid}"
        seen_clubs.add(tid)
        slots = club.get("slots")
        assert isinstance(slots, list) and len(slots) == 4, f"{tid} must have exactly 4 slots"
        aq_slots = [s for s in slots if s.get("slot") == "아시아쿼터"]
        assert len(aq_slots) == 1, f"{tid} must have exactly 1 아시아쿼터 slot"

        confirmed_names: set[str] = set()
        for slot in slots:
            total_slots += 1
            assert slot.get("role") in ("투수", "타자"), f"Invalid role in {tid}: {slot}"
            assert slot.get("status") in valid_statuses, f"Invalid status in {tid}: {slot}"
            name = str(slot.get("name") or "").strip()
            assert name, f"Empty slot name in {tid}"
            if slot["status"] in ("신규", "재계약"):
                norm = re.sub(r"\s+", "", name).lower()
                assert norm not in confirmed_names, f"Duplicate confirmed player in {tid}: {name}"
                confirmed_names.add(norm)
            if slot.get("source_url"):
                assert str(slot["source_url"]).startswith(("http://", "https://")), f"Invalid source_url in {tid}"

    print(f"[OK] docs/foreign2027.json validated (10 clubs, {total_slots} slots, zero duplicate players)")


def validate_other_json() -> None:
    favs = load_json("docs/favorites.json")
    assert isinstance(favs, dict) and isinstance(favs.get("favorite_teams"), list), "Invalid docs/favorites.json"
    manifest = load_json("docs/manifest.json")
    assert isinstance(manifest, dict) and manifest.get("name"), "Invalid docs/manifest.json"
    print("[OK] docs/favorites.json and docs/manifest.json validated")


def validate_main_logic() -> None:
    import main as bot

    # 1) PR / hospital MOU & throwback archive fluff must be filtered out as noise
    assert bot.is_noise_headline(
        "광주센트럴병원, KIA 타이거즈와 지정병원 협약 체결… 고길석 대표원장·심재학 단장"
    ), "Hospital MOU PR headline must be filtered as noise"
    assert bot.is_noise_headline(
        "[그때 그 시절] 7년 전 오늘, 김민성 LG 이적"
    ), "Archive throwback headline must be filtered as noise"

    # 2) 'FA' regex must not match English 'Fame'
    cat, _ = bot.classify_and_score(
        "Posey, Lester headline 14 newcomers to Hall of Fame ballot", "MLB.com", 0
    )
    assert cat != "이적", f"Hall of Fame headline misclassified as {cat}"

    # 3) Duplicate SSG Hines signing stories must be detected in non-AI fallback
    t1 = bot.extract_dedup_tokens(
        "[오피셜] SSG, 초고속으로 끝냈다... 거포 하인즈 87만 8000달러 영입"
    )
    t2 = bot.extract_dedup_tokens(
        "SSG랜더스, 새 외국인 타자 하인즈 영입··· 에레디아와 4년 동행 마무리"
    )
    assert bot.is_similar_story(t1, t2, same_team=True, same_category="이적"), (
        "Duplicate SSG Hines signing stories were not merged"
    )

    # 4) Tracker auto-updates must require grounded source_index, record source_url, and prevent duplicates
    now_kst = datetime(2026, 12, 2, 23, 0, tzinfo=KST)
    tmp_dir = ROOT / ".ci_tmp_check"
    tmp_dir.mkdir(exist_ok=True)
    try:
        kbo_candidates = [
            {"title": "롯데, 레이예스 180만 달러 재계약", "link": "https://example.com/reyes"},
            {"title": "삼성, 테스트B 4년 80억 잔류 계약", "link": "https://example.com/koo"},
            {"title": "두산, 새 외국인 투수 테스트 100만 달러 영입", "link": "https://example.com/doosan-p"},
            {"title": "삼성, 아리엘 후라도 170만 달러 재계약", "link": "https://example.com/jurado"},
            {"title": "NC, 새 외국인 타자 에드워드 줄리엔 100만 달러 영입", "link": "https://example.com/julien"},
        ]

        fg_data = {
            "active": True,
            "updated_kst": "",
            "updated_ts": 0,
            "clubs": [
                {
                    "team_id": "kbo-lotte",
                    "team": "롯데 자이언츠",
                    "short": "롯데",
                    "slots": [
                        {"slot": "외국인 1", "role": "투수", "name": "엘빈 로드리게스", "status": "보류·협상", "amount": "-", "note": ""},
                        {"slot": "외국인 2", "role": "투수", "name": "제레미 비슬리", "status": "보류·협상", "amount": "-", "note": ""},
                        {"slot": "외국인 3", "role": "타자", "name": "빅터 레이예스", "status": "재계약", "amount": "$180만", "note": ""},
                        {"slot": "아시아쿼터", "role": "투수", "name": "이이무라 쇼타", "status": "재계약", "amount": "$20만", "note": ""},
                    ],
                },
                {
                    "team_id": "kbo-doosan",
                    "team": "두산 베어스",
                    "short": "두산",
                    "slots": [
                        {"slot": "외국인 1", "role": "투수", "name": "호세 수아레즈", "status": "신규", "amount": "$100만", "note": ""},
                        {"slot": "외국인 2", "role": "투수", "name": "물색 중", "status": "미확정", "amount": "-", "note": ""},
                        {"slot": "외국인 3", "role": "타자", "name": "물색 중", "status": "미확정", "amount": "-", "note": ""},
                        {"slot": "아시아쿼터", "role": "투수", "name": "타카다 타쿠토", "status": "재계약", "amount": "$22만", "note": ""},
                    ],
                },
            ],
        }
        fg_out = tmp_dir / "foreign.json"
        # Shortened duplicate '레이예스' must NOT overwrite another Lotte pitcher; missing source_index must be skipped
        bot.apply_foreign2027_updates(
            fg_data,
            [
                {
                    "source_index": 1,
                    "team": "롯데 자이언츠",
                    "name": "레이예스",
                    "role": "타자",
                    "status": "재계약",
                    "is_asian_quota": False,
                    "amount": "$180만",
                },
                {
                    "team": "두산",
                    "name": "근거없는선수",
                    "role": "투수",
                    "status": "신규",
                    "is_asian_quota": False,
                    "amount": "$100만",
                },
                {
                    "source_index": 3,
                    "team": "두산 베어스",
                    "name": "테스트 투수",
                    "role": "투수",
                    "status": "신규 영입",
                    "is_asian_quota": False,
                    "amount": "$100만",
                },
            ],
            now_kst,
            path=fg_out,
            kbo_candidates=kbo_candidates,
        )
        lotte = next(c for c in fg_data["clubs"] if c["short"] == "롯데")
        lotte_names = [s["name"] for s in lotte["slots"]]
        assert "엘빈 로드리게스" in lotte_names and "제레미 비슬리" in lotte_names, (
            f"Duplicate short name overwrote another Lotte slot: {lotte_names}"
        )
        doosan = next(c for c in fg_data["clubs"] if c["short"] == "두산")
        assert all(s["name"] != "근거없는선수" for s in doosan["slots"]), "Ungrounded update should be blocked"
        added = next((s for s in doosan["slots"] if s["name"] == "테스트 투수"), None)
        assert added and added.get("source_url") == "https://example.com/doosan-p", (
            f"Grounded foreign update missing source_url: {added}"
        )
        # Shorter surname update on a retained player must preserve the existing full name
        bot.apply_foreign2027_updates(
            fg_data,
            [
                {
                    "source_index": 1,
                    "team": "롯데",
                    "name": "비슬리",
                    "role": "투수",
                    "status": "재계약",
                    "is_asian_quota": False,
                    "amount": "$120만",
                },
            ],
            now_kst,
            path=fg_out,
            kbo_candidates=kbo_candidates,
        )
        beasley = next(s for s in lotte["slots"] if s["slot"] == "외국인 2")
        assert beasley["name"] == "제레미 비슬리" and beasley["status"] == "재계약", (
            f"Shorter surname overwrote full name: {beasley}"
        )
        # Enrichment: undisclosed amount & shorter surname on an already-confirmed player must be upgraded
        enrich_fg = {
            "active": True,
            "updated_kst": "",
            "updated_ts": 0,
            "clubs": [
                {
                    "team_id": "kbo-samsung",
                    "team": "삼성 라이온즈",
                    "short": "삼성",
                    "slots": [
                        {"slot": "외국인 2", "role": "투수", "name": "아리엘 후라도", "status": "재계약", "amount": "비공개"},
                    ],
                },
                {
                    "team_id": "kbo-nc",
                    "team": "NC 다이노스",
                    "short": "NC",
                    "slots": [
                        {"slot": "외국인 3", "role": "타자", "name": "줄리엔", "status": "신규", "amount": "$100만"},
                    ],
                },
            ],
        }
        bot.apply_foreign2027_updates(
            enrich_fg,
            [
                {
                    "source_index": 4,
                    "team": "삼성",
                    "name": "아리엘 후라도",
                    "role": "투수",
                    "status": "재계약",
                    "is_asian_quota": False,
                    "amount": "$170만",
                    "note": "보장 $160만",
                },
                {
                    "source_index": 5,
                    "team": "NC",
                    "name": "에드워드 줄리엔",
                    "role": "타자",
                    "status": "신규",
                    "is_asian_quota": False,
                    "amount": "비공개",
                },
            ],
            now_kst,
            path=fg_out,
            kbo_candidates=kbo_candidates,
        )
        jurado = enrich_fg["clubs"][0]["slots"][0]
        assert jurado["amount"] == "$170만", f"Failed to enrich undisclosed amount: {jurado}"
        julien = enrich_fg["clubs"][1]["slots"][0]
        assert julien["name"] == "에드워드 줄리엔" and julien["amount"] == "$100만", (
            f"Failed to enrich full name while preserving known amount: {julien}"
        )

        fa_data = {
            "active": True,
            "updated_kst": "",
            "updated_ts": 0,
            "players": [
                {
                    "name": "테스트A",
                    "pos": "투수",
                    "grade": "A",
                    "origin_team": "삼성",
                    "origin_team_id": "kbo-samsung",
                    "status": "미계약",
                    "new_team": "",
                    "new_team_id": "",
                    "years": "",
                    "amount_eok": 0,
                    "amount_text": "-",
                    "detail": "협상 중",
                    "signed_date": "",
                },
                {
                    "name": "테스트C",
                    "pos": "투수",
                    "grade": "B",
                    "origin_team": "롯데",
                    "origin_team_id": "kbo-lotte",
                    "status": "미계약",
                    "new_team": "",
                    "new_team_id": "",
                    "years": "",
                    "amount_eok": 0,
                    "amount_text": "-",
                    "detail": "협상 중",
                    "signed_date": "",
                },
                {
                    "name": "테스트B",
                    "pos": "외야수",
                    "grade": "A",
                    "origin_team": "삼성",
                    "origin_team_id": "kbo-samsung",
                    "status": "미계약",
                    "new_team": "",
                    "new_team_id": "",
                    "years": "",
                    "amount_eok": 0,
                    "amount_text": "-",
                    "detail": "협상 중",
                    "signed_date": "",
                },
            ],
        }
        kbo_teams = load_json("docs/teams.json")["KBO"]
        fa_out = tmp_dir / "fa.json"
        bot.apply_fa2027_updates(
            fa_data,
            [
                {
                    "name": "테스트A",
                    "status": "잔류",
                    "new_team": "삼성",
                    "years": "4년",
                    "amount_eok": 100,
                    "amount_text": "100억",
                },
                {
                    "source_index": 1,
                    "name": "테스트C",
                    "status": "잔류",
                    "new_team": "롯데",
                },
                {
                    "source_index": 2,
                    "name": "테스트B",
                    "status": "잔류",
                    "new_team": "삼성 라이온즈",
                    "years": "4년",
                    "amount_eok": 80,
                    "amount_text": "80억",
                },
            ],
            kbo_teams,
            now_kst,
            path=fa_out,
            kbo_candidates=kbo_candidates,
        )
        p_a = next(p for p in fa_data["players"] if p["name"] == "테스트A")
        assert p_a["status"] == "미계약", "Ungrounded FA update without source_index should be blocked"
        p_c = next(p for p in fa_data["players"] if p["name"] == "테스트C")
        assert p_c["status"] == "미계약", "FA update whose source headline doesn't name the player should be blocked"
        p_b = next(p for p in fa_data["players"] if p["name"] == "테스트B")
        assert p_b["status"] == "잔류" and p_b["new_team"] == "삼성", f"Team not normalized: {p_b}"
        assert p_b.get("source_url") == "https://example.com/koo", f"Missing source_url: {p_b}"
    finally:
        for child in tmp_dir.glob("*"):
            child.unlink(missing_ok=True)
        tmp_dir.rmdir()

    print("[OK] main.py noise filter, category rules, dedup, and grounded tracker updates verified")


def validate_player_names() -> None:
    import player_names as pn

    cases = {
        "サトウ テルアキ": "사토 데루아키",
        "オオタニ ショウヘイ": "오타니 쇼헤이",
        "ヤナギタ ユウキ": "야나기타 유키",
        "マツモト ゴウ": "마쓰모토 고",
        "コンドウ ケンスケ": "곤도 겐스케",
        "ニシカワ リュウマ": "니시카와 류마",
        "ハットリ": "핫토리",
        "イノウエ ハルト": "이노우에 하루토",
        "ショウヘイ": "쇼헤이",
    }
    for kana, expected in cases.items():
        got = pn.kana_to_hangul(kana)
        assert got == expected, f"kana_to_hangul({kana}) = {got}, expected {expected}"

    registry = ROOT / "docs" / "player_names_ko.json"
    if registry.exists():
        data = json.loads(registry.read_text(encoding="utf-8"))
        for lg in ("mlb", "npb"):
            for pid, entry in (data.get(lg) or {}).items():
                assert pid.isdigit() and isinstance(entry, dict), f"Bad name entry {lg}:{pid}"
                ko = entry.get("ko")
                assert ko is None or pn.HANGUL_NAME_RE.fullmatch(ko), f"Non-Hangul name {lg}:{pid} = {ko}"

    tmp = ROOT / "scripts" / ".tmp_names.json"
    try:
        book = pn.NameBook(tmp)
        book.set("mlb", "592450", ko="애런 저지", orig="Aaron Judge", src="ai")
        book.set("npb", "2000051", ko="수동 이름", manual=True)
        book.set("npb", "2000051", ko="덮어쓰기", src="kana")
        assert book.ko("npb", "2000051") == "수동 이름", "manual name must not be overwritten"
        data = {"note": "승 " + pn.token("mlb", 592450, "Aaron Judge") + " · 패 " + pn.token("mlb", 1, "Unknown Guy"),
                "rows": [{"name": pn.token("npb", "2000051", "佐藤", "한신")}]}
        found = pn.collect(data)
        assert set(found) == {("mlb", "592450"), ("mlb", "1"), ("npb", "2000051")}, found
        out = pn.render(data, book)
        assert out["note"] == "승 애런 저지 · 패 Unknown Guy", out
        assert out["rows"][0]["name"] == "수동 이름", out
        assert "⟦" in data["note"], "render must not mutate the input"
        assert [it["key"] for it in pn.ai_targets(book, found)] == ["mlb:1"], pn.ai_targets(book, found)
    finally:
        tmp.unlink(missing_ok=True)
    print("[OK] player-name localization (kana rules, registry, tokens) verified")


def validate_kbo_stats(kbo_ids: set[str]) -> None:
    """docs/kbo_stats.json (KBO 기록실) structure + the KBO record-table parser on a small sample."""
    import main as bot

    data = load_json("docs/kbo_stats.json")
    assert isinstance(data, dict) and str(data.get("season", "")).isdigit(), "kbo_stats.json: season missing"
    must = {"hitters": {"AVG", "PA", "HR", "OPS", "SB"}, "pitchers": {"ERA", "IP", "SO", "WHIP", "K/9"}}
    for group, needed in must.items():
        g = data.get(group)
        assert isinstance(g, dict), f"kbo_stats.json: {group} missing"
        cols, rows = g.get("cols", []), g.get("rows", [])
        assert needed <= set(cols), f"kbo_stats.json {group}: missing columns {needed - set(cols)}"
        assert len(rows) >= 100, f"kbo_stats.json {group}: only {len(rows)} players"
        seen = set()
        for r in rows:
            assert len(r) == 3 + len(cols), f"kbo_stats.json {group}: row width mismatch {r[:3]}"
            assert isinstance(r[0], int) and r[0] not in seen, f"kbo_stats.json {group}: bad/duplicate id {r[:3]}"
            seen.add(r[0])
            assert r[2] == "" or r[2] in kbo_ids, f"kbo_stats.json {group}: unknown team {r[2]}"
        q = data.get(f"qualified_{group}", [])
        assert set(q) <= seen, f"kbo_stats.json: qualified {group} not in the player list"

    sample = (
        '<table class="tData01 tt"><thead><tr><th>순위</th><th>선수명</th><th>팀명</th><th>AVG</th><th>IP</th></tr></thead>'
        '<tbody><tr><td>1</td><td><a href="/Record/Player/HitterDetail/Basic.aspx?playerId=123">홍길동</a></td>'
        "<td>KIA</td><td>0.312</td><td>146 1/3</td></tr>"
        "<tr><td>2</td><td><a href=\"x?playerId=7\">김철수</a></td><td>LG</td><td>-</td><td>12</td></tr></tbody></table>"
    )
    cols, rows = bot._kbo_stat_rows(sample)
    assert cols == ["AVG", "IP"] and rows[0] == ("123", "홍길동", "KIA", ["0.312", "146 1/3"]), (cols, rows)
    assert [bot._kbo_stat_value(v) for v in ("0.312", "146 1/3", "-", "12", "1,234")] == [0.312, "146 1/3", None, 12, 1234]
    form = bot._kbo_form_fields(
        '<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="a&amp;b" />'
        '<select name="x$ddlTeam"><option value="">팀</option><option selected="selected" value="HT">KIA</option></select>'
    )
    assert form == {"__VIEWSTATE": "a&b", "x$ddlTeam": "HT"}, form

    # Verify KBO box-score highlights extractor (starter + key batters)
    kbo_bx = {
        "arrPitcher": [
            {
                "table": json.dumps({
                    "headers": [{"row": [{"Text": h} for h in ["선수명", "등판", "결과", "이닝", "삼진", "실점", "자책"]]}],
                    "rows": [{"row": [{"Text": v} for v in ["원태인", "선발", "승", "7", "7", "0", "0"]]}],
                }),
            },
            {
                "table": json.dumps({
                    "headers": [{"row": [{"Text": h} for h in ["선수명", "등판", "결과", "이닝", "삼진", "실점", "자책"]]}],
                    "rows": [{"row": [{"Text": v} for v in ["박세웅", "선발", "패", "6", "5", "3", "2"]]}],
                }),
            },
        ],
        "arrHitter": [
            {
                "table1": json.dumps({"rows": [{"row": [{"Text": "3"}, {"Text": "1루"}, {"Text": "디아즈"}]}]}),
                "table2": json.dumps({"rows": [{"row": [{"Text": "좌홈"}, {"Text": "중안"}]}]}),
                "table3": json.dumps({"rows": [{"row": [{"Text": "4"}, {"Text": "2"}, {"Text": "3"}, {"Text": "1"}, {"Text": "0.310"}]}]}),
            },
            {
                "table1": json.dumps({"rows": [{"row": [{"Text": "1"}, {"Text": "중견"}, {"Text": "황성빈"}]}]}),
                "table2": json.dumps({"rows": [{"row": [{"Text": "삼진"}, {"Text": "유땅"}]}]}),
                "table3": json.dumps({"rows": [{"row": [{"Text": "4"}, {"Text": "0"}, {"Text": "0"}, {"Text": "0"}, {"Text": "0.280"}]}]}),
            },
        ],
    }
    kbo_hl = bot._extract_kbo_box_highlights(kbo_bx)
    assert kbo_hl["away"]["sp"] == "원태인 7이닝 무실점 7K (승)", kbo_hl
    assert kbo_hl["home"]["sp"] == "박세웅 6이닝 3실점(2자책) 5K (패)", kbo_hl
    assert kbo_hl["away"]["batters"] == ["디아즈 4타수 2안타(1홈런) 3타점"], kbo_hl
    assert kbo_hl["home"]["batters"] == [], kbo_hl

    # Verify MLB box-score highlights extractor (uses player_names token for auto Korean translation)
    mlb_bx = {
        "teams": {
            "away": {
                "pitchers": [808967],
                "batters": [660271],
                "players": {
                    "ID808967": {
                        "person": {"id": 808967, "fullName": "Yoshinobu Yamamoto"},
                        "stats": {"pitching": {"inningsPitched": "7.0", "runs": 0, "earnedRuns": 0, "strikeOuts": 7, "wins": 1}},
                    },
                    "ID660271": {
                        "person": {"id": 660271, "fullName": "Shohei Ohtani"},
                        "stats": {"batting": {"atBats": 4, "hits": 3, "homeRuns": 1, "rbi": 2, "runs": 2, "doubles": 1, "triples": 0}},
                    },
                },
            },
            "home": {"pitchers": [], "batters": [], "players": {}},
        }
    }
    mlb_hl = bot._extract_mlb_box_highlights(mlb_bx)
    assert "7.0이닝 무실점 7K (승)" in mlb_hl["away"]["sp"] and "⟦mlb:808967|" in mlb_hl["away"]["sp"], mlb_hl
    assert "4타수 3안타(1홈런) 2타점" in mlb_hl["away"]["batters"][0], mlb_hl

    # Verify automatic prior-season archiving in write_kbo_stats (2026 -> 2027 rollover)
    tmp_dir = ROOT / "scripts" / ".tmp_kbo_archive"
    tmp_dir.mkdir(exist_ok=True)
    try:
        base_file = tmp_dir / "kbo_stats.json"
        s2026 = {"season": "2026", "hitters": {"cols": ["AVG"], "rows": [[1, "홍길동", "kbo-kia", 0.3]]}, "pitchers": {"cols": ["ERA"], "rows": [[2, "김투수", "kbo-lg", 2.5]]}, "qualified_hitters": [1], "qualified_pitchers": [2]}
        s2027 = {"season": "2027", "hitters": {"cols": ["AVG"], "rows": [[1, "홍길동", "kbo-kia", 0.35]]}, "pitchers": {"cols": ["ERA"], "rows": [[2, "김투수", "kbo-lg", 2.1]]}, "qualified_hitters": [1], "qualified_pitchers": [2]}
        assert bot.write_kbo_stats(s2026, base_file) is None
        archived = bot.write_kbo_stats(s2027, base_file)
        assert archived == tmp_dir / "kbo_stats_2026.json" and archived.exists(), archived
        saved_2027 = json.loads(base_file.read_text(encoding="utf-8"))
        assert saved_2027.get("seasons") == ["2027", "2026"], saved_2027.get("seasons")
    finally:
        for child in tmp_dir.glob("*"):
            child.unlink(missing_ok=True)
        tmp_dir.rmdir()

    # Verify YouTube outage fallback preserves previous channel videos and refreshes age_label
    now_utc = datetime(2026, 12, 29, 7, 30, tzinfo=timezone.utc)
    old_ts = datetime(2026, 12, 27, 7, 30, tzinfo=timezone.utc).timestamp()
    new_ts = datetime(2026, 12, 29, 5, 30, tzinfo=timezone.utc).timestamp()
    prev_yt = {
        "KBO": [
            {"title": "KIA 구영상", "link": "https://youtu.be/kia1", "team_id": "kbo-kia", "handle": "@kiatigers", "published_ts": old_ts, "age_label": "1시간 전"},
            {"title": "LG 구영상", "link": "https://youtu.be/lg1", "team_id": "kbo-lg", "handle": "@lgtwins", "published_ts": old_ts, "age_label": "1시간 전"},
        ],
        "MLB": [
            {"title": "MLB 영상", "link": "https://youtu.be/mlb1", "team_id": "", "handle": "@mlb", "published_ts": old_ts, "age_label": "1시간 전"},
        ],
        "NPB": [],
    }
    fresh_yt = {
        "KBO": [
            {"title": "KIA 신영상", "link": "https://youtu.be/kia2", "team_id": "kbo-kia", "handle": "@kiatigers", "published_ts": new_ts, "age_label": "2시간 전"},
        ],
        "MLB": [],
        "NPB": [],
    }
    merged_yt = bot.merge_with_previous_youtube(fresh_yt, prev_yt, now_utc)
    kbo_links = [v["link"] for v in merged_yt["KBO"]]
    assert kbo_links == ["https://youtu.be/kia2", "https://youtu.be/lg1"], f"Bad KBO merge: {merged_yt['KBO']}"
    assert merged_yt["KBO"][1]["age_label"] == "2일 전", f"age_label not refreshed: {merged_yt['KBO'][1]}"
    assert [v["link"] for v in merged_yt["MLB"]] == ["https://youtu.be/mlb1"], f"MLB outage not preserved: {merged_yt['MLB']}"

    print(
        f"[OK] docs/kbo_stats.json validated ({data['season']}: {len(data['hitters']['rows'])} hitters, "
        f"{len(data['pitchers']['rows'])} pitchers), box highlights, season archiving & YouTube fallback verified"
    )


def main() -> int:
    ids_by_league = validate_teams()
    validate_fa2027(ids_by_league["KBO"])
    validate_foreign2027(ids_by_league["KBO"])
    validate_other_json()
    validate_main_logic()
    validate_player_names()
    validate_kbo_stats(ids_by_league["KBO"])
    print("[SUCCESS] All CI validations passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
