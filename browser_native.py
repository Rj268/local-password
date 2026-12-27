"""One-shot native messaging bridge. Unlock and account approval stay on device.

When the desktop app is running, the request goes to it (see browser_bridge), so one
unlock there covers several fills for a short while. Otherwise this host asks for
the passphrase itself, every time.
"""
from __future__ import annotations

import json
import re
from contextlib import redirect_stdout
import os
import struct
import sys
import threading
import unicodedata
from urllib.parse import urlsplit

from i18n import _
from recovery_words import holds_password
import theme

# A passkey request carries the site's options, with lists of credential IDs.
MAX_MESSAGE = 64 * 1024
# Characters a host name loses: soft hyphen, zero-width space, word joiner, variation selectors.
_LEFT_OUT = re.compile('[\u00ad\u034f\u180b-\u180d\u200b\u2060\u2064\ufe00-\ufe0f\ufeff]')


def ascii_host(name: str) -> str:
    """The ASCII form of a host name as browsers make it (UTS #46): "straße" and "strasse" are two sites.

    Python's "idna" codec follows older rules that make them one. Letters are lowercased one
    by one, because str.lower() gives a word another last letter ("ς") when it ends in "Σ".
    """
    if not name.isascii():
        text = unicodedata.normalize('NFKC', _LEFT_OUT.sub('', name)).replace('\u3002', '.').replace('ẞ', 'ß')
        text = unicodedata.normalize('NFC', ''.join(letter.lower() for letter in text))
        name = '.'.join(label if label.isascii() else 'xn--' + label.encode('punycode').decode('ascii')
                        for label in text.split('.'))
    if any(not 0 < len(label) < 64 for label in name.removesuffix('.').split('.')):
        raise ValueError('Invalid host name')
    return name.lower()


def https_origin(value: str) -> str:
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) <= 32 for c in value):
        raise ValueError('Invalid destination')
    parsed = urlsplit(''.join(letter.lower() for letter in value))
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('HTTPS is required')
    host = ascii_host(parsed.hostname)
    if ':' in host:
        host = '[' + host + ']'
    port = parsed.port
    return 'https://' + host + (f':{port}' if port is not None and port != 443 else '')


def saved_origin(url: str) -> str:
    """Origin of a saved URL; one typed without a scheme is taken as https."""
    value = url.strip()
    if '://' not in value:
        value = 'https://' + value
    return https_origin(value)


def site_key(origin: str) -> str:
    """Treat www.example.com and example.com as one site. Other subdomains stay
    separate: telling a shared suffix (co.uk) from a site needs the Public Suffix List."""
    host = origin[len('https://'):]
    if host.startswith('www.') and '.' in host[4:].split(':')[0]:
        host = host[4:]
    return host


def matches(item, origin: str) -> bool:
    if item.archived or not item.url or not holds_password(item):
        return False
    try:
        return site_key(saved_origin(item.url)) == site_key(origin)
    except (ValueError, UnicodeError):
        return False


def read_message(stream):
    header = stream.read(4)
    if len(header) != 4:
        raise ValueError('Missing message header')
    length = struct.unpack('=I', header)[0]
    if not 0 < length <= MAX_MESSAGE:
        raise ValueError('Invalid message size')
    payload = stream.read(length)
    if len(payload) != length:
        raise ValueError('Incomplete message')
    import browser_bridge

    return browser_bridge.parse_message(json.loads(payload))


def write_message(stream, message):
    payload = json.dumps(message, ensure_ascii=True).encode('utf-8')
    if len(payload) > 1024 * 1024:
        raise ValueError('Response too large')
    stream.write(struct.pack('=I', len(payload)))
    stream.write(payload)
    stream.flush()


def choose_login(origin):
    import concurrent.futures
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, GLib, Gdk
    import password_app as app
    from preferences import resolve_dark_mode
    from ui_common import label_control, set_accessible_name

    app.set_windows_app_id()
    dialog = Gtk.Dialog(title=_('Local Password'))
    # The browser has focus: keep this window in front of it.
    dialog.set_keep_above(True)
    dialog.set_urgency_hint(True)
    for icon in app._icon_candidates():
        if icon.is_file() and icon.suffix == '.png':
            dialog.set_icon_from_file(str(icon))
            break
    if not theme.high_contrast_active(Gtk):
        provider = Gtk.CssProvider()
        provider.load_from_data(theme.native_dialog_stylesheet().encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    if resolve_dark_mode():
        dialog.get_style_context().add_class('dark')
    dialog.set_default_size(480, 320)
    dialog.set_resizable(False)
    dialog.set_border_width(18)
    dialog.add_button(_('Cancel'), Gtk.ResponseType.CANCEL)
    unlock = dialog.add_button(_('Unlock vault'), Gtk.ResponseType.OK)
    unlock.get_style_context().add_class('suggested-action')
    box = dialog.get_content_area()
    heading = Gtk.Label(label=_('Unlock to use a saved login'))
    heading.get_style_context().add_class('request-title')
    heading.set_xalign(0)
    heading.set_line_wrap(True)
    box.pack_start(heading, False, False, 8)
    site = Gtk.Label(label=origin)
    set_accessible_name(site, _('Site: {origin}').format(origin=origin))
    site.set_xalign(0)
    site.set_line_wrap(True)
    site.set_max_width_chars(48)
    box.pack_start(site, False, False, 8)
    field_label = Gtk.Label(label=_('Vault passphrase or recovery key'))
    field_label.set_xalign(0)
    box.pack_start(field_label, False, False, 4)
    secret = Gtk.Entry()
    label_control(field_label, secret)
    secret.set_visibility(False)
    secret.set_placeholder_text(_('Vault passphrase or recovery key'))
    secret.set_activates_default(True)
    dialog.set_default_response(Gtk.ResponseType.OK)
    box.pack_start(secret, False, False, 8)
    status = Gtk.Label(label=_('Unlock your vault, then choose an account for this site.'))
    status.set_line_wrap(True)
    status.set_xalign(0)
    status.set_max_width_chars(48)
    box.pack_start(status, False, False, 8)
    def show_problem(text):
        status.set_text(text)
        secret.hide()
        field_label.hide()
        unlock.set_label(_('Close'))
        unlock.set_sensitive(True)
        dialog.run()
        dialog.destroy()

    dialog.show_all()
    while True:
        if dialog.run() != Gtk.ResponseType.OK:
            dialog.destroy()
            return {'ok': False, 'error': 'cancelled'}
        passphrase = secret.get_text()
        secret.set_text('')
        secret.set_sensitive(False)
        unlock.set_sensitive(False)
        status.set_text(_('Unlocking your local vault…'))
        # The expensive key derivation must not freeze the approval window.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(app.open_vault, passphrase)
        del passphrase
        def ready():
            if not future.done():
                return True
            dialog.response(Gtk.ResponseType.APPLY)
            return False
        timer = GLib.timeout_add(100, ready)
        response = dialog.run()
        if response != Gtk.ResponseType.APPLY:
            GLib.source_remove(timer)
            dialog.destroy()
            executor.shutdown(wait=True)
            return {'ok': False, 'error': 'cancelled'}
        executor.shutdown(wait=True)
        try:
            _key, items = future.result()
        except ValueError as exc:
            # A wrong passphrase or recovery key: say so and keep the window open.
            status.set_text(_('{reason} Try again, or cancel.').format(reason=str(exc)))
            secret.set_sensitive(True)
            unlock.set_sensitive(True)
            secret.grab_focus()
            continue
        except Exception:
            show_problem(_('The vault could not be unlocked. Check your passphrase or recovery key, then try again from the browser.'))
            return {'ok': False, 'error': 'unlock_failed'}
        break
    candidates = [item for item in items if matches(item, origin)]
    if not candidates:
        show_problem(_('No saved login matches this exact site. Add its full HTTPS URL to the entry in your desktop vault.'))
        return {'ok': False, 'error': 'no_matching_login'}
    secret.destroy()
    field_label.set_text(_('Saved account'))
    heading.set_text(_('Choose a saved login'))
    selector = Gtk.ComboBoxText()
    for item in candidates:
        selector.append_text(item.name + (' — ' + item.username if item.username else ''))
    selector.set_active(0)
    label_control(field_label, selector)
    box.pack_start(selector, False, False, 10)
    status.set_text(_('Fill this login into the site shown above? The form will not be submitted.'))
    unlock.set_label(_('Fill selected login'))
    unlock.set_sensitive(True)
    dialog.show_all()
    response = dialog.run()
    index = selector.get_active()
    dialog.destroy()
    if response != Gtk.ResponseType.OK or index < 0:
        return {'ok': False, 'error': 'cancelled'}
    item = candidates[index]
    return {'ok': True, 'origin': origin, 'username': item.username, 'password': item.password}


def let_app_come_forward():
    """On Windows, allow the app's approval window to take focus from the browser.

    The browser started this helper for a click, so Windows may let it pass that right
    on (ASFW_ANY). When it may not, the call fails quietly and the window still shows on
    top of the browser, without focus.
    """
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except (AttributeError, OSError):
        pass


def leave_with_browser(stream):
    """End this helper when the browser closes its side: at its time limit, or when the page or the browser is gone.

    The app then sees that nobody waits for the answer, and saves no passkey that a website never gets.
    """
    try:
        descriptor = stream.fileno()
    except (AttributeError, OSError):
        return

    def watch():
        # os.read, because a thread that waits inside sys.stdin can keep Python from exiting.
        try:
            while os.read(descriptor, 1024):
                pass
        except OSError:
            pass
        os._exit(0)

    threading.Thread(target=watch, daemon=True).start()


def answer(request):
    """The running app's reply, or this host's own unlock window when no app is listening.

    Passkeys need the app: a new passkey is saved in the vault, and the app keeps the one
    copy of the vault it writes to. So without it a passkey request gets app_not_running.
    """
    import browser_bridge
    from vault_store import vault_path

    let_app_come_forward()
    if isinstance(request, browser_bridge.PasskeyRequest):
        response = browser_bridge.request_app(vault_path().parent, request)
        return response if response is not None else {'ok': False, 'error': 'app_not_running'}
    response = browser_bridge.request_fill(vault_path().parent, request)
    if response is not None:
        return response
    return choose_login(request)


def main():
    # Browser pipes must be binary on Windows. Never log secrets or raw requests.
    if sys.platform == 'win32':
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    output = sys.stdout.buffer
    try:
        request = read_message(sys.stdin.buffer)
        leave_with_browser(sys.stdin.buffer)
        with redirect_stdout(sys.stderr):
            response = answer(request)
    except Exception:
        response = {'ok': False, 'error': 'request_failed'}
    write_message(output, response)


if __name__ == '__main__':
    main()
