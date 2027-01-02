const $ = (id) => document.getElementById(id);
const form = $("form");
const SPOTIFY = /^(https?:\/\/open\.spotify\.com\/|spotify:)/;
let format = "video";

init();

async function init() {
  const [[tab], saved, { job }] = await Promise.all([
    chrome.tabs.query({ active: true, currentWindow: true }),
    chrome.storage.local.get({ format: "video", quality: "best" }),
    chrome.storage.session.get("job"),
  ]);
  if (/^https?:/.test(tab?.url)) $("url").value = tab.url;
  format = saved.format;
  form.elements.quality.value = saved.quality;
  syncForm();
  render(job);
}

chrome.storage.session.onChanged.addListener(({ job }) => {
  if (job) render(job.newValue);
});

$("url").addEventListener("input", syncForm);

form.addEventListener("change", ({ target }) => {
  if (target.name === "format") format = target.value;
  syncForm();
  chrome.storage.local.set({ format, quality: form.elements.quality.value });
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  chrome.runtime.sendMessage({
    type: "start",
    urls: [$("url").value.trim()],
    format: form.elements.format.value,
    quality: form.elements.quality.value,
  });
});

$("cancel").addEventListener("click", () => chrome.runtime.sendMessage({ type: "cancel" }));

function syncForm() {
  // Spotify only has audio. The saved choice stays as it is for the next page.
  const spotify = SPOTIFY.test($("url").value.trim());
  form.elements.format.value = spotify ? "audio" : format;
  $("formats").disabled = spotify;
  $("qualities").disabled = form.elements.format.value === "audio";
}

function render(job) {
  const running = job?.state === "running";
  $("download").disabled = running;
  $("download").textContent = running ? "Downloading" : "Download";
  $("job").hidden = !job;
  if (!job) return;

  $("job").className = job.state;
  $("title").textContent = job.title;
  $("title").title = job.title;
  $("bar").hidden = $("cancel").hidden = !running;
  $("cancel").disabled = Boolean(job.cancelling);
  if (running) {
    const waiting = job.percent == null;
    $("bar").classList.toggle("waiting", waiting);
    $("bar").firstElementChild.style.width = waiting ? "" : `${job.percent}%`;
    if (waiting) $("bar").removeAttribute("aria-valuenow");
    else $("bar").setAttribute("aria-valuenow", Math.floor(job.percent));
  }
  $("detail").textContent = detail(job);
}

function detail(job) {
  if (job.state === "done") return `Saved to ${job.folder}`;
  if (job.state === "error") return job.error;
  if (job.percent == null) return job.status;
  const parts = [`${Math.floor(job.percent)}%`];
  if (job.speed) parts.push(`${(job.speed / 1e6).toFixed(1)} MB/s`);
  if (job.eta) parts.push(`${clock(job.eta)} left`);
  return parts.join(", ");
}

function clock(seconds) {
  const s = Math.round(seconds);
  const mmss = [Math.floor(s / 60) % 60, s % 60].map((n) => String(n).padStart(2, "0")).join(":");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${mmss}` : mmss.replace(/^0/, "");
}
