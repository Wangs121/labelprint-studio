"""Read a table from Excel (.xlsx) or CSV for list variables and bulk product creation."""
from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

from .errors import AppError

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
CSV_ENCODINGS = ("utf-8-sig", "utf-16", "gb18030", "cp1256")


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "A").group(0)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _worksheets(z: zipfile.ZipFile) -> dict[str, str]:
    names = set(z.namelist())
    if {"xl/workbook.xml", "xl/_rels/workbook.xml.rels"} <= names:
        book = ET.fromstring(z.read("xl/workbook.xml"))
        relations = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        paths = {}
        for rel in relations:
            if not rel.get("Type", "").endswith("/worksheet") or rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target", "")
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
            if path in names:
                paths[rel.get("Id")] = path
        return {sheet.get("name", path): path for sheet in book.findall(f"{NS}sheets/{NS}sheet")
                if (path := paths.get(sheet.get(f"{REL}id")))}
    prefix = "xl/worksheets/"
    return {posixpath.basename(path)[:-4]: path for path in sorted(names)
            if path.startswith(prefix + "sheet") and path.endswith(".xml")}


def _xlsx_rows(z: zipfile.ZipFile, path: str) -> list[list[str]]:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.iter(f"{NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{NS}t")))
    root = ET.fromstring(z.read(path))
    rows: list[list[str]] = []
    for row in root.iter(f"{NS}row"):
        cells: dict[int, str] = {}
        for c in row.iter(f"{NS}c"):
            t = c.get("t")
            v = c.find(f"{NS}v")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{NS}t"))
            elif v is not None and v.text is not None:
                val = v.text
                if re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]
            else:
                val = ""
            cells[_col_index(c.get("r", ""))] = val
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
    return rows


def read_xlsx(data: bytes) -> list[list[str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        path = next(iter(_worksheets(z).values()), None)
        return _xlsx_rows(z, path) if path else []


def _csv_rows(text: str) -> list[list[str]]:
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in text.partition("\n")[0] else csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _decode_csv(data: bytes, encoding: str | None) -> tuple[str, dict]:
    if encoding is not None:
        if encoding in CSV_ENCODINGS:
            try:
                return data.decode(encoding), {"encoding": encoding}
            except UnicodeError:
                pass
        raise AppError("table.encoding_invalid", "The file cannot be read with this encoding.")

    # BOM and valid UTF-8 take precedence. The legacy encodings can accept the same bytes.
    unicode_encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        return data.decode(unicode_encoding), {"encoding": unicode_encoding}
    except UnicodeError:
        if unicode_encoding == "utf-16" or data.startswith(b"\xef\xbb\xbf"):
            raise AppError("table.encoding_invalid", "The file cannot be read with this encoding.") from None
    candidates = {}
    for legacy_encoding in ("gb18030", "cp1256"):
        try:
            candidates[legacy_encoding] = data.decode(legacy_encoding)
        except UnicodeError:
            continue
    if not candidates:
        raise AppError("table.encoding_invalid", "The file cannot be read with this encoding.")
    if len(set(candidates.values())) > 1:
        previews = [{"encoding": name, "sample": text[:1600]} for name, text in candidates.items()]
        return "", {"encodingChoices": previews}
    name, text = next(iter(candidates.items()))
    return text, {"encoding": name}


def read_table(filename: str, data: bytes, sheet: str | None = None, *, with_sheets: bool = False,
               encoding: str | None = None) -> dict:
    name = filename.lower()
    meta = {}
    if name.endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            sheets = _worksheets(z)
            sheet = sheet or next(iter(sheets), None)
            rows = _xlsx_rows(z, sheets[sheet]) if sheet in sheets else []
            if with_sheets:
                meta = {"sheets": list(sheets), "sheet": sheet if sheet in sheets else None}
    else:
        text, csv_meta = _decode_csv(data, encoding)
        if with_sheets or "encodingChoices" in csv_meta:
            meta.update(csv_meta)
        rows = _csv_rows(text)
    rows = [[(c or "").strip() for c in r] for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        return {"columns": [], "rows": [], **meta}
    width = max(len(r) for r in rows)
    header = rows[0] + [""] * (width - len(rows[0]))
    columns = []
    reserved = {h for h in header if h}
    used = set()
    for i, name in enumerate(header):
        base = name or f"Column{i + 1}"
        column, suffix = base, 2
        while column in used or (column in reserved and column != name):
            column = f"{base} ({suffix})"
            suffix += 1
        used.add(column)
        columns.append(column)
    body = [r + [""] * (width - len(r)) for r in rows[1:]]
    return {"columns": columns, "rows": body, **meta}
