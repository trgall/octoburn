"""The head camera's real photos of burned markers (2026-12-22: 16 mm, brown on bag paper, soft
at Z50, the head's shadow down one side): every one is read, with its id (cvio.detect_aruco's
second look and _read_square)."""
import json
import os

import pytest

np = pytest.importorskip("numpy")          # skipped, not a collection error, where numpy is not installed

from lhp_pkg import cvio

DATA = os.path.join(os.path.dirname(__file__), "data", "burned_markers")


def real():
    with open(os.path.join(DATA, "photos.json")) as handle:
        return json.load(handle)


def read(photo):
    with open(os.path.join(DATA, photo["file"]), "rb") as handle:
        img = cvio.decode(handle.read())
    px_mm = 820.37 / (photo["head"][2] + 4.24)
    ids, px = cvio.detect_aruco(img, smooth=cvio.FAINT_MM * px_mm)
    return ids, [np.asarray(q) + photo["origin"] for q in px]


def test_every_real_photo_of_a_burned_marker_is_read_with_its_id():
    for photo in real()["photos"]:
        ids, px = read(photo)
        assert ids == [photo["id"]], photo["file"]
        # as read in the whole photo, before it was cropped and packed again: the corners hold to a pixel
        assert np.abs(px[0] - np.array(photo["corners"])).max() < 1.0, photo["file"]


def test_opencv_alone_throws_some_of_them_away_and_the_second_reading_is_exact(monkeypatch):
    import cv2
    photos = real()["photos"]
    kept = cvio._read_square
    monkeypatch.setattr(cvio, "_read_square", lambda *a: None)
    missed = [p["photo"] for p in photos if p["id"] not in read(p)[0]]
    assert set(missed) >= {0, 1, 14}                          # the photos the plugin could not use on the day
    monkeypatch.setattr(cvio, "_read_square", kept)
    photo = photos[0]
    with open(os.path.join(DATA, photo["file"]), "rb") as handle:
        g = cvio.gray(cvio.decode(handle.read()))
    look = cv2.GaussianBlur(np.clip(g, 0, 255).astype(np.uint8), (0, 0), 2.3)
    dictionary = cvio.aruco_dictionary("DICT_4X4_250")
    quad = np.array(photo["corners"]) - photo["origin"]
    for turn in range(4):                                     # the outline may start at any corner
        which, corners = cvio._read_square(look, g, np.roll(quad, turn, axis=0), dictionary)
        assert which == 242 and np.abs(corners - quad).max() < 2.0
    # a square of bare paper, and the marker with one cell painted over, are no marker
    assert cvio._read_square(look, g, quad + [-150.0, -150.0], dictionary) is None
    spoiled = g.copy()
    cell = (quad[1] - quad[0]) / 6.0, (quad[3] - quad[0]) / 6.0
    at = quad[0] + 2.5 * cell[0] + 1.5 * cell[1]              # the middle of a pale cell
    cv2.circle(spoiled, (int(at[0]), int(at[1])), 14, float(g[int(quad[0][1]) + 20, int(quad[0][0]) + 20]), -1)
    assert cvio._read_square(cv2.GaussianBlur(np.clip(spoiled, 0, 255).astype(np.uint8), (0, 0), 2.3), spoiled, quad,
                             dictionary) is None
