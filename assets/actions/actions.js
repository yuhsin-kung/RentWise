/* 卡片上的愛心和「加入比較」。卡片是一整塊 HTML，所以在這裡統一聽點擊，再把動作傳回 Python。
   示範版的收藏存在訪客自己的瀏覽器：saved 是 null 代表 Python 還沒拿到，先交過去；之後有變動就存回來。 */
const SHELF = "rentwise-favorites";

/* 複製文字。公開版的頁面包在框架裡，新的寫法可能被擋，就改用舊的 */
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* 往下試舊的寫法 */ }
  const box = Object.assign(document.createElement("textarea"), { value: text, style: "position:fixed;opacity:0" });
  document.body.append(box);
  box.select();
  const done = document.execCommand("copy");
  box.remove();
  return done;
}

/* 目前搜尋條件的網址。公開版框架裡的網址多一段 /~/+/，要拿掉別人才打得開 */
function shareLink() {
  const url = new URL(location.href);
  url.pathname = url.pathname.replace(/\/~\/\+\/?/, "/");
  url.searchParams.delete("n");
  url.hash = "";
  return url.href;
}

/* 看完房源回到清單，停在原本的位置。點進去時記下，回來時清單畫好了再捲；期間使用者自己動了就不搶 */
const SPOT = "rentwise-spot", scroller = () => document.querySelector(".stMain");
const place = () => { const q = new URLSearchParams(location.search); ["id", "kwh", "hot", "tap", "days", "fare", "wash", "extra", "share"].forEach((k) => q.delete(k)); q.sort(); return q.toString(); };
function leave() {
  try { sessionStorage.setItem(SPOT, JSON.stringify({ at: place(), top: scroller()?.scrollTop || 0 })); } catch { /* 不能存就從頭看 */ }
}
/* 網址帶著段落（例如 #at-privacy）時，內容晚一點才畫出來，等到了再捲過去 */
function jump(tries = 60) {
  if (!/^#at-[a-z]+$/.test(location.hash)) return;
  const part = document.getElementById(location.hash.slice(1));
  if (part) setTimeout(() => part.scrollIntoView(), 300);
  else if (tries) setTimeout(() => jump(tries - 1), 150);
}

function comeBack() {
  if (new URLSearchParams(location.search).has("id")) return;
  let spot;
  try { spot = JSON.parse(sessionStorage.getItem(SPOT)); sessionStorage.removeItem(SPOT); } catch { return; }
  if (!spot?.top || spot.at !== place()) return;
  const end = Date.now() + 12000, stop = () => { clearInterval(timer); ["wheel", "touchstart", "keydown", "pointerdown"].forEach((x) => removeEventListener(x, stop, true)); };
  const timer = setInterval(() => {
    const box = scroller();
    if (box && box.scrollHeight - box.clientHeight >= spot.top) { box.scrollTop = spot.top; if (Math.abs(box.scrollTop - spot.top) < 2) return stop(); }
    if (Date.now() > end) stop();
  }, 100);
  ["wheel", "touchstart", "keydown", "pointerdown"].forEach((x) => addEventListener(x, stop, true));
}

export default function ({ data, setTriggerValue, parentElement }) {
  if (data?.demo) {
    try {
      if (data.saved === null) setTriggerValue("load", localStorage.getItem(SHELF) || "[]");
      else localStorage.setItem(SHELF, data.saved);
    } catch {        // 瀏覽器不允許儲存時，這次開頁期間仍可收藏
      if (data.saved === null) setTriggerValue("load", "[]");
    }
  }
  if (!parentElement.back) { parentElement.back = true; comeBack(); jump(); }
  const listen = (event) => {
    const link = event.target.closest?.("a[href]");
    if (link && /[?&]id=\d/.test(link.getAttribute("href")) && !new URLSearchParams(location.search).has("id")) leave();
    const tool = event.target.closest?.("button[data-copy], button[data-fold]");
    if (tool?.hasAttribute("data-fold")) return tool.setAttribute("aria-expanded", tool.getAttribute("aria-expanded") !== "true");
    if (tool) {
      const label = tool.dataset.label ??= tool.textContent;
      copy(tool.dataset.copy || shareLink()).then((done) => { tool.textContent = done ? "已複製" : "沒辦法複製，請手動選取"; setTimeout(() => (tool.textContent = label), 2500); });
      return;
    }
    // 全部照片：按照片以外的任何地方都能關
    const album = event.target.closest?.('[role="dialog"]');
    if (album?.querySelector(".album") && !event.target.closest("img, button")) return album.querySelector('button[aria-label="Close"]')?.click();
    const button = event.target.closest?.("button[data-act]");
    if (!button) return;
    event.preventDefault();
    if (button.classList.contains("heart")) button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true");   // 先變色，不等伺服器
    setTriggerValue("act", button.dataset.act);
  };
  // data 一變 Streamlit 就會重跑這支函式，卻不會先清掉上一次的監聽，要自己換掉，不然按一下會算兩下
  parentElement.stopListening?.();
  document.addEventListener("click", listen);
  return (parentElement.stopListening = () => document.removeEventListener("click", listen));
}
