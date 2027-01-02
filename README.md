# yt-downloader

A Chrome extension that downloads the video or audio on any page with [yt-dlp](https://github.com/yt-dlp/yt-dlp), and songs from Spotify links. Windows only.

- Click the toolbar button to download the current tab as video (MP4) or MP3, with a quality limit.
- Or right-click a page, link or video and choose "Download video" or "Download MP3".
- On a Spotify song page you get an MP3 with its title, artist, album and cover.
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

### Spotify

Spotify's own audio is encrypted, so the file never comes from Spotify. `host/spotify.py` reads the song's details from its public page, finds the same recording on YouTube Music and downloads that. Artist, title and length all have to match. If nothing does, you get an error instead of a cover or a live version.

## Limits

- One download at a time.
- A playlist or channel link downloads only its first video.
- Spotify works for single songs, not albums, playlists or podcasts. A song that isn't on YouTube Music can't be downloaded.
- Videos that need you to be signed in don't work, because the helper doesn't get your cookies.

## Uninstall

Run `install.bat --uninstall`, then remove the extension in `chrome://extensions`.
