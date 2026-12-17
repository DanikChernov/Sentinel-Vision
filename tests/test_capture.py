import unittest
from unittest.mock import Mock, patch
from backend.app.capture import open_capture

class CaptureTests(unittest.TestCase):
    def test_windows_fallback_releases_failed_backend(self):
        cv = Mock(CAP_DSHOW=700, CAP_MSMF=1400, CAP_ANY=0)
        failed, working = Mock(), Mock()
        failed.isOpened.return_value = False
        working.isOpened.return_value = True
        cv.VideoCapture.side_effect = [failed, working]
        with patch("backend.app.capture.sys.platform", "win32"), patch.dict("os.environ", {"SENTINEL_CAMERA_BACKEND":"auto"}):
            self.assertIs(open_capture(1, cv), working)
        failed.release.assert_called_once()
        self.assertEqual(cv.VideoCapture.call_count, 2)

    def test_stream_uses_normal_backend(self):
        cv = Mock()
        with patch("backend.app.capture.sys.platform", "win32"):
            self.assertIs(open_capture("sample.mp4", cv), cv.VideoCapture.return_value)
        cv.VideoCapture.assert_called_once_with("sample.mp4")

    def test_explicit_windows_backend(self):
        cv = Mock(CAP_DSHOW=700, CAP_MSMF=1400, CAP_ANY=0)
        cv.VideoCapture.return_value.isOpened.return_value = True
        with patch("backend.app.capture.sys.platform", "win32"), patch.dict("os.environ", {"SENTINEL_CAMERA_BACKEND":"msmf"}):
            open_capture(0, cv)
        cv.VideoCapture.assert_called_once_with(0, 1400)
