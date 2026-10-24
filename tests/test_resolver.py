"""bin/keycap-resolve: parsing the shim's rows into the four maps."""

import os
import shutil
import subprocess
import unittest

from helpers import RESOLVER, UPSTREAM_KEYBINDINGS, HAVE_TOOLS, Sandbox, SandboxTestCase

SUPER, SHIFT, CTRL, ALT = 64, 1, 4, 8

# Rows as Omarchy 4.5's shim prints them (copied from a real run).
FIXTURE = [
    (SUPER, "Omarchy menu", "SPACE", "lua", 'hl.dsp.global("omarchy:menu.root")'),
    (SUPER | CTRL, "Capture menu", "C", "lua", 'hl.dsp.global("omarchy:menu.capture")'),
    (SUPER, "System menu", "ESCAPE", "lua", 'hl.dsp.global("omarchy:menu.system")'),
    (SUPER | CTRL | SHIFT, "Theme menu", "SPACE", "lua", 'hl.dsp.global("omarchy:menu.theme")'),
    (SUPER | CTRL, "Set reminder", "R", "lua", 'hl.dsp.global("omarchy:menu.reminder-set")'),
    (0, "Power menu", "XF86PowerOff", "lua", 'hl.dsp.global("omarchy:menu.system")'),
    (SUPER, "Keybindings", "K", "exec", "omarchy-menu-keybindings"),
    (0, "Screenshot", "PRINT", "exec", "omarchy-capture-screenshot"),
    (SUPER, "Terminal", "RETURN", "exec", "omarchy-launch-terminal"),
    (SUPER | SHIFT, "Browser", "B", "exec", "omarchy-launch-browser"),
    (SUPER | SHIFT, "File manager", "F", "exec", "omarchy-launch-nautilus"),
    (SUPER | SHIFT, "Obsidian", "O", "exec", "uwsm-app --  obsidian  -disable-gpu"),
    (SUPER | SHIFT, "YouTube", "Y", "exec", 'omarchy-launch-webapp "https://youtube.com/"'),
    (SUPER, "Toggle scratchpad", "grave", "lua", 'hl.dsp.workspace.toggle_special("scratchpad")'),
    (SUPER, "Scroll active workspace forward", "mouse_down", "lua", 'hl.dsp.focus({ workspace = "m+1" })'),
    (SUPER, "Scroll active workspace backward", "mouse_up", "lua", 'hl.dsp.focus({ workspace = "m-1" })'),
    (SUPER, "Move window", "mouse:272", "lua", "hl.dsp.window.drag()"),
    (SUPER | ALT, "Make webcam overlay smaller", "code:34", "exec", "omarchy-capture-webcam-resize smaller"),
    (SUPER | ALT, "Make webcam overlay larger", "code:35", "exec", "omarchy-capture-webcam-resize larger"),
    (SUPER | SHIFT, "Omarchy menu", "code:201", "lua", 'hl.dsp.global("omarchy:menu.root")'),
    (ALT, "Start dictation", "Alt_R", "exec", "omarchy-dictation start"),
    (SUPER, "Lock", "L", "exec", "setsid   omarchy-lock-screen"),
]


class ResolverParsing(SandboxTestCase):
    def setUp(self):
        super().setUp()
        sb = self.sandbox
        sb.set_binds(FIXTURE)
        sb.add_desktop("chromium", "Chromium", "chromium %U")
        sb.add_desktop("foot", "Foot", "foot")
        sb.add_desktop("org.gnome.Nautilus", "Files", "nautilus --new-window %U")
        sb.add_desktop("YouTube", "YouTube", "omarchy-launch-webapp https://youtube.com")
        with open(os.path.join(sb.config_home, "xdg-terminals.list"), "w") as handle:
            handle.write("# preferred\nfoot.desktop\n")
        self.out = sb.resolve("--no-cache")

    def test_has_all_four_maps(self):
        self.assertEqual(sorted(self.out), ["byApp", "byCmd", "byName", "byRoute"])

    def test_routes_from_lua_global(self):
        self.assertEqual(self.out["byRoute"]["capture"], "Super+Ctrl+C")
        self.assertEqual(self.out["byRoute"]["system"], "Super+Esc")
        self.assertEqual(self.out["byRoute"]["theme"], "Super+Ctrl+Shift+Space")
        self.assertEqual(self.out["byRoute"]["reminder-set"], "Super+Ctrl+R")
        # The plainer Super+Space beats Super+Shift+code:201 and is the only one kept.
        self.assertEqual(self.out["byRoute"]["root"], "Super+Space")

    def test_apps(self):
        apps = self.out["byApp"]
        self.assertEqual(apps["chromium"], "Super+Shift+B")
        self.assertEqual(apps["foot"], "Super+Enter")
        self.assertEqual(apps["org.gnome.Nautilus"], "Super+Shift+F")
        self.assertEqual(apps["YouTube"], "Super+Shift+Y")

    def test_commands_are_normalized(self):
        cmds = self.out["byCmd"]
        self.assertEqual(cmds["omarchy-menu-keybindings"], "Super+K")
        self.assertEqual(cmds["omarchy-capture-screenshot"], "Print")
        self.assertEqual(cmds["obsidian -disable-gpu"], "Super+Shift+O")
        self.assertEqual(cmds["omarchy-lock-screen"], "Super+L")

    def test_key_names(self):
        names = self.out["byName"]
        self.assertEqual(names["toggle scratchpad"], "Super+~")
        self.assertEqual(names["scroll active workspace forward"], "Super+Scroll↓")
        self.assertEqual(names["scroll active workspace backward"], "Super+Scroll↑")
        self.assertEqual(names["make webcam overlay smaller"], "Super+Alt+[")
        self.assertEqual(names["make webcam overlay larger"], "Super+Alt+]")
        self.assertEqual(names["start dictation"], "Alt+AltGr")
        self.assertEqual(names["capture"], "Super+Ctrl+C")
        self.assertNotIn("move window", names)  # mouse buttons stay out
        self.assertNotIn("power menu", names)  # XF86 keys stay out
        self.assertFalse(any("mouse_" in v or "grave" in v for v in names.values()))


class ResolverFields(SandboxTestCase):
    def test_empty_field_does_not_shift_the_rest(self):
        # An empty key: with tab as IFS, `kind` would slide into `key` and the
        # row would be claimed as "Super+exec".
        self.sandbox.set_binds([
            (SUPER, "Odd one", "", "exec", "omarchy-odd"),
            (SUPER, "Normal", "N", "exec", "omarchy-normal"),
        ])
        out = self.sandbox.resolve("--no-cache")
        self.assertNotIn("odd one", out["byName"])
        self.assertEqual(out["byCmd"], {"omarchy-normal": "Super+N"})

    def test_legacy_exec_route(self):
        self.sandbox.set_binds([
            (SUPER | ALT, "Apps", "SPACE", "exec", "omarchy-menu toggle apps"),
        ])
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"], {"apps": "Super+Alt+Space"})

    def test_older_heredoc_without_flags(self):
        self.sandbox.set_binds(FIXTURE[:3], heredoc_line="    lua <<'LUA'")
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"]["capture"], "Super+Ctrl+C")

    def test_no_shim_gives_empty_maps(self):
        self.sandbox.write_executable("omarchy-menu-keybindings", "#!/bin/bash\n:\n")
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out, {"byApp": {}, "byCmd": {}, "byRoute": {}, "byName": {}})

    def test_nodisplay_user_copy_hides_system_entry(self):
        sb = self.sandbox
        sb.set_binds([(SUPER, "Obsidian", "O", "exec", "uwsm-app -- obsidian")])
        system_apps = os.path.join(sb.data_dir, "applications")
        os.makedirs(system_apps)
        sb.add_desktop("obsidian", "Obsidian", "obsidian", directory=system_apps)
        self.assertEqual(sb.resolve("--no-cache")["byApp"], {"obsidian": "Super+O"})
        sb.add_desktop("obsidian", "Obsidian", "obsidian", extra="NoDisplay=true\n")
        self.assertEqual(sb.resolve("--no-cache")["byApp"], {})

    def test_relative_invocation(self):
        self.sandbox.set_binds(FIXTURE[:2])
        out = self.sandbox.resolve("--no-cache", cwd=os.path.dirname(RESOLVER), script="keycap-resolve")
        self.assertEqual(out["byRoute"]["capture"], "Super+Ctrl+C")

    def test_hung_xdg_settings_is_bounded(self):
        sb = self.sandbox
        sb.write_executable("xdg-settings", "#!/bin/sh\nexec sleep 30\n")
        sb.set_binds([(SUPER | SHIFT, "Browser", "B", "exec", "omarchy-launch-browser")])
        result = sb.run("--no-cache")
        self.assertEqual(result.returncode, 0)
        self.assertIn('"byApp"', result.stdout)


@unittest.skipUnless(
    HAVE_TOOLS and os.access(UPSTREAM_KEYBINDINGS, os.R_OK), "needs the installed Omarchy script"
)
class UpstreamShim(unittest.TestCase):
    """The shim really is extractable from the installed Omarchy script."""

    def test_extraction_regex_matches_upstream(self):
        regex = None
        with open(RESOLVER) as handle:
            for line in handle:
                if line.startswith("awk '/^[[:space:]]*lua"):
                    regex = line.split("'")[1]
        self.assertIsNotNone(regex)
        shim = subprocess.run(
            ["awk", regex, UPSTREAM_KEYBINDINGS], capture_output=True, text=True
        ).stdout
        self.assertIn("hl = setmetatable", shim)
        self.assertTrue(shim.rstrip().endswith("end"))


if __name__ == "__main__":
    unittest.main()
