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

from helpers import REPO, RESOLVER

CASES = [
    ("omarchy-capture-screenshot", "omarchy-capture-screenshot"),
    ("uwsm-app -- nautilus --new-window", "nautilus --new-window"),
    ("setsid omarchy-lock-screen", "omarchy-lock-screen"),
    ("uwsm-app --  obsidian  -disable-gpu", "obsidian -disable-gpu"),
    ("  omarchy-launch-browser   --private  ", "omarchy-launch-browser --private"),
    ("omarchy-a\tomarchy-b", "omarchy-a omarchy-b"),
    ("omarchy-a\nomarchy-b", "omarchy-a omarchy-b"),
    ("omarchy-a\x1fomarchy-b", "omarchy-a omarchy-b"),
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
        with open(os.path.join(REPO, "Menu.qml")) as handle:
            menu = handle.read()
        self.assertIn("byCmd[MenuModel.normalizeCommand(entry.action)]", menu)


if __name__ == "__main__":
    unittest.main()
