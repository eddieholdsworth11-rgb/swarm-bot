# ESP32-CAM → Jetson image streaming

Covers `firmware/` — the LAN streamer feeding the Jetson CV pipeline. Two other
IDF projects live alongside it: `cloud_stream/` (same camera, HTTP-uploaded to a
public VM so the feed can be watched remotely — see its own README) and
`gimbal_test/` (pan/tilt servo bring-up).

## Architecture

The ESP32-CAM (AI-Thinker board) only captures JPEG frames and pushes them over WiFi — it runs no CV. A separate machine runs a TCP server that receives frames; today that's a laptop for testing, eventually the Jetson Orin Nano.

## Wire protocol

- Transport: raw TCP socket (not HTTP). The ESP32 is the **client**; the receiving machine is the **server**.
- Port: `SERVER_PORT` in `firmware/main/app_config.h` (currently 8081).
- Framing: each frame is a 4-byte big-endian `uint32` length prefix, followed by exactly that many bytes of raw JPEG data. No other headers.
- One TCP connection stays open and streams frames continuously — there's no request/response, just a loop of length-prefixed frames.
- If the connection drops, the ESP32 retries every 1-2 seconds automatically.
- Image format is always JPEG (resolution/quality set by `CAM_FRAMESIZE` / `CAM_JPEG_QUALITY` in `app_config.h`, currently VGA 640x480 @ quality 12).

## Reference receiver

`test.py` is a minimal, stdlib-only receiver (no OpenCV/numpy) that writes each incoming frame straight to `captures/latest.jpg` for visual sanity-checking. To turn it into a CV receiver, replace the "write to disk" step with a JPEG decode, e.g.:

```python
frame = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
```

## What Jetson-side code needs to do

1. Bind/listen on `0.0.0.0:<SERVER_PORT>`.
2. Accept the ESP32's incoming connection (one client at a time).
3. Loop: read exactly 4 bytes → unpack as big-endian `uint32` → read exactly that many bytes → that's one JPEG frame.
4. Decode and feed into the CV pipeline; on disconnect, go back to `accept()` and wait for the ESP32 to reconnect.

## Source of truth

- `firmware/main/main.c` — the C code producing this wire format (see `stream_task()`, `send_all()`, `htonl()`).
- `firmware/main/app_config.h` — gitignored (contains real WiFi credentials). Copy `app_config.example.h` to `app_config.h` and fill in real values. `SERVER_IP` must match whatever machine is currently running the receiver.
