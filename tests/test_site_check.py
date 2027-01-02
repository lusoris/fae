# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Unit tests for tools/site_check/check.py across positive, negative and boundary site trees.

Covers clean static sites and clean neighbours for every markup, SVG, CSS and filesystem rule;
planted external loads for HTML ``<image>`` (``src``, ``srcset``), ``background`` on ``<body>`` and
all nine HTML table elements (``table``, ``thead``, ``tbody``, ``tfoot``, ``tr``, ``td``, ``th``,
``col``, ``colgroup``), HTML-standard ``srcset`` and ``imagesrcset`` candidate parsing (including
``data:`` commas, trailing-comma candidates and parenthesized descriptors), multiple prefixed
``:href`` attributes on one element, SVG ``<set>`` and ``<animate>`` (``to``, ``from``, ``by`` and
``;``-separated ``values`` for ``href`` / ``:href`` and CSS attributes), ``<input src>``,
``<source src>``, ``<use>``, ``<feImage>``, ``<link>`` ``as=script`` / ``as=image`` /
``apple-touch-icon`` / ``imagesrcset``, font URLs detected by suffix outside ``@font-face``,
upper-case ``HTTPS:``, ``.htm`` files, ``data:`` and ``javascript:`` embedded documents on
``<iframe>``, ``<frame>``, ``<embed>`` and ``<object>``, CDATA refusal in ``.html`` / ``.htm`` and
CDATA CSS scanning inside ``<style>`` in ``.svg``, ``<style>`` character-reference raw and
``html.unescape`` deduplicated scanning, CSS ``@namespace`` non-loading strings and ``url()`` with
scanning after ``;``, invalid UTF-8, named pipes as non-regular files, and exact at-cap / one-above
boundaries for ``MAX_SITE_FILES``, ``MAX_DIRS``, ``MAX_DIR_ENTRIES``, ``MAX_FILE_BYTES``,
``MAX_STYLE_CHUNKS``, ``MAX_ATTRS``, ``MAX_SRCSET_PARTS``, ``MAX_VALUES_PARTS`` and
``MAX_REPORTED_FAULTS``.
"""

from __future__ import annotations

import contextlib
import io
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import tool_loader

site_check = tool_loader.load_tool("tools/site_check/check.py")

CLEAN_INDEX = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>BullShift</title>
    <link rel="canonical" href="https://lusoris.github.io/bullshift/">
    <link rel="sitemap" type="application/xml" href="https://lusoris.github.io/bullshift/sitemap.xml">
    <link rel="stylesheet" href="assets/stylesheets/theme.css">
    <script src="assets/javascripts/bundle.js"></script>
  </head>
  <body>
    <a href="https://github.com/lusoris/bullshift">Repository</a>
    <a href="http://example.org/plain-link">Plain HTTP link</a>
    <a href="//example.org/protocol-relative-link">Protocol-relative link</a>
    <img src="assets/figures/job-flow.light.svg#only-light" alt="Job flow">
    <img src="http_notes/diagram.png" alt="Local prefix lookalike">
  </body>
</html>
"""

CLEAN_CSS = """/* Comment mentioning https://cdn.example.invalid/ignored.css */
@font-face {
  font-family: "Sample";
  src: url("../fonts/sample/sample.woff2") format("woff2");
}
.icon {
  background-image: url("data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%27http%3A//www.w3.org/2000/svg%27/%3E");
}
.quote::after {
  content: "https://example.invalid/not-a-fetch";
}
"""

CLEAN_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">
  <title>Flow</title>
  <desc>Local vector diagram</desc>
  <rect x="1" y="1" width="98" height="38" fill="#0b1020"/>
</svg>
"""


def write_tree(root: pathlib.Path, files: dict[str, str | bytes]) -> None:
    """Write relative UTF-8 or byte entries into root for a synthetic site fixture."""
    for rel_path, content in files.items():  # bound: synthetic fixture entry count
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")


def run_cli(args: list[str]) -> tuple[int, str, str]:
    """Run site_check.main with captured stdout and stderr; return (code, stdout, stderr)."""
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        code = site_check.main(args)
    return code, out_buf.getvalue(), err_buf.getvalue()


def assert_exact_site_fault(
    case: unittest.TestCase,
    files: dict[str, str | bytes],
    expected_fault: str,
) -> None:
    """Build a temporary site and assert check_site and main report only expected_fault."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        write_tree(root, files)
        faults = site_check.check_site(root)
        code, stdout, stderr = run_cli([str(root)])
    case.assertEqual(faults, [expected_fault])
    case.assertEqual(code, 1)
    case.assertEqual(stdout, "")
    case.assertEqual(stderr, f"{expected_fault}\n")


def assert_clean_site(case: unittest.TestCase, files: dict[str, str | bytes]) -> None:
    """Build a temporary site and assert check_site and main report zero faults."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        write_tree(root, files)
        faults = site_check.check_site(root)
        code, stdout, stderr = run_cli([str(root)])
    case.assertEqual(faults, [])
    case.assertEqual(code, 0, stderr)
    case.assertEqual(stdout, "")
    case.assertEqual(stderr, "")


class PositiveTests(unittest.TestCase):
    """Self-contained static sites with allowed links and local assets pass with exit 0."""

    def test_clean_site_passes_cli_and_library(self) -> None:
        """A site with index.html, local assets, data URIs and allowed links passes."""
        files: dict[str, str | bytes] = {
            "index.html": CLEAN_INDEX,
            "install/index.html": '<a href="../">Home</a>',
            "assets/stylesheets/theme.css": CLEAN_CSS,
            "assets/figures/job-flow.light.svg": CLEAN_SVG,
            "assets/fonts/sample/sample.woff2": b"\x00\x01\x02woff2",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, files)
            self.assertEqual(site_check.check_site(root), [])
            code, stdout, stderr = run_cli([str(root)])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")

    def test_clean_neighbours_stay_fault_free(self) -> None:
        """Local backslash paths, local media/base/refresh/SVG attrs and non-URL CSS strings pass."""
        clean_neighbors_html = (
            "<!doctype html><html><head>"
            '<base href="../">'
            '<meta http-equiv="refresh" content="0; url=install/index.html">'
            '<meta http-equiv="refresh" content="30">'
            '<meta name="description" content="0; url=https://example.invalid/not-refresh">'
            '</head><body background="assets/bg.png">'
            r'<img src="assets\a.png" alt="Backslash relative">'
            '<video src="assets/clip.mp4" poster="assets/poster.jpg"><track src="assets/en.vtt"></video>'
            '<audio src="assets/clip.ogg"></audio>'
            '<iframe src="assets/local.html"></iframe>'
            "</body></html>"
        )
        clean_neighbors_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<rect width="10" height="10" fill="#0b1020" stroke="url(#grad)" filter="url(#f)" '
            'mask="url(#m)" clip-path="url(#c)" marker="url(#mk)" marker-start="url(#ms)" '
            'marker-mid="url(#mm)" marker-end="url(#me)" cursor="pointer"/>'
            '<circle cx="5" cy="5" r="4" fill="url(#grad)"/>'
            "</svg>"
        )
        clean_neighbors_css = "\n".join((
            '@\\69mport "local.css";',
            '@font-f\\61 ce { font-family: "Sample"; src: u\\72l("../fonts/sample/sample.woff2"); }',
            r".a\'b { color: red }",
            '.c::after { content: "https://x"; }',
            '.d { background-image: image-set("local-1x.png" 1x type("image/png"), "local-2x.png" 2x); }',
            '.e { background-image: -webkit-image-set("local.png" 1x); }',
            '.f { background-image: image("local.png"); }',
            '.g { background-image: cross-fade("a.png", "b.png", 50%); }',
            '.h { background-image: -webkit-cross-fade("a.png", "b.png", 50%); }',
            '.i { background-image: src("local.png"); }',
            '.j { content: "escaped\\\nurl(https://cdn.example.invalid/inside-string.png)"; }',
            '.k { content: "broken\n} .l { background: url("local.png"); }',
        ))
        self.assertEqual(site_check.scan_css(r".a\'b { color: red }", "alone.css"), [])
        self.assertEqual(site_check.scan_css('.c { content: "https://x"; }', "content.css"), [])
        files: dict[str, str | bytes] = {
            "index.html": clean_neighbors_html,
            "assets/flow.svg": clean_neighbors_svg,
            "assets/extra.css": clean_neighbors_css,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, files)
            self.assertEqual(site_check.check_site(root), [])
            code, _stdout, stderr = run_cli([str(root)])
        self.assertEqual(code, 0, stderr)


class NegativeTests(unittest.TestCase):
    """Missing index.html, symlinks, and one planted external of each kind fail with exit 1."""

    def assert_site_faults(self, files: dict[str, str | bytes], expected_kind: str) -> str:
        """Build a site from files and assert exactly one fault of expected_kind via library and CLI."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, files)
            faults = site_check.check_site(root)
            code, _stdout, stderr = run_cli([str(root)])
        self.assertEqual(code, 1, f"expected exit 1 for {expected_kind!r}, got stderr={stderr!r}")
        self.assertEqual(len(faults), 1, faults)
        err_lines = stderr.splitlines()
        self.assertEqual(len(err_lines), 1, stderr)
        _rel, body = faults[0].split(": ", 1)
        actual_kind = body.split(" (", 1)[0]
        self.assertEqual(actual_kind, expected_kind, faults)
        return stderr

    def test_missing_root_index_html_faults(self) -> None:
        """An empty site or a site with only nested index.html fails for missing root index.html."""
        self.assert_site_faults({}, "missing index.html")
        self.assert_site_faults({"guide/index.html": "<h1>Guide</h1>"}, "missing index.html")

    def test_planted_external_script_faults(self) -> None:
        """External HTML script src, modulepreload link, and SVG script href each fail."""
        cases = (
            ("index.html", '<script src="https://cdn.example.invalid/mermaid.min.js"></script>', "external script"),
            ("index.html", '<script src="//cdn.example.invalid/app.js"></script>', "external script"),
            ("index.html", '<link rel="modulepreload" href="http://cdn.example.invalid/m.js">', "external script"),
            (
                "assets/bad.svg",
                '<svg xmlns="http://www.w3.org/2000/svg"><script href="https://cdn.example.invalid/s.js"/></svg>',
                "external script",
            ),
        )
        for rel_path, snippet, label in cases:  # bound: four planted script cases
            with self.subTest(rel_path=rel_path, snippet=snippet):
                files: dict[str, str | bytes] = {"index.html": CLEAN_INDEX, rel_path: snippet}
                self.assert_site_faults(files, label)

    def test_planted_external_stylesheet_faults(self) -> None:
        """External stylesheet links, mixed rel tokens, and xml-stylesheet instructions each fail."""
        cases = (
            ('<link rel="stylesheet" href="https://cdn.example.invalid/site.css">', "external stylesheet"),
            ('<link rel="canonical stylesheet" href="https://cdn.example.invalid/both.css">', "external stylesheet"),
            ('<link rel="preload" as="style" href="//cdn.example.invalid/p.css">', "external stylesheet"),
            (
                '<?xml-stylesheet type="text/css" href="http://cdn.example.invalid/pi.css"?><h1>Hi</h1>',
                "external stylesheet",
            ),
        )
        for snippet, label in cases:  # bound: four planted stylesheet cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, label)

    def test_planted_external_font_faults(self) -> None:
        """External font preload links, @font-face urls, and SVG font-face-uri elements each fail."""
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            (
                {"index.html": '<link rel="preload" as="font" href="https://fonts.example.invalid/sample.woff2">'},
                "external font",
            ),
            (
                {
                    "index.html": CLEAN_INDEX,
                    "assets/fonts.css": '@font-face { font-family: X; src: url("https://fonts.example.invalid/x.ttf"); }',
                },
                "external font",
            ),
            (
                {
                    "index.html": CLEAN_INDEX,
                    "assets/f.svg": '<svg xmlns="http://www.w3.org/2000/svg">'
                    '<font-face-uri xlink:href="//fonts.example.invalid/svgfont.svg"/></svg>',
                },
                "external font",
            ),
        )
        for files, label in cases:  # bound: three planted font cases
            with self.subTest(files=sorted(files)):
                self.assert_site_faults(files, label)

    def test_planted_external_image_faults(self) -> None:
        """External img src, srcset, picture source, video poster, icon link and SVG image each fail."""
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            ({"index.html": '<img src="http://img.example.invalid/shot.png" alt="x">'}, "external image"),
            ({"index.html": '<img srcset="local.png 1x, //img.example.invalid/2x.png 2x" alt="x">'}, "external image"),
            (
                {"index.html": '<picture><source srcset="https://img.example.invalid/pic.webp"></picture>'},
                "external image",
            ),
            ({"index.html": '<video poster="https://img.example.invalid/poster.jpg"></video>'}, "external image"),
            ({"index.html": '<link rel="icon" href="https://img.example.invalid/favicon.ico">'}, "external image"),
            (
                {
                    "index.html": CLEAN_INDEX,
                    "assets/fig.svg": '<svg xmlns="http://www.w3.org/2000/svg">'
                    '<image href="https://img.example.invalid/embed.png"/></svg>',
                },
                "external image",
            ),
        )
        for files, label in cases:  # bound: six planted image cases
            with self.subTest(files=sorted(files)):
                self.assert_site_faults(files, label)

    def test_planted_external_iframe_faults(self) -> None:
        """External iframe, frame, embed and object embeds each fail."""
        cases = (
            '<iframe src="https://embed.example.invalid/player"></iframe>',
            '<frame src="//embed.example.invalid/legacy">',
            '<embed src="http://embed.example.invalid/widget">',
            '<object data="https://embed.example.invalid/doc.pdf"></object>',
        )
        for snippet in cases:  # bound: four planted iframe cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, "external iframe")

    def test_planted_external_css_url_faults(self) -> None:
        """External CSS url() in a stylesheet, a <style> block, or an inline style attribute fails."""
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            (
                {"index.html": CLEAN_INDEX, "assets/a.css": ".hero { background: url(//cdn.example.invalid/bg.png); }"},
                "external css url()",
            ),
            (
                {"index.html": '<style>body { background-image: url("https://cdn.example.invalid/bg.svg"); }</style>'},
                "external css url()",
            ),
            (
                {
                    "index.html": '<a href="https://github.com/lusoris/bullshift" '
                    "style=\"background: url('http://cdn.example.invalid/inline.png')\">Repo</a>"
                },
                "external css url()",
            ),
        )
        for files, label in cases:  # bound: three planted css url() cases
            with self.subTest(files=sorted(files)):
                self.assert_site_faults(files, label)

    def test_planted_external_css_import_faults(self) -> None:
        """External CSS @import with double quotes, single quotes, url(), or inner comments fails."""
        cases = (
            '@import "https://cdn.example.invalid/reset.css";',
            "@import '//cdn.example.invalid/typography.css';",
            "@import url(http://cdn.example.invalid/layout.css);",
            '@IMPORT /* comment */ "https://cdn.example.invalid/commented.css";',
        )
        for css_line in cases:  # bound: four planted @import cases
            with self.subTest(css_line=css_line):
                self.assert_site_faults(
                    {"index.html": CLEAN_INDEX, "assets/import.css": css_line},
                    "external css @import",
                )

    def test_unlisted_link_rel_faults(self) -> None:
        """External <link> elements outside canonical and sitemap (preconnect, missing rel) fail."""
        for snippet in (
            '<link rel="preconnect" href="https://fonts.gstatic.com">',
            '<link href="https://cdn.example.invalid/unknown">',
        ):  # bound: two unlisted link cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, "external stylesheet or link")

    def test_planted_backslash_external_urls_fault(self) -> None:
        """Leading backslash authority prefixes (\\\\host and /\\host) fault as external URLs."""
        cases = (
            (r'<script src="\\cdn.example.invalid/a.js"></script>', "external script"),
            (r'<script src="/\cdn.example.invalid/a.js"></script>', "external script"),
            (r'<img src="https:\\img.example.invalid\a.png" alt="x">', "external image"),
        )
        for snippet, kind in cases:  # bound: three planted backslash URL cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, kind)

    def test_planted_media_body_and_base_attrs_fault(self) -> None:
        """External video/audio/track src, video poster, body background and base href each fault."""
        cases = (
            ('<video src="https://media.example.invalid/v.mp4"></video>', "external media"),
            ('<video poster="https://img.example.invalid/p.jpg"></video>', "external image"),
            ('<audio src="//media.example.invalid/a.ogg"></audio>', "external media"),
            ('<video><track src="http://media.example.invalid/en.vtt"></video>', "external media"),
            ('<body background="https://img.example.invalid/bg.png"></body>', "external image"),
            ('<head><base href="https://cdn.example.invalid/root/"></head>', "external base"),
        )
        for snippet, kind in cases:  # bound: six planted markup attribute cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, kind)

    def test_planted_svg_presentation_css_attrs_fault(self) -> None:
        """External url() inside each SVG CSS presentation attribute faults once as external css url()."""
        attrs = (
            "fill",
            "stroke",
            "filter",
            "mask",
            "clip-path",
            "marker",
            "marker-start",
            "marker-mid",
            "marker-end",
            "cursor",
        )
        for attr in attrs:  # bound: ten SVG CSS presentation attributes
            with self.subTest(attr=attr):
                svg = (
                    '<svg xmlns="http://www.w3.org/2000/svg">'
                    f'<rect width="10" height="10" {attr}="url(https://cdn.example.invalid/p.svg#id)"/>'
                    "</svg>"
                )
                self.assert_site_faults({"index.html": CLEAN_INDEX, "assets/p.svg": svg}, "external css url()")

    def test_planted_namespace_prefixed_svg_elements_fault(self) -> None:
        """Prefixed SVG elements and hrefs under any prefix fault like their unprefixed forms."""
        cases = (
            ('<svg:script xlink:href="https://cdn.example.invalid/a.js"/>', "external script"),
            ('<svg:image l:href="https://img.example.invalid/a.png"/>', "external image"),
            ('<svg:style>@import "https://cdn.example.invalid/a.css";</svg:style>', "external css @import"),
        )
        for snippet, kind in cases:  # bound: three planted namespace-prefix cases
            with self.subTest(snippet=snippet):
                svg = (
                    '<svg:svg xmlns:svg="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                    f'xmlns:l="http://www.w3.org/1999/xlink">{snippet}</svg:svg>'
                )
                self.assert_site_faults({"index.html": CLEAN_INDEX, "assets/n.svg": svg}, kind)

    def test_planted_css_escapes_outside_strings_fault(self) -> None:
        """Escaped quotes outside strings do not hide url(), and escaped CSS identifiers fault."""
        cases = (
            (r".a\'b { background: url(https://cdn.example.invalid/bg.png); }", "external css url()"),
            (r".x { background: u\72l(https://cdn.example.invalid/bg.png); }", "external css url()"),
            (r'@\69mport "https://cdn.example.invalid/reset.css";', "external css @import"),
            (
                r'@font-f\61 ce { font-family: "Sample"; src: u\72l("https://fonts.example.invalid/raw"); }',
                "external font",
            ),
        )
        for css_text, kind in cases:  # bound: four planted CSS escape cases
            with self.subTest(css_text=css_text):
                self.assert_site_faults({"index.html": CLEAN_INDEX, "assets/e.css": css_text}, kind)

    def test_planted_css_url_string_functions_fault(self) -> None:
        """External strings inside image-set, image, cross-fade and src calls fault at any bracket depth."""
        cases = (
            '.x { background-image: image-set("https://cdn.example.invalid/1x.png" 1x); }',
            '.x { background-image: -webkit-image-set("//cdn.example.invalid/1x.png" 1x); }',
            '.x { background-image: image("http://cdn.example.invalid/pic.png"); }',
            '.x { background-image: cross-fade("https://cdn.example.invalid/a.png", "local.png", 50%); }',
            '.x { background-image: -webkit-cross-fade("local.png", "https://cdn.example.invalid/b.png", 50%); }',
            '@font-face { font-family: "Sample"; src: src("https://fonts.example.invalid/sample.woff2"); }',
            '.x { background-image: image-set("local.png" 1x type("image/png"), "https://cdn.example.invalid/2x.png" 2x); }',
        )
        for css_text in cases:  # bound: seven planted URL-string CSS function cases
            with self.subTest(css_text=css_text):
                self.assert_site_faults({"index.html": CLEAN_INDEX, "assets/fn.css": css_text}, "external css url()")

    def test_planted_unescaped_newline_ends_css_string_fault(self) -> None:
        """An unescaped LF, CR or FF ends a broken CSS string so a later url() still faults."""
        for nl in ("\n", "\r", "\f"):  # bound: three CSS newline characters
            with self.subTest(nl=repr(nl)):
                css_text = f'.a {{ content: "broken{nl}}} .b {{ background: url(https://cdn.example.invalid/x.png); }}'
                self.assert_site_faults({"index.html": CLEAN_INDEX, "assets/nl.css": css_text}, "external css url()")

    def test_planted_meta_refresh_and_iframe_srcdoc_fault(self) -> None:
        """External meta http-equiv=refresh targets and any iframe srcdoc attribute each fault."""
        cases = (
            ('<meta http-equiv="refresh" content="0; url=https://cdn.example.invalid/go">', "external refresh"),
            ('<meta http-equiv="REFRESH" content="5, \'//cdn.example.invalid/go\'">', "external refresh"),
            ('<iframe srcdoc="<p>inline</p>"></iframe>', "iframe srcdoc is not checked"),
            ("<iframe srcdoc></iframe>", "iframe srcdoc is not checked"),
        )
        for snippet, kind in cases:  # bound: four planted refresh and srcdoc cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, kind)

    def test_symlinks_in_site_tree_fault(self) -> None:
        """A symlinked root, subdirectory or asset file in the built site fails closed."""
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            outside = base / "outside.html"
            outside.write_text(CLEAN_INDEX, encoding="utf-8")
            outside_dir = base / "outside-dir"
            outside_dir.mkdir()
            site = base / "site"
            write_tree(site, {"index.html": CLEAN_INDEX})
            site_subdir = base / "site-subdir"
            write_tree(site_subdir, {"index.html": CLEAN_INDEX})
            try:
                (site / "linked.html").symlink_to(outside)
                (site_subdir / "sub").symlink_to(outside_dir, target_is_directory=True)
                root_link = base / "root-link"
                root_link.symlink_to(site, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {exc}")
            code_file, _, err_file = run_cli([str(site)])
            code_sub, _, err_sub = run_cli([str(site_subdir)])
            code_root, _, err_root = run_cli([str(root_link)])
        self.assertEqual(code_file, 1)
        self.assertIn("symlink", err_file)
        self.assertEqual(code_sub, 1)
        self.assertIn("symlink", err_sub)
        self.assertEqual(code_root, 1)
        self.assertIn("symlink", err_root)

    def test_html_image_tag_and_table_backgrounds_fault(self) -> None:
        """HTML <image src/srcset> and background on every table tag fault with clean neighbours."""
        assert_clean_site(self, {"index.html": '<image src="assets/a.png" srcset="assets/a.png 1x, assets/b.png 2x">'})
        assert_exact_site_fault(
            self,
            {"index.html": '<image src="https://img.example.invalid/tag.png">'},
            "index.html: external image (https://img.example.invalid/tag.png)",
        )
        assert_exact_site_fault(
            self,
            {"index.html": '<image srcset="assets/a.png 1x, https://img.example.invalid/tag-2x.png 2x">'},
            "index.html: external image (https://img.example.invalid/tag-2x.png)",
        )
        table_tags = ("table", "thead", "tbody", "tfoot", "tr", "td", "th", "col", "colgroup")
        for tag in table_tags:  # bound: nine HTML table background tags
            with self.subTest(tag=tag):
                assert_clean_site(self, {"index.html": f'<{tag} background="assets/{tag}.png">'})
                url = f"https://img.example.invalid/{tag}.png"
                assert_exact_site_fault(
                    self,
                    {"index.html": f'<{tag} background="{url}">'},
                    f"index.html: external image ({url})",
                )

    def test_html_standard_srcset_candidates_and_data_uri(self) -> None:
        """Data URIs with commas and parenthesized descriptors pass; external candidates after them fault."""
        clean_cases = (
            '<img srcset="data:image/png;base64,//8= 1x" alt="x">',
            '<img srcset=" , , data:image/png;base64,//8=, assets/a.png (min-width: 1px, max-width: 9px) " alt="x">',
            '<img srcset="assets/a.png ((1x), assets/b.png 2x" alt="x">',
        )
        for snippet in clean_cases:  # bound: three clean HTML-standard srcset shapes
            with self.subTest(clean=snippet):
                assert_clean_site(self, {"index.html": snippet})
        planted_cases = (
            (
                '<img srcset="data:image/png;base64,//8=, https://img.example.invalid/after-data.png 2x" alt="x">',
                "index.html: external image (https://img.example.invalid/after-data.png)",
            ),
            (
                '<img srcset="assets/a.png (min-width: 1px, max-width: 9px), //img.example.invalid/p.png 2x" alt="x">',
                "index.html: external image (//img.example.invalid/p.png)",
            ),
            (
                '<img srcset="assets/a.png ((1x), https://img.example.invalid/two-state.png 2x" alt="x">',
                "index.html: external image (https://img.example.invalid/two-state.png)",
            ),
        )
        for snippet, expected in planted_cases:  # bound: three planted HTML-standard srcset shapes
            with self.subTest(planted=snippet):
                assert_exact_site_fault(self, {"index.html": snippet}, expected)

    def test_multiple_prefixed_href_attributes_all_count(self) -> None:
        """A clean x:href does not mask an external xlink:href on the same element."""
        header = (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:x="http://example.org/ns" xmlns:xlink="http://www.w3.org/1999/xlink">'
        )
        assert_clean_site(
            self,
            {"index.html": CLEAN_INDEX, "assets/p.svg": f'{header}<image x:href="a.png" xlink:href="b.png"/></svg>'},
        )
        assert_exact_site_fault(
            self,
            {
                "index.html": CLEAN_INDEX,
                "assets/p.svg": f'{header}<image x:href="a.png" xlink:href="https://img.example.invalid/2.png"/></svg>',
            },
            "assets/p.svg: external image (https://img.example.invalid/2.png)",
        )

    def test_svg_set_and_animate_href_and_css_values_fault(self) -> None:
        """SVG <set> and <animate> check to, from, by and ;-split values for href/:href and CSS."""
        clean_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<set attributeName="href" to="local.png"/>'
            '<animate attributeName="xlink:href" from="a.png" to="b.png" by="c.png" values="a.png; b.png"/>'
            '<animate attributeName="fill" from="#000" to="url(#g)" by="#111" values="#000; url(#g); #fff"/>'
            "</svg>"
        )
        assert_clean_site(self, {"index.html": CLEAN_INDEX, "assets/anim.svg": clean_svg})
        cases = (
            ('<set attributeName="href" to="https://img.example.invalid/set.png"/>', "external image (https://img.example.invalid/set.png)"),
            ('<animate attributeName="xlink:href" from="https://img.example.invalid/from.png"/>', "external image (https://img.example.invalid/from.png)"),
            ('<animate attributeName="x:href" by="//img.example.invalid/by.png"/>', "external image (//img.example.invalid/by.png)"),
            ('<animate attributeName="href" values="a.png; https://img.example.invalid/v.png"/>', "external image (https://img.example.invalid/v.png)"),
            ('<set attributeName="fill" to="url(https://cdn.example.invalid/p.svg#g)"/>', "external css url() (https://cdn.example.invalid/p.svg#g)"),
            ('<animate attributeName="stroke" from="url(//cdn.example.invalid/s.svg#g)"/>', "external css url() (//cdn.example.invalid/s.svg#g)"),
            ('<animate attributeName="filter" by="url(http://cdn.example.invalid/f.svg#f)"/>', "external css url() (http://cdn.example.invalid/f.svg#f)"),
            ('<animate attributeName="fill" values="#000; url(https://cdn.example.invalid/v.svg#g)"/>', "external css url() (https://cdn.example.invalid/v.svg#g)"),
        )
        for body, expected_tail in cases:  # bound: eight planted SVG animation cases
            with self.subTest(body=body):
                svg = f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>'
                assert_exact_site_fault(
                    self, {"index.html": CLEAN_INDEX, "assets/anim.svg": svg}, f"assets/anim.svg: {expected_tail}",
                )

    def test_embed_tags_with_data_or_javascript_urls_fault(self) -> None:
        """iframe/frame/embed src and object data with data: or javascript: fault as unchecked embeds."""
        clean_html = (
            '<iframe src="assets/a.html"></iframe>'
            '<frame src="data_local/b.html">'
            '<embed src="javascript_local/c.svg">'
            '<object data="assets/d.pdf"></object>'
        )
        assert_clean_site(self, {"index.html": clean_html})
        cases = (
            ('<iframe src="data:text/html,<p>x</p>"></iframe>', "data:text/html,<p>x</p>"),
            ('<iframe src="javascript:void(0)"></iframe>', "javascript:void(0)"),
            ('<frame src="  DATA:text/html,frame">', "  DATA:text/html,frame"),
            ('<embed src="JaVa\tScRiPt:void(0)">', "JaVa\\x09ScRiPt:void(0)"),
            ('<object data="data:text/html,obj"></object>', "data:text/html,obj"),
            ('<object data="JAVASCRIPT:void(0)"></object>', "JAVASCRIPT:void(0)"),
        )
        for snippet, shown in cases:  # bound: six planted embedded-document scheme cases
            with self.subTest(snippet=snippet):
                assert_exact_site_fault(
                    self, {"index.html": snippet}, f"index.html: embedded document is not checked ({shown})",
                )

    def test_svg_entity_declarations_fault_in_any_case(self) -> None:
        """An address held in an XML entity faults, while predefined entities in SVG text pass."""
        root = '<svg xmlns="http://www.w3.org/2000/svg">'
        assert_clean_site(
            self, {"index.html": CLEAN_INDEX, "assets/e.svg": f"{root}<title>&lt;!ENTITY&gt; &amp; text</title></svg>"},
        )
        for keyword in ("<!ENTITY", "<!entity"):  # bound: two keyword spellings
            with self.subTest(keyword=keyword):
                svg = f'<!DOCTYPE svg [{keyword} u "https://example.invalid/e.png">]>{root}<image href="&u;"/></svg>'
                assert_exact_site_fault(
                    self,
                    {"index.html": CLEAN_INDEX, "assets/e.svg": svg},
                    "assets/e.svg: entity declaration in SVG is not checked",
                )

    def test_data_link_targets_distinguish_icons_from_styles(self) -> None:
        """Allow inline icons but reject styles, including preloads and mixed relations."""
        icon = '<link rel="icon" href="data:image/png;base64,AA==">'
        self.assertEqual(site_check.scan_markup(icon, "index.html"), [])
        for attrs in ('rel="preload" as="Style"', 'rel="alternate StyleSheet"'):
            link = f'<link {attrs} href="data:text/css,a{{}}">'
            self.assertIn("index.html: unchecked stylesheet", site_check.scan_markup(link, "index.html"))

    def test_embedded_stylesheet_and_svg_end_tag(self) -> None:
        """Reject opaque CSS and keep reading after an end tag inside XML character data."""
        link = '<link rel="stylesheet" href="data:text/css,body{background:url(https://cdn.example.invalid/p.png)}">'
        self.assertIn("index.html: unchecked stylesheet", site_check.scan_markup(link, "index.html"))
        svg = '<svg><style><![CDATA[/* </style> */ @import "https://cdn.example.invalid/x.css";]]></style></svg>'
        self.assertIn("a.svg: external css @import (https://cdn.example.invalid/x.css)", site_check.scan_markup(svg, "a.svg"))

    def test_svg_comments_do_not_hide_loads(self) -> None:
        """Treat CDATA markers inside XML comments as ordinary text."""
        svg = '<svg><!-- <![CDATA[ --><image href="https://cdn.example.invalid/p.png"/><!-- ]]> --></svg>'
        self.assertTrue(any("cdn.example.invalid" in item for item in site_check.scan_markup(svg, "a.svg")))

    def test_svg_text_modes(self) -> None:
        """Check inline and standalone SVG in parsed text mode, then restore HTML raw text."""
        cases = (
            '<style>@import <!-- </style> --> "https://cdn.example.invalid/x.css";</style>',
            '<style>@im<!-- -->port "https://cdn.example.invalid/x.css";</style>',
            '<style><plaintext xmlns="urn:extension"></plaintext></style><image href="https://cdn.example.invalid/p.png"/>',
        )
        for path in ("index.html", "page.htm", "a.svg"):
            for body in cases:
                with self.subTest(path=path, body=body):
                    markup = f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>'
                    faults = site_check.scan_markup(markup, path)
                    self.assertTrue(any("cdn.example.invalid" in fault for fault in faults))
        script = '<script>const text = "<img src=https://cdn.example.invalid/ignored>";</script>'
        for prefix in ("", "<svg/>", "<svg><svg></svg></svg>"):
            self.assertEqual([], site_check.scan_markup(prefix + script, "index.html"))

    def test_xml_stylesheet_references(self) -> None:
        """Decode XML references once, including those hiding opaque stylesheet URLs."""
        for url, reason in (
            ("https&#58;//cdn.example.invalid/a.css", "external stylesheet"),
            ("&#47;&#47;cdn.example.invalid/a.css", "external stylesheet"),
            ("data&#58;text/css,a{}", "unchecked stylesheet"),
            ("javascript:alert(1)", "unchecked stylesheet"),
            ("https://cdn.example.invalid/a.css?a=1&amp;b=2", "external stylesheet"),
        ):
            with self.subTest(url=url):
                faults = site_check.scan_markup(f'<?xml-stylesheet href="{url}"?><svg/>', "a.svg")
                self.assertEqual(len(faults), 1)
                self.assertIn(reason, faults[0])
        self.assertEqual([], site_check.scan_markup('<?xml-stylesheet href="local.css"?><svg/>', "a.svg"))

    def test_unchecked_css_imports(self) -> None:
        """Refuse nested stylesheets that cannot be checked without interpreting a URL."""
        for css in ('@import "data:text/css,a{}";', '@import url("javascript:void(0)");'):
            with self.subTest(css=css):
                self.assertIn("a.css: unchecked stylesheet", site_check.scan_css(css, "a.css"))

    def test_cdata_refused_in_html_and_scanned_in_svg_style(self) -> None:
        """CDATA faults in .html/.htm while SVG <style> CDATA is scanned as CSS and SVG text CDATA passes."""
        assert_clean_site(
            self,
            {
                "index.html": "<p><code>&lt;![CDATA[example]]&gt;</code></p>",
                "page.htm": "<p>Clean .htm neighbour</p>",
                "assets/c.svg": (
                    '<svg xmlns="http://www.w3.org/2000/svg">'
                    "<desc><![CDATA[https://example.invalid/plain-xml-text]]></desc>"
                    '<style><![CDATA[.ok { background: url("local.png"); }]]></style>'
                    "</svg>"
                ),
            },
        )
        html_cases = (
            ({"index.html": "<div><![CDATA[text]]></div>"}, "index.html: CDATA section in HTML is not checked"),
            (
                {"index.html": "<style><![CDATA[body { color: red; }]]></style>"},
                "index.html: CDATA section in HTML is not checked",
            ),
            (
                {"index.html": CLEAN_INDEX, "page.htm": "<div><![CDATA[legacy]]></div>"},
                "page.htm: CDATA section in HTML is not checked",
            ),
        )
        for files, expected in html_cases:  # bound: three HTML/HTM CDATA refusal cases
            with self.subTest(expected=expected, files=sorted(files)):
                assert_exact_site_fault(self, files, expected)
        svg_cases = (
            (
                '<svg xmlns="http://www.w3.org/2000/svg">'
                '<style><![CDATA[@import "https://cdn.example.invalid/cdata.css";]]></style></svg>',
                "assets/c.svg: external css @import (https://cdn.example.invalid/cdata.css)",
            ),
            (
                '<svg:svg xmlns:svg="http://www.w3.org/2000/svg">'
                "<svg:style><![CDATA[.x { background: url(https://cdn.example.invalid/cdata.png); }]]>"
                "</svg:style></svg:svg>",
                "assets/c.svg: external css url() (https://cdn.example.invalid/cdata.png)",
            ),
        )
        for svg_text, expected in svg_cases:  # bound: two SVG <style> CDATA CSS cases
            with self.subTest(expected=expected):
                assert_exact_site_fault(self, {"index.html": CLEAN_INDEX, "assets/c.svg": svg_text}, expected)

    def test_style_character_references_scan_raw_and_unescaped_once(self) -> None:
        """<style> character references are scanned raw and unescaped without duplicating shared faults."""
        assert_clean_site(
            self,
            {"index.html": '<style>.a { content: "&amp;"; } .b { background: &#x75;rl("local.png"); }</style>'},
        )
        cases = (
            (
                "<style>@import &#34;https://cdn.example.invalid/ent.css&#34;;</style>",
                "index.html: external css @import (https://cdn.example.invalid/ent.css)",
            ),
            (
                '<style>.a { content: "&amp;"; } .b { background: url("https://cdn.example.invalid/once.png"); }</style>',
                "index.html: external css url() (https://cdn.example.invalid/once.png)",
            ),
            (
                '<style>.a { content: "&#34;"; } @import "https://cdn.example.invalid/raw.css";</style>',
                "index.html: external css @import (https://cdn.example.invalid/raw.css)",
            ),
        )
        for snippet, expected in cases:  # bound: three <style> character-reference cases
            with self.subTest(snippet=snippet):
                assert_exact_site_fault(self, {"index.html": snippet}, expected)

    def test_css_namespace_rule_is_clean_and_later_url_faults(self) -> None:
        """CSS @namespace with string or url() loads nothing, while a url() after its semicolon faults."""
        clean_ns = "\n".join((
            '@namespace "http://www.w3.org/1999/xhtml";',
            '@namespace url("http://www.w3.org/2000/svg");',
            '@namespace svg "http://www.w3.org/2000/svg";',
            "@namespace xlink url(http://www.w3.org/1999/xlink);",
            '.local { background: url("local.png"); }',
        ))
        assert_clean_site(self, {"index.html": CLEAN_INDEX, "assets/ns.css": clean_ns})
        planted_ns = (
            '@namespace svg url("http://www.w3.org/2000/svg"); '
            '.remote { background: url("https://cdn.example.invalid/after-ns.png"); }'
        )
        assert_exact_site_fault(
            self,
            {"index.html": CLEAN_INDEX, "assets/ns.css": planted_ns},
            "assets/ns.css: external css url() (https://cdn.example.invalid/after-ns.png)",
        )

    def test_uncovered_input_source_svg_use_and_feimage_fault(self) -> None:
        """Cover input src, source src, SVG <use> and SVG <feImage> with clean neighbours."""
        clean_files: dict[str, str | bytes] = {
            "index.html": '<input type="image" src="assets/go.png"><video><source src="assets/clip.webm"></video>',
            "assets/icons.svg": (
                '<svg xmlns="http://www.w3.org/2000/svg">'
                '<use href="#sym"/><filter id="f"><feImage href="tex.png"/></filter></svg>'
            ),
        }
        assert_clean_site(self, clean_files)
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            (
                {"index.html": '<input type="image" src="https://img.example.invalid/in.png">'},
                "index.html: external image (https://img.example.invalid/in.png)",
            ),
            (
                {"index.html": '<video><source src="https://img.example.invalid/src.png"></video>'},
                "index.html: external image (https://img.example.invalid/src.png)",
            ),
            (
                {
                    "index.html": CLEAN_INDEX,
                    "assets/u.svg": '<svg xmlns="http://www.w3.org/2000/svg">'
                    '<use href="https://img.example.invalid/s.svg#i"/></svg>',
                },
                "assets/u.svg: external image (https://img.example.invalid/s.svg#i)",
            ),
            (
                {
                    "index.html": CLEAN_INDEX,
                    "assets/fe.svg": '<svg xmlns="http://www.w3.org/2000/svg">'
                    '<feImage xlink:href="https://img.example.invalid/fe.png"/></svg>',
                },
                "assets/fe.svg: external image (https://img.example.invalid/fe.png)",
            ),
        )
        for files, expected in cases:  # bound: four previously uncovered element cases
            with self.subTest(expected=expected):
                assert_exact_site_fault(self, files, expected)

    def test_uncovered_link_font_suffix_uppercase_https_and_htm_fault(self) -> None:
        """Cover link imagesrcset/as=script/as=image/apple-touch-icon, font suffix, HTTPS: and .htm."""
        clean_files: dict[str, str | bytes] = {
            "index.html": (
                '<link rel="preload" as="script" href="assets/app.js">'
                '<link rel="preload" as="image" href="assets/hero.png" imagesrcset="assets/h1.png 1x, assets/h2.png 2x">'
                '<link rel="apple-touch-icon" href="assets/touch.png">'
                '<img src="HTTPS_LOCAL/pic.png" alt="x">'
            ),
            "legacy.htm": '<script src="assets/legacy.js"></script>',
            "assets/font.css": '.g { background: url("../fonts/sample.woff2?v=1#f"); }',
        }
        assert_clean_site(self, clean_files)
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            (
                {"index.html": '<link rel="preload" as="image" imagesrcset="a.png 1x, https://img.example.invalid/2x.png 2x">'},
                "index.html: external image (https://img.example.invalid/2x.png)",
            ),
            (
                {"index.html": CLEAN_INDEX, "assets/f.css": '.g { background: url("https://fonts.example.invalid/a.woff2"); }'},
                "assets/f.css: external font (https://fonts.example.invalid/a.woff2)",
            ),
            (
                {"index.html": '<link rel="preload" as="script" href="https://cdn.example.invalid/p.js">'},
                "index.html: external script (https://cdn.example.invalid/p.js)",
            ),
            (
                {"index.html": '<link rel="preload" as="image" href="https://img.example.invalid/p.png">'},
                "index.html: external image (https://img.example.invalid/p.png)",
            ),
            (
                {"index.html": '<link rel="apple-touch-icon" href="https://img.example.invalid/apple.png">'},
                "index.html: external image (https://img.example.invalid/apple.png)",
            ),
            (
                {"index.html": '<img src="HTTPS://img.example.invalid/up.png" alt="x">'},
                "index.html: external image (HTTPS://img.example.invalid/up.png)",
            ),
            (
                {"index.html": CLEAN_INDEX, "legacy.htm": '<script src="https://cdn.example.invalid/htm.js"></script>'},
                "legacy.htm: external script (https://cdn.example.invalid/htm.js)",
            ),
        )
        for files, expected in cases:  # bound: seven previously uncovered link/CSS/.htm cases
            with self.subTest(expected=expected):
                assert_exact_site_fault(self, files, expected)

    def test_invalid_utf8_and_named_pipe_fault(self) -> None:
        """Invalid UTF-8 in a scanned file and a FIFO entry in the site tree each fault with exact text."""
        assert_clean_site(self, {"index.html": "<h1>Ümlaut</h1>".encode("utf-8"), "assets/raw.bin": b"\xff\xfe"})
        bad_bytes = b"\xff\xfe"
        try:
            bad_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            utf8_reason = str(exc)
        else:  # pragma: no cover
            self.fail("expected invalid UTF-8 bytes to fail decoding")
        assert_exact_site_fault(
            self,
            {"index.html": CLEAN_INDEX, "bad.html": bad_bytes},
            f"bad.html: invalid UTF-8: {utf8_reason}",
        )
        if not hasattr(os, "mkfifo"):
            self.skipTest("os.mkfifo is absent on this platform")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, {"index.html": CLEAN_INDEX})
            fifo_path = root / "fifo.html"
            try:
                os.mkfifo(fifo_path)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"os.mkfifo is unavailable in temporary directory: {exc}")
            faults = site_check.check_site(root)
            code, stdout, stderr = run_cli([str(root)])
        expected_fifo = "fifo.html: unsupported non-regular filesystem entry"
        self.assertEqual(faults, [expected_fifo])
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, f"{expected_fifo}\n")


class BoundaryTests(unittest.TestCase):
    """Encoded schemes, unclosed <style>, control-character escaping, caps and CLI usage hold."""

    def test_encoded_and_whitespace_schemes_fault(self) -> None:
        """HTML entities, duplicate attributes, embedded tab/newline in scheme, and CSS hex escapes fault."""
        html_cases = (
            '<script src="&#104;ttps://cdn.example.invalid/entity.js"></script>',
            '<script src="https://cdn.example.invalid/first.js" src="local.js"></script>',
            '<img src="  ht\ttps://img.example.invalid/tab.png " alt="x">',
        )
        for snippet in html_cases:  # bound: three obfuscated HTML cases
            with self.subTest(snippet=snippet):
                faults = site_check.scan_markup(snippet, "index.html")
                self.assertEqual(len(faults), 1, faults)
        css_faults = site_check.scan_css(r".x { background: url(\68 ttps://cdn.example.invalid/hex.png); }", "a.css")
        self.assertEqual(len(css_faults), 1, css_faults)

    def test_unclosed_style_block_still_scans_css(self) -> None:
        """An unclosed <style> tag at EOF still scans its CSS body for external @import and url()."""
        faults = site_check.scan_markup('<style>@import "https://cdn.example.invalid/eof.css";', "index.html")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("external css @import", faults[0])

    def test_control_characters_in_fault_urls_are_escaped(self) -> None:
        """Control characters and ANSI escapes in an offending URL never appear raw on stderr."""
        planted = '<script src="https://cdn.example.invalid/bad\x1b[31mred"></script>'
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, {"index.html": planted})
            code, _, stderr = run_cli([str(root)])
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", stderr)
        self.assertIn("\\x1b", stderr)

    def test_cli_usage_and_file_cap_boundaries(self) -> None:
        """Zero arguments, two arguments, missing directories, and exceeding MAX_SITE_FILES exit 1."""
        for bad_args in ([], ["a", "b"], ["/nonexistent/bullshift-site-check-dir"]):  # bound: three CLI error cases
            with self.subTest(args=bad_args):
                code, _, stderr = run_cli(bad_args)
                self.assertEqual(code, 1)
                self.assertTrue(stderr)
        with mock.patch.object(site_check, "MAX_SITE_FILES", 2):
            assert_clean_site(self, {"index.html": CLEAN_INDEX, "a.html": CLEAN_INDEX})
            assert_exact_site_fault(
                self,
                {"index.html": CLEAN_INDEX, "a.html": CLEAN_INDEX, "z.html": CLEAN_INDEX},
                "z.html: file count exceeds 2",
            )

    def test_markup_caps_pass_at_limit_and_fault_one_above(self) -> None:
        """MAX_ATTRS, MAX_SRCSET_PARTS, MAX_VALUES_PARTS and MAX_STYLE_CHUNKS hold at cap and cap + 1."""
        with mock.patch.object(site_check, "MAX_ATTRS", 2):
            assert_clean_site(self, {"index.html": '<div id="a" class="b"></div>'})
            assert_exact_site_fault(
                self,
                {"index.html": '<div id="a" class="b" title="c"></div>'},
                "index.html: element <div> exceeds 2 attributes",
            )
        with mock.patch.object(site_check, "MAX_SRCSET_PARTS", 2):
            assert_clean_site(self, {"index.html": '<img srcset="a.png 1x, b.png 2x" alt="">'})
            assert_exact_site_fault(
                self,
                {"index.html": '<img srcset="a.png 1x, b.png 2x, c.png 3x" alt="">'},
                "index.html: srcset exceeds 2 candidates",
            )
        with mock.patch.object(site_check, "MAX_VALUES_PARTS", 2):
            assert_clean_site(
                self,
                {"index.html": CLEAN_INDEX, "a.svg": '<svg xmlns="http://www.w3.org/2000/svg"><animate attributeName="x" values="0; 1"/></svg>'},
            )
            assert_exact_site_fault(
                self,
                {"index.html": CLEAN_INDEX, "a.svg": '<svg xmlns="http://www.w3.org/2000/svg"><animate attributeName="x" values="0; 1; 2"/></svg>'},
                "a.svg: animation values exceeds 2 parts",
            )
        svg_two_chunks = '<svg:svg xmlns:svg="http://www.w3.org/2000/svg"><svg:style>a{}<!--1-->b{}</svg:style></svg:svg>'
        svg_three_chunks = (
            '<svg:svg xmlns:svg="http://www.w3.org/2000/svg"><svg:style>a{}<!--1-->b{}<!--2-->c{}</svg:style></svg:svg>'
        )
        with mock.patch.object(site_check, "MAX_STYLE_CHUNKS", 2):
            assert_clean_site(self, {"index.html": CLEAN_INDEX, "s.svg": svg_two_chunks})
            assert_exact_site_fault(
                self, {"index.html": CLEAN_INDEX, "s.svg": svg_three_chunks}, "s.svg: <style> exceeds 2 chunks",
            )

    def test_filesystem_caps_pass_at_limit_and_fault_one_above(self) -> None:
        """MAX_DIRS, MAX_DIR_ENTRIES and MAX_FILE_BYTES hold at cap and fault at cap + 1."""
        with mock.patch.object(site_check, "MAX_DIRS", 2):
            assert_clean_site(self, {"index.html": CLEAN_INDEX, "sub/a.html": CLEAN_INDEX})
            assert_exact_site_fault(
                self,
                {"index.html": CLEAN_INDEX, "sub1/a.html": CLEAN_INDEX, "sub2/a.html": CLEAN_INDEX},
                ".: directory count exceeds 2",
            )
        with mock.patch.object(site_check, "MAX_DIR_ENTRIES", 2):
            assert_clean_site(self, {"index.html": CLEAN_INDEX, "sub/a.html": CLEAN_INDEX, "sub/b.html": CLEAN_INDEX})
            assert_exact_site_fault(
                self,
                {
                    "index.html": CLEAN_INDEX,
                    "sub/a.html": CLEAN_INDEX,
                    "sub/b.html": CLEAN_INDEX,
                    "sub/c.html": CLEAN_INDEX,
                },
                "sub: directory entry count exceeds 2",
            )
        exact_bytes = "<!doctype html><title>BullShift</title>".ljust(64)
        self.assertEqual(len(exact_bytes.encode("utf-8")), 64)
        with mock.patch.object(site_check, "MAX_FILE_BYTES", 64):
            assert_clean_site(self, {"index.html": exact_bytes})
            assert_exact_site_fault(self, {"index.html": exact_bytes + " "}, "index.html: file exceeds 64 bytes")

    def test_reported_faults_cap_passes_at_limit_and_omits_one_above(self) -> None:
        """MAX_REPORTED_FAULTS prints all faults at cap and appends an omission count at cap + 1."""
        two_faults_html = (
            '<img src="https://img.example.invalid/1.png" alt="">'
            '<img src="https://img.example.invalid/2.png" alt="">'
        )
        three_faults_html = two_faults_html + '<img src="https://img.example.invalid/3.png" alt="">'
        with mock.patch.object(site_check, "MAX_REPORTED_FAULTS", 2):
            assert_clean_site(self, {"index.html": CLEAN_INDEX})
            with tempfile.TemporaryDirectory() as tmp_at, tempfile.TemporaryDirectory() as tmp_over:
                root_at, root_over = pathlib.Path(tmp_at), pathlib.Path(tmp_over)
                write_tree(root_at, {"index.html": two_faults_html})
                write_tree(root_over, {"index.html": three_faults_html})
                code_at, _, err_at = run_cli([str(root_at)])
                code_over, _, err_over = run_cli([str(root_over)])
        self.assertEqual(code_at, 1)
        self.assertEqual(
            err_at.splitlines(),
            [
                "index.html: external image (https://img.example.invalid/1.png)",
                "index.html: external image (https://img.example.invalid/2.png)",
            ],
        )
        self.assertEqual(code_over, 1)
        self.assertEqual(
            err_over.splitlines(),
            [
                "index.html: external image (https://img.example.invalid/1.png)",
                "index.html: external image (https://img.example.invalid/2.png)",
                "(1 further faults omitted)",
            ],
        )


if __name__ == "__main__":
    unittest.main()
