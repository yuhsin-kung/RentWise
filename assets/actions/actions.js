/* 卡片上的愛心和「加入比較」。卡片是一整塊 HTML，所以在這裡統一聽點擊，再把動作傳回 Python。
   示範版的收藏存在訪客自己的瀏覽器：saved 是 null 代表 Python 還沒拿到，先交過去；之後有變動就存回來。 */
const SHELF = "rentwise-favorites";
export default function ({ data, setTriggerValue, parentElement }) {
  if (data?.demo) {
    try {
      if (data.saved === null) setTriggerValue("load", localStorage.getItem(SHELF) || "[]");
      else localStorage.setItem(SHELF, data.saved);
    } catch {        // 瀏覽器不允許儲存時，這次開頁期間仍可收藏
      if (data.saved === null) setTriggerValue("load", "[]");
    }
  }
  const listen = (event) => {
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
