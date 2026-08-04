#pragma once

#include "esp_camera.h"

// Copy this file to app_config.h and fill in real values.
// app_config.h is gitignored so credentials never get committed.

// ---- WiFi (fill in before flashing) ----
#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASS       "YOUR_WIFI_PASSWORD"
#define WIFI_MAX_RETRY  10

// ---- Cloud relay endpoint ----
// http:// against the VM's bare external IP is fine for a first smoke test.
// Switch to https:// once there's a domain + cert in front of the relay --
// the root CA bundle is already compiled in, so no code change is needed.
#define UPLOAD_URL      "http://YOUR_VM_EXTERNAL_IP:8000/upload"

// Must match UPLOAD_TOKEN in the relay's environment. This endpoint is on the
// open internet, so the token is the only thing stopping a stranger from
// posting frames into your stream.
#define UPLOAD_TOKEN    "change-me"

// Identifies this camera to the relay, so a second board can stream to the
// same VM under a different name.
#define CAMERA_NAME     "front-door"

// ---- Upload pacing ----
// 0 = stream as fast as the link allows. Each frame waits for its HTTP
// response, so the network self-paces and no artificial delay is needed.
// Raise it to deliberately throttle: a VGA q12 frame is roughly 25-40 KB, so
// 200ms (~5 fps) is about 1.5 Mbit/s of uplink.
#define FRAME_INTERVAL_MS     0
#define HTTP_TIMEOUT_MS       10000
// Consecutive failed uploads before tearing down and rebuilding the HTTP
// client -- recovers from a relay restart or a half-open NAT mapping.
#define MAX_UPLOAD_FAILURES   5
#define RETRY_DELAY_MS        2000

// ---- Camera tuning ----
// Bigger frame size / lower quality number = better detail but more bytes
// to push over WiFi per frame, which is what actually drives latency here.
#define CAM_FRAMESIZE      FRAMESIZE_VGA   // 640x480
#define CAM_JPEG_QUALITY   12              // 0-63, lower = higher quality/larger
#define CAM_FB_COUNT       2               // needs PSRAM, enables latest-frame grab
