"""Protocol bounds, site isolation and selective credential release."""
import io
import os
import json
import struct
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import nullcontext

import browser_bridge
import browser_native as bridge
from password_app import SavedPassword

SITE_HOSTS = Path(__file__).resolve().parents[1] / 'android/vault/src/test/resources/site_host_vectors.json'


class BrowserBridgeTests(unittest.TestCase):
    def request(self, **changes):
        message = {'version': 1, 'action': 'fill', 'origin': 'https://example.com'}
        message.update(changes)
        payload = json.dumps(message).encode()
        return io.BytesIO(struct.pack('=I', len(payload)) + payload)

    def test_https_origin_normalization_and_port(self):
        self.assertEqual(bridge.https_origin('https://EXAMPLE.com:443/login'), 'https://example.com')
        self.assertEqual(bridge.https_origin('https://example.com:8443/login'), 'https://example.com:8443')
        self.assertEqual(bridge.https_origin('https://example.com:0/login'), 'https://example.com:0')

    def test_rejects_insecure_and_confusing_urls(self):
        for value in ('http://example.com', 'https://user@example.com', 'https://example.com\n',
                      'file:///vault', 'javascript:alert(1)', 'https://example.com:bad'):
            with self.subTest(value=value), self.assertRaises((ValueError, UnicodeError)):
                bridge.https_origin(value)

    def test_only_exact_https_origin_matches(self):
        for url, expected in (
            ('https://example.com/login', True), ('https://example.com:443/', True),
            ('https://example.com.attacker.test', False), ('https://sub.example.com', False),
            ('https://example.com:8443', False), ('https://example.com:0', False),
            ('http://example.com', False), ('', False)):
            self.assertEqual(bridge.matches(SavedPassword('test', 'synthetic', url=url),
                                            'https://example.com'), expected)
        self.assertFalse(bridge.matches(SavedPassword('test', 'synthetic',
            url='https://example.com', archived=True), 'https://example.com'))

    def test_www_and_bare_domain_are_one_site(self):
        for url, origin, expected in (
            ('https://www.example.com/login', 'https://example.com', True),
            ('https://example.com', 'https://www.example.com', True),
            ('https://WWW.Example.com:443', 'https://www.example.com', True),
            ('https://www.example.com:8443', 'https://example.com:8443', True),
            ('https://www.example.com:8443', 'https://example.com', False),
            ('https://www.example.com', 'https://login.example.com', False),
            ('https://login.example.com', 'https://www.example.com', False),
            ('https://www.com', 'https://com', False),
            ('https://wwwexample.com', 'https://example.com', False),
            ('https://www.example.com.attacker.test', 'https://example.com', False),
            ('http://www.example.com', 'https://example.com', False)):
            with self.subTest(url=url, origin=origin):
                self.assertEqual(bridge.matches(SavedPassword('test', 'synthetic', url=url), origin), expected)

    def test_international_names_follow_the_browsers_rules(self):
        # The same cases as SiteMatchTest.kt and SiteMatchTests.swift; extensions/test-background.cjs
        # checks the expected names against a browser's own parser.
        for typed, host in json.loads(SITE_HOSTS.read_text(encoding='utf-8'))['hosts']:
            with self.subTest(typed=typed):
                self.assertEqual(bridge.saved_origin(typed + '/login'), 'https://' + host)
        login = SavedPassword('Shop', 'secret', url='https://straße.example')
        self.assertFalse(bridge.matches(login, 'https://strasse.example'))
        self.assertTrue(bridge.matches(login, 'https://xn--strae-oqa.example'))
        for name in ('ü' * 64 + '.example', 'example..com', 'a' * 64 + '.example'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                bridge.saved_origin(name)

    def test_saved_url_without_a_scheme_is_https(self):
        for url, expected in (
            ('example.com', True), ('example.com/login', True), (' www.example.com ', True),
            ('example.com:443', True), ('example.com:8443', False), ('login.example.com', False),
            ('user@example.com', False), ('example.com\nother', False)):
            with self.subTest(url=url):
                self.assertEqual(bridge.matches(SavedPassword('test', 'synthetic', url=url),
                                                'https://example.com'), expected)

    def test_protocol_accepts_only_minimal_canonical_fill_request(self):
        self.assertEqual(bridge.read_message(self.request()), 'https://example.com')
        for changes in ({'action': 'export'}, {'version': True}, {'origin': 'https://example.com/login'},
                        {'password': 'never-accept'}, {'origin': 'http://example.com'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                bridge.read_message(self.request(**changes))

    def test_rejects_oversize_truncated_and_nonobject_messages(self):
        for data in (b'', b'abc', struct.pack('=I', bridge.MAX_MESSAGE + 1),
                     struct.pack('=I', 10) + b'{}', struct.pack('=I', 2) + b'[]'):
            with self.assertRaises(ValueError):
                bridge.read_message(io.BytesIO(data))

    def test_unicode_response_has_byte_length_header(self):
        stream = io.BytesIO()
        bridge.write_message(stream, {'username': 'synthetic-\u00e9', 'password': 'synthetic'})
        value = stream.getvalue()
        self.assertEqual(struct.unpack('=I', value[:4])[0], len(value) - 4)
        self.assertEqual(json.loads(value[4:])['username'], 'synthetic-\u00e9')

    def host_response(self, chooser, app_reply=None):
        output = io.BytesIO()
        with patch.object(bridge.sys, 'platform', 'linux'), \
             patch.object(bridge.sys, 'stdin', SimpleNamespace(buffer=self.request())), \
             patch.object(bridge.sys, 'stdout', SimpleNamespace(buffer=output)), \
             patch.object(browser_bridge, 'request_fill', return_value=app_reply), \
             patch.object(bridge, 'choose_login', chooser):
            bridge.main()
        return json.loads(output.getvalue()[4:])

    def test_a_running_app_answers_instead_of_the_host_window(self):
        def never(origin):
            raise AssertionError('the host asked for the passphrase itself')
        reply = {'ok': True, 'origin': 'https://example.com', 'username': 'u', 'password': 'synthetic'}
        self.assertEqual(self.host_response(never, app_reply=reply), reply)

    def test_the_host_asks_itself_when_no_app_is_running(self):
        seen = []
        result = self.host_response(lambda origin: seen.append(origin) or {'ok': False, 'error': 'cancelled'})
        self.assertEqual(seen, ['https://example.com'])
        self.assertEqual(result, {'ok': False, 'error': 'cancelled'})

    def test_cancelled_approval_releases_no_credentials(self):
        result = self.host_response(lambda origin: {'ok': False, 'error': 'cancelled'})
        self.assertEqual(result, {'ok': False, 'error': 'cancelled'})

    def test_a_passkey_request_without_the_app_says_so(self):
        request = browser_bridge.PasskeyRequest('passkey-get', 'https://example.com', {})
        with patch.object(browser_bridge, 'request_app', return_value=None) as asked, \
             patch.object(bridge, 'choose_login', side_effect=AssertionError('the host asked itself')):
            self.assertEqual(bridge.answer(request), {'ok': False, 'error': 'app_not_running'})
        asked.assert_called_once()
        reply = {'ok': False, 'error': 'no_matching_passkey'}
        with patch.object(browser_bridge, 'request_app', return_value=reply):
            self.assertEqual(bridge.answer(request), reply)

    def test_the_host_reads_a_passkey_request(self):
        message = {'version': 2, 'action': 'passkey-create', 'origin': 'https://example.com', 'options': {'a': 'x' * 30000}}
        payload = json.dumps(message).encode()
        request = bridge.read_message(io.BytesIO(struct.pack('=I', len(payload)) + payload))
        self.assertEqual(request, browser_bridge.PasskeyRequest('passkey-create', 'https://example.com', message['options']))

    def test_internal_exception_details_are_not_returned_to_browser(self):
        def fail(origin):
            raise RuntimeError('synthetic-private-secret')
        self.assertEqual(self.host_response(fail), {'ok': False, 'error': 'request_failed'})


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a graphical session')
class ApprovalWindowTests(unittest.TestCase):
    def approve(self, *, cancelled=False, archived=False):
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk
        original_run = Gtk.Dialog.run
        calls = []
        item = SavedPassword('Synthetic account', 'synthetic-password',
                             username='synthetic-user', url='https://example.com/login', archived=archived)
        def scripted_run(dialog):
            calls.append(True)
            if len(calls) == 1:
                for child in dialog.get_content_area().get_children():
                    if isinstance(child, Gtk.Entry):
                        child.set_text('synthetic passphrase only')
                return Gtk.ResponseType.OK
            if len(calls) == 2:
                return original_run(dialog)  # Exercise the real worker/completion event loop.
            return Gtk.ResponseType.CANCEL if cancelled else Gtk.ResponseType.OK
        # GTK's Python signal wakeup creates a TCP socketpair on Windows. The
        # sandbox forbids that loopback connection; it is unrelated to UI behavior.
        with patch('gi._ossighelper.wakeup_on_signal', lambda: nullcontext()), \
             patch('password_app.open_vault', return_value=(object(), [item])) as unlock, \
             patch.object(Gtk.Dialog, 'run', scripted_run):
            result = bridge.choose_login('https://example.com')
            unlock.assert_called_once_with('synthetic passphrase only')
            return result, len(calls)

    def test_native_window_releases_only_an_approved_match(self):
        result, count = self.approve()
        self.assertEqual(count, 3)
        self.assertEqual(result, {'ok': True, 'origin': 'https://example.com',
                                 'username': 'synthetic-user', 'password': 'synthetic-password'})

    def test_cancel_after_unlock_releases_no_login(self):
        result, count = self.approve(cancelled=True)
        self.assertEqual(result, {'ok': False, 'error': 'cancelled'})

    def test_archived_login_is_not_offered(self):
        result, count = self.approve(archived=True)
        self.assertEqual(count, 3)
        self.assertEqual(result, {'ok': False, 'error': 'no_matching_login'})

    def test_a_wrong_passphrase_keeps_the_window_open_for_another_try(self):
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk
        original_run = Gtk.Dialog.run
        calls = []
        shown = []
        item = SavedPassword('Synthetic account', 'synthetic-password',
                             username='synthetic-user', url='https://example.com/login')
        tries = iter(['synthetic wrong passphrase', 'synthetic right passphrase'])

        def scripted_run(dialog):
            calls.append(True)
            children = dialog.get_content_area().get_children()
            shown.append([c.get_text() for c in children if isinstance(c, Gtk.Label)])
            if len(calls) in (1, 3):
                entry = next(c for c in children if isinstance(c, Gtk.Entry))
                self.assertTrue(entry.get_sensitive())
                entry.set_text(next(tries))
                return Gtk.ResponseType.OK
            if len(calls) in (2, 4):
                return original_run(dialog)
            return Gtk.ResponseType.OK

        wrong = ValueError('That passphrase or recovery key did not unlock the vault.')
        with patch('gi._ossighelper.wakeup_on_signal', lambda: nullcontext()), \
             patch('password_app.open_vault', side_effect=[wrong, (object(), [item])]) as unlock, \
             patch.object(Gtk.Dialog, 'run', scripted_run):
            result = bridge.choose_login('https://example.com')
        self.assertEqual([c.args[0] for c in unlock.call_args_list],
                         ['synthetic wrong passphrase', 'synthetic right passphrase'])
        self.assertIn('did not unlock the vault. Try again, or cancel.', ' '.join(shown[2]))
        self.assertEqual(result, {'ok': True, 'origin': 'https://example.com',
                                 'username': 'synthetic-user', 'password': 'synthetic-password'})

    def test_window_is_labelled_for_screen_readers_and_follows_dark_mode(self):
        import gi
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk
        seen = {}

        def look(dialog):
            children = dialog.get_content_area().get_children()
            entry = next(child for child in children if isinstance(child, Gtk.Entry))
            labels = [child for child in children if isinstance(child, Gtk.Label)]
            seen['entry'] = entry.get_accessible().get_name()
            seen['tied'] = any(label.get_mnemonic_widget() is entry for label in labels)
            seen['site'] = [label.get_accessible().get_name() for label in labels if label.get_text() == 'https://example.com']
            seen['dark'] = dialog.get_style_context().has_class('dark')
            return Gtk.ResponseType.CANCEL

        with patch('gi._ossighelper.wakeup_on_signal', lambda: nullcontext()), \
             patch('preferences.resolve_dark_mode', return_value=True), \
             patch.object(Gtk.Dialog, 'run', look):
            self.assertEqual(bridge.choose_login('https://example.com'), {'ok': False, 'error': 'cancelled'})
        self.assertEqual(seen['entry'], 'Vault passphrase or recovery key')
        self.assertTrue(seen['tied'])
        self.assertEqual(seen['site'], ['Site: https://example.com'])
        self.assertTrue(seen['dark'])


if __name__ == '__main__':
    unittest.main()
