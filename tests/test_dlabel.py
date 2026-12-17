import hashlib
import json
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest

from app import dlabel
from app.errors import AppError
from app.library import Library


def sample(*, grid=False, unsupported=False):
    root = Element("DLabel", version="3.2.8", source="pc")
    paper = SubElement(root, "paper", w="70", h="50", bgcolor="#ffffff")
    objects = SubElement(paper, "labelobjects")
    if grid:
        cells = [{"textList": [{"text": value, "sourcetext": "other", "datasource": 0}],
                  "itemScaleWidth": width, "itemScaleHeight": 7, "fontSize": 9, "alignment": 1}
                 for value, width in [("Code", 18), ("<A & B>", 46)]]
        SubElement(objects, "drawobj", itemtype="12", row="6", column="2", l="3", t="3", w="64", h="42",
                   tablelinewidth="0.2", formDataJson=json.dumps([{"datas": cells}] * 6))
    else:
        text = SubElement(objects, "drawobj", itemtype="5", l="2", t="1", w="64", h="49", alignment="1", fontsize="36")
        SubElement(SubElement(text, "textlist"), "text", value="First\u3000\u3000Second\u3000\u3000Third")
        SubElement(objects, "drawobj", itemtype="2", l="1", t="1", w="68", h="48", linewidth="0.5")
    if unsupported:
        SubElement(objects, "drawobj", itemtype="99", l="2", t="1", w="10", h="10")
    return tostring(root, encoding="utf-8", xml_declaration=True)


def test_import_editable_dlabel_objects_and_report():
    label, _ = dlabel.read("record.ddl", sample(unsupported=True))
    assert (label["page"]["w"], label["page"]["h"]) == (70, 50)
    assert [element["type"] for element in label["elements"]] == ["text", "shape"]
    assert label["elements"][0]["html"] == "First\nSecond\nThird"
    assert label["meta"]["warnings"] == [{"code": "objectType", "index": 3, "kind": "99"}]
    label, _ = dlabel.read("grid.ddl", sample(grid=True))
    table, = label["elements"]
    assert table["columns"] == [18, 46] and table["rows"] == [7] * 6
    assert table["cells"][0][1]["html"] == "&lt;A &amp; B&gt;"


def test_import_numeric_serial_as_an_editable_counter(tmp_path):
    root = Element("DLabel", version="3.2.8", source="pc")
    objects = SubElement(SubElement(root, "paper", w="30", h="10"), "labelobjects")
    text = SubElement(objects, "drawobj", itemtype="5", datasource="2", w="27", h="5", alignment="4", stretch="87")
    segments = SubElement(text, "textlist")
    SubElement(segments, "text", value="{SN} ")
    serial = SubElement(segments, "text", datasource="2", serialtype="0", value="001234567890123",
                        sourcetext="001234567890123", interval="1", repeat="1", addorsub="0",
                        characterlength="15", lengthflag="0", memory="0")
    data = tostring(root)
    label, preview = dlabel.read("serial.ddl", data)
    counter, = label["variables"]
    assert (counter["type"], counter["start"], counter["step"], counter["pad"]) == ("counter", 1234567890123, 1, 15)
    assert label["elements"][0]["html"] == "&#123;SN&#125; {" + counter["name"] + "}"
    assert all(w["code"] != "dynamicText" for w in label["meta"]["warnings"])

    lib = Library(tmp_path)
    legacy = lib.save("serial", {"elements": [], "meta": {"dlabel": {
        "filename": "serial.ddl", "version": "3.2.8", "digest": hashlib.sha256(data).hexdigest()}}})[0]
    converted = lib.open_dlabel("", label, preview)
    assert converted != legacy
    assert lib.read(legacy)["elements"] == []
    assert lib.open_dlabel("", label, preview) == converted

    serial.set("repeat", "2")
    fallback, _ = dlabel.read("serial.ddl", tostring(root))
    assert not fallback["variables"]
    assert fallback["elements"][0]["html"].endswith("001234567890123")
    assert any(w["code"] == "dynamicText" for w in fallback["meta"]["warnings"])


def test_import_reuses_edited_label_and_separates_changed_source(tmp_path):
    lib = Library(tmp_path)
    label, _ = dlabel.read("grid.ddl", sample(grid=True))
    path = lib.open_dlabel("", label, None)
    edited = lib.read(path)
    edited["elements"][0]["cells"][0][1]["html"] = "Edited"
    lib.save(path, edited)
    assert lib.open_dlabel("", label, None) == path
    assert lib.read(path)["elements"][0]["cells"][0][1]["html"] == "Edited"
    label["meta"]["dlabel"]["digest"] = hashlib.sha256(b"new").hexdigest()
    assert lib.open_dlabel("", label, None) != path


def test_legacy_metadata_does_not_block_listing_or_dlabel_import(tmp_path):
    lib = Library(tmp_path)
    legacy_meta = "Legacy label notes"
    legacy_path, _ = lib.save("grid", {"elements": [], "meta": legacy_meta})
    label, preview = dlabel.read("grid.ddl", sample(grid=True))

    assert [entry["path"] for entry in lib.tree()["files"]] == [legacy_path]
    imported_path = lib.open_dlabel("", label, preview)
    assert imported_path != legacy_path
    assert lib.open_dlabel("", label, preview) == imported_path
    assert {entry["path"] for entry in lib.tree()["files"]} == {legacy_path, imported_path}
    assert lib.read(legacy_path)["meta"] == legacy_meta


def test_ddl_requires_a_dlabel_document_and_rejects_dtd():
    for data in (b"<DDL/>", b'<!DOCTYPE DLabel [<!ENTITY a "x">]><DLabel><paper w="1" h="2"/></DLabel>'):
        with pytest.raises(AppError) as error:
            dlabel.read("invalid.ddl", data)
        assert error.value.code == "ddl.invalid"
