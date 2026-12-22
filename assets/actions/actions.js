/* 卡片上的愛心和「加入比較」。卡片是一整塊 HTML，所以在這裡統一聽點擊，再把動作傳回 Python。 */
export default function ({ setTriggerValue }) {
  const listen = (event) => {
    const button = event.target.closest?.("button[data-act]");
    if (!button) return;
    event.preventDefault();
    if (button.classList.contains("heart")) button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true");   // 先變色，不等伺服器
    setTriggerValue("act", button.dataset.act);
  };
  document.addEventListener("click", listen);
  return () => document.removeEventListener("click", listen);
}
