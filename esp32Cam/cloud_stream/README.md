# ESP32-CAM → cloud (remote security camera)

Separate from `firmware/`, which streams raw TCP to a Jetson on the same LAN.
This project pushes JPEG frames over HTTP to a relay on a public VM, so the feed
can be watched from anywhere. Same board, same camera driver, different transport.

| | `firmware/` | `cloud_stream/` |
|---|---|---|
| Transport | raw TCP, 4-byte length prefix | HTTP POST, one frame per request |
| Peer | Jetson on the LAN | relay on a public VM |
| Direction | ESP32 connects out to a LAN IP | ESP32 connects out to the internet |
| Auth | none (trusted LAN) | shared token, TLS-capable |
| Consumer | CV pipeline | browser (MJPEG) |

## Wire protocol

- `POST /upload`, body is the raw JPEG, `Content-Type: image/jpeg`. Same shape as
  a plain `HTTPClient.POST(fb->buf, fb->len)`, just over ESP-IDF's HTTP client.
- `X-Auth-Token` — must equal the relay's `UPLOAD_TOKEN`, else 403.
- `X-Camera-Name` — which camera this is; the relay keys its streams on it, so a
  second board can share one relay by using a different name.
- Connection is **keep-alive**: the TCP (and TLS) handshake happens once, not per
  frame. Over WAN that handshake costs more than the frame body does, which is
  why this doesn't just open a fresh connection each time.
- The relay answers with a tiny `ok` body. The firmware drains it fully before
  the next frame — leftover bytes would desync the reused connection.

## Setup

### 1. Relay on the VM

Two interchangeable servers — pick one, they speak the same wire protocol:

- `server/relay.py` — stdlib only, no `pip install`. Adds viewer auth,
  `/snapshot.jpg`, and multiple cameras keyed on `X-Camera-Name`.
- `server/server.py` — FastAPI + uvicorn, if the VM already has them. Viewer
  endpoints are unauthenticated.

Note both take the raw JPEG as the request **body**. A FastAPI `UploadFile`
parameter would expect `multipart/form-data` and reject the camera's POST with
422, which is the first thing to check if uploads fail.

The stdlib one:

```sh
# open the port once (GCE example)
gcloud compute firewall-rules create allow-esp32cam \
  --allow tcp:8000 --source-ranges 0.0.0.0/0 --target-tags esp32cam
gcloud compute instances add-tags YOUR_VM --tags esp32cam

scp server/relay.py YOUR_VM:~/
ssh YOUR_VM
UPLOAD_TOKEN='a-long-random-string' \
VIEWER_USER='eddie' VIEWER_PASS='another-long-random-string' \
python3 relay.py
```

Environment knobs: `PORT` (8000), `BIND` (0.0.0.0), `MAX_FRAME_BYTES` (2 MB),
`STALE_AFTER_S` (15), `ALLOW_ANONYMOUS_VIEW=1` to drop viewer auth.

To keep it running across reboots, `/etc/systemd/system/esp32cam-relay.service`:

```ini
[Unit]
Description=ESP32-CAM relay
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/esp32cam/relay.py
Environment=UPLOAD_TOKEN=a-long-random-string
Environment=VIEWER_USER=eddie
Environment=VIEWER_PASS=another-long-random-string
Restart=always
User=nobody

[Install]
WantedBy=multi-user.target
```

Then `sudo systemctl enable --now esp32cam-relay`.

### 2. Firmware

```sh
cp main/app_config.example.h main/app_config.h   # gitignored
# fill in WIFI_SSID/WIFI_PASS, UPLOAD_URL (the VM's external IP), UPLOAD_TOKEN

get_idf
idf.py set-target esp32     # first build only
idf.py -p /dev/cu.usbserial-XXXX flash monitor
```

`UPLOAD_TOKEN` must match the relay's exactly, and `UPLOAD_URL` must end in
`/upload`.

### 3. Watch it

`http://YOUR_VM_EXTERNAL_IP:8000/` — MJPEG in an `<img>`, no plugins or JS.
Also `/snapshot.jpg` for a single frame and `/healthz` (unauthenticated) for
frame counts and whether the camera has gone quiet.

## Tuning

`idf.py monitor` prints throughput every 50 frames, split by where the time
goes:

```
I (48213) esp32cam_cloud: 50 frames, 8.4 fps, 31204 bytes avg (capture 42ms, upload 96ms)
```

Read the split before changing anything:

- **upload dominates** → the link. Either bytes per frame (raise
  `CAM_JPEG_QUALITY`, drop `CAM_FRAMESIZE`) or round-trip time (put the VM in a
  nearer region — every frame waits for its HTTP response, so RTT is a hard
  per-frame cost).
- **capture dominates** → the camera. Lower `CAM_FRAMESIZE`, or check
  `xclk_freq_hz`.

The one thing that dwarfs both: **do not call `esp_http_client_close()` between
frames.** It tears the TCP connection down unconditionally, so every frame pays
a handshake plus a fresh slow-start ramp. That alone was the difference between
0.5 fps and ~10 fps on a NZ→Singapore link. `.keep_alive_enable` does *not*
prevent this — it configures TCP keepalive probes, not HTTP persistence.

`FRAME_INTERVAL_MS 0` lets the network self-pace. Raise it only to deliberately
leave uplink bandwidth for other things.

Server side: drop `--reload` once you're done editing (it stat-polls the
filesystem), and close stale browser tabs — every open `/camera` stream gets its
own copy of every frame, which is egress you pay for on a cloud VM.

## Security

This endpoint is on the open internet, so:

- **Change `UPLOAD_TOKEN`** from `change-me`. It's the only thing stopping a
  stranger from posting frames into your stream.
- **Set `VIEWER_USER`/`VIEWER_PASS`.** Without them the relay refuses to start
  unless you explicitly pass `ALLOW_ANONYMOUS_VIEW=1`.
- **Plain HTTP sends the token and the video in the clear.** Fine for a first
  smoke test, not for a camera pointed at your house. Put nginx or Caddy in
  front with a real cert and switch `UPLOAD_URL` to `https://` — the root CA
  bundle is already compiled in (`CONFIG_MBEDTLS_CERTIFICATE_BUNDLE`), so no
  firmware change is needed beyond the URL.
- Narrow the firewall source range to your home IP if it's static.

Frames live in memory only — the relay keeps the newest frame per camera and
nothing else. Recording to disk would go in `Camera.publish()`.

## Files

- `main/main.c` — WiFi, camera init, and the upload loop (`upload_task`,
  `post_jpeg`).
- `main/app_config.h` — gitignored (WiFi credentials + upload token). Copy from
  `app_config.example.h`.
- `server/relay.py` — the VM-side relay; receives uploads, serves MJPEG.
- `server/server.py` — same thing on FastAPI/uvicorn, if that's what the VM runs.
