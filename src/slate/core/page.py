"""Layers, pages and undo/redo.

A Page is one infinite canvas: a stack of Layers, where the user's view of
it is, and the history of changes. `page.items` is always the *selected*
layer's list, so drawing, erasing and clearing can only affect that layer.

Each undo step is a small change object that knows how to apply itself in
both directions. Renaming and hiding layers are not undoable.
"""


class _ItemAdded:
    def __init__(self, layer, item):
        self.layer, self.item = layer, item

    def undo(self, page):
        page.set_active(self.layer)  # show the user which layer is changing
        self.layer.items.remove(self.item)

    def redo(self, page):
        page.set_active(self.layer)
        self.layer.items.append(self.item)


class _ItemsRemoved:
    """Whole items taken out one at a time (the stroke eraser)."""

    def __init__(self, layer, removed):
        self.layer = layer
        self.removed = removed  # [(index at the moment of removal, item)]

    def undo(self, page):
        page.set_active(self.layer)
        for index, item in reversed(self.removed):
            self.layer.items.insert(index, item)

    def redo(self, page):
        page.set_active(self.layer)
        for _index, item in self.removed:
            self.layer.items.remove(item)


class _ItemsReplaced:
    """Any other edit: remember the layer's whole list before and after."""

    def __init__(self, layer, before, after):
        self.layer, self.before, self.after = layer, before, after

    def undo(self, page):
        page.set_active(self.layer)
        self.layer.items = list(self.before)

    def redo(self, page):
        page.set_active(self.layer)
        self.layer.items = list(self.after)


class _LayersChanged:
    """Layers added, deleted or reordered."""

    def __init__(self, before, after, active_before, active_after):
        self.before, self.after = before, after
        self.active_before, self.active_after = active_before, active_after

    def undo(self, page):
        page.layers = list(self.before)
        page.set_active(self.active_before)

    def redo(self, page):
        page.layers = list(self.after)
        page.set_active(self.active_after)


class Layer:
    """A named, hideable stack of items. Page.layers[0] is the bottom one."""

    def __init__(self, name="Layer 1", items=None, visible=True):
        self.name = name
        self.items = list(items or [])
        self.visible = visible


class Page:
    def __init__(self, title="Page 1", items=None, view=(0.0, 0.0, 1.0), layers=None, active=0):
        self.title = title
        self.layers = list(layers) if layers else [Layer("Layer 1", items)]
        self.active = active if 0 <= active < len(self.layers) else len(self.layers) - 1
        # View transform: screen = world * scale + offset
        self.offset_x, self.offset_y, self.scale = view
        self.undo_stack = []
        self.redo_stack = []
        self.version = 0  # bumped on every change worth redrawing or saving

    # ----- the selected layer ------------------------------------------------

    @property
    def layer(self):
        return self.layers[self.active]

    @property
    def items(self):
        return self.layer.items

    @items.setter
    def items(self, value):
        self.layer.items = value

    def visible_items(self):
        """Every item on screen, bottom layer first."""
        return [item for layer in self.layers if layer.visible for item in layer.items]

    def all_items(self):
        return [item for layer in self.layers for item in layer.items]

    def has_items(self):
        return any(layer.items for layer in self.layers)

    # ----- changing items -------------------------------------------------------
    #
    # add_item() and set_items() are complete, undoable edits.
    #
    # An eraser drag or text edit changes items many times but should undo in
    # one step: it uses remove_item / insert_item / replace_item (no history)
    # and then calls record_removals() or record_replacement() once.

    def add_item(self, item):
        self.items.append(item)
        self._record(_ItemAdded(self.layer, item))

    def set_items(self, items):
        before = list(self.items)
        self.items = list(items)
        self.record_replacement(before)

    def remove_item(self, item):
        """Returns the index the item had."""
        index = self.items.index(item)
        del self.items[index]
        self._changed()
        return index

    def insert_item(self, index, item):
        self.items.insert(index, item)
        self._changed()

    def replace_item(self, index, pieces):
        """Swap one item for any number of pieces."""
        self.items[index:index + 1] = pieces
        self._changed()

    def record_removals(self, removed):
        """`removed` is [(index, item)] in the order remove_item() was called."""
        self._record(_ItemsRemoved(self.layer, removed))

    def record_replacement(self, before):
        """`before` is a copy of the selected layer's list from before the edit."""
        self._record(_ItemsReplaced(self.layer, before, list(self.items)))

    def clear(self):
        """Empty the selected layer."""
        if not self.items:
            return False
        self.set_items([])
        return True

    # ----- layers ------------------------------------------------------------------

    def set_active(self, layer):
        self.active = self.layers.index(layer)

    def _restructure(self, layers, active_layer):
        before, was_active = list(self.layers), self.layer
        self.layers = layers
        self.set_active(active_layer)
        self._record(_LayersChanged(before, list(layers), was_active, active_layer))

    def add_layer(self):
        """New empty layer above the selected one, which becomes selected."""
        names = {layer.name for layer in self.layers}
        n = len(self.layers) + 1
        while f"Layer {n}" in names:
            n += 1
        layer = Layer(f"Layer {n}")
        layers = list(self.layers)
        layers.insert(self.active + 1, layer)
        self._restructure(layers, layer)
        return layer

    def delete_layer(self, layer):
        """Delete a layer; the last remaining one cannot be deleted."""
        if len(self.layers) < 2:
            return False
        index = self.layers.index(layer)
        layers = [other for other in self.layers if other is not layer]
        active = self.layer if self.layer is not layer else layers[max(0, index - 1)]
        self._restructure(layers, active)
        return True

    def move_layer(self, layer, step):
        """Move up (step > 0) or down (step < 0) in the stack."""
        index = self.layers.index(layer)
        target = min(len(self.layers) - 1, max(0, index + step))
        if target == index:
            return False
        layers = list(self.layers)
        layers.insert(target, layers.pop(index))
        self._restructure(layers, self.layer)
        return True

    def rename_layer(self, layer, name):
        layer.name = name
        self._changed()

    def set_layer_visible(self, layer, visible):
        layer.visible = visible
        self._changed()

    # ----- undo / redo -----------------------------------------------------------

    def _changed(self):
        self.version += 1

    def _record(self, change):
        self.undo_stack.append(change)
        self.redo_stack.clear()
        self._changed()

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self):
        if not self.undo_stack:
            return False
        change = self.undo_stack.pop()
        change.undo(self)
        self.redo_stack.append(change)
        self._changed()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        change = self.redo_stack.pop()
        change.redo(self)
        self.undo_stack.append(change)
        self._changed()
        return True
