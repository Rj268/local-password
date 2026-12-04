"""The Vault page: the saved list, search, each row's actions, and the editors."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace

from breach_check import BreachResults, breach_warning_for, check_breaches, fetch_hibp_range, password_sha1_hex
from generation import strong_replacement_password
from i18n import _, ngettext
from totp import MAX_TOTP_LENGTH, TOTP_KEY, clean_totp, entry_totp, grouped_code, totp_code
from ui_common import PASSPHRASE_LOSS_WARNING, label_control, set_accessible_name
from vault_entries import (
    DEFAULT_CATEGORIES,
    SAVED_SORT_CHANGED,
    SAVED_SORT_MODES,
    SAVED_SORT_NAME,
    SAVED_SORT_RECENT,
    browseable_url,
    category_choices,
    duplicate_entry,
    entry_dates_label,
    entry_matches,
    last_used_label,
    login_copy_text,
    open_entry_url,
    optional_copy_fields,
    remove_entry,
    rename_entry,
    replace_entry_password,
    restore_entry_password,
    restore_removed_entry,
    set_entry_category,
    set_entry_notes,
    set_entry_url,
    set_entry_username,
    sorted_saved_entries,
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
    with_changed_password,
)
from vault_store import entry_totp_text, saved_passwords_path, upsert_entry, vault_path

SAVED_PAGE_SIZE = 100
SEARCH_DEBOUNCE_MS = 150


@dataclass(frozen=True)
class FieldEdit:
    """One field a Saved row can change on its own, and the words around it."""

    field: str
    title: str
    action: str
    caption: str
    hint: Callable[[SavedPassword], str]
    clean: Callable[[str], str]
    apply: Callable[[list[SavedPassword], SavedPassword, str], list[SavedPassword]]
    unchanged: Callable[[SavedPassword], str]
    failed: str
    done: Callable[[SavedPassword], str]
    multiline: bool = False
    placeholder: str = ""
    presets: tuple[str, ...] | list[str] = ()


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
        self.saved_heading = gtk.Label(label=_("Saved passwords"), xalign=0)
        self.saved_heading.get_style_context().add_class("section-title")
        page.pack_start(self.saved_heading, False, False, 0)
        saved_lede = gtk.Label(
            label=(
                _("Passwords stay masked until you show them. "
                "Flags mark weak, reused, stale, or breached ones.")
            ),
            xalign=0,
        )
        saved_lede.set_line_wrap(True)
        saved_lede.get_style_context().add_class("hint")
        page.pack_start(saved_lede, False, False, 0)

        saved_actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.add_password_button = gtk.Button(label=_("Add password"))
        self.add_password_button.get_style_context().add_class("secondary")
        self.add_password_button.connect("clicked", self.on_add_password)
        self.saved_generate_button = gtk.Button(label=_("Generate password"))
        self.saved_generate_button.get_style_context().add_class("primary")
        self.saved_generate_button.connect("clicked", lambda *_: self.show_section("generate"))
        self.check_breaches_button = gtk.Button(label=_("Check breaches"))
        self.check_breaches_button.get_style_context().add_class("secondary")
        self.check_breaches_button.connect("clicked", self.on_check_breaches)
        saved_actions.pack_start(self.saved_generate_button, False, False, 0)
        saved_actions.pack_start(self.add_password_button, False, False, 0)
        saved_actions.pack_start(self.check_breaches_button, False, False, 0)
        page.pack_start(saved_actions, False, False, 0)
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
        set_accessible_name(self.find_entry, _("Search saved passwords"))
        page.pack_start(self.find_entry, False, False, 0)

        filter_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.needs_attention_only = self._chip(_("Needs attention"), False)
        self.needs_attention_only.connect("toggled", lambda *_args: self._refresh_saved_rows())
        filter_row.pack_start(self.needs_attention_only, False, False, 0)
        self.saved_view_combo = gtk.ComboBoxText()
        self.saved_view_combo.append("all", _("All"))
        self.saved_view_combo.append("favorites", _("Favorites"))
        self.saved_view_combo.append("archived", _("Archived"))
        self.saved_view_combo.set_active_id("all")
        set_accessible_name(self.saved_view_combo, _("Show"))
        self.saved_view_combo.connect("changed", lambda *_args: self._refresh_saved_rows())
        filter_row.pack_start(self.saved_view_combo, False, False, 0)
        self.category_combo = gtk.ComboBoxText()
        self.category_combo.append("all", _("All categories"))
        self.category_combo.set_active_id("all")
        set_accessible_name(self.category_combo, _("Category"))
        self._suppress_category_change = False
        self.category_combo.connect("changed", self._on_category_filter_changed)
        self.category_combo.set_hexpand(True)
        filter_row.pack_start(self.category_combo, True, True, 0)
        self.sort_combo = gtk.ComboBoxText()
        self.sort_combo.append(SAVED_SORT_NAME, _("Sort: Name"))
        self.sort_combo.append(SAVED_SORT_RECENT, _("Sort: Recent"))
        self.sort_combo.append(SAVED_SORT_CHANGED, _("Sort: Changed"))
        self.sort_combo.set_active_id(SAVED_SORT_NAME)
        set_accessible_name(self.sort_combo, _("Sort"))
        self.saved_sort_mode = SAVED_SORT_NAME
        self._suppress_sort_change = False
        self.sort_combo.connect("changed", self._on_sort_combo_changed)
        filter_row.pack_start(self.sort_combo, False, False, 0)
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
        page.pack_start(self.import_panel, False, False, 0)

        self.saved_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.saved_scroll = gtk.ScrolledWindow()
        self.saved_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.saved_scroll.set_vexpand(True)
        self.saved_scroll.set_min_content_height(240)
        self.saved_scroll.add(self.saved_box)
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
        self.section = "generate"
        self._prepare_saved()
        self.show_section("generate")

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
                raise ValueError(_("The saved password file is a symbolic link."))
            if vault.exists() or (plain.exists() and plain.is_file()):
                self.locked = True
                self.status.set_text(_("Saved passwords are locked."))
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
        self._cancel_pending_search()
        for child in list(self.saved_box.get_children()):
            self.saved_box.remove(child)
        self._saved_more = []
        query = self.find_entry.get_text()
        self.vault_health.hide()
        self.import_panel.hide()
        if self.locked and self.vault_key is None:
            self.expanded_entries.clear()
            self._saved_view_key = None
            self._saved_row_limit = SAVED_PAGE_SIZE
            self.find_entry.hide()
            self.filter_row.hide()
            self.sort_row.hide()
            self.saved_actions_row.hide()
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Saved"))
            self.saved_heading.show()
            self.manager_message.set_text(
                _("Saved passwords are locked. The passphrase or the recovery key opens all of them. ")
                + PASSPHRASE_LOSS_WARNING
            )
            self.manager_message.show()
            return
        self.find_entry.show()
        self.filter_row.show()
        self.sort_row.show()
        self.saved_actions_row.show()
        if not self.saved:
            self.saved_scroll.hide()
            self._hide_clear_search()
            self.saved_heading.set_text(_("Saved"))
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
        view_key = (query, category, view, attention_only, self.saved_sort_mode)
        if view_key != self._saved_view_key:
            self._saved_view_key = view_key
            self._saved_row_limit = SAVED_PAGE_SIZE
        pool = [item for item in self.saved if item.archived] if archived_only else active_saved_entries(self.saved)
        pool_health = HealthIndex(pool, breach_counts=self.breach_counts)
        matches = [
            item
            for item in pool
            if entry_matches(item, query)
            and (not favorites_only or item.favorite)
            and (not attention_only or pool_health.needs_attention(item))
            and (category == "all" or item.category == category)
        ]
        matches = sorted_saved_entries(
            matches,
            self.saved_sort_mode,
            all_items=pool,
            health=pool_health,
        )
        active = active_saved_entries(self.saved)
        archived_count = len(self.saved) - len(active)
        weak_count, reuse_count, stale_count, breached_count, _attention = password_health_summary(
            self.saved, breach_counts=self.breach_counts
        )
        self.vault_health.set_text(
            _(
                "Password health · {weak_count} potentially weak · {reuse_count} reuse "
                "groups · {stale_count} older entries\nLocal estimates, not a breach "
                "check. Reuse means identical passwords. Older means unchanged for 180 "
                "days; age alone does not mean unsafe."
            ).format(weak_count=weak_count, reuse_count=reuse_count, stale_count=stale_count)
        )
        self.vault_health.show()
        if archived_only:
            count = archived_count
            heading = ngettext("{count} archived", "{count} archived", count).format(count=count)
        else:
            count = len(active)
            heading = ngettext("{count} saved", "{count} saved", count).format(count=count)
            if weak_count:
                heading += _(" · {weak_count} weak").format(weak_count=weak_count)
            if reuse_count:
                heading += _(" · {reuse_count} reused").format(reuse_count=reuse_count)
            if stale_count:
                heading += _(" · {stale_count} stale").format(stale_count=stale_count)
            if breached_count:
                heading += _(" · {breached_count} breached").format(breached_count=breached_count)
            if archived_count:
                heading += _(" · {archived_count} archived").format(archived_count=archived_count)
        self.saved_heading.set_text(heading)
        self.saved_heading.show()
        if not matches:
            self.saved_scroll.hide()
            if archived_only:
                self.manager_message.set_text(_("No archived password matches that search."))
            elif attention_only:
                self.manager_message.set_text(_("No saved password needs attention for that filter."))
            else:
                self.manager_message.set_text(_("No saved password matches that search."))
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
        for item in shown:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self.saved_box.show_all()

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

    def on_show_more_saved(self, button) -> None:
        self.saved_box.remove(button)
        page, self._saved_more = self._saved_more[:SAVED_PAGE_SIZE], self._saved_more[SAVED_PAGE_SIZE:]
        self._saved_row_limit += len(page)
        for item in page:
            self.saved_box.pack_start(self._saved_row(item), False, False, 0)
        self._pack_show_more_button()
        self.saved_box.show_all()

    def _menu_action(self, menu, label: str, callback) -> None:
        item = self.gtk.MenuItem(label=label)
        item.connect("activate", callback)
        menu.append(item)

    def _saved_row_more_menu(self, item: SavedPassword):
        gtk = self.gtk
        menu = gtk.Menu()
        login_text = login_copy_text(item)
        if login_text:
            self._menu_action(
                menu,
                _("Copy login"),
                lambda *_args, entry=item, text=login_text: self.on_copy_saved_secret(
                    entry, text
                ),
            )
            self._menu_action(
                menu,
                _("Copy username"),
                lambda *_args, entry=item: self.on_copy_saved_secret(entry, entry.username),
            )
        for label, value in optional_copy_fields(item):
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
        self._menu_action(
            menu,
            _("Duplicate"),
            lambda *_args, entry=item: self.on_duplicate_entry(entry),
        )
        self._menu_action(
            menu,
            _("Rename"),
            lambda *_args, entry=item: self.on_rename_entry(entry),
        )
        self._menu_action(
            menu,
            _("Category"),
            lambda *_args, entry=item: self.on_set_category(entry),
        )
        self._menu_action(
            menu,
            _("Username"),
            lambda *_args, entry=item: self.on_set_username(entry),
        )
        self._menu_action(
            menu,
            _("URL"),
            lambda *_args, entry=item: self.on_set_url(entry),
        )
        self._menu_action(
            menu,
            _("Notes"),
            lambda *_args, entry=item: self.on_set_notes(entry),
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
        gtk = self.gtk
        shell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        shell.get_style_context().add_class("entry-card")
        shell.set_border_width(12)
        header = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        name = gtk.Label(label=item.name, xalign=0)
        name.get_style_context().add_class("saved-name")
        name.set_hexpand(True)
        header.pack_start(name, True, True, 0)
        favorite = gtk.Button(label="★" if item.favorite else "☆")
        favorite.get_style_context().add_class("secondary")
        favorite.set_tooltip_text(_("Remove favorite") if item.favorite else _("Add favorite"))
        set_accessible_name(
            favorite,
            _("Remove {name} from favorites").format(name=item.name) if item.favorite else _("Add {name} to favorites").format(name=item.name),
        )
        favorite.connect("clicked", lambda *_: self.on_toggle_favorite(item))
        header.pack_end(favorite, False, False, 0)
        shell.pack_start(header, False, False, 0)
        detail = gtk.Expander(label=_("View details"))
        set_accessible_name(detail, _("View details for {name}").format(name=item.name))

        def fill_details() -> None:
            if detail.get_child() is None:
                body = self._saved_detail_row(item)
                detail.add(body)
                body.show_all()

        if item.name in self.expanded_entries:
            fill_details()
            detail.set_expanded(True)

        def remember_expansion(widget, _param):
            if widget.get_expanded():
                fill_details()
                self.expanded_entries.add(item.name)
            else:
                self.expanded_entries.discard(item.name)
                if item.name in self.revealed_names:
                    self.revealed_names.discard(item.name)
                    self._refresh_saved_rows()
        detail.connect("notify::expanded", remember_expansion)
        shell.pack_start(detail, False, False, 0)
        return shell

    def _saved_detail_row(self, item: SavedPassword):
        gtk = self.gtk
        shell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        shell.get_style_context().add_class("entry-card")
        row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        for setter in (
            row.set_margin_top,
            row.set_margin_bottom,
            row.set_margin_start,
            row.set_margin_end,
        ):
            setter(10)
        text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
        title = item.name
        if item.favorite:
            title = f"★ {title}"
        if item.archived:
            title = _("{title} (archived)").format(title=title)
        name = gtk.Label(label=title, xalign=0)
        name.set_halign(gtk.Align.START)
        name.get_style_context().add_class("saved-name")
        if item.favorite:
            set_accessible_name(name, _("Favorite: {value}").format(value=title[2:]))
        meta_bits = [part for part in (item.username, item.category, item.url) if part]
        text.pack_start(name, False, False, 0)
        if meta_bits:
            meta = gtk.Label(label=" · ".join(meta_bits), xalign=0)
            meta.set_line_wrap(True)
            meta.set_halign(gtk.Align.START)
            meta.get_style_context().add_class("hint")
            text.pack_start(meta, False, False, 0)
        dates = entry_dates_label(item)
        if dates:
            when = gtk.Label(label=dates, xalign=0)
            when.set_halign(gtk.Align.START)
            when.get_style_context().add_class("hint")
            text.pack_start(when, False, False, 0)
        used = gtk.Label(label=last_used_label(item), xalign=0)
        used.set_halign(gtk.Align.START)
        used.get_style_context().add_class("hint")
        text.pack_start(used, False, False, 0)
        health = HealthIndex(self.saved, breach_counts=self.breach_counts)
        for warning in (
            breach_warning_for(health.breach_count(item)),
            strength_warning_for(item),
            health.reuse_warning(item),
            stale_warning_for(item, today=health.today),
        ):
            if not warning:
                continue
            warn = gtk.Label(label=warning, xalign=0)
            warn.set_line_wrap(True)
            warn.set_halign(gtk.Align.START)
            warn.get_style_context().add_class("danger")
            text.pack_start(warn, False, False, 0)
        shown = item.name in self.revealed_names
        secret = gtk.Label(label=item.password if shown else "••••••••••••", xalign=0)
        secret.set_line_wrap(True)
        secret.set_selectable(shown)
        secret.set_halign(gtk.Align.START)
        secret.get_style_context().add_class("hint")
        if not shown:
            set_accessible_name(secret, _("Password hidden"))
        text.pack_start(secret, False, False, 0)
        if item.notes.strip():
            notes = gtk.Label(label=item.notes, xalign=0)
            notes.set_line_wrap(True)
            notes.set_halign(gtk.Align.START)
            notes.get_style_context().add_class("hint")
            text.pack_start(notes, False, False, 0)
        otp = entry_totp(item.extras)
        if otp is None and entry_totp_text(item):
            unreadable = gtk.Label(
                label=_("The two-factor key could not be read. Use Edit to fix or clear it."), xalign=0
            )
            unreadable.set_line_wrap(True)
            unreadable.set_halign(gtk.Align.START)
            unreadable.get_style_context().add_class("danger")
            text.pack_start(unreadable, False, False, 0)
        text.set_hexpand(True)
        actions = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        show = gtk.Button(label=_("Hide") if shown else _("Show"))
        show.get_style_context().add_class("secondary")
        show.connect("clicked", lambda *_args, label=item.name: self.on_toggle_reveal(label))
        copy = gtk.Button(label=_("Copy password"))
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
        more.set_popup(self._saved_row_more_menu(item))
        for button, spoken in (
            (
                show,
                (_("Hide password for {name}") if shown else _("Show password for {name}")).format(name=item.name),
            ),
            (copy, _("Copy password for {name}").format(name=item.name)),
            (replace_btn, _("Replace password for {name}").format(name=item.name)),
            (edit, _("Edit {name}").format(name=item.name)),
            (more, _("Manage {name}").format(name=item.name)),
        ):
            set_accessible_name(button, spoken)
        actions.pack_start(show, False, False, 0)
        actions.pack_start(copy, False, False, 0)
        if otp is not None:
            code_label = gtk.Label(xalign=0)
            code_label.set_halign(gtk.Align.START)
            code_label.get_style_context().add_class("hint")
            text.pack_start(code_label, False, False, 0)
            copy_code = gtk.Button(label=_("Copy code"))
            copy_code.get_style_context().add_class("secondary")
            set_accessible_name(copy_code, _("Copy one-time code for {name}").format(name=item.name))
            copy_code.connect(
                "clicked",
                lambda *_args, entry=item, config=otp: self.on_copy_saved_secret(entry, totp_code(config)[0]),
            )
            actions.pack_start(copy_code, False, False, 0)
            self._keep_code_current(code_label, otp)
        actions.pack_start(edit, False, False, 0)
        actions.pack_start(replace_btn, False, False, 0)
        actions.pack_start(more, False, False, 0)
        row.pack_start(text, True, True, 0)
        row.pack_start(actions, False, False, 0)
        shell.pack_start(row, False, False, 0)
        return shell

    def _keep_code_current(self, label, config) -> None:
        """Show the entry's one-time code and refresh it every second while the label is on screen."""
        from gi.repository import GLib

        def show() -> bool:
            code, left = totp_code(config)
            label.set_text(
                ngettext(
                    "One-time code {code}, changes in {left} second",
                    "One-time code {code}, changes in {left} seconds",
                    left,
                ).format(code=grouped_code(code), left=left)
            )
            return True

        show()
        source = GLib.timeout_add_seconds(1, show)
        label.connect("destroy", lambda *_args: GLib.source_remove(source))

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
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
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
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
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
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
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

    def on_rename_entry(self, item: SavedPassword) -> None:
        """Change only the name on a Saved row without opening Edit."""
        self._edit_field(item, FieldEdit(
            field="name",
            title=_("Rename saved password"),
            action=_("Rename"),
            caption=_("Name"),
            hint=lambda entry: _("Rename \"{name}\". Other fields stay the same.").format(name=entry.name),
            clean=clean_name,
            apply=rename_entry,
            unchanged=lambda entry: _("{name} already uses that name.").format(name=entry.name),
            failed=_("Could not rename that entry."),
            done=lambda entry: _("Renamed to {name}.").format(name=entry.name),
        ))

    def on_set_category(self, item: SavedPassword) -> None:
        """Set or clear category on a Saved row without opening Edit."""
        self._edit_field(item, FieldEdit(
            field="category",
            title=_("Category"),
            action=_("Save"),
            caption=_("Category"),
            hint=lambda entry: _(
                "Category for \"{name}\". Pick a preset or type your own. Leave blank to "
                "clear. Other fields stay the same."
            ).format(name=entry.name),
            clean=clean_category,
            apply=set_entry_category,
            unchanged=lambda entry: (
                _("{name} already uses that category.") if entry.category else _("{name} has no category.")
            ).format(name=entry.name),
            failed=_("Could not update that category."),
            done=lambda entry: (
                _("Set category on {name} to {category}.").format(name=entry.name, category=entry.category)
                if entry.category
                else _("Cleared category on {name}.").format(name=entry.name)
            ),
            presets=category_choices(self.saved),
        ))

    def on_set_username(self, item: SavedPassword) -> None:
        """Set or clear username on a Saved row without opening Edit."""
        self._edit_field(item, FieldEdit(
            field="username",
            title=_("Username"),
            action=_("Save"),
            caption=_("Username"),
            hint=lambda entry: _("Username for \"{name}\". Leave blank to clear. Other fields stay the same.").format(
                name=entry.name
            ),
            clean=clean_username,
            apply=set_entry_username,
            unchanged=lambda entry: (
                _("{name} already uses that username.") if entry.username else _("{name} has no username.")
            ).format(name=entry.name),
            failed=_("Could not update that username."),
            done=lambda entry: (
                _("Set username on {name} to {username}.").format(name=entry.name, username=entry.username)
                if entry.username
                else _("Cleared username on {name}.").format(name=entry.name)
            ),
        ))

    def on_set_url(self, item: SavedPassword) -> None:
        """Set or clear website URL on a Saved row without opening Edit."""
        self._edit_field(item, FieldEdit(
            field="url",
            title=_("Website URL"),
            action=_("Save"),
            caption=_("URL"),
            hint=lambda entry: _("Website for \"{name}\". Leave blank to clear. Other fields stay the same.").format(
                name=entry.name
            ),
            clean=clean_url,
            apply=set_entry_url,
            unchanged=lambda entry: (
                _("{name} already uses that URL.") if entry.url else _("{name} has no URL.")
            ).format(name=entry.name),
            failed=_("Could not update that URL."),
            done=lambda entry: (
                _("Set URL on {name}.") if entry.url else _("Cleared URL on {name}.")
            ).format(name=entry.name),
            placeholder="https://example.com",
        ))

    def on_set_notes(self, item: SavedPassword) -> None:
        """Set or clear notes on a Saved row without opening Edit."""
        self._edit_field(item, FieldEdit(
            field="notes",
            title=_("Notes"),
            action=_("Save"),
            caption=_("Notes"),
            hint=lambda entry: _(
                "Notes for \"{name}\". Leave blank to clear. Notes do not reveal the "
                "password. Other fields stay the same."
            ).format(name=entry.name),
            clean=clean_notes,
            apply=set_entry_notes,
            unchanged=lambda entry: (
                _("{name} already uses those notes.") if entry.notes else _("{name} has no notes.")
            ).format(name=entry.name),
            failed=_("Could not update those notes."),
            done=lambda entry: (
                _("Updated notes on {name}.") if entry.notes else _("Cleared notes on {name}.")
            ).format(name=entry.name),
            multiline=True,
        ))

    def _edit_field(self, item: SavedPassword, spec: FieldEdit) -> None:
        """Change one field on a Saved row without opening Edit."""
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        value = self._field_dialog(current, spec)
        if value is None:
            return
        if value == getattr(current, spec.field):
            self._say(spec.unchanged(current))
            return
        try:
            updated = spec.apply(self.saved, current, value)
            self._commit_vault(updated)
        except ValueError as exc:
            self._say(str(exc))
            return
        except OSError:
            self._say(spec.failed)
            return
        new_name = value if spec.field == "name" else current.name
        stamped = next(entry for entry in updated if entry.name == new_name)
        if current.name in self.revealed_names and stamped.name != current.name:
            self.revealed_names.discard(current.name)
            self.revealed_names.add(stamped.name)
        self.saved = updated
        self._say(spec.done(stamped))
        if self.section == "saved":
            self._refresh_saved_rows()
        elif self.section == "dashboard":
            self._refresh_dashboard()

    def _field_dialog(self, item: SavedPassword, spec: FieldEdit) -> str | None:
        """Ask for one field's new value. None means Cancel."""
        gtk = self.gtk
        dialog = gtk.Dialog(title=spec.title, transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(spec.action, gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.set_spacing(8)
        for setter in (
            content.set_margin_top,
            content.set_margin_bottom,
            content.set_margin_start,
            content.set_margin_end,
        ):
            setter(16)
        hint = gtk.Label(label=spec.hint(item), xalign=0)
        hint.set_line_wrap(True)
        hint.get_style_context().add_class("hint")
        content.pack_start(hint, False, False, 0)
        caption = gtk.Label(label=spec.caption, xalign=0)
        content.pack_start(caption, False, False, 0)
        current = getattr(item, spec.field)
        if spec.multiline:
            view = gtk.TextView()
            view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
            view.get_buffer().set_text(current)
            view.set_size_request(-1, 96)
            label_control(caption, view)
            content.pack_start(view, False, False, 0)
            control = view

            def read() -> str:
                buffer = view.get_buffer()
                return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        else:
            entry = gtk.Entry()
            entry.set_text(current)
            entry.set_activates_default(True)
            label_control(caption, entry)
            if spec.placeholder:
                entry.set_placeholder_text(spec.placeholder)
            content.pack_start(entry, False, False, 0)
            control = entry
            read = entry.get_text
        if spec.presets:
            presets = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=6)
            presets.set_homogeneous(False)
            for label in spec.presets:
                chip = gtk.Button(label=label)
                chip.get_style_context().add_class("secondary")
                chip.connect("clicked", lambda *_args, chosen=label: entry.set_text(chosen))
                presets.pack_start(chip, False, False, 0)
            scroller = gtk.ScrolledWindow()
            scroller.set_policy(gtk.PolicyType.AUTOMATIC, gtk.PolicyType.NEVER)
            scroller.add(presets)
            content.pack_start(scroller, False, False, 0)
        problem = gtk.Label(label="", xalign=0)
        problem.set_line_wrap(True)
        problem.get_style_context().add_class("danger")
        content.pack_start(problem, False, False, 0)
        dialog.show_all()
        control.grab_focus()
        if not spec.multiline:
            entry.select_region(0, -1)
        while True:
            response = dialog.run()
            if response != gtk.ResponseType.OK:
                dialog.destroy()
                return None
            try:
                value = spec.clean(read())
            except ValueError as exc:
                problem.set_text(str(exc))
                problem.show()
                continue
            dialog.destroy()
            return value

    def _confirm_breach_check(self, *, one: bool) -> bool:
        gtk = self.gtk
        title = _("Check one password for breaches?") if one else _("Check saved passwords for breaches?")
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
            self.status.set_text(_("Unlock saved passwords before checking for breaches."))
            return
        if self._breach_check_running:
            self.status.set_text(_("A breach check is already running."))
            return
        active = active_saved_entries(self.saved)
        if not active:
            self.status.set_text(_("Nothing saved to check yet."))
            return
        if not self._confirm_breach_check(one=False):
            return
        passwords = [item.password for item in active]
        self._start_breach_check(passwords)

    def on_check_breach_one(self, item: SavedPassword) -> None:
        self._note_activity()
        if self.vault_key is None:
            self.status.set_text(_("Unlock saved passwords before checking for breaches."))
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
            for item in active_saved_entries(self.saved)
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
            self.status.set_text(_("Saved passwords are locked."))
            return
        if not self._confirm_replace_password(item):
            return
        old_digest = password_sha1_hex(item.password)
        fresh = strong_replacement_password()
        try:
            updated = replace_entry_password(self.saved, item, fresh)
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
            self.status.set_text(_("Saved passwords are locked."))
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
        if self.vault_key is None:
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == item.name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        try:
            updated = restore_entry_password(self.saved, current, index)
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
            if self.preferences.confirm_before_reveal and not self._confirm_reveal(name):
                return
            self.revealed_names.add(name)
        self._refresh_saved_rows()

    def _confirm_reveal(self, name: str) -> bool:
        gtk = self.gtk
        dialog = gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=gtk.MessageType.QUESTION,
            buttons=gtk.ButtonsType.OK_CANCEL,
            text=_("Show this password?"),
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
            self.status.set_text(_("Saved passwords are locked."))
            return
        current = next((entry for entry in self.saved if entry.name == name), None)
        if current is None:
            self.status.set_text(_("That saved password is gone."))
            return
        if not self._confirm_remove(name):
            return
        try:
            updated = remove_entry(self.saved, current)
            self._commit_vault(updated)
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not remove the saved password."))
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
            self.status.set_text(_("Saved passwords are locked."))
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
        dialog = gtk.Dialog(title=_("Remove saved password"), transient_for=self.window, modal=True)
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
            self.status.set_text(_("Saved passwords are locked."))
            return
        edited = self._edit_entry_dialog(item)
        if edited is None:
            return
        if edited.password != item.password:
            edited = with_changed_password(
                replace(
                    item,
                    name=edited.name,
                    username=edited.username,
                    url=edited.url,
                    notes=edited.notes,
                    category=edited.category,
                    favorite=edited.favorite,
                    archived=edited.archived,
                    last_used=edited.last_used,
                    extras=dict(edited.extras),
                ),
                edited.password,
            )
        try:
            updated = upsert_entry(self.saved, edited, previous_name=item.name)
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
        title: str = _("Edit saved password"),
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
        totp_entry = field(_("Two-factor key (TOTP)"), entry_totp_text(item), password=True)
        totp_entry.set_max_length(MAX_TOTP_LENGTH)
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
        for label in DEFAULT_CATEGORIES:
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
                if require_password and not raw_password.strip():
                    raise ValueError(_("Enter a password to save."))
                extras = dict(item.extras)
                totp_text = clean_totp(totp_entry.get_text())
                if totp_text:
                    extras[TOTP_KEY] = totp_text
                else:
                    extras.pop(TOTP_KEY, None)
                edited = SavedPassword(
                    clean_name(name_entry.get_text()),
                    _password_line(raw_password),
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
                problem.set_text(_("Another saved password already uses that name."))
                continue
            dialog.destroy()
            return edited
