# `spotify-artist-playlist` Design Spec

## Goal
Build an Antigravity/Gemini skill and standalone Python CLI tool that creates a complete, deduplicated, latest-first Spotify playlist for any given musician and starts playback immediately on the user's active Spotify device in 1-3 seconds.

## Architecture
- **Runtime**: Pure Python 3 standard library (`urllib.request`, `urllib.parse`, `json`, `re`, `os`, `concurrent.futures`, `argparse`) — zero external dependencies.
- **Auth Reuse**: Reads `~/.spotify-mcp/credentials.json` (access/refresh token) and `~/.spotify-mcp/.env` (`SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`) in memory. Never logs or prints secret values. Automatically refreshes expired access tokens and persists the updated `credentials.json` with `0600` permissions.
- **Fast API Pipeline**:
  1. `GET /v1/search?type=artist&q=<query>&limit=10`: Resolve primary artist (preferring exact/highest-follower match; supports `--artist-id` override).
  2. `GET /v1/artists/{id}/albums?include_groups=album,single,appears_on&limit=10`: Paginate up to 10 per call in parallel (`ThreadPoolExecutor`) to collect all album IDs, `release_date`, and `album_type`/`album_group`.
  3. `GET /v1/albums?ids=...`: Batch up to 20 album IDs per request in parallel (`ThreadPoolExecutor`) to retrieve all tracks (`uri`, `name`, `artists`, `disc_number`, `track_number`, `external_ids.isrc`).
  4. **Filter, Smart Deduplicate & Sort**:
     - Keep only tracks where `artist_id` is in `track.artists`.
     - Exclude tracks whose title contains `inst`, `instrumental`, or `반주` (case-insensitive, word/delimiter-aware so normal words like `Instead` or `Instagram` are not falsely excluded).
     - **Smart Deduplication**: Normalize base title + version tags (`live`, `concert`, `콘서트`, `acoustic`, `unplugged`, `remix`, `ver.`, etc.). Remove exact duplicate tracks (same ISRC or same normalized title+version key across OST singles/compilations/albums), while **preserving** distinct Live, Concert, Acoustic, or Remix versions as separate entries. Keep the latest-release occurrence when deduplicating.
     - Sort by normalized `release_date` descending (handling `YYYY`, `YYYY-MM`, `YYYY-MM-DD`), then `disc_number` ascending, `track_number` ascending.
  5. **Playlist Creation & Playback**:
     - `GET /v1/me` to get `user_id`.
     - `POST /v1/users/{user_id}/playlists` with name `<Artist Display Name> 전곡 (최신순, Inst 제외)` (overridable via `--name`).
     - `POST /v1/playlists/{playlist_id}/tracks` in 100-URI chunks.
     - `GET /v1/me/player/devices` -> if an active device exists (or `--no-play` not set), `PUT /v1/me/player/play` with `context_uri`.
