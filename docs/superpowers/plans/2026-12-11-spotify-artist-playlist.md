# `spotify-artist-playlist` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `scripts/build_artist_playlist.py`, its unit test suite, `SKILL.md`, and repo documentation for ultra-fast artist full-discography Spotify playlist creation and playback.

**Architecture:** Pure Python 3 stdlib CLI reusing `~/.spotify-mcp/` OAuth credentials, batching Spotify Web API album lookups (`limit=50` + `GET /albums?ids=...` x20 in parallel), applying smart deduplication (preserving Live/Concert/Acoustic versions while removing OST/compilation duplicates), and creating + playing the playlist.

**Tech Stack:** Python 3.10+ stdlib (`urllib`, `json`, `re`, `concurrent.futures`, `unittest`), Markdown (`SKILL.md`).

## Global Constraints
- Zero external Python dependencies (stdlib only).
- Never print, log, or commit any secret values from `~/.spotify-mcp/.env` or `credentials.json`.
- `Inst` / `Instrumental` / `반주` filter must not false-positive on words like `Instead` or `Instagram`.
- Live/Concert/Acoustic/Remix versions must be preserved during deduplication; identical studio/OST duplicates must be removed.
- Atomic single commit before pushing to GitHub.

---

### Task 1: Core Python Script & Unit Tests (TDD)

**Files:**
- Create: `scripts/build_artist_playlist.py`
- Create: `tests/test_build_artist_playlist.py`

**Interfaces:**
- Produces:
  - `is_instrumental(title: str) -> bool`
  - `normalize_dedup_key(title: str) -> str`
  - `normalize_release_date(date_str: str) -> str`
  - `filter_dedup_sort_tracks(tracks: list[dict], target_artist_id: str) -> list[dict]`
  - `SpotifyClient` (with `load_credentials`, `refresh_access_token`, `search_artist`, `get_artist_albums`, `get_albums_batch`, `create_playlist`, `add_playlist_items`, `get_devices`, `start_playback`)
  - `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Write failing unit tests in `tests/test_build_artist_playlist.py`**
  Cover:
  - `is_instrumental`: `"As If (Inst.)"`, `"Day & Night - Instrumental"`, `"내일 (반주)"`, `"Song inst"`, vs `"Instead"`, `"Instagram"`, `"Instinct"`.
  - `normalize_dedup_key`: `"The Time We Weren't in Love"` vs `"The Time We Weren′t in Love"` (prime symbol) -> same key; `"Already One Year (Live)"` vs `"Already One Year"` -> different keys; `"The Wind Blows (Acoustic Ver.)"` vs `"The Wind Blows"` -> different keys.
  - `filter_dedup_sort_tracks`: excludes non-artist tracks on compilations, excludes Inst, deduplicates same ISRC and same normalized title+version keeping latest release date, preserves Live/Concert versions, sorts by `release_date` descending then `disc_number`/`track_number` ascending.
  - `SpotifyClient` mocked HTTP tests: token refresh on 401, 100-item chunking on `add_playlist_items`, `play` skipped gracefully when no active device.
- [ ] **Step 2: Run `python3 -m unittest discover -s tests -v` to verify tests fail**
- [ ] **Step 3: Implement `scripts/build_artist_playlist.py`**
  Clean, modular, well-documented stdlib implementation with `--artist`, `--artist-id`, `--name`, `--no-play`, `--dry-run`, `--json` flags.
- [ ] **Step 4: Run `python3 -m unittest discover -s tests -v` and verify all tests pass**

---

### Task 2: `SKILL.md`, `README.md`, `docs/STATUS.md`, `.gitignore`

**Files:**
- Create: `SKILL.md`
- Create: `README.md`
- Create: `docs/STATUS.md`
- Create: `.gitignore`

**Interfaces:**
- Consumes: `scripts/build_artist_playlist.py` CLI interface (`--artist`, `--artist-id`, `--name`, `--no-play`, `--dry-run`, `--json`).

- [ ] **Step 1: Write `SKILL.md`** following `writing-skills` best practices (YAML frontmatter `name: spotify-artist-playlist`, `description: Use when...`, concise quick-start command, artist disambiguation rule, error handling).
- [ ] **Step 2: Write `README.md`, `docs/STATUS.md`, and `.gitignore`**.
- [ ] **Step 3: Verify `python3 scripts/build_artist_playlist.py --help` and `python3 -m unittest discover -s tests -v` pass.**
