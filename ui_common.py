"""Small GTK helpers and texts the window and its pages share.

The GTK module is passed in or taken from the widget, so this file imports no GTK itself.
"""

from __future__ import annotations

from i18n import _

PASSPHRASE_TIP = _("Tip: four random words, such as a passphrase from Create, pass. Five or more are stronger.")
PASSPHRASE_LOSS_WARNING = (
    _("If you lose both this passphrase and the recovery key, your saved passwords cannot be recovered.")
)


def chip_label(name: str, active: bool) -> str:
    state = _("On") if active else _("Off")
    return f"{name}    {state}"


def set_accessible_name(widget, name: str, description: str | None = None) -> None:
    """Name a control for screen readers when its visible text is a symbol, or missing."""
    accessible = widget.get_accessible()
    if accessible is None:
        return
    accessible.set_name(name)
    if description is not None:
        accessible.set_description(description)


def label_control(label, control) -> None:
    """Tie a visible caption to its control, so screen readers announce the caption."""
    label.set_mnemonic_widget(control)
    set_accessible_name(control, label.get_text())
