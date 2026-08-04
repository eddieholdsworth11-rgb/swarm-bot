#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"

#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "nvs_flash.h"

#include "esp_http_client.h"
#include "esp_crt_bundle.h"

#include "esp_camera.h"
#include "app_config.h"

static const char *TAG = "esp32cam_cloud";

// ---------------- Camera pin map: AI-Thinker ESP32-CAM ----------------
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

#define STATS_EVERY_N_FRAMES 50

// ---------------- WiFi station ----------------
static EventGroupHandle_t s_wifi_event_group;
#define WIFI_CONNECTED_BIT BIT0
static int s_retry_num = 0;

static void wifi_event_handler(void *arg, esp_event_base_t event_base,
                                int32_t event_id, void *event_data)
{
    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        if (s_retry_num < WIFI_MAX_RETRY) {
            esp_wifi_connect();
            s_retry_num++;
            ESP_LOGW(TAG, "retrying WiFi connect (%d/%d)", s_retry_num, WIFI_MAX_RETRY);
        } else {
            ESP_LOGE(TAG, "WiFi connect failed, rebooting in 5s");
            vTaskDelay(pdMS_TO_TICKS(5000));
            esp_restart();
        }
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *event = (ip_event_got_ip_t *)event_data;
        ESP_LOGI(TAG, "got IP: " IPSTR, IP2STR(&event->ip_info.ip));
        s_retry_num = 0;
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
    }
}

static void wifi_init_sta(void)
{
    s_wifi_event_group = xEventGroupCreate();

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, &wifi_event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, &wifi_event_handler, NULL));

    wifi_config_t wifi_config = {
        .sta = {
            .ssid = WIFI_SSID,
            .password = WIFI_PASS,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
        },
    };
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wifi_config));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "connecting to WiFi SSID: %s", WIFI_SSID);
    xEventGroupWaitBits(s_wifi_event_group, WIFI_CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);
}

// ---------------- Camera ----------------
static esp_err_t camera_init(void)
{
    camera_config_t config = {
        .pin_pwdn = PWDN_GPIO_NUM,
        .pin_reset = RESET_GPIO_NUM,
        .pin_xclk = XCLK_GPIO_NUM,
        .pin_sccb_sda = SIOD_GPIO_NUM,
        .pin_sccb_scl = SIOC_GPIO_NUM,
        .pin_d7 = Y9_GPIO_NUM,
        .pin_d6 = Y8_GPIO_NUM,
        .pin_d5 = Y7_GPIO_NUM,
        .pin_d4 = Y6_GPIO_NUM,
        .pin_d3 = Y5_GPIO_NUM,
        .pin_d2 = Y4_GPIO_NUM,
        .pin_d1 = Y3_GPIO_NUM,
        .pin_d0 = Y2_GPIO_NUM,
        .pin_vsync = VSYNC_GPIO_NUM,
        .pin_href = HREF_GPIO_NUM,
        .pin_pclk = PCLK_GPIO_NUM,
        .xclk_freq_hz = 20000000,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,
        .pixel_format = PIXFORMAT_JPEG,
        .frame_size = CAM_FRAMESIZE,
        .jpeg_quality = CAM_JPEG_QUALITY,
        .fb_count = CAM_FB_COUNT,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_LATEST,
    };

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "camera init failed: 0x%x", err);
    }
    return err;
}

// ---------------- HTTP upload to the cloud relay ----------------
static esp_http_client_handle_t http_client_new(void)
{
    esp_http_client_config_t config = {
        .url = UPLOAD_URL,
        .method = HTTP_METHOD_POST,
        .timeout_ms = HTTP_TIMEOUT_MS,
        // TCP-level keepalive probes, so a silently dropped NAT mapping surfaces
        // as an error instead of a stall. This is NOT what reuses the connection
        // between frames -- see the comment at the end of post_jpeg() for that.
        .keep_alive_enable = true,
        // Ignored for http:// URLs; makes https:// work without pinning a cert.
        .crt_bundle_attach = esp_crt_bundle_attach,
    };

    esp_http_client_handle_t client = esp_http_client_init(&config);
    if (!client) {
        ESP_LOGE(TAG, "failed to init http client");
        return NULL;
    }

    // Headers set on the handle persist across requests, so they only need
    // setting once per client.
    esp_http_client_set_header(client, "Content-Type", "image/jpeg");
    esp_http_client_set_header(client, "X-Auth-Token", UPLOAD_TOKEN);
    esp_http_client_set_header(client, "X-Camera-Name", CAMERA_NAME);
    return client;
}

// The response body has to be fully consumed before the next request, or the
// leftover bytes desync the reused connection. Returns false if the body
// couldn't be drained, in which case the connection is no longer reusable.
static bool drain_response(esp_http_client_handle_t client)
{
    char sink[128];
    while (!esp_http_client_is_complete_data_received(client)) {
        if (esp_http_client_read(client, sink, sizeof(sink)) <= 0) {
            return false;
        }
    }
    return true;
}

static esp_err_t post_jpeg(esp_http_client_handle_t client, const uint8_t *buf, size_t len)
{
    esp_err_t err = esp_http_client_open(client, len);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "http open failed: %s", esp_err_to_name(err));
        esp_http_client_close(client);
        return err;
    }

    int written = esp_http_client_write(client, (const char *)buf, len);
    if (written < 0 || (size_t)written != len) {
        ESP_LOGW(TAG, "short write: %d of %u bytes", written, (unsigned)len);
        esp_http_client_close(client);
        return ESP_FAIL;
    }

    // fetch_headers() returns -1 both for "error" and for "chunked response of
    // unknown length", so the status code is the reliable success signal.
    esp_http_client_fetch_headers(client);
    int status = esp_http_client_get_status_code(client);

    if (!drain_response(client) || status < 200 || status > 299) {
        if (status < 200 || status > 299) {
            ESP_LOGW(TAG, "relay returned HTTP %d", status);
        }
        esp_http_client_close(client);
        return ESP_FAIL;
    }

    // Deliberately not closing on success. esp_http_client_close() calls
    // esp_transport_close() unconditionally, and esp_http_client_open() only
    // skips the TCP handshake while the client state stays >= CONNECTED. Closing
    // per frame costs a handshake plus a fresh slow-start ramp every frame,
    // which over a WAN link is the difference between ~0.5 fps and ~10 fps.
    // (.keep_alive_enable does not do this -- that's TCP-level probes.)
    return ESP_OK;
}

typedef struct {
    size_t  bytes;
    int64_t capture_us;
    int64_t upload_us;
} frame_stats_t;

static esp_err_t upload_frame(esp_http_client_handle_t client, frame_stats_t *stats)
{
    int64_t t0 = esp_timer_get_time();
    camera_fb_t *fb = esp_camera_fb_get();
    int64_t t1 = esp_timer_get_time();

    if (!fb) {
        ESP_LOGE(TAG, "camera capture failed");
        return ESP_FAIL;
    }

    esp_err_t err = post_jpeg(client, fb->buf, fb->len);

    stats->bytes = fb->len;
    stats->capture_us = t1 - t0;
    stats->upload_us = esp_timer_get_time() - t1;
    esp_camera_fb_return(fb);
    return err;
}

static void upload_task(void *pvParameters)
{
    ESP_LOGI(TAG, "streaming '%s' to %s", CAMERA_NAME, UPLOAD_URL);

    while (1) {
        esp_http_client_handle_t client = http_client_new();
        if (!client) {
            vTaskDelay(pdMS_TO_TICKS(RETRY_DELAY_MS));
            continue;
        }

        int failures = 0;
        uint32_t frames = 0;
        size_t bytes = 0;
        int64_t capture_us = 0, upload_us = 0;
        int64_t window_start_us = esp_timer_get_time();

        while (failures < MAX_UPLOAD_FAILURES) {
            frame_stats_t stats = {0};
            if (upload_frame(client, &stats) == ESP_OK) {
                failures = 0;
                frames++;
                bytes += stats.bytes;
                capture_us += stats.capture_us;
                upload_us += stats.upload_us;

                if (frames % STATS_EVERY_N_FRAMES == 0) {
                    float elapsed_s = (esp_timer_get_time() - window_start_us) / 1000000.0f;
                    // capture vs upload split says whether to tune the camera
                    // (frame size / quality) or the link (bytes, RTT, region).
                    ESP_LOGI(TAG, "%lu frames, %.1f fps, %u bytes avg (capture %lldms, upload %lldms)",
                             (unsigned long)frames,
                             STATS_EVERY_N_FRAMES / elapsed_s,
                             (unsigned)(bytes / STATS_EVERY_N_FRAMES),
                             capture_us / STATS_EVERY_N_FRAMES / 1000,
                             upload_us / STATS_EVERY_N_FRAMES / 1000);
                    bytes = 0;
                    capture_us = 0;
                    upload_us = 0;
                    window_start_us = esp_timer_get_time();
                }
            } else {
                failures++;
                ESP_LOGW(TAG, "upload failed (%d/%d)", failures, MAX_UPLOAD_FAILURES);
                vTaskDelay(pdMS_TO_TICKS(RETRY_DELAY_MS));
                continue;
            }

            // A floor on the frame period, not an exact rate -- capture and
            // upload time add on top of this.
            vTaskDelay(pdMS_TO_TICKS(FRAME_INTERVAL_MS));
        }

        ESP_LOGW(TAG, "too many consecutive failures, rebuilding http client");
        esp_http_client_cleanup(client);
        vTaskDelay(pdMS_TO_TICKS(RETRY_DELAY_MS));
    }
}

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    wifi_init_sta();

    if (camera_init() != ESP_OK) {
        ESP_LOGE(TAG, "halting: camera init failed");
        return;
    }

    xTaskCreatePinnedToCore(upload_task, "upload_task", 8192, NULL, 5, NULL, 1);
}
