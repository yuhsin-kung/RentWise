/* 你有多懂租？每個畫面的資料由 Python 給（rentwise/explore_page.py），這裡只負責畫，按了就送回去。
   報告存在這個分頁，套用條件去找房之後按上一頁還看得到。 */
const n = (x) => Math.round(x).toLocaleString("en-US");
const safe = (x) => String(x).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const MARKS = ["暫不限", "優先保留", "必要"], KEPT = "explore-report-2", LEFT = "explore-left";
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
    root.innerHTML = `<div class="open"><div><h1>你有多懂租？</h1><p>猜猜雙北房源的刊登開價，再比較租金、交通和空間。完成後，把你選的條件帶回搜尋。</p><p class="soft x-small">猜 6 間房的刊登開價，再做 6 題二選一，約 5 分鐘。</p>
      <div class="x-row"><button type="button" class="btn main x-go"${d.enough ? "" : " disabled"}>開始挑戰</button>${d.enough ? "" : "<span>目前找不到足夠的房源出題，請稍後再試，或直接搜尋房源。</span>"}${old ? '<button type="button" class="link x-old">看上次的報告</button>' : ""}</div></div>
      <div class="tease">${d.photo ? `<img src="${safe(d.photo)}" alt="雙北的一間獨立套房">` : ""}<b>一個月多少錢？</b></div></div>`;
    on(root, ".x-go", () => my.send("go"));
    on(root, ".x-old", () => report(root, old, my), false);
  },

  needs(root, d, my) {
    const now = { ...d.needs, says: [...d.needs.says], districts: [...d.needs.districts] };
    const chips = (list) => (list.length ? `<div class="x-chips">${list.map((x) => `<button type="button" class="chip area" data-k="${safe(x)}" aria-pressed="${now.districts.includes(x)}">${safe(x)}</button>`).join("")}</div>` : "");
    root.innerHTML = `${bar("基本需求", 4)}<div class="form"><h1>確認這次想找的房子</h1>
      <fieldset><legend>房型</legend><div class="x-chips">${Object.keys(d.usual).reverse().map((x) => `<button type="button" class="chip kind" data-k="${x}" aria-pressed="${x === now.kind}">${x}</button>`).join("")}</div></fieldset>
      <fieldset><legend>月租上限<small>只計算房租。猜價題可能出現超出上限的房源，完成後仍依你的上限搜尋</small></legend><p class="money"><span class="budget"></span><small> 元以下</small></p><input type="range" step="${d.step}" aria-label="月租上限"></fieldset>
      <fieldset><legend>請選 2 項最重視的條件<small class="picked"></small></legend><div class="x-chips">${Object.entries(d.names).map(([k, x]) => `<button type="button" class="chip say" data-k="${k}">${x}</button>`).join("")}</div></fieldset>
      <fieldset><legend>想住的地區（可複選）<small>未選擇時，從台北市和新北市出題；房源不足時，也會加入其他地區</small></legend>${d.cities.map(chips).join("")}</fieldset>
      <div class="x-row"><button type="button" class="btn main x-go">下一步</button></div></div>`;
    const range = root.querySelector("input"), say = () => { now.budget = +range.value; root.querySelector(".budget").textContent = n(now.budget); };
    const size = () => { [range.min, range.max] = d.range[now.kind]; range.value = now.budget; say(); };
    const full = () => { root.querySelectorAll(".say").forEach((b) => { const x = now.says.includes(b.dataset.k); b.setAttribute("aria-pressed", x); b.disabled = !x && now.says.length === 2; }); root.querySelector(".x-go").disabled = now.says.length !== 2; root.querySelector(".picked").textContent = `已選 ${now.says.length}／2`; };
    const flip = (list, k) => (list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);
    range.addEventListener("input", say);
    on(root, ".kind", (_, b) => { now.kind = b.dataset.k; now.budget = d.usual[now.kind]; root.querySelectorAll(".kind").forEach((x) => x.setAttribute("aria-pressed", x === b)); size(); }, false);
    on(root, ".area", (_, b) => { now.districts = flip(now.districts, b.dataset.k); b.setAttribute("aria-pressed", now.districts.includes(b.dataset.k)); }, false);
    on(root, ".say", (_, b) => { now.says = flip(now.says, b.dataset.k); full(); }, false);
    on(root, ".x-go", () => my.send("go", now));
    size(); full();
  },

  consent(root, d, my) {
    root.innerHTML = `${bar("表情研究", 8)}<div class="form words"><h1>願意讓我們研究，看房時的表情能不能改善推薦嗎？</h1>
      <p>開啟鏡頭後，系統會比較你看照片、猜租金和看到開價時的表情變化。</p>
      <h2>這些資料會用在哪裡？</h2><ul><li><b>回顧反應：</b>從看過的房源挑出兩間，請你回想當時的想法。</li><li><b>研究推薦：</b>資料足夠時，會在之後的推薦評分中，比較加入表情資訊前後的效果。</li></ul>
      <p>你的租屋偏好報告和一般找房條件都不使用表情分數。表情不一定代表心情，照平常的方式看房就好。</p>
      <p>影像由這台研究電腦處理，不保存照片或影片，只保存各階段的表情統計。你可以隨時關閉鏡頭，不參加也能完成整個挑戰。</p>
      <div class="x-row"><button type="button" class="btn no">不開鏡頭，繼續挑戰</button><button type="button" class="btn yes">同意表情研究並開啟鏡頭</button></div></div>`;
    on(root, ".yes", () => my.send("go", true));
    on(root, ".no", () => my.send("go", false));
  },

  look(root, d, my) {
    root.innerHTML = `${progress(d, 0)}<div class="play">${shot(d)}<div class="side"><h1>只看照片，你喜歡這個空間嗎？</h1><p class="soft">租金和其他條件稍後再看。</p>${three(["喜歡", "普通", "不喜歡"])}<button type="button" class="link x-small swap">看不清室內？換一間房</button></div></div>`;
    photos(root, d);
    on(root, ".three .btn", (i) => my.send("go", 2 - i));
    on(root, ".swap", () => my.send("swap"));
  },

  guess(root, d, my) {
    const [low, high] = d.range;
    root.innerHTML = `${progress(d, 1)}<div class="play guessing">${shot(d)}<div class="side guess">${about(d)}<h2>你猜這間房每月開價多少？</h2><p class="money none" aria-live="polite">移動滑桿選擇月租金額</p>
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
    const title = g === d.rent ? "正好猜中開價！" : d.close ? "你的猜價很接近開價" : `開價比你猜的${g < d.rent ? "高" : "低"} ${n(Math.abs(g - d.rent))} 元`;
    const say = d.rent > d.high ? `開價比預估租金高 ${off}%，也高於預估範圍。` : d.rent < d.low ? `開價比預估租金低 ${-off}%，也低於預估範圍。` : "開價在預估範圍內。";
    root.innerHTML = `${progress(d, 2)}<div class="play guessing">${shot(d)}<div class="side"><h1>${title}</h1><div class="scale" aria-hidden="true"><i class="band" style="left:${x(d.low)};width:${(((d.high - d.low) / (hi - lo)) * 100).toFixed(1)}%"></i><span class="you" style="--x:${x(g)}">你的猜價</span><u style="--x:${x(g)}"></u><u class="r" style="--x:${x(d.rent)};--from:${x(g)}"></u><span class="real" style="--x:${x(d.rent)}">刊登開價</span></div>
      <table class="answer"><tr><th>你的猜價</th><td>${n(g)} 元</td></tr><tr class="real"><th>刊登開價</th><td>${n(d.rent)} 元</td></tr><tr><th>預估租金</th><td>${n(d.fair)} 元</td></tr></table>
      <p>${say}<span class="soft x-small">淺藍色是預估範圍，${n(d.low)}～${n(d.high)} 元。</span>${d.aid ? ' <span class="x-aid">可租補</span>' : ""}</p><h2 class="then">看完條件和價格，你會考慮租這間嗎？</h2>${three(["不考慮", "還不確定", "會考慮"])}</div></div>`;
    photos(root, d);
    on(root, ".three .btn", (i) => my.send("go", i));
  },

  duel(root, d, my) {
    const top = {};
    d.cards.forEach((c) => c.trade.forEach((t) => (top[t.key] = Math.max(top[t.key] || 0, t.value))));
    const art = { rent: (v, m) => `<span class="coins">${"<i></i>".repeat(Math.max(1, Math.round((v / m) * 14)))}</span>`, ping: (v, m) => `<span class="room" style="--s:${Math.sqrt(v / m)}"></span>`, walk: (v, m) => `<span class="walk" style="--w:${(v / m) * 100}"></span>`, lift: (v) => `<span class="has${v ? "" : " no"}"></span>` };
    const lift = d.cards[0].trade.some((t) => t.key === "lift");
    const [title, more] = d.over ? ["如果會超出月租上限呢？", `你的月租上限是 ${n(d.budget)} 元，這次有一間超過。這題想了解你的預算彈性，不列入偏好比較，也不會調高月租上限。`] : [d.again ? "再看一組房源，你會選哪一間？" : "如果只能選一間？", "請比較畫面列出的條件，兩間都在你的月租上限內。都不合適也可以不選。"];
    root.innerHTML = `${bar(`租屋取捨挑戰　${d.at + 1} / ${d.of}`, 60 + d.at * 5)}${d.closed ? '<p class="soft">攝影機已關閉，接下來不再讀取表情。</p>' : ""}<h1>${title}</h1><p class="soft">${more}</p><div class="duel">${d.cards.map((c) => `<button type="button" class="home2">${lift ? `<span class="floor">${c.floor}</span>` : ""}<span class="trade">${c.trade.map((t) => `<span><span class="draw">${art[t.key](t.value, top[t.key])}</span><small>${t.label}</small><b class="${t.better ? "" : "meh"}">${t.text}</b></span>`).join("")}</span><span class="rest">${safe(c.rest)}${lift ? "" : `，${c.floor}`}</span></button>`).join("")}</div><button type="button" class="link none">兩間都不合適</button>`;
    on(root, ".home2", (i) => my.send("go", i));
    on(root, ".none", () => my.send("go", null));
  },

  recall(root, d, my) {
    root.innerHTML = `${bar(`回顧反應時刻　${d.at + 1} / ${d.of}`, 92 + d.at * 3)}<h1>看到這間房的開價時，你印象最深的是什麼？</h1><p class="soft">系統從剛才看過的房源挑出兩間請你回想，挑選方式會寫在報告裡。以你自己的感受為準，不記得也沒關係。</p><div class="recall"><img src="${safe(d.photo)}" alt="剛才看過的房間"><div><table class="answer"><tr><th>你的猜價</th><td>${n(d.guess)} 元</td></tr><tr class="real"><th>刊登開價</th><td>${n(d.rent)} 元</td></tr></table>
      <div class="opts">${d.feels.map((x) => `<button type="button" class="chip">${x}</button>`).join("")}</div><button type="button" class="link skip">略過這題</button></div></div>`;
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

/* 用目前套用的條件寫成一句建議。改了條件，這句話、按鈕的網址和實際篩選都一起變 */
export function advice(rows) {
  const on = Object.fromEntries(rows.filter((r) => r.mark > 0).map((r) => [r.key, r.say])), terms = ["rent", "walk", "ping", "lift", "balc"].map((k) => on[k]).filter(Boolean).join("、");
  if (!Object.keys(on).length) return "目前沒有設定條件，會列出全部房源。";
  return `建議先${on.place ? `在${on.place}` : ""}找${terms ? `${/^\d/.test(terms) ? " " : ""}${terms}的` : ""}${on.kind ?? "房源"}。`;
}

/* 這次的表情研究：開過鏡頭的人才看得到。一句摘要放在報告開頭，完整的放在後面。不說是什麼情緒 */
const SHORT = { change: "揭曉其中一間的開價時，觀察到較明顯的表情變化", flat: "揭曉開價前後，沒有觀察到明顯的表情變化", none: "本次可用的表情資料不足，不影響你的報告" };
function watched(c) {
  const gap = c.rent - c.guess, line = (a, b) => `<tr><th>${a}</th><td>${b}</td></tr>`;
  const body = {
    change: () => `<div class="moment"><img src="${safe(c.photo)}" alt="表情變化較明顯的房源"><table class="answer">${line("房源", safe(c.where))}${line("你的猜價", `${n(c.guess)} 元`)}${line("刊登開價", `${n(c.rent)} 元`)}${line("價格落差", gap ? `開價${gap > 0 ? "高" : "低"} ${n(Math.abs(gap))} 元` : "沒有落差")}${line("你的回饋", c.feel ? safe(c.feel) : "略過這題")}</table></div>
      <p>揭曉這間房源的租金時，系統觀察到較明顯的表情變化。${c.feel ? "變化可能來自意外、思考或其他原因，所以我們以你自己的回答為準，不會判定你喜歡或討厭這間房。" : "你略過了回顧，所以我們不推測原因。"}</p>
      <p class="soft">${c.count > 1 ? `這次有 ${c.count} 間能比較揭曉前後的表情。` : "只有 1 間有足夠資料，無法和其他房源比較。"}請你回顧的兩間，一間是這間，另一間是隨機抽選。</p>`,
    flat: () => `<p>這次有 ${c.count} 間能比較，揭曉價格前後，都沒有觀察到明顯的表情變化。請你回顧的兩間由系統隨機抽選。</p>`,
    none: () => "<p>沒有足夠資料比較揭曉前後的表情，不影響你的租屋分析結果。請你回顧的兩間由系統隨機抽選。</p>",
  }[c.kind]();
  return `<section class="watched" tabindex="-1"><h2>這次的表情研究</h2><p><b>${{ change: "看房時，什麼時刻讓你最有反應？", flat: "這次的表情變化不明顯", none: "本次可用的表情資料不足" }[c.kind]}</b></p>${body}
    ${c.stopped ? '<p>你中途關閉了鏡頭，之後不再分析表情。先前已保存的統計，可以到頁尾的「我的紀錄」管理。</p>' : ""}
    <h3>這些資料會如何使用？</h3><p>看照片時的表情統計如果足夠，會用在之後的推薦評分，比較加入表情資訊前後的效果。這份報告和一般找房條件不使用表情分數。</p><a class="link next" href="?page=try" target="_self">查看研究進度</a></section>`;
}

function report(root, d, my) {
  const all = d.homes.flatMap((h) => [h.rent, h.guess]), lo = Math.min(...all) * .9, hi = Math.max(...all) * 1.05, x = (v) => `${(((v - lo) / (hi - lo)) * 100).toFixed(1)}%`;
  d.confirmed ??= {};
  d.usual ??= d.sort;                    // 系統給的排序，改過才知道是誰選的
  keep(d);
  const verdict = (h) => (h.close ? "接近開價" : `開價${h.guess < h.rent ? "高" : "低"} ${n(Math.abs(h.guess - h.rent))} 元`);
  root.innerHTML = `<div class="report"><p class="soft">你的租屋偏好報告</p><h1>${d.title}</h1><p class="x-lead">${d.why}</p><p class="x-lead"><b class="advice" aria-live="polite"></b></p>
    <div class="x-row"><a class="btn main apply">套用條件，查看房源</a><button type="button" class="link x-edit">調整條件</button></div>
    ${d.camera ? `<p class="x-cam soft">這次的表情研究：${SHORT[d.camera.kind]}。<button type="button" class="link x-look">查看說明</button></p>` : ""}
    <section><h2>你的租金預測表現</h2><p>${d.gut.title}。</p><dl class="gut">${d.gut.rows.map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join("")}</dl>
      <div class="six">${d.homes.map((h) => `<div><img src="${safe(h.photo)}" alt=""><span class="where">${safe(h.where)}<br>${h.ping}</span><span class="line" role="img" aria-label="你的猜價 ${n(h.guess)} 元，刊登開價 ${n(h.rent)} 元"><i style="--a:${x(Math.min(h.guess, h.rent))};--b:${x(Math.max(h.guess, h.rent))}"></i><u style="--x:${x(h.guess)}"></u><u class="r" style="--x:${x(h.rent)}"></u></span><b>${verdict(h)}</b></div>`).join("")}</div>
      <p class="x-key"><span><u></u>你的猜價</span><span><u class="r"></u>刊登開價</span><span>差距在開價 5% 以內，算接近</span></p>
      <p class="minds">猜價有落差，不代表需要提高預算。找房時可以參考相似房源的刊登租金，掌握不同地區和房型的價格差異。</p></section>
    ${d.gut.minds.length ? `<section><h2>知道價格後，你的選擇有改變嗎？</h2><ul class="x-list">${d.gut.minds.map((t) => `<li>${t}</li>`).join("")}</ul></section>` : ""}
    <section><h2>你的租屋條件取捨</h2><p class="soft">${d.asked ? `來自 ${d.asked} 題月租上限內的比較。每題比較兩項條件，所以同一題會出現在兩列。` : "這次沒有可以比較的選擇。"}</p><div class="vs">${d.chosen.map((c) => `<div><b>${c.name}${c.said ? "<small>你最重視</small>" : ""}</b><span class="x-dots" aria-hidden="true">${'<i class="on"></i>'.repeat(c.won)}${"<i></i>".repeat(c.lost)}</span><span>${c.text}</span></div>`).join("")}</div><p class="soft minds">題目數量有限，結果只供探索個人偏好，仍可依實際需求調整。</p></section>
    ${d.maybe.length ? `<section class="maybe"><h2>請確認這些條件</h2><p class="soft">題目不多，剛好選到同一邊也有可能。你確認後，才會改變下面的找房條件。</p>${d.maybe.map((m, i) => `<div><p>${m.text}</p><div class="seg two" role="group">${m.buttons.map((t, j) => `<button type="button" data-i="${i}" data-keep="${j ? "" : 1}">${t}</button>`).join("")}</div></div>`).join("")}</section>` : ""}
    <section class="x-set" tabindex="-1"><h2>建議的找房條件</h2><p>「必要」和「優先保留」都會套用，「暫不限」不會加入這次搜尋。兩者的差別在找房健檢：必要的條件不會被放寬。</p><div class="marks">${d.rows.map((r, i) => `<div><span>${r.name}</span><p><b class="now"></b><small></small></p><div class="seg" role="group" aria-label="${r.name}">${[2, 1, 0].map((m) => `<button type="button" data-i="${i}" data-m="${m}">${MARKS[m]}</button>`).join("")}</div></div>`).join("")}
      <div class="x-sort"><span>結果排序</span><p><select aria-label="結果排序">${d.sorts.map((t) => `<option>${t}</option>`).join("")}</select><small></small></p></div></div>
      <div class="x-row"><a class="btn main apply">套用條件，查看房源</a><button type="button" class="link x-again">再玩一次</button></div>${d.listed ? '<p class="soft">再玩一次會產生新報告。已建立的研究評分名單不會重新抽選。</p>' : ""}</section>
    ${d.camera ? watched(d.camera) : ""}
    <section><h2>這份報告符合你的找房需求嗎？</h2><div class="fits" role="group">${d.fits.map((t, i) => `<button type="button" class="chip" data-v="${5 - i}">${t}</button>`).join("")}</div><p class="soft thanks" aria-live="polite">可以略過。</p></section></div>`;
  const $ = (s) => root.querySelector(s), press = (b, yes) => b.setAttribute("aria-pressed", yes);
  const show = () => {
    root.querySelectorAll(".marks button").forEach((b) => press(b, d.rows[b.dataset.i].mark === +b.dataset.m));
    root.querySelectorAll(".maybe button").forEach((b) => { const m = d.maybe[b.dataset.i], said = d.confirmed[m.key]; press(b, said !== undefined && said === ((m.lean === "often") === !!b.dataset.keep)); });
    root.querySelectorAll(".fits button").forEach((b) => press(b, d.fit === +b.dataset.v));
    d.rows.forEach((row, i) => { const box = root.querySelectorAll(".marks > div")[i]; box.querySelector(".now").textContent = row.mark ? row.value : "不限"; box.querySelector("small").textContent = row.why + (row.mark ? row.on : row.off); });
    $(".advice").textContent = advice(d.rows);
    $(".x-sort select").value = d.sort;
    $(".x-sort small").textContent = d.sort === d.usual ? d.sorted_by : "你選擇的排序，到搜尋頁還可以再改。";
    if (d.fit) $(".thanks").textContent = d.recording && my.turn === d.turn ? "謝謝，已收到你的評分。" : "謝謝你的回饋，本次不會儲存。";
    root.querySelectorAll(".apply").forEach((a) => (a.href = link(d.rows, d.sort)));
    keep(d);
  };
  const tell = (applied = false) => my.send("note", { fits: d.fit ?? null, confirmed: d.confirmed, marks: Object.fromEntries(d.rows.map((r) => [r.key, r.mark])), applied });
  on(root, ".marks button", (_, b) => { d.rows[b.dataset.i].mark = +b.dataset.m; show(); tell(); }, false);
  on(root, ".maybe button", (_, b) => {
    const m = d.maybe[b.dataset.i], row = d.rows.find((r) => r.key === m.key), stay = !!b.dataset.keep;
    d.confirmed[m.key] = stay === (m.lean === "often");               // 記的是「這個傾向對不對」
    if (row && row.key !== "rent") row.mark = stay ? 1 : 0;          // 租金上限是自己填的，只有本人能改
    show(); tell();
  }, false);
  on(root, ".fits button", (_, b) => { d.fit = +b.dataset.v; show(); tell(); }, false);
  on(root, ".x-again", () => { if (my.turn !== d.turn) { location.assign("?page=explore"); return; } my.send("again"); });
  $(".watched .next")?.addEventListener("click", () => { try { sessionStorage.setItem(LEFT, "1"); } catch { /* 同上 */ } });
  $(".x-sort select").addEventListener("change", (e) => { d.sort = e.target.value; show(); });
  const jump = (to) => { $(to).scrollIntoView({ block: "start", behavior: "smooth" }); $(to).focus({ preventScroll: true }); };
  $(".x-edit").addEventListener("click", () => jump(".x-set"));
  $(".x-look")?.addEventListener("click", () => jump(".watched"));
  root.querySelectorAll(".apply").forEach((a) => a.addEventListener("click", (e) => {
    try { sessionStorage.setItem(LEFT, "1"); } catch { /* 同上 */ }
    if (my.told) return;
    e.preventDefault(); my.told = true; tell(true);
    setTimeout(() => location.assign(a.href), 250);            // 先讓紀錄送出去再換頁
  }));
  show();
}
