"""bin/keycap-cache.py and the resolver's cache key."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import CACHE_HELPER, SandboxTestCase

SUPER, CTRL = 64, 4
VALID = {"byApp": {}, "byCmd": {}, "byRoute": {"capture": "Super+Ctrl+C"}, "byName": {}}


def helper(*args):
    return subprocess.run(
        [sys.executable, CACHE_HELPER, *args],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
    )


class CacheHelper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="keycap-cache-test.")
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])

    def write_source(self, body):
        path = os.path.join(self.tmp, "source.json")
        with open(path, "w") as handle:
            handle.write(body)
        return path

    def test_mkdir_creates_missing_parents_private(self):
        target = os.path.join(self.tmp, "cache", "omarchy", "keycap")
        self.assertEqual(helper("mkdir", target).returncode, 0)
        for path in (target, os.path.dirname(target)):
            self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o700)

    def test_mkdir_keeps_existing_parent_mode(self):
        parent = os.path.join(self.tmp, "omarchy")
        os.mkdir(parent, 0o755)
        os.chmod(parent, 0o755)
        self.assertEqual(helper("mkdir", os.path.join(parent, "keycap")).returncode, 0)
        self.assertEqual(stat.S_IMODE(os.lstat(parent).st_mode), 0o755)

    def test_mkdir_refuses_symlink(self):
        real = os.path.join(self.tmp, "real")
        os.mkdir(real, 0o700)
        link = os.path.join(self.tmp, "link")
        os.symlink(real, link)
        self.assertNotEqual(helper("mkdir", link).returncode, 0)

    def test_mkdir_refuses_shared_dir(self):
        shared = os.path.join(self.tmp, "shared")
        os.mkdir(shared)
        os.chmod(shared, 0o755)
        self.assertNotEqual(helper("mkdir", shared).returncode, 0)

    def test_round_trip(self):
        target = os.path.join(self.tmp, "entry.json")
        self.assertEqual(helper("write", target, self.write_source(json.dumps(VALID))).returncode, 0)
        self.assertEqual(stat.S_IMODE(os.lstat(target).st_mode), 0o600)
        result = helper("read", target)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), VALID)

    def test_read_refuses_symlink(self):
        real = os.path.join(self.tmp, "real.json")
        with open(real, "w") as handle:
            json.dump(VALID, handle)
        link = os.path.join(self.tmp, "link.json")
        os.symlink(real, link)
        result = helper("read", link)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_read_refuses_wrong_shape(self):
        target = os.path.join(self.tmp, "entry.json")
        for body in ('{"byApp": {}}', "[]", "not json", ""):
            with open(target, "w") as handle:
                handle.write(body)
            result = helper("read", target)
            self.assertNotEqual(result.returncode, 0, body)
            self.assertEqual(result.stdout, "")

    def test_write_replaces_symlink_instead_of_following(self):
        victim = os.path.join(self.tmp, "victim")
        with open(victim, "w") as handle:
            handle.write("untouched")
        target = os.path.join(self.tmp, "entry.json")
        os.symlink(victim, target)
        self.assertEqual(helper("write", target, self.write_source(json.dumps(VALID))).returncode, 0)
        self.assertFalse(os.path.islink(target))
        with open(victim) as handle:
            self.assertEqual(handle.read(), "untouched")


class ResolverCacheKey(SandboxTestCase):
    def setUp(self):
        super().setUp()
        sb = self.sandbox
        self.binds = [
            (SUPER | CTRL, "Capture menu", "C", "lua", 'hl.dsp.global("omarchy:menu.capture")'),
            (SUPER, "Browser", "B", "exec", "omarchy-launch-browser"),
            (SUPER, "Terminal", "RETURN", "exec", "omarchy-launch-terminal"),
        ]
        sb.set_binds(self.binds)
        self.chromium = sb.add_desktop("chromium", "Chromium", "chromium %U")
        sb.add_desktop("foot", "Foot", "foot")

    def test_fresh_account_gets_a_cache(self):
        sb = self.sandbox
        self.assertFalse(os.path.exists(sb.cache_home))
        first = sb.resolve()
        self.assertEqual(len(sb.cache_entries()), 1)
        self.assertEqual(stat.S_IMODE(os.lstat(os.path.join(sb.cache_home, "omarchy", "keycap")).st_mode), 0o700)
        self.assertEqual(sb.resolve(), first)
        self.assertEqual(len(sb.cache_entries()), 1)

    def assert_key_moves(self, change):
        sb = self.sandbox
        sb.resolve()
        before = sb.cache_entries()
        change()
        after_out = sb.resolve()
        after = sb.cache_entries()
        self.assertEqual(len(after), 1)
        self.assertNotEqual(before, after)
        return after_out

    def test_rebind_moves_the_key(self):
        def rebind():
            self.binds[0] = (SUPER | CTRL, "Capture menu", "X", "lua", 'hl.dsp.global("omarchy:menu.capture")')
            self.sandbox.set_binds(self.binds)
        out = self.assert_key_moves(rebind)
        self.assertEqual(out["byRoute"]["capture"], "Super+Ctrl+X")

    def test_desktop_file_edit_moves_the_key(self):
        sb = self.sandbox
        sb.set_binds(self.binds + [(SUPER, "YouTube", "Y", "exec", 'omarchy-launch-webapp "https://youtube.com/"')])
        youtube = sb.add_desktop("YouTube", "YouTube", "omarchy-launch-webapp https://youtube.com")
        self.assertEqual(sb.resolve()["byApp"]["YouTube"], "Super+Y")

        def edit():
            # Same directory, same names: only the file's own content, mtime
            # and size move.
            with open(youtube, "w") as handle:
                handle.write("[Desktop Entry]\nName=YouTube\nExec=omarchy-launch-webapp https://example.org\n")
            future = time.time() + 5
            os.utime(youtube, (future, future))
        out = self.assert_key_moves(edit)
        self.assertNotIn("YouTube", out["byApp"])

    def test_flatpak_dir_is_scanned_and_keyed(self):
        sb = self.sandbox
        flatpak = os.path.join(sb.data_home, "flatpak", "exports", "share", "applications")

        def install():
            os.makedirs(flatpak)
            sb.add_desktop("org.example.Viewer", "Viewer", "flatpak run org.example.Viewer", directory=flatpak)
            sb.set_binds(self.binds + [(SUPER, "Viewer", "V", "exec", "omarchy-launch-viewer")])
        out = self.assert_key_moves(install)
        self.assertEqual(out["byApp"]["org.example.Viewer"], "Super+V")

    def test_default_browser_moves_the_key(self):
        sb = self.sandbox
        sb.add_desktop("firefox", "Firefox", "firefox %u")
        mimeapps = os.path.join(sb.config_home, "mimeapps.list")
        with open(mimeapps, "w") as handle:
            handle.write("[Default Applications]\nx-scheme-handler/http=chromium.desktop\n")
        self.assertEqual(sb.resolve()["byApp"]["chromium"], "Super+B")

        def switch():
            with open(mimeapps, "w") as handle:
                handle.write("[Default Applications]\nx-scheme-handler/http=firefox.desktop\n")
            sb.browser = "firefox.desktop"
            sb.write_xdg_settings()
        out = self.assert_key_moves(switch)
        self.assertEqual(out["byApp"].get("firefox"), "Super+B")
        self.assertNotIn("chromium", out["byApp"])

    def test_terminal_list_moves_the_key(self):
        sb = self.sandbox
        sb.add_desktop("Alacritty", "Alacritty", "alacritty")
        terminals = os.path.join(sb.config_home, "xdg-terminals.list")
        with open(terminals, "w") as handle:
            handle.write("foot.desktop\n")
        self.assertEqual(sb.resolve()["byApp"]["foot"], "Super+Enter")

        def switch():
            with open(terminals, "w") as handle:
                handle.write("Alacritty.desktop\n")
        out = self.assert_key_moves(switch)
        self.assertEqual(out["byApp"].get("Alacritty"), "Super+Enter")


if __name__ == "__main__":
    unittest.main()
