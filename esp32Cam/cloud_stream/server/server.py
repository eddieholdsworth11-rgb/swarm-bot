"""FastAPI relay for the ESP32-CAM cloud streamer (esp32Cam/cloud_stream/main/main.c).

Same job as relay.py, for a VM that already has FastAPI + uvicorn installed.
relay.py is the stdlib-only alternative and additionally does viewer auth,
snapshots, and multiple cameras.

Run:
  export UPLOAD_TOKEN='...'      # must match UPLOAD_TOKEN in app_config.h
  uvicorn server:app --host 0.0.0.0 --port 8000
"""

import asyncio
import hmac
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

UPLOAD_TOKEN = os.environ["UPLOAD_TOKEN"]  # fail at startup, not on first frame
MAX_FRAME_BYTES = int(os.environ.get("MAX_FRAME_BYTES", str(2 * 1024 * 1024)))

app = FastAPI()

latest_frame = b""
frame_seq = 0
# Lets the MJPEG generator sleep until a frame actually arrives, instead of
# re-sending the same JPEG on a timer.
frame_ready = asyncio.Condition()


@app.post("/upload")
async def upload(request: Request):
    # The camera posts the raw JPEG as the body, so this must NOT be an
    # UploadFile parameter -- that would expect multipart/form-data and 422.
    global latest_frame, frame_seq

    token = request.headers.get("x-auth-token", "")
    if not hmac.compare_digest(token, UPLOAD_TOKEN):
        raise HTTPException(status_code=403, detail="bad token")

    body = await request.body()
    if not body or len(body) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="bad frame size")

    async with frame_ready:
        latest_frame = body
        frame_seq += 1
        frame_ready.notify_all()

    return {"status": "received"}


async def generate():
    last_seq = 0
    while True:
        async with frame_ready:
            # Wait for a frame newer than the one already sent. Without this the
            # stream re-sends the same JPEG on every tick, which is pure egress
            # cost on a metered cloud VM.
            await frame_ready.wait_for(lambda: frame_seq != last_seq)
            frame, last_seq = latest_frame, frame_seq

        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
            + frame +
            b"\r\n"
        )


@app.get("/camera")
async def camera():
    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/snapshot.jpg")
async def snapshot():
    if not latest_frame:
        raise HTTPException(status_code=503, detail="no frame yet")
    return Response(content=latest_frame, media_type="image/jpeg")


@app.get("/")
async def index():
    return HTMLResponse(
        '<body style="margin:0;background:#111">'
        '<img src="/camera" style="display:block;width:100%;max-width:1280px;margin:auto">'
    )


@app.get("/healthz")
async def healthz():
    return {"frames": frame_seq, "has_frame": bool(latest_frame)}
