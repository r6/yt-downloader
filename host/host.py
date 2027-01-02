"""Native messaging helper. Chrome starts one per download and talks JSON over stdin/stdout.

The first message is the job. Any later message, or a closed pipe, means cancel.
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from importlib.metadata import version
from pathlib import Path

VENV = Path(__file__).resolve().parent / "venv"
SCRIPTS = VENV / "Scripts"
UPDATE_STAMP = VENV / "last-update"
PACKAGES = ["yt-dlp[default,deno,curl-cffi]", "ytmusicapi", "mutagen", "requests"]
DAY = 24 * 60 * 60
PATH_KEYS = [
    (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    (winreg.HKEY_CURRENT_USER, "Environment"),
]
SPOTIFY = re.compile(r"https?://open\.spotify\.com/|spotify:")
DOWNLOADS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
DOWNLOADS_ID = "{374DE290-123F-4565-9164-39C4925E467B}"

PROGRESS = "%(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate,speed,eta})j"
INFO = "%(.{title,requested_formats})j"

cancelled = threading.Event()
running = None


def receive():
    header = sys.stdin.buffer.read(4)
    if len(header) < 4:
        return None
    return json.loads(sys.stdin.buffer.read(struct.unpack("=I", header)[0]))


def send(type, **data):
    body = json.dumps({"type": type, **data}).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(body)) + body)
    sys.stdout.buffer.flush()


def read_registry(root, key, name):
    try:
        with winreg.OpenKey(root, key) as handle:
            return os.path.expandvars(winreg.QueryValueEx(handle, name)[0])
    except FileNotFoundError:
        return None


def refresh_path():
    """Add what is on the PATH now to the one we inherited.

    Chrome hands down the PATH from when it started, which lacks anything installed since, such as ffmpeg.
    """
    current = [read_registry(root, key, "Path") for root, key in PATH_KEYS]
    os.environ["PATH"] = os.pathsep.join([os.environ["PATH"], *filter(None, current)])


def status(text):
    send("progress", status=text, percent=None)


def mark_updated():
    UPDATE_STAMP.write_text("\n".join(PACKAGES), encoding="utf-8")


def is_up_to_date(max_age):
    """The stamp lists the packages it covers, so a helper that starts to need a new one installs it."""
    return (
        UPDATE_STAMP.exists()
        and UPDATE_STAMP.read_text(encoding="utf-8").splitlines() == PACKAGES
        and time.time() - UPDATE_STAMP.stat().st_mtime < max_age
    )


def update_ytdlp(max_age):
    """Update yt-dlp unless that happened within max_age seconds. Returns whether the version changed.

    Sites break old versions within weeks, so a stale yt-dlp is the most likely reason for a failure.
    """
    if is_up_to_date(max_age):
        return False
    status("Updating yt-dlp")
    before = version("yt-dlp")
    pip = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", *PACKAGES],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if pip.returncode == 0:
        mark_updated()
    return version("yt-dlp") != before


def format_args(format, quality):
    if format == "audio":
        return ["-f", "ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    res = "res" if quality == "best" else f"res:{int(quality)}"
    # Resolution first, then the codecs that play everywhere.
    return ["-S", f"{res},fps,vcodec:h264,acodec:aac", "--merge-output-format", "mp4", "--remux-video", "mp4"]


def title_args(title):
    """Make yt-dlp use this title, and name the file after it."""
    if not title:
        return []
    return ["--replace-in-metadata", "title", r"(?s)\A.*\Z", title.replace("\\", r"\\")]


def run_ytdlp(url, format, quality, folder, title=None):
    """Download url into folder. Returns (path, None) or (None, error)."""
    global running
    command = [
        str(SCRIPTS / "yt-dlp.exe"),
        "--ignore-config", "--no-playlist", "--playlist-items", "1", "--no-mtime",
        "--paths", folder, "--output", "%(title).150B.%(ext)s",
        "--progress", "--newline", "--progress-delta", "0.3",
        "--progress-template", f"download:@progress {PROGRESS}",
        "--progress-template", "postprocess:@processing",
        "--print", f"before_dl:@info {INFO}",
        "--print", "after_move:@file %(filepath)s",
        *title_args(title),
        *format_args(format, quality),
        "--", url,
    ]
    env = {
        **os.environ,
        "PATH": f"{SCRIPTS}{os.pathsep}{os.environ['PATH']}",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
    }
    running = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if cancelled.is_set():
        kill_running()

    path = error = None
    weights, part = [1], 0
    for line in running.stdout:
        tag, _, rest = line.strip().partition(" ")
        if tag == "@info":
            info = json.loads(rest)
            # Video and audio arrive as separate files; weigh them by size so the bar only moves forward.
            sizes = [f.get("filesize") or f.get("filesize_approx") or 0 for f in info.get("requested_formats") or []]
            weights = sizes if sizes and all(sizes) else [1] * (len(sizes) or 1)
            send("progress", title=info["title"], status="Starting download", percent=None)
        elif tag == "@progress":
            progress = json.loads(rest)
            if progress["status"] == "finished":
                part += 1
            elif part < len(weights):
                total = progress.get("total_bytes") or progress.get("total_bytes_estimate")
                fraction = min(progress["downloaded_bytes"] / total, 1) if total else None
                percent = None if fraction is None else (
                    100 * (sum(weights[:part]) + weights[part] * fraction) / sum(weights)
                )
                send("progress", status="Downloading", percent=percent,
                     speed=progress.get("speed"), eta=progress.get("eta"))
        elif tag == "@processing" and part:
            status("Converting to MP3" if format == "audio" else "Finishing up")
        elif tag == "@file":
            path = rest
        elif tag == "ERROR:":
            error = clean_error(rest)
    running.wait()
    if path:
        return path, None
    return None, error or "yt-dlp found nothing to download at that link."


def run_spotify(url, folder):
    """Download the song behind a Spotify link as a tagged MP3. Returns (path, None) or (None, error)."""
    # Imported here because install.py imports this file before the packages exist.
    import spotify

    try:
        status("Reading the Spotify link")
        track = spotify.read_track(url)
        send("progress", title=track.label, status="Finding it on YouTube Music", percent=None)
        source = spotify.find_on_youtube(track)
    except spotify.SpotifyError as problem:
        return None, str(problem)
    if cancelled.is_set():
        return None, None
    path, error = run_ytdlp(source, "audio", "best", folder, title=track.label)
    if path:
        status("Adding the song details")
        spotify.tag(path, track)
    return path, error


def clean_error(text):
    text = re.sub(r"\x1b\[[\d;]*m", "", text)
    text = re.sub(r"^\[[^\]]+\] (\S+: )?", "", text)
    return text.split("; please report this issue")[0]


def kill_running():
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(running.pid)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def downloads_folder():
    return Path(read_registry(winreg.HKEY_CURRENT_USER, DOWNLOADS_KEY, DOWNLOADS_ID) or Path.home() / "Downloads")


def move_to_downloads(path):
    """Move a file to Downloads without overwriting anything, numbering it the way Chrome does."""
    source = Path(path)
    target = downloads_folder() / source.name
    count = 1
    while target.exists():
        target = target.with_name(f"{source.stem} ({count}){source.suffix}")
        count += 1
    return Path(shutil.move(source, target))


def try_urls(job, folder):
    for url in job["urls"]:
        if SPOTIFY.match(url):
            path, error = run_spotify(url, folder)
        else:
            path, error = run_ytdlp(url, job["format"], job["quality"], folder)
        if path or cancelled.is_set():
            break
    return path, error


def download(job, folder):
    try:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg is missing. Install it with: winget install ffmpeg")
        update_ytdlp(max_age=7 * DAY)
        path, error = try_urls(job, folder)
        if error and not cancelled.is_set() and update_ytdlp(max_age=DAY / 2):
            path, error = try_urls(job, folder)
        if cancelled.is_set():
            return
        if error:
            raise RuntimeError(error)
        saved = move_to_downloads(path)
        send("result", state="done", file=saved.name, folder=str(saved.parent))
    except Exception as problem:
        if not cancelled.is_set():
            send("result", state="error", error=str(problem))


def main():
    job = receive()
    if not job:
        return
    refresh_path()
    # Everything happens in a scratch folder so a cancelled or failed download leaves nothing behind.
    with tempfile.TemporaryDirectory(prefix="ytdlp-", ignore_cleanup_errors=True) as folder:
        worker = threading.Thread(target=download, args=(job, folder))
        worker.start()
        receive()
        cancelled.set()
        if running and running.poll() is None:
            kill_running()
        worker.join()


if __name__ == "__main__":
    main()
