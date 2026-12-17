"""Opt-in camera diagnostic: reads one frame, never saves or transmits it."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.capture import open_capture

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    args = parser.parse_args()
    if args.index < 0:
        parser.error("index must be nonnegative")
    import cv2
    cap = open_capture(args.index, cv2)
    try:
        if not cap.isOpened():
            print("Camera could not be opened. Check USB, index, privacy settings and other apps.")
            return 1
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        for _ in range(10):
            ok, frame = cap.read()
            if ok and frame is not None:
                print(f"Camera {args.index}: {frame.shape[1]}x{frame.shape[0]}, backend={cap.getBackendName()}")
                return 0
        print("Camera opened, but no frame arrived.")
        return 1
    finally:
        cap.release()

if __name__ == "__main__":
    raise SystemExit(main())
