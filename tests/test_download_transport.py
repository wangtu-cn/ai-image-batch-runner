"""Exercise the downloader without connecting to the network."""
import io
import json
from pathlib import Path
import socket
import sys
import unittest
import urllib.request
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/ai-image-batch-runner/scripts"))

import image_delivery as delivery


def address(ip):
    return (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))


class DownloadTransportTests(unittest.TestCase):
    def test_url_and_redirect_checks(self):
        with patch("socket.getaddrinfo", return_value=[address("127.0.0.1")]):
            for url in ("file:///tmp/image", "http://files.example/img", "https://localhost/",
                        "https://user@files.example/", "https://files.example/img"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    delivery.check_download_url(url)
            request = urllib.request.Request("https://example.org/image")
            with self.assertRaises(ValueError):
                delivery.DownloadRedirect().redirect_request(
                    request, None, 302, "Moved", {}, "https://files.example/img"
                )

    def test_mixed_dns_does_not_reach_transport(self):
        addresses = [address("93.184.216.34"), address("10.0.0.1")]
        with patch("socket.getaddrinfo", return_value=addresses), patch("urllib.request.build_opener") as build:
            with self.assertRaises(ValueError):
                delivery.open_download("https://files.example/img", 1)
            build.assert_not_called()

    def test_separate_request_with_signed_query_intact(self):
        link = "https://files.example/image?sig=mock%2Bvalue%3D&expires=456"
        headers = {"X-Image-Delivery": "cos", "X-Image-Gateway-Request-ID": "igw_" + "a" * 32}
        api = io.BytesIO(json.dumps({"data": [{"url": link}]}).encode())
        api.headers = headers
        req = urllib.request.Request("https://example.org/api", data=b"{}")
        req.add_unredirected_header("Authorization", "Bearer mock-only")
        result = {}
        with patch("urllib.request.urlopen", return_value=api), \
                patch("socket.getaddrinfo", return_value=[address("93.184.216.34")]), \
                patch("urllib.request.OpenerDirector.open", return_value=io.BytesIO(b"fixture")) as get, \
                patch("image_delivery.validate_image_bytes"):
            self.assertEqual(delivery.request_image(req, 5, "png", result), b"fixture")
        get.assert_called_once_with(link, timeout=180)
        self.assertTrue(result["cos_delivery"])
        self.assertEqual(result["gateway_request_id"], headers["X-Image-Gateway-Request-ID"])
        self.assertNotIn("mock", json.dumps(result))

    def test_malformed_url_does_not_leak(self):
        result = {}
        with self.assertRaises(RuntimeError) as caught:
            delivery.download_image("https://[invalid/image?sig=private", "png", result)
        self.assertNotIn("private", str(caught.exception))
        self.assertEqual(result["download_attempts"], 1)


if __name__ == "__main__":
    unittest.main()
