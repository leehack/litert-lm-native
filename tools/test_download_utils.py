from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import json
import socketserver
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from email.message import Message
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import download_utils as downloads
import fetch_litert_lm_asr_smoke_assets as assets

PAYLOAD = b"verified model bytes"


class _LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = False

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class DownloadHTTPTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.responses = []
        self._lock = threading.Lock()
        self._request_recorded = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._handlers = set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                with outer._request_recorded:
                    outer._handlers.add(threading.current_thread())
                    outer.requests.append(self.path)
                    item = (
                        outer.responses.pop(0)
                        if outer.responses
                        else {"status": 503, "headers": {"Retry-After": "0"}}
                    )
                    outer._request_recorded.notify_all()
                if item.get("slow_headers"):
                    try:
                        stream = b"HTTP/1.1 200 OK\r\n" + b"X-Slow: 0\r\n" * 120
                        for byte in stream:
                            if outer._stop.is_set():
                                break
                            self.connection.sendall(bytes([byte]))
                            if outer._stop.wait(0.025):
                                break
                    except OSError:
                        pass
                    return
                if outer._stop.wait(item.get("header_stall", 0)):
                    return
                status = item.get("status", 200)
                self.send_response(status)
                for name, value in item.get("headers", {}).items():
                    self.send_header(name, value)
                body = item.get("body", PAYLOAD if status == 200 else b"")
                self.send_header("Content-Length", str(item.get("length", len(body))))
                try:
                    self.end_headers()
                    if outer._stop.wait(item.get("stall", 0)):
                        return
                    if item.get("drip"):
                        for byte in body:
                            self.wfile.write(bytes([byte]))
                            self.wfile.flush()
                            if outer._stop.wait(item["drip"]):
                                break
                    else:
                        self.wfile.write(body)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

            def log_message(self, *args):
                pass

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server = _LocalHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        thread.start()
        self.addCleanup(self._close_server)
        self.root = Path(self.temp.name)
        self.url = (
            f"http://127.0.0.1:{self.server.server_port}/asset?signature=DO-NOT-LOG"
        )
        self.path = self.root / "model.tflite"

    def _close_server(self):
        self._stop.set()
        self.server.shutdown()
        # server_close joins request threads, so bound the wait for teardown bugs.
        closer = threading.Thread(target=self.server.server_close, daemon=True)
        closer.start()
        closer.join(timeout=2.0)
        self.assertFalse(closer.is_alive(), "HTTP server did not close")
        with self._lock:
            self.assertFalse(
                any(handler.is_alive() for handler in self._handlers),
                "HTTP request handler survived server close",
            )

    def wait_for_requests(self, expected: int, timeout: float = 0.5) -> int:
        with self._request_recorded:
            self._request_recorded.wait_for(
                lambda: len(self.requests) >= expected, timeout=timeout
            )
            return len(self.requests)

    def download(self, **kwargs):
        downloads.download_to_path(
            self.url,
            self.path,
            headers={},
            label="model.tflite",
            expected_sha256=hashlib.sha256(PAYLOAD).hexdigest(),
            **kwargs,
        )

    def test_actual_asr_call_retries_429_then_verifies_and_reuses_cache(self):
        self.responses = [{"status": 429, "headers": {"Retry-After": "0"}}, {}]
        asset = assets.Asset(
            "model.tflite", self.url, hashlib.sha256(PAYLOAD).hexdigest()
        )
        assets.fetch_asset(asset, self.root)
        assets.fetch_asset(asset, self.root)
        self.assertEqual(self.wait_for_requests(2), 2)
        self.assertEqual(self.path.read_bytes(), PAYLOAD)
        self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_actual_asr_exhausts_exactly_three_attempts(self):
        self.responses = [{"status": 429, "headers": {"Retry-After": "0"}}] * 3
        asset = assets.Asset(
            "model.tflite", self.url, hashlib.sha256(PAYLOAD).hexdigest()
        )
        with self.assertRaisesRegex(RuntimeError, "retry budget exhausted"):
            assets.fetch_asset(asset, self.root)
        self.assertEqual(self.wait_for_requests(3), 3)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_actual_asr_configured_deadline_kills_slow_headers(self):
        self.responses = [{"slow_headers": True}]
        asset = assets.Asset(
            "model.tflite", self.url, hashlib.sha256(PAYLOAD).hexdigest()
        )
        original = downloads.download_to_path
        observed = []

        def shorter_test_budget(url, path, **options):
            observed.append(dict(options))
            self.assertEqual(options["attempts"], 3)
            self.assertEqual(options["timeout_seconds"], 30)
            self.assertEqual(options["deadline_seconds"], 300)
            self.assertEqual(options["expected_sha256"], asset.sha256)
            # Scale time only after validating the production configuration;
            # the same ASR -> downloader -> supervised worker path remains real.
            options["timeout_seconds"] = 0.2
            options["deadline_seconds"] = 2.0
            return original(url, path, **options)

        started = time.monotonic()
        with patch.object(
            assets, "download_to_path", side_effect=shorter_test_budget
        ), self.assertRaisesRegex(RuntimeError, "deadline"):
            assets.fetch_asset(asset, self.root)
        self.assertEqual(len(observed), 1)
        self.assertEqual(self.wait_for_requests(1), 1)
        self.assertLess(time.monotonic() - started, 4.0)
        self.assertEqual(list(self.root.iterdir()), [])
        time.sleep(0.2)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_exhausted_attempts_and_permanent_error_are_safe(self):
        for status, count in (
            (429, 3),
            (500, 3),
            (502, 3),
            (503, 3),
            (504, 3),
            (404, 1),
            (403, 1),
            (501, 1),
        ):
            with self.subTest(status=status):
                with self._lock:
                    self.requests.clear()
                self.responses = [
                    {"status": status, "headers": {"Retry-After": "0"}}
                ] * count
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr), self.assertRaises(
                    RuntimeError
                ) as raised:
                    self.download()
                self.assertEqual(self.wait_for_requests(count), count)
                self.assertNotIn(
                    "DO-NOT-LOG", stderr.getvalue() + str(raised.exception)
                )
                self.assertIsNone(raised.exception.__cause__)
                self.assertFalse(self.path.exists())
                self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_checksum_failure_does_not_retry_or_replace_existing_file(self):
        self.path.write_bytes(b"old corrupt cache")
        self.responses = [{"body": b"wrong checksum"}]
        with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
            self.download()
        self.assertEqual(self.wait_for_requests(1), 1)
        self.assertEqual(self.path.read_bytes(), b"old corrupt cache")
        self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_actual_asr_worker_rejects_checksum_failure_without_retry(self):
        self.path.write_bytes(b"corrupt cache")
        self.responses = [{"body": b"wrong checksum"}]
        asset = assets.Asset(
            "model.tflite", self.url, hashlib.sha256(PAYLOAD).hexdigest()
        )
        with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
            assets.fetch_asset(asset, self.root)
        self.assertEqual(self.wait_for_requests(1), 1)
        self.assertEqual(self.path.read_bytes(), b"corrupt cache")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_truncated_download_retries_from_empty_partial(self):
        self.responses = [{"body": b"cut", "length": len(PAYLOAD)}, {}]
        with patch.object(downloads.time, "sleep"):
            self.download()
        self.assertEqual(self.wait_for_requests(2), 2)
        self.assertEqual(self.path.read_bytes(), PAYLOAD)
        self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_truncated_exhaustion_cleans_partial_and_preserves_cache(self):
        self.path.write_bytes(b"existing")
        self.path.with_name("model.tflite.part").write_bytes(b"stale partial")
        self.responses = [{"body": b"cut", "length": len(PAYLOAD)}] * 2
        with patch.object(downloads.time, "sleep"), self.assertRaises(RuntimeError):
            self.download(attempts=2)
        self.assertEqual(self.path.read_bytes(), b"existing")
        self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_retry_after_cannot_exceed_total_budget(self):
        self.responses = [{"status": 429, "headers": {"Retry-After": "999999999"}}]
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            self.download(deadline_seconds=2.0)
        self.assertEqual(self.wait_for_requests(1), 1)

    def test_socket_stall_and_drip_are_bounded_by_deadline(self):
        for response in ({"stall": 4.0}, {"drip": 0.25}):
            with self.subTest(response=response):
                with self._lock:
                    self.requests.clear()
                self.responses = [response]
                started = time.monotonic()
                with self.assertRaises(RuntimeError):
                    self.download(timeout_seconds=0.5, deadline_seconds=2.0, attempts=1)
                self.assertEqual(self.wait_for_requests(1), 1)
                self.assertLess(time.monotonic() - started, 4.5)
                self.assertFalse(self.path.exists())
                self.assertFalse(self.path.with_name("model.tflite.part").exists())

    def test_initial_response_socket_timeout_is_independent_of_total_deadline(self):
        self.responses = [{"header_stall": 0.5}]
        with self.assertRaisesRegex(RuntimeError, "transport failure"):
            self.download(timeout_seconds=0.1, deadline_seconds=3, attempts=1)
        self.assertEqual(self.wait_for_requests(1), 1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_parent_rejects_overdue_worker_success_without_promoting(self):
        self.path.write_bytes(b"existing cache")

        def completed_worker(command, **kwargs):
            request = json.loads(kwargs["input"])
            staged = Path(request["path"])
            self.assertNotEqual(staged, self.path)
            staged.write_bytes(PAYLOAD)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with patch.object(
            downloads.subprocess, "run", side_effect=completed_worker
        ), patch.object(
            downloads.time, "monotonic", side_effect=[0.0, 0.1, 6.0]
        ), self.assertRaisesRegex(
            RuntimeError, "deadline"
        ):
            self.download(deadline_seconds=5)
        self.assertEqual(self.path.read_bytes(), b"existing cache")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_slow_headers_are_killed_before_promotion_and_leave_no_worker_files(self):
        self.responses = [{"slow_headers": True}]
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            self.download(timeout_seconds=0.2, deadline_seconds=2.0)
        self.assertEqual(self.wait_for_requests(1), 1)
        self.assertLess(time.monotonic() - started, 4.0)
        self.assertEqual(list(self.root.iterdir()), [])
        # No abandoned child may later finish and promote its output.
        time.sleep(0.2)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_redirect_header_stall_is_inside_the_same_deadline(self):
        self.responses = [
            {"status": 302, "headers": {"Location": "/redirected"}},
            {"slow_headers": True},
        ]
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            self.download(timeout_seconds=0.2, deadline_seconds=2.0)
        self.assertEqual(self.wait_for_requests(2), 2)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_fetch_json_shared_retry_preserves_shape_and_sanitizes_permanent_failure(
        self,
    ):
        self.responses = [
            {"status": 503, "headers": {"Retry-After": "0"}},
            {"body": b'{"ok": true}'},
        ]
        self.assertEqual(downloads.fetch_json(self.url, headers={}), {"ok": True})
        self.responses = [{"status": 401}]
        with self.assertRaises(RuntimeError) as raised:
            downloads.fetch_json(self.url, headers={})
        self.assertNotIn("DO-NOT-LOG", str(raised.exception))


class RetryHeaderTest(unittest.TestCase):
    def delay(self, value):
        headers = Message()
        headers["Retry-After"] = value
        error = urllib.error.HTTPError(
            "https://secret.invalid/signed", 429, "bad", headers, None
        )
        try:
            with patch.object(downloads.time, "time", return_value=1000):
                return downloads._retry_delay(error, 2)
        finally:
            error.close()

    def test_retry_budget_never_sleeps_past_deadline(self):
        headers = Message()
        headers["Retry-After"] = "999999"
        error = urllib.error.HTTPError(
            "https://secret.invalid", 429, "bad", headers, None
        )

        def operation():
            raise error

        with patch.object(downloads.time, "sleep") as sleep, self.assertRaisesRegex(
            RuntimeError, "deadline"
        ):
            downloads._with_retries(
                operation,
                description="asset",
                attempts=3,
                deadline=time.monotonic() + 0.5,
            )
        sleep.assert_not_called()

    def test_shared_urlerror_retries_and_suppresses_signed_url_exception(self):
        errors = [
            urllib.error.URLError("https://host.invalid/?signature=DO-NOT-LOG")
            for _ in range(3)
        ]
        stderr = io.StringIO()
        with patch.object(
            downloads.urllib.request, "urlopen", side_effect=errors
        ) as opener, patch.object(downloads.time, "sleep"), contextlib.redirect_stderr(
            stderr
        ), self.assertRaises(
            RuntimeError
        ) as raised:
            downloads.fetch_json(
                "https://host.invalid/?signature=DO-NOT-LOG", headers={}
            )
        self.assertEqual(opener.call_count, 3)
        self.assertNotIn("DO-NOT-LOG", stderr.getvalue() + str(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)
        self.assertIsNone(raised.exception.__cause__)

    def test_network_oserror_retries_but_local_disk_error_does_not(self):
        for number, expected in ((errno.ENETUNREACH, 2), (errno.ENOSPC, 1)):
            operation = unittest.mock.Mock(
                side_effect=[OSError(number, "private details"), "ok"]
            )
            with patch.object(downloads.time, "sleep"):
                if expected == 2:
                    self.assertEqual(
                        downloads._with_retries(
                            operation, description="asset", attempts=2
                        ),
                        "ok",
                    )
                else:
                    with self.assertRaises(OSError):
                        downloads._with_retries(
                            operation, description="asset", attempts=2
                        )
            self.assertEqual(operation.call_count, expected)

    def test_bounded_seconds_dates_and_malformed_headers(self):
        for value, expected in (
            ("0", 2),
            ("1", 2),
            ("5", 5),
            ("999999999", 30),
            ("-1", 2),
            ("NaN", 2),
            ("inf", 2),
            ("1e100000", 2),
            ("9" * 200, 2),
            ("malformed", 2),
            ("１２", 2),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.delay(value), expected)
        self.assertEqual(
            self.delay(format_datetime(datetime.fromtimestamp(1007, timezone.utc))), 7
        )
        self.assertEqual(
            self.delay(format_datetime(datetime.fromtimestamp(999, timezone.utc))), 2
        )
        self.assertEqual(
            self.delay(format_datetime(datetime.fromtimestamp(999999, timezone.utc))),
            30,
        )


if __name__ == "__main__":
    unittest.main()
