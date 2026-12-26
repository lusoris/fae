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
  font-family: "Inter";
  src: url("../fonts/inter/InterVariable.woff2") format("woff2");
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
            "assets/fonts/inter/InterVariable.woff2": b"\x00\x01\x02woff2",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, files)
            self.assertEqual(site_check.check_site(root), [])
            code, stdout, stderr = run_cli([str(root)])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")


class NegativeTests(unittest.TestCase):
    """Missing index.html, symlinks, and one planted external of each kind fail with exit 1."""

    def assert_site_faults(self, files: dict[str, str | bytes], expected_substring: str) -> str:
        """Build a site from files, assert CLI exits 1, and check stderr contains expected_substring."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            write_tree(root, files)
            code, _stdout, stderr = run_cli([str(root)])
        self.assertEqual(code, 1, f"expected exit 1 for {expected_substring!r}, got stderr={stderr!r}")
        self.assertIn(expected_substring, stderr)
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
                if rel_path != "index.html":
                    files["index.html"] = CLEAN_INDEX
                self.assert_site_faults(files, label)

    def test_planted_external_stylesheet_faults(self) -> None:
        """External stylesheet links, mixed rel tokens, and xml-stylesheet instructions each fail."""
        cases = (
            ('<link rel="stylesheet" href="https://cdn.example.invalid/site.css">', "external stylesheet"),
            ('<link rel="canonical stylesheet" href="https://cdn.example.invalid/both.css">', "external stylesheet"),
            ('<link rel="preload" as="style" href="//cdn.example.invalid/p.css">', "external stylesheet"),
            ('<?xml-stylesheet type="text/css" href="http://cdn.example.invalid/pi.css"?><h1>Hi</h1>', "stylesheet"),
        )
        for snippet, label in cases:  # bound: four planted stylesheet cases
            with self.subTest(snippet=snippet):
                self.assert_site_faults({"index.html": snippet}, label)

    def test_planted_external_font_faults(self) -> None:
        """External font preload links, @font-face urls, and SVG font-face-uri elements each fail."""
        cases: tuple[tuple[dict[str, str | bytes], str], ...] = (
            (
                {"index.html": '<link rel="preload" as="font" href="https://fonts.example.invalid/inter.woff2">'},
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
            ({"index.html": '<picture><source srcset="https://img.example.invalid/pic.webp"></picture>'}, "image"),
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
                self.assert_site_faults({"index.html": snippet}, "external")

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
