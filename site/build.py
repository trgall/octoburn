#!/usr/bin/env python3
"""Build the GitHub Pages site into _site/: the static page, the films, and the user pages and
README rendered from the repository's Markdown with pandoc (so the docs have one source). pandoc
is not needed to import this file: the page list and the link rewriting are plain Python."""
import os, re, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
OUT = os.path.join(ROOT, "_site")
REPO = "https://github.com/chrisns/octoburn"
# (Markdown source, site page, title): every user page the site renders. A link from one to
# another becomes a link to the other's site page; any other repository link goes to GitHub.
# A source that is not in the repository (yet) is left out, and links to it go to GitHub.
PAGES = (
    ("docs/USER_GUIDE.md", "guide.html", "User guide"),
    ("README.md", "reference.html", "Reference"),
    ("docs/INSTALL.md", "install.html", "Install"),
    ("docs/FIRST_SETUP.md", "first-setup.html", "First-time setup"),
    ("docs/CALIBRATION.md", "calibration.html", "Calibration"),
    ("docs/PRINTING.md", "printing.html", "3D printing"),
    ("docs/TROUBLESHOOTING.md", "troubleshooting.html", "Troubleshooting"),
    ("docs/WHY_IT_DOES_THAT.md", "why.html", "Why it does that"),
    ("docs/GLOSSARY.md", "glossary.html", "Glossary"),
    ("docs/SURFACE_FOLLOWING.md", "surface-following.html", "Surface following"),
    ("docs/firmware/README.md", "firmware.html", "Firmware"),
)


def site_pages(root=ROOT):
    """{source: site page} for the pages in PAGES whose source exists under root."""
    return dict((src, out) for src, out, _ in PAGES if os.path.isfile(os.path.join(root, src)))


def links(html, base, pages=None, root=ROOT):
    """Repository-relative links become site pages or GitHub URLs. base: the folder of the page
    the links are in (relative to the repository); pages: {source: site page} (site_pages())."""
    pages = site_pages(root) if pages is None else pages

    def fix(m):
        attr, url = m.group(1), m.group(2)
        if re.match(r"^(https?:|mailto:|#|data:)", url):
            return m.group(0)
        path = os.path.normpath(os.path.join(base, url.split("#")[0])).replace(os.sep, "/") if url.split("#")[0] else ""
        frag = ("#" + url.split("#", 1)[1]) if "#" in url else ""
        if path in pages:
            return '%s="%s%s"' % (attr, pages[path], frag)
        if path.startswith("docs/img/"):
            return '%s="img/guide/%s"' % (attr, path[len("docs/img/"):])
        if path.startswith("octoprint_laserheightprobe/static/img/"):
            return '%s="img/%s"' % (attr, os.path.basename(path))
        kind = "tree" if (url.endswith("/") or os.path.isdir(os.path.join(root, path))) else "blob"
        return '%s="%s/%s/main/%s%s"' % (attr, REPO, kind, path, frag)
    return re.sub(r'(href|src)="([^"]+)"', fix, html)


def pandoc(src, template, title):
    with open(os.path.join(ROOT, ".toc.tmp"), "w") as f:
        f.write(template)
    try:
        return subprocess.run(
            ["pandoc", "-f", "gfm", "-t", "html5", "--toc", "--toc-depth=2", "--template", os.path.join(ROOT, ".toc.tmp"),
             "-M", "pagetitle=" + title, os.path.join(ROOT, src)], check=True, capture_output=True, text=True).stdout
    finally:
        os.remove(os.path.join(ROOT, ".toc.tmp"))


def render(src, out, title):
    base = os.path.dirname(src)
    body = links(pandoc(src, "$body$", title), base)
    toc = links(pandoc(src, "$toc$", title), base)
    # the Markdown's own centred logo paragraph duplicates the masthead
    body = re.sub(r'<p align="center"><img [^>]*octoburn-256[^>]*></p>\s*', "", body)
    page = open(os.path.join(SITE, "doc_template.html")).read()
    page = page.replace("$pagetitle$", title).replace("$source$", src).replace("$toc$", toc).replace("$body$", body)
    with open(os.path.join(OUT, out), "w") as f:
        f.write(page)


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.copytree(SITE, OUT, ignore=shutil.ignore_patterns("build.py", "doc_template.html", "__pycache__"))
    shutil.copytree(os.path.join(ROOT, "docs", "img"), os.path.join(OUT, "img", "guide"))
    for src, out, title in PAGES:
        if src in site_pages():
            render(src, out, title)
    open(os.path.join(OUT, ".nojekyll"), "w").close()
    print("built", OUT)


if __name__ == "__main__":
    sys.exit(main())
