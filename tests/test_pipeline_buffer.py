from __future__ import annotations

import unittest

from backend.app.pipeline import FramePacket, RollingFrameBuffer


class RollingFrameBufferTest(unittest.TestCase):
    def test_delayed_pop_returns_oldest_eligible_frame(self) -> None:
        buffer = RollingFrameBuffer(max_seconds=20)
        for index, timestamp in enumerate((0.0, 2.0, 4.0, 6.0)):
            buffer.append(FramePacket(source_id="cam-a", frame_index=index, captured_at=timestamp, frame=None))

        packet = buffer.pop_delayed_frame(5.0)
        self.assertIsNotNone(packet)
        self.assertEqual(packet.frame_index, 0)
        self.assertEqual(buffer.depth(), 3)

    def test_ready_frame_requires_real_time_delay(self) -> None:
        buffer = RollingFrameBuffer(max_seconds=20)
        for index, timestamp in enumerate((10.0, 10.2, 10.4)):
            buffer.append(FramePacket(source_id="cam-a", frame_index=index, captured_at=timestamp, frame=None))

        self.assertIsNone(buffer.pop_ready_frame(15.1, 5.5))
        packet = buffer.pop_ready_frame(15.5, 5.0)
        self.assertIsNotNone(packet)
        self.assertEqual(packet.frame_index, 2)

    def test_buffer_trims_old_frames(self) -> None:
        buffer = RollingFrameBuffer(max_seconds=3)
        for index, timestamp in enumerate((0.0, 1.0, 2.0, 5.5)):
            buffer.append(FramePacket(source_id="cam-a", frame_index=index, captured_at=timestamp, frame=None))

        self.assertEqual(buffer.depth(), 1)
        self.assertAlmostEqual(buffer.buffered_seconds(), 0.0)


if __name__ == "__main__":
    unittest.main()
