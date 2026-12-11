"""What the Layers panel's buttons do."""

from gi.repository import Adw

from slate.window import dialogs


class LayerActions:
    def __init__(self, window):
        self.window = window

    def refresh(self):
        panel = self.window.layers_panel
        if panel.get_visible():
            canvas = self.window.current_canvas()
            panel.refresh(canvas.page if canvas else None)

    def _edit(self, change):
        """Apply change(page) to the current page and update everything."""
        canvas = self.window.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()  # typed text stays on the layer it was typed on
        canvas.selector.clear()  # a selection belongs to one layer
        change(canvas.page)
        canvas.queue_draw()
        self.window.canvas_changed()

    # The methods below are the LayersPanel's callbacks.

    def select(self, layer):
        self._edit(lambda page: page.set_active(layer))

    def toggle(self, layer):
        self._edit(lambda page: page.set_layer_visible(layer, not layer.visible))

    def add(self):
        self._edit(lambda page: page.add_layer())

    def move_up(self):
        self._edit(lambda page: page.move_layer(page.layer, 1))

    def move_down(self):
        self._edit(lambda page: page.move_layer(page.layer, -1))

    def rename(self):
        canvas = self.window.current_canvas()
        if canvas is not None:
            layer = canvas.page.layer
            dialogs.ask_name(self.window, "Rename Layer", layer.name,
                             lambda name: self._edit(lambda page: page.rename_layer(layer, name)))

    def delete(self):
        canvas = self.window.current_canvas()
        if canvas is None or len(canvas.page.layers) < 2:
            return
        layer = canvas.page.layer
        self._edit(lambda page: page.delete_layer(layer))
        self.window.toasts.add_toast(Adw.Toast(title=f"Deleted “{layer.name}”", use_markup=False,
                                               button_label="Undo", action_name="win.undo", timeout=5))
