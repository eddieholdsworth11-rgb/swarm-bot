"""TCP receiver for the ESP32-CAM streamer (esp32Cam/firmware/main/main.c).

Wire protocol: each frame is a 4-byte big-endian length prefix followed by
that many bytes of raw JPEG data. This version just writes each frame to
disk for visual inspection (no OpenCV/numpy needed) -- open captures/latest.jpg
in Preview to see what the camera is capturing.
"""

import socket
import struct
import time
from pathlib import Path

HOST = "0.0.0.0"
PORT = 8081
OUTPUT_DIR = Path(__file__).parent / "captures"
LATEST_PATH = OUTPUT_DIR / "latest.jpg"


def recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("ESP32-CAM closed the connection")
        buf.extend(chunk)
    return bytes(buf)


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)
    print(f"listening on {HOST}:{PORT}")

    while True:
        conn, addr = server.accept()
        print(f"ESP32-CAM connected from {addr}")
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        frame_count = 0
        t0 = time.time()
        try:
            while True:
                (length,) = struct.unpack(">I", recv_exact(conn, 4))
                jpeg_bytes = recv_exact(conn, length)

                LATEST_PATH.write_bytes(jpeg_bytes)

                frame_count += 1
                if frame_count % 10 == 0:
                    fps = frame_count / (time.time() - t0)
                    print(f"frame {frame_count}: {len(jpeg_bytes)} bytes, {fps:.1f} fps")
        except ConnectionError as e:
            print(f"connection lost: {e}")
        finally:
            conn.close()


if __name__ == "__main__":
    main()
