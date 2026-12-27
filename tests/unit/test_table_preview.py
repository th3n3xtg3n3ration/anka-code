# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Attached CSV and Excel files as the first rows of a table; read only, cut to a size."""

import base64
import io
import zipfile

from anka.agent.office import MAX_PREVIEW_ROWS, table_rows
from anka.desktop.api import _csv_rows


def _book(cells: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Day" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{cells}</sheetData></worksheet>",
        )
    return buf.getvalue()


def test_excel_cells_sit_under_their_column_letters():
    cells = (
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Name</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>Qty</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>Tea</t></is></c><c r="B2"><v>3</v></c></row>'
    )
    rows, note = table_rows(_book(cells), "t.xlsx", ".xlsx")
    assert rows == [["Name", "", "Qty"], ["Tea", "3", ""]]
    assert note == ""


def test_long_sheet_is_cut_and_says_so():
    cells = "".join(
        f'<row r="{n}"><c r="A{n}" t="inlineStr"><is><t>{n}</t></is></c></row>'
        for n in range(1, MAX_PREVIEW_ROWS + 5)
    )
    rows, note = table_rows(_book(cells), "long.xlsx", ".xlsx")
    assert len(rows) == MAX_PREVIEW_ROWS
    assert "first" in note


def test_csv_keeps_text_as_text_and_cuts_its_rows():
    raw = "a,b\n<script>x</script>,2\n".encode("utf-8")
    assert _csv_rows(raw) == [["a", "b"], ["<script>x</script>", "2"]]
    many = ("1,2\n" * (MAX_PREVIEW_ROWS + 10)).encode("utf-8")
    assert len(_csv_rows(many)) == MAX_PREVIEW_ROWS


def test_a_word_file_is_refused_as_a_table():
    try:
        table_rows(b"PK", "a.docx", ".docx")
    except RuntimeError:
        return
    raise AssertionError("a Word file must not be shown as a table")


def test_the_desktop_call_returns_rows_or_an_error(monkeypatch):
    from anka.desktop import api

    data = base64.b64encode(b"x,y\n1,2\n").decode()
    assert api.Api._preview_table(None, {"name": "a.csv", "data": data})["rows"] == [
        ["x", "y"],
        ["1", "2"],
    ]
    assert api.Api._preview_table(None, {"name": "a.pdf", "data": data})["ok"] is False
