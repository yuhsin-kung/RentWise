/* 租屋數據研究中心：各頁圖表共用的零件。Python 會把這個檔案接在每一頁的程式前面，所以這裡的名字各頁不能重複。 */
const C = { ink: "#22344a", soft: "#586a7e", line: "#d8e3ec", main: "#2b4f7c", light: "#c3d3e4", warm: "#b8611a", green: "#237a53", mint: "#bfe0cf", blue: "#2f6db3", orange: "#cd8230" };
const N = (v) => Math.round(v).toLocaleString("en-US");
const P = (v, digits = 1) => v.toFixed(digits) + "%";
const whole = (v) => (Number.isInteger(v) ? N(v) : v.toFixed(1));
const part = (a, b) => (b ? (a / b) * 100 : 0);
const pc = (a, b) => `${Math.round(part(a, b))}%`;
const signed = (v, digits = 0) => (v > 0 ? "＋" : v < 0 ? "−" : "") + (digits ? Math.abs(v).toFixed(digits) : N(Math.abs(v)));
const quantile = (list, p) => { const s = [...list].sort((a, b) => a - b), i = (s.length - 1) * p, low = Math.floor(i); return s[low] + (s[Math.ceil(i)] - s[low]) * (i - low); };

/* ---------- SVG ---------- */
const T = (x, y, text, at = "start", cls = "", style = "") => `<text x="${x}" y="${y}" text-anchor="${at}" class="${cls}"${style ? ` style="${style}"` : ""}>${text}</text>`;
const L = (x1, y1, x2, y2, color = C.line, width = 1) => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${width}"/>`;
const B = (x, y, w, h, fill, tip) => `<rect x="${x}" y="${y}" width="${Math.max(0, w)}" height="${Math.max(0, h)}" rx="3" fill="${fill}" data-tip="${tip}"/>`;
const O = (x, y, fill, tip) => `<circle cx="${x}" cy="${y}" r="7" fill="${fill}" stroke="#fff" stroke-width="2" pointer-events="none"/><circle cx="${x}" cy="${y}" r="14" fill="transparent" data-tip="${tip}"/>`;
const svg = (w, h, body, label) => `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${label}">${body}</svg>`;
const stripes = (id, back, front, gap = 6) => `<pattern id="${id}" width="${gap}" height="${gap}" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="${gap}" height="${gap}" fill="${back}"/><rect width="${gap / 3}" height="${gap}" fill="${front}"/></pattern>`;
const HALO = "paint-order:stroke;stroke:#fff;stroke-width:5px";
const blues = (k, from = [237, 244, 249], to = [31, 66, 110]) => `rgb(${from.map((v, i) => Math.round(v + (to[i] - v) * k)).join()})`;

/* ---------- 一張圖：標題、選項、圖、一句解讀、來源和單位、數據表 ---------- */
const segment = (name, value, options) => `<span class="picks" role="group">${options.map(([v, text]) => `<button type="button" data-set="${name}" data-v="${v}" aria-pressed="${String(v) === String(value)}">${text}</button>`).join("")}</span>`;
const figure = (id, title, control = "") => `<figure class="fig" data-fig="${id}"><header><h3>${title}</h3>${control}</header><div class="plot"></div><div class="say"></div><div class="foot"></div><div class="tabs" hidden></div></figure>`;
const rows = (head, body) => `<div class="tab" tabindex="0"><table><thead><tr>${head.map((x) => `<th scope="col">${x}</th>`).join("")}</tr></thead><tbody>${body.map((r) => `<tr>${r.map((x) => `<td>${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const legend = (...items) => `<div class="keys">${items.map(([color, name, shape = ""]) => `<span><i class="${shape}"${shape === "l" ? "" : ` style="background:${color}"`}></i>${name}</span>`).join("")}</div>`;
const nothing = (text) => `<div class="none">${text}</div>`;

function put(root, id, draw) {
  const box = root.querySelector(`[data-fig="${id}"]`), plot = box.querySelector(".plot"), r = draw(plot.clientWidth), tabs = box.querySelector(".tabs");
  plot.innerHTML = r.svg;
  box.querySelector(".say").innerHTML = r.say ? `<p>${r.say}</p>` : "";
  tabs.innerHTML = r.table ?? "";
  if (!r.table) tabs.hidden = true;
  box.querySelector(".foot").innerHTML = `${r.src ? `<span>資料來源：${r.src}</span>` : ""}${r.unit ? `<span>單位：${r.unit}</span>` : ""}${r.table ? `<button type="button" data-table aria-expanded="${!tabs.hidden}">${tabs.hidden ? "查看" : "收起"}數據表</button>` : ""}`;
}
function toggleTable(button) {
  const tabs = button.closest(".fig").querySelector(".tabs");
  tabs.hidden = !tabs.hidden;
  button.textContent = `${tabs.hidden ? "查看" : "收起"}數據表`;
  button.setAttribute("aria-expanded", String(!tabs.hidden));
}

const finding = (title, ...more) => `<section class="find" aria-live="polite"><small>主要發現</small><h2>${title}</h2>${more.filter(Boolean).map((x) => `<p>${x}</p>`).join("")}</section>`;
const points = (list) => `<ul>${list.map((x) => `<li>${x}</li>`).join("")}</ul>`;
const reading = (can, cannot) => `<section class="read"><h2>數據解讀</h2><div><h3>可以看出</h3>${points(can)}</div><div><h3>還不能說明的事</h3>${points(cannot)}</div></section>`;
const method = (list) => `<details class="how"><summary>研究方法與限制</summary>${points(list)}</details>`;

/* 滑鼠移到圖上時的說明。data-tip 是「數字|說明」。 */
function tips(root) {
  const tip = Object.assign(document.createElement("div"), { className: "tip" });
  root.append(tip);
  root.addEventListener("pointermove", (e) => {
    const at = e.target.closest?.("[data-tip]");
    if (!at) return tip.classList.remove("on");
    const [value, text] = at.dataset.tip.split("|");
    tip.replaceChildren(Object.assign(document.createElement("b"), { textContent: value }), Object.assign(document.createElement("span"), { textContent: text ?? "" }));
    tip.classList.add("on");
    const r = tip.getBoundingClientRect();
    tip.style.left = `${Math.max(8, Math.min(innerWidth - r.width - 8, e.clientX + 14))}px`;
    tip.style.top = `${e.clientY - r.height - 14 < 8 ? e.clientY + 18 : e.clientY - r.height - 14}px`;
  });
  root.addEventListener("pointerleave", () => tip.classList.remove("on"));
}
