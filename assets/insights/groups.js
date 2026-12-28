/* 租屋族群分析。各群的數字由 Python 算好（rentwise/groups.py），這裡負責寫結論和畫圖。 */
const COLUMNS = [["租金預算", "預算"], ["平均瀏覽坪數", "坪數"], ["到捷運步行公尺", "離捷運距離"], ["看有電梯的比例", "電梯"], ["看有陽台的比例", "陽台"], ["看可養寵物的比例", "可養寵物"], ["平均瀏覽秒數", "瀏覽時間"], ["收藏比例", "收藏率"], ["比較次數", "比較次數"]];
const LAYERS = [["只看地區、房型和月租就不足", C.main], ["加上捷運距離後才不足", "#85a9ca"], ["再加上設備和寵物後才不足", C.warm]];
const STUCK = ["地區、房型和月租", "捷運距離", "設備和寵物條件"], PET = "看可養寵物的比例", NO_PET = "不限寵物", MORE = ["#6d7885", "#8a5a3c"];
const TRAIT = { "租金預算": ["預算較高", "預算較低"], "平均瀏覽坪數": ["看的坪數較大", "看的坪數較小"], "到捷運步行公尺": ["離捷運較遠", "離捷運較近"], "看有電梯的比例": ["常看有電梯", "較少看有電梯"], "看有陽台的比例": ["常看有陽台", "較少看有陽台"], "看可養寵物的比例": ["常看可養寵物", "較少看可養寵物"], "平均瀏覽秒數": ["瀏覽較久", "瀏覽較快"], "收藏比例": ["較常收藏", "較少收藏"], "比較次數": ["較常比較", "較少比較"] };
const HIGH = [125, 170, 218], LOW = [226, 170, 100], rgb = (c) => `rgb(${c.join()})`;
const called = (g) => `「${g.name}」`;
const amount = (f, v) => (f === "租金預算" || f === "平均瀏覽租金" ? `${N(v)} 元` : f === "平均瀏覽坪數" ? `${v.toFixed(1)} 坪` : f === "到捷運步行公尺" ? `${N(v)} 公尺` : f === "平均瀏覽秒數" ? `${N(v)} 秒` : f === "比較次數" ? `${v.toFixed(1)} 次` : P(v * 100, 0));
const who = (D) => (D.real ? "體驗者" : "模擬使用者");

/* 不足 12 間的搜尋，分成哪一層條件造成：[基本條件, 捷運, 設備]，單位是占全部搜尋的 %。先取整數再相減，加起來才會等於總數 */
export function layers(g) {
  const t = g.trouble, at = t.steps.map((v) => Math.round(part(v, t.of)));
  return [at[0], at[1] - at[0], at[2] - at[1]];
}
const few = (g) => Math.round(part(g.trouble.steps[2], g.trouble.of));
export const stuck = (g) => { const v = layers(g); return few(g) ? v.indexOf(Math.max(...v)) : -1; };
/* 最有效的放寬方式。寵物通常不能放寬，所以不拿來當建議；只適用一小部分搜尋的也不算 */
export const way = (g) => g.trouble.rows.find((r) => r.name !== NO_PET && r.of >= g.trouble.steps[2] * .1);
const traits = (g, n = 2) => COLUMNS.map(([f, name]) => [f, name, g.sd[f]]).sort((a, b) => Math.abs(b[2]) - Math.abs(a[2])).slice(0, n);

/* 主要發現：[結論, 補充…] */
export function headline(D) {
  const known = D.groups.filter((g) => g.trouble.of), hard = [...known].sort((a, b) => few(b) - few(a))[0];
  const origin = D.real ? "" : `族群來自模擬資料。模擬時預設了 ${D.test.types.length} 種租客類型，因此這裡驗證的是 K-Means 能不能認出資料裡原有的結構，不代表台灣的租客就是這 ${D.groups.length} 種人。`;
  if (!hard || !few(hard)) return [`${N(D.n)} 位${who(D)}分成 ${D.groups.length} 群，目前都找得到足夠的房源`, origin];
  const by = STUCK.map((text, i) => [text, known.filter((g) => stuck(g) === i)]).filter((x) => x[1].length);
  return [`${who(D)}中，${called(hard)}的族群最難找到足夠房源，${few(hard)}% 的搜尋不到 ${D.enough} 間`,
    `${by.length > 1 ? "各群遇到的困難不同：" : ""}${by.map(([text, list]) => `${list.map(called).join("和")}主要受限於${text}`).join("；")}。`, origin];
}

/* 個人化服務建議：[族群, 觀察, 現有功能, 可以測試的做法, 需要留意]。依困難的來源決定 */
export function advice(D) {
  return D.groups.filter((g) => g.trouble.of && few(g)).map((g) => {
    const at = stuck(g), top = way(g), best = top?.share ? `「${top.name}」` : "", v = layers(g), pet = traits(g, 1)[0][0] === PET && g.sd[PET] > 0;
    const seen = at === 0 ? `${v[0]}% 的搜尋，只看地區、房型和月租就不到 ${D.enough} 間。` : `只看基本條件有 ${v[0]}% 不足，加上${pet ? "寵物等" : ""}偏好後增加為 ${few(g)}%。`;
    const [now, test, care] = at === 0 ? ["每月總支出估算、租屋補貼標示。", `找房健檢先比較${best || "其他地區與房型"}能增加幾間，再談預算。`, "不要預設使用者能提高預算。"]
      : at === 1 ? ["步行時間篩選、地圖上的捷運站。", "並排顯示步行 10 分鐘和 15 分鐘的房源數與月租，由使用者決定。", "多走一段路不一定適合每個人，例如常晚歸的人。"]
        : pet ? ["可養寵物篩選、詳細頁的「尚待確認的資訊」。", `保留寵物條件，先比較${best || "其他條件"}能增加幾間。`, "刊登沒有註明，不代表不能養，仍要向房東確認。"]
          : ["設備篩選、房源比較。", `請使用者選出一定要有的設備，再比較${best || "放寬其他設備"}能增加幾間。`, "刊登沒有寫陽台，不代表沒有陽台。"];
    return [g, seen, now, test, care];
  });
}

/* ---------- 畫面 ---------- */
export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".ins");
  if (!data || !root) return;
  const first = !root.childElementCount, my = (root.my ??= { group: 0, as: "sd", k: data.best, axis: 0 });
  my.data = data;
  if (!data.groups.some((g) => g.id === my.group)) my.group = 0;
  if (first) { build(root, my); listen(root, my); tips(root); }
  draw(root, my);
}

const partHead = (title, text) => `<div class="part"><h2>${title}</h2><p>${text}</p></div>`;
const dot = (g) => `<i class="dot" style="background:${g.color}"></i>`;
function build(root, my) {
  const D = my.data, ks = Object.keys(D.test.k);
  root.innerHTML = `${finding(...headline(D))}<div class="blocks">
<section>${partHead("分群結果", `${N(D.all)} 位${who(D)}中，${N(D.n)} 位看過至少 ${D.least} 間不同房源，納入分群。點選一群，下面的圖會一起標示。`)}<div class="clans">${D.groups.map((g) => `<button type="button" data-group="${g.id}" aria-pressed="false"><span class="name">${dot(g)}${g.name}</span><span class="many"><b>${pc(g.n, D.n)}</b> ${N(g.n)} 人</span><span class="trait">${traits(g).map(([f, , v]) => TRAIT[f][v > 0 ? 0 : 1]).join("、")}</span></button>`).join("")}</div>${figure("who", "每一群的代表條件")}</section>
<section>${partHead("各群重視什麼", "從看過的房源推得，不是直接詢問使用者的結果。")}${figure("likes", "族群偏好比較", segment("as", my.as, [["sd", "和平均的差距"], ["mean", "實際平均值"]]))}</section>
<section class="hard">${partHead("各群遇到的找房困難", `把每一群的搜尋放到目前的 ${N(D.homes)} 則真實房源重算，不到 ${D.enough} 間就算結果不足。`)}${figure("hard", "找不到足夠房源，是哪一層條件造成的")}${figure("ways", "各群適用搜尋中，成功率最高的放寬方式")}${figure("why", "對照真實房源的供給")}</section>
<section>${partHead("K-Means 模型驗證", "分成幾群、分得清不清楚，以及和模擬設定是否一致。")}${figure("scale", "第 1 步　標準化：讓不同單位的特徵能在相同尺度下比較")}<div class="two">${figure("elbow", "第 2 步　手肘法：先找出範圍")}${figure("outline", "第 3 步　輪廓係數：在範圍內選擇")}</div><div class="two wide">${figure("flat", "第 4 步　PCA：把 10 項特徵畫成平面", segment("k", my.k, ks.map((k) => [k, `${k} 群`])))}${figure("load", "兩個軸各代表什麼", segment("axis", my.axis, [[0, "橫軸"], [1, "縱軸"]]))}</div>${D.test.types ? figure("types", "第 5 步　和模擬時的預設類型對照") : ""}</section></div><div class="end">${ending(D)}</div>`;
}

function listen(root, my) {
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button"), d = b?.dataset;
    if (!b) return;
    if (d.group) { my.group = my.group === +d.group ? 0 : +d.group; draw(root, my); }
    else if (d.set) {
      my[d.set] = d.v;
      root.querySelectorAll(`[data-set="${d.set}"]`).forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      draw(root, my);
    } else if ("table" in d) toggleTable(b);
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
  const D = my.data, src = `${who(D)}，${N(D.n)} 人`, both = `${who(D)}的搜尋 × 真實房源`;
  root.querySelectorAll("[data-group]").forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.group === my.group)));
  put(root, "who", () => people(D, my.group, src));
  put(root, "likes", (w) => likes(w, D, my, src));
  put(root, "hard", (w) => hard(w, D, my.group, both));
  put(root, "ways", () => ways(D, my.group, both));
  put(root, "why", () => why(D));
  put(root, "scale", () => scale(D, src));
  put(root, "elbow", (w) => tried(w, D, 1, D.elbow, "手肘位置", src));
  put(root, "outline", (w) => tried(w, D, 2, D.best, "採用", src));
  put(root, "flat", (w) => flat(w, D, my, src));
  put(root, "load", (w) => load(w, D, +my.axis, src));
  if (D.test.types) put(root, "types", (w) => types(w, D, my.group, src));
}
const pale = (g, sel) => (sel && g.id !== sel ? " dim" : "");

function people(D, sel, src) {
  const body = D.groups.map((g) => [g, `${N(g.mean["租金預算"])} 元`, g.kinds[0] ?? "–", g.areas.join("、") || "–", `${whole(g.homes)} 間`, g.seconds === null ? "–" : `${N(g.seconds)} 秒`]), titles = ["月租預算", "最常找的房型", "最常找的地區", "看過的房源", "每間瀏覽時間"];
  const long = [...D.groups].sort((a, b) => (b.seconds ?? 0) - (a.seconds ?? 0)), a = long[0], z = long.at(-1), same = new Set(D.groups.map((g) => [...g.areas].sort().join())).size === 1;
  return { svg: `<div class="tab who"><table><thead><tr><th scope="col">族群</th>${titles.map((x) => `<th scope="col">${x}</th>`).join("")}</tr></thead><tbody>${body.map(([g, ...v]) => `<tr class="${pale(g, sel)}"><td>${dot(g)}${g.name}</td>${v.map((x, i) => `<td data-name="${titles[i]}">${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`,
    say: `${a.seconds !== null && a.seconds !== z.seconds ? `${called(a)}每間看最久，中位數 ${N(a.seconds)} 秒；${called(z)}最短，為 ${N(z.seconds)} 秒。` : ""}${same ? `各群最常找的都是${D.groups[0].areas.join("和")}，地區不是分群的主要差別。` : ""}`, src, unit: "月租預算為平均值，看過的房源與瀏覽時間為中位數" };
}

function likes(w, D, my, src) {
  const narrow = w < 700, left = narrow ? 86 : 158, high = 40, list = D.groups, mix = (v) => { const k = Math.min(1, Math.abs(v) / 1.8), to = v >= 0 ? HIGH : LOW; return `rgb(${[243, 246, 248].map((a, i) => Math.round(a + (to[i] - a) * k)).join()})`; };
  const bare = (f, v) => (f === "租金預算" ? N(v) : amount(f, v).replace(/ .+$/, "")), text = (g, f) => (my.as === "sd" ? (Math.abs(g.sd[f]) < .05 ? "0" : signed(g.sd[f], 1)) : bare(f, g.mean[f]));
  const box = (g, [f, name], x, y, wide) => `<g${my.group && g.id !== my.group ? ' opacity=".35"' : ""}>${B(x + 1, y + 1, wide - 2, high - 2, mix(g.sd[f]), `${amount(f, g.mean[f])}|${g.name}\n${name}，和平均差 ${signed(g.sd[f], 1) || "0"} 個標準差`)}${T(x + wide / 2, y + 25, text(g, f), "middle", "", `pointer-events:none;fill:${C.ink}`)}</g>`;
  let s = "", tall;
  if (narrow) {
    const wide = (w - left) / list.length; tall = 28 + COLUMNS.length * high;
    s = list.map((g, i) => `<circle cx="${left + (i + .5) * wide}" cy="13" r="7" fill="${g.color}"/>`).join("") + COLUMNS.map((c, j) => T(left - 10, 28 + j * high + 25, c[1], "end", "k") + list.map((g, i) => box(g, c, left + i * wide, 28 + j * high, wide)).join("")).join("");
  } else {
    const wide = (w - left) / COLUMNS.length; tall = 28 + list.length * high;
    s = COLUMNS.map((c, j) => T(left + (j + .5) * wide, 18, c[1], "middle")).join("") + list.map((g, i) => `<circle cx="7" cy="${28 + (i + .5) * high}" r="6" fill="${g.color}"/>` + T(22, 28 + i * high + 25, g.name, "start", g.id === my.group ? "b" : "k") + COLUMNS.map((c, j) => box(g, c, left + j * wide, 28 + i * high, wide)).join("")).join("");
  }
  const g = list.find((x) => x.id === my.group), far = list.map((x) => [x, traits(x, 1)[0]]).sort((a, b) => Math.abs(b[1][2]) - Math.abs(a[1][2]))[0], low = Math.min(...list.map((x) => x.mean["收藏比例"])) * 100, top = Math.max(...list.map((x) => x.mean["收藏比例"])) * 100;
  return { svg: legend([rgb(HIGH), "高於平均"], [rgb(LOW), "低於平均"], ...(narrow ? list.map((x) => [x.color, x.name, "o"]) : [])) + svg(w, tall, s, "族群偏好比較"),
    say: g ? `${called(g)}和平均差距最大的是${traits(g).map(([f, name, v]) => `${name}（${amount(f, g.mean[f])}，平均為 ${amount(f, D.overall[f])}）`).join("和")}。` : `差距最大的是${called(far[0])}：${far[1][1]}為 ${amount(far[1][0], far[0].mean[far[1][0]])}，全體平均為 ${amount(far[1][0], D.overall[far[1][0]])}。${top - low < 3 ? `各群的收藏率相近，介於 ${P(low, 0)} 到 ${P(top, 0)}。差別在看哪些房源，不在收藏多寡。` : ""}`,
    src, unit: my.as === "sd" ? "和全體平均相差幾個標準差" : "元、坪、公尺、%、秒、次；電梯、陽台、寵物為看過的房源中有標示的占比", table: rows(["族群", ...COLUMNS.map((c) => c[1])], list.map((x) => [x.name, ...COLUMNS.map(([f]) => amount(f, x.mean[f]))])) };
}

function hard(w, D, sel, src) {
  const list = D.groups.filter((g) => g.trouble.of), narrow = w < 620;
  if (!list.length) return { svg: nothing("這些人都沒有搜尋紀錄。") };
  const left = narrow ? 0 : 164, step = narrow ? 66 : 50, top = Math.min(100, Math.ceil(Math.max(10, ...list.map(few)) / 10) * 10 + 5), room = w - left - (narrow ? 52 : 60);
  let s = "";
  list.forEach((g, i) => {
    const y = i * step + (narrow ? 26 : 8), v = layers(g);
    let x = left, row = narrow ? `<circle cx="7" cy="${y - 13}" r="6" fill="${g.color}"/>` + T(20, y - 8, g.name, "start", "k") : `<circle cx="7" cy="${y + 14}" r="6" fill="${g.color}"/>` + T(22, y + 19, g.name, "start", g.id === sel ? "b" : "k");
    v.forEach((n, j) => { const wide = (n / top) * room; if (n) row += B(x, y, Math.max(1, wide - 2), 28, LAYERS[j][1], `${n}%|${g.name}\n${LAYERS[j][0]}`) + (wide > 40 ? T(x + wide / 2 - 1, y + 19, `${n}%`, "middle", "", `pointer-events:none;fill:${j === 1 ? C.ink : "#fff"}`) : ""); x += wide; });
    s += `<g${sel && g.id !== sel ? ' opacity=".35"' : ""}>${row}${T(x + 8, y + 20, `${few(g)}%`, "start", "b")}</g>`;
  });
  const early = [...list].sort((a, b) => layers(b)[0] - layers(a)[0])[0], late = [...list].sort((a, b) => layers(b)[2] - layers(a)[2])[0];
  return { svg: legend(...LAYERS.map(([name, color]) => [color, name])) + svg(w, list.length * step, s, "各群結果不足的原因"), src, unit: `占該群全部搜尋的 %，粗體是不到 ${D.enough} 間的總和`,
    say: early === late ? `${called(early)}在基本條件和設備條件上，結果不足的比例都最高。` : `${called(early)}還沒加偏好，就有 ${layers(early)[0]}% 的搜尋不足；${called(late)}只看基本條件時僅 ${layers(late)[0]}% 不足，加上設備和寵物後多出 ${layers(late)[2]} 個百分點。需要的協助因此不同。`,
    table: rows(["族群", "搜尋數", ...LAYERS.map((x) => x[0]), `不到 ${D.enough} 間`], list.map((g) => [g.name, N(g.trouble.of), ...layers(g).map((v) => `${v}%`), `${few(g)}%`])) };
}

function ways(D, sel, src) {
  const list = D.groups.filter((g) => g.trouble.rows.length), shown = (g) => { const all = g.trouble.rows.slice(0, 4), best = way(g); return best && !all.includes(best) ? [...all.slice(0, 3), best] : all; };
  if (!list.length) return { svg: nothing("適用的搜尋太少，不列出。") };
  const same = list.filter((g) => way(g)?.name === way(list[0])?.name), others = list.filter((g) => !same.includes(g) && way(g)), pet = list.find((g) => g.trouble.rows.some((r) => r.name === NO_PET));
  return { svg: `<div class="ways">${list.map((g) => `<article class="${pale(g, sel)}"><h4>${dot(g)}${g.name}</h4><p>${N(g.trouble.steps[2])} 種搜尋結果不足</p><ul>${shown(g).map((r) => `<li${r === way(g) ? ' class="best"' : ""}><span>${r.name}<small>適用 ${N(r.of)} 種</small></span><i><u style="width:${r.share}%"></u></i><b>${r.share}%</b></li>`).join("")}</ul></article>`).join("")}</div>`,
    say: `深色是各群適用搜尋中，成功率最高的放寬方式。${way(list[0]) ? `${same.map(called).join("、")}都是「${way(list[0]).name}」${others.length ? `；${others.map((g) => `${called(g)}則是「${way(g).name}」`).join("，")}` : ""}。` : ""}${pet ? "養寵物通常無法放寬，所以「不限寵物」只列出來參考，不參與比較。" : ""}</p><p>各方式適用的搜尋數不同，不能只看成功比例，就判定哪一種全面較好。`,
    src, unit: `原本不到 ${D.enough} 間、放寬後達到 ${D.enough} 間的占比；每群最多列 4 種，適用不到 ${D.few} 種搜尋的不列出`, table: rows(["族群", "放寬方式", "適用搜尋", `達到 ${D.enough} 間`, "占比", "增加間數中位數"], list.flatMap((g) => g.trouble.rows.map((r) => [g.name, r.name, N(r.of), N(r.done), `${r.share}%`, `${r.more} 間`]))) };
}

function why(D) {
  const s = D.supply, put = (v, unit) => (v === null ? "–" : `${N(v)}${unit}`), pair = (name, [a, x], [b, y], text) => `<div><dt>${name}</dt><dd><span><b>${x}</b>${a}</span><span><b>${y}</b>${b}</span></dd><p>${text}</p></div>`;
  return { svg: `<dl class="why">${pair("離捷運的距離", ["步行 5 分鐘內的套房", put(s.near, " 元")], ["步行 10–15 分鐘的套房", put(s.far, " 元")], "月租中位數")}${pair("標示可養寵物", ["套房", put(s.pet[0], "%")], ["整層住家", put(s.pet[1], "%")], "占同類房源")}${pair("同時有電梯和陽台", ["套房", put(s.both[0], "%")], ["整層住家", put(s.both[1], "%")], "占同類房源")}</dl>`,
    say: "這些是真實房源的供給情況，可以對照上方的困難，但不足以證明是唯一原因。沒有標示的房源，也可能其實有該項設備或可以養寵物。", src: `真實房源，${N(D.homes)} 則`, unit: "套房包含獨立套房與分租套房" };
}

function scale(D, src) {
  const list = D.scale, max = list.reduce((a, b) => (b[2] > a[2] ? b : a)), min = list.reduce((a, b) => (b[2] < a[2] ? b : a));
  return { svg: `<div class="tab scale"><table><thead><tr><th scope="col">特徵</th><th scope="col">全體平均</th><th scope="col">標準差</th><th scope="col">處理方式</th></tr></thead><tbody>${list.map(([f, m, d, log]) => `<tr><td>${f}</td><td>${amount(f, m)}</td><td>${f.includes("比例") ? `${P(d * 100, 0)}` : amount(f, d)}</td><td>${log ? "取對數，再標準化" : "標準化"}</td></tr>`).join("")}</tbody></table></div>`,
    say: `${max[0]}的標準差是 ${amount(max[0], max[2])}，${min[0]}只有 ${amount(min[0], min[2])}。兩者的數字大小差很多，如果不處理，分群幾乎只會看${max[0]}。標準化後，每項特徵的平均都是 0、標準差都是 1。金額、坪數等少數人特別高的特徵，會先取對數，避免被極端值影響。`, src, unit: `共 ${list.length} 項特徵，K-Means 全部使用` };
}

function tried(w, D, at, mark, label, src) {
  const list = D.tried, curve = list.map((x) => x[at]), lo = Math.min(...curve), hi = Math.max(...curve), span = hi - lo || 1, left = at === 1 ? 58 : 46, x = (i) => left + 16 + (i / Math.max(1, list.length - 1)) * (w - left - 34), y = (v) => 186 - ((v - lo) / span) * 146, say = at === 1 ? N : (v) => v.toFixed(2), near = (k) => k > 2 && Math.abs(k - D.elbow) <= 1;
  let s = "";
  if (at === 2) { const i = list.map((r, j) => [r[0], j]).filter(([k]) => near(k)).map((r) => r[1]); if (i.length) s += `<rect x="${x(i[0]) - 14}" y="14" width="${x(i.at(-1)) - x(i[0]) + 28}" height="182" rx="6" fill="#fdf0e0"/>`; }
  [0, .5, 1].forEach((k) => { const v = lo + span * k; s += L(left, y(v), w, y(v)) + T(left - 8, y(v) + 5, say(v), "end"); });
  s += `<path d="M${curve.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("L")}" fill="none" stroke="${C.main}" stroke-width="2"/>`;
  list.forEach((r, i) => { const on = r[0] === mark; s += O(x(i), y(curve[i]), on ? C.warm : C.main, `${at === 1 ? N(r[at]) : r[at].toFixed(3)}|分成 ${r[0]} 群`) + T(x(i), 218, r[0], "middle", on ? "b" : ""); if (on) s += T(x(i) + 12, y(curve[i]) - 12, `${label} ${mark} 群`, "start", "b", HALO); });
  const top = list.find((r) => r[0] === D.top), range = list.map((r) => r[0]).filter(near), used = list.find((r) => r[0] === D.best);
  return { svg: svg(w, 226, s, at === 1 ? "手肘法" : "輪廓係數"), src, unit: at === 1 ? "橫軸為群數，縱軸為組內平方和，越小代表同群的人越相似" : "橫軸為群數，縱軸為輪廓係數，越接近 1 分得越清楚",
    say: at === 1 ? `群數越多，同群的人一定越相似，所以要找改善開始變慢的地方。這裡在 ${D.elbow} 群，因此比較 ${range.join("、")} 群。` : `橘色底是手肘法找出的範圍，其中 ${D.best} 群最高，為 ${used[2].toFixed(3)}，所以採用 ${D.best} 群。${D.top < D.best ? `${D.top} 群的分數更高（${top[2].toFixed(3)}），但群數太少，主要只分出預算高低。` : ""}`,
    table: rows(["群數", at === 1 ? "組內平方和" : "輪廓係數"], list.map((r) => [r[0], at === 1 ? N(r[1]) : r[2].toFixed(3)])) };
}

function flat(w, D, my, src) {
  const { x: X, y: Y } = D.test, k = +my.k, lab = D.test.k[k], official = k === D.best, high = Math.min(440, Math.max(300, w * .7)), left = 26, bottom = 52, ends = (v) => [Math.min(...v), Math.max(...v)], [x0, x1] = ends(X), [y0, y1] = ends(Y), px = (v) => left + 10 + ((v - x0) / (x1 - x0 || 1)) * (w - left - 20), py = (v) => high - bottom - 10 - ((v - y0) / (y1 - y0 || 1)) * (high - bottom - 20);
  const color = (n) => (official ? D.groups.find((g) => g.id === n).color : [...D.groups.map((g) => g.color), ...MORE][n - 1] ?? "#8a97a5"), name = (n) => (official ? D.groups.find((g) => g.id === n).name : `第 ${n} 群`), off = (n) => official && my.group && n !== my.group, sum = {};
  let s = L(left, high - bottom, w, high - bottom) + L(left, 0, left, high - bottom), back = "", front = "";
  lab.forEach((n, i) => { const c = `<circle cx="${px(X[i]).toFixed(1)}" cy="${py(Y[i]).toFixed(1)}" r="3.4" fill="${off(n) ? "#d5dde5" : color(n)}" fill-opacity=".6"/>`; if (off(n)) back += c; else front += c; const t = (sum[n] ??= [0, 0, 0]); t[0] += X[i]; t[1] += Y[i]; t[2]++; });
  s += back + front;
  for (const n in sum) { const [a, b, m] = sum[n], cx = px(a / m), cy = py(b / m); s += `<circle cx="${cx}" cy="${cy}" r="13" fill="${color(+n)}" stroke="#fff" stroke-width="3" data-tip="${N(m)} 人|${name(+n)}的中心"/>` + T(cx, cy + 5, n, "middle", "", `pointer-events:none;font-weight:700;fill:${n === "2" ? C.ink : "#fff"}`); }
  const [[a, b], [c, d]] = D.axes;
  s += T(left, high - bottom + 22, `← ${a}`) + T(w, high - bottom + 22, `${b} →`, "end") + T((w + left) / 2, high - 6, `橫軸保留 ${P(D.kept[0] * 100)}`, "middle") + `<text transform="translate(15,${high - bottom}) rotate(-90)">← ${c}</text><text transform="translate(15,0) rotate(-90)" text-anchor="end">${d} →</text>`;
  const used = D.tried.find((r) => r[0] === k), all = (D.kept[0] + D.kept[1]) * 100;
  return { svg: legend(...Object.keys(sum).map((n) => [color(+n), `${n}　${name(+n)}`, "o"])) + svg(w, high, s, "PCA 散佈圖"), src, unit: `每個小點是一位使用者，數字是各群的中心；縱軸保留 ${P(D.kept[1] * 100)}`,
    say: official ? `平面圖共保留 ${P(all)} 的資訊，剩下的 ${P(100 - all)} 看不到，所以圖上重疊的人，在其他特徵上可能不同。PCA 只用來畫圖，不影響分群。` : `目前預覽 ${k} 群，輪廓係數 ${used[2].toFixed(3)}${D.test.match ? `，和預設類型的相似度 ${D.test.match[k].toFixed(2)}` : ""}。本頁其他內容都採用 ${D.best} 群。` };
}

function load(w, D, axis, src) {
  const list = D.weights.map((r) => [r[0], r[1 + axis]]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])), left = 134, most = Math.max(...list.map((r) => Math.abs(r[1]))), neg = Math.min(0, ...list.map((r) => r[1])), room = w - left - 100, span = most - neg || 1, zero = left + 46 + (-neg / span) * room, strong = list.filter((r) => Math.abs(r[1]) >= most * .75).map((r) => r[0]);
  const s = L(zero, 0, zero, list.length * 34, "#9fb0c0") + list.map(([n, v], i) => { const wide = Math.max(2, (Math.abs(v) / span) * room), y = i * 34; return T(left - 8, y + 21, n, "end", "k") + B(v < 0 ? zero - wide : zero, y + 8, wide, 16, Math.abs(v) >= most * .75 ? C.main : "#a9c1d8", `${v.toFixed(3)}|${n}`) + T(v < 0 ? zero - wide - 7 : zero + wide + 7, y + 21, `${v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}`, v < 0 ? "end" : "start", "b"); }).join("");
  return { svg: svg(w, list.length * 34 + 4, s, "PCA 權重"), src, unit: "權重，絕對值越大，影響越大", say: `${axis ? "縱軸" : "橫軸"}主要由${strong.join("、")}組成。${axis ? "" : "這代表使用者在這些方面差異最大，不等於他們最重視這些條件。"}`, table: rows(["特徵", "橫軸", "縱軸"], D.weights.map((r) => [r[0], r[1].toFixed(3), r[2].toFixed(3)])) };
}

function types(w, D, sel, src) {
  const list = D.test.types, narrow = w < 700, left = narrow ? 96 : 150, wide = (w - left) / D.groups.length, high = 40, sum = (r) => r.slice(1).reduce((a, b) => a + b, 0), share = (r, i) => part(r[i + 1], sum(r)), top = (r) => Math.max(...D.groups.map((_, i) => share(r, i)));
  let s = D.groups.map((g, i) => (narrow ? `<circle cx="${left + (i + .5) * wide}" cy="13" r="7" fill="${g.color}"/>` : `<circle cx="${left + 14 + i * wide}" cy="13" r="6" fill="${g.color}"/>` + T(left + 26 + i * wide, 18, g.name, "start", g.id === sel ? "b" : "k"))).join("");
  list.forEach((r, j) => { const y = 28 + j * high; s += T(left - 12, y + 25, r[0], "end", "k") + D.groups.map((g, i) => { const v = share(r, i); return `<g${sel && g.id !== sel ? ' opacity=".35"' : ""}>${B(left + i * wide + 1, y + 1, wide - 2, high - 2, blues(v > 55 ? .75 + (v - 55) / 180 : v / 140), `${N(r[i + 1])} 人|預設類型「${r[0]}」\n分到${called(g)}，占 ${P(v, 0)}`)}${T(left + (i + .5) * wide, y + 25, P(v, 0), "middle", "", `pointer-events:none;fill:${v > 55 ? "#fff" : C.ink}`)}</g>`; }).join(""); });
  const merged = D.groups.map((g, i) => [g, list.filter((r) => share(r, i) >= 90)]).filter((x) => x[1].length > 1), clear = list.filter((r) => top(r) >= 90), loose = list.filter((r) => top(r) < 60), match = D.test.match, other = Object.entries(match).filter(([k]) => +k !== D.best).map(([, v]) => v);
  return { svg: (narrow ? legend(...D.groups.map((g) => [g.color, g.name, "o"])) : "") + svg(w, 28 + list.length * high, s, "預設類型與分群的對照"), src, unit: "每一列是一種預設類型，數字是分到各群的占比，橫列合計約 100%",
    say: `模擬時設定了 ${list.length} 種租客類型，分群時沒有把類型告訴 K-Means。${clear.length ? `其中${clear.map((r) => r[0]).join("、")}各有九成以上的人分到同一群。` : ""}${loose.length ? `${loose.map((r) => r[0]).join("、")}則分散在不同群。` : ""}${merged.map(([g, list]) => `${list.map((r) => r[0]).join("和")}都分到${called(g)}，因為看的房源條件相近。`).join("")}</p><p>分成 ${D.best} 群時，和預設類型的相似度（調整蘭德指數）為 ${match[D.best].toFixed(2)}，1 代表完全一致，0 代表和隨機差不多${other.length ? `；其他群數為 ${Math.min(...other).toFixed(2)} 到 ${Math.max(...other).toFixed(2)}` : ""}。這表示模型能認出大部分原有的結構，不是發現新的客群。`,
    table: rows(["預設類型", ...D.groups.map((g) => g.name), "合計"], list.map((r) => [r[0], ...r.slice(1).map(N), N(sum(r))])) };
}

function ending(D) {
  const list = advice(D), each = D.groups.map((g, i) => [g, D.test.each[i]]).sort((a, b) => b[1] - a[1]), known = D.groups.filter((g) => g.trouble.of).sort((a, b) => few(b) - few(a));
  return (list.length ? `<section class="todo five"><h2>個人化服務建議</h2><p>${D.real ? "人數較少，以下是待驗證的研究建議，目前沒有改動網站。" : "以下是研究建議，由模擬使用者的分群結果推得，目前沒有改動網站。之後會請真人體驗者評估是否有幫助。"}</p>${rows(["族群", "看到的困難", "現有功能", "可以測試的做法", "需要留意"], list.map(([g, ...x]) => [`${dot(g)}${g.name}`, ...x]))}</section>` : "")
    + reading([known.length > 1 ? `同樣的搜尋門檻下，結果不足的比例從 ${few(known.at(-1))}% 到 ${few(known[0])}%，各群需要的協助不同。` : "各群看過的房源條件不同。", `${called(each[0][0])}和其他群分得最清楚（輪廓係數 ${each[0][1].toFixed(2)}），${called(each.at(-1)[0])}最容易和其他群重疊（${each.at(-1)[1].toFixed(2)}）。`, `每次隨機抽八成的人重新分群，共 10 次，結果的相似度平均為 ${D.steady.toFixed(2)}，分群結果穩定。`.replace("，分群結果穩定", D.steady >= .8 ? "，分群結果穩定" : "，分群結果不夠穩定")],
      [D.real ? "體驗者人數較少，不能代表一般租客。" : "族群的人數、偏好和要求程度都來自模擬設定，所以各群的占比和結果不足的比例，都不能當作真實租客的情況。真實的只有房源供給。", `整體輪廓係數為 ${D.outline.toFixed(3)}，代表各群之間仍有重疊，不是每個人都能明確歸到一群。`, "看過某種房源，不等於一定重視那項條件，也可能是該地區剛好有較多這類房源。"])
    + method([`看過至少 ${D.least} 間不同房源的人才分群，其餘 ${N(D.all - D.n)} 位的紀錄太少，不列入。`, "特徵共 10 項：平均瀏覽租金、坪數、瀏覽秒數、收藏比例、比較次數、到捷運的距離、租金預算，以及看有電梯、有陽台、可養寵物房源的比例。", "使用 K-Means，每種群數以 10 組不同的起點重跑，取最好的一次。編號依預算由低到高，顏色不代表好壞。", "族群名稱取和平均差距最大的特徵，由程式命名，不是事先決定的。", `找房困難和行為總覽使用同一套計算，包含全部期間；不到 ${D.enough} 間為本研究自訂的門檻。`, "三層原因依「基本條件、捷運、設備和寵物」的順序加入。順序不同，各層的數字也會改變。"]);
}
