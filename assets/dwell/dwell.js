/* 看這一間看了幾秒。切到別的分頁，或一分鐘沒有動作，就不算在看。第 3 秒先交一次，之後每 5 秒更新。 */
const IDLE = 60000, FIRST = 3, EVERY = 5;
let visit = null, seconds = 0, timer = 0, active = 0, send = () => {};
["pointermove", "pointerdown", "keydown", "wheel", "touchstart"].forEach((x) => addEventListener(x, () => { active = Date.now(); }, { capture: true, passive: true }));

function tick() {
  if (document.hidden || Date.now() - active > IDLE) return;
  seconds += 1;
  if (seconds === FIRST || (seconds > FIRST && seconds % EVERY === 0)) send(seconds);
}

export default function ({ data, setTriggerValue }) {
  if (!data) return;
  send = (n) => setTriggerValue("seconds", n);
  if (visit !== data.visit) { visit = data.visit; seconds = 0; active = Date.now(); }
  clearInterval(timer);
  timer = setInterval(tick, 1000);
  return () => { clearInterval(timer); };
}
