"""The application window.

    main.py        SlateWindow: tabs, switching views, keyboard; wires the rest
    layout.py      Builds the widgets (no behaviour)
    actions.py     The table of "win.*" actions behind buttons, menus, shortcuts
    tool_state.py  Choosing tools, colours and options
    documents.py   Opening, saving, autosave, closing tabs, quitting
    home.py        What the Home view's buttons do
    layers.py      What the Layers panel's buttons do
    clipboard.py   Copy and paste
    importing.py   Adding pictures and PDFs (open, paste, drag and drop)
    exporting.py   PNG, PDF and "all tabs in one file"
    dialogs.py     Small shared dialogs
"""

from slate.window.main import SlateWindow

__all__ = ["SlateWindow"]
