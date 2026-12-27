/* 最近看過的房源。只存在這個瀏覽器，不傳回 Python：詳細頁記下這一間（data.seen），其他頁把清單畫出來。 */
let SHELF = "rentwise-recent";
const KEEP = 12;
const text = (tag, words, css = "") => Object.assign(document.createElement(tag), { textContent: words, className: css });

/* 存的內容可能被改過，格式不對的略過；照片只收 https */
function read() {
  try {
    const list = JSON.parse(localStorage.getItem(SHELF) || "[]");
    return Array.isArray(list) ? list.filter((x) => Number.isSafeInteger(x?.id) && x.id > 0 && typeof x.title === "string" && Number.isFinite(x.rent)).slice(0, KEEP) : [];
  } catch { return []; }
}

function write(list) {
  try { localStorage.setItem(SHELF, JSON.stringify(list)); } catch { /* 瀏覽器不允許儲存，就不記 */ }
}

export default function ({ data, parentElement: root }) {
  const box = root.querySelector(".recent");
  if (!box || !data) return;
  SHELF = `rentwise-recent${data.who ? `-${data.who}` : ""}`;          /* 同一台電腦換人體驗時，各看各的 */
  if (data.seen) return write([data.seen, ...read().filter((x) => x.id !== data.seen.id)].slice(0, KEEP));
  const draw = () => {
    const list = read().slice(0, data.most);
    box.replaceChildren();
    if (!list.length) return;
    const top = document.createElement("div"), clear = text("button", "清除紀錄", "clear"), rows = text("div", "", "nears");
    top.className = "recent-top";
    clear.type = "button";
    clear.onclick = () => { write([]); draw(); };
    top.append(text("h2", "最近看過"), clear);
    for (const x of list) {
      const a = text("a", "", "near"), photo = text("div", "", "photo"), about = document.createElement("div"), rent = text("p", x.rent.toLocaleString("en-US"), "rent");
      a.href = `?${data.query ? `${data.query}&` : ""}id=${x.id}`;
      if (/^https:\/\//.test(x.photo || "")) photo.append(Object.assign(new Image(), { src: x.photo, alt: "", loading: "lazy" }));
      rent.append(text("small", "元／月"));
      about.append(rent, text("p", String(x.about || "")), text("p", x.title, "name"));
      a.append(photo, about);
      rows.append(a);
    }
    box.append(top, rows);
  };
  draw();
}
