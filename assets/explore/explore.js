/* 你有多懂租？每個畫面的資料由 Python 給（rentwise/explore_page.py），這裡只負責畫，按了就送回去。
   報告存在這個分頁，套用條件去找房之後按上一頁還看得到。 */
const n = (x) => Math.round(x).toLocaleString("en-US");
const safe = (x) => String(x).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const MARKS = ["可以改", "盡量保留", "不能改"], KEPT = "explore-report", LEFT = "explore-left";
const bar = (text, at) => `<div class="bar"><span>${text}</span><i style="--at:${at}%"></i></div>`;
const load = (who) => { try { const x = JSON.parse(sessionStorage.getItem(KEPT)); return x?.who === who ? x : null; } catch { return null; } };
const keep = (x) => { try { sessionStorage.setItem(KEPT, JSON.stringify(x)); } catch { /* 存不進去就不能回來看，不影響使用 */ } };

export default function ({ data, setTriggerValue, parentElement }) {
  const root = parentElement.querySelector(".explore");
  if (!data || !root) return;
  const my = (parentElement.game ??= { turn: null });
  my.send = (what, value = null) => setTriggerValue("act", { turn: data.turn, do: what, value });
  if (my.turn === data.turn && root.childElementCount) return;                    // 同一個畫面不重畫，才不會蓋掉正在拉的拉桿
  const first = my.turn === null;
  my.turn = data.turn;
  const old = data.stage === "start" ? load(data.who) : null;
  let back = false;
  try { back = !!old && sessionStorage.getItem(LEFT) === "1"; sessionStorage.removeItem(LEFT); } catch { /* 同上 */ }
  if (back) report(root, old, my); else SCREENS[data.stage]?.(root, data, my, old);
  keys(root, my);
  if (first) return;
  document.querySelector('[data-testid="stMain"]')?.scrollTo(0, 0);
  root.focus({ preventScroll: true });
}

/* 按過就鎖住，等下一個畫面，免得連按 */
function on(root, sel, act, lock = true) {
  root.querySelectorAll(sel).forEach((b, i) => b.addEventListener("click", () => { if (lock) root.querySelectorAll("button").forEach((x) => (x.disabled = true)); act(i, b); }));
}
const arrow = (name, label, line) => `<button type="button" class="x-arrow ${name}" aria-label="${label}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${line}"/></svg></button>`;
const shot = (d) => `<div class="shot"><div class="x-frame"><img class="big" src="${safe(d.photos[0])}" alt="房間照片">${d.photos.length > 1 ? arrow("x-prev", "上一張照片", "M15 5l-7 7 7 7") + arrow("x-next", "下一張照片", "M9 5l7 7-7 7") : ""}</div><div class="thumbs">${d.small.map((p, i) => `<button type="button" aria-label="第 ${i + 1} 張照片"${i ? "" : ' aria-current="true"'}><img src="${safe(p)}" alt=""></button>`).join("")}</div></div>`;
function photos(root, d) {
  const all = root.querySelectorAll(".thumbs button");
  all.forEach((b, i) => b.addEventListener("click", () => { root.querySelector(".big").src = d.photos[i]; all.forEach((x) => x.toggleAttribute("aria-current", x === b)); b.setAttribute("aria-current", "true"); }));
  root.querySelector(".x-prev")?.addEventListener("click", () => step(root, -1));
  root.querySelector(".x-next")?.addEventListener("click", () => step(root, 1));
  d.next.forEach((p) => (new Image().src = p));
}
/* 前後一張，到底就繞回來 */
function step(root, by) {
  const all = [...root.querySelectorAll(".thumbs button")], now = all.findIndex((b) => b.hasAttribute("aria-current"));
  all[(now + by + all.length) % all.length]?.click();
}
/* 鍵盤左右鍵換照片。游標在拉桿或輸入框時不搶，那裡的左右鍵是調數字 */
function keys(root, my) {
  my.keys?.abort();
  my.keys = new AbortController();
  document.addEventListener("keydown", (e) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || e.target.closest?.("input, textarea, select, [contenteditable]") || !root.isConnected || !root.querySelector(".thumbs")) return;
    e.preventDefault();
    step(root, by);
  }, { signal: my.keys.signal });
}
const progress = (d, part) => bar(`租金直覺挑戰　${d.at + 1} / ${d.of}`, 10 + ((d.at + part / 3) / d.of) * 48);
const three = (names) => `<div class="three">${names.map((x) => `<button type="button" class="btn">${x}</button>`).join("")}</div>`;
const about = (d) => `<dl class="about">${d.facts.map(([a, b]) => `<div><dt>${a}</dt><dd>${safe(b)}</dd></div>`).join("")}</dl>`;

const SCREENS = {
  start(root, d, my, old) {
    root.innerHTML = `<div class="open"><div><h1>你有多懂租？</h1><p>猜猜雙北的真實租金，發現自己真正重視的租屋條件。</p><p class="soft x-small">看 6 間房，再做 6 題二選一，大約 5 分鐘。</p>
      <div class="x-row"><button type="button" class="btn main x-go"${d.enough ? "" : " disabled"}>開始挑戰</button>${old ? '<button type="button" class="link x-old">看上次的報告</button>' : ""}</div></div>
      <div class="tease">${d.photo ? `<img src="${safe(d.photo)}" alt="雙北的一間獨立套房">` : ""}<b>一個月多少錢？</b></div></div>`;
    on(root, ".x-go", () => my.send("go"));
    on(root, ".x-old", () => report(root, old, my), false);
  },

  needs(root, d, my) {
    const now = { ...d.needs, says: [...d.needs.says], districts: [...d.needs.districts] };
    const chips = (list) => (list.length ? `<div class="x-chips">${list.map((x) => `<button type="button" class="chip area" data-k="${safe(x)}" aria-pressed="${now.districts.includes(x)}">${safe(x)}</button>`).join("")}</div>` : "");
    root.innerHTML = `${bar("基本需求", 4)}<div class="form"><h1>你想找什麼樣的房子？</h1>
      <fieldset><legend>房型</legend><div class="x-chips">${Object.keys(d.usual).reverse().map((x) => `<button type="button" class="chip kind" data-k="${x}" aria-pressed="${x === now.kind}">${x}</button>`).join("")}</div></fieldset>
      <fieldset><legend>每月租金預算</legend><p class="money"><span class="budget"></span><small> 元以下</small></p><input type="range" step="${d.step}" aria-label="每月租金預算"></fieldset>
      <fieldset><legend>你覺得最重要的兩件事<small>先憑感覺選</small></legend><div class="x-chips">${Object.entries(d.names).map(([k, x]) => `<button type="button" class="chip say" data-k="${k}">${x}</button>`).join("")}</div></fieldset>
      <fieldset><legend>地點<small>可以選好幾個，不選就是全雙北</small></legend>${d.cities.map(chips).join("")}</fieldset>
      <div class="x-row"><button type="button" class="btn main x-go">下一步</button></div></div>`;
    const range = root.querySelector("input"), say = () => { now.budget = +range.value; root.querySelector(".budget").textContent = n(now.budget); };
    const size = () => { [range.min, range.max] = d.range[now.kind]; range.value = now.budget; say(); };
    const full = () => { root.querySelectorAll(".say").forEach((b) => { const x = now.says.includes(b.dataset.k); b.setAttribute("aria-pressed", x); b.disabled = !x && now.says.length === 2; }); root.querySelector(".x-go").disabled = now.says.length !== 2; };
    const flip = (list, k) => (list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);
    range.addEventListener("input", say);
    on(root, ".kind", (_, b) => { now.kind = b.dataset.k; now.budget = d.usual[now.kind]; root.querySelectorAll(".kind").forEach((x) => x.setAttribute("aria-pressed", x === b)); size(); }, false);
    on(root, ".area", (_, b) => { now.districts = flip(now.districts, b.dataset.k); b.setAttribute("aria-pressed", now.districts.includes(b.dataset.k)); }, false);
    on(root, ".say", (_, b) => { now.says = flip(now.says, b.dataset.k); full(); }, false);
    on(root, ".x-go", () => my.send("go", now));
    size(); full();
  },

  consent(root, d, my) {
    root.innerHTML = `${bar("表情研究", 8)}<div class="form words"><h1>要一起參加表情研究嗎？</h1><p>我們想了解，看房時的自然反應與最後的租屋選擇有什麼關係。照平常的方式看房就好，不需要刻意做出任何表情。</p>
      <p>鏡頭只在看房時打開，由這台電腦讀出每種表情的比例。影像不會存下來，也不會上傳。隨時可以關掉。</p><p>不參加也能玩完整的挑戰，報告內容一樣。你的表情不會影響這份報告。</p>
      <div class="x-row"><button type="button" class="btn yes">參加，打開鏡頭</button><button type="button" class="btn no">不用，直接開始</button></div></div>`;
    on(root, ".yes", () => my.send("go", true));
    on(root, ".no", () => my.send("go", false));
  },

  look(root, d, my) {
    root.innerHTML = `${progress(d, 0)}<div class="play">${shot(d)}<div class="side"><h1>你喜歡這樣的空間嗎？</h1><p class="soft">先只看照片。</p>${three(["喜歡", "普通", "不喜歡"])}<button type="button" class="link x-small swap">照片看不出房間，換一間</button></div></div>`;
    photos(root, d);
    on(root, ".three .btn", (i) => my.send("go", 2 - i));
    on(root, ".swap", () => my.send("swap"));
  },

  guess(root, d, my) {
    const [low, high] = d.range;
    root.innerHTML = `${progress(d, 1)}<div class="play guessing">${shot(d)}<div class="side guess">${about(d)}<h2>你猜房東開價多少？</h2><p class="money none" aria-live="polite">拉動拉桿來猜</p>
      <input type="range" min="${low}" max="${high}" step="${d.step}" value="${(low + high) / 2}" aria-label="猜每月租金"><p class="x-ends"><span>${n(low)}</span><span>${n(high)} 元</span></p><button type="button" class="btn main x-go" disabled>揭曉租金</button></div></div>`;
    photos(root, d);
    const range = root.querySelector("input"), said = root.querySelector(".money"), go = root.querySelector(".x-go");
    const move = () => { said.className = "money"; said.innerHTML = `${n(range.value)}<small> 元</small>`; go.disabled = false; };
    range.addEventListener("input", move);
    range.addEventListener("pointerup", move);
    on(root, ".x-go", () => my.send("go", +range.value));
  },

  reveal(root, d, my) {
    const g = d.guess, lo = Math.min(g, d.rent, d.low) * .92, hi = Math.max(g, d.rent, d.high) * 1.08, x = (v) => `${(((v - lo) / (hi - lo)) * 100).toFixed(1)}%`, off = Math.round((d.rent / d.fair - 1) * 100);
    const title = d.close ? "猜得很準！" : `你${g < d.rent ? "低估" : "高估"}了 ${n(Math.abs(g - d.rent))} 元`;
    const say = d.rent > d.high ? `房東開價比預估租金高 ${off}%，高於行情。` : d.rent < d.low ? `房東開價比預估租金低 ${-off}%，低於行情。` : "房東開價在行情範圍內。";
    root.innerHTML = `${progress(d, 2)}<div class="play guessing">${shot(d)}<div class="side"><h1>${title}</h1><div class="scale" aria-hidden="true"><i class="band" style="left:${x(d.low)};width:${(((d.high - d.low) / (hi - lo)) * 100).toFixed(1)}%"></i><span class="you" style="--x:${x(g)}">你猜的</span><u style="--x:${x(g)}"></u><u class="r" style="--x:${x(d.rent)};--from:${x(g)}"></u><span class="real" style="--x:${x(d.rent)}">房東開價</span></div>
      <table class="answer"><tr><th>你猜的</th><td>${n(g)} 元</td></tr><tr class="real"><th>房東開價</th><td>${n(d.rent)} 元</td></tr><tr><th>預估租金</th><td>${n(d.fair)} 元</td></tr></table>
      <p>${say}<span class="soft x-small">淺藍色那一段是行情範圍。</span>${d.aid ? ' <span class="x-aid">可租補</span>' : ""}</p><h2 class="then">知道價格後，你還會考慮嗎？</h2>${three(["不考慮", "再想想", "會"])}</div></div>`;
    photos(root, d);
    on(root, ".three .btn", (i) => my.send("go", i));
  },

  duel(root, d, my) {
    const top = {};
    d.cards.forEach((c) => c.trade.forEach((t) => (top[t.key] = Math.max(top[t.key] || 0, t.value))));
    const art = { rent: (v, m) => `<span class="coins">${"<i></i>".repeat(Math.max(1, Math.round((v / m) * 14)))}</span>`, ping: (v, m) => `<span class="room" style="--s:${Math.sqrt(v / m)}"></span>`, walk: (v, m) => `<span class="walk" style="--w:${(v / m) * 100}"></span>`, lift: (v) => `<span class="has${v ? "" : " no"}"></span>` };
    const lift = d.cards[0].trade.some((t) => t.key === "lift");
    const [title, more] = d.over ? ["如果會超出預算呢？", `你的預算是 ${n(d.budget)} 元，這次有一間超過。`] : [d.again ? "換兩間，再選一次" : "如果只能選一間？", "兩間都在你的預算內，其他條件差不多。"];
    root.innerHTML = `${bar(`租屋取捨挑戰　${d.at + 1} / ${d.of}`, 60 + d.at * 5)}<h1>${title}</h1><p class="soft">${more}</p><div class="duel">${d.cards.map((c) => `<button type="button" class="home2">${lift ? `<span class="floor">${c.floor}</span>` : ""}<span class="trade">${c.trade.map((t) => `<span><span class="draw">${art[t.key](t.value, top[t.key])}</span><small>${t.label}</small><b class="${t.better ? "" : "meh"}">${t.text}</b></span>`).join("")}</span><span class="rest">${safe(c.rest)}${lift ? "" : `，${c.floor}`}</span></button>`).join("")}</div><button type="button" class="link none">兩間都不喜歡</button>`;
    on(root, ".home2", (i) => my.send("go", i));
    on(root, ".none", () => my.send("go", null));
  },

  recall(root, d, my) {
    root.innerHTML = `${bar(`回顧反應時刻　${d.at + 1} / ${d.of}`, 92 + d.at * 3)}<h1>還記得當時你在想什麼嗎？</h1><p class="soft">剛才揭曉這間的租金時。</p><div class="recall"><img src="${safe(d.photo)}" alt="剛才看過的房間"><div><table class="answer"><tr><th>你猜的</th><td>${n(d.guess)} 元</td></tr><tr class="real"><th>房東開價</th><td>${n(d.rent)} 元</td></tr></table>
      <div class="opts">${d.feels.map((x) => `<button type="button" class="chip">${x}</button>`).join("")}</div><button type="button" class="link skip">跳過</button></div></div>`;
    on(root, ".opts .chip", (i) => my.send("go", d.feels[i]));
    on(root, ".skip", () => my.send("go", null));
  },

  report: (root, d, my) => report(root, d, my),
};

/* 條件變成找房的網址。順序和 relax.conditions 一樣，pick 才對得上每一項有多重要 */
export function link(rows, sort) {
  const used = rows.filter((r) => r.mark > 0), out = new URLSearchParams();
  used.forEach((r) => Object.entries(r.params).forEach(([k, all]) => all.forEach((v) => out.append(k, v))));
  out.set("sort", sort);
  if (used.length) out.set("pick", used.map((r) => r.mark).join(""));
  return `?${out}`;
}

function report(root, d, my) {
  const all = d.homes.flatMap((h) => [h.rent, h.guess]), lo = Math.min(...all) * .9, hi = Math.max(...all) * 1.05, x = (v) => `${(((v - lo) / (hi - lo)) * 100).toFixed(1)}%`;
  d.confirmed ??= {};
  keep(d);
  const verdict = (h) => (h.close ? "猜得很準" : `${h.guess < h.rent ? "低估" : "高估"} ${n(Math.abs(h.guess - h.rent))} 元`);
  root.innerHTML = `<div class="report"><p class="soft">你的租屋分析報告</p><h1>${d.title}</h1><p class="x-lead">${d.why}</p>
    ${d.maybe.length ? `<section class="maybe"><h2>這樣說，符合你嗎？</h2><p class="soft">只有幾題，剛好選到同一邊也有可能。你說符合，才會放進找房條件。</p>${d.maybe.map((m, i) => `<div><p>${m.text}</p><div class="seg two" role="group">${["符合", "不符合"].map((t, j) => `<button type="button" data-i="${i}" data-yes="${j ? "" : 1}">${t}</button>`).join("")}</div></div>`).join("")}</section>` : ""}
    <section><h2>${d.gut.title}</h2><p>${d.gut.say}</p><div class="six">${d.homes.map((h) => `<div><img src="${safe(h.photo)}" alt=""><span class="where">${safe(h.where)}<br>${h.ping}</span><span class="line"><i style="--a:${x(Math.min(h.guess, h.rent))};--b:${x(Math.max(h.guess, h.rent))}"></i><u style="--x:${x(h.guess)}"></u><u class="r" style="--x:${x(h.rent)}"></u></span><b>${verdict(h)}</b></div>`).join("")}</div>
      <p class="x-key"><span><u></u>你猜的</span><span><u class="r"></u>房東開價</span></p>${d.gut.minds ? `<p class="minds">${d.gut.minds}</p>` : ""}</section>
    <section><h2>你說的，和你選的</h2><p class="soft">${d.asked ? `預算內一共比了 ${d.asked} 題，每題只比兩件事。` : "這次沒有比出來。"}</p><div class="vs">${d.chosen.map((c) => `<div><span class="soft">${c.said ? "你說重要" : ""}</span><b>${c.name}</b><span><span class="x-dots" aria-hidden="true">${'<i class="on"></i>'.repeat(c.won)}${"<i></i>".repeat(c.lost)}</span>${c.text}</span></div>`).join("")}</div></section>
    <section><h2>接下來可以這樣找</h2><ol class="x-steps"><li>${d.first}</li><li class="second"></li><li>${d.last}</li></ol></section>
    <section><h2>帶著這些條件去找房</h2><p>都可以改，數字到了找房頁還能再調。選「可以改」的先不篩。</p><div class="marks">${d.rows.map((r, i) => `<div><span>${r.name}</span><p><b>${safe(r.value)}</b><small>${r.why}</small></p><div class="seg" role="group" aria-label="${r.name}">${[2, 1, 0].map((m) => `<button type="button" data-i="${i}" data-m="${m}">${MARKS[m]}</button>`).join("")}</div></div>`).join("")}</div></section>
    <section><h2>這份分析符合你的想法嗎？</h2><div class="fits" role="group">${d.fits.map((t, i) => `<button type="button" class="chip" data-v="${5 - i}">${t}</button>`).join("")}</div><p class="soft thanks" aria-live="polite"></p></section>
    <div class="x-row"><a class="btn main apply">套用偏好，查看適合我的房子</a><button type="button" class="link x-again">再玩一次</button></div></div>`;
  const $ = (s) => root.querySelector(s), press = (b, yes) => b.setAttribute("aria-pressed", yes);
  const show = () => {
    root.querySelectorAll(".marks button").forEach((b) => press(b, d.rows[b.dataset.i].mark === +b.dataset.m));
    root.querySelectorAll(".maybe button").forEach((b) => press(b, d.confirmed[d.maybe[b.dataset.i].key] === !!b.dataset.yes));
    root.querySelectorAll(".fits button").forEach((b) => press(b, d.fit === +b.dataset.v));
    const kept = d.rows.filter((r) => r.mark && !["rent", "kind"].includes(r.key)).map((r) => (r.value === "要有" ? `有${r.name}` : r.key === "walk" ? `走到捷運 ${r.value}` : r.value));
    $(".second").textContent = kept.length ? `先找${/^\d/.test(kept[0]) ? " " : ""}${kept.join("，")}的房子。` : "其他條件先不限制，看過幾間再收緊。";
    $(".thanks").textContent = !d.fit ? "" : d.fit > 3 ? "謝謝，已經記下來。" : "謝謝。上面的條件可以改成你覺得對的，再去找房。";
    $(".apply").href = link(d.rows, d.sort);
    keep(d);
  };
  const tell = (applied = false) => my.send("note", { fits: d.fit ?? null, confirmed: d.confirmed, marks: Object.fromEntries(d.rows.map((r) => [r.key, r.mark])), applied });
  on(root, ".marks button", (_, b) => { d.rows[b.dataset.i].mark = +b.dataset.m; show(); tell(); }, false);
  on(root, ".maybe button", (_, b) => {
    const m = d.maybe[b.dataset.i], row = d.rows.find((r) => r.key === m.key), yes = !!b.dataset.yes;
    d.confirmed[m.key] = yes;
    if (row && row.key !== "rent") row.mark = yes === (m.lean === "often") ? 1 : 0;          // 租金上限是自己填的，只有本人能改
    show(); tell();
  }, false);
  on(root, ".fits button", (_, b) => { d.fit = +b.dataset.v; show(); tell(); }, false);
  on(root, ".x-again", () => { if (my.turn !== d.turn) { location.assign("?page=explore"); return; } my.send("again"); });
  $(".apply").addEventListener("click", (e) => {
    try { sessionStorage.setItem(LEFT, "1"); } catch { /* 同上 */ }
    if (my.told) return;
    e.preventDefault(); my.told = true; tell(true);
    setTimeout(() => location.assign($(".apply").href), 250);            // 先讓紀錄送出去再換頁
  });
  show();
}
