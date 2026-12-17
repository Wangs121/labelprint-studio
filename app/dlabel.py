"""Read editable objects from a DLabel PC XML document."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import re
import uuid
from pathlib import PureWindowsPath
from xml.etree import ElementTree as ET

from .errors import AppError

MAX_BYTES = 16 * 1024 * 1024
MAX_TRACKS = 50


def number(value, default=0.0, lower=-10000, upper=10000):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and lower <= value <= upper else default


def flag(value):
    return str(value).lower() in ("true", "1")


def uid():
    return uuid.uuid4().hex[:12]


def color(value, default="#ffffff"):
    return value if value and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else default


def text_style(attrs, *, cell=False):
    font = str(attrs.get("fontfamily") or "Microsoft YaHei")[:100]
    # Font names go through the existing CSS font renderer.
    font = re.sub(r"[\x00-\x1f<>\\]", "", font).strip() or "Microsoft YaHei"
    font = {"\u5fae\u8f6f\u96c5\u9ed1": "Microsoft YaHei", "\u5b8b\u4f53": "SimSun"}.get(font, font)
    reverse = flag(attrs.get("blackground"))
    return {
        "type": "text", "font": font, "size": number(attrs.get("fontsize"), 9 if cell else 12, 1, 500),
        "align": {"0": "left", "1": "center", "2": "right"}.get(str(attrs.get("alignment")), "left"),
        "valign": "middle", "dir": "auto", "pad": [0, 0.35 if cell else 0, 0, 0.35 if cell else 0],
        "bold": flag(attrs.get("fontbold")), "italic": flag(attrs.get("fontitalic")),
        "underline": flag(attrs.get("fontunderline")), "strike": flag(attrs.get("fontstrikeout")),
        "color": "#ffffff" if reverse else "#000000", "fill": "#000000" if reverse else None,
        "letterSpacing": number(attrs.get("fontletterspacing")), "wrap": True,
    }


def text_html(value):
    return html.escape(value).replace("{", "&#123;").replace("}", "&#125;")


def numeric_counter(segment, value):
    """Convert the ascending numeric serial rule emitted by DLabel PC."""
    settings = {"serialtype": "0", "repeat": "1", "addorsub": "0", "memory": "0",
                "lengthflag": "0", "fillflag": "0", "minvalueflag": "0", "maxvalueflag": "0",
                "dateortimeresetflag": "0", "minormaxvalueresetflag": "0", "datasourcechangeflag": "0",
                "keyinput": "0"}
    if any(str(segment.get(key, default)) != default for key, default in settings.items()):
        return None
    interval = str(segment.get("interval", "1"))
    if not re.fullmatch(r"[0-9]{1,16}", value) or not re.fullmatch(r"[0-9]{1,16}", interval):
        return None
    start, step = int(value), int(interval)
    if step < 1 or start + step > 2**53 - 1:
        return None
    return {"type": "counter", "start": start, "step": step, "pad": len(value) if value.startswith("0") else 0}


def extract_text(segments, value_keys, variables, warn, source="0"):
    text = []
    has_dynamic_segment = False
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("text segment")
        value = next((segment[key] for key in value_keys if isinstance(segment.get(key), str)), "")
        kind = str(segment.get("datasource", "0"))
        if kind not in ("0", "", "None"):
            has_dynamic_segment = True
            counter = numeric_counter(segment, value) if kind == "2" else None
            if counter is not None:
                name = "SN" + (str(len(variables) + 1) if variables else "")
                variables.append({**counter, "id": uid(), "name": name})
                text.append((name, True))
                continue
            warn("dynamicText")
        text.append((value, False))
    if source not in ("0", "", "None") and not has_dynamic_segment:
        warn("dynamicText")
    return text


def segment_html(segments):
    return "".join("{" + value + "}" if variable else text_html(value) for value, variable in segments)


def table(obj, variables, warn):
    rows = int(number(obj.get("row"), 0, 1, MAX_TRACKS))
    cols = int(number(obj.get("column"), 0, 1, MAX_TRACKS))
    raw = json.loads(obj.attrib["formDataJson"])
    if not rows or not cols or not isinstance(raw, list) or len(raw) != rows:
        raise ValueError("table rows")
    widths, heights, cells = [0.0] * cols, [0.0] * rows, []
    for r, source_row in enumerate(raw):
        items = source_row["datas"]
        if not isinstance(items, list) or len(items) != cols:
            raise ValueError("table columns")
        row = []
        for c, source_cell in enumerate(items):
            attrs = {k.lower(): v for k, v in source_cell.items()}
            if any(str(attrs.get(k, 1)) != "1" for k in ("crossrows", "crosscolumns")):
                warn("mergedCells")
            widths[c] = widths[c] or number(attrs.get("itemscalewidth"), 0, 0.0001)
            heights[r] = heights[r] or number(attrs.get("itemscaleheight"), 0, 0.0001)
            segments = extract_text(attrs.get("textlist") or [], ("text", "value", "sourcetext"), variables, warn,
                                    str(attrs.get("datasource", "0")))
            row.append({**text_style(attrs, cell=True), "id": uid(), "html": segment_html(segments)})
        cells.append(row)
    return {"type": "table", "columns": [x or obj_width(obj) / cols for x in widths],
            "rows": [x or obj_height(obj) / rows for x in heights], "cells": cells,
            "stroke": "#000000", "strokeW": number(obj.get("tablelinewidth"), 0.2, 0, 20)}


def obj_width(obj):
    return number(obj.get("w"), 0, 0.001)


def obj_height(obj):
    return number(obj.get("h"), 0, 0.001)


def _preview(root):
    try:
        data = base64.b64decode(root.get("previewimage", ""), validate=True)
    except ValueError:
        return None
    if len(data) <= 2 * 1024 * 1024 and data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data
    return None


def read(filename: str, data: bytes) -> tuple[dict, bytes | None]:
    # The known format is UTF-8. Reject declarations before parsing the XML.
    if not data or len(data) > MAX_BYTES:
        raise AppError("ddl.invalid", "This is not a supported DLabel file.")
    try:
        document = data.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", document, re.I):
            raise ValueError("XML declaration")
        root = ET.fromstring(document)
        paper = root.find("paper")
        if root.tag != "DLabel" or paper is None or len(root.findall("paper")) != 1:
            raise ValueError("DLabel paper")
        width, height = obj_width(paper), obj_height(paper)
        if not width or not height or width > 1000 or height > 1000:
            raise ValueError("paper dimensions")
    except (ValueError, ET.ParseError) as exc:
        raise AppError("ddl.invalid", "This is not a supported DLabel file.") from exc

    objects = list(enumerate(paper.findall("labelobjects/*"), start=1))
    if len(objects) > 5000:
        raise AppError("ddl.invalid", "This is not a supported DLabel file.")
    elements, variables, warnings, fonts, seen = [], [], [], set(), set()

    def warn(code, index=None, kind=None):
        key = (code, index, kind)
        if key not in seen:
            seen.add(key)
            warnings.append({"code": code, "index": index, "kind": kind})

    if (any(paper.get(key) for key in ("databasefile", "excelpath", "excelurl", "datasource", "excelid"))
            or paper.findall("databaselist/*") or paper.findall("sharedfields/fieldlist/*")):
        warn("dataSources")
    if paper.get("background") or paper.get("bgurl"):
        warn("background")
    if (number(paper.get("colcount"), 1) != 1 or number(paper.get("horoffset")) or number(paper.get("veroffset"))
            or paper.get("printername") or number(paper.get("rotate")) not in (0, 90, 180, 270)):
        warn("printSettings")

    for index, obj in sorted(objects, key=lambda pair: number(pair[1].get("zvalue"), pair[0])):
        kind = obj.get("itemtype", obj.tag)[:40]

        def object_warn(code):
            warn(code, index, kind)

        w, h = obj_width(obj), obj_height(obj)
        if obj.tag != "drawobj" or kind not in ("2", "5", "12"):
            object_warn("objectType")
            continue
        if not w or not h:
            object_warn("objectData")
            continue
        variable_count = len(variables)
        try:
            if kind == "2":
                element = {"type": "shape", "shape": "rect", "fill": None, "stroke": "#000000",
                           "strokeW": number(obj.get("linewidth"), 0.3, 0.001, 20),
                           "radius": number(obj.get("radius"), 0, 0, 100)}
                if any(number(obj.get(key)) for key in ("linetype", "pattern", "colorflag")):
                    object_warn("objectStyle")
            elif kind == "5":
                element = text_style(obj.attrib)
                segments = extract_text([node.attrib for node in obj.findall("textlist/text")],
                                        ("value", "text", "sourcetext"), variables, object_warn,
                                        obj.get("datasource", "0"))
                value = segment_html(segments)
                # DLabel preserves fullwidth separators as visual spacing. Collapse them only
                # when a centered label's part-separated text intentionally fills multiple rows.
                if element["align"] == "center" and element["size"] >= 24 and re.search(r"\u3000{2,}", value):
                    parts = re.split(r"\u3000{2,}", value)
                    if h >= len(parts) * element["size"] * 25.4 / 72:
                        value = "\n".join(parts)
                        element["lineHeight"] = h / len(parts) / (element["size"] * 25.4 / 72)
                element["html"] = value
                fonts.add(element["font"])
            else:
                element = table(obj, variables, object_warn)
                fonts.update(cell["font"] for row in element["cells"] for cell in row)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            del variables[variable_count:]
            object_warn("objectData")
            continue
        if flag(obj.get("hormirror")) or number(obj.get("itemmirror")) or number(obj.get("arrange")):
            object_warn("objectStyle")
        elements.append({**element, "id": uid(), "x": number(obj.get("l")), "y": number(obj.get("t")),
                         "w": w, "h": h, "rot": number(obj.get("rotate")) % 360, "locked": flag(obj.get("lock"))})

    filename = PureWindowsPath(filename).name
    rotation = number(paper.get("rotate"))
    return {"version": 1, "name": PureWindowsPath(filename).stem, "elements": elements, "variables": variables,
            "page": {"w": width, "h": height, "bg": color(paper.get("bgcolor")),
                     "printRotate": int(rotation) if rotation in (90, 180, 270) else "auto"},
            "meta": {"source": "dlabel", "fonts": sorted(fonts), "warnings": warnings,
                     "dlabel": {"filename": filename, "version": root.get("version", ""),
                                "digest": hashlib.sha256(data).hexdigest(),
                                **({"counterImport": 1} if variables else {})}}}, _preview(root)
