"""Live display receiver for the ESP32-CAM streamer (esp32Cam/firmware/main/main.c).

Wire protocol (see README.md): each frame is a 4-byte big-endian length
prefix followed by that many bytes of raw JPEG data, sent over one
long-lived TCP connection that the ESP32 reconnects on drop.

This replaces test.py's "write to disk" step with a JPEG decode + live
cv2.imshow window. To add image processing, edit process_frame() below --
it runs on every decoded frame before display.
"""

import socket
import struct
import time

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


def process_frame(frame: np.ndarray) -> np.ndarray:
    """Hook for image processing. Runs on every decoded BGR frame
    before it's shown. Return the frame to display (annotated or not)."""
    return frame


def main() -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(1)
    print(f"listening on {HOST}:{PORT}")

    cv2.namedWindow("ESP32-CAM", cv2.WINDOW_NORMAL)

    try:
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

                    frame = cv2.imdecode(
                        np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
                    )
                    if frame is None:
                        print("warning: failed to decode frame, skipping")
                        continue

                    frame = process_frame(frame)
                    cv2.imshow("ESP32-CAM", frame)

                    # Required for OpenCV's window event loop to actually paint
                    # and to catch a 'q' keypress for quitting.
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        return

                    frame_count += 1
                    if frame_count % 30 == 0:
                        fps = frame_count / (time.time() - t0)
                        print(f"frame {frame_count}: {len(jpeg_bytes)} bytes, {fps:.1f} fps")
            except ConnectionError as e:
                print(f"connection lost: {e}")
            finally:
                conn.close()
    finally:
        server.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
