"""The Dashboard page: vault health at a glance."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import store_package
import vault_checkup
from i18n import _, ngettext
from vault_entries import entry_dates_label, last_used_label, recently_used_entries
from vault_health import HealthIndex, password_health_summary
from vault_model import active_saved_entries
from vault_store import vault_path


class DashboardPage:
    """The Dashboard page: vault health at a glance.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _build_dashboard(self, page) -> None:
        gtk = self.gtk
        eyebrow = gtk.Label(label=_("ON THIS COMPUTER"), xalign=0)
        eyebrow.get_style_context().add_class("eyebrow")
        page.pack_start(eyebrow, False, False, 0)

        self.dashboard_welcome = gtk.Label(label=_("Welcome to Local Password"), xalign=0)
        self.dashboard_welcome.get_style_context().add_class("section-title")
        page.pack_start(self.dashboard_welcome, False, False, 0)

        self.dashboard_lede = gtk.Label(
            label=(
                _("Generate a strong password, save it under a name, and keep the vault locked "
                "when you step away. Everything stays on this computer.")
            ),
            xalign=0,
        )
        self.dashboard_lede.set_line_wrap(True)
        self.dashboard_lede.get_style_context().add_class("lede")
        page.pack_start(self.dashboard_lede, False, False, 0)

        stats = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        stats.set_homogeneous(True)
        saved_card, saved_inner = self._card()
        saved_card.get_style_context().remove_class("card")
        saved_card.get_style_context().add_class("entry-card")
        self.dashboard_count = gtk.Label(label="0", xalign=0)
        self.dashboard_count.get_style_context().add_class("stat-value")
        saved_caption = gtk.Label(label=_("Logins"), xalign=0)
        saved_caption.get_style_context().add_class("stat-label")
        saved_inner.pack_start(self.dashboard_count, False, False, 0)
        saved_inner.pack_start(saved_caption, False, False, 0)
        stats.pack_start(saved_card, True, True, 0)

        favorite_card, favorite_inner = self._card()
        favorite_card.get_style_context().remove_class("card")
        favorite_card.get_style_context().add_class("entry-card")
        self.dashboard_favorites = gtk.Label(label="0", xalign=0)
        self.dashboard_favorites.get_style_context().add_class("stat-value")
        favorite_caption = gtk.Label(label=_("Favorites"), xalign=0)
        favorite_caption.get_style_context().add_class("stat-label")
        favorite_inner.pack_start(self.dashboard_favorites, False, False, 0)
        favorite_inner.pack_start(favorite_caption, False, False, 0)
        stats.pack_start(favorite_card, True, True, 0)

        status_card, status_inner = self._card()
        status_card.get_style_context().remove_class("card")
        status_card.get_style_context().add_class("entry-card")
        self.dashboard_lock_value = gtk.Label(label=_("No vault"), xalign=0)
        self.dashboard_lock_value.get_style_context().add_class("stat-value")
        lock_caption = gtk.Label(label=_("Vault status"), xalign=0)
        lock_caption.get_style_context().add_class("stat-label")
        status_inner.pack_start(self.dashboard_lock_value, False, False, 0)
        status_inner.pack_start(lock_caption, False, False, 0)
        stats.pack_start(status_card, True, True, 0)
        self.dashboard_stats = stats
        page.pack_start(stats, False, False, 0)

        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        self.dashboard_generate = gtk.Button(label=_("Generate password"))
        self.dashboard_generate.get_style_context().add_class("primary")
        self.dashboard_generate.connect("clicked", lambda *_: self.show_section("generate"))
        self.dashboard_add = gtk.Button(label=_("Add password"))
        self.dashboard_add.get_style_context().add_class("secondary")
        self.dashboard_add.connect("clicked", self.on_add_password)
        self.dashboard_open_saved = gtk.Button(label=_("Open Vault"))
        self.dashboard_open_saved.get_style_context().add_class("secondary")
        self.dashboard_open_saved.connect("clicked", lambda *_: self.show_section("saved"))
        actions.pack_start(self.dashboard_generate, False, False, 0)
        actions.pack_start(self.dashboard_add, False, False, 0)
        actions.pack_start(self.dashboard_open_saved, False, False, 0)
        page.pack_start(actions, False, False, 0)
        # Getting-started buttons sit on their own row so the page fits a small laptop screen.
        starters = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        starters.set_no_show_all(True)
        self.dashboard_import = gtk.Button(label=_("Import passwords"))
        self.dashboard_import.get_style_context().add_class("secondary")
        self.dashboard_import.set_no_show_all(True)
        # The Vault page shows how to export from another password manager next to its Import button.
        self.dashboard_import.connect("clicked", lambda *_: self.show_section("saved"))
        starters.pack_start(self.dashboard_import, False, False, 0)
        self.dashboard_join = gtk.Button(label=_("Join my other devices"))
        self.dashboard_join.get_style_context().add_class("secondary")
        self.dashboard_join.set_no_show_all(True)
        self.dashboard_join.set_tooltip_text(
            _("Already use Local Password on another device that syncs through a folder? "
              "Get the same vault here.")
        )
        self.dashboard_join.connect("clicked", self.on_join_devices)
        starters.pack_start(self.dashboard_join, False, False, 0)
        page.pack_start(starters, False, False, 0)

        def follow_buttons(*_args) -> None:
            starters.set_visible(self.dashboard_import.get_visible() or self.dashboard_join.get_visible())

        for button in (self.dashboard_import, self.dashboard_join):
            button.connect("show", follow_buttons)
            button.connect("hide", follow_buttons)

        self._build_setup_card(page)
        self._build_checkup_card(page)

        self.dashboard_recent_label = gtk.Label(label=_("Recently used"), xalign=0)
        self.dashboard_recent_label.get_style_context().add_class("eyebrow")
        page.pack_start(self.dashboard_recent_label, False, False, 0)
        self.dashboard_recent = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(self.dashboard_recent, False, False, 0)
        self.dashboard_empty = gtk.Label(
            label=(
                _("No passwords are saved yet. Open Generate, create one, give it a name, "
                "then Save. A passphrase will lock the vault.")
            ),
            xalign=0,
        )
        self.dashboard_empty.set_line_wrap(True)
        self.dashboard_empty.get_style_context().add_class("hint")
        page.pack_start(self.dashboard_empty, False, False, 0)

    def _dashboard_card(self, page, title: str):
        card, inner = self._card()
        card.set_vexpand(False)
        inner.set_spacing(8)
        heading = self.gtk.Label(label=title, xalign=0)
        heading.get_style_context().add_class("eyebrow")
        inner.pack_start(heading, False, False, 0)
        card.set_no_show_all(True)
        page.pack_start(card, False, False, 0)
        return card, inner

    def _build_setup_card(self, page) -> None:
        """Get set up: the three steps worth doing after the first save, until done or hidden."""
        gtk = self.gtk
        self.setup_card, inner = self._dashboard_card(page, _("Get set up"))
        self.setup_progress = gtk.Label(label="", xalign=0)
        inner.pack_start(self.setup_progress, False, False, 0)
        self.setup_rows: dict[str, tuple] = {}
        self.setup_row_boxes: dict[str, object] = {}
        steps = (
            (vault_checkup.STEP_RECOVERY_KEY, _("Write down the recovery key"),
             _("Done when the vault was created. Keep the key somewhere safe, away from this computer."),
             None, None),
            (vault_checkup.STEP_COPY, _("Keep a copy off this computer"),
             _("Export the vault or choose a sync folder, so a lost or broken computer does not lose it."),
             _("Open Settings"), lambda *_: self.show_section("settings")),
            (vault_checkup.STEP_UPDATES, _("Check for updates once a week"),
             _("Asks GitHub whether a newer version exists. Nothing about your vault is sent."),
             _("Turn on"), self._on_setup_updates),
        )
        for key, title, hint, action, handler in steps:
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=10)
            text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
            label = gtk.Label(label="", xalign=0)
            label.set_line_wrap(True)
            detail = gtk.Label(label=hint, xalign=0)
            detail.set_line_wrap(True)
            detail.get_style_context().add_class("hint")
            text.pack_start(label, False, False, 0)
            text.pack_start(detail, False, False, 0)
            row.pack_start(text, True, True, 0)
            button = None
            if action is not None:
                button = gtk.Button(label=action)
                button.get_style_context().add_class("secondary")
                button.set_valign(gtk.Align.CENTER)
                button.connect("clicked", handler)
                row.pack_end(button, False, False, 0)
            inner.pack_start(row, False, False, 0)
            self.setup_rows[key] = (title, label, button)
            self.setup_row_boxes[key] = row
        hide = gtk.Button(label=_("Hide"))
        hide.get_style_context().add_class("secondary")
        hide.set_halign(gtk.Align.START)
        hide.connect("clicked", self._on_hide_setup)
        inner.pack_start(hide, False, False, 0)

    def _build_checkup_card(self, page) -> None:
        """Security checkup: worked out on this computer from what the app already knows."""
        self.checkup_card, inner = self._dashboard_card(page, _("Security checkup"))
        self.checkup_labels = []
        for _index in range(4):
            label = self.gtk.Label(label="", xalign=0)
            label.set_line_wrap(True)
            inner.pack_start(label, False, False, 0)
            self.checkup_labels.append(label)

    def _on_setup_updates(self, *_args) -> None:
        # The Settings switch saves the choice and keeps both places in step.
        self.weekly_updates_switch.set_active(True)
        self._refresh_dashboard()

    def _on_hide_setup(self, *_args) -> None:
        self.preferences = replace(self.preferences, setup_hidden=True)
        self._persist_preferences()
        self.setup_card.hide()

    def _note_copy_left_computer(self) -> None:
        """Remember today as the day the vault last left this computer (export or sync)."""
        stamp = vault_checkup.copy_recorded(self.preferences.last_copy, date.today())
        if stamp is None:
            return
        self.preferences = replace(self.preferences, last_copy=stamp)
        self._persist_preferences()

    def _refresh_setup_and_checkup(self, weak: int, reused: int) -> None:
        sync_on = bool(self.folder_settings.folder)
        steps = vault_checkup.setup_steps(
            has_recovery_key=self.vault_key is None or bool(self.vault_key.recovery_wrap),
            last_copy=self.preferences.last_copy,
            sync_on=sync_on,
            updates_on=self.preferences.check_updates_weekly,
            store_updates=store_package.running_from_store(),
        )
        done = sum(1 for _key, finished in steps if finished)
        if done == len(steps) or self.preferences.setup_hidden:
            self.setup_card.hide()
        else:
            self.setup_progress.set_text(
                _("{done} of {total} done").format(done=done, total=len(steps))
            )
            # The card itself is no-show-all, so it stays hidden through the page's show_all.
            self.setup_card.get_children()[0].show_all()
            shown = {key for key, _finished in steps}
            for key, row in self.setup_row_boxes.items():
                row.set_visible(key in shown)
            for key, finished in steps:
                title, label, button = self.setup_rows[key]
                # The mark is part of the text so screen readers say whether the step is done.
                label.set_text((_("Done: {step}") if finished else _("To do: {step}")).format(step=title))
                if button is not None:
                    button.set_visible(not finished)
            self.setup_card.show()
        lines = vault_checkup.checkup_lines(
            last_copy=self.preferences.last_copy, sync_on=sync_on, weak=weak, reused=reused, today=date.today(),
            passkeys=vault_checkup.passkey_counts(self.saved),
        )
        for label, line in zip(self.checkup_labels, lines, strict=True):
            label.set_text(line.text)
            context = label.get_style_context()
            if line.needs_attention:
                context.add_class("danger")
            else:
                context.remove_class("danger")
        self.checkup_card.get_children()[0].show_all()
        self.checkup_card.show()

    def _refresh_dashboard(self) -> None:
        gtk = self.gtk
        for child in list(self.dashboard_recent.get_children()):
            self.dashboard_recent.remove(child)
        if self.locked and self.vault_key is None:
            self.dashboard_welcome.set_text(_("Your vault is locked"))
            self.dashboard_lede.set_text(
                _("Unlock from the header. Generate still works while the vault stays locked.")
            )
            # One unlock path (header). Hide empty stats and the extra unlock CTA.
            self.dashboard_stats.hide()
            self.dashboard_open_saved.hide()
            self.dashboard_import.hide()
            self.dashboard_join.hide()
            self.dashboard_recent_label.hide()
            self.dashboard_empty.hide()
            self.dashboard_recent.hide()
            self.setup_card.hide()
            self.checkup_card.hide()
            return
        self.dashboard_stats.show()
        self.dashboard_open_saved.show()
        active = active_saved_entries(self.saved)
        count = len(active)
        favorites = sum(1 for item in active if item.favorite)
        self.dashboard_count.set_text(str(count))
        self.dashboard_favorites.set_text(str(favorites))
        if count == 0:
            self.dashboard_welcome.set_text(_("Welcome to Local Password"))
            self.dashboard_lede.set_text(
                _("Generate a strong password, save it under a name, and keep the vault locked "
                "when you step away. Everything stays on this computer.")
            )
            self.dashboard_lock_value.set_text(_("No vault") if not vault_path().is_file() else _("Empty"))
            self.dashboard_empty.set_text(
                _("No passwords are saved yet. Generate one, Add password for an account "
                "you already have, or Import passwords from another password manager's CSV export. "
                "A passphrase will lock the vault.")
            )
            self.dashboard_empty.show()
            self.dashboard_import.show()
            self.dashboard_join.set_visible(not vault_path().is_file())
            self.dashboard_recent_label.hide()
            self.dashboard_recent.hide()
            self.setup_card.hide()
            self.checkup_card.hide()
            return
        self.dashboard_import.hide()
        self.dashboard_join.hide()
        weak_count, reuse_count, stale_count, breached_count, attention_count = (
            password_health_summary(self.saved, breach_counts=self.breach_counts)
        )
        self._refresh_setup_and_checkup(weak_count, reuse_count)
        self.dashboard_welcome.set_text(_("Ready when you are"))
        if attention_count:
            parts = []
            if weak_count:
                parts.append(
                    ngettext("{weak_count} weak password", "{weak_count} weak passwords", weak_count).format(
                        weak_count=weak_count
                    )
                )
            if reuse_count:
                parts.append(
                    ngettext("{reuse_count} reused password", "{reuse_count} reused passwords", reuse_count).format(
                        reuse_count=reuse_count
                    )
                )
            if stale_count:
                parts.append(
                    ngettext("{stale_count} stale password", "{stale_count} stale passwords", stale_count).format(
                        stale_count=stale_count
                    )
                )
            if breached_count:
                parts.append(
                    _("{breached_count} found in known breaches").format(breached_count=breached_count)
                )
            detail = (
                _(" and ").join(parts)
                if parts
                else _("{attention_count} needing attention").format(attention_count=attention_count)
            )
            self.dashboard_lede.set_text(
                ngettext(
                    "Open Vault to review health. {detail} needs attention.",
                    "Open Vault to review health. {detail} need attention.",
                    attention_count,
                ).format(detail=detail)
            )
        else:
            self.dashboard_lede.set_text(
                _("Open Vault to copy a password or username, or Generate to make another. "
                "Your logins look strong, unique, and recently changed.")
            )
        self.dashboard_lock_value.set_text(_("Unlocked"))
        self.dashboard_empty.hide()
        self.dashboard_recent_label.show()
        self.dashboard_recent.show()
        if any(item.last_used for item in self.saved):
            self.dashboard_recent_label.set_text(_("Recently used"))
        else:
            self.dashboard_recent_label.set_text(_("Recently changed"))
        health = HealthIndex(self.saved, breach_counts=self.breach_counts)
        for item in recently_used_entries(self.saved, 5):
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("entry-card")
            for setter in (
                row.set_margin_top,
                row.set_margin_bottom,
                row.set_margin_start,
                row.set_margin_end,
            ):
                setter(10)
            text = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=2)
            text.set_hexpand(True)
            name = gtk.Label(label=item.name, xalign=0)
            name.get_style_context().add_class("saved-name")
            text.pack_start(name, False, False, 0)
            dates = entry_dates_label(item)
            if dates:
                when = gtk.Label(label=dates, xalign=0)
                when.get_style_context().add_class("hint")
                text.pack_start(when, False, False, 0)
            used = gtk.Label(label=last_used_label(item), xalign=0)
            used.get_style_context().add_class("hint")
            text.pack_start(used, False, False, 0)
            if health.breach_count(item) > 0:
                badge = gtk.Label(label=_("Breached"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.is_weak(item):
                badge = gtk.Label(label=_("Weak"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.reused_with(item):
                badge = gtk.Label(label=_("Reused"), xalign=1)
                badge.get_style_context().add_class("danger")
            elif health.is_stale(item):
                badge = gtk.Label(label=_("Stale"), xalign=1)
                badge.get_style_context().add_class("danger")
            else:
                badge = gtk.Label(label="••••••••", xalign=1)
                badge.get_style_context().add_class("hint")
            row.pack_start(text, True, True, 0)
            row.pack_start(badge, False, False, 0)
            self.dashboard_recent.pack_start(row, False, False, 0)
        self.dashboard_recent.show_all()
