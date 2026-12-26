/* 詳細頁的位置圖：這間、最近的捷運站、選的學校。資料全部來自 data，文字都用 textContent 放進去。 */
const TILES = "https://wmts.nlsc.gov.tw/wmts/EMAP01/default/GoogleMapsCompatible/{z}/{y}/{x}";
const CREDIT = '底圖 <a href="https://maps.nlsc.gov.tw/" target="_blank" rel="noopener">內政部國土測繪中心</a>';
const live = new WeakMap();

function mark(map, { at, name, note, kind }) {
  const box = Object.assign(document.createElement("div"), { className: kind });
  [name, note].filter(Boolean).forEach((text) => box.append(Object.assign(document.createElement("span"), { textContent: text })));
  L.marker(at, { icon: L.divIcon({ className: "", iconSize: [0, 0], html: box }), interactive: false, keyboard: false, zIndexOffset: kind === "this" ? 1000 : 0 }).addTo(map);
}

export default function ({ data, parentElement }) {
  const root = parentElement.querySelector(".homemap"), sign = JSON.stringify(data.marks);
  let state = live.get(root);
  if (state?.sign !== sign) {
    state?.stop();
    const map = L.map(root, { zoomSnap: .5, minZoom: 9, maxZoom: 18, zoomControl: false, attributionControl: false, scrollWheelZoom: false, dragging: !matchMedia("(pointer: coarse)").matches });
    L.control.zoom({ position: "topright", zoomInTitle: "放大", zoomOutTitle: "縮小" }).addTo(map);
    L.control.attribution({ prefix: false }).addAttribution(CREDIT).addTo(map);
    L.tileLayer(TILES, { maxNativeZoom: 18, maxZoom: 18, opacity: .62 }).addTo(map);
    const aim = () => map.fitBounds(L.latLngBounds(data.marks.map((x) => x.at)), { padding: root.clientWidth < 500 ? [66, 56] : [120, 56], maxZoom: 16.5, animate: false });
    aim();
    data.marks.forEach((x) => mark(map, x));
    let width = root.clientWidth;
    const watch = new ResizeObserver(() => { map.invalidateSize({ animate: false }); if (root.clientWidth !== width) { width = root.clientWidth; aim(); } });
    watch.observe(root);
    state = { sign, stop: () => { watch.disconnect(); map.remove(); } };
    live.set(root, state);
  }
  return () => { if (!root.isConnected) { state.stop(); live.delete(root); } };
}
