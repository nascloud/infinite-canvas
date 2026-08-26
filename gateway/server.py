from __future__ import annotations

import json
import os
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
DROP_REQUEST_HEADERS = HOP_BY_HOP_HEADERS | {"authorization", "host", "x-api-key", "api-key", "x-goog-api-key"}
CLIENT_KEY_HEADERS = ("x-api-key", "api-key", "x-goog-api-key")
COPY_RESPONSE_HEADERS = {
    "accept-ranges",
    "cache-control",
    "content-disposition",
    "content-encoding",
    "content-length",
    "content-range",
    "content-type",
    "etag",
    "last-modified",
    "location",
    "retry-after",
}


class GatewayError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def config_path() -> Path:
    return Path(os.environ.get("GATEWAY_CONFIG", "/data/config.json"))


def load_config() -> dict:
    path = config_path()
    if not path.is_file():
        raise GatewayError(503, "gateway config is missing")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GatewayError(503, "gateway config is invalid") from error
    if not isinstance(data, dict):
        raise GatewayError(503, "gateway config must be an object")

    base_url = str(os.environ.get("UPSTREAM_BASE_URL", data.get("base_url", ""))).strip()
    api_key = os.environ.get("UPSTREAM_API_KEY", data.get("api_key", ""))
    access_key = str(os.environ.get("GATEWAY_ACCESS_KEY", data.get("access_key", ""))).strip()
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise GatewayError(503, "gateway upstream base_url is not configured")
    if not access_key:
        raise GatewayError(503, "gateway access_key is not configured")

    raw_headers = data.get("headers", {})
    headers = {str(key): str(value) for key, value in raw_headers.items()} if isinstance(raw_headers, dict) else {}
    raw_origins = data.get("allowed_origins", [])
    allowed_origins = {str(origin).strip().rstrip("/") for origin in raw_origins if str(origin).strip()} if isinstance(raw_origins, list) else set()
    return {"base_url": base_url, "api_key": str(api_key), "access_key": access_key, "headers": headers, "allowed_origins": allowed_origins}


def upstream_url(base_url: str, path: str, query: str) -> str:
    request_path = path if path.startswith("/") else f"/{path}"
    base = base_url.rstrip("/")
    if base.lower().endswith("/v1") and request_path.lower().startswith("/v1"):
        request_path = request_path[3:] or "/"
    return f"{base}{request_path}{f'?{query}' if query else ''}"


def same_origin(handler: BaseHTTPRequestHandler, origin: str) -> bool:
    host = handler.headers.get("Host", "").strip()
    scheme = handler.headers.get("X-Forwarded-Proto", "http").split(",", 1)[0].strip()
    return origin.rstrip("/") == f"{scheme}://{host}".rstrip("/")


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_OPTIONS(self):
        config = self._optional_config()
        if not self._check_origin(config):
            return
        self.send_response(204)
        self._send_cors_headers(config)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Accept, X-Requested-With, X-API-Key, Api-Key, X-Goog-Api-Key")
        self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Range")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._handle_request()

    def do_POST(self):
        self._handle_request()

    def do_PUT(self):
        self._handle_request()

    def do_PATCH(self):
        self._handle_request()

    def do_DELETE(self):
        self._handle_request()

    def _handle_request(self):
        if urlsplit(self.path).path == "/health":
            try:
                load_config()
            except GatewayError:
                self._write_json(503, {"ok": False, "configured": False})
            else:
                self._write_json(200, {"ok": True, "configured": True})
            return
        try:
            config = load_config()
            if not self._check_origin(config):
                return
            if not self._authenticate(config):
                return
            body = self._read_body()
            headers = self._forward_headers(config, len(body))
            request = Request(
                upstream_url(config["base_url"], urlsplit(self.path).path, urlsplit(self.path).query),
                data=body or None,
                headers=headers,
                method=self.command,
            )
            with urlopen(request, timeout=float(os.environ.get("UPSTREAM_TIMEOUT_SECONDS", "900"))) as response:
                self._write_upstream(response, response.status, config)
        except HTTPError as error:
            self._write_upstream(error, error.code, config if "config" in locals() else None)
        except GatewayError as error:
            self._write_json(error.status, {"error": {"message": str(error)}})
        except (OSError, URLError, TimeoutError) as error:
            self._write_json(502, {"error": {"message": f"upstream request failed: {error}"}})

    def _optional_config(self):
        try:
            return load_config()
        except GatewayError:
            return {"allowed_origins": set()}

    def _check_origin(self, config: dict) -> bool:
        origin = self.headers.get("Origin", "").strip().rstrip("/")
        if not origin:
            return True
        allowed = origin in config.get("allowed_origins", set()) or "*" in config.get("allowed_origins", set())
        if not (same_origin(self, origin) or allowed):
            self._write_json(403, {"error": {"message": "origin is not allowed"}})
            return False
        return True

    def _authenticate(self, config: dict) -> bool:
        authorization = self.headers.get("Authorization", "").strip()
        candidate = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
        if not candidate:
            for header in CLIENT_KEY_HEADERS:
                candidate = self.headers.get(header, "").strip()
                if candidate:
                    break
        if compare_digest(candidate, config["access_key"]):
            return True
        self._write_json(401, {"error": {"message": "gateway access key is invalid"}}, {"WWW-Authenticate": "Bearer"})
        return False

    def _send_cors_headers(self, config: dict | None):
        origin = self.headers.get("Origin", "").strip().rstrip("/")
        if not origin:
            return
        allowed = config and (same_origin(self, origin) or origin in config.get("allowed_origins", set()) or "*" in config.get("allowed_origins", set()))
        if allowed:
            self.send_header("Access-Control-Allow-Origin", "*" if "*" in config.get("allowed_origins", set()) and not same_origin(self, origin) else origin)
            self.send_header("Vary", "Origin")

    def _read_body(self) -> bytes:
        try:
            max_bytes = int(os.environ.get("MAX_BODY_BYTES", str(100 * 1024 * 1024)))
        except ValueError as error:
            raise GatewayError(500, "MAX_BODY_BYTES is invalid") from error
        transfer_encoding = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in transfer_encoding:
            chunks = bytearray()
            while True:
                line = self.rfile.readline(64)
                if not line:
                    raise GatewayError(400, "invalid chunked request")
                try:
                    size = int(line.split(b";", 1)[0].strip(), 16)
                except ValueError as error:
                    raise GatewayError(400, "invalid chunk size") from error
                if size == 0:
                    while self.rfile.readline(8192).strip():
                        pass
                    break
                chunk = self.rfile.read(size)
                if len(chunk) != size:
                    raise GatewayError(400, "invalid chunked request")
                chunks.extend(chunk)
                if self.rfile.read(2) != b"\r\n" or len(chunks) > max_bytes:
                    raise GatewayError(413, "request body is too large")
            return bytes(chunks)

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise GatewayError(400, "invalid content length") from error
        if length > max_bytes:
            raise GatewayError(413, "request body is too large")
        return self.rfile.read(length)

    def _forward_headers(self, config: dict, body_length: int) -> dict[str, str]:
        headers = {key: value for key, value in self.headers.items() if key.lower() not in DROP_REQUEST_HEADERS}
        if body_length:
            headers["Content-Length"] = str(body_length)
        for key, value in config["headers"].items():
            headers[key] = value
        if config["api_key"]:
            headers["Authorization"] = f"Bearer {config['api_key']}"
        return headers

    def _write_upstream(self, response, status: int, config: dict | None):
        self.send_response(status)
        for key, value in response.headers.items():
            if key.lower() in COPY_RESPONSE_HEADERS:
                self.send_header(key, value)
        self._send_cors_headers(config)
        if "Content-Length" not in response.headers:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            self.wfile.write(chunk)
            self.wfile.flush()

    def _write_json(self, status: int, payload: dict, extra_headers: dict[str, str] | None = None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._send_cors_headers(self._optional_config())
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args):
        print(f"{self.command} {urlsplit(self.path).path} - {format % args}", flush=True)


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    host = os.environ.get("BIND_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8787"))
    server = ReusableHTTPServer((host, port), GatewayHandler)
    print(f"local gateway listening on {host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
