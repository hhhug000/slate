"""Reading key combinations, and showing them in tooltips."""

from gi.repository import Gdk, Gtk

from slate.core.shortcuts import COMMANDS

MODIFIERS = (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
             | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK)
# Held or used by Slate in fixed ways, so they can't be bound on their own.
RESERVED = (Gdk.KEY_space, Gdk.KEY_Escape, Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Return, Gdk.KEY_KP_Enter)


def parse(accel):
    """(keyval, modifiers) for an accelerator string, or None."""
    ok, keyval, modifiers = Gtk.accelerator_parse(accel)
    return (Gdk.keyval_to_lower(keyval), modifiers & MODIFIERS) if ok else None


def matches(accel, keyval, state):
    return parse(accel) == (Gdk.keyval_to_lower(keyval), state & MODIFIERS)


def from_event(keyval, state):
    """The accelerator for a key press, or None if it can't be a shortcut."""
    modifiers = state & MODIFIERS
    if keyval in RESERVED and not modifiers & ~Gdk.ModifierType.SHIFT_MASK:
        return None
    keyval = Gdk.keyval_to_lower(keyval)
    if Gdk.keyval_name(keyval) is None or Gdk.keyval_name(keyval).startswith(("Shift_", "Control_", "Alt_",
                                                                             "Super_", "Meta_", "ISO_Level")):
        return None
    return Gtk.accelerator_name(keyval, modifiers)


def types_text(accel):
    """True for keys like "p" or "Delete" that a text field needs for itself."""
    parsed = parse(accel)
    if parsed is None:
        return False
    keyval, modifiers = parsed
    command = modifiers & ~Gdk.ModifierType.SHIFT_MASK
    return not command and not Gdk.KEY_F1 <= keyval <= Gdk.KEY_F35


def label(accel):
    parsed = parse(accel)
    return Gtk.accelerator_get_label(*parsed) if parsed else accel


def tooltip(settings, text, action=None, note=None):
    keys = settings.keys(action) if action in COMMANDS else []
    extras = [part for part in (label(keys[0]) if keys else None, note) if part]
    return f"{text} ({', '.join(extras)})" if extras else text


def hint(widget, text, action=None, note=None):
    """Give `widget` a tooltip that refresh_hints() keeps in step with shortcuts."""
    widget.shortcut_hint = (text, action, note)
    widget.set_tooltip_text(text)


def refresh_hints(widget, settings):
    if hasattr(widget, "shortcut_hint"):
        widget.set_tooltip_text(tooltip(settings, *widget.shortcut_hint))
    child = widget.get_first_child()
    while child is not None:
        refresh_hints(child, settings)
        child = child.get_next_sibling()
