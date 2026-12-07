"""Reading and writing .slate notebooks (JSON). No GTK imports."""

import json

from slate.constants import FILE_FORMAT, FILE_VERSION, MAX_SCALE, MIN_SCALE
from slate.model import Page, Stroke


def _r(value, digits=2):
    return round(float(value), digits)


def stroke_to_dict(stroke):
    return {
        "color": [_r(c, 4) for c in stroke.color],
        "points": [[_r(x), _r(y), _r(w, 3)] for x, y, w in stroke.points],
    }


def stroke_from_dict(data):
    color = list(data["color"])
    if len(color) == 3:
        color.append(1.0)
    if len(color) != 4:
        raise ValueError("stroke color must have 3 or 4 components")
    points = [(float(p[0]), float(p[1]), max(0.01, float(p[2]))) for p in data["points"]]
    if not points:
        raise ValueError("stroke has no points")
    return Stroke([min(1.0, max(0.0, float(c))) for c in color], points)


def page_to_dict(page):
    return {
        "title": page.title,
        "view": {"x": _r(page.offset_x), "y": _r(page.offset_y), "scale": _r(page.scale, 5)},
        "strokes": [stroke_to_dict(s) for s in page.strokes],
    }


def page_from_dict(data, fallback_title):
    view = data.get("view") or {}
    scale = float(view.get("scale", 1.0))
    if not MIN_SCALE <= scale <= MAX_SCALE:
        scale = 1.0
    strokes = []
    for raw in data.get("strokes", []):
        try:
            strokes.append(stroke_from_dict(raw))
        except (KeyError, TypeError, ValueError, IndexError):
            continue  # skip a corrupt stroke rather than losing the notebook
    title = str(data.get("title") or fallback_title)
    return Page(title, strokes, (float(view.get("x", 0.0)), float(view.get("y", 0.0)), scale))


def serialize_notebook(pages, selected_index=0):
    doc = {
        "format": FILE_FORMAT,
        "version": FILE_VERSION,
        "selected": selected_index,
        "pages": [page_to_dict(p) for p in pages],
    }
    return json.dumps(doc, separators=(",", ":")).encode("utf-8")


def deserialize_notebook(raw_bytes):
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
    pages = [page_from_dict(p, f"Page {i + 1}") for i, p in enumerate(raw_pages) if isinstance(p, dict)]
    if not pages:
        pages = [Page("Page 1")]
    selected = doc.get("selected", 0)
    if not isinstance(selected, int) or not 0 <= selected < len(pages):
        selected = 0
    return pages, selected
