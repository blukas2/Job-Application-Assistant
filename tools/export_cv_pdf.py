"""Export an application's Markdown CV to an ATS-safe PDF.

Usage:
  python tools\\export_cv_pdf.py "<job-folder-name>" [--paper A4|Letter] [--source cv-tailored.md]
                                [--lang en] [--allow-gaps] [--check]

Markdown stays the source of truth; the PDF is derived and only ever written to
Job-Applications/<job>/outputs/cv/cv-tailored.pdf. Needs `markdown` and `playwright`
(plus `python -m playwright install chromium`) for rendering.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import tempfile

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
CONFIG_PATH = os.path.join(REPO_ROOT, "config", "data-root.local.json")
CSS_PATH = os.path.join(REPO_ROOT, "templates", "cv-ats.css")
PDF_NAME = "cv-tailored.pdf"
CSP = "default-src 'none'; style-src 'unsafe-inline'"
FRONT_MATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
GAP_MARKER = re.compile(r"\[GAP\]", re.IGNORECASE)
LANG = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


class ExportError(Exception):
    pass


def load_data_root():
    """Same precedence as load_config() in .github/hooks/data_guard.py."""
    root = None
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            root = json.load(handle).get("dataRoot") or None
    except (OSError, ValueError):
        pass
    root = os.environ.get("JAA_DATA_DIR") or root
    if not root:
        raise ExportError("Data root is not configured (config/data-root.local.json or JAA_DATA_DIR).")
    return os.path.realpath(os.path.expanduser(root))


def _inside(path, base):
    path, base = os.path.normcase(path), os.path.normcase(base)
    try:
        return os.path.commonpath([path, base]) == base
    except ValueError:
        return False


def _plain_name(value, what):
    if (
        not value
        or value in (".", "..")
        or "/" in value
        or "\\" in value
        or ":" in value
        or "\x00" in value
        or value != value.strip()
        or value.endswith(".")
        or os.path.isabs(value)
    ):
        raise ExportError("%s must be a single plain name, got %r." % (what, value))


def resolve_paths(data_root, job, source="cv-tailored.md"):
    """Return (markdown_path, pdf_path); both verified to stay inside the job's outputs/."""
    _plain_name(job, "Job folder")
    _plain_name(source, "Source file")
    if not source.lower().endswith(".md"):
        raise ExportError("Source must be a .md file.")
    apps = os.path.realpath(os.path.join(data_root, "Job-Applications"))
    job_dir = os.path.realpath(os.path.join(apps, job))
    if not os.path.isdir(job_dir) or os.path.dirname(os.path.normcase(job_dir)) != os.path.normcase(apps):
        raise ExportError("No such application folder under Job-Applications/: %s" % job)
    outputs = os.path.realpath(os.path.join(job_dir, "outputs"))
    if not _inside(outputs, job_dir) or outputs == job_dir:
        raise ExportError("outputs/ of %s is missing or escapes the job folder." % job)
    md_path = os.path.realpath(os.path.join(outputs, "cv", source))
    pdf_path = os.path.realpath(os.path.join(outputs, "cv", PDF_NAME))
    for path in (md_path, pdf_path):
        if not _inside(path, outputs):
            raise ExportError("Refusing path outside outputs/: %s" % path)
    return md_path, pdf_path


def pdf_state(md_path, pdf_path):
    if not os.path.exists(pdf_path):
        return "no pdf"
    return "up to date" if os.path.getmtime(pdf_path) >= os.path.getmtime(md_path) else "stale"


def strip_front_matter(text):
    return FRONT_MATTER.sub("", text, count=1)


def _markdown_to_html(body):
    import markdown
    from markdown.extensions import Extension

    class PlainText(Extension):
        """No raw HTML and no images: the CV must be plain text."""

        def extendMarkdown(self, md):
            md.preprocessors.deregister("html_block")
            for name in ("html", "image_link", "image_reference"):
                md.inlinePatterns.deregister(name)

    return markdown.markdown(body, extensions=["sane_lists", PlainText()])


def build_html(body, css, lang="en"):
    content = _markdown_to_html(body)
    match = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.DOTALL)
    title = html.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip() if match else "CV"
    return (
        '<!DOCTYPE html>\n<html lang="%s">\n<head>\n<meta charset="utf-8">\n'
        '<meta http-equiv="Content-Security-Policy" content="%s">\n'
        "<title>%s</title>\n<style>\n%s\n</style>\n</head>\n<body>\n%s\n</body>\n</html>\n"
        % (html.escape(lang, quote=True), CSP, html.escape(title), css, content)
    )


def count_pages(pdf_bytes):
    return len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", pdf_bytes))


def render_pdf(html_text, pdf_path, paper="A4"):
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ExportError("Playwright is missing: python -m pip install playwright markdown")
    folder = os.path.dirname(pdf_path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=".tmp", prefix="cv-", dir=folder)
    os.close(fd)
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except PlaywrightError as exc:
                raise ExportError(
                    "Chromium could not be launched; run: python -m playwright install chromium\n%s" % exc
                )
            try:
                page = browser.new_page(java_script_enabled=False)
                page.set_content(html_text)
                page.pdf(
                    path=tmp_path,
                    format=paper,
                    print_background=False,
                    prefer_css_page_size=True,
                    display_header_footer=False,
                )
            finally:
                browser.close()
        os.replace(tmp_path, pdf_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    with open(pdf_path, "rb") as handle:
        return count_pages(handle.read())


def run(args):
    md_path, pdf_path = resolve_paths(load_data_root(), args.job, args.source)
    if not os.path.isfile(md_path):
        raise ExportError("Markdown source not found: %s" % md_path)
    if args.check:
        print(pdf_state(md_path, pdf_path))
        return 0
    if not LANG.match(args.lang):
        raise ExportError("Invalid --lang value: %r" % args.lang)
    with open(md_path, encoding="utf-8") as handle:
        body = strip_front_matter(handle.read())
    if not body.strip():
        raise ExportError("The CV is empty after removing the front matter.")
    if GAP_MARKER.search(body) and not args.allow_gaps:
        raise ExportError("The CV still contains [GAP] markers. Resolve them or pass --allow-gaps.")
    with open(CSS_PATH, encoding="utf-8") as handle:
        css = handle.read()
    if args.paper == "Letter":
        css = css.replace("size: A4;", "size: Letter;")
    pages = render_pdf(build_html(body, css, args.lang), pdf_path, args.paper)
    print("Wrote %s (%d page%s)" % (pdf_path, pages, "" if pages == 1 else "s"))
    if pages > 2:
        print("Warning: the CV is %d pages; consider shortening it to 2." % pages)
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Export a Markdown CV to an ATS-safe PDF.")
    parser.add_argument("job", help="job folder name under Job-Applications/")
    parser.add_argument("--paper", choices=["A4", "Letter"], default="A4")
    parser.add_argument("--source", default="cv-tailored.md")
    parser.add_argument("--lang", default="en")
    parser.add_argument("--allow-gaps", action="store_true")
    parser.add_argument("--check", action="store_true", help="report no pdf / up to date / stale and exit")
    return parser.parse_args(argv)


def main(argv=None):
    try:
        return run(parse_args(sys.argv[1:] if argv is None else argv))
    except ExportError as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
