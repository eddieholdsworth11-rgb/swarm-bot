"""HTTP relay for the ESP32-CAM cloud streamer (esp32Cam/cloud_stream/main/main.c).

Runs on a public VM. The camera POSTs one JPEG per frame to /upload; browsers
watch the live feed at / as MJPEG. Frames are held in memory only -- the newest
frame per camera replaces the previous one, nothing is written to disk.

Stdlib only, so the VM needs no pip install.

Environment:
  UPLOAD_TOKEN         required  shared secret the camera sends as X-Auth-Token
  VIEWER_USER          required  HTTP basic auth username for the viewer pages
  VIEWER_PASS          required  HTTP basic auth password for the viewer pages
  ALLOW_ANONYMOUS_VIEW optional  set to 1 to drop viewer auth (public stream!)
  PORT                 optional  default 8000
  BIND                 optional  default 0.0.0.0
  MAX_FRAME_BYTES      optional  default 2097152 (2 MB)
  STALE_AFTER_S        optional  default 15, when a camera is reported offline

Run:
  UPLOAD_TOKEN=... VIEWER_USER=eddie VIEWER_PASS=... python3 relay.py
"""

from __future__ import annotations  # so the type hints don't need Python 3.10+

import base64
import hmac
import os
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

UPLOAD_TOKEN = os.environ.get("UPLOAD_TOKEN", "")
VIEWER_USER = os.environ.get("VIEWER_USER", "")
VIEWER_PASS = os.environ.get("VIEWER_PASS", "")
ALLOW_ANONYMOUS_VIEW = os.environ.get("ALLOW_ANONYMOUS_VIEW") == "1"
PORT = int(os.environ.get("PORT", "8000"))
BIND = os.environ.get("BIND", "0.0.0.0")
MAX_FRAME_BYTES = int(os.environ.get("MAX_FRAME_BYTES", str(2 * 1024 * 1024)))
STALE_AFTER_S = float(os.environ.get("STALE_AFTER_S", "15"))

BOUNDARY = "esp32camframe"
DEFAULT_CAMERA = "camera"
# Long enough that an idle camera doesn't spin the viewer thread, short enough
# that a disconnected viewer is noticed and cleaned up reasonably quickly.
STREAM_WAIT_S = 5.0


class Camera:
    """Latest frame for one camera, with a condition so viewers can wait on it."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._cond = threading.Condition()
        self._frame = b""
        self._seq = 0
        self._updated_at = 0.0
        self._total_frames = 0

    def publish(self, jpeg: bytes) -> None:
        with self._cond:
            self._frame = jpeg
            self._seq += 1
            self._total_frames += 1
            self._updated_at = time.time()
            self._cond.notify_all()

    def snapshot(self) -> tuple[bytes, int]:
        with self._cond:
            return self._frame, self._seq

    def wait_for_frame(self, last_seq: int, timeout: float) -> tuple[bytes, int]:
        """Block until a frame newer than last_seq arrives, or timeout."""
        with self._cond:
            if self._seq == last_seq:
                self._cond.wait(timeout)
            return self._frame, self._seq

    def status(self) -> dict:
        with self._cond:
            age = time.time() - self._updated_at if self._updated_at else None
            return {
                "name": self.name,
                "frames": self._total_frames,
                "last_frame_age_s": age,
                "online": age is not None and age < STALE_AFTER_S,
            }


class CameraRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cameras: dict[str, Camera] = {}

    def get_or_create(self, name: str) -> Camera:
        with self._lock:
            camera = self._cameras.get(name)
            if camera is None:
                camera = Camera(name)
                self._cameras[name] = camera
                print(f"camera '{name}' started streaming", flush=True)
            return camera

    def get(self, name: str | None) -> Camera | None:
        with self._lock:
            if name:
                return self._cameras.get(name)
            # No ?cam= given: the common single-camera case.
            return next(iter(self._cameras.values()), None)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._cameras)


REGISTRY = CameraRegistry()


INDEX_HTML = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name}</title>
<style>
  body {{ margin: 0; background: #111; color: #eee;
         font: 14px system-ui, sans-serif; }}
  header {{ display: flex; gap: 1rem; align-items: baseline;
            padding: .75rem 1rem; }}
  h1 {{ font-size: 1rem; font-weight: 600; margin: 0; }}
  nav a {{ color: #8ab4f8; margin-right: .75rem; }}
  img {{ display: block; width: 100%; max-width: 1280px; margin: 0 auto;
         background: #000; }}
</style>
<header>
  <h1>{name}</h1>
  <nav>{links}</nav>
</header>
<img src="/stream.mjpg?cam={name}" alt="live feed">
"""

EMPTY_HTML = """<!doctype html>
<meta charset="utf-8">
<title>no cameras</title>
<body style="background:#111;color:#eee;font:14px system-ui,sans-serif;padding:2rem">
<p>No camera has uploaded a frame yet.</p>
<p>Check that the ESP32 is powered, on WiFi, and that <code>UPLOAD_URL</code>
in <code>app_config.h</code> points at this host.</p>
"""


class RelayHandler(BaseHTTPRequestHandler):
    # Keep-alive matters: it's what lets the camera reuse one connection for
    # every frame instead of reconnecting each time.
    protocol_version = "HTTP/1.1"
    server_version = "esp32cam-relay/1.0"

    # ---- helpers ----
    def _send_bytes(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Client hung up mid-response (a rejected uploader still pushing its
            # body, or a viewer closing the tab). Nothing left to say to it.
            self.close_connection = True

    def _send_text(self, status: HTTPStatus, text: str) -> None:
        self._send_bytes(status, text.encode(), "text/plain; charset=utf-8")

    def _query_param(self, name: str) -> str | None:
        query = parse_qs(urlparse(self.path).query)
        values = query.get(name)
        return values[0] if values else None

    def _authorized_uploader(self) -> bool:
        token = self.headers.get("X-Auth-Token", "")
        return hmac.compare_digest(token, UPLOAD_TOKEN)

    def _authorized_viewer(self) -> bool:
        """True if the viewer may proceed; sends a 401 challenge if not."""
        if ALLOW_ANONYMOUS_VIEW:
            return True
        expected = "Basic " + base64.b64encode(
            f"{VIEWER_USER}:{VIEWER_PASS}".encode()
        ).decode()
        if hmac.compare_digest(self.headers.get("Authorization", ""), expected):
            return True

        body = b"authentication required\n"
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", 'Basic realm="esp32cam"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def _reject_upload(self, status: HTTPStatus, reason: str) -> None:
        """Refuse a POST without reading its body.

        The unread body would otherwise sit in the socket and be parsed as the
        next request on this keep-alive connection, so the connection has to go.
        """
        self.close_connection = True
        self._send_text(status, reason + "\n")

    # ---- routes ----
    def do_POST(self) -> None:
        if urlparse(self.path).path != "/upload":
            self._reject_upload(HTTPStatus.NOT_FOUND, "not found")
            return

        if not self._authorized_uploader():
            print(f"rejected upload from {self.client_address[0]}: bad token", flush=True)
            self._reject_upload(HTTPStatus.FORBIDDEN, "bad token")
            return

        # The camera always sends Content-Length (esp_http_client_open is given
        # the frame size up front), so chunked bodies mean something else is
        # posting here.
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            self._reject_upload(HTTPStatus.LENGTH_REQUIRED, "content-length required")
            return

        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._reject_upload(HTTPStatus.LENGTH_REQUIRED, "content-length required")
            return

        if length <= 0 or length > MAX_FRAME_BYTES:
            self._reject_upload(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "bad frame size")
            return

        try:
            jpeg = self.rfile.read(length)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            return

        if len(jpeg) != length:
            self.close_connection = True
            return

        name = self.headers.get("X-Camera-Name") or DEFAULT_CAMERA
        REGISTRY.get_or_create(name).publish(jpeg)
        # Tiny fixed body keeps the response cheap for the ESP32 to drain.
        self._send_text(HTTPStatus.OK, "ok\n")

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        if path == "/healthz":
            cameras = [REGISTRY.get_or_create(n).status() for n in REGISTRY.names()]
            self._send_text(HTTPStatus.OK, repr({"cameras": cameras}) + "\n")
            return

        if not self._authorized_viewer():
            return

        if path == "/":
            self._serve_index()
        elif path == "/snapshot.jpg":
            self._serve_snapshot()
        elif path == "/stream.mjpg":
            self._serve_stream()
        else:
            self._send_text(HTTPStatus.NOT_FOUND, "not found\n")

    def _serve_index(self) -> None:
        camera = REGISTRY.get(self._query_param("cam"))
        if camera is None:
            self._send_bytes(HTTPStatus.OK, EMPTY_HTML.encode(), "text/html; charset=utf-8")
            return

        links = "".join(
            f'<a href="/?cam={n}">{n}</a>' for n in REGISTRY.names() if n != camera.name
        )
        links += '<a href="/snapshot.jpg?cam={}">snapshot</a>'.format(camera.name)
        html = INDEX_HTML.format(name=camera.name, links=links)
        self._send_bytes(HTTPStatus.OK, html.encode(), "text/html; charset=utf-8")

    def _serve_snapshot(self) -> None:
        camera = REGISTRY.get(self._query_param("cam"))
        if camera is None:
            self._send_text(HTTPStatus.NOT_FOUND, "no such camera\n")
            return

        jpeg, _ = camera.snapshot()
        if not jpeg:
            self._send_text(HTTPStatus.SERVICE_UNAVAILABLE, "no frame yet\n")
            return
        self._send_bytes(HTTPStatus.OK, jpeg, "image/jpeg")

    def _serve_stream(self) -> None:
        camera = REGISTRY.get(self._query_param("cam"))
        if camera is None:
            self._send_text(HTTPStatus.NOT_FOUND, "no such camera\n")
            return

        # An MJPEG stream has no known length, so this connection runs until the
        # viewer goes away.
        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        print(f"viewer connected to '{camera.name}' from {self.client_address[0]}", flush=True)
        last_seq = 0
        try:
            while True:
                jpeg, seq = camera.wait_for_frame(last_seq, STREAM_WAIT_S)
                if seq == last_seq or not jpeg:
                    continue  # timed out waiting; loop so a dead socket is noticed
                last_seq = seq

                header = (
                    f"--{BOUNDARY}\r\n"
                    f"Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n"
                ).encode()
                self.wfile.write(header)
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        finally:
            print(f"viewer disconnected from '{camera.name}'", flush=True)

    def log_message(self, fmt: str, *args) -> None:
        # One line per uploaded frame would drown out everything useful.
        if self.path.startswith("/upload"):
            return
        sys.stderr.write("%s - %s\n" % (self.client_address[0], fmt % args))


def main() -> None:
    if not UPLOAD_TOKEN:
        sys.exit("UPLOAD_TOKEN must be set (must match UPLOAD_TOKEN in app_config.h)")
    if not ALLOW_ANONYMOUS_VIEW and not (VIEWER_USER and VIEWER_PASS):
        sys.exit("set VIEWER_USER and VIEWER_PASS, or ALLOW_ANONYMOUS_VIEW=1 to stream publicly")

    server = ThreadingHTTPServer((BIND, PORT), RelayHandler)
    server.daemon_threads = True
    print(f"relay listening on {BIND}:{PORT}", flush=True)
    print(f"  camera uploads -> POST /upload", flush=True)
    print(f"  live view      -> GET  /", flush=True)
    if ALLOW_ANONYMOUS_VIEW:
        print("  WARNING: viewer auth disabled, anyone with the URL can watch", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("shutting down", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
