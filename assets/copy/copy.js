/* 複製文案的按鈕 */
export default function ({ data, parentElement: root }) {
  const button = root.querySelector(".copy");
  if (!button || !data) return;
  button.onclick = async () => {
    let done = true;
    try { await navigator.clipboard.writeText(data.text); } catch { done = false; }
    button.textContent = done ? "已複製" : "無法複製，請自行選取";
    setTimeout(() => { button.textContent = "複製文案"; }, 2000);
  };
}
