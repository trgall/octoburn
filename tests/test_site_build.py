# coding=utf-8
"""The Pages site (site/build.py): which Markdown pages it renders, and how links between them are
rewritten. pandoc is not needed here (CI's Pages workflow installs it for the real build): the
page list and the link rewriting are plain Python."""
import glob
import importlib.util
import os
import re

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("site_build", os.path.join(ROOT, "site", "build.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_every_user_page_in_docs_is_rendered_on_the_site(build):
    pages = build.site_pages()
    users = [os.path.relpath(p, ROOT).replace(os.sep, "/") for p in glob.glob(os.path.join(ROOT, "docs", "*.md"))]
    for src in users + ["README.md", "docs/firmware/README.md"]:
        assert src in pages, src
    for src in ("docs/INSTALL.md", "docs/FIRST_SETUP.md", "docs/CALIBRATION.md", "docs/PRINTING.md",
                "docs/TROUBLESHOOTING.md", "docs/GLOSSARY.md"):
        assert pages[src].endswith(".html") and pages[src] != "guide.html"
    outs = [out for _, out, _ in build.PAGES]
    assert len(set(outs)) == len(outs) and "index.html" not in outs      # no page overwrites another, or the home page
    assert not any(src.startswith("docs/photogrammetry/") for src in pages)  # the developers' notes stay on GitHub


def test_a_page_listed_but_not_in_the_repository_is_left_out_and_linked_on_github(build, tmp_path):
    os.makedirs(str(tmp_path / "docs"))
    (tmp_path / "docs" / "GLOSSARY.md").write_text("# Glossary\n")
    pages = build.site_pages(str(tmp_path))
    assert pages == {"docs/GLOSSARY.md": "glossary.html"}
    html = build.links('<a href="SURFACE_FOLLOWING.md">x</a>', "docs", pages, root=str(tmp_path))
    assert html == '<a href="%s/blob/main/docs/SURFACE_FOLLOWING.md">x</a>' % build.REPO


def test_links_between_the_rendered_pages_go_to_the_sites_pages_with_their_anchors(build):
    pages = build.site_pages()
    html = ('<a href="INSTALL.md#in-lightburn">a</a> <a href="FIRST_SETUP.md">b</a> <a href="../README.md#the-limits">c</a> '
            '<a href="USER_GUIDE.md#8-what-keeps-you-safe">d</a> <a href="firmware/README.md">e</a> '
            '<img src="img/ui_burn_flat.png"> <a href="photogrammetry/PLAN.md">f</a> <a href="#local">g</a> '
            '<a href="https://example.org/x.md">h</a>')
    assert build.links(html, "docs", pages) == (
        '<a href="install.html#in-lightburn">a</a> <a href="first-setup.html">b</a> <a href="reference.html#the-limits">c</a> '
        '<a href="guide.html#8-what-keeps-you-safe">d</a> <a href="firmware.html">e</a> '
        '<img src="img/guide/ui_burn_flat.png"> <a href="%s/blob/main/docs/photogrammetry/PLAN.md">f</a> '
        '<a href="#local">g</a> <a href="https://example.org/x.md">h</a>' % build.REPO)
    # from the README at the top, and from the firmware page one folder down
    assert build.links('<a href="docs/CALIBRATION.md#x">x</a>', "", pages) == '<a href="calibration.html#x">x</a>'
    assert build.links('<a href="../TROUBLESHOOTING.md">x</a>', "docs/firmware", pages) == '<a href="troubleshooting.html">x</a>'


def test_every_link_between_the_markdown_pages_lands_on_a_site_page(build):
    pages = build.site_pages()
    checked = 0
    for src in pages:
        with open(os.path.join(ROOT, src)) as handle:
            text = handle.read()
        base = os.path.dirname(src)
        for url in re.findall(r"\]\(([^)\s]+\.md(?:#[^)\s]*)?)\)", text):
            if url.startswith("http"):
                continue
            target = os.path.normpath(os.path.join(base, url.split("#")[0])).replace(os.sep, "/")
            if target.startswith("docs/photogrammetry/"):
                continue
            out = build.links('<a href="%s">x</a>' % url, base, pages)
            assert "github.com" not in out, (src, url)
            checked += 1
    assert checked >= 50
