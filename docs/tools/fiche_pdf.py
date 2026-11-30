"""Mise en page commune des fiches techniques PDF (Livrable/Fiche-technique_*.pdf).

Prérequis : reportlab (pip install reportlab==4.2.5) et les polices DejaVu (paquet fonts-dejavu).
Utilisé par gen_fiche_soda.py et gen_fiche_controles.py.
"""
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("DV", FONT_DIR + "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("DVB", FONT_DIR + "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("DVM", FONT_DIR + "DejaVuSansMono.ttf"))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DVB", italic="DV", boldItalic="DVB")

# --------------------------------------------------------------------- palette
INK = colors.HexColor("#1F2D3A")
TITLE = colors.HexColor("#17394D")
ACCENT = colors.HexColor("#2A7F8F")
MUTED = colors.HexColor("#5B6B78")
RULE = colors.HexColor("#D5DEE5")
HEAD_BG = colors.HexColor("#17394D")
ZEBRA = colors.HexColor("#F4F7F9")
FAIL_BG, FAIL_FG = colors.HexColor("#FBE3E0"), colors.HexColor("#A93226")
WARN_BG, WARN_FG = colors.HexColor("#FDF0D5"), colors.HexColor("#9A6700")
SODA_BG, SODA_FG = colors.HexColor("#D5ECD9"), colors.HexColor("#2E7D4F")
INFO_BG, INFO_FG = colors.HexColor("#E2ECF7"), colors.HexColor("#2C5D8F")
STEP_BG = colors.HexColor("#E8EEF3")
NOTE_BG = colors.HexColor("#EEF6F7")

W = A4[0] - 36 * mm      # largeur utile

st = {
    "title": ParagraphStyle("title", fontName="DVB", fontSize=20, leading=25, textColor=TITLE),
    "sub": ParagraphStyle("sub", fontName="DV", fontSize=10, leading=14, textColor=MUTED),
    "h1": ParagraphStyle("h1", fontName="DVB", fontSize=13.5, leading=18, textColor=TITLE, spaceBefore=10, spaceAfter=4),
    "h2": ParagraphStyle("h2", fontName="DVB", fontSize=10.5, leading=14, textColor=ACCENT, spaceBefore=6, spaceAfter=2),
    "body": ParagraphStyle("body", fontName="DV", fontSize=9, leading=13, textColor=INK, alignment=TA_LEFT),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=9, leading=13, textColor=INK, leftIndent=11,
                             bulletIndent=2, spaceAfter=2),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=7.8, leading=10, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="DVB", fontSize=7.8, leading=10, textColor=INK),
    "head": ParagraphStyle("head", fontName="DVB", fontSize=8, leading=10, textColor=colors.white),
    "note": ParagraphStyle("note", fontName="DV", fontSize=8.8, leading=12.5, textColor=INK),
}

# niveau / effet -> (fond, texte)
LEVELS_SODA = {"fail": (FAIL_BG, FAIL_FG), "warn": (WARN_BG, WARN_FG)}


def hexa(color) -> str:
    return color.hexval().replace("0x", "#")


def P(text, style="body"):
    return Paragraph(text, st[style])


def bullets(items, style="bullet"):
    return [Paragraph(t, st[style] if isinstance(style, str) else style, bulletText="•") for t in items]


def code(t):
    return f'<font name="DVM" size="8">{t}</font>'


def note_box(flowables, bg=NOTE_BG, border=ACCENT):
    t = Table([[flowables]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3, border),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    return t


def rules_table(rows, levels=None, header=("Règle", "Niveau", "Ce qui est contrôlé", "Pourquoi"), widths=None):
    """rows : (règle, niveau, contrôle, pourquoi) ; levels : niveau -> (fond, couleur du texte)."""
    levels = levels or LEVELS_SODA
    data = [[P(h, "head") for h in header]]
    lvl_style = ParagraphStyle("lvl", parent=st["cell"], alignment=1)
    for regle, niveau, ctrl, why in rows:
        fg = levels[niveau][1]
        data.append([P(regle, "cellb"), Paragraph(f'<font color="{hexa(fg)}"><b>{niveau}</b></font>', lvl_style),
                     P(ctrl, "cell"), P(why, "cell")])
    widths = widths or (37 * mm, 15.5 * mm, 44 * mm)
    t = Table(data, colWidths=[*widths, W - sum(widths)], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), HEAD_BG), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 4),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 4),
             ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    for i, (_r, niveau, *_x) in enumerate(rows, start=1):
        style.append(("BACKGROUND", (1, i), (1, i), levels[niveau][0]))
        if i % 2 == 0:
            style += [("BACKGROUND", (0, i), (0, i), ZEBRA), ("BACKGROUND", (2, i), (-1, i), ZEBRA)]
    t.setStyle(TableStyle(style))
    return t


def legend(items, step=58 * mm):
    """items : (fond, bordure, texte) ; une case colorée suivie de son libellé."""
    d = Drawing(W, 7 * mm)
    x = 0
    for bg, fg, txt in items:
        d.add(Rect(x, 1.5 * mm, 4 * mm, 4 * mm, fillColor=bg, strokeColor=fg, strokeWidth=0.8))
        d.add(String(x + 5.5 * mm, 2.3 * mm, txt, fontName="DV", fontSize=7.5, fillColor=INK))
        x += step
    return d


def numbered_canvas(footer: str):
    """Canevas qui écrit le pied de page « footer … page X / Y » une fois le nombre de pages connu."""
    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self.setStrokeColor(RULE)
                self.setLineWidth(0.5)
                self.line(18 * mm, 13 * mm, A4[0] - 18 * mm, 13 * mm)
                self.setFont("DV", 7.5)
                self.setFillColor(MUTED)
                self.drawString(18 * mm, 9 * mm, footer)
                self.drawRightString(A4[0] - 18 * mm, 9 * mm, f"page {self._pageNumber} / {total}")
                super().showPage()
            super().save()
    return NumberedCanvas


def build(out: str, story: list, title: str, subject: str, footer: str) -> None:
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=20 * mm, title=title, author="Sport Data Solution", subject=subject)
    doc.build(story, canvasmaker=numbered_canvas(footer))
    print("ok", out)


# --------------------------------------------------------------------- manuel : commandes et sommaire
CODE_BG = colors.HexColor("#F3F5F7")


def code_block(text: str):
    """Bloc de commandes à chasse fixe (espaces conservés), fond gris et filet à gauche."""
    from reportlab.platypus import XPreformatted
    style = ParagraphStyle("codeblock", fontName="DVM", fontSize=7.4, leading=9.6, textColor=INK)
    body = XPreformatted(text.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), style)
    t = Table([[body]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CODE_BG), ("LINEBEFORE", (0, 0), (0, -1), 2.5, MUTED),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def table_of_contents():
    from reportlab.platypus.tableofcontents import TableOfContents
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("toc1", fontName="DVB", fontSize=9.3, leading=13, spaceBefore=1.5, textColor=INK),
                       ParagraphStyle("toc2", fontName="DV", fontSize=8.4, leading=10.8, leftIndent=12, textColor=INK)]
    toc.dotsMinLevel = 0
    return toc


def build_with_toc(out: str, story: list, title: str, subject: str, footer: str) -> None:
    """Comme build(), avec un sommaire paginé : les titres h1 et h2 alimentent table_of_contents()."""
    class TocDoc(SimpleDocTemplate):
        def afterFlowable(self, flowable):
            if isinstance(flowable, Paragraph) and flowable.style.name in ("h1", "h2_toc"):
                level = 0 if flowable.style.name == "h1" else 1
                self.notify("TOCEntry", (level, flowable.getPlainText(), self.page))

    doc = TocDoc(out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                 bottomMargin=20 * mm, title=title, author="Sport Data Solution", subject=subject)
    doc.multiBuild(story, canvasmaker=numbered_canvas(footer))
    print("ok", out)
