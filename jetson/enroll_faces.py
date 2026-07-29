"""Capture labeled face samples from the live ESP32-CAM feed for training.

Usage:
    python3 jetson/enroll_faces.py <name>

Move your head slightly (angle, distance, expression) while it captures --
variety in the samples is what makes LBPH recognition robust later. Saves
grayscale, normalized face crops to jetson/faces/<name>/. Press 'q' to stop
early.
"""

import sys

import cv2

from face_id import FACES_DIR, load_detector, to_face_crop
from stream import frames

SAMPLES_PER_PERSON = 40
CAPTURE_EVERY_N_FRAMES = 3  # skip frames so consecutive samples aren't near-duplicates


def main() -> None:
    if len(sys.argv) != 2:
        print(f"usage: python3 {sys.argv[0]} <name>")
        sys.exit(1)
    name = sys.argv[1]

    out_dir = FACES_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = len(list(out_dir.glob("*.jpg")))

    detector = load_detector()
    cv2.namedWindow("Enroll", cv2.WINDOW_NORMAL)

    captured = 0
    frame_num = 0
    stream = frames()
    try:
        for frame in stream:
            frame_num += 1
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            boxes = detector.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
            )

            display = frame.copy()
            for box in boxes:
                x, y, w, h = box
                cv2.rectangle(display, (x, y), (x + w, y + h), (0, 255, 0), 2)

            if len(boxes) == 1 and frame_num % CAPTURE_EVERY_N_FRAMES == 0:
                face_crop = to_face_crop(gray, tuple(int(v) for v in boxes[0]))
                out_path = out_dir / f"{existing + captured:04d}.jpg"
                cv2.imwrite(str(out_path), face_crop)
                captured += 1

            cv2.putText(
                display, f"{name}: {captured}/{SAMPLES_PER_PERSON}", (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2,
            )
            cv2.imshow("Enroll", display)

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
            if captured >= SAMPLES_PER_PERSON:
                print(f"captured {captured} samples for '{name}'")
                break
    finally:
        stream.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
