import io
import zipfile

from app.tables import NS, REL, read_table


def test_workbook_lists_sheets_and_reads_selected_relationship():
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w") as book:
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{NS[1:-1]}" xmlns:r="{REL[1:-1]}">'
                      '<sheets><sheet name="Orders" r:id="first"/><sheet name="Products" r:id="second"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels", '<Relationships>'
                      '<Relationship Id="first" Type="x/worksheet" Target="worksheets/sheet2.xml"/>'
                      '<Relationship Id="second" Type="x/worksheet" Target="/xl/worksheets/sheet1.xml"/></Relationships>')
        for filename, value in [("sheet2", "0001"), ("sheet1", "0002")]:
            book.writestr(f"xl/worksheets/{filename}.xml", f'<worksheet xmlns="{NS[1:-1]}"><sheetData>'
                          '<row><c r="A1" t="inlineStr"><is><t>Code</t></is></c></row>'
                          f'<row><c r="A2" t="inlineStr"><is><t>{value}</t></is></c></row></sheetData></worksheet>')
    data = workbook.getvalue()
    assert read_table("book.xlsx", data) == {"columns": ["Code"], "rows": [["0001"]]}
    assert read_table("book.xlsx", data, "Products", with_sheets=True) == {
        "columns": ["Code"], "rows": [["0002"]], "sheets": ["Orders", "Products"], "sheet": "Products",
    }
    assert read_table("book.xlsx", data, "Removed", with_sheets=True)["sheet"] is None


def test_csv_supports_chinese_headers_and_keeps_distinct_duplicate_columns():
    csv = "物料编码,名称,名称,名称 (2)\n0001,滤芯,过滤器,组件\n".encode("gb18030")
    assert read_table("parts.csv", csv, encoding="gb18030") == {
        "columns": ["物料编码", "名称", "名称 (3)", "名称 (2)"],
        "rows": [["0001", "滤芯", "过滤器", "组件"]],
    }


def test_ambiguous_csv_returns_previews_without_importing_rows():
    text = "Code,Name\n001,\u0645\u062d\u0645\u062f\n"
    data = text.encode("cp1256")
    assert read_table("parts.csv", data) == {
        "columns": [], "rows": [], "encodingChoices": [
            {"encoding": "gb18030", "sample": data.decode("gb18030")},
            {"encoding": "cp1256", "sample": text},
        ],
    }
    assert read_table("parts.csv", data, encoding="cp1256", with_sheets=True) == {
        "columns": ["Code", "Name"], "rows": [["001", "\u0645\u062d\u0645\u062f"]], "encoding": "cp1256",
    }


def test_unicode_csv_does_not_require_an_encoding_choice():
    text = "Name\n\u0645\u062d\u0645\u062f\n"
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        assert read_table("parts.csv", text.encode(encoding))["rows"] == [["\u0645\u062d\u0645\u062f"]]
