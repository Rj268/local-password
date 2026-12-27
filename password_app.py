#!/usr/bin/env python3
"""Local window for the password generator.

The password stays in this process until you close the window.
Copy places it on the clipboard. Save keeps it for the next time you open the app.
Send vault opens a port only while another device on the same network is pulling
the encrypted file. The passphrase is not sent.
"""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path

import app_transfer
import crash_log
import desktop_biometrics
import system_lock
import store_package
import setup_links
import folder_sync
import system_logins
import random_password_generator as generator
from theme import app_stylesheet, high_contrast_active
import vault_sync
import wifi_sync
from browser_bridge import (
    BridgeServer,
    BrowserSession,
    PasskeyRequest,
    SetupLink,
    SystemPasskeyRequest,
    running_app_safari_folder,
)
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp, grouped_code, totp_code
from i18n import _, ngettext

# Moved names stay importable from password_app for existing callers.
from breach_check import (
    HIBP_RANGE_URL,
    HIBP_TIMEOUT_SECONDS,
    breach_warning_for,
    BreachResults,
    check_breaches,
    check_passwords_pwned,
    fetch_hibp_range,
    match_hibp_range,
    password_sha1_hex,
)
from update_check import UpdateResult, automatic_check_due, check_for_update
from vault_health import (
    STALE_PASSWORD_DAYS,
    HealthIndex,
    entry_changed_day,
    entry_is_stale,
    entry_is_weak,
    entry_needs_attention,
    entry_strength_bits,
    password_health_summary,
    reuse_warning_for,
    reused_password_groups,
    stale_password_names,
    stale_warning_for,
    strength_warning_for,
    tier_label,
    weak_password_names,
)
from vault_model import (
    KNOWN_ENTRY_KEYS,
    MAX_CATEGORY_LENGTH,
    MAX_NAME_LENGTH,
    MAX_NOTES_LENGTH,
    MAX_PASSWORD_HISTORY,
    MAX_URL_LENGTH,
    MAX_USERNAME_LENGTH,
    PasswordRevision,
    SavedPassword,
    _history_after_change,
    _password_line,
    active_saved_entries,
    clean_category,
    clean_name,
    clean_notes,
    clean_url,
    clean_username,
    distinct_names,
    name_key,
    stamp_date,
    utc_now,
    with_changed_password,
)
from page_codes import CodesPage
from page_dashboard import DashboardPage
from page_generator import GeneratorPage
from page_settings import IMPORT_REPLACE_RESPONSE, SUPPORT_URL, SettingsPage
from page_sync import FOLDER_SYNC_SECONDS, SyncPage
from page_vault import SAVED_PAGE_SIZE, SEARCH_DEBOUNCE_MS, VaultPage
from generation import (
    character_pool,
    _count,
    _flag,
    generate,
    Generated,
    METER_CAP_BITS,
    strong_replacement_password,
)
from vault_entries import (
    browseable_url,
    category_choices,
    DEFAULT_CATEGORIES,
    duplicate_entry,
    entry_dates_label,
    entry_matches,
    last_used_label,
    login_copy_text,
    open_entry_url,
    optional_copy_fields,
    recently_used_entries,
    remove_entry,
    rename_entry,
    replace_entry_password,
    restore_entry_password,
    restore_removed_entry,
    SAVED_SORT_CHANGED,
    SAVED_SORT_MODES,
    SAVED_SORT_NAME,
    SAVED_SORT_RECENT,
    set_entry_archived,
    set_entry_favorite,
    sorted_saved_entries,
    toggle_entry_archived,
    toggle_entry_favorite,
    touch_last_used,
)
from ui_common import (
    chip_label,
    label_control,
    PASSPHRASE_LOSS_WARNING,
    PASSPHRASE_TIP,
    set_accessible_name,
)
from vault_store import (
    _ANY_FINGERPRINT,
    _atomic_write_vault,
    _backup_due,
    _backup_stamp,
    backup_vault_file,
    change_vault_credentials,
    CSV_CATEGORY_KEYS,
    _csv_cell,
    CSV_EXPORT_NOTE,
    CSV_EXPORT_STEPS,
    CSV_NAME_KEYS,
    CSV_NOTES_KEYS,
    CSV_PASSWORD_KEYS,
    CSV_TOTP_KEYS,
    CSV_URL_KEYS,
    CSV_USERNAME_KEYS,
    CsvImport,
    data_directory,
    _decode_saved,
    _derive_key,
    _encode_saved,
    _entries_from_versioned,
    _entry_from_json,
    _entry_to_json,
    entry_totp_text,
    erase_saved_file,
    format_password_csv,
    fsync_directory,
    _history_from_json,
    import_details,
    IMPORT_MERGE,
    IMPORT_REPLACE,
    _imported_totp,
    instance_lock_path,
    InstanceLock,
    _is_daily_backup,
    is_vault_blob,
    items_from_same_vault,
    _legacy_name,
    LEGACY_READ_ONLY_MESSAGE,
    list_vault_backups,
    load_saved_passwords,
    _LOCK_HELD_ERRNOS,
    _lock_stream,
    _LOCK_UNSUPPORTED_ERRNOS,
    MAX_READ_SCRYPT_N,
    MAX_VAULT_BACKUPS,
    merge_entries,
    _merge_histories,
    _merge_matching_entry,
    merge_saved,
    merge_with_report,
    MergeReport,
    MIN_PASSPHRASE_LENGTH,
    new_recovery_key,
    new_vault_key,
    newer_vault_message,
    normalize_recovery_key,
    open_sealed_bytes,
    open_vault,
    open_vault_bytes,
    _open_vault_v1,
    _open_vault_v2,
    parse_password_csv,
    passphrase_forms,
    PLAINTEXT_VERSION,
    _prefer_text,
    read_password_csv,
    read_vault_blob,
    _record_from_line,
    recovery_check_positions,
    RECOVERY_CHECK_WORDS,
    recovery_sheet_text,
    RECOVERY_WORD_COUNT,
    recovery_words_match,
    remember_named,
    remove_vault_backups,
    require_passphrase,
    require_recovery_key,
    _row_cells,
    same_key_bytes,
    saved_passwords_path,
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    seal_bytes,
    _sealed_prefix,
    SKIP_INVALID_FIELD,
    SKIP_MULTILINE_PASSWORD,
    SKIP_NO_PASSWORD,
    skipped_row_text,
    SkippedRow,
    SPREADSHEET_FORMULA_STARTS,
    spreadsheet_safe_cell,
    store_vault_blob,
    _unique_entry_name,
    _unlock_dek,
    _unlock_stream,
    _unwrap_dek,
    upsert_entry,
    _v2_header,
    VAULT_BACKUP_DAILY_TAG,
    vault_backup_directory,
    VAULT_BACKUP_INTERVAL_SECONDS,
    VAULT_BACKUP_PREFIX,
    VAULT_BACKUP_STAMP_FORMAT,
    VAULT_BACKUP_SUFFIX,
    VAULT_CHANGED_MESSAGE,
    vault_fingerprint,
    _vault_key_section,
    VAULT_MAGIC,
    VAULT_MAGIC_V2,
    vault_path,
    _vault_write_lock,
    VaultChangedError,
    VaultKey,
    _wrap_dek,
    WRAP_LEN,
    write_private_export,
    write_vault,
)
from preferences import (
    appearance_path,
    AUTO_LOCK_OPTIONS,
    CLIPBOARD_CLEAR_OPTIONS,
    DEFAULT_AUTO_LOCK_SECONDS,
    DEFAULT_CLIPBOARD_CLEAR_SECONDS,
    diagnostics_path,
    load_appearance_mode,
    load_onboarding_done,
    load_preferences,
    _normalize_choice,
    onboarding_path,
    _preference_flag,
    Preferences,
    preferences_path,
    resolve_dark_mode,
    store_appearance_mode,
    store_onboarding_done,
    store_preferences,
    system_prefers_dark,
    THEME_DARK,
    THEME_LIGHT,
    THEME_OPTIONS,
    THEME_SYSTEM,
    write_private_setting,
)

# "Last used" stamps from copying are saved at most this long after the copy.
LAST_USED_FLUSH_SECONDS = 300
# Typed unlocks, with Touch ID or Windows Hello set up but off, before the one-time offer to turn it on.
BIOMETRIC_REMINDER_UNLOCKS = 5
# How long the window waits for the answer to macOS's AutoFill question before going on.
AUTOFILL_ANSWER_SECONDS = 180
# How often the app checks whether the computer slept or its screen locked.
SYSTEM_LOCK_POLL_SECONDS = 5
APP_VERSION = "1.40.0"
HIBP_USER_AGENT = f"LocalPassword/{APP_VERSION}"

STYLES = app_stylesheet()


_PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _svg_section(name: str) -> bool:
    folded = name.lower()
    return "scalable" in folded or "symbolic" in folded


def scrub_icon_themes(root: Path) -> tuple[int, int]:
    """Remove SVG theme icons under root so GTK does not abort on Windows.

    The Windows SVG loader fails to open, and GTK then aborts on Adwaita's
    image-missing.svg. PNG icons stay. A one-pixel PNG fills that fallback.
    """
    if not root.is_dir():
        raise FileNotFoundError(_("Icon root is not a directory: {root}").format(root=root))
    icon_dirs: list[Path] = []
    for dirpath, _dirnames, _filenames in os.walk(root, followlinks=True):
        current = Path(dirpath)
        if current.name.lower() == "icons":
            icon_dirs.append(current)
    if not icon_dirs:
        raise FileNotFoundError(_("No icons directory under {root}").format(root=root))

    themes = 0
    removed = 0
    for icons in icon_dirs:
        for theme in icons.rglob("index.theme"):
            if not theme.is_file():
                continue
            themes += 1
            lines = theme.read_text(encoding="utf-8", errors="replace").splitlines()
            kept: list[str] = []
            skip = False
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    skip = _svg_section(stripped[1:-1])
                if skip:
                    continue
                if stripped.lower().startswith("directories="):
                    parts = [
                        part.strip()
                        for part in stripped.split("=", 1)[1].split(",")
                        if part.strip() and not _svg_section(part)
                    ]
                    line = "Directories=" + ",".join(parts)
                kept.append(line)
            theme.write_text("\n".join(kept) + "\n", encoding="utf-8")
        for cache in list(icons.rglob("icon-theme.cache")):
            if cache.is_file() and not cache.is_symlink():
                cache.unlink()
        for status in icons.rglob("status"):
            if status.is_dir():
                (status / "image-missing.png").write_bytes(_PNG_1PX)
        for svg in list(icons.rglob("*.svg")):
            if svg.is_file() or svg.is_symlink():
                svg.unlink()
                removed += 1
    remaining = [svg for icons in icon_dirs for svg in icons.rglob("*.svg")]
    if themes == 0:
        raise FileNotFoundError(_("No index.theme under {root}").format(root=root))
    if remaining:
        raise RuntimeError(_("SVG icons remain: {value}").format(value=remaining[0]))
    return themes, removed


def repair_bundled_icons() -> None:
    """Drop bundled SVG theme icons before GTK starts. Source checkouts are left alone."""
    # A macOS bundle is signed and may run from a read-only disk image.
    # Windows' SVG-loader workaround must never modify that bundle.
    if sys.platform == "darwin":
        return
    if not getattr(sys, "frozen", False):
        return
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    roots.append(Path(sys.executable).resolve().parent)
    seen: set[Path] = set()
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        try:
            scrub_icon_themes(root)
        except (FileNotFoundError, RuntimeError, OSError):
            continue


ONBOARDING_IMPORT_RESPONSE = 2


def copy_with_xclip(text: str) -> bool:
    """Copy text by piping it to xclip. The password is not a command argument."""
    if shutil.which("xclip") is None:
        return False
    try:
        subprocess.run(
            ["xclip", "-selection", "clipboard", "-in"],
            input=text.encode("utf-8"),
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return False
    return True


def read_xclip() -> str | None:
    """The clipboard text according to xclip, or None when xclip cannot say."""
    if shutil.which("xclip") is None:
        return None
    try:
        result = subprocess.run(
            ["xclip", "-selection", "clipboard", "-out"],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else None


def _icon_candidates() -> list[Path]:
    here = Path(__file__).resolve().parent
    root = generator.app_root()
    return [
        root / "local-password.png",
        here / "local-password.png",
        here / "packaging" / "windows" / "local-password.png",
        root / "local-password.svg",
        here / "local-password.svg",
        here / "packaging" / "local-password.svg",
        Path("/usr/share/icons/hicolor/scalable/apps/local-password.svg"),
    ]


def install_styles(gtk, gdk) -> None:
    """Add the app's colours, unless the desktop uses High Contrast, whose colours then show unchanged."""
    if high_contrast_active(gtk):
        return
    provider = gtk.CssProvider()
    provider.load_from_data(STYLES.encode("utf-8"))
    gtk.StyleContext.add_provider_for_screen(
        gdk.Screen.get_default(),
        provider,
        gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def set_windows_app_id() -> None:
    """Tell Windows this window is its own app, so the taskbar keeps its icon."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LocalPassword.App")
    except Exception:
        return


def show_already_running(gtk) -> None:
    dialog = gtk.MessageDialog(
        modal=True,
        message_type=gtk.MessageType.INFO,
        buttons=gtk.ButtonsType.OK,
        text=_("Local Password is already open"),
    )
    dialog.format_secondary_text(
        _("Switch to the window that is already open. A second copy could overwrite "
        "changes made in the first.")
    )
    dialog.set_title(_("Local Password"))
    dialog.run()
    dialog.destroy()


def main() -> None:
    crash_log.install(lambda: load_preferences().crash_diagnostics, diagnostics_path, APP_VERSION)
    set_windows_app_id()
    repair_bundled_icons()
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    if Gdk.Display.get_default() is None:
        print(
            _("Local Password needs a graphical session. There is no page to open."),
            file=sys.stderr,
        )
        raise SystemExit(1)

    instance = InstanceLock(instance_lock_path())
    link = setup_links.from_arguments(sys.argv[1:])
    if not instance.acquire():
        if link is None or not setup_links.hand_over(link, vault_path().parent):
            show_already_running(Gtk)
        raise SystemExit(0)

    install_styles(Gtk, Gdk)

    from gi.repository import GLib

    window = PasswordWindow(Gtk, Gdk)
    window.window.connect("destroy", Gtk.main_quit)
    window.start_browser_bridge()
    window.window.show_all()
    window.show_section(window.section)
    GLib.idle_add(window.maybe_show_onboarding)
    GLib.idle_add(window.maybe_prompt_lock_on_open)
    GLib.idle_add(window.maybe_check_for_updates)
    window.refresh_system_autofill()
    window.listen_for_app_transfers()
    if link is not None:
        # Waits until the questions above are answered.
        GLib.idle_add(window.open_code_link, link)
    try:
        Gtk.main()
    finally:
        window.stop_browser_bridge()


class PasswordWindow(GeneratorPage, DashboardPage, VaultPage, CodesPage, SettingsPage, SyncPage):
    """GTK window. Constructed with the Gtk and Gdk modules so import stays light.

    Each page's methods live in its own page_*.py class; this class holds what
    every page shares: the unlocked key, locking, the clipboard, and the dialogs
    that ask for the passphrase or recovery key.
    """

    # Pages read these through self: they cannot import this module.
    APP_VERSION = APP_VERSION
    HIBP_USER_AGENT = HIBP_USER_AGENT

    @property
    def vault_key(self) -> VaultKey | None:
        return self._vault_key

    @vault_key.setter
    def vault_key(self, material: VaultKey | None) -> None:
        # Every unlock, create, import, and re-key sets the key right after it
        # reads or writes the file, so the fingerprint is taken here.
        if material is None:
            self._browser_session.end()
            self._stop_wifi_sync()
        unlocking = material is not None and getattr(self, "_vault_key", None) is None
        rekeyed = material is not None and getattr(self, "_vault_key", None) not in (None, material)
        self._vault_key = material
        self._vault_fingerprint: str | None = None
        if material is not None:
            try:
                self._vault_fingerprint = vault_fingerprint()
            except OSError:
                pass
        if unlocking or rekeyed:
            # A new key (a passphrase change) means a new sync key: start again with it, and keep
            # no copy from another device that only the old passphrase opens.
            self._stop_wifi_sync()
            wifi_sync.drop_other_key_copies(material)
            self._start_wifi_sync()
        if unlocking:
            self._schedule_folder_sync()

    def _commit_vault(self, items: list[SavedPassword]) -> None:
        """Write the vault, refusing when another window or app changed the file first."""
        try:
            self._vault_fingerprint = write_vault(self.vault_key, items, expect_fingerprint=self._vault_fingerprint)
        except VaultChangedError:
            self._reload_changed_vault()
            raise
        # Every write starts from self.saved, so it carries the "last used" stamps.
        self._last_used_pending = False
        if not self._folder_syncing:
            self._schedule_folder_sync()

    def _reload_changed_vault(self) -> None:
        self._last_used_pending = False  # Stamps kept in memory go with the stale list.
        try:
            blob = read_vault_blob()
            latest = items_from_same_vault(blob, self.vault_key)
        except (OSError, ValueError):
            latest = None
        if latest is None:
            self._lock_saved()
            self._refresh_saved_rows()
            raise VaultChangedError(
                _("The vault was changed by another Local Password window or another app, "
                "so it was locked. Unlock it to load the latest version. Your change was not saved.")
            )
        self.saved = latest
        self._vault_fingerprint = hashlib.sha256(blob).hexdigest()
        self.revealed_names.clear()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def __init__(self, gtk, gdk) -> None:
        self.gtk = gtk
        self.gdk = gdk
        self.mode = "characters"
        self.current = ""
        self._browser_session = BrowserSession()
        # Windows opened while a browser request is answered stay above the browser.
        self._browser_requests = 0
        self._browser_bridge: BridgeServer | None = None
        self._safari_bridge: BridgeServer | None = None
        # Why Safari and other Mac apps cannot reach this app, or "" (Settings shows it on a Mac).
        self.system_bridge_problem = ""
        self.folder_settings = folder_sync.load_settings()
        self.folder_outcome: folder_sync.SyncOutcome | None = None
        self._folder_syncing = False
        self._peer_cache = folder_sync.PeerCache()
        # Devices removed with Manage devices that this device has not published yet.
        self._pending_forget: dict[str, str] = {}
        self._devices_refresh = None
        self._last_used_pending = False
        self._last_used_source = 0
        # Tests apply a sync in the same call instead of on a worker thread.
        self._folder_sync_inline = False
        self._folder_sync_source = 0
        self._folder_timer_source = 0
        self._wifi_service = None
        self._wifi_status_source = 0
        # Tests listen on localhost; the app uses this computer's local network address.
        self._wifi_host: str | None = None

        self.window = gtk.Window(title=_("Local Password"))
        self.window.set_default_size(1040, 720)
        self.window.set_size_request(640, 480)
        self.window.get_style_context().add_class("app")
        for icon in _icon_candidates():
            if icon.is_file():
                try:
                    self.window.set_icon_from_file(str(icon))
                except Exception:
                    pass
                break

        # A deep-green side strip holds the navigation and the lock; the page fills the rest.
        outer = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=0)
        self.window.add(outer)
        sidebar = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        sidebar.get_style_context().add_class("sidebar")
        sidebar.set_size_request(184, -1)
        outer.pack_start(sidebar, False, False, 0)
        self.sidebar = sidebar
        root = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(16)
        root.set_margin_start(18)
        root.set_margin_end(18)
        outer.pack_start(root, True, True, 0)

        self.theme_mode = load_appearance_mode()
        self.dark = resolve_dark_mode(self.theme_mode)
        self.preferences = load_preferences()
        # The Mac app keeps macOS's AutoFill list of logins in step with the vault (system_logins).
        self._system_logins = system_logins.MacStore() if system_logins.available() else None
        self._system_logins_sent = ""
        self.system_autofill_on: bool | None = None  # None until macOS has answered.
        # Moving logins to and from other password managers on this Mac (macOS 26, app_transfer).
        self._app_transfer = app_transfer.load()
        self._app_token = ""
        self._app_token_source = 0
        self.revealed_names: set[str] = set()
        self.breach_counts: dict[str, int] = {}
        self._breach_check_running = False
        self._import_report: object | None = None
        self._update_check_running = False
        self._latest_release: UpdateResult | None = None
        self._clipboard_generation = 0
        self._clipboard_value = ""
        self._clipboard_arrives_by = 0.0
        self._clipboard_clear_source = 0
        self._last_activity = time.monotonic()
        self._auto_lock_source = 0
        self._sleep_detector = system_lock.SleepDetector()
        self._screen_lock_watch = system_lock.ScreenLockWatch()
        self._pending_lock_message = ""
        self._search_source = 0
        self._saved_view_key: tuple | None = None
        self._saved_row_limit = SAVED_PAGE_SIZE
        self._saved_more: list[SavedPassword] = []
        self._idle_lock_source = 0
        self._native_choosers: list = []
        self._onboarding_scheduled = False

        brand_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        brand_row.set_margin_start(6)
        brand_row.set_margin_bottom(18)
        logo = self._brand_logo()
        if logo is not None:
            brand_row.pack_start(logo, False, False, 0)
        brand = gtk.Label(label=_("Local Password"), xalign=0)
        brand.set_line_wrap(True)
        brand.get_style_context().add_class("brand")
        brand_row.pack_start(brand, False, False, 0)
        sidebar.pack_start(brand_row, False, False, 0)

        self.saved_tab = gtk.Button(label=_("Vault"))
        self.create_tab = gtk.Button(label=_("Create"))
        self.dashboard_tab = gtk.Button(label=_("Checkup"))
        self.settings_tab = gtk.Button(label=_("Settings"))
        for button in (self.saved_tab, self.create_tab, self.dashboard_tab, self.settings_tab):
            button.get_style_context().add_class("side-nav")
            button.get_child().set_xalign(0)
            sidebar.pack_start(button, False, False, 0)
        self.dashboard_tab.set_tooltip_text(_("Get set up and the Security checkup"))
        self.dashboard_tab.connect("clicked", lambda *_args: self.show_section("dashboard"))
        self.create_tab.connect("clicked", lambda *_args: self.show_section("generate"))
        self.saved_tab.connect("clicked", lambda *_args: self.show_section("saved"))
        self.settings_tab.connect("clicked", lambda *_args: self.show_section("settings"))

        spacer = gtk.Box()
        spacer.set_vexpand(True)
        sidebar.pack_start(spacer, True, True, 0)
        status_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        status_box.set_margin_start(6)
        status_box.set_margin_end(6)
        self.vault_status = gtk.Label(label=_("No vault yet"), xalign=0)
        self.vault_status.set_line_wrap(True)
        self.vault_status.get_style_context().add_class("vault-status")
        self.header_lock_button = gtk.Button(label=_("Unlock"))
        self.header_lock_button.get_style_context().add_class("secondary")
        self.header_lock_button.set_no_show_all(True)
        self.header_lock_button.hide()
        self.header_lock_button.connect("clicked", self.on_lock_toggle)
        self.update_available_button = gtk.Button(label=_("Update available"))
        self.update_available_button.get_style_context().add_class("secondary")
        self.update_available_button.set_tooltip_text(_("A newer release is on GitHub. Opens Settings."))
        self.update_available_button.set_no_show_all(True)
        self.update_available_button.hide()
        self.update_available_button.connect("clicked", lambda *_args: self.show_section("settings"))
        status_box.pack_start(self.update_available_button, False, False, 0)
        status_box.pack_start(self.vault_status, False, False, 0)
        status_box.pack_start(self.header_lock_button, False, False, 0)
        sidebar.pack_start(status_box, False, False, 0)

        # The strip names the page; these stay for the window title and screen readers.
        self.page_title = gtk.Label(label=_("Vault"), xalign=0)
        self.page_subtitle = gtk.Label(xalign=0)

        dashboard_frame, dashboard_shell = self._card()
        self.dashboard_view = dashboard_frame
        self.dashboard_view.set_vexpand(True)
        self.dashboard_view.set_no_show_all(True)
        self.dashboard_view.hide()
        root.pack_start(self.dashboard_view, True, True, 0)
        self._build_dashboard(self._scroll_page(dashboard_shell))

        columns = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=14)
        columns.set_vexpand(True)
        columns.set_homogeneous(True)
        self.create_view = columns
        root.pack_start(self.create_view, True, True, 0)

        controls_frame, controls_shell = self._card()
        columns.pack_start(controls_frame, True, True, 0)
        self._build_controls(self._scroll_page(controls_shell))

        result_frame, result = self._card()
        columns.pack_start(result_frame, True, True, 0)
        self._build_result(self._scroll_page(result))
        columns.reorder_child(result_frame, 0)

        saved_frame, saved_inner = self._card()
        self.saved_view = saved_frame
        self.saved_view.set_vexpand(True)
        self.saved_view.set_no_show_all(True)
        self.saved_view.hide()
        root.pack_start(self.saved_view, True, True, 0)

        settings_frame, settings_shell = self._card()
        self.settings_view = settings_frame
        self.settings_view.set_vexpand(True)
        self.settings_view.set_no_show_all(True)
        self.settings_view.hide()
        root.pack_start(self.settings_view, True, True, 0)
        self._build_settings(self._scroll_page(settings_shell))
        self.apply_dark()
        self._build_manager(saved_inner)
        self._track_activity(self.window)
        self._arm_auto_lock_timer()
        self._arm_system_lock_timer()
        self.window.connect("destroy", lambda *_args: self._on_window_destroyed())
        self._arm_folder_timer()
        self._show_folder_settings()

    def maybe_show_onboarding(self) -> bool:
        if self._onboarding_scheduled or load_onboarding_done():
            return False
        self._onboarding_scheduled = True
        self._show_onboarding()
        return False

    def maybe_prompt_lock_on_open(self) -> bool:
        """When "Ask to unlock when the app opens" is on, ask for the passphrase as soon as the window appears."""
        if not self.preferences.lock_on_open:
            return False
        if self.vault_key is not None or not self.locked:
            return False
        if not self._ensure_vault_key():
            self._update_lock_button()
            return False
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()
        else:
            self._refresh_saved_rows()
        return False

    def _show_onboarding(self) -> None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Welcome to Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        skip = dialog.add_button(_("Skip"), gtk.ResponseType.CANCEL)
        skip.get_style_context().add_class("secondary")
        import_button = dialog.add_button(_("Import passwords"), ONBOARDING_IMPORT_RESPONSE)
        import_button.get_style_context().add_class("secondary")
        start = dialog.add_button(_("Get started"), gtk.ResponseType.OK)
        start.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(18)
        title = gtk.Label(label=_("Passwords stay on this computer"), xalign=0)
        title.get_style_context().add_class("section-title")
        content.pack_start(title, False, False, 0)
        for line in (
            _("Generate a strong password or word passphrase, then save it under a name."),
            _("The first save asks for a passphrase and shows a recovery key once. Write that key down."),
            _("Your vault stays encrypted. Unlock it with the passphrase or recovery key."),
            _("Use Create for passwords, Vault to search and manage, and Settings for backups."),
            _("Moving from another password manager? Import passwords reads its CSV export."),
        ):
            label = gtk.Label(label=line, xalign=0)
            label.set_line_wrap(True)
            label.get_style_context().add_class("hint")
            content.pack_start(label, False, False, 0)
        content.pack_start(self._csv_export_help(), False, False, 0)
        # Offered here as well as in Settings; it stays off unless chosen.
        self.onboarding_updates = gtk.CheckButton(label=_("Check for updates once a week"))
        self.onboarding_updates.set_active(self.preferences.check_updates_weekly)
        updates_hint = gtk.Label(
            label=_("Asks GitHub whether a newer version exists. Nothing about your vault is sent."), xalign=0
        )
        updates_hint.set_line_wrap(True)
        updates_hint.get_style_context().add_class("hint")
        # The Microsoft Store copy gets its updates from the Store.
        if not store_package.running_from_store():
            content.pack_start(self.onboarding_updates, False, False, 0)
            content.pack_start(updates_hint, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        weekly = self.onboarding_updates.get_active()
        dialog.destroy()
        if weekly != self.preferences.check_updates_weekly:
            self.weekly_updates_switch.set_active(weekly)
        try:
            store_onboarding_done()
        except OSError:
            pass
        if response == ONBOARDING_IMPORT_RESPONSE:
            self.on_import_csv()

    def _note_activity(self, *_args) -> bool:
        self._last_activity = time.monotonic()
        return False

    def _track_activity(self, window) -> None:
        """Count key presses, clicks, and scrolling anywhere in this window as activity."""
        if getattr(window, "_lp_activity_controllers", None) is not None:
            return
        gtk = self.gtk
        window.connect("key-press-event", self._note_activity)
        window.connect("button-press-event", self._note_activity)
        # Capture-phase controllers see clicks and scrolls that child widgets consume.
        # GTK 3 does not keep controllers alive, so the window wrapper holds them.
        controllers = []
        try:
            press = gtk.GestureMultiPress.new(window)
            press.set_button(0)
            press.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
            press.connect("pressed", self._note_activity)
            controllers.append(press)
        except (AttributeError, TypeError):
            pass
        self._watch_scrolling()
        window._lp_activity_controllers = controllers

    def _watch_scrolling(self) -> None:
        """Count scrolling in any window as activity, without taking the scroll away.

        A capture-phase Gtk.EventControllerScroll on the window would see every scroll,
        but in GTK 3 it also stops the event there, so lists stopped moving with a mouse
        wheel or trackpad. Look at events on their way into GTK instead, then hand each
        one on unchanged.
        """
        if getattr(self, "_lp_scroll_hook", False):
            return
        gtk, gdk = self.gtk, self.gdk

        def hook(event, *_data) -> None:
            if event.type == gdk.EventType.SCROLL:
                self._note_activity()
            gtk.main_do_event(event)

        try:
            gdk.event_handler_set(hook)
        except (AttributeError, TypeError):
            return
        self._lp_scroll_hook = True

    def _open_modal_windows(self) -> list:
        return [
            window
            for window in self.gtk.Window.list_toplevels()
            if window is not self.window and window.get_visible() and window.get_modal()
        ]

    def _arm_auto_lock_timer(self) -> None:
        from gi.repository import GLib

        if self._auto_lock_source:
            GLib.source_remove(self._auto_lock_source)
            self._auto_lock_source = 0
        if self.preferences.auto_lock_seconds <= 0:
            return
        self._auto_lock_source = GLib.timeout_add_seconds(15, self._check_auto_lock)

    def _check_auto_lock(self) -> bool:
        from gi.repository import GLib

        seconds = self.preferences.auto_lock_seconds
        if seconds <= 0 or self.vault_key is None:
            return True
        for window in self._open_modal_windows():
            self._track_activity(window)
        if time.monotonic() - self._last_activity < seconds or self._idle_lock_source:
            return True
        if self._finish_idle_lock():
            self._idle_lock_source = GLib.timeout_add(200, self._finish_idle_lock)
        return True

    def _arm_system_lock_timer(self) -> None:
        from gi.repository import GLib

        GLib.timeout_add_seconds(SYSTEM_LOCK_POLL_SECONDS, self._check_system_lock)

    def _check_system_lock(self) -> bool:
        """Lock when the computer slept or its screen is locked (Settings: Lock when the computer sleeps)."""
        from gi.repository import GLib

        # Both are read on every tick, so a lock that started while the vault was closed
        # does not count once it opens.
        slept = self._sleep_detector.slept()
        screen_locked = self._screen_lock_watch.just_locked(system_lock.screen_locked())
        if not self.preferences.lock_on_sleep or self.vault_key is None or self._idle_lock_source:
            return True
        if slept or screen_locked:
            self._pending_lock_message = _("The vault locked when the computer slept or its screen locked.")
            if self._finish_idle_lock():
                self._idle_lock_source = GLib.timeout_add(200, self._finish_idle_lock)
        return True

    def _finish_idle_lock(self) -> bool:
        """Lock once no dialog still depends on the unlocked vault.

        Dialogs run nested main loops, and the code after them writes with the
        vault key. Locking underneath them would lose the edit or crash, so they
        are cancelled first and the lock waits until they have returned.
        Returns True while it still has to wait.
        """
        if self.vault_key is None:
            self._idle_lock_source = 0
            return False
        if self._native_choosers:
            # A system file window cannot be cancelled from here on every system; wait for it.
            for chooser in list(self._native_choosers):
                chooser.hide()
            return True
        blocking = [
            window
            for window in self._open_modal_windows()
            if not getattr(window, "_lp_lock_safe", False)
        ]
        if blocking:
            for window in blocking:
                if isinstance(window, self.gtk.Dialog):
                    window.response(self.gtk.ResponseType.CANCEL)
                else:
                    window.close()
            return True
        self._idle_lock_source = 0
        self._lock_saved()
        message, self._pending_lock_message = self._pending_lock_message, ""
        self.status.set_text(message or _("The vault locked after sitting idle."))
        return False

    def _schedule_clipboard_clear(self, text: str) -> None:
        from gi.repository import GLib

        seconds = self.preferences.clipboard_clear_seconds
        if seconds <= 0 or not text:
            return
        self._clipboard_generation += 1
        generation = self._clipboard_generation
        self._clipboard_value = text
        if self._clipboard_clear_source:
            GLib.source_remove(self._clipboard_clear_source)
        self._clipboard_clear_source = GLib.timeout_add_seconds(
            seconds, self._clear_clipboard_if_unchanged, generation
        )

    def _on_window_destroyed(self) -> None:
        # Runs before Gtk.main_quit, while the clipboard can still be read.
        self.flush_last_used()
        self.clear_pending_clipboard()
        self._stop_folder_sync()
        self._stop_wifi_sync()

    def clear_pending_clipboard(self) -> None:
        """Clear a copied value now instead of when its timer fires (quit and lock).

        Only clears what this app copied and only if it is still on the clipboard,
        so text the user copied elsewhere afterwards is left alone.
        """
        if not self._clipboard_value:
            return
        if self._clipboard_clear_source:
            from gi.repository import GLib

            GLib.source_remove(self._clipboard_clear_source)
            self._clipboard_clear_source = 0
        self._clear_clipboard_if_unchanged(self._clipboard_generation)

    def _clear_clipboard_if_unchanged(self, generation: int) -> bool:
        self._clipboard_clear_source = 0
        if generation != self._clipboard_generation:
            return False
        expected = self._clipboard_value
        self._clipboard_value = ""
        if not expected:
            return False
        # Windows: GTK's clipboard is often not the system clipboard. Clear Win32 first.
        if sys.platform == "win32":
            current = generator.read_windows_clipboard_text()
            if current == expected:
                generator.clear_windows_clipboard()
        # Only clear if the copied text is still there: the user may have copied
        # something else since. GTK reads whoever owns the clipboard, this app
        # included; asking xclip while this app owns it would stall.
        try:
            clipboard = self.gtk.Clipboard.get(self.gdk.SELECTION_CLIPBOARD)
            current = clipboard.wait_for_text()
            while current != expected and time.monotonic() < self._clipboard_arrives_by:
                time.sleep(0.01)
                current = clipboard.wait_for_text()
        except Exception:
            clipboard, current = None, read_xclip()
        if current != expected:
            return False
        if copy_with_xclip(""):
            return False
        if clipboard is not None:
            try:
                clipboard.set_text("", -1)
                clipboard.store()
            except Exception:
                pass
        return False

    def apply_dark(self) -> None:
        context = self.window.get_style_context()
        if self.dark:
            context.add_class("dark")
        else:
            context.remove_class("dark")
        # Widgets the app's stylesheet does not colour (menus, plain buttons, tick boxes) follow too.
        settings = self.gtk.Settings.get_default()
        if settings is not None and not high_contrast_active(self.gtk):
            settings.set_property("gtk-application-prefer-dark-theme", bool(self.dark))
        self._style_theme_buttons()

    def _match_dialog(self, dialog) -> None:
        context = dialog.get_style_context()
        context.add_class("app")
        if self.dark:
            context.add_class("dark")
        dialog.connect("show", self._style_dialog_buttons)
        self._track_activity(dialog)
        if getattr(self, "_browser_requests", 0):
            # The browser has focus; keep the approval in front of it, and flash the
            # taskbar or dock where the system will not hand over focus.
            dialog.set_keep_above(True)
            dialog.set_urgency_hint(True)

    @staticmethod
    def _style_dialog_buttons(dialog) -> None:
        """Give buttons no code styled, such as Cancel and OK, the app's look in light and dark."""
        styled = {"primary", "secondary", "destructive"}

        def style(widget, in_action_area: bool) -> None:
            context = widget.get_style_context()
            if hasattr(widget, "clicked"):
                if in_action_area and not styled.intersection(context.list_classes()):
                    context.add_class("secondary")
            elif hasattr(widget, "get_children"):
                in_action_area = in_action_area or context.has_class("dialog-action-area")
                for child in widget.get_children():
                    style(child, in_action_area)

        style(dialog, False)

    def _card(self):
        outer = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL)
        outer.get_style_context().add_class("card")
        outer.set_vexpand(True)
        inner = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL, spacing=12)
        for setter in (
            inner.set_margin_top,
            inner.set_margin_bottom,
            inner.set_margin_start,
            inner.set_margin_end,
        ):
            setter(18)
        outer.pack_start(inner, True, True, 0)
        return outer, inner

    def _scroll_page(self, page):
        """Wrap page content so short windows can scroll to the bottom."""
        gtk = self.gtk
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_hexpand(True)
        # Keep the scrollbar from covering labels on narrow widths.
        try:
            scroller.set_overlay_scrolling(True)
        except AttributeError:
            pass
        inner = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        scroller.add(inner)
        page.pack_start(scroller, True, True, 0)
        return inner

    def _brand_logo(self):
        gtk = self.gtk
        try:
            from gi.repository import GdkPixbuf
        except Exception:
            return None
        for path in _icon_candidates():
            if not path.is_file() or path.suffix.lower() != ".png":
                continue
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 28, 28, True)
            except Exception:
                continue
            return gtk.Image.new_from_pixbuf(pixbuf)
        return None

    def _labeled(self, caption: str, control):
        row = self.gtk.Box(orientation=self.gtk.Orientation.VERTICAL, spacing=4)
        line = self.gtk.Box(orientation=self.gtk.Orientation.HORIZONTAL, spacing=8)
        label = self.gtk.Label(label=caption, xalign=0)
        label.set_hexpand(True)
        label_control(label, control)
        line.pack_start(label, True, True, 0)
        line.pack_start(control, False, False, 0)
        row.pack_start(line, False, False, 0)
        return row

    def _switch_row(self, parent, label: str, active: bool):
        gtk = self.gtk
        row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        caption = gtk.Label(label=label, xalign=0)
        caption.set_line_wrap(True)
        caption.set_hexpand(True)
        switch = gtk.Switch()
        switch.set_active(active)
        switch.set_valign(gtk.Align.CENTER)
        switch.set_tooltip_text(label)
        label_control(caption, switch)
        row.pack_start(caption, True, True, 0)
        row.pack_end(switch, False, False, 0)
        parent.pack_start(row, False, False, 0)
        return switch

    def show_section(self, section: str) -> None:
        """Show Dashboard, Generate, Saved, or Settings. Hidden pages stay hidden after show_all."""
        self._note_activity()
        if section == "create":
            section = "generate"
        if section not in ("dashboard", "generate", "saved", "settings"):
            section = "dashboard"
        self.section = section
        views = {
            "dashboard": self.dashboard_view,
            "generate": self.create_view,
            "saved": self.saved_view,
            "settings": self.settings_view,
        }
        titles = {
            "dashboard": _("Checkup"),
            "generate": _("Create"),
            "saved": _("Vault"),
            "settings": _("Settings"),
        }
        for name, view in views.items():
            if name == section:
                view.set_no_show_all(False)
                view.show_all()
            else:
                view.set_no_show_all(True)
                view.hide()
        self.page_title.set_text(titles[section])
        self.window.set_title(_("{page} – Local Password").format(page=titles[section]))
        self.page_subtitle.set_text({
            "generate": _("Make a password. Save it when you’re ready."),
            "saved": _("Your logins and account details."),
            "settings": _("Make Local Password work for you."),
            "dashboard": _("Your vault on this computer."),
        }[section])
        if section in ("dashboard", "settings"):
            self.refresh_system_autofill()  # It can be switched in System Settings at any time.
        if section == "saved":
            self._refresh_saved_rows()
            self._update_lock_button()
        elif section == "generate":
            self.apply_mode()
            # Opening Create shows a fresh password right away instead of an empty box.
            if not self.current:
                self.on_generate(None)
        elif section == "dashboard":
            self._refresh_dashboard()
            self._update_lock_button()
        elif section == "settings":
            self._refresh_diagnostics()
        for button, name in (
            (self.dashboard_tab, "dashboard"),
            (self.create_tab, "generate"),
            (self.saved_tab, "saved"),
            (self.settings_tab, "settings"),
        ):
            style = button.get_style_context()
            if name == section:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def _guard_memory(self, locked: bool) -> None:
        bio = desktop_biometrics.store()
        if isinstance(bio, desktop_biometrics.LinuxFingerprint):
            bio.guard(locked)

    def _update_lock_button(self) -> None:
        self._guard_memory(self.vault_key is None)
        style = self.lock_button.get_style_context()
        header = self.header_lock_button.get_style_context()
        status = self.vault_status.get_style_context()
        status.remove_class("locked")
        status.remove_class("unlocked")
        if self.vault_key is not None:
            # Header Lock is enough when unlocked; keep the page clear.
            self.lock_button.hide()
            self.header_lock_button.set_label(_("Lock"))
            header.remove_class("primary")
            header.add_class("secondary")
            self.header_lock_button.show()
            self.vault_status.set_text(_("Vault unlocked"))
            status.add_class("unlocked")
            return
        if self.locked:
            self.lock_button.set_label(_("Unlock"))
            style.add_class("primary")
            style.remove_class("secondary")
            self.lock_button.show()
            self.header_lock_button.set_label(_("Unlock"))
            header.add_class("primary")
            header.remove_class("secondary")
            self.header_lock_button.show()
            self.vault_status.set_text(_("Vault locked"))
            status.add_class("locked")
            return
        self.lock_button.hide()
        self.header_lock_button.hide()
        self.vault_status.set_text(_("No vault yet"))

    # Touch ID and Windows Hello (desktop_biometrics). Biometric unlock is on while the saved item exists.

    def _run_blocking(self, work: Callable[[], str | None]) -> str | None:
        """Run [work] on a thread while the window keeps drawing; for Touch ID and Windows Hello."""
        from gi.repository import GLib

        gtk = self.gtk
        result: dict = {}
        done = threading.Event()

        def run() -> None:
            try:
                result["value"] = work()
            finally:
                done.set()
                GLib.idle_add(lambda: False)  # Wake the loop below.

        self.window.set_sensitive(False)
        try:
            threading.Thread(target=run, daemon=True).start()
            while not done.is_set():
                gtk.main_iteration_do(True)
        finally:
            self.window.set_sensitive(True)
        return result.get("value")

    def _biometric_unlock(self, attempt: Callable[[str], None]) -> str | None:
        """The passphrase from Touch ID or Windows Hello, already tried with [attempt], or None to ask."""
        bio = desktop_biometrics.store()
        if bio is None or not bio.has_item():
            return None
        if isinstance(bio, desktop_biometrics.LinuxFingerprint):
            if not bio.ready():
                return None  # Not typed since the app started.
            secret = self._ask_for_finger(
                lambda progress, cancelled: bio.read("", progress, cancelled), _("Use passphrase")
            )
        else:
            secret = self._run_blocking(lambda: bio.read(_("unlock your vault")))
        if secret is None:
            return None  # Cancelled, or no match: the passphrase window opens.
        try:
            attempt(secret)
        except ValueError:
            # The passphrase was changed on another device or by sync.
            if isinstance(bio, desktop_biometrics.LinuxFingerprint):
                bio.forget()  # Typing the new one is enough.
                return None
            bio.remove()
            self.status.set_text(
                _("{name} unlock was turned off because the passphrase changed. Unlock with the "
                  "passphrase, then turn it on again in Settings.").format(name=bio.name)
            )
            return None
        return secret

    def _ask_for_finger(self, work: Callable, button: str):
        """What [work] returns, with a window that asks for the finger while it waits.

        Linux shows no window of its own for the reader. [work] runs on a thread and gets a
        function that changes the window's text and an event that is set when [button], which
        closes the window, is chosen. None then.
        """
        from gi.repository import GLib

        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(button, gtk.ResponseType.CANCEL)
        content = dialog.get_content_area()
        content.set_spacing(12)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        icon = gtk.Image.new_from_icon_name("auth-fingerprint-symbolic", gtk.IconSize.DIALOG)
        if gtk.IconTheme.get_default().has_icon("auth-fingerprint-symbolic"):
            content.pack_start(icon, False, False, 0)
        label = gtk.Label(label=_("Touch the fingerprint reader."))
        label.set_line_wrap(True)
        label.set_max_width_chars(36)
        label.set_width_chars(36)
        content.pack_start(label, False, False, 0)
        dialog.show_all()

        cancelled = threading.Event()
        result: dict = {}

        def show(text: str) -> bool:
            if not cancelled.is_set():
                label.set_text(text)
            return False

        def finished() -> bool:
            if not cancelled.is_set():
                dialog.response(gtk.ResponseType.OK)
            return False

        def run() -> None:
            try:
                result["value"] = work(lambda text: GLib.idle_add(show, text), cancelled)
            finally:
                GLib.idle_add(finished)

        reader = threading.Thread(target=run, daemon=True)
        reader.start()
        response = dialog.run()
        cancelled.set()
        dialog.destroy()
        reader.join(5)  # The reader is let go before anything else asks for it.
        return result.get("value") if response == gtk.ResponseType.OK else None

    def _offer_biometrics(self, phrase: str) -> None:
        """Ask once whether to unlock with Touch ID or Windows Hello from now on.

        Not on Linux, where a locked vault is less protected with it: there it is only in Settings.
        """
        bio = desktop_biometrics.store()
        if bio is None or bio.has_item() or isinstance(bio, desktop_biometrics.LinuxFingerprint):
            return
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.NONE,
            text=_("Unlock with {name}?").format(name=bio.name),
        )
        dialog.format_secondary_text(
            _("{name} unlocks your vault without typing the passphrase. The passphrase always works "
              "too. You can turn it off in Settings.").format(name=bio.name)
        )
        dialog.add_button(_("Not now"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Turn on"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        dialog.set_title(_("Local Password"))
        self._match_dialog(dialog)
        response = dialog.run()
        dialog.destroy()
        if response == gtk.ResponseType.OK:
            self._turn_on_biometrics(phrase)

    def _turn_on_biometrics(self, phrase: str) -> bool:
        bio = desktop_biometrics.store()
        if bio is None:
            return False
        if isinstance(bio, desktop_biometrics.LinuxFingerprint):
            saved = self._ask_for_finger(
                lambda progress, cancelled: bio.save(phrase, progress, cancelled), _("Cancel")
            )
        else:
            # Windows Hello shows its own window while the key is made, so save off the main loop.
            saved = self._run_blocking(lambda: "on" if bio.save(phrase) else None)
        if saved:
            self.status.set_text(_("{name} unlock is on.").format(name=bio.name))
            ok = True
        else:
            self.status.set_text(_("{name} unlock could not be turned on.").format(name=bio.name))
            ok = False
        if hasattr(self, "biometric_button"):
            self._show_biometric_state()
        if not ok:
            # Say it where the person is looking: the status line is easy to miss behind the next window.
            self._show_notice(
                _("{name} unlock is not on").format(name=bio.name),
                _("Your fingerprint did not match, or this was cancelled. Nothing else changed: your "
                  "passphrase opens the vault. You can try again in Settings.")
                if isinstance(bio, desktop_biometrics.LinuxFingerprint) else
                _("{name} was cancelled or did not match. Nothing else changed: your passphrase opens "
                  "the vault. You can try again in Settings.").format(name=bio.name),
            )
        return ok

    def _show_notice(self, title: str, detail: str) -> None:
        """One message with an OK button."""
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window, modal=True, message_type=gtk.MessageType.INFO,
            buttons=gtk.ButtonsType.OK, text=title,
        )
        dialog.format_secondary_text(detail)
        dialog.set_title(_("Local Password"))
        self._match_dialog(dialog)
        dialog.run()
        dialog.destroy()

    # AutoFill on a Mac (system_logins). macOS turns the extension on only when the person agrees.

    def refresh_system_autofill(self) -> None:
        """Ask macOS whether Local Password is on in AutoFill, then update Settings and Get set up."""
        if self._system_logins is None:
            return
        from gi.repository import GLib

        def answered(on: bool) -> None:
            GLib.idle_add(self._note_system_autofill, on)

        try:
            self._system_logins.autofill_enabled(answered)
        except Exception:  # noqa: BLE001 - only a status; the vault must keep working.
            pass

    def _note_system_autofill(self, on: bool) -> bool:
        changed = self.system_autofill_on != on
        self.system_autofill_on = on
        if hasattr(self, "system_autofill_button"):
            self._show_system_autofill()
        if changed:
            if on:
                self._system_logins_sent = ""  # macOS takes the list only once AutoFill is on.
                self._sync_system_logins()
            if self.section == "dashboard":
                self._refresh_dashboard()
        return False

    def turn_on_system_autofill(self, *_args) -> bool:
        """Show macOS's own question to fill from Local Password; System Settings where it has none.

        Waits for the answer, so the next window does not open on top of the question.
        """
        store = self._system_logins
        if store is None:
            return False
        from gi.repository import GLib

        answer: dict[str, bool] = {}

        def answered(on: bool) -> None:
            answer["on"] = on
            GLib.idle_add(lambda: False)  # Wake the loop below.

        try:
            asked = store.request_autofill(answered)
        except Exception:  # noqa: BLE001 - the vault must keep working when macOS refuses.
            asked = False
        if not asked:
            store.open_autofill_settings()
            return False
        waiting = GLib.timeout_add_seconds(AUTOFILL_ANSWER_SECONDS, lambda: answer.setdefault("on", False) and False)
        self.window.set_sensitive(False)
        try:
            while "on" not in answer:
                self.gtk.main_iteration_do(True)
        finally:
            self.window.set_sensitive(True)
            if GLib.MainContext.default().find_source_by_id(waiting) is not None:
                GLib.source_remove(waiting)
        self._note_system_autofill(answer["on"])
        self.status.set_text(
            _("AutoFill is on. Safari and other apps can fill from Local Password.") if answer["on"]
            else _("AutoFill is not on. You can turn it on later in Settings, Browser fill.")
        )
        return answer["on"]

    def _count_passphrase_unlock(self, phrase: str) -> None:
        """After a few typed unlocks with Touch ID off, offer it once more. Never again after that."""
        prefs = self.preferences
        bio = desktop_biometrics.store()
        if isinstance(bio, desktop_biometrics.LinuxFingerprint):
            return
        if bio is None or prefs.biometric_reminder_shown or bio.has_item():
            return
        unlocks = prefs.passphrase_unlocks + 1
        due = unlocks >= BIOMETRIC_REMINDER_UNLOCKS
        self.preferences = replace(prefs, passphrase_unlocks=unlocks, biometric_reminder_shown=due)
        try:
            store_preferences(self.preferences)
        except OSError:
            return
        if due:
            self._offer_biometrics(phrase)

    def _prompt_passphrase(
        self, *, confirm: bool, message: str | None = None, attempt: Callable[[str], None] | None = None,
        biometrics: bool = True,
    ) -> str | None:
        """Ask for a passphrase. With [attempt], the window stays open until it accepts one.

        [attempt] gets each passphrase and raises ValueError with the reason when it is
        wrong; the reason shows in the window, which stays open for another try. Cancel
        still closes it and returns None. Touch ID or Windows Hello is tried first when
        it is on, unless [biometrics] is False.
        """
        if not confirm and attempt is not None and biometrics:
            from_biometrics = self._biometric_unlock(attempt)
            if from_biometrics is not None:
                return from_biometrics
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Continue"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_spacing(8)
        if message is None and confirm:
            message = _("Choose a passphrase to lock the vault. It is not stored.")
        elif message is None:
            message = _("Enter the passphrase or the recovery key.")
        label = gtk.Label(label=message, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        if confirm:
            warning = gtk.Label(label=PASSPHRASE_LOSS_WARNING, xalign=0)
            warning.set_line_wrap(True)
            warning.set_max_width_chars(42)
            warning.get_style_context().add_class("danger")
            content.pack_start(warning, False, False, 0)
        entry = gtk.Entry()
        entry.set_visibility(False)
        entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
        entry.set_placeholder_text(_("Passphrase") if confirm else _("Passphrase or recovery key"))
        set_accessible_name(entry, _("Passphrase") if confirm else _("Passphrase or recovery key"), message)
        content.pack_start(entry, False, False, 0)
        confirm_entry = None
        if confirm:
            confirm_entry = gtk.Entry()
            confirm_entry.set_visibility(False)
            confirm_entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
            confirm_entry.set_placeholder_text(_("Repeat the passphrase"))
            set_accessible_name(confirm_entry, _("Repeat the passphrase"))
            content.pack_start(confirm_entry, False, False, 0)
            strength = gtk.Label(label="", xalign=0)
            strength.set_line_wrap(True)
            strength.set_max_width_chars(42)
            strength.get_style_context().add_class("hint")
            content.pack_start(strength, False, False, 0)
            entry.connect(
                "changed",
                lambda widget: strength.set_text(generator.passphrase_strength_label(widget.get_text())),
            )
            tip = gtk.Label(label=PASSPHRASE_TIP, xalign=0)
            tip.set_line_wrap(True)
            tip.set_max_width_chars(42)
            tip.get_style_context().add_class("hint")
            content.pack_start(tip, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        for field in (entry, confirm_entry):
            if field is not None:
                field.connect("changed", lambda *_args: problem.set_text(""))
        dialog.show_all()
        entry.grab_focus()
        entry.connect("activate", lambda *_args: dialog.response(gtk.ResponseType.OK))
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            first = entry.get_text()
            second = confirm_entry.get_text() if confirm_entry is not None else first
            if len(first) < MIN_PASSPHRASE_LENGTH:
                problem.set_text(
                    _("Use at least {MIN_PASSPHRASE_LENGTH} characters for the passphrase.").format(MIN_PASSPHRASE_LENGTH=MIN_PASSPHRASE_LENGTH)
                )
                continue
            if confirm:
                weakness = generator.passphrase_problem(first)
                if weakness is not None:
                    problem.set_text(weakness)
                    continue
            if first != second:
                problem.set_text(_("Those passphrases do not match."))
                continue
            if attempt is not None:
                # Unlocking takes a moment; say so before the key derivation runs.
                problem.get_style_context().remove_class("danger")
                problem.set_text(_("Unlocking…"))
                dialog.set_sensitive(False)
                while gtk.events_pending():
                    gtk.main_iteration_do(False)
                try:
                    attempt(first)
                except ValueError as exc:
                    dialog.set_sensitive(True)
                    problem.get_style_context().add_class("danger")
                    problem.set_text(_("{reason} Try again, or cancel.").format(reason=str(exc)))
                    entry.grab_focus()
                    entry.select_region(0, -1)
                    continue
                except Exception:
                    dialog.destroy()
                    raise
            dialog.destroy()
            if attempt is not None and not confirm:
                bio = desktop_biometrics.store()
                if biometrics and isinstance(bio, desktop_biometrics.LinuxFingerprint):
                    bio.remember(first)
                self._count_passphrase_unlock(first)
            return first

    def _confirm_recovery_key(self, recovery_key: str) -> bool:
        """Show the recovery key once. Saving continues only after two of its words are typed back."""
        gtk = self.gtk
        back_response = 1
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        back_button = dialog.add_button(_("Back"), back_response)
        continue_button = dialog.add_button(_("Next"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        outer = dialog.get_content_area()
        outer.set_margin_top(16)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        stack = gtk.Stack()
        outer.pack_start(stack, True, True, 0)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        stack.add_named(content, "key")
        label = gtk.Label(
            label=(
                _("Write down this recovery key. It opens your vault if you forget the passphrase. "
                "It will not be shown again.")
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        key = gtk.Label(label=recovery_key, xalign=0)
        key.set_line_wrap(True)
        key.set_selectable(True)
        key.set_max_width_chars(42)
        key.get_style_context().add_class("recovery-key")
        content.pack_start(key, False, False, 0)
        key_actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        key_actions.set_homogeneous(True)
        print_button = gtk.Button(label=_("Print recovery sheet"))
        print_button.get_style_context().add_class("secondary")
        print_button.connect("clicked", lambda *_args: self._print_recovery_sheet(recovery_key))
        key_actions.pack_start(print_button, True, True, 0)
        save_pdf = gtk.Button(label=_("Save as PDF"))
        save_pdf.get_style_context().add_class("secondary")
        key_actions.pack_start(save_pdf, True, True, 0)
        copy = gtk.Button(label=_("Copy recovery key"))
        copy.get_style_context().add_class("secondary")
        copy.connect("clicked", lambda *_args: self.on_copy_text(recovery_key))
        key_actions.pack_start(copy, True, True, 0)
        content.pack_start(key_actions, False, False, 0)
        copy_warning = gtk.Label(
            label=(
                _("Writing the key on paper is safer. Other apps and clipboard managers "
                "can read what you copy until it is cleared.")
            ),
            xalign=0,
        )
        copy_warning.set_line_wrap(True)
        copy_warning.set_max_width_chars(42)
        copy_warning.get_style_context().add_class("hint")
        content.pack_start(copy_warning, False, False, 0)
        pdf_note = gtk.Label(label="", xalign=0)
        pdf_note.set_line_wrap(True)
        pdf_note.set_max_width_chars(42)
        pdf_note.set_selectable(True)
        pdf_note.set_no_show_all(True)
        content.pack_start(pdf_note, False, False, 0)

        def on_save_pdf(*_args) -> None:
            target = self._choose_recovery_pdf(dialog)
            if target is None:
                return
            if self._print_recovery_sheet(recovery_key, export_to=target):
                pdf_note.get_style_context().remove_class("danger")
                pdf_note.get_style_context().add_class("hint")
                pdf_note.set_text(
                    _("Saved to {path}. Anyone with this file and your vault file can open the vault. "
                    "Print it, then delete the file, or keep it on a drive only you can reach, never in "
                    "a synced or shared folder.").format(path=str(target))
                )
            else:
                pdf_note.get_style_context().remove_class("hint")
                pdf_note.get_style_context().add_class("danger")
                pdf_note.set_text(_("Could not save the PDF. Print the sheet or write the key down instead."))
            pdf_note.show()

        save_pdf.connect("clicked", on_save_pdf)

        positions = recovery_check_positions()
        check_page = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        stack.add_named(check_page, "check")
        ordinals = _(" and ").join(_("word {number}").format(number=position + 1) for position in positions)
        ask = gtk.Label(
            label=_("To check you have the recovery key, type {ordinals} from what you wrote down.").format(ordinals=ordinals),
            xalign=0,
        )
        ask.set_line_wrap(True)
        ask.set_max_width_chars(42)
        check_page.pack_start(ask, False, False, 0)
        answers = []
        for position in positions:
            caption = gtk.Label(label=_("Word {value}").format(value=position + 1), xalign=0)
            answer = gtk.Entry()
            answer.set_activates_default(True)
            answer.set_input_hints(gtk.InputHints.NO_SPELLCHECK | gtk.InputHints.LOWERCASE)
            label_control(caption, answer)
            check_page.pack_start(caption, False, False, 0)
            check_page.pack_start(answer, False, False, 0)
            answers.append(answer)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.set_max_width_chars(42)
        problem.get_style_context().add_class("danger")
        check_page.pack_start(problem, False, False, 0)
        for answer in answers:
            answer.connect("changed", lambda *_args: problem.set_text(""))

        def show_page(name: str) -> None:
            stack.set_visible_child_name(name)
            back_button.set_visible(name == "check")
            continue_button.set_label(_("Continue") if name == "check" else _("Next"))
            if name == "check":
                answers[0].grab_focus()

        dialog.show_all()
        show_page("key")
        while True:
            response = dialog.run()
            if response == back_response:
                show_page("key")
                continue
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return False
            if stack.get_visible_child_name() == "key":
                for answer in answers:
                    answer.set_text("")
                show_page("check")
                continue
            if recovery_words_match(recovery_key, positions, [answer.get_text() for answer in answers]):
                dialog.destroy()
                return True
            problem.set_text(_("Those words do not match the recovery key. Check what you wrote, or go Back to see it."))

    def _choose_path(
        self,
        title: str,
        action,
        accept: str,
        *,
        parent=None,
        current_name: str | None = None,
        folder: str | Path | None = None,
        filter_name: str | None = None,
        patterns: tuple[str, ...] = (),
    ) -> Path | None:
        """The system's own open, save or folder window: Windows' and macOS's, or the desktop portal on Linux.

        Returns the chosen path, or None when cancelled.
        """
        gtk = self.gtk
        chooser = gtk.FileChooserNative.new(title, parent or self.window, action, accept, _("Cancel"))
        chooser.set_modal(True)
        if action == gtk.FileChooserAction.SAVE:
            chooser.set_do_overwrite_confirmation(True)
            if current_name:
                chooser.set_current_name(current_name)
        if folder is not None and Path(folder).is_dir():
            chooser.set_current_folder(str(folder))
        if patterns:
            wanted = gtk.FileFilter()
            wanted.set_name(filter_name or ", ".join(patterns))
            for pattern in patterns:
                wanted.add_pattern(pattern)
            chooser.add_filter(wanted)
        # Auto-lock waits for this window: it is not a GTK window it can close.
        self._native_choosers.append(chooser)
        self._guard_memory(False)  # The portal refuses an app with closed memory.
        try:
            if chooser.run() != gtk.ResponseType.ACCEPT:
                return None
            name = chooser.get_filename()
        finally:
            self._native_choosers.remove(chooser)
            chooser.destroy()
            self._guard_memory(self.vault_key is None)
        return Path(name) if name else None

    def _choose_recovery_pdf(self, parent) -> Path | None:
        """Ask where to save the recovery sheet as a PDF. Returns a path ending in .pdf."""
        target = self._choose_path(
            _("Save recovery sheet as PDF"),
            self.gtk.FileChooserAction.SAVE,
            _("Save"),
            parent=parent,
            current_name=_("Local Password recovery key") + ".pdf",
            filter_name=_("PDF files"),
            patterns=("*.pdf", "*.PDF"),
        )
        if target is None:
            return None
        if target.suffix.lower() != ".pdf":
            target = target.with_name(target.name + ".pdf")
        return target

    def _print_recovery_sheet(self, recovery_key: str, export_to: Path | None = None) -> bool:
        """Print the recovery sheet, or with [export_to] save it as a PDF readable only by this user.

        No copy is written to disk unless the user saves a PDF or prints to a file.
        """
        gtk = self.gtk
        sheet = recovery_sheet_text(recovery_key)
        operation = gtk.PrintOperation()
        operation.set_n_pages(1)
        operation.set_unit(gtk.Unit.POINTS)
        operation.set_job_name(_("Local Password recovery key"))

        def draw_page(_operation, context, _page_number) -> None:
            import gi

            gi.require_version("Pango", "1.0")
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import Pango, PangoCairo

            layout = context.create_pango_layout()
            layout.set_font_description(Pango.FontDescription.from_string("Monospace 12"))
            layout.set_width(int(context.get_width() * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_text(sheet, -1)
            cairo_context = context.get_cairo_context()
            cairo_context.move_to(36, 36)
            PangoCairo.show_layout(cairo_context, layout)

        operation.connect("draw-page", draw_page)
        try:
            if export_to is not None:
                if os.name != "nt":
                    # Owner-only from the start: the sheet opens the vault on its own.
                    os.close(os.open(export_to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
                    os.chmod(export_to, 0o600)
                operation.set_export_filename(str(export_to))
                result = operation.run(gtk.PrintOperationAction.EXPORT, None)
            else:
                result = operation.run(gtk.PrintOperationAction.PRINT_DIALOG, self.window)
        except Exception:
            self._sync_note(_("Could not print the recovery sheet. Write the key down instead."))
            return False
        return result == gtk.PrintOperationResult.APPLY

    def _ensure_vault_key(self, message: str | None = None) -> bool:
        if self.vault_key is not None:
            return True
        vault = vault_path()
        plain = saved_passwords_path()
        try:
            if vault.exists():
                opened: dict = {}

                def attempt(secret: str) -> None:
                    blob = read_vault_blob()
                    opened["blob"] = blob
                    opened["material"], opened["items"] = open_vault_bytes(secret, blob)

                phrase = self._prompt_passphrase(confirm=False, message=message, attempt=attempt)
                if phrase is None:
                    self.status.set_text(_("Not saved. The vault stays locked."))
                    return False
                if "material" not in opened:  # a prompt that returned without trying it
                    attempt(phrase)
                blob, material, items = opened["blob"], opened["material"], opened["items"]
                opened_fingerprint = hashlib.sha256(blob).hexdigest()
                rewritten = False
                if not material.recovery_wrap:
                    recovery = new_recovery_key()
                    if self._confirm_recovery_key(recovery):
                        material = new_vault_key(phrase, recovery, n=max(material.n, SCRYPT_N))
                        try:
                            write_vault(material, items, expect_fingerprint=opened_fingerprint)
                        except VaultChangedError:
                            self.status.set_text(
                                _("The vault was changed by another Local Password window or another app "
                                "while the recovery key was shown, so that recovery key was not added. "
                                "Nothing was saved. Unlock again to load the latest version.")
                            )
                            return False
                        rewritten = True
                    else:
                        self.status.set_text(LEGACY_READ_ONLY_MESSAGE)
                self.vault_key = material
                if not rewritten:
                    # The setter fingerprints the file as it is now; the items came from blob.
                    self._vault_fingerprint = opened_fingerprint
                self.saved = items
                self.locked = False
                return True
            phrase = self._prompt_passphrase(confirm=True)
            if phrase is None:
                self.status.set_text(_("Not saved. A passphrase is what locks it."))
                return False
            recovery = new_recovery_key()
            if not self._confirm_recovery_key(recovery):
                self.status.set_text(_("Not saved. Write down the recovery key to finish."))
                return False
            items = load_saved_passwords(plain) if plain.exists() and plain.is_file() else []
            material = new_vault_key(phrase, recovery)
            try:
                write_vault(material, items, expect_fingerprint=None)
            except VaultChangedError:
                self.status.set_text(
                    _("Another Local Password window or another app created a vault here while the "
                    "passphrase was chosen, so this one was not created. Nothing was saved. "
                    "Unlock the existing vault to continue.")
                )
                return False
            if plain.exists():
                erase_saved_file(plain)
            self.vault_key = material
            self.saved = items
            self.locked = False
            self._update_lock_button()  # The vault exists from here on, whatever is asked next.
            self._offer_biometrics(phrase)
            if self._system_logins is not None and self._system_logins.can_request_autofill():
                self.turn_on_system_autofill()
            return True
        except ValueError as exc:
            self.status.set_text(str(exc))
            return False
        except OSError:
            self.status.set_text(_("Could not lock the vault."))
            return False

    def start_browser_bridge(self) -> bool:
        """Let the browser host ask this window for logins while it runs."""
        busy = threading.Lock()
        self._browser_bridge = BridgeServer(vault_path().parent, self._browser_request_from_thread, busy)
        started = self._browser_bridge.start()
        # The Mac app's Safari and AutoFill extensions can only reach their app group folder.
        # Passkey requests from macOS (Safari and other apps) arrive only there.
        safari = running_app_safari_folder()
        self.system_bridge_problem = ""
        if safari is not None:
            self._safari_bridge = BridgeServer(safari, self._browser_request_from_thread, busy, system=True)
            if not self._safari_bridge.start():
                self.system_bridge_problem = self._safari_bridge.problem or "not started"
                self._safari_bridge = None
        elif sys.platform == "darwin" and getattr(sys, "frozen", False):
            self.system_bridge_problem = "no app group in this app"
        if hasattr(self, "show_system_bridge_problem"):
            self.show_system_bridge_problem()
        return started

    def stop_browser_bridge(self) -> None:
        for bridge in (self._browser_bridge, self._safari_bridge):
            if bridge is not None:
                bridge.stop()
        self._browser_bridge = None
        self._safari_bridge = None

    def _browser_request_from_thread(self, request) -> dict:
        from gi.repository import GLib

        if isinstance(request, SetupLink):
            GLib.idle_add(self.open_code_link, request.link)
            return {"ok": True}
        done = threading.Event()
        reply: dict = {"ok": False, "error": "request_failed"}

        def run() -> bool:
            nonlocal reply
            self._browser_requests += 1
            try:
                if isinstance(request, (PasskeyRequest, SystemPasskeyRequest)):
                    reply = self.answer_passkey_request(request)
                else:
                    reply = self.answer_browser_request(request)
                if not reply["ok"] and not self._browser_waits():
                    self.status.set_text(_("The browser stopped waiting, so nothing was saved or filled. "
                                           "Try again in the browser."))
            finally:
                self._browser_requests -= 1
                done.set()
            return False

        GLib.idle_add(run)
        done.wait()
        return reply

    def _browser_waits(self) -> bool:
        """Whether whoever sent the request that is open now still waits for the answer."""
        return all(bridge.waiting() for bridge in (self._browser_bridge, self._safari_bridge) if bridge is not None)

    def _run_while_browser_waits(self, dialog) -> int:
        """Run a browser request's window. It closes by itself when nobody waits for the answer any more."""
        from gi.repository import GLib

        def check() -> bool:
            if not self._browser_waits():
                dialog.response(self.gtk.ResponseType.CANCEL)
            return True

        timer = GLib.timeout_add(500, check)
        try:
            return dialog.run()
        finally:
            GLib.source_remove(timer)

    def answer_browser_request(self, origin: str) -> dict:
        """Ask the user to approve one login for [origin]. Runs on the GTK main loop.

        The passphrase is asked when the vault is locked or the browser session has
        run out; otherwise only the choice of login is. The form is never submitted.
        """
        from browser_native import matches

        self._note_activity()
        self.window.present()
        if not vault_path().exists():
            return {"ok": False, "error": "no_matching_login"}
        failure, _verified = self._unlock_for_browser(
            _("A browser asks for a saved login for {origin}. Enter the passphrase or the recovery key.").format(origin=origin)
        )
        if failure is not None:
            return failure
        candidates = [item for item in self.saved if matches(item, origin)]
        if not candidates:
            self.status.set_text(_("No saved login matches {origin}. Add its full HTTPS URL to the entry.").format(origin=origin))
            return {"ok": False, "error": "no_matching_login"}
        item = self._choose_browser_login(origin, candidates)
        if item is None:
            return {"ok": False, "error": "cancelled"}
        self.copy_code_after_fill(item)
        return {"ok": True, "origin": origin, "username": item.username, "password": item.password}

    def _unlock_for_browser(self, message: str, *, force: bool = False) -> tuple[dict | None, bool]:
        """Unlock for a browser request: (an error reply or None, whether the passphrase was entered now).

        The passphrase is asked when the vault is locked, the browser session has run out,
        or [force] is set (a site that requires the user to be verified for this request).
        """
        session = self._browser_session
        if self.vault_key is not None and session.active and not force:
            return None, False
        opened: dict = {}

        def attempt(phrase: str) -> None:
            blob = read_vault_blob()
            opened["blob"] = blob
            opened["material"], opened["items"] = open_vault_bytes(phrase, blob)

        failed = {"ok": False, "error": "unlock_failed"}
        try:
            phrase = self._prompt_passphrase(confirm=False, message=message, attempt=attempt)
        except OSError:
            self.status.set_text(_("The vault could not be unlocked for the browser. Check your passphrase or recovery key, then try again from the browser."))
            return failed, False
        if phrase is None:
            return {"ok": False, "error": "cancelled"}, False
        try:
            if "material" not in opened:  # a prompt that returned without trying it
                attempt(phrase)
        except (ValueError, OSError):
            self.status.set_text(_("The vault could not be unlocked for the browser. Check your passphrase or recovery key, then try again from the browser."))
            return failed, False
        finally:
            del phrase
        blob, material, items = opened["blob"], opened["material"], opened["items"]
        if self.vault_key is None:
            self.vault_key = material
            self._vault_fingerprint = hashlib.sha256(blob).hexdigest()
            self.saved = items
            self.locked = False
            self.revealed_names.clear()
            self._clear_stale_lock_status()
            self._update_lock_button()
            self._refresh_saved_rows()
            if self.section == "dashboard":
                self._refresh_dashboard()
        session.start()
        # The browser waits 2 minutes, and the passphrase may have come later.
        return (None if self._browser_waits() else {"ok": False, "error": "timed_out"}), True

    def answer_passkey_request(self, request: PasskeyRequest | SystemPasskeyRequest) -> dict:
        """Create a passkey or sign in with one for a browser page. Runs on the GTK main loop.

        The site is checked first: the page's origin (from the browser) must be allowed to
        use the rp_id it names. A request from macOS (Safari or another app) arrives already
        checked by macOS, with the hash of the client data it made. Every request waits for
        the user's approval; a new passkey is saved before the browser gets the answer.

        macOS shows the site and the account itself and the user chooses Continue there, so for
        its requests Touch ID is the approval: the unlock that just happened, or a Touch ID check
        when the vault was already open. The app's own window asks only without Touch ID, or to
        choose between several passkeys.
        """
        import passkey_requests
        from passkey_signing import PasskeyError

        self._note_activity()
        self.window.present()
        system = request if isinstance(request, SystemPasskeyRequest) else None
        creating = request.action in ("passkey-create", "system-passkey-create")
        try:
            if system is not None:
                if creating:
                    create = passkey_requests.Create(
                        rp_id=system.rp_id, rp_name=system.rp_id, user_handle=system.user_handle,
                        user_name=system.user_name, user_display_name=system.user_name, challenge=b"",
                        excluded=system.credential_ids, user_verification=system.user_verification)
                else:
                    get = passkey_requests.Get(system.rp_id, b"", system.credential_ids, system.user_verification)
                verification = system.user_verification
            else:
                rules = passkey_requests.suffix_rules()
                if creating:
                    create = passkey_requests.parse_create(request.options, request.origin, rules)
                    verification = create.user_verification
                else:
                    get = passkey_requests.parse_get(request.options, request.origin, rules)
                    verification = get.user_verification
        except (PasskeyError, OSError):
            return {"ok": False, "error": "passkey_refused"}
        if not creating and not vault_path().exists():
            return {"ok": False, "error": "no_matching_passkey"}
        if system is not None:
            message = _("Safari or another app on this Mac asks to use a passkey for {origin}. "
                        "Enter the passphrase or the recovery key.").format(origin=request.origin)
        else:
            message = _("A browser asks to use a passkey for {origin}. "
                        "Enter the passphrase or the recovery key.").format(origin=request.origin)
        failure, verified = self._unlock_for_browser(message,
                                                     force=verification == "required")
        if failure is not None:
            return failure
        if creating:
            return self._create_passkey_for_browser(request.origin, create, verified, system)
        return self._sign_in_with_passkey_for_browser(request.origin, get, verified, system)

    def _create_passkey_for_browser(self, origin: str, create, verified: bool,
                                    system: SystemPasskeyRequest | None = None) -> dict:
        import passkey_requests
        from passkey_signing import PasskeyError

        account = create.user_name or create.user_display_name or _("no account name")
        if passkey_requests.already_saved(self.saved, create):
            # The website learns this only if the user agrees; "cancelled" says nothing about the vault.
            known = _("This vault already has a passkey for that account on {site}.").format(site=create.rp_id)
            confirmed = system is not None and self._confirmed_for_system(
                verified, _("save a passkey for {site}").format(site=create.rp_id))
            if not confirmed and not self._approve_passkey(
                _("Passkey already saved"), origin, account, known, _("Tell the website"),
            ):
                return {"ok": False, "error": "cancelled"}
            self.status.set_text(known)
            return {"ok": False, "error": "passkey_exists"}
        try:
            passkey = passkey_requests.new_passkey(create)
            target = passkey_requests.save_target(self.saved, passkey)
        except PasskeyError:
            return {"ok": False, "error": "passkey_refused"}
        where = (_("It is saved with the login {name}.").format(name=target.name) if target is not None
                 else _("It is saved as a new login with no password."))
        confirmed = system is not None and self._confirmed_for_system(
            verified, _("save a passkey for {site}").format(site=create.rp_id))
        if confirmed:
            verified = True
        elif not self._approve_passkey(
            _("Create a passkey"), origin, account, where, _("Create passkey"),
        ):
            return {"ok": False, "error": "cancelled"}
        if not self._browser_waits():
            # The website would never get this passkey, so saving it would only mislead.
            return {"ok": False, "error": "timed_out"}
        try:
            items, name = passkey_requests.with_passkey(self.saved, passkey)
            if system is not None:
                answer = passkey_requests.system_registration(passkey, user_verified=verified)
            else:
                answer = passkey_requests.registration(passkey, create, origin, user_verified=verified)
            self._commit_vault(items)
        except (PasskeyError, VaultChangedError, ValueError, OSError):
            self.status.set_text(_("The passkey could not be saved, so the website was told it failed."))
            return {"ok": False, "error": "request_failed"}
        self.saved = items
        self._refresh_saved_rows()
        self.status.set_text(_("Saved a passkey for {site} in {name}.").format(site=create.rp_id, name=name))
        if system is not None:
            return {"ok": True, **answer}
        return {"ok": True, "origin": origin, "credential": answer}

    def _sign_in_with_passkey_for_browser(self, origin: str, get, verified: bool,
                                          system: SystemPasskeyRequest | None = None) -> dict:
        import passkey_requests
        from passkey_signing import PasskeyError

        found = passkey_requests.matches(self.saved, get)
        if not found:
            self.status.set_text(_("No saved passkey matches {site}.").format(site=get.rp_id))
            return {"ok": False, "error": "no_matching_passkey"}
        labels = [match.item_name + (" — " + match.passkey.get("user_name", "") if match.passkey.get("user_name") else "")
                  for match in found]
        if len(found) == 1 and system is not None and self._confirmed_for_system(
            verified, _("sign in to {site} with a passkey").format(site=get.rp_id)
        ):
            index: int | None = 0
            verified = True
        else:
            index = self._approve_passkey(
                _("Sign in with a passkey"), origin, "", _("Sign in to the site shown above with this passkey?"),
                _("Sign in"), choices=labels,
            )
        if index is None:
            return {"ok": False, "error": "cancelled"}
        match = found[int(index)]
        try:
            if system is not None:
                answer = passkey_requests.system_sign_in(match.passkey, system.client_data_hash, user_verified=verified)
            else:
                answer = passkey_requests.sign_in(match.passkey, get, origin, user_verified=verified)
        except PasskeyError:
            return {"ok": False, "error": "passkey_refused"}
        try:
            items = passkey_requests.with_last_used(self.saved, match.item_name, match.passkey["credential_id"])
            self._commit_vault(items)
            self.saved = items
        except (VaultChangedError, ValueError, OSError):
            pass  # The sign-in still works; only the "last used" date is not saved.
        if system is not None:
            return {"ok": True, **answer}
        return {"ok": True, "origin": origin, "credential": answer}

    def _confirmed_for_system(self, unlocked_now: bool, reason: str) -> bool:
        """Whether a request from macOS is approved without the app's own window.

        macOS has shown the site and the account, and the user chose Continue. Approved when the
        vault was unlocked for this request a moment ago, or when Touch ID confirms now. False
        sends the request to the app's window: Touch ID off, cancelled, or no longer matching.
        """
        if unlocked_now:
            return True
        bio = desktop_biometrics.store()
        if bio is None or not bio.has_item():
            return False
        return self._run_blocking(lambda: "yes" if bio.read(reason) is not None else None) == "yes"

    def _approve_passkey(self, title: str, origin: str, account: str, note: str, action: str, *,
                         choices: list[str] | None = None):
        """Ask the user to approve one passkey request. With [choices], the index chosen or None.

        Without [choices], True when approved and False otherwise.
        """
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        approve = dialog.add_button(action, gtk.ResponseType.OK)
        approve.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        content.set_spacing(8)
        heading = gtk.Label(label=title, xalign=0)
        heading.get_style_context().add_class("section-title")
        content.pack_start(heading, False, False, 0)
        site = gtk.Label(label=origin, xalign=0)
        site.set_line_wrap(True)
        site.set_max_width_chars(48)
        set_accessible_name(site, _("Site: {origin}").format(origin=origin))
        content.pack_start(site, False, False, 0)
        if account:
            who = gtk.Label(label=_("Account: {account}").format(account=account), xalign=0)
            who.set_line_wrap(True)
            who.set_max_width_chars(48)
            content.pack_start(who, False, False, 0)
        selector = None
        if choices:
            selector = gtk.ComboBoxText()
            for label in choices:
                selector.append_text(label)
            selector.set_active(0)
            set_accessible_name(selector, _("Saved passkey"))
            content.pack_start(selector, False, False, 0)
        explanation = gtk.Label(label=note, xalign=0)
        explanation.set_line_wrap(True)
        explanation.set_max_width_chars(48)
        content.pack_start(explanation, False, False, 0)
        dialog.show_all()
        (selector or approve).grab_focus()
        response = self._run_while_browser_waits(dialog)
        index = selector.get_active() if selector is not None else 0
        dialog.destroy()
        if selector is None:
            return response == gtk.ResponseType.OK
        if response != gtk.ResponseType.OK or not 0 <= index < len(choices or []):
            return None
        return index

    def _choose_browser_login(self, origin: str, candidates: list[SavedPassword]) -> SavedPassword | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Local Password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        fill = dialog.add_button(_("Fill selected login"), gtk.ResponseType.OK)
        fill.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        for side in ("top", "bottom", "start", "end"):
            getattr(content, f"set_margin_{side}")(16)
        content.set_spacing(8)
        heading = gtk.Label(label=_("Choose a saved login"), xalign=0)
        heading.get_style_context().add_class("section-title")
        content.pack_start(heading, False, False, 0)
        site = gtk.Label(label=origin, xalign=0)
        site.set_line_wrap(True)
        site.set_max_width_chars(48)
        content.pack_start(site, False, False, 0)
        selector = gtk.ComboBoxText()
        for item in candidates:
            selector.append_text(item.name + (" — " + item.username if item.username else ""))
        selector.set_active(0)
        set_accessible_name(selector, _("Saved account"))
        content.pack_start(selector, False, False, 0)
        note = gtk.Label(
            label=_("Fill this login into the site shown above? The form will not be submitted."),
            xalign=0,
        )
        note.set_line_wrap(True)
        note.set_max_width_chars(48)
        content.pack_start(note, False, False, 0)
        minutes = max(1, self._browser_session.seconds_left // 60)
        session = gtk.Label(
            label=ngettext(
                "Browser fills ask only for this approval for the next {minutes} minute, or until the vault locks.",
                "Browser fills ask only for this approval for the next {minutes} minutes, or until the vault locks.",
                minutes,
            ).format(minutes=minutes),
            xalign=0,
        )
        session.set_line_wrap(True)
        session.set_max_width_chars(48)
        session.get_style_context().add_class("hint")
        content.pack_start(session, False, False, 0)
        dialog.show_all()
        selector.grab_focus()
        response = self._run_while_browser_waits(dialog)
        index = selector.get_active()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not 0 <= index < len(candidates):
            return None
        return candidates[index]

    def _clear_stale_lock_status(self) -> None:
        """Drop Generate status text that still says locked after a successful unlock."""
        if self.status.get_text() in (
            _("The vault is locked."),
            _("The vault locked after sitting idle."),
            _("The vault file is damaged."),
        ):
            self.status.set_text(_("Generate a password. Name it, then save it."))

    def on_lock_toggle(self, _button) -> None:
        if self.vault_key is not None:
            self._lock_saved()
            return
        if not self._ensure_vault_key():
            self._update_lock_button()
            return
        self.revealed_names.clear()
        self._clear_stale_lock_status()
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()
        else:
            self.show_section("saved")

    def _lock_saved(self) -> None:
        self.flush_last_used()
        self._last_used_pending = False
        if self._last_used_source:
            from gi.repository import GLib

            GLib.source_remove(self._last_used_source)
            self._last_used_source = 0
        self.clear_pending_clipboard()
        self._peer_cache = folder_sync.PeerCache()
        self._close_import_report()
        self.vault_key = None
        self.saved = []
        self.removed_entry = None
        self.undo_remove_button.hide()
        self.revealed_names.clear()
        self.breach_counts.clear()
        self._breach_check_running = False
        if hasattr(self, "check_breaches_button"):
            self.check_breaches_button.set_sensitive(True)
        self.locked = vault_path().exists() or saved_passwords_path().exists()
        self._refresh_saved_rows()
        if self.showing_saved:
            self.current = ""
            self.buffer.set_text("")
            self.copy_button.set_sensitive(False)
            self.strength.set_text("")
            self.bits.set_text("")
            self.meter.set_fraction(0)
            set_accessible_name(self.meter, _("Strength meter"), "")
            self.showing_saved = False
            self.save_ready = False
            self.save_button.set_sensitive(False)
        self.status.set_text(_("The vault is locked."))
        self._update_lock_button()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def on_copy_text(self, text: str) -> None:
        if not text:
            return
        self._note_activity()
        copied = False
        # On Windows, GTK Clipboard.set_text often looks successful but does not
        # put text on the system clipboard other apps paste from. Prefer Win32.
        if sys.platform == "win32":
            copied = generator.copy_with_windows(text)
        if not copied and copy_with_xclip(text):
            copied = True
            # xclip returns before the text is on the clipboard. Locking just then has to wait for it.
            self._clipboard_arrives_by = time.monotonic() + 1
        if not copied:
            try:
                clipboard = self.gtk.Clipboard.get(self.gdk.SELECTION_CLIPBOARD)
                clipboard.set_text(text, -1)
                clipboard.store()
                copied = True
            except Exception:
                copied = False
        if not copied and sys.platform != "win32":
            copied = generator.copy_with_windows(text)
        if copied:
            self._schedule_clipboard_clear(text)
            seconds = self.preferences.clipboard_clear_seconds
            if seconds:
                message = ngettext(
                    "Copied. Clipboard clears in {seconds} second.", "Copied. Clipboard clears in {seconds} seconds.", seconds
                ).format(seconds=seconds)
            else:
                message = _("Copied.")
        else:
            message = _("Copy failed.")
        self.status.set_text(message)
        if self.section == "saved" and self.vault_key is not None:
            self.manager_message.set_text(message)
            self.manager_message.show()
        if self.section == "settings":
            self._sync_note(message)

    def _arm_last_used_flush(self) -> None:
        from gi.repository import GLib

        if not self._last_used_source:
            self._last_used_source = GLib.timeout_add_seconds(LAST_USED_FLUSH_SECONDS, self._last_used_timer)

    def _last_used_timer(self) -> bool:
        self._last_used_source = 0
        if self._open_modal_windows():
            # A dialog's caller writes with the list it read before; try again later.
            self._arm_last_used_flush()
            return False
        self.flush_last_used()
        return False

    def flush_last_used(self) -> None:
        """Save "last used" stamps kept in memory. Any vault write saves them too."""
        if not self._last_used_pending or self.vault_key is None:
            return
        self._last_used_pending = False
        try:
            self._commit_vault(self.saved)
        except VaultChangedError:
            pass  # The file changed elsewhere and was reloaded; these stamps are dropped.
        except (OSError, ValueError):
            self._last_used_pending = True


if __name__ == "__main__":
    # Code that imports password_app by name must get this running copy, not a
    # second one loaded from the same file.
    sys.modules.setdefault("password_app", sys.modules[__name__])
    main()
