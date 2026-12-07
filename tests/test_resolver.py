"""bin/keycap-resolve: parsing the shim's rows into the four maps."""

import json
import os
import shutil
import subprocess
import time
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

    def test_equal_rank_keeps_the_binding_defined_first(self):
        # Lexical order of the combos must not decide: W sorts after Space.
        self.sandbox.set_binds([
            (SUPER | CTRL, "Background switcher", "W", "lua", 'hl.dsp.global("omarchy:menu.background")'),
            (SUPER | CTRL, "Background switcher", "SPACE", "lua", 'hl.dsp.global("omarchy:menu.background")'),
            (SUPER, "Close window", "W", "lua", "hl.dsp.window.close()"),
            (SUPER, "Close window", "Q", "lua", "hl.dsp.window.close()"),
        ])
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"]["background"], "Super+Ctrl+W")
        self.assertEqual(out["byName"]["close window"], "Super+W")

    def test_equal_rank_prefers_the_users_own_binding(self):
        sb = self.sandbox
        row = 'print(table.concat({ "0", "Start dictation (push-to-talk)", "%s", "exec", "omarchy-dictation start" }, "\\t"))\n'
        # A file whose name only starts like the user's dir does not count.
        lookalike = sb.write_file(os.path.join(sb.home, ".config", "hypr-other", "x.lua"), row % "F10")
        user = sb.write_file(os.path.join(sb.hypr, "bindings.lua"), row % "F9")
        default = sb.write_file(os.path.join(sb.omarchy, "default", "hypr", "dictation.lua"), row % "ISO_Level3_Shift")
        # Defaults load first, so definition order alone would pick AltGr.
        sb.set_binds([], extra_lua="dofile(%s)\ndofile(%s)\ndofile(%s)" % (
            lua_string(default), lua_string(lookalike), lua_string(user)))
        out = sb.resolve("--no-cache")
        self.assertEqual(out["byCmd"]["omarchy-dictation start"], "F9")
        self.assertEqual(out["byName"]["start dictation (push-to-talk)"], "F9")

    def test_a_lower_rank_still_beats_the_users_binding(self):
        sb = self.sandbox
        user = sb.write_file(os.path.join(sb.hypr, "bindings.lua"),
            'print(table.concat({ "65", "Lock", "L", "exec", "omarchy-lock-screen" }, "\\t"))\n')
        sb.set_binds([(SUPER, "Lock", "L", "exec", "omarchy-lock-screen")],
                      extra_lua="dofile(%s)" % lua_string(user))
        self.assertEqual(sb.resolve("--no-cache")["byCmd"]["omarchy-lock-screen"], "Super+L")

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
        started = time.monotonic()
        result = sb.run("--no-cache")
        self.assertLess(time.monotonic() - started, 10)  # BROWSER_TIMEOUT is 3 s
        self.assertEqual(result.returncode, 0)
        self.assertIn('"byApp"', result.stdout)

    def test_hung_hyprctl_is_bounded(self):
        sb = self.sandbox
        sb.write_executable("hyprctl", "#!/bin/sh\nexec sleep 30\n")
        sb.set_binds([(SUPER | ALT, "Smaller", "code:34", "exec", "omarchy-smaller")])
        started = time.monotonic()
        out = sb.resolve("--no-cache")
        self.assertLess(time.monotonic() - started, 10)  # LAYOUT_TIMEOUT is 2 s
        self.assertIn("omarchy-smaller", out["byCmd"])


@unittest.skipUnless(
    HAVE_TOOLS and os.access(UPSTREAM_KEYBINDINGS, os.R_OK), "needs the installed Omarchy script"
)
class UpstreamShim(unittest.TestCase):
    """The shim really is extractable from the installed Omarchy script."""

    def test_extraction_regex_matches_upstream(self):
        regex = None
        with open(RESOLVER) as handle:
            for line in handle:
                # The one awk program in the resolver that looks for the heredoc.
                if line.startswith("awk '/") and "LUA" in line:
                    regex = line.split("'")[1]
        self.assertIsNotNone(regex)
        shim = subprocess.run(
            ["awk", regex, UPSTREAM_KEYBINDINGS], capture_output=True, text=True
        ).stdout
        self.assertIn("hl = setmetatable", shim)
        self.assertTrue(shim.rstrip().endswith("end"))


class Omarchy46(SandboxTestCase):
    """Shapes of binding that Omarchy 4.6 writes."""

    def test_timeout_prefixed_heredoc(self):
        # 4.6 runs the shim as `timeout 10 lua -E - <<'LUA'`.
        self.sandbox.set_binds(FIXTURE[:3], heredoc_line="    timeout 10 lua -E - <<'LUA'")
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"]["capture"], "Super+Ctrl+C")

    def test_iso_level3_shift_reads_as_altgr(self):
        self.sandbox.set_binds([
            (0, "Start dictation (push-to-talk)", "ISO_Level3_Shift", "exec", "omarchy-dictation start"),
            (ALT, "Start dictation (push-to-talk)", "Alt_R", "exec", "omarchy-dictation start"),
        ])
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byCmd"]["omarchy-dictation start"], "AltGr")
        self.assertEqual(out["byName"]["start dictation (push-to-talk)"], "AltGr")

    def test_panel_global_is_a_summon_command(self):
        self.sandbox.set_binds([
            (SUPER | CTRL, "Clipboard manager", "V", "lua", 'hl.dsp.global("omarchy:panel.omarchy.clipboard")'),
        ])
        out = self.sandbox.resolve("--no-cache")
        # Exactly the action of trigger.clipboard-history in omarchy-menu.jsonc.
        self.assertEqual(out["byCmd"], {"omarchy-shell shell summon omarchy.clipboard": "Super+Ctrl+V"})
        self.assertEqual(out["byRoute"], {})

    def test_exec_fallbacks_with_quoted_targets(self):
        # What 4.6 writes when the shell registers no global shortcut.
        self.sandbox.set_binds([
            (SUPER | CTRL, "Capture menu", "C", "exec", "omarchy-menu toggle 'capture'"),
            (SUPER | CTRL, "Clipboard manager", "V", "exec", "omarchy-shell shell toggle 'omarchy.clipboard'"),
        ])
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"], {"capture": "Super+Ctrl+C"})
        self.assertEqual(out["byCmd"]["omarchy-shell shell summon omarchy.clipboard"], "Super+Ctrl+V")

    def test_files_launchers_hit_folio(self):
        sb = self.sandbox
        sb.set_binds([
            (SUPER | SHIFT, "File manager", "F", "exec", "omarchy-launch-files"),
            (SUPER | CTRL | SHIFT, "File manager (cwd)", "F", "exec", "omarchy-launch-files-cwd"),
        ])
        # The chooser sorts first and runs the same binary, but is hidden.
        sb.add_desktop("folio-chooser", "Files", "folio chooser", extra="NoDisplay=true\n")
        sb.add_desktop("folio", "Files", "folio %U")
        sb.add_desktop("org.gnome.Nautilus", "Files", "nautilus --new-window %U")
        self.assertEqual(sb.resolve("--no-cache")["byApp"], {"folio": "Super+Shift+F"})

    def test_files_launchers_fall_back_to_nautilus(self):
        sb = self.sandbox
        sb.set_binds([(SUPER | SHIFT, "File manager", "F", "exec", "omarchy-launch-files")])
        sb.add_desktop("org.gnome.Nautilus", "Nautilus", "nautilus --new-window %U")
        self.assertEqual(sb.resolve("--no-cache")["byApp"], {"org.gnome.Nautilus": "Super+Shift+F"})


class UntrustedRows(SandboxTestCase):
    """Text from the replayed config is data, never code."""

    def test_newline_in_a_field_cannot_run_a_command(self):
        sb = self.sandbox
        marker = os.path.join(sb.root, "PWNED")
        # Without the guard, the text after the newline would become a row of
        # its own whose modmask bash evaluates, subscript and $(...) included.
        payload = "Harmless\\nAPP_DIRS[$(touch %s)]" % marker
        sb.set_shim(
            'print(table.concat({ "64", "%s", "K", "exec", "omarchy-x" }, "\\t"))\n'
            'print(table.concat({ "64", "Normal", "N", "exec", "omarchy-normal" }, "\\t"))'
            % payload
        )
        result = sb.run("--no-cache")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(marker))
        out = json.loads(result.stdout)
        self.assertEqual(out["byCmd"], {"omarchy-x": "Super+K", "omarchy-normal": "Super+N"})

    def test_rows_without_a_numeric_modmask_are_skipped(self):
        sb = self.sandbox
        # A config that prints on its own, and a name that is unset under
        # `set -u`: neither may abort the run or wipe the other rows.
        sb.set_shim(
            'print("a[1]\\tNot a bind\\tK\\texec\\tomarchy-bogus")\n'
            'print("just some text")\n'
            'print(table.concat({ "64", "Normal", "N", "exec", "omarchy-normal" }, "\\t"))'
        )
        result = sb.run("--no-cache")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["byCmd"], {"omarchy-normal": "Super+N"})

    def test_lua_does_not_load_modules_from_the_callers_directory(self):
        sb = self.sandbox
        marker = os.path.join(sb.root, "LOADED")
        sb.write_file(os.path.join(sb.root, "planted.lua"), 'io.open(%s, "w"):close()\n' % lua_string(marker))
        sb.set_binds([(SUPER, "Normal", "N", "exec", "omarchy-normal")], extra_lua='pcall(require, "planted")')
        out = sb.resolve("--no-cache", cwd=sb.root)
        self.assertFalse(os.path.exists(marker))
        self.assertEqual(out["byCmd"], {"omarchy-normal": "Super+N"})

    def test_huge_shim_output_is_capped(self):
        sb = self.sandbox
        # 3 MiB on one line, past SHIM_MAX_BYTES (2 MiB).
        sb.set_shim(
            'print(table.concat({ "64", string.rep("x", 3 * 1024 * 1024), "K", "exec", "omarchy-x" }, "\\t"))\n'
            'print(table.concat({ "64", "Normal", "N", "exec", "omarchy-normal" }, "\\t"))'
        )
        result = sb.run("--no-cache")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertLess(len(result.stdout), 524288)
        self.assertEqual(sorted(out), ["byApp", "byCmd", "byName", "byRoute"])

    def test_backslash_in_a_url_still_matches(self):
        sb = self.sandbox
        # awk -v would read the backslash as an escape and never match.
        sb.set_binds([(SUPER, "Odd", "O", "exec", 'omarchy-launch-webapp "https://example.org/a\\tb"')])
        sb.add_desktop("Odd", "Odd", "omarchy-launch-webapp https://example.org/a\\tb")
        self.assertEqual(sb.resolve("--no-cache")["byApp"], {"Odd": "Super+O"})


@unittest.skipUnless(shutil.which("xkbcli"), "needs xkbcli to compile a keymap")
class LayoutAwareKeycodes(SandboxTestCase):
    """code: keys are named by what the active layout prints on them."""

    BINDS = [
        (SUPER | SHIFT, "Passwords", "code:61", "exec", "omarchy-passwords"),
        (SUPER | ALT, "Make webcam overlay smaller", "code:34", "exec", "omarchy-smaller"),
        (SUPER, "Sharp", "code:20", "exec", "omarchy-sharp"),
    ]

    def test_us_without_a_layout(self):
        self.sandbox.set_binds(self.BINDS)
        names = self.sandbox.resolve("--no-cache")["byName"]
        self.assertEqual(names["passwords"], "Super+Shift+/")
        self.assertEqual(names["make webcam overlay smaller"], "Super+Alt+[")
        self.assertEqual(names["sharp"], "Super+-")

    def test_german_layout(self):
        self.sandbox.set_layout("de")
        self.sandbox.set_binds(self.BINDS)
        names = self.sandbox.resolve("--no-cache")["byName"]
        self.assertEqual(names["passwords"], "Super+Shift+-")
        self.assertEqual(names["make webcam overlay smaller"], "Super+Alt+Ü")
        self.assertEqual(names["sharp"], "Super+ß")

    def test_unusable_layout_name_falls_back_to_us(self):
        self.sandbox.set_layout("de;touch x")
        self.sandbox.set_binds(self.BINDS)
        names = self.sandbox.resolve("--no-cache")["byName"]
        self.assertEqual(names["passwords"], "Super+Shift+/")


@unittest.skipUnless(
    HAVE_TOOLS and os.access(UPSTREAM_KEYBINDINGS, os.R_OK), "needs the installed Omarchy script"
)
class UpstreamEndToEnd(SandboxTestCase):
    """The real installed shim, replaying a small config in the sandbox HOME."""

    def setUp(self):
        super().setUp()
        sb = self.sandbox
        os.remove(os.path.join(sb.bin, "omarchy-menu-keybindings")) if os.path.exists(
            os.path.join(sb.bin, "omarchy-menu-keybindings")) else None
        sb.write_file(os.path.join(sb.hypr, "hyprland.lua"), "\n".join([
            'hl.bind("SUPER + CTRL + C", hl.dsp.global("omarchy:menu.capture"), { description = "Capture menu" })',
            'hl.bind("SUPER + CTRL + V", hl.dsp.global("omarchy:panel.omarchy.clipboard"), { description = "Clipboard manager" })',
            'hl.bind("SUPER + K", hl.dsp.exec_cmd("omarchy-menu-keybindings"), { description = "Keybindings" })',
            'hl.bind("SUPER + J", hl.dsp.exec_cmd("omarchy-j"), { description = "Two\\nAPP_DIRS[$(touch ' + sb.root + '/PWNED)]" })',
            "",
        ]))

    def test_real_shim_prefers_the_users_binding_on_a_tie(self):
        sb = self.sandbox
        default = sb.write_file(os.path.join(sb.omarchy, "default", "hypr", "dictation.lua"),
            'hl.bind("ISO_Level3_Shift", hl.dsp.exec_cmd("omarchy-dictation start"), '
            '{ description = "Start dictation (push-to-talk)" })\n')
        sb.write_file(os.path.join(sb.hypr, "hyprland.lua"), "\n".join([
            "dofile(%s)" % lua_string(default),
            'hl.bind("F9", hl.dsp.exec_cmd("omarchy-dictation start"), { description = "Start dictation (push-to-talk)" })',
            "",
        ]))
        out = sb.resolve("--no-cache")
        self.assertEqual(out["byCmd"]["omarchy-dictation start"], "F9")

    def test_real_shim(self):
        out = self.sandbox.resolve("--no-cache")
        self.assertEqual(out["byRoute"], {"capture": "Super+Ctrl+C"})
        self.assertEqual(out["byCmd"]["omarchy-shell shell summon omarchy.clipboard"], "Super+Ctrl+V")
        self.assertEqual(out["byCmd"]["omarchy-menu-keybindings"], "Super+K")
        self.assertEqual(out["byCmd"]["omarchy-j"], "Super+J")
        self.assertFalse(os.path.exists(os.path.join(self.sandbox.root, "PWNED")))


def lua_string(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


if __name__ == "__main__":
    unittest.main()
