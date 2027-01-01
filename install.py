"""Set up (or remove) the helper that lets the Chrome extension run yt-dlp."""

import json
import shutil
import subprocess
import sys
import venv
import winreg
from pathlib import Path

HOST_NAME = "com.ytdlp.downloader"
EXTENSION_ID = "fgemcjpplefjeobhepfdicjgfpnpflnd"
REGISTRY_KEY = rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}"
ROOT = Path(__file__).resolve().parent
HOST = ROOT / "host"
VENV = HOST / "venv"
MANIFEST = HOST / f"{HOST_NAME}.json"


def install():
    if sys.version_info < (3, 11):
        sys.exit(f"Python 3.11 or newer is required. This is {sys.version.split()[0]}.")

    sys.path.insert(0, str(HOST))
    from host import PACKAGES, UPDATE_STAMP, refresh_path

    refresh_path()
    if not shutil.which("ffmpeg"):
        print("Warning: ffmpeg is missing and downloads need it. Install it with: winget install ffmpeg\n")

    print("Installing yt-dlp (about a minute)...")
    venv.create(VENV, with_pip=True)
    python = VENV / "Scripts" / "python.exe"
    subprocess.run([python, "-m", "pip", "install", "--quiet", "--upgrade", "pip", *PACKAGES], check=True)
    UPDATE_STAMP.touch()

    MANIFEST.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "Runs yt-dlp for the yt-dlp Downloader extension",
        "path": str(HOST / "host.bat"),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
    }, indent=2), encoding="utf-8")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(MANIFEST))

    print(f"""
Done. Now load the extension:
  1. Open chrome://extensions and turn on Developer mode (top right).
  2. Click "Load unpacked" and pick: {ROOT / "extension"}

If you move this folder, run install.bat again.""")


def uninstall():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY)
    except FileNotFoundError:
        pass
    MANIFEST.unlink(missing_ok=True)
    shutil.rmtree(VENV, ignore_errors=True)
    print("Helper removed. Remove the extension itself in chrome://extensions.")


if __name__ == "__main__":
    uninstall() if "--uninstall" in sys.argv else install()
