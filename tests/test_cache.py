"""bin/keycap-cache.py and the resolver's cache key."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import CACHE_HELPER, RESOLVER, SandboxTestCase

SUPER, CTRL = 64, 4
VALID = {"byApp": {}, "byCmd": {}, "byRoute": {"capture": "Super+Ctrl+C"}, "byName": {}}


def helper(*args, timeout=30):
    return subprocess.run(
        [sys.executable, CACHE_HELPER, *args],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        timeout=timeout,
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

    def test_read_refuses_wrong_value_shapes(self):
        target = os.path.join(self.tmp, "entry.json")
        bad = [
            dict(VALID, byApp="x"),
            dict(VALID, byCmd=[]),
            dict(VALID, byName={"k": 1}),
            dict(VALID, byRoute={"k": {"nested": "x"}}),
        ]
        for body in bad:
            with open(target, "w") as handle:
                json.dump(body, handle)
            result = helper("read", target)
            self.assertNotEqual(result.returncode, 0, body)
            self.assertEqual(result.stdout, "")

    def test_read_refuses_a_fifo_without_blocking(self):
        target = os.path.join(self.tmp, "entry.json")
        os.mkfifo(target, 0o600)
        result = helper("read", target, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_read_refuses_oversized_and_empty(self):
        target = os.path.join(self.tmp, "entry.json")
        padded = json.dumps(dict(VALID, byName={"pad": "x" * (1024 * 1024)}))
        for body in (padded, ""):
            with open(target, "w") as handle:
                handle.write(body)
            result = helper("read", target)
            self.assertNotEqual(result.returncode, 0, len(body))
            self.assertEqual(result.stdout, "")

    def test_read_and_write_refuse_a_shared_directory(self):
        shared = os.path.join(self.tmp, "shared")
        os.mkdir(shared)
        target = os.path.join(shared, "entry.json")
        with open(target, "w") as handle:
            json.dump(VALID, handle)
        os.chmod(shared, 0o755)
        self.assertNotEqual(helper("read", target).returncode, 0)
        self.assertNotEqual(helper("write", os.path.join(shared, "new.json"),
                                   self.write_source(json.dumps(VALID))).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(shared, "new.json")))

    def test_read_and_write_refuse_a_symlinked_directory(self):
        real = os.path.join(self.tmp, "real")
        os.mkdir(real, 0o700)
        with open(os.path.join(real, "entry.json"), "w") as handle:
            json.dump(VALID, handle)
        link = os.path.join(self.tmp, "link")
        os.symlink(real, link)
        self.assertNotEqual(helper("read", os.path.join(link, "entry.json")).returncode, 0)
        self.assertNotEqual(helper("write", os.path.join(link, "new.json"),
                                   self.write_source(json.dumps(VALID))).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(real, "new.json")))

    def test_write_refuses_wrong_shape(self):
        target = os.path.join(self.tmp, "entry.json")
        self.assertNotEqual(helper("write", target, self.write_source('{"byApp": {}}')).returncode, 0)
        self.assertFalse(os.path.exists(target))
        self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith(".keycap.")], [])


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

    def shim_runs(self):
        try:
            with open(self.runs) as handle:
                return len(handle.read())
        except FileNotFoundError:
            return 0

    def count_shim_runs(self):
        """Have the fake shim tick a counter file every time it runs."""
        self.runs = os.path.join(self.sandbox.root, "shim-runs")
        self.sandbox.set_binds(
            self.binds,
            extra_lua='local f = io.open("%s", "a"); f:write("x"); f:close()' % self.runs,
        )

    def test_a_hit_does_not_replay_the_config(self):
        sb = self.sandbox
        self.count_shim_runs()
        first = sb.resolve()
        self.assertEqual(self.shim_runs(), 1)
        self.assertEqual(sb.resolve(), first)
        self.assertEqual(sb.resolve(), first)
        self.assertEqual(self.shim_runs(), 1)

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


    def test_hypr_config_edit_moves_the_key(self):
        sb = self.sandbox
        self.count_shim_runs()
        bindings = sb.write_file(os.path.join(sb.hypr, "bindings.lua"), "-- mine\n")

        def edit():
            with open(bindings, "a") as handle:
                handle.write("-- a rebind\n")
        self.assert_key_moves(edit)
        self.assertEqual(self.shim_runs(), 2)

    def test_nested_omarchy_default_edit_moves_the_key(self):
        sb = self.sandbox
        nested = sb.write_file(
            os.path.join(sb.omarchy, "default", "hypr", "bindings", "regional", "de.lua"), "-- x\n")

        def edit():
            with open(nested, "a") as handle:
                handle.write("-- y\n")
        self.assert_key_moves(edit)

    def test_toggle_and_defaults_files_move_the_key(self):
        sb = self.sandbox
        toggle = sb.write_file(os.path.join(sb.state_home, "omarchy", "toggles", "hypr", "flags.lua"), "return {}\n")
        dictation = sb.write_file(os.path.join(sb.config_home, "omarchy", "defaults", "dictation"), "F9\n")
        self.assert_key_moves(lambda: sb.write_file(toggle, "return { x = true }\n"))
        self.assert_key_moves(lambda: sb.write_file(dictation, "AltGr\n"))

    def test_omarchy_path_moves_the_key(self):
        sb = self.sandbox
        sb.resolve()
        before = sb.cache_entries()
        other = os.path.join(sb.root, "omarchy-other")
        os.makedirs(other)
        sb.resolve(env={"OMARCHY_PATH": other})
        self.assertNotEqual(before, sb.cache_entries())

    def test_layout_moves_the_key(self):
        self.assert_key_moves(lambda: self.sandbox.set_layout("de"))

    def test_resolver_change_moves_the_key(self):
        sb = self.sandbox
        copy = os.path.join(sb.root, "keycap-bin")
        os.makedirs(copy)
        for path in (RESOLVER, CACHE_HELPER):
            shutil.copy(path, copy)
        resolver = os.path.join(copy, "keycap-resolve")
        sb.resolve(script=resolver)
        before = sb.cache_entries()
        with open(resolver, "a") as handle:
            handle.write("# a new version\n")
        sb.resolve(script=resolver)
        after = sb.cache_entries()
        self.assertEqual(len(after), 1)
        self.assertNotEqual(before, after)

    def test_stale_temporaries_are_pruned(self):
        sb = self.sandbox
        sb.resolve()
        directory = sb.cache_dir()
        stale = os.path.join(directory, ".keycap.1.dead")
        fresh = os.path.join(directory, ".keycap.2.live")
        for path in (stale, fresh):
            with open(path, "w") as handle:
                handle.write("{")
        old = time.time() - 600
        os.utime(stale, (old, old))
        self.sandbox.set_layout("de")  # a miss, so the prune runs
        sb.resolve()
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))


if __name__ == "__main__":
    unittest.main()
