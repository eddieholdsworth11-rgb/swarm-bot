#pragma once

// Pan/tilt gimbal driver for two SG90 servos on the ESP32's LEDC PWM
// peripheral. Self-contained -- copy servo.h/servo.c as-is into the
// camera firmware's main/ later and drive gimbal_set_angles() from the
// CV pipeline's tracking loop.

typedef enum {
    SERVO_PAN = 0,
    SERVO_TILT = 1,
} servo_id_t;

// Configures LEDC timer/channels and centers both servos at 90 degrees.
void servo_init(void);

// angle_deg is clamped to [0, 180].
void servo_set_angle(servo_id_t servo, float angle_deg);
