"""Face detection + recognition shared by enroll_faces.py, train_faces.py,
and display.py.

Detection: Haar cascade (frontal face). Finds *where* faces are.
Recognition: LBPH (Local Binary Patterns Histograms). Identifies *whose*
face it is, by comparing against faces trained in train_faces.py.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

CASCADE_PATH = "/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml"

FACES_DIR = Path(__file__).parent / "faces"
MODEL_DIR = Path(__file__).parent / "face_model"
MODEL_PATH = MODEL_DIR / "lbph.yml"
LABELS_PATH = MODEL_DIR / "labels.json"

FACE_SIZE = (200, 200)  # all face crops are normalized to this before LBPH

# LBPH predict() returns a distance, not a probability -- lower is a better
# match. This threshold was picked empirically as a starting point; tighten
# it (lower) if you get false positives, loosen it if real matches are
# coming back as "Unknown".
CONFIDENCE_THRESHOLD = 80.0


@dataclass
class DetectedFace:
    box: tuple[int, int, int, int]  # x, y, w, h
    name: str
    distance: float | None  # None when no model is trained yet


def load_detector() -> cv2.CascadeClassifier:
    detector = cv2.CascadeClassifier(CASCADE_PATH)
    if detector.empty():
        raise RuntimeError(
            f"failed to load cascade from {CASCADE_PATH} -- "
            "run: sudo apt-get install -y opencv-data"
        )
    return detector


def to_face_crop(gray_frame: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    return cv2.resize(gray_frame[y : y + h, x : x + w], FACE_SIZE)


class FaceIdentifier:
    """Wraps the Haar detector and (if trained) the LBPH recognizer."""

    def __init__(self) -> None:
        self.detector = load_detector()
        self.recognizer = None
        self.labels: dict[int, str] = {}
        if MODEL_PATH.exists() and LABELS_PATH.exists():
            self.recognizer = cv2.face.LBPHFaceRecognizer_create()
            self.recognizer.read(str(MODEL_PATH))
            self.labels = {int(k): v for k, v in json.loads(LABELS_PATH.read_text()).items()}
            print(f"loaded face model: {list(self.labels.values())}")
        else:
            print("no trained face model found -- will only detect, not identify "
                  "(run enroll_faces.py then train_faces.py)")

    def identify(self, frame: np.ndarray) -> list[DetectedFace]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        boxes = self.detector.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60)
        )

        results = []
        for box in boxes:
            box = tuple(int(v) for v in box)
            if self.recognizer is None:
                results.append(DetectedFace(box=box, name="face", distance=None))
                continue

            face_crop = to_face_crop(gray, box)
            label, distance = self.recognizer.predict(face_crop)
            if distance <= CONFIDENCE_THRESHOLD:
                name = self.labels.get(label, "Unknown")
            else:
                name = "Unknown"
            results.append(DetectedFace(box=box, name=name, distance=distance))
        return results


def draw_faces(frame: np.ndarray, faces: list[DetectedFace]) -> np.ndarray:
    for face in faces:
        x, y, w, h = face.box
        label = face.name
        if face.distance is not None:
            label += f" ({face.distance:.0f})"
        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 2)
        cv2.putText(
            frame, label, (x, y - 10),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2,
        )
    return frame
