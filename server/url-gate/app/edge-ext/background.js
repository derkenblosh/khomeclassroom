const PORTAL_ORIGIN = "__CLASSROOM_ORIGIN__";
const DEVICE_NAME = "__DEVICE_NAME__";
const DEVICE_TOKEN = "__DEVICE_TOKEN__";

const browseQueue = [];
const tabVisits = new Map();

function nowSec() {
  return Date.now() / 1000;
}

function isHttpUrl(url) {
  return typeof url === "string" && (url.startsWith("http://") || url.startsWith("https://"));
}

function shouldLogUrl(url) {
  if (!isHttpUrl(url)) return false;
  try {
    const u = new URL(url);
    if (u.origin === PORTAL_ORIGIN) return false;
  } catch (e) {
    return false;
  }
  return true;
}

function queueBrowseEvent(ev) {
  browseQueue.push(ev);
}

function flushBrowseQueue() {
  if (!browseQueue.length || !DEVICE_TOKEN) return;
  const batch = browseQueue.splice(0, 200);
  fetch(PORTAL_ORIGIN + "/gate/api/v1/browse/events", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + DEVICE_TOKEN,
    },
    body: JSON.stringify({ device: DEVICE_NAME, events: batch }),
    keepalive: true,
  }).catch(() => {
    browseQueue.unshift(...batch);
  });
}

setInterval(flushBrowseQueue, 30000);

function finishTabVisit(tabId) {
  const rec = tabVisits.get(tabId);
  if (!rec) return;
  tabVisits.delete(tabId);
  const closed = nowSec();
  queueBrowseEvent({
    url: rec.url,
    tab_id: tabId,
    opened_at: rec.opened_at,
    closed_at: closed,
    duration_sec: Math.max(0, Math.round(closed - rec.opened_at)),
  });
}

function startTabVisit(tabId, url) {
  if (!shouldLogUrl(url)) return;
  const prev = tabVisits.get(tabId);
  if (prev && prev.url !== url) finishTabVisit(tabId);
  const opened = nowSec();
  tabVisits.set(tabId, { url, opened_at: opened });
  queueBrowseEvent({
    url,
    tab_id: tabId,
    opened_at: opened,
    closed_at: null,
    duration_sec: null,
  });
}

chrome.webNavigation.onCommitted.addListener((details) => {
  if (details.frameId !== 0) return;
  startTabVisit(details.tabId, details.url);
}, { url: [{ schemes: ["http", "https"] }] });

chrome.tabs.onRemoved.addListener((tabId) => {
  finishTabVisit(tabId);
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "loading" && changeInfo.url && shouldLogUrl(changeInfo.url)) {
    startTabVisit(tabId, changeInfo.url);
    return;
  }
  if (tab && tab.url && shouldLogUrl(tab.url) && !tabVisits.has(tabId)) {
    startTabVisit(tabId, tab.url);
  }
});

function youtubeVideoId(url) {
  let u;
  try {
    u = new URL(url);
  } catch (e) {
    return null;
  }
  const host = u.hostname.replace(/^www\./, "");
  if (host === "youtu.be") {
    const id = u.pathname.replace(/^\//, "").split("/")[0];
    return /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
  }
  if (host === "m.youtube.com" || host === "youtube.com" || host === "music.youtube.com") {
    if (u.pathname === "/watch") {
      const id = u.searchParams.get("v");
      return id && /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
    }
    const parts = u.pathname.split("/").filter(Boolean);
    if (parts.length >= 2 && (parts[0] === "embed" || parts[0] === "shorts" || parts[0] === "live")) {
      const id = parts[1];
      return /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
    }
  }
  return null;
}

function gateYoutubeUrl(videoId) {
  return PORTAL_ORIGIN + "/gate/youtube?v=" + encodeURIComponent(videoId);
}

chrome.webNavigation.onBeforeNavigate.addListener((details) => {
  const videoId = youtubeVideoId(details.url);
  if (!videoId) return;
  const dest = gateYoutubeUrl(videoId);
  if (details.url === dest) return;
  if (details.frameId !== 0) {
    chrome.tabs.update(details.tabId, { url: dest }).catch(() => {});
    return;
  }
  chrome.tabs.update(details.tabId, { url: dest }).catch(() => {});
}, {
  url: [
    { hostSuffix: "youtube.com" },
    { hostSuffix: "youtu.be" },
  ],
});

chrome.webNavigation.onErrorOccurred.addListener((details) => {
  const err = String(details.error || "");
  const videoId = youtubeVideoId(details.url);
  if (videoId) {
    const dest = gateYoutubeUrl(videoId);
    chrome.tabs.update(details.tabId, { url: dest }).catch(() => {});
    return;
  }
  if (details.frameId !== 0) return;
  if (!/BLOCKED_BY_ADMINISTRATOR|ERR_BLOCKED_BY_CLIENT|ERR_BLOCKED_BY_RESPONSE/i.test(err)) {
    return;
  }
  let parsed;
  try {
    parsed = new URL(details.url);
  } catch (e) {
    return;
  }
  if (parsed.origin === PORTAL_ORIGIN) return;
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return;
  const dest = PORTAL_ORIGIN + "/gate/blocked?url=" + encodeURIComponent(details.url);
  chrome.tabs.update(details.tabId, { url: dest }).catch(() => {});
});
