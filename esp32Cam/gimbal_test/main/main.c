#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "servo.h"

#define PAN_MIN_DEG    0
#define PAN_MAX_DEG    180
#define TILT_MIN_DEG   90
#define TILT_MAX_DEG   180

#define STEP_DEG       5
#define STEP_DELAY_MS  200  // 4x slower than the original 50ms

// Standalone test: sweeps pan/tilt back and forth in opposite directions
// so it's easy to see both servos are wired to the right pins and both
// reach their full range without stalling. Tilt is scaled into its own
// (smaller) range rather than mirroring pan 1:1.
void app_main(void)
{
    servo_init();

    const TickType_t step_delay = pdMS_TO_TICKS(STEP_DELAY_MS);

    while (1) {
        for (int pan = PAN_MIN_DEG; pan <= PAN_MAX_DEG; pan += STEP_DEG) {
            int tilt = TILT_MAX_DEG - (pan * (TILT_MAX_DEG - TILT_MIN_DEG)) / (PAN_MAX_DEG - PAN_MIN_DEG);
            servo_set_angle(SERVO_PAN, pan);
            servo_set_angle(SERVO_TILT, tilt);
            vTaskDelay(step_delay);
        }
        for (int pan = PAN_MAX_DEG; pan >= PAN_MIN_DEG; pan -= STEP_DEG) {
            int tilt = TILT_MAX_DEG - (pan * (TILT_MAX_DEG - TILT_MIN_DEG)) / (PAN_MAX_DEG - PAN_MIN_DEG);
            servo_set_angle(SERVO_PAN, pan);
            servo_set_angle(SERVO_TILT, tilt);
            vTaskDelay(step_delay);
        }
    }
}
