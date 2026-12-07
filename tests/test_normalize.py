"""The resolver and the menu normalize commands identically.

byCmd only hits when the key the resolver wrote and the key Menu.qml looks up
are the same string, so normalize_command (bash) and
MenuModel.normalizeCommand (JS) are run over one table and must agree.
"""

import json
import os
import shutil
import subprocess
import unittest

from helpers import HAVE_TOOLS, REPO, RESOLVER, SandboxTestCase

UPSTREAM_MENU = "/usr/share/omarchy/default/omarchy/omarchy-menu.jsonc"

CASES = [
    ("omarchy-capture-screenshot", "omarchy-capture-screenshot"),
    ("uwsm-app -- nautilus --new-window", "nautilus --new-window"),
    ("setsid omarchy-lock-screen", "omarchy-lock-screen"),
    ("uwsm-app --  obsidian  -disable-gpu", "obsidian -disable-gpu"),
    ("  omarchy-launch-browser   --private  ", "omarchy-launch-browser --private"),
    ("omarchy-a\tomarchy-b", "omarchy-a omarchy-b"),
    ("omarchy-a\nomarchy-b", "omarchy-a omarchy-b"),
    ("omarchy-a\x1fomarchy-b", "omarchy-a omarchy-b"),
    # The key the resolver claims for an omarchy:panel.<id> binding.
    ("omarchy-shell shell summon omarchy.clipboard", "omarchy-shell shell summon omarchy.clipboard"),
    ("", ""),
]


def bash_normalize(values):
    script = (
        'source <(sed -n "/^normalize_command() {/,/^}/p" "$1")\n'
        "shift\n"
        'for value in "$@"; do normalize_command "$value"; printf "%s\\0" "$CMD_OUT"; done\n'
    )
    out = subprocess.run(
        ["bash", "-c", script, "bash", RESOLVER, *values],
        capture_output=True,
        check=True,
    ).stdout.decode()
    return out.split("\0")[:-1]


def js_normalize(values):
    script = (
        "const m = require(process.argv[1]);"
        "const values = JSON.parse(process.argv[2]);"
        "process.stdout.write(JSON.stringify(values.map(m.normalizeCommand)));"
    )
    out = subprocess.run(
        ["node", "-e", script, os.path.join(REPO, "MenuModel.js"), json.dumps(values)],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return json.loads(out)


class Normalization(unittest.TestCase):
    def test_bash(self):
        inputs = [case[0] for case in CASES]
        self.assertEqual(bash_normalize(inputs), [case[1] for case in CASES])

    @unittest.skipUnless(shutil.which("node"), "needs node to run MenuModel.js")
    def test_js_matches_bash(self):
        inputs = [case[0] for case in CASES]
        self.assertEqual(js_normalize(inputs), [case[1] for case in CASES])
        self.assertEqual(js_normalize(inputs), bash_normalize(inputs))

    def test_menu_uses_the_shared_normalization(self):
        # The lookup lives in Menu.qml or MenuModel.js; either way byCmd must
        # be read through normalizeCommand.
        source = ""
        for name in ("Menu.qml", "MenuModel.js"):
            with open(os.path.join(REPO, name)) as handle:
                source += handle.read()
        self.assertRegex(source, r"byCmd[^\n]{0,40}normalizeCommand\(")


@unittest.skipUnless(
    shutil.which("node") and os.access(UPSTREAM_MENU, os.R_OK),
    "needs node and the installed Omarchy menu",
)
class ResolverToMenuContract(SandboxTestCase):
    """What the resolver emits lands on the right rows of the shipped menu."""

    def test_rows_get_their_bindings(self):
        sb = self.sandbox
        sb.set_binds([
            (68, "Clipboard manager", "V", "lua", 'hl.dsp.global("omarchy:panel.omarchy.clipboard")'),
            (68, "Capture menu", "C", "lua", 'hl.dsp.global("omarchy:menu.capture")'),
        ])
        shortcuts = sb.resolve("--no-cache")
        script = (
            "const fs = require('fs');"
            "const m = require(process.argv[1]);"
            "const items = m.parseMenuJsonc(fs.readFileSync(process.argv[2], 'utf8'));"
            "const merged = m.mergeMenuSources(items, [], 'Go');"
            "const index = m.shortcutIndex(merged.items, merged.itemOrder, JSON.parse(process.argv[3]));"
            "process.stdout.write(JSON.stringify(index));"
        )
        out = subprocess.run(
            ["node", "-e", script, os.path.join(REPO, "MenuModel.js"), UPSTREAM_MENU, json.dumps(shortcuts)],
            capture_output=True, check=True, text=True,
        ).stdout
        index = json.loads(out)
        self.assertEqual(index.get("trigger.clipboard-history"), "Super+Ctrl+V")
        # route "capture" resolves through the alias on trigger.capture
        self.assertEqual(index.get("trigger.capture"), "Super+Ctrl+C")


if __name__ == "__main__":
    unittest.main()
