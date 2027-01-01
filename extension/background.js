const HOST = "com.ytdlp.downloader";
const MENU = { video: "Download video", audio: "Download MP3" };
const HELPER_MISSING =
  "The download helper isn't installed. Run install.bat in the yt-downloader folder, then try again.";

let port = null;
let job = null;

// A job still marked as running when this worker starts has lost its helper.
const ready = chrome.storage.session.get("job").then((stored) => {
  job = stored.job ?? null;
  if (job?.state === "running") finish({ state: "error", error: "The download was interrupted." });
});

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.contextMenus.removeAll();
  for (const [id, title] of Object.entries(MENU)) {
    chrome.contextMenus.create({
      id,
      title,
      contexts: ["page", "frame", "link", "video", "audio"],
      documentUrlPatterns: ["http://*/*", "https://*/*"],
    });
  }
});

chrome.contextMenus.onClicked.addListener(onMenuClick);

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "start") start(message);
  if (message.type === "cancel") cancel();
});

async function onMenuClick(info) {
  const { quality = "best" } = await chrome.storage.local.get("quality");
  // Streaming players expose a blob: source that only the page can read, so the page URL is the fallback.
  const candidates = info.linkUrl ? [info.linkUrl] : [info.srcUrl, info.frameUrl, info.pageUrl];
  const urls = [...new Set(candidates.filter((url) => /^https?:/.test(url)))];
  start({ urls, format: info.menuItemId, quality });
}

async function start({ urls, format, quality }) {
  await ready;
  if (port) {
    notify("Already downloading", "Wait for the current download to finish, or cancel it first.");
    return;
  }
  const current = chrome.runtime.connectNative(HOST);
  port = current;
  current.onMessage.addListener(onHostMessage);
  current.onDisconnect.addListener(() => {
    const reason = chrome.runtime.lastError?.message ?? "";
    onHostGone(reason);
  });
  job = null;
  update({ state: "running", format, title: urls[0], status: "Starting", percent: null });
  current.postMessage({ urls, format, quality });
}

function cancel() {
  if (!port) return;
  update({ cancelling: true, status: "Cancelling", percent: null });
  port.postMessage({ cancel: true });
}

function onHostMessage({ type, ...data }) {
  if (job.cancelling) return;
  if (type === "progress") {
    update(data);
  } else {
    port.disconnect();
    port = null;
    finish(data);
  }
}

function onHostGone(reason) {
  port = null;
  if (job.cancelling) {
    finish(null);
  } else if (/not found|forbidden/i.test(reason)) {
    finish({ state: "error", error: HELPER_MISSING });
  } else {
    finish({ state: "error", error: `The download helper stopped unexpectedly. ${reason}`.trim() });
  }
}

function update(changes) {
  job = { ...job, ...changes };
  chrome.storage.session.set({ job });
  chrome.action.setBadgeBackgroundColor({ color: "#d9363e" });
  chrome.action.setBadgeTextColor({ color: "#ffffff" });
  chrome.action.setBadgeText({ text: job.percent == null ? "..." : `${Math.floor(job.percent)}%` });
}

async function finish(result) {
  job = result && { ...job, ...result };
  chrome.storage.session.set({ job });
  chrome.action.setBadgeText({ text: "" });
  const popups = await chrome.runtime.getContexts({ contextTypes: ["POPUP"] });
  if (!result || popups.length) return;
  if (result.state === "done") notify("Download finished", result.file);
  else notify("Download failed", result.error);
}

function notify(title, message) {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/icon128.png", title, message });
}
