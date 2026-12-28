/* 找房活躍度。數字由 Python 算好（rentwise/activity.py），這裡負責寫結論和畫圖。 */
const SHADES = [["#1f426e", "#fff"], ["#40709f", "#fff"], ["#93b5d3", C.ink], ["#c9d8e6", C.ink], ["#e3e5e8", C.ink]];
const RULES = ["最近 7 天內看過，近 30 天有 5 天以上", "最近 7 天內看過，近 30 天不到 5 天", "最近一次是 7–13 天前", "最近一次是 14–29 天前", "最近一次是 30 天以前"];
const STEPS = { r: ["30 天以上", "14–29 天", "7–13 天", "3–6 天", "0–2 天"], f: ["0 天", "1–2 天", "3–4 天", "5–7 天", "8 天以上"], m: ["未滿 1 萬", "1 萬–未滿 1.5 萬", "1.5 萬–未滿 2 萬", "2 萬–未滿 3 萬", "3 萬以上"] };
const LETTERS = { r: ["R", "最近一次有效看房距今幾天", C.main], f: ["F", "近 30 天有幾天有效看房", C.green], m: ["M", "每月租金預算（替代指標）", C.warm] };
const SMALL = 30;            // 人數不到 30，比例只供參考
const whom = (D) => (D.real ? "體驗者" : "模擬使用者");
const say1 = (v) => (v === null ? "–" : v < 10 && v > 0 ? P(v) : P(v, 0));
const active = (D) => D.types[0][1] + D.types[1][1];
const pool = (list) => { const n = list.reduce((a, r) => a + r[0], 0), k = list.reduce((a, r) => a + r[1], 0); return [n, k, n ? (k / n) * 100 : null]; };
/* 分數由低到高，回來看房的比例最多差幾個百分點。人數太少的級距不算 */
export const spread = (levels) => { const v = levels.filter((r) => r[0] >= SMALL).map((r) => r[2]); return v.length > 1 ? Math.max(...v) - Math.min(...v) : 0; };

/* 主要發現：[結論, 補充…] */
export function headline(D) {
  const recent = pool(D.back.types.slice(0, 2)), gone = D.back.types[4];
  return [`${whom(D)}中，${pc(active(D), D.n)} 在最近 7 天內仍有看房`,
    recent[0] && gone[0] ? `退回 30 天前驗證：當時最近 7 天內有看房的人，之後 30 天有 ${say1(recent[2])} 再次看房；當時已經 30 天以上沒看的人，只有 ${say1(gone[2])}。` : "",
    `超過 30 天沒看房不等於流失，也可能已經租到房子。${D.real ? "" : "使用多久由模擬設定，這些比例不代表真實租客。"}`];
}

/* 不同活躍度的協助方式：[類型, 狀態, 現有功能, 可以測試的做法, 需要留意] */
export function advice(D) {
  const rows = [["正在密集找房。", "房源比較、找房健檢。", "優先整理還沒看過的新上架房源。", "看得多也可能是找不到，不一定代表順利。"],
    ["仍在找房，但不常來。", "最近看過的房源、收藏後的漲跌。", "回來時先顯示收藏房源的異動。", "剛開始使用的人天數一定少，不能當作不積極。"],
    ["看房間隔變長。", "收藏後的漲跌、找房健檢。", "回來時詢問要不要調整條件。", "可能只是暫停，不要連續提醒。"],
    ["可能已經停止找房。", "收藏頁列出可能已下架的房源。", "回來時先問「還在找房嗎」，再決定顯示什麼。", "也可能已經租到，不要當作流失。"],
    ["多半已經停止使用。", "–", "不主動打擾，回來時可以重新設定條件。", "沒有紀錄可以判斷離開的原因。"]];
  return D.types.map((t, i) => [t, i, ...rows[i]]).filter((r) => r[0][1]);
}

/* ---------- 畫面 ---------- */
export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".ins");
  if (!data || !root) return;
  const first = !root.childElementCount, my = (root.my ??= {});
  my.data = data;
  if (first) { build(root, data); listen(root, my); tips(root); }
  draw(root, my);
}

const partHead = (title, text) => `<div class="part"><h2>${title}</h2><p>${text}</p></div>`;
const mark = (i) => `<i class="dot" style="background:${SHADES[i][0]}"></i>`;
function build(root, D) {
  root.innerHTML = `${finding(...headline(D))}<div class="blocks">
<section>${partHead("和租客分群有什麼不同", "兩種分析使用同一批使用者，但回答不同的問題。")}<div class="versus"><div><h3>K-Means　租客分群</h3><p>租客喜歡什麼條件、遇到什麼困難？</p><small>依看過的房源條件分群，不看他們最近有沒有來。</small></div><div><h3>RFM　活躍度分析</h3><p>租客目前多活躍、是否可能仍在找房？</p><small>依最近看房的時間和頻率分類，不看他們喜歡什麼。</small></div></div></section>
<section>${partHead("目前有多活躍", `計算到 ${D.day.replaceAll("-", "/")}。「有效看房」是在網站上看一間房源至少 ${D.glance} 秒，或收藏、比較、查費用等操作，不是到現場看房。`)}${figure("types", "五種活躍度")}${figure("grid", "最近看房時間 × 看房頻率")}</section>
<section>${partHead("R、F、M 各代表什麼", "每項依固定門檻給 1 到 5 分，不和其他人比較。活躍度只用 R 和 F 決定。")}${figure("rfm", "三項指標的分布")}</section>
<section class="hard">${partHead("這套評分能區分誰更可能回來看房嗎", `退回 ${D.back.day.replaceAll("-", "/")}，只用那天以前的紀錄評分，再看之後 30 天有沒有再次有效看房。`)}${figure("back", "分數越高的人，越可能回來看房嗎")}${figure("same", "最近看房時間相近時，看得多的人更可能回來嗎")}</section>
${D.clans.length ? `<section>${partHead("和租客分群合併來看", "找出近期仍有看房紀錄的使用者後，再看他們是哪一群、有沒有遇到困難。")}${figure("clans", "各群目前的活躍度")}${figure("help", "仍在看房，但至少一半的搜尋找不到足夠房源")}</section>` : ""}</div><div class="end">${ending(D)}</div>`;
}

function listen(root, my) {
  root.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && "table" in b.dataset) toggleTable(b); });
  let width = root.clientWidth;
  new ResizeObserver(() => {
    if (!root.clientWidth || Math.abs(root.clientWidth - width) < 2) return;
    width = root.clientWidth;
    clearTimeout(my.later);
    my.later = setTimeout(() => draw(root, my), 80);
  }).observe(root);
}

function draw(root, my) {
  const D = my.data, src = `${whom(D)}，${N(D.n)} 人`, then = `${whom(D)}，${N(D.back.all[0])} 人（${D.back.day.replaceAll("-", "/")} 以前有看房）`;
  put(root, "types", (w) => types(w, D, src));
  put(root, "grid", (w) => grid(w, D, src));
  put(root, "rfm", () => rfm(D, src));
  put(root, "back", (w) => back(w, D, then));
  put(root, "same", (w) => same(w, D, then));
  if (D.clans.length) { put(root, "clans", (w) => clans(w, D)); put(root, "help", (w) => help(w, D)); }
}

/* 一條分成五段的長條 */
function strip(x0, y, room, high, list, all, name) {
  let x = x0;
  return list.map((n, i) => { const wide = (n / (all || 1)) * room, text = pc(n, all), out = n ? B(x, y, Math.max(1, wide - 2), high, SHADES[i][0], `${N(n)} 人|${name(i)}，占 ${text}`) + (wide > 42 ? T(x + wide / 2 - 1, y + high / 2 + 5, text, "middle", "", `pointer-events:none;fill:${SHADES[i][1]}`) : "") : ""; x += wide; return out; }).join("");
}

function types(w, D, src) {
  const [a, b] = D.types, gone = D.types[4];
  return { svg: svg(w, 40, strip(0, 0, w, 40, D.types.map((t) => t[1]), D.n, (i) => D.types[i][0]), "五種活躍度的占比") + `<div class="tab five-types"><table><thead><tr>${["類型", "判斷方式", "人數", "近 30 天看過", "月租預算"].map((x) => `<th scope="col">${x}</th>`).join("")}</tr></thead><tbody>${D.types.map(([name, n, m, homes], i) => `<tr><td>${mark(i)}${name}</td><td>${RULES[i]}</td><td data-name="人數"><b>${N(n)}</b>　${P(part(n, D.n))}</td><td data-name="近 30 天看過">${homes === null ? "–" : `${whole(homes)} 間`}</td><td data-name="月租預算">${m === null ? "–" : `${N(m)} 元`}</td></tr>`).join("")}</tbody></table></div>`,
    say: `最近 7 天內仍有看房的共 ${N(a[1] + b[1])} 人，占 ${pc(a[1] + b[1], D.n)}。${N(gone[1])} 人已經 30 天以上沒看，占 ${pc(gone[1], D.n)}，其中有多少人已經租到房子，沒有紀錄可以判斷。`, src, unit: "近 30 天看過的房源與月租預算為中位數" };
}

function grid(w, D, src) {
  const narrow = w < 560, left = narrow ? 76 : 96, wide = (w - left) / 5, high = 42, most = Math.max(1, ...D.grid.slice(0, 4).flat()), tag = (r, f) => (r === 1 ? 4 : r === 2 ? 3 : r === 3 ? 2 : f >= 4 ? 0 : 1);
  let s = STEPS.f.map((x, i) => T(left + (i + .5) * wide, 18, narrow ? x.replace(/ 天(以上)?/, (_, m) => (m ? "+" : "")) : x, "middle")).join("");
  D.grid.forEach((r, i) => { const score = 5 - i; s += T(left - 10, 28 + i * high + 26, STEPS.r[score - 1], "end", "k") + r.map((n, j) => B(left + j * wide + 1, 29 + i * high, wide - 2, high - 2, n ? SHADES[tag(score, j + 1)][0] : "#f6f8fa", `${N(n)} 人|最近 ${STEPS.r[score - 1]}前看房，近 30 天看 ${STEPS.f[j]}\n${n ? D.types[tag(score, j + 1)][0] : "不會有這種組合"}`.replace("以上前", "以前")) + (n ? T(left + (j + .5) * wide, 28 + i * high + 26, N(n), "middle", "", `pointer-events:none;fill:${SHADES[tag(score, j + 1)][1]}`) : "")).join(""); });
  const late = D.grid[3].slice(3).reduce((a, b) => a + b, 0);
  return { svg: legend(...D.types.map((t, i) => [SHADES[i][0], t[0]])) + svg(w, 30 + 5 * high, s, "最近看房時間和頻率"), src, unit: `人；橫軸為近 30 天有效看房的天數${narrow ? "（天）" : ""}，縱軸為最近一次有效看房距今幾天`,
    say: late ? `只看頻率會看錯：有 ${N(late)} 人在近 30 天內看了 5 天以上，但最近兩週已經沒有看房。` : "最近看房時間和頻率分開看，才不會把已經停止找房的人當作活躍。", table: rows(["最近一次", ...STEPS.f], D.grid.map((r, i) => [STEPS.r[4 - i], ...r.map(N)])) };
}

function rfm(D, src) {
  const note = { r: "數字越小，代表越近期看過房。", f: "同一天看很多間，也只算一天。", m: "網站沒有成交金額，只能用預算描述租金級距。它不是消費價值，也不用來判斷活躍度。" };
  return { svg: `<div class="three">${Object.keys(LETTERS).map((k) => { const v = D.levels[k], most = Math.max(1, ...v); return `<section><h4><b style="background:${LETTERS[k][2]}">${LETTERS[k][0]}</b>${LETTERS[k][1]}</h4><p>${note[k]}</p><ul>${[4, 3, 2, 1, 0].map((i) => `<li><span>${STEPS[k][i]}</span><em>${i + 1} 分</em><i><u style="width:${(v[i] / most) * 100}%;background:${LETTERS[k][2]}"></u></i><b>${N(v[i])}</b></li>`).join("")}</ul></section>`; }).join("")}</div>`,
    say: `有 ${N(D.guessed)} 人沒有填預算，用看過的房源租金中位數代替。`, src, unit: "人；三欄的長條比例尺不同" };
}

function back(w, D, src) {
  const narrow = w < 560, left = 48, right = narrow ? 34 : 120, x = (i) => left + 12 + (i / 4) * (w - left - right - 12), y = (v) => 222 - (v / 100) * 200, keys = ["m", "f", "r"], lv = D.back.levels;
  let s = [0, 25, 50, 75, 100].map((v) => L(left, y(v), w - right + 14, y(v)) + T(left - 10, y(v) + 5, `${v}%`, "end")).join("") + [1, 2, 3, 4, 5].map((n, i) => T(x(i), 248, `${n} 分`, "middle")).join("");
  for (const k of keys) {
    const list = lv[k].map((r, i) => [i, ...r]).filter((r) => r[1]), color = LETTERS[k][2];
    s += `<path d="M${list.map(([i, , , v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("L")}" fill="none" stroke="${color}" stroke-width="2.5"/>` + list.map(([i, n, b, v]) => O(x(i), y(v), color, `${say1(v)}|${LETTERS[k][0]} ${i + 1} 分（${STEPS[k][i]}）\n${N(n)} 人中，${N(b)} 人回來看房`)).join("");
    const end = list.at(-1);
    if (end) s += T(x(end[0]) + 14, y(end[3]) + 5, narrow ? LETTERS[k][0] : `${LETTERS[k][0]}　${say1(end[3])}`, "start", "b", HALO);
  }
  const order = ["r", "f", "m"].map((k) => [k, spread(lv[k])]).sort((a, b) => b[1] - a[1]), best = order[0][0], low = order.at(-1);
  return { svg: legend(...["r", "f", "m"].map((k) => [LETTERS[k][2], `${LETTERS[k][0]}　${LETTERS[k][1]}`, "o"])) + svg(w, 256, s, "各分數的回訪比例"), src, unit: "之後 30 天再次有效看房的人數占比",
    say: `${LETTERS[best][0]} 最能區分：不同分數的比例相差 ${N(order[0][1])} 個百分點，從 ${say1(Math.min(...lv[best].filter((r) => r[0] >= SMALL).map((r) => r[2])))} 到 ${say1(Math.max(...lv[best].filter((r) => r[0] >= SMALL).map((r) => r[2])))}。${low[0] === "m" ? `M 只差 ${N(low[1])} 個百分點，所以預算高低不適合用來判斷誰更想找房。` : ""}`,
    table: rows(["指標", "分數", "級距", "人數", "回來看房", "占比"], ["r", "f", "m"].flatMap((k) => lv[k].map((r, i) => [LETTERS[k][0], `${i + 1} 分`, STEPS[k][i], N(r[0]), N(r[1]), say1(r[2])]))) };
}

function same(w, D, src) {
  const narrow = w < 560, left = narrow ? 92 : 130, wide = (w - left) / 3, high = 46, m = D.back.same, solid = m.map((r) => r.filter((c) => c[0] >= SMALL).map((c) => c[2])), gaps = solid.map((v) => (v.length > 1 ? Math.max(...v) - Math.min(...v) : 0)), widest = Math.max(...gaps), thin = m.flat().some((c) => c[0] && c[0] < SMALL);
  let s = D.often.map((x, i) => T(left + (i + .5) * wide, 18, narrow ? x : `近 30 天看 ${x}`, "middle")).join("");
  m.forEach((r, i) => { s += T(left - 12, 28 + i * high + 28, D.within[i], "end", "k") + r.map(([n, b, v], j) => B(left + j * wide + 1, 29 + i * high, wide - 2, high - 2, v === null ? "#f6f8fa" : blues(v > 55 ? .75 + (v - 55) / 180 : v / 140), `${say1(v)}|最近一次在${D.within[i]}，近 30 天看 ${D.often[j]}\n${N(n)} 人中，${N(b)} 人回來看房`) + T(left + (j + .5) * wide, 28 + i * high + 28, `${say1(v)}${n && n < SMALL ? "*" : ""}`, "middle", "", `pointer-events:none;fill:${v > 55 ? "#fff" : C.ink}`)).join(""); });
  return { svg: svg(w, 30 + 3 * high, s, "固定最近看房時間後的比較"), src, unit: `之後 30 天再次有效看房的人數占比${thin ? `；* 人數不到 ${SMALL}，僅供參考` : ""}`,
    say: (widest < 10 ? `差距不大。最近看房時間相近時，頻率不同的人，回來看房的比例最多差 ${N(widest)} 個百分點。所以要判斷誰更可能回來看房，先看最近一次是什麼時候；頻率主要用來說明他們看得多密集。` : `仍有差距。最近看房時間相近時，頻率不同的人，回來看房的比例最多差 ${N(widest)} 個百分點，兩項指標要一起看。`) + `</p><p>這張圖先固定最近看房時間，上一張圖則直接比較各分數，基準不同，所以這裡的 ${N(widest)} 個百分點不能和上一張圖 M 的 ${N(spread(D.back.levels.m))} 個百分點比大小。`,
    table: rows(["最近一次", "近 30 天看房天數", "人數", "回來看房", "占比"], m.flatMap((r, i) => r.map(([n, b, v], j) => [D.within[i], D.often[j], N(n), N(b), say1(v)]))) };
}

function clans(w, D) {
  const narrow = w < 620, left = narrow ? 0 : 172, step = narrow ? 66 : 48, list = D.clans, rate = (g) => part(g.active, g.n), sorted = [...list].filter((g) => g.n).sort((a, b) => rate(b) - rate(a)), top = sorted[0], low = sorted.at(-1), n = list.reduce((a, g) => a + g.n, 0);
  const s = list.map((g, i) => { const y = i * step + (narrow ? 26 : 4); return (narrow ? `<circle cx="7" cy="${y - 13}" r="6" fill="${g.color}"/>` + T(20, y - 8, g.name, "start", "k") : `<circle cx="7" cy="${y + 16}" r="6" fill="${g.color}"/>` + T(22, y + 21, g.name, "start", "k")) + strip(left, y, w - left, 32, g.types, g.n, (j) => `${g.name}\n${D.types[j][0]}`); }).join("");
  return { svg: legend(...D.types.map((t, i) => [SHADES[i][0], t[0]])) + svg(w, list.length * step, s, "各群的活躍度"), src: `${whom(D)}，有分群的 ${N(n)} 人`, unit: "占該群人數的 %",
    say: top && rate(top) - rate(low) >= 5 ? `最近 7 天內仍在看房的比例，「${top.name}」最高，為 ${pc(top.active, top.n)}；「${low.name}」最低，為 ${pc(low.active, low.n)}。` : "各群的活躍度相近，表示喜歡什麼條件和目前多活躍，是兩件不同的事。", table: rows(["族群", ...D.types.map((t) => t[0])], list.map((g) => [g.name, ...g.types.map((v) => `${N(v)}（${pc(v, g.n)}）`)])) };
}

function help(w, D) {
  const list = D.clans.filter((g) => g.judged), narrow = w < 620, left = narrow ? 0 : 172, step = narrow ? 62 : 44, most = Math.max(1, ...list.map((g) => g.judged)), room = w - left - 150, top = [...list].sort((a, b) => part(b.short, b.judged) - part(a.short, a.judged))[0];
  if (!list.length) return { svg: nothing("最近沒有仍在看房的人。") };
  const s = list.map((g, i) => { const y = i * step + (narrow ? 26 : 4), all = (g.judged / most) * room, few = (g.short / most) * room; return (narrow ? `<circle cx="7" cy="${y - 13}" r="6" fill="${g.color}"/>` + T(20, y - 8, g.name, "start", "k") : `<circle cx="7" cy="${y + 13}" r="6" fill="${g.color}"/>` + T(22, y + 18, g.name, "start", "k")) + B(left, y, all, 26, "#dbe5ee", `${N(g.judged)} 人|${g.name}，仍在看房`) + B(left, y, few, 26, C.warm, `${N(g.short)} 人|${g.name}，仍在看房，\n但至少一半的搜尋不到 ${D.enough} 間`) + T(left + all + 10, y + 18, `${pc(g.short, g.judged)}，${N(g.short)} 人`, "start", "b"); }).join("");
  return { svg: legend([C.warm, `至少一半的搜尋不到 ${D.enough} 間`], ["#dbe5ee", "其他仍在看房的人"]) + svg(w, list.length * step, s, "仍在看房但找不到足夠房源的人"), src: `${whom(D)}的搜尋 × 真實房源，${N(D.homes)} 則`, unit: "人；只看最近 7 天內仍有看房的人，近 30 天的搜尋",
    say: `最近 7 天仍在看房的人中，${N(D.short)} 人（${pc(D.short, D.judged)}）至少一半的搜尋找不到足夠房源，包含沒有分群的人。「${top.name}」的比例最高，為 ${pc(top.short, top.judged)}。${D.real ? "" : "依模擬結果，"}這些人仍在看房，搜尋結果又不足，適合優先測試找房健檢。`, table: rows(["族群", "仍在看房且有搜尋", `至少一半不到 ${D.enough} 間`, "占比"], list.map((g) => [g.name, N(g.judged), N(g.short), pc(g.short, g.judged)])) };
}

function ending(D) {
  const recent = pool(D.back.types.slice(0, 2));
  return `<section class="todo five"><h2>不同活躍度，需要不同的協助</h2><p>${D.real ? "以下是待驗證的研究建議，目前沒有改動網站。" : "以下是研究建議，由模擬使用者的結果推得，目前沒有改動網站。之後會請真人體驗者評估是否有幫助。"}</p>${rows(["活躍度", "可能的狀態", "現有功能", "可以測試的做法", "需要留意"], advice(D).map(([t, i, ...x]) => [`${mark(i)}${t[0]}`, ...x]))}</section>`
    + reading([`${N(active(D))} 位使用者最近 7 天內仍有看房。`, ...(recent[0] ? [`回推驗證時，同樣條件的 ${N(recent[0])} 人中有 ${N(recent[1])} 人在之後 30 天再次看房，表示最近看房時間能反映短期內會不會回來。`] : []), "最近看房時間比看房頻率更能區分誰會回來；預算的區分效果最小。"].slice(0, spread(D.back.levels.r) > spread(D.back.levels.f) && spread(D.back.levels.r) > 2 * spread(D.back.levels.m) ? 3 : -1),
      [D.real ? "體驗者人數較少，不能代表一般租客。" : "造訪頻率和使用多久都來自模擬設定，回推驗證說明的是方法可行，不是真實租客的回訪率。", "再次看房只代表回來使用網站，不能確定仍有租屋需求；沒回來也可能是已經租到，或改用其他網站。", "租金預算高，不代表消費價值高，也不代表更想租房。"])
    + method([`有效看房：看一間房源 ${D.glance} 秒到 ${D.idle} 分鐘，或對房源收藏、比較、查費用、看避雷、前往原刊登。不到 ${D.glance} 秒當作點錯，超過 ${D.idle} 分鐘當作離開座位。`, "R 是最近一次有效看房距今天數，分界為 3、7、14、30 天。F 是近 30 天有效看房的天數，分界為 1、3、5、8 天。M 是月租預算，分界為 1 萬、1.5 萬、2 萬、3 萬元。", "傳統 RFM 的 M 是消費金額。租屋網站沒有成交紀錄，所以改用月租預算，只當背景資料，不參與活躍度分類，也不加總成一個分數。", "門檻由我們依租屋情境設定，不隨人數多寡改變。", "回推驗證時，評分只使用當天以前的紀錄，不會看到之後的結果。", `找不到足夠房源的算法和行為總覽相同：把搜尋條件和個人偏好放到目前的真實房源，不到 ${D.enough} 間就算不足。`]);
}
