#pragma once

#include "esp_camera.h"

// Copy this file to app_config.h and fill in real values.
// app_config.h is gitignored so credentials never get committed.

// ---- WiFi (fill in before flashing) ----
#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASS       "YOUR_WIFI_PASSWORD"
#define WIFI_MAX_RETRY  10

// ---- TCP server this streams to (fill in the receiving machine's LAN IP) ----
#define SERVER_IP       "192.168.1.226"
#define SERVER_PORT     8081

// ---- Camera tuning ----
// Bigger frame size / lower quality number = better detail but more bytes
// to push over WiFi per frame, which is what actually drives latency here.
#define CAM_FRAMESIZE      FRAMESIZE_VGA   // 640x480
#define CAM_JPEG_QUALITY   12              // 0-63, lower = higher quality/larger
#define CAM_FB_COUNT       2               // needs PSRAM, enables latest-frame grab
