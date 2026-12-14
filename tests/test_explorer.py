"""Offline unit tests; every provider payload here is a synthetic fixture.

Live provider receipts are deliberately separate from these deterministic tests.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from clipworkbench import explorer


VIDEO_ID = "2q3VqV3fINM"
OTHER_ID = "abcdefghijk"
THIRD_ID = "0123456789_"
URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


def provider_result(payload, *, stderr="", returncode=0):
    return subprocess.CompletedProcess(
        args=[], returncode=returncode,
        stdout=json.dumps(payload, ensure_ascii=False), stderr=stderr,
    )


def metadata(video_id=VIDEO_ID, **fields):
    return {"id": video_id, "title": "합성 테스트 제목", "channel": "테스트 채널", **fields}


class NormalizeURLTests(unittest.TestCase):
    def test_supported_forms_are_canonicalized(self):
        for url in (
            URL,
            f"http://youtube.com/watch?v={VIDEO_ID}",
            f"https://m.youtube.com/watch?feature=shared&v={VIDEO_ID}&t=10",
            f"https://music.youtube.com/watch?v={VIDEO_ID}&list=example",
            f"https://WWW.YOUTUBE.COM/watch?v={VIDEO_ID}#t=5",
            f"https://youtube.com/shorts/{VIDEO_ID}?si=sharing-token",
            f"https://youtu.be/{VIDEO_ID}?t=12&si=sharing-token",
        ):
            with self.subTest(url=url):
                self.assertEqual(explorer.normalize_youtube_url(url), URL)

    def test_rejects_nonpublic_or_deceptive_authorities(self):
        for authority in (
            "127.0.0.1", "localhost", "192.168.1.1", "[::1]",
            "169.254.169.254", "2130706433", "youtube.com.evil.test",
            "evilyoutube.com", "youtube.com.", "www.youtube.com:443",
            "www.youtube.com:", "user@www.youtube.com",
            "user:password@youtube.com", "youtube.com@evil.test",
            "youtube.com%2e.evil.test", "www.yоutube.com",  # Cyrillic o
        ):
            url = f"https://{authority}/watch?v={VIDEO_ID}"
            with self.subTest(authority=authority):
                with self.assertRaises(ValueError):
                    explorer.normalize_youtube_url(url)

    def test_rejects_invalid_ids_without_repairing_them(self):
        for video_id in (
            "", "abc", VIDEO_ID + "x", VIDEO_ID[:-1],
            "2q3VqV3fIN!", "%32q3VqV3fINM", "2q3VqV3fINＭ",
            "2q3VqV3fIN/", "2q3VqV3fIN+", "2q3VqV3fIN%4D",
            "2q3VqV3fINM%00", "../abcdefgh", "abcdefghij\n",
        ):
            for form in (
                f"https://youtube.com/watch?v={video_id}",
                f"https://youtu.be/{video_id}",
                f"https://youtube.com/shorts/{video_id}",
            ):
                with self.subTest(url=form):
                    with self.assertRaises(ValueError):
                        explorer.normalize_youtube_url(form)

    def test_rejects_malformed_urls_paths_and_duplicate_ids(self):
        for value in (
            None, 12, b"https://youtu.be/2q3VqV3fINM", "", "youtube.com/watch?v=" + VIDEO_ID,
            "//youtube.com/watch?v=" + VIDEO_ID,
            "file:///etc/passwd", "javascript:alert(1)",
            "ftp://youtube.com/watch?v=" + VIDEO_ID,
            "https://youtube.com/playlist?list=PLfoo",
            "https://youtube.com/embed/" + VIDEO_ID,
            "https://youtube.com/watch?%76=" + VIDEO_ID,
            URL + "&v=" + VIDEO_ID,
            URL + "&v=abcdefghijk",
            f"https://youtu.be/{VIDEO_ID}/another",
            f"https://youtube.com/shorts/{VIDEO_ID}?v={OTHER_ID}",
            URL + "\n", " " + URL, URL + "\t",
            "https://you\ntube.com/watch?v=" + VIDEO_ID,
            "https://youtube.com\\@evil.test/watch?v=" + VIDEO_ID,
            URL + "&t=%0a", URL + "&t=%00", URL + "&t=%ZZ",
            URL + "\ud800", "https://[::1/watch?v=" + VIDEO_ID,
        ):
            with self.subTest(url=repr(value)):
                with self.assertRaises(ValueError):
                    explorer.normalize_youtube_url(value)

    def test_invalid_input_never_starts_a_provider(self):
        with patch.object(explorer.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                explorer.inspect_video("http://127.0.0.1/private")
            run.assert_not_called()


class InspectTests(unittest.TestCase):
    def inspect(self, payload, stderr=""):
        with patch.object(explorer.subprocess, "run", return_value=provider_result(payload, stderr=stderr)):
            return explorer.inspect_video(URL)

    def test_preserves_facts_and_does_not_invent_classification(self):
        before = datetime.now(timezone.utc)
        video = self.inspect(metadata(
            duration=0, view_count=0, upload_date="20240229",
            description="한글 원문\n두 번째 줄",
            thumbnail=f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg",
            country="KR", is_short=True,
        ))
        after = datetime.now(timezone.utc)
        self.assertEqual(set(video), {
            "id", "url", "title", "channel", "thumbnail_url", "duration",
            "view_count", "published_at", "collected_at", "platform", "source",
            "description", "warnings",
        })
        self.assertEqual(video["id"], VIDEO_ID)
        self.assertEqual(video["url"], URL)
        self.assertEqual(video["duration"], 0)
        self.assertEqual(video["view_count"], 0)
        self.assertEqual(video["published_at"], "2024-02-29")
        self.assertEqual(video["description"], "한글 원문\n두 번째 줄")
        self.assertEqual(video["platform"], "youtube")
        self.assertEqual(video["source"], "youtube_public")
        collected = datetime.fromisoformat(video["collected_at"].replace("Z", "+00:00"))
        offset = collected.utcoffset()
        assert offset is not None
        self.assertEqual(offset.total_seconds(), 0)
        self.assertLessEqual(before, collected)
        self.assertLessEqual(collected, after)
        json.dumps(video, ensure_ascii=False, allow_nan=False)

    def test_missing_fields_remain_null_not_zero_or_guessed(self):
        video = self.inspect({"id": VIDEO_ID})
        for field in ("title", "channel", "duration", "view_count", "published_at", "thumbnail_url"):
            with self.subTest(field=field):
                self.assertIsNone(video[field])
        self.assertEqual(video["description"], "")
        self.assertTrue(video["warnings"])

    def test_numeric_values_are_not_coerced_from_invalid_metadata(self):
        for value in (True, False, -1, "123", "1.2만", [], {}, math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                video = self.inspect(metadata(duration=value, view_count=value))
                self.assertIsNone(video["duration"])
                self.assertIsNone(video["view_count"])
                json.dumps(video, allow_nan=False)
        self.assertEqual(self.inspect(metadata(duration=12.5))["duration"], 12.5)
        self.assertIsNone(self.inspect(metadata(view_count=1.5))["view_count"])

    def test_dates_are_calendar_valid_and_not_inferred(self):
        for value in ("20230229", "20261301", "20261131", "yesterday", "2026-11-07", 20261107):
            with self.subTest(value=value):
                self.assertIsNone(self.inspect(metadata(upload_date=value))["published_at"])
        video = self.inspect(metadata(release_date="20261107", timestamp=1794050000))
        self.assertIsNone(video["published_at"])

    def test_description_is_bounded_without_html_interpretation(self):
        text = '<script>alert("not executable text")</script>\n' + "가" * 9000
        video = self.inspect(metadata(description=text))
        self.assertEqual(video["description"], text[:4000])
        self.assertTrue(any("설명" in warning for warning in video["warnings"]))

    def test_channel_uses_source_uploader_only_as_fallback(self):
        video = self.inspect({"id": VIDEO_ID, "uploader": "원본 업로더"})
        self.assertEqual(video["channel"], "원본 업로더")
        self.assertEqual(self.inspect(metadata(uploader="다른 이름"))["channel"], "테스트 채널")

    def test_unsafe_thumbnails_are_null_and_not_reconstructed(self):
        for thumbnail in (
            "http://i.ytimg.com/x.jpg", "https://evil.test/x.jpg",
            "https://i.ytimg.com.evil.test/x.jpg", "https://i.ytimg.com@evil.test/x.jpg",
            "https://user:secret@i.ytimg.com/x.jpg", "https://i.ytimg.com:443/x.jpg",
            "https://127.0.0.1/x.jpg", "data:image/png;base64,x",
            "https://www.youtube.com/redirect?q=https://evil.test",
            "https://i.ytimg.com/x.jpg\n", "https://i.ytimg.com/x.jpg%0d",
        ):
            with self.subTest(thumbnail=thumbnail):
                self.assertIsNone(self.inspect(metadata(thumbnail=thumbnail))["thumbnail_url"])

    def test_thumbnail_array_shape_is_supported(self):
        good = f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg"
        video = self.inspect(metadata(thumbnails=[{"url": good}, {"url": "http://evil.test/pic"}, None]))
        self.assertEqual(video["thumbnail_url"], good)

    def test_provider_id_must_match_requested_id(self):
        for payload in (metadata(video_id=OTHER_ID), metadata(video_id="bad"), {"title": "missing ID"}):
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    self.inspect(payload)

    def test_safe_flags_utf8_stdin_and_bounded_subprocess(self):
        with patch.object(explorer.subprocess, "run", return_value=provider_result(metadata())) as run:
            explorer.inspect_video(f"https://youtu.be/{VIDEO_ID}?si=do-not-forward")
        args, kwargs = run.call_args
        command = args[0]
        self.assertIsInstance(command, list)
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[command.index("-m") + 1], "yt_dlp")
        self.assertIn("-I", command)
        self.assertEqual(command[command.index("-X") + 1], "utf8")
        for flag in (
            "--ignore-config", "--no-plugin-dirs", "--no-js-runtimes",
            "--no-remote-components", "--no-cookies", "--no-cookies-from-browser",
            "--skip-download", "--simulate", "--no-playlist", "--dump-single-json",
            "--no-cache-dir", "--no-exec", "--no-mark-watched",
        ):
            self.assertIn(flag, command)
        self.assertEqual(command[-2:], ["--", URL])
        self.assertNotIn("do-not-forward", " ".join(command))
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["timeout"], 45)
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "replace")
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(kwargs["capture_output"])
        self.assertFalse(kwargs["check"])

    def test_windows_console_is_hidden(self):
        with patch.object(explorer, "_WINDOWS", True), patch.object(
            explorer.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True
        ), patch.object(explorer.subprocess, "run", return_value=provider_result(metadata())) as run:
            explorer.inspect_video(URL)
        self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)

    def test_provider_stderr_does_not_leak_into_warnings(self):
        secret = "WARNING: C:\\Users\\private\\token=secret-private-value"
        video = self.inspect(metadata(), stderr=secret)
        self.assertNotIn("secret-private-value", json.dumps(video))
        self.assertTrue(any("경고" in warning for warning in video["warnings"]))


class SearchTests(unittest.TestCase):
    def search(self, payload, **kwargs):
        with patch.object(explorer.subprocess, "run", return_value=provider_result(payload)) as run:
            videos = explorer.search_videos("영상 편집 기초", **kwargs)
        return videos, run

    def test_flat_playlist_entries_not_root_are_normalized(self):
        # This is the actual --flat-playlist --dump-single-json shape, not a
        # sequence of standalone --dump-json lines or one flat search URL.
        payload = {
            "_type": "playlist", "id": "영상 편집 기초",
            "entries": [
                {"_type": "url", "ie_key": "Youtube", "id": VIDEO_ID,
                 "url": URL, "title": "영상 편집", "duration": 90.5,
                 "view_count": 0, "thumbnails": [{"url": f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg"}]},
                {"_type": "url", "ie_key": "Youtube", "id": OTHER_ID,
                 "url": f"https://www.youtube.com/watch?v={OTHER_ID}", "title": "기초"},
            ],
        }
        videos, run = self.search(payload, limit=2)
        self.assertEqual([v["id"] for v in videos], [VIDEO_ID, OTHER_ID])
        self.assertEqual(videos[0]["view_count"], 0)
        self.assertIsNone(videos[1]["view_count"])
        self.assertIsNone(videos[1]["published_at"])
        self.assertEqual(videos[0]["collected_at"], videos[1]["collected_at"])
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertIn("--flat-playlist", command)
        self.assertEqual(command[command.index("--playlist-end") + 1], "2")
        self.assertEqual(command[-2:], ["--", "ytsearch2:영상 편집 기초"])
        self.assertTrue(all(any("YouTube 공개 검색" in w for w in v["warnings"]) for v in videos))

    def test_relevance_preserves_provider_order_not_view_order(self):
        videos, _ = self.search({"entries": [metadata(view_count=1), metadata(OTHER_ID, view_count=999)]})
        self.assertEqual([v["id"] for v in videos], [VIDEO_ID, OTHER_ID])
        self.assertTrue(any("수집 순서" in w for w in videos[0]["warnings"]))

    def test_views_sorts_only_retrieved_set_and_missing_is_last(self):
        videos, run = self.search({"entries": [
            metadata(), metadata(OTHER_ID, view_count=0), metadata(THIRD_ID, view_count=8),
        ]}, order="views", limit=3)
        self.assertEqual([v["id"] for v in videos], [THIRD_ID, OTHER_ID, VIDEO_ID])
        self.assertEqual(run.call_args.args[0][-1], "ytsearch3:영상 편집 기초")
        self.assertTrue(any("수집한 후보" in w and "조회수" in w for w in videos[0]["warnings"]))
        self.assertTrue(any("전체" in w and "아니" in w for w in videos[0]["warnings"]))

    def test_date_sorts_known_dates_stably_and_missing_is_last(self):
        videos, run = self.search({"entries": [
            metadata(), metadata(OTHER_ID, upload_date="20240301"), metadata(THIRD_ID, upload_date="20260301"),
        ]}, order="date", limit=3)
        self.assertEqual([v["id"] for v in videos], [THIRD_ID, OTHER_ID, VIDEO_ID])
        self.assertEqual(run.call_args.args[0][-1], "ytsearch3:영상 편집 기초")
        all_missing, _ = self.search({"entries": [metadata(OTHER_ID), metadata()]}, order="date")
        self.assertEqual([v["id"] for v in all_missing], [OTHER_ID, VIDEO_ID])
        self.assertTrue(any("알 수 없는" in w for w in all_missing[0]["warnings"]))

    def test_query_is_one_literal_argument_not_shell_or_url_interpolation(self):
        query = '--exec "touch HACKED"; & $(whoami) `id` %PATH% 한글'
        with patch.object(explorer.subprocess, "run", return_value=provider_result({"entries": []})) as run:
            self.assertEqual(explorer.search_videos(query, limit=2), [])
        self.assertEqual(run.call_args.args[0][-2:], ["--", "ytsearch2:" + query])
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(run.call_args.args[0].count("--exec"), 0)

    def test_clamps_limit_and_never_follows_search_entry_urls(self):
        entries = [metadata(f"{index:011d}", url="http://127.0.0.1/private") for index in range(20)]
        videos, run = self.search({"entries": entries}, limit=99)
        self.assertEqual(len(videos), 12)
        self.assertEqual(run.call_args.args[0][-1], "ytsearch12:영상 편집 기초")
        run.assert_called_once()
        self.assertTrue(all(v["url"].startswith("https://www.youtube.com/watch?v=") for v in videos))

    def test_duplicates_and_nonvideo_results_are_not_invented(self):
        videos, _ = self.search({"entries": [
            metadata(), metadata(), None,
            {"id": "UC-not-a-video", "url": "http://localhost"},
            {"_type": "playlist", "id": OTHER_ID, "entries": []},
            metadata(OTHER_ID),
        ]})
        self.assertEqual([v["id"] for v in videos], [VIDEO_ID, OTHER_ID])
        self.assertTrue(any("제외" in w for w in videos[0]["warnings"]))

    def test_valid_empty_is_empty_but_bad_extraction_shape_is_error(self):
        self.assertEqual(self.search({"_type": "playlist", "entries": []})[0], [])
        for payload in (
            {"_type": "url", "url": "ytsearch2:query"}, {},
            {"entries": None}, {"entries": {}}, [],
            {"entries": [None, {"id": "invalid"}]},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    self.search(payload)

    def test_invalid_search_options_are_rejected_before_subprocess(self):
        with patch.object(explorer.subprocess, "run") as run:
            for query in (None, "", "  ", "a\nquery", "a\x00b", "a\ud800", "a" * 201):
                with self.subTest(query=repr(query)):
                    with self.assertRaises(ValueError):
                        explorer.search_videos(query)
            for limit in (0, -1, True, 1.5, "3", None):
                with self.subTest(limit=limit):
                    with self.assertRaises(ValueError):
                        explorer.search_videos("valid", limit=limit)
            for order in ("trend", "country", "shorts", "views;id", None, []):
                with self.subTest(order=order):
                    with self.assertRaises(ValueError):
                        explorer.search_videos("valid", order=order)
            run.assert_not_called()


class ProviderFailureTests(unittest.TestCase):
    def test_timeout_is_safe_for_inspect_and_search(self):
        for action in (lambda: explorer.inspect_video(URL), lambda: explorer.search_videos("기초")):
            with patch.object(explorer.subprocess, "run", side_effect=subprocess.TimeoutExpired(
                cmd=["secret-path"], timeout=45, stderr=b"secret-value"
            )):
                with self.assertRaisesRegex(RuntimeError, "45") as error:
                    action()
                self.assertNotIn("secret", str(error.exception))

    def test_os_error_is_safe(self):
        with patch.object(explorer.subprocess, "run", side_effect=OSError("C:/private/token=secret")):
            with self.assertRaisesRegex(RuntimeError, "설치") as error:
                explorer.inspect_video(URL)
        self.assertNotIn("secret", str(error.exception))

    def test_provider_error_categories_do_not_echo_stderr(self):
        cases = (
            ("No module named yt_dlp", "설치"),
            ("Sign in to confirm you're not a bot", "계정"),
            ("This is a private video", "공개"),
            ("HTTP Error 429: Too Many Requests", "요청"),
            ("Unable to download webpage: connection failed", "네트워크"),
            ("unexpected upstream failure", "조회"),
        )
        for stderr, expected in cases:
            with self.subTest(stderr=stderr):
                result = provider_result({}, stderr=stderr + " C:/private/token=secret", returncode=1)
                with patch.object(explorer.subprocess, "run", return_value=result):
                    with self.assertRaisesRegex(RuntimeError, expected) as error:
                        explorer.inspect_video(URL)
                self.assertNotIn("secret", str(error.exception))

    def test_nonzero_exit_is_not_success_even_with_some_json(self):
        with patch.object(explorer.subprocess, "run", return_value=provider_result(metadata(), returncode=1)):
            with self.assertRaises(RuntimeError):
                explorer.inspect_video(URL)

    def test_invalid_json_payload_is_not_silently_an_empty_result(self):
        for stdout in ("", "{bad-json", "[1]", "null", "{\"id\":\"bad\"}\n{\"id\":\"also-bad\"}"):
            result = subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")
            with self.subTest(stdout=stdout), patch.object(explorer.subprocess, "run", return_value=result):
                with self.assertRaises(RuntimeError):
                    explorer.inspect_video(URL)


if __name__ == "__main__":
    unittest.main()
