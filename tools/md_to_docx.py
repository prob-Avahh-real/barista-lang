"""Minimal Markdown -> DOCX renderer for Crema delivery documents.

Only the subset used by docs/DELIVERY.md is supported, but that subset is
rendered properly: styled headings, real tables, shaded code blocks, lists,
inline code/bold and screenshots with captions.
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

ACCENT = RGBColor(0x8A, 0x4B, 0x1F)
INK = RGBColor(0x24, 0x1C, 0x17)
MUTED = RGBColor(0x6B, 0x54, 0x43)
CODE_INK = RGBColor(0x6D, 0x34, 0x10)
CODE_BG = "F4ECE2"
CODE_BLOCK_BG = "241813"
HEADER_BG = "F3E7D8"
FONT = "PingFang SC"
MONO = "Consolas"

INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def _set_east_asian(style_or_run, font_name: str = FONT) -> None:
    rpr = style_or_run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), font_name)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)


def _shade(element, fill: str) -> None:
    ppr = element.get_or_add_tcPr() if hasattr(element, "get_or_add_tcPr") else element
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def _paragraph_shade(paragraph, fill: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def _paragraph_border(paragraph, color: str = "C97A3E", size: int = 8) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    ppr.append(pbdr)


def _run_shade(run, fill: str) -> None:
    rpr = run._element.get_or_add_rPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    rpr.append(shd)


def _add_inline(paragraph, text: str, size: float = 10.5, base_color=INK) -> None:
    for piece in INLINE_RE.split(text):
        if not piece:
            continue
        if piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            run = paragraph.add_run(piece[2:-2])
            run.bold = True
            run.font.size = Pt(size)
            run.font.color.rgb = base_color
        elif piece.startswith("`") and piece.endswith("`") and len(piece) > 2:
            run = paragraph.add_run(piece[1:-1])
            run.font.name = MONO
            run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), MONO)
            run.font.size = Pt(max(8.5, size - 1.2))
            run.font.color.rgb = CODE_INK
            _run_shade(run, CODE_BG)
        elif piece.startswith("[") and "](" in piece and piece.endswith(")"):
            label = piece[1 : piece.index("](")]
            run = paragraph.add_run(label)
            run.font.size = Pt(size)
            run.font.color.rgb = ACCENT
            run.underline = True
        else:
            run = paragraph.add_run(piece)
            run.font.size = Pt(size)
            run.font.color.rgb = base_color


def _setup(doc: Document) -> None:
    section = doc.sections[0]
    section.top_margin = Mm(17)
    section.bottom_margin = Mm(16)
    section.left_margin = Mm(18)
    section.right_margin = Mm(18)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = INK
    _set_east_asian(normal)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.32

    for name, size, color in (
        ("Heading 1", 15, ACCENT),
        ("Heading 2", 12.5, ACCENT),
        ("Heading 3", 11, RGBColor(0x6B, 0x3B, 0x1A)),
    ):
        style = doc.styles[name]
        style.font.name = FONT
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = color
        _set_east_asian(style)
        style.paragraph_format.space_before = Pt(14)
        style.paragraph_format.space_after = Pt(5)
        style.paragraph_format.keep_with_next = True

    for name in ("List Bullet", "List Number"):
        style = doc.styles[name]
        style.font.name = FONT
        style.font.size = Pt(10.5)
        _set_east_asian(style)
        style.paragraph_format.space_after = Pt(3)
        style.paragraph_format.line_spacing = 1.3


def _add_title(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(10)
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor(0x33, 0x22, 0x18)
    run.font.name = FONT
    _set_east_asian(run)
    _paragraph_border(paragraph)


def _add_code(doc: Document, lines: list[str]) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(10)
    paragraph.paragraph_format.left_indent = Mm(1.5)
    paragraph.paragraph_format.right_indent = Mm(1.5)
    paragraph.paragraph_format.line_spacing = 1.15
    _paragraph_shade(paragraph, CODE_BLOCK_BG)
    run = paragraph.add_run()
    run.font.name = MONO
    run.font.size = Pt(8.8)
    run.font.color.rgb = RGBColor(0xF2, 0xE6, 0xD8)
    for index, line in enumerate(lines):
        run.add_text(line)
        if index < len(lines) - 1:
            run.add_break()


def _table_cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def _add_table(doc: Document, rows: list[list[str]]) -> None:
    cols = max(len(row) for row in rows)
    rows = [row + [""] * (cols - len(row)) for row in rows]
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    # proportional widths from content length, clamped so no column collapses
    lengths = [max(len(re.sub(r"[`*]", "", row[c])) for row in rows) for c in range(cols)]
    weights = [max(6, min(42, length)) for length in lengths]
    total_mm = 174.0
    widths = [max(14.0, total_mm * weight / sum(weights)) for weight in weights]
    scale = total_mm / sum(widths)
    widths = [width * scale for width in widths]

    tbl_pr = table._tbl.tblPr
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:type"), "dxa")
    tbl_w.set(qn("w:w"), str(int(total_mm * 56.7)))
    tbl_pr.append(tbl_w)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "DDCBB7")
        borders.append(element)
    tbl_pr.append(borders)

    for r_index, row in enumerate(rows):
        for c_index, value in enumerate(row):
            cell = table.cell(r_index, c_index)
            cell.width = Mm(widths[c_index])
            tc_pr = cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for edge, size in (("top", 45), ("left", 80), ("bottom", 45), ("right", 80)):
                node = OxmlElement(f"w:{edge}")
                node.set(qn("w:w"), str(size))
                node.set(qn("w:type"), "dxa")
                margins.append(node)
            tc_pr.append(margins)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(2)
            paragraph.paragraph_format.line_spacing = 1.15
            _add_inline(paragraph, value, size=9)
            if r_index == 0:
                for run in paragraph.runs:
                    run.bold = True
                _shade(cell._tc, HEADER_BG)

    header_pr = table.rows[0]._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    header_pr.append(repeat)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


IMG_RE = re.compile(r"<img[^>]*src=\"([^\"]+)\"[^>]*alt=\"([^\"]*)\"[^>]*width=\"(\d+)\"")
MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")


def _add_image(doc: Document, src: str, alt: str, width_px: int, base_dir: Path, count: int) -> None:
    path = (base_dir / src).resolve()
    if not path.exists():
        return
    width_mm = min(174, width_px * 25.4 / 96)
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.add_run().add_picture(str(path), width=Mm(width_mm))
    caption = doc.add_paragraph()
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.space_after = Pt(12)
    run = caption.add_run(f"图 {count} · {alt}")
    run.font.size = Pt(8.5)
    run.font.color.rgb = MUTED
    run.italic = True


def build(source: Path, target: Path) -> None:
    doc = Document()
    _setup(doc)
    doc.core_properties.title = "Crema 交付说明"
    doc.core_properties.author = "Crema"

    lines = source.read_text(encoding="utf-8").splitlines()
    base_dir = source.parent
    index = 0
    image_count = 0
    first_heading = True

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            index += 1
            block: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                block.append(lines[index])
                index += 1
            _add_code(doc, block)
            index += 1
            continue

        if stripped.startswith("|"):
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = _table_cells(lines[index])
                if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells if cell):
                    rows.append(cells)
                index += 1
            if rows:
                _add_table(doc, rows)
            continue

        match = IMG_RE.search(line) or None
        if match:
            image_count += 1
            _add_image(doc, match.group(1), match.group(2), int(match.group(3)), base_dir, image_count)
            index += 1
            continue

        match = MD_IMG_RE.search(line)
        if match:
            image_count += 1
            _add_image(doc, match.group(2), match.group(1), 640, base_dir, image_count)
            index += 1
            continue

        if stripped == "---":
            rule = doc.add_paragraph()
            _paragraph_border(rule, color="E2D3C2", size=4)
            index += 1
            continue

        if stripped.startswith("# "):
            _add_title(doc, stripped[2:].strip())
            index += 1
            continue

        if stripped.startswith("## "):
            doc.add_heading(stripped[3:].strip(), level=1)
            index += 1
            continue

        if stripped.startswith("### "):
            doc.add_heading(stripped[4:].strip(), level=2)
            index += 1
            continue

        if stripped.startswith("> "):
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Mm(4)
            run = paragraph.add_run(stripped[2:].strip())
            run.italic = True
            run.font.color.rgb = MUTED
            index += 1
            continue

        if re.match(r"^[-*] ", stripped):
            paragraph = doc.add_paragraph(style="List Bullet")
            _add_inline(paragraph, stripped[2:].strip())
            index += 1
            continue

        if re.match(r"^\d+\. ", stripped):
            paragraph = doc.add_paragraph(style="List Number")
            _add_inline(paragraph, re.sub(r"^\d+\. ", "", stripped))
            index += 1
            continue

        if not stripped:
            index += 1
            continue

        paragraph = doc.add_paragraph()
        _add_inline(paragraph, stripped)
        index += 1

    doc.save(target)
