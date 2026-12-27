# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Unit tests for tools/site_check/check.py across positive, negative and boundary site trees."""

from __future__ import annotations

import contextlib
import io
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
    <title>FAE</title>
    <link rel="canonical" href="https://lusoris.github.io/fae/">
    <link rel="sitemap" type="application/xml" href="https://lusoris.github.io/fae/sitemap.xml">
    <link rel="stylesheet" href="assets/stylesheets/theme.css">
    <script src="assets/javascripts/bundle.js"></script>
  </head>
  <body>
    <a href="https://github.com/lusoris/fae">Repository</a>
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
                    "index.html": '<a href="https://github.com/lusoris/fae" '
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
        for bad_args in ([], ["a", "b"], ["/nonexistent/fae-site-check-dir"]):  # bound: three CLI error cases
            with self.subTest(args=bad_args):
                code, _, stderr = run_cli(bad_args)
                self.assertEqual(code, 1)
                self.assertTrue(stderr)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, {"index.html": CLEAN_INDEX, "a.html": CLEAN_INDEX})
            with mock.patch.object(site_check, "MAX_SITE_FILES", 1):
                code, _, stderr = run_cli([str(root)])
        self.assertEqual(code, 1)
        self.assertIn("exceeds", stderr)


if __name__ == "__main__":
    unittest.main()
