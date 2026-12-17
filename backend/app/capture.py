"""Camera acquisition shared by the worker and the diagnostic utility."""
import os
import sys

def open_capture(target, cv2=None):
    if cv2 is None:
        import cv2
    if not isinstance(target, int) or sys.platform != "win32":
        return cv2.VideoCapture(target)
    preference = os.getenv("SENTINEL_CAMERA_BACKEND", "auto").lower()
    backends = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "any": cv2.CAP_ANY}
    if preference != "auto" and preference not in backends:
        raise ValueError("SENTINEL_CAMERA_BACKEND must be auto, dshow, msmf or any")
    choices = list(backends.values()) if preference == "auto" else [backends[preference]]
    for backend in choices:
        capture = cv2.VideoCapture(target, backend)
        if capture.isOpened():
            return capture
        capture.release()
    # Return the final released handle so callers can report a clear failure.
    return capture
