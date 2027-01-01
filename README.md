# yt-downloader

A Chrome extension that downloads the video or audio on any page with [yt-dlp](https://github.com/yt-dlp/yt-dlp). Windows only.

- Click the toolbar button to download the current tab as video (MP4) or MP3, with a quality limit.
- Or right-click a page, link or video and choose "Download video" or "Download MP3".
- Progress shows in the popup and on the toolbar button. Files go to your Downloads folder.

## Install

You need Python 3.11 or newer and ffmpeg (`winget install ffmpeg`).

1. Run `install.bat`.
2. Open `chrome://extensions` and turn on Developer mode.
3. Click "Load unpacked" and pick the `extension` folder.

If you move this folder, run `install.bat` again and reload the extension from its new place.

## How it works

Chrome starts `host/host.py` when a download begins and closes it when the download ends. Nothing runs in the background and no port is open. Only this extension can start it.

The helper has its own copy of yt-dlp in `host/venv`. It updates that copy once a week, and also when a download fails, because sites regularly break old versions.

## Limits

- One download at a time.
- A playlist or channel link downloads only its first video.
- Videos that need you to be signed in don't work, because the helper doesn't get your cookies.

## Uninstall

Run `install.bat --uninstall`, then remove the extension in `chrome://extensions`.
