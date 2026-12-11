# High-Volume Artist Optimization Plan

> **For agentic workers:** Implement in `/Users/jayden/dev/spotify-artist-playlist` using TDD and pure Python 3 stdlib only.

**Goal:** Eliminate per-request TLS handshake overhead, prevent cascading 429 rate-limit failures across worker threads, and parallelize large compilation track pagination so prolific artists (300-1,000+ albums) complete rapidly and reliably.

**Architecture:**
- Replace `urllib.request.urlopen` in `SpotifyClient` with a thread-local `http.client.HTTPSConnection` Keep-Alive pool (`_ConnectionPool`) supporting automatic reconnect on `RemoteDisconnected` / `ConnectionResetError` / `BrokenPipeError`.
- Add a shared `_RateLimitGate` (`threading.Lock` + `time.monotonic()`) so any worker receiving HTTP 429 sets a global `cooldown_until` (`Retry-After` + small jitter) respected by all workers.
- Parallelize pagination of large albums (`tracks.total > 50`) in `get_albums_batch` instead of sequential `while next_url` loops.
- Expose `--workers` CLI flag (default `6`, clamped `>= 1`).

**Tech Stack:** Python 3.10+ stdlib (`http.client`, `threading`, `time`, `random`, `urllib.parse`, `concurrent.futures`).

---

### Task 1: Implement `_ConnectionPool`, `_RateLimitGate`, parallel large-album pagination, and `--workers`
- Update `scripts/build_artist_playlist.py`
- Update `tests/test_build_artist_playlist.py` to cover:
  - Keep-Alive connection reuse across multiple requests on the same thread + reconnect on `http.client.RemoteDisconnected`
  - Shared `_RateLimitGate` propagating `429 Retry-After` cooldown across calls
  - Parallel pagination for large albums (`tracks.total > 50`)
  - `--workers` CLI flag
