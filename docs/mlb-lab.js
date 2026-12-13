/* 📈 MLB 기록실 (초안)
 * 탭을 열 때만 불러오는 스크립트입니다. 수집(Actions)·Gemini를 거치지 않고,
 * 브라우저가 MLB Stats API와 Baseball Savant에서 기록을 바로 받아 보여줍니다.
 */
(() => {
  "use strict";

  const API = "https://statsapi.mlb.com/api/v1";
  const SAVANT = "https://baseballsavant.mlb.com/leaderboard";
  const SAVANT_SEARCH = "https://baseballsavant.mlb.com/statcast_search/csv";
  const TEAM_IDS = {
    108: "mlb-laa", 109: "mlb-az", 110: "mlb-bal", 111: "mlb-bos", 112: "mlb-chc",
    113: "mlb-cin", 114: "mlb-cle", 115: "mlb-col", 116: "mlb-det", 117: "mlb-hou",
    118: "mlb-kc", 119: "mlb-lad", 120: "mlb-wsh", 121: "mlb-nym", 133: "mlb-ath",
    134: "mlb-pit", 135: "mlb-sd", 136: "mlb-sea", 137: "mlb-sf", 138: "mlb-stl",
    139: "mlb-tb", 140: "mlb-tex", 141: "mlb-tor", 142: "mlb-min", 143: "mlb-phi",
    144: "mlb-atl", 145: "mlb-cws", 146: "mlb-mia", 147: "mlb-nyy", 158: "mlb-mil",
  };
  const MPH = 1.609344;
  const PITCH_KO = {
    FF: "포심", SI: "싱커", FC: "커터", SL: "슬라이더", ST: "스위퍼", SV: "슬러브", CU: "커브",
    KC: "너클커브", CS: "슬로커브", CH: "체인지업", FS: "스플리터", FO: "포크볼", SC: "스크루볼",
    KN: "너클볼", EP: "이퓨스", FA: "패스트볼",
  };
  const SPLIT_KO = {
    hitting: { vl: "좌투수 상대", vr: "우투수 상대", h: "홈", a: "원정", risp: "득점권", preas: "전반기", posas: "후반기" },
    pitching: { vl: "좌타자 상대", vr: "우타자 상대", h: "홈", a: "원정", risp: "득점권", preas: "전반기", posas: "후반기" },
  };

  // ---------------------------------------------------------------- 지표 정의
  // [키, 이름, 블록(season|adv|saber), 필드, 낮을수록 좋음, 표시형식]
  const CATS = {
    hitting: [
      ["avg", "타율", "season", "avg", false, "r3"],
      ["ops", "OPS", "season", "ops", false, "r3"],
      ["hr", "홈런", "season", "homeRuns", false, "int"],
      ["rbi", "타점", "season", "rbi", false, "int"],
      ["h", "안타", "season", "hits", false, "int"],
      ["r", "득점", "season", "runs", false, "int"],
      ["sb", "도루", "season", "stolenBases", false, "int"],
      ["obp", "출루율", "season", "obp", false, "r3"],
      ["slg", "장타율", "season", "slg", false, "r3"],
      ["war", "WAR", "saber", "war", false, "d1"],
      ["wrcp", "wRC+", "saber", "wRcPlus", false, "int"],
      ["woba", "wOBA", "saber", "woba", false, "r3"],
      ["iso", "순수장타율", "adv", "iso", false, "r3"],
      ["bbp", "볼넷%", "adv", "walksPerPlateAppearance", false, "pct"],
      ["kp", "삼진%", "adv", "strikeoutsPerPlateAppearance", true, "pct"],
    ],
    pitching: [
      ["era", "평균자책", "season", "era", true, "d2"],
      ["whip", "WHIP", "season", "whip", true, "d2"],
      ["so", "탈삼진", "season", "strikeOuts", false, "int"],
      ["w", "승리", "season", "wins", false, "int"],
      ["ip", "이닝", "season", "inningsPitched", false, "ip"],
      ["sv", "세이브", "season", "saves", false, "int", "all"],
      ["hld", "홀드", "season", "holds", false, "int", "all"],
      ["war", "WAR", "saber", "war", false, "d1"],
      ["fip", "FIP", "saber", "fip", true, "d2"],
      ["k9", "9이닝당 삼진", "season", "strikeoutsPer9Inn", false, "d2"],
      ["bb9", "9이닝당 볼넷", "season", "walksPer9Inn", true, "d2"],
      ["kbb", "K-BB%", "adv", "strikeoutsMinusWalksPercentage", false, "pct"],
      ["whiff", "헛스윙률", "adv", "whiffPercentage", false, "pct"],
      ["qs", "퀄리티스타트", "adv", "qualityStarts", false, "int"],
    ],
  };
  const CONTEXT = {
    hitting: [["season", "avg", "타율", "r3"], ["season", "homeRuns", "홈런", "int"], ["season", "rbi", "타점", "int"], ["season", "ops", "OPS", "r3"]],
    pitching: [["season", "era", "평자", "d2"], ["season", "inningsPitched", "이닝", "ip"], ["season", "strikeOuts", "삼진", "int"], ["season", "whip", "WHIP", "d2"]],
  };
  // 선수 카드 '세부' 탭: [블록, 필드, 이름, 형식]
  const DETAIL = {
    hitting: {
      "기본 기록": [
        ["season", "gamesPlayed", "경기", "int"], ["season", "plateAppearances", "타석", "int"], ["season", "atBats", "타수", "int"],
        ["season", "hits", "안타", "int"], ["season", "doubles", "2루타", "int"], ["season", "triples", "3루타", "int"],
        ["season", "homeRuns", "홈런", "int"], ["season", "rbi", "타점", "int"], ["season", "runs", "득점", "int"],
        ["season", "baseOnBalls", "볼넷", "int"], ["season", "intentionalWalks", "고의4구", "int"], ["season", "strikeOuts", "삼진", "int"],
        ["season", "hitByPitch", "사구", "int"], ["season", "stolenBases", "도루", "int"], ["season", "caughtStealing", "도루자", "int"],
        ["season", "avg", "타율", "r3"], ["season", "obp", "출루율", "r3"], ["season", "slg", "장타율", "r3"],
        ["season", "ops", "OPS", "r3"], ["season", "babip", "BABIP", "r3"], ["season", "totalBases", "루타", "int"],
        ["season", "groundIntoDoublePlay", "병살", "int"], ["season", "leftOnBase", "잔루", "int"], ["season", "atBatsPerHomeRun", "홈런당 타수", "d1"],
      ],
      "고급 기록": [
        ["adv", "iso", "순수장타율(ISO)", "r3"], ["adv", "walksPerPlateAppearance", "볼넷%", "pct"], ["adv", "strikeoutsPerPlateAppearance", "삼진%", "pct"],
        ["adv", "walksPerStrikeout", "볼넷/삼진", "d2"], ["adv", "pitchesPerPlateAppearance", "타석당 투구수", "d2"], ["adv", "extraBaseHits", "장타", "int"],
        ["adv", "swingAndMisses", "헛스윙", "int"], ["adv", "totalSwings", "스윙", "int"], ["adv", "walkOffs", "끝내기", "int"],
      ],
      "세이버메트릭스": [
        ["saber", "war", "WAR", "d1"], ["saber", "wRcPlus", "wRC+", "int"], ["saber", "woba", "wOBA", "r3"],
        ["saber", "wRc", "wRC", "d1"], ["saber", "wRaa", "wRAA", "d1"], ["saber", "batting", "타격 가치", "d1"],
        ["saber", "baseRunning", "주루 가치", "d1"], ["saber", "fielding", "수비 가치", "d1"], ["saber", "spd", "스피드 점수", "d1"],
      ],
      "기대 기록 (Statcast)": [
        ["exp", "avg", "기대 타율(xBA)", "r3"], ["exp", "slg", "기대 장타율(xSLG)", "r3"], ["exp", "woba", "기대 wOBA", "r3"], ["exp", "wobaCon", "인플레이 기대 wOBA", "r3"],
      ],
    },
    pitching: {
      "기본 기록": [
        ["season", "gamesPlayed", "경기", "int"], ["season", "gamesStarted", "선발", "int"], ["season", "wins", "승", "int"],
        ["season", "losses", "패", "int"], ["season", "saves", "세이브", "int"], ["season", "holds", "홀드", "int"],
        ["season", "blownSaves", "블론", "int"], ["season", "inningsPitched", "이닝", "ip"], ["season", "era", "평균자책", "d2"],
        ["season", "whip", "WHIP", "d2"], ["season", "strikeOuts", "탈삼진", "int"], ["season", "baseOnBalls", "볼넷", "int"],
        ["season", "hits", "피안타", "int"], ["season", "homeRuns", "피홈런", "int"], ["season", "earnedRuns", "자책점", "int"],
        ["season", "avg", "피안타율", "r3"], ["season", "ops", "피OPS", "r3"], ["season", "completeGames", "완투", "int"],
        ["season", "strikeoutsPer9Inn", "9이닝당 삼진", "d2"], ["season", "walksPer9Inn", "9이닝당 볼넷", "d2"], ["season", "homeRunsPer9", "9이닝당 피홈런", "d2"],
        ["season", "strikeoutWalkRatio", "삼진/볼넷", "d2"], ["season", "numberOfPitches", "투구수", "int"], ["season", "pitchesPerInning", "이닝당 투구수", "d1"],
      ],
      "고급 기록": [
        ["adv", "qualityStarts", "퀄리티스타트", "int"], ["adv", "strikeoutsMinusWalksPercentage", "K-BB%", "pct"], ["adv", "whiffPercentage", "헛스윙률", "pct"],
        ["adv", "strikeoutsPerPlateAppearance", "삼진%", "pct"], ["adv", "walksPerPlateAppearance", "볼넷%", "pct"], ["adv", "babip", "피BABIP", "r3"],
        ["adv", "flyBallPercentage", "뜬공 비율", "pct"], ["adv", "runSupport", "득점지원", "d2"], ["adv", "inheritedRunnersScored", "승계주자 실점", "int"],
      ],
      "세이버메트릭스": [
        ["saber", "war", "WAR", "d1"], ["saber", "fip", "FIP", "d2"], ["saber", "xfip", "xFIP", "d2"],
        ["saber", "eraMinus", "ERA-", "int"], ["saber", "fipMinus", "FIP-", "int"], ["saber", "ra9War", "RA9-WAR", "d1"],
        ["saber", "pli", "평균 레버리지", "d2"],
      ],
      "기대 기록 (Statcast)": [
        ["exp", "avg", "기대 피안타율", "r3"], ["exp", "slg", "기대 피장타율", "r3"], ["exp", "woba", "기대 피wOBA", "r3"],
      ],
    },
  };
  // [키, 한글명, 영문 약칭, 한 줄 설명]
  const PERCENTILES = {
    hitting: [
      ["xwoba", "기대 wOBA", "xwOBA", "타구속도·발사각·볼넷·삼진으로 계산한 종합 타격 질"],
      ["xba", "기대 타율", "xBA", "타구의 질로 추정한 '운을 뺀' 기대 타율"],
      ["exit_velocity", "평균 타구속도", "Avg EV", "방망이에 맞은 타구의 평균 속도 (높을수록 강한 타구)"],
      ["max_ev", "최고 타구속도", "Max EV", "시즌 최고 타구 속도 (순수 파워 지표)"],
      ["brl_percent", "정타율", "Barrel%", "홈런·장타 확률이 가장 높은 이상적 속도·발사각 타구 비율"],
      ["hard_hit_percent", "강한 타구", "Hard-Hit%", "시속 95마일(153km/h) 이상 강하게 맞은 타구 비율"],
      ["bat_speed", "배트 스피드", "Bat Speed", "스윙 시 배트 헤드 속도 (빠를수록 장타 잠재력 높음)"],
      ["chase_percent", "선구안", "Chase%", "존 밖 유인구에 속지 않고 참는 능력 (100일수록 나쁜 공에 안 속음)"],
      ["whiff_percent", "헛스윙 억제", "Whiff%", "스윙 시 헛스윙을 줄이는 컨택 능력 (100일수록 헛스윙 적음)"],
      ["k_percent", "삼진 억제", "K%", "타석당 삼진을 당하지 않는 비율 (100일수록 삼진 적음)"],
      ["bb_percent", "볼넷 유도", "BB%", "타석당 볼넷을 골라내는 출루 능력"],
      ["sprint_speed", "주력", "Sprint", "전력 질주 시 최고 달리기 속도"],
      ["oaa", "수비 범위", "OAA", "평균 야수보다 아웃을 얼마나 더 잡아냈는지 (Statcast 수비 지표)"],
      ["arm_strength", "송구 강도", "Arm", "수비 시 가장 강한 송구 구속 (어깨 힘)"],
    ],
    pitching: [
      ["xera", "기대 평균자책", "xERA", "허용한 타구 질과 삼진·볼넷으로 추정한 기대 평균자책"],
      ["xwoba", "피타구질 억제", "xwOBA", "상대 타자에게 내준 타구 질 억제력 (100일수록 정타 억제)"],
      ["fb_velocity", "직구 구속", "FB Velo", "포심·싱커 등 패스트볼 평균 구속"],
      ["fb_spin", "직구 회전수", "FB Spin", "직구 분당 회전수 (높을수록 떠오르는 구위 효과)"],
      ["k_percent", "탈삼진율", "K%", "상대 타자당 삼진을 잡아내는 비율"],
      ["bb_percent", "제구력", "BB%", "볼넷을 내주지 않는 제구 능력 (100일수록 볼넷 적음)"],
      ["whiff_percent", "헛스윙 유도", "Whiff%", "타자 스윙 중 헛스윙을 이끌어내는 구위"],
      ["chase_percent", "유인구 능력", "Chase%", "존 밖 볼에 타자 배트를 끌어내는 유인 능력"],
      ["brl_percent", "정타 억제", "Barrel%", "상대에게 배럴(홈런성 정타)을 덜 맞는 능력"],
      ["hard_hit_percent", "강타 억제", "Hard-Hit%", "95마일 이상 강한 타구 허용을 억제하는 능력"],
      ["exit_velocity", "타구속도 억제", "Avg EV", "상대 평균 타구속도를 낮게 억누르는 능력"],
      ["curve_spin", "커브 회전수", "Curve Spin", "커브 분당 회전수 (높을수록 낙폭이 큼)"],
    ],
  };

  // ---------------------------------------------------------------- 데이터 받기 (페이지 안에서만 캐시)
  const memo = new Map();
  function load(url, kind = "json") {
    if (!memo.has(url)) {
      const p = fetch(url)
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return kind === "json" ? r.json() : r.text();
        })
        .catch((err) => {
          memo.delete(url);
          throw err;
        });
      memo.set(url, p);
    }
    return memo.get(url);
  }

  function parseCsv(text) {
    const rows = [];
    let row = [], cell = "", quoted = false;
    const s = String(text || "").replace(/^\uFEFF/, "");
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (quoted) {
        if (c === '"' && s[i + 1] === '"') { cell += '"'; i++; }
        else if (c === '"') quoted = false;
        else cell += c;
      } else if (c === '"') quoted = true;
      else if (c === ",") { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") {
        if (c === "\r" && s[i + 1] === "\n") i++;
        row.push(cell); cell = "";
        if (row.some((x) => x !== "")) rows.push(row);
        row = [];
      } else cell += c;
    }
    if (cell !== "" || row.length) { row.push(cell); if (row.some((x) => x !== "")) rows.push(row); }
    const head = (rows.shift() || []).map((h) => h.trim());
    return rows.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
  }

  const savantCache = new Map();
  function savant(board, type, year) {
    const key = `${board}|${type}|${year}`;
    if (!savantCache.has(key)) {
      const urls = {
        percentile: `${SAVANT}/percentile-rankings?type=${type}&year=${year}&csv=true`,
        statcast: `${SAVANT}/statcast?type=${type}&year=${year}&position=&team=&min=1&csv=true`,
        expected: `${SAVANT}/expected_statistics?type=${type}&year=${year}&position=&team=&min=1&csv=true`,
        arsenal: `${SAVANT}/pitch-arsenal-stats?type=pitcher&pitchType=&year=${year}&team=&min=1&csv=true`,
        batted: `${SAVANT}/batted-ball?type=${type}&csv=true&season%5B%5D=${year}`,
      };
      const p = load(urls[board], "text").then((t) => {
        const byId = new Map();
        for (const row of parseCsv(t)) {
          const id = String(row.player_id || row.id || "");
          if (!id) continue;
          if (board === "arsenal") {
            if (!byId.has(id)) byId.set(id, []);
            byId.get(id).push(row);
          } else byId.set(id, row);
        }
        return byId;
      });
      p.catch(() => savantCache.delete(key));
      savantCache.set(key, p);
    }
    return savantCache.get(key);
  }

  function loadSpray(pid, year) {
    const key = `spray|${pid}|${year}`;
    if (!savantCache.has(key)) {
      const url =
        `${SAVANT_SEARCH}?all=true&hfSea=${year}%7C&player_type=batter` +
        `&batters_lookup%5B%5D=${pid}&hfGT=R%7C` +
        `&hfAB=single%7Cdouble%7Ctriple%7Chome_run%7Cfield_out%7Cforce_out%7Cgrounded_into_double_play%7Csac_fly%7C&type=details`;
      const p = load(url, "text").then((t) => {
        const dots = [];
        for (const row of parseCsv(t)) {
          const x = num(row.hc_x);
          const y = num(row.hc_y);
          if (x === null || y === null) continue;
          const evName = row.events || "";
          const kind =
            evName === "home_run" ? "hr"
              : (evName === "double" || evName === "triple") ? "xbh"
                : evName === "single" ? "hit" : "out";
          dots.push({
            x: Math.max(8, Math.min(242, x)),
            y: Math.max(10, Math.min(208, y)),
            kind,
            ev: num(row.launch_speed),
            dist: num(row.hit_distance_sc),
          });
        }
        return dots;
      });
      p.catch(() => savantCache.delete(key));
      savantCache.set(key, p);
    }
    return savantCache.get(key);
  }

  // ---------------------------------------------------------------- 표시 형식
  function num(v) {
    if (v === null || v === undefined || v === "" || v === "-.--" || v === ".---") return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  function ipNum(v) {
    const m = String(v ?? "").match(/^(\d+)(?:\.(\d))?$/);
    return m ? Number(m[1]) + Number(m[2] || 0) / 3 : null;
  }
  function sortValue(v, f) {
    return f === "ip" ? ipNum(v) : num(v);
  }
  function fmt(v, f) {
    if (f === "ip") return v ? String(v) : "-";
    const n = num(v);
    if (n === null) return "-";
    switch (f) {
      case "int": return String(Math.round(n));
      case "d1": return n.toFixed(1);
      case "d2": return n.toFixed(2);
      case "r3": return n.toFixed(3).replace(/^0\./, ".").replace(/^-0\./, "-.");
      case "pct": return `${(Math.abs(n) <= 1.5 ? n * 100 : n).toFixed(1)}%`;
      default: return String(v);
    }
  }
  const kmh = (mph) => (num(mph) === null ? "-" : (num(mph) * MPH).toFixed(1));

  // ---------------------------------------------------------------- 상태
  const now = new Date();
  const defaultSeason = now.getMonth() >= 2 ? now.getFullYear() : now.getFullYear() - 1;
  const lab = {
    ctx: null,
    root: null,
    season: defaultSeason,
    group: "hitting",
    cat: { hitting: "ops", pitching: "era" },
    pool: "qualified",
    favOnly: false,
    shown: 30,
    query: "",
    namesKo: {},
    card: null,
  };

  function esc(s) {
    return lab.ctx.escapeHtml(s == null ? "" : String(s));
  }
  function koName(id, fallback) {
    return lab.namesKo[String(id)] || fallback || "";
  }
  function teamShort(statsTeamId, fallback = "") {
    const tid = TEAM_IDS[statsTeamId];
    return (tid && lab.ctx.teamShort(tid)) || fallback;
  }

  function leaderboardUrl(group, season, pool) {
    return `${API}/stats?stats=season,seasonAdvanced,sabermetrics&group=${group}&season=${season}&sportId=1&playerPool=${pool === "all" ? "all" : "qualified"}&limit=1500`;
  }

  async function loadLeaderboard(group, season, pool) {
    let data;
    try {
      data = await load(leaderboardUrl(group, season, pool));
    } catch (err) {
      data = await load(`${API}/stats?stats=season&group=${group}&season=${season}&sportId=1&playerPool=${pool === "all" ? "all" : "qualified"}&limit=1500`);
    }
    const blockName = { season: "season", seasonAdvanced: "adv", sabermetrics: "saber" };
    const players = new Map();
    for (const block of data.stats || []) {
      const b = blockName[block?.type?.displayName] || "season";
      for (const sp of block.splits || []) {
        const id = sp?.player?.id;
        if (!id) continue;
        if (!players.has(id)) players.set(id, { id, name: sp.player.fullName || "", teamId: sp?.team?.id || 0, season: {}, adv: {}, saber: {} });
        const p = players.get(id);
        if (!p.teamId && sp?.team?.id) p.teamId = sp.team.id;
        Object.assign(p[b], sp.stat || {});
      }
    }
    let list = [...players.values()];
    if (pool === "all") {
      list = list.filter((p) =>
        group === "hitting" ? (num(p.season.plateAppearances) || 0) >= 30 : (ipNum(p.season.inningsPitched) || 0) >= 5
      );
    }
    return list;
  }

  // ---------------------------------------------------------------- 메인 화면
  function render() {
    const root = lab.root;
    if (!root) return;
    const cats = CATS[lab.group];
    const catKey = lab.cat[lab.group];
    const seasons = [defaultSeason, defaultSeason - 1, defaultSeason - 2];
    root.innerHTML = `
      <div class="lab-head">
        <div class="lab-seg" role="tablist">
          <button type="button" data-group="hitting" class="${lab.group === "hitting" ? "active" : ""}">타자</button>
          <button type="button" data-group="pitching" class="${lab.group === "pitching" ? "active" : ""}">투수</button>
        </div>
        <select class="lab-season" aria-label="시즌">
          ${seasons.map((y) => `<option value="${y}" ${y === lab.season ? "selected" : ""}>${y} 시즌</option>`).join("")}
        </select>
      </div>
      <div class="lab-search">
        <input type="search" class="lab-search-input" placeholder="🔍 MLB 선수 검색 (한글·영문)" value="${esc(lab.query)}" autocomplete="off" />
        <div class="lab-suggest hidden"></div>
      </div>
      <div class="lab-cats">
        ${cats.map(([key, label]) => `<button type="button" class="filter-chip ${key === catKey ? "active" : ""}" data-cat="${key}">${esc(label)}</button>`).join("")}
      </div>
      <div class="lab-opts">
        <button type="button" class="lab-pill ${lab.pool === "qualified" ? "active" : ""}" data-pool="qualified">규정${lab.group === "hitting" ? "타석" : "이닝"}</button>
        <button type="button" class="lab-pill ${lab.pool === "all" ? "active" : ""}" data-pool="all">전체 선수</button>
        <button type="button" class="lab-pill ${lab.favOnly ? "active" : ""}" data-fav="1">⭐ 응원팀만</button>
      </div>
      <div class="lab-table" aria-live="polite"><div class="lab-loading">MLB 기록을 불러오는 중…</div></div>
      <p class="lab-foot">기록: MLB Stats API · Baseball Savant (누르는 순간 실시간 조회) · 선수를 누르면 상세 카드</p>
    `;
    bindMain();
    renderTable();
  }

  async function renderTable() {
    const box = lab.root.querySelector(".lab-table");
    const group = lab.group, season = lab.season, pool = lab.pool;
    const catKey = lab.cat[group], favOnly = lab.favOnly, shown = lab.shown;
    const cat = CATS[group].find((c) => c[0] === catKey) || CATS[group][0];
    let list;
    try {
      list = await loadLeaderboard(group, season, pool);
    } catch (err) {
      if (group !== lab.group || season !== lab.season || pool !== lab.pool || catKey !== lab.cat[group]) return;
      box.innerHTML = `<div class="lab-empty">MLB 서버에서 기록을 받지 못했습니다 (${esc(err.message)}). 잠시 후 다시 시도해 주세요.</div>`;
      return;
    }
    if (
      group !== lab.group ||
      season !== lab.season ||
      pool !== lab.pool ||
      catKey !== lab.cat[group] ||
      favOnly !== lab.favOnly ||
      shown !== lab.shown
    ) return; // 그 사이 다른 버튼을 누름
    const [, label, block, field, asc, f] = cat;
    const favs = lab.ctx.favorites();
    let rows = list.filter((p) => sortValue(p[block][field], f) !== null);
    if (lab.favOnly) rows = rows.filter((p) => favs.has(TEAM_IDS[p.teamId]));
    rows.sort((a, b) => {
      const d = sortValue(a[block][field], f) - sortValue(b[block][field], f);
      return asc ? d : -d;
    });
    if (!rows.length) {
      box.innerHTML = `<div class="lab-empty">${lab.favOnly ? "응원팀 선수 중 " : ""}해당 기록이 있는 선수가 없습니다.${list.length ? "" : " (시즌 시작 전이면 지난 시즌을 골라 보세요)"}</div>`;
      return;
    }
    let rank = 0, prev = null;
    const html = rows.slice(0, lab.shown).map((p, i) => {
      const v = sortValue(p[block][field], f);
      if (v !== prev) { rank = i + 1; prev = v; }
      const fav = favs.has(TEAM_IDS[p.teamId]);
      const ctxLine = CONTEXT[group]
        .filter(([b, k]) => !(b === block && k === field))
        .slice(0, 3)
        .map(([b, k, l, ff]) => `${l} ${fmt(p[b][k], ff)}`)
        .join(" · ");
      return `
        <button type="button" class="lab-row ${fav ? "is-fav" : ""}" data-pid="${p.id}" data-group="${group}">
          <span class="lab-rank">${rank}</span>
          <span class="lab-who">
            <span class="lab-name">${esc(koName(p.id, p.name))}</span>
            <span class="lab-sub">${esc(teamShort(p.teamId, ""))}${ctxLine ? ` · ${esc(ctxLine)}` : ""}</span>
          </span>
          <span class="lab-val"><b>${esc(fmt(p[block][field], f))}</b><small>${esc(label)}</small></span>
        </button>`;
    }).join("");
    const more = rows.length > lab.shown
      ? `<button type="button" class="lab-more">더보기 (${rows.length - lab.shown}명 더)</button>`
      : "";
    box.innerHTML = `<div class="lab-count">${esc(season)} 시즌 · ${pool === "all" ? "전체" : "규정"} ${rows.length}명 · ${esc(label)} 순</div>${html}${more}`;
    box.querySelectorAll(".lab-row").forEach((btn) =>
      btn.addEventListener("click", () => openCard(Number(btn.dataset.pid), btn.dataset.group))
    );
    box.querySelector(".lab-more")?.addEventListener("click", () => {
      lab.shown += 50;
      renderTable();
    });
  }

  function syncMainControls() {
    const root = lab.root;
    if (!root) return;
    const catKey = lab.cat[lab.group];
    root.querySelectorAll(".lab-cats .filter-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.cat === catKey);
    });
    root.querySelectorAll("[data-pool]").forEach((b) => {
      b.classList.toggle("active", b.dataset.pool === lab.pool);
    });
    const favBtn = root.querySelector("[data-fav]");
    if (favBtn) favBtn.classList.toggle("active", lab.favOnly);
  }

  function bindMain() {
    const root = lab.root;
    root.querySelectorAll(".lab-seg button").forEach((b) =>
      b.addEventListener("click", () => {
        lab.group = b.dataset.group;
        lab.shown = 30;
        render();
      })
    );
    root.querySelector(".lab-season").addEventListener("change", (e) => {
      lab.season = Number(e.target.value);
      lab.shown = 30;
      render();
    });
    root.querySelectorAll(".lab-cats .filter-chip").forEach((b) =>
      b.addEventListener("click", () => {
        lab.cat[lab.group] = b.dataset.cat;
        const cat = CATS[lab.group].find((c) => c[0] === b.dataset.cat);
        if (cat && cat[6] === "all") lab.pool = "all"; // 세이브·홀드는 불펜 투수까지 봐야 함
        lab.shown = 30;
        syncMainControls();
        renderTable();
      })
    );
    root.querySelectorAll("[data-pool]").forEach((b) =>
      b.addEventListener("click", () => {
        lab.pool = b.dataset.pool;
        lab.shown = 30;
        syncMainControls();
        renderTable();
      })
    );
    root.querySelector("[data-fav]").addEventListener("click", () => {
      lab.favOnly = !lab.favOnly;
      syncMainControls();
      renderTable();
    });
    const input = root.querySelector(".lab-search-input");
    let timer = 0;
    input.addEventListener("input", () => {
      lab.query = input.value;
      clearTimeout(timer);
      timer = setTimeout(renderSuggest, 150);
    });
    input.addEventListener("focus", () => {
      loadPlayerIndex().catch(() => {});
      if (lab.query) renderSuggest();
    });
  }

  // ---------------------------------------------------------------- 선수 검색
  function fold(s) {
    return String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[\s.'-]/g, "");
  }
  function loadPlayerIndex() {
    const season = lab.season;
    return load(`${API}/sports/1/players?season=${season}&fields=people,id,fullName,currentTeam,id,primaryPosition,code,abbreviation`).then((d) =>
      (d.people || []).map((p) => ({
        id: p.id,
        name: p.fullName || "",
        teamId: p?.currentTeam?.id || 0,
        pos: p?.primaryPosition?.abbreviation || "",
        posCode: p?.primaryPosition?.code || "",
      }))
    );
  }
  async function renderSuggest() {
    const box = lab.root.querySelector(".lab-suggest");
    const q = fold(lab.query);
    if (!q) {
      box.classList.add("hidden");
      return;
    }
    let people = [];
    try {
      people = await loadPlayerIndex();
    } catch (err) {
      box.innerHTML = `<div class="lab-empty">선수 목록을 받지 못했습니다.</div>`;
      box.classList.remove("hidden");
      return;
    }
    const hits = people
      .filter((p) => fold(p.name).includes(q) || fold(koName(p.id, "")).includes(q))
      .slice(0, 8);
    box.innerHTML = hits.length
      ? hits.map((p) => `
          <button type="button" class="lab-sg" data-pid="${p.id}" data-group="${p.posCode === "1" ? "pitching" : "hitting"}">
            <b>${esc(koName(p.id, p.name))}</b>
            <span>${esc([koName(p.id, "") ? p.name : "", teamShort(p.teamId, ""), p.pos].filter(Boolean).join(" · "))}</span>
          </button>`).join("")
      : `<div class="lab-empty">검색 결과가 없습니다.</div>`;
    box.classList.remove("hidden");
    box.querySelectorAll(".lab-sg").forEach((b) =>
      b.addEventListener("click", () => {
        box.classList.add("hidden");
        openCard(Number(b.dataset.pid), b.dataset.group);
      })
    );
  }

  // ---------------------------------------------------------------- 선수 카드
  function ensureModal() {
    let modal = document.getElementById("lab-modal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.className = "modal-backdrop";
    modal.id = "lab-modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.innerHTML = `<div class="modal lab-modal"><div class="lab-card"></div>
      <div class="modal-actions"><button class="btn-secondary lab-close" type="button">닫기</button>
      <a class="btn-primary lab-ext" href="#" target="_blank" rel="noopener">MLB.com ↗</a></div></div>`;
    document.body.appendChild(modal);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeCard();
    });
    modal.querySelector(".lab-close").addEventListener("click", closeCard);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal.classList.contains("open")) closeCard();
    });
    return modal;
  }
  function closeCard() {
    document.getElementById("lab-modal")?.classList.remove("open");
    lab.card = null;
  }

  function statsByType(resp) {
    const out = {};
    const name = { season: "season", seasonAdvanced: "adv", sabermetrics: "saber", expectedStatistics: "exp" };
    for (const block of resp?.stats || []) {
      const key = name[block?.type?.displayName];
      const sp = block.splits || [];
      if (key && sp.length) out[key] = sp[sp.length - 1].stat || {};
    }
    return out;
  }

  async function openCard(pid, group) {
    const modal = ensureModal();
    const season = lab.season;
    lab.card = { pid, group, season, tab: "summary", data: null };
    modal.querySelector(".lab-ext").href = `https://www.mlb.com/player/${pid}`;
    modal.querySelector(".lab-card").innerHTML = `<div class="lab-loading">선수 기록을 불러오는 중…</div>`;
    modal.classList.add("open");
    await loadCard();
  }

  async function loadCard() {
    const card = lab.card;
    if (!card) return;
    const { pid, group, season } = card;
    const pitching = group === "pitching";
    const [bio, main, splits, logs, arsenal] = await Promise.allSettled([
      load(`${API}/people/${pid}?hydrate=currentTeam`),
      load(`${API}/people/${pid}/stats?stats=season,seasonAdvanced,sabermetrics,expectedStatistics&group=${group}&season=${season}`),
      load(`${API}/people/${pid}/stats?stats=statSplits&group=${group}&season=${season}&sitCodes=vl,vr,h,a,risp,preas,posas`),
      load(`${API}/people/${pid}/stats?stats=gameLog&group=${group}&season=${season}`),
      pitching ? load(`${API}/people/${pid}/stats?stats=pitchArsenal&group=pitching&season=${season}`) : Promise.resolve(null),
    ]);
    if (lab.card !== card) return;
    const person = bio.status === "fulfilled" ? (bio.value.people || [])[0] || {} : {};
    card.data = {
      person,
      stats: main.status === "fulfilled" ? statsByType(main.value) : {},
      splits: splits.status === "fulfilled" ? ((splits.value.stats || [])[0]?.splits || []) : [],
      logs: logs.status === "fulfilled" ? ((logs.value.stats || [])[0]?.splits || []) : [],
      arsenal: arsenal.status === "fulfilled" && arsenal.value ? ((arsenal.value.stats || [])[0]?.splits || []) : [],
      failed: main.status !== "fulfilled",
    };
    renderCard();
  }

  function renderCard() {
    const card = lab.card;
    const modal = document.getElementById("lab-modal");
    if (!card || !modal) return;
    const el = modal.querySelector(".lab-card");
    const { person, stats, failed } = card.data;
    const pitching = card.group === "pitching";
    const name = koName(card.pid, person.fullName || "");
    const teamId = person?.currentTeam?.id;
    const twoWay = person?.primaryPosition?.code === "Y";
    const bio = [
      teamShort(teamId, person?.currentTeam?.name || ""),
      person?.primaryPosition?.abbreviation,
      person.batSide && person.pitchHand ? `${person.pitchHand.code === "L" ? "좌" : "우"}투${person.batSide.code === "L" ? "좌" : person.batSide.code === "S" ? "양" : "우"}타` : "",
      person.currentAge ? `${person.currentAge}세` : "",
      person.primaryNumber ? `#${person.primaryNumber}` : "",
    ].filter(Boolean).join(" · ");
    const tabs = [["summary", "요약"], ["detail", "세부"], [pitching ? "pitches" : "batted", pitching ? "구종" : "타구"], ["splits", "상황별"], ["logs", "최근 경기"]];
    el.innerHTML = `
      <div class="lab-card-head">
        <div>
          <h3>${esc(name)}</h3>
          <p class="lab-bio">${esc(koName(card.pid, "") ? `${person.fullName || ""} · ` : "")}${esc(bio)}</p>
        </div>
        ${twoWay ? `<div class="lab-seg small"><button type="button" data-cg="hitting" class="${!pitching ? "active" : ""}">타자</button><button type="button" data-cg="pitching" class="${pitching ? "active" : ""}">투수</button></div>` : ""}
      </div>
      <div class="lab-tabs">${tabs.map(([k, l]) => `<button type="button" data-tab="${k}" class="${card.tab === k ? "active" : ""}">${l}</button>`).join("")}</div>
      <div class="lab-tab-body">${failed && !Object.keys(stats).length ? `<div class="lab-empty">${esc(card.season)} 시즌 기록이 없거나 MLB 서버 응답이 없습니다.</div>` : `<div class="lab-loading">불러오는 중…</div>`}</div>
    `;
    el.querySelectorAll(".lab-tabs button").forEach((b) =>
      b.addEventListener("click", () => {
        card.tab = b.dataset.tab;
        renderCard();
      })
    );
    el.querySelectorAll("[data-cg]").forEach((b) =>
      b.addEventListener("click", () => {
        card.group = b.dataset.cg;
        card.tab = "summary";
        el.innerHTML = `<div class="lab-loading">불러오는 중…</div>`;
        loadCard();
      })
    );
    if (failed && !Object.keys(stats).length) return;
    const body = el.querySelector(".lab-tab-body");
    const renderers = { summary: tabSummary, detail: tabDetail, pitches: tabPitches, batted: tabBatted, splits: tabSplits, logs: tabLogs };
    Promise.resolve(renderers[card.tab](card)).then((html) => {
      if (lab.card !== card) return;
      body.innerHTML = html;
      bindCardBody(body, card);
    }).catch((err) => {
      if (lab.card === card) body.innerHTML = `<div class="lab-empty">기록을 받지 못했습니다 (${esc(err.message)}).</div>`;
    });
  }

  function bindCardBody(body, card) {
    // 백분위 막대 탭 시 한 줄 지표 설명 토글
    body.querySelectorAll(".lab-bar-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        const help = btn.nextElementSibling;
        if (!help || !help.classList.contains("lab-bar-help")) return;
        const open = !help.classList.contains("hidden");
        help.classList.toggle("hidden", open);
        btn.setAttribute("aria-expanded", String(!open));
      })
    );
    // 타구 탭: 실제 스프레이 차트 점 비동기 오버레이 + 필터 버튼
    const sprayBox = body.querySelector(".lab-spray-wrap");
    if (sprayBox && card.tab === "batted") {
      hydrateSprayDots(sprayBox, card);
    }
  }

  function renderSprayDotsSvg(dots, filter) {
    const filtered =
      filter === "hr" ? dots.filter((d) => d.kind === "hr")
        : filter === "hit" ? dots.filter((d) => d.kind !== "out")
          : dots;
    // 아웃 → 단타 → 장타 → 홈런 순으로 그려 홈런이 맨 위에 선명하게 보이도록 정렬
    const order = { out: 0, hit: 1, xbh: 2, hr: 3 };
    const sorted = [...filtered].sort((a, b) => order[a.kind] - order[b.kind]);
    const style = {
      hr: { fill: "#fb7185", stroke: "#fff", r: 4.1, op: 0.96, label: "홈런" },
      xbh: { fill: "#fbbf24", stroke: "#0f172a", r: 3.3, op: 0.92, label: "장타" },
      hit: { fill: "#34d399", stroke: "#0f172a", r: 2.9, op: 0.88, label: "단타" },
      out: { fill: "#94a3b8", stroke: "none", r: 2.1, op: 0.42, label: "아웃" },
    };
    return sorted
      .map((d) => {
        const st = style[d.kind];
        const tip = [
          st.label,
          d.ev !== null ? `${(d.ev * MPH).toFixed(1)}km/h` : "",
          d.dist !== null ? `${Math.round(d.dist * 0.3048)}m` : "",
        ].filter(Boolean).join(" · ");
        return `<circle cx="${d.x.toFixed(1)}" cy="${d.y.toFixed(1)}" r="${st.r}" fill="${st.fill}" fill-opacity="${st.op}" stroke="${st.stroke}" stroke-width="${d.kind === "hr" ? "0.9" : "0.5"}"><title>${esc(tip)}</title></circle>`;
      })
      .join("");
  }

  function hydrateSprayDots(sprayBox, card) {
    const statusEl = sprayBox.querySelector(".lab-spray-status");
    const dotsGroup = sprayBox.querySelector(".spray-dots");
    const filterBtns = sprayBox.querySelectorAll("[data-sfilter]");
    let currentFilter = "all";
    let loadedDots = null;

    const applyFilter = () => {
      if (!loadedDots || !dotsGroup) return;
      dotsGroup.innerHTML = renderSprayDotsSvg(loadedDots, currentFilter);
      const hrCnt = loadedDots.filter((d) => d.kind === "hr").length;
      const hitCnt = loadedDots.filter((d) => d.kind !== "out").length;
      if (statusEl) {
        statusEl.textContent = `타구 ${loadedDots.length}개 · 안타 ${hitCnt} (홈런 ${hrCnt})`;
      }
    };

    filterBtns.forEach((btn) =>
      btn.addEventListener("click", () => {
        currentFilter = btn.dataset.sfilter;
        filterBtns.forEach((b) => b.classList.toggle("active", b === btn));
        applyFilter();
      })
    );

    loadSpray(card.pid, card.season)
      .then((dots) => {
        if (lab.card !== card || !sprayBox.isConnected) return;
        loadedDots = dots;
        if (!dots.length) {
          if (statusEl) statusEl.textContent = "정규시즌 타구 좌표 데이터 없음";
          return;
        }
        applyFilter();
      })
      .catch(() => {
        if (lab.card === card && statusEl) {
          statusEl.textContent = "방향 비율만 표시 (세부 좌표 응답 지연)";
        }
      });
  }

  function tiles(items) {
    return `<div class="lab-tiles">${items.map(([l, v]) => `<div class="lab-tile"><small>${esc(l)}</small><b>${esc(v)}</b></div>`).join("")}</div>`;
  }

  async function tabSummary(card) {
    const s = card.data.stats;
    const g = (b, k, f) => fmt((s[b] || {})[k], f);
    const pitching = card.group === "pitching";
    const top = pitching
      ? [["평균자책", g("season", "era", "d2")], ["승-패", `${g("season", "wins", "int")}-${g("season", "losses", "int")}`], ["이닝", g("season", "inningsPitched", "ip")], ["탈삼진", g("season", "strikeOuts", "int")], ["WHIP", g("season", "whip", "d2")], ["FIP", g("saber", "fip", "d2")], ["WAR", g("saber", "war", "d1")], ["K-BB%", g("adv", "strikeoutsMinusWalksPercentage", "pct")]]
      : [["타율", g("season", "avg", "r3")], ["홈런", g("season", "homeRuns", "int")], ["타점", g("season", "rbi", "int")], ["OPS", g("season", "ops", "r3")], ["출루율", g("season", "obp", "r3")], ["wRC+", g("saber", "wRcPlus", "int")], ["WAR", g("saber", "war", "d1")], ["도루", g("season", "stolenBases", "int")]];
    let pct = "";
    try {
      const byId = await savant("percentile", pitching ? "pitcher" : "batter", card.season);
      const row = byId.get(String(card.pid));
      if (row) {
        const bars = PERCENTILES[card.group]
          .filter(([k]) => num(row[k]) !== null)
          .map(([k, l, sub, help]) => {
            const v = Math.round(num(row[k]));
            const hue = Math.round(220 - (v / 100) * 220); // 낮음 파랑 → 높음 빨강 (Savant 방식)
            return `
              <div class="lab-bar-wrap">
                <button type="button" class="lab-bar lab-bar-btn" aria-expanded="false">
                  <span class="lab-bar-l"><span>${esc(l)}</span><small class="lab-bar-sub">${esc(sub)}</small></span>
                  <span class="lab-bar-t"><i style="width:${Math.max(4, v)}%;background:hsl(${hue} 75% 52%)"></i></span>
                  <b>${v}</b>
                </button>
                <div class="lab-bar-help hidden">${esc(help)}</div>
              </div>`;
          })
          .join("");
        if (bars) {
          pct = `<div class="lab-h-row"><p class="lab-h">리그 백분위 (100이 최고)</p><span class="lab-h-tip">항목 탭 시 설명</span></div>${bars}`;
        }
      }
    } catch (err) {
      pct = `<p class="lab-note">Savant 백분위를 받지 못했습니다.</p>`;
    }
    return `${tiles(top)}${pct || `<p class="lab-note">Statcast 백분위는 규정 기준 이상 출전 선수만 제공됩니다.</p>`}`;
  }

  function tabDetail(card) {
    const s = card.data.stats;
    return Object.entries(DETAIL[card.group]).map(([title, items]) => {
      const cells = items
        .filter(([b, k]) => s[b] && s[b][k] !== undefined)
        .map(([b, k, l, f]) => `<div class="lab-kv"><span>${esc(l)}</span><b>${esc(fmt(s[b][k], f))}</b></div>`)
        .join("");
      return cells ? `<p class="lab-h">${esc(title)}</p><div class="lab-grid">${cells}</div>` : "";
    }).join("") || `<div class="lab-empty">세부 기록이 없습니다.</div>`;
  }

  async function tabPitches(card) {
    const list = card.data.arsenal
      .map((sp) => sp.stat || {})
      .filter((st) => st.type)
      .sort((a, b) => (num(b.percentage) || 0) - (num(a.percentage) || 0));
    let sv = new Map();
    try {
      const byId = await savant("arsenal", "pitcher", card.season);
      for (const row of byId.get(String(card.pid)) || []) sv.set(row.pitch_type, row);
    } catch (err) { /* Savant 없이 기본 표만 */ }
    if (!list.length && !sv.size) return `<div class="lab-empty">구종 데이터가 없습니다.</div>`;
    const codes = list.length ? list.map((st) => st.type.code) : [...sv.keys()];
    const rows = codes.map((code) => {
      const st = list.find((x) => x.type.code === code) || {};
      const r = sv.get(code) || {};
      const usage = num(st.percentage) !== null ? (num(st.percentage) * 100).toFixed(1) : (num(r.pitch_usage) ?? "-");
      return `<tr><th>${esc(PITCH_KO[code] || st.type?.description || r.pitch_name || code)}</th><td>${esc(usage)}%</td><td>${esc(kmh(st.averageSpeed))}</td>
        <td>${esc(num(r.whiff_percent) !== null ? `${num(r.whiff_percent).toFixed(1)}%` : "-")}</td><td>${esc(r.ba ? fmt(r.ba, "r3") : "-")}</td><td>${esc(num(r.put_away) !== null ? `${num(r.put_away).toFixed(1)}%` : "-")}</td><td>${esc(num(r.run_value) !== null ? String(num(r.run_value)) : "-")}</td></tr>`;
    }).join("");
    return `<div class="lab-scroll"><table class="lab-tbl"><thead><tr><th>구종</th><th>비율</th><th>구속</th><th>헛스윙</th><th>피안타율</th><th>결정구</th><th>득점가치</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="lab-note">구속: 평균 km/h. 표가 넘치면 옆으로 밀어 보세요. 득점가치(Run Value): 그 구종으로 막아낸 실점 (+일수록 좋음). 결정구: 2스트라이크에서 삼진으로 끝낸 비율.</p>`;
  }

  function renderSprayFieldHtml(bb, batCode) {
    const pull = num(bb?.pull_rate);
    const cent = num(bb?.straight_rate);
    const oppo = num(bb?.oppo_rate);
    const hasDir = pull !== null && cent !== null && oppo !== null;
    const isLeft = batCode === "L";
    const isSwitch = batCode === "S";
    // 좌타자는 좌측=밀어치기·우측=당겨치기, 우타자는 좌측=당겨치기·우측=밀어치기
    const leftVal = isLeft ? oppo : pull;
    const rightVal = isLeft ? pull : oppo;
    const leftSub = isSwitch ? "당겨치기" : isLeft ? "좌측·밀어" : "좌측·당김";
    const rightSub = isSwitch ? "밀어치기" : isLeft ? "우측·당김" : "우측·밀어";
    const pctStr = (v) => (v === null ? "-" : `${(v <= 1.5 ? v * 100 : v).toFixed(1)}%`);
    const zoneAlpha = (v) => {
      if (v === null) return 0.08;
      const r = v <= 1.5 ? v : v / 100;
      return Math.max(0.08, Math.min(0.42, (r - 0.12) * 1.1)).toFixed(2);
    };
    // 3등분 외야 섹터 (홈플레이트 125.4, 198.3 기준 ±45°를 3등분: -45~-15°, -15~+15°, +15~+45°)
    const zonesSvg = hasDir
      ? `
        <path d="M 125.4 198.3 L 22 95 A 146 146 0 0 1 87.6 57.3 Z" fill="#38bdf8" fill-opacity="${zoneAlpha(leftVal)}" />
        <path d="M 125.4 198.3 L 87.6 57.3 A 146 146 0 0 1 163.2 57.3 Z" fill="#38bdf8" fill-opacity="${zoneAlpha(cent)}" />
        <path d="M 125.4 198.3 L 163.2 57.3 A 146 146 0 0 1 228.8 95 Z" fill="#38bdf8" fill-opacity="${zoneAlpha(rightVal)}" />
        <line x1="125.4" y1="198.3" x2="87.6" y2="57.3" stroke="rgba(148,163,184,.28)" stroke-width="0.8" stroke-dasharray="3 3" />
        <line x1="125.4" y1="198.3" x2="163.2" y2="57.3" stroke="rgba(148,163,184,.28)" stroke-width="0.8" stroke-dasharray="3 3" />
        <text x="64" y="102" text-anchor="middle" fill="#f8fafc" font-size="11.5" font-weight="800">${pctStr(leftVal)}</text>
        <text x="64" y="114" text-anchor="middle" fill="#cbd5e1" font-size="7.5" font-weight="600">${leftSub}</text>
        <text x="125.4" y="76" text-anchor="middle" fill="#f8fafc" font-size="11.5" font-weight="800">${pctStr(cent)}</text>
        <text x="125.4" y="88" text-anchor="middle" fill="#cbd5e1" font-size="7.5" font-weight="600">중견</text>
        <text x="187" y="102" text-anchor="middle" fill="#f8fafc" font-size="11.5" font-weight="800">${pctStr(rightVal)}</text>
        <text x="187" y="114" text-anchor="middle" fill="#cbd5e1" font-size="7.5" font-weight="600">${rightSub}</text>
      `
      : "";

    const gb = num(bb?.gb_rate);
    const ld = num(bb?.ld_rate);
    const fb = num(bb?.fb_rate);
    const pu = num(bb?.pu_rate);
    const bbTypes = [
      ["땅볼", gb, "#38bdf8"],
      ["라인", ld, "#34d399"],
      ["뜬공", fb, "#fbbf24"],
      ["팝업", pu, "#94a3b8"],
    ].filter(([, v]) => v !== null);
    const typeBarHtml = bbTypes.length
      ? `
        <div class="lab-bbbar">
          ${bbTypes.map(([l, v, col]) => {
            const pct = (v <= 1.5 ? v * 100 : v);
            return `<i style="width:${pct.toFixed(1)}%;background:${col}" title="${l} ${pct.toFixed(1)}%"></i>`;
          }).join("")}
        </div>
        <div class="lab-bblegend">
          ${bbTypes.map(([l, v, col]) => `<span><b style="background:${col}"></b>${l} ${(v <= 1.5 ? v * 100 : v).toFixed(1)}%</span>`).join("")}
        </div>`
      : "";

    return `
      <div class="lab-spray-wrap">
        <div class="lab-spray-top">
          <span class="lab-h" style="margin:0!important">타구 방향 · 스프레이 차트</span>
          <div class="lab-spray-filters">
            <button type="button" class="lab-spill active" data-sfilter="all">전체</button>
            <button type="button" class="lab-spill" data-sfilter="hit">안타</button>
            <button type="button" class="lab-spill" data-sfilter="hr">홈런</button>
          </div>
        </div>
        <div class="lab-spray-box">
          <svg class="lab-spray-svg" viewBox="0 0 250 215" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="MLB 타구 방향 스프레이 차트">
            <path d="M 125.4 198.3 L 18 91 A 152 152 0 0 1 232.8 91 Z" fill="#0f2922" stroke="rgba(148,163,184,.35)" stroke-width="1.2" />
            <path d="M 125.4 198.3 L 22 95 A 146 146 0 0 1 228.8 95 Z" fill="#133329" />
            <path d="M 125.4 198.3 L 83 156 A 60 60 0 0 1 167.8 156 Z" fill="#2a241d" stroke="rgba(148,163,184,.22)" stroke-width="0.8" />
            <polygon points="125.4,198.3 155,168.7 125.4,139.1 95.8,168.7" fill="#15392d" stroke="rgba(226,232,240,.35)" stroke-width="0.9" />
            ${zonesSvg}
            <line x1="125.4" y1="198.3" x2="18" y2="91" stroke="rgba(226,232,240,.5)" stroke-width="1" />
            <line x1="125.4" y1="198.3" x2="232.8" y2="91" stroke="rgba(226,232,240,.5)" stroke-width="1" />
            <rect x="153.2" y="166.9" width="3.6" height="3.6" transform="rotate(45 155 168.7)" fill="#f8fafc" />
            <rect x="123.6" y="137.3" width="3.6" height="3.6" transform="rotate(45 125.4 139.1)" fill="#f8fafc" />
            <rect x="94" y="166.9" width="3.6" height="3.6" transform="rotate(45 95.8 168.7)" fill="#f8fafc" />
            <circle cx="125.4" cy="198.3" r="2.8" fill="#f8fafc" />
            <g class="spray-dots"></g>
          </svg>
        </div>
        <div class="lab-spray-meta">
          <div class="lab-spray-dots-legend">
            <span><b style="background:#fb7185"></b>홈런</span>
            <span><b style="background:#fbbf24"></b>2·3루타</span>
            <span><b style="background:#34d399"></b>단타</span>
            <span><b style="background:#94a3b8"></b>아웃</span>
          </div>
          <span class="lab-spray-status">실제 타구 좌표 불러오는 중…</span>
        </div>
        ${typeBarHtml}
      </div>`;
  }

  async function tabBatted(card) {
    const [sc, ex, bbRes] = await Promise.allSettled([
      savant("statcast", "batter", card.season),
      savant("expected", "batter", card.season),
      savant("batted", "batter", card.season),
    ]);
    const a = sc.status === "fulfilled" ? sc.value.get(String(card.pid)) : null;
    const b = ex.status === "fulfilled" ? ex.value.get(String(card.pid)) : null;
    const bb = bbRes.status === "fulfilled" ? bbRes.value.get(String(card.pid)) : null;
    if (!a && !b && !bb) return `<div class="lab-empty">Statcast 타구 데이터가 없습니다 (타석이 적거나 시즌 전).</div>`;
    const batCode = card.data.person?.batSide?.code || "R";
    const sprayHtml = renderSprayFieldHtml(bb, batCode);
    const items = [];
    if (a) items.push(
      ["평균 타구속도", `${kmh(a.avg_hit_speed)} km/h`], ["최고 타구속도", `${kmh(a.max_hit_speed)} km/h`], ["평균 발사각", `${a.avg_hit_angle || "-"}°`],
      ["스위트스팟%", `${a.anglesweetspotpercent || "-"}%`], ["정타(배럴)", a.barrels || "-"], ["정타율(배럴%)", `${a.brl_percent || "-"}%`],
      ["95마일+ 강타%", `${a.ev95percent || "-"}%`], ["평균 비거리", a.avg_distance ? `${Math.round(num(a.avg_distance) * 0.3048)} m` : "-"], ["홈런 평균 비거리", a.avg_hr_distance ? `${Math.round(num(a.avg_hr_distance) * 0.3048)} m` : "-"]
    );
    if (b) items.push(
      ["타율 / 기대 타율", `${fmt(b.ba, "r3")} / ${fmt(b.est_ba, "r3")}`], ["장타율 / 기대", `${fmt(b.slg, "r3")} / ${fmt(b.est_slg, "r3")}`], ["wOBA / 기대", `${fmt(b.woba, "r3")} / ${fmt(b.est_woba, "r3")}`]
    );
    return `${sprayHtml}<div class="lab-grid" style="margin-top:10px">${items.map(([l, v]) => `<div class="lab-kv"><span>${esc(l)}</span><b>${esc(v)}</b></div>`).join("")}</div>
      <p class="lab-note">기대 기록은 타구속도·발사각으로 계산한 '운을 뺀' 성적입니다. 출처: Baseball Savant.</p>`;
  }

  function tabSplits(card) {
    const pitching = card.group === "pitching";
    const names = SPLIT_KO[card.group];
    const rows = card.data.splits
      .filter((sp) => names[sp?.split?.code])
      .map((sp) => {
        const st = sp.stat || {};
        const label = names[sp.split.code];
        return pitching
          ? `<tr><th>${esc(label)}</th><td>${esc(fmt(st.battersFaced, "int"))}</td><td>${esc(fmt(st.avg, "r3"))}</td><td>${esc(fmt(st.ops, "r3"))}</td><td>${esc(fmt(st.strikeOuts, "int"))}</td><td>${esc(fmt(st.baseOnBalls, "int"))}</td><td>${esc(fmt(st.homeRuns, "int"))}</td></tr>`
          : `<tr><th>${esc(label)}</th><td>${esc(fmt(st.plateAppearances, "int"))}</td><td>${esc(fmt(st.avg, "r3"))}</td><td>${esc(fmt(st.obp, "r3"))}</td><td>${esc(fmt(st.slg, "r3"))}</td><td>${esc(fmt(st.homeRuns, "int"))}</td><td>${esc(fmt(st.strikeOuts, "int"))}</td></tr>`;
      }).join("");
    if (!rows) return `<div class="lab-empty">상황별 기록이 없습니다.</div>`;
    const head = pitching ? "<th>상황</th><th>상대 타자</th><th>피안타율</th><th>피OPS</th><th>삼진</th><th>볼넷</th><th>피홈런</th>" : "<th>상황</th><th>타석</th><th>타율</th><th>출루율</th><th>장타율</th><th>홈런</th><th>삼진</th>";
    return `<div class="lab-scroll"><table class="lab-tbl"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  function tabLogs(card) {
    const pitching = card.group === "pitching";
    const logs = card.data.logs.slice(-10).reverse();
    if (!logs.length) return `<div class="lab-empty">경기 기록이 없습니다.</div>`;
    const rows = logs.map((sp) => {
      const st = sp.stat || {};
      const opp = `${sp.isHome ? "vs" : "@"} ${teamShort(sp?.opponent?.id, sp?.opponent?.name || "")}`;
      const date = String(sp.date || "").slice(5).replace("-", "/");
      if (pitching) {
        const dec = num(st.wins) ? "승" : num(st.losses) ? "패" : num(st.saves) ? "세" : num(st.holds) ? "홀" : "";
        return `<tr><th>${esc(date)}</th><td>${esc(opp)}</td><td>${esc(dec)}</td><td>${esc(st.inningsPitched || "-")}</td><td>${esc(fmt(st.hits, "int"))}</td><td>${esc(fmt(st.earnedRuns, "int"))}</td><td>${esc(fmt(st.baseOnBalls, "int"))}</td><td>${esc(fmt(st.strikeOuts, "int"))}</td></tr>`;
      }
      return `<tr><th>${esc(date)}</th><td>${esc(opp)}</td><td>${esc(`${fmt(st.atBats, "int")}-${fmt(st.hits, "int")}`)}</td><td>${esc(fmt(st.homeRuns, "int"))}</td><td>${esc(fmt(st.rbi, "int"))}</td><td>${esc(fmt(st.baseOnBalls, "int"))}</td><td>${esc(fmt(st.strikeOuts, "int"))}</td></tr>`;
    }).join("");
    const head = pitching ? "<th>날짜</th><th>상대</th><th>결과</th><th>이닝</th><th>피안타</th><th>자책</th><th>볼넷</th><th>삼진</th>" : "<th>날짜</th><th>상대</th><th>타수-안타</th><th>홈런</th><th>타점</th><th>볼넷</th><th>삼진</th>";
    return `<div class="lab-scroll"><table class="lab-tbl"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  // ---------------------------------------------------------------- 스타일 (탭을 열 때만 추가)
  const CSS = `
  .lab-head{display:flex;gap:8px;align-items:center;justify-content:space-between;margin-bottom:10px}
  .lab-seg{display:inline-flex;background:var(--surface-soft);border:1px solid var(--border);border-radius:12px;padding:3px;gap:3px}
  .lab-seg button{border:0;background:transparent;color:var(--text-muted);font-weight:700;font-size:.82rem;padding:7px 16px;border-radius:9px;cursor:pointer}
  .lab-seg button.active{background:var(--accent);color:#fff}
  .lab-seg.small button{padding:5px 10px;font-size:.74rem}
  .lab-season{background:var(--surface-soft);color:var(--text);border:1px solid var(--border);border-radius:10px;padding:7px 10px;font-size:.8rem}
  .lab-search{position:relative;margin-bottom:10px}
  .lab-search-input{width:100%;background:var(--surface-soft);border:1px solid var(--border);color:var(--text);border-radius:12px;padding:10px 12px;font-size:.85rem}
  .lab-suggest{position:absolute;left:0;right:0;top:calc(100% + 4px);z-index:20;background:#16223a;border:1px solid var(--border);border-radius:12px;overflow:hidden;box-shadow:0 12px 30px rgba(0,0,0,.45)}
  .lab-sg{display:flex;justify-content:space-between;gap:8px;width:100%;text-align:left;background:transparent;border:0;border-bottom:1px solid var(--border);color:var(--text);padding:9px 12px;font-size:.82rem;cursor:pointer}
  .lab-sg span{color:var(--text-muted);font-size:.72rem}
  .lab-cats{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;margin-bottom:6px;scrollbar-width:none}
  .lab-cats .filter-chip{flex:0 0 auto}
  .lab-opts{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}
  .lab-pill{border:1px solid var(--border);background:transparent;color:var(--text-muted);border-radius:999px;padding:5px 11px;font-size:.74rem;font-weight:600;cursor:pointer}
  .lab-pill.active{border-color:var(--accent);color:#fff;background:var(--accent-soft)}
  .lab-count{font-size:.72rem;color:var(--text-muted);margin:2px 2px 8px}
  .lab-row{display:flex;align-items:center;gap:10px;width:100%;text-align:left;background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:10px 12px;margin-bottom:6px;color:var(--text);cursor:pointer}
  .lab-row:hover{background:var(--surface-hover)}
  .lab-row.is-fav{border-color:rgba(251,191,36,.55);background:linear-gradient(90deg,var(--gold-soft),var(--surface) 60%)}
  .lab-rank{width:24px;text-align:center;font-weight:800;color:var(--text-muted);font-size:.85rem}
  .lab-who{flex:1;min-width:0;display:flex;flex-direction:column}
  .lab-name{font-weight:700;font-size:.9rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .lab-sub{font-size:.7rem;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .lab-val{display:flex;flex-direction:column;align-items:flex-end}
  .lab-val b{font-size:1.02rem;color:#7dd3fc}
  .lab-val small{font-size:.62rem;color:var(--text-muted)}
  .lab-more{width:100%;margin-top:4px;background:var(--surface-soft);border:1px dashed var(--border);color:var(--text);border-radius:12px;padding:10px;font-size:.8rem;cursor:pointer}
  .lab-loading,.lab-empty{padding:22px 10px;text-align:center;color:var(--text-muted);font-size:.8rem}
  .lab-foot,.lab-note{font-size:.68rem;color:var(--text-muted);margin:10px 2px 0;line-height:1.5}
  .lab-modal{max-width:560px}
  .lab-card{overflow-y:auto;min-height:0;flex:1}
  .lab-card-head{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
  .lab-card-head h3{margin:0 0 2px}
  .lab-bio{margin:0 0 10px!important;font-size:.74rem!important}
  .lab-tabs{display:flex;gap:4px;overflow-x:auto;margin-bottom:12px;scrollbar-width:none}
  .lab-tabs button{flex:0 0 auto;border:1px solid var(--border);background:var(--surface-soft);color:var(--text-muted);border-radius:9px;padding:6px 11px;font-size:.76rem;font-weight:700;cursor:pointer}
  .lab-tabs button.active{background:var(--accent);border-color:var(--accent);color:#fff}
  .lab-tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:12px}
  .lab-tile{background:var(--surface-soft);border:1px solid var(--border);border-radius:10px;padding:8px 6px;text-align:center}
  .lab-tile small{display:block;font-size:.64rem;color:var(--text-muted)}
  .lab-tile b{font-size:.98rem}
  .lab-h{font-size:.76rem!important;font-weight:700;color:var(--text)!important;margin:12px 0 6px!important}
  .lab-h-row{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin:12px 0 6px}
  .lab-h-row .lab-h{margin:0!important}
  .lab-h-tip{font-size:.64rem;color:var(--text-muted)}
  .lab-bar-wrap{margin-bottom:4px}
  .lab-bar{display:grid;grid-template-columns:116px 1fr 26px;align-items:center;gap:8px;font-size:.72rem}
  .lab-bar-btn{width:100%;border:0;background:transparent;color:inherit;padding:3px 2px;border-radius:7px;cursor:pointer;text-align:left}
  .lab-bar-btn:hover{background:rgba(148,163,184,.08)}
  .lab-bar-l{display:flex;flex-direction:column;line-height:1.2;min-width:0}
  .lab-bar-l span{color:var(--text);font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .lab-bar-sub{font-size:.6rem;color:var(--text-muted)}
  .lab-bar-t{height:8px;background:var(--surface-soft);border-radius:99px;overflow:hidden}
  .lab-bar-t i{display:block;height:100%;border-radius:99px}
  .lab-bar b{text-align:right;font-variant-numeric:tabular-nums}
  .lab-bar-help{font-size:.68rem;color:#cbd5e1;background:var(--surface-soft);border-left:2px solid var(--accent);border-radius:6px;padding:5px 8px;margin:2px 0 5px 2px;line-height:1.45}
  .lab-spray-wrap{background:var(--surface-soft);border:1px solid var(--border);border-radius:12px;padding:10px}
  .lab-spray-top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;flex-wrap:wrap}
  .lab-spray-filters{display:inline-flex;gap:4px}
  .lab-spill{border:1px solid var(--border);background:var(--surface);color:var(--text-muted);border-radius:999px;padding:3px 9px;font-size:.68rem;font-weight:700;cursor:pointer}
  .lab-spill.active{background:var(--accent);border-color:var(--accent);color:#fff}
  .lab-spray-box{display:flex;justify-content:center}
  .lab-spray-svg{width:100%;max-width:300px;height:auto;display:block}
  .lab-spray-meta{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:4px;font-size:.66rem;color:var(--text-muted)}
  .lab-spray-dots-legend,.lab-bblegend{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:.66rem;color:var(--text-muted)}
  .lab-spray-dots-legend span,.lab-bblegend span{display:inline-flex;align-items:center;gap:4px}
  .lab-spray-dots-legend b,.lab-bblegend b{display:inline-block;width:7px;height:7px;border-radius:50%}
  .lab-bbbar{display:flex;height:7px;border-radius:99px;overflow:hidden;gap:1px;margin:8px 0 5px;background:var(--surface)}
  .lab-bbbar i{display:block;height:100%}
  .lab-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:5px}
  .lab-kv{background:var(--surface-soft);border:1px solid var(--border);border-radius:9px;padding:6px 8px;display:flex;flex-direction:column}
  .lab-kv span{font-size:.62rem;color:var(--text-muted)}
  .lab-kv b{font-size:.84rem}
  .lab-scroll{overflow-x:auto}
  .lab-tbl{width:100%;border-collapse:collapse;font-size:.74rem;white-space:nowrap}
  .lab-tbl th,.lab-tbl td{padding:6px 6px;border-bottom:1px solid var(--border);text-align:right}
  .lab-tbl thead th{color:var(--text-muted);font-weight:600;font-size:.66rem}
  .lab-tbl tbody th{text-align:left;font-weight:700}
  @media (max-width:420px){.lab-tile b{font-size:.88rem}.lab-kv b{font-size:.8rem}.lab-tbl{font-size:.7rem}}
  `;

  window.MlbLab = {
    /** root: 기록실을 그릴 요소, ctx: { escapeHtml, teamShort(teamId), favorites() } */
    mount(root, ctx) {
      lab.ctx = ctx;
      lab.root = root;
      if (!document.getElementById("mlb-lab-style")) {
        const style = document.createElement("style");
        style.id = "mlb-lab-style";
        style.textContent = CSS;
        document.head.appendChild(style);
      }
      fetch("./player_names_ko.json", { cache: "no-cache" })
        .then((r) => (r.ok ? r.json() : {}))
        .then((d) => {
          lab.namesKo = Object.fromEntries(Object.entries(d.mlb || {}).map(([id, e]) => [id, e && e.ko]).filter(([, ko]) => ko));
          if (lab.root) {
            renderTable();
            if (lab.query) renderSuggest();
            if (lab.card && lab.card.data) renderCard();
          }
        })
        .catch(() => {});
      render();
    },
    render,
  };
})();
