/* 推薦成效研究。數字由 Python 算好（rentwise/effects.py），這裡負責寫結論和畫圖。真人和模擬演練用同一套寫法。 */
const FACE = "#a8457f", WAYS = { A: ["條件篩選", "#586a7e"], B: ["加入偏好與行為", C.blue], C: ["再加入表情", FACE] };
const LIKED = ["不喜歡", "普通", "喜歡"], WANT = ["不考慮", "再想想", "會考慮"];
const SAY = { photo: [LIKED, "只看照片時"], reveal: [WANT, "揭曉開價與預估租金時"] };
const TAGS = { few: "資料不足", early: "初步觀察", flat: "看不出穩定差異", up: "方向較一致", down: "方向相反" };
const tidy = (v, digits) => (Math.abs(v) < .5 / 10 ** digits ? "0" : signed(v, digits));

/* 平均差距怎麼說。人數不夠時只說到初步觀察 */
export function gapWords(g, unit = "分", digits = 2) {
  if (g.state === "few") return "";
  const same = tidy(g.mean, digits) === "0", said = same ? "平均相同" : `平均${g.mean > 0 ? "高" : "低"} ${Math.abs(g.mean).toFixed(digits)} ${unit}`;
  if (g.state === "early") return `${said}，未滿 20 位，只列為初步觀察`;
  const range = `95% 區間為 ${tidy(g.low, digits)} 到 ${tidy(g.high, digits)} ${unit}`;
  return g.state === "flat" ? `${said}，${range}，包含 0，看不出穩定差異` : `${said}，${range}，方向較一致`;
}
/* 「C 比 B 平均高 0.4 分」；沒有差別時改說「C 和 B 平均相同」 */
export const against = (b, a, g, unit, digits) => { const said = gapWords(g, unit, digits); return `${b} ${said.startsWith("平均相同") ? "和" : "比"} ${a} ${said}`; };
export function fitWords(f) {
  if (f.state === "few") return "";
  const said = `平均吻合 ${P(f.mean, 0)}（隨機約 50%）`;
  return f.state === "early" ? `${said}，未滿 20 位，只列為初步觀察` : `${said}，95% 區間為 ${P(f.low, 0)} 到 ${P(f.high, 0)}${f.state === "flat" ? "，包含 50%，看不出穩定差異" : ""}`;
}
const wait = (D, n, what) => `目前 ${n} 位${what}，滿 ${D.few} 位才顯示結果`;

/* 四個問題目前的答案：[研究方向, 問題, 答案, 狀態, 人數] */
export function answers(D) {
  const e = D.effect?.gap ?? { state: "few", n: 0 }, b = D.behaviour.all[0], f = D.faces.photo.fit ?? { state: "few", n: D.faces.photo.n }, x = D.extra?.gap ?? { state: "few", n: 0 };
  const row = (name, ask, s, said, what) => [name, ask, s.state === "few" ? `${wait(D, s.n, what)}。` : `${said}。`, s.state, s.n];
  return [row("推薦成效", "個人化推薦比條件內隨機抽取更符合需求嗎？", e, against("B", "A", e), "完成 A、B 評分"), row("行為回饋", "瀏覽、收藏、比較的排序與本人評分有多吻合？", b, `只用行為排序，${fitWords(b)}`, "有模型分數與評分"),
    row("表情研究", "表情模型輸出和本人表達的喜好一致嗎？", f, `表情變化與回答，${fitWords(f)}`, "有可比較的照片表情"), row("額外效益", "加入表情後，比只用行為更好嗎？", x, against("C", "B", x), "完成 B、C 評分")];
}

/* 主要發現：[標籤, 結論, 補充…] */
export function headline(D) {
  if (!D.real) {
    const { linked, noise } = D.chances, rate = (v) => (v > 0 && v < 1 ? P(v) : P(v, 0));
    return ["演練結果，不是研究結果", `在本次模擬假設下，每次抽取 ${D.goal} 位有表情資料的參與者，約 ${rate(linked.up)} 的抽樣能看出額外幫助`, `這是假設表情反映喜好的結果。改成與喜好無關時，這次模擬有 ${rate(noise.up)} 的抽樣顯示有幫助。所以真人結果如果看不出提升，只能說「這次看不出來」，不能說表情一定沒有用。`, `這兩個比例只是這次模擬設定下的觀察結果，不是固定的統計誤判率，假設不同就會改變。下方示範有 ${D.people.joined} 位參與者，其中 ${D.people.three} 位有足夠的表情資料；重複抽樣則是每次抽 ${D.goal} 位都有表情資料的人，兩者不同。`];
  }
  const e = D.effect?.gap ?? { state: "few", n: 0 }, x = D.extra?.gap ?? { state: "few", n: 0 };
  if (e.state === "few") return ["目前狀態", D.people.joined ? `目前 ${D.people.joined} 位參與，${e.n} 位完成 A、B 推薦評分，還不能下結論` : "還沒有正式的真人資料，暫不提出結論", `目標 ${D.goal} 位，至少 ${D.few} 位。試測紀錄不列入，也不會用模擬資料代替。`];
  const first = { early: `個人化推薦的評分平均${tidy(e.mean, 2) === "0" ? "和條件篩選相同" : `比條件篩選${e.mean > 0 ? "高" : "低"} ${Math.abs(e.mean).toFixed(2)} 分`}`, up: "個人化推薦的評分高於條件篩選", down: "個人化推薦的評分低於條件篩選", flat: "個人化推薦和條件篩選，看不出穩定差異" }[e.state];
  const second = { few: "表情資料不足，還不能比較", early: `加入表情後平均${tidy(x.mean ?? 0, 2) === "0" ? "沒有變化" : `${x.mean > 0 ? "高" : "低"} ${Math.abs(x.mean).toFixed(2)} 分`}${e.state === "early" ? "" : "，僅為初步觀察"}`, up: "加入表情後評分再提高", down: "加入表情後評分反而下降", flat: "加入表情後，看不出額外幫助" }[x.state];
  return [e.state === "early" ? "初步觀察" : "主要發現", `${first}；${second}`, `${e.n} 位比較 A 和 B，${x.n} 位比較 B 和 C，都是同一個人前後相比。這是小規模的探索性研究，不能代表一般租客。`];
}

/* ---------- 畫面 ---------- */
export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".ins");
  if (!data || !root) return;
  const my = (root.my ??= { set: { kind: "scores", more: "scores", scope: "all", stage: "photo", world: "linked" } }), first = !root.childElementCount;
  my.data = data;
  if (first) { listen(root, my); }
  build(root, my);
  if (first) tips(root);
}

const view = (my) => (my.data.worlds ? { ...my.data.worlds[my.set.world], real: false, chances: Object.fromEntries(Object.entries(my.data.worlds).map(([k, v]) => [k, v.chance])), draws: my.data.draws, pool: my.data.people } : my.data);
const partHead = (n, title, text) => `<div class="part"><h2>${n ? `<b class="num">${n}</b>` : ""}${title}</h2><p>${text}</p></div>`;
const figs = (ready, note, html) => (ready ? html : nothing(note));

function build(root, my) {
  const D = view(my), S = my.set, [label, title, ...more] = headline(D), e = D.effect, x = D.extra, f = D.faces, tip = root.querySelector(":scope > .tip");
  root.innerHTML = `${finding(title, ...more).replace("主要發現", label)}
${D.real ? "" : `<div class="bar sim-bar"><div><span>假設</span>${segment("world", S.world, Object.entries(my.data.worlds).map(([k, v]) => [k, v.name]))}</div><p>評分和表情由程式依設定產生。下面每個數字只用來檢查分析方法。</p></div>`}
<section class="four"><h2>四個問題，目前的答案</h2>${rows(["研究方向", "問題", "目前的答案", "狀態"], answers(D).map(([a, b, c, s]) => [`<b>${a}</b>`, b, c, `<i class="tag ${s}">${TAGS[s]}</i>`]))}</section>
<div class="blocks">
<section>${partHead("", "有多少資料", "每個問題需要的資料不同，所以人數也不同。沒有開鏡頭的人仍可參加，只是不列入表情分析，也不會記成 0 分。")}${figure("people", "完成各階段的人數")}</section>
<section>${partHead(1, "推薦成效", `每人評 A、B 各選的 ${D.picks} 間，順序打散，評完才知道是哪一種。A 是符合條件的房源中隨機抽取，代表沒有個人化的排序；B 再參考偏好與行為。`)}${figs(e?.scores, wait(D, e?.n ?? 0, "完成 A、B 評分"), `<div class="two wide">${figure("effect", "同一個人對 A 和 B 的評價", segment("kind", S.kind, [["scores", "評分"], ["saves", "願意收藏"]]))}${figure("effectgap", "每個人的 B 減 A")}</div>`)}</section>
<section>${partHead(2, "行為回饋", "請模型重新排列已經評分的房源，再每次拿兩間比較：模型排在前面的，是不是本人評分較高的那間？")}${figs(D.behaviour.all[0].state !== "few", wait(D, D.behaviour.n, "有模型分數與評分"), `${figure("models", "行為和分群，各自能排對多少", segment("scope", S.scope, [["all", "全部評分房源"], ["A", "只看隨機抽取"]]))}${figure("acts", "只看其中一種行為時，能排對多少")}`)}</section>
<section>${partHead(3, "表情研究", "表情模型輸出的是臉部類別分數，不是情緒，也不等於喜好。這裡只檢查它和本人回答的方向是否相同。")}${figs(f.photo.dots || f.reveal.dots, wait(D, f.photo.n, "有照片階段的表情資料"), `<div class="bar"><div><span>比較哪一刻</span>${segment("stage", S.stage, [["photo", "只看照片時"], ["reveal", "揭曉租金時"]])}</div></div>${f[S.stage].dots ? `<div class="two wide">${figure("mood", "本人回答不同時，表情分數有沒有差別")}${figure("match", "表情變化和回答的對照")}</div>` : nothing(wait(D, f[S.stage].n, "有這個階段的表情資料"))}`)}</section>
<section>${partHead(4, "額外效益", "C 和 B 只差在有沒有參考看照片時的表情，所以只比較兩種都評過的人。")}${figs(x?.scores, wait(D, x?.n ?? 0, "完成 B、C 評分"), `<div class="two wide">${figure("extra", "同一個人對 B 和 C 的評價", segment("more", S.more, [["scores", "評分"], ["saves", "願意收藏"]]))}${figure("extragap", "每個人的 C 減 B")}</div>`)}${D.control.mixed ? figure("control", "把表情打亂，結果會不會一樣好") : x?.scores ? nothing(wait(D, D.control.n, "的表情可以做打亂對照")) : ""}</section>
${D.real ? "" : `<section class="hard">${partHead("", `${D.goal} 位夠不夠看出差別`, `從 ${N(D.pool)} 位演練者中，每次隨機抽 ${D.goal} 位有表情資料的人，重複 ${N(D.draws)} 次。這和上面示範的 ${D.people.joined} 位（${D.people.three} 位有足夠表情資料）是不同的人數。`)}${figure("chance", "C 比 B 的平均差距，每次抽樣會落在哪裡")}</section>`}
</div><div class="end">${ending(D)}</div>`;
  if (tip) root.append(tip);
  draw(root, my);
}

function listen(root, my) {
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if ("table" in b.dataset) return toggleTable(b);
    if (!b.dataset.set) return;
    my.set[b.dataset.set] = b.dataset.v;
    if (["world", "stage"].includes(b.dataset.set)) build(root, my);
    else { b.parentElement.querySelectorAll("button").forEach((o) => o.setAttribute("aria-pressed", String(o === b))); draw(root, my); }
    root.querySelector(`[data-set="${b.dataset.set}"][data-v="${b.dataset.v}"]`)?.focus({ preventScroll: true });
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
  const D = view(my), S = my.set, who = D.real ? "真人體驗者" : "模擬演練", from = (n) => `${who}，${N(n)} 位`, on = (id, make) => root.querySelector(`[data-fig="${id}"]`) && put(root, id, make);
  on("people", (w) => people(w, D, who));
  on("effect", (w) => versus(w, D.effect, "A", "B", S.kind, from(D.effect.n)));
  on("effectgap", (w) => gaps(w, D, D.effect, "A", "B", S.kind, from(D.effect.n)));
  on("models", (w) => models(w, D, S.scope, who));
  on("acts", (w) => acts(w, D, who));
  on("mood", (w) => mood(w, D, S.stage, from(D.faces[S.stage].n)));
  on("match", (w) => match(w, D, S.stage, from(D.faces[S.stage].n)));
  on("extra", (w) => versus(w, D.extra, "B", "C", S.more, from(D.extra.n)));
  on("extragap", (w) => gaps(w, D, D.extra, "B", "C", S.more, from(D.extra.n)));
  on("control", (w) => control(w, D, from(D.control.n)));
  on("chance", (w) => chance(w, D));
}

const spot = (x, y, r, fill, tip, more = "") => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="${fill}" data-tip="${tip}" ${more}/>`;
const dash = (x1, y1, x2, y2, color = C.warm) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="1.5" stroke-dasharray="6 4"/>`;

function people(w, D, who) {
  const p = D.people, list = [["同意參加", p.joined], ["完成「你有多懂租？」", p.explored], ["自由看房滿 5 間", p.browsed], ["完成推薦評分", p.rated], ["有照片階段的表情資料", p.faces], ["A、B、C 都有評分", p.three]];
  const narrow = w < 560, left = narrow ? 0 : 190, step = narrow ? 50 : 38, top = 24, most = Math.max(D.goal * 1.15, ...list.map((x) => x[1])), x = (v) => left + (v / most) * (w - left - 56), h = top + list.length * step;
  const s = [[D.few, `最低 ${D.few}`], [D.goal, `目標 ${D.goal}`]].map(([v, t]) => dash(x(v), top - 4, x(v), h) + T(x(v), 14, t, "middle")).join("") + list.map(([name, n], i) => { const y = top + i * step + (narrow ? 24 : 6); return T(narrow ? 0 : left - 14, narrow ? y - 7 : y + 15, name, narrow ? "start" : "end", "k", HALO) + (n ? B(left, y, x(n) - left, 20, i > 3 ? FACE : C.main, `${n} 位|${name}`) : "") + T(x(n) + 10, y + 15, `${n} 位`, "start", "b", HALO); }).join("");
  return { svg: legend([C.main, "所有人都會進行"], [FACE, "需要表情資料"], ["", "人數門檻", "l"]) + svg(w, h + 4, s, "完成各階段的人數"), src: who, unit: "位",
    say: p.joined ? `${p.joined} 位參與，${p.rated} 位完成推薦評分，其中 ${p.three} 位有足夠的表情資料可以比較 C。本研究事先設定，滿 ${D.few} 位才顯示結果，滿 ${D.goal} 位才計算並呈現 95% 區間。` : `正式測試還沒開始。本研究事先設定，滿 ${D.few} 位才顯示結果，滿 ${D.goal} 位才計算並呈現 95% 區間。` };
}

const mean = (list) => list.reduce((a, b) => a + b, 0) / list.length;
function versus(w, d, a, b, kind, src) {
  const save = kind === "saves", low = save ? 0 : 1, high = save ? 100 : 5, h = 300, left = 56, y = (v) => 262 - ((v - low) / (high - low)) * 236, x = [left + (w - left) * .24, left + (w - left) * .76], list = d[kind], m = [0, 1].map((i) => mean(list.map((r) => r[i]))), f = (v) => (save ? P(v, 0) : v.toFixed(2));
  const many = new Map(); for (const r of list) many.set(r.join(), (many.get(r.join()) ?? 0) + 1);
  let s = [0, 1, 2, 3, 4].map((i) => { const v = low + ((high - low) * i) / 4; return L(left, y(v), w, y(v)) + T(left - 10, y(v) + 5, save ? `${v}%` : `${v} 分`, "end"); }).join("");
  for (const [k, n] of many) { const r = k.split(",").map(Number); s += `<path d="M${x[0]},${y(r[0])}L${x[1]},${y(r[1])}" stroke="#9fb3c8" stroke-width="${1 + n * .6}" opacity=".75"/>` + r.map((v, i) => spot(x[i], y(v), 5, "#7f97b0", `${f(v)}|${[a, b][i]}・${WAYS[[a, b][i]][0]}，${n} 位`)).join(""); }
  s += L(x[0], y(m[0]), x[1], y(m[1]), C.ink, 3) + m.map((v, i) => { const [name, color] = WAYS[[a, b][i]]; return spot(x[i], y(v), 10, color, `${f(v)}|${[a, b][i]} 的平均`, 'stroke="#fff" stroke-width="2"') + T(x[i] + (i ? 18 : -18), y(v) + 6, f(v), i ? "start" : "end", "b", `${HALO};font-size:18px`) + T(x[i], 290, `${[a, b][i]}・${name}`, "middle", "k"); }).join("");
  return { svg: legend(["#7f97b0", "一位參與者", "o"], [WAYS[a][1], `${a} 平均`, "o"], [WAYS[b][1], `${b} 平均`, "o"]) + svg(w, h, s, `${a} 和 ${b} 的比較`), src, unit: save ? "每人願意收藏的比例（%）" : "每人平均評分（1 到 5 分）",
    say: `${b} 平均 ${f(m[1])}${save ? "" : " 分"}，${a} 平均 ${f(m[0])}${save ? "" : " 分"}。${list.filter((r) => r[1] > r[0]).length} 位給 ${b} 較高，${list.filter((r) => r[1] < r[0]).length} 位給 ${a} 較高，${list.filter((r) => r[1] === r[0]).length} 位相同。`, table: rows([`${a}`, `${b}`, "人數"], [...many].map(([k, n]) => [...k.split(",").map((v) => f(+v)), n])) };
}

/* 把差距相近的人往上疊，看得出有幾位 */
function stack(values, x, base, color, tell) {
  const used = [];
  return [...values].sort((a, b) => a - b).map((v) => { const at = x(v); let y = base; while (used.some(([p, q]) => Math.abs(p - at) < 11 && q === y)) y -= 12; used.push([at, y]); return [spot(at, y, 5, color, tell(v)), y]; });
}
function gaps(w, D, d, a, b, kind, src) {
  const save = kind === "saves", g = save ? d.save : d.gap, digits = save ? 0 : 2, unit = save ? "個百分點" : "分", list = d[kind].map((r) => r[1] - r[0]), far = Math.max(save ? 40 : 1, ...list.map(Math.abs)) * 1.08, x = (v) => w / 2 + (v / far) * (w / 2 - 12), color = WAYS[b][1], put1 = stack(list, x, 210, color, (v) => `${tidy(v, digits)} ${unit}|一位參與者的 ${b} 減 ${a}`), top = Math.min(...put1.map((p) => p[1]), 210), up = Math.max(0, 40 - top);
  const s = `<g transform="translate(0 ${up})">` + dash(x(0), Math.min(34, top - 14), x(0), 250) + L(0, 218, w, 218) + put1.map((p) => p[0]).join("") + (g.low !== null ? L(x(Math.max(-far, g.low)), 236, x(Math.min(far, g.high)), 236, C.ink, 4) : "") + spot(x(g.mean), 236, 8, color, `${tidy(g.mean, digits)} ${unit}|平均差距`, 'stroke="#fff" stroke-width="2"') + T(4, 270, `${a} 較高`) + T(x(0), 270, "0", "middle") + T(w - 4, 270, `${b} 較高`, "end") + "</g>";
  return { svg: legend([color, "上方小點為一位參與者", "o"], ...(g.low !== null ? [[C.ink, "平均差距的 95% 區間"]] : [])) + svg(w, 278 + up, s, `${b} 減 ${a}`), src, unit, say: `${against(b, a, g, unit, digits)}。${b === "C" ? `B 和 C 各選 ${D.picks} 間，平均有 ${D.alike.same.toFixed(1)} 間相同${D.alike.all_same ? `，${D.alike.all_same} 位的三間完全相同，差距一定是 0` : ""}。` : ""}` };
}

function dotRows(w, list, label) {
  const narrow = w < 560, left = narrow ? 4 : 170, step = narrow ? 62 : 50, h = list.length * step + 26, x = (v) => left + ((v - 20) / 80) * (w - left - 66);
  const s = dash(x(50), 4, x(50), h - 22) + list.map(({ name, color, note, f }, i) => {
    const y = i * step + (narrow ? 38 : 24);
    return T(narrow ? 0 : left - 16, narrow ? y - 17 : y + 5, name, narrow ? "start" : "end", "k", HALO) + L(x(20), y, x(100), y) + (f.mean === null ? T(x(52), y - 7, note, "start", "", HALO) : (f.low !== null ? `<line x1="${x(Math.max(20, f.low))}" y1="${y}" x2="${x(Math.min(100, f.high))}" y2="${y}" stroke="${color}" stroke-width="8" stroke-linecap="round" opacity=".28"/>` : "") + spot(x(f.mean), y, 8, color, `${P(f.mean)}|${name}，${f.n} 位`, 'stroke="#fff" stroke-width="2"') + T(w, y + 5, P(f.mean, 0), "end", "b"));
  }).join("") + [25, 50, 75, 100].map((v) => T(x(v), h - 4, `${v}%`, "middle")).join("");
  return legend(["", "50%，和隨機排序相同", "l"], ...(list.some((r) => r.f.low !== null) ? [["#c4d2e0", "95% 區間"]] : [])) + svg(w, h, s, label);
}
const UNIT = "兩間一組比較時，模型順序與本人評分相同的比例；同分的組合不計";

function models(w, D, scope, who) {
  const v = D.behaviour[scope], other = D.behaviour[scope === "all" ? "A" : "all"], [act, clan, both] = v, colors = [C.blue, C.green, C.main];
  const lead = act.mean === null ? wait(D, act.n, "可以比較") : `只用行為 ${P(act.mean, 0)}${clan.mean === null ? "" : `，只用分群 ${P(clan.mean, 0)}`}${both.mean === null ? "" : `，兩者合併 ${P(both.mean, 0)}`}。${act.state === "early" ? "未滿 20 位，只列為初步觀察。" : act.state === "flat" ? "行為的 95% 區間包含 50%，看不出穩定幫助。" : act.state === "up" ? "行為的 95% 區間高於 50%。" : "行為的 95% 區間低於 50%，方向和本人喜好相反。"}`;
  return { svg: dotRows(w, v.map((f, i) => ({ name: f.name, color: colors[i], note: `目前 ${f.n} 位`, f })), "行為和分群的吻合程度"), src: `${who}，${N(act.n)} 位；${scope === "all" ? "A、B、C 選出的全部房源" : "只有 A 隨機抽取的房源"}`, unit: UNIT,
    say: `${lead}${scope === "all" ? ` 這些房源有一部分是模型自己挑的，比較不公平。改看隨機抽取的房源時，只用行為為 ${other[0].mean === null ? "資料不足" : P(other[0].mean, 0)}。` : " 隨機抽取的房源沒有經過模型挑選，比較公平，但每人只有 3 間，數字容易變動。"}`,
    table: rows(["資訊", "人數", "平均吻合", "95% 區間"], v.map((f) => [f.name, f.n, f.mean === null ? "資料不足" : P(f.mean), f.low === null ? "未滿 20 位" : `${P(f.low, 0)} 到 ${P(f.high, 0)}`])) };
}

function acts(w, D, who) {
  const list = D.behaviour.acts, known = list.filter((f) => f.mean !== null).sort((a, b) => b.mean - a.mean), few = list.filter((f) => f.mean === null);
  return { svg: dotRows(w, list.map((f) => ({ name: `${f.name}（${f.people} 位）`, color: C.blue, note: f.people ? "人數不足，不顯示" : "沒有這種紀錄", f })), "各種行為的吻合程度"), src: `${who}；每種行為只計算做過的人`, unit: UNIT,
    say: `${known.length ? `${known.map((f) => `${f.name} ${P(f.mean, 0)}`).join("、")}。做過每種行為的人不同，彼此的差距不能直接解讀為哪一種比較有用。` : "各種行為的人數都還不足。"}${few.length ? `${few.map((f) => f.name).join("、")}未滿 ${D.few} 位，不顯示比例。` : ""}`,
    table: rows(["行為", "做過的人數", "可以比較的人數", "平均吻合"], list.map((f) => [f.name, f.people, f.n, f.mean === null ? "資料不足" : P(f.mean)])) };
}

function mood(w, D, stage, src) {
  const d = D.faces[stage], [names, when] = SAY[stage], h = 330, left = 44, far = 30, x = (i) => left + ((i + .5) * (w - left)) / 3, y = (v) => 150 - (Math.max(-far, Math.min(far, v)) / far) * 132, room = ((w - left) / 3) * .32, [bad, , good] = d.middle;
  const s = `<rect x="${left}" y="${y(D.moved)}" width="${w - left}" height="${y(-D.moved) - y(D.moved)}" fill="#f1f5f8"/>` + [-30, -20, -10, 0, 10, 20, 30].map((v) => L(left, y(v), w, y(v), v ? C.line : "#9db0c2") + T(left - 8, y(v) + 5, tidy(v, 0), "end")).join("") + d.dots.map(([a, v], i) => spot(x(a) + Math.sin(i * 12.9898) * room, y(v), 4.5, FACE, `${tidy(v, 0)} 個百分點|本人回答：${names[a]}`, 'opacity=".55"')).join("")
    + d.middle.map((v, i) => (v === null ? "" : L(x(i) - room - 8, y(v), x(i) + room + 8, y(v), C.ink, 3) + T(x(i), y(v) - 8, tidy(v, 0), "middle", "b", HALO)) + T(x(i), 306, names[i], "middle", "k") + T(x(i), 325, `${d.dots.filter((r) => r[0] === i).length} 次`, "middle")).join("");
  return { svg: legend([FACE, "看一間房源", "o"], [C.ink, "中位數"], ["#e3eaf0", `變化不到 ${D.moved} 個百分點`]) + svg(w, h, s, "表情變化和回答"), src: `${src}，${N(d.times)} 次`, unit: "「開心」類別分數和本人平常相比（百分點），超過 30 畫在邊緣",
    say: `${when}，${bad === null || good === null ? "部分回答的次數不足，不比較中位數。" : `回答「${names[2]}」和「${names[0]}」的房源，分數變化的中位數相差 ${N(Math.abs(good - bad))} 個百分點${Math.abs(good - bad) < .5 ? "，幾乎相同" : `，「${names[good > bad ? 2 : 0]}」較高`}。`}${d.fit.mean === null ? "" : `同一個人的兩間相比，表情變化與回答${fitWords(d.fit)}。`}` };
}

function match(w, D, stage, src) {
  const d = D.faces[stage], [names] = SAY[stage], cols = ["分數下降", "變化不大", "分數上升"], left = 62, wide = (w - left) / 3, high = 60, most = Math.max(1, ...d.table.flat()), [good, , bad] = d.table, quiet = d.table.reduce((a, r) => a + r[1], 0), used = good[0] + good[2] + bad[0] + bad[2], same = good[2] + bad[0];
  const s = cols.map((t, j) => T(left + (j + .5) * wide, 18, t, "middle")).join("") + d.table.map((r, i) => T(left - 10, 28 + i * high + 35, names[2 - i], "end", "k") + r.map((n, j) => B(left + j * wide + 1, 29 + i * high, wide - 2, high - 2, blues(n / most > .5 ? .6 + (n / most) * .4 : (n / most) * .8, [250, 243, 247], [142, 52, 104]), `${n} 次|${names[2 - i]}，${cols[j]}`) + T(left + (j + .5) * wide, 28 + i * high + 35, n, "middle", "b", `pointer-events:none${n / most > .5 ? ";fill:#fff" : ""}`)).join("")).join("");
  return { svg: svg(w, 32 + 3 * high, s, "表情變化和回答的對照"), src: `${src}，${N(d.times)} 次`, unit: "次", say: `${N(d.times)} 次中，${quiet} 次（${pc(quiet, d.times)}）的表情沒有明顯變化。回答「${names[2]}」或「${names[0]}」而且變化明顯的 ${used} 次中，${same} 次方向相同${used >= 5 ? `（${pc(same, used)}）` : ""}。沒有明顯變化時，表情無法說明喜不喜歡。`,
    table: rows(["本人回答", ...cols], d.table.map((r, i) => [names[2 - i], ...r])) };
}

function columns(values, low, high, size) {
  const out = Array(Math.max(1, Math.round((high - low) / size))).fill(0);
  for (const v of values) out[Math.min(out.length - 1, Math.max(0, Math.floor((v - low) / size + 1e-9)))]++;
  return out;
}
function control(w, D, src) {
  const c = D.control, low = Math.floor(Math.min(...c.mixed, c.own, c.base, 50) / 2) * 2, high = Math.ceil((Math.max(...c.mixed, c.own, c.base, 50) + .01) / 2) * 2, bins = columns(c.mixed, low, high, 1), most = Math.max(...bins), left = 6, x = (v) => left + ((v - low) / (high - low)) * (w - left * 2), wide = (w - left * 2) / bins.length, better = c.as_good <= 5;
  const near = c.own < c.base ? x(c.own) > 150 : x(c.own) > w - 150, left2 = c.own < c.base ? x(c.base) > w - 150 : x(c.base) > 150, s = bins.map((n, i) => B(left + i * wide + 1, 210 - (n / most) * 140, wide - 2, (n / most) * 140, "#c9d3dd", `${n} 次|打亂後平均吻合 ${low + i}% 到 ${low + i + 1}%`)).join("") + L(left, 210, w - left, 210) + Array.from({ length: Math.floor((high - low) / 4) + 1 }, (_, i) => low + i * 4).map((v) => T(x(v), 230, `${v}%`, x(v) < 20 ? "start" : x(v) > w - 20 ? "end" : "middle")).join("")
    + dash(x(c.base), 48, x(c.base), 210, C.blue) + L(x(c.own), 22, x(c.own), 210, FACE, 3) + T(x(c.own) + (near ? -8 : 8), 32, `真正的表情 ${P(c.own, 0)}`, near ? "end" : "start", "b", HALO) + T(x(c.base) + (left2 ? -8 : 8), 60, `不用表情 ${P(c.base, 0)}`, left2 ? "end" : "start", "k", HALO);
  return { svg: legend(["#c9d3dd", `表情打亂 ${D.shuffles} 次的結果`], [FACE, "使用真正的表情（C）"], [C.blue, "不使用表情（B）"]) + svg(w, 238, s, "表情打亂對照"), src: `${src}；只用 A、B 選出的房源，因為 C 的房源原本就是依表情挑的`, unit: "橫軸為模型順序與本人評分的平均吻合比例，縱軸為次數",
    say: `打亂後，${c.as_good < 1 && c.as_good > 0 ? "不到 1%" : P(c.as_good, 0)} 的結果和真正的表情一樣好或更好。${better ? "真正的表情比打亂後更符合本人喜好，但仍需要更多人確認。" : "真正的表情沒有明顯勝過打亂後的表情，目前看不出表情內容帶來幫助。"}` };
}

function chance(w, D) {
  const { linked, noise } = D.chances, all = [...linked.gaps, ...noise.gaps], low = Math.floor(Math.min(...all, 0) * 10) / 10, high = Math.ceil(Math.max(...all, 0) * 10) / 10, size = .05, x = (v) => 6 + ((v - low) / (high - low)) * (w - 12), A1 = columns(linked.gaps, low, high, size), A2 = columns(noise.gaps, low, high, size), most = Math.max(...A1, ...A2), wide = (w - 12) / A1.length;
  const row = (bins, base, color, name) => bins.map((n, i) => (n ? B(6 + i * wide + .5, base - (n / most) * 90, wide - 1, (n / most) * 90, color, `${n} 次|${name}\n平均差距 ${tidy(low + i * size, 2)} 到 ${tidy(low + (i + 1) * size, 2)} 分`) : "")).join("") + L(6, base, w - 6, base) + T(6, base - 96, name, "start", "k", HALO), rate = (v) => (v > 0 && v < 1 ? P(v) : P(v, 0));
  const s = dash(x(0), 18, x(0), 246) + row(A1, 118, FACE, "表情反映喜好") + row(A2, 238, "#8496a8", "表情與喜好無關") + [low, 0, high].map((v, i) => T(i ? (i > 1 ? w - 6 : x(0)) : 6, 262, tidy(v, 1), i ? (i > 1 ? "end" : "middle") : "start")).join("");
  return { svg: svg(w, 268, s, "抽樣結果"), src: `模擬演練，每種設定抽樣 ${N(D.draws)} 次`, unit: "橫軸為 C 減 B 的平均評分差距（分），縱軸為抽樣次數", say: `表情真的反映喜好時，${rate(linked.up)} 的抽樣能看出 C 較好，其餘 ${rate(linked.flat + linked.down)} 看不出來。表情與喜好無關時，這次模擬有 ${rate(noise.up)} 顯示 C 較好，${rate(noise.down)} 顯示較差。${mean(noise.gaps) < -.05 ? "無關時的差距略偏向 B，因為加入沒有用的資訊，會稀釋原本的推薦依據。" : ""}`,
    table: rows(["設定", "看出 C 較好", "看不出差異", "看出 C 較差"], [["表情反映喜好", linked], ["表情與喜好無關", noise]].map(([n, v]) => [n, rate(v.up), rate(v.flat), rate(v.down)])) };
}

function ending(D) {
  const can = D.real ? answers(D).filter((r) => r[3] !== "few").map((r) => `${r[0]}：${r[2]}`) : ["分析流程可以從真實房源選出 A、B、C 三種推薦，並完成四個問題的計算。", `${D.goal} 位時，分析較容易漏掉小幅幫助，在這次模擬設定下，很少把沒有幫助看成有幫助。`];
  return `<section class="todo rules"><h2>怎樣才算有幫助，事先說好</h2><p>在正式測試前先訂好標準，看到結果後不再更改。目前網站的推薦沒有使用表情。</p>${rows(["C 比 B 的評分結果", "會怎麼寫", "對網站的建議"], [["95% 區間高於 0", "這次研究中，加入表情後評分較高。", "先擴大測試，仍由使用者決定要不要開鏡頭。"], ["95% 區間包含 0", "看不出表情帶來額外幫助。", "維持不使用表情，以行為和自填條件為主。"], ["95% 區間低於 0", "加入表情後評分較低。", "不採用，並檢查表情模型的使用方式。"], [`未滿 ${D.goal} 位`, "只列為初步觀察。", "不做決定，繼續收集資料。"]])}</section>`
    + reading(can.length ? can : ["目前人數不足，只能看出有多少人完成各階段。"], ["表情分數不等於真實情緒，也不等於喜好。表情和回答方向相同，不代表是表情造成的。", "A 是條件內的隨機抽取，不是網站上每一種排序，所以不能說推薦比所有排序都好。", D.real ? "參與者人數少，也不是隨機抽樣的租客，結果不能推論到一般人。" : "演練的評分由程式產生，誰會比較好已經寫在設定裡，不能當作推薦成效。", "看不出差異，可能是真的沒有幫助，也可能是人數不夠。"])
    + method([`主要指標是同一個人的平均評分差距（B 減 A、C 減 B），正式測試前就決定。收藏意願、吻合程度和打亂對照是補充，不能單獨當作結論。`, `未滿 ${D.few} 位只列人數；${D.few} 到 ${D.goal - 1} 位標示為初步觀察；滿 ${D.goal} 位才計算 95% 區間。這是本研究事先設定的門檻，不是統計上的限制，達到 ${D.goal} 位也不代表樣本足夠。`, "推薦的分數在評分前就存好，評分後不重新計算。三種推薦使用相同的條件和候選房源，順序打散。", `吻合程度：每個人的房源兩兩比較，看模型順序和本人評分是否相同，再把每個人的結果平均。50% 代表和隨機一樣。它不是模型準確率。`, "行為包含瀏覽、收藏、比較，以及本人在「你有多懂租？」的選擇。分群使用最接近的模擬族群平均，不是真人分群。", `表情變化是和本人看房前的平常表情相比，變化不到 ${D.moved} 個百分點視為不明顯。至少 3 間有表情資料才會產生 C。`, `打亂對照：把同一個人的表情隨機分給其他房源，重算 ${D.shuffles} 次。只計算 A、B 選出的房源，因為它們不是依表情挑的。`, ...(D.order.length ? [`觀看順序的平均評分：${D.order.map(([k, v]) => `${k} ${v.toFixed(1)} 分`).join("、")}。差距大時，順序可能影響評分。`] : []), "影像只在這台電腦處理，不保存照片或影片。試測和模擬資料都不會列入真人結果。"]);
}
