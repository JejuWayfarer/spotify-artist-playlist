"""Unit tests for scripts/build_artist_playlist.py."""

import http.client
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_artist_playlist as bap  # noqa: E402


class TestIsInstrumental(unittest.TestCase):
    """Tests for is_instrumental()."""

    def test_matches_instrumental_variants(self):
        positives = [
            "As If (Inst.)",
            "As If (Inst)",
            "As If [Inst.]",
            "Day & Night - Instrumental",
            "Day & Night (Instrumental)",
            "내일 (반주)",
            "내일 - 반주",
            "Song inst",
            "Song Inst.",
            "Inst. Version",
            "Track (Inst. Ver.)",
        ]
        for title in positives:
            with self.subTest(title=title):
                self.assertTrue(bap.is_instrumental(title))

    def test_does_not_false_positive_on_normal_words(self):
        negatives = [
            "Instead",
            "Instagram",
            "Instinct",
            "Install",
            "Already One Year",
            "The Time We Weren't in Love",
            "Instrumentalize",
        ]
        for title in negatives:
            with self.subTest(title=title):
                self.assertFalse(bap.is_instrumental(title))


class TestNormalizeDedupKey(unittest.TestCase):
    """Tests for normalize_dedup_key()."""

    def test_normalizes_prime_and_apostrophe(self):
        k1 = bap.normalize_dedup_key("The Time We Weren't in Love")
        k2 = bap.normalize_dedup_key("The Time We Weren′t in Love")
        k3 = bap.normalize_dedup_key("The Time We Weren’t in Love")
        self.assertEqual(k1, k2)
        self.assertEqual(k1, k3)

    def test_normalizes_whitespace_case_and_punctuation(self):
        k1 = bap.normalize_dedup_key("Hello,   World! - Part 1")
        k2 = bap.normalize_dedup_key("hello world part 1")
        self.assertEqual(k1, k2)

    def test_preserves_version_tags(self):
        base = bap.normalize_dedup_key("Already One Year")
        live = bap.normalize_dedup_key("Already One Year (Live)")
        concert = bap.normalize_dedup_key("Already One Year (Concert)")
        korean_concert = bap.normalize_dedup_key("Already One Year (콘서트)")
        acoustic = bap.normalize_dedup_key("Already One Year (Acoustic Ver.)")
        unplugged = bap.normalize_dedup_key("Already One Year (Unplugged)")
        remix = bap.normalize_dedup_key("Already One Year (Remix)")

        variants = [live, concert, korean_concert, acoustic, unplugged, remix]
        for variant in variants:
            self.assertNotEqual(base, variant)
        self.assertEqual(len(set(variants)), len(variants))


class TestNormalizeReleaseDate(unittest.TestCase):
    """Tests for normalize_release_date()."""

    def test_normalizes_partial_and_full_dates(self):
        self.assertEqual(bap.normalize_release_date("2026"), "2026-00-00")
        self.assertEqual(bap.normalize_release_date("2026-05"), "2026-05-00")
        self.assertEqual(bap.normalize_release_date("2026-05-25"), "2026-05-25")
        self.assertEqual(bap.normalize_release_date(""), "0000-00-00")


class TestFilterDedupSortTracks(unittest.TestCase):
    """Tests for filter_dedup_sort_tracks()."""

    def test_filters_dedups_and_sorts(self):
        target_id = "artist_1"
        tracks = [
            {
                "uri": "spotify:track:other_artist",
                "name": "Compilation Track",
                "artists": [{"id": "artist_2"}],
                "release_date": "2025-01-01",
                "disc_number": 1,
                "track_number": 1,
                "external_ids": {"isrc": "ISRC_OTHER"},
            },
            {
                "uri": "spotify:track:inst",
                "name": "My Song (Inst.)",
                "artists": [{"id": target_id}],
                "release_date": "2025-01-01",
                "disc_number": 1,
                "track_number": 2,
                "external_ids": {"isrc": "ISRC_INST"},
            },
            {
                "uri": "spotify:track:old_ost",
                "name": "The Time We Weren't in Love",
                "artists": [{"id": target_id}],
                "release_date": "2015-07-01",
                "disc_number": 1,
                "track_number": 1,
                "external_ids": {"isrc": "ISRC_SAME"},
            },
            {
                "uri": "spotify:track:new_best",
                "name": "The Time We Weren′t in Love",
                "artists": [{"id": target_id}],
                "release_date": "2024-03-10",
                "disc_number": 1,
                "track_number": 2,
                "external_ids": {"isrc": "ISRC_SAME"},
            },
            {
                "uri": "spotify:track:title_dup_old",
                "name": "Instead",
                "artists": [{"id": target_id}],
                "release_date": "2020",
                "disc_number": 1,
                "track_number": 1,
                "external_ids": {"isrc": "ISRC_A"},
            },
            {
                "uri": "spotify:track:title_dup_new",
                "name": "Instead",
                "artists": [{"id": target_id}],
                "release_date": "2023-05",
                "disc_number": 1,
                "track_number": 1,
                "external_ids": {"isrc": "ISRC_B"},
            },
            {
                "uri": "spotify:track:live_ver",
                "name": "Instead (Live)",
                "artists": [{"id": target_id}],
                "release_date": "2023-05",
                "disc_number": 1,
                "track_number": 2,
                "external_ids": {"isrc": "ISRC_LIVE"},
            },
            {
                "uri": "spotify:track:disc2",
                "name": "Disc Two Track",
                "artists": [{"id": target_id}],
                "release_date": "2023-05",
                "disc_number": 2,
                "track_number": 1,
                "external_ids": {"isrc": "ISRC_D2"},
            },
        ]

        result = bap.filter_dedup_sort_tracks(tracks, target_id)
        uris = [t["uri"] for t in result]
        self.assertEqual(
            uris,
            [
                "spotify:track:new_best",
                "spotify:track:title_dup_new",
                "spotify:track:live_ver",
                "spotify:track:disc2",
            ],
        )


def _mock_http_response(
    payload: dict | None,
    status: int = 200,
    headers: dict[str, str] | None = None,
    reason: str = "OK",
):
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    resp = MagicMock()
    resp.status = status
    resp.reason = reason
    resp.read.return_value = raw
    resp.will_close = False
    resp_headers = list((headers or {}).items())
    resp.getheaders.return_value = resp_headers
    return resp


def _make_conn_factory(outcomes):
    """Build a mock HTTPSConnection class whose instances yield queued responses or exceptions."""
    queue = list(outcomes)
    lock = threading.Lock()
    created_conns = []
    recorded_requests = []

    def factory(host, port=None, timeout=20.0):
        conn = MagicMock()
        conn.host = host
        conn.port = port
        conn.timeout = timeout
        conn._pending_outcome = None

        def do_request(method, path, body=None, headers=None):
            recorded_requests.append((host, method, path, body, headers or {}))
            with lock:
                conn._pending_outcome = queue.pop(0)

        def do_getresponse():
            outcome = conn._pending_outcome
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        conn.request.side_effect = do_request
        conn.getresponse.side_effect = do_getresponse
        with lock:
            created_conns.append(conn)
        return conn

    return factory, created_conns, recorded_requests


class TestSpotifyClient(unittest.TestCase):
    """Tests for SpotifyClient with mocked HTTP and temp credentials."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.creds_dir = Path(self.tmpdir.name)
        (self.creds_dir / "credentials.json").write_text(
            json.dumps(
                {
                    "access_token": "old_access",
                    "refresh_token": "valid_refresh",
                    "expires_at": 9999999999,
                }
            ),
            encoding="utf-8",
        )
        (self.creds_dir / ".env").write_text(
            "SPOTIFY_CLIENT_ID=test_cid\nSPOTIFY_CLIENT_SECRET=test_csec\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_load_credentials(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()
        self.assertEqual(client.access_token, "old_access")
        self.assertEqual(client.refresh_token, "valid_refresh")
        self.assertEqual(client.client_id, "test_cid")
        self.assertEqual(client.client_secret, "test_csec")

    def test_auto_refresh_on_401_and_writes_0600(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        err_401 = _mock_http_response(
            {"error": {"status": 401, "message": "Expired"}},
            status=401,
            reason="Unauthorized",
        )
        refresh_resp = _mock_http_response(
            {"access_token": "new_access", "expires_in": 3600}
        )
        me_resp = _mock_http_response({"id": "user_123"})

        factory, _conns, _reqs = _make_conn_factory([err_401, refresh_resp, me_resp])
        with patch("http.client.HTTPSConnection", side_effect=factory):
            me = client.get_current_user()

        self.assertEqual(me["id"], "user_123")
        self.assertEqual(client.access_token, "new_access")
        saved = json.loads((self.creds_dir / "credentials.json").read_text("utf-8"))
        self.assertEqual(saved["access_token"], "new_access")
        mode = stat.S_IMODE((self.creds_dir / "credentials.json").stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_rate_limit_429_retries_with_retry_after(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        err_429 = _mock_http_response(
            {"error": {"status": 429, "message": "Rate limit"}},
            status=429,
            headers={"Retry-After": "2"},
            reason="Too Many Requests",
        )
        me_resp = _mock_http_response({"id": "user_123"})

        factory, _conns, _reqs = _make_conn_factory([err_429, me_resp])
        with patch("http.client.HTTPSConnection", side_effect=factory), patch(
            "random.uniform", return_value=0.1
        ), patch("time.sleep") as mock_sleep:
            me = client.get_current_user()

        self.assertEqual(me["id"], "user_123")
        mock_sleep.assert_called_once()
        self.assertAlmostEqual(mock_sleep.call_args.args[0], 2.1, delta=0.05)

    def test_rate_limit_gate_shares_cooldown_across_threads(self):
        gate = bap._RateLimitGate(jitter_range=(0.1, 0.1))
        with patch("time.sleep") as mock_sleep:
            gate.trigger(1.5)
            t1 = threading.Thread(target=gate.wait_if_needed)
            t2 = threading.Thread(target=gate.wait_if_needed)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(mock_sleep.call_count, 2)
        for call in mock_sleep.call_args_list:
            self.assertGreater(call.args[0], 1.4)
            self.assertLessEqual(call.args[0], 1.65)

    def test_keep_alive_reuses_connection_and_reconnects_on_remote_disconnected(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        resp1 = _mock_http_response({"id": "user_1"})
        resp2 = _mock_http_response({"id": "user_2"})
        resp3 = _mock_http_response({"id": "user_3"})
        factory, conns, _reqs = _make_conn_factory(
            [resp1, resp2, http.client.RemoteDisconnected("closed"), resp3]
        )
        with patch("http.client.HTTPSConnection", side_effect=factory):
            self.assertEqual(client.get_current_user()["id"], "user_1")
            self.assertEqual(client.get_current_user()["id"], "user_2")
            self.assertEqual(len(conns), 1)
            self.assertEqual(client.get_current_user()["id"], "user_3")
            self.assertEqual(len(conns), 2)
            conns[0].close.assert_called_once()

        client.close()

    def test_add_playlist_items_chunks_100(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()
        uris = [f"spotify:track:{i}" for i in range(250)]

        factory, _conns, reqs = _make_conn_factory(
            [
                _mock_http_response({"snapshot_id": "s1"}),
                _mock_http_response({"snapshot_id": "s2"}),
                _mock_http_response({"snapshot_id": "s3"}),
            ]
        )
        with patch("http.client.HTTPSConnection", side_effect=factory):
            client.add_playlist_items("pl_1", uris)

        self.assertEqual(len(reqs), 3)
        chunk_sizes = [len(json.loads(req[3].decode("utf-8"))["uris"]) for req in reqs]
        self.assertEqual(chunk_sizes, [100, 100, 50])

    def test_start_playback_graceful_when_no_device(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        factory, _conns, _reqs = _make_conn_factory(
            [_mock_http_response({"devices": []})]
        )
        with patch("http.client.HTTPSConnection", side_effect=factory):
            started = client.start_playback("spotify:playlist:pl_1")

        self.assertFalse(started)

    def test_get_albums_batch_paginates_large_album_in_parallel(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        first_50 = [{"name": f"T{i}", "uri": f"u{i}"} for i in range(50)]
        next_50 = [{"name": f"T{i}", "uri": f"u{i}"} for i in range(50, 100)]
        last_20 = [{"name": f"T{i}", "uri": f"u{i}"} for i in range(100, 120)]

        batch_resp = _mock_http_response(
            {
                "albums": [
                    {
                        "id": "alb_1",
                        "release_date": "2024-01-01",
                        "tracks": {
                            "items": first_50,
                            "limit": 50,
                            "total": 120,
                            "next": "https://api.spotify.com/v1/albums/alb_1/tracks?offset=50&limit=50",
                        },
                    }
                ]
            }
        )
        page_50 = _mock_http_response(
            {"items": next_50, "limit": 50, "total": 120, "next": "https://api.spotify.com/v1/albums/alb_1/tracks?offset=100&limit=50"}
        )
        page_100 = _mock_http_response(
            {"items": last_20, "limit": 50, "total": 120, "next": None}
        )

        def fake_request(method, url, body=None, retry_auth=True, max_rate_retries=3):
            if "albums?ids=" in url:
                return json.loads(batch_resp.read().decode("utf-8"))
            if "offset=50" in url:
                return json.loads(page_50.read().decode("utf-8"))
            if "offset=100" in url:
                return json.loads(page_100.read().decode("utf-8"))
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(client, "_request", side_effect=fake_request):
            albums = client.get_albums_batch(["alb_1"], max_workers=4)

        self.assertEqual(len(albums), 1)
        items = albums[0]["tracks"]["items"]
        self.assertEqual(len(items), 120)
        self.assertEqual(items[0]["uri"], "u0")
        self.assertEqual(items[50]["uri"], "u50")
        self.assertEqual(items[119]["uri"], "u119")

    def test_get_artist_albums_parallel_limit_10(self):
        client = bap.SpotifyClient(creds_dir=self.creds_dir)
        client.load_credentials()

        page0 = _mock_http_response(
            {"items": [{"id": f"a{i}"} for i in range(10)], "total": 12}
        )
        page1 = _mock_http_response(
            {"items": [{"id": "a10"}, {"id": "a11"}], "total": 12}
        )
        factory, _conns, _reqs = _make_conn_factory([page0, page1])
        with patch("http.client.HTTPSConnection", side_effect=factory):
            albums = client.get_artist_albums("art_1")

        self.assertEqual([a["id"] for a in albums], [f"a{i}" for i in range(12)])

    def test_post_does_not_retry_on_disconnect(self):
        pool = bap._ConnectionPool()
        conn = MagicMock()
        conn.request.side_effect = http.client.RemoteDisconnected("closed")
        with patch("http.client.HTTPSConnection", return_value=conn):
            with self.assertRaises(http.client.RemoteDisconnected):
                pool.request("POST", "https://api.spotify.com/v1/playlists/1/tracks", body=b"{}")
        self.assertEqual(conn.request.call_count, 1)


class TestPickArtistAndCLI(unittest.TestCase):
    def test_pick_artist_prefers_exact_match_when_followers_available(self):
        artists = [
            {"id": "other", "name": "Jung Seung Hwan Band", "followers": {"total": 50000}},
            {"id": "exact_small", "name": "Jung Seung Hwan", "followers": {"total": 100}},
            {"id": "exact_big", "name": "Jung Seung Hwan", "followers": {"total": 20000}},
        ]
        picked = bap._pick_artist(artists, "jung seung hwan")
        self.assertEqual(picked["id"], "exact_big")

    def test_pick_artist_falls_back_to_first_when_followers_omitted(self):
        artists = [
            {"id": "main_en", "name": "Jung Seung Hwan"},
            {"id": "dup_ko", "name": "정승환"},
        ]
        picked = bap._pick_artist(artists, "정승환")
        self.assertEqual(picked["id"], "main_en")

    def test_main_dry_run_json_and_error_handling(self):
        with patch.object(bap.SpotifyClient, "load_credentials", side_effect=FileNotFoundError("missing creds")):
            rc = bap.main(["--artist", "IU", "--json"])
        self.assertEqual(rc, 1)

    def test_workers_flag_default_custom_and_validation(self):
        parser = bap._build_parser()
        default_args = parser.parse_args(["--artist", "IU"])
        self.assertEqual(default_args.workers, 6)

        with self.assertRaises(SystemExit):
            bap.main(["--artist", "IU", "--workers", "0"])

        with patch.object(bap.SpotifyClient, "load_credentials"), patch.object(
            bap.SpotifyClient,
            "get_artist",
            return_value={"id": "art_1", "name": "IU"},
        ), patch.object(
            bap.SpotifyClient, "get_artist_albums", return_value=[{"id": "alb_1"}]
        ) as mock_get_albums, patch.object(
            bap.SpotifyClient, "get_albums_batch", return_value=[]
        ) as mock_get_batch:
            rc = bap.main(["--artist-id", "art_1", "--dry-run", "--workers", "10"])

        self.assertEqual(rc, 0)
        mock_get_albums.assert_called_once_with("art_1", max_workers=10)
        mock_get_batch.assert_called_once_with(["alb_1"], max_workers=10)


if __name__ == "__main__":
    unittest.main()
