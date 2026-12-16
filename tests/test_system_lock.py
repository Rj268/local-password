import sys
import unittest
from unittest import mock

import system_lock


class SleepDetectorTests(unittest.TestCase):
    def test_regular_ticks_are_not_sleep(self):
        detector = system_lock.SleepDetector(gap=30)
        self.assertFalse(detector.slept(1000.0))
        for now in (1005.0, 1010.0, 1016.0, 1040.0):
            self.assertFalse(detector.slept(now))

    def test_a_long_gap_is_sleep_once(self):
        detector = system_lock.SleepDetector(gap=30)
        detector.slept(1000.0)
        self.assertTrue(detector.slept(1600.0))
        self.assertFalse(detector.slept(1605.0))


class ScreenLockTests(unittest.TestCase):
    def test_an_unknown_answer_is_not_locked(self):
        with mock.patch.object(system_lock._linux, "locked", side_effect=RuntimeError("no bus")), \
                mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(system_lock.screen_locked())

    def test_no_screen_saver_service_is_not_locked(self):
        saver = system_lock._LinuxScreenSaver()
        saver._services = []
        saver._bus = object()
        self.assertFalse(saver.locked())

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "macOS and Windows only")
    def test_the_system_call_answers_without_error(self):
        # A CI runner has an unlocked session: this checks the call itself works.
        self.assertIsInstance(system_lock.screen_locked(), bool)


if __name__ == "__main__":
    unittest.main()
