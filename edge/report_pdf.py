"""Draws the final report as an A4 PDF (owner, 2027-01-02, decision 0022; design frames
pdf-report-page-1 to 4). `report_pdf` returns the bytes: made in memory, one at a time, never
stored. What it says comes from edge/report.py. Sizes are the design's pixels (794 wide)."""

from __future__ import annotations

import threading
import unicodedata
from functools import lru_cache
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
)

from edge import report, svg

PX = 0.75  # a design pixel in points
W, H = A4
LEFT, RIGHT = 64 * PX, W - 64 * PX
WIDTH = RIGHT - LEFT
INK, BODY, SOFT = "#14121F", "#3D394D", "#565268"
LINE, LINE_DARK, PANEL, ON_INK = "#DCDFE8", "#C9CDDA", "#F4F6FA", "#D6D3E2"
MARK, DASHED = "#FFEE9E", "#6E6A80"
REGULAR, BOLD, ITALIC = "SchibstedGrotesk-Regular", "SchibstedGrotesk-SemiBold", "SchibstedGrotesk-Italic"  # fmt: skip
QUOTE, NAME = "Newsreader-Regular", "Outfit-Bold"
SPARE, SPARE_BOLD = "NotoSans-Regular", "NotoSans-SemiBold"
LOGO, ZOHO = "edge-logo-light.svg", "zoho-crm.svg"
# The page's top edge of the text, by kind of page; the bottom is the same on all.
TOPS = {"first": 137, "later": 131, "lead": 133}
BOTTOM = 1046
_SIGNS = {
    "\u2192": "->",
    "\u2190": "<-",
    "\u2265": ">=",
    "\u2264": "<=",
    "\u2260": "not equal to",
    "\u2713": "yes",
    "\u2714": "yes",
    "\u25cf": "\u2022",
    "\u25aa": "\u2022",
}
_lock = threading.Lock()


# ── text ──
@lru_cache(maxsize=1)
def _letters() -> dict[str, frozenset]:
    """Registers the fonts once; the characters each one has."""
    out = {}
    for name in (REGULAR, BOLD, ITALIC, QUOTE, NAME, SPARE, SPARE_BOLD):
        font = TTFont(name, str(svg.ASSETS / "fonts" / f"{name}.ttf"))
        pdfmetrics.registerFont(font)
        out[name] = frozenset(font.face.charToGlyph)
    return out


def _known(text: str, font: str, spare: str) -> str:
    """The text with only characters one of the two fonts has, so no empty box is drawn: a
    sign becomes its plain form, an emoji is left out, any other letter becomes "?"."""
    has = _letters()

    def ok(s: str) -> bool:
        return all(ord(c) in has[font] or ord(c) in has[spare] for c in s)

    out = []
    for c in unicodedata.normalize("NFC", text):
        plain = _SIGNS.get(c) or unicodedata.normalize("NFKC", c)
        if c.isspace():
            out.append(" ")
        elif ok(c):
            out.append(c)
        elif ok(plain):
            out.append(plain)
        elif unicodedata.category(c)[0] in "LN":
            out.append("?")
    return " ".join("".join(out).split())


def markup(text, font: str = REGULAR, back: str | None = None) -> str:
    """Escaped text for a Paragraph; characters the font lacks are set in the spare one, and
    "{edge}" in the brand's font."""
    spare = SPARE_BOLD if font == BOLD else SPARE
    has = _letters()[font]
    shade = f' backColor="{back}"' if back else ""
    parts = []
    for i, piece in enumerate(str(text).split("{edge}")):
        if i:
            parts.append(f'<font name="{NAME}">edge</font>')
        lead = " " if piece[:1].isspace() else ""
        tail = " " if piece[-1:].isspace() and piece.strip() else ""
        runs: list[list] = []
        for c in lead + _known(piece, font, spare) + tail:
            face = font if ord(c) in has or c == " " else spare
            if runs and (runs[-1][0] == face):
                runs[-1][1] += c
            else:
                runs.append([face, c])
        for face, run in runs:
            inner = escape(run)
            parts.append(
                f'<font name="{face}"{shade}>{inner}</font>' if face != font or back else inner
            )
    return "".join(parts)


class Text(Paragraph):
    """A Paragraph placed as a browser places it: half the spare line height above the
    letters, and the design's letter spacing."""

    def draw(self):
        s = self.style
        self.canv.saveState()
        self.canv.translate(0, -(s.leading - 1.2 * s.fontSize) / 2)
        if s.tight:
            self.canv._code.append(f"{s.tight * s.fontSize:.3f} Tc")
        Paragraph.draw(self)
        self.canv.restoreState()


@lru_cache(maxsize=64)
def _style(size, lead, font, color, tight, before, hang) -> ParagraphStyle:
    return ParagraphStyle(
        "t", fontName=font, fontSize=size * PX, leading=size * lead * PX, tight=tight,
        textColor=HexColor(color), spaceBefore=before * PX, allowWidows=0, allowOrphans=0,
        leftIndent=hang * PX, firstLineIndent=-hang * PX,
        splitLongWords=1, embeddedHyphenation=1,
    )  # fmt: skip


def text(words, size=14, lead=1.45, font=REGULAR, color=INK, tight=0.0, before=0.0, back=None,
         hang=0):  # fmt: skip
    _letters()  # the fonts must be known before a style uses them
    return Text(markup(words, font, back), _style(size, lead, font, color, tight, before, hang))


# ── shapes ──
class Rule(Flowable):
    def __init__(self, color=INK):
        super().__init__()
        self.color = color

    def wrap(self, width, _height):
        self.width = width
        return width, PX

    def draw(self):
        self.canv.setStrokeColor(HexColor(self.color))
        self.canv.setLineWidth(PX)
        self.canv.line(0, PX / 2, self.width, PX / 2)


_DASHES = (
    "M10.1 2.182a10 10 0 0 1 3.8 0", "M13.9 21.818a10 10 0 0 1-3.8 0",
    "M17.609 3.721a10 10 0 0 1 2.69 2.7", "M2.182 13.9a10 10 0 0 1 0-3.8",
    "M20.279 17.609a10 10 0 0 1-2.7 2.69", "M21.818 10.1a10 10 0 0 1 0 3.8",
    "M3.721 6.391a10 10 0 0 1 2.7-2.69", "M6.391 20.279a10 10 0 0 1-2.69-2.7",
)  # fmt: skip


class Mark(Flowable):
    """The status marks of the pages (lucide): a tick in a filled circle for "good", the
    dashed circle for "open", a cross in a circle for "bad"."""

    def __init__(self, state: str, size: float):
        super().__init__()
        self.state, self.size = state, size * PX

    def wrap(self, *_):
        return self.size, self.size

    def draw(self):
        c = self.canv
        c.saveState()
        c.translate(0, self.size)
        c.scale(self.size / 24, -self.size / 24)
        c.setLineWidth(2)
        c.setLineCap(1)
        c.setLineJoin(1)
        c.setStrokeColor(HexColor(DASHED if self.state == "open" else INK))
        if self.state == "open":
            for d in _DASHES:
                svg.draw_path(c, d, False, True)
        else:
            c.setFillColor(HexColor(INK))
            c.circle(12, 12, 10, stroke=1, fill=int(self.state == "good"))
            if self.state == "good":
                c.setStrokeColor(HexColor("#FFFFFF"))
                svg.draw_path(c, "m16 9-5.5 5.5L8 12", False, True)
            else:
                svg.draw_path(c, "m15 9-6 6", False, True)
                svg.draw_path(c, "m9 9 6 6", False, True)
        c.restoreState()


# ── tables ──
def table(rows, widths, pad=9, line=LINE, head=False, extra=(), lined=-1) -> Table:
    """Rows with a line under each. A row moves to the next page whole; only one taller than
    a page is split. With `head` the first row is repeated on each page. `lined`: the last
    row with a line."""
    widths = [w * PX for w in widths]
    return Table(
        rows,
        colWidths=widths,
        repeatRows=int(head),
        splitInRow=1,
        hAlign="LEFT",
        style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-2, -1), 14 * PX),
            ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), pad * PX),
            ("BOTTOMPADDING", (0, 0), (-1, -1), pad * PX),
            ("LINEBELOW", (0, 0), (-1, lined), PX, HexColor(line)),
            *extra,
        ],
    )


def pairs(rows, first: int, strong=()) -> Table:
    """Label and value; a value can be a list of lines."""
    return table(
        [
            [
                text(k, color=SOFT),
                [
                    text(x, font=BOLD if k in strong else REGULAR, before=5 if i else 0)
                    for i, x in enumerate(v if isinstance(v, list) else [v])
                ],
            ]
            for k, v in rows
        ],
        (first, 666 - first),
    )


# ── sections ──
def _high(flowables) -> float:
    return sum(f.wrap(WIDTH, 10 * H)[1] + f.getSpaceBefore() for f in flowables)


PAGE = (BOTTOM - max(TOPS.values())) * PX


def _start(part: list, least: float) -> list:
    """The part on this page if all of it fits; otherwise on the next one; a part longer than
    a page starts where at least `least` of it fits."""
    whole = _high(part)
    return [CondPageBreak((whole if whole <= PAGE else min(least, PAGE)) + 1), *part]


def _rows_high(t: Table, n: int) -> float:
    t.wrap(WIDTH, 10 * H)
    return sum(t._rowHeights[:n])


def heading(words: str, before=30) -> list:
    return [
        text(words, 19, 1.25, BOLD, tight=-0.01, before=before),
        Spacer(0, 9 * PX),
        Rule(),
    ]


def section(title: str, body: Table, rows: int = 2, before=30) -> list:
    head = heading(title, before)
    return _start([*head, body], _high(head) + _rows_high(body, rows))


def _prose(texts: list[str], before: float) -> list:
    return [text(t, lead=1.55, color=BODY, before=10 if i else before) for i, t in enumerate(texts)]


def _first(d: dict) -> list:
    out = [text(d["title"], 28, 1.15, BOLD, tight=-0.025)]
    if d["headline"]:
        out.append(text(d["headline"], 17, before=6))
    cells = []
    for i, (label, value, line) in enumerate(d["boxes"]):
        ink, soft = ("#FFFFFF", ON_INK) if i == 0 else (INK, SOFT)
        cells.append([text(label, 13, 1.5, color=soft),
                      text(value, 18, 1.25, BOLD, ink, tight=-0.015, before=2),
                      *([text(line, 13, 1.4, color=soft, before=3)] if line else [])])  # fmt: skip
        cells.append("")
    box = (666 - 15) / 4
    look = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 14 * PX),
        ("RIGHTPADDING", (0, 0), (-1, -1), 14 * PX),
        ("TOPPADDING", (0, 0), (-1, -1), 13 * PX),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 13 * PX),
    ]
    for i in range(0, 7, 2):
        look.append(("BACKGROUND", (i, 0), (i, 0), HexColor(PANEL if i else INK)))
    out += [
        Spacer(0, 20 * PX),
        Table([cells[:-1]], colWidths=[w * PX for w in (box, 5) * 3 + (box,)], style=look),
    ]
    if d["summary"]:
        head = heading("Executive summary")
        prose = _prose(d["summary"], 12)
        out += _start([*head, *prose], _high(head) + 80 * PX)
    return out + section("Decision", pairs(d["decision"], 244, ("Final decision",)))


def _analysis(parts: list[dict]) -> list:
    blocks = []
    for p in parts:
        prose = _prose(p["texts"], 4)
        blocks.append([text(p["title"], 15, 1.35, BOLD, before=16), *prose])
    head = heading("Company analysis")
    first = min(_high(blocks[0]), 140 * PX)
    out = _start([*head, *(f for b in blocks for f in b)], _high(head) + first)
    if _high(out[1:]) > PAGE:  # longer than a page: each text stays with its own title
        out = [*_start([*head, *blocks[0]], _high(head) + first)]
        for b in blocks[1:]:
            out += _start(b, 80 * PX)
    return out


def _questions(rows: list[dict]) -> list:
    body = [[text("Question", 13, color=SOFT), text("Why it matters", 13, color=SOFT)]]
    body += [[text(q["question"]), text(q["meaning"])] for q in rows]
    return section("Questions for the first call", table(body, (387, 279), head=True))


def _reach(r: dict) -> list:
    if r["rows"]:
        return section(r["title"], pairs(r["rows"], 244))
    part = [*heading(r["title"]), text(r["line"], color=BODY, before=12)]
    return _start(part, _high(part))


def _answers(rows: list[dict]) -> list:
    body = []
    for a in rows:
        proof = []
        if a["quote"]:
            proof.append(text(a["quote"], 16, 1.5, QUOTE, back=MARK))
        if a["source"]:
            proof.append(text(a["source"], 13, color=SOFT, before=3))
        if a["note"]:
            small = {"size": 13, "color": SOFT, "before": 3} if a["quote"] else {}
            proof.append(text(a["note"], **small))
        proof += [text(f"\u2022 {r}", 13, before=3, hang=10) for r in a["rules"]]
        body.append([Mark(a["state"], 18),
                     [text(a["question"], color=SOFT), text(a["answer"], font=BOLD)], proof])  # fmt: skip
    nudge = ("TOPPADDING", (0, 0), (0, -1), 12 * PX)
    return section(
        "Five key questions", table(body, (40, 253, 373), 11, LINE_DARK, extra=[nudge]), 1
    )


def _findings(rows: list[dict]) -> list:
    def result(ok: bool) -> Table:
        words = text("Confirmed" if ok else report.TO_CONFIRM)
        return Table([[Mark("good" if ok else "open", 17), words]], colWidths=[25 * PX, 121 * PX],
                     hAlign="LEFT", style=[("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (0, 0), 1.5 * PX),
                            ("TOPPADDING", (1, 0), (1, 0), 0),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                            ("VALIGN", (0, 0), (-1, -1), "TOP")])  # fmt: skip

    body = [[text("Finding", 13, color=SOFT), text("Result", 13, color=SOFT)]]
    body += [[text(r["text"], font=BOLD), result(r["confirmed"])] for r in rows]
    closing = "For sources and supporting evidence, refer to the full analysis in {edge}."
    body.append([text(closing, 13, 1.5, ITALIC, SOFT), ""])
    last = min(3, len(rows)) + 1
    extra = [
        ("SPAN", (0, -1), (-1, -1)),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 0),
        ("NOSPLIT", (0, -last), (-1, -1)),
    ]
    found = table(body, (520, 146), 10, head=True, extra=extra, lined=-2)
    return section("Key findings", found, 4 if len(rows) > 5 else len(body))


def _lead(lead: dict) -> list:
    out = [text("Zoho CRM lead record", 22, 1.25, BOLD, tight=-0.02)]
    out += section("Lead information", pairs(lead["info"], 204, ("Company",)), before=12)
    if lead["description"]:
        rows = pairs(lead["description"], 204, ("Outcome",))
        out += section("Lead description", rows, before=20)
    if lead["missing"]:
        out.append(text(lead["missing"], color=SOFT, before=14))
    return out


def _story(d: dict) -> list:
    out = [NextPageTemplate("later"), *_first(d)]
    later: list = []
    if d["analysis"]:
        later += _analysis(d["analysis"])
    if d["questions"]:
        later += _questions(d["questions"])
    if d["reach"]:
        later += _reach(d["reach"])
    if d["answers"]:
        later += _answers(d["answers"])
    if d["findings"]:
        later += _findings(d["findings"])
    if later:
        out += [PageBreak(), *later]
    if d["lead"]:
        out += [NextPageTemplate("lead"), PageBreak(), *_lead(d["lead"])]
    return out


# ── pages ──
class _Pages(Canvas):
    """Draws the footers at the end, when the number of pages is known."""

    names = ""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._done: list[dict] = []
        self.kind = "first"

    def showPage(self):
        self._done.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        pages = self._done
        for i, page in enumerate(pages):
            self.__dict__.update(page)
            on = i + 1 < len(pages) and pages[i + 1]["kind"] == "lead" == page["kind"]
            self._footer(f"Page {i + 1} of {len(pages)}", on)
            super().showPage()
        super().save()

    def _footer(self, number: str, runs_on: bool) -> None:
        self.setStrokeColor(HexColor(LINE))
        self.setLineWidth(PX)
        self.line(LEFT, H - 1060.5 * PX, RIGHT, H - 1060.5 * PX)
        side = 90 * PX
        for words, x, width, align in (
            (self.names, LEFT, WIDTH - side, 0),
            (number, RIGHT - side, side, 2),
        ):
            p = Paragraph(markup(words), _footer_style(align))
            _, high = p.wrap(width, H)
            p.drawOn(self, x, H - 1071 * PX - high)
        if runs_on:
            self.setFillColor(HexColor(INK))
            self.setFont(BOLD, 12 * PX)
            self.drawCentredString(W / 2, H - 1050 * PX, "PTO")


@lru_cache(maxsize=2)
def _footer_style(align: int) -> ParagraphStyle:
    return ParagraphStyle(
        "f", fontName=REGULAR, fontSize=12 * PX, leading=16 * PX, textColor=HexColor(SOFT),
        alignment=align, splitLongWords=1,
    )  # fmt: skip


def _header(kind: str, d: dict):
    def draw(canvas, _doc):
        canvas.kind = kind
        logo, middle, line = {"first": (34, 73, 112.5), "later": (26, 72, 104.5),
                              "lead": (26, 74, 108.5)}[kind]  # fmt: skip
        svg.draw(canvas, LOGO, LEFT, H - (middle + logo / 2) * PX, logo * PX)
        canvas.setStrokeColor(HexColor(INK if kind == "first" else LINE))
        canvas.setLineWidth(PX)
        canvas.line(LEFT, H - line * PX, RIGHT, H - line * PX)
        if kind == "lead":
            high = 43 * PX
            svg.draw(canvas, ZOHO, RIGHT - svg.size(ZOHO, high), H - 52 * PX - high, high)
            return
        canvas.setFillColor(HexColor(SOFT))
        canvas.setFont(REGULAR, 13 * PX)
        top = 69 if kind == "first" and d["analysed"] else 76
        canvas.drawRightString(RIGHT, H - top * PX, "Client compatibility report")
        if kind == "first" and d["analysed"]:
            canvas.drawRightString(RIGHT, H - 88 * PX, f"Analysed {d['analysed']}")

    return draw


def draw(d: dict) -> bytes:
    """The PDF of a report's data (edge/report.data)."""
    _letters()
    out = BytesIO()
    doc = BaseDocTemplate(
        out, pagesize=A4, title=d["title"], author="edge", subject="Client compatibility report",
        creator="edge", lang="en",
    )  # fmt: skip
    for kind, top in TOPS.items():
        frame = Frame(LEFT, H - BOTTOM * PX, WIDTH, (BOTTOM - top) * PX, 0, 0, 0, 0, id=kind)
        doc.addPageTemplates(PageTemplate(kind, [frame], onPage=_header(kind, d)))
    doc.build(_story(d), canvasmaker=type("Pages", (_Pages,), {"names": d["names"]}))
    return out.getvalue()


def report_pdf(repo, run: dict) -> bytes:
    """One run's final report. One at a time: the server has little memory."""
    with _lock:
        return draw(report.data(repo, run))
