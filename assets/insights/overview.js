/* 使用者行為總覽。每個「族群-期間」的數字由 Python 算好一次送來（rentwise/journey.py），切換時直接換一份。 */
const WEEK = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"], MARKET = "rw_conditions", MIN_LIFT = 5;
const whole = (v) => (Number.isInteger(v) ? N(v) : v.toFixed(1));
const about = (v) => (v < 10 ? v.toFixed(1) : N(v));
const part = (a, b) => (b ? (a / b) * 100 : 0);
const pc = (a, b) => `${Math.round(part(a, b))}%`;
const dayOf = (start, i) => { const d = new Date(`${start}T00:00`); d.setDate(d.getDate() + i); return d; };
const short = (d) => `${d.getMonth() + 1}/${d.getDate()}`;
/* 最有效的放寬方式。只適用一小部分搜尋的不算，例如很少人要求開伙 */
const best = (d) => d.trouble.rows.find((r) => r.of >= d.trouble.steps[2] * .1);
const join = (a, b) => a + (a && /^\d/.test(b) ? " " : "") + b;          // 中文後面接數字時空一格

const whom = (D) => (D.real ? "體驗者" : "模擬使用者");

/* 主要發現：[結論, 補充…]。收藏的比例是這段期間搜尋過的所有人，第一次收藏的間數只看這段期間才開始使用的人，對象不同，分開寫 */
export function headline(D, d, period = "all") {
  const t = d.trouble, few = t.steps[2], top = best(d), start = d.flow[0], when = D.real ? "研究期間" : `近 ${period === "30" ? 30 : D.days} 天`;
  const said = start && d.flow[2] ? `${when}內，${Math.round(part(d.flow[2], start))}% 的${whom(D)}曾收藏房源` : `${when}內，還沒有${whom(D)}從搜尋走到收藏`;
  const first = d.first.n ? [`在這段期間開始使用並完成收藏的 ${N(d.first.n)} 人當中，第一次收藏時，瀏覽過的房源數中位數為 ${whole(d.first.homes)} 間。`] : [];
  if (!t.of) return [said, ...first, "目前沒有搜尋紀錄，無法計算找房困難。"];
  const base = part(t.steps[0], t.of), all = part(few, t.of), grown = all - base >= 1;
  return [said, ...first, `把搜尋條件放到目前的真實房源計算，${Math.round(base)}% 的搜尋不到 ${D.enough} 間${grown ? `；加上捷運和設備偏好後，增加為 ${Math.round(all)}%` : ""}。${top && top.share ? `放寬條件時以「${top.name}」最有效，適用的搜尋中有 ${top.share}% 可以達到 ${D.enough} 間。` : ""}`];
}

/* 從哪一步到哪一步減少最多：[前一步的位置, 減少幾人] */
export function biggest(flow) {
  const lost = flow.slice(1).map((v, i) => flow[i] - v), most = Math.max(...lost);
  return [lost.indexOf(most), most];
}

/* 改善方向：[觀察, 可以測試的做法, 需要留意, 怎麼驗證]。依數字決定，沒有依據就不列 */
export function advice(D, d) {
  const out = [], t = d.trouble, top = best(d), few = t.steps[2], [at, lost] = biggest(d.flow);
  if (few && top?.share) out.push([`${pc(few, t.of)} 的搜尋加上偏好後不到 ${D.enough} 間；放寬時以「${top.name}」最有效。`, `找房健檢目前在不到 ${D.asks} 間時提示，可以改成不到 ${D.enough} 間就提示，並直接寫出「${top.name}」能增加幾間。`, "提示可能太頻繁，影響瀏覽。", "比較調整前後，結果不足的人是否繼續查看房源。"]);
  if (d.first.n && d.first.homes >= 2) out.push([`有收藏的人，第一次收藏前通常看 ${whole(d.first.homes)} 間。`, `看過 ${Math.ceil(d.first.homes)} 間還沒收藏時，整理看過的房源有哪些共同條件，協助確認自己重視什麼。`, "可能過早干擾，要能略過。", "比較調整前後，第一次收藏前看過的房源數和收藏人數占比。"]);
  const todo = [["搜尋後沒有查看房源", "在清單直接顯示符合哪些條件，減少逐間點開確認。", "清單資訊太多，會不容易比較。"], ["看過房源後沒有收藏", "在詳細頁說明收藏可以比較費用、追蹤降價。", "不應該催促使用者收藏。"], ["收藏後沒有加入比較", "收藏滿兩間時，在收藏頁顯示比較入口。", "不是每個人都需要比較。"], ["比較後沒有前往原刊登", "在比較頁補上入住前費用和看房時要確認的事，並保留原刊登連結。", "最符合租得懂的定位，可以優先請真人評估。"]][at];
  if (lost) out.push([`從「${D.steps[at]}」到「${D.steps[at + 1]}」減少 ${N(lost)} 人，是減少最多的一步。`, todo[1], todo[2], `比較調整前後，從「${D.steps[at]}」走到「${D.steps[at + 1]}」的人數占比，並詢問沒有繼續的原因。`]);
  return out;
}

/* ---------- 畫面 ---------- */
export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".ins");
  if (!data || !root) return;
  const my = (root.my ??= { group: 0, period: "30", trend: "daily", want: "likes", kind: "租金" }), first = !root.childElementCount;
  my.data = data;
  if (data.real) my.period = "all";
  if (!data.groups.some((x) => x[0] === my.group)) my.group = 0;
  if (my.real !== data.real || first) { my.real = data.real; build(root, my); }
  if (first) { listen(root, my); tips(root); }
  draw(root, my);
}

const partHead = (title, text) => `<div class="part"><h2>${title}</h2><p>${text}</p></div>`;
function build(root, my) {
  const D = my.data;
  root.innerHTML = `<div class="bar" role="group" aria-label="篩選">${D.real ? "" : `<div><span>期間</span>${segment("period", my.period, [["30", "近 30 天"], ["all", `全部 ${D.days} 天`]])}</div>`}${D.groups.length ? `<label><span>族群</span><select><option value="0">全部使用者</option>${D.groups.map(([n, name]) => `<option value="${n}"${n === my.group ? " selected" : ""}>${name}</option>`).join("")}</select></label>` : ""}</div>
<div class="top"></div><div class="sum"></div><div class="blocks">
${figure("trend", "什麼時候找房", segment("trend", my.trend, [["daily", "每天人數"], ["dviews", "瀏覽次數"], ["hours", "造訪時段"]]))}
<section>${partHead("從搜尋到收藏", "依時間先後計算，做完前一步之後又做了下一步的人，才會算進去。")}${figure("flow", "多少人完成各步驟")}${figure("first", "第一次收藏前，看過幾間房源")}</section>
<section>${partHead("使用者在找什麼", "搜尋時填的條件，和個人設定的偏好。")}${figure("want", "哪些條件最常被使用", segment("want", my.want, [["likes", "捷運與設備"], ["areas", "行政區"], ["kinds", "房型"], ["rents", "月租上限"]]))}${figure("homes", "哪些房源容易被瀏覽、收藏與比較", segment("kind", my.kind, ["租金", "房型", "捷運", "設備"].map((x) => [x, x])))}</section>
<section class="hard">${partHead("哪些條件容易找不到足夠的房子", `把每次搜尋放到目前的 ${N(D.homes)} 則真實房源重算。不到 ${D.enough} 間就算結果不足，和<button type="button" class="plain" data-go>市場條件分析</button>用同一個門檻。`)}${figure("steps", "加上偏好後，結果不足的搜尋變多少")}${figure("relax", "放寬哪一項最有用：使用者的搜尋和市場試算是否一致")}${figure("pairs", "最常找不到足夠房源的搜尋")}</section></div><div class="end"></div>`;
}

function market(m) {          // 帶著條件到市場條件分析。先用選單的連結換頁，不重新載入
  try { if (m) sessionStorage.setItem(MARKET, JSON.stringify({ city: "pick", walk: 0, lift: false, balc: false, ...m })); } catch { /* 瀏覽器不給存，就用原本的條件 */ }
  const link = document.querySelector('[data-testid="stSidebar"] a[href$="conditions"]');
  if (link) link.click(); else location.href = "conditions";
}

function listen(root, my) {
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button"), d = b?.dataset;
    if (!b) return;
    if (d.set) {
      my[d.set] = d.v;
      root.querySelectorAll(`[data-set="${d.set}"]`).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      draw(root, my);
    } else if ("table" in d) toggleTable(b);
    else if ("go" in d) market(d.go ? JSON.parse(d.go) : null);
  });
  root.addEventListener("change", (e) => { if (e.target.tagName === "SELECT") { my.group = +e.target.value; draw(root, my); } });
  let width = root.clientWidth;
  new ResizeObserver(() => {
    if (!root.clientWidth || Math.abs(root.clientWidth - width) < 2) return;
    width = root.clientWidth;
    clearTimeout(my.later);
    my.later = setTimeout(() => draw(root, my), 80);
  }).observe(root);
}

function draw(root, my) {
  const D = my.data, d = D.parts[`${my.group}-${my.period}`], blocks = root.querySelector(".blocks"), end = root.querySelector(".end");
  blocks.hidden = end.hidden = !d;
  if (!d) { root.querySelector(".top").innerHTML = nothing("這段期間沒有使用紀錄，換一段期間試試。"); root.querySelector(".sum").innerHTML = ""; return; }
  const who = D.real ? "真人研究" : "模擬使用者", src = `${who}，${N(d.people)} 人`, open = root.querySelector(".how")?.open;
  root.querySelector(".top").innerHTML = finding(...headline(D, d, my.period));
  root.querySelector(".sum").innerHTML = totals(d, my.period);
  put(root, "trend", (w) => (my.trend === "hours" ? hours(w, d, src) : trend(w, d, my.trend, src)));
  put(root, "flow", (w) => path(w, D, d, src));
  put(root, "first", (w) => before(w, D, d, who));
  put(root, "want", (w) => want(w, D, d, my.want, src));
  put(root, "homes", () => homes(D, d, my.kind, src));
  const both = `${who}的搜尋 × 真實房源`;
  put(root, "steps", (w) => steps(w, D, d, both));
  put(root, "relax", (w) => relaxed(w, D, d, who));
  put(root, "pairs", () => pairs(D, d, both));
  end.innerHTML = ending(D, d, who).replace("<details", open ? "<details open" : "<details");
}

function totals(d, period) {
  const one = (name, v, unit, more) => `<div><dt>${name}</dt><dd><b>${v}</b> ${unit}</dd><p>${more}</p></div>`;
  return `<dl class="kpis">${one("使用人數", N(d.people), "位", `造訪中位數 ${whole(d.visits[1])} 次`)}${one("每人查看房源", whole(d.homes[1]), "間", `中位數；平均 ${d.homes[0]} 間`)}${one("每人搜尋", whole(d.searches[1]), "次", `中位數；平均 ${d.searches[0]} 次`)}${one("每間瀏覽時間", d.seconds === null ? "–" : N(d.seconds), "秒", "中位數；超過 10 分鐘的不計")}</dl>`;
}

function trend(w, d, mode, src) {
  const v = d[mode], unit = mode === "daily" ? "人" : "次", most = Math.max(1, ...v), step = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].find((s) => most / s <= 4.5) ?? 5000, top = Math.ceil(most / step) * step, left = 48, gap = (w - left - 14) / Math.max(1, v.length - 1), x = (i) => left + i * gap, y = (n) => 200 - (n / top) * 176;
  let s = "", hit = "";
  for (let n = 0; n <= top; n += step) s += L(left, y(n), w, y(n)) + T(left - 10, y(n) + 5, N(n), "end");
  const every = Math.ceil(v.length / Math.max(3, Math.floor(w / 110)));
  v.forEach((n, i) => {
    const day = dayOf(d.start, i), a = Math.max(left, x(i) - gap / 2), b = Math.min(w, x(i) + gap / 2);
    if ([0, 6].includes(day.getDay())) s = `<rect x="${a}" y="24" width="${b - a}" height="176" fill="#edf3f8"/>` + s;
    if (i % every === 0 && x(i) < w - 24) s += T(x(i), 224, short(day), i ? "middle" : "start");
    hit += `<rect x="${a}" y="14" width="${b - a}" height="190" fill="transparent" data-tip="${N(n)} ${unit}|${short(day)} ${WEEK[(day.getDay() + 6) % 7]}"/>`;
  });
  const line = v.map((n, i) => `${x(i).toFixed(1)},${y(n).toFixed(1)}`).join("L"), peak = v.indexOf(most), mean = (list) => (list.length ? list.reduce((a, b) => a + b, 0) / list.length : 0);
  const off = v.filter((_, i) => [0, 6].includes(dayOf(d.start, i).getDay())), work = v.filter((_, i) => ![0, 6].includes(dayOf(d.start, i).getDay()));
  s += `<path d="M${line}L${x(v.length - 1)},200L${left},200Z" fill="${C.main}" opacity=".08"/><path d="M${line}" fill="none" stroke="${C.main}" stroke-width="2" stroke-linejoin="round"/><circle cx="${x(peak)}" cy="${y(most)}" r="5" fill="${C.warm}" stroke="#fff" stroke-width="2"/>` + T(Math.min(w - 44, Math.max(left + 44, x(peak))), y(most) - 11, `最高 ${N(most)}`, "middle", "b", HALO) + hit;
  return { svg: legend(["#dfe9f2", "週末"]) + svg(w, 232, s, mode === "daily" ? "每天使用人數" : "每天瀏覽次數"), src, unit: mode === "daily" ? "人，同一人當天只算一次" : "次，開啟房源詳細頁", table: rows(["日期", unit === "人" ? "人數" : "次數"], v.map((n, i) => [`${short(dayOf(d.start, i))} ${WEEK[(dayOf(d.start, i).getDay() + 6) % 7]}`, N(n)])),
    say: off.length && work.length ? `週末平均每天 ${about(mean(off))} ${unit}，平日 ${about(mean(work))} ${unit}。` : `平均每天 ${about(mean(v))} ${unit}。` };
}

function hours(w, d, src) {
  const left = 48, col = (w - left) / 12, most = Math.max(1, ...d.hours.flat()), blend = (t) => `rgb(${[[241, 246, 250], [43, 79, 124]].reduce((a, b) => a.map((v, i) => Math.round(v + (b[i] - v) * t))).join(",")})`;
  let s = "", at = [0, 0];
  d.hours.forEach((r, i) => { s += T(left - 10, i * 28 + 19, WEEK[i], "end"); r.forEach((v, j) => { if (v === most) at = [i, j]; s += B(left + j * col + 1, i * 28 + 1, col - 2, 26, blend(v / most), `${N(v)} 次|${WEEK[i]} ${j * 2}:00–${j * 2 + 2}:00`); }); });
  for (let j = 0; j < 12; j += w > 460 ? 2 : 4) s += T(left + j * col, 216, `${j * 2} 時`);
  return { svg: svg(w, 224, s, "各時段造訪次數"), say: `${WEEK[at[0]]} ${at[1] * 2} 點到 ${at[1] * 2 + 2} 點最多，共 ${N(most)} 次。`, src, unit: "造訪次數，顏色越深越多", table: rows(["", ...Array.from({ length: 12 }, (_, j) => `${j * 2} 時`)], d.hours.map((r, i) => [WEEK[i], ...r])) };
}

function path(w, D, d, src) {
  const v = d.flow, n = v.length, base = Math.max(1, v[0]), [at, lost] = biggest(v), narrow = w < 640;
  let s = "", high;
  if (narrow) {
    high = n * 62 - 14;
    v.forEach((p, i) => { const y = i * 62; s += T(0, y + 15, D.steps[i], "start", "k") + T(w, y + 15, `${N(p)} 人，${pc(p, base)}`, "end", "b") + B(0, y + 23, w, 14, "#eaf1f7", `${N(p)} 人|${D.steps[i]}`) + B(0, y + 23, part(p, base) / 100 * w, 14, i === at + 1 ? C.warm : C.main, `${N(p)} 人|${D.steps[i]}，占搜尋過的人 ${pc(p, base)}`); });
  } else {
    high = 222;
    const col = w / n, wide = Math.min(118, col * .56), h = (p) => (p / base) * 130;
    v.forEach((p, i) => {
      const x = i * col, y = 82;
      if (i < n - 1) {
        const next = (i + 1) * col, a = h(p) / 2, b = h(v[i + 1]) / 2, big = i === at && lost;
        s += `<path d="M${x + wide},${y - a}L${next},${y - b}L${next},${y + b}L${x + wide},${y + a}Z" fill="${big ? "#f6dfc8" : "#dfe9f2"}"/>` + T(x + wide + (col - wide) / 2, y + 5, p === v[i + 1] ? "0" : `−${N(p - v[i + 1])}`, "middle", big ? "b" : "", big ? "fill:#8a4510" : "");
      }
      s += B(x, y - h(p) / 2, wide, Math.max(2, h(p)), C.main, `${N(p)} 人|${D.steps[i]}，占搜尋過的人 ${pc(p, base)}`) + T(x, 180, D.steps[i], "start", "b") + T(x, 202, `${N(p)} 人，${pc(p, base)}`);
    });
  }
  return { svg: svg(w, high, s, "找房行為流程"), src, unit: "人，百分比以搜尋過的人計算", table: rows(["步驟", "人數", "占搜尋過的人", "占前一步"], v.map((p, i) => [D.steps[i], N(p), P(part(p, base)), i ? P(part(p, v[i - 1])) : "–"])),
    say: lost ? `從「${D.steps[at]}」到「${D.steps[at + 1]}」減少最多，共 ${N(lost)} 人。沒有繼續的原因沒有記錄，可能是資訊已經足夠，也可能是還有疑問。` : "目前每一步的人數都相同。" };
}

function before(w, D, d, who) {
  const f = d.first, src = `${who}，這段期間開始使用且收藏過的 ${N(f.n)} 人`;
  if (!f.n) return { svg: nothing("這段期間開始使用的人，還沒有收藏房源。") };
  const most = Math.max(1, ...f.bars.map((x) => x[1])), col = w / f.bars.length, y = (v) => 24 + (1 - v / most) * 130, mid = f.bars.findIndex(([name]) => { const [a, b] = name.replace("+", "–1e9").split("–").map(Number); return f.homes >= a && Math.floor(f.homes) <= (b || a); });
  let s = L(0, 154, w, 154);
  f.bars.forEach(([name, v], i) => { s += B(i * col + 2, y(v), col - 4, Math.max(v ? 2 : 0, 154 - y(v)), i === mid ? C.warm : C.main, `${N(v)} 人|看過 ${name} 間後第一次收藏`) + (w > 560 || i === mid ? T((i + .5) * col, y(v) - 7, N(v), "middle", i === mid ? "b" : "") : "") + (w > 560 || i < 10 && i % 3 === 0 || i === f.bars.length - 1 ? T((i + .5) * col, 176, name, i === f.bars.length - 1 && w <= 560 ? "end" : "middle") : ""); });
  return { svg: legend([C.warm, "中位數所在"]) + svg(w, 184, s, "第一次收藏前看過的房源數"), src, unit: "人；橫軸為看過的不同房源數", table: rows(["看過幾間", "人數", "占比"], f.bars.map(([name, v]) => [name, N(v), P(part(v, f.n))])),
    say: `中位數為看過 ${whole(f.homes)} 間、搜尋 ${whole(f.searches)} 次，發生在第 ${whole(f.visits)} 次造訪。另有 ${N(d.new - f.n)} 人在這段期間開始使用，但還沒有收藏，不在圖中。` };
}

/* 一排一項的長條，數字寫在右邊 */
function bars(w, list, tip, tail) {
  const left = Math.min(150, Math.max(...list.map((x) => x[0].length)) * 15 + 14), most = Math.max(1, ...list.map((x) => x[1])), room = w - left - 112;
  return list.map(([name, v], i) => { const y = i * 34 + 4, wide = (v / most) * room; return T(left - 12, y + 16, name, "end", "k") + B(left, y + 4, Math.max(2, wide), 15, i === 0 ? C.main : "#85a9ca", tip(name, v)) + T(left + wide + 10, y + 17, tail(v), "start", "b"); }).join("");
}

function want(w, D, d, mode, src) {
  const x = d.wanted, given = mode === "likes" ? [...x.likes, ...(D.real ? x.used : [])] : x[mode], ordered = mode === "rents", list = ordered ? given : [...given].sort((a, b) => b[1] - a[1]), top = [...list].sort((a, b) => b[1] - a[1])[0];
  if (!top || !top[1]) return { svg: nothing("這些人都沒有設定捷運或設備偏好。") };
  let body = bars(w, list, (name, v) => `${N(v)} 人|${name}，占 ${pc(v, x.people)}`, (v) => `${pc(v, x.people)}，${N(v)} 人`);
  if (ordered) body = body.replaceAll(C.main, "#85a9ca").replace(new RegExp(`fill="#85a9ca" data-tip="${N(top[1])} 人\\|${top[0].replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`), (m) => m.replace("#85a9ca", C.main));
  const say = { likes: `${top[0]}最多，有 ${pc(top[1], x.people)} 的人設定。${D.real ? "" : "模擬使用者的每次搜尋都固定填地區、房型和月租三項，所以這裡只比較捷運和設備偏好。"}`, areas: `${top[0]}最多，有 ${pc(top[1], x.people)} 的人搜尋過。${x.areaCount > list.length ? `共搜尋過 ${x.areaCount} 個行政區，圖中列出前 ${list.length} 個。` : ""}`, kinds: `${top[0]}最多，有 ${pc(top[1], x.people)} 的人搜尋過。`, rents: `${join("月租上限以", top[0])}最多，有 ${pc(top[1], x.people)} 的人搜尋過。` }[mode];
  return { svg: svg(w, list.length * 34 + 6, body, "條件使用人數"), src, say, unit: "人，同一人可以有多項，占比相加會超過 100%", table: rows(["條件", "人數", "占比"], list.map(([n, v]) => [n, N(v), P(part(v, x.people))])) };
}

function homes(D, d, kind, src) {
  const list = d.kinds[kind];
  if (!list.length) return { svg: nothing("瀏覽紀錄不足，暫時無法計算可靠的比例。") };
  const top = [2, 3, 4].map((i) => Math.max(1, ...list.map((r) => Math.max(r[i], i === 2 ? r[1] : 0)))), cell = (r, i, mark) => `<td><b>${r[i].toFixed(1)}%</b><span class="kindbar"><i style="width:${(r[i] / top[i - 2]) * 100}%"></i>${mark ? `<u style="left:${(r[1] / top[0]) * 100}%"></u>` : ""}</span></td>`;
  const lift = [...list].sort((a, b) => b[2] - b[1] - (a[2] - a[1]))[0], save = [...list].sort((a, b) => b[3] - a[3])[0], least = [...list].sort((a, b) => a[3] - b[3])[0], gap = save[3] - least[3], place = kind === "捷運" ? "步行到捷運" : kind === "設備" ? "有列出" : kind === "租金" ? "月租" : "";
  const told = lift[2] - lift[1] >= MIN_LIFT ? `${join(place, lift[0])}的房源占目前刊登的 ${P(lift[1])}，卻占瀏覽的 ${P(lift[2])}，最容易被查看。` : "各類房源的瀏覽占比和刊登占比接近。";
  return { svg: legend([C.main, "使用者的操作"], ["", "占目前刊登的比例", "l"]) + `<div class="tab liked"><table><thead><tr><th scope="col">${kind}</th><th scope="col">瀏覽占比</th><th scope="col">收藏率</th><th scope="col">比較率</th></tr></thead><tbody>${list.map((r) => `<tr><td>${r[0]}</td>${cell(r, 2, true)}${cell(r, 3)}${cell(r, 4)}</tr>`).join("")}</tbody></table></div>`,
    say: `${told}${list.length > 1 ? (gap >= 1 ? `收藏率以${join(place, save[0])}最高，為 ${P(save[3])}；最低的是${join(place, least[0])}，為 ${P(least[3])}。` : "各類房源的收藏率相差不到 1 個百分點。") : ""}${kind === "設備" ? "一間房源可以有多項設備，沒有列出不代表沒有。" : ""}`,
    src: `${src}，共 ${N(d.pairs)} 筆「每人看過的每間房源」`, unit: "%；三欄長條的比例尺不同", table: rows([kind, "占目前刊登", "占瀏覽", "收藏率", "比較率", "看過的筆數"], list.map((r) => [r[0], ...r.slice(1, 5).map((v) => P(v)), N(r[5])])) };
}

function steps(w, D, d, src) {
  const t = d.trouble;
  if (!t.of) return { svg: nothing("目前沒有搜尋紀錄。") };
  const names = ["只看地區、房型、月租", "加上捷運距離偏好", "再加上設備偏好"], narrow = w < 560, left = narrow ? 0 : 190, step = narrow ? 58 : 44, room = w - left - 4;
  let s = "";
  t.steps.forEach((v, i) => { const y = i * step + (narrow ? 22 : 6), wide = (v / t.of) * room; s += (narrow ? T(0, y - 6, names[i], "start", "k") : T(left - 14, y + 17, names[i], "end", "k")) + B(left, y, room, 24, "#eaf1f7", `${N(t.of - v)} 種|${names[i]}，達到 ${D.enough} 間`) + B(left, y, wide, 24, i === 2 ? C.warm : C.main, `${N(v)} 種|${names[i]}，不到 ${D.enough} 間`) + T(left + wide + 10, y + 17, `${pc(v, t.of)}，${N(v)} 種`, "start", "b"); });
  return { svg: legend([C.main, `不到 ${D.enough} 間`], ["#eaf1f7", `達到 ${D.enough} 間`]) + svg(w, 3 * step, s, "結果不足的搜尋占比"), src: `${src}，${N(t.of)} 種搜尋`, unit: "種，同一人重複搜尋相同條件只算一種", table: rows(["計入的條件", `不到 ${D.enough} 間`, "占比"], t.steps.map((v, i) => [names[i], N(v), P(part(v, t.of))])),
    say: `只看基本條件時，${pc(t.steps[0], t.of)} 的搜尋結果不足；加上捷運和設備後為 ${pc(t.steps[2], t.of)}，其中 ${N(t.none)} 種一間都沒有。` };
}

function relaxed(w, D, d, who) {
  const list = d.trouble.rows, known = Object.fromEntries(D.market.rows.map((r) => [r.name, r]));
  if (!list.length) return { svg: nothing(d.trouble.steps[2] ? `每種放寬方式適用的搜尋都不到 ${D.least} 種，樣本太少，不列出。` : "沒有結果不足的搜尋。") };
  const narrow = w < 600, left = narrow ? 8 : 168, right = narrow ? 14 : 24, step = narrow ? 62 : 48, x = (v) => left + (v / 100) * (w - left - right), high = list.length * step;
  let s = [0, 25, 50, 75, 100].map((v) => L(x(v), 0, x(v), high) + T(x(v), high + 20, `${v}%`, v === 0 ? "start" : v === 100 ? "end" : "middle")).join("");
  list.forEach((r, i) => {
    const y = i * step + (narrow ? 42 : 24), m = known[r.name], near = m && Math.abs(m.share - r.share) < 7, right = !m || r.share >= m.share;
    s += (narrow ? T(0, y - 18, `${r.name}　<tspan fill="${C.soft}">適用 ${N(r.of)} 種</tspan>`, "start", "k") : T(left - 16, y - 3, r.name, "end", "k") + T(left - 16, y + 17, `適用 ${N(r.of)} 種`, "end")) + (m ? L(x(m.share), y, x(r.share), y, C.light, 4) + O(x(m.share), y, C.green, `${m.share}%|${r.name}\n市場試算，適用 ${m.of} 種情境`) : "") + O(x(r.share), y, C.main, `${r.share}%|${r.name}\n${who}的搜尋，適用 ${N(r.of)} 種\n增加間數的中位數為 ${r.more} 間`)
      + T(x(r.share) + (right ? 13 : -13), y + 5, `${r.share}%`, right ? "start" : "end", "b", HALO) + (m && m.share !== r.share ? T(x(m.share) + (right ? -13 : 13), y + 5, `${m.share}%`, right ? "end" : "start", "", HALO) : "");
  });
  const both = list.filter((r) => known[r.name]), mine = both.slice(0, 2).map((r) => r.name), theirs = both.map((r) => known[r.name]).sort((a, b) => b.share - a.share).slice(0, 2).map((r) => r.name), same = mine.length === 2 && mine.every((n) => theirs.includes(n));
  const [one, two] = both.slice(0, 2).sort((a, b) => a.of - b.of), scope = two && one.of !== two.of ? `各方式的適用範圍不同：「${one.name}」只適用 ${N(one.of)} 種搜尋，「${two.name}」適用 ${N(two.of)} 種，達到 ${D.enough} 間的分別有 ${N(one.done)} 種和 ${N(two.done)} 種。因此不能只看成功比例，就判定哪一種方法全面較好。` : "每種方式只計算適用的搜尋，不能只看成功比例就判定哪一種全面較好。";
  return { svg: legend([C.main, `${who}的搜尋`, "o"], [C.green, "市場條件分析的試算", "o"]) + svg(w, high + 26, s, "兩種算法的比較"), src: `${who}的搜尋與真實房源；市場試算為 ${D.market.all} 種套房情境`, unit: `原本不到 ${D.enough} 間、放寬後達到 ${D.enough} 間的占比`,
    say: `${same ? (mine.includes("不限電梯") && mine.includes("加入相鄰行政區") ? `將${whom(D)}的搜尋條件套用至真實房源後，放寬電梯限制與擴大搜尋區域，仍是增加房源選擇最有效的兩種方式。` : `將${whom(D)}的搜尋條件套用至真實房源後，兩邊最有效的都是「${mine[0]}」和「${mine[1]}」。`) : `這群人以「${list[0].name}」最有效，市場試算則是「${theirs[0] ?? "–"}」，兩邊不完全相同，因為搜尋的地區、房型和預算不同。`}市場試算只看套房，這裡包含所有房型。</p><p>${scope}`,
    table: rows(["放寬方式", "適用搜尋", `達到 ${D.enough} 間`, "占比", "增加間數中位數", "市場試算"], list.map((r) => [r.name, N(r.of), N(r.done), `${r.share}%`, `${r.more} 間`, known[r.name] ? `${known[r.name].share}%` : "未試算"])) };
}

function pairs(D, d, src) {
  const list = d.trouble.hard;
  if (!list.length) return { svg: nothing(`沒有一種「行政區＋房型」同時達到 ${D.least} 種搜尋且結果不足，樣本太少，不列出。`) };
  const [a, k, n, few, budget, now, mid] = list[0], lead = few === n ? "皆" : `中有 ${N(few)} 種`;
  return { svg: `<div class="pairs">${list.map(([a, k, n, few, budget, now, mid]) => `<button type="button" data-go='${JSON.stringify({ budget, kinds: [k], areas: [a] })}'><b>${D.areas[a]}・${D.kinds[k]}</b><span class="m"><small>加入個人偏好後</small>${N(n)} 種搜尋條件${few === n ? "皆" : `中，${N(few)} 種`}不足 ${D.enough} 間<small>房源數中位數 ${whole(mid)} 間</small></span><span class="m"><small>基本條件範例，尚未套用個人偏好</small>月租 ${N(budget)} 元以下，共有 ${N(now)} 間</span><span class="do">查看基本條件的市場供給 →</span></button>`).join("")}</div>`,
    src, unit: `每種組合至少 ${D.least} 種搜尋才列出`, say: `${D.areas[a]}的${D.kinds[k]}最容易結果不足：加入個人偏好後，${N(n)} 種搜尋條件${lead}不足 ${D.enough} 間，中位數為 ${whole(mid)} 間。${now >= D.enough ? `只看月租 ${N(budget)} 元以下則有 ${N(now)} 間，差距來自捷運和設備偏好。` : `只看月租 ${N(budget)} 元以下，本來就只有 ${N(now)} 間。`}點選任一項，會帶著地區、房型和月租到市場條件分析。` };
}

function ending(D, d, who) {
  const t = d.trouble, list = advice(D, d), rate = part(d.saved, d.pairs);
  return (list.length ? `<section class="todo"><h2>RentWise 可以如何改善</h2><p>${D.real ? "人數較少，以下是待驗證的研究建議，目前沒有改動網站。" : "以下是研究建議，由模擬使用者的數字推得，目前沒有改動網站。之後會請真人體驗者評估是否有幫助。"}</p>${rows(["觀察", "可以測試的做法", "需要留意", "怎麼驗證"], list)}</section>` : "")
    + reading([`${N(d.flow[0])} 位搜尋過的人中，${pc(d.flow[2], d.flow[0])} 曾收藏房源；而每人看過的房源中，${P(rate)} 被收藏。前者以人計算，後者以房源計算，不能互相比較。`, ...(t.of ? [`${pc(t.steps[0], t.of)} 的搜尋只看基本條件就不足 ${D.enough} 間，加上偏好後為 ${pc(t.steps[2], t.of)}。`] : [])],
      [D.real ? "體驗者人數較少，且依照研究流程操作，不能代表一般租客。" : "使用者的偏好和操作由模擬設定產生，不能當作真實租客的習慣或需求。真實的只有房源供給。", "收藏率較高不代表條件就是原因，例如離捷運近的房源也可能較新。", "結果不足是用目前的房源重算，不是使用者當時看到的數量。"])
    + method([`找房流程依時間先後計算：先搜尋，之後查看房源，之後收藏，依此類推。沒有按照順序的操作不計入。`, "第一次收藏前看過的房源數，只看這段期間才開始使用的人，同一間只算一次，包含收藏的那一間。", "收藏率和比較率以每人看過的每間房源計算；筆數不到 30 的類別不列出。", `找房困難使用搜尋的地區、房型與月租，再加上${D.real ? "搜尋或偏好中的" : "偏好設定中的"}捷運步行距離，以及電梯、陽台、可養寵物、可開伙。沒有步行距離資料的房源，不計入有捷運限制的搜尋。`, `使用 ${N(D.homes)} 則真實房源，排除社會住宅和開價已扣除補助的刊登，和市場條件分析相同。`, `${D.enough} 間是找房頁一頁的數量，少於這個數量就當作結果不足。這是本研究自訂的門檻。`]);
}
