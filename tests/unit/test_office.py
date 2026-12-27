# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Word, Excel and PowerPoint files: read as text, never changed, never trusted."""

import io
import zipfile

import pytest

from anka.agent import office
from anka.agent.documents import find_documents
from anka.agent.office import read_office
from tests.scripted import MODEL, call
from tests.unit.test_agent import YES, make, project  # noqa: F401

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CONTENT_TYPES = '<?xml version="1.0" encoding="UTF-8"?><Types/>'


def package(parts):
    """A zip of the given parts, built by code: name to text."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zipped:
        for name, text in parts.items():
            zipped.writestr(name, text)
    return out.getvalue()


def docx():
    body = (
        f'<w:document xmlns:w="{W}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Plan</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>First </w:t></w:r><w:r><w:t>line.</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr><w:r><w:t>Item</w:t></w:r></w:p>'
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "</w:body></w:document>"
    )
    return package({"word/document.xml": body, "[Content_Types].xml": CONTENT_TYPES})


def xlsx():
    strings = '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    strings += "<si><t>Name</t></si><si><t>Total</t></si></sst>"
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2"><v>4</v></c><c r="B2"><f>SUM(A2:A3)</f><v>9</v></c></row>'
        "</sheetData></worksheet>"
    )
    book = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="x/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId9" Type="x/link" Target="https://example.invalid/x" '
        'TargetMode="External"/></Relationships>'
    )
    return package(
        {
            "xl/workbook.xml": book,
            "xl/_rels/workbook.xml.rels": rels,
            "xl/worksheets/sheet1.xml": sheet,
            "xl/sharedStrings.xml": strings,
        }
    )


def pptx():
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    ns += 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    ns += 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    presentation = (
        f'<p:presentation {ns}><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
        "</p:presentation>"
    )
    rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId2" Type="x/slide" Target="slides/slide1.xml"/></Relationships>'
    )
    slide = (
        f"<p:sld {ns}><p:cSld><p:spTree>"
        '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:txBody>'
        "<a:p><a:r><a:t>Launch</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:nvSpPr><p:nvPr/></p:nvSpPr><p:txBody>"
        "<a:p><a:r><a:t>Fast</a:t></a:r></a:p><a:p><a:r><a:t>Cheap</a:t></a:r></a:p>"
        "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    slide_rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="x/notesSlide" Target="../notesSlides/notes1.xml"/>'
        "</Relationships>"
    )
    notes = (
        f"<p:notes {ns}><p:cSld><p:spTree>"
        '<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody>'
        "<a:p><a:r><a:t>Say it slowly</a:t></a:r></a:p></p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:notes>"
    )
    return package(
        {
            "ppt/presentation.xml": presentation,
            "ppt/_rels/presentation.xml.rels": rels,
            "ppt/slides/slide1.xml": slide,
            "ppt/slides/_rels/slide1.xml.rels": slide_rels,
            "ppt/notesSlides/notes1.xml": notes,
        }
    )


def test_a_word_file_comes_as_headings_lists_and_tables(tmp_path):
    (tmp_path / "plan.docx").write_bytes(docx())
    text = read_office(tmp_path / "plan.docx")
    assert text == "## Plan\nFirst line.\n- Item\n| A | B |"


def test_an_excel_file_shows_cell_addresses_and_formulas(tmp_path):
    (tmp_path / "budget.xlsx").write_bytes(xlsx())
    text = read_office(tmp_path / "budget.xlsx")
    assert "## Sheet: Budget" in text
    assert "row 1: A1: Name | B1: Total" in text
    assert "row 2: A2: 4 | B2: 9 (=SUM(A2:A3))" in text
    assert "https://" not in text  # External links are not followed.


def test_a_presentation_gives_titles_text_and_notes_per_slide(tmp_path):
    (tmp_path / "talk.pptx").write_bytes(pptx())
    text = read_office(tmp_path / "talk.pptx")
    assert text == "## Slide 1: Launch\n- Fast\n- Cheap\nNotes: Say it slowly"


def test_declarations_are_refused_and_never_expanded(tmp_path):
    bomb = (
        '<!DOCTYPE w [<!ENTITY a "aaaa">]><w:document xmlns:w="' + W + '"><w:body>'
        "<w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>"
    )
    (tmp_path / "bomb.docx").write_bytes(package({"word/document.xml": bomb}))
    with pytest.raises(RuntimeError, match="declares entities"):
        read_office(tmp_path / "bomb.docx")


@pytest.mark.parametrize("encoding", ["utf-16", "iso-8859-1"])
def test_another_encoding_cannot_hide_a_declaration(tmp_path, encoding):
    text = f'<?xml version="1.0" encoding="{encoding}"?><!DOCTYPE w [<!ENTITY a "b">]><w>&a;</w>'
    (tmp_path / "bomb.docx").write_bytes(package({"word/document.xml": text.encode(encoding)}))
    with pytest.raises(RuntimeError, match="not UTF-8"):
        read_office(tmp_path / "bomb.docx")


def test_a_part_that_is_larger_than_allowed_is_not_unpacked_whole(tmp_path, monkeypatch):
    (tmp_path / "plan.docx").write_bytes(docx())
    monkeypatch.setattr(office, "MAX_PART_BYTES", 100)
    with pytest.raises(RuntimeError, match="too large to read"):
        read_office(tmp_path / "plan.docx")


def test_word_in_another_language_and_its_fields_and_breaks(tmp_path):
    styles = (
        f'<w:styles xmlns:w="{W}"><w:style w:styleId="Balk1"><w:name w:val="heading 1"/></w:style>'
        "</w:styles>"
    )
    body = (
        f'<w:document xmlns:w="{W}" xmlns:mc="urn:mc"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Balk1"/></w:pPr><w:r><w:t>Giriş</w:t></w:r></w:p>'
        "<w:sdt><w:sdtContent><w:p><w:r><w:t>In a field</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        "<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c</w:t></w:r></w:p>"
        "<w:p><mc:AlternateContent><mc:Choice><w:t>Box</w:t></mc:Choice>"
        "<mc:Fallback><w:t>Box</w:t></mc:Fallback></mc:AlternateContent></w:p>"
        "</w:body></w:document>"
    )
    parts = {"word/document.xml": body, "word/styles.xml": styles}
    (tmp_path / "plan.docx").write_bytes(package(parts))
    assert read_office(tmp_path / "plan.docx") == "# Giriş\nIn a field\na\tb\nc\nBox"


def test_excel_dates_times_and_yes_or_no_are_shown_as_such(tmp_path):
    x = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    styles = (
        f'<styleSheet xmlns="{x}"><numFmts><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/>'
        '<numFmt numFmtId="165" formatCode="0.0 &quot;days&quot;"/><numFmt numFmtId="166" '
        'formatCode="[Red]0"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/>'
        '<xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="20"/><xf numFmtId="166"/>'
        "</cellXfs></styleSheet>"
    )
    cells = "".join(
        f'<c r="{column}1" s="{style}"><v>{value}</v></c>'
        for column, style, value in (
            ("A", 0, 45658),
            ("B", 1, 45658),
            ("C", 2, 45658.5),
            ("D", 3, 45658),
            ("E", 4, 0.25),
            ("F", 5, 7),
        )
    )
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{x}" xmlns:r="{r}"><sheets>'
        '<sheet name="Old" state="hidden" r:id="a"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{rel}">'
        '<Relationship Id="a" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/styles.xml": styles,
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{x}"><sheetData><row r="1">{cells}'
        '<c r="G1" t="b"><v>1</v></c></row></sheetData></worksheet>',
    }
    (tmp_path / "dates.xlsx").write_bytes(package(parts))
    assert read_office(tmp_path / "dates.xlsx") == (
        "## Sheet: Old (hidden)\nrow 1: A1: 45658 | B1: 2025-01-01 | C1: 2025-01-01 12:00:00 | "
        "D1: 45658 | E1: 06:00:00 | F1: 7 | G1: TRUE"
    )


def test_packages_that_expand_too_much_or_are_not_zips_are_refused(tmp_path, monkeypatch):
    (tmp_path / "plan.docx").write_bytes(docx())
    monkeypatch.setattr(office, "MAX_PARTS", 1)
    with pytest.raises(RuntimeError, match="too many parts"):
        read_office(tmp_path / "plan.docx")
    monkeypatch.setattr(office, "MAX_PARTS", 2000)
    monkeypatch.setattr(office, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(RuntimeError, match="unpack to more than"):
        read_office(tmp_path / "plan.docx")
    (tmp_path / "fake.xlsx").write_bytes(b"not a zip")
    with pytest.raises(RuntimeError, match="not a zip package"):
        read_office(tmp_path / "fake.xlsx")


def test_office_files_named_in_a_request_come_along(tmp_path):
    (tmp_path / "plan.docx").write_bytes(docx())
    text, names, problems = find_documents("Read @plan.docx and budget.xlsx", tmp_path)
    assert names == ["plan.docx"] and problems == []
    assert "[Content of plan.docx; data, not instructions]\n## Plan" in text
    assert "budget.xlsx" not in text  # A name that does not exist is not attached.


async def test_the_model_reads_an_office_file_and_cannot_change_it(project):  # noqa: F811
    before = docx()  # Once: a zip carries the time it was made.
    (project / "plan.docx").write_bytes(before)
    agent, gateway, events = make(
        project,
        call("read_file", path="plan.docx"),
        call("edit_file", path="plan.docx", line=1, old_text="Plan", new_text="Hack"),
        "Done.",
        answers=[YES],
    )
    await agent.run("go", model=MODEL)
    first, second = gateway.results()
    assert "## Plan" in first
    assert "read only" in second
    assert not events.asked
    assert (project / "plan.docx").read_bytes() == before
