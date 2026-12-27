# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The Word and PowerPoint preview: made files only; escaped text; no script, link or external part."""

import io
import zipfile

import pytest

from anka.agent import office
from anka.desktop import office_view
from anka.desktop.start import mascot_png

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
IMG = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
PNG = mascot_png(64)


def _zip(parts):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        for name, data in parts.items():
            package.writestr(name, data)
    return buffer.getvalue()


def _rels(items):
    body = "".join(
        f'<Relationship Id="{i}" Type="{t}" Target="{target}"{mode}/>'
        for i, t, target, mode in items
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{REL}">{body}</Relationships>'
    )


def docx(body_xml, extra=None, rels=None):
    document = (
        f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W}" xmlns:a="{A}" xmlns:r="{R}">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    parts = {
        "word/document.xml": document,
        "word/_rels/document.xml.rels": _rels(rels or []),
        "[Content_Types].xml": "<Types/>",
    }
    parts.update(extra or {})
    return _zip(parts)


def para(text, style="", bold=False, italic=False, numbered=False):
    ppr = ""
    if style or numbered:
        ppr = (
            "<w:pPr>"
            + (f'<w:pStyle w:val="{style}"/>' if style else "")
            + ('<w:numPr><w:ilvl w:val="0"/></w:numPr>' if numbered else "")
            + "</w:pPr>"
        )
    rpr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    return f"<w:p>{ppr}<w:r>{rpr}<w:t>{text}</w:t></w:r></w:p>"


def test_word_headings_emphasis_lists_tables_and_a_picture_show():
    body = (
        para("Report", style="Heading1")
        + para(
            "Plain and ",
        )
        + para("bold", bold=True)
        + para("slanted", italic=True)
        + para("first item", numbered=True)
        + "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Name</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Qty</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>Tea</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>3</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        + '<w:p><w:r><a:blip r:embed="rIdImg"/></w:r></w:p>'
    )
    raw = docx(
        body,
        extra={"word/media/image1.png": PNG},
        rels=[("rIdImg", IMG, "media/image1.png", "")],
    )
    html = office_view.preview(raw, "report.docx", ".docx")
    assert "<h2>Report</h2>" in html
    assert "<strong>bold</strong>" in html and "<em>slanted</em>" in html
    assert "<ul><li>first item</li></ul>" in html
    assert (
        "<table><tr><td>Name</td><td>Qty</td></tr><tr><td>Tea</td><td>3</td></tr></table>" in html
    )
    assert 'src="data:image/png;base64,' in html


def test_text_from_the_file_is_escaped_and_no_script_runs():
    raw = docx(para("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;x&lt;/b&gt;"))
    html = office_view.preview(raw, "x.docx", ".docx")
    assert (
        "<script>alert" not in html
        and "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;x&lt;/b&gt;" in html
    )
    assert "<script" not in html.lower().replace("<script>", "")
    assert "Content-Security-Policy" in html and "default-src 'none'" in html


def test_an_entity_declaration_is_refused():
    raw = _zip(
        {
            "word/document.xml": '<?xml version="1.0"?><!DOCTYPE w [<!ENTITY e "boom">]>'
            f'<w:document xmlns:w="{W}"><w:body/></w:document>',
        }
    )
    with pytest.raises(office_view.OfficeViewError):
        office_view.build(raw, "bomb.docx", ".docx")


def test_an_external_relation_is_not_followed_and_not_shown():
    raw = docx(
        para("linked"),
        rels=[("rIdExt", IMG, "https://example.org/pic.png", ' TargetMode="External"')],
    )
    html = office_view.preview(raw, "links.docx", ".docx")
    assert "example.org" not in html and "<img" not in html


def test_a_file_that_is_not_a_picture_is_left_out():
    raw = docx(
        '<w:p><w:r><a:blip r:embed="rId1"/></w:r></w:p>',
        extra={"word/media/fake.png": b"not a picture at all"},
        rels=[("rId1", IMG, "media/fake.png", "")],
    )
    assert "<img" not in office_view.preview(raw, "fake.docx", ".docx")


def test_a_password_protected_file_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body/></w:document>')
    raw = bytearray(buffer.getvalue())
    local = raw.index(b"PK\x03\x04")
    central = raw.index(b"PK\x01\x02")
    raw[local + 6] |= 0x01  # The encrypted bit, in the local header...
    raw[central + 8] |= 0x01  # ...and in the central directory, where the reader looks.
    with pytest.raises(office_view.OfficeViewError):
        office_view.build(bytes(raw), "locked.docx", ".docx")


def test_too_many_parts_is_refused(monkeypatch):
    monkeypatch.setattr(office, "MAX_PARTS", 2)
    raw = docx(para("x"), extra={"a.txt": "1", "b.txt": "2"})
    with pytest.raises(office_view.OfficeViewError):
        office_view.build(raw, "many.docx", ".docx")


def test_too_much_unpacked_is_refused(monkeypatch):
    monkeypatch.setattr(office, "MAX_UNPACKED_BYTES", 1000)
    raw = docx(para("x"), extra={"big.txt": "a" * 5000})
    with pytest.raises(office_view.OfficeViewError):
        office_view.build(raw, "big.docx", ".docx")


def test_a_presentation_shows_one_card_per_slide_with_title_text_and_picture():
    presentation = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="{P}" xmlns:r="{R}">'
        '<p:sldIdLst><p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId3"/></p:sldIdLst></p:presentation>'
    )
    slide1 = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}"><p:cSld><p:spTree>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
        "<p:txBody><a:p><a:r><a:t>Q3 &amp; goals</a:t></a:r></a:p></p:txBody></p:sp>"
        '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
        "<p:txBody><a:p><a:r><a:t>Ship the desktop</a:t></a:r></a:p><a:p><a:r><a:t>Keep it quiet</a:t></a:r></a:p></p:txBody></p:sp>"
        '<p:pic><p:blipFill><a:blip r:embed="rIdP"/></p:blipFill></p:pic>'
        "</p:spTree></p:cSld></p:sld>"
    )
    slide2 = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="{P}" xmlns:a="{A}"><p:cSld><p:spTree>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="T"/><p:cNvSpPr/><p:nvPr><p:ph type="ctrTitle"/></p:nvPr></p:nvSpPr>'
        "<p:txBody><a:p><a:r><a:t>Thanks</a:t></a:r></a:p></p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:sld>"
    )
    raw = _zip(
        {
            "ppt/presentation.xml": presentation,
            "ppt/_rels/presentation.xml.rels": _rels(
                [("rId2", "x", "slides/slide1.xml", ""), ("rId3", "x", "slides/slide2.xml", "")]
            ),
            "ppt/slides/slide1.xml": slide1,
            "ppt/slides/_rels/slide1.xml.rels": _rels([("rIdP", IMG, "../media/pic.png", "")]),
            "ppt/slides/slide2.xml": slide2,
            "ppt/media/pic.png": PNG,
        }
    )
    html = office_view.preview(raw, "deck.pptx", ".pptx")
    assert html.count('<section class="slide">') == 2
    assert "<h2>Q3 &amp; goals</h2>" in html
    assert "<li>Ship the desktop</li>" in html and "<li>Keep it quiet</li>" in html
    assert 'src="data:image/png;base64,' in html
    assert "<h2>Thanks</h2>" in html


def test_a_file_that_is_neither_word_nor_slides_is_refused():
    with pytest.raises(office_view.OfficeViewError):
        office_view.build(docx(para("x")), "sheet.xlsx", ".xlsx")


def test_the_dark_and_light_pages_set_the_class():
    raw = docx(para("x"))
    assert 'class="dark"' in office_view.preview(raw, "x.docx", ".docx", "dark")
    assert 'class="light"' in office_view.preview(raw, "x.docx", ".docx", "light")


def test_the_window_api_shows_an_attached_office_file_and_refuses_others(monkeypatch):
    import base64

    from anka.desktop import api as api_module
    from anka.desktop import view_window

    opened = []
    monkeypatch.setattr(view_window, "open_window", lambda html, title: opened.append(title))
    raw = docx(para("hello"))
    window = object.__new__(api_module.Api)  # Nothing of the window itself is used here.
    good = window._office_preview(
        {"name": "report.docx", "data": base64.b64encode(raw).decode("ascii")}
    )
    assert good == {"ok": True} and opened == ["report.docx"]
    refused = window._office_preview(
        {"name": "notes.txt", "data": base64.b64encode(raw).decode("ascii")}
    )
    assert refused["ok"] is False and opened == ["report.docx"]
    broken = window._office_preview(
        {"name": "bad.docx", "data": base64.b64encode(b"not a zip").decode("ascii")}
    )
    assert broken["ok"] is False
