import sys
import unittest
from unittest import mock

import system_lock


class SleepDetectorTests(unittest.TestCase):
    def test_regular_ticks_are_not_sleep(self):
        detector = system_lock.SleepDetector(gap=30)
        self.assertFalse(detector.slept(1000.0, 50.0))
        for step in (5.0, 10.0, 16.0, 40.0):
            self.assertFalse(detector.slept(1000.0 + step, 50.0 + step))

    def test_a_busy_app_that_missed_ticks_is_not_sleep(self):
        # Both clocks moved 10 minutes: the app was busy (or a test did not run its loop).
        detector = system_lock.SleepDetector(gap=30)
        detector.slept(1000.0, 50.0)
        self.assertFalse(detector.slept(1600.0, 650.0))

    def test_a_long_sleep_is_reported_once(self):
        # The wall clock moved 10 minutes, the awake clock 5 seconds.
        detector = system_lock.SleepDetector(gap=30)
        detector.slept(1000.0, 50.0)
        self.assertTrue(detector.slept(1600.0, 55.0))
        self.assertFalse(detector.slept(1605.0, 60.0))

    def test_the_awake_clock_moves_forward(self):
        first = system_lock.awake_seconds()
        self.assertGreaterEqual(system_lock.awake_seconds(), first)
        self.assertFalse(system_lock.SleepDetector().slept())


class ScreenLockWatchTests(unittest.TestCase):
    def test_only_the_change_to_locked_counts(self):
        watch = system_lock.ScreenLockWatch()
        self.assertFalse(watch.just_locked(False))
        self.assertTrue(watch.just_locked(True))
        self.assertFalse(watch.just_locked(True))
        self.assertFalse(watch.just_locked(False))
        self.assertTrue(watch.just_locked(True))

    def test_a_session_locked_from_the_start_never_counts(self):
        watch = system_lock.ScreenLockWatch()
        for _ in range(3):
            self.assertFalse(watch.just_locked(True))


class ScreenLockTests(unittest.TestCase):
    def test_an_unknown_answer_is_not_locked(self):
        with mock.patch.object(system_lock._linux, "locked", side_effect=RuntimeError("no bus")), \
                mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(system_lock.screen_locked())

    def test_no_screen_saver_service_is_not_locked(self):
        saver = system_lock._LinuxScreenSaver()
        saver._services = ()
        saver._bus = object()
        self.assertFalse(saver.locked())

    @unittest.skipUnless(sys.platform == "linux", "Linux only")
    def test_one_late_answer_does_not_stop_the_watch(self):
        # GNOME answers "unlocked", then too late, then "locked"; the other service starts only later.
        gnome = iter([False, TimeoutError(), True, TimeoutError()])
        other = iter([RuntimeError("no such name"), True])

        class Bus:
            def call_sync(self, name, *_args):
                answer = next(gnome if name == "org.gnome.ScreenSaver" else other)
                if isinstance(answer, Exception):
                    raise answer
                return mock.Mock(unpack=lambda: (answer,))

        saver = system_lock._LinuxScreenSaver()
        saver._bus = Bus()
        self.assertEqual([saver.locked() for _ in range(4)], [False, False, True, True])

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "macOS and Windows only")
    def test_the_system_call_answers_without_error(self):
        # A CI runner has an unlocked session: this checks the call itself works.
        self.assertIsInstance(system_lock.screen_locked(), bool)


if __name__ == "__main__":
    unittest.main()
