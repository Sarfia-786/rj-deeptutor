"""Render stored text without inference or external resources."""

import csv
from hashlib import sha256
from html import escape
from io import BytesIO, StringIO
import itertools
import re
import sqlite3
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .sources import Guide

Format = Literal["csv", "tsv", "apkg", "docx", "pdf"]
MEDIA = {
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "apkg": "application/octet-stream",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _safe(text: str) -> str:
    return re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)


def _archive(parts) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as zip_file:
        for name, data in parts:
            info = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            zip_file.writestr(info, data, compress_type=ZIP_DEFLATED)
    return buf.getvalue()


def _apkg(guide: Guide, identity: str) -> bytes:
    import genanki

    deck_id = (
        1_000_000_000
        + int.from_bytes(sha256(identity.encode()).digest()[:4], "big") % 1_000_000_000
    )
    deck = genanki.Deck(deck_id, escape(guide.title))
    model = genanki.Model(
        1680793182,
        "RJ DeepTutor Study Card",
        fields=[{"name": "Front"}, {"name": "Back"}],
        templates=[
            {"name": "Study", "qfmt": "{{Front}}", "afmt": "{{FrontSide}}<hr id=answer>{{Back}}"}
        ],
    )
    for item in guide.cards:
        fields = [escape(_safe(value)).replace("\n", "<br>") for value in (item.front, item.back)]
        deck.add_note(
            genanki.Note(model=model, fields=fields, guid=genanki.guid_for(identity, item.key))
        )
    # Building the collection in memory also avoids genanki's temporary file on disk.
    db = sqlite3.connect(":memory:")
    try:
        genanki.Package(deck).write_to_db(
            db.cursor(), 1_600_000_000, itertools.count(1_500_000_000_000 + deck_id * 100)
        )
        db.commit()
        return _archive([("collection.anki2", db.serialize()), ("media", b"{}")])
    finally:
        db.close()


def _docx(guide: Guide) -> bytes:
    from docx import Document
    from docx.shared import RGBColor

    doc = Document()
    # Word limits metadata strings to 255 characters. Keep the full heading.
    doc.core_properties.title = _safe(guide.title)[:255]
    doc.core_properties.author = "RJ DeepTutor"
    doc.sections[0].header.paragraphs[0].text = "RJ DeepTutor  /  Study Guide"
    doc.styles["Heading 2"].font.color.rgb = RGBColor.from_string("245A63")
    doc.add_heading(_safe(guide.title), 0)
    if guide.description:
        doc.add_paragraph(_safe(guide.description), "Subtitle")
    for item in guide.cards:
        doc.add_heading(_safe(item.front), 2)
        doc.add_paragraph(_safe(item.back))
    buf = BytesIO()
    doc.save(buf)
    with ZipFile(buf) as zipped:
        return _archive((name, zipped.read(name)) for name in zipped.namelist())


# Vera has no CJK glyphs. Use the standard PDF CJK fonts for those runs
# without changing how Latin text, mixed-language titles and markup are escaped.
_CJK_RUN = re.compile(
    r"(?P<korean>[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]+)"
    r"|(?P<kana>[\u3040-\u30ff\uff61-\uff9f]+)"
    r"|(?P<han>[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff01-\uff60]+)"
)
_CJK_FONTS = {"han": "STSong-Light", "kana": "HeiseiMin-W3", "korean": "HYSMyeongJo-Medium"}


def _pdf(guide: Guide) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buf = BytesIO()
    styles = getSampleStyleSheet()
    for name, filename in (("StudyText", "Vera.ttf"), ("StudyTitle", "VeraBd.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, filename))
    for name in ("Title", "Heading2", "Heading3", "BodyText"):
        styles[name].fontName = "StudyText" if name == "BodyText" else "StudyTitle"

    def fallback(match):
        font = _CJK_FONTS[match.lastgroup]
        if font not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(UnicodeCIDFont(font))
        return f'<font name="{font}">{match.group()}</font>'

    def paragraph(value, style):
        text = _CJK_RUN.sub(fallback, escape(_safe(value)))
        return Paragraph(text.replace("\n", "<br/>"), styles[style])

    story = [paragraph("RJ DeepTutor / Study Guide", "Heading3"), paragraph(guide.title, "Title")]
    if guide.description:
        story.append(paragraph(guide.description, "BodyText"))
    for item in guide.cards:
        story.extend(
            (Spacer(1, 8), paragraph(item.front, "Heading2"), paragraph(item.back, "BodyText"))
        )
    SimpleDocTemplate(buf, title=_safe(guide.title), author="RJ DeepTutor", invariant=True).build(
        story
    )
    return buf.getvalue()


def render(guide: Guide, fmt: Format, identity: str) -> bytes:
    if fmt == "apkg":
        return _apkg(guide, identity)
    if fmt == "docx":
        return _docx(guide)
    if fmt == "pdf":
        return _pdf(guide)
    sep, label = ("\t", "Tab") if fmt == "tsv" else (",", "Comma")
    buf = StringIO(newline="")
    buf.write(f"#separator:{label}\n#html:false\n")
    writer = csv.writer(buf, delimiter=sep, quoting=csv.QUOTE_ALL, lineterminator="\n")
    for item in guide.cards:
        writer.writerow([_safe(item.front), _safe(item.back)])
    return buf.getvalue().encode()
