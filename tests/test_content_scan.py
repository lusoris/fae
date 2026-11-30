# SPDX-FileCopyrightText: 2026 Lusoris
# SPDX-License-Identifier: EUPL-1.2
"""Tests for tools/research_import/content_scan.py on synthetic trees.

Sensitive-looking fixture values are assembled at run time from parts, so
this file itself holds no identifier, address, home path or token that a
scanner would flag. Classes: positive (each class is caught), negative
(clean prose and look-alikes pass, bad input exits 2) and boundary (empty
tree, symlink, oversize file, private extra terms, masking).
"""

from __future__ import annotations

import codecs
import io
import os
import pathlib
import signal
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest import mock

from scandir_probe import blocking_scandir, counting_scandir, hooked_scandir
from tool_loader import load_tool

scan = load_tool("tools/research_import/content_scan.py")

PLANTED = {
    "steamid64": "owner " + "7656119" + "8" * 10,
    "email": "mail " + "someone" + "@" + "example.org",
    "home_path": "path " + "/ho" + "me/" + "someuser/notes.md",
    "savegame_key": "<" + "used" + "Key>",
    "token": "key " + "gh" + "p_" + "a" * 24,
    "private_ip": "host " + "192." + "168.1.20",
    "lua_code": "local fun" + "ction onLoad(self)",
}
CLEAN = (
    "# Field notes\n"
    "Mod version 1.20.0.0 and 4.3.2.0 are version numbers, not hosts.\n"
    "Public address 8.8.8.8 and the word function in prose are fine.\n"
)


def run_main(args: list) -> tuple:
    """Run the scanner's main with ``args``; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = scan.main(args)
    return code, out.getvalue(), err.getvalue()


def scan_one(text: str) -> tuple:
    """Scan a temporary tree holding ``a.md`` with ``text``; return (exit code, stdout)."""
    with tempfile.TemporaryDirectory() as tmp:
        pathlib.Path(tmp, "a.md").write_text(text, encoding="utf-8")
        code, stdout, _ = run_main(["--tree", tmp])
    return code, stdout


def outside_swap_tree(root: pathlib.Path, inside: str, outside: str):
    """Build clean ``tree/sub/<inside>`` and planted ``outside/<outside>``; return a hook linking ``sub`` to ``outside``."""
    (root / "tree" / "sub").mkdir(parents=True)
    (root / "tree" / "sub" / inside).write_text(CLEAN, encoding="utf-8")
    (root / "outside").mkdir()
    (root / "outside" / outside).write_text(PLANTED["email"] + "\n", encoding="utf-8")

    def swap() -> None:
        (root / "tree" / "sub").rename(root / "parked")
        (root / "tree" / "sub").symlink_to(root / "outside", target_is_directory=True)

    return swap


def run_extra(root: pathlib.Path, text: str, rule: str) -> tuple:
    """Scan ``tree/a.md`` holding ``text`` with one ``--extra`` rule and ``--out``; return (code, stdout, out file)."""
    (root / "tree").mkdir()
    (root / "tree" / "a.md").write_text(text, encoding="utf-8")
    extra = root / "extra.tsv"
    extra.write_text(rule, encoding="utf-8")
    code, stdout, _ = run_main(["--tree", str(root / "tree"), "--extra", str(extra), "--out", str(root / "hits.tsv")])
    return code, stdout, (root / "hits.tsv").read_text(encoding="utf-8")


class PositiveTests(unittest.TestCase):
    """Every built-in class catches its planted value."""

    def test_each_class_is_caught(self) -> None:
        """A one-line file per class yields exactly one hit of that class."""
        compiled = scan.compile_patterns(scan.PATTERNS)
        for cls, text in PLANTED.items():
            with self.subTest(cls=cls):
                hits, _ = scan.scan_text("f.md", text, compiled)
                self.assertEqual([h[0] for h in hits], [cls])

    def test_tree_with_finding_exits_one(self) -> None:
        """A tree holding one planted value fails with exit 1 and writes the hit."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(CLEAN + PLANTED["email"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertIn("email\t1", stdout)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1].startswith("email\ta.md\t4\t"))

    def test_utf16_file_with_bom_is_decoded(self) -> None:
        """A UTF-16 file marked by its byte-order mark is decoded and scanned, not read as broken UTF-8."""
        with tempfile.TemporaryDirectory() as tmp:
            raw = codecs.BOM_UTF16_LE + (CLEAN + PLANTED["email"] + "\n").encode("utf-16-le")
            pathlib.Path(tmp, "a.txt").write_bytes(raw)
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("email\t1", stdout)

    def test_more_token_prefixes_are_caught(self) -> None:
        """GitHub OAuth, user, server and refresh tokens and GitLab tokens are tokens."""
        values = ["gh" + p + "_" + "b" * 24 for p in "ousr"] + ["gl" + "pat-" + "c" * 20]
        code, stdout = scan_one("\n".join(values) + "\n")
        self.assertEqual(code, 1)
        self.assertIn("token\t5", stdout)

    def test_windows_home_path_in_any_case(self) -> None:
        """A Windows home folder written in lower case is still a home path."""
        code, stdout = scan_one("c:" + "\\users\\" + "alice\\notes\n")
        self.assertEqual(code, 1)
        self.assertIn("home_path\t1", stdout)

    def test_secret_in_names_is_caught_and_masked(self) -> None:
        """A SteamID64 in a file or folder name is a finding, and no printed path shows it in full."""
        value = "7656119" + "8" * 10
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree" / value).mkdir(parents=True)
            (root / "tree" / f"{value}.md").write_text(CLEAN, encoding="utf-8")
            (root / "tree" / value / "b.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("steamid64\t2\n", stdout)
        self.assertIn("email\t1\n", stdout)
        self.assertNotIn(value, stdout + out)

    def test_aws_temporary_key_is_caught(self) -> None:
        """An AWS STS access key ID (ASIA prefix) is a token like a long-term AKIA key."""
        code, stdout = scan_one("key " + "AS" + "IA" + "B" * 16 + "\n")
        self.assertEqual(code, 1)
        self.assertIn("token\t1", stdout)

    def test_root_home_path_is_caught(self) -> None:
        """A path under the root user's home folder is a home path."""
        code, stdout = scan_one("see /ro" + "ot/.config/app.ini\n")
        self.assertEqual(code, 1)
        self.assertIn("home_path\t1", stdout)

    def test_values_glued_to_underscore_are_caught(self) -> None:
        """A SteamID64 or private address right after an underscore is still caught."""
        compiled = scan.compile_patterns(scan.PATTERNS)
        text = "user_" + "7656119" + "8" * 10 + " ip_" + "10." + "0.0.5\n"
        hits, _ = scan.scan_text("f.md", text, compiled)
        self.assertEqual(sorted(h[0] for h in hits), ["private_ip", "steamid64"])

    def test_plain_lua_file_is_caught(self) -> None:
        """A ``.lua`` file name, a plain ``local`` statement and an anonymous function are lua_code."""
        text = "local a = 1\nprint(a)\nlocal f = fun" + "ction(x) return x end\n"
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "mod.lua").write_text(text, encoding="utf-8")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("lua_code\t4\n", stdout)

    def test_escaped_and_unicode_home_paths_are_caught(self) -> None:
        """JSON-escaped and non-ASCII home folders and the Proton user in any case are home paths."""
        text = '{"p": "\\/ho' + 'me\\/john\\/x"}\n' + "/ho" + "me/émile/x\n" + "Steam" + "User\n"
        code, stdout = scan_one(text)
        self.assertEqual(code, 1)
        self.assertIn("home_path\t3", stdout)

    @unittest.skipIf(os.name == "nt", "Windows file names cannot hold ESC")
    def test_terminal_control_in_name_is_escaped(self) -> None:
        """An ESC sequence in a file name prints as a visible escape, never raw."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a\x1b[2Jb.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", stdout + out)
        self.assertIn("a\\u001b[2Jb.md:1", stdout)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs os.mkfifo")
    def test_special_entry_is_unscanned(self) -> None:
        """A FIFO in the tree is reported unscanned and fails the scan, never skipped in silence."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text(CLEAN, encoding="utf-8")
            os.mkfifo(pathlib.Path(tmp, "pipe"))
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\tpipe (not a regular file)", stdout)


    def test_pgp_private_key_block_is_caught(self) -> None:
        """A PGP private key armour line (``PRIVATE KEY BLOCK``) is a token like a PEM key header."""
        code, stdout = scan_one("-----BEGIN PGP " + "PRIV" + "ATE KEY BLOCK-----\n")
        self.assertEqual(code, 1)
        self.assertIn("token\t1\n", stdout)

    def test_non_ascii_email_is_caught_whole(self) -> None:
        """An address with a non-ASCII local part or domain, composed or decomposed, is one whole email match."""
        compiled = scan.compile_patterns(scan.PATTERNS)
        text = "jürgen" + "@" + "exämple.de\n" + "jóse" + "@" + "example.org\n"
        hits, counts = scan.scan_text("f.md", text, compiled)
        self.assertEqual(counts.get("email"), 2)
        self.assertEqual([h[3] for h in hits if h[0] == "email"], ["jür…(len 17)", "jó…(len 17)"])

    def test_vendor_api_tokens_are_caught(self) -> None:
        """A Google API key, a JSON web token and a Stripe secret key are tokens."""
        text = ("g " + "AI" + "za" + "B" * 35 + "\n"
                "j " + "ey" + "JhbGciOiJ" + "." + "ey" + "JzdWIiOiI" + "." + "c2lnbmF0dXJl\n"
                "s " + "sk" + "_live_" + "C" * 24 + "\n")
        code, stdout = scan_one(text)
        self.assertEqual(code, 1)
        self.assertIn("token\t3\n", stdout)

    def test_lua_attribute_local_is_caught(self) -> None:
        """A Lua 5.4 ``local`` with a ``<const>`` or ``<close>`` attribute is lua_code."""
        code, stdout = scan_one("local limit <const> = 5\nlocal f <close>, n = io.open(p), 1\n")
        self.assertEqual(code, 1)
        self.assertIn("lua_code\t2\n", stdout)

    def test_file_url_and_var_home_stay_home_paths(self) -> None:
        """A ``file://`` address and ``/var/home/<user>`` stay home paths; only web addresses are skipped."""
        code, stdout = scan_one("file:///ho" + "me/jdoe/x\n" + "/var/ho" + "me/jdoe/y\n")
        self.assertEqual(code, 1)
        self.assertIn("home_path\t2\n", stdout)

    def test_home_path_across_folder_names_is_caught_and_masked(self) -> None:
        """A home path split over folder names (``home/<user>/``) is one finding, and no printed path shows the user."""
        user = "jd" + "oe"
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree" / "home" / user).mkdir(parents=True)
            (root / "tree" / "home" / user / "n.md").write_text(CLEAN, encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("home_path\t1\n", stdout)
        self.assertIn("home_path\thom…(len 9):0\t/ho…(len 10)\n", stdout)
        self.assertNotIn(user, stdout + out)

    def test_overlapping_matches_in_name_are_masked_whole(self) -> None:
        """A name holding overlapping matches of two rules is masked from the original name, no part left in clear."""
        name = "7656119" + "8" * 10 + "@" + "exa" + "mple.org.md"
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / name).write_text(CLEAN, encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertNotIn("mple", stdout + out)
        self.assertIn("email\t765…(len 32):0\t765…(len 32)\n", stdout)


class NegativeTests(unittest.TestCase):
    """Clean text passes; bad input is a usage error."""

    def test_clean_tree_exits_zero(self) -> None:
        """Version numbers, public addresses and prose produce no hit."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text(CLEAN, encoding="utf-8")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 0)
        self.assertIn("files scanned: 1, unscanned: 0", stdout)

    def test_missing_tree_exits_two(self) -> None:
        """A tree path that is not a directory exits 2 with a message."""
        with tempfile.TemporaryDirectory() as tmp:
            code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "absent"))])
        self.assertEqual(code, 2)
        self.assertIn("not a directory", stderr)

    def test_bad_extra_line_exits_two(self) -> None:
        """An extra-terms line without a tab is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("no tab here\n", encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("want class<TAB>regex", stderr)

    def test_bad_extra_regex_exits_two(self) -> None:
        """An extra term that is not a valid regex is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("name\t(unclosed\n", encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("bad regex", stderr)

    def test_invalid_utf8_is_unscanned(self) -> None:
        """Bytes that are not UTF-8 are reported unscanned and fail, never decoded with replacement."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_bytes(b"plain \xff\xfe text\n")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\ta.md (not UTF-8", stdout)

    def test_out_inside_tree_exits_two(self) -> None:
        """An ``--out`` path inside the scanned tree is refused and the file there stays unchanged."""
        with tempfile.TemporaryDirectory() as tmp:
            source = pathlib.Path(tmp, "a.md")
            source.write_text(CLEAN, encoding="utf-8")
            code, _, stderr = run_main(["--tree", tmp, "--out", str(source)])
            after = source.read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("inside the scanned tree", stderr)
        self.assertEqual(after, CLEAN)

    def test_symlinked_root_exits_two(self) -> None:
        """A ``--tree`` that is a symlink is refused, never followed."""
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real")
            real.mkdir()
            (real / "a.md").write_text(CLEAN, encoding="utf-8")
            pathlib.Path(tmp, "tree").symlink_to(real, target_is_directory=True)
            code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree"))])
        self.assertEqual(code, 2)
        self.assertIn("content_scan:", stderr)

    def test_file_swapped_for_symlink_after_listing_exits_two(self) -> None:
        """A listed file replaced by a symlink before it is read is a read error, not read through."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "outside.md").write_text(PLANTED["email"], encoding="utf-8")
            listed = root / "tree" / "a.md"
            listed.write_text(CLEAN, encoding="utf-8")
            before = scan.list_files(root / "tree")
            listed.unlink()
            listed.symlink_to(root / "outside.md")
            with mock.patch.object(scan, "list_files", return_value=before):
                code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 2)
        self.assertNotIn("email\t1", stdout)

    def test_file_swapped_for_other_file_after_listing_exits_two(self) -> None:
        """A listed file replaced by another regular file before it is read is refused, not read."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp, "tree")
            tree.mkdir()
            (tree / "a.md").write_text(CLEAN, encoding="utf-8")

            def swap() -> None:
                (tree / "a.new").write_text(PLANTED["email"] + "\n", encoding="utf-8")
                os.replace(tree / "a.new", tree / "a.md")

            with mock.patch.object(os, "scandir", hooked_scandir(swap)):
                code, stdout, _ = run_main(["--tree", str(tree)])
        self.assertEqual(code, 2)
        self.assertNotIn("email\t1", stdout)

    def test_folder_swapped_for_symlink_mid_walk_exits_two(self) -> None:
        """A queued folder replaced by a symlink to an outside folder is refused, never walked."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            swap = outside_swap_tree(root, "b.md", "secret.md")
            with mock.patch.object(os, "scandir", hooked_scandir(swap)):
                code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 2)
        self.assertNotIn("secret", stdout)

    def test_parent_folder_swapped_after_listing_exits_two(self) -> None:
        """A listed file whose folder becomes a symlink to an outside copy is refused, not read through."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            swap = outside_swap_tree(root, "a.md", "a.md")
            with mock.patch.object(os, "scandir", hooked_scandir(swap, at=2)):
                code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 2)
        self.assertNotIn("email\t1", stdout)

    def test_file_added_during_scan_exits_two(self) -> None:
        """A file added after its folder was listed fails the run; a changed tree is never reported clean."""
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp, "tree")
            tree.mkdir()
            (tree / "a.md").write_text(CLEAN, encoding="utf-8")

            def add() -> None:
                (tree / "new.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")

            with mock.patch.object(os, "scandir", hooked_scandir(add)):
                code, _, stderr = run_main(["--tree", str(tree)])
        self.assertEqual(code, 2)
        self.assertIn("changed during the run", stderr)

    def test_reparse_point_root_exits_two(self) -> None:
        """A root that is a Windows reparse point (junction) is refused like a symlink."""
        real_lstat = pathlib.Path.lstat

        def junction(path):
            info = real_lstat(path)
            fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
            return SimpleNamespace(**dict(fields, st_file_attributes=0x400))

        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.md").write_text(CLEAN, encoding="utf-8")
            with mock.patch.object(pathlib.Path, "lstat", junction):
                code, _, stderr = run_main(["--tree", tmp])
        self.assertEqual(code, 2)
        self.assertIn("not a directory", stderr)

    def test_out_symlink_inside_tree_is_refused(self) -> None:
        """An ``--out`` that is a symlink inside the tree is refused; its outside target stays unchanged."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "target.txt").write_text("keep\n", encoding="utf-8")
            (root / "tree" / "hits.tsv").symlink_to(root / "target.txt")
            code, _, stderr = run_main(["--tree", str(root / "tree"), "--out", str(root / "tree" / "hits.tsv")])
            after = (root / "target.txt").read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("inside the scanned tree", stderr)
        self.assertEqual(after, "keep\n")

    def test_out_hard_link_to_tree_file_is_refused(self) -> None:
        """An ``--out`` hard-linked to a tree file is refused and the tree file stays unchanged."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(CLEAN, encoding="utf-8")
            os.link(root / "tree" / "a.md", root / "hits.tsv")
            code, _, stderr = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            after = (root / "tree" / "a.md").read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("same file", stderr)
        self.assertEqual(after, CLEAN)

    def test_failed_out_write_keeps_previous_report(self) -> None:
        """A write that fails before the final rename leaves the previous ``--out`` whole and no temp file."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")
            (root / "hits.tsv").write_text("old\n", encoding="utf-8")
            with mock.patch.object(os, "replace", side_effect=OSError("disk full")):
                code, _, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            after = (root / "hits.tsv").read_text(encoding="utf-8")
            left = sorted(p.name for p in root.iterdir())
        self.assertEqual(code, 2)
        self.assertEqual(after, "old\n")
        self.assertEqual(left, ["hits.tsv", "tree"])

    def test_extra_without_deadline_exits_two(self) -> None:
        """Where no per-file deadline can run, an ``--extra`` rule set is refused instead of run unbounded."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("person\tZebedee\n", encoding="utf-8")
            (pathlib.Path(tmp) / "tree").mkdir()
            with mock.patch.object(scan.tree_walk, "can_alarm", return_value=False, create=True):
                code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree")), "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("--extra needs a per-file deadline", stderr)

    @unittest.skipUnless(hasattr(signal, "setitimer"), "the run deadline needs POSIX setitimer")
    def test_run_deadline_stops_a_blocked_listing(self) -> None:
        """A listing that blocks stops at the run deadline with exit 2 instead of hanging."""
        with tempfile.TemporaryDirectory() as tmp:
            started = time.monotonic()
            with (mock.patch.object(scan, "RUN_SECONDS", 0.3, create=True),
                  mock.patch.object(os, "scandir", blocking_scandir())):
                code, _, stderr = run_main(["--tree", tmp])
        self.assertEqual(code, 2)
        self.assertIn("deadline", stderr)
        self.assertLess(time.monotonic() - started, 2)

    def test_oversized_extra_file_exits_two(self) -> None:
        """An ``--extra`` file over its byte bound is refused before it is read in full."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("person\tZebedee\n" * 4, encoding="utf-8")
            (pathlib.Path(tmp) / "tree").mkdir()
            with mock.patch.object(scan, "MAX_EXTRA_BYTES", 20, create=True):
                code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree")), "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("over 20 bytes", stderr)

    def test_hyphenated_word_is_no_token(self) -> None:
        """A hyphenated word holding ``sk-`` mid-word is prose, not an API key."""
        code, stdout = scan_one("a risk-adjusted-return-modelling note\n")
        self.assertEqual(code, 0, stdout)

    def test_long_run_without_at_sign_scans_fast(self) -> None:
        """A long run of address characters without ``@`` scans in linear time, well inside the deadline."""
        with mock.patch.object(scan, "SCAN_SECONDS", 1.0, create=True):
            code, stdout = scan_one("a" * 200_000 + "\n")
        self.assertEqual(code, 0, stdout)

    def test_ip_octet_over_255_is_not_private(self) -> None:
        """An address-shaped string with an octet over 255 is no private address; a valid one still is."""
        code, stdout = scan_one("build 10" + ".999.1.1\nhost 10" + ".1.2.3\n")
        self.assertEqual(code, 1)
        self.assertIn("private_ip\t1\n", stdout)
        self.assertIn("private_ip\ta.md:2\t", stdout)

    @unittest.skipUnless(hasattr(signal, "setitimer"), "the per-file deadline needs POSIX setitimer")
    def test_catastrophic_extra_rule_hits_deadline(self) -> None:
        """A backtracking extra rule stops at the per-file deadline with exit 2 instead of hanging."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("slow\t(a+)+$\n", encoding="utf-8")
            (pathlib.Path(tmp) / "tree").mkdir()
            pathlib.Path(tmp, "tree", "a.md").write_text("a" * 34 + "b\n", encoding="utf-8")
            started = time.monotonic()
            with mock.patch.object(scan, "SCAN_SECONDS", 0.2, create=True):
                code, _, stderr = run_main(["--tree", str(pathlib.Path(tmp, "tree")), "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("a.md", stderr)
        self.assertIn("deadline", stderr)
        self.assertLess(time.monotonic() - started, 5)


    def test_shell_local_is_not_lua(self) -> None:
        """Shell ``local`` assignments in a ``.sh`` file are not lua_code."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "run.sh").write_text('f() {\n  local count=1\n  local name="$1" dir\n}\n', encoding="utf-8")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 0)
        self.assertIn("lua_code\t0\n", stdout)

    def test_brace_functions_are_not_lua(self) -> None:
        """A JavaScript or shell function whose parameter list is followed by ``{`` is not lua_code."""
        code, stdout = scan_one("function bar() {\n  return 1;\n}\nconst f = function (a, b) { return a; };\n")
        self.assertEqual(code, 0)
        self.assertIn("lua_code\t0\n", stdout)

    def test_url_with_home_segment_is_not_home_path(self) -> None:
        """A web address whose path holds a ``/home/`` segment, plain or JSON-escaped, is not a home path."""
        text = ("see https://example.com/home/page and http://host:8080/a/home/x"
                " and https:\\/\\/example.com\\/home\\/y\n")
        code, stdout = scan_one(text)
        self.assertEqual(code, 0)
        self.assertIn("home_path\t0\n", stdout)

    def test_error_message_is_masked(self) -> None:
        """An exit-2 message naming a path prints the matches in that path masked, never in full."""
        name = "bob" + "@" + "exa" + "mple.org"
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, stderr = run_main(["--tree", str(pathlib.Path(tmp, name))])
        self.assertEqual(code, 2)
        self.assertIn("content_scan:", stderr)
        self.assertIn("bob…(len 15)", stderr)
        self.assertNotIn("mple", stdout + stderr)

    @unittest.skipUnless(hasattr(os, "link"), "needs hard links")
    def test_out_naming_extra_file_is_refused(self) -> None:
        """An ``--out`` naming the ``--extra`` rule file, by path, by ``..`` or by hard link, exits 2; the rules stay."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(CLEAN, encoding="utf-8")
            extra = root / "extra.tsv"
            extra.write_text("person\tZebedee\n", encoding="utf-8")
            os.link(extra, root / "link.tsv")
            for number, out in enumerate((extra, root / "link.tsv", root / "sub" / ".." / "extra.tsv")):
                with self.subTest(case=number):
                    code, _, stderr = run_main(["--tree", str(root / "tree"), "--extra", str(extra), "--out", str(out)])
                    self.assertEqual(code, 2)
                    self.assertIn("--extra", stderr)
                    self.assertEqual(extra.read_text(encoding="utf-8"), "person\tZebedee\n")


class BoundaryTests(unittest.TestCase):
    """Edges: empty tree, unscannable files, private terms, masking."""

    def test_empty_tree_exits_zero(self) -> None:
        """An empty directory scans zero files and passes."""
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 0)
        self.assertIn("files scanned: 0, unscanned: 0", stdout)

    def test_symlink_is_unscanned_and_fails(self) -> None:
        """A symlink is reported as unscanned, never followed, and fails the scan."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "outside.md").write_text(PLANTED["email"], encoding="utf-8")
            (root / "tree" / "link.md").symlink_to(root / "outside.md")
            code, stdout, _ = run_main(["--tree", str(root / "tree")])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\tlink.md (symlink)", stdout)
        self.assertIn("email\t0", stdout)

    def test_oversize_file_is_unscanned(self) -> None:
        """A file one byte over the size bound is reported, not read."""
        with tempfile.TemporaryDirectory() as tmp:
            big = pathlib.Path(tmp, "big.json")
            with big.open("wb") as handle:
                handle.truncate(scan.MAX_FILE_BYTES + 1)
            files, unscanned = scan.list_files(pathlib.Path(tmp))
        self.assertEqual(files, [])
        self.assertEqual(len(unscanned), 1)

    def test_extra_terms_add_and_extend_classes(self) -> None:
        """Private terms add a new class and extend a built-in one."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("# comment\n\nperson\t(?i)zebedee\nemail\tmailbox-\\d+\n", encoding="utf-8")
            merged = scan.merge_extra(scan.PATTERNS, scan.load_extra(extra))
        compiled = scan.compile_patterns(merged)
        hits, _ = scan.scan_text("f.md", "Zebedee wrote to mailbox-7 and " + PLANTED["email"] + "\n", compiled)
        self.assertEqual(sorted(h[0] for h in hits), ["email", "email", "person"])
        self.assertEqual(merged[:len(scan.PATTERNS)], list(scan.PATTERNS.items()))
        self.assertEqual(merged[len(scan.PATTERNS):], [("person", "(?i)zebedee"), ("email", "mailbox-\\d+")])

    def test_extra_rules_compile_independently(self) -> None:
        """Two extra rules of one class keep their own groups, so the second backreference still matches."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("pair\t(ab)\\1\npair\t(cd)\\1\n", encoding="utf-8")
            compiled = scan.compile_patterns(scan.merge_extra(scan.PATTERNS, scan.load_extra(extra)))
        hits, _ = scan.scan_text("f.md", "abab and cdcd\n", compiled)
        self.assertEqual([h[0] for h in hits], ["pair", "pair"])

    def test_list_files_stops_at_bound_before_reading_every_folder(self) -> None:
        """Past the file bound the listing stops after the first folder; it never sorts the whole tree first."""
        reads, real = [], os.scandir

        def counting(path="."):
            reads.append(path)
            return real(path)

        with tempfile.TemporaryDirectory() as tmp:
            for i in range(3):
                pathlib.Path(tmp, f"d{i}").mkdir()
                for j in range(3):
                    pathlib.Path(tmp, f"d{i}", f"f{j}.md").write_text("x\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_FILES", 2), mock.patch.object(os, "scandir", counting):
                with self.assertRaises(ValueError):
                    scan.list_files(pathlib.Path(tmp))
        self.assertEqual(len(reads), 1)

    def test_walk_counts_entries_inside_one_wide_folder(self) -> None:
        """Past the file bound the listing stops inside a single wide folder; it never lists that folder in full."""
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            for j in range(50):
                pathlib.Path(tmp, f"f{j:02}.md").write_text("x\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_FILES", 3), mock.patch.object(os, "scandir", counting_scandir(seen)):
                with self.assertRaises(ValueError):
                    scan.list_files(pathlib.Path(tmp))
        self.assertLessEqual(len(seen), 4)

    @unittest.skipIf(os.name == "nt", "Windows file names cannot hold a tab")
    def test_name_with_tab_is_one_out_row(self) -> None:
        """A file named with a tab gives one ``--out`` row of four fields, the name escaped."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a\tb.md").write_text(PLANTED["email"] + "\n", encoding="utf-8")
            code, _, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1].split("\t")[:2], ["email", "a\\tb.md"])
        self.assertEqual(len(rows[1].split("\t")), 4)

    def test_extra_lua_code_rule_is_masked(self) -> None:
        """A private term added to the lua_code class prints masked like every other class."""
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, out = run_extra(pathlib.Path(tmp), "Zebedee wrote this\n", "lua_code\tZebedee\n")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["class\tfile\tline\tshown", "lua_code\ta.md\t1\t…(len 7)"])
        self.assertIn("lua_code\ta.md:1\t…(len 7)\n", stdout)
        for part in ("Zeb", "bedee", "dee"):
            self.assertNotIn(part, stdout + out)

    def test_short_extra_match_is_fully_masked(self) -> None:
        """A private term of three characters prints as its length only, never in full."""
        with tempfile.TemporaryDirectory() as tmp:
            code, stdout, out = run_extra(pathlib.Path(tmp), "by Bob\n", "person\tBob\n")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[1], "person\ta.md\t1\t…(len 3)")
        self.assertNotIn("Bob", stdout + out)

    def test_undecodable_files_count_against_total_budget(self) -> None:
        """Files that fail to decode still use the total byte budget, so the next file is past it."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.md", "b.md"):
                pathlib.Path(tmp, name).write_bytes(b"\xff" * 8)
            with mock.patch.object(scan, "MAX_TOTAL_BYTES", 10, create=True):
                code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("unscanned\ta.md (not UTF-8 text", stdout)
        self.assertIn("unscanned\tb.md (over total budget", stdout)

    def test_hit_cap_holds_across_rules(self) -> None:
        """Many rules matching one file keep at most the cap in total, checked while hits are added."""

        class Capped(list):
            def append(self, item) -> None:
                if len(self) >= 2:
                    raise AssertionError("kept list grew past the cap")
                super().append(item)

        compiled = scan.compile_patterns(scan.PATTERNS)
        text = "\n".join([PLANTED["email"], PLANTED["steamid64"], PLANTED["token"]] * 3) + "\n"
        kept, counts = scan.scan_text("f.md", text, compiled, Capped(), 2)
        self.assertEqual(len(kept), 2)
        self.assertEqual(sum(counts.values()), 9)

    def test_total_byte_budget_marks_rest_unscanned(self) -> None:
        """Files past the total byte budget are reported unscanned and fail the scan."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.md", "b.md"):
                pathlib.Path(tmp, name).write_text("plain\n", encoding="utf-8")
            with mock.patch.object(scan, "MAX_TOTAL_BYTES", 10, create=True):
                code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("files scanned: 1, unscanned: 1", stdout)
        self.assertIn("unscanned\tb.md (over total budget", stdout)

    def test_hit_cap_keeps_first_and_counts_rest(self) -> None:
        """Past the hit cap, hits are counted per class but not kept or written."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text((PLANTED["email"] + "\n") * 5, encoding="utf-8")
            with mock.patch.object(scan, "MAX_HITS", 2, create=True):
                code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(rows), 3)
        self.assertIn("email\t5", stdout)
        self.assertIn("hits over cap: 3", stdout)

    def test_emitted_output_is_masked(self) -> None:
        """Stdout and the ``--out`` file carry the masked form of a match, never the full value."""
        value = PLANTED["steamid64"].split()[1]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text(PLANTED["steamid64"] + "\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            out = (root / "hits.tsv").read_text(encoding="utf-8")
        masked = f"{value[:3]}…(len 17)"
        self.assertEqual(code, 1)
        self.assertNotIn(value[3:], stdout + out)
        self.assertEqual(out.splitlines(), ["class\tfile\tline\tshown", f"steamid64\ta.md\t1\t{masked}"])
        self.assertIn(f"steamid64\ta.md:1\t{masked}\n", stdout)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0,
                         "needs a non-root POSIX user: root reads mode-000 folders, Windows has no chmod 0")
    def test_unreadable_folder_exits_two(self) -> None:
        """A folder the scanner cannot read is a read error (exit 2), never a clean pass."""
        with tempfile.TemporaryDirectory() as tmp:
            locked = pathlib.Path(tmp, "locked")
            locked.mkdir()
            (locked / "a.md").write_text(PLANTED["email"], encoding="utf-8")
            locked.chmod(0)
            try:
                code, _, stderr = run_main(["--tree", tmp])
            finally:
                locked.chmod(0o700)
        self.assertEqual(code, 2)
        self.assertIn("content_scan:", stderr)

    def test_term_spanning_lines_is_caught(self) -> None:
        """A private term split across a line break is caught at the line where it starts."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = pathlib.Path(tmp, "extra.tsv")
            extra.write_text("person\tAlfa\\s+Bravo\n", encoding="utf-8")
            compiled = scan.compile_patterns(scan.merge_extra(scan.PATTERNS, scan.load_extra(extra)))
        hits, _ = scan.scan_text("f.md", "intro\nAlfa\nBravo wrote\n\n  local fun" + "ction f(x)\n", compiled)
        self.assertEqual([(h[0], h[2]) for h in hits], [("person", 2), ("lua_code", 5)])

    def test_sensitive_match_is_masked(self) -> None:
        """A sensitive match prints its first 3 characters and length only."""
        value = PLANTED["steamid64"].split()[1]
        self.assertEqual(scan.shown(value), f"{value[:3]}…(len 17)")
        self.assertNotIn(value[3:], scan.shown(value))
        self.assertEqual(scan.shown("Bob"), "…(len 3)")
        self.assertEqual(scan.shown("Zebedee"), "…(len 7)")


    def test_spaced_local_in_shell_file_is_lua(self) -> None:
        """A spaced ``local x = 1`` in a ``.sh`` file is still lua_code: shell never puts spaces around ``=``."""
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.sh").write_text("local x = 1\n", encoding="utf-8")
            code, stdout, _ = run_main(["--tree", tmp])
        self.assertEqual(code, 1)
        self.assertIn("lua_code\t1\n", stdout)

    def test_extra_rule_using_reserved_group_is_refused(self) -> None:
        """An ``--extra`` rule naming the scanner's reserved group exits 2 instead of being skipped in silence."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            (root / "tree" / "a.md").write_text("Zebedee\n", encoding="utf-8")
            extra = root / "extra.tsv"
            extra.write_text("person\t(?P<fae_url_path>Zebedee)\n", encoding="utf-8")
            code, _, stderr = run_main(["--tree", str(root / "tree"), "--extra", str(extra)])
        self.assertEqual(code, 2)
        self.assertIn("reserved", stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs a file system that keeps non-UTF-8 name bytes")
    def test_undecodable_name_is_escaped(self) -> None:
        """A file name that is not UTF-8 gives one ``--out`` row with the stray byte escaped, never a codec error."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tree").mkdir()
            raw = os.path.join(os.fsencode(root / "tree"), b"a\xffb.md")
            with open(raw, "w", encoding="utf-8") as handle:
                handle.write(PLANTED["email"] + "\n")
            code, stdout, _ = run_main(["--tree", str(root / "tree"), "--out", str(root / "hits.tsv")])
            rows = (root / "hits.tsv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(rows[1].split("\t")[:2], ["email", "a\\udcffb.md"])
        self.assertNotIn("\udcff", stdout)


if __name__ == "__main__":
    unittest.main()
