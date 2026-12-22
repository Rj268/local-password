"""The Checkup page: password health, getting set up, and the security checkup."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import store_package
import vault_checkup
from i18n import _
from ui_common import set_accessible_name
from vault_entries import display_date, last_used_label, recently_used_entries, vault_summary_text
from vault_health import HealthIndex, password_health_summary
from vault_model import active_saved_entries
from vault_store import vault_path


class DashboardPage:
    """The Dashboard page: vault health at a glance.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _build_dashboard(self, page) -> None:
        gtk = self.gtk
        self.dashboard_welcome = gtk.Label(label=_("Welcome to Local Password"), xalign=0)
        self.dashboard_welcome.get_style_context().add_class("section-title")
        page.pack_start(self.dashboard_welcome, False, False, 0)

        self.dashboard_lede = gtk.Label(label="", xalign=0)
        self.dashboard_lede.set_line_wrap(True)
        self.dashboard_lede.get_style_context().add_class("lede")
        page.pack_start(self.dashboard_lede, False, False, 0)

        # Password health, with one way to act on it: the Vault filtered to what needs a look.
        self.dashboard_health = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        self.dashboard_health.get_style_context().add_class("health-summary")
        self.dashboard_health.set_no_show_all(True)
        self.dashboard_health_text = gtk.Label(label="", xalign=0)
        self.dashboard_health_text.set_line_wrap(True)
        self.dashboard_health_text.set_hexpand(True)
        self.dashboard_health.pack_start(self.dashboard_health_text, True, True, 0)
        self.dashboard_review = gtk.Button(label=_("Review in Vault"))
        self.dashboard_review.get_style_context().add_class("primary")
        self.dashboard_review.set_valign(gtk.Align.CENTER)
        self.dashboard_review.connect("clicked", self._on_review_in_vault)
        self.dashboard_health.pack_end(self.dashboard_review, False, False, 0)
        page.pack_start(self.dashboard_health, False, False, 0)

        # First steps, shown only while the vault is empty. The side strip covers the rest.
        starters = gtk.FlowBox()
        starters.set_selection_mode(gtk.SelectionMode.NONE)
        starters.set_column_spacing(8)
        starters.set_row_spacing(8)
        starters.set_homogeneous(False)
        starters.set_max_children_per_line(4)
        starters.set_no_show_all(True)
        self.dashboard_generate = gtk.Button(label=_("Generate password"))
        self.dashboard_generate.get_style_context().add_class("primary")
        self.dashboard_generate.set_no_show_all(True)
        self.dashboard_generate.connect("clicked", lambda *_: self.show_section("generate"))
        self.dashboard_add = gtk.Button(label=_("Add password"))
        self.dashboard_add.get_style_context().add_class("secondary")
        self.dashboard_add.set_no_show_all(True)
        self.dashboard_add.connect("clicked", self.on_add_password)
        self.dashboard_import = gtk.Button(label=_("Import passwords"))
        self.dashboard_import.get_style_context().add_class("secondary")
        self.dashboard_import.set_no_show_all(True)
        # The Vault page shows how to export from another password manager next to its Import button.
        self.dashboard_import.connect("clicked", lambda *_: self.show_section("saved"))
        self.dashboard_join = gtk.Button(label=_("Join my other devices"))
        self.dashboard_join.get_style_context().add_class("secondary")
        self.dashboard_join.set_no_show_all(True)
        self.dashboard_join.set_tooltip_text(
            _("Already use Local Password on another device that syncs through a folder? "
              "Get the same vault here.")
        )
        self.dashboard_join.connect("clicked", self.on_join_devices)
        self.dashboard_starters = (self.dashboard_generate, self.dashboard_add, self.dashboard_import, self.dashboard_join)
        for button in self.dashboard_starters:
            starters.add(button)
            # A hidden button leaves no gap: its FlowBox slot follows it.
            slot = button.get_parent()
            slot.set_no_show_all(True)
            button.connect("show", lambda _b, cell=slot: cell.show())
            button.connect("hide", lambda _b, cell=slot: cell.hide())
        page.pack_start(starters, False, False, 0)

        def follow_buttons(*_args) -> None:
            starters.set_visible(any(button.get_visible() for button in self.dashboard_starters))

        for button in self.dashboard_starters:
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
            (vault_checkup.STEP_AUTOFILL, _("Fill passwords in Safari and other apps"),
             _("macOS asks you once to let Local Password fill. You approve each login here."),
             _("Turn on"), self.turn_on_system_autofill),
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
            autofill_on=self.system_autofill_on,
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
                label.set_text(("✓  " if finished else "○  ") + title)
                # Screen readers hear the words, not the mark.
                set_accessible_name(
                    label, (_("Done: {step}") if finished else _("To do: {step}")).format(step=title)
                )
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

    def _on_review_in_vault(self, *_args) -> None:
        self.show_section("saved")
        self.needs_attention_only.set_active(True)

    def _refresh_dashboard(self) -> None:
        gtk = self.gtk
        for child in list(self.dashboard_recent.get_children()):
            self.dashboard_recent.remove(child)
        for button in self.dashboard_starters:
            button.hide()
        self.dashboard_health.hide()
        if self.locked and self.vault_key is None:
            self.dashboard_welcome.set_text(_("Your vault is locked"))
            self.dashboard_lede.set_text(
                _("Unlock with the button at the bottom left. Create still works while the vault stays locked.")
            )
            self.dashboard_recent_label.hide()
            self.dashboard_empty.hide()
            self.dashboard_recent.hide()
            self.setup_card.hide()
            self.checkup_card.hide()
            return
        active = active_saved_entries(self.saved)
        count = len(active)
        if count == 0:
            self.dashboard_welcome.set_text(_("Welcome to Local Password"))
            self.dashboard_lede.set_text(
                _("Generate a strong password, save it under a name, and keep the vault locked "
                "when you step away. Everything stays on this computer.")
            )
            self.dashboard_empty.set_text(
                _("No passwords are saved yet. Generate one, Add password for an account "
                "you already have, or Import passwords from another password manager's CSV export. "
                "A passphrase will lock the vault.")
            )
            self.dashboard_empty.show()
            self.dashboard_generate.show()
            self.dashboard_add.show()
            self.dashboard_import.show()
            self.dashboard_join.set_visible(not vault_path().is_file())
            self.dashboard_recent_label.hide()
            self.dashboard_recent.hide()
            self.setup_card.hide()
            self.checkup_card.hide()
            return
        weak_count, reuse_count, stale_count, breached_count, attention_count = (
            password_health_summary(self.saved, breach_counts=self.breach_counts)
        )
        self._refresh_setup_and_checkup(weak_count, reuse_count)
        self.dashboard_welcome.set_text(_("Checkup"))
        self.dashboard_lede.set_text(_("Worked out on this computer from your vault. Nothing is sent anywhere."))
        self.dashboard_health_text.set_text(
            vault_summary_text(
                count,
                archived=len(self.saved) - count,
                weak=weak_count,
                reuse=reuse_count,
                stale=stale_count,
                breached=breached_count,
            )
        )
        # The box is no-show-all, so its children are shown one by one.
        self.dashboard_health_text.show()
        self.dashboard_review.set_visible(bool(attention_count))
        self.dashboard_health.show()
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
            changed = display_date(item.modified) or display_date(item.created)
            if item.last_used or not changed:
                when_text = last_used_label(item)
            else:
                when_text = _("Changed {changed}").format(changed=changed)
            when = gtk.Label(label=when_text, xalign=0)
            when.get_style_context().add_class("hint")
            text.pack_start(when, False, False, 0)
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
                badge = None
            row.pack_start(text, True, True, 0)
            if badge is not None:
                row.pack_start(badge, False, False, 0)
            self.dashboard_recent.pack_start(row, False, False, 0)
        self.dashboard_recent.show_all()
