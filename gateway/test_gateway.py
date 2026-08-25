import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import GatewayHandler, ReusableHTTPServer


class UpstreamHandler(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.__class__.received.append((self.path, self.headers.get("Authorization"), self.headers.get("Host"), self.rfile.read(length)))
        body = b'{"data":[{"id":"test-model"}]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), UpstreamHandler)
        cls.upstream_thread = threading.Thread(target=cls.upstream.serve_forever, daemon=True)
        cls.upstream_thread.start()
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.config_path = os.path.join(cls.temp_dir.name, "config.json")
        with open(cls.config_path, "w", encoding="utf-8") as file:
            json.dump({"base_url": f"http://127.0.0.1:{cls.upstream.server_port}/v1", "api_key": "server-secret", "access_key": "client-secret", "allowed_origins": ["https://allowed.example"]}, file)
        os.environ["GATEWAY_CONFIG"] = cls.config_path
        cls.gateway = ReusableHTTPServer(("127.0.0.1", 0), GatewayHandler)
        cls.gateway_thread = threading.Thread(target=cls.gateway.serve_forever, daemon=True)
        cls.gateway_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.gateway.shutdown()
        cls.gateway.server_close()
        cls.upstream.shutdown()
        cls.upstream.server_close()
        cls.temp_dir.cleanup()
        os.environ.pop("GATEWAY_CONFIG", None)

    def test_gateway_replaces_browser_auth_and_forwards_path(self):
        request = Request(
            f"http://127.0.0.1:{self.gateway.server_port}/v1/models",
            data=b"{}",
            method="POST",
            headers={"Origin": "https://allowed.example", "Authorization": "Bearer client-secret", "Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "https://allowed.example")
        self.assertEqual(UpstreamHandler.received[-1][0], "/v1/models")
        self.assertEqual(UpstreamHandler.received[-1][1], "Bearer server-secret")
        self.assertEqual(UpstreamHandler.received[-1][2], f"127.0.0.1:{self.upstream.server_port}")

    def test_gateway_rejects_invalid_access_key(self):
        request = Request(
            f"http://127.0.0.1:{self.gateway.server_port}/v1/models",
            data=b"{}",
            method="POST",
            headers={"Authorization": "Bearer wrong-key", "Content-Type": "application/json"},
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(request)
        self.assertEqual(context.exception.code, 401)
        context.exception.close()

    def test_gateway_rejects_unknown_origin(self):
        request = Request(f"http://127.0.0.1:{self.gateway.server_port}/v1/models", method="POST", headers={"Origin": "https://blocked.example"})
        with self.assertRaises(HTTPError) as context:
            urlopen(request)
        self.assertEqual(context.exception.code, 403)
        context.exception.close()


if __name__ == "__main__":
    unittest.main()
