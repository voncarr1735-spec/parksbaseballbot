/* 📈 KBO 기록실
 * 기록실 탭에서 KBO를 고를 때만 불러오는 스크립트입니다.
 * 수집(⚡ 지금 수집) 때 KBO 공식 기록실에서 받아 둔 docs/kbo_stats.json(구단별 전체 선수 시즌 기록)을 보여줍니다.
 * 구종·구속처럼 KBO가 공개하지 않는 기록은 없습니다.
 */
(() => {
  "use strict";

  const OFFICIAL = {
    hitters: "https://www.koreabaseball.com/Record/Player/HitterDetail/Basic.aspx?playerId=",
    pitchers: "https://www.koreabaseball.com/Record/Player/PitcherDetail/Basic.aspx?playerId=",
  };

  // 열 이름(KBO 공식 약어) → 한글 이름
  const LABELS = {
    hitters: {
      AVG: "타율", G: "경기", PA: "타석", AB: "타수", R: "득점", H: "안타", "2B": "2루타", "3B": "3루타",
      HR: "홈런", TB: "루타", RBI: "타점", SAC: "희생번트", SF: "희생플라이", BB: "볼넷", IBB: "고의4구",
      HBP: "사구", SO: "삼진", GDP: "병살", SLG: "장타율", OBP: "출루율", OPS: "OPS", MH: "멀티히트",
      RISP: "득점권 타율", "PH-BA": "대타 타율", XBH: "장타", GO: "땅볼", AO: "뜬공", "GO/AO": "땅볼/뜬공",
      "GW RBI": "결승타", "BB/K": "볼넷/삼진", "P/PA": "타석당 투구수", ISOP: "순수장타율", XR: "추정득점(XR)",
      GPA: "GPA", SBA: "도루 시도", SB: "도루", CS: "도루실패", "SB%": "도루 성공률", OOB: "주루사", PKO: "견제사",
    },
    pitchers: {
      ERA: "평균자책", G: "경기", W: "승", L: "패", SV: "세이브", HLD: "홀드", WPCT: "승률", IP: "이닝",
      H: "피안타", HR: "피홈런", BB: "볼넷", HBP: "사구", SO: "탈삼진", R: "실점", ER: "자책점", WHIP: "WHIP",
      CG: "완투", SHO: "완봉", QS: "퀄리티스타트", BSV: "블론세이브", TBF: "상대 타자", NP: "투구수",
      AVG: "피안타율", "2B": "피2루타", "3B": "피3루타", SAC: "희생번트", SF: "희생플라이", IBB: "고의4구",
      WP: "폭투", BK: "보크", GS: "선발", Wgs: "선발승", Wgr: "구원승", GF: "경기 마무리", SVO: "세이브 기회",
      TS: "터프세이브", GDP: "병살 유도", GO: "땅볼", AO: "뜬공", "GO/AO": "땅볼/뜬공", BABIP: "피BABIP",
      "P/G": "경기당 투구수", "P/IP": "이닝당 투구수", "K/9": "9이닝당 삼진", "BB/9": "9이닝당 볼넷",
      "K/BB": "삼진/볼넷", OBP: "피출루율", SLG: "피장타율", OPS: "피OPS",
    },
  };
  const THREE_DECIMALS = new Set(["AVG", "SLG", "OBP", "OPS", "RISP", "PH-BA", "ISOP", "GPA", "WPCT", "BABIP"]);
  const TWO_DECIMALS = new Set(["ERA", "WHIP", "K/9", "BB/9", "K/BB", "GO/AO", "BB/K", "P/PA", "P/IP"]);

  // 정렬 기준: [열, 이름, 낮을수록 좋음, 비율 기록(전체 보기에서 최소 기준 적용), 기본 범위]
  const CATS = {
    hitters: [
      ["AVG", "타율", false, true], ["OPS", "OPS", false, true], ["HR", "홈런", false, false],
      ["RBI", "타점", false, false], ["H", "안타", false, false], ["R", "득점", false, false],
      ["SB", "도루", false, false], ["OBP", "출루율", false, true], ["SLG", "장타율", false, true],
      ["ISOP", "순수장타율", false, true], ["RISP", "득점권 타율", false, true], ["GPA", "GPA", false, true],
      ["XR", "추정득점", false, false], ["BB", "볼넷", false, false], ["BB/K", "볼넷/삼진", false, true],
      ["XBH", "장타", false, false], ["2B", "2루타", false, false], ["MH", "멀티히트", false, false],
      ["GW RBI", "결승타", false, false], ["SO", "삼진", false, false],
    ],
    pitchers: [
      ["ERA", "평균자책", true, true], ["WHIP", "WHIP", true, true], ["SO", "탈삼진", false, false],
      ["W", "승리", false, false], ["SV", "세이브", false, false, "all"], ["HLD", "홀드", false, false, "all"],
      ["IP", "이닝", false, false], ["QS", "퀄리티스타트", false, false], ["K/9", "9이닝당 삼진", false, true],
      ["BB/9", "9이닝당 볼넷", true, true], ["K/BB", "삼진/볼넷", false, true], ["AVG", "피안타율", true, true],
      ["OPS", "피OPS", true, true], ["GO/AO", "땅볼/뜬공", false, true], ["WPCT", "승률", false, true],
      ["CG", "완투", false, false],
    ],
  };
  // 목록 한 줄에 함께 보여 줄 기록
  const CONTEXT = {
    hitters: [["AVG", "타율"], ["HR", "홈런"], ["RBI", "타점"], ["OPS", "OPS"]],
    pitchers: [["ERA", "평자"], ["IP", "이닝"], ["SO", "삼진"], ["W", "승"]],
  };
  // 선수 카드
  const TILES = {
    hitters: ["AVG", "OBP", "SLG", "OPS", "HR", "RBI", "H", "SB"],
    starter: ["ERA", "WHIP", "IP", "SO", "W", "QS", "K/9", "BB/9"],
    reliever: ["ERA", "WHIP", "IP", "SO", "SV", "HLD", "K/9", "BB/9"],
  };
  // 리그 백분위 막대: [열, 낮을수록 좋음]
  const BARS = {
    hitters: [["AVG", false], ["OBP", false], ["SLG", false], ["OPS", false], ["ISOP", false], ["RISP", false], ["BB/K", false], ["SB", false]],
    pitchers: [["ERA", true], ["WHIP", true], ["K/9", false], ["BB/9", true], ["K/BB", false], ["AVG", true], ["OPS", true], ["P/IP", true]],
  };
  const BAR_HELP = {
    hitters: {
      AVG: "안타 ÷ 타수. 타석에서 얼마나 자주 안타를 치는지 보여 줍니다.",
      OBP: "안타·볼넷·사구로 베이스에 나간 비율. 아웃되지 않는 능력입니다.",
      SLG: "타수당 얻은 평균 루타(2루타·홈런일수록 높음). 장타력을 뜻합니다.",
      OPS: "출루율 + 장타율. 타자의 종합 공격력을 한눈에 보는 대표 지표입니다.",
      ISOP: "장타율 − 타율(순수장타율). 단타를 빼고 순수하게 장타를 치는 힘입니다.",
      RISP: "주자가 2·3루에 있을 때의 타율. 찬스에서의 해결 능력을 보여 줍니다.",
      "BB/K": "볼넷 ÷ 삼진. 1에 가까울수록 삼진 대비 볼넷을 잘 골라내는 선구안입니다.",
      SB: "시즌 도루 성공 횟수. 주루 적극성과 기동력을 보여 줍니다.",
    },
    pitchers: {
      ERA: "9이닝당 평균 자책점. 낮을수록 실점을 적게 내주는 투수입니다.",
      WHIP: "이닝당 허용한 안타 + 볼넷. 낮을수록 주자를 덜 내보냅니다.",
      "K/9": "9이닝당 탈삼진 수. 높을수록 삼진으로 타자를 직접 돌려세우는 힘이 강합니다.",
      "BB/9": "9이닝당 볼넷 수. 낮을수록 제구력이 안정적입니다.",
      "K/BB": "탈삼진 ÷ 볼넷. 높을수록 볼넷은 적고 삼진은 많이 잡는 제구·구위 지표입니다.",
      AVG: "상대 타자에게 허용한 타율(피안타율). 낮을수록 안타를 덜 맞습니다.",
      OPS: "상대 타자의 출루율 + 장타율(피OPS). 낮을수록 출루와 장타를 모두 억제합니다.",
      "P/IP": "1이닝을 막는 데 던진 평균 투구 수. 낮을수록 효율적으로 이닝을 소화합니다.",
    },
  };
  const SECTIONS = {
    hitters: {
      "기본 기록": ["G", "PA", "AB", "H", "2B", "3B", "HR", "TB", "RBI", "R", "BB", "IBB", "HBP", "SO", "GDP", "SAC", "SF"],
      "비율 기록": ["AVG", "OBP", "SLG", "OPS", "ISOP", "RISP", "PH-BA", "GPA", "BB/K", "P/PA"],
      "세부 기록": ["XBH", "MH", "GW RBI", "XR", "GO", "AO", "GO/AO"],
      "주루": ["SBA", "SB", "CS", "SB%", "OOB", "PKO"],
    },
    pitchers: {
      "기본 기록": ["G", "GS", "W", "L", "SV", "HLD", "BSV", "IP", "ERA", "WHIP", "SO", "BB", "H", "HR", "R", "ER", "HBP"],
      "세부 기록": ["QS", "CG", "SHO", "Wgs", "Wgr", "GF", "SVO", "TS", "TBF", "NP", "IBB", "WP", "BK"],
      "피안타·투구": ["AVG", "OBP", "SLG", "OPS", "BABIP", "2B", "3B", "GO", "AO", "GO/AO", "GDP", "K/9", "BB/9", "K/BB", "P/G", "P/IP", "WPCT"],
    },
  };
  // '전체 선수'에서 비율 기록 순위에 넣을 최소 기준 / 백분위 비교 대상 기준
  const MIN_FOR_RATE = { hitters: ["PA", 30], pitchers: ["IP", 10] };
  const MIN_FOR_PCT = { hitters: ["PA", 100], pitchers: ["IP", 30] };

  const kbo = {
    ctx: null,
    root: null,
    data: null, // { season, seasons, updated_kst, hitters: { cols, rows }, pitchers: {...}, qualified_* }
    latestSeason: "",
    season: "",
    seasons: [],
    cache: {},
    players: { hitters: [], pitchers: [] },
    byId: { hitters: new Map(), pitchers: new Map() },
    qualified: { hitters: new Set(), pitchers: new Set() },
    group: "hitters",
    cat: { hitters: "AVG", pitchers: "ERA" },
    pool: "qualified",
    favOnly: false,
    team: "",
    shown: 30,
    query: "",
    card: null,
    loading: {},
  };

  // ---------------------------------------------------------------- 도우미
  const esc = (s) => kbo.ctx.escapeHtml(s == null ? "" : String(s));
  function num(v) {
    if (v == null || v === "") return null;
    if (typeof v === "number") return Number.isFinite(v) ? v : null;
    const m = String(v).trim().match(/^(\d+)(?:\s+(\d)\/3)?$/); // 이닝 "146 1/3"
    if (m) return Number(m[1]) + (m[2] ? Number(m[2]) / 3 : 0);
    const n = Number(String(v).replace(/,/g, ""));
    return Number.isFinite(n) ? n : null;
  }
  function fmt(col, v) {
    if (v == null || v === "") return "-";
    if (typeof v === "string") return v; // 이닝 "146 1/3"
    if (THREE_DECIMALS.has(col)) return v.toFixed(3).replace(/^0\./, ".");
    if (TWO_DECIMALS.has(col)) return v.toFixed(2);
    if (col === "SB%") return `${v}%`;
    return String(v);
  }
  const label = (group, col) => LABELS[group][col] || col;
  const teamName = (tid) => (tid && kbo.ctx.teamShort(tid)) || "";
  const stat = (p, col) => p.s[col];

  function index(data) {
    for (const group of ["hitters", "pitchers"]) {
      const g = data[group] || { cols: [], rows: [] };
      const list = g.rows.map((r) => {
        const s = {};
        g.cols.forEach((c, i) => { s[c] = r[3 + i]; });
        return { id: r[0], name: r[1], team: r[2], s };
      });
      kbo.players[group] = list;
      kbo.byId[group] = new Map(list.map((p) => [p.id, p]));
      kbo.qualified[group] = new Set(data[`qualified_${group}`] || []);
    }
    kbo.season = String(data.season || "");
    if (!kbo.latestSeason) kbo.latestSeason = kbo.season;
    const list = Array.isArray(data.seasons) && data.seasons.length ? data.seasons.map(String) : [kbo.season];
    if (!kbo.seasons.length || kbo.season === kbo.latestSeason) {
      kbo.seasons = [...new Set([kbo.latestSeason, ...list].filter(Boolean))].sort((a, b) => Number(b) - Number(a));
    }
  }

  async function ensureData(targetSeason = "") {
    const key = !targetSeason || targetSeason === kbo.latestSeason ? "latest" : String(targetSeason);
    if (kbo.cache[key]) {
      if (kbo.data !== kbo.cache[key]) {
        kbo.data = kbo.cache[key];
        index(kbo.data);
      }
      return kbo.cache[key];
    }
    if (!kbo.loading[key]) {
      const arg = key === "latest" ? "" : key;
      kbo.loading[key] = kbo.ctx.loadStats(arg).then((d) => {
        if (!d || !d.hitters) throw new Error("기록 파일이 없습니다");
        kbo.cache[key] = d;
        if (key === "latest" && d.season) kbo.cache[String(d.season)] = d;
        kbo.data = d;
        index(d);
        return d;
      }).finally(() => { delete kbo.loading[key]; });
    }
    return kbo.loading[key];
  }

  function seasonControlHtml() {
    if (kbo.seasons.length > 1) {
      return `<select class="lab-season" aria-label="시즌">${kbo.seasons
        .map((y) => `<option value="${esc(y)}" ${y === kbo.season ? "selected" : ""}>${esc(y)} 시즌</option>`)
        .join("")}</select>`;
    }
    return `<span class="lab-season-label">${kbo.data ? `${esc(kbo.data.season)} 정규시즌` : ""}</span>`;
  }

  function teamOptionsHtml() {
    const teams = (typeof kbo.ctx.teams === "function" ? kbo.ctx.teams() : []) || [];
    const favs = kbo.ctx.favorites();
    return `<option value="">전체 구단</option>` + teams
      .map((t) => {
        const labelText = `${favs.has(t.id) ? "★ " : ""}${t.short || t.name}`;
        return `<option value="${esc(t.id)}" ${kbo.team === t.id ? "selected" : ""}>${esc(labelText)}</option>`;
      })
      .join("");
  }

  function eligible(group, p, cat) {
    const [col, , , isRate] = cat;
    if (num(stat(p, col)) === null) return false;
    if (group === "hitters" && !(num(stat(p, "PA")) > 0)) return false;
    if (group === "pitchers" && !(num(stat(p, "G")) > 0)) return false;
    if (kbo.pool === "qualified") return kbo.qualified[group].has(p.id);
    if (!isRate) return true;
    if (col === "SB%") return (num(stat(p, "SBA")) || 0) >= 5;
    const [minCol, min] = MIN_FOR_RATE[group];
    return (num(stat(p, minCol)) || 0) >= min;
  }

  // ---------------------------------------------------------------- 메인 화면
  function render() {
    const root = kbo.root;
    if (!root) return;
    const group = kbo.group;
    const catKey = kbo.cat[group];
    root.innerHTML = `
      <div class="lab-head">
        <div class="lab-seg" role="tablist">
          <button type="button" data-group="hitters" class="${group === "hitters" ? "active" : ""}">타자</button>
          <button type="button" data-group="pitchers" class="${group === "pitchers" ? "active" : ""}">투수</button>
        </div>
        <div class="lab-season-slot">${seasonControlHtml()}</div>
      </div>
      <div class="lab-search">
        <input type="search" class="lab-search-input" placeholder="KBO 선수 검색" value="${esc(kbo.query)}" autocomplete="off" />
        <div class="lab-suggest hidden"></div>
      </div>
      <div class="lab-cats">
        ${CATS[group].map(([key, l]) => `<button type="button" class="filter-chip ${key === catKey ? "active" : ""}" data-cat="${esc(key)}">${esc(l)}</button>`).join("")}
      </div>
      <div class="lab-opts">
        <button type="button" class="lab-pill ${kbo.pool === "qualified" ? "active" : ""}" data-pool="qualified">규정${group === "hitters" ? "타석" : "이닝"}</button>
        <button type="button" class="lab-pill ${kbo.pool === "all" ? "active" : ""}" data-pool="all">전체 선수</button>
        <button type="button" class="lab-pill ${kbo.favOnly ? "active" : ""}" data-fav="1"><svg class="ico" aria-hidden="true"><use href="#i-star"/></svg>응원팀만</button>
        <select class="lab-team-select ${kbo.team ? "active" : ""}" aria-label="구단별 필터">${teamOptionsHtml()}</select>
      </div>
      <div class="lab-table" aria-live="polite"><div class="lab-loading">KBO 기록을 불러오는 중…</div></div>
      <p class="lab-foot">${kbo.data
        ? `기록: KBO 공식 기록실 · ${esc(kbo.data.season)} 정규시즌 · ${esc(kbo.data.updated_kst || "")} 수집 · 선수를 누르면 상세 카드`
        : "기록: KBO 공식 기록실 (지금 수집 때 함께 받아 둠)"}</p>
    `;
    bindMain();
    renderTable();
  }

  async function renderTable() {
    const box = kbo.root.querySelector(".lab-table");
    const wantSeason = kbo.season;
    try {
      await ensureData(wantSeason);
    } catch (err) {
      box.innerHTML = `<div class="lab-empty">KBO 기록을 불러오지 못했습니다 (${esc(err.message)}). 지금 수집 후 다시 열어 주세요.</div>`;
      return;
    }
    if (wantSeason && kbo.season !== wantSeason) return;
    const seasonSlot = kbo.root.querySelector(".lab-season-slot");
    if (seasonSlot && (!seasonSlot.textContent.trim() || (kbo.seasons.length > 1 && !seasonSlot.querySelector("select")))) {
      seasonSlot.innerHTML = seasonControlHtml();
      bindSeasonSelect();
    }
    const foot = kbo.root.querySelector(".lab-foot");
    if (foot && kbo.data) {
      foot.textContent = `기록: KBO 공식 기록실 · ${kbo.data.season} 정규시즌 · ${kbo.data.updated_kst || ""} 수집 · 선수를 누르면 상세 카드`;
    }
    const group = kbo.group;
    const cat = CATS[group].find((c) => c[0] === kbo.cat[group]) || CATS[group][0];
    const [col, l, asc] = cat;
    const favs = kbo.ctx.favorites();
    let rows = kbo.players[group].filter((p) => eligible(group, p, cat));
    if (kbo.team) rows = rows.filter((p) => p.team === kbo.team);
    else if (kbo.favOnly) rows = rows.filter((p) => favs.has(p.team));
    rows.sort((a, b) => {
      const d = num(stat(a, col)) - num(stat(b, col));
      return asc ? d : -d;
    });
    if (!rows.length) {
      const scope = kbo.team ? `${teamName(kbo.team)} 선수 중 ` : kbo.favOnly ? "응원팀 선수 중 " : "";
      box.innerHTML = `<div class="lab-empty">${esc(scope)}해당 기록이 있는 선수가 없습니다.${kbo.pool === "qualified" ? " (전체 선수를 눌러 확인해 보세요)" : ""}</div>`;
      return;
    }
    let rank = 0, prev = null;
    const html = rows.slice(0, kbo.shown).map((p, i) => {
      const v = num(stat(p, col));
      if (v !== prev) { rank = i + 1; prev = v; }
      const ctxLine = CONTEXT[group].filter(([c]) => c !== col).slice(0, 3)
        .map(([c, cl]) => `${cl} ${fmt(c, stat(p, c))}`).join(" · ");
      return `
        <button type="button" class="lab-row ${favs.has(p.team) ? "is-fav" : ""}" data-pid="${p.id}" data-group="${group}">
          <span class="lab-rank">${rank}</span>
          <span class="lab-who">
            <span class="lab-name">${esc(p.name)}</span>
            <span class="lab-sub">${esc(teamName(p.team))} · ${esc(ctxLine)}</span>
          </span>
          <span class="lab-val"><b>${esc(fmt(col, stat(p, col)))}</b><small>${esc(l)}</small></span>
        </button>`;
    }).join("");
    const more = rows.length > kbo.shown ? `<button type="button" class="lab-more">더보기 (${rows.length - kbo.shown}명 더)</button>` : "";
    const teamTag = kbo.team ? ` · ${teamName(kbo.team)}` : kbo.favOnly ? " · 응원팀" : "";
    box.innerHTML = `<div class="lab-count">${esc(kbo.data.season)} 시즌${esc(teamTag)} · ${kbo.pool === "all" ? "전체" : "규정"} ${rows.length}명 · ${esc(l)} 순</div>${html}${more}`;
    box.querySelectorAll(".lab-row").forEach((b) => b.addEventListener("click", () => openCard(Number(b.dataset.pid), b.dataset.group)));
    box.querySelector(".lab-more")?.addEventListener("click", () => { kbo.shown += 50; renderTable(); });
  }

  function syncControls() {
    const root = kbo.root;
    root.querySelectorAll(".lab-cats .filter-chip").forEach((b) => b.classList.toggle("active", b.dataset.cat === kbo.cat[kbo.group]));
    root.querySelectorAll("[data-pool]").forEach((b) => b.classList.toggle("active", b.dataset.pool === kbo.pool));
    root.querySelector("[data-fav]")?.classList.toggle("active", kbo.favOnly);
    const sel = root.querySelector(".lab-team-select");
    if (sel) {
      sel.value = kbo.team;
      sel.classList.toggle("active", Boolean(kbo.team));
    }
  }

  function bindSeasonSelect() {
    const sel = kbo.root?.querySelector(".lab-season");
    if (!sel || sel.dataset.bound) return;
    sel.dataset.bound = "1";
    sel.addEventListener("change", () => {
      kbo.season = sel.value;
      kbo.shown = 30;
      const box = kbo.root.querySelector(".lab-table");
      if (box) box.innerHTML = `<div class="lab-loading">${esc(kbo.season)} 시즌 기록을 불러오는 중…</div>`;
      renderTable();
    });
  }

  function bindMain() {
    const root = kbo.root;
    bindSeasonSelect();
    root.querySelectorAll(".lab-seg button").forEach((b) => b.addEventListener("click", () => {
      kbo.group = b.dataset.group;
      kbo.shown = 30;
      render();
    }));
    root.querySelectorAll(".lab-cats .filter-chip").forEach((b) => b.addEventListener("click", () => {
      kbo.cat[kbo.group] = b.dataset.cat;
      const cat = CATS[kbo.group].find((c) => c[0] === b.dataset.cat);
      if (cat && cat[4] === "all") kbo.pool = "all"; // 세이브·홀드는 불펜 투수까지 봐야 함
      kbo.shown = 30;
      syncControls();
      renderTable();
    }));
    root.querySelectorAll("[data-pool]").forEach((b) => b.addEventListener("click", () => {
      kbo.pool = b.dataset.pool;
      kbo.shown = 30;
      syncControls();
      renderTable();
    }));
    root.querySelector("[data-fav]").addEventListener("click", () => {
      kbo.favOnly = !kbo.favOnly;
      if (kbo.favOnly) kbo.team = "";
      kbo.shown = 30;
      syncControls();
      renderTable();
    });
    root.querySelector(".lab-team-select")?.addEventListener("change", (e) => {
      kbo.team = e.target.value;
      if (kbo.team) kbo.favOnly = false;
      kbo.shown = 30;
      syncControls();
      renderTable();
    });
    const input = root.querySelector(".lab-search-input");
    let timer = 0;
    input.addEventListener("input", () => {
      kbo.query = input.value;
      clearTimeout(timer);
      timer = setTimeout(renderSuggest, 120);
    });
    input.addEventListener("blur", () => setTimeout(() => root.querySelector(".lab-suggest")?.classList.add("hidden"), 200));
    input.addEventListener("focus", () => { if (kbo.query) renderSuggest(); });
  }

  function renderSuggest() {
    const box = kbo.root.querySelector(".lab-suggest");
    const q = kbo.query.trim().replace(/\s+/g, "");
    if (!q || !kbo.data) { box.classList.add("hidden"); return; }
    const hits = [];
    for (const group of ["hitters", "pitchers"]) {
      for (const p of kbo.players[group]) {
        const played = group === "hitters" ? num(stat(p, "PA")) > 0 : num(stat(p, "G")) > 0;
        if (played && p.name.replace(/\s+/g, "").includes(q)) hits.push([p, group]);
      }
    }
    hits.sort((a, b) => (a[0].name.startsWith(q) ? 0 : 1) - (b[0].name.startsWith(q) ? 0 : 1));
    box.innerHTML = hits.length
      ? hits.slice(0, 12).map(([p, group]) => `<button type="button" class="lab-sg" data-pid="${p.id}" data-group="${group}">${esc(p.name)}<span>${esc(teamName(p.team))} · ${group === "hitters" ? "타자" : "투수"}</span></button>`).join("")
      : `<div class="lab-empty">검색 결과가 없습니다.</div>`;
    box.classList.remove("hidden");
    box.querySelectorAll(".lab-sg").forEach((b) => b.addEventListener("mousedown", (e) => {
      e.preventDefault();
      box.classList.add("hidden");
      openCard(Number(b.dataset.pid), b.dataset.group);
    }));
  }

  // ---------------------------------------------------------------- 선수 카드
  function ensureModal() {
    let modal = document.getElementById("kbo-lab-modal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.className = "modal-backdrop";
    modal.id = "kbo-lab-modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.innerHTML = `<div class="modal lab-modal"><div class="lab-card"></div>
      <div class="modal-actions"><button class="btn-secondary lab-close" type="button">닫기</button>
      <a class="btn-primary lab-ext" href="#" target="_blank" rel="noopener noreferrer">KBO 공식 기록 ↗</a></div></div>`;
    document.body.appendChild(modal);
    const close = () => { modal.classList.remove("open"); kbo.card = null; };
    modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
    modal.querySelector(".lab-close").addEventListener("click", close);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && modal.classList.contains("open")) close(); });
    return modal;
  }

  // 같은 부문 비교 대상 안에서의 순위·백분위 (값이 같으면 같은 순위)
  function rankAmong(group, col, asc, p, pool) {
    const v = num(stat(p, col));
    if (v === null) return null;
    const vals = pool.map((x) => num(stat(x, col))).filter((x) => x !== null);
    if (!vals.length) return null;
    const better = vals.filter((x) => (asc ? x < v : x > v)).length;
    const worse = vals.filter((x) => (asc ? x > v : x < v)).length;
    return { rank: better + 1, total: vals.length, pct: Math.round((worse / Math.max(1, vals.length - 1)) * 100) };
  }

  function openCard(pid, group) {
    const p = kbo.byId[group].get(pid);
    if (!p) return;
    kbo.card = { pid, group };
    const modal = ensureModal();
    modal.querySelector(".lab-ext").href = OFFICIAL[group] + encodeURIComponent(pid);
    renderCard();
    modal.classList.add("open");
  }

  function renderCard() {
    const { pid, group } = kbo.card;
    const p = kbo.byId[group].get(pid);
    const el = document.getElementById("kbo-lab-modal").querySelector(".lab-card");
    const other = group === "hitters" ? "pitchers" : "hitters";
    const op = kbo.byId[other].get(pid);
    const twoWay = op && (other === "hitters" ? num(stat(op, "PA")) > 0 : num(stat(op, "G")) > 0);
    const qualified = kbo.qualified[group].has(pid);
    const qPool = kbo.players[group].filter((x) => kbo.qualified[group].has(x.id));
    const [minCol, min] = MIN_FOR_PCT[group];
    const pctPool = kbo.players[group].filter((x) => (num(stat(x, minCol)) || 0) >= min);
    const enough = (num(stat(p, minCol)) || 0) >= min;

    const tileCols = group === "hitters"
      ? TILES.hitters
      : (num(stat(p, "GS")) || 0) * 2 >= (num(stat(p, "G")) || 0) ? TILES.starter : TILES.reliever;
    const tiles = tileCols.map((col) => {
      const cat = CATS[group].find((c) => c[0] === col);
      // 순위는 규정 충족 선수끼리만, 누적 기록이 0이면 표시하지 않음(모두 0이면 '1위'가 되므로)
      const r = qualified && cat && (cat[3] || num(stat(p, col)) > 0) ? rankAmong(group, col, cat[2], p, qPool) : null;
      return `<div class="lab-tile"><small>${esc(label(group, col))}</small><b>${esc(fmt(col, stat(p, col)))}</b>${r ? `<small>규정 ${r.rank}위</small>` : ""}</div>`;
    }).join("");

    const bars = enough
      ? BARS[group].map(([col, asc]) => {
          const r = rankAmong(group, col, asc, p, pctPool);
          if (!r) return "";
          const hue = Math.round(220 - (220 * r.pct) / 100); // 파랑(하위) → 빨강(상위)
          const help = BAR_HELP[group]?.[col] || "";
          return `<div class="lab-bar-wrap"><button type="button" class="lab-bar lab-bar-btn" aria-expanded="false"><span class="lab-bar-l"><span>${esc(label(group, col))}</span><span class="lab-bar-sub">${esc(fmt(col, stat(p, col)))}</span></span>
            <span class="lab-bar-t"><i style="width:${Math.max(3, r.pct)}%;background:hsl(${hue} 72% 52%)"></i></span><b>${r.pct}</b></button>${help ? `<div class="lab-bar-help hidden">${esc(help)}</div>` : ""}</div>`;
        }).join("")
      : `<div class="lab-empty">${group === "hitters" ? "100타석" : "30이닝"} 이상인 선수만 백분위를 계산합니다.</div>`;

    const sections = Object.entries(SECTIONS[group]).map(([title, cols]) => {
      const cells = cols.filter((c) => c in p.s).map((c) => `<div class="lab-kv"><span>${esc(label(group, c))}</span><b>${esc(fmt(c, stat(p, c)))}</b></div>`).join("");
      return cells ? `<p class="lab-h">${esc(title)}</p><div class="lab-grid">${cells}</div>` : "";
    }).join("");

    el.innerHTML = `
      <div class="lab-card-head">
        <div>
          <h3>${esc(p.name)}</h3>
          <p class="lab-bio">${esc([teamName(p.team), group === "hitters" ? "타자" : "투수", `${kbo.data.season} 정규시즌`, qualified ? `규정${group === "hitters" ? "타석" : "이닝"} 충족` : ""].filter(Boolean).join(" · "))}</p>
        </div>
        ${twoWay ? `<div class="lab-seg small"><button type="button" data-cg="hitters" class="${group === "hitters" ? "active" : ""}">타자</button><button type="button" data-cg="pitchers" class="${group === "pitchers" ? "active" : ""}">투수</button></div>` : ""}
      </div>
      <div class="lab-tiles">${tiles}</div>
      <div class="lab-h-row"><p class="lab-h">리그 백분위</p><span class="lab-h-tip">${group === "hitters" ? "100타석" : "30이닝"} 이상 ${pctPool.length}명 중 · 누르면 설명</span></div>
      ${bars}
      ${sections}
      <p class="lab-note">KBO 공식 기록실 기준. 구종·구속 같은 투구 추적 기록은 KBO가 공개하지 않아 제공하지 않습니다.</p>
    `;
    el.querySelectorAll(".lab-bar-btn").forEach((btn) => btn.addEventListener("click", () => {
      const help = btn.nextElementSibling;
      if (!help || !help.classList.contains("lab-bar-help")) return;
      const open = !help.classList.contains("hidden");
      help.classList.toggle("hidden", open);
      btn.setAttribute("aria-expanded", String(!open));
    }));
    el.querySelectorAll("[data-cg]").forEach((b) => b.addEventListener("click", () => {
      kbo.card.group = b.dataset.cg;
      document.getElementById("kbo-lab-modal").querySelector(".lab-ext").href = OFFICIAL[kbo.card.group] + encodeURIComponent(pid);
      renderCard();
    }));
    el.scrollTop = 0;
  }

  window.KboLab = {
    /** root: 그릴 요소, ctx: { escapeHtml, teamShort(teamId), favorites(), loadStats() } */
    mount(root, ctx) {
      kbo.ctx = ctx;
      kbo.root = root;
      if (!document.getElementById("lab-style")) {
        const link = document.createElement("link");
        link.id = "lab-style";
        link.rel = "stylesheet";
        link.href = "./lab.css?v=4";
        document.head.appendChild(link);
      }
      render();
    },
    render,
  };
})();
