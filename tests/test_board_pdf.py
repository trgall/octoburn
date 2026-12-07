# coding=utf-8
"""The calibration board as a true-size page to print, and the crosses as a file to burn.

2026-12-07: the tab linked PNG pages that are only the right size "at 600 dpi", spoke of PDFs
that were not there, and told the owner to burn four crosses with no file to burn. The PDF is
read back here as a printer would: its page, where and how big the board's image is placed, the
image itself, and the 100 mm line.
"""
import re
import types
import zlib

import numpy as np
import pytest

from test_closeup_plugin import ready
from test_plugin import _fake_tornado, module  # noqa: F401  (module is a fixture)
from lhp_pkg import calib_solve as cs
from lhp_pkg import closeup_plan as cp
from lhp_pkg import cvio
from lhp_pkg.closeup_libs import CloseupError

MM = 25.4 / 72.0                          # one PDF point
NUM = rb"(-?[\d.]+)"
LETTER, TABLOID = (215.9, 279.4), (279.4, 431.8)
SHEET_A, SHEET_B = cs.BOARD_SPLIT["sheets"]


def read(pdf):
    """The page as a printer has it, in mm from its bottom left: page (w, h), board (x, y, w, h),
    image (the board's pixels), lines [(x0, y0, x1, y1)], rows [(upright, x, y, text)]."""
    assert pdf.startswith(b"%PDF-1.4\n") and pdf.endswith(b"%%EOF\n")
    table = int(re.search(rb"startxref\n(\d+)\n", pdf).group(1))
    assert pdf[table:table + 5] == b"xref\n"
    offsets = [int(v) for v in re.findall(rb"(\d{10}) 00000 n \n", pdf)]
    assert [pdf[o:o + 8] for o in offsets] == [b"%d 0 obj\n" % (n + 1) for n in range(len(offsets))] and len(offsets) == 6
    page = tuple(float(v) * MM for v in re.search(rb"/MediaBox \[0 0 " + NUM + b" " + NUM + rb"\]", pdf).groups())
    start = pdf.index(b"stream\n") + 7
    content = pdf[start:pdf.index(b"\nendstream")]
    assert int(re.search(rb"<< /Length (\d+) >>", pdf).group(1)) == len(content)
    w, h, length = [int(v) for v in re.search(rb"/Width (\d+) /Height (\d+) .*?/BitsPerComponent 1 /Filter "
                                              rb"/FlateDecode /Length (\d+)", pdf).groups()]
    start = pdf.index(b"stream\n", pdf.index(b"/Subtype /Image")) + 7
    rows = np.frombuffer(zlib.decompress(pdf[start:start + length]), np.uint8).reshape(h, -1)
    image = np.unpackbits(rows, axis=1)[:, :w] * 255
    bw, bh, bx, by = [float(v) * MM for v in re.search(
        NUM.join([rb"q ", rb" 0 0 ", rb" ", rb" ", rb" cm /Im0 Do Q"]), content).groups()]
    lines = [tuple(float(v) * MM for v in found)
             for found in re.findall(NUM.join([rb"", rb" ", rb" m ", rb" ", rb" l S"]), content)]
    texts = [(matrix == b"0 1 -1 0", float(x) * MM, float(y) * MM, re.sub(r"\\(.)", r"\1", text.decode("ascii")))
             for matrix, x, y, text in re.findall(rb"BT /F1 6 Tf (1 0 0 1|0 1 -1 0) " + NUM + b" " + NUM + rb" Tm \((.*?)\) Tj ET",
                                                  content)]
    return dict(page=page, board=(bx, by, bw, bh), image=image, lines=lines, rows=texts)


def length(line):
    return float(np.hypot(line[2] - line[0], line[3] - line[1]))


def corners(image, spec):
    """The board found in the PDF's image, shrunk to 6 px per mm: (how many corners, their spacing in mm)."""
    small = image[::4, ::4].astype(np.uint8)
    ids, px = cvio.detect_charuco(np.dstack([small] * 3), spec)
    step = np.median(np.diff(px[np.argsort(ids)][:spec["squares"][0] - 1, 0]))
    return len(ids), step / (cvio.PDF_PX_PER_MM / 4.0)


@pytest.mark.parametrize("spec, paper, label, found, upright", [
    (cs.BOARD, None, "", 12 * 17, False),                    # 195 x 270 mm on A4: the words go under it
    (cs.BOARD, LETTER, "", 12 * 17, True),                   # on Letter there is room only up its side
    (cs.BOARD_LARGE, None, "", 12 * 16, False),
    (SHEET_A, None, "Sheet A", 12 * 9, True),
])
def test_the_board_pdf_is_the_boards_true_size_on_its_paper_with_a_100_mm_line(spec, paper, label, found, upright):
    page = read(cvio.board_pdf(spec, name=label, page_mm=paper))
    want = paper or spec["page"]
    assert page["page"] == pytest.approx(want, abs=0.01)
    bw, bh = spec["squares"][0] * spec["square"], spec["squares"][1] * spec["square"]
    assert page["board"] == pytest.approx(((want[0] - bw) / 2, (want[1] - bh) / 2, bw, bh), abs=0.01)
    assert page["image"].shape == (bh * cvio.PDF_PX_PER_MM, bw * cvio.PDF_PX_PER_MM)
    assert corners(page["image"], spec) == (found, pytest.approx(spec["square"], abs=0.01))
    assert max(length(line) for line in page["lines"]) == pytest.approx(100.0, abs=0.001)
    # two rows of words beside the line, along the board's edge and no longer than it
    assert [row[0] for row in page["rows"]] == [upright, upright]
    said = page["rows"][0][3]
    assert said.startswith("100 mm when printed at true size.") and "squares of %g mm." % spec["square"] in said
    assert (label + ": ") in said if label else "Sheet" not in said
    assert page["rows"][1][3] == "Print at 100 % (actual size, no fit to page). Tape it down flat."
    bx, by = page["board"][:2]
    for turned, x, y, text in page["rows"]:
        end = (y if turned else x) + len(text) * 0.6 * 6.0 * MM          # Courier: every character 0.6 of its size
        assert end <= (by + bh if turned else bx + bw)
        assert 3.0 <= x <= want[0] - 3.0 and 3.0 <= y <= want[1] - 3.0   # and nothing at the very edge of the paper
        assert (x < bx) if turned else (y < by)                          # outside the board


def test_the_second_letter_sheet_is_a_whole_page_with_the_cut_drawn_on_it():
    page = read(cvio.board_pdf(SHEET_B, name="Sheet B", page_mm=SHEET_A["page"], keep_mm=SHEET_B["page"][1]))
    assert page["page"] == pytest.approx((279.4, 215.9), abs=0.01)
    # centred in the 144.1 mm that is kept, from the top of the page
    assert page["board"] == pytest.approx((9.7, 215.9 - 144.1 + 12.05, 260.0, 120.0), abs=0.01)
    assert corners(page["image"], SHEET_B) == (12 * 5, pytest.approx(20.0, abs=0.01))
    cut = [line for line in page["lines"] if length(line) > 200.0]
    assert cut == [pytest.approx((0.0, 215.9 - 144.1, 279.4, 215.9 - 144.1), abs=0.01)]
    assert page["rows"][-1][3].startswith("Cut along the dashed line, 144.1 mm from the top of the page")
    assert page["rows"][-1][2] < 215.9 - 144.1 < page["rows"][1][2]      # the cut's words are on the offcut


def test_a_board_too_big_for_the_paper_is_refused():
    with pytest.raises(CloseupError, match="260 x 340 mm.* does not fit 215.9 x 279.4 mm paper"):
        cvio.board_pdf(cs.BOARD_LARGE, page_mm=LETTER)


def test_the_plugin_serves_each_boards_pdf_to_those_who_may_view(module, tmp_path, monkeypatch):
    p, rig, screen = ready(module, tmp_path, model=False)
    ask = types.SimpleNamespace(args={})
    monkeypatch.setattr(module.flask, "request", ask, raising=False)
    out = p.closeup_board_pdf()
    assert out.mimetype == "application/pdf" and "octoburn-board-a4.pdf" in out.headers["Content-Disposition"]
    assert read(out.body)["page"] == pytest.approx((210.0, 297.0), abs=0.01)
    for args, paper, name in ((dict(paper="Letter"), LETTER, "a4-on-letter"), (dict(board="large"), TABLOID, "large"),
                              (dict(board="large", paper="a3"), (297.0, 420.0), "large-on-a3"),
                              (dict(board="split", sheet="A"), (279.4, 215.9), "split-a"),
                              (dict(board="split", sheet="b"), (279.4, 215.9), "split-b")):
        ask.args = args
        out = p.closeup_board_pdf()
        assert read(out.body)["page"] == pytest.approx(paper, abs=0.01), args
        assert "octoburn-board-%s.pdf" % name in out.headers["Content-Disposition"]
    ask.args = dict(board="split")
    assert p.closeup_board_pdf() == ("This board is 2 sheets, each printed on its own page: ask for sheet=a or sheet=b.", 400)
    ask.args = dict(board="large", paper="letter")
    body, code = p.closeup_board_pdf()
    assert code == 400 and body.startswith("The board (260 x 340 mm) does not fit")
    ask.args = dict(paper="napkin")
    assert p.closeup_board_pdf() == ("paper must be one of: a3, a4, letter, tabloid.", 400)
    ask.args = dict(board="poster")
    with pytest.raises(module.flask.Abort):
        p.closeup_board_pdf()
    monkeypatch.setattr(p, "_allowed", lambda key: False)
    ask.args = {}
    for route in (p.closeup_board_pdf, p.closeup_crosses):
        with pytest.raises(module.flask.Abort) as refused:
            route()
        assert refused.value.args[0] == 403


def test_the_crosses_file_has_the_four_crosses_where_the_cross_photos_look_for_them(module, tmp_path):
    p, rig, screen = ready(module, tmp_path, model=False)
    out = p.closeup_crosses()
    assert out.mimetype == "image/svg+xml" and "octoburn-crosses.svg" in out.headers["Content-Disposition"]
    assert out.body == cp.crosses_svg(p.CROSSES_LB)
    assert 'width="320mm" height="350mm" viewBox="0 0 320 350"' in out.body
    lines = [tuple(float(v) for v in found) for found in
             re.findall(r'<line x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="([\d.]+)" stroke="#000000"', out.body)]
    assert len(lines) == 8 and all(length(line) == 16.0 for line in lines)
    # SVG y runs down from the top of the bed: LightBurn (60, 100) is drawn at (60, 250)
    centres = sorted(set(((a + c) / 2, 350.0 - (b + d) / 2) for a, b, c, d in lines))
    assert centres == sorted(p.CROSSES_LB)
    assert out.body.count("<rect") == 1 and 'stroke="#0000FF"' in out.body      # the bed's outline, its own colour


def test_a_cross_off_the_bed_is_not_drawn():
    with pytest.raises(ValueError, match=r"a cross at LightBurn \(316, 100\) does not fit the bed"):
        cp.crosses_svg([(316.0, 100.0)])
