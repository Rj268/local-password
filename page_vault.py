"""The Vault page: the saved list, search, each row's actions, and the editors."""

from __future__ import annotations

import threading
from dataclasses import replace

from breach_check import BreachResults, breach_warning_for, check_breaches, fetch_hibp_range, password_sha1_hex
from generation import strong_replacement_password
from i18n import _, ngettext
from passkeys import has_passkeys, is_passkey_only, passkeys_of, without_passkey
from page_codes import LIST_WIDTH, seconds_text
from recovery_words import KIND_KEY, RECOVERY_WORDS, clean_words, is_recovery_words, numbered, password_entries, word_list
from sign_in import has_code, is_code_only, needs_no_password
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp, grouped_code, totp_code
from ui_common import PASSPHRASE_LOSS_WARNING, label_control, set_accessible_name
from vault_entries import (
    SAVED_SORT_CHANGED,
    SAVED_SORT_MODES,
    SAVED_SORT_NAME,
    SAVED_SORT_RECENT,
    browseable_url,
    category_choices,
    display_date,
    duplicate_entry,
    edit_entry,
    entry_matches,
    login_copy_text,
    open_entry_url,
    optional_copy_fields,
    passkey_dates,
    passkey_title,
    remove_entry,
    replace_entry_password,
    restore_entry_password,
    restore_removed_entry,
    sorted_saved_entries,
    vault_summary_text,
    toggle_entry_archived,
    toggle_entry_favorite,
    touch_last_used,
)
from vault_health import (
    HealthIndex,
    password_health_summary,
    reuse_warning_for,
    stale_warning_for,
    strength_warning_for,
)
from vault_model import (
    MAX_PASSWORD_HISTORY,
    SavedPassword,
    _password_line,
    active_saved_entries,
    clean_category,
    clean_name,
    clean_notes,
    clean_url,
    clean_username,
    name_key,
    utc_now,
)
from vault_store import entry_totp_text, saved_passwords_path, upsert_entry, vault_path

SAVED_PAGE_SIZE = 100
SEARCH_DEBOUNCE_MS = 150


class VaultPage:
    """The Vault page: the saved list, search, each row's actions, and the editors.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _on_search_changed(self, *_args) -> None:
        from gi.repository import GLib

        self._cancel_pending_search()
        self._search_source = GLib.timeout_add(SEARCH_DEBOUNCE_MS, self._run_pending_search)

    def _run_pending_search(self) -> bool:
        self._search_source = 0
        self._refresh_saved_rows()
        return False

    def _cancel_pending_search(self) -> None:
        if self._search_source:
            from gi.repository import GLib

            GLib.source_remove(self._search_source)
            self._search_source = 0

    def on_clear_search(self, *_args) -> None:
        self.find_entry.set_text("")
        self._refresh_saved_rows()

    def _show_clear_search(self) -> None:
        self.clear_search_button.set_no_show_all(False)
        self.clear_search_button.show()

    def _hide_clear_search(self) -> None:
        self.clear_search_button.hide()
        self.clear_search_button.set_no_show_all(True)

    def _build_manager(self, page) -> None:
        gtk = self.gtk
        heading_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        self.saved_heading = gtk.Label(label=_("Vault"), xalign=0)
        self.saved_heading.get_style_context().add_class("section-title")
        self.saved_heading.set_line_wrap(True)
        self.saved_heading.set_hexpand(True)
        self.saved_heading.set_tooltip_text(
            _("Passwords stay masked until you show them. Flags mark weak, reused, stale, or breached ones.")
        )
        heading_row.pack_start(self.saved_heading, True, True, 0)
        page.pack_start(heading_row, False, False, 0)

        saved_actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        saved_actions.set_valign(gtk.Align.CENTER)
        self.add_password_button = gtk.Button(label=_("Add password"))
        self.add_password_button.get_style_context().add_class("secondary")
        self.add_password_button.connect("clicked", self.on_add_password)
        self.saved_generate_button = gtk.Button(label=_("Generate password"))
        self.saved_generate_button.get_style_context().add_class("primary")
        self.saved_generate_button.connect("clicked", lambda *_: self.show_section("generate"))
        self.add_words_button = gtk.Button(label=_("Add recovery words"))
        self.add_words_button.get_style_context().add_class("secondary")
        self.add_words_button.set_tooltip_text(
            _("Save a wallet seed phrase or another app's recovery words. They are never filled into websites or sent anywhere.")
        )
        self.add_words_button.connect("clicked", self.on_add_recovery_words)
        self.check_breaches_button = gtk.Button(label=_("Check breaches"))
        self.check_breaches_button.get_style_context().add_class("secondary")
        self.check_breaches_button.connect("clicked", self.on_check_breaches)
        saved_actions.pack_start(self.saved_generate_button, False, False, 0)
        saved_actions.pack_start(self.add_password_button, False, False, 0)
        # Less frequent actions sit under More, so the list keeps the attention.
        more_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        for setter in (more_box.set_margin_top, more_box.set_margin_bottom, more_box.set_margin_start, more_box.set_margin_end):
            setter(8)
        self.more_add_code_button = self._add_code_button()
        more_box.pack_start(self.more_add_code_button, False, False, 0)
        more_box.pack_start(self.add_words_button, False, False, 0)
        more_box.pack_start(self.check_breaches_button, False, False, 0)
        more_box.show_all()
        more_popover = gtk.Popover()
        more_popover.add(more_box)
        self.saved_more_button = gtk.MenuButton(label=_("More"))
        self.saved_more_button.get_style_context().add_class("secondary")
        self.saved_more_button.set_popover(more_popover)
        for button in (self.more_add_code_button, self.add_words_button, self.check_breaches_button):
            button.connect("clicked", lambda *_args: more_popover.popdown())
        saved_actions.pack_start(self.saved_more_button, False, False, 0)
        heading_row.pack_end(saved_actions, False, False, 0)
        self.saved_actions_row = saved_actions

        self.vault_health = gtk.Label(xalign=0)
        self.vault_health.set_line_wrap(True)
        self.vault_health.get_style_context().add_class("health-summary")
        self.vault_health.set_no_show_all(True)
        page.pack_start(self.vault_health, False, False, 0)
        self.expanded_entries = set()
        self.find_entry = gtk.Entry()
        self.find_entry.set_placeholder_text(_("Search name, username, URL, notes, category"))
        self.find_entry.connect("changed", self._on_search_changed)
        set_accessible_name(self.find_entry, _("Search logins"))
        # Codes sits beside the search, so the filters below keep to one line.
        find_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        find_row.pack_start(self.find_entry, True, True, 0)
        find_row.pack_start(self._build_codes_chip(), False, False, 0)
        page.pack_start(find_row, False, False, 0)
        self.find_row = find_row

        # Filters wrap onto a second line in a narrow window.
        filter_row = gtk.FlowBox()
        filter_row.set_selection_mode(gtk.SelectionMode.NONE)
        filter_row.set_column_spacing(8)
        filter_row.set_row_spacing(8)
        filter_row.set_homogeneous(False)
        filter_row.set_max_children_per_line(4)
        self.needs_attention_only = self._chip(_("Needs attention"), False)
        self.needs_attention_only.connect("toggled", lambda *_args: self._refresh_saved_rows())
        filter_row.add(self.needs_attention_only)
        self.saved_view_combo = gtk.ComboBoxText()
        self.saved_view_combo.append("all", _("Show: All"))
        self.saved_view_combo.append("favorites", _("Show: Favorites"))
        self.saved_view_combo.append("archived", _("Show: Archived"))
        self.saved_view_combo.set_active_id("all")
        set_accessible_name(self.saved_view_combo, _("Show"))
        self.saved_view_combo.connect("changed", lambda *_args: self._refresh_saved_rows())
        filter_row.add(self.saved_view_combo)
        self.category_combo = gtk.ComboBoxText()
        self.category_combo.append("all", _("All categories"))
        self.category_combo.set_active_id("all")
        set_accessible_name(self.category_combo, _("Category"))
        self._suppress_category_change = False
        self.category_combo.connect("changed", self._on_category_filter_changed)
        filter_row.add(self.category_combo)
        self.sort_combo = gtk.ComboBoxText()
        self.sort_combo.append(SAVED_SORT_NAME, _("Sort: Name"))
        self.sort_combo.append(SAVED_SORT_RECENT, _("Sort: Recent"))
        self.sort_combo.append(SAVED_SORT_CHANGED, _("Sort: Changed"))
        self.sort_combo.set_active_id(SAVED_SORT_NAME)
        set_accessible_name(self.sort_combo, _("Sort"))
        self.saved_sort_mode = SAVED_SORT_NAME
        self._suppress_sort_change = False
        self.sort_combo.connect("changed", self._on_sort_combo_changed)
        filter_row.add(self.sort_combo)
        page.pack_start(filter_row, False, False, 0)
        self.filter_row = filter_row
        # One filter strip now; keep sort_row for lock/refresh show-hide paths.
        self.sort_row = filter_row

        message_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.manager_message = gtk.Label(label="", xalign=0)
        self.manager_message.set_line_wrap(True)
        self.manager_message.set_hexpand(True)
        self.manager_message.get_style_context().add_class("hint")
        message_row.pack_start(self.manager_message, True, True, 0)
        self.clear_search_button = gtk.Button(label=_("Clear search"))
        self.clear_search_button.get_style_context().add_class("secondary")
        self.clear_search_button.set_no_show_all(True)
        self.clear_search_button.hide()
        self.clear_search_button.connect("clicked", self.on_clear_search)
        message_row.pack_start(self.clear_search_button, False, False, 0)
        # In the message row for an empty Codes view; otherwise the button is under the list.
        self.first_code_button = self._add_code_button()
        self.first_code_button.set_no_show_all(True)
        message_row.pack_start(self.first_code_button, False, False, 0)
        self.undo_remove_button = gtk.Button(label=_("Undo"))
        self.undo_remove_button.get_style_context().add_class("secondary")
        self.undo_remove_button.set_no_show_all(True)
        self.undo_remove_button.hide()
        self.undo_remove_button.connect("clicked", self.on_undo_remove)
        message_row.pack_start(self.undo_remove_button, False, False, 0)
        page.pack_start(message_row, False, False, 0)

        self.import_panel = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.import_panel.set_no_show_all(True)
        import_button = gtk.Button(label=_("Import passwords"))
        import_button.get_style_context().add_class("primary")
        import_button.set_halign(gtk.Align.START)
        import_button.connect("clicked", self.on_import_csv)
        self.import_panel.pack_start(import_button, False, False, 0)
        self.import_panel.pack_start(self._csv_export_help(expanded=True), False, False, 0)
        for child in self.import_panel.get_children():
            child.show_all()
        # The page itself no longer scrolls (the list and details do), so the import steps get their own scroll.
        import_scroll = gtk.ScrolledWindow()
        import_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        import_scroll.set_propagate_natural_height(True)
        import_scroll.add(self.import_panel)
        import_scroll.set_no_show_all(True)
        self.import_panel.connect("show", lambda *_args: import_scroll.show())
        self.import_panel.connect("hide", lambda *_args: import_scroll.hide())
        page.pack_start(import_scroll, False, True, 0)

        # The list on the left, the chosen login on the right. Each side scrolls on its own.
        self.saved_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
        self.saved_scroll = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=16)
        self.saved_scroll.set_vexpand(True)
        list_scroll = gtk.ScrolledWindow()
        list_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        list_scroll.set_size_request(LIST_WIDTH, -1)
        list_scroll.get_style_context().add_class("login-list")
        list_scroll.add(self.saved_box)
        self.list_scroll = list_scroll
        self.saved_scroll.pack_start(list_scroll, False, False, 0)
        self.saved_detail = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        detail_scroll = gtk.ScrolledWindow()
        # EXTERNAL: the details never set the window's minimum width; their buttons rewrap instead.
        detail_scroll.set_policy(gtk.PolicyType.EXTERNAL, gtk.PolicyType.AUTOMATIC)
        detail_scroll.connect("size-allocate", self._on_detail_allocated)
        detail_scroll.set_hexpand(True)
        detail_scroll.add(self.saved_detail)
        self.saved_scroll.pack_start(detail_scroll, True, True, 0)
        self._saved_row_buttons: dict = {}
        page.pack_start(self.saved_scroll, True, True, 0)

        self.lock_button = gtk.Button(label=_("Unlock"))
        self.lock_button.get_style_context().add_class("primary")
        self.lock_button.set_no_show_all(True)
        self.lock_button.hide()
        self.lock_button.connect("clicked", self.on_lock_toggle)
        page.pack_start(self.lock_button, False, False, 0)

        self.saved: list[SavedPassword] = []
        self.removed_entry: SavedPassword | None = None
        self.showing_saved = False
        self.save_ready = False
        self.locked = False
        self.vault_key = None
        self.section = "saved"
        self._prepare_saved()
        self.show_section("saved")

    def _prepare_saved(self) -> None:
        """Leave saved passwords hidden until the passphrase unlocks them."""
        self.vault_key = None
        self.saved = []
        self.showing_saved = False
        self.locked = False
        vault = vault_path()
        plain = saved_passwords_path()
        try:
            if vault.is_symlink() or (plain.is_symlink() and not vault.exists()):
                raise ValueError(_("The vault file is a symbolic link."))
            if vault.exists() or (plain.exists() and plain.is_file()):
                self.locked = True
                self.status.set_text(_("The vault is locked."))
        except ValueError as exc:
            self.locked = True
            self.status.set_text(str(exc))
        self._refresh_saved_rows()
        self._update_lock_button()

    def _on_category_filter_changed(self, *_args) -> None:
        if self._suppress_category_change:
            return
        self._refresh_saved_rows()

    def _on_sort_combo_changed(self, *_args) -> None:
        if self._suppress_sort_change:
            return
        active = self.sort_combo.get_active_id()
        if active is None or active not in SAVED_SORT_MODES:
            return
        self.saved_sort_mode = active
        self._refresh_saved_rows()

    def _refresh_category_filter(self) -> None:
        current = self.category_combo.get_active_id() or "all"
        categories = sorted(
            {item.category for item in self.saved if item.category},
            key=str.casefold,
        )
        self._suppress_category_change = True
        try:
            self.category_combo.remove_all()
            self.category_combo.append("all", _("All categories"))
            for category in categories:
                self.category_combo.append(category, category)
            if current != "all" and current in categories:
                self.category_combo.set_active_id(current)
            else:
                self.category_combo.set_active_id("all")
        finally:
            self._suppress_category_change = False

    def _refresh_saved_rows(self) -> None:
        self._sync_system_logins()
        self._cancel_pending_search()
        for child in list(self.saved_box.get_children()):
            self.saved_box.remove(child)
        self._saved_row_buttons = {}
        self._show_saved_detail(None)
        self._saved_more = []
        query = self.find_entry.get_text()
        self.vault_health.hide()
        self.import_panel.hide()
        self.first_code_button.hide()
        codes_only = self.codes_only.get_active()
        if self.locked and self.vault_key is None:
            self.expanded_entries.clear()
            self._saved_view_key = None
            self._saved_row_limit = SAVED_PAGE_SIZE
            self.find_row.hide()
            self.filter_row.hide()
            self.sort_row.hide()
            self.saved_actions_row.hide()
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Vault"))
            self.saved_heading.show()
            self.manager_message.set_text(
                _("The vault is locked. The passphrase or the recovery key opens it. ")
                + PASSPHRASE_LOSS_WARNING
            )
            self.manager_message.show()
            return
        self.find_row.show()
        self.filter_row.show()
        self.sort_row.show()
        self.saved_actions_row.show()
        if not self.saved:
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Vault"))
            self.saved_heading.show()
            self.manager_message.set_text(
                _("Nothing saved yet. Generate a password, Add password for an account you already use, "
                "or import the CSV export from another password manager.")
            )
            self.manager_message.show()
            self.import_panel.show()
            return
        self._refresh_category_filter()
        category = self.category_combo.get_active_id() or "all"
        view = self.saved_view_combo.get_active_id() or "all"
        favorites_only = view == "favorites"
        archived_only = view == "archived"
        attention_only = self.needs_attention_only.get_active()
        view_key = (query, category, view, attention_only, codes_only, self.saved_sort_mode)
        if view_key != self._saved_view_key:
            self._saved_view_key = view_key
            self._saved_row_limit = SAVED_PAGE_SIZE
        pool = [item for item in self.saved if item.archived] if archived_only else active_saved_entries(self.saved)
        pool_health = HealthIndex(pool, breach_counts=self.breach_counts)
        matches = [
            item
            for item in pool
            if entry_matches(item, query)
            and (not codes_only or (has_code(item.extras) and not is_recovery_words(item)))
            and (not favorites_only or item.favorite)
            and (not attention_only or pool_health.needs_attention(item))
            and (category == "all" or item.category == category)
        ]
        matches = sorted_saved_entries(matches, self.saved_sort_mode)
        active = active_saved_entries(self.saved)
        archived_count = len(self.saved) - len(active)
        weak_count, reuse_count, stale_count, breached_count, _attention = password_health_summary(
            self.saved, breach_counts=self.breach_counts
        )
        count = archived_count if archived_only else len(active)
        self.vault_health.set_text(
            vault_summary_text(
                count,
                archived_only=archived_only,
                archived=archived_count,
                weak=weak_count,
                reuse=reuse_count,
                stale=stale_count,
                breached=breached_count,
            )
        )
        self.vault_health.set_tooltip_text(
            _(
                "Local estimates, not a breach check. Reuse means identical passwords. Older means "
                "unchanged for 180 days; age alone does not mean unsafe."
            )
        )
        self.vault_health.show()
        heading = _("Archived") if archived_only else _("Vault")
        self.saved_heading.set_text(heading)
        self.saved_heading.show()
        if not matches:
            self.saved_scroll.hide()
            if codes_only and not any(has_code(item.extras) for item in pool):
                self.manager_message.set_text(
                    _("No codes yet. When a website offers two-factor sign-in with an authenticator app, "
                    "add its QR code here and Local Password shows the codes.")
                )
                self.first_code_button.show()
            elif codes_only:
                self.manager_message.set_text(_("No code matches that search."))
            elif archived_only:
                self.manager_message.set_text(_("No archived password matches that search."))
            elif attention_only:
                self.manager_message.set_text(_("No login needs attention for that filter."))
            else:
                self.manager_message.set_text(_("No login matches that search."))
            self.manager_message.show()
            if query.strip():
                self._show_clear_search()
            else:
                self._hide_clear_search()
            return
        self.manager_message.set_text("")
        self.manager_message.hide()
        self._hide_clear_search()
        self.saved_scroll.show()
        shown = matches[: self._saved_row_limit]
        self._saved_more = matches[self._saved_row_limit :]
        chosen = next((item for item in shown if item.name in self.expanded_entries), shown[0])
        self.expanded_entries.clear()
        self.expanded_entries.add(chosen.name)
        for item in shown:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self._pack_add_code_button()
        self.saved_box.show_all()
        self._show_saved_detail(chosen)

    def _pack_show_more_button(self) -> None:
        if not self._saved_more:
            return
        gtk = self.gtk
        count = min(SAVED_PAGE_SIZE, len(self._saved_more))
        button = gtk.Button(label=_("Show {count} more ({saved_more} not shown)").format(count=count, saved_more=len(self._saved_more)))
        button.get_style_context().add_class("secondary")
        button.set_halign(gtk.Align.CENTER)
        button.connect("clicked", self.on_show_more_saved)
        self.saved_box.pack_start(button, False, False, 0)

    def _pack_add_code_button(self) -> None:
        if self.codes_only.get_active() and not self._saved_more:
            button = self._add_code_button()
            button.set_halign(self.gtk.Align.START)
            button.set_margin_top(6)
            self.saved_box.pack_start(button, False, False, 0)

    def on_show_more_saved(self, button) -> None:
        self.saved_box.remove(button)
        page, self._saved_more = self._saved_more[:SAVED_PAGE_SIZE], self._saved_more[SAVED_PAGE_SIZE:]
        self._saved_row_limit += len(page)
        for item in page:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self._pack_add_code_button()
        self.saved_box.show_all()

    def _menu_action(self, menu, label: str, callback) -> None:
        item = self.gtk.MenuItem(label=label)
        item.connect("activate", callback)
        menu.append(item)

    def _saved_row_more_menu(self, item: SavedPassword, *, with_replace: bool = False):
        gtk = self.gtk
        menu = gtk.Menu()
        words = is_recovery_words(item)
        no_password = not words and (is_passkey_only(item) or is_code_only(item))
        if with_replace and not words and not no_password:
            # Replace sits in the row only when the login needs a new password.
            self._menu_action(
                menu,
                _("Replace password"),
                lambda *_args, entry=item: self.on_replace_password(entry),
            )
        login_text = "" if words or no_password else login_copy_text(item)
        if login_text:
            self._menu_action(
                menu,
                _("Copy login"),
                lambda *_args, entry=item, text=login_text: self.on_copy_saved_secret(
                    entry, text
                ),
            )
        if (login_text or no_password) and item.username.strip():
            self._menu_action(
                menu,
                _("Copy username"),
                lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.username),
            )
        for label, value in ([] if words else optional_copy_fields(item)):
            self._menu_action(
                menu,
                label,
                lambda *_args, entry=item, text=value: self.on_copy_saved_secret(entry, text),
            )
            if label == "Copy URL" and browseable_url(item.url):
                self._menu_action(
                    menu,
                    _("Open URL"),
                    lambda *_args, entry=item: self.on_open_url(entry),
                )
        if not words and not no_password:
            self._menu_action(
                menu,
                _("Check breach"),
                lambda *_args, entry=item: self.on_check_breach_one(entry),
            )
        if item.history:
            self._menu_action(
                menu,
                _("Previous ({history})").format(history=len(item.history)),
                lambda *_args, entry=item: self.on_previous_passwords(entry),
            )
        self._menu_action(
            menu,
            _("Unfavorite") if item.favorite else _("Favorite"),
            lambda *_args, entry=item: self.on_toggle_favorite(entry),
        )
        self._menu_action(
            menu,
            _("Unarchive") if item.archived else _("Archive"),
            lambda *_args, entry=item: self.on_toggle_archived(entry),
        )
        if words or not is_passkey_only(item):
            self._menu_action(
                menu,
                _("Duplicate"),
                lambda *_args, entry=item: self.on_duplicate_entry(entry),
            )
        self._menu_action(
            menu,
            _("Edit"),
            lambda *_args, entry=item: self.on_edit_entry(entry),
        )
        self._menu_action(
            menu,
            _("Remove"),
            lambda *_args, label=item.name: self.on_remove(label),
        )
        menu.show_all()
        return menu

    def _saved_row(self, item: SavedPassword):
        """One login in the list: a letter badge, the name and username. Choosing it shows its details."""
        gtk = self.gtk
        row = gtk.Button()
        row.set_relief(gtk.ReliefStyle.NONE)
        row.get_style_context().add_class("login-row")
        if item.name in self.expanded_entries:
            row.get_style_context().add_class("selected")
        line = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=10)
        initial = next((char for char in item.name if char.isalnum()), "•").upper()
        badge = gtk.Label(label=initial)
        badge.get_style_context().add_class("badge")
        badge.set_valign(gtk.Align.CENTER)
        line.pack_start(badge, False, False, 0)
        text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        text.set_valign(gtk.Align.CENTER)
        name = gtk.Label(label=item.name, xalign=0)
        name.set_ellipsize(3)  # Pango.EllipsizeMode.END
        name.get_style_context().add_class("saved-name")
        text.pack_start(name, False, False, 0)
        if is_recovery_words(item):
            sub = _("Recovery words")
        else:
            sub = item.username or item.category
        if sub:
            detail = gtk.Label(label=sub, xalign=0)
            detail.set_ellipsize(3)
            detail.get_style_context().add_class("caption")
            text.pack_start(detail, False, False, 0)
        line.pack_start(text, True, True, 0)
        codes_only = self.codes_only.get_active()
        if codes_only:
            line.pack_end(self._code_cell(item), False, False, 0)
        elif item.favorite:
            star = gtk.Label(label="★")
            star.get_style_context().add_class("row-star")
            set_accessible_name(star, _("Favorite"))
            line.pack_end(star, False, False, 0)
        row.add(line)
        if codes_only:
            set_accessible_name(row, _("Copy one-time code for {name}").format(name=item.name))
        else:
            set_accessible_name(row, _("View details for {name}").format(name=item.name))

        def chosen(*_args) -> None:
            self._choose_saved(item)
            if codes_only:
                self._copy_code_from_row(item)

        row.connect("clicked", chosen)
        self._saved_row_buttons[item.name] = row
        return row

    def _choose_saved(self, item: SavedPassword) -> None:
        """Show this login on the right; a password shown for another login is hidden again."""
        for name in list(self.expanded_entries):
            if name != item.name:
                self.revealed_names.discard(name)
        self.expanded_entries.clear()
        self.expanded_entries.add(item.name)
        for name, button in self._saved_row_buttons.items():
            style = button.get_style_context()
            if name == item.name:
                style.add_class("selected")
            else:
                style.remove_class("selected")
        self._show_saved_detail(item)

    def _show_saved_detail(self, item: SavedPassword | None) -> None:
        for child in list(self.saved_detail.get_children()):
            self.saved_detail.remove(child)
        if item is None:
            return
        body = self._saved_detail_row(item)
        self.saved_detail.pack_start(body, False, False, 0)
        body.show_all()

    def _saved_detail_row(self, item: SavedPassword):
        gtk = self.gtk
        shell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        shell.get_style_context().add_class("detail-pane")
        row = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=16)
        for setter in (
            row.set_margin_top,
            row.set_margin_bottom,
            row.set_margin_start,
            row.set_margin_end,
        ):
            setter(20)
        text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        words = is_recovery_words(item)
        title = item.name
        if item.archived:
            title = _("{title} (archived)").format(title=title)
        title_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        name = gtk.Label(label=title, xalign=0)
        name.set_line_wrap(True)
        name.set_hexpand(True)
        name.get_style_context().add_class("detail-title")
        title_row.pack_start(name, True, True, 0)
        favorite = gtk.Button(label="★" if item.favorite else "☆")
        favorite.get_style_context().add_class("secondary")
        favorite.set_valign(gtk.Align.START)
        favorite.set_tooltip_text(_("Remove favorite") if item.favorite else _("Add favorite"))
        set_accessible_name(
            favorite,
            _("Remove {name} from favorites").format(name=item.name) if item.favorite else _("Add {name} to favorites").format(name=item.name),
        )
        favorite.connect("clicked", lambda *_args, entry=item: self.on_toggle_favorite(entry))
        title_row.pack_end(favorite, False, False, 0)
        if item.favorite:
            set_accessible_name(name, _("Favorite: {value}").format(value=title))
        text.pack_start(title_row, False, False, 0)
        # The facts as one labelled list, so each one is easy to find and copy.
        fields = gtk.Grid()
        fields.set_column_spacing(16)
        fields.set_row_spacing(8)
        fields.set_margin_top(8)
        fields.set_margin_bottom(4)
        self._detail_line = 0

        def add_field(caption: str, value, extra=None) -> None:
            key = gtk.Label(label=caption, xalign=0)
            key.get_style_context().add_class("hint")
            if isinstance(value, str):
                shown_value = gtk.Label(label=value, xalign=0)
                shown_value.set_selectable(True)
                shown_value.set_line_wrap(True)
                shown_value.set_line_wrap_mode(2)  # Pango.WrapMode.WORD_CHAR: an email has no spaces.
                label_control(key, shown_value)
            else:
                shown_value = value
            shown_value.set_valign(gtk.Align.CENTER)
            key.set_valign(gtk.Align.CENTER)
            row_box = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=10)
            row_box.pack_start(shown_value, False, False, 0)
            if extra is not None:
                extra.set_valign(gtk.Align.CENTER)
                row_box.pack_start(extra, False, False, 0)
            fields.attach(key, 0, self._detail_line, 1, 1)
            fields.attach(row_box, 1, self._detail_line, 1, 1)
            self._detail_line += 1

        if not words:
            if item.username:
                copy_user = gtk.Button(label=_("Copy"))
                copy_user.get_style_context().add_class("secondary")
                copy_user.get_style_context().add_class("inline")
                set_accessible_name(copy_user, _("Copy username for {name}").format(name=item.name))
                copy_user.connect(
                    "clicked", lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.username)
                )
                add_field(_("Username"), item.username, copy_user)
            if item.url:
                add_field(_("Website"), item.url)
        if item.category:
            add_field(_("Category"), item.category)
        passkey_only = not words and is_passkey_only(item)
        code_only = not words and is_code_only(item)
        no_password = passkey_only or code_only
        shown = item.name in self.revealed_names and not no_password
        if passkey_only:
            add_field(_("Password"), _("None. This login signs in with a passkey."))
        elif code_only:
            add_field(_("Password"), _("None. This login only has a website code. Use Edit to add a password."))
        elif words and shown:
            add_field(_("Recovery words"), self._numbered_words(item.password))
        else:
            secret = gtk.Label(label=item.password if shown else "••••••••••••", xalign=0)
            secret.set_line_wrap(True)
            secret.set_selectable(shown)
            secret.get_style_context().add_class("secret")
            if not shown:
                set_accessible_name(secret, _("Recovery words hidden") if words else _("Password hidden"))
            if words:
                count = len(word_list(item.password))
                add_field(
                    _("Recovery words"),
                    secret if shown else gtk.Label(
                        label=ngettext("{count} word, hidden", "{count} words, hidden", count).format(count=count),
                        xalign=0,
                    ),
                )
            else:
                add_field(_("Password"), secret)
        otp = None if words else entry_totp(item.extras)
        if otp is not None:
            code_label = gtk.Label(xalign=0)
            code_label.get_style_context().add_class("code-line")
            add_field(_("Code"), code_label)
            self._keep_code_current(code_label, otp)
        created = display_date(item.created)
        changed = display_date(item.modified)
        used = display_date(item.last_used)
        if created:
            add_field(_("Created"), created)
        if changed:
            add_field(_("Changed"), changed)
        add_field(_("Last used"), used or _("Not used yet"))
        text.pack_start(fields, False, False, 0)
        health = HealthIndex(self.saved, breach_counts=self.breach_counts)
        warnings = () if words else (
            breach_warning_for(health.breach_count(item)),
            strength_warning_for(item),
            health.reuse_warning(item),
            stale_warning_for(item, today=health.today),
        )
        for warning in warnings:
            if not warning:
                continue
            warn = gtk.Label(label=warning, xalign=0)
            warn.set_line_wrap(True)
            warn.set_halign(gtk.Align.START)
            warn.get_style_context().add_class("danger")
            text.pack_start(warn, False, False, 0)
        if item.notes.strip():
            notes = gtk.Label(label=item.notes, xalign=0)
            notes.set_line_wrap(True)
            notes.set_halign(gtk.Align.START)
            notes.get_style_context().add_class("hint")
            text.pack_start(notes, False, False, 0)
        if not words:
            for passkey in passkeys_of(item.extras):
                text.pack_start(self._passkey_row(item, passkey), False, False, 0)
        if otp is None and not words and entry_totp_text(item):
            unreadable = gtk.Label(
                label=_("The two-factor key could not be read. Use Edit to fix or clear it."), xalign=0
            )
            unreadable.set_line_wrap(True)
            unreadable.set_halign(gtk.Align.START)
            unreadable.get_style_context().add_class("danger")
            text.pack_start(unreadable, False, False, 0)
        text.set_hexpand(True)
        # One row of actions under the details. In a narrow window the last ones move to a
        # next row (see _fit_detail_actions), so the window never has to grow to fit them.
        actions = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        action_lines = [gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8) for _line in range(3)]
        for line in action_lines:
            actions.pack_start(line, False, False, 0)
        action_buttons = []
        show = gtk.Button(label=_("Hide") if shown else _("Show"))
        show.get_style_context().add_class("secondary")
        show.connect("clicked", lambda *_args, label=item.name: self.on_toggle_reveal(label))
        copy = gtk.Button(label=_("Copy words") if words else _("Copy password"))
        copy.get_style_context().add_class("primary")
        copy.connect(
            "clicked",
            lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.password),
        )
        replace_btn = gtk.Button(label=_("Replace"))
        if health.needs_attention(item):
            replace_btn.get_style_context().add_class("primary")
            copy.get_style_context().remove_class("primary")
            copy.get_style_context().add_class("secondary")
        else:
            replace_btn.get_style_context().add_class("secondary")
        replace_btn.connect("clicked", lambda *_args, entry=item: self.on_replace_password(entry))
        edit = gtk.Button(label=_("Edit"))
        edit.get_style_context().add_class("secondary")
        edit.connect("clicked", lambda *_args, entry=item: self.on_edit_entry(entry))
        more = gtk.MenuButton(label=_("Manage"))
        more.get_style_context().add_class("secondary")
        needs_replacing = health.needs_attention(item)
        more.set_popup(self._saved_row_more_menu(item, with_replace=not needs_replacing))
        if words:
            show_spoken = (
                _("Hide recovery words for {name}") if shown else _("Show recovery words for {name}")
            ).format(name=item.name)
            copy_spoken = _("Copy recovery words for {name}").format(name=item.name)
        else:
            show_spoken = (_("Hide password for {name}") if shown else _("Show password for {name}")).format(name=item.name)
            copy_spoken = _("Copy password for {name}").format(name=item.name)
        for button, spoken in (
            (show, show_spoken),
            (copy, copy_spoken),
            (replace_btn, _("Replace password for {name}").format(name=item.name)),
            (edit, _("Edit {name}").format(name=item.name)),
            (more, _("Manage {name}").format(name=item.name)),
        ):
            set_accessible_name(button, spoken)
        if not no_password:
            action_buttons.append(copy)
            action_buttons.append(show)
        if otp is not None:
            copy_code = gtk.Button(label=_("Copy code"))
            copy_code.get_style_context().add_class("secondary")
            set_accessible_name(copy_code, _("Copy one-time code for {name}").format(name=item.name))
            copy_code.connect(
                "clicked",
                lambda *_args, entry=item, config=otp: self.on_copy_saved_secret(entry, totp_code(config)[0]),
            )
            if code_only or self.codes_only.get_active():
                # The code is what the user came for: its button is the main one.
                for button in (copy, replace_btn):
                    button.get_style_context().remove_class("primary")
                    button.get_style_context().add_class("secondary")
                copy_code.get_style_context().remove_class("secondary")
                copy_code.get_style_context().add_class("primary")
                action_buttons.insert(0, copy_code)
            else:
                action_buttons.append(copy_code)
        action_buttons.append(edit)
        if not words and not no_password and needs_replacing:
            action_buttons.append(replace_btn)
        action_buttons.append(more)
        for button in action_buttons:
            action_lines[0].pack_start(button, False, False, 0)
        self._detail_actions = (action_lines, action_buttons)
        row.pack_start(text, False, False, 0)
        row.pack_start(actions, False, False, 0)
        shell.pack_start(row, False, False, 0)
        self._queue_fit_detail_actions()
        return shell

    def _on_detail_allocated(self, _widget, allocation) -> None:
        if allocation.width != getattr(self, "_detail_width", 0):
            self._detail_width = allocation.width
            self._queue_fit_detail_actions()

    def _queue_fit_detail_actions(self) -> None:
        from gi.repository import GLib

        if getattr(self, "_fit_actions_source", 0):
            return
        self._fit_actions_source = GLib.idle_add(self._fit_detail_actions)

    def _fit_detail_actions(self) -> bool:
        """Keep the detail buttons on one row when they fit; otherwise move the last ones to the rows below."""
        self._fit_actions_source = 0
        actions = getattr(self, "_detail_actions", None)
        width = getattr(self, "_detail_width", 0)
        if actions is None or width <= 0:
            return False
        lines, buttons = actions
        room = width - 2 * 20 - 2  # the pane's margins and border
        line = used = 0
        for button in buttons:
            wide = button.get_preferred_width()[1]
            if used and used + 8 + wide > room and line < len(lines) - 1:
                line, used = line + 1, 0
            used += wide + (8 if used else 0)
            wanted = lines[line]
            if button.get_parent() is not wanted:
                button.get_parent().remove(button)
                wanted.pack_start(button, False, False, 0)
        for box in lines[1:]:
            box.set_visible(bool(box.get_children()))
        return False

    def _passkey_row(self, item: SavedPassword, passkey: dict):
        """One saved passkey in a login's details: its account, site, dates and a Delete button."""
        gtk = self.gtk
        row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_margin_top(4)
        words = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
        title = gtk.Label(label=_("Passkey: {title}").format(title=passkey_title(passkey)), xalign=0)
        title.set_line_wrap(True)
        title.set_halign(gtk.Align.START)
        words.pack_start(title, False, False, 0)
        dates = gtk.Label(label=passkey_dates(passkey), xalign=0)
        dates.set_halign(gtk.Align.START)
        dates.get_style_context().add_class("hint")
        words.pack_start(dates, False, False, 0)
        row.pack_start(words, True, True, 0)
        delete = gtk.Button(label=_("Delete passkey"))
        delete.get_style_context().add_class("secondary")
        delete.set_valign(gtk.Align.CENTER)
        set_accessible_name(delete, _("Delete passkey: {title}").format(title=passkey_title(passkey)))
        delete.connect(
            "clicked",
            lambda *_args, entry=item, credential=passkey["credential_id"]: self.on_delete_passkey(entry, credential),
        )
        row.pack_start(delete, False, False, 0)
        return row

    def on_delete_passkey(self, item: SavedPassword, credential_id: str) -> None:
        """Delete one passkey, recording it so synced devices delete it too.

        A login with no password and no other passkey would be empty, so deleting
        its last passkey removes the whole login instead, with Undo as usual.
        """
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        current = self._login_named(item.name)
        passkey = self._passkey_in(current, credential_id)
        if current is None or passkey is None:
            self._say_passkey_gone()
            return
        if not self._confirm_delete_passkey(current, passkey, removes_login=self._is_only_passkey(current)):
            return
        current = self._login_named(item.name)
        if current is None or self._passkey_in(current, credential_id) is None:
            self._say_passkey_gone()
            return
        if self._is_only_passkey(current):
            self._remove_login(current)
            return
        changed = replace(current, extras=without_passkey(current.extras, credential_id, utc_now()))
        try:
            updated = upsert_entry(self.saved, changed, previous_name=current.name)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not delete the passkey."))
            return
        self.saved = updated
        self._refresh_saved_rows()
        self._say(_("Deleted the passkey for {site} from {name}.").format(site=passkey["rp_id"], name=current.name))
        if self.section == "dashboard":
            self._refresh_dashboard()

    def _login_named(self, name: str) -> SavedPassword | None:
        """The login as it is now. Ask again after a window: a website may have saved to it meanwhile."""
        return next((entry for entry in self.saved if entry.name == name), None)

    @staticmethod
    def _passkey_in(item: SavedPassword | None, credential_id: str) -> dict | None:
        keys = passkeys_of(item.extras) if item is not None else []
        return next((key for key in keys if key["credential_id"] == credential_id), None)

    @staticmethod
    def _is_only_passkey(item: SavedPassword) -> bool:
        """True when a login with a passkey has nothing else to sign in with."""
        return not item.password and not has_code(item.extras) and len(passkeys_of(item.extras)) == 1

    def _say_passkey_gone(self) -> None:
        self.status.set_text(_("That passkey is gone."))
        self._refresh_saved_rows()

    def _confirm_delete_passkey(self, item: SavedPassword, passkey: dict, *, removes_login: bool) -> bool:
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.WARNING,
            buttons=gtk.ButtonsType.NONE,
            text=_("Delete this passkey?"),
        )
        detail = _(
            "{title}. You will no longer be able to sign in with it on any of your devices. "
            "Also remove it in the website's account settings."
        ).format(title=passkey_title(passkey))
        if removes_login:
            detail += " " + _(
                "\"{name}\" has no password, so deleting its only passkey removes the login. You can Undo in Vault."
            ).format(name=item.name)
        dialog.format_secondary_text(detail)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        delete = dialog.add_button(_("Delete passkey"), gtk.ResponseType.OK)
        delete.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.CANCEL)
        self._match_dialog(dialog)
        answer = dialog.run()
        dialog.destroy()
        return answer == gtk.ResponseType.OK

    def _numbered_words(self, stored: str):
        """The words in a grid of numbered columns, read down then across, selectable."""
        gtk = self.gtk
        grid = gtk.Grid()
        grid.set_column_spacing(24)
        grid.set_row_spacing(2)
        grid.set_halign(gtk.Align.START)
        lines = numbered(stored)
        columns = 3 if len(lines) > 12 else 2 if len(lines) > 4 else 1
        rows = -(-len(lines) // columns)
        for index, line in enumerate(lines):
            label = gtk.Label(label=line, xalign=0)
            label.set_selectable(True)
            label.get_style_context().add_class("recovery-word")
            grid.attach(label, index // rows, index % rows, 1, 1)
        return grid

    def _keep_code_current(self, label, config) -> None:
        """Show the entry's one-time code and refresh it every second while the label is on screen."""

        def show() -> None:
            code, left = totp_code(config)
            label.set_text(
                _("{code}, changes in {seconds}").format(code=grouped_code(code), seconds=seconds_text(left))
            )

        show()
        self._every_second(label, show)

    def _say(self, message: str) -> None:
        """Show a message in the status bar and, on the Vault page, above the list too."""
        self.status.set_text(message)
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()

    def on_open_url(self, item: SavedPassword) -> None:
        self._note_activity()
        if open_entry_url(item.url):
            message = _("Opening {value}.").format(value=item.url.strip())
        else:
            message = _("That URL could not be opened.")
        self._say(message)

    def on_toggle_favorite(self, item: SavedPassword) -> None:
        """Star or clear Favorite on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That login is gone."))
            return
        try:
            updated = toggle_entry_favorite(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not update Favorite."))
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        message = _("Favorited {name}.").format(name=stamped.name) if stamped.favorite else _("Cleared favorite on {name}.").format(name=stamped.name)
        self._say(message)
        if self.section == "saved":
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_toggle_archived(self, item: SavedPassword) -> None:
        """Archive or unarchive a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That login is gone."))
            return
        try:
            updated = toggle_entry_archived(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not update Archive."))
            return
        self.saved = updated
        stamped = next(entry for entry in updated if entry.name == current.name)
        message = _("Archived {name}.").format(name=stamped.name) if stamped.archived else _("Unarchived {name}.").format(name=stamped.name)
        self._say(message)
        if self.section == "saved":
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_duplicate_entry(self, item: SavedPassword) -> None:
        """Copy a Saved row under a new name ending in (copy)."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That login is gone."))
            return
        try:
            updated = duplicate_entry(self.saved, current)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not duplicate that entry."))
            return
        self.saved = updated
        fresh = updated[0]
        message = _("Duplicated as {name}.").format(name=fresh.name)
        self._say(message)
        if self.section == "saved":
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _confirm_breach_check(self, *, one: bool) -> bool:
        gtk = self.gtk
        title = _("Check one password for breaches?") if one else _("Check your logins for breaches?")
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Check"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        body = gtk.Label(
            label=(
                _("This asks Have I Been Pwned whether a password appears in known leaks. "
                "Only the first five characters of a SHA-1 hash leave this computer — "
                "never the password, the full hash, or your vault. "
                "Results stay in this session until you lock or check again.")
            ),
            xalign=0,
        )
        body.set_line_wrap(True)
        body.set_max_width_chars(52)
        content.pack_start(body, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_check_breaches(self, *_args) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Unlock the vault before checking for breaches."))
            return
        if self._breach_check_running:
            self.status.set_text(_("A breach check is already running."))
            return
        active = password_entries(active_saved_entries(self.saved))
        if not active:
            self.status.set_text(_("Nothing saved to check yet."))
            return
        if not self._confirm_breach_check(one=False):
            return
        passwords = [item.password for item in active]
        self._start_breach_check(passwords)

    def on_check_breach_one(self, item: SavedPassword) -> None:
        self._note_activity()
        if is_recovery_words(item):
            return
        if self.vault_key is None:
            self.status.set_text(_("Unlock the vault before checking for breaches."))
            return
        if self._breach_check_running:
            self.status.set_text(_("A breach check is already running."))
            return
        if not self._confirm_breach_check(one=True):
            return
        self._start_breach_check([item.password], focus_name=item.name)

    def _start_breach_check(
        self, passwords: list[str], *, focus_name: str | None = None
    ) -> None:
        self._breach_check_running = True
        self.check_breaches_button.set_sensitive(False)
        self._say(_("Checking for breaches…"))

        def worker() -> None:
            from gi.repository import GLib

            try:
                results = check_breaches(
                    passwords,
                    fetch_range=lambda prefix: fetch_hibp_range(prefix, user_agent=self.HIBP_USER_AGENT),
                )
                GLib.idle_add(self._breach_check_finished, results, None, focus_name)
            except ValueError as exc:
                GLib.idle_add(self._breach_check_finished, None, str(exc), focus_name)
            except Exception:
                GLib.idle_add(
                    self._breach_check_finished,
                    None,
                    _("Could not finish the breach check."),
                    focus_name,
                )

        threading.Thread(target=worker, daemon=True).start()

    def _breach_check_finished(
        self,
        found: BreachResults | None,
        error: str | None,
        focus_name: str | None,
    ) -> bool:
        self._breach_check_running = False
        self.check_breaches_button.set_sensitive(True)
        if found is not None and not found.counts:
            # Nothing could be checked: report why, as before.
            error = found.problem or _("Could not finish the breach check.")
        if error:
            self._say(error)
            return False
        assert found is not None
        results = found.counts
        self.breach_counts.update(results)
        hit_names = [
            item.name
            for item in password_entries(active_saved_entries(self.saved))
            if self.breach_counts.get(password_sha1_hex(item.password), 0) > 0
        ]
        checked = len(results)
        hits = sum(1 for count in results.values() if count > 0)
        if focus_name is not None:
            digest = next(iter(results))
            count = results[digest]
            if count > 0:
                message = _("{focus_name}: {warning}").format(focus_name=focus_name, warning=breach_warning_for(count))
            else:
                message = _("{focus_name}: not found in known breaches.").format(focus_name=focus_name)
        elif hits == 0:
            message = (
                ngettext(
                    "Checked {checked} distinct password. None were found in known breaches.",
                    "Checked {checked} distinct passwords. None were found in known breaches.",
                    checked,
                ).format(checked=checked)
            )
        else:
            sample = ", ".join(hit_names[:5])
            if len(hit_names) > 5:
                sample += "…"
            named = f" ({sample})" if hit_names else ""
            message = (
                ngettext(
                    "Checked {checked} distinct password. {hits} found in known breaches{named}. "
                    "Replace those passwords.",
                    "Checked {checked} distinct passwords. {hits} found in known breaches{named}. "
                    "Replace those passwords.",
                    checked,
                ).format(checked=checked, hits=hits, named=named)
            )
        if found.failed:
            message += " " + ngettext(
                "{count} password could not be checked ({problem}). Check again to finish.",
                "{count} passwords could not be checked ({problem}). Check again to finish.",
                found.failed,
            ).format(count=found.failed, problem=found.problem.rstrip("."))
        self.status.set_text(message)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        if self.section == "saved":
            self.manager_message.set_text(message)
            self.manager_message.show()
        return False

    def on_replace_password(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        if not self._confirm_replace_password(item):
            return
        current = self._login_named(item.name)
        if current is None:
            self._say(_("That login is gone."))
            return
        old_digest = password_sha1_hex(current.password)
        fresh = strong_replacement_password()
        try:
            updated = replace_entry_password(self.saved, current, fresh)
            self._commit_vault(updated)
        except ValueError as exc:
            self._say(str(exc))
            return
        except OSError:
            message = _("Could not save the new password.")
            self._say(message)
            return
        self.breach_counts.pop(old_digest, None)
        self.saved = updated
        self.revealed_names.add(item.name)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self.on_copy_text(fresh)
        seconds = self.preferences.clipboard_clear_seconds
        if seconds:
            message = (
                ngettext(
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous. Clipboard clears in {seconds} second.",
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous. Clipboard clears in {seconds} seconds.",
                    seconds,
                ).format(name=item.name, seconds=seconds)
            )
        else:
            message = (
                _(
                    "Replaced the password for {name} and copied it. The old one is under "
                    "Previous."
                ).format(name=item.name)
            )
        self._say(message)

    def on_previous_passwords(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        if not item.history:
            self.status.set_text(_("There is no previous password for that entry."))
            return
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Previous passwords"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Close"), gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        intro = gtk.Label(
            label=(
                _(
                    "Earlier passwords for \"{name}\". Copy one, or Restore to make it current "
                    "again. Up to {MAX_PASSWORD_HISTORY} are kept."
                ).format(name=item.name, MAX_PASSWORD_HISTORY=MAX_PASSWORD_HISTORY)
            ),
            xalign=0,
        )
        intro.set_line_wrap(True)
        intro.set_max_width_chars(46)
        content.pack_start(intro, False, False, 0)
        choice: dict[str, object] = {"action": None}

        def choose_copy(_button, secret: str) -> None:
            choice["action"] = ("copy", secret)
            dialog.response(gtk.ResponseType.CLOSE)

        def choose_restore(_button, slot: int) -> None:
            choice["action"] = ("restore", slot)
            dialog.response(gtk.ResponseType.CLOSE)

        for index, revision in enumerate(item.history):
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
            detail = gtk.Label(xalign=0)
            when = revision.replaced_at.strip()
            if when:
                detail.set_text(_("Replaced {when}").format(when=when))
            else:
                detail.set_text(_("Previous {value}").format(value=index + 1))
            detail.set_line_wrap(True)
            row.pack_start(detail, True, True, 0)
            copy_btn = gtk.Button(label=_("Copy"))
            copy_btn.get_style_context().add_class("secondary")
            copy_btn.connect("clicked", choose_copy, revision.password)
            restore_btn = gtk.Button(label=_("Restore"))
            restore_btn.get_style_context().add_class("secondary")
            restore_btn.connect("clicked", choose_restore, index)
            row.pack_start(copy_btn, False, False, 0)
            row.pack_start(restore_btn, False, False, 0)
            content.pack_start(row, False, False, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()
        action = choice["action"]
        if not isinstance(action, tuple):
            return
        if action[0] == "copy":
            self.on_copy_text(str(action[1]))
            message = _("Copied a previous password.")
            self._say(message)
            return
        if action[0] == "restore":
            self._restore_previous(item, int(action[1]))

    def _restore_previous(self, item: SavedPassword, index: int) -> None:
        """Restore the password in row [index] of the window that showed [item]."""
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        current = self._login_named(item.name)
        if current is None:
            self.status.set_text(_("That login is gone."))
            return
        chosen = item.history[index]
        try:
            # A password saved while the window was open moved the rows down.
            place = current.history.index(chosen) if chosen in current.history else -1
            updated = restore_entry_password(self.saved, current, place)
            self._commit_vault(updated)
        except ValueError as exc:
            self._say(str(exc))
            return
        except OSError:
            message = _("Could not restore that password.")
            self._say(message)
            return
        restored = next(entry for entry in updated if entry.name == current.name)
        self.saved = updated
        self.revealed_names.add(restored.name)
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()
        self.on_copy_text(restored.password)
        message = _("Restored the previous password for {name} and copied it.").format(name=restored.name)
        self._say(message)

    def _confirm_replace_password(self, item: SavedPassword) -> bool:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Replace password"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        replace = dialog.add_button(_("Replace"), gtk.ResponseType.OK)
        replace.get_style_context().add_class("primary")
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        reason = ""
        strength = strength_warning_for(item)
        reuse = reuse_warning_for(item, self.saved)
        if strength and reuse:
            reason = f" {strength} {reuse}"
        elif strength:
            reason = f" {strength}"
        elif reuse:
            reason = f" {reuse}"
        label = gtk.Label(
            label=(
                _(
                    "Replace the password for \"{name}\" with a new strong password?{reason} "
                    "The new password is saved and copied. The old one stays under Previous. "
                    "Update the site next."
                ).format(name=item.name, reason=reason)
            ),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_toggle_reveal(self, name: str) -> None:
        if name in self.revealed_names:
            self.revealed_names.remove(name)
        else:
            words = any(entry.name == name and is_recovery_words(entry) for entry in self.saved)
            if self.preferences.confirm_before_reveal and not self._confirm_reveal(name, words=words):
                return
            self.revealed_names.add(name)
        self._refresh_saved_rows()

    def _confirm_reveal(self, name: str, *, words: bool = False) -> bool:
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Show these recovery words?") if words else _("Show this password?"),
        )
        dialog.format_secondary_text(
            _("\"{name}\" will be visible on screen until you hide it or lock the vault.").format(name=name)
        )
        self._match_dialog(dialog)
        answer = dialog.run()
        dialog.destroy()
        return answer == gtk.ResponseType.OK

    def on_copy_saved_secret(self, item: SavedPassword, text: str) -> None:
        """Copy a field from a saved entry and mark that entry as recently used.

        The stamp is kept in memory and saved with the next change, at lock or quit,
        or within LAST_USED_FLUSH_SECONDS, so copying does not rewrite the vault
        (and wake every synced device) each time.
        """
        self.on_copy_text(text)
        if self.vault_key is None or not text:
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            return
        self.saved = touch_last_used(self.saved, current)
        self._last_used_pending = True
        self._arm_last_used_flush()
        if self.saved_sort_mode == SAVED_SORT_RECENT:
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def on_remove(self, name: str) -> None:
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        if self._login_named(name) is None:
            self.status.set_text(_("That login is gone."))
            return
        if not self._confirm_remove(name):
            return
        current = self._login_named(name)
        if current is None:
            self.status.set_text(_("That login is gone."))
            return
        self._remove_login(current)

    def _remove_login(self, current: SavedPassword) -> None:
        """Remove a login the user confirmed, keeping it for Undo."""
        name = current.name
        try:
            updated = remove_entry(self.saved, current)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not remove the login."))
            return
        self.saved = updated
        self.removed_entry = current
        self.revealed_names.discard(name)
        self.showing_saved = False
        self._refresh_saved_rows()
        message = _("Removed \"{name}\". Undo to put it back.").format(name=current.name)
        self.status.set_text(message)
        self.manager_message.set_text(message)
        self.manager_message.show()
        self.undo_remove_button.show()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def on_undo_remove(self, *_args) -> None:
        """Restore the last removed Saved entry."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        item = self.removed_entry
        if item is None:
            self.status.set_text(_("Nothing to undo."))
            self.undo_remove_button.hide()
            return
        try:
            updated = restore_removed_entry(self.saved, item)
            self._commit_vault(updated)
        except (OSError, ValueError) as exc:
            self.status.set_text(str(exc) or _("Could not restore that entry."))
            return
        self.saved = updated
        restored = updated[0]
        self.removed_entry = None
        self.undo_remove_button.hide()
        message = _("Restored \"{name}\".").format(name=restored.name)
        self.status.set_text(message)
        self.manager_message.set_text(message)
        self.manager_message.show()
        self._refresh_saved_rows()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def _confirm_remove(self, name: str) -> bool:
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Remove login"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        remove = dialog.add_button(_("Remove"), gtk.ResponseType.OK)
        remove.get_style_context().add_class("primary")
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        label = gtk.Label(
            label=_("Remove \"{name}\" from this computer? You can Undo in Vault.").format(name=name),
            xalign=0,
        )
        label.set_line_wrap(True)
        label.set_max_width_chars(42)
        content.pack_start(label, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response == gtk.ResponseType.OK

    def on_add_password(self, *_args) -> None:
        """Add a password manually without generating one first."""
        self._note_activity()
        if not self._ensure_vault_key():
            return
        blank = SavedPassword("", "")
        created = self._edit_entry_dialog(blank, title=_("Add password"), require_password=True)
        if created is None:
            return
        self._save_new_entry(created)

    def on_add_recovery_words(self, *_args) -> None:
        """Save a wallet seed phrase or another app's recovery words."""
        self._note_activity()
        if not self._ensure_vault_key():
            return
        blank = SavedPassword("", "", extras={KIND_KEY: RECOVERY_WORDS})
        created = self._edit_words_dialog(blank, title=_("Add recovery words"))
        if created is None:
            return
        self._save_new_entry(created)

    def _save_new_entry(self, created: SavedPassword) -> None:
        stamp = utc_now()
        created = replace(created, created=stamp, modified=stamp)
        try:
            updated = upsert_entry(self.saved, created)
            self._commit_vault(updated)
        except ValueError as exc:
            self._say(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self._update_lock_button()
        message = _("Saved {name}.").format(name=created.name)
        self.status.set_text(message)
        self.show_section("saved")
        self.manager_message.set_text(message)
        self.manager_message.show()

    def on_edit_entry(self, item: SavedPassword) -> None:
        if self.vault_key is None:
            self.status.set_text(_("The vault is locked."))
            return
        if is_recovery_words(item):
            edited = self._edit_words_dialog(item)
        else:
            edited = self._edit_entry_dialog(item)
        if edited is None:
            return
        try:
            updated = edit_entry(self.saved, item, edited)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            self.manager_message.set_text(str(exc))
            self.manager_message.show()
            return
        except OSError:
            self.status.set_text(_("Could not save the changes."))
            return
        if item.name in self.revealed_names and edited.name != item.name:
            self.revealed_names.discard(item.name)
            self.revealed_names.add(edited.name)
        self.saved = updated
        self._refresh_saved_rows()
        self.status.set_text(_("Updated {name}.").format(name=edited.name))
        self.manager_message.set_text(_("Updated {name}.").format(name=edited.name))
        self.manager_message.show()
        if self.section == "dashboard":
            self._refresh_dashboard()

    def _edit_entry_dialog(
        self,
        item: SavedPassword,
        *,
        title: str = _("Edit login"),
        require_password: bool = False,
    ) -> SavedPassword | None:
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        dialog.set_default_size(620, 680)
        dialog.set_resizable(True)
        scroll = gtk.ScrolledWindow()
        scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        scroll.add(content)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)

        def field(caption: str, value: str, *, password: bool = False, multiline: bool = False):
            box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
            label = gtk.Label(label=caption, xalign=0)
            box.pack_start(label, False, False, 0)
            if multiline:
                view = gtk.TextView()
                view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
                view.get_buffer().set_text(value)
                view.set_size_request(-1, 72)
                label_control(label, view)
                box.pack_start(view, False, False, 0)
                content.pack_start(box, False, False, 0)
                return view
            entry = gtk.Entry()
            entry.set_text(value)
            label_control(label, entry)
            if password:
                entry.set_visibility(False)
                entry.set_input_purpose(gtk.InputPurpose.PASSWORD)
            box.pack_start(entry, False, False, 0)
            content.pack_start(box, False, False, 0)
            return entry

        name_entry = field(_("Name"), item.name)
        username_entry = field(_("Username"), item.username)
        url_entry = field(_("URL"), item.url)
        password_entry = field(_("Password"), item.password, password=True)
        reveal = gtk.CheckButton(label=_("Show password"))
        reveal.connect("toggled", lambda button: password_entry.set_visibility(button.get_active()))
        content.pack_start(reveal, False, False, 0)
        if has_passkeys(item.extras):
            count = len(passkeys_of(item.extras))
            passkey_hint = gtk.Label(
                label=ngettext(
                    "Optional: this login has {count} passkey. Delete passkeys in its details.",
                    "Optional: this login has {count} passkeys. Delete passkeys in its details.",
                    count,
                ).format(count=count),
                xalign=0,
            )
            passkey_hint.set_line_wrap(True)
            passkey_hint.get_style_context().add_class("hint")
            content.pack_start(passkey_hint, False, False, 0)
        if is_code_only(item):
            code_hint = gtk.Label(label=_("Optional: this login has a website code."), xalign=0)
            code_hint.get_style_context().add_class("hint")
            content.pack_start(code_hint, False, False, 0)
        totp_entry = field(_("Two-factor key (TOTP)"), entry_totp_text(item), password=True)
        totp_entry.set_max_length(MAX_TOTP_LENGTH)
        shown_totp = totp_entry.get_text()
        totp_hint = gtk.Label(
            label=_("Optional. Paste the setup key or otpauth:// link a site shows when you turn on "
            "two-factor sign-in, and this entry shows its one-time codes."),
            xalign=0,
        )
        totp_hint.set_line_wrap(True)
        totp_hint.get_style_context().add_class("hint")
        content.pack_start(totp_hint, False, False, 0)
        category_entry = field(_("Category"), item.category)
        presets = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=6)
        for label in category_choices(self.saved):
            chip = gtk.Button(label=label)
            chip.get_style_context().add_class("secondary")
            chip.connect(
                "clicked",
                lambda *_args, chosen=label: category_entry.set_text(chosen),
            )
            presets.pack_start(chip, False, False, 0)
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.AUTOMATIC, gtk.PolicyType.NEVER)
        scroller.add(presets)
        content.pack_start(scroller, False, False, 0)
        notes_view = field(_("Notes"), item.notes, multiline=True)
        favorite = gtk.CheckButton(label=_("Favorite"))
        favorite.set_active(item.favorite)
        content.pack_start(favorite, False, False, 0)
        archived = gtk.CheckButton(label=_("Archived"))
        archived.set_active(item.archived)
        content.pack_start(archived, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        name_entry.grab_focus()
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            buffer = notes_view.get_buffer()
            notes = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
            try:
                raw_password = password_entry.get_text()
                extras = dict(item.extras)
                # A key an import could not read stays as it is until it is changed, and holds up no other change.
                if totp_entry.get_text() != shown_totp:
                    totp_text = clean_totp(totp_entry.get_text())
                    if totp_text:
                        extras[TOTP_KEY] = totp_text
                    else:
                        extras.pop(TOTP_KEY, None)
                if not raw_password.strip() and (require_password or item.password) and not needs_no_password(extras):
                    raise ValueError(_("Enter a password to save."))
                edited = SavedPassword(
                    clean_name(name_entry.get_text()),
                    raw_password if not raw_password and needs_no_password(extras) else _password_line(raw_password),
                    username=clean_username(username_entry.get_text()),
                    url=clean_url(url_entry.get_text()),
                    notes=clean_notes(notes),
                    category=clean_category(category_entry.get_text()),
                    favorite=favorite.get_active(),
                    archived=archived.get_active(),
                    created=item.created,
                    modified=item.modified,
                    last_used=item.last_used,
                    history=item.history,
                    extras=extras,
                )
            except ValueError as exc:
                problem.set_text(str(exc))
                continue
            if any(
                name_key(entry.name) == name_key(edited.name) and entry.name != item.name for entry in self.saved
            ):
                problem.set_text(_("Another login already uses that name."))
                continue
            dialog.destroy()
            return edited

    def _edit_words_dialog(
        self,
        item: SavedPassword,
        *,
        title: str = _("Edit recovery words"),
    ) -> SavedPassword | None:
        """Name, the words in order, category and notes for a recovery words entry."""
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_size(560, 560)
        dialog.set_resizable(True)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        dialog.get_content_area().pack_start(content, True, True, 0)

        def caption(text: str):
            label = gtk.Label(label=text, xalign=0)
            content.pack_start(label, False, False, 0)
            return label

        purpose = caption(
            _("For another app's words, such as a wallet's seed phrase. Your Local Password recovery "
              "key does not go here: keep that one on paper.")
        )
        purpose.set_line_wrap(True)
        purpose.get_style_context().add_class("hint")
        name_label = caption(_("Name"))
        name_entry = gtk.Entry()
        name_entry.set_text(item.name)
        name_entry.set_placeholder_text(_("For example: Bitcoin wallet"))
        label_control(name_label, name_entry)
        content.pack_start(name_entry, False, False, 0)
        words_label = caption(_("Recovery words"))
        words_view = gtk.TextView()
        words_view.set_wrap_mode(gtk.WrapMode.WORD)
        words_view.set_accepts_tab(False)
        words_view.get_buffer().set_text(item.password)
        words_view.set_size_request(-1, 110)
        for setter in (words_view.set_left_margin, words_view.set_right_margin, words_view.set_top_margin, words_view.set_bottom_margin):
            setter(8)
        label_control(words_label, words_view)
        content.pack_start(words_view, False, False, 0)
        count_label = gtk.Label(xalign=0)
        count_label.get_style_context().add_class("hint")
        content.pack_start(count_label, False, False, 0)
        hint = gtk.Label(
            label=_("Type or paste the words in order. Numbering such as \"1.\" and extra spaces are removed. "
            "The words show while you type, so make sure no one can see your screen. "
            "They are never filled into websites, sent to the breach check, or sent anywhere else."),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)

        def words_text() -> str:
            buffer = words_view.get_buffer()
            return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

        def show_count(*_args) -> None:
            try:
                count = len(word_list(clean_words(words_text())))
            except ValueError:
                count = 0
            count_label.set_text(ngettext("{count} word", "{count} words", count).format(count=count))

        words_view.get_buffer().connect("changed", show_count)
        show_count()
        category_label = caption(_("Category"))
        category_entry = gtk.Entry()
        category_entry.set_text(item.category)
        label_control(category_label, category_entry)
        content.pack_start(category_entry, False, False, 0)
        notes_label = caption(_("Notes"))
        notes_view = gtk.TextView()
        notes_view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        notes_view.get_buffer().set_text(item.notes)
        notes_view.set_size_request(-1, 60)
        label_control(notes_label, notes_view)
        content.pack_start(notes_view, False, False, 0)
        favorite = gtk.CheckButton(label=_("Favorite"))
        favorite.set_active(item.favorite)
        content.pack_start(favorite, False, False, 0)
        archived = gtk.CheckButton(label=_("Archived"))
        archived.set_active(item.archived)
        content.pack_start(archived, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        name_entry.grab_focus()
        try:
            while True:
                if dialog.run() != gtk.ResponseType.OK:
                    return None
                buffer = notes_view.get_buffer()
                notes = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
                try:
                    edited = replace(
                        item,
                        name=clean_name(name_entry.get_text()),
                        password=clean_words(words_text()),
                        username="",
                        url="",
                        notes=clean_notes(notes),
                        category=clean_category(category_entry.get_text()),
                        favorite=favorite.get_active(),
                        archived=archived.get_active(),
                        extras={**item.extras, KIND_KEY: RECOVERY_WORDS},
                    )
                except ValueError as exc:
                    problem.set_text(str(exc))
                    continue
                if any(
                    name_key(entry.name) == name_key(edited.name) and entry.name != item.name for entry in self.saved
                ):
                    problem.set_text(_("Another login already uses that name."))
                    continue
                return edited
        finally:
            words_view.get_buffer().set_text("")
            dialog.destroy()
