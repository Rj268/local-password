"""Steps of the Microsoft Store package test (msix/test_msix.ps1), run by the installed app itself.

Each step works on the real vault and the real browser entries of the Windows account, through the
app's own window and buttons. So it runs only inside the package with CI's test identity: the Store
copy and the ZIP refuse. A step prints what it found; a wrong result raises.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import browser_setup
import store_package
import vault_store

# identity.json, "test".
TEST_PACKAGE = "LocalPassword.Test"
PASSPHRASE = "synthetic passphrase for the store check"
RECOVERY_KEY = "abacus ladder museum pencil rocket saddled tulip walnut"
# The page extensions/e2e/store.test.cjs serves.
SITE = "https://localhost:8443"
USERNAME = "synthetic@example.com"
PASSWORD = "Synthetic-only-946!"
SERVE_SECONDS = 200


def expect(condition: bool, problem: str) -> None:
    if not condition:
        raise RuntimeError(problem)


def open_window():
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    import password_app

    password_app.install_styles(Gtk, Gdk)
    window = password_app.PasswordWindow(Gtk, Gdk)
    window.window.show_all()
    window.show_section("settings")
    settle(Gtk)
    return Gtk, window


def settle(gtk) -> None:
    while gtk.events_pending():
        gtk.main_iteration_do(False)


def inside(widget, kind) -> list:
    """Every [kind] widget under [widget]."""
    if isinstance(widget, kind):
        return [widget]
    if not hasattr(widget, "get_children"):
        return []
    return [found for child in widget.get_children() for found in inside(child, kind)]


def open_dialogs(gtk) -> list:
    return [w for w in gtk.Window.list_toplevels() if isinstance(w, gtk.Dialog) and w.get_visible()]


def logins(items) -> list[tuple[str, str, str]]:
    return [(item.name, item.username, item.password) for item in items]


def expected_logins() -> list[tuple[str, str, str]]:
    return [("Store check", USERNAME, PASSWORD), ("Second account", "", PASSWORD)]


def files(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else []


def save() -> None:
    """Make a vault, change it once so that the app also makes its automatic backup, and say what is on disk."""
    from vault_model import SavedPassword

    path = vault_store.vault_path()
    expect(not path.exists(), f"{path} exists already; this step only makes a new vault")
    _gtk, window = open_window()
    items = [SavedPassword(name=name, username=username, password=password, url=SITE if username else "")
             for name, username, password in expected_logins()]
    path.parent.mkdir(parents=True, exist_ok=True)
    window.vault_key = vault_store.new_vault_key(PASSPHRASE, RECOVERY_KEY)
    window._commit_vault(items[:1])
    window._commit_vault(items)
    expect(len(vault_store.list_vault_backups()) > 0, "the app made no automatic backup")
    blob = path.read_bytes()
    for secret in (USERNAME, PASSWORD, PASSPHRASE, RECOVERY_KEY):
        expect(secret.encode() not in blob, "the vault file holds readable text")
    print(f"saved {len(items)} logins and {len(vault_store.list_vault_backups())} automatic backup, both encrypted")


def reopen() -> None:
    """Open the vault that is on the computer, as after installing the app again."""
    _gtk, window = open_window()
    for name, secret in (("passphrase", PASSPHRASE), ("recovery key", RECOVERY_KEY)):
        key, items = vault_store.open_vault(secret)
        expect(logins(items) == expected_logins(), f"the vault opened with the {name} does not hold every login")
        print(f"the vault opened with the {name}: every login is there")
    backups = vault_store.list_vault_backups()
    expect(len(backups) > 0, "the automatic backup is gone")
    _key, old = vault_store.open_vault(PASSPHRASE, backups[0])
    expect(logins(old) == expected_logins()[:1], "the automatic backup does not hold what was saved before the change")
    print("the automatic backup opened too")
    window.saved, window.vault_key, window.locked = items, key, False
    window.show_section("saved")
    expect(len(window.saved_box.get_children()) > 0, "the Vault page is empty")


def browsers_on() -> None:
    """Settings > Browser fill > Set up browser fill."""
    gtk, window = open_window()
    found = browser_setup.installed()
    expect(len(found) > 0, "no browser has run for this account")
    expect(browser_setup.registered() == [], "browser fill was set up before anyone chose it")
    window.browser_setup_button.clicked()
    settle(gtk)
    expect(browser_setup.registered() == found, f"set up for {browser_setup.registered()}, not for {found}")
    print("Set up browser fill registered: " + ", ".join(browser.label for browser in found))


def browsers_off() -> None:
    """Settings > Browser fill > Remove."""
    gtk, window = open_window()
    before = browser_setup.registered()
    expect(len(before) > 0, "browser fill is not set up")
    window.browser_remove_button.clicked()
    settle(gtk)
    expect(browser_setup.registered() == [], f"still set up for {browser_setup.registered()}")
    print("Remove took away: " + ", ".join(browser.label for browser in before))


def delete() -> None:
    """Settings > Danger zone > Delete vault, with the word typed as a person does."""
    from gi.repository import GLib

    folder = vault_store.vault_path().parent
    gtk, window = open_window()
    expect(vault_store.vault_path().is_file() and len(vault_store.list_vault_backups()) > 0, "nothing to delete")
    asked: list[str] = []

    def answer() -> bool:
        for dialog in open_dialogs(gtk):
            if not asked and inside(dialog, gtk.Entry):
                asked.append("ready too early" if window.delete_vault_confirm.get_sensitive() else "confirmed")
                window.delete_vault_entry.set_text("DELETE")
                window.delete_vault_confirm.clicked()
            else:
                dialog.response(gtk.ResponseType.OK)
        return True

    timer = GLib.timeout_add(200, answer)
    window.delete_vault_button.clicked()
    GLib.source_remove(timer)
    expect(asked == ["confirmed"], f"the app has to ask for the typed word first: {asked}")
    expect(not vault_store.vault_path().exists(), "the vault is still there")
    left = files(folder)
    # test_msix.ps1 keeps its own marker, msix-probe.txt, in this folder.
    held = [name for name in left if name.endswith((".vault", ".tmp")) or name == "saved.txt"]
    expect(not held, f"left behind: {held}")
    print("Delete vault erased the vault and its automatic backups. Left in the folder: " + (", ".join(left) or "nothing"))


def serve() -> None:
    """Answer two requests from the browser: refuse the first, approve the second."""
    from gi.repository import GLib

    gtk, window = open_window()
    expect(window.vault_key is None, "the vault is open before anyone unlocked it")
    said: list[str] = []
    choices = [("refused", gtk.ResponseType.CANCEL), ("approved", gtk.ResponseType.OK)]
    stop_at = time.monotonic() + SERVE_SECONDS
    leave_at: list[float] = []

    def answer() -> bool:
        for dialog in open_dialogs(gtk):
            entries = [entry for entry in inside(dialog, gtk.Entry) if not entry.get_visibility()]
            if entries and "passphrase asked" not in said:
                said.append("passphrase asked")
                entries[0].set_text(PASSPHRASE)
                dialog.response(gtk.ResponseType.OK)
            elif inside(dialog, gtk.ComboBoxText) and choices:
                texts = [label.get_text() for label in inside(dialog, gtk.Label)]
                word, response = choices.pop(0)
                said.append(f"{word} for {SITE}" if SITE in texts else f"{word} for a site the window does not name")
                dialog.response(response)
                if not choices:
                    leave_at.append(time.monotonic() + 3)  # The browser still has to get the answer.
        now = time.monotonic()
        if now > stop_at or (leave_at and now > leave_at[0]):
            gtk.main_quit()
        return True

    expect(window.start_browser_bridge(), "the app cannot listen for the browser helper")
    timer = GLib.timeout_add(200, answer)
    try:
        gtk.main()
    finally:
        GLib.source_remove(timer)
        window.stop_browser_bridge()
    expect(said == ["passphrase asked", f"refused for {SITE}", f"approved for {SITE}"], f"the app was asked: {said}")
    print("the app asked for the passphrase, then for approval of each request: " + ", ".join(said[1:]))


STEPS = {
    "save": save, "reopen": reopen, "browsers-on": browsers_on, "browsers-off": browsers_off,
    "delete": delete, "serve": serve,
}


def run(step: str) -> None:
    if store_package.package_name() != TEST_PACKAGE:
        raise SystemExit("This check runs only inside the test package.")
    # The runner's own settings must not move the vault: this is about where the package keeps it.
    os.environ.pop("XDG_DATA_HOME", None)
    STEPS[step]()
    sys.stdout.flush()
