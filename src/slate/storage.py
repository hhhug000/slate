"""Reading and writing .slate notebooks (JSON). No GTK imports.

Version 4 adds images, embedded as base64 or, in the library, referring to
an asset file by hash (pass an images.Assets as `assets`).

Version 3 stores each page as a list of "layers" (bottom first), each with
a name, visibility and "items". Version 2 ("items" on the page) and version
1 ("strokes", no type) files are still read as a single layer.
"""

import base64
import json

from slate.constants import FILE_FORMAT, FILE_VERSION, MAX_SCALE, MIN_SCALE
from slate.images import ImageSource
from slate.model import FILL_MODES, SHAPE_KINDS, ImageItem, Layer, Line, Page, Shape, Stroke, TextItem


def _r(value, digits=2):
    return round(float(value), digits)


def _color_to_list(color):
    return [_r(c, 4) for c in color]


def _color_from(data):
    color = list(data["color"])
    if len(color) == 3:
        color.append(1.0)
    if len(color) != 4:
        raise ValueError("color must have 3 or 4 components")
    return tuple(min(1.0, max(0.0, float(c))) for c in color)


def _image_to_dict(item, assets):
    entry = {
        "type": "image",
        "at": [_r(item.x), _r(item.y)],
        "extent": [_r(item.width), _r(item.height)],
        "pixels": [item.pixel_width, item.pixel_height],
        "paper": item.paper,
    }
    try:
        if assets is not None:
            assets.put(item.source)
            entry["asset"] = item.source.digest
        else:
            entry["data"] = base64.b64encode(item.source.data()).decode("ascii")
    except FileNotFoundError:
        entry["asset"] = item.source.digest  # missing: keep the reference, don't drop the item
    return entry


def _image_from_dict(data, assets):
    if "data" in data:
        source = ImageSource.from_bytes(base64.b64decode(data["data"], validate=True))
    elif assets is not None:
        source = assets.get(str(data["asset"]))
    else:
        source = ImageSource(str(data["asset"]))
    (x, y), (w, h), (pw, ph) = data["at"], data["extent"], data["pixels"]
    return ImageItem(source, float(x), float(y), _positive(w), _positive(h), int(_positive(pw)),
                     int(_positive(ph)), bool(data.get("paper")))


def item_to_dict(item, assets=None):
    if isinstance(item, ImageItem):
        return _image_to_dict(item, assets)
    if isinstance(item, Stroke):
        return {
            "type": "stroke",
            "color": _color_to_list(item.color),
            "points": [[_r(x), _r(y), _r(w, 3)] for x, y, w in item.points],
        }
    if isinstance(item, Line):
        return {
            "type": "line",
            "color": _color_to_list(item.color),
            "from": [_r(item.x0), _r(item.y0)],
            "to": [_r(item.x1), _r(item.y1)],
            "width": _r(item.width, 3),
            "arrow_start": item.arrow_start,
            "arrow_end": item.arrow_end,
            "dashed": item.dashed,
            "head": _r(item.head, 3),
        }
    if isinstance(item, Shape):
        return {
            "type": "shape",
            "shape": item.kind,
            "color": _color_to_list(item.color),
            "from": [_r(item.x0), _r(item.y0)],
            "to": [_r(item.x1), _r(item.y1)],
            "width": _r(item.width, 3),
            "fill": item.fill,
        }
    if isinstance(item, TextItem):
        return {
            "type": "text",
            "color": _color_to_list(item.color),
            "at": [_r(item.x), _r(item.y)],
            "text": item.text,
            "size": _r(item.size, 3),
            "extent": [_r(item.width), _r(item.height)],
        }
    raise TypeError(f"cannot serialize {type(item).__name__}")


def _positive(value):
    value = float(value)
    if not value > 0:
        raise ValueError("size must be positive")
    return value


def item_from_dict(data, assets=None):
    kind = data.get("type", "stroke")
    if kind == "image":
        return _image_from_dict(data, assets)
    color = _color_from(data)
    if kind == "stroke":
        points = [(float(p[0]), float(p[1]), max(0.01, float(p[2]))) for p in data["points"]]
        if not points:
            raise ValueError("stroke has no points")
        return Stroke(color, points)
    if kind == "line":
        (x0, y0), (x1, y1) = data["from"], data["to"]
        return Line(color, float(x0), float(y0), float(x1), float(y1), _positive(data["width"]),
                    arrow_start=bool(data.get("arrow_start")), arrow_end=bool(data.get("arrow_end")),
                    dashed=bool(data.get("dashed")), head=max(0.0, float(data.get("head", 0.0))))
    if kind == "shape":
        if data["shape"] not in SHAPE_KINDS or data.get("fill", "none") not in FILL_MODES:
            raise ValueError("unknown shape or fill")
        (x0, y0), (x1, y1) = data["from"], data["to"]
        return Shape(data["shape"], color, float(x0), float(y0), float(x1), float(y1),
                     _positive(data["width"]), data.get("fill", "none"))
    if kind == "text":
        x, y = data["at"]
        w, h = data.get("extent", (0.0, 0.0))
        text = str(data["text"])
        if not text:
            raise ValueError("empty text")
        return TextItem(color, float(x), float(y), text, _positive(data["size"]), float(w), float(h))
    raise ValueError(f"unknown item type {kind!r}")


def page_to_dict(page, overrides=None, assets=None):
    """`overrides` maps a Layer to the item list to write instead of its own."""
    overrides = overrides or {}
    return {
        "title": page.title,
        "view": {"x": _r(page.offset_x), "y": _r(page.offset_y), "scale": _r(page.scale, 5)},
        "active": page.active,
        "layers": [
            {
                "name": layer.name,
                "visible": layer.visible,
                "items": [item_to_dict(item, assets) for item in overrides.get(layer, layer.items)],
            }
            for layer in page.layers
        ],
    }


def _items_from(raw_items, assets=None):
    items = []
    for raw in raw_items:
        try:
            items.append(item_from_dict(raw, assets))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            continue  # skip a corrupt item rather than losing the notebook
    return items


def page_from_dict(data, fallback_title, assets=None):
    view = data.get("view") or {}
    scale = float(view.get("scale", 1.0))
    if not MIN_SCALE <= scale <= MAX_SCALE:
        scale = 1.0
    layers = [
        Layer(str(raw.get("name") or f"Layer {n}"), _items_from(raw.get("items", []), assets),
              raw.get("visible", True) is not False)
        for n, raw in enumerate(data.get("layers") or [], start=1)
        if isinstance(raw, dict)
    ]
    if not layers:  # versions 1 and 2
        layers = [Layer("Layer 1", _items_from(data.get("items", data.get("strokes", []))))]
    active = data.get("active", 0)
    title = str(data.get("title") or fallback_title)
    return Page(title, view=(float(view.get("x", 0.0)), float(view.get("y", 0.0)), scale),
                layers=layers, active=active if isinstance(active, int) else 0)


def serialize_notebook(pages, selected_index=0):
    doc = {
        "format": FILE_FORMAT,
        "version": FILE_VERSION,
        "selected": selected_index,
        "pages": [page_to_dict(p) for p in pages],
    }
    return json.dumps(doc, separators=(",", ":")).encode("utf-8")


def deserialize_notebook(raw_bytes, assets=None):
    """Returns (pages, selected_index). Raises ValueError on invalid files."""
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"not a valid .slate file ({exc})") from exc
    if not isinstance(doc, dict) or doc.get("format") != FILE_FORMAT:
        raise ValueError("not a Slate notebook")
    try:
        version = int(doc.get("version", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid notebook version") from exc
    if version > FILE_VERSION:
        raise ValueError("notebook was saved by a newer version of Slate")
    raw_pages = doc.get("pages")
    if not isinstance(raw_pages, list):
        raise ValueError("notebook has no pages")
    pages = [page_from_dict(p, f"Page {i + 1}", assets) for i, p in enumerate(raw_pages) if isinstance(p, dict)]
    if not pages:
        pages = [Page("Page 1")]
    selected = doc.get("selected", 0)
    if not isinstance(selected, int) or not 0 <= selected < len(pages):
        selected = 0
    return pages, selected
