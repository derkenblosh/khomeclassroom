const PORTAL_ORIGIN = "__CLASSROOM_ORIGIN__";

function youtubeVideoId(url) {
  if (!url) return null;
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
  if (host === "m.youtube.com" || host === "youtube.com" || host === "music.youtube.com" ||
      host === "youtube-nocookie.com" || host === "www.youtube-nocookie.com") {
    if (u.pathname === "/watch") {
      const id = u.searchParams.get("v");
      return id && /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
    }
    const parts = u.pathname.split("/").filter(Boolean);
    if (parts.length >= 2 && (parts[0] === "embed" || parts[0] === "shorts" || parts[0] === "live" || parts[0] === "v")) {
      const id = parts[1];
      return /^[a-zA-Z0-9_-]{11}$/.test(id) ? id : null;
    }
  }
  return null;
}

function gateYoutubeUrl(videoId, embed) {
  const base = PORTAL_ORIGIN + "/gate/youtube?v=" + encodeURIComponent(videoId);
  return embed ? base + "&embed=1" : base;
}

const statusCache = new Map();
let scanTimer = null;

async function videoStatus(videoId) {
  if (statusCache.has(videoId)) return statusCache.get(videoId);
  try {
    const r = await fetch(PORTAL_ORIGIN + "/gate/api/v1/youtube/" + encodeURIComponent(videoId));
    if (!r.ok) throw new Error("status");
    const meta = await r.json();
    statusCache.set(videoId, meta);
    setTimeout(() => statusCache.delete(videoId), 15000);
    return meta;
  } catch (e) {
    return { allowed: false };
  }
}

function replaceFrame(frame, videoId, meta) {
  const dest = gateYoutubeUrl(videoId, !!meta.allowed);
  if (frame.src !== dest) frame.src = dest;
  frame.style.border = "0";
  frame.style.width = "100%";
  frame.style.minHeight = "360px";
}

function replaceWithGateCard(node, videoId) {
  if (node.dataset.classroomGate === "1") return;
  node.dataset.classroomGate = "1";
  const card = document.createElement("div");
  card.style.cssText = "padding:16px;text-align:center;background:#f4efe4;border:1px solid #d9d0c0;border-radius:12px;";
  card.innerHTML = "<p style='margin:0 0 12px;font-weight:600'>Classroom video</p>" +
    "<button type='button' style='padding:10px 18px;border:0;border-radius:999px;background:#1b6b73;color:#fff;font-weight:650;cursor:pointer'>Open video</button>";
  card.querySelector("button").addEventListener("click", () => {
    (window.top || window).location.href = gateYoutubeUrl(videoId, false);
  });
  const parent = node.parentNode;
  if (parent) {
    parent.replaceChild(card, node);
  }
}

async function fixYoutubeIframes(root) {
  const frames = root.querySelectorAll(
    'iframe[src*="youtube.com"], iframe[src*="youtu.be"], iframe[src*="youtube-nocookie.com"]'
  );
  for (const frame of frames) {
    const vid = youtubeVideoId(frame.src || frame.getAttribute("src") || "");
    if (!vid) continue;
    const meta = await videoStatus(vid);
    if (!meta.allowed && frame.src && /BLOCKED|chrome-error/i.test(frame.src)) {
      replaceWithGateCard(frame, vid);
      continue;
    }
    replaceFrame(frame, vid, meta);
  }
}

async function fixYoutubeLinks(root) {
  root.querySelectorAll('a[href*="youtube.com"], a[href*="youtu.be"]').forEach((a) => {
    const vid = youtubeVideoId(a.href);
    if (!vid) return;
    videoStatus(vid).then((meta) => {
      a.href = gateYoutubeUrl(vid, !!meta.allowed);
    });
    a.addEventListener("click", async (ev) => {
      const meta = await videoStatus(vid);
      ev.preventDefault();
      (window.top || window).location.href = gateYoutubeUrl(vid, !!meta.allowed);
    }, true);
  });
}

function scan(root) {
  fixYoutubeIframes(root).catch(() => {});
  fixYoutubeLinks(root);
}

function scheduleScan(root) {
  if (scanTimer) clearTimeout(scanTimer);
  scanTimer = setTimeout(() => scan(root || document), 120);
}

function boot() {
  scheduleScan(document);
  const obs = new MutationObserver(() => scheduleScan(document));
  obs.observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "href"] });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
