"""Fingerprint unlock on Linux, against a stand-in for fprintd on a private message bus."""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import desktop_biometrics
import password_app

INTERFACES = """<node>
<interface name="net.reactivated.Fprint.Manager">
  <method name="GetDefaultDevice"><arg type="o" direction="out"/></method>
</interface>
<interface name="net.reactivated.Fprint.Device">
  <method name="ListEnrolledFingers"><arg type="s" direction="in"/><arg type="as" direction="out"/></method>
  <method name="Claim"><arg type="s" direction="in"/></method>
  <method name="Release"/>
  <method name="VerifyStart"><arg type="s" direction="in"/></method>
  <method name="VerifyStop"/>
  <signal name="VerifyStatus"><arg type="s"/><arg type="b"/></signal>
</interface></node>"""
DEVICE = "/net/reactivated/Fprint/Device/0"
MATCH, NO_MATCH, UNCLEAR = ("verify-match", True), ("verify-no-match", True), ("verify-retry-scan", False)


class Reader:
    """fprintd's side: [touches] are the answers, one list for each VerifyStart."""

    def __init__(self, address: str) -> None:
        self.touches: list[list[tuple[str, bool]]] = []
        self.fingers = ["right-index-finger"]
        self.calls: list[str] = []
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._serve, args=(address,), daemon=True)
        self.thread.start()
        if not self.ready.wait(10):
            raise RuntimeError("the stand-in reader did not start")

    def _serve(self, address: str) -> None:
        from gi.repository import Gio, GLib

        self.context = GLib.MainContext.new()
        self.context.push_thread_default()
        self.loop = GLib.MainLoop.new(self.context, False)
        self.bus = connect(address)
        for info, path in zip(Gio.DBusNodeInfo.new_for_xml(INTERFACES).interfaces,
                              ("/net/reactivated/Fprint/Manager", DEVICE), strict=True):
            self.bus.register_object(path, info, self._called, None, None)
        self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                           GLib.Variant("(su)", ("net.reactivated.Fprint", 0)), None, Gio.DBusCallFlags.NONE, -1, None)
        self.ready.set()
        self.loop.run()

    def _called(self, _bus, _sender, _path, _interface, method, _arguments, invocation) -> None:
        from gi.repository import GLib

        self.calls.append(method)
        answer = {
            "GetDefaultDevice": lambda: GLib.Variant("(o)", (DEVICE,)),
            "ListEnrolledFingers": lambda: GLib.Variant("(as)", (self.fingers,)),
        }.get(method, lambda: None)()
        invocation.return_value(answer)
        if method == "VerifyStart":
            for result in self.touches.pop(0) if self.touches else []:
                self.bus.emit_signal(None, DEVICE, "net.reactivated.Fprint.Device", "VerifyStatus",
                                     GLib.Variant("(sb)", result))

    def stop(self) -> None:
        self.loop.quit()
        self.thread.join(5)
        self.bus.close_sync(None)


def connect(address: str):
    from gi.repository import Gio

    flags = Gio.DBusConnectionFlags
    return Gio.DBusConnection.new_for_address_sync(
        address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None
    )


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("dbus-daemon"), "needs Linux and dbus-daemon")
class FingerprintTests(unittest.TestCase):
    def setUp(self):
        # Not Gio.TestDBus: it clears DISPLAY for the whole process.
        self.daemon = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                                       stdout=subprocess.PIPE, text=True)
        self.address = self.daemon.stdout.readline().strip()
        self.reader = Reader(self.address)
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "local-password" / "fingerprint-unlock"
        self.bus = connect(self.address)
        self.bus.set_exit_on_close(False)
        self.finger = desktop_biometrics.LinuxFingerprint(self.path, self.bus)
        self.addCleanup(patch.stopall)

    def tearDown(self):
        self.bus.close_sync(None)
        self.reader.stop()
        self.daemon.terminate()
        self.daemon.wait(10)
        self.daemon.stdout.close()
        self.directory.cleanup()

    def turn_on(self, secret="correct horse battery staple"):
        self.reader.touches = [[MATCH]]
        self.assertTrue(self.finger.save(secret))
        self.reader.calls.clear()

    def test_offered_only_with_a_finger_set_up(self):
        self.assertTrue(self.finger.available())
        self.reader.fingers = []
        self.assertFalse(self.finger.available())

    def test_not_offered_without_the_service(self):
        with patch.object(desktop_biometrics, "_FPRINT", "net.reactivated.Missing"):
            self.assertFalse(self.finger.available())

    def test_turning_it_on_needs_a_match_and_writes_no_passphrase(self):
        self.reader.touches = [[NO_MATCH]] * 3
        self.assertFalse(self.finger.save("correct horse battery staple"))
        self.assertFalse(self.finger.has_item())
        self.assertFalse(self.finger.ready())
        self.turn_on()
        for file in Path(self.directory.name).rglob("*"):
            if file.is_file():
                self.assertNotIn(b"horse", file.read_bytes())

    def test_a_match_gives_the_passphrase_and_lets_the_reader_go(self):
        self.turn_on()
        self.reader.touches = [[UNCLEAR, MATCH]]
        said = []
        self.assertEqual(self.finger.read("", said.append), "correct horse battery staple")
        self.assertEqual(len(said), 1)
        self.assertEqual(self.reader.calls[-4:], ["Claim", "VerifyStart", "VerifyStop", "Release"])
        self.assertTrue(self.finger.ready())

    def test_three_wrong_fingers_ask_for_the_passphrase(self):
        self.turn_on()
        self.reader.touches = [[NO_MATCH], [NO_MATCH], [NO_MATCH], [MATCH]]
        self.assertIsNone(self.finger.read(""))
        self.assertEqual(self.reader.calls.count("VerifyStart"), 3)
        self.assertFalse(self.finger.ready())
        self.assertIsNone(self.finger.read(""))  # The next match alone is not enough.
        self.assertTrue(self.finger.has_item())
        self.finger.remember("correct horse battery staple")
        self.assertEqual(self.finger.read(""), "correct horse battery staple")

    def test_a_new_finger_asks_for_the_passphrase(self):
        self.turn_on()
        self.reader.fingers.append("left-thumb")
        self.reader.touches = [[MATCH]]
        self.assertIsNone(self.finger.read(""))
        self.assertNotIn("VerifyStart", self.reader.calls)
        self.assertFalse(self.finger.ready())

    def test_a_restart_asks_for_the_passphrase(self):
        self.turn_on()
        again = desktop_biometrics.LinuxFingerprint(self.path, self.bus)
        self.assertTrue(again.has_item())
        self.assertIsNone(again.read(""))

    def test_nothing_is_remembered_while_it_is_off(self):
        self.finger.remember("correct horse battery staple")
        self.assertFalse(self.finger.ready())
        self.turn_on()
        self.finger.remove()
        self.assertFalse(self.finger.has_item())
        self.assertIsNone(self.finger._secret)

    def test_a_changed_passphrase_asks_for_no_finger(self):
        self.turn_on()
        self.assertTrue(self.finger.save("another passphrase"))
        self.assertNotIn("VerifyStart", self.reader.calls)
        self.assertEqual(self.finger._secret, "another passphrase")

    def test_the_memory_is_closed_only_while_locked_with_a_passphrase(self):
        with patch.object(desktop_biometrics, "_set_memory_readable") as readable:
            self.finger.guard(locked=True)
            self.turn_on()
            self.finger.guard(locked=False)
            self.finger.guard(locked=True)
            self.finger.forget()
            self.finger.guard(locked=True)
        self.assertEqual([call.args[0] for call in readable.call_args_list], [True, True, False, True])

    def in_background(self):
        result, cancelled = {}, threading.Event()
        thread = threading.Thread(target=lambda: result.update(value=self.finger.read("", None, cancelled)))
        thread.start()
        deadline = time.monotonic() + 10
        while "VerifyStart" not in self.reader.calls and time.monotonic() < deadline:
            time.sleep(0.01)
        return thread, result, cancelled

    def test_cancel_stops_the_reader_and_keeps_the_passphrase(self):
        self.turn_on()
        thread, result, cancelled = self.in_background()
        cancelled.set()
        thread.join(5)
        self.assertEqual(result, {"value": None})
        self.assertEqual(self.reader.calls[-2:], ["VerifyStop", "Release"])
        self.assertTrue(self.finger.ready())

    def test_another_program_cannot_say_that_the_finger_matched(self):
        from gi.repository import GLib

        self.turn_on()
        thread, result, cancelled = self.in_background()
        other = connect(self.address)
        for target in (None, self.bus.get_unique_name()):
            other.emit_signal(target, DEVICE, "net.reactivated.Fprint.Device", "VerifyStatus",
                              GLib.Variant("(sb)", MATCH))
        other.flush_sync(None)
        thread.join(1)
        self.assertTrue(thread.is_alive(), "a match from another program was believed")
        cancelled.set()
        thread.join(5)
        self.assertEqual(result, {"value": None})
        other.close_sync(None)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
class ClosedMemoryTests(unittest.TestCase):
    def test_other_programs_cannot_read_the_memory(self):
        code = ("import ctypes, desktop_biometrics; prctl = ctypes.CDLL(None).prctl; before = prctl(3, 0, 0, 0, 0); "
                "desktop_biometrics._set_memory_readable(False); print(before, prctl(3, 0, 0, 0, 0)); "
                "desktop_biometrics._set_memory_readable(True); print(prctl(3, 0, 0, 0, 0))")
        ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                             cwd=Path(desktop_biometrics.__file__).parent)
        self.assertEqual(ran.stdout.split(), ["1", "0", "1"], ran.stderr)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux only")
class FingerprintWindowTests(unittest.TestCase):
    """The app's side: when it asks for a finger, and what it does with the answer."""

    def setUp(self):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        self.gtk = Gtk
        self.directory = tempfile.TemporaryDirectory()
        environment = patch.dict(os.environ, {"XDG_DATA_HOME": self.directory.name})
        environment.start()
        self.addCleanup(patch.stopall)
        # Closing this process's memory would outlast the test.
        self.readable = patch.object(desktop_biometrics, "_set_memory_readable").start()
        self.finger = desktop_biometrics.LinuxFingerprint(Path(self.directory.name) / "fingerprint-unlock")
        patch.object(self.finger, "_enrolled", return_value=("left-thumb",)).start()
        self.verify = patch.object(self.finger, "verify", return_value="match").start()
        patch("desktop_biometrics.store", return_value=self.finger).start()
        password_app.install_styles(Gtk, Gdk)
        self.window = password_app.PasswordWindow(Gtk, Gdk)
        self.tried = []

    def tearDown(self):
        self.window.window.destroy()
        while self.gtk.events_pending():
            self.gtk.main_iteration_do(False)
        self.directory.cleanup()

    def attempt(self, secret):
        self.tried.append(secret)
        if secret != "right passphrase":
            raise ValueError("That passphrase is wrong.")

    def type_passphrase(self, text):
        """Fill in the next passphrase window and choose Continue."""
        from gi.repository import GLib

        def fill():
            for window in self.gtk.Window.list_toplevels():
                if isinstance(window, self.gtk.Dialog) and window.get_visible():
                    # The window that asks for a finger may still be open, and has no entry.
                    for entry in window.get_content_area().get_children():
                        if isinstance(entry, self.gtk.Entry):
                            entry.set_text(text)
                            window.response(self.gtk.ResponseType.OK)
                            return False
            return True

        GLib.timeout_add(20, fill)

    def turn_on(self):
        self.finger.path.write_text("on\n", encoding="utf-8")

    def test_the_switch_is_named_and_never_offered_by_itself(self):
        self.assertFalse(self.window.biometric_button.get_active())
        with patch.object(self.gtk, "MessageDialog", side_effect=AssertionError("offered")):
            self.window._offer_biometrics("right passphrase")
            for _ in range(10):
                self.window._count_passphrase_unlock("right passphrase")

    def test_typed_once_then_the_finger_opens_it(self):
        self.turn_on()
        self.type_passphrase("right passphrase")
        self.assertEqual(self.window._prompt_passphrase(confirm=False, attempt=self.attempt), "right passphrase")
        self.verify.assert_not_called()
        self.assertEqual(self.window._prompt_passphrase(confirm=False, attempt=self.attempt), "right passphrase")
        self.verify.assert_called_once()

    def test_an_outdated_passphrase_is_forgotten_and_the_switch_stays_on(self):
        self.turn_on()
        self.finger.remember("old passphrase")
        self.type_passphrase("right passphrase")
        self.assertEqual(self.window._prompt_passphrase(confirm=False, attempt=self.attempt), "right passphrase")
        self.assertEqual(self.tried, ["old passphrase", "right passphrase"])
        self.assertTrue(self.finger.has_item())
        self.assertEqual(self.finger._secret, "right passphrase")

    def test_use_passphrase_cancels_the_reader(self):
        from gi.repository import GLib

        self.turn_on()
        self.finger.remember("right passphrase")
        stopped = []

        def wait(progress, cancelled):
            progress("That finger did not match. Try again.")
            stopped.append(cancelled.wait(10))
            return "cancelled"

        self.verify.side_effect = wait
        seen = []

        def choose():
            for window in self.gtk.Window.list_toplevels():
                if isinstance(window, self.gtk.Dialog) and window.get_visible():
                    seen.extend(child.get_text() for child in window.get_content_area().get_children()
                                if isinstance(child, self.gtk.Label))
                    window.response(self.gtk.ResponseType.CANCEL)
                    return False
            return True

        GLib.timeout_add(100, choose)
        self.assertIsNone(self.window._biometric_unlock(self.attempt))
        self.assertEqual(stopped, [True])
        self.assertIn("That finger did not match. Try again.", seen)
        self.assertTrue(self.finger.ready())

    def test_locking_closes_the_memory_and_a_file_window_opens_it(self):
        self.turn_on()
        self.finger.remember("right passphrase")
        self.window._lock_saved()
        self.readable.assert_called_with(False)
        during = []

        def run(_chooser):
            during.append(self.readable.call_args.args[0])
            return self.gtk.ResponseType.CANCEL

        with patch.object(self.gtk.FileChooserNative, "run", run):
            self.window._choose_path("Open", self.gtk.FileChooserAction.OPEN, "Open")
        self.assertEqual(during, [True])
        self.readable.assert_called_with(False)

    def test_turning_it_on_and_failing(self):
        self.assertTrue(self.window._turn_on_biometrics("right passphrase"))
        self.assertTrue(self.window.biometric_button.get_active())
        self.finger.remove()
        self.verify.return_value = "no-match"
        with patch.object(self.window, "_show_notice") as notice:
            self.assertFalse(self.window._turn_on_biometrics("right passphrase"))
        self.assertIn("did not match", notice.call_args.args[1])
        self.assertFalse(self.window.biometric_button.get_active())


if __name__ == "__main__":
    unittest.main()
