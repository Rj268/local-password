"""The Generate page: options, the result, and saving it."""

from __future__ import annotations

import random_password_generator as generator
from generation import Generated, generate
from i18n import _
from ui_common import chip_label, label_control, set_accessible_name
from vault_health import entry_strength_bits, tier_label
from vault_model import MAX_NAME_LENGTH, clean_name, name_key
from vault_store import remember_named


class GeneratorPage:
    """The Generate page: options, the result, and saving it.

    A part of PasswordWindow: its methods use the window's widgets and state through self.
    """

    def _build_controls(self, controls) -> None:
        gtk = self.gtk
        heading = gtk.Label(label=_("Generator options"), xalign=0)
        heading.get_style_context().add_class("card-title")
        controls.pack_start(heading, False, False, 0)
        mode_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        mode_row.set_homogeneous(True)
        self.mode_characters = gtk.Button(label=_("Characters"))
        self.mode_words = gtk.Button(label=_("Words"))
        for button in (self.mode_characters, self.mode_words):
            button.get_style_context().add_class("mode")
            mode_row.pack_start(button, True, True, 0)
        self.mode_characters.connect("clicked", lambda *_: self.set_mode("characters"))
        self.mode_words.connect("clicked", lambda *_: self.set_mode("passphrase"))
        controls.pack_start(mode_row, False, False, 0)

        self.character_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        controls.pack_start(self.character_box, False, False, 0)
        self.length = gtk.SpinButton.new_with_range(
            generator.MIN_PASSWORD_LENGTH, generator.MAX_PASSWORD_LENGTH, 1
        )
        self.length.set_value(16)
        self.length.set_numeric(True)
        self.character_box.pack_start(self._labeled(_("Password length"), self.length), False, False, 0)

        self.length_scale = gtk.Scale.new_with_range(
            gtk.Orientation.HORIZONTAL,
            generator.MIN_PASSWORD_LENGTH, generator.MAX_PASSWORD_LENGTH, 1,
        )
        self.length_scale.set_adjustment(self.length.get_adjustment())
        self.length_scale.set_draw_value(False)
        set_accessible_name(self.length_scale, _("Password length"))
        self.character_box.pack_start(self.length_scale, False, False, 0)
        self.uppercase = self._switch_row(self.character_box, _("Uppercase (A–Z)"), True)
        self.lowercase = self._switch_row(self.character_box, _("Lowercase (a–z)"), True)
        self.digits = self._switch_row(self.character_box, _("Numbers (0–9)"), True)
        self.symbols = self._switch_row(self.character_box, _("Symbols"), True)
        self.ambiguous = self._switch_row(
            self.character_box, _("Exclude ambiguous characters"), False
        )
        exclude_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        exclude_label = gtk.Label(label=_("Also exclude"), xalign=0)
        self.exclude_entry = gtk.Entry()
        self.exclude_entry.set_placeholder_text(_("e.g. $!@"))
        self.exclude_entry.set_max_length(generator.MAX_EXCLUDE_LENGTH)
        label_control(exclude_label, self.exclude_entry)
        exclude_hint = gtk.Label(
            label=_("Characters a site rejects. Exclude ambiguous drops 0/O/1/l lookalikes."),
            xalign=0,
        )
        exclude_hint.set_line_wrap(True)
        exclude_hint.get_style_context().add_class("hint")
        exclude_box.pack_start(exclude_label, False, False, 0)
        exclude_box.pack_start(self.exclude_entry, False, False, 0)
        exclude_box.pack_start(exclude_hint, False, False, 0)
        self.character_box.pack_start(exclude_box, False, False, 0)

        self.word_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        self.word_box.set_no_show_all(True)
        controls.pack_start(self.word_box, False, False, 0)
        self.words = gtk.SpinButton.new_with_range(
            generator.MIN_WORD_COUNT, generator.MAX_WORD_COUNT, 1
        )
        self.words.set_value(generator.DEFAULT_WORD_COUNT)
        self.words.set_numeric(True)
        self.word_box.pack_start(self._labeled(_("Words"), self.words), False, False, 0)
        sep_row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        sep_row.set_homogeneous(True)
        self.separator_buttons: dict[str, object] = {}
        for label, value in (
            (_("Space"), " "),
            (_("Hyphen"), "-"),
            (_("Underscore"), "_"),
            (_("Period"), "."),
        ):
            button = gtk.Button(label=label)
            button.get_style_context().add_class("mode")
            button.connect(
                "clicked",
                lambda *_args, chosen=value: self.set_separator(chosen),
            )
            sep_row.pack_start(button, True, True, 0)
            self.separator_buttons[value] = button
        self.separator = " "
        self.word_box.pack_start(sep_row, False, False, 0)
        self.capitalize = self._chip(_("Capitalize words"), False)
        self.capitalize.set_halign(gtk.Align.START)
        self.word_box.pack_start(self.capitalize, False, False, 0)
        word_hint = gtk.Label(
            label=_("Six words are about 78 bits; five stay under the strong line."),
            xalign=0,
        )
        word_hint.set_line_wrap(True)
        word_hint.get_style_context().add_class("hint")
        self.word_box.pack_start(word_hint, False, False, 0)
        self._style_separator_buttons()

        self.count = gtk.SpinButton.new_with_range(1, generator.MAX_PASSWORD_COUNT, 1)
        self.count.set_value(1)
        self.count.set_numeric(True)
        controls.pack_start(self._labeled(_("Number of passwords"), self.count), False, False, 0)

        self._style_mode_buttons()

    def _build_result(self, result) -> None:
        gtk = self.gtk
        heading = gtk.Label(label=_("Generated password"), xalign=0)
        heading.get_style_context().add_class("card-title")
        result.pack_start(heading, False, False, 0)
        head = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        self.strength = gtk.Label(label=_("Ready when you are"), xalign=0)
        self.strength.get_style_context().add_class("strength")
        self.strength.set_hexpand(True)
        self.bits = gtk.Label(label=_("Waiting to generate"), xalign=1)
        self.bits.get_style_context().add_class("bits")
        head.pack_start(self.strength, True, True, 0)
        head.pack_start(self.bits, False, False, 0)

        self.meter = gtk.ProgressBar()
        self.meter.set_fraction(0)
        set_accessible_name(self.meter, _("Strength meter"))
        caption = gtk.Label(
            label=_("Search-space estimate. Strong starts at about 75 bits."),
            xalign=0,
        )
        caption.set_line_wrap(True)
        caption.get_style_context().add_class("caption")

        self.note = gtk.Label(label="", xalign=0)
        self.note.set_line_wrap(True)
        self.note.get_style_context().add_class("danger")
        self.note.set_no_show_all(True)
        self.note.hide()
        result.pack_start(self.note, False, False, 0)

        self.buffer = gtk.TextBuffer()
        self.view = gtk.TextView.new_with_buffer(self.buffer)
        self.buffer.set_text(_("Your next password starts here."))
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_wrap_mode(gtk.WrapMode.WORD_CHAR)
        self.view.set_left_margin(14)
        self.view.set_right_margin(14)
        self.view.set_top_margin(14)
        self.view.set_bottom_margin(14)
        self.view.get_style_context().add_class("slab")
        set_accessible_name(self.view, _("Generated password"))
        self.view.connect("realize", lambda *_: self.view.drag_source_unset())
        scroller = gtk.ScrolledWindow()
        scroller.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(120)
        scroller.set_max_content_height(200)
        scroller.set_vexpand(False)
        scroller.add(self.view)

        name_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
        name_label = gtk.Label(label=_("Name"), xalign=0)
        self.name_entry = gtk.Entry()
        self.name_entry.set_placeholder_text(_("Email, bank, router"))
        self.name_entry.set_max_length(MAX_NAME_LENGTH)
        label_control(name_label, self.name_entry)
        self.name_entry.connect("activate", self.on_save)
        name_box.pack_start(name_label, False, False, 0)
        name_box.pack_start(self.name_entry, False, False, 0)

        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_homogeneous(True)
        self.reveal_button = gtk.Button(label=_("Show"))
        self.reveal_button.get_style_context().add_class("secondary")
        self.reveal_button.set_sensitive(False)
        self.reveal_button.connect("clicked", self.on_toggle_result_reveal)
        self.copy_button = gtk.Button(label=_("Copy"))
        self.copy_button.get_style_context().add_class("secondary")
        self.copy_button.set_sensitive(False)
        self.copy_button.connect("clicked", self.on_copy)
        self.regenerate_button = gtk.Button(label=_("Regenerate"))
        self.regenerate_button.get_style_context().add_class("secondary")
        self.regenerate_button.set_sensitive(False)
        self.regenerate_button.connect("clicked", self.on_regenerate)
        self.save_button = gtk.Button(label=_("Save to Vault"))
        self.save_button.get_style_context().add_class("secondary")
        self.save_button.set_sensitive(False)
        self.save_button.connect("clicked", self.on_save_to_vault)
        for button in (
            self.reveal_button,
            self.copy_button,
        ):
            actions.pack_start(button, True, True, 0)

        self.result_revealed = False
        self.single_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        self.single_box.set_vexpand(False)
        self.single_box.pack_start(scroller, False, False, 0)
        self.single_box.pack_start(head, False, False, 0)
        self.single_box.pack_start(self.meter, False, False, 0)
        self.single_box.pack_start(caption, False, False, 0)
        self.single_box.pack_start(actions, False, False, 0)

        result.pack_start(self.single_box, False, False, 0)

        self.batch_box = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        self.batch_scroll = gtk.ScrolledWindow()
        self.batch_scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.batch_scroll.set_vexpand(True)
        self.batch_scroll.set_min_content_height(220)
        self.batch_scroll.set_no_show_all(True)
        self.batch_scroll.hide()
        self.batch_scroll.add(self.batch_box)
        result.pack_start(self.batch_scroll, True, True, 0)
        self.generate_button = gtk.Button(label=_("Generate password"))
        self.generate_button.get_style_context().add_class("primary")
        self.generate_button.connect("clicked", self.on_generate)
        result.pack_start(self.generate_button, False, False, 0)
        result.pack_start(self.save_button, False, False, 0)
        self.batch: list[str] = []

        self.status = gtk.Label(
            label=_("Generate a password. Name it, then save it."),
            xalign=0,
        )
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("hint")
        result.pack_start(self.status, False, False, 0)

    def _chip(self, name: str, active: bool):
        button = self.gtk.ToggleButton(label=chip_label(name, active))
        button.set_active(active)
        button.get_style_context().add_class("chip")
        button.connect("toggled", lambda widget: self._paint_chip(widget, name))
        self._paint_chip(button, name)
        return button

    def _paint_chip(self, button, name: str) -> None:
        button.set_label(chip_label(name, button.get_active()))
        style = button.get_style_context()
        if button.get_active():
            style.add_class("on")
            style.remove_class("off")
        else:
            style.add_class("off")
            style.remove_class("on")

    def _style_mode_buttons(self) -> None:
        characters = self.mode == "characters"
        for button, selected in (
            (self.mode_characters, characters),
            (self.mode_words, not characters),
        ):
            set_accessible_name(button, button.get_label(), _("Selected") if selected else "")
            style = button.get_style_context()
            if selected:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def set_separator(self, separator: str) -> None:
        self.separator = separator
        self._style_separator_buttons()

    def _style_separator_buttons(self) -> None:
        for value, button in self.separator_buttons.items():
            set_accessible_name(
                button, _("{label} separator").format(label=button.get_label()), _("Selected") if value == self.separator else ""
            )
            style = button.get_style_context()
            if value == self.separator:
                style.add_class("on")
                style.remove_class("off")
            else:
                style.add_class("off")
                style.remove_class("on")

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.apply_mode()

    def apply_mode(self) -> None:
        words = self.mode == "passphrase"
        self.character_box.set_visible(not words)
        if words:
            self.word_box.set_no_show_all(False)
            self.word_box.show_all()
            self._style_separator_buttons()
        else:
            self.word_box.hide()
        self._style_mode_buttons()

    def _generate_kwargs(self) -> dict:
        return {
            "mode": self.mode,
            "length": self.length.get_value_as_int(),
            "words": self.words.get_value_as_int(),
            "count": self.count.get_value_as_int(),
            "digits": self.digits.get_active(),
            "uppercase": self.uppercase.get_active(),
            "lowercase": self.lowercase.get_active(),
            "symbols": self.symbols.get_active(),
            "exclude_ambiguous": self.ambiguous.get_active(),
            "exclude": self.exclude_entry.get_text(),
            "separator": self.separator,
            "capitalize": self.capitalize.get_active(),
        }

    def _paint_strength(self, label: str) -> None:
        strength_style = self.strength.get_style_context()
        for name in ("very-weak", "weak", "fair", "strong", "very-strong"):
            strength_style.remove_class(name)
        key = label.casefold().replace(" ", "-")
        strength_style.add_class(key)
        meter_style = self.meter.get_style_context()
        if label in ("Strong", "Very strong"):
            meter_style.remove_class("weak")
        else:
            meter_style.add_class("weak")

    def set_note(self, text: str) -> None:
        self.note.set_text(text)
        if text:
            self.note.show()
        else:
            self.note.hide()

    def on_generate(self, _button) -> None:
        try:
            result = generate(**self._generate_kwargs())
        except ValueError as exc:
            self.set_note(str(exc))
            return
        self._apply_generated(result)

    def on_regenerate(self, *_args) -> None:
        if not self.current:
            return
        kwargs = self._generate_kwargs()
        kwargs["count"] = 1
        try:
            result = generate(**kwargs)
        except ValueError as exc:
            self.set_note(str(exc))
            return
        if len(self.batch) > 1:
            # Keep the batch list; replace only when single result is showing.
            pass
        self._apply_generated(result)

    def _apply_generated(self, result: Generated) -> None:
        passwords = [line for line in result.text.splitlines() if line]
        self.batch = passwords
        self.generate_button.set_label(_("Generate another") if len(passwords) == 1 else _("Generate passwords"))
        self.save_button.set_no_show_all(len(passwords) > 1)
        self.save_button.set_visible(len(passwords) == 1)
        self.current = result.text
        self.showing_saved = False
        self.save_ready = True
        self.result_revealed = False
        self._refresh_result_display()
        if len(passwords) > 1:
            self._show_batch(passwords)
        else:
            self._show_single()
        self.strength.set_text(tier_label(result.label))
        self._paint_strength(result.label)
        self.bits.set_text(result.bits_label)
        self.meter.set_fraction(result.fraction)
        # The bar's colour and length carry the tier; screen readers get it in words.
        set_accessible_name(
            self.meter,
            _("Strength meter"),
            _("{label}, {bits}").format(label=tier_label(result.label), bits=result.bits_label),
        )
        self.set_note(result.note)
        self.copy_button.set_sensitive(True)
        self.save_button.set_sensitive(True)
        self.reveal_button.set_sensitive(True)
        self.regenerate_button.set_sensitive(True)
        if len(passwords) > 1:
            self.status.set_text(_("Name the ones you want to keep. The rest are gone when you close."))
        else:
            self.status.set_text(_("Name it, then save it. Otherwise it is gone when you close."))

    def _masked_text(self, text: str) -> str:
        return "\n".join("•" * max(len(line), 8) for line in text.splitlines())

    def _refresh_result_display(self) -> None:
        if not self.current:
            self.buffer.set_text("")
            self.reveal_button.set_label(_("Hide"))
            return
        if self.result_revealed:
            self.buffer.set_text(self.current)
            self.reveal_button.set_label(_("Hide"))
        else:
            self.buffer.set_text(self._masked_text(self.current))
            self.reveal_button.set_label(_("Show"))

    def on_toggle_result_reveal(self, *_args) -> None:
        if not self.current:
            return
        self.result_revealed = not self.result_revealed
        self._refresh_result_display()

    def _show_single(self) -> None:
        self.batch_scroll.hide()
        self.batch_scroll.set_no_show_all(True)
        self.single_box.set_no_show_all(False)
        self.single_box.show_all()

    def _show_batch(self, passwords: list[str]) -> None:
        for child in list(self.batch_box.get_children()):
            self.batch_box.remove(child)
        for index, password in enumerate(passwords):
            self.batch_box.pack_start(self._batch_row(index, password), False, False, 0)
        self.single_box.hide()
        self.single_box.set_no_show_all(True)
        self.batch_scroll.set_no_show_all(False)
        self.batch_scroll.show_all()

    def _batch_row(self, index: int, password: str):
        gtk = self.gtk
        row = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        row.get_style_context().add_class("entry-card")
        for setter in (
            row.set_margin_top,
            row.set_margin_bottom,
            row.set_margin_start,
            row.set_margin_end,
        ):
            setter(10)
        state = {"revealed": False, "password": password}
        secret = gtk.Label(label=self._masked_text(password), xalign=0)
        secret.set_line_wrap(True)
        secret.set_selectable(False)
        secret.set_max_width_chars(42)
        secret.get_style_context().add_class("saved-name")
        bits = entry_strength_bits(password)
        tier = generator.strength_tier(bits)
        strength = gtk.Label(label=_("{tier} · about {bits} bits").format(tier=tier_label(tier), bits=round(bits)), xalign=0)
        strength.get_style_context().add_class("strength")
        key = tier.casefold().replace(" ", "-")
        strength.get_style_context().add_class(key)
        name = gtk.Entry()
        name.set_placeholder_text(_("Name this one"))
        name.set_max_length(MAX_NAME_LENGTH)
        set_accessible_name(name, _("Name this one"))
        note = gtk.Label(label="", xalign=0)
        note.set_line_wrap(True)
        note.get_style_context().add_class("hint")
        actions = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)

        def current_password() -> str:
            return state["password"]

        def paint_strength() -> None:
            value = entry_strength_bits(state["password"])
            label = generator.strength_tier(value)
            strength.set_text(_("{label} · about {value} bits").format(label=tier_label(label), value=round(value)))
            style = strength.get_style_context()
            for old in (
                "very-weak",
                "weak",
                "fair",
                "strong",
                "very-strong",
            ):
                style.remove_class(old)
            style.add_class(label.casefold().replace(" ", "-"))

        def paint_secret() -> None:
            if state["revealed"]:
                secret.set_text(state["password"])
                secret.set_selectable(True)
                show.set_label(_("Hide"))
            else:
                secret.set_text(self._masked_text(state["password"]))
                secret.set_selectable(False)
                show.set_label(_("Show"))

        def toggle_show(*_args) -> None:
            state["revealed"] = not state["revealed"]
            paint_secret()

        def regenerate_one(*_args) -> None:
            kwargs = self._generate_kwargs()
            kwargs["count"] = 1
            try:
                result = generate(**kwargs)
            except ValueError as exc:
                note.set_text(str(exc))
                return
            fresh = result.text.splitlines()[0] if result.text else ""
            if not fresh:
                return
            state["password"] = fresh
            self.batch[index] = fresh
            self.current = "\n".join(self.batch)
            paint_secret()
            paint_strength()
            note.set_text(_("Regenerated."))
            self.status.set_text(_("Regenerated one password. Name and save the ones you want."))

        show = gtk.Button(label=_("Show"))
        show.get_style_context().add_class("secondary")
        show.connect("clicked", toggle_show)
        copy = gtk.Button(label=_("Copy"))
        copy.get_style_context().add_class("primary")
        copy.connect("clicked", lambda *_args: self.on_copy_text(current_password()))
        again = gtk.Button(label=_("Regenerate"))
        again.get_style_context().add_class("secondary")
        again.connect("clicked", regenerate_one)
        save = gtk.Button(label=_("Save"))
        save.get_style_context().add_class("secondary")
        save.connect(
            "clicked",
            lambda *_args: self.on_save_one(current_password(), name, note),
        )
        name.connect(
            "activate",
            lambda *_args: self.on_save_one(current_password(), name, note),
        )
        for button in (show, copy, again, save):
            actions.pack_start(button, True, True, 0)
        row.pack_start(secret, False, False, 0)
        row.pack_start(strength, False, False, 0)
        row.pack_start(name, False, False, 0)
        row.pack_start(actions, False, False, 0)
        row.pack_start(note, False, False, 0)
        return row

    def on_save_one(self, password: str, name_entry, row_status) -> None:
        """Save one generated password. The others stay unsaved."""
        try:
            label = clean_name(name_entry.get_text())
        except ValueError as exc:
            row_status.set_text(str(exc))
            self.status.set_text(str(exc))
            return
        if not self._ensure_vault_key():
            return
        try:
            updated = self._prepare_new_save(label, [password])
            if updated is None:
                return
            self._commit_vault(updated)
        except ValueError as exc:
            self._show_save_error(str(exc))
            row_status.set_text(str(exc))
            self.status.set_text(str(exc))
            return
        except OSError:
            row_status.set_text(_("Could not save the password."))
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self._update_lock_button()
        row_status.set_text(_("Saved as {label}.").format(label=label))
        self.status.set_text(_("Saved as {label}. The others stay unsaved until you save them.").format(label=label))

    def on_copy(self, _button) -> None:
        if not self.current:
            return
        self.on_copy_text(self.current)

    def _prepare_new_save(self, label, passwords):
        names = [label] if len(passwords) == 1 else [f"{label} {i}" for i in range(1, len(passwords) + 1)]
        targets = {name_key(name) for name in names}
        conflicts = [item.name for item in self.saved if name_key(item.name) in targets]
        confirmed = False
        if conflicts:
            dialog = self.gtk.MessageDialog(transient_for=self.window, modal=True,
                message_type=self.gtk.MessageType.WARNING, buttons=self.gtk.ButtonsType.NONE,
                text=_("Replace existing password?"))
            dialog.format_secondary_text(
                _(
                    "Already saved: {names}\n\nReplace only the password with the generated value? Account "
                    "details stay unchanged. The old password stays under Previous. Update the website separately."
                ).format(names=", ".join(conflicts))
            )
            dialog.add_button(_("Cancel"), self.gtk.ResponseType.CANCEL)
            dialog.add_button(_("Replace password"), self.gtk.ResponseType.OK)
            dialog.set_default_response(self.gtk.ResponseType.CANCEL)
            self._match_dialog(dialog)
            confirmed = dialog.run() == self.gtk.ResponseType.OK
            dialog.destroy()
            if not confirmed:
                return None
        return remember_named(self.saved, label, passwords, replace_existing=confirmed)

    def _show_save_error(self, message: str) -> None:
        dialog = self.gtk.MessageDialog(transient_for=self.window, modal=True,
            message_type=self.gtk.MessageType.WARNING, buttons=self.gtk.ButtonsType.CLOSE,
            text=_("Password not saved"))
        dialog.format_secondary_text(message)
        self._match_dialog(dialog)
        dialog.run()
        dialog.destroy()

    def on_save_to_vault(self, _button) -> None:
        if not self.save_ready or not self.current or self.showing_saved:
            return
        gtk = self.gtk
        dialog = gtk.Dialog(title=_("Save to Vault"), transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        dialog.add_button(_("Save"), gtk.ResponseType.OK)
        dialog.set_default_response(gtk.ResponseType.OK)
        dialog.set_default_size(400, -1)
        area = dialog.get_content_area()
        area.set_spacing(12)
        area.set_border_width(20)
        caption = gtk.Label(label=_("Name this password"), xalign=0)
        area.pack_start(caption, False, False, 0)
        entry = gtk.Entry()
        entry.set_placeholder_text(_("Email, bank, router"))
        label_control(caption, entry)
        entry.set_max_length(MAX_NAME_LENGTH)
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)
        dialog.show_all()
        response = dialog.run()
        name = entry.get_text()
        dialog.destroy()
        if response == gtk.ResponseType.OK:
            self.name_entry.set_text(name)
            self.on_save(None)

    def on_save(self, _button) -> None:
        if not self.save_ready or not self.current or self.showing_saved:
            self.status.set_text(_("Generate a password. Name it, then save it."))
            return
        fresh = [line for line in self.current.splitlines() if line]
        try:
            label = clean_name(self.name_entry.get_text())
        except ValueError as exc:
            self.status.set_text(str(exc))
            return
        if not self._ensure_vault_key():
            return
        try:
            updated = self._prepare_new_save(label, fresh)
            if updated is None:
                return
            self._commit_vault(updated)
        except ValueError as exc:
            self._show_save_error(str(exc))
            self.status.set_text(str(exc))
            return
        except OSError:
            self.status.set_text(_("Could not save the password."))
            return
        self.saved = updated
        self.locked = False
        self.find_entry.set_text("")
        self.status.set_text(_("Saved as {label}.").format(label=label))
        self.show_section("saved")
        self.manager_message.set_text(_("Saved as {label}.").format(label=label))
        self.manager_message.show()
