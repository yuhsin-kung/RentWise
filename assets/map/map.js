/* 找房地圖：每一間的租金，加上捷運站和搜尋範圍。資料全部來自 data，文字都用 textContent 放進去。 */
const TILES = "https://wmts.nlsc.gov.tw/wmts/EMAP01/default/GoogleMapsCompatible/{z}/{y}/{x}";
const CREDIT = '底圖 <a href="https://maps.nlsc.gov.tw/" target="_blank" rel="noopener">內政部國土測繪中心</a>，區界 © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
const TONES = [["", ""], ["low", "，低於預估範圍"], ["over", "，高於預估範圍"], ["unknown", "，資料不足"]];
const WIDE = 92, HIGH = 30;          // 租金標籤的大小
const NAMED = 13.25;                 // 放大到幾級才標捷運站；再小就擠到寫不下站名，只剩看不懂的方塊
const HOME = [25.045, 121.525];
const format = new Intl.NumberFormat("en-US");
const live = new WeakMap();

function icon(className, lines, label) {
  const box = document.createElement("div");
  lines.forEach(([tag, text]) => { const x = document.createElement(tag); x.textContent = text; box.append(x); });
  return { icon: L.divIcon({ className: "", iconSize: [0, 0], html: Object.assign(box, { className }) }), title: "", alt: label, label };
}

function create(root, send) {
  const map = L.map(root, { zoomSnap: .25, minZoom: 9, maxZoom: 18, zoomControl: false, attributionControl: false });
  L.control.zoom({ position: "topright", zoomInTitle: "放大", zoomOutTitle: "縮小" }).addTo(map);
  L.control.attribution({ prefix: false }).addAttribution(CREDIT).addTo(map);
  const tiles = L.tileLayer(TILES, { maxNativeZoom: 18, maxZoom: 18, opacity: .55 }).addTo(map);
  const state = { map, tiles, send, data: null, sign: "", chosen: new Set(), areas: L.layerGroup().addTo(map), marks: L.layerGroup().addTo(map) };
  map.on("moveend", () => { draw(state); remember(state); });
  map.on("click", () => choose(state, []));
  const watch = new ResizeObserver(() => map.invalidateSize());
  watch.observe(root);
  state.stop = () => { watch.disconnect(); map.remove(); };
  return state;
}

function add(state, at, made, act, z = 0) {
  const mark = L.marker(at, { icon: made.icon, keyboard: true, riseOnHover: true, zIndexOffset: z }).addTo(state.marks);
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

/* 決定每個位置寫租金還是畫點：便宜的先占位置。同一個位置、或會被標籤蓋住的，併進那個標籤寫「起」，所以寫的一定是裡面最低的。
   每個縮放級數只算一次，拖動時才不會跳來跳去。 */
function layout(state, zoom) {
  if (state.layouts.has(zoom)) return state.layouts.get(zoom);
  const { map, data } = state, at = (x) => map.project(x, zoom), taken = [], spots = new Map();
  const free = (p, w, h) => !taken.some((q) => Math.abs(q.x - p.x) < (q.w + w) / 2 + 3 && Math.abs(q.y - p.y) < (q.h + h) / 2 + 3);
  const hold = (p, w, h) => taken.push({ x: p.x, y: p.y, w, h });
  if (data.center) {
    const p = at(data.center.at);
    hold({ x: p.x, y: p.y - 40 }, 40 + data.center.name.length * 18, 80);
    data.center.rings.forEach(([, r]) => hold(at(below(data.center.at, r)), 104, 24));
  }
  const stops = zoom < NAMED ? [] : data.stations.map(([name, ...place]) => {
    const p = at(place), w = name.length * 14 + 20, q = { x: p.x + w / 2 - 8, y: p.y }, named = free(q, w, 20);
    if (named) hold(q, w, 20);
    return { at: place, name, named };
  });
  for (const x of data.points) {
    const p = at([x[1], x[2]]), key = `${Math.round(p.x / 12)},${Math.round(p.y / 12)}`;
    spots.has(key) ? spots.get(key).items.push(x) : spots.set(key, { p, at: [x[1], x[2]], items: [x] });
  }
  const all = [...spots.values()], prices = [], made = [];
  all.forEach((s) => s.items.sort((a, b) => a[3] - b[3]));
  all.sort((a, b) => a.items[0][3] - b.items[0][3]);
  for (const s of all) {
    s.price = free(s.p, WIDE, HIGH);
    if (s.price) { hold(s.p, WIDE, HIGH); prices.push(s); made.push(s); }
  }
  for (const s of all) {
    if (s.price) continue;
    const over = prices.find((q) => Math.abs(q.p.x - s.p.x) < WIDE / 2 + 5 && Math.abs(q.p.y - s.p.y) < HIGH / 2 + 7);
    over ? over.items.push(...s.items) : made.push(s);
  }
  state.layouts.set(zoom, { made, stops });
  return state.layouts.get(zoom);
}

const below = ([lat, lng], meters) => [lat - meters / 111320, lng];

function draw(state) {
  const { map, data } = state;
  if (!data || !state.ready) return;
  const edge = map.getBounds().pad(.1);
  state.marks.clearLayers();
  const { made, stops } = layout(state, map.getZoom());
  for (const { at, items, price } of made) {
    if (!edge.contains(at)) continue;
    const ids = items.map((x) => x[0]), on = ids.some((x) => state.chosen.has(x)) ? " on" : "", many = items.length > 1;
    const [tone, said] = TONES[items[0][4]], text = format.format(items[0][3]);
    add(state, at, icon(`${price ? "price" : "dot"} ${tone}${on}`, price ? [["span", many ? `${text} 起` : text]] : [], many ? `${items.length} 間，${text} 元起` : `${text} 元${said}`), () => choose(state, ids), price ? 0 : -500);
  }
  const still = (at, made, z) => L.marker(at, { icon: made.icon, interactive: false, keyboard: false, zIndexOffset: z }).addTo(state.marks);
  // 站名擠得下才寫；擠不下的只留方塊，墊在租金下面
  stops.filter((x) => edge.contains(x.at)).forEach((x) => still(x.at, icon("station", x.named ? [["span", x.name]] : [], x.name), x.named ? 500 : -600));
  if (data.center) {
    data.center.rings.forEach(([t, r]) => still(below(data.center.at, r), icon("ring", [["span", t]]), 900));
    still(data.center.at, icon("place", [["i", ""], ["b", data.center.name]]), 1000);
  }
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

/* 一打開看哪裡：有學校就對準搜尋範圍，沒有就對準選的行政區 */
function aim(state) {
  const { map, data } = state;
  if (data.center) map.fitBounds(L.latLng(data.center.at).toBounds(Math.max(...data.center.rings.map((x) => x[1])) * 2.15));
  else if (data.areas.length) map.fitBounds(L.latLngBounds(data.areas.flatMap((a) => a.rings.flat())), { padding: [12, 12] });
  else map.setView(HOME, 12);
}

export default function ({ data, parentElement, setStateValue }) {
  const root = parentElement.querySelector(".map");
  let state = live.get(root);
  if (!state) { state = create(root, (ids) => setStateValue("picked", ids)); live.set(root, state); }
  state.send = (ids) => setStateValue("picked", ids);
  const place = JSON.stringify([data.center?.name, data.center?.rings, data.areas.map((a) => a.name)]), sign = place + JSON.stringify(data.points);
  if (sign !== state.sign) {
    const moved = place !== state.place;
    Object.assign(state, { sign, data, place, chosen: new Set(), layouts: new Map() });
    state.areas.clearLayers();
    data.areas.forEach((a) => state.areas.addLayer(L.polygon(a.rings, { weight: 2, color: "#2b4f7c", opacity: .6, fill: false, interactive: false })));
    [...(data.center?.rings ?? [])].reverse().forEach(([, r]) => state.areas.addLayer(L.circle(data.center.at, { radius: r, weight: 1.5, color: "#2b4f7c", opacity: .55, fillColor: "#7fa6d1", fillOpacity: .1, interactive: false })));
    if (moved) {
      const old = recall(place);
      old ? state.map.setView([old[1], old[2]], old[3]) : aim(state);
    }
    state.ready = true;       // 第一次定位完成前，圖層還沒真正放上去
    draw(state);
    remember(state);
  }
  return () => { if (!root.isConnected) { state.stop(); live.delete(root); } };
}
