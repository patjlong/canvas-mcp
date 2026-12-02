import io
import json
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

from support import IsolatedEnv
import canvas as cv


class FakeResp:
    def __init__(self, body, link=""):
        self._body = body if isinstance(body, bytes) else body.encode("utf-8")
        self.headers = {"Link": link}

    def read(self, n=-1):
        if n is None or n < 0:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:n], self._body[n:]
        return data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(url, code, reason):
    return urllib.error.HTTPError(url, code, reason, None, io.BytesIO(b""))


class ApiTests(IsolatedEnv):
    def test_pagination_and_bearer_header(self):
        cfg = cv.load_config()
        seen = []
        pages = [
            (json.dumps([{"id": 1}]),
             '<https://canvas.example.edu/api/v1/courses?page=2>; rel="next"'),
            (json.dumps([{"id": 2}]), ""),
        ]

        def urlopen(req, timeout=60):
            seen.append(req)
            body, link = pages.pop(0)
            return FakeResp(body, link)

        with patch("urllib.request.OpenerDirector.open", side_effect=urlopen):
            rows = cv.api_get(cfg, "courses", {"per_page": 1})
        self.assertEqual(rows, [{"id": 1}, {"id": 2}])
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer test-token")
        self.assertEqual(seen[0].full_url,
                         "https://canvas.example.edu/api/v1/courses?per_page=1")
        self.assertIn("page=2", seen[1].full_url)

    def test_rate_limit_retries_then_succeeds(self):
        cfg = cv.load_config()
        calls = {"n": 0}

        def urlopen(req, timeout=60):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http_error(req.full_url, 403, "Rate Limit Exceeded")
            return FakeResp(json.dumps({"ok": True}))

        with patch("urllib.request.OpenerDirector.open", side_effect=urlopen), patch("canvas.time.sleep"):
            data, _link = cv.api_raw(cfg, "users/self/profile")
        self.assertEqual(data, {"ok": True})
        self.assertEqual(calls["n"], 2)

    def test_safe_get_swallows_404(self):
        cfg = cv.load_config()

        def urlopen(req, timeout=60):
            raise http_error(req.full_url, 404, "Not Found")

        with patch("urllib.request.OpenerDirector.open", side_effect=urlopen):
            self.assertEqual(cv.api_get_safe(cfg, "courses/1/pages"), [])

    def test_presigned_download_skips_authorization_header(self):
        cfg = cv.load_config()
        dest = self.root / "widget.bin"
        seen = []

        def urlopen(req, timeout=60):
            seen.append(req)
            return FakeResp(b"hello-widget")

        with patch("urllib.request.OpenerDirector.open", side_effect=urlopen):
            cv.download_url(
                "https://files.example.com/widget?verifier=abc", dest, cfg)
        self.assertEqual(dest.read_bytes(), b"hello-widget")
        self.assertIsNone(seen[0].get_header("Authorization"))

    def test_plain_download_sends_authorization_header(self):
        cfg = cv.load_config()
        dest = self.root / "notes.bin"
        seen = []

        def urlopen(req, timeout=60):
            seen.append(req)
            return FakeResp(b"notes")

        with patch("urllib.request.OpenerDirector.open", side_effect=urlopen):
            cv.download_url("https://canvas.example.edu/files/9/download", dest, cfg)
        self.assertEqual(seen[0].get_header("Authorization"), "Bearer test-token")

    def test_external_pagination_stops_before_sending_a_request(self):
        cfg = cv.load_config()
        link = '<https://files.example.com/page2>; rel="next"'
        with patch("urllib.request.OpenerDirector.open", return_value=FakeResp("[]", link)) as send:
            with self.assertRaisesRegex(ValueError, "changed origin"):
                cv.api_get(cfg, "courses")
        send.assert_called_once()

    def test_external_redirects_never_forward_canvas_authorization(self):
        req = urllib.request.Request("https://canvas.example.edu/files/9/download",
                                     headers={"Authorization": "Bearer test-token"})
        external = "https://files.example.com/widget"
        with self.assertRaisesRegex(ValueError, "changed origin"):
            cv._CanvasRedirects(False).redirect_request(req, None, 302, "Found", {}, external)
        redirected = cv._CanvasRedirects(True).redirect_request(req, None, 302, "Found", {}, external)
        self.assertEqual(redirected.get_method(), "GET")
        self.assertIsNone(redirected.get_header("Authorization"))

    def test_failed_external_download_never_retries_with_token(self):
        cfg = cv.load_config()
        url = "https://files.example.com/widget"
        with patch("urllib.request.OpenerDirector.open",
                   side_effect=http_error(url, 403, "Forbidden")) as send:
            with self.assertRaises(urllib.error.HTTPError):
                cv.download_url(url, self.root / "widget.bin", cfg)
        send.assert_called_once()
        self.assertIsNone(send.call_args.args[0].get_header("Authorization"))

    def test_conversation_get_disables_mark_as_read(self):
        cfg = cv.load_config()
        with patch("urllib.request.OpenerDirector.open", return_value=FakeResp("{}")) as send:
            cv.api_get(cfg, "conversations/12", {"auto_mark_as_read": "true", "scope": "unread"})
        req = send.call_args.args[0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
        self.assertEqual(query, {"auto_mark_as_read": ["false"], "scope": ["unread"]})
