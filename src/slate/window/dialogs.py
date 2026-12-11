"""Dialogs used in more than one place."""

import os

from gi.repository import Adw, Gio, GLib, Gtk

from slate.core.files import safe_name


def ask(window, heading, body, responses, on_response, default="cancel", extra=None):
    """An Adw alert. `responses` is [(id, label, appearance or None)]."""
    dialog = Adw.AlertDialog(heading=heading, body=body, extra_child=extra)
    for response, label, appearance in responses:
        dialog.add_response(response, label)
        if appearance is not None:
            dialog.set_response_appearance(response, appearance)
    dialog.set_default_response(default)
    dialog.set_close_response("cancel")
    dialog.connect("response", lambda _dialog, response: on_response(response))
    dialog.present(window)


def ask_name(window, heading, current, apply):
    """Prompt for a new name; calls apply(name) only if it actually changed."""
    entry = Gtk.Entry(text=current, activates_default=True)

    def respond(response):
        name = entry.get_text().strip()
        if response == "rename" and name and name != current:
            apply(name)

    ask(window, heading, "", [("cancel", "Cancel", None),
                              ("rename", "Rename", Adw.ResponseAppearance.SUGGESTED)],
        respond, default="rename", extra=entry)
    entry.grab_focus()
    entry.select_region(0, -1)


def file_filters(*named_suffixes):
    """(list store, first filter) from ("Name", "suffix", ...) tuples."""
    store = Gio.ListStore.new(Gtk.FileFilter)
    for name, *suffixes in named_suffixes:
        file_filter = Gtk.FileFilter(name=name)
        for suffix in suffixes:
            file_filter.add_suffix(suffix)
        store.append(file_filter)
    return store, store.get_item(0)


def start_in(dialog, folder):
    if folder and os.path.isdir(folder):
        dialog.set_initial_folder(Gio.File.new_for_path(folder))


def choose_save_path(window, title, name, suffix, chosen, cancelled=None):
    """Ask where to save; calls chosen(path) with the suffix ensured."""
    filters, default = file_filters((f"{suffix.upper()} files", suffix))
    dialog = Gtk.FileDialog(title=title, modal=True, filters=filters, default_filter=default,
                            initial_name=f"{safe_name(name)}.{suffix}")
    start_in(dialog, window.recent.folder)

    def done(source, result):
        try:
            path = source.save_finish(result).get_path()
        except GLib.Error:
            path = None  # cancelled
        if path is None:
            if cancelled:
                cancelled()
            return
        chosen(path if path.lower().endswith(f".{suffix}") else f"{path}.{suffix}")

    dialog.save(window, None, done)
