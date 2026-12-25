"""Moving logins to and from other password managers on a Mac (app_transfer, Settings).

The library itself is built and called on a macOS 26 runner (tools/check_mac_transfer.py). These
tests keep both sides' names in step and run the window's side with a stand-in for macOS.
"""

import ctypes
import json
import os
import plistlib
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_transfer
import credential_exchange
from vault_model import SavedPassword

try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    HAS_DISPLAY = Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    HAS_DISPLAY = False

ROOT = Path(__file__).resolve().parents[1]
TRANSFER = ROOT / "packaging/macos/transfer"


def exchange(*items):
    return json.dumps(credential_exchange.export_header(list(items), b"0" * 16))


class PackageTests(unittest.TestCase):
    def test_swift_and_python_name_the_same_functions_and_codes(self):
        swift = (TRANSFER / "Transfer.swift").read_text(encoding="utf-8")
        python = (ROOT / "app_transfer.py").read_text(encoding="utf-8")
        exported = set(re.findall(r'@_cdecl\("(\w+)"\)', swift))
        self.assertEqual(exported, set(re.findall(r"library\.(lp_transfer_\w+)\.argtypes", python)))
        # Swift hides a function that is not public from the library's users, @_cdecl or not.
        self.assertEqual(set(re.findall(r'@_cdecl\("(\w+)"\)\npublic func ', swift)), exported)
        build = (TRANSFER / "build.sh").read_text(encoding="utf-8")
        checked = build.split("for function in", 1)[1].split(";", 1)[0].split()
        self.assertEqual({f"lp_transfer_{name}" for name in checked}, exported)
        for name, code in (("done", app_transfer.DONE), ("cancelled", app_transfer.CANCELLED),
                           ("failed", app_transfer.FAILED)):
            self.assertIn(f"private let {name}: Int32 = {code}\n", swift)
        self.assertNotRegex(swift, r"URLSession|NWConnection|FileManager|write\(to")

    def test_the_app_and_its_extension_say_they_take_transfers(self):
        spec = (ROOT / "packaging/macos/LocalPassword.spec").read_text(encoding="utf-8")
        self.assertIn("'NSUserActivityTypes': ['ASCredentialExchangeActivity']", spec)
        ios = plistlib.loads((ROOT / "ios/App/Info.plist").read_bytes())
        self.assertEqual(ios["NSUserActivityTypes"], ["ASCredentialExchangeActivity"])
        info = plistlib.loads((ROOT / "packaging/macos/autofill/Info.plist").read_bytes())
        capabilities = info["NSExtension"]["NSExtensionAttributes"]["ASCredentialProviderExtensionCapabilities"]
        self.assertIs(capabilities["SupportsCredentialExchange"], True)
        self.assertEqual(capabilities["SupportedCredentialExchangeVersions"], ["1.0"])

    def test_the_library_is_built_for_macos_26_and_signed_with_the_app(self):
        info = plistlib.loads((TRANSFER / "Info.plist").read_bytes())
        self.assertEqual(info["LSMinimumSystemVersion"], "@MINIMUM@")
        build = (TRANSFER / "build.sh").read_text(encoding="utf-8")
        self.assertIn("MINIMUM=26.0", build)
        self.assertIn(f"NAME={app_transfer.TRANSFER_BUNDLE.removesuffix('.bundle')}\n", build)
        whole = (ROOT / "packaging/macos/build.sh").read_text(encoding="utf-8")
        self.assertLess(whole.index("transfer/build.sh \"$APP\""), whole.index("verify_bundle.py \"$APP\""))
        for script in ("sign.sh", "verify_bundle.py"):
            self.assertIn(app_transfer.TRANSFER_BUNDLE, (ROOT / "packaging/macos" / script).read_text(encoding="utf-8"))


class LibraryPathTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        contents = Path(directory.name).resolve() / "Contents"
        self.program = contents / "MacOS" / "LocalPassword"
        self.library = contents / "PlugIns" / app_transfer.TRANSFER_BUNDLE / "Contents/MacOS/LocalPasswordTransfer"
        for path in (self.program, self.library):
            path.parent.mkdir(parents=True)
            path.write_bytes(b"")

    def found(self, darwin="25.1.0", platform="darwin", autofill=True):
        with mock.patch.object(sys, "platform", platform), \
                mock.patch.object(sys, "executable", str(self.program)), \
                mock.patch("app_transfer.platform.release", return_value=darwin), \
                mock.patch("app_transfer.system_logins.available", return_value=autofill):
            return app_transfer.library_path()

    def test_only_the_mac_app_with_autofill_on_macos_26_has_it(self):
        self.assertEqual(self.found(), self.library)
        self.assertEqual(self.found(darwin="26.0.0"), self.library)
        self.assertIsNone(self.found(darwin="24.6.0"))  # macOS 15
        self.assertIsNone(self.found(darwin="unknown"))
        self.assertIsNone(self.found(platform="linux"))
        self.assertIsNone(self.found(autofill=False))
        self.library.unlink()
        self.assertIsNone(self.found())

    def test_a_library_that_does_not_load_is_no_exchange(self):
        with mock.patch("app_transfer.library_path", return_value=self.library):
            self.assertIsNone(app_transfer.load())


class FakeLibrary:
    """Keeps the C functions it is given, as the Swift side does, and calls them later."""

    def __init__(self):
        self.calls = []
        self.lp_transfer_listen = mock.Mock(side_effect=self._keep("listen", True))
        self.lp_transfer_receive = mock.Mock(side_effect=self._keep("receive"))
        self.lp_transfer_choose = mock.Mock(side_effect=self._keep("choose"))
        self.lp_transfer_send = mock.Mock(side_effect=self._keep("send"))
        self.lp_transfer_forget = mock.Mock(side_effect=self._keep("forget"))

    def _keep(self, name, result=None):
        def call(*args):
            self.calls.append((name, args))
            return result
        return call


class CallTests(unittest.TestCase):
    def setUp(self):
        self.library = FakeLibrary()
        self.transfer = app_transfer.AppTransfer(self.library)

    def answer(self, code, raw=b""):
        handler = self.library.calls[-1][1][-1]
        buffer = ctypes.create_string_buffer(raw)
        handler(code, ctypes.addressof(buffer) if raw else None, len(raw))

    def test_a_token_reaches_the_listener(self):
        seen = []
        self.assertTrue(self.transfer.listen(seen.append, lambda: seen.append("quit"), lambda link: seen.append(link)))
        token, quitting, opened = self.library.calls[-1][1]
        token(b"6F9619FF-8B86-D011-B42D-00C04FC964FF")
        token(None)
        opened(b"otpauth://totp/Site?secret=JBSWY3DPEHPK3PXP")
        quitting()
        self.assertEqual(seen, ["6F9619FF-8B86-D011-B42D-00C04FC964FF", "otpauth://totp/Site?secret=JBSWY3DPEHPK3PXP", "quit"])

    def test_replies_carry_the_code_and_the_whole_text(self):
        seen = []
        self.transfer.receive("token", lambda *reply: seen.append(reply))
        self.assertEqual(self.library.calls[-1][1][0], b"token")
        self.answer(app_transfer.DONE, '{"title":"Café"}'.encode())
        self.transfer.choose("send your logins", lambda *reply: seen.append(reply))
        self.answer(app_transfer.CANCELLED)
        self.transfer.send({"title": "Café"}, lambda *reply: seen.append(reply))
        data, length = self.library.calls[-1][1][:2]
        self.assertEqual((json.loads(data), length), ({"title": "Café"}, len(data)))
        self.answer(app_transfer.FAILED, b"domain 5")
        self.assertEqual(seen, [(0, '{"title":"Café"}'), (1, ""), (2, "domain 5")])

    def test_a_reply_that_is_still_awaited_is_never_freed(self):
        self.transfer.choose("send", lambda *_reply: None)
        waiting = self.library.calls[-1][1][-1]
        for _ in range(20):
            self.transfer.receive("token", lambda *_reply: None)
            self.answer(app_transfer.DONE)
        self.assertIn(waiting, self.transfer._waiting.values())
        self.assertEqual(len(self.transfer._waiting), 1)
        self.assertLessEqual(len(self.transfer._answered), 1)


class FakeTransfer:
    """macOS and the other app, answering at once."""

    def __init__(self, incoming="", codes=()):
        self.incoming, self.codes = incoming, list(codes)
        self.sent, self.tokens, self.forgotten = [], [], 0
        self.received = self.quitting = None

    def _code(self):
        return self.codes.pop(0) if self.codes else app_transfer.DONE

    def listen(self, received, quitting, opened):
        self.received, self.quitting = received, quitting
        return True

    def receive(self, token, done):
        self.tokens.append(token)
        done(self._code(), self.incoming)

    def choose(self, _reason, done):
        done(self._code(), "")

    def send(self, header, done):
        self.sent.append(header)
        done(self._code(), "")

    def forget(self):
        self.forgotten += 1


@unittest.skipUnless(HAS_DISPLAY, "needs a display")
class WindowTests(unittest.TestCase):
    def setUp(self):
        import password_app

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = mock.patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.app = password_app
        self.home = Path(directory.name)

    def open(self, transfer, *items, unlocked=True):
        with mock.patch("app_transfer.load", return_value=transfer):
            window = self.app.PasswordWindow(Gtk, Gdk)
        self.addCleanup(window.window.destroy)
        key = self.app.new_vault_key("synthetic test passphrase only", self.app.new_recovery_key())
        self.app.write_vault(key, list(items))
        if unlocked:
            window.vault_key, window.saved, window.locked = key, list(items), False
        self.window = window
        window.listen_for_app_transfers()
        return window

    def settle(self):
        for _ in range(20):
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            GLib.usleep(1000)

    def incoming(self, transfer, token="TOKEN"):
        transfer.received(token)
        self.settle()

    def saved(self):
        return self.app.open_vault("synthetic test passphrase only")[1]

    def test_other_computers_show_no_button(self):
        window = self.open(None)
        self.assertFalse(hasattr(window, "send_app_button"))
        window.on_send_to_app()

    def test_logins_from_another_app_are_added_after_a_backup(self):
        transfer = FakeTransfer(exchange(
            SavedPassword("Bank", "other-pass", username="ana"), SavedPassword("New", "new-pass", username="bo")))
        window = self.open(transfer, SavedPassword("Bank", "bank-pass"))
        self.incoming(transfer)
        self.assertEqual(transfer.tokens, ["TOKEN"])
        self.assertEqual({item.name: item.password for item in self.saved()},
                         {"Bank": "bank-pass", "Bank (imported)": "other-pass", "New": "new-pass"})
        self.assertEqual(window.section, "saved")
        self.assertIn("2 new entries", window.manager_message.get_text())
        self.assertIsNotNone(window._import_report)  # The renamed login is listed.
        self.assertTrue(list(self.home.rglob("*before-app-import*")))

    def test_a_locked_vault_is_asked_for_first(self):
        transfer = FakeTransfer(exchange(SavedPassword("New", "new-pass")))
        window = self.open(transfer, unlocked=False)
        with mock.patch.object(window, "_prompt_passphrase", return_value=None) as prompt:
            self.incoming(transfer)
        self.assertIn("Another app is sending", prompt.call_args.kwargs["message"])
        self.assertEqual(transfer.tokens, [])
        self.assertIn("Nothing was added", window.manager_message.get_text())
        with mock.patch.object(window, "_prompt_passphrase", return_value="synthetic test passphrase only"):
            self.incoming(transfer, "AGAIN")
        self.assertEqual(transfer.tokens, ["AGAIN"])
        self.assertEqual([item.name for item in self.saved()], ["New"])

    def test_an_open_question_is_answered_first(self):
        transfer = FakeTransfer(exchange(SavedPassword("New", "new-pass")))
        window = self.open(transfer)
        dialog = Gtk.Dialog(title="Edit", transient_for=window.window, modal=True)
        dialog.show_all()
        self.incoming(transfer)
        self.assertEqual(transfer.tokens, [])
        self.assertTrue(window._app_token_source)
        dialog.destroy()
        GLib.source_remove(window._app_token_source)
        window._receive_from_app()
        self.settle()
        self.assertEqual(transfer.tokens, ["TOKEN"])

    def test_quitting_from_the_dock_does_what_closing_the_window_does(self):
        transfer = FakeTransfer()
        window = self.open(transfer)
        with mock.patch.object(window, "_on_window_destroyed") as closed, \
                mock.patch.object(window, "stop_browser_bridge") as stopped:
            transfer.quitting()
        closed.assert_called_once_with()
        stopped.assert_called_once_with()

    def test_a_failed_or_unreadable_transfer_changes_nothing(self):
        for transfer, words in (
            (FakeTransfer("domain 1", [app_transfer.FAILED]), "could not be added"),
            (FakeTransfer("not json"), "could not be read"),
            (FakeTransfer(exchange()), "nothing Local Password can keep"),
        ):
            with self.subTest(words=words):
                window = self.open(transfer, SavedPassword("Bank", "bank-pass"))
                self.incoming(transfer)
                self.assertIn(words, window.manager_message.get_text())
                self.assertEqual([item.name for item in self.saved()], ["Bank"])

    def send(self, answer=Gtk.ResponseType.OK if HAS_DISPLAY else None):
        with mock.patch.object(Gtk.MessageDialog, "run", return_value=answer):
            self.window.on_send_to_app()
        self.settle()

    def test_sending_hands_over_every_login_once_confirmed(self):
        transfer = FakeTransfer()
        window = self.open(transfer, SavedPassword("Bank", "bank-pass"), SavedPassword("Shop", "shop-pass"))
        self.send(Gtk.ResponseType.CANCEL)
        self.assertEqual(transfer.sent, [])
        self.send()
        titles = [item["title"] for item in transfer.sent[0]["accounts"][0]["items"]]
        self.assertEqual(titles, ["Bank", "Shop"])
        self.assertIn("Sent 2 logins", window.app_transfer_status.get_text())
        self.assertTrue(window.send_app_button.get_sensitive())

    def test_a_closed_list_is_silent_and_a_failure_is_said(self):
        for codes, text in (([1], ""), ([2], "could not be sent"), ([0, 2], "could not be sent"), ([0, 1], "")):
            with self.subTest(codes=codes):
                window = self.open(FakeTransfer(codes=codes), SavedPassword("Bank", "bank-pass"))
                self.send()
                shown = window.app_transfer_status.get_text()
                self.assertIn(text, shown) if text else self.assertEqual(shown, "")
                self.assertTrue(window.send_app_button.get_sensitive())

    def test_nothing_is_sent_when_the_vault_locks_meanwhile(self):
        transfer = FakeTransfer()
        window = self.open(transfer, SavedPassword("Bank", "bank-pass"))

        def choose(_reason, done):
            window._lock_saved()
            done(app_transfer.DONE, "")

        transfer.choose = choose
        self.send()
        self.assertEqual((transfer.sent, transfer.forgotten), ([], 1))
        self.assertIn("locked first", window.app_transfer_status.get_text())


if __name__ == "__main__":
    unittest.main()
