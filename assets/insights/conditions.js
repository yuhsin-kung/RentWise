/* 市場條件分析。房源由 Python 一次送來，篩選都在瀏覽器算，一選就更新。數字和 rentwise/conditions.py 用同一批房源。 */
const WALKS = [[0, "不限"], [5, "5 分"], [10, "10 分"], [15, "15 分"]];
const LOW = 5000, HIGH = 60000, LEAST_AREA = 50, LEAST_PING = 30, AROUND = 1000, KEPT = "rw_conditions";
const NO_EXTRA = { walk: 0, lift: false, balc: false };
export const START = { budget: 15000, kinds: [1, 2], city: "all", areas: [], walk: 10, lift: true, balc: true };       // kinds 是 D.kinds 的位置：1、2 合稱套房

/* ---------- 計算 ---------- */
const chosenAreas = (D, m) => new Set(m.city === "pick" ? m.areas : D.areas.map((_, i) => i).filter((i) => m.city === "all" || D.areas[i].c === m.city));

export function pick(D, m) {
  const h = D.homes, areas = chosenAreas(D, m), kinds = new Set(m.kinds), far = m.walk * D.speed, out = [];
  for (let i = 0; i < h.r.length; i++)
    if (h.r[i] <= m.budget && kinds.has(h.k[i]) && areas.has(h.a[i]) && (!far || (h.w[i] >= 0 && h.w[i] <= far)) && (!m.lift || h.f[i] & 1) && (!m.balc || h.f[i] & 2)) out.push(i);
  return out;
}
export const count = (D, m, changes = {}) => pick(D, { ...m, ...changes }).length;

const kindText = (D, kinds) => (kinds.length === D.kinds.length ? "房源" : kinds.length === 2 && kinds.includes(1) && kinds.includes(2) ? "套房" : [...kinds].sort().map((i) => D.kinds[i]).join("、"));
const areaText = (D, m) => (m.city === "all" ? "雙北" : m.city !== "pick" ? m.city : m.areas.length < 3 ? m.areas.map((i) => D.areas[i].n).join("、") : `${D.areas[m.areas[0]].n}等 ${m.areas.length} 區`);
const scope = (D, m) => `${areaText(D, m)}月租 ${N(m.budget)} 元以內的${kindText(D, m.kinds)}`;
const extras = (m) => [m.walk && { key: "walk", name: `步行 ${m.walk} 分鐘內到捷運`, short: "近捷運", want: `捷運步行 ${m.walk} 分鐘內`, off: "捷運距離" }, m.balc && { key: "balc", name: "有陽台", short: "陽台", want: "陽台", off: "陽台" }, m.lift && { key: "lift", name: "有電梯", short: "電梯", want: "電梯", off: "電梯" }].filter(Boolean);

/* 每次只放寬一項的所有改法 */
function options(D, m) {
  const out = extras(m).map((x) => ({ name: `不限${x.off}`, to: { [x.key]: NO_EXTRA[x.key] }, key: x.key, off: x.off }));
  if (m.walk && m.walk < 15) out.push({ name: `步行放寬到 ${m.walk + 5} 分鐘`, to: { walk: m.walk + 5 } });
  out.push({ name: "月租提高 1,000 元", to: { budget: m.budget + 1000 }, key: "rent" }, { name: "月租提高 3,000 元", to: { budget: m.budget + 3000 } });
  if (m.city === "pick") {
    const near = [...new Set([...m.areas, ...m.areas.flatMap((a) => D.areas[a].near)])];
    if (near.length > m.areas.length) out.push({ name: `加入相鄰 ${near.length - m.areas.length} 個行政區`, to: { areas: near } });
  } else if (m.city !== "all") out.push({ name: "擴大到雙北", to: { city: "all" } });
  for (const [i, name] of [[3, "整層住家"], [2, "獨立套房"], [1, "分租套房"], [0, "雅房"]]) if (!m.kinds.includes(i)) out.push({ name: `加入${name}`, to: { kinds: [...m.kinds, i] } });
  return out.map((x) => ({ ...x, now: count(D, m, x.to) })).sort((a, b) => b.now - a.now);
}

export function facts(D, m) {
  const opts = options(D, m);
  return { base: count(D, m, NO_EXTRA), now: count(D, m), extra: extras(m), opts, rent: opts.find((x) => x.key === "rent"), best: opts.find((x) => x.off) };
}

/* 主要發現：[結論, 補充] */
export function headline(D, m, f) {
  if (!m.kinds.length) return ["請先選擇房型", "至少選一種房型，才能計算。"];
  const where = areaText(D, m), kind = kindText(D, m.kinds), keep = f.extra.filter((x) => x.off !== f.best?.off).map((x) => x.want), more = f.best ? f.best.now - f.now : 0, rent = f.rent.now - f.now;
  if (!f.base) return [`目前${where}沒有月租 ${N(m.budget)} 元以內的${kind}`, "可以提高預算、增加房型或加入其他行政區。"];
  if (!f.extra.length) return [`${scope(D, m)}，共有 ${N(f.base)} 間`, "加上捷運、電梯或陽台條件，可以看到每項條件減少多少選擇。"];
  const all = ["", "這項", "兩項", "三項"][f.extra.length], together = f.extra.length > 1 ? "同時" : "", held = keep.length ? `若保留${keep.join("及")}的需求，` : "";
  if (!f.now) {
    const wide = f.opts.find((x) => !x.off && x.key !== "rent" && x.now);
    return [`目前${where}沒有${together}符合所有條件的${kind}`, more ? `若維持每月 ${N(m.budget)} 元的預算，取消${f.best.off}限制後可找到 ${N(f.best.now)} 間${keep.length ? "符合其餘條件的" : ""}房源。`
      : rent ? `取消任何一項條件都還是沒有房源，每月提高 1,000 元預算則可找到 ${N(rent)} 間。` : wide ? `取消任何一項條件都還是沒有房源。改為「${wide.name}」，可找到 ${N(wide.now)} 間。` : "單獨調整任何一項都還是沒有房源，需要同時放寬兩項以上。"];
  }
  const few = f.now / f.base < .5, said = `${where}有 ${N(f.base)} 間符合預算的${kind}，${few ? "但" : "其中"}${together}符合${all}條件的${few ? "僅" : ""}有 ${N(f.now)} 間`;
  if (more > rent) return [said, `${held}取消${f.best.off}限制可增加 ${N(more)} 間房源。相較之下，每月提高 1,000 元預算${rent ? `只能增加 ${N(rent)} 間` : "不會增加房源"}。`];
  if (more < rent) return [said, `每月提高 1,000 元預算可增加 ${N(rent)} 間房源，比取消任何一項捷運或設備條件都多。`];
  return [said, more ? `${held}取消${f.best.off}限制可增加 ${N(more)} 間房源，和每月提高 1,000 元預算相同。` : "單獨取消一項條件，或每月提高 1,000 元預算，都不會增加房源，可能需要同時調整兩項。"];
}

/* 各行政區：該區同房型總數、預算內間數、符合全部條件的間數 */
export function byArea(D, m) {
  const zero = () => Array(D.areas.length).fill(0), of = zero(), within = zero(), left = zero(), h = D.homes, kinds = new Set(m.kinds);
  for (let i = 0; i < h.r.length; i++) if (kinds.has(h.k[i])) { of[h.a[i]]++; if (h.r[i] <= m.budget) within[h.a[i]]++; }
  pick(D, { ...m, city: "all" }).forEach((i) => left[h.a[i]]++);
  return { of, within, left };
}

/* 月租接近上限時，各行政區租到的坪數：[行政區, 25%, 中位數, 75%, 間數]，由小到大 */
export function byPing(D, m) {
  const h = D.homes, kinds = new Set(m.kinds), found = {};
  for (let i = 0; i < h.r.length; i++) if (kinds.has(h.k[i]) && Math.abs(h.r[i] - m.budget) <= AROUND && h.p[i] !== null) (found[h.a[i]] ??= []).push(h.p[i]);
  return Object.entries(found).filter((x) => x[1].length >= LEAST_PING).map(([a, v]) => [D.areas[a].n, quantile(v, .25), quantile(v, .5), quantile(v, .75), v.length]).sort((a, b) => a[2] - b[2] || a[1] - b[1]);
}

/* ---------- 畫面 ---------- */
export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".ins");
  if (!data || !root) return;
  const my = (root.my ??= { m: load(data) ?? { ...START }, step: "step", map: "share", undo: null });
  my.data = data;
  if (!root.childElementCount) { build(root, my); listen(root, my); tips(root); }
  controls(root, my);
  draw(root, my);
}

/* 換頁再回來，條件還在；關掉分頁就清掉 */
function load(D) {
  try {
    const m = { ...START, ...JSON.parse(sessionStorage.getItem(KEPT)) }, ok = (list, top) => Array.isArray(list) && list.every((x) => Number.isInteger(x) && x >= 0 && x < top);
    return ok(m.kinds, D.kinds.length) && ok(m.areas, D.areas.length) && m.budget >= LOW && ["all", "台北市", "新北市", "pick"].includes(m.city) && (m.city !== "pick" || m.areas.length) && WALKS.some((x) => x[0] === m.walk || m.walk === 0) ? m : null;
  } catch { return null; }
}
function save(m) { try { sessionStorage.setItem(KEPT, JSON.stringify(m)); } catch { /* 瀏覽器不給存就算了 */ } }

function build(root, my) {
  root.innerHTML = `<div class="top"></div><div class="market"><div class="ctl" role="group" aria-label="搜尋條件"></div><div class="res"><div class="left"></div>
${figure("fall", "加上條件後，還剩多少房源", segment("step", my.step, [["step", "逐步加上"], ["solo", "單獨加上"]]))}${figure("relax", "放寬哪一項，最能增加選擇")}
${figure("map", "各行政區符合預算的房源占比", segment("map", my.map, [["share", "符合預算的占比"], ["left", "符合全部條件"]]))}${figure("ping", "相同預算能租到幾坪")}</div></div>
<div class="fixed"><div class="part"><h2>換一種算法，結論還成立嗎？</h2><p>下面兩張是固定試算，不會隨上面的條件改變。</p></div>${figure("scen", "換成其他條件，結論是否相同？")}${figure("dup", "疑似重複刊登對統計的影響")}</div><div class="end"></div>`;
}

function controls(root, { data: D, m }) {
  const box = root.querySelector(".ctl"), at = box.scrollTop, h = D.homes, kinds = new Set(m.kinds), areas = chosenAreas(D, m), bins = Array(56).fill(0);
  for (let i = 0; i < h.r.length; i++) if (kinds.has(h.k[i]) && areas.has(h.a[i]) && h.r[i] >= 4000 && h.r[i] < HIGH) bins[Math.floor(h.r[i] / 1000) - 4]++;
  const most = Math.max(1, ...bins), chip = (what, v, on, text) => `<button type="button" data-${what}="${v}" aria-pressed="${on}">${text}</button>`;
  box.innerHTML = `<div class="money"><h3>月租上限<output>${N(m.budget)} 元</output></h3><svg class="hist" width="100%" height="38" viewBox="0 0 560 38" preserveAspectRatio="none" aria-hidden="true">${bins.map((v, i) => `<rect x="${i * 10 + 1}" y="${38 - (v / most) * 36}" width="8" height="${(v / most) * 36}" data-r="${(i + 4) * 1000}"/>`).join("")}</svg>
<input type="range" min="${LOW}" max="${HIGH}" step="500" value="${Math.min(HIGH, m.budget)}" aria-label="月租上限" aria-valuetext="${N(m.budget)} 元"><div class="chips">${[10000, 15000, 20000, 30000].map((v) => chip("budget", v, v === m.budget, N(v))).join("")}</div></div>
<div><h3>房型</h3><div class="chips">${D.kinds.map((name, i) => chip("kind", i, m.kinds.includes(i), name)).join("")}</div></div>
<div><h3>行政區</h3>${segment("city", m.city, [["all", "雙北"], ["台北市", "台北市"], ["新北市", "新北市"]])}<select aria-label="指定行政區"><option value="">指定行政區，也可以點地圖</option>${["台北市", "新北市"].map((c) => `<optgroup label="${c}">${D.areas.map((a, i) => (a.c === c ? `<option value="${i}">${a.n}</option>` : "")).join("")}</optgroup>`).join("")}</select>
${m.city === "pick" ? `<div class="chips picked">${m.areas.map((i) => `<button type="button" data-area="${i}" aria-pressed="true" aria-label="移除${D.areas[i].n}">${D.areas[i].n}　×</button>`).join("")}</div>` : ""}</div>
<div><h3>步行到捷運站</h3>${segment("walk", m.walk, WALKS)}</div><div><h3>設備</h3><div class="chips">${chip("flag", "lift", m.lift, "有電梯")}${chip("flag", "balc", m.balc, "有陽台")}</div></div><button type="button" class="plain" data-reset>恢復範例條件</button>`;
  colour(box, m.budget);
  box.scrollTop = at;
}
const colour = (box, budget) => box.querySelectorAll(".hist rect").forEach((r) => r.setAttribute("fill", +r.dataset.r < budget ? C.main : C.light));

function listen(root, my) {
  const change = (more, undo = null) => {          // 重畫按鈕後，鍵盤的位置要留在原本那顆
    const held = document.activeElement, mark = root.contains(held) ? [...held.attributes].filter((x) => x.name.startsWith("data-") && x.name !== "data-tip").map((x) => `[${x.name}="${CSS.escape(x.value)}"]`).join("") : "";
    my.m = { ...my.m, ...more };
    my.undo = undo;
    save(my.m);
    controls(root, my);
    draw(root, my);
    if (mark && !document.contains(held)) root.querySelector(mark)?.focus({ preventScroll: true });
  };
  const area = (i) => {
    const old = my.m.city === "pick" ? my.m.areas : [], areas = old.includes(i) ? old.filter((x) => x !== i) : [...old, i];
    change(areas.length ? { city: "pick", areas } : { city: "all", areas: [] });
  };
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button, [data-area]"), d = b?.dataset;
    if (!b) return;
    if (d.set === "city") change({ city: d.v, areas: [] });
    else if (d.set === "walk") change({ walk: +d.v });
    else if (d.set) {
      my[d.set] = d.v;
      root.querySelectorAll(`[data-set="${d.set}"]`).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      draw(root, my);
    } else if (d.budget) change({ budget: +d.budget });
    else if (d.kind) change({ kinds: my.m.kinds.includes(+d.kind) ? my.m.kinds.filter((x) => x !== +d.kind) : [...my.m.kinds, +d.kind] });
    else if (d.flag) change({ [d.flag]: !my.m[d.flag] });
    else if (d.area) area(+d.area);
    else if (d.relax) {
      const f = facts(my.data, my.m), x = f.opts[+d.relax], old = my.m;
      change(x.to, { name: x.name, from: f.now, old });
      root.querySelector(".undo button").focus({ preventScroll: true });
      root.querySelector(".left").scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    } else if ("undo" in d) change(my.undo.old);
    else if ("reset" in d) change(START);
    else if ("table" in d) toggleTable(b);
  });
  root.addEventListener("input", (e) => {
    if (e.target.type !== "range") return;
    const budget = +e.target.value, box = root.querySelector(".ctl");
    my.m = { ...my.m, budget };
    my.undo = null;
    save(my.m);
    box.querySelector("output").textContent = `${N(budget)} 元`;
    e.target.setAttribute("aria-valuetext", `${N(budget)} 元`);
    colour(box, budget);
    box.querySelectorAll("[data-budget]").forEach((x) => x.setAttribute("aria-pressed", String(+x.dataset.budget === budget)));
    cancelAnimationFrame(my.wait);
    my.wait = requestAnimationFrame(() => draw(root, my));
  });
  root.addEventListener("change", (e) => {
    if (e.target.tagName !== "SELECT" || e.target.value === "") return;
    const i = +e.target.value;
    if (my.m.city !== "pick" || !my.m.areas.includes(i)) area(i);
    else e.target.value = "";
  });
  let width = root.clientWidth;
  new ResizeObserver(() => {
    if (!root.clientWidth || Math.abs(root.clientWidth - width) < 2) return;
    width = root.clientWidth;
    clearTimeout(my.later);
    my.later = setTimeout(() => draw(root, my), 80);
  }).observe(root);
}

function draw(root, my) {
  const { data: D, m } = my, f = facts(D, m), src = `真實房源，${areaText(D, m)}${kindText(D, m.kinds)}`;
  root.querySelector(".top").innerHTML = finding(...headline(D, m, f));
  root.querySelector(".left").innerHTML = `<div class="big"><b>${N(f.now)}<small>間</small></b><p><strong>符合全部條件</strong><br>${f.base ? `占符合預算與房型的 ${N(f.base)} 間中的 ${P((f.now / f.base) * 100)}` : "沒有符合預算與房型的房源"}</p></div>
${my.undo ? `<div class="undo"><span>已套用「${my.undo.name}」，由 ${N(my.undo.from)} 間變成 ${N(f.now)} 間。</span><button type="button" class="plain" data-undo>復原</button></div>` : ""}`;
  put(root, "fall", (w) => fall(w, D, m, f, my.step, src));
  put(root, "relax", () => relax(m, f, src));
  put(root, "map", (w) => map(w, D, m, my.map));
  root.querySelector('[data-fig="map"] h3').textContent = my.map === "share" ? "各行政區符合預算的房源占比" : "各行政區符合全部條件的房源";
  put(root, "ping", (w) => ping(w, D, m));
  put(root, "scen", (w) => scenario(w, D.scenarios));
  put(root, "dup", (w) => repeat(w, D.repeats));
  root.querySelector(".end").innerHTML = ending(D, m, f, root.querySelector(".how")?.open);
}

function fall(w, D, m, f, mode, src) {
  if (!f.base) return { svg: nothing("目前沒有可以計算的房源。"), src };
  if (!f.extra.length) return { svg: nothing("目前沒有加上捷運、電梯或陽台條件。"), src };
  const steps = [["符合預算與房型", f.base, 0]], alone = f.extra.map((x) => [x.name, count(D, m, { ...NO_EXTRA, [x.key]: m[x.key] })]);
  let so = { ...NO_EXTRA };
  f.extra.forEach((x, i) => {
    if (mode === "solo") return steps.push([...alone[i], f.base]);
    so = { ...so, [x.key]: m[x.key] };
    steps.push([x.name, count(D, m, so), steps.at(-1)[1]]);
  });
  const lost = (v, before) => (before ? (1 - v / before) * 100 : 0), col = w / steps.length, wide = Math.min(118, col * .62), y = (v) => 30 + (1 - v / f.base) * 200;
  let s = L(0, 230, w, 230);
  steps.forEach(([name, v, before], i) => {
    const x = i * col + (col - wide) / 2, short = w < 520;
    if (i) s += B(x, y(before), wide, y(v) - y(before), "url(#gone)", `減少 ${N(before - v)} 間|${name}`) + L(mode === "step" ? x - (col - wide) : 0, y(before), x, y(before), C.light, 1.5);
    s += B(x, y(v), wide, Math.max(2, 230 - y(v)), i === steps.length - 1 && mode === "step" ? C.warm : C.main, `${N(v)} 間|${name}`) + T(x + wide / 2, y(v) - 9, N(v), "middle", "b", `font-size:17px;${HALO}`);
    const label = short ? name.replace("符合預算與房型", "預算房型").replace(/步行 (\d+) 分鐘內到捷運/, "捷運 $1 分") : name.replace("分鐘內到捷運", "分內到捷運");
    s += T(x + wide / 2, 254, label, "middle", "k") + (i ? T(x + wide / 2, 276, before ? `−${lost(v, before).toFixed(0)}%` : "–", "middle") : "");
  });
  const rare = [...alone].sort((a, b) => a[1] - b[1])[0];
  return { svg: legend([C.main, "符合的房源"], ["repeating-linear-gradient(135deg,#c9d7e5 0 2px,#f3f7fa 2px 5px)", "被條件排除"]) + svg(w, 286, `<defs>${stripes("gone", "#f3f7fa", "#d0dce8", 7)}</defs>${s}`, "加上條件後的剩餘房源"), src, unit: "間",
    say: `單獨來看，${rare[0]}最少見，${N(f.base)} 間中有 ${N(rare[1])} 間（${P((rare[1] / f.base) * 100)}）。${mode === "step" ? "逐步加上時，每一步減少多少會受先後順序影響。" : "每一欄都從同一批房源單獨計算。"}`,
    table: rows(["條件", "剩餘間數", mode === "step" ? "比前一步減少" : "減少"], steps.map(([name, v, before], i) => [name, N(v), i ? `${N(before - v)}（${P(lost(v, before))}）` : "–"])) };
}

function relax(m, f, src) {
  if (!m.kinds.length) return { svg: nothing("請先選擇房型。") };
  const most = Math.max(1, f.now, ...f.opts.map((x) => x.now)), at = (v) => (v / most) * 96 + 1;
  return { svg: legend([C.main, "放寬後的間數", "o"], ["", "目前的間數", "l"]) + `<div class="rel">${f.opts.map((x, i) => `<button type="button" data-relax="${i}" aria-label="${x.name}，變成 ${N(x.now)} 間，套用"><span class="n">${x.name}</span><span class="t"><i style="left:${at(f.now)}%;width:${at(x.now) - at(f.now)}%"></i><u style="left:${at(x.now)}%"></u><em style="left:${at(f.now)}%"></em></span><b>${N(x.now)} 間</b><span class="up">${x.now > f.now ? `＋${N(x.now - f.now)}` : "不變"}</span><span class="do">套用</span></button>`).join("")}</div>`,
    say: f.opts[0].now > f.now ? `一次只放寬一項時，「${f.opts[0].name}」增加最多，由 ${N(f.now)} 間變成 ${N(f.opts[0].now)} 間。點選任一項可以直接套用。` : "單獨放寬任何一項，都不會增加房源。", src, unit: "間，每次只改一項" };
}

const TILT = Math.cos((25 * Math.PI) / 180);          // 雙北在北緯 25 度，經度要縮一點，形狀才不會變寬
function outline(D) {
  if (D.outline) return D.outline;
  let left = 1e9, right = -1e9, low = 1e9, high = -1e9;
  for (const ring of Object.values(D.shapes).flat()) for (const [lat, lng] of ring) { left = Math.min(left, lng * TILT); right = Math.max(right, lng * TILT); low = Math.min(low, lat); high = Math.max(high, lat); }
  return (D.outline = { left, right, low, high });
}

function map(w, D, m, mode) {
  if (!m.kinds.length) return { svg: nothing("請先選擇房型。") };
  const share = mode === "share", { of, within, left } = byArea(D, m), box = outline(D), wide = w < 620 ? w : Math.floor((w - 28) * .6), k = wide / (box.right - box.left), high = (box.high - box.low) * k;
  const value = D.areas.map((_, i) => (share ? (of[i] >= LEAST_AREA ? (within[i] / of[i]) * 100 : null) : left[i])), top = share ? 100 : Math.max(1, ...value), picked = m.city === "pick" ? new Set(m.areas) : new Set();
  const path = (name) => D.shapes[name].map((r) => "M" + r.map(([lat, lng]) => `${((lng * TILT - box.left) * k).toFixed(1)},${((box.high - lat) * k).toFixed(1)}`).join("L") + "Z").join("");
  const known = new Set(D.areas.map((x) => x.n));
  let s = `<defs>${stripes("few", "#f3f5f7", "#c6cfd8")}</defs>`, front = "";
  for (const name in D.shapes) if (!known.has(name)) s += `<path d="${path(name)}" fill="url(#few)" data-tip="沒有刊登|${name}"/>`;
  D.areas.forEach((a, i) => {
    const v = value[i], tip = share ? (v === null ? `樣本不足|${a.n}，只有 ${of[i]} 間` : `${P(v)}|${a.n}\n${N(of[i])} 間中有 ${N(within[i])} 間符合預算`) : `${N(v)} 間|${a.n}，符合全部條件`;
    const p = `<path d="${path(a.n)}" fill="${v === null ? "url(#few)" : blues(v / top)}" data-tip="${tip}" data-area="${i}"${picked.has(i) ? ' class="on"' : ""}/>`;
    if (picked.has(i)) front += p; else s += p;                    // 選到的畫在最上面，框線才不會被隔壁蓋掉
  });
  const order = D.areas.map((a, i) => [a.n, value[i], i]).filter((x) => x[1] !== null).sort((a, b) => a[1] - b[1]), say = (v) => (share ? P(v) : `${N(v)} 間`), list = (part) => `<ul>${part.map((x) => `<li><span>${x[0]}</span><span>${say(x[1])}</span></li>`).join("")}</ul>`;
  if (order.length < 2) return { svg: nothing(`每個行政區至少要有 ${LEAST_AREA} 間才能比較，請增加房型。`), src: "真實房源" };
  const none = order.filter((x) => !x[1]).length, [low, best] = [order[0], order.at(-1)];
  return { svg: `<div class="map"><div>${svg(wide, high, s + front, "雙北行政區地圖，也可以在搜尋條件用選單指定行政區")}<div class="keys scale"><span>${say(0)}</span><span class="ramp" style="background:linear-gradient(90deg,${blues(0)},${blues(.5)},${blues(1)})"></span><span>${say(top).replace(".0%", "%")}</span>${share && value.includes(null) ? `<span><i style="background:repeating-linear-gradient(135deg,#c6cfd8 0 2px,#f3f5f7 2px 5px)"></i>未滿 ${LEAST_AREA} 間，不計算</span>` : ""}</div></div>
<div class="rank">${share ? `<h4>占比最低</h4>${list(order.slice(0, 5))}<h4>占比最高</h4>${list(order.slice(-3).reverse())}` : `<h4>間數最多</h4>${list(order.slice(-6).reverse())}${none ? `<p>${none} 個行政區沒有符合全部條件的房源。</p>` : ""}`}</div></div>`.replace(">0.0%<", ">0%<"),
    say: share ? `${low[0]}的${kindText(D, m.kinds)}中，月租在 ${N(m.budget)} 元以內的占 ${P(low[1])}，符合預算的房源占比最低；${best[0]}為 ${P(best[1])}。占比低代表開價高於預算的比例較高，不等於實際最難租到。` : best[1] ? `符合全部條件的房源，以${best[0]}最多，共 ${N(best[1])} 間。點選行政區可以加入條件。` : "目前沒有符合全部條件的房源。",
    src: "真實房源，雙北全部行政區", unit: share ? "%，符合預算的間數 ÷ 該區同房型總數" : "間", table: rows(["行政區", share ? "占比" : "符合全部條件", share ? "符合預算／總數" : "該區同房型總數"], order.map(([name, v, i]) => [name, say(v), share ? `${N(within[i])}／${N(of[i])}` : N(of[i])])) };
}

function ping(w, D, m) {
  const all = byPing(D, m), range = `月租 ${N(m.budget - AROUND)}～${N(m.budget + AROUND)} 元`;
  if (all.length < 2) return { svg: nothing(`${range}的${kindText(D, m.kinds) || "房源"}中，少於兩個行政區達到 ${LEAST_PING} 間，無法比較。可以增加房型或調整月租。`) };
  const list = all.length > 10 ? [...all.slice(0, 5), ...all.slice(-5)] : all, left = 70, max = Math.ceil(Math.max(...list.map((r) => r[3])) + 1), min = Math.max(0, Math.floor(Math.min(...list.map((r) => r[1])) - 1)), x = (v) => left + ((v - min) / (max - min)) * (w - left - 70), gap = [1, 2, 5, 10].find((g) => (max - min) / g <= 8) ?? 20;
  let s = "";
  for (let v = Math.ceil(min / gap) * gap; v <= max; v += gap) s += L(x(v), 4, x(v), list.length * 34 + 6) + T(x(v), list.length * 34 + 24, v, "middle");
  list.forEach(([name, a, b, c, n], i) => {
    const y = 22 + i * 34;
    s += T(left - 12, y + 5, name, "end", "k") + `<rect x="${x(a)}" y="${y - 5}" width="${Math.max(4, x(c) - x(a))}" height="10" rx="5" fill="${C.mint}"/>` + O(x(b), y, C.green, `${b.toFixed(1)} 坪|${name}，${n} 間\n中間一半：${a.toFixed(1)}～${c.toFixed(1)} 坪`) + T(w, y + 5, `${b.toFixed(1)} 坪`, "end", "b");
  });
  const [small, large] = [all[0], all.at(-1)];
  return { svg: legend([C.green, "坪數中位數", "o"], [C.mint, "中間一半房源"]) + svg(w, list.length * 34 + 30, s, "相同預算的坪數"), src: `真實房源，雙北${kindText(D, m.kinds)}；每區至少 ${LEAST_PING} 間`, unit: "坪",
    say: `${range}，${large[0]}的坪數中位數為 ${large[2].toFixed(1)} 坪，${small[0]}為 ${small[2].toFixed(1)} 坪。${list.length < all.length ? `圖中列出最小和最大各 5 區，共 ${all.length} 區可比較。` : ""}`,
    table: rows(["行政區", "第 25 百分位", "中位數", "第 75 百分位", "間數"], all.map((r) => [r[0], ...r.slice(1, 4).map((v) => v.toFixed(1)), r[4]])) };
}

function scenario(w, { all, few, areas, budgets, enough, rows: list, checked }) {
  if (!list.length) return { svg: nothing("可以試算的行政區不足。") };
  const narrow = w < 560, left = narrow ? 7 : 166, right = narrow ? 84 : 128, head = 26, step = narrow ? 64 : 50, x = (v) => left + (v / 100) * (w - left - right - 44), get = (name) => list.find((r) => r.name === name);
  let s = [0, 25, 50, 75, 100].map((v) => L(x(v), head, x(v), head + list.length * step + 4) + T(x(v), head + list.length * step + 22, `${v}%`, v ? "middle" : "start")).join("") + T(w, 14, "增加間數中位數", "end");
  list.forEach((r, i) => {
    const y = head + (narrow ? 42 : 24) + i * step, color = i < 2 ? C.warm : C.main;
    s += (narrow ? T(0, y - 16, `${r.name}　<tspan fill="${C.soft}">適用 ${r.of} 種</tspan>`, "start", "k") : T(left - 16, y - 3, r.name, "end", "k") + T(left - 16, y + 17, `適用 ${r.of} 種情境`, "end")) + L(x(0), y, x(r.share), y, i < 2 ? C.warm : C.light, 3) + O(x(r.share), y, color, `${r.share}%|${r.name}\n適用 ${r.of} 種情境，其中 ${r.done} 種達到 ${enough} 間\n增加間數的中位數為 ${r.more} 間`) + T(x(r.share) + 13, y + 5, `${r.share}%`, "start", "b", HALO) + T(w, y + 5, `＋${r.more} 間`, "end", "b");
  });
  const lift = get("不限電梯"), rent = get("月租提高 10%"), best = list[0];
  const compared = lift && lift.share > rent.share ? `在要求電梯的 ${lift.of} 種裡，不限電梯能讓 ${lift.share}% 達到 ${enough} 間；提高 10% 預算適用全部 ${rent.of} 種，只有 ${rent.share}%。可見放寬電梯比提高預算更能增加選擇，並非只出現在上面的範例。` : `「${best.name}」最有效，能讓 ${best.share}% 的相關情境達到 ${enough} 間。`;
  const same = checked.every((c) => Math.max(...Object.values(c.rows)) === c.rows[best.name]), why = `為什麼是 ${enough} 間？找房頁一頁顯示 ${enough} 間，少於這個數量就湊不滿一頁，可以比較的選擇有限。這是本研究自訂的門檻，不是學術標準，所以另外用 ${checked.map((c) => c.enough).join(" 間和 ")} 間重算：「${best.name}」的達標比例分別為 ${checked.map((c) => `${c.rows[best.name]}%`).join(" 和 ")}，${same ? "都仍然是最有效的一項" : "排名會隨門檻改變，解讀時需要留意"}。`;
  return { svg: svg(w, head + list.length * step + 28, s, "多種搜尋條件的試算結果"), say: `我們另外試算 ${N(all)} 種套房搜尋條件，其中 ${N(few)} 種不到 ${enough} 間。${compared}</p><p>${why}`, src: `真實房源，${areas} 個行政區 × ${budgets} 種預算 × 7 種條件組合`, unit: `原本不到 ${enough} 間、放寬後達到 ${enough} 間的情境占比`,
    table: rows(["放寬方式", "適用情境數", `達到 ${enough} 間`, "占比", "增加間數的中位數"], list.map((r) => [r.name, r.of, r.done, `${r.share}%`, `${r.more} 間`])) };
}

function repeat(w, d) {
  const same = P((d.dup / d.raw) * 100), like = P(((d.shown - d.alike) / d.shown) * 100), narrow = w < 560, left = narrow ? 4 : 176, step = narrow ? 54 : 40, change = (r) => (r[3] / r[2] - 1) * 100;
  const edge = Math.ceil(Math.max(5, ...d.rows.map((r) => Math.abs(change(r)))) * (narrow ? 1.9 : 1.6)), x = (v) => left + ((v + edge) / (2 * edge)) * (w - left - (narrow ? 10 : 170));
  let s = L(x(0), narrow ? 8 : 0, x(0), d.rows.length * step, C.soft, 1.5);
  d.rows.forEach((r, i) => {
    const y = (narrow ? 38 : 20) + i * step, v = change(r), rent = `${N(r[2])} → ${N(r[3])} 元`;
    s += (narrow ? T(0, y - 17, `${r[0]} ${r[1]}　${rent}`, "start", "k") : T(left - 16, y + 5, `${r[0]} ${r[1]}`, "end", "k") + T(w, y + 5, rent, "end")) + L(x(0), y, x(v), y, C.light, 4) + O(x(v), y, v > 0 ? C.blue : C.orange, `${signed(v, 1)}%|${r[0]} ${r[1]}\n移除 ${r[5]} 則重複，原有 ${r[4]} 則`) + T(x(v) + (v > 0 ? 13 : -13), y + 5, `${signed(v, 1)}%`, v > 0 ? "start" : "end", "b");
  });
  return { svg: `<div class="flow"><div><b>${N(d.raw)}</b>排除異常與商用後</div><span>移除 ${N(d.dup)} 則（${same}）</span><div><b>${N(d.shown)}</b>網站顯示的房源</div><span>合併 ${N(d.shown - d.alike)} 則（${like}）</span><div><b>${N(d.alike)}</b>組規格相近的房源</div></div>`
    + rows(["兩個比例的差別", `刊登重複率 ${same}`, `規格相近率 ${like}`], [["計算方式", `${N(d.dup)} ÷ ${N(d.raw)}`, `${N(d.shown - d.alike)} ÷ ${N(d.shown)}`], ["分析範圍", "移除重複之前", "移除重複之後，網站仍顯示的房源"], ["判定規則", "地址、租金、坪數、樓層、格局與座標相同，且照片或描述也相同", "同路段、同樓層、同房型，相距 200 公尺內，租金差 5% 以內、坪數差 10% 以內"], ["代表什麼", "有證據是同一間的重複刊登", "規格相近，可能是同一間，也可能是同層的不同房間"], ["用在哪裡", "從市場統計中移除", "找房健檢計算選擇時合併，不刪除刊登"]])
    + (d.rows.length ? `<h4>移除重複刊登後，月租中位數改變最多的 ${d.rows.length} 組</h4>${svg(w, d.rows.length * step + 4, s, "移除重複後的月租變化")}` : ""),
    say: `${d.groups} 組行政區與房型中，${d.changed} 組的月租中位數改變，其中 ${d.big} 組改變 2% 以上，最多 ${d.most}%。整體影響不大，但少數地區需要留意。${same} 與 ${like} 的分母和判定規則不同，不能相加。`,
    src: "真實房源，每組至少 30 則", unit: "月租中位數變化（%）", table: d.rows.length ? rows(["行政區與房型", "移除前", "移除後", "原有則數", "移除則數"], d.rows.map((r) => [`${r[0]} ${r[1]}`, N(r[2]), N(r[3]), r[4], r[5]])) : "" };
}

function ending(D, m, f, open) {
  const can = [f.extra.length ? `${scope(D, m)}共有 ${N(f.base)} 間，要求${f.extra.map((x) => x.short).join("、")}後剩 ${N(f.now)} 間。` : `目前範圍共有 ${N(f.base)} 間。`, f.opts[0].now > f.now ? `一次放寬一項時，「${f.opts[0].name}」增加最多，共 ${N(f.opts[0].now - f.now)} 間。` : "單獨放寬一項都沒有幫助，需要同時調整兩項。", `月租提高 1,000 元，增加 ${N(f.rent.now - f.now)} 間。`];
  return reading(m.kinds.length ? can : ["請先選擇房型。"], ["刊登數量不是空屋數量，開價也不是成交價。符合條件的房源較多，不代表一定比較快租到。", "占比較低的行政區，刊登總數可能仍然很多，因此不能只憑占比判斷租屋難度。", "陽台依刊登的設備清單判斷，沒有列出不等於沒有。"])
    + method([`分析使用 ${N(D.homes.r.length)} 則雙北刊登。網站顯示的 ${N(D.repeats.shown)} 則中，排除已確認的社會住宅，以及開價已扣除補助的刊登，避免拉低一般租金。`, `步行距離由路網計算，以每分鐘 ${D.speed} 公尺換算；步行 10 分鐘等於 ${10 * D.speed} 公尺。沒有距離資料的房源，不計入近捷運。`, "電梯有明確的有無欄位；陽台只有列出或沒有列出兩種情況。",
      "這裡一則刊登算一間。找房健檢會合併規格相近的房源，因此兩邊的間數可能不同。", `行政區占比至少需要 ${LEAST_AREA} 間；坪數比較取月租上限前後 ${N(AROUND)} 元，每區至少需要 ${LEAST_PING} 間。`, `多種條件的試算只看套房，且該區至少要有 50 間；加上的條件為步行 10 分鐘、電梯與陽台，至少選一項。`]).replace("<details", open ? "<details open" : "<details");
}
