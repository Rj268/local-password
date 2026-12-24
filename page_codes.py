"""Website codes in the window: the Codes view in the Vault, and adding codes from QR codes, links and keys.

The rules for reading and matching are in website_codes.py; docs/WEBSITE_CODES.md describes the feature.
Pictures are read on this computer by qr_reader.py. Nothing here uses the network.
"""

from __future__ import annotations

import threading
from dataclasses import replace

import qr_reader
from i18n import _, ngettext
from sign_in import has_code
from totp import entry_totp, grouped_code, totp_code
from ui_common import label_control, set_accessible_name
from vault_model import MAX_NAME_LENGTH, SavedPassword, clean_name
from website_codes import (
    CodeSetup,
    Export,
    ExportCollector,
    logins_for,
    new_login_name,
    place_all,
    read_setup,
    suggested,
    with_code,
    with_placed,
)

# From here on a code is about to change: its seconds turn to the warning colour.
LAST_SECONDS = 5
LIST_WIDTH = 270
CODES_LIST_WIDTH = 360
MAX_PICTURE_BYTES = 40 * 1024 * 1024


def seconds_text(left: int) -> str:
    return _("{seconds} s").format(seconds=left)


def picture_texts(pixbuf) -> list[str]:
    """The text of every QR code in a GdkPixbuf."""
    from gi.repository import GdkPixbuf

    width, height = pixbuf.get_width(), pixbuf.get_height()
    if pixbuf.get_has_alpha():
        white = 0xFFFFFF
        pixbuf = pixbuf.composite_color_simple(width, height, GdkPixbuf.InterpType.NEAREST, 255, 8, white, white)
    return qr_reader.read_pixels(
        pixbuf.get_pixels(), width, height, pixbuf.get_rowstride(), pixbuf.get_n_channels()
    )


def load_picture(path: str):
    """The picture in a file. Raises ValueError with words for the user."""
    from gi.repository import GdkPixbuf, GLib

    problem = _("That file is not a picture this app can open. Use a PNG or JPEG picture.")
    try:
        import os

        info, width, height = GdkPixbuf.Pixbuf.get_file_info(path)
        if info is None:
            raise ValueError(problem)
        if width * height > qr_reader.MAX_PIXELS or os.path.getsize(path) > MAX_PICTURE_BYTES:
            raise ValueError(_("That picture is too large. Crop it to the QR code and try again."))
        picture = GdkPixbuf.Pixbuf.new_from_file(path)
        return picture.apply_embedded_orientation() or picture
    except (GLib.Error, OSError) as exc:
        raise ValueError(problem) from exc


def setup_in(texts: list[str]) -> CodeSetup | Export:
    """The code to add among the texts of a picture's QR codes. Raises ValueError when there is none."""
    if not texts:
        raise ValueError(
            _("No QR code was found in that picture. Make sure the whole code shows, with a little space around it.")
        )
    problem: ValueError | None = None
    for text in texts:
        if "://" not in text:
            continue  # A picture may hold other codes, but only a link says what it is for.
        try:
            return read_setup(text)
        except ValueError as exc:
            problem = problem or exc
    if problem is not None:
        raise problem
    return read_setup("x:")  # Raises: none of them is for two-factor sign-in.


class CodesPage:
    """A part of PasswordWindow, like the other pages: it uses the window's widgets and state through self."""

    # --- The Codes view -------------------------------------------------------

    def _build_codes_chip(self):
        chip = self.gtk.ToggleButton(label=_("Codes"))
        chip.get_style_context().add_class("chip")
        chip.get_style_context().add_class("off")
        chip.set_tooltip_text(_("Show the logins that have a two-factor code, with their current codes."))
        chip.connect("toggled", self._on_codes_toggled)
        self.codes_only = chip
        return chip

    def _on_codes_toggled(self, chip) -> None:
        on = chip.get_active()
        chip.set_label(f"✓ {_('Codes')}" if on else _("Codes"))
        set_accessible_name(chip, _("Codes"), _("Selected") if on else "")
        style = chip.get_style_context()
        style.add_class("on" if on else "off")
        style.remove_class("off" if on else "on")
        search = _("Search codes") if on else _("Search name, username, URL, notes, category")
        self.find_entry.set_placeholder_text(search)
        set_accessible_name(self.find_entry, _("Search codes") if on else _("Search logins"))
        self.list_scroll.set_size_request(CODES_LIST_WIDTH if on else LIST_WIDTH, -1)
        self._note_activity()
        self._refresh_saved_rows()

    def _code_cell(self, item: SavedPassword):
        """The current code and its seconds, at the right of a row in the Codes view."""
        gtk = self.gtk
        config = entry_totp(item.extras)
        cell = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        cell.set_valign(gtk.Align.CENTER)
        code = gtk.Label(xalign=1)
        code.get_style_context().add_class("code")
        cell.pack_start(code, False, False, 0)
        if config is None:
            code.set_text(_("Unreadable"))
            code.get_style_context().add_class("danger")
            return cell
        left = gtk.Label(xalign=1)
        left.get_style_context().add_class("caption")
        cell.pack_start(left, False, False, 0)

        def show() -> None:
            text, seconds = totp_code(config)
            code.set_text(grouped_code(text))
            left.set_text(seconds_text(seconds))
            style = left.get_style_context()
            if seconds <= LAST_SECONDS:
                style.add_class("ending")
            else:
                style.remove_class("ending")

        show()
        self._every_second(cell, show)
        return cell

    @staticmethod
    def _every_second(widget, show) -> None:
        """Run [show] every second until [widget] is gone."""
        from gi.repository import GLib

        def tick() -> bool:
            show()
            return True

        source = GLib.timeout_add_seconds(1, tick)
        widget.connect("destroy", lambda *_args: GLib.source_remove(source))

    def _copy_code_from_row(self, item: SavedPassword) -> None:
        config = entry_totp(item.extras)
        if config is None:
            return
        self.on_copy_saved_secret(item, totp_code(config)[0])
        self._say(_("Code for {name} copied.").format(name=item.name))

    def copy_code_after_fill(self, item: SavedPassword) -> None:
        """Have a login's code ready to paste: the page after the password asks for it."""
        config = entry_totp(item.extras)
        if config is None:
            return
        self.on_copy_saved_secret(item, totp_code(config)[0])
        self._say(_("Code for {name} copied. Paste it when the website asks for it.").format(name=item.name))

    def _add_code_button(self):
        button = self.gtk.Button(label=_("Add a code"))
        button.get_style_context().add_class("secondary")
        button.connect("clicked", self.on_add_code)
        return button

    # --- Adding codes ---------------------------------------------------------

    def on_add_code(self, *_args) -> None:
        """Ask for a QR code or key, then where to save it."""
        self._note_activity()
        if self.vault_key is None and not self._ensure_vault_key():
            return
        found = self._ask_for_code()
        if found is not None:
            self._add_found(found)

    def open_code_link(self, link: str) -> bool:
        """A website's set-up link, opened with this app by the browser or the system."""
        from gi.repository import GLib

        if self._window_is_asking():
            GLib.timeout_add(400, self.open_code_link, link)
            return False
        self._note_activity()
        self.window.present()
        self.show_section("saved")
        try:
            found = read_setup(link)
        except ValueError as exc:
            self._say(str(exc))
            return False
        if self.vault_key is None:
            opened = self._ensure_vault_key(
                _("A website is setting up two-factor sign-in. Enter the passphrase or the recovery key to save its code.")
            )
            self._refresh_saved_rows()
            self._update_lock_button()
            if not opened:
                self._say(_("The code was not saved. Unlock the vault, then open the link again."))
                return False
        self._add_found(found)
        return False

    def _add_found(self, found: CodeSetup | Export) -> None:
        if isinstance(found, CodeSetup):
            self._place_code(found)
            return
        collected = ExportCollector()
        collected.add(found)
        while not collected.complete:
            more = self._ask_for_code(collected)
            if more is None:
                return
            if isinstance(more, Export):
                collected.add(more)
            elif more is _ENOUGH:
                break
        self._review_codes(collected)

    def _dialog(self, title: str, width: int):
        """A dialog in the app's look, and the box its content goes in."""
        gtk = self.gtk
        dialog = gtk.Dialog(title=title, transient_for=self.window, modal=True)
        self._match_dialog(dialog)
        dialog.set_default_size(width, -1)
        content = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=12)
        for setter in (content.set_margin_top, content.set_margin_bottom, content.set_margin_start, content.set_margin_end):
            setter(16)
        dialog.get_content_area().pack_start(content, True, True, 0)
        return dialog, content

    def _text(self, text: str, *classes: str):
        label = self.gtk.Label(label=text, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(58)
        for name in classes:
            label.get_style_context().add_class(name)
        return label

    def _ask_for_code(self, collected: ExportCollector | None = None) -> CodeSetup | Export | None:
        """A QR code from a picture or the clipboard, or a typed key. None when cancelled.

        With [collected], it asks for the next part of a Google Authenticator export, and answers
        _ENOUGH when the user goes on with the parts there are.
        """
        gtk = self.gtk
        dialog, content = self._dialog(_("Add a code"), 520)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        next_button = dialog.add_button(
            _("Next") if collected is None else _("Use the codes so far"), gtk.ResponseType.OK
        )
        entry = gtk.Entry()
        if collected is None:
            next_button.get_style_context().add_class("primary")
            next_button.set_sensitive(False)
            dialog.set_default_response(gtk.ResponseType.OK)
            content.pack_start(self._text(_(
                "Turn on two-factor sign-in in the website's security settings. "
                "The website then shows a QR code and a setup key: use either one here."
            )), False, False, 0)
        else:
            content.pack_start(self._text(ngettext(
                "Google Authenticator split this export over {size} QR codes. {count} is read.",
                "Google Authenticator split this export over {size} QR codes. {count} are read.",
                len(collected.parts),
            ).format(size=collected.size, count=len(collected.parts)) + " " + _(
                "Choose Next in Google Authenticator and add a picture of the next one."
            )), False, False, 0)
        buttons = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        paste = gtk.Button(label=_("Paste a screenshot"))
        choose = gtk.Button(label=_("Open a picture"))
        for button in (paste, choose):
            button.get_style_context().add_class("secondary")
            buttons.pack_start(button, False, False, 0)
        content.pack_start(buttons, False, False, 0)
        if collected is None:
            caption = gtk.Label(label=_("Or type the setup key"), xalign=0)
            entry.set_activates_default(True)
            entry.set_visibility(True)
            label_control(caption, entry)
            entry.connect("changed", lambda *_a: next_button.set_sensitive(bool(entry.get_text().strip())))
            typed = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=4)
            typed.pack_start(caption, False, False, 0)
            typed.pack_start(entry, False, False, 0)
            content.pack_start(typed, False, False, 0)
            content.pack_start(self._text(_(
                "Moving from Google Authenticator? There, choose Transfer accounts, then Export accounts. "
                "Take a photo of its QR code with another device and open it here to bring in all your codes."
            ), "hint"), False, False, 0)
        problem = self._text("", "danger")
        content.pack_start(problem, False, False, 0)
        result: list[CodeSetup | Export] = []
        state = {"open": True}

        def busy(on: bool) -> None:
            for button in (paste, choose):
                button.set_sensitive(not on)
            style = problem.get_style_context()
            if on:
                style.remove_class("danger")
                problem.set_text(_("Reading the picture…"))
            else:
                style.add_class("danger")

        def finish(texts: list[str]) -> bool:
            if not state["open"]:
                return False
            busy(False)
            try:
                result.append(setup_in(texts))
            except ValueError as exc:
                problem.set_text(str(exc))
                return False
            problem.set_text("")
            dialog.response(gtk.ResponseType.APPLY)
            return False

        def read(picture) -> None:
            from gi.repository import GLib

            busy(True)

            def work() -> None:
                try:
                    texts = picture_texts(picture)
                except Exception:  # noqa: BLE001 - a picture that cannot be read is one with no code.
                    texts = []
                GLib.idle_add(finish, texts)

            threading.Thread(target=work, name="qr-reader", daemon=True).start()

        def on_paste(*_a) -> None:
            self._note_activity()
            picture = self._pasted_picture()
            if picture is None:
                problem.set_text(_("There is no picture on the clipboard. Take a screenshot of the QR code first."))
            elif isinstance(picture, str):
                finish([picture])
            else:
                read(picture)

        def on_choose(*_a) -> None:
            path = self._choose_path(
                _("Open a picture of the QR code"), gtk.FileChooserAction.OPEN, _("Open"), parent=dialog,
                filter_name=_("Pictures"),
                patterns=("*.png", "*.PNG", "*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.bmp", "*.gif", "*.webp"),
            )
            if path is None:
                return
            try:
                read(load_picture(str(path)))
            except ValueError as exc:
                problem.set_text(str(exc))

        paste.connect("clicked", on_paste)
        choose.connect("clicked", on_choose)
        dialog.show_all()
        paste.grab_focus()
        try:
            while True:
                response = dialog.run()
                if response == gtk.ResponseType.APPLY and result:
                    return result[0]
                if response != gtk.ResponseType.OK:
                    return None
                if collected is not None:
                    return _ENOUGH
                try:
                    return read_setup(entry.get_text())
                except ValueError as exc:
                    problem.set_text(str(exc))
        finally:
            state["open"] = False
            dialog.destroy()

    def _pasted_picture(self):
        """The picture, copied picture file, or set-up link on the clipboard, or None."""
        from gi.repository import GLib

        clipboard = self.gtk.Clipboard.get(self.gdk.SELECTION_CLIPBOARD)
        picture = clipboard.wait_for_image()
        if picture is not None:
            return picture
        for uri in clipboard.wait_for_uris() or []:
            try:
                return load_picture(GLib.filename_from_uri(uri)[0])
            except (GLib.Error, ValueError):
                continue
        text = (clipboard.wait_for_text() or "").strip()
        return text if text.lower().startswith(("otpauth://", "otpauth-migration://")) else None

    def _place_code(self, setup: CodeSetup) -> None:
        """Ask which login the code belongs to, save it there and copy the code."""
        choice = self._ask_where(setup)
        if choice is None:
            return
        name, new_name = choice
        if name is None:
            # The name the user chose; the account stays as it is.
            setup = replace(setup, issuer=new_name)
        if not self._save_codes(lambda items: with_code(items, setup, name)):
            return
        saved = self._last_placed
        item = next((entry for entry in self.saved if entry.name == saved), None)
        config = entry_totp(item.extras) if item is not None else None
        if item is not None and config is not None:
            self.on_copy_saved_secret(item, totp_code(config)[0])
        self._say(_("Code for {name} saved and copied.").format(name=saved))

    def _save_codes(self, change) -> bool:
        """Apply [change] to the logins, save the vault, and show the result in the Codes view."""
        try:
            updated, name = change(self.saved)
            self._commit_vault(updated)
        except ValueError as exc:
            self._say(str(exc))
            return False
        except OSError:
            self._say(_("Could not save the code."))
            return False
        self.saved = updated
        self._last_placed = name
        self.expanded_entries.clear()
        self.expanded_entries.add(name)
        self.find_entry.set_text("")
        self.show_section("saved")
        if self.codes_only.get_active():
            self._refresh_saved_rows()
        else:
            self.codes_only.set_active(True)
        return True

    def _ask_where(self, setup: CodeSetup) -> tuple[str | None, str] | None:
        """The login to save the code in as (name, ""), a new one as (None, its name), or None when cancelled."""
        gtk = self.gtk
        dialog, content = self._dialog(_("Add code"), 480)
        dialog.add_button(_("Cancel"), gtk.ResponseType.CANCEL)
        save = dialog.add_button(_("Save and copy code"), gtk.ResponseType.OK)
        save.get_style_context().add_class("primary")
        dialog.set_default_response(gtk.ResponseType.OK)

        card = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
        card.get_style_context().add_class("detail-pane")
        card.get_style_context().add_class("code-card")
        whose = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
        whose.set_valign(gtk.Align.CENTER)
        title = self._text(setup.title or _("Website code"), "saved-name")
        whose.pack_start(title, False, False, 0)
        if setup.issuer and setup.account:
            whose.pack_start(self._text(setup.account, "caption"), False, False, 0)
        card.pack_start(whose, True, True, 0)
        card.pack_end(self._code_cell(SavedPassword("code", "", extras={"totp": setup.stored})), False, False, 0)
        content.pack_start(card, False, False, 0)

        content.pack_start(self._text(_("Add it to"), "hint"), False, False, 0)
        match = suggested(self.saved, setup)
        likely = logins_for(self.saved, setup)
        chosen: dict[str, str | None] = {"other": None}
        options = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=8)
        first = None
        if match is not None:
            shown = match.name if not match.username else f"{match.name} ({match.username})"
            first = gtk.RadioButton.new_with_label(None, shown)
            options.pack_start(first, False, False, 0)
        other = gtk.RadioButton.new_with_label_from_widget(first, _("Another login"))
        options.pack_start(other, False, False, 0)
        picker = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=6)
        picker.set_margin_start(26)
        find = gtk.Entry()
        find.set_placeholder_text(_("Search logins"))
        set_accessible_name(find, _("Search logins"))
        picker.pack_start(find, False, False, 0)
        rows = gtk.ListBox()
        rows.get_style_context().add_class("pick-list")
        rows.set_selection_mode(gtk.SelectionMode.SINGLE)
        set_accessible_name(rows, _("Another login"))
        for item in likely:
            if match is not None and item.name == match.name:
                continue
            row = gtk.ListBoxRow()
            row.login = item
            label = gtk.Label(label=item.name if not item.username else f"{item.name} ({item.username})", xalign=0)
            label.set_ellipsize(3)
            for setter in (label.set_margin_top, label.set_margin_bottom, label.set_margin_start, label.set_margin_end):
                setter(6)
            row.add(label)
            rows.add(row)
        rows.set_filter_func(
            lambda row: find.get_text().strip().casefold() in f"{row.login.name}\n{row.login.username}".casefold()
        )
        find.connect("changed", lambda *_a: rows.invalidate_filter())
        scroll = gtk.ScrolledWindow()
        scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(132)
        scroll.add(rows)
        picker.pack_start(scroll, True, True, 0)
        options.pack_start(picker, False, False, 0)
        new = gtk.RadioButton.new_with_label_from_widget(other, _("A new login"))
        options.pack_start(new, False, False, 0)
        named = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=8)
        named.set_margin_start(26)
        name_caption = gtk.Label(label=_("Name"), xalign=0)
        name_entry = gtk.Entry()
        name_entry.set_max_length(MAX_NAME_LENGTH)
        name_entry.set_hexpand(True)
        name_entry.set_activates_default(True)
        name_entry.set_text(new_login_name(self.saved, setup))
        label_control(name_caption, name_entry)
        named.pack_start(name_caption, False, False, 0)
        named.pack_start(name_entry, True, True, 0)
        options.pack_start(named, False, False, 0)
        content.pack_start(options, False, False, 0)

        note = self._text("", "hint")
        content.pack_start(note, False, False, 0)
        problem = self._text("", "danger")
        content.pack_start(problem, False, False, 0)

        def target() -> SavedPassword | None:
            if first is not None and first.get_active():
                return match
            if other.get_active():
                return next((item for item in self.saved if item.name == chosen["other"]), None)
            return None

        for box in (picker, named):
            # Shown only with their option, so the dialog is no taller than it needs to be.
            box.show_all()
            box.set_no_show_all(True)

        def refresh(*_a) -> None:
            picker.set_visible(other.get_active())
            named.set_visible(new.get_active())
            dialog.resize(480, 1)
            problem.set_text("")
            into = target()
            save.set_sensitive(new.get_active() or into is not None)
            if into is not None and has_code(into.extras):
                note.get_style_context().add_class("ending")
                note.set_text(_("{name} already has a code. Saving replaces it with this one.").format(name=into.name))
            else:
                note.get_style_context().remove_class("ending")
                note.set_text(
                    _("{site} will ask for the code above to finish turning on two-factor sign-in.").format(site=setup.title)
                    if setup.title else _("The website will ask for the code above to finish turning on two-factor sign-in.")
                )

        def on_row(_box, row) -> None:
            chosen["other"] = row.login.name if row is not None else None
            refresh()

        rows.connect("row-selected", on_row)
        for option in (first, other, new):
            if option is not None:
                option.connect("toggled", refresh)
        if first is not None:
            first.set_active(True)
        elif setup.title or not rows.get_children():
            new.set_active(True)
        else:
            other.set_active(True)
        if not rows.get_children():
            other.set_no_show_all(True)
        dialog.show_all()
        refresh()
        try:
            while True:
                if dialog.run() != gtk.ResponseType.OK:
                    return None
                into = target()
                if into is not None:
                    return into.name, ""
                try:
                    return None, clean_name(name_entry.get_text())
                except ValueError as exc:
                    problem.set_text(str(exc))
        finally:
            dialog.destroy()

    def _review_codes(self, collected: ExportCollector) -> None:
        """Show where every code from Google Authenticator will go, then add them all."""
        gtk = self.gtk
        placed = place_all(self.saved, collected.setups)
        adding = [place for place in placed if not place.already]
        dialog, content = self._dialog(_("Codes from Google Authenticator"), 520)
        dialog.add_button(_("Cancel") if adding else _("Close"), gtk.ResponseType.CANCEL)
        if adding:
            add = dialog.add_button(
                ngettext("Add {count} code", "Add {count} codes", len(adding)).format(count=len(adding)),
                gtk.ResponseType.OK,
            )
            add.get_style_context().add_class("primary")
            dialog.set_default_response(gtk.ResponseType.OK)
        else:
            content.pack_start(self._text(
                _("All of these codes are in your vault already.") if placed else _("There are no codes to add.")
            ), False, False, 0)
        rows = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=10)
        for place in placed:
            row = gtk.Box(orientation=gtk.Orientation.HORIZONTAL, spacing=12)
            whose = gtk.Box(orientation=gtk.Orientation.VERTICAL, spacing=0)
            name = gtk.Label(label=place.name, xalign=0)
            name.set_ellipsize(3)
            name.get_style_context().add_class("saved-name")
            whose.pack_start(name, False, False, 0)
            if place.setup.account:
                account = gtk.Label(label=place.setup.account, xalign=0)
                account.set_ellipsize(3)
                account.get_style_context().add_class("caption")
                whose.pack_start(account, False, False, 0)
            row.pack_start(whose, True, True, 0)
            if place.already:
                what = _("Already saved")
            elif place.is_new:
                what = _("New login")
            else:
                what = _("Existing login")
            state = gtk.Label(label=what, xalign=1)
            state.get_style_context().add_class("hint")
            state.set_valign(gtk.Align.CENTER)
            row.pack_end(state, False, False, 0)
            rows.pack_start(row, False, False, 0)
        scroll = gtk.ScrolledWindow()
        scroll.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(360)
        scroll.add(rows)
        content.pack_start(scroll, True, True, 0)
        if collected.skipped:
            content.pack_start(self._text(ngettext(
                "{count} code is left out: Local Password does not support its kind. Keep it in Google Authenticator.",
                "{count} codes are left out: Local Password does not support their kind. Keep them in Google Authenticator.",
                collected.skipped,
            ).format(count=collected.skipped), "danger"), False, False, 0)
        if adding:
            content.pack_start(self._text(_(
                "Try a code or two on their websites before you remove anything from Google Authenticator."
            ), "hint"), False, False, 0)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        if response != gtk.ResponseType.OK or not adding:
            return
        if self._save_codes(lambda items: (with_placed(items, placed), adding[0].name)):
            self._say(ngettext("{count} code added.", "{count} codes added.", len(adding)).format(count=len(adding)))


# The user goes on with the parts of an export that are read.
_ENOUGH = CodeSetup("")
