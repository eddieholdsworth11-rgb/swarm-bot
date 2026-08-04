#include "servo.h"
#include "driver/ledc.h"

// GPIO13/14 on the AI-Thinker ESP32-CAM are free header pins -- not used
// by the camera (see firmware/main/main.c pin map) and not boot-strapping
// pins, so they're safe to drive from power-on.
#define SERVO_PAN_GPIO   13
#define SERVO_TILT_GPIO  14

#define SERVO_PWM_FREQ_HZ    50   // standard analog-servo PWM frequency
#define SERVO_PWM_DUTY_BITS  LEDC_TIMER_13_BIT
#define SERVO_MIN_PULSE_US   500  // 0 degrees
#define SERVO_MAX_PULSE_US   2500 // 180 degrees
#define SERVO_PERIOD_US      (1000000 / SERVO_PWM_FREQ_HZ)

static const ledc_channel_t s_channel[2] = { LEDC_CHANNEL_0, LEDC_CHANNEL_1 };
static const int s_gpio[2] = { SERVO_PAN_GPIO, SERVO_TILT_GPIO };

void servo_init(void)
{
    ledc_timer_config_t timer_cfg = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .timer_num = LEDC_TIMER_0,
        .duty_resolution = SERVO_PWM_DUTY_BITS,
        .freq_hz = SERVO_PWM_FREQ_HZ,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&timer_cfg));

    for (int i = 0; i < 2; i++) {
        ledc_channel_config_t ch_cfg = {
            .gpio_num = s_gpio[i],
            .speed_mode = LEDC_LOW_SPEED_MODE,
            .channel = s_channel[i],
            .timer_sel = LEDC_TIMER_0,
            .duty = 0,
            .hpoint = 0,
        };
        ESP_ERROR_CHECK(ledc_channel_config(&ch_cfg));
    }

    servo_set_angle(SERVO_PAN, 90.0f);
    servo_set_angle(SERVO_TILT, 90.0f);
}

void servo_set_angle(servo_id_t servo, float angle_deg)
{
    if (angle_deg < 0.0f) {
        angle_deg = 0.0f;
    } else if (angle_deg > 180.0f) {
        angle_deg = 180.0f;
    }

    uint32_t pulse_us = SERVO_MIN_PULSE_US +
        (uint32_t)((angle_deg / 180.0f) * (SERVO_MAX_PULSE_US - SERVO_MIN_PULSE_US));

    uint32_t duty_steps = 1u << SERVO_PWM_DUTY_BITS; // 8192 for 13-bit
    uint32_t duty = (uint32_t)(((uint64_t)pulse_us * duty_steps) / SERVO_PERIOD_US);

    ledc_set_duty(LEDC_LOW_SPEED_MODE, s_channel[servo], duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, s_channel[servo]);
}
