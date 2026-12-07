import autoshift_test_env  # noqa: F401  (must stay first: isolates data dir)
import unittest
from unittest import mock

import requests

import shift


def _make_client():
    with mock.patch.object(
        shift.ShiftClient, "_ShiftClient__load_cookie", return_value=True
    ):
        return shift.ShiftClient()


def _response(request, status_code, body):
    r = requests.Response()
    r.status_code = status_code
    r._content = body.encode()
    r.url = request.url
    r.request = request
    return r


class ShiftClientUserAgentTest(unittest.TestCase):
    def test_session_does_not_send_python_requests_user_agent(self):
        client = _make_client()
        user_agent = client.client.headers["User-Agent"]
        self.assertEqual(user_agent, shift.USER_AGENT)
        self.assertNotIn("python-requests", user_agent)


class ShiftClientLoginHeadersTest(unittest.TestCase):
    """SHiFT answers GET /home with 403 unless Accept asks for text/html (#45)."""

    def test_login_page_request_accepts_html(self):
        client = _make_client()
        sent = []

        def fake_send(session, request, **kwargs):
            sent.append(request)
            # mimic SHiFT's load balancer rule
            if "text/html" not in request.headers.get("Accept", ""):
                return _response(request, 403, "<title>403 Forbidden</title>")
            if request.method == "GET":
                return _response(
                    request,
                    200,
                    '<html><head><meta name="csrf-token" content="tok">'
                    "</head></html>",
                )
            return _response(request, 200, "ok")

        with mock.patch.object(requests.Session, "send", fake_send):
            r = client._ShiftClient__login("user@example.com", "pw")

        self.assertIsNotNone(r, "login stopped before posting credentials")
        get_home = sent[0]
        self.assertEqual(get_home.method, "GET")
        self.assertTrue(get_home.url.endswith("/home"))
        self.assertIn("text/html", get_home.headers["Accept"])
        self.assertIn("Accept-Language", get_home.headers)
        self.assertEqual(get_home.headers["User-Agent"], shift.USER_AGENT)
        post = sent[1]
        self.assertEqual(post.method, "POST")
        self.assertTrue(post.url.endswith("/sessions"))
        self.assertIn("authenticity_token=tok", post.body)

    def test_blocked_login_page_logs_http_status(self):
        client = _make_client()

        def fake_send(session, request, **kwargs):
            return _response(request, 403, "<title>403 Forbidden</title>")

        with mock.patch.object(requests.Session, "send", fake_send):
            with self.assertLogs(shift._L, level="ERROR") as logs:
                r = client._ShiftClient__login("user@example.com", "pw")

        self.assertIsNone(r)
        self.assertTrue(any("HTTP 403" in line for line in logs.output), logs.output)


if __name__ == "__main__":
    unittest.main()
