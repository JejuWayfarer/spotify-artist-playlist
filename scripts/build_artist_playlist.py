#!/usr/bin/env python3
"""Build a complete, deduplicated, latest-first Spotify playlist for an artist."""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import random
import re
import sys
import threading
import time
import unicodedata
import urllib.parse
from typing import Any

SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
DEFAULT_CREDS_DIR = Path.home() / ".spotify-mcp"

_INST_RE = re.compile(
    r"(?:^|[\s\(\[\-\/–—·,:])(?:inst\.?|instrumental|반주)(?:$|[\s\)\]\-\/–—·,:])",
    re.IGNORECASE,
)
_APOSTROPHE_TRANS = str.maketrans(
    {
        "\u2032": "'",  # prime ′
        "\u2018": "'",  # left single quote
        "\u2019": "'",  # right single quote
        "\uff07": "'",  # fullwidth apostrophe
        "\u201c": '"',  # left double quote
        "\u201d": '"',  # right double quote
    }
)
_NON_KEY_CHARS_RE = re.compile(r"[^\w\s']+", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")


class SpotifyAPIError(RuntimeError):
    """Raised when a Spotify Web API request fails."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"Spotify API error ({status}): {message}")
        self.status = status


def is_instrumental(title: str) -> bool:
    """Return True if the track title indicates an instrumental/MR version."""
    if not title:
        return False
    return bool(_INST_RE.search(title))


def normalize_dedup_key(title: str) -> str:
    """Normalize a track title for deduplication while preserving version tags."""
    if not title:
        return ""
    text = unicodedata.normalize("NFKC", title).translate(_APOSTROPHE_TRANS).lower()
    text = text.replace("_", " ")
    text = _NON_KEY_CHARS_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def normalize_release_date(date_str: str | None) -> str:
    """Normalize Spotify release_date ('YYYY', 'YYYY-MM', 'YYYY-MM-DD') to YYYY-MM-DD."""
    if not date_str:
        return "0000-00-00"
    parts = [p.strip() for p in date_str.strip().split("-") if p.strip()]
    if len(parts) == 1 and len(parts[0]) == 4:
        return f"{parts[0]}-00-00"
    if len(parts) == 2:
        return f"{parts[0]}-{parts[1].zfill(2)}-00"
    if len(parts) >= 3:
        return f"{parts[0]}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
    return "0000-00-00"


def filter_dedup_sort_tracks(
    tracks: list[dict[str, Any]],
    target_artist_id: str,
) -> list[dict[str, Any]]:
    """Filter to target artist, exclude instrumentals, deduplicate, and sort latest-first."""
    filtered = [
        t
        for t in tracks
        if any(a.get("id") == target_artist_id for a in t.get("artists", []))
        and not is_instrumental(t.get("name", ""))
    ]

    # Stable two-pass sort: disc/track ascending first, then release_date descending.
    filtered.sort(
        key=lambda t: (t.get("disc_number") or 1, t.get("track_number") or 1)
    )
    filtered.sort(
        key=lambda t: normalize_release_date(t.get("release_date")),
        reverse=True,
    )

    seen_isrcs: set[str] = set()
    seen_keys: set[str] = set()
    deduped: list[dict[str, Any]] = []

    for track in filtered:
        isrc = (track.get("external_ids") or {}).get("isrc") or track.get("isrc") or ""
        key = normalize_dedup_key(track.get("name", ""))

        if (isrc and isrc in seen_isrcs) or (key and key in seen_keys):
            continue

        deduped.append(track)
        if isrc:
            seen_isrcs.add(isrc)
        if key:
            seen_keys.add(key)

    return deduped


class _ConnectionPool:
    """Thread-local HTTPS Keep-Alive connection pool with single reconnect retry."""

    _RETRIABLE_ERRORS = (
        http.client.RemoteDisconnected,
        ConnectionResetError,
        BrokenPipeError,
        http.client.HTTPException,
        OSError,
    )

    _IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout
        self._local = threading.local()
        self._lock = threading.Lock()
        self._all_conns: set[http.client.HTTPSConnection] = set()
        self._generation = 0

    def _get_thread_conns(
        self,
    ) -> dict[tuple[str, int | None], http.client.HTTPSConnection]:
        with self._lock:
            gen = self._generation
        conns = getattr(self._local, "conns", None)
        local_gen = getattr(self._local, "generation", -1)
        if conns is None or local_gen != gen:
            conns = {}
            self._local.conns = conns
            self._local.generation = gen
        return conns

    def _open(self, host: str, port: int | None) -> http.client.HTTPSConnection:
        conn = http.client.HTTPSConnection(host, port=port, timeout=self.timeout)
        with self._lock:
            self._all_conns.add(conn)
        return conn

    def _discard(self, key: tuple[str, int | None]) -> None:
        conns = self._get_thread_conns()
        conn = conns.pop(key, None)
        if conn is not None:
            with self._lock:
                self._all_conns.discard(conn)
            try:
                conn.close()
            except Exception:
                pass

    def close_all(self) -> None:
        """Close all tracked HTTPS connections across threads."""
        with self._lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
            self._generation += 1
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        local_conns = getattr(self._local, "conns", None)
        if local_conns is not None:
            local_conns.clear()

    def request(
        self,
        method: str,
        url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str, dict[str, str], bytes]:
        """Execute an HTTP request reusing the thread-local Keep-Alive connection."""
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        key = (host, port)
        req_headers = dict(headers or {})
        req_headers.setdefault("Connection", "keep-alive")
        can_retry = method.upper() in self._IDEMPOTENT_METHODS
        max_attempts = 2 if can_retry else 1

        for attempt in range(max_attempts):
            conns = self._get_thread_conns()
            conn = conns.get(key)
            if conn is None:
                conn = self._open(host, port)
                conns[key] = conn
            try:
                conn.request(method, path, body=body, headers=req_headers)
                resp = conn.getresponse()
                raw = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                status = int(resp.status)
                reason = resp.reason or ""
                will_close = getattr(resp, "will_close", False) or (
                    resp_headers.get("connection", "").lower() == "close"
                )
                if will_close:
                    self._discard(key)
                return status, reason, resp_headers, raw
            except self._RETRIABLE_ERRORS:
                self._discard(key)
                if attempt == max_attempts - 1:
                    raise
        raise RuntimeError("Unreachable")


class _RateLimitGate:
    """Thread-safe global cooldown gate for Spotify 429 Retry-After backoff."""

    def __init__(self, jitter_range: tuple[float, float] = (0.05, 0.25)) -> None:
        self._lock = threading.Lock()
        self._cooldown_until: float = 0.0
        self._jitter_range = jitter_range

    def wait_if_needed(self) -> None:
        """Sleep until any active global rate-limit cooldown has elapsed."""
        seen_target = 0.0
        while True:
            with self._lock:
                target = self._cooldown_until
            if target <= seen_target:
                return
            remaining = target - time.monotonic()
            if remaining <= 0:
                return
            seen_target = target
            time.sleep(remaining)

    def trigger(self, retry_after: float) -> float:
        """Set or extend the global cooldown across all worker threads."""
        jitter = random.uniform(*self._jitter_range)
        delay = max(float(retry_after), 0.1) + jitter
        with self._lock:
            target = time.monotonic() + delay
            if target > self._cooldown_until:
                self._cooldown_until = target
        return delay


class SpotifyClient:
    """Minimal pure-stdlib Spotify Web API client with Keep-Alive, OAuth refresh, and global rate-limit retry."""

    def __init__(self, creds_dir: str | Path | None = None) -> None:
        self.creds_dir = Path(creds_dir) if creds_dir is not None else DEFAULT_CREDS_DIR
        self.access_token: str = ""
        self.refresh_token: str = ""
        self.expires_at: float = 0.0
        self.client_id: str = ""
        self.client_secret: str = ""
        self._extra_creds: dict[str, Any] = {}
        self._refresh_lock = threading.Lock()
        self._pool = _ConnectionPool(timeout=20.0)
        self._rate_gate = _RateLimitGate()

    def close(self) -> None:
        """Close all pooled HTTP connections."""
        self._pool.close_all()

    def load_credentials(self) -> None:
        """Load OAuth tokens and client credentials from creds_dir without logging secrets."""
        creds_path = self.creds_dir / "credentials.json"
        env_path = self.creds_dir / ".env"

        if not creds_path.exists():
            raise FileNotFoundError(f"Missing Spotify credentials file: {creds_path}")
        if not env_path.exists():
            raise FileNotFoundError(f"Missing Spotify .env file: {env_path}")

        with creds_path.open("r", encoding="utf-8") as f:
            creds_data = json.load(f)

        self.access_token = str(creds_data.get("access_token", ""))
        self.refresh_token = str(creds_data.get("refresh_token", ""))
        self.expires_at = float(creds_data.get("expires_at", 0.0))
        self._extra_creds = {
            k: v
            for k, v in creds_data.items()
            if k not in {"access_token", "refresh_token", "expires_at"}
        }

        env_vars: dict[str, str] = {}
        with env_path.open("r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                env_vars[key.strip()] = val.strip().strip("'\"")

        self.client_id = env_vars.get("SPOTIFY_CLIENT_ID", "")
        self.client_secret = env_vars.get("SPOTIFY_CLIENT_SECRET", "")

        if not self.refresh_token or not self.client_id or not self.client_secret:
            raise RuntimeError(
                "Incomplete Spotify credentials in credentials.json or .env"
            )

    def _save_credentials(self) -> None:
        creds_path = self.creds_dir / "credentials.json"
        payload = {
            **self._extra_creds,
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
        }
        tmp_path = (
            self.creds_dir
            / f".credentials.json.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
                f.write("\n")
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, creds_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    def refresh_access_token(self, failed_token: str | None = None) -> str:
        """Refresh the OAuth access token and persist credentials.json with 0600 mode."""
        with self._refresh_lock:
            if failed_token and self.access_token and self.access_token != failed_token:
                return self.access_token

            basic = base64.b64encode(
                f"{self.client_id}:{self.client_secret}".encode("utf-8")
            ).decode("ascii")
            body = urllib.parse.urlencode(
                {
                    "grant_type": "refresh_token",
                    "refresh_token": self.refresh_token,
                }
            ).encode("utf-8")
            status, _reason, _headers, raw = self._pool.request(
                "POST",
                SPOTIFY_TOKEN_URL,
                body=body,
                headers={
                    "Authorization": f"Basic {basic}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
            if status >= 400:
                raise SpotifyAPIError(status, "Token refresh failed")

            data = json.loads(raw.decode("utf-8"))
            self.access_token = data["access_token"]
            if data.get("refresh_token"):
                self.refresh_token = data["refresh_token"]
            expires_in = float(data.get("expires_in", 3600))
            self.expires_at = time.time() + expires_in
            self._save_credentials()
            return self.access_token

    def _request(
        self,
        method: str,
        url: str,
        body: dict[str, Any] | None = None,
        retry_auth: bool = True,
        max_rate_retries: int = 3,
    ) -> dict[str, Any]:
        payload = json.dumps(body).encode("utf-8") if body is not None else None

        for attempt in range(max_rate_retries + 1):
            self._rate_gate.wait_if_needed()
            token_used = self.access_token
            headers = {"Authorization": f"Bearer {token_used}"}
            if payload is not None:
                headers["Content-Type"] = "application/json"

            status, reason, resp_headers, raw = self._pool.request(
                method, url, body=payload, headers=headers
            )
            if 200 <= status < 300:
                if not raw:
                    return {}
                return json.loads(raw.decode("utf-8"))

            if status == 401 and retry_auth:
                self.refresh_access_token(failed_token=token_used)
                return self._request(
                    method,
                    url,
                    body=body,
                    retry_auth=False,
                    max_rate_retries=max_rate_retries,
                )

            if status == 429 and attempt < max_rate_retries:
                try:
                    retry_after = float(resp_headers.get("retry-after", "1"))
                except ValueError:
                    retry_after = 1.0
                self._rate_gate.trigger(retry_after)
                continue

            err_msg = reason or "HTTP error"
            try:
                err_body = json.loads(raw.decode("utf-8"))
                err_msg = err_body.get("error", {}).get("message", err_msg)
            except Exception:
                pass
            raise SpotifyAPIError(status, str(err_msg))

        raise SpotifyAPIError(429, "Exceeded rate-limit retries")

    def search_artist(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Search Spotify for artists matching query."""
        qs = urllib.parse.urlencode({"type": "artist", "q": query, "limit": limit})
        data = self._request("GET", f"{SPOTIFY_API_BASE}/search?{qs}")
        return data.get("artists", {}).get("items", [])

    def get_artist(self, artist_id: str) -> dict[str, Any]:
        """Fetch artist metadata by Spotify artist ID."""
        return self._request("GET", f"{SPOTIFY_API_BASE}/artists/{artist_id}")

    def get_artist_albums(
        self, artist_id: str, max_workers: int = 6
    ) -> list[dict[str, Any]]:
        """Fetch all albums, singles, and appearances for an artist in parallel."""
        limit = 10

        def _fetch_page(offset: int) -> dict[str, Any]:
            qs = urllib.parse.urlencode(
                {
                    "include_groups": "album,single,appears_on",
                    "limit": limit,
                    "offset": offset,
                }
            )
            return self._request(
                "GET", f"{SPOTIFY_API_BASE}/artists/{artist_id}/albums?{qs}"
            )

        first = _fetch_page(0)
        albums: list[dict[str, Any]] = list(first.get("items", []))
        total = int(first.get("total", len(albums)))
        if total <= limit:
            return albums

        offsets = list(range(limit, total, limit))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for page in executor.map(_fetch_page, offsets):
                albums.extend(page.get("items", []))
        return albums

    def _fetch_album_chunk(self, chunk: list[str]) -> list[dict[str, Any]]:
        ids_param = ",".join(chunk)
        data = self._request("GET", f"{SPOTIFY_API_BASE}/albums?ids={ids_param}")
        return [a for a in data.get("albums", []) if a]

    def _fetch_album_tracks_page(
        self, album_id: str, offset: int, limit: int
    ) -> dict[str, Any]:
        qs = urllib.parse.urlencode({"offset": offset, "limit": limit})
        return self._request(
            "GET", f"{SPOTIFY_API_BASE}/albums/{album_id}/tracks?{qs}"
        )

    def get_albums_batch(
        self, album_ids: list[str], max_workers: int = 6
    ) -> list[dict[str, Any]]:
        """Fetch full album objects (20 per request) and paginate large albums in parallel."""
        if not album_ids:
            return []
        chunks = [album_ids[i : i + 20] for i in range(0, len(album_ids), 20)]
        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for batch in executor.map(self._fetch_album_chunk, chunks):
                results.extend(batch)

        parallel_tasks: list[tuple[int, int, int, str]] = []
        for idx, album in enumerate(results):
            tracks_obj = album.get("tracks") or {}
            next_url = tracks_obj.get("next")
            if not next_url:
                continue

            items = tracks_obj.setdefault("items", [])
            total = tracks_obj.get("total")
            album_id = album.get("id")
            if total is not None and album_id:
                limit = min(int(tracks_obj.get("limit") or 50), 50)
                for offset in range(len(items), int(total), limit):
                    parallel_tasks.append((idx, offset, limit, album_id))
            else:
                while next_url:
                    page = self._request("GET", next_url)
                    items.extend(page.get("items", []))
                    next_url = page.get("next")

        if parallel_tasks:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                pages = list(
                    executor.map(
                        lambda t: self._fetch_album_tracks_page(t[3], t[1], t[2]),
                        parallel_tasks,
                    )
                )
            for (idx, _offset, _limit, _album_id), page in zip(parallel_tasks, pages):
                results[idx]["tracks"]["items"].extend(page.get("items", []))

        return results

    def get_current_user(self) -> dict[str, Any]:
        """Fetch the authenticated user's Spotify profile."""
        return self._request("GET", f"{SPOTIFY_API_BASE}/me")

    def create_playlist(
        self,
        user_id: str,
        name: str,
        public: bool = False,
        description: str = "",
    ) -> dict[str, Any]:
        """Create a Spotify playlist for user_id."""
        return self._request(
            "POST",
            f"{SPOTIFY_API_BASE}/users/{urllib.parse.quote(user_id)}/playlists",
            body={
                "name": name,
                "public": public,
                "description": description,
            },
        )

    def add_playlist_items(self, playlist_id: str, uris: list[str]) -> None:
        """Add track URIs to a playlist in 100-item chunks."""
        for i in range(0, len(uris), 100):
            chunk = uris[i : i + 100]
            self._request(
                "POST",
                f"{SPOTIFY_API_BASE}/playlists/{urllib.parse.quote(playlist_id)}/tracks",
                body={"uris": chunk},
            )

    def get_devices(self) -> list[dict[str, Any]]:
        """Return available Spotify Connect playback devices."""
        data = self._request("GET", f"{SPOTIFY_API_BASE}/me/player/devices")
        return data.get("devices", [])

    def start_playback(
        self, context_uri: str, device_id: str | None = None
    ) -> bool:
        """Start playback of context_uri on an active or available device."""
        target_device = device_id
        if not target_device:
            devices = self.get_devices()
            active = next((d for d in devices if d.get("is_active")), None)
            chosen = active or (devices[0] if devices else None)
            if not chosen or not chosen.get("id"):
                return False
            target_device = chosen["id"]

        qs = urllib.parse.urlencode({"device_id": target_device})
        try:
            self._request(
                "PUT",
                f"{SPOTIFY_API_BASE}/me/player/play?{qs}",
                body={"context_uri": context_uri},
            )
            return True
        except SpotifyAPIError as exc:
            if exc.status in (403, 404):
                return False
            raise


def _pick_artist(artists: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    if not artists:
        return None
    q_norm = unicodedata.normalize("NFKC", query).strip().casefold()
    with_followers = [
        a for a in artists if (a.get("followers") or {}).get("total", 0) > 0
    ]
    if with_followers:
        exact = [
            a
            for a in with_followers
            if unicodedata.normalize("NFKC", a.get("name") or "").strip().casefold()
            == q_norm
        ]
        pool = exact if exact else with_followers
        return max(pool, key=lambda a: (a.get("followers") or {}).get("total", 0))
    return artists[0]


def _collect_album_tracks(albums: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tracks: list[dict[str, Any]] = []
    for album in albums:
        release_date = album.get("release_date", "")
        for item in (album.get("tracks") or {}).get("items", []):
            track = dict(item)
            track["release_date"] = release_date
            tracks.append(track)
    return tracks


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a complete, deduplicated, latest-first Spotify playlist for an artist."
    )
    parser.add_argument("--artist", help="Artist name to search on Spotify")
    parser.add_argument("--artist-id", help="Exact Spotify artist ID")
    parser.add_argument("--name", help="Custom playlist name")
    parser.add_argument(
        "--no-play",
        action="store_true",
        help="Create the playlist without starting playback",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch, filter, and deduplicate tracks without creating a playlist",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="Number of parallel worker threads for API requests (default: 6)",
    )
    vis = parser.add_mutually_exclusive_group()
    vis.add_argument("--public", action="store_true", help="Make playlist public")
    vis.add_argument(
        "--private",
        action="store_true",
        help="Make playlist private (default)",
    )
    return parser


def _run_cli(args: argparse.Namespace) -> int:
    workers = max(1, int(getattr(args, "workers", 6)))
    client = SpotifyClient()
    try:
        client.load_credentials()

        if args.artist_id:
            artist = client.get_artist(args.artist_id)
        else:
            candidates = client.search_artist(args.artist)
            artist = _pick_artist(candidates, args.artist)
            if not artist:
                print(f"No Spotify artist found for: {args.artist}", file=sys.stderr)
                return 1

        artist_id = artist["id"]
        artist_name = artist.get("name") or args.artist or artist_id

        album_summaries = client.get_artist_albums(artist_id, max_workers=workers)
        unique_album_ids = list(
            dict.fromkeys(a["id"] for a in album_summaries if a.get("id"))
        )
        full_albums = client.get_albums_batch(unique_album_ids, max_workers=workers)
        raw_tracks = _collect_album_tracks(full_albums)
        final_tracks = filter_dedup_sort_tracks(raw_tracks, artist_id)

        playlist_name = args.name or f"{artist_name} 전곡 (최신순, Inst 제외)"
        summary: dict[str, Any] = {
            "artist_id": artist_id,
            "artist_name": artist_name,
            "playlist_name": playlist_name,
            "album_count": len(unique_album_ids),
            "raw_track_count": len(raw_tracks),
            "final_track_count": len(final_tracks),
            "dry_run": bool(args.dry_run),
            "playlist_id": None,
            "playlist_url": None,
            "playback_started": False,
        }

        if not args.dry_run:
            user = client.get_current_user()
            playlist = client.create_playlist(
                user_id=user["id"],
                name=playlist_name,
                public=bool(args.public),
                description=f"{artist_name} 전곡 (최신순, Inst 제외, 중복 제거)",
            )
            playlist_id = playlist["id"]
            uris = [t["uri"] for t in final_tracks if t.get("uri")]
            client.add_playlist_items(playlist_id, uris)
            summary["playlist_id"] = playlist_id
            summary["playlist_url"] = (playlist.get("external_urls") or {}).get(
                "spotify"
            )

            if not args.no_play and playlist.get("uri"):
                summary["playback_started"] = client.start_playback(playlist["uri"])

        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(
                f"[{artist_name}] albums={summary['album_count']} "
                f"tracks={summary['final_track_count']}/{summary['raw_track_count']}"
            )
            if summary["playlist_url"]:
                print(f"Playlist: {summary['playlist_name']} -> {summary['playlist_url']}")
            if not args.dry_run and not args.no_play:
                status = (
                    "started"
                    if summary["playback_started"]
                    else "skipped (no active device)"
                )
                print(f"Playback: {status}")

        return 0
    finally:
        client.close()


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for building an artist's complete Spotify playlist."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not args.artist and not args.artist_id:
        parser.error("One of --artist or --artist-id is required.")
    if args.workers < 1:
        parser.error("--workers must be >= 1.")

    try:
        return _run_cli(args)
    except (
        FileNotFoundError,
        SpotifyAPIError,
        http.client.HTTPException,
        OSError,
    ) as exc:
        if args.json:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
