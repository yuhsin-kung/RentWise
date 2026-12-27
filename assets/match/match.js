/* 幫你選：一次問一題，最後拉比重。比重在瀏覽器裡算，一拉就重排；學校、預算和條件交回 Python 篩房源。
   Python 傳來的 homes 只留「不管比重怎麼拉都可能進前 8 名」的，見 recommend.contenders。 */
const NAMES = ["省錢", "通勤近", "空間大", "設備齊", "少踩雷"];
/* 一鍵模式：名稱、適合誰、對應第幾項（-1 是各項均衡） */
const MODES = [["綜合評估", "各項條件都想兼顧", -1], ["預算優先", "想降低每月生活支出", 0], ["通勤優先", "想縮短上課時間", 1], ["空間優先", "想住得寬敞一點", 2], ["設備優先", "想少買家具家電", 3], ["安心優先", "想避開租屋風險", 4]];
const DEFAULT = [35, 25, 15, 10, 15], STEP = 5, SHOWN = 8;
const money = (x) => x.toLocaleString("en-US");
const safe = (x) => String(x).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const fill = (r) => r.style.setProperty("--at", `${((r.value - r.min) / (r.max - r.min)) * 100}%`);

const sum = (list) => list.reduce((a, b) => a + b, 0);

/* 拉其中一項。拉過的（set）不會再被動到，還沒拉過的照原本的比例分剩下的；一格 5%，總和不超過 100。
   五項都拉過又調低時，會有還沒分配的，排名照現有的比例算。 */
export function share(weights, i, value, set) {
  const held = sum(weights.filter((_, k) => k !== i && set.includes(k))), free = weights.map((_, k) => k).filter((k) => k !== i && !set.includes(k));
  const top = 100 - held, mine = Math.max(Math.min(value, top), held || free.length ? 0 : STEP), rest = (top - mine) / STEP;
  const out = weights.map((w, k) => (k === i ? mine : w)), all = sum(free.map((k) => weights[k]));
  if (!free.length) return out;
  const exact = free.map((k) => (all ? weights[k] / all : 1 / free.length) * rest), whole = exact.map(Math.floor), left = rest - sum(whole);
  exact.map((x, n) => [x - whole[n], n]).sort((a, b) => b[0] - a[0]).slice(0, left).forEach((x) => whole[x[1]]++);
  free.forEach((k, n) => (out[k] = whole[n] * STEP));
  return out;
}

/* 一鍵模式：最在意的占 60%，其他照預設比例分 */
const favor = (i) => share(DEFAULT, i, 60, []);

/* 和 recommend.ranked 同一套：總分四捨五入，同分時便宜的在前 */
const rank = (homes, weights, all = sum(weights)) => homes
  .map((h) => ({ h, total: Math.floor((2 * sum(h.scores.map((x, k) => x * weights[k])) + all) / (2 * all)) }))
  .sort((a, b) => b.total - a.total || a.h.cost - b.h.cost || a.h.id - b.h.id).slice(0, SHOWN);

function build(root) {
  root.querySelector(".quiz").innerHTML = `
<section class="step" data-step="1"><div class="bird"></div><div class="box"><p class="small">第 1 題，共 3 題</p><h1 class="ask"></h1>
<div class="by" role="group" aria-label="用什麼找"><button type="button" data-by="school">學校</button><button type="button" data-by="stop">捷運站</button></div>
<div class="lines" role="group" aria-label="路線"></div><input type="search" aria-label="搜尋其他學校" placeholder="找其他學校" autocomplete="off"><div class="places"></div>
<div class="foot"><button type="button" class="plain" data-go="skip">暫不選擇</button><button type="button" class="next" data-go="2">下一題</button></div></div></section>
<section class="step" data-step="2" hidden><div class="bird"></div><div class="box"><p class="small">第 2 題，共 3 題</p><h1>每月支出上限</h1><p class="big"><span></span> <small>元</small></p>
<input type="range" class="budget" aria-label="每月預算"><p class="small">包含房租、水電和網路</p><p class="many" aria-live="polite"></p>
<div class="foot"><button type="button" class="plain" data-go="1">上一題</button><button type="button" class="next" data-go="3">下一題</button></div></div></section>
<section class="result" data-step="3" hidden><div class="panel"><p class="small">第 3 題，共 3 題</p><h2>最重視哪一項？</h2><div class="modes" role="group" aria-label="推薦方式"></div><details class="fine"><summary>自行調整比重</summary><p class="small state" aria-live="polite"></p>
${NAMES.map((x, i) => `<div class="weight"><label for="weight${i}"><span>${x}</span><i>自動</i><b></b></label><input type="range" id="weight${i}" min="0" max="100" step="${STEP}"></div>`).join("")}
<button type="button" class="plain again">重新分配</button></details>
<div class="purse"><label for="purse"><span>每月預算</span><b></b></label><input type="range" id="purse"></div>
<div class="only"></div></div>
<div class="list"><h2></h2><p class="small tally"></p><p><button type="button" class="plain" data-go="2">調整預算</button>　<button type="button" class="plain" data-go="1">變更地點</button></p><div class="ranks"></div></div></section>`;
}

export default function ({ data, setTriggerValue, parentElement: root }) {
  if (!data) return;
  const my = (root.quiz ??= { step: data.start, place: data.place, budget: data.budget, weights: data.weights, set: data.set, full: false, open: null, by: data.place.startsWith("捷運") ? "stop" : "school" });
  my.data = data;
  my.send = (more = {}) => setTriggerValue("act", { place: my.place, budget: my.budget, weights: my.step === 3 ? my.weights : null, set: my.set, only: my.only ?? my.data.only, ...more });
  if (!root.querySelector(".step")) build(root), listen(root, my);
  my.only = data.only;
  draw(root, my);
}

function listen(root, my) {
  const $ = (x) => root.querySelector(x);
  $("[type=search]").addEventListener("input", () => places(root, my));
  $(".budget").addEventListener("input", (e) => { my.budget = +e.target.value; budget(root, my); });
  $("#purse").addEventListener("input", (e) => { my.budget = +e.target.value; purse(root, my); });
  $("#purse").addEventListener("change", () => { my.waiting = true; list(root, my); my.send(); });
  root.querySelectorAll(".weight input").forEach((r, i) => {
    r.addEventListener("input", () => { const want = +r.value;
      my.weights = share(my.weights, i, want, my.set); my.full = want > my.weights[i];
      if (!my.set.includes(i)) my.set = [...my.set, i];
      weights(root, my); list(root, my); });
    r.addEventListener("change", () => my.send());         // 放開才告訴 Python，網址和 AI 說明會跟著更新
  });
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.classList.contains("again")) { my.weights = [...DEFAULT]; my.set = []; my.full = false; weights(root, my); list(root, my); my.send(); }
    else if (b.dataset.mode) { const i = +b.dataset.mode; my.weights = i < 0 ? [...DEFAULT] : favor(i); my.set = i < 0 ? [] : [i]; my.full = false; weights(root, my); list(root, my); my.send(); }
    else if (b.dataset.by) { my.by = b.dataset.by; places(root, my); }
    else if (b.dataset.line) { my.line = b.dataset.line; places(root, my); }
    else if (b.dataset.place !== undefined) { my.place = b.dataset.place; places(root, my); }
    else if (b.dataset.only) { const x = b.dataset.only; my.only = my.only.includes(x) ? my.only.filter((y) => y !== x) : [...my.only, x]; my.waiting = true; draw(root, my); my.send(); }
    else if (b.dataset.how) { my.open = my.open === +b.dataset.how ? null : +b.dataset.how; list(root, my); }
    else if (b.dataset.go) {
      const go = b.dataset.go;
      if (go === "skip") my.place = "";
      my.step = go === "skip" ? 2 : +go;
      if (my.step === 3) my.waiting = !same(my);
      draw(root, my);
      if (my.step > 1) my.send();
      root.scrollIntoView({ block: "start" });
      $(`[data-step="${my.step}"] ${my.step === 1 ? ".by button" : "input"}`)?.focus({ preventScroll: true });
    }
  });
}

/* Python 傳來的房源，是不是照現在的學校、預算和條件挑的 */
const same = (my) => my.data.homes && my.data.place === my.place && my.data.budget === my.budget && [...my.data.only].sort().join() === [...(my.only ?? [])].sort().join();

function draw(root, my) {
  root.querySelectorAll("[data-step]").forEach((x) => (x.hidden = +x.dataset.step !== my.step));
  if (my.step === 1) places(root, my);
  if (my.step === 2) budget(root, my);
  if (my.step === 3) {
    weights(root, my);
    purse(root, my);
    root.querySelector(".only").innerHTML = Object.entries(my.data.choices).map(([title, names]) => `<div role="group" aria-label="${safe(title)}"><p>${safe(title)}</p>${names.map((x) => `<button type="button" data-only="${safe(x)}" aria-pressed="${my.only.includes(x)}">${safe(x)}</button>`).join("")}</div>`).join("");
    list(root, my);
  }
}

/* 學校和捷運站分開選：學校先列常用的，其他用搜尋；捷運站先選路線，再點車站 */
function places(root, my) {
  const { data: d } = my, stop = my.by === "stop", find = root.querySelector("[type=search]"), plain = (x) => x.replace(/臺/g, "台").toLowerCase();
  root.querySelector(".ask").textContent = stop ? "要離哪一站近？" : "請選擇就讀學校";
  root.querySelectorAll("[data-by]").forEach((x) => x.setAttribute("aria-pressed", x.dataset.by === my.by));
  root.querySelector(".lines").hidden = !stop;
  find.hidden = stop;
  let names, name;
  if (stop) {
    my.line ??= Object.keys(d.lines).find((x) => d.lines[x].includes(my.place)) ?? Object.keys(d.lines)[0];
    root.querySelector(".lines").innerHTML = Object.keys(d.lines).map((x) => `<button type="button" data-line="${safe(x)}" aria-pressed="${x === my.line}">${safe(x)}</button>`).join("");
    names = d.lines[my.line];
    name = (x) => x.replace(/^捷運|站$/g, "");
  } else {
    const typed = plain(find.value.trim());
    names = typed ? d.schools.filter((x) => plain(x).includes(typed)).slice(0, SHOWN) : d.popular;
    if (!typed && d.schools.includes(my.place) && !names.includes(my.place)) names = [my.place, ...names.slice(0, SHOWN - 1)];
    name = (x) => x.split("（")[0];
  }
  const box = root.querySelector(".places");
  box.classList.toggle("stops", stop);
  box.innerHTML = names.map((x) => `<button type="button" data-place="${safe(x)}" aria-pressed="${x === my.place}">${safe(name(x))}</button>`).join("") || "<p>查無符合的學校，請改用學校簡稱搜尋。</p>";
  root.querySelector('[data-step="1"] .next').disabled = !my.place;
}

function budget(root, my) {
  const r = root.querySelector(".budget"), { low, high, step } = my.data.range;
  Object.assign(r, { min: low, max: high, step, value: my.budget });
  fill(r);
  root.querySelector(".big span").textContent = money(my.budget);
  const ready = my.data.place === my.place, n = my.data.counts[(my.budget - low) / step];
  root.querySelector(".many").textContent = ready ? `${my.place ? `到${my.data.short} ${my.data.within} 分鐘內，` : ""}共 ${money(n)} 間符合條件。` : "正在統計符合條件的房源…";
}

function purse(root, my) {
  const r = root.querySelector("#purse"), { low, high, step } = my.data.range;
  Object.assign(r, { min: low, max: high, step, value: my.budget });
  fill(r);
  root.querySelector(".purse b").textContent = `${money(my.budget)} 元`;
}

function weights(root, my) {
  const now = my.weights.join(), mode = [-1, 0, 1, 2, 3, 4].find((i) => (i < 0 ? DEFAULT : favor(i)).join() === now);
  root.querySelector(".modes").innerHTML = MODES.map(([x, about, i]) => `<button type="button" data-mode="${i}" aria-pressed="${i === mode}"><b>${x}</b><span>${i === 1 && !my.place ? "希望離捷運站近" : about}</span></button>`).join("");
  if (mode === undefined) root.querySelector(".fine").open = true;         // 自己調過的，回來時直接看得到
  const left = 100 - sum(my.weights), auto = my.weights.filter((_, k) => !my.set.includes(k)), some = my.set.length > 0;
  root.querySelector(".state").textContent = left ? `尚有 ${left}% 可分配至任一項目。` : my.full ? "各項比重合計已達 100%。如需提高某項比重，請先調低其他項目。"
    : !some ? "請先調整最重視的項目，系統會自動分配其餘比重。" : auto.length ? `已調整的比重維持不變，其餘 ${sum(auto)}% 由系統自動分配。` : "各項比重合計為 100%。";
  root.querySelector(".again").hidden = !some;
  root.querySelectorAll(".weight").forEach((x, i) => {
    const r = x.querySelector("input");
    r.value = my.weights[i];
    fill(r);
    x.classList.toggle("auto", some && !my.set.includes(i));
    x.querySelector("b").textContent = `${my.weights[i]}%`;
    if (i === 1) x.querySelector("span").textContent = my.place ? NAMES[1] : "捷運近";
  });
}

function list(root, my) {
  const box = root.querySelector(".list"), out = box.querySelector(".ranks"), d = my.data, ready = same(my);
  box.classList.toggle("busy", !ready);
  if (!ready) { box.querySelector("h2").textContent = "正在依需求篩選房源…"; box.querySelector(".tally").textContent = ""; return; }
  const old = {}, top = rank(d.homes, my.weights);
  out.querySelectorAll("li").forEach((x) => (old[x.dataset.id] = x.getBoundingClientRect().top));
  box.querySelector("h2").textContent = top.length ? `優先推薦的 ${top.length} 間房源` : "沒有符合的房源";
  box.querySelector(".tally").textContent = `${my.place ? `到${d.short} ${d.within} 分鐘內，` : ""}每月${d.aid ? "扣掉租補後 " : " "}${money(d.budget)} 元以內，共 ${money(d.total)} 間。`;
  out.innerHTML = top.length ? `<ol>${top.map((x, i) => item(x, i, my)).join("")}</ol>` : `<div class="nobody"><p>${safe(d.none)}</p><button type="button" class="next" data-go="2">改預算</button></div>`;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  out.querySelectorAll("li").forEach((x) => {        // 名次變了就滑過去
    const from = old[x.dataset.id], to = x.getBoundingClientRect().top;
    if (from !== undefined && Math.abs(from - to) > 1) x.animate([{ transform: `translateY(${from - to}px)` }, { transform: "none" }], { duration: 280, easing: "ease-out" });
  });
}

function item({ h, total }, i, my) {
  const on = my.open === h.id, names = my.place ? NAMES : NAMES.with(1, "捷運近");
  const href = `?${my.data.query}&w=${my.weights.join("-")}${my.set.length ? `&set=${my.set.join("-")}` : ""}&id=${h.id}`;
  return `<li data-id="${h.id}"><button class="heart" type="button" data-act="save:${h.id}" aria-pressed="${my.data.saved.includes(h.id)}" aria-label="收藏這間"></button>
<a class="one" href="${safe(href)}"><div class="pic"><img src="${safe(h.photo)}" alt="" loading="lazy"><i>${i + 1}</i></div><div class="about"><p class="cost"><b>${money(h.rent)}</b> 元／月</p>
<p class="why">${safe(h.why)}</p><p class="what">${safe(h.what)}</p>${h.tags}${h.miss ? `<p class="miss">要取捨：${safe(h.miss)}</p>` : ""}</div><p class="score">適合度<b>${total}</b></p></a>
<button type="button" class="how" data-how="${h.id}" aria-expanded="${on}">${on ? "收起" : "計算方式"}</button>
${on ? `<div class="sum">${names.map((x, k) => `<span>${x}</span><span>${my.weights[k]}%</span><i style="--at:${h.scores[k]}%"></i><b>${h.scores[k]} 分</b>`).join("")}</div>` : ""}</li>`;
}
