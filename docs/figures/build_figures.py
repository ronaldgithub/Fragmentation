"""
Builds the figures for the course in docs/ and puts them in the lessons.

    python docs/figures/build_figures.py

Figure n of lesson NN is written twice:
  docs/figures/<lesson-file-stem>_fig_<n>.svg   standalone image, styles
                                                embedded, shown in the lesson
  docs/figures/<lesson-file-stem>_fig_<n>.html  full-size page with title,
                                                description and navigation

In the lesson, each figure is an image line followed by a caption:

    [![Figure NN.n: <title>](figures/<stem>_fig_<n>.svg)](figures/<stem>_fig_<n>.html)

    *Figure NN.n: <title>.* [Open the drawing](figures/<stem>_fig_<n>.html)

The script finds those image lines (or an old ```text block, which it
replaces) in order, and rewrites them. Running it again changes nothing,
so edit FIGURES below (titles, descriptions, drawings), not the output.
"""

import html
import math
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
DOCS = HERE.parent

LESSONS = {
    1: ("01-pages-extents-btree", "Pages, extents and the B-tree"),
    2: ("02-two-kinds-of-fragmentation", "Two kinds of fragmentation"),
    3: ("03-how-the-setup-breaks-tables", "How the setup breaks the tables"),
    4: ("04-what-the-dmv-says", "What the DMV says"),
    5: ("05-cost-from-disk", "What it costs from disk"),
    6: ("06-distance-to-next-page", "Distance to the next page"),
    7: ("07-allocation-order-scans", "Allocation order scans"),
    8: ("08-cost-in-memory", "What it costs in memory"),
    9: ("09-page-compression", "Does page compression help?"),
    10: ("10-what-to-do-in-real-life", "What to do in real life"),
    11: ("11-commandlog-basics", "What Ola's CommandLog already records"),
    12: ("12-index-analysis-procedure", "dbo.IndexAnalysis"),
    13: ("13-reporting-on-commandlog", "Reporting on CommandLog"),
}


# --------------------------------------------------------------------------
# SVG helpers
# --------------------------------------------------------------------------

def esc(s):
    return html.escape(str(s), quote=True)


def R(x, y, w, h, cls="box", rx=6, extra=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" class="{cls}" {extra}/>'


def T(x, y, s, cls="", a="middle", lh=18):
    """Text. A list makes several lines, lh pixels apart."""
    lines = s if isinstance(s, (list, tuple)) else [s]
    anchor = {"middle": "middle", "start": "start", "end": "end"}[a]
    if len(lines) == 1:
        return f'<text x="{x}" y="{y}" text-anchor="{anchor}" class="{cls}">{esc(lines[0])}</text>'
    spans = "".join(
        f'<tspan x="{x}" dy="{0 if i == 0 else lh}">{esc(line)}</tspan>'
        for i, line in enumerate(lines)
    )
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" class="{cls}">{spans}</text>'


def L(x1, y1, x2, y2, cls="ln", m=None, both=False):
    me = f' marker-end="url(#{m})"' if m else ""
    ms = f' marker-start="url(#{m})"' if (m and both) else ""
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="{cls}"{me}{ms}/>'


def P(d, cls="ln", m=None):
    me = f' marker-end="url(#{m})"' if m else ""
    return f'<path d="{d}" class="{cls}"{me}/>'


def arc(x1, x2, y, h, cls="ln", m=None, down=False):
    """A curve from (x1, y) to (x2, y), bulging up (or down) by about h."""
    s = 1 if down else -1
    c = y + s * h * 4 / 3
    return P(f"M{x1},{y} C{x1},{c} {x2},{c} {x2},{y}", cls, m)


def page(x, y, w, h, frac=1.0, label=None, fill="fill", pg="pg", lcls="plbl"):
    """A page: an outline, filled from the bottom to frac."""
    out = [R(x, y, w, h, pg, 4)]
    if frac > 0:
        fh = (h - 4) * frac
        out.append(R(x + 2, y + h - 2 - fh, w - 4, fh, fill, 2))
    if label is not None:
        small = "xs" in lcls
        cw = len(str(label)) * (7 if small else 8) + 10
        ch = 16 if small else 19
        out.append(R(x + w / 2 - cw / 2, y + h / 2 - ch / 2, cw, ch, "chip", 4))
        out.append(T(x + w / 2, y + h / 2 + (4 if small else 5), label, lcls))
    return "".join(out)


def brace(x1, x2, y, label=None, cls="ln", tcls="sm", up=False):
    d = -8 if up else 8
    out = [P(f"M{x1},{y} L{x1},{y + d} L{x2},{y + d} L{x2},{y}", cls)]
    if label:
        ty = y + d - 8 if up else y + d + 18
        out.append(T((x1 + x2) / 2, ty, label, tcls))
    return "".join(out)


def badge(x, y, s, cls="b-muted", a="middle", w=None):
    w = w or (len(s) * 7.2 + 18)
    x0 = x - w / 2 if a == "middle" else (x if a == "start" else x - w)
    return R(x0, y - 15, w, 22, cls, 11) + T(x0 + w / 2, y, s, cls + "-t")


def box(x, y, w, h, lines, cls="box", tcls="bt", lh=18, first_bold=True):
    lines = lines if isinstance(lines, (list, tuple)) else [lines]
    out = [R(x, y, w, h, cls, 8)]
    n = len(lines)
    top = y + h / 2 - (n - 1) * lh / 2 + 5
    for i, line in enumerate(lines):
        c = tcls + (" strong" if (i == 0 and first_bold and n > 1) else "")
        out.append(T(x + w / 2, top + i * lh, line, c))
    return "".join(out)


def note(x, y, title, lines, tcls="strong", lcls="sm"):
    return T(x, y, title, tcls, "start") + T(x, y + 20, lines, lcls, "start")


MARKERS = "".join(
    f'<marker id="{mid}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" '
    f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="{cls}"/></marker>'
    for mid, cls in [
        ("ah", "mk"),
        ("ahd", "mk-data"),
        ("ahg", "mk-good"),
        ("ahb", "mk-bad"),
        ("ahw", "mk-warn"),
    ]
) + (
    '<pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
    '<rect width="8" height="8" class="hatch-bg"/><line x1="0" y1="0" x2="0" y2="8" class="hatch-ln"/></pattern>'
)


def svg(h, body, title, w=960):
    return (
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}" '
        f'xmlns="http://www.w3.org/2000/svg"><defs>{MARKERS}</defs>{body}</svg>'
    )


def svg_css():
    """The colour tokens and SVG rules of figure.css, for a standalone .svg."""
    css = (HERE / "figure.css").read_text(encoding="utf-8")
    tokens = css[css.index(":root {"):css.index("* { box-sizing")]
    rules = css[css.index("/* ---------- SVG: text"):]
    return tokens + "svg .svg-bg { fill: var(--surface); stroke: var(--line); }\n" + rules


def svg_file(h, body, title, desc, w=960):
    """A standalone image: same drawing, with its own background and styles."""
    W, H = w + 32, h + 32
    return (
        f'<svg width="{W}" height="{H}" viewBox="-16 -16 {W} {H}" role="img" '
        f'aria-labelledby="t d" xmlns="http://www.w3.org/2000/svg">\n'
        f'<title id="t">{esc(title)}</title><desc id="d">{esc(desc)}</desc>\n'
        f'<style><![CDATA[\n{svg_css()}]]></style>\n'
        f'<defs>{MARKERS}</defs>\n'
        f'<rect x="-15" y="-15" width="{w + 30}" height="{h + 30}" rx="14" class="svg-bg"/>\n'
        f'{body}\n</svg>\n'
    )


def strip_x(i, x0, step):
    return x0 + i * step


# --------------------------------------------------------------------------
# Lesson 01
# --------------------------------------------------------------------------

def f1_1():
    o = [R(60, 20, 400, 460, "pg-big", 10)]
    o.append(R(60, 20, 400, 80, "hdr", 10))
    o.append(T(80, 46, "Page header · 96 bytes", "strong", "start"))
    o.append(T(80, 68, "page id 1:1234", "mono sm", "start"))
    o.append(T(80, 88, "previous page 1:1233", "mono sm-data", "start"))
    o.append(T(270, 88, "next page 1:1235", "mono sm-data", "start"))
    for i, lab in enumerate(["row 1", "row 2", "row 3", "row 4", "row 5", "…", "row 23"]):
        y = 112 + i * 34
        if lab == "…":
            o.append(T(260, y + 18, "…", "muted"))
        else:
            o.append(R(76, y, 368, 26, "row", 4))
            o.append(T(92, y + 18, lab, "sm-ink", "start"))
    o.append(R(76, 352, 368, 66, "free-area", 6))
    o.append(T(260, 390, "free space", "sm"))
    o.append(R(76, 428, 368, 40, "slot-bg", 6))
    o.append(T(92, 453, "slot array", "sm-ink", "start"))
    for i in range(16):
        o.append(R(432 - (i + 1) * 14, 438, 11, 20, "slot", 2))
    for y, title, lines in [
        (52, "Page header", ["What the page is, which object owns it,", "and the previous / next page pointers."]),
        (205, "Rows", ["About 8,060 bytes are available for rows.", "Demo rows ≈ 340 bytes → about 23 per page."]),
        (378, "Free space", ["Unused bytes. They cost disk space and", "memory, just like used ones."]),
        (440, "Slot array", ["2 bytes per row: where each row starts,", "in key order."]),
    ]:
        o.append(L(462, y - 5, 500, y - 5, "ln dash"))
        o.append(note(510, y, title, lines))
    return 500, "".join(o)


def f1_2():
    o = [T(30, 32, "data file", "h", "start")]
    xs = []
    for i in range(16):
        x = 40 + i * 54 + (24 if i >= 8 else 0)
        xs.append(x)
        o.append(page(x, 48, 50, 60, 1, str(1232 + i), lcls="plbl xs"))
    o.append(T(22, 84, "…", "muted"))
    o.append(T(944, 84, "…", "muted"))
    o.append(brace(xs[0], xs[7] + 50, 118, "extent 154 · 8 pages · 64 KB", "ln", "sm-ink"))
    o.append(brace(xs[8], xs[15] + 50, 118, "extent 155 · 8 pages · 64 KB", "ln", "sm-ink"))
    o.append(R(40, 180, 884, 34, "band-data", 8))
    o.append(T(482, 202, "read-ahead: up to 64 neighbouring pages (512 KB) in one read", "bt strong"))
    o.append(T(482, 248, "Page n sits at byte n × 8,192 in the file, so pages 1232 and 1233 are neighbours on disk.", "sm"))
    return 270, "".join(o)


def f1_3():
    o = []
    for y, s in [(57, "root · level 2"), (167, "intermediate · level 1"), (310, "leaf · level 0")]:
        o.append(T(20, y, s, "h", "start"))
    o.append(box(470, 30, 200, 44, "1 | 1.1M | 2.2M", "box", "mono bt"))
    l1 = [(250, "1 | 23 | 46 …"), (485, "1.1M | 1.5M …"), (720, "2.2M | …")]
    for x, s in l1:
        o.append(box(x, 140, 170, 44, s, "box", "mono bt"))
    # root -> level 1
    o.append(L(540, 74, 335, 140, "ln"))
    o.append(L(570, 74, 570, 140, "ln-good thick"))
    o.append(L(600, 74, 805, 140, "ln"))
    leaves = ["1–23", "24–46", "47–69", None, "1.5M", None, "3M"]
    cx = {}
    for i, lab in enumerate(leaves):
        x = 200 + i * 104
        if lab is None:
            o.append(T(x + 42, 312, "…", "muted"))
            continue
        cx[i] = x + 42
        hl = lab == "1.5M"
        o.append(page(x, 280, 84, 54, 0.97, lab, "fill-good" if hl else "fill", "pg-hl" if hl else "pg"))
    for i in range(6):
        x1 = 200 + i * 104 + 84
        o.append(L(x1 + 2, 307, x1 + 18, 307, "ln-data", "ahd", both=True))
    for i in (0, 1, 2):
        o.append(L(335, 184, cx[i], 280, "ln"))
    o.append(L(570, 184, cx[4], 280, "ln-good thick"))
    o.append(T(560, 362, "⟷ previous / next page pointers: the page chain", "sm-data"))
    o.append(T(560, 392, "A seek for id = 1,500,000 reads one page per level: root → intermediate → leaf, 3 pages.", "sm"))
    return 410, "".join(o)


def chain_strip(o, keys, x0, y, w, step, h, frac, fill, arcs_cls, m, down=False, scale=0.1, cap=70, base=12):
    pos = {}
    for i, k in enumerate(keys):
        x = x0 + i * step
        pos[k] = x + w / 2
        o.append(page(x, y, w, h, frac, str(k), fill))
    ks = sorted(k for k in keys if isinstance(k, int))
    for a, b in zip(ks, ks[1:]):
        dx = abs(pos[b] - pos[a])
        hh = min(cap, base + dx * scale)
        yy = y + h if down else y
        o.append(arc(pos[a], pos[b], yy, hh, arcs_cls, m, down))
    return pos


def f1_4():
    o = [T(30, 36, "Index order scan", "title", "start"),
         T(30, 58, "follow the page chain, in key order 1 → 2 → 3 …", "sm", "start")]
    keys = [3, 1, 4, 2, 6, 5, 8, 7]
    o.append(T(130, 164, "file", "sm", "end"))
    chain_strip(o, keys, 150, 130, 70, 84, 56, 0.97, "fill", "ln-data", "ahd", scale=0.12, cap=48, base=14)
    o.append(T(30, 240, "Allocation order scan", "title", "start"))
    o.append(T(30, 262, "ask the IAM which extents belong to the index, and read them front to back", "sm", "start"))
    o.append(T(130, 324, "file", "sm", "end"))
    for i, k in enumerate(keys):
        o.append(page(150 + i * 84, 290, 70, 56, 0.97, str(k)))
    o.append(L(150, 366, 822, 366, "ln-good thick", "ahg"))
    o.append(T(486, 392, "one pass, front to back: the page chain is ignored", "sm-good"))
    return 410, "".join(o)


def f1_5():
    o = [T(40, 36, "Next page is close", "title good", "start")]
    for i in range(4):
        x = 40 + i * 92
        o.append(page(x, 70, 84, 56, 0.97, f"p{i + 1}"))
        if i < 3:
            o.append(L(x + 85, 98, x + 91, 98, "ln-data", "ahd"))
    o.append(brace(40, 400, 134, "one big read", "ln-good", "sm-good strong"))
    o.append(T(510, 36, "Next page is far away", "title bad", "start"))
    order = ["p1", "p3", "p2", "p4"]
    pos = {}
    for i, k in enumerate(order):
        x = 510 + i * 120
        pos[k] = x + 30
        o.append(page(x, 70, 60, 56, 0.97, k))
        if i < 3:
            o.append(T(x + 90, 102, "· · ·", "muted"))
    for a, b in [("p1", "p2"), ("p2", "p3"), ("p3", "p4")]:
        o.append(arc(pos[a], pos[b], 126, 14 + abs(pos[b] - pos[a]) * 0.12, "ln-bad", "ahb", down=True))
    o.append(T(720, 212, "each hop is its own small read", "sm-bad strong"))
    return 230, "".join(o)


# --------------------------------------------------------------------------
# Lesson 02
# --------------------------------------------------------------------------

def f2_1():
    o = [T(40, 34, "In order", "title good", "start"),
         T(40, 54, "each next page is the next page in the file", "sm", "start")]
    for i in range(5):
        x = 160 + i * 110
        o.append(page(x, 74, 80, 50, 0.97, str(i + 1)))
        if i < 4:
            o.append(L(x + 82, 99, x + 108, 99, "ln-good", "ahg"))
            o.append(badge(x + 95, 150, "yes", "b-good"))
    o.append(badge(820, 104, "0% fragmented", "b-good", w=150))
    o.append(T(40, 214, "Out of order", "title bad", "start"))
    o.append(T(40, 234, "each next page is somewhere else", "sm", "start"))
    keys = [1, 3, 5, 2, 4]
    pos = {}
    for i, k in enumerate(keys):
        x = 160 + i * 110
        pos[k] = x + 40
        o.append(T(x + 40, 258, "abcde"[i], "sm"))
        o.append(page(x, 266, 80, 50, 0.97, str(k)))
    for a in range(1, 5):
        dx = abs(pos[a + 1] - pos[a])
        hh = 16 + dx * 0.12
        o.append(arc(pos[a], pos[a + 1], 316, hh, "ln-bad", "ahb", down=True))
        o.append(badge((pos[a] + pos[a + 1]) / 2, 316 + hh + 6, "no", "b-bad"))
    o.append(badge(820, 296, "100% fragmented", "b-bad", w=150))
    o.append(T(480, 420, "The question is yes or no. How far away the next page is doesn't count.", "sm strong"))
    return 435, "".join(o)


def f2_2():
    o = [T(210, 36, "Full pages · density ~97%", "title", "middle"),
         T(702, 36, "Pages two-thirds full · density ~67%", "title", "middle")]
    for i in range(3):
        o.append(page(60 + i * 105, 60, 90, 160, 0.97, "23 rows"))
    for i in range(4):
        x = 500 + i * 105
        o.append(page(x, 60, 90, 160, 0.67, "17 rows"))
        o.append(T(x + 45, 92, "free", "sm"))
    o.append(T(210, 252, "3 pages for 69 rows", "sm-ink strong"))
    o.append(T(702, 252, "4 pages for the same rows: more reads, more memory", "sm-bad strong"))
    return 270, "".join(o)


def f2_3():
    rows = [
        ("clean", "full, in order", "frag 0% · 97% full", [1, 2, 3, 4, 5, 6], 0.97, "ln-good", "ahg"),
        ("out_of_order", "full, backwards", "frag 100% · 97% full", [6, 5, 4, 3, 2, 1], 0.97, "ln-warn", "ahw"),
        ("empty_space", "2/3 full, in order", "frag 0% · 67% full", [1, 2, 3, 4, 5, 6, 7, 8, 9], 0.67, "ln-good", "ahg"),
        ("random_order", "2/3 full, scattered", "frag 99% · 67% full", [7, 2, 9, 4, 1, 8, 3, 6, 5], 0.67, "ln-bad", "ahb"),
    ]
    ys = [56, 146, 236, 360]
    o = []
    for (name, s1, s2, keys, frac, cls, m), y in zip(rows, ys):
        o.append(T(30, y + 10, name, "strong mono", "start"))
        o.append(T(30, y + 30, s1, "sm", "start"))
        o.append(T(30, y + 48, s2, "sm mono", "start"))
        chain_strip(o, keys, 230, y, 62, 70, 46, frac, "fill", cls, m, scale=0.09, cap=58, base=10)
    o.append(T(560, 430, "The number in each page is its position in key order. The arcs are the page chain.", "sm"))
    return 445, "".join(o)


def f2_4():
    o = [T(550, 34, "pages in order?", "h"),
         T(370, 66, "yes", "strong"), T(730, 66, "no", "strong")]
    o.append(f'<text transform="translate(70,240) rotate(-90)" text-anchor="middle" class="h">pages full?</text>')
    o.append(T(170, 165, "yes", "strong", "end"))
    o.append(T(170, 325, "no", "strong", "end"))
    cells = [
        (0, 0, "c-good", "clean", "logical frag 0%", "density 97%", "nothing to fix"),
        (0, 1, "c-warn", "out_of_order", "logical frag 100%", "density 97%", "looks worst, costs nothing"),
        (1, 0, "c-warn", "empty_space", "logical frag 0%", "density 67%", "looks perfect, wastes 455 MB"),
        (1, 1, "c-bad", "random_order", "logical frag 99%", "density 67%", "both problems"),
    ]
    for r, c, cls, name, a, b, n in cells:
        x, y = 190 + c * 360, 80 + r * 160
        o.append(R(x + 4, y + 4, 352, 152, cls, 10))
        o.append(T(x + 180, y + 40, name, "title mono"))
        o.append(T(x + 180, y + 70, a, "mono sm-ink"))
        o.append(T(x + 180, y + 92, b, "mono sm-ink"))
        o.append(T(x + 180, y + 128, n, cls + "-t strong"))
    return 410, "".join(o)


# --------------------------------------------------------------------------
# Lesson 03
# --------------------------------------------------------------------------

def f3_1():
    o = [box(30, 160, 170, 70, ["FragmentationDemo", "database"], "box-strong", "bt")]
    for x, s in [(335, "filegroup"), (590, "file"), (850, "table")]:
        o.append(T(x, 26, s, "h"))
    rows = [
        ("PRIMARY", "FragmentationDemo.mdf", "source + results"),
        ("clean", "FragmentationDemo_clean.ndf", "dbo.clean"),
        ("empty_space", "FragmentationDemo_empty_space.ndf", "dbo.empty_space"),
        ("out_of_order", "FragmentationDemo_out_of_order.ndf", "dbo.out_of_order"),
        ("random_order", "FragmentationDemo_random_order.ndf", "dbo.random_order"),
        ("clean_page", "FragmentationDemo_clean_page.ndf", "dbo.clean_page"),
        ("random_order_page", "FragmentationDemo_random_order_page.ndf", "dbo.random_order_page"),
    ]
    for i, (fg, f, t) in enumerate(rows):
        y = 40 + i * 48
        o.append(P(f"M200,195 C230,195 230,{y + 18} 260,{y + 18}", "ln"))
        o.append(box(260, y, 150, 36, fg, "box", "mono sm-ink"))
        o.append(L(410, y + 18, 428, y + 18, "ln", "ah"))
        o.append(box(430, y, 320, 36, f, "box-soft", "mono xs-ink"))
        o.append(L(750, y + 18, 768, y + 18, "ln", "ah"))
        o.append(box(770, y, 166, 36, t, "box-data", "mono xs-ink"))
    o.append(T(480, 392, "One file per table: sys.dm_io_virtual_file_stats then counts the reads of exactly one table.", "sm"))
    return 405, "".join(o)


def f3_2():
    o = [T(480, 34, "rows arrive in key order:   1  2  3 … 23  |  24 … 46  |  47 … 69  |  …", "mono sm-ink")]
    o.append(P("M820,42 C840,48 807,60 807,84", "ln-data thick", "ahd"))
    labels = [("1–23", 0.97), ("24–46", 0.97), ("47–69", 0.97), ("70–92", 0.97), ("93–…", 0.4)]
    for i, (lab, fr) in enumerate(labels):
        x = 60 + i * 168
        o.append(page(x, 90, 150, 70, fr, lab))
        o.append(T(x + 75, 182, f"page {i + 1}" + ("  (filling)" if fr < 1 and fr < 0.9 else ""), "sm"))
        if i < 4:
            o.append(L(x + 152, 125, x + 166, 125, "ln-good", "ahg"))
    o.append(T(480, 216, "Full pages, and each next page is the next page in the file. A rebuild produces the same layout.", "sm-good strong"))
    return 230, "".join(o)


def f3_3():
    o = []
    stages = [
        (30, ["Before", "page 40 is full;", "row 21 must go on it"]),
        (175, ["Step 1", "a new page is allocated", "where there is room"]),
        (320, ["Step 2", "about half the rows move;", "row 21 is added"]),
        (465, ["Step 3", "the chain is relinked:", "40 → 900 → 41"]),
    ]
    xs = {"p39": 210, "p40": 290, "p41": 370, "p900": 800}
    for si, (y0, lab) in enumerate(stages):
        y = y0 + 22
        o.append(T(20, y + 10, lab[0], "strong", "start"))
        o.append(T(20, y + 30, lab[1:], "sm", "start"))
        o.append(page(xs["p39"], y, 72, 56, 0.97, "p39"))
        o.append(T(xs["p39"] + 36, y + 74, "…–9", "xs"))
        if si < 2:
            hl = si == 0
            o.append(page(xs["p40"], y, 72, 56, 0.97, "p40", "fill-warn" if hl else "fill"))
            o.append(T(xs["p40"] + 36, y + 74, "10–32", "xs"))
        else:
            o.append(page(xs["p40"], y, 72, 56, 0.5, "p40"))
            o.append(T(xs["p40"] + 36, y + 74, "10–21", "xs"))
        o.append(page(xs["p41"], y, 72, 56, 0.97, "p41"))
        o.append(T(xs["p41"] + 36, y + 74, "33–…", "xs"))
        o.append(R(460, y + 8, 320, 40, "free-area", 6))
        o.append(T(620, y + 33, "… many other pages …", "sm"))
        if si == 0:
            o.append(R(xs["p900"], y, 72, 56, "pg-free", 4))
            o.append(T(xs["p900"] + 36, y + 33, "free", "sm"))
            o.append(badge(xs["p40"] + 36, y - 8, "row 21", "b-warn", w=70))
        elif si == 1:
            o.append(page(xs["p900"], y, 72, 56, 0, "p900", pg="pg-hl"))
            o.append(T(xs["p900"] + 36, y + 74, "new, empty", "xs"))
        else:
            o.append(page(xs["p900"], y, 72, 56, 0.5, "p900", pg="pg-hl"))
            o.append(T(xs["p900"] + 36, y + 74, "22–32", "xs"))
    y = 465 + 22
    o.append(arc(xs["p40"] + 36, xs["p900"] + 36, y, 40, "ln-bad thick", "ahb"))
    o.append(L(xs["p900"] + 8, y + 56, xs["p900"] + 8, y + 82, "ln-bad thick"))
    o.append(arc(xs["p900"] + 8, xs["p41"] + 6, y + 82, 18, "ln-bad thick"))
    o.append(L(xs["p41"] + 6, y + 82, xs["p41"] + 6, y + 60, "ln-bad thick", "ahb"))
    o.append(T(620, 618, "Two half-empty pages, and the next page is now ~860 pages away, and back again.", "sm-bad strong"))
    return 632, "".join(o)


def f3_4():
    o = [T(40, 34, "Increasing key (IDENTITY, date)", "title", "start"),
         T(40, 54, "new rows always go at the end", "sm", "start")]
    for i, fr in enumerate([0.97, 0.97, 0.97, 0.97, 0.4]):
        o.append(page(40 + i * 75, 90, 66, 66, fr, None, "fill-warn" if i == 4 else "fill"))
    o.append(L(460, 123, 412, 123, "ln-warn thick", "ahw"))
    o.append(T(436, 112, "new", "sm-ink"))
    o.append(T(520, 34, "Random key (NEWID(), names)", "title", "start"))
    o.append(T(520, 54, "new rows go anywhere", "sm", "start"))
    for i, fr in enumerate([0.6, 0.55, 0.95, 0.62, 0.48]):
        x = 520 + i * 80
        o.append(page(x, 90, 70, 66, fr, None))
        if i != 2:
            o.append(T(x + 35, 82, "✱ split", "xs-bad"))
    o.append(T(225, 196, "no page splits: just a new, empty page at the end", "sm-good strong"))
    o.append(T(715, 196, "page splits everywhere: pages end up ~2/3 full", "sm-bad strong"))
    return 215, "".join(o)


def f3_5():
    o = [T(275, 40, "FILLFACTOR 100", "title mono"), T(635, 40, "FILLFACTOR 64", "title mono")]
    o.append(page(200, 60, 150, 200, 0.97))
    o.append(page(560, 60, 150, 200, 0.64))
    y64 = 60 + 2 + (196) * (1 - 0.64)
    o.append(L(540, y64, 730, y64, "ln-warn dash"))
    o.append(T(740, y64 + 5, "stop at ~64%", "sm-ink", "start"))
    o.append(T(635, 90, ["left free", "on purpose"], "sm", lh=17))
    o.append(T(275, 288, "as full as possible", "sm"))
    o.append(T(635, 288, "about 67% full in practice (whole rows only)", "sm"))
    return 300, "".join(o)


def f3_6():
    o = [T(40, 34, "MAXDOP 1: one thread writes the whole index, in key order", "title", "start")]
    for i in range(12):
        o.append(page(40 + i * 74, 56, 66, 50, 0.97, str(i + 1)))
    o.append(brace(40, 40 + 11 * 74 + 66, 114, "one long run", "ln-good", "sm-good strong"))
    o.append(T(40, 190, "MAXDOP 4: four threads each build a quarter of the keys, and take turns getting space", "title", "start"))
    cls = {"A": "fill", "B": "fill-good", "C": "fill-warn", "D": "fill-purple"}
    pos = {}
    labs = [f"{t}{n}" for n in (1, 2, 3) for t in "ABCD"]
    for i, lab in enumerate(labs):
        x = 40 + i * 74
        pos[lab] = x + 33
        o.append(page(x, 212, 66, 50, 0.97, lab, cls[lab[0]]))
    o.append(arc(pos["A1"], pos["A2"], 262, 30, "ln-data thick", "ahd", down=True))
    o.append(arc(pos["A2"], pos["A3"], 262, 30, "ln-data thick", "ahd", down=True))
    o.append(T(480, 328, "Thread A's chain has to skip over the pages of B, C and D. The DMV still says 0%.", "sm-ink strong"))
    lx = 110
    for t, s in [("A", "keys 1–750,000"), ("B", "750,001–1.5M"), ("C", "1.5M–2.25M"), ("D", "2.25M–3M")]:
        o.append(R(lx, 344, 14, 14, cls[t], 3))
        o.append(T(lx + 20, 356, f"thread {t}: {s}", "xs-ink", "start"))
        lx += 190
    return 370, "".join(o)


def f3_7():
    o = []
    stages = [
        ["1. A spacer table", "fills the front of the file"],
        ["2. out_of_order loads,", "sorted, right behind it"],
        ["3. The spacer is dropped:", "the front is now empty"],
        ["4. SHRINKFILE moves the last", "page first into the front"],
    ]
    for si, lab in enumerate(stages):
        y = 40 + si * 125
        o.append(T(20, y + 22, lab, "sm-ink", "start", lh=17))
        if si in (0, 1):
            o.append(R(230, y, 300, 50, "spacer", 4))
            o.append(T(380, y + 30, "spacer (140,000 pages)", "sm-ink"))
        if si == 2:
            o.append(R(230, y, 300, 50, "free-area", 4))
            o.append(T(380, y + 30, "free", "sm"))
        if si == 0:
            o.append(R(540, y, 366, 50, "free-area", 4))
            o.append(T(723, y + 30, "free", "sm"))
        if si in (1, 2):
            for i in range(6):
                o.append(page(540 + i * 62, y, 56, 50, 0.97, str(i + 1)))
        if si == 3:
            pos = {}
            for i, k in enumerate([6, 5, 4, 3, 2, 1]):
                x = 230 + i * 62
                pos[k] = x + 28
                o.append(page(x, y, 56, 50, 0.97, str(k)))
            for k in range(1, 6):
                o.append(arc(pos[k], pos[k + 1], y + 50, 12, "ln-warn", "ahw", down=True))
            o.append(L(615, y - 10, 615, y + 60, "ln-bad dash"))
            o.append(T(630, y + 22, ["file cut short", "after the last page"], "sm-bad", "start", lh=17))
    o.append(T(480, 548, "Still full, still side by side, but exactly backwards: 100% logical fragmentation.", "sm-ink strong"))
    return 562, "".join(o)


# --------------------------------------------------------------------------
# Lesson 04
# --------------------------------------------------------------------------

def flow_down(o, x, y1, y2, lab=None):
    o.append(L(x, y1, x, y2 - 2, "ln", "ah"))
    if lab:
        o.append(T(x + 10, (y1 + y2) / 2 + 4, lab, "sm", "start"))


def flow_right(o, x1, x2, y, lab=None):
    o.append(L(x1, y, x2 - 2, y, "ln", "ah"))
    if lab:
        o.append(T((x1 + x2) / 2, y - 8, lab, "sm"))


def f4_1():
    o = [box(250, 20, 160, 40, "every index", "pill", "bt strong")]
    ds = [(100, "page_count < 1,000 ?", "skip: too small to matter", "box-muted"),
          (210, "fragmentation < 5% ?", "do nothing  (Low)", "box-good"),
          (320, "fragmentation < 30% ?", "REORGANIZE  (Medium)", "box-warn")]
    flow_down(o, 330, 60, 100)
    for i, (y, q, a, cls) in enumerate(ds):
        o.append(box(190, y, 280, 60, q, "decision", "bt mono"))
        o.append(box(560, y + 8, 250, 44, a, cls, "bt strong"))
        flow_right(o, 470, 560, y + 30, "yes")
        nxt = ds[i + 1][0] if i < 2 else 440
        flow_down(o, 330, y + 60, nxt, "no")
    o.append(box(190, 440, 280, 50, "REBUILD  (High)", "box-bad", "bt strong"))
    o.append(box(560, 430, 370, 70, ["Not in this picture: page density", "LIMITED mode returns NULL for it."], "note-bad", "bt"))
    o.append(T(330, 530, "Ola's defaults: @MinNumberOfPages 1000, @FragmentationLevel1 5, @FragmentationLevel2 30", "xs mono"))
    return 545, "".join(o)


def table_rows(o, cols, header, rows, y0=40, rh=50):
    for (x, a), h in zip(cols, header):
        o.append(T(x, y0, h, "h", a))
    o.append(L(20, y0 + 14, 940, y0 + 14, "ln-grid"))
    for r, row in enumerate(rows):
        y = y0 + 44 + r * rh
        for (x, a), cell in zip(cols, row):
            if isinstance(cell, tuple):
                s, cls = cell
                o.append(badge(x, y, s, cls, a))
            else:
                o.append(T(x, y, cell, "mono strong" if (x, a) == cols[0] else "sm-ink", a))
        o.append(L(20, y + 20, 940, y + 20, "ln-grid"))


def f4_2():
    o = []
    cols = [(30, "start"), (260, "start"), (520, "start"), (930, "end")]
    rows = [
        ["clean", ("leave it", "b-muted"), ("nothing to fix", "b-good"), ("✓ right", "b-good")],
        ["out_of_order", ("REBUILD (100%!)", "b-warn"), ("nothing to fix", "b-good"), ("✗ wasted rebuild", "b-bad")],
        ["empty_space", ("leave it (0%)", "b-muted"), ("455 MB wasted, disk and memory", "b-bad"), ("✗ missed", "b-bad")],
        ["random_order", ("REBUILD (99%)", "b-warn"), ("slow cold scans + 455 MB", "b-bad"), ("✓ right", "b-good")],
    ]
    table_rows(o, cols, ["table", "IndexOptimize says", "what it actually costs (lessons 05–08)", "verdict"], rows)
    return 270, "".join(o)


# --------------------------------------------------------------------------
# Lesson 05
# --------------------------------------------------------------------------

def f5_1():
    o = []
    for y, s in [(57, "the query"), (140, "buffer pool"), (245, "read-ahead"), (350, "disk")]:
        o.append(T(30, y, s, "h", "start"))
    o.append(box(220, 30, 500, 44, "reads pages from memory, one by one", "box", "bt"))
    o.append(R(200, 104, 720, 68, "pool", 10))
    for i in range(8):
        o.append(page(220 + i * 62, 116, 52, 44, 0.97, f"p{i + 1}", lcls="plbl xs"))
    o.append(T(740, 144, "… already in memory", "sm", "start"))
    o.append(L(470, 104, 470, 76, "ln-data thick", "ahd"))
    o.append(box(220, 210, 600, 64, ["“The next 64 pages are p65 … p128, all neighbours:", "one 512 KB read, please.”"], "box-data", "bt", first_bold=False))
    o.append(L(520, 274, 520, 318, "ln-data thick", "ahd"))
    o.append(T(530, 302, "issues the read", "sm", "start"))
    o.append(R(200, 320, 720, 50, "pg", 6))
    for i in range(32):
        o.append(R(206 + i * 22.2, 326, 19, 38, "fill" if 4 <= i < 28 else "fill-soft", 2))
    o.append(brace(294, 826, 376, "64 neighbouring pages = 512 KB, one read", "ln-good", "sm-good strong"))
    o.append(P("M920,345 C960,345 960,138 922,138", "ln-good thick", "ahg"))
    return 420, "".join(o)


def f5_2():
    o = []
    rows = [
        ("clean", "2,086 reads · 502 KB", list(range(1, 9)), 0.97, "1 read · up to 512 KB", "ln-good", "sm-good strong"),
        ("out_of_order", "2,090 reads · 501 KB", list(range(8, 0, -1)), 0.97, "backwards, still 1 read · 512 KB", "ln-good", "sm-good strong"),
        ("empty_space", "3,028 reads · 499 KB", list(range(1, 9)), 0.67, "512 KB reads, but 45% more of them", "ln-warn", "sm-warn strong"),
    ]
    for r, (name, num, keys, fr, lab, lc, tc) in enumerate(rows):
        y = 40 + r * 105
        o.append(T(30, y + 18, name, "strong mono", "start"))
        o.append(T(30, y + 38, num, "sm mono", "start"))
        for i, k in enumerate(keys):
            o.append(page(220 + i * 56, y, 52, 46, fr, str(k)))
        o.append(T(680, y + 28, "…", "muted"))
        o.append(brace(220, 664, y + 52, lab, lc, tc))
    y = 40 + 3 * 105
    o.append(T(30, y + 18, "random_order", "strong mono", "start"))
    o.append(T(30, y + 38, "29,133 reads · 56 KB", "sm mono", "start"))
    for i, k in enumerate([7, 2, 9, 4]):
        x = 220 + i * 190
        o.append(page(x, y, 52, 46, 0.67, str(k)))
        o.append(brace(x, x + 52, y + 52, "56 KB", "ln-bad", "xs-bad"))
        if i < 3:
            o.append(T(x + 120, y + 28, "· · · · ·", "muted"))
    o.append(T(480, 470, "The next page is somewhere else: about 14× as many small reads.", "sm-bad strong"))
    return 485, "".join(o)


def f5_3():
    o = [brace(100, 810, 44, "elapsed_ms = start to end (small)", "ln-data", "sm-data strong", up=True)]
    for i in range(6):
        x, y = 100 + i * 90, 60 + i * 26
        o.append(R(x, y, 260, 18, "bar", 4))
        o.append(T(x - 8, y + 14, f"read {i + 1}", "xs", "end"))
    o.append(L(60, 232, 900, 232, "ln", "ah"))
    o.append(T(905, 236, "time", "sm", "start"))
    o.append(T(480, 262, "read_stall_ms = the length of every bar, added up (large): read-ahead keeps many reads going at once.", "sm-warn strong"))
    return 280, "".join(o)


# --------------------------------------------------------------------------
# Lesson 06
# --------------------------------------------------------------------------

def f6_1():
    o = []
    labs = ["p99", "p100", "p101", "p102"]
    pos = {}
    for i, lab in enumerate(labs):
        x = 60 + i * 80
        pos[lab] = x + 36
        o.append(page(x, 150, 72, 56, 0.97, lab, "fill-warn" if lab == "p100" else "fill"))
    o.append(R(400, 158, 360, 40, "free-area", 6))
    o.append(T(580, 183, "about 700 MB of other pages", "sm"))
    o.append(page(780, 150, 110, 56, 0.97, "p92,708"))
    pos["far"] = 835
    o.append(arc(pos["p100"], pos["p99"], 150, 22, "ln-good thick", "ahg"))
    o.append(T(124, 116, "distance 1", "xs-good strong"))
    o.append(arc(pos["p100"], pos["p102"], 150, 34, "ln-good thick", "ahg"))
    o.append(T(260, 98, "distance 2", "xs-good strong"))
    o.append(arc(pos["p100"], pos["far"], 150, 95, "ln-bad thick", "ahb"))
    o.append(T(505, 52, "distance 92,608", "sm-bad strong"))
    o.append(T(480, 252, "All three are “no”: out of order. The percentage can't tell them apart.", "sm-ink strong"))
    o.append(T(480, 280, "For read-ahead: distances 1 and 2 fit in the same 512 KB read. 92,608 is a new read, ~700 MB away.", "sm"))
    return 300, "".join(o)


def f6_2():
    o = [R(184, 90, 592, 60, "band-good", 8)]
    for i in range(49):
        x = 40 + i * 18
        o.append(R(x, 100, 16, 40, "fill-warn" if i == 24 else "fill-soft", 2))
    o.append(T(472, 90 - 8, "p", "strong"))
    o.append(L(462, 66, 190, 66, "ln-good", "ahg"))
    o.append(L(498, 66, 770, 66, "ln-good", "ahg"))
    o.append(T(326, 58, "64 pages", "sm-good strong"))
    o.append(T(634, 58, "64 pages", "sm-good strong"))
    o.append(T(480, 176, "a next page in here can be in the same read as p", "sm-good strong"))
    o.append(T(112, 176, "new read", "sm-bad strong"))
    o.append(T(848, 176, "new read", "sm-bad strong"))
    o.append(T(480, 214, "64 pages × 8 KB = 512 KB, the biggest read a scan issues. (Not to scale.)", "sm"))
    return 230, "".join(o)


def f6_3():
    o = []
    rows = [("clean", 0, 1, 2086), ("out_of_order", 100, 1, 2090), ("empty_space", 0, 1, 3028), ("random_order", 99, 92608, 29133)]
    for x, s in [(30, "table"), (200, "logical fragmentation"), (420, "pages to next page (log)"), (680, "reads from disk")]:
        o.append(T(x, 40, s, "h", "start"))
    for r, (name, frag, dist, reads) in enumerate(rows):
        y = 70 + r * 50
        o.append(T(30, y + 18, name, "mono strong", "start"))
        o.append(R(200, y + 4, max(2, frag * 1.5), 20, "fill-warn", 3))
        o.append(T(200 + max(2, frag * 1.5) + 8, y + 19, f"{frag}%", "xs-ink", "start"))
        dw = max(2, math.log10(dist) * 36)
        o.append(R(420, y + 4, dw, 20, "fill-bad" if dist > 64 else "fill-good", 3))
        o.append(T(420 + dw + 8, y + 19, f"{dist:,}", "xs-ink", "start"))
        rw = max(2, reads / 30000 * 220)
        o.append(R(680, y + 4, rw, 20, "fill-bad" if reads > 10000 else "fill", 3))
        o.append(T(680 + rw + 8, y + 19, f"{reads:,}", "xs-ink", "start"))
    o.append(T(480, 290, "Logical fragmentation lines up with nothing. Distance explains random_order; page count explains empty_space.", "sm strong"))
    return 305, "".join(o)


# --------------------------------------------------------------------------
# Lesson 07
# --------------------------------------------------------------------------

def f7_1():
    o = [T(30, 34, "Index order scan", "title bad", "start"),
         T(30, 56, "follow the chain 1 → 2 → 3 …: jumps all over the file (29,133 reads at 56 KB)", "sm", "start")]
    keys = [7, 2, 9, 4, 1, 8, 3, 6, 5]
    chain_strip(o, keys, 120, 140, 70, 82, 56, 0.67, "fill", "ln-bad", "ahb", scale=0.1, cap=58, base=10)
    o.append(T(30, 244, "Allocation order scan (TABLOCK)", "title good", "start"))
    o.append(T(30, 266, "ask the IAM which extents belong to the index, read them front to back (5,242 reads at 293 KB)", "sm", "start"))
    for i, k in enumerate(keys):
        o.append(page(120 + i * 82, 290, 70, 56, 0.67, str(k)))
    o.append(L(120, 366, 846, 366, "ln-good thick", "ahg"))
    o.append(T(483, 392, "same pages, same table: one pass through the file", "sm-good strong"))
    return 405, "".join(o)


# --------------------------------------------------------------------------
# Lesson 08
# --------------------------------------------------------------------------

def f8_1():
    o = [R(30, 24, 900, 256, "pool", 12), T(50, 50, "buffer pool (memory)", "h", "start")]
    o.append(T(50, 104, "clean", "mono strong", "start"))
    for i in range(6):
        o.append(page(200 + i * 62, 80, 56, 40, 0.97))
    o.append(T(910, 104, "1,022 MB", "mono strong", "end"))
    o.append(T(50, 164, "empty_space", "mono strong", "start"))
    for i in range(9):
        o.append(page(200 + i * 62, 140, 56, 40, 0.67, pg="pg-waste"))
    o.append(T(910, 164, "1,477 MB", "mono strong warn", "end"))
    o.append(T(50, 224, "other tables", "mono strong", "start"))
    for i in range(4):
        o.append(page(200 + i * 62, 200, 56, 40, 0.97, fill="fill-soft"))
    for i in range(3):
        o.append(R(448 + i * 62, 200, 56, 40, "pg-gone", 4))
    o.append(L(640, 220, 760, 220, "ln-bad", "ahb"))
    o.append(T(770, 216, ["pushed out,", "read from disk again later"], "xs-bad", "start", lh=15))
    o.append(T(480, 312, "Highlighted: the empty part of each page. It's cached at full price, for as long as the table is in use.", "sm-warn strong"))
    return 330, "".join(o)


def f8_2():
    o = [T(30, 60, "memory, in order", "strong", "start")]
    for i in range(10):
        x = 200 + i * 66
        o.append(page(x, 40, 58, 40, 0.97, f"p{i + 1}", lcls="plbl xs"))
        if i < 9:
            o.append(L(x + 59, 60, x + 65, 60, "ln-good", "ahg"))
    o.append(T(530, 112, "CPU: “I see where this is going”: it fetches the next memory before it's needed", "sm-good strong"))
    o.append(T(30, 226, "memory, scattered", "strong", "start"))
    keys = [7, 2, 9, 4, 1, 8, 3, 6, 5, 10]
    chain_strip(o, keys, 200, 206, 58, 66, 40, 0.67, "fill", "ln-bad", "ahb", scale=0.08, cap=46, base=8)
    o.append(T(530, 278, "CPU: “where to now?”: no pages from disk, and still ~230 ms slower than clean", "sm-bad strong"))
    return 295, "".join(o)


def f8_3():
    o = [T(400, 56, "from disk (lesson 05)", "h"), T(740, 56, "in memory (lesson 08)", "h")]
    o.append(T(215, 124, ["page order", "(scattered pages)"], "strong", "end", lh=18))
    o.append(T(215, 224, ["empty space", "(page density)"], "strong", "end", lh=18))
    cells = [
        (0, 0, "c-bad", "big cost", "14× the reads, 2× the time"),
        (0, 1, "c-warn", "small cost", "some CPU, ~70% slower here"),
        (1, 0, "c-warn", "more reads", "+45% pages to read"),
        (1, 1, "c-bad", "more memory, all the time", "+455 MB in the buffer pool"),
    ]
    for r, c, cls, a, b in cells:
        x, y = 230 + c * 340, 70 + r * 100
        o.append(R(x + 4, y + 4, 332, 92, cls, 10))
        o.append(T(x + 170, y + 44, a, cls + "-t strong"))
        o.append(T(x + 170, y + 68, b, "sm-ink"))
    o.append(T(480, 296, "The usual maintenance job can't see the bottom row: LIMITED mode doesn't measure density.", "sm strong"))
    return 310, "".join(o)


# --------------------------------------------------------------------------
# Lesson 09
# --------------------------------------------------------------------------

def f9_1():
    o = [R(80, 40, 170, 200, "pg", 6)]
    for i in range(3):
        o.append(R(92, 54 + i * 60, 146, 48, "row", 4))
        o.append(T(165, 84 + i * 60, f"row {i + 1}", "sm-ink"))
    o.append(T(165, 264, "uncompressed", "strong"))
    o.append(L(280, 140, 430, 140, "ln-data thick", "ahd"))
    o.append(T(355, 128, "ROW / PAGE", "sm-data strong"))
    o.append(R(460, 40, 170, 200, "pg", 6))
    for i in range(9):
        cx, cy = i % 3, i // 3
        o.append(R(470 + cx * 52, 54 + cy * 60, 46, 48, "row", 4))
        o.append(T(493 + cx * 52, 84 + cy * 60, f"r{i + 1}", "xs-ink"))
    o.append(T(545, 264, "PAGE compressed", "strong"))
    o.append(note(670, 90, "About twice the rows per page", ["→ about half the pages,", "half the reads, half the memory.", "Costs CPU: every row is", "decompressed when it's read."]))
    o.append(T(30, 316, "random_order_page", "mono strong", "start"))
    o.append(T(30, 336, "in the file", "sm", "start"))
    for i, k in enumerate([7, 2, 9, 4, 1, 8, 3]):
        o.append(page(220 + i * 80, 300, 70, 46, 0.68, str(k)))
    o.append(T(480, 384, "still scattered, still 2/3 full: compression changes what's on a page, not where the page is", "sm-bad strong"))
    return 400, "".join(o)


def f9_2():
    o = []
    rows = [("clean", 130634, 672, 502), ("clean_page", 68011, 438, 501),
            ("random_order", 189548, 1360, 56), ("random_order_page", 98363, 867, 56)]
    for x, s in [(30, "table"), (230, "pages"), (530, "cold elapsed_ms"), (830, "KB per read")]:
        o.append(T(x, 40, s, "h", "start"))
    for r, (name, pages, ms, kb) in enumerate(rows):
        y = 66 + r * 55
        o.append(T(30, y + 19, name, "mono strong", "start"))
        cls = "fill-warn" if name.startswith("random") else "fill"
        pw = pages / 189548 * 220
        o.append(R(230, y + 4, pw, 22, cls, 3))
        o.append(T(230 + pw + 8, y + 20, f"{pages:,}", "xs-ink", "start"))
        mw = ms / 1360 * 220
        o.append(R(530, y + 4, mw, 22, cls, 3))
        o.append(T(530 + mw + 8, y + 20, f"{ms:,}", "xs-ink", "start"))
        o.append(badge(870, y + 20, f"{kb} KB", "b-good" if kb > 400 else "b-bad"))
    o.append(T(480, 304, "Compression about halves pages and time. random_order_page still does 56 KB reads.", "sm strong"))
    return 320, "".join(o)


# --------------------------------------------------------------------------
# Lesson 10
# --------------------------------------------------------------------------

def f10_1():
    o = [box(250, 20, 160, 40, "an index", "pill", "bt strong")]
    flow_down(o, 330, 60, 90)
    ds = [
        (90, ["big enough to matter?", "(≥ 1,000 pages, ~8 MB)"], "no", ["leave it"], "box-muted", "yes"),
        (200, ["page density low, and not", "on purpose (fill factor)?"], "yes", ["REBUILD or REORGANIZE", "to get the space back"], "box-good", "no"),
        (310, ["big scans in index order,", "often from disk?"], "no", ["leave it", "seeks don't follow the page chain"], "box-muted", "yes"),
        (420, ["next pages far away?", "(distance, not the percentage)"], "no", ["leave it", "the out_of_order case"], "box-muted", "yes"),
    ]
    for i, (y, q, side, ans, cls, down) in enumerate(ds):
        o.append(box(160, y, 340, 64, q, "decision", "bt", first_bold=False))
        o.append(box(590, y + 4, 330, 56, ans, cls, "bt"))
        flow_right(o, 500, 590, y + 32, side)
        nxt = ds[i + 1][0] if i < 3 else 540
        flow_down(o, 330, y + 64, nxt, down)
    o.append(box(230, 540, 200, 50, "REBUILD", "box-data", "bt strong"))
    return 605, "".join(o)


def f10_2():
    o = [T(40, 34, "REBUILD: a brand-new copy", "title", "start")]
    o.append(T(40, 62, "old", "xs", "start"))
    for i, k in enumerate([7, 2, 9, 4, 1]):
        o.append(f'<g opacity=".45">{page(40 + i * 68, 70, 60, 50, 0.67, str(k))}</g>')
    o.append(L(200, 128, 200, 160, "ln-good thick", "ahg"))
    o.append(T(40, 162, "new", "xs", "start"))
    for i in range(5):
        o.append(page(40 + i * 68, 170, 60, 50, 0.97, str(i + 1)))
    pros = [("+ full (at the fill factor) and in order, in one run", "sm-good"),
            ("+ updates the index statistics with a full scan", "sm-good"),
            ("− needs free space for the copy, and a lot of log", "sm-bad"),
            ("− ONLINE = ON needs Enterprise or Developer Edition", "sm-bad")]
    for i, (s, c) in enumerate(pros):
        o.append(T(40, 262 + i * 26, s, c, "start"))
    o.append(T(510, 34, "REORGANIZE: tidy up in place", "title", "start"))
    o.append(T(510, 62, "before", "xs", "start"))
    for i, k in enumerate([3, 1, 2, 4]):
        o.append(page(510 + i * 80, 70, 70, 50, 0.67, str(k)))
    o.append(L(660, 128, 660, 160, "ln-good thick", "ahg"))
    o.append(T(510, 162, "after", "xs", "start"))
    for i, k in enumerate([1, 2, 3]):
        o.append(page(510 + i * 80, 170, 70, 50, 0.97, str(k)))
    o.append(R(750, 170, 70, 50, "pg-free", 4))
    o.append(T(785, 200, "free", "sm"))
    cons = [("+ always online; can stop at any time", "sm-good"),
            ("+ needs very little extra space", "sm-good"),
            ("− single-threaded: slow on big, messy indexes", "sm-bad"),
            ("− only uses the pages it has: scattered stays scattered-ish", "sm-bad"),
            ("− doesn't update statistics", "sm-bad")]
    for i, (s, c) in enumerate(cons):
        o.append(T(510, 262 + i * 26, s, c, "start"))
    o.append(T(480, 420, "Both fix page density. A rebuild fixes scattering better.", "sm-ink strong"))
    return 440, "".join(o)


# --------------------------------------------------------------------------
# Lesson 11 - 13
# --------------------------------------------------------------------------

def table_icon(o, x, y, w, h, title, rows):
    o.append(R(x, y, w, h, "box", 8))
    o.append(R(x, y, w, 34, "hdr", 8))
    o.append(T(x + w / 2, y + 22, title, "mono strong"))
    rh = (h - 44) / len(rows)
    for i, (s, cls) in enumerate(rows):
        yy = y + 40 + i * rh
        o.append(R(x + 8, yy, w - 16, rh - 6, cls, 4))
        o.append(T(x + 16, yy + rh / 2 + 1, s, "xs-ink mono", "start"))


def f11_1():
    o = [box(20, 45, 190, 80, ["SQL Agent job", "IndexOptimize -", "USER_DATABASES"], "box", "bt", lh=20)]
    o.append(R(260, 20, 270, 150, "box-strong", 8))
    o.append(T(395, 48, "master.dbo.IndexOptimize", "mono strong"))
    for i, s in enumerate(["1. physical stats (LIMITED)", "2. decide: skip / reorganize / rebuild", "3. run it via CommandExecute"]):
        o.append(T(278, 84 + i * 28, s, "sm-ink", "start"))
    o.append(box(580, 50, 170, 70, ["dbo.CommandExecute", "runs + logs"], "box", "bt"))
    table_icon(o, 790, 20, 150, 150, "CommandLog", [("ALTER_INDEX", "row-warn"), ("ALTER_INDEX", "row-warn"), ("UPDATE_STATS", "row")])
    flow_right(o, 210, 260, 85)
    flow_right(o, 530, 580, 85)
    flow_right(o, 750, 790, 85)
    o.append(T(30, 222, "One row per command it ran:", "strong", "start"))
    o.append(badge(330, 222, "random_order: 99%", "b-muted", w=170))
    o.append(L(420, 216, 520, 216, "ln-good", "ahg"))
    o.append(badge(600, 222, "ALTER_INDEX row", "b-good", w=150))
    o.append(badge(330, 272, "empty_space: 0%", "b-muted", w=170))
    o.append(L(420, 266, 520, 266, "ln-bad dash", "ahb"))
    o.append(badge(600, 272, "no row at all", "b-bad", w=150))
    o.append(T(700, 278, "the indexes it leaves alone are invisible", "sm-bad", "start"))
    return 300, "".join(o)


def f12_1():
    o = [R(20, 20, 560, 300, "pool", 12), T(40, 46, "SQL Agent job", "h", "start")]
    o.append(box(40, 64, 520, 100, ["step 1 · master.dbo.IndexAnalysis", "every index, even the ones nobody will touch"], "box-data", "bt", lh=22))
    o.append(box(40, 194, 520, 100, ["step 2 · master.dbo.IndexOptimize (unchanged)", "only the indexes it decides to change"], "box-warn", "bt", lh=22))
    table_icon(o, 680, 60, 260, 230, "master.dbo.CommandLog",
               [("INDEX_ANALYSIS", "row-data"), ("INDEX_ANALYSIS", "row-data"), ("INDEX_ANALYSIS", "row-data"),
                ("ALTER_INDEX", "row-warn"), ("ALTER_INDEX", "row-warn")])
    o.append(P("M560,114 C620,114 620,140 676,140", "ln-data thick", "ahd"))
    o.append(P("M560,244 C620,244 620,240 676,240", "ln-warn thick", "ahw"))
    o.append(T(810, 316, "same table, same index columns", "sm-ink strong"))
    o.append(T(810, 336, "→ join them in lesson 13", "sm"))
    o.append(T(300, 344, "density, wasted MB, memory, usage, distance  |  page count, fragmentation", "xs"))
    return 355, "".join(o)


def f12_2():
    o = []
    steps = [
        (30, 70, ["1 · which databases?", "online, not a snapshot, not tempdb, matches @Databases"], ("free", "b-good")),
        (130, 90, ["2 · per database", "index partitions with ≥ @MinPageCount pages", "+ usage stats  + buffer pool pages (@BufferPool)"], ("cheap: no index pages read", "b-good")),
        (250, 130, ["3 · per index partition, with TRY … CATCH", "sys.dm_db_index_physical_stats (@Mode)", "sys.dm_db_index_operational_stats",
                    "sys.dm_db_database_page_allocations (@PageDistance)", "→ one row in dbo.CommandLog (@LogToTable)"], ("reads pages", "b-warn")),
        (410, 50, ["4 · return everything as a result set"], ("always", "b-muted")),
    ]
    for i, (y, h, lines, (tag, tcls)) in enumerate(steps):
        o.append(box(60, y, 500, h, lines, "box-strong" if i == 2 else "box", "bt", lh=20))
        o.append(badge(600, y + h / 2 + 5, tag, tcls, "start"))
        if i < 3:
            flow_down(o, 310, y + h, steps[i + 1][0])
    o.append(T(600, 344, ["SAMPLED: ~1% of the leaf pages", "DETAILED: every page", "@PageDistance = Y: every page, again"], "xs", "start", lh=17))
    return 475, "".join(o)


def f13_1():
    o = [T(30, 94, "INDEX_ANALYSIS", "mono strong", "start"), T(30, 194, "ALTER_INDEX", "mono strong", "start")]
    o.append(L(200, 250, 920, 250, "ln", "ah"))
    o.append(T(925, 254, "time", "sm", "start"))
    for x, lab, l2, l3, cls in [(280, "A1", "density 66%", "distance 92k", "box"),
                                (480, "A2", "density 66%", "distance 92k", "box"),
                                (820, "A3", "density 97%", "distance 1", "box-good")]:
        o.append(box(x - 60, 60, 120, 64, [lab, l2, l3], cls, "xs-ink", lh=17))
        o.append(L(x, 244, x, 256, "ln"))
    o.append(box(545, 165, 150, 52, ["R1 · REBUILD", "fragmentation 99%"], "box-warn", "xs-ink", lh=18))
    o.append(L(620, 244, 620, 256, "ln"))
    o.append(P("M480,124 C480,170 500,191 543,191", "ln-data dash", "ahd"))
    o.append(T(470, 172, "before (≤ 2 days)", "xs-data strong", "end"))
    o.append(P("M697,191 C760,191 820,170 820,126", "ln-good dash", "ahg"))
    o.append(T(770, 210, "after (the first one)", "xs-good strong", "start"))
    o.append(T(560, 284, "Two OUTER APPLY … TOP (1) lookups: one back in time, one forward.", "sm"))
    return 300, "".join(o)


def f13_2():
    o = []
    steps = [["latest analysis", "per index"], ["page_count", "≥ 1,000"], ["density <", "fill factor − 15"],
             ["no ALTER_INDEX", "in the last 7 days"], ["blind spot", "list"]]
    for i, s in enumerate(steps):
        x = 20 + i * 186
        o.append(box(x, 50, 160, 80, s, "box-warn" if i == 4 else "box", "bt", lh=20))
        if i < 4:
            flow_right(o, x + 160, x + 186, 90)
    o.append(T(480, 172, "Example: empty_space, ~485 MB of empty space, never touched by IndexOptimize.", "sm-warn strong"))
    return 190, "".join(o)


def f13_3():
    o = []

    def yv(d):
        return 30 + (100 - d) / 40 * 220

    for d in (100, 80, 67):
        o.append(L(80, yv(d), 900, yv(d), "ln-grid"))
        o.append(T(70, yv(d) + 4, f"{d}%", "xs", "end"))
    pts = []
    for c in range(3):
        x0 = 100 + c * 270
        for i in range(0, 271, 30):
            x = x0 + i
            if x > 880:
                break
            d = 97 - 30 * (1 - math.exp(-i / 70))
            pts.append((x, yv(d)))
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    o.append(P(d, "ln-data thick"))
    for x, y in pts:
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" class="dot"/>')
    for c in range(3):
        x = 100 + c * 270
        o.append(L(x, 26, x, 262, "ln-warn dash"))
        o.append(T(x, 280, "rebuild", "xs-warn strong"))
    o.append(T(480, 306, "time →   (dots: nightly INDEX_ANALYSIS rows)", "sm"))
    o.append(f'<text transform="translate(24,140) rotate(-90)" text-anchor="middle" class="h">page density</text>')
    return 320, "".join(o)


def f13_4():
    o = []
    cols = [(30, "start"), (250, "start"), (580, "start")]
    rows = [
        ["out_of_order", ("rebuilt (100%)", "b-warn"), ("rebuilt, and flagged as useless", "b-good")],
        ["empty_space", ("invisible", "b-bad"), ("top of the blind-spot list", "b-good")],
        ["random_order", ("rebuilt", "b-muted"), ("rebuilt, and shown to have helped", "b-good")],
    ]
    table_rows(o, cols, ["table", "IndexOptimize alone", "with IndexAnalysis"], rows)
    return 220, "".join(o)


# --------------------------------------------------------------------------
# The figure list: (lesson, title, description, drawing)
# --------------------------------------------------------------------------

FIGURES = [
    (1, "One 8 KB page", "Every row lives on an 8 KB page. The header holds the previous and next page pointers that the rest of the course is about.", f1_1),
    (1, "Pages are handed out in extents", "Space is given to a table in extents: 8 neighbouring pages, 64 KB. Read-ahead combines up to 64 neighbouring pages in one read.", f1_2),
    (1, "A clustered index is a B-tree", "A root, intermediate pages, and leaf pages that hold the rows. The leaf pages are linked in key order: the page chain.", f1_3),
    (1, "Two ways to read every page", "An index order scan follows the page chain. An allocation order scan reads the file front to back and ignores the chain.", f1_4),
    (1, "A close next page vs a far one", "When the next page is a neighbour, read-ahead reads both in one go. When it's far away, every hop is its own read.", f1_5),
    (2, "Logical fragmentation is a yes or no per page", "For every page: is the next page also the next page in the file? Every 'no' counts the same, however far away the next page is.", f2_1),
    (2, "Page density: same rows, more pages", "Pages that are two-thirds full need a third more pages for the same rows.", f2_2),
    (2, "The four demo tables, page by page", "The same 3 million rows, laid out four ways. The arcs show the page chain.", f2_3),
    (2, "The four demo tables in a 2 × 2 grid", "In order or not, full or not. The two cells marked in amber are where the usual number misleads you.", f2_4),
    (3, "One filegroup and one file per table", "A measuring trick: with one table per file, the file's read counters belong to that table alone.", f3_1),
    (3, "clean: a sorted insert into an empty table", "Rows arrive in key order and fill one page after another. The best possible layout.", f3_2),
    (3, "A page split, step by step", "A row must go on a full page. SQL Server allocates a new page far away, moves half the rows, and relinks the chain.", f3_3),
    (3, "Increasing key vs random key", "An increasing key only adds pages at the end. A random key splits pages everywhere.", f3_4),
    (3, "FILLFACTOR leaves space free on purpose", "A rebuild with FILLFACTOR 64 stops filling each page at about 64%.", f3_5),
    (3, "A parallel rebuild interleaves the index", "Each thread builds part of the key range, and the threads take turns getting space in the file.", f3_6),
    (3, "How a shrink reverses an index", "SHRINKFILE moves the last page first into the free space at the front, so the index ends up exactly backwards.", f3_7),
    (4, "How IndexOptimize decides, with its defaults", "Only page count and logical fragmentation. Page density isn't calculated at all.", f4_1),
    (4, "What IndexOptimize says vs what it costs", "Measured in the next lessons: it rebuilds a table that costs nothing, and misses one that wastes 455 MB.", f4_2),
    (5, "Read-ahead keeps the buffer pool ahead of the scan", "Read-ahead looks at the pages coming up and reads neighbouring ones in big reads, before the query asks.", f5_1),
    (5, "How each table is read from disk", "Neighbours, in either direction, make big reads. Scattered pages make many small ones.", f5_2),
    (5, "Why read stall can be bigger than elapsed time", "Read-ahead keeps many reads going at once. Stall adds up the time of every read.", f5_3),
    (6, "Same “no”, very different distance", "Three next pages that all count as out of order. For read-ahead only one of them is a problem.", f6_1),
    (6, "The 64-page reach of one read", "A next page within 64 pages, either way, can be in the same 512 KB read.", f6_2),
    (6, "Three numbers side by side", "Logical fragmentation, distance to the next page, and reads from disk, for the four demo tables.", f6_3),
    (7, "Index order vs allocation order on random_order", "The same table read two ways: following the chain, or straight through the file.", f7_1),
    (8, "The buffer pool holds whole pages", "Empty space on a page takes up memory too, and pushes other tables out.", f8_1),
    (8, "Walking memory in order vs scattered", "Even with no disk involved, a scattered chain is harder on the CPU's caches.", f8_2),
    (8, "Where each kind of fragmentation costs you", "Scattered pages hurt big scans from disk. Empty space hurts on disk and in memory, all the time.", f8_3),
    (9, "Compression: more rows per page, same layout", "Compression packs more rows on a page, but doesn't decide where pages go or how full they are.", f9_1),
    (9, "Compression halves the cost, not the problem", "Pages and time drop by about half. The scattered table still does 56 KB reads.", f9_2),
    (10, "A better way to decide", "Look at size, density, how the index is used, and distance. Not just the fragmentation percentage.", f10_1),
    (10, "Rebuild vs reorganize", "A rebuild writes a brand-new copy. A reorganize tidies the pages the index already has.", f10_2),
    (11, "How IndexOptimize ends up in CommandLog", "One row per command it ran. Indexes it leaves alone don't appear at all.", f11_1),
    (12, "IndexAnalysis next to IndexOptimize", "Two job steps, one table. Our rows have their own CommandType, and Ola's code is untouched.", f12_1),
    (12, "How dbo.IndexAnalysis works", "Cheap catalog work per database, then the page-reading work per index partition.", f12_2),
    (13, "Matching analysis rows to an index command", "The last analysis before the command, and the first one after it.", f13_1),
    (13, "Report 2: finding the blind spot", "Indexes with unplanned empty space that IndexOptimize hasn't touched.", f13_2),
    (13, "The density pattern of a random key", "After each rebuild, page splits bring density back to about two-thirds.", f13_3),
    (13, "IndexOptimize alone vs with IndexAnalysis", "What you can see about the three interesting demo tables, with and without the extra rows.", f13_4),
]


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{tag}: {title}</title>
<link rel="stylesheet" href="figure.css">
</head>
<body>
<main>
<nav class="top"><a href="../{stem}.md">← Lesson {lesson:02d}: {lesson_title}</a><a href="index.html">All figures</a></nav>
<p class="eyebrow">{tag}</p>
<h1>{title}</h1>
<p class="lede">{desc}</p>
<figure>{svg}</figure>
<nav class="pager">{prev}{next}</nav>
</main>
</body>
</html>
"""


def fig_id(lesson, n, ext="html"):
    return f"{LESSONS[lesson][0]}_fig_{n}.{ext}"


def build():
    numbered = []
    counts = {}
    for lesson, title, desc, fn in FIGURES:
        counts[lesson] = counts.get(lesson, 0) + 1
        numbered.append((lesson, counts[lesson], title, desc, fn))

    for i, (lesson, n, title, desc, fn) in enumerate(numbered):
        stem, lesson_title = LESSONS[lesson]
        tag = f"Figure {lesson}.{n}"
        h, body = fn()
        prev = next_ = "<span></span>"
        if i > 0:
            pl, pn, pt, _, _ = numbered[i - 1]
            prev = f'<a href="{fig_id(pl, pn)}">← Figure {pl}.{pn}: {esc(pt)}</a>'
        if i < len(numbered) - 1:
            nl, nn, nt, _, _ = numbered[i + 1]
            next_ = f'<a class="next" href="{fig_id(nl, nn)}">Figure {nl}.{nn}: {esc(nt)} →</a>'
        out = PAGE.format(tag=tag, title=esc(title), desc=esc(desc), stem=stem, lesson=lesson,
                          lesson_title=esc(lesson_title), svg=svg(h, body, title), prev=prev, next=next_)
        (HERE / fig_id(lesson, n)).write_text(out, encoding="utf-8", newline="\n")
        (HERE / fig_id(lesson, n, "svg")).write_text(svg_file(h, body, title, desc),
                                                     encoding="utf-8", newline="\n")

    # gallery
    items = []
    current = None
    for lesson, n, title, desc, fn in numbered:
        if lesson != current:
            if current is not None:
                items.append("</ul>")
            items.append(f"<h2>Lesson {lesson:02d}: {esc(LESSONS[lesson][1])}</h2><ul class=\"gallery\">")
            current = lesson
        items.append(f'<li><a href="{fig_id(lesson, n)}"><img src="{fig_id(lesson, n, "svg")}" alt="" loading="lazy"><span class="eyebrow">Figure {lesson}.{n}</span>'
                     f"<strong>{esc(title)}</strong><span class=\"sm-p\">{esc(desc)}</span></a></li>")
    items.append("</ul>")
    gallery = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fragmentation figures</title>
<link rel="stylesheet" href="figure.css">
</head>
<body>
<main>
<nav class="top"><a href="../README.md">← Course index</a></nav>
<p class="eyebrow">Fragmentation, step by step</p>
<h1>All figures</h1>
<p class="lede">The drawings for every lesson, numbered the same way as in the lessons.</p>
{''.join(items)}
</main>
</body>
</html>
"""
    (HERE / "index.html").write_text(gallery, encoding="utf-8", newline="\n")
    return numbered


CAPTION = re.compile(r"^\s*\*Figure \d+\.\d+: .*\*.*$")
IMAGE = re.compile(r"^(\s*)\[!\[Figure \d+\.\d+: .*\]\(figures/.*\.svg\)\]\(figures/.*\.html\)\s*$")
TEXT_BLOCK = re.compile(r"^(\s*)```text\s*$")


def update_docs(numbered):
    by_lesson = {}
    for lesson, n, title, _, _ in numbered:
        by_lesson.setdefault(lesson, []).append((n, title))
    for lesson, figs in by_lesson.items():
        stem = LESSONS[lesson][0]
        path = DOCS / f"{stem}.md"
        lines = path.read_text(encoding="utf-8").split("\n")
        out = []
        i = 0
        k = 0
        in_code = False
        while i < len(lines):
            line = lines[i]
            m = TEXT_BLOCK.match(line) if not in_code else None
            m = m or (IMAGE.match(line) if not in_code else None)
            if not m:
                if re.match(r"^\s*```", line):
                    in_code = not in_code
                out.append(line)
                i += 1
                continue
            indent = m.group(1)
            if line.strip().startswith("```"):
                # an old ASCII block: skip it up to the closing fence
                i += 1
                while not re.match(r"^\s*```\s*$", lines[i]):
                    i += 1
            i += 1
            # drop an existing caption (blank line + caption)
            if i + 1 < len(lines) and lines[i].strip() == "" and CAPTION.match(lines[i + 1]):
                i += 2
            if k >= len(figs):
                raise SystemExit(f"{path.name}: more figures in the lesson than defined")
            n, title = figs[k]
            k += 1
            tag = f"Figure {lesson}.{n}"
            out.append(f"{indent}[![{tag}: {title}](figures/{fig_id(lesson, n, 'svg')})]"
                       f"(figures/{fig_id(lesson, n)})")
            out.append("")
            out.append(f"{indent}*{tag}: {title}.* [Open the drawing](figures/{fig_id(lesson, n)})")
        if k != len(figs):
            raise SystemExit(f"{path.name}: {k} figures in the lesson, but {len(figs)} defined")
        path.write_text("\n".join(out), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    numbered = build()
    update_docs(numbered)
    print(f"{len(numbered)} figures written to {HERE}")
