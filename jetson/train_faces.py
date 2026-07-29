"""Train the LBPH face recognizer from samples captured by enroll_faces.py.

Usage:
    python3 jetson/train_faces.py

Reads jetson/faces/<name>/*.jpg for every enrolled person, trains one LBPH
model across all of them, and writes jetson/face_model/lbph.yml +
labels.json. Re-run this after enrolling anyone new.
"""

import json
import sys

import cv2
import numpy as np

from face_id import FACES_DIR, MODEL_DIR, MODEL_PATH, LABELS_PATH


def main() -> None:
    if not FACES_DIR.exists():
        print(f"no {FACES_DIR} directory -- run enroll_faces.py first")
        sys.exit(1)

    people = sorted(p.name for p in FACES_DIR.iterdir() if p.is_dir())
    if not people:
        print(f"no enrolled faces found under {FACES_DIR} -- run enroll_faces.py first")
        sys.exit(1)

    samples = []
    label_ids = []
    labels = {}
    for label_id, name in enumerate(people):
        labels[label_id] = name
        image_paths = list((FACES_DIR / name).glob("*.jpg"))
        for image_path in image_paths:
            img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            samples.append(img)
            label_ids.append(label_id)
        print(f"{name}: {len(image_paths)} samples")

    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.train(samples, np.array(label_ids))

    MODEL_DIR.mkdir(exist_ok=True)
    recognizer.write(str(MODEL_PATH))
    LABELS_PATH.write_text(json.dumps(labels, indent=2))
    print(f"trained on {len(samples)} samples across {len(people)} people -> {MODEL_PATH}")


if __name__ == "__main__":
    main()
