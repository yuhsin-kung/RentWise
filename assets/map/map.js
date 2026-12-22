/* 租金地圖。遠看是各區行情，放大到街道後變成每間的租金。資料全部來自 data，文字都用 textContent 放進去。 */
const TILES = "https://wmts.nlsc.gov.tw/wmts/EMAP01/default/GoogleMapsCompatible/{z}/{y}/{x}";
const CREDIT = '底圖 <a href="https://maps.nlsc.gov.tw/" target="_blank" rel="noopener">內政部國土測繪中心</a>，區界 © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
const STREET = 14;           // 從這一級開始顯示單間
const LIST = 12;             // 一群不超過這個數目，點了直接列出來
const HOME = [25.045, 121.525];
const format = new Intl.NumberFormat("en-US");
const live = new WeakMap();

function icon(className, lines, label) {
  const box = document.createElement("div");
  lines.forEach(([tag, text]) => { const x = document.createElement(tag); x.textContent = text; box.append(x); });
  return { icon: L.divIcon({ className: "", iconSize: [0, 0], html: Object.assign(box, { className }) }), title: "", alt: label, label };
}

function create(root, send) {
  const map = L.map(root, { minZoom: 9, maxZoom: 18, zoomControl: false, attributionControl: false });
  L.control.zoom({ position: "topright", zoomInTitle: "放大", zoomOutTitle: "縮小" }).addTo(map);
  L.control.attribution({ prefix: false }).addAttribution(CREDIT).addTo(map);
  const tiles = L.tileLayer(TILES, { maxNativeZoom: 18, maxZoom: 18, opacity: .75 }).addTo(map);
  const state = { map, tiles, send, data: null, sign: "", chosen: new Set(), areas: L.layerGroup().addTo(map), marks: L.layerGroup().addTo(map) };
  map.on("moveend", () => { draw(state); remember(state); });
  map.on("click", () => choose(state, []));
  const watch = new ResizeObserver(() => map.invalidateSize());
  watch.observe(root);
  state.stop = () => { watch.disconnect(); map.remove(); };
  return state;
}

function add(state, at, made, act) {
  const mark = L.marker(at, { icon: made.icon, keyboard: true, riseOnHover: true }).addTo(state.marks);
  const node = mark.getElement();
  node.setAttribute("role", "button");
  node.setAttribute("aria-label", made.label);
  mark.on("click", act);
  mark.on("keypress", (e) => { if (e.originalEvent.key === "Enter") act(); });
}

function choose(state, ids) {
  if (!ids.length && !state.chosen.size) return;
  state.chosen = new Set(ids);
  state.send(ids);
  draw(state);
  if (ids.length) reveal();
}

/* 窄畫面的清單在地圖下面，點了之後帶過去，不然看起來像沒反應。 */
function reveal() {
  if (!matchMedia("(max-width: 1000px)").matches) return;
  const before = document.querySelector(".picks")?.innerHTML, start = Date.now();
  const timer = setInterval(() => {
    const list = document.querySelector(".picks");
    if (list && list.innerHTML !== before) list.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    else if (Date.now() - start < 5000) return;
    clearInterval(timer);
  }, 150);
}

function draw(state) {
  const { map, data } = state;
  if (!data || !state.ready) return;
  const street = map.getZoom() >= STREET;
  state.marks.clearLayers();
  state.tiles.setOpacity(street ? .75 : .3);
  state.areas.eachLayer((x) => x.setStyle({ fillOpacity: street || x.step === null ? 0 : .8, weight: street ? 1.5 : 1, color: street ? "#8a97a5" : "#ffffff" }));
  map.getContainer().classList.toggle("street", street);
  street ? drawStreet(state) : drawAreas(state);
}

/* 區的標籤。會互相蓋住時，房源多的先顯示，其他的放大後再出現。 */
function drawAreas(state) {
  const { map, data } = state, taken = [];
  [...data.areas].filter((a) => a.at && a.count).sort((a, b) => (b.median !== null) - (a.median !== null) || b.count - a.count).forEach((a) => {
    const p = map.latLngToContainerPoint(a.at), wide = 38, high = 21;
    if (taken.some((q) => Math.abs(q.x - p.x) < wide * 2 && Math.abs(q.y - p.y) < high * 2)) return;
    taken.push(p);
    const price = a.median === null ? "樣本較少" : format.format(a.median);
    add(state, a.at, icon("area", [["b", price], ["span", a.name]], `${a.name}，中位數 ${price}，${a.count} 間。放大`), () => focus(state, [a]));
  });
}

/* 把擠在一起的房源併成一群。每個縮放級數只算一次，拖動時才不會跳來跳去。 */
function groups(state, zoom) {
  if (state.groups.has(zoom)) return state.groups.get(zoom);
  const cells = new Map(), out = [];
  for (const x of state.data.points) {
    const p = state.map.project([x[1], x[2]], zoom), key = `${Math.floor(p.x / 60)},${Math.floor(p.y / 44)}`;
    if (!cells.has(key)) cells.set(key, { x: 0, y: 0, items: [] });
    const c = cells.get(key), n = c.items.push(x);
    c.x += (p.x - c.x) / n; c.y += (p.y - c.y) / n;
  }
  // 大群先占位置，太近的小群併進去
  for (const c of [...cells.values()].sort((a, b) => b.items.length - a.items.length)) {
    const near = out.find((o) => Math.abs(o.x - c.x) < 68 && Math.abs(o.y - c.y) < 50);
    if (near) near.items.push(...c.items); else out.push(c);
  }
  const made = out.map((c) => ({ at: state.map.unproject([c.x, c.y], zoom), items: c.items }));
  state.groups.set(zoom, made);
  return made;
}

function drawStreet(state) {
  const { map } = state, zoom = map.getZoom(), edge = map.getBounds().pad(.1);
  for (const { at, items: group } of groups(state, zoom)) {
    if (!edge.contains(at)) continue;
    const ids = group.map((x) => x[0]), on = ids.some((x) => state.chosen.has(x)) ? " on" : "";
    if (group.length === 1) {
      const [, , , rent, tone] = group[0], text = format.format(rent);
      add(state, at, icon(`price ${["", "low", "over"][tone]}${on}`, [["b", text]], `${text} 元${["", "，低於行情", "，高於行情"][tone]}`), () => choose(state, ids));
    } else {
      const size = group.length > 50 ? " big" : group.length > LIST ? " mid" : "";
      add(state, at, icon(`group${size}${on}`, [["b", `${group.length} 間`]], `附近有 ${group.length} 間房源`), () => {
        if (group.length <= LIST || zoom >= 18) choose(state, ids.slice(0, LIST));
        else map.setView(at, Math.min(18, zoom + 2));
      });
    }
  }
}

function focus(state, areas) {
  const box = L.latLngBounds(areas.flatMap((a) => a.rings.flat()));
  if (areas.length === 1 && areas[0].at) state.map.setView(areas[0].at, Math.max(STREET, state.map.getBoundsZoom(box)));
  else state.map.fitBounds(box, { padding: [20, 20] });
}

/* 從房源頁回來時，停在離開前的位置。條件換了就重新對準。 */
const SPOT = "rentwise-map";
function remember(state) {
  if (!state.ready) return;
  const c = state.map.getCenter();
  try { sessionStorage.setItem(SPOT, JSON.stringify([state.place, c.lat, c.lng, state.map.getZoom()])); } catch {}
}
function recall(place) {
  try { const x = JSON.parse(sessionStorage.getItem(SPOT)); return x && x[0] === place ? x : null; } catch { return null; }
}

export default function ({ data, parentElement, setStateValue }) {
  const root = parentElement.querySelector(".map");
  let state = live.get(root);
  if (!state) { state = create(root, (ids) => setStateValue("picked", ids)); live.set(root, state); }
  state.send = (ids) => setStateValue("picked", ids);
  const sign = JSON.stringify([data.focus, data.points.length, data.points.slice(0, 40), data.areas.map((a) => [a.median, a.count])]);
  if (sign !== state.sign) {
    const place = JSON.stringify(data.focus), moved = place !== state.place;
    Object.assign(state, { sign, data, place, chosen: new Set(), groups: new Map() });
    state.areas.clearLayers();
    data.areas.forEach((a) => {
      const shape = L.polygon(a.rings, { className: `step step${a.step}`, weight: 1, color: "#ffffff", interactive: false });
      shape.step = a.step;
      state.areas.addLayer(shape);
    });
    if (moved) {
      const old = recall(place), areas = data.areas.filter((a) => data.focus.includes(a.name));
      if (old) state.map.setView([old[1], old[2]], old[3]);
      else if (areas.length) focus(state, areas);
      else state.map.setView(HOME, root.clientWidth < 600 ? 11 : 12);
    }
    state.ready = true;       // 第一次定位完成前，圖層還沒真正放上去
    draw(state);
  }
  return () => { if (!root.isConnected) { state.stop(); live.delete(root); } };
}
