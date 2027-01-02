"""Finds the song behind a Spotify link on YouTube Music.

Spotify's own audio is encrypted. Its public song page has the details, and those are enough to pick out
the same recording on YouTube Music and to tag the finished MP3.
"""

import base64
import json
import re
import unicodedata
from dataclasses import dataclass

import requests
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TRCK
from ytmusicapi import YTMusic

LINK = re.compile(r"(?:https?://open\.spotify\.com/(?:intl-[\w-]+/)?(?:embed/)?|spotify:)(\w+)[/:](\w+)")
TIMEOUT = 15
MAX_SECONDS_APART = 5
MAX_SECONDS_APART_LOOSE = 1.5
# A title with one of these is a different recording from a title without it.
VERSION_WORDS = {
    "acoustic", "cover", "demo", "instrumental", "karaoke", "live", "nightcore", "orchestral",
    "remix", "slowed", "sped", "unplugged",
}


class SpotifyError(Exception):
    """A problem worth showing to the user as it is."""


@dataclass
class Track:
    title: str
    artists: list[str]
    album: str
    number: int
    date: str
    seconds: float
    explicit: bool
    cover: str

    @property
    def label(self):
        return f"{', '.join(self.artists)} - {self.title}"


def read_track(url):
    link = LINK.match(url)
    if not link or link[1] != "track":
        raise SpotifyError("Only single songs work with Spotify. Open the song's own page and try again.")
    try:
        page = requests.get(
            f"https://open.spotify.com/track/{link[2]}", headers={"User-Agent": "Mozilla/5.0"}, timeout=TIMEOUT
        )
    except requests.RequestException:
        raise SpotifyError("Couldn't reach Spotify. Check your connection and try again.")
    if page.status_code == 404:
        raise SpotifyError("Spotify has no song at that link.")
    try:
        page.raise_for_status()
        state = re.search(r'<script id="initialState"[^>]*>([^<]+)<', page.text)[1]
        return parse_track(json.loads(base64.b64decode(state))["entities"]["items"][f"spotify:track:{link[2]}"])
    except (requests.HTTPError, LookupError, TypeError, ValueError) as problem:
        raise SpotifyError(f"Couldn't read Spotify's page for that song ({type(problem).__name__}).")


def parse_track(data):
    album = data["albumOfTrack"]
    date = album["date"]
    return Track(
        title=data["name"],
        artists=[a["profile"]["name"] for a in data["firstArtist"]["items"] + data["otherArtists"]["items"]],
        album=album["name"],
        number=data["trackNumber"],
        date="-".join(f"{date[part]:02}" for part in ("year", "month", "day") if date.get(part)),
        seconds=data["duration"]["totalMilliseconds"] / 1000,
        explicit="EXPLICIT" in (data["contentRatingV2"] or {}).get("labels", []),  # null for a clean song
        cover=max(album["coverArt"]["sources"], key=lambda image: image["width"])["url"],
    )


def find_on_youtube(track):
    """Return the YouTube Music link for the same recording.

    Covers and karaoke copies share the title and length, so a near miss is an error, not a download.
    """
    query = f"{' '.join(track.artists)} {track.title}"
    # The same search doesn't always return the same songs. Adding the album finds most of what the first one missed.
    for attempt in (query, f"{query} {track.album}"):
        try:
            songs = YTMusic().search(attempt, filter="songs")
        except Exception as problem:
            raise SpotifyError(f"YouTube Music search failed ({type(problem).__name__}). Try again in a minute.")
        matches = [song for song in songs if is_same_recording(track, song)]
        if matches:
            best = min(matches, key=lambda song: distance(track, song))
            return f"https://music.youtube.com/watch?v={best['videoId']}"
    raise SpotifyError(f"Couldn't find the same recording of {track.label} on YouTube Music.")


def is_same_recording(track, song):
    if not song.get("videoId") or not song.get("duration_seconds"):
        return False
    if not is_same_artist(track, song) or versions(song["title"]) != versions(track.title):
        return False
    apart = abs(song["duration_seconds"] - track.seconds)
    ours, theirs = (normalize(base_title(title)).split() for title in (track.title, song["title"]))
    if ours == theirs:
        return apart <= MAX_SECONDS_APART
    # Classical titles often gain or lose the composer: "Debussy: Clair de lune".
    return apart <= MAX_SECONDS_APART_LOOSE and (set(ours) <= set(theirs) or set(theirs) <= set(ours))


def distance(track, song):
    """Sort key for recordings that all qualify: the lowest is the closest."""
    ours, theirs = (set(normalize(title).split()) for title in (track.title, song["title"]))
    album = (song.get("album") or {}).get("name") or ""
    return (
        -shared_artists(track, song),
        len(ours ^ theirs),
        song["isExplicit"] != track.explicit,
        normalize(album) != normalize(track.album),
        abs(song["duration_seconds"] - track.seconds),
    )


def is_same_artist(track, song):
    """Whether the credits agree. One shared name among several can be just the composer, so that isn't enough."""
    ours = [normalize(artist) for artist in track.artists]
    shared = shared_artists(track, song)
    nobody_new = all(normalize(artist["name"]) in ours for artist in song["artists"])
    return shared >= min(2, len(ours)) or (shared > 0 and nobody_new)


def shared_artists(track, song):
    theirs = normalize(" ".join(artist["name"] for artist in song["artists"]))
    return sum(f" {normalize(artist)} " in f" {theirs} " for artist in track.artists)


def normalize(text):
    """Lowercase words without accents or punctuation. A title of only symbols stays as it is."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.findall(r"\w+", text)) or text.strip()


def base_title(title):
    """Drop "(feat. X)", "[Live]" and " - 2011 Remaster"."""
    return re.sub(r"(?<=.)\s*[(\[].*?[)\]]|(?<=.)\s+[-–]\s.*", "", title)


def versions(title):
    return VERSION_WORDS & set(normalize(title).split())


def tag(path, track):
    tags = ID3()
    tags.add(TIT2(text=track.title))
    tags.add(TPE1(text=track.artists))
    tags.add(TALB(text=track.album))
    tags.add(TRCK(text=str(track.number)))
    tags.add(TDRC(text=track.date))
    try:
        cover = requests.get(track.cover, timeout=TIMEOUT)
        cover.raise_for_status()
        tags.add(APIC(mime=cover.headers["Content-Type"], type=3, data=cover.content))
    except requests.RequestException:
        pass  # A song without its cover is still worth keeping.
    # Windows Explorer only reads ID3 up to version 2.3.
    tags.update_to_v23()
    tags.save(path, v2_version=3)
