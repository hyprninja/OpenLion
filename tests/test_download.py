"""openlion/download.py, against made-up HTTPS answers (no network)."""
import http.client
import io
import json
import os
import ssl
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest import mock

import certifi

from openlion import download


class Socket:
    """Enough of a socket for http.client to read one prepared answer from."""

    def __init__(self, raw):
        self.raw = raw

    def makefile(self, *_):
        return io.BytesIO(self.raw)


def answer(body=b"", status="200 OK", length=None, **headers):
    lines = [f"HTTP/1.1 {status}", f"Content-Length: {len(body) if length is None else length}"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + body


class Server:
    """Stands in for every https server: {url: raw answer or exception}. Records the requests."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def https_open(self, req):
        self.requests.append(req)
        raw = self.answers[req.full_url]
        if isinstance(raw, Exception):
            raise raw
        response = http.client.HTTPResponse(Socket(raw))
        response.begin()
        response.url, response.msg = req.full_url, response.reason
        return response


class Download(unittest.TestCase):
    URL = "https://data.example/list.json"

    def serve(self, answers):
        server = Server(answers)
        patch = mock.patch.object(urllib.request.HTTPSHandler, "https_open", server.https_open)
        patch.start()
        self.addCleanup(patch.stop)
        return server

    def test_json_with_parameters(self):
        server = self.serve({self.URL + "?where=a%3D1&f=json": answer('{"name": "Tāmaki"}'.encode())})
        self.assertEqual(download.fetch_json(self.URL, {"where": "a=1", "f": "json"}), {"name": "Tāmaki"})
        self.assertEqual(server.requests[0].get_header("User-agent"), download.USER_AGENT)
        self.assertEqual(server.requests[0].get_method(), "GET")

    def test_body_is_posted_as_json(self):
        server = self.serve({self.URL: answer(b"[]")})
        self.assertEqual(download.fetch_json(self.URL, body={"size": 5}), [])
        self.assertEqual(server.requests[0].get_method(), "POST")
        self.assertEqual(json.loads(server.requests[0].data), {"size": 5})

    def test_empty_answer(self):
        self.serve({self.URL: answer(b"")})
        self.assertEqual(download.fetch(self.URL), b"")

    def test_only_https_to_the_hosts_asked_for(self):
        server = self.serve({})
        for url, hosts in (("http://data.example/a", None), ("file:///etc/hosts", None),
                           ("https://other.example/a", ["data.example"])):
            with self.subTest(url), self.assertRaisesRegex(download.DownloadError, "refusing"):
                download.fetch(url, hosts=hosts)
        self.assertEqual(server.requests, [])

    def test_redirects_stay_on_the_hosts(self):
        for to in ("https://evil.example/x", "http://data.example/x"):
            with self.subTest(to):
                server = self.serve({self.URL: answer(status="302 Found", Location=to)})
                with self.assertRaisesRegex(download.DownloadError, "refusing"):
                    download.fetch(self.URL)
                self.assertEqual(len(server.requests), 1)       # the other address was never asked
        self.serve({self.URL: answer(status="302 Found", Location="https://files.example/x"),
                    "https://files.example/x": answer(b"ok")})
        self.assertEqual(download.fetch(self.URL, hosts=["data.example", "FILES.example"]), b"ok")

    def test_too_big(self):
        self.serve({self.URL: answer(b"x" * 101)})
        with self.assertRaisesRegex(download.DownloadError, "bigger"):
            download.fetch(self.URL, limit=100)
        self.assertEqual(len(download.fetch(self.URL, limit=101)), 101)

    def test_cut_short(self):
        self.serve({self.URL: answer(b"[1, 2]", length=5000)})
        with self.assertRaisesRegex(download.DownloadError, "cut short"):
            download.fetch(self.URL)

    def test_server_error_and_timeout_are_passed_on(self):
        self.serve({self.URL: answer(status="500 Internal Server Error")})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            download.fetch(self.URL)
        caught.exception.close()
        self.serve({self.URL: TimeoutError("timed out")})
        with self.assertRaises(OSError):
            download.fetch(self.URL)

    def test_a_file_appears_only_when_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "zones.geojson")
            self.serve({self.URL: answer(b"half", length=8)})
            with self.assertRaises(download.DownloadError):
                download.save(self.URL, path)
            self.assertFalse(os.path.exists(path))
            self.serve({self.URL: answer(b"complete")})
            download.save(self.URL, path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"complete")
            self.assertEqual(os.listdir(folder), ["zones.geojson"])

    def test_certificates_are_checked_against_certifi_too(self):
        mine = ssl.create_default_context(cafile=certifi.where()).get_ca_certs(binary_form=True)
        context = download._certificates()
        self.assertLessEqual(set(mine), set(context.get_ca_certs(binary_form=True)))
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)


if __name__ == "__main__":
    unittest.main()
