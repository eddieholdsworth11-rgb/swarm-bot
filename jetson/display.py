"""Live display + face recognition for the ESP32-CAM streamer.

Run enroll_faces.py then train_faces.py first to identify specific people;
without a trained model this still runs, just labeling every detected face
as "face" instead of a name.
"""

import cv2

from face_id import FaceIdentifier, draw_faces
from stream import frames


def main() -> None:
    identifier = FaceIdentifier()
    cv2.namedWindow("ESP32-CAM", cv2.WINDOW_NORMAL)

    stream = frames()
    try:
        for frame in stream:
            faces = identifier.identify(frame)
            frame = draw_faces(frame, faces)

            cv2.imshow("ESP32-CAM", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        stream.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
