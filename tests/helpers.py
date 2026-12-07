"""Shared sandbox for the resolver tests.

Every test runs bin/keycap-resolve against a throwaway HOME, XDG tree and
cache, with a fake omarchy-menu-keybindings first on PATH. The fake carries a
`lua -E - <<'LUA'` heredoc like the real one, but its Lua just prints fixture
rows in the shim's format: modmask, description, key, kind, arg, tab-separated.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESOLVER = os.path.join(REPO, "bin", "keycap-resolve")
CACHE_HELPER = os.path.join(REPO, "bin", "keycap-cache.py")
UPSTREAM_KEYBINDINGS = "/usr/share/omarchy/bin/omarchy-menu-keybindings"

HAVE_TOOLS = all(shutil.which(tool) for tool in ("lua", "jq", "timeout", "realpath"))


def lua_string(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fake_keybindings_script(rows, heredoc_line="    lua -E - <<'LUA'", extra_lua=""):
    """A stand-in for omarchy-menu-keybindings whose shim prints `rows`.

    extra_lua runs first, inside the shim, the way a user's config would.
    """
    lines = [extra_lua] if extra_lua else []
    for row in rows:
        fields = ", ".join(lua_string(str(field)) for field in row)
        lines.append('print(table.concat({ %s }, "\\t"))' % fields)
    body = "\n".join(lines)
    return (
        "#!/bin/bash\n"
        "build_lua_bind_cache() {\n"
        "  while IFS=$'\\t' read -r modmask description key dispatcher arg; do\n"
        "    :\n"
        "  done < <(\n"
        "%s\n"
        "%s\n"
        "LUA\n"
        "  )\n"
        "}\n" % (heredoc_line, body)
    )


class Sandbox:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="keycap-test.")
        self.home = os.path.join(self.root, "home")
        self.bin = os.path.join(self.root, "bin")
        self.data_home = os.path.join(self.home, ".local", "share")
        self.config_home = os.path.join(self.home, ".config")
        self.cache_home = os.path.join(self.root, "cache")
        self.state_home = os.path.join(self.home, ".local", "state")
        self.data_dir = os.path.join(self.root, "usr-share")
        self.omarchy = os.path.join(self.root, "omarchy")
        self.hypr = os.path.join(self.home, ".config", "hypr")
        self.apps = os.path.join(self.data_home, "applications")
        for path in (self.bin, self.apps, self.config_home, self.data_dir, self.hypr,
                     os.path.join(self.omarchy, "default", "hypr")):
            os.makedirs(path, exist_ok=True)
        self.browser = "chromium.desktop"
        self.write_xdg_settings()
        # No live compositor: the layout is unknown unless a test sets one, so
        # code: keys fall back to the US table, or to whatever xkbcli compiles
        # with no layout given (us).
        self.set_layout(None)

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write_executable(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as handle:
            handle.write(text)
        os.chmod(path, 0o755)
        return path

    def write_xdg_settings(self):
        self.write_executable(
            "xdg-settings", "#!/bin/sh\necho %s\n" % self.browser
        )

    def set_layout(self, layout, variant=""):
        """A fake hyprctl reporting `layout`, or failing like a missing one."""
        if layout is None:
            self.write_executable("hyprctl", "#!/bin/sh\nexit 1\n")
            return
        self.write_executable(
            "hyprctl",
            "#!/bin/sh\n"
            "echo '{\"option\": \"input:kb_layout\", \"str\": \"%s\", \"set\": true }'\n"
            "echo '{\"option\": \"input:kb_variant\", \"str\": \"%s\", \"set\": true }'\n"
            % (layout, variant),
        )

    def set_binds(self, rows, heredoc_line="    lua -E - <<'LUA'", extra_lua=""):
        self.write_executable(
            "omarchy-menu-keybindings",
            fake_keybindings_script(rows, heredoc_line, extra_lua),
        )

    def set_shim(self, lua):
        """A fake omarchy-menu-keybindings whose shim is exactly `lua`."""
        self.write_executable(
            "omarchy-menu-keybindings",
            "#!/bin/bash\nf() {\n  timeout 10 lua -E - <<'LUA'\n%s\nLUA\n}\n" % lua,
        )

    def write_file(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def add_desktop(self, desktop_id, name, exec_line, extra="", directory=None):
        path = os.path.join(directory or self.apps, desktop_id + ".desktop")
        with open(path, "w") as handle:
            handle.write(
                "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n%s"
                % (name, exec_line, extra)
            )
        return path

    def env(self):
        env = {
            "HOME": self.home,
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "XDG_CACHE_HOME": self.cache_home,
            "XDG_CONFIG_HOME": self.config_home,
            "XDG_CONFIG_DIRS": os.path.join(self.root, "etc-xdg"),
            "XDG_DATA_HOME": self.data_home,
            "XDG_DATA_DIRS": self.data_dir,
            "XDG_STATE_HOME": self.state_home,
            "OMARCHY_PATH": self.omarchy,
            "PYTHONDONTWRITEBYTECODE": "1",
            "LC_ALL": "C.UTF-8",
        }
        return env

    def run(self, *args, cwd=None, script=RESOLVER, env=None):
        result = subprocess.run(
            ["bash", script, *args],
            cwd=cwd or self.root,
            env=dict(self.env(), **(env or {})),
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result

    def resolve(self, *args, cwd=None, script=RESOLVER, env=None):
        result = self.run(*args, cwd=cwd, script=script, env=env)
        if result.returncode != 0:
            raise AssertionError("resolver failed: %r" % (result,))
        return json.loads(result.stdout)

    def cache_entries(self):
        directory = os.path.join(self.cache_home, "omarchy", "keycap")
        if not os.path.isdir(directory):
            return []
        return sorted(name for name in os.listdir(directory) if name.endswith(".json"))

    def cache_dir(self):
        return os.path.join(self.cache_home, "omarchy", "keycap")


class SandboxTestCase(unittest.TestCase):
    def setUp(self):
        if not HAVE_TOOLS:
            self.skipTest("needs lua, jq, timeout and realpath")
        self.sandbox = Sandbox()
        self.addCleanup(self.sandbox.cleanup)
