/* 看房模式的照片：一張大的，下面點小張切換。換了房源就從第一張開始。 */
export default function ({ data, parentElement: root }) {
  const box = root.querySelector(".viewer");
  if (!box || !data || box.dataset.home === String(data.home)) return;
  box.dataset.home = data.home;
  const photos = data.photos.filter((x) => /^https:\/\//.test(x)), big = Object.assign(new Image(), { className: "big", alt: "房間照片 1", src: photos[0] || "" });
  const small = document.createElement("div");
  small.className = "small";
  photos.forEach((x, i) => {
    const button = Object.assign(document.createElement("button"), { type: "button", ariaLabel: `第 ${i + 1} 張照片` });
    button.append(Object.assign(new Image(), { src: x, alt: "" }));
    button.onclick = () => {
      big.src = x; big.alt = `房間照片 ${i + 1}`;
      small.querySelectorAll("button").forEach((b) => b.toggleAttribute("aria-current", b === button));
    };
    button.toggleAttribute("aria-current", i === 0);
    small.append(button);
  });
  box.replaceChildren(big, small);
}
