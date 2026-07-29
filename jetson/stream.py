"""Shared TCP receive loop for the ESP32-CAM streamer (esp32Cam/firmware/main/main.c).

Wire protocol (see esp32Cam/README.md): each frame is a 4-byte big-endian
length prefix followed by that many bytes of raw JPEG data, sent over one
long-lived TCP connection that the ESP32 reconnects on drop.

Both display.py and enroll_faces.py pull frames from frames() below instead
of each reimplementing the socket accept/reconnect loop.
"""

import socket
import struct
from typing import Iterator

import cv2
import numpy as np

HOST = "0.0.0.0"
PORT = 8081


def recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("ESP32-CAM closed the connection")
        buf.extend(chunk)
    return bytes(buf)


def frames(host: str = HOST, port: int = PORT) -> Iterator[np.ndarray]:
    """Yields decoded BGR frames forever, reconnecting on drop.
    Runs until the caller stops iterating (e.g. breaks out of a for loop)."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen(1)
    print(f"listening on {host}:{port}")

    try:
        while True:
            conn, addr = server.accept()
            print(f"ESP32-CAM connected from {addr}")
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            try:
                while True:
                    (length,) = struct.unpack(">I", recv_exact(conn, 4))
                    jpeg_bytes = recv_exact(conn, length)

                    frame = cv2.imdecode(
                        np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
                    )
                    if frame is None:
                        print("warning: failed to decode frame, skipping")
                        continue

                    yield frame
            except ConnectionError as e:
                print(f"connection lost: {e}")
            finally:
                conn.close()
    finally:
        server.close()
