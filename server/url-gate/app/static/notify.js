function classroomUrlBase() {
  return location.origin;
}

function classroomCountdownHtml() {
  return (
    '<div class="countdown-ring">' +
      '<svg viewBox="0 0 120 120" aria-hidden="true">' +
        '<circle class="track" cx="60" cy="60" r="52"></circle>' +
        '<circle class="progress" cx="60" cy="60" r="52"></circle>' +
      "</svg>" +
      '<div class="countdown-copy"><strong class="ft-clock">0:00</strong><span>Freetime</span></div>' +
    "</div>"
  );
}

function classroomFmtRemain(sec) {
  sec = Math.max(0, Math.floor(sec));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return m + ":" + String(s).padStart(2, "0");
}

function classroomRenderCountdown(root, ft) {
  if (!root) return;
  const active = !!(ft && ft.active && ft.remaining > 0);
  root.hidden = !active;
  if (!active) return;
  if (!root.querySelector(".countdown-ring")) root.innerHTML = classroomCountdownHtml();
  const total = Math.max(1, Number(ft.duration) || Number(ft.remaining) || 1);
  const remain = Math.max(0, Number(ft.remaining) || 0);
  const circ = 2 * Math.PI * 52;
  const prog = root.querySelector("circle.progress");
  if (prog) {
    prog.style.strokeDasharray = String(circ);
    prog.style.strokeDashoffset = String(circ * (1 - remain / total));
  }
  const clock = root.querySelector(".ft-clock");
  if (clock) clock.textContent = classroomFmtRemain(remain);
}

function classroomUrlB64ToUint8(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

async function classroomRegisterSw() {
  if (!("serviceWorker" in navigator)) return null;
  return navigator.serviceWorker.register("/gate/sw.js", { scope: "/gate/" });
}

async function classroomEnsurePush(audience, headersFn) {
  const status = document.getElementById("pushStatus");
  const set = (t) => { if (status) status.textContent = t; };
  if (!("Notification" in window) || !("PushManager" in window) || !("serviceWorker" in navigator)) {
    set("This browser cannot show push notifications.");
    return false;
  }
  try {
    await classroomRegisterSw();
    const perm = await Notification.requestPermission();
    if (perm !== "granted") {
      set("Notifications are blocked in this browser.");
      return false;
    }
    const vapid = await fetch("/gate/api/v1/push/vapid").then((r) => r.json());
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) {
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: classroomUrlB64ToUint8(vapid.key),
      });
    }
    const raw = sub.toJSON();
    const headers = { "Content-Type": "application/json" };
    if (headersFn) Object.assign(headers, headersFn());
    await fetch("/gate/api/v1/push/subscribe", {
      method: "POST",
      credentials: "same-origin",
      headers,
      body: JSON.stringify({
        audience,
        endpoint: raw.endpoint,
        keys: raw.keys,
      }),
    });
    set("Notifications on.");
    return true;
  } catch (e) {
    set("Could not enable notifications.");
    return false;
  }
}
