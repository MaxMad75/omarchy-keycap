# Keycap

**Your keybindings, where you already look.**

Omarchy ships a keybindings list behind `Super+K`, but that is a place you have
to go. Keycap puts the answer in the menu you open anyway: press `Super+Space`,
type three letters, and the shortcut is sitting next to the name.

![Keycap showing keybinding hints in the Omarchy menu](preview.png)

```
YouTube               Super+Shift+Y
Screenshot                    Print
Capture                Super+Ctrl+C
System                    Super+Esc
```

You stop looking things up, and you start noticing the shortcut for the thing
you just clicked. That is how a keybinding gets learned.

## What it covers

Applications, settings panels, submenus and one-shot actions — anything the
Omarchy menu lists that a Hyprland binding actually reaches. Rows without a
binding simply show nothing.

## How it finds them

`hyprctl binds` reports every Omarchy binding as dispatcher `__lua` with an
opaque argument, so the command behind a key is not visible there, and Keycap
does not ask it. Keycap
recovers it the way `omarchy-menu-keybindings` does: `bin/keycap-resolve`
replays `~/.config/hypr/hyprland.lua` through a shim that records nothing but
the `bind` calls. The shim is lifted out of the installed Omarchy script at run
time rather than copied, so it keeps tracking upstream.

Each binding is then matched against the row it belongs to, most precise first:

| Map | Keyed on | Reaches |
| --- | --- | --- |
| `byApp` | desktop entry id | Browser, Files, Obsidian, YouTube, WhatsApp, Google Maps |
| `byCmd` | the command the row runs | Screenshot, Transcode, Lock, Keybindings |
| `byRoute` | the submenu a binding opens | System, Capture, Theme, Share, Hardware, Toggle |
| `byName` | the binding's own description | everything else, by name |

Commands are compared after the same normalization on both sides (whitespace
folded, a leading `uwsm-app -- ` or `setsid ` dropped). Submenu bindings are
recognized in the form current Omarchy writes them,
`hl.dsp.global("omarchy:menu.<route>")`, as well as the older
`omarchy-menu toggle <route>`.

Web apps match on the URL their `.desktop` entry and their binding share.
`omarchy-launch-browser` and `omarchy-launch-terminal` are resolved through
`xdg-settings` and `xdg-terminals.list`, so the hint lands on the desktop entry
that is actually your default: on current Omarchy that is its own `Browser`
entry (`omarchy-browser.desktop`) and, for the terminal, the first entry of
`xdg-terminals.list` (for example **foot**).

Run the resolver on its own to see what Keycap will show:

```bash
~/.config/omarchy/plugins/io.github.maxmad75.keycap/bin/keycap-resolve | jq
```

First run takes about 0.45 s. After that it answers in ~0.08 s from a cache
keyed on your Hyprland and Omarchy config files (`~/.config/hypr/**/*.lua`,
`$OMARCHY_PATH/default/hypr/**/*.lua`, toggles, shortcuts, and defaults),
`OMARCHY_PATH`, the active keyboard layout, the resolver/cache helper/shim
themselves, every desktop file it scans (name, inode, mtime and size, Flatpak
export directories included), your `mimeapps.list` files and
`xdg-terminals.list` — so the config is replayed only on a cache miss. A rebind
in `~/.config/hypr`, a new or edited app, or a different default browser or
terminal therefore shows up the next time you open the menu. The key does not
cover state outside those files (for example `$TERMINAL`, a browser default held
only in a desktop-specific database, or an app installed without a desktop file
that the config checks with `cmd_present`); run the resolver with `--no-cache`,
or clear the cache as below, if a hint looks stale.

## Install

```bash
omarchy plugin add https://github.com/MaxMad75/omarchy-keycap.git --enable
omarchy restart shell
```

The restart is required, not optional. Bar widgets hot-reload; a `menu` plugin
does not — the shell logs "Local plugin changed, reloading" and keeps running
the old code until it restarts.

### What enabling changes

Keycap is a fork of Omarchy's own menu plugin and declares
`omarchy.clonedFrom: "omarchy.menu"`. Enabling it therefore does what any
Omarchy clone does: `omarchy.menu` moves to `disabledPlugins` in
`~/.config/omarchy/shell.json`, `Super+Space` routes here instead, and the
`omarchy.menu` entry in the bar layout of that same file is replaced in place
by Keycap's widget (same slot, same icon, same clicks). Those are the host's changes on enable; Keycap itself never writes to
your configuration. The only thing it writes is its cache.

## Remove

```bash
omarchy plugin remove io.github.maxmad75.keycap
omarchy restart shell
```

That restores `omarchy.menu` and your original `Super+Space`. The only other
thing Keycap leaves behind is its cache:

```bash
rm -rf ~/.cache/omarchy/keycap
```

## Know before you install

**Keycap replaces the Omarchy menu with a fork of it.** The menu is roughly
2,100 lines of Quickshell QML, and this repository carries a copy rebased on
Omarchy 4.6.0 (disabled rows, translations, the languages provider,
multi-select and IME input included). Improvements Omarchy makes to its own menu will not reach you
while Keycap is enabled, and after a large `omarchy update` the fork can drift.
If the menu misbehaves after an update, diff it against
`/usr/share/omarchy/shell/plugins/menu/` before assuming Keycap is at fault —
or remove Keycap, which restores the shipped menu in one command.

This is the honest cost of the feature: Omarchy's menu rows have no extension
point for a trailing column, so there is no way to add one without forking.

## How it handles its own inputs

Everything Keycap reads is local, but the shell process it runs inside is
long-lived and shared, so local input is still treated as untrusted:

- All cache I/O goes through [`bin/keycap-cache.py`](bin/keycap-cache.py),
  because the guarantees needed here are open flags the shell cannot express.
  Reading opens the cache directory with `O_DIRECTORY|O_NOFOLLOW`, verifies
  it via `fstat` (owned by this user, no group or other access), and opens the
  cache file relative to that directory descriptor (`O_NOFOLLOW|O_NONBLOCK`),
  deciding everything from `fstat` on that one descriptor — regular file, owned
  by this user, within 1 MiB, parsing to the expected `{byApp, byCmd, byRoute,
  byName}` shape. Checking a pathname and opening it afterwards would leave a
  window in which the name can be swapped for a symlink; there is no window here,
  because the kernel refuses the symlink at open time. Writing creates its
  temporary with `O_CREAT|O_EXCL|O_NOFOLLOW` relative to the verified directory
  descriptor, holds that descriptor through write, verification and `fsync`
  without ever reopening the name, then publishes with `os.replace`, which swaps
  the directory entry atomically and replaces a symlink at the destination
  rather than following it. Leftover `.keycap.*` temporaries older than 1 minute
  are pruned automatically.
- The cache lives in `~/.cache/omarchy/keycap/`, created `0700` and verified
  by `lstat` to be a directory this user owns with no group or other access.
  That is defence in depth; the open flags above are the actual control.
- The whole resolve runs under a 20 s deadline, every external step under 8 s,
  `xdg-settings` under 3 s, and `hyprctl`/`xkbcli` under 2 s, so a wedged
  process cannot stall the menu. Lua runs inside a private temporary directory.
- Config files (5,000), desktop entries (5,000), bindings (2,000 lines / 2 MiB),
  matches (20,000) and total output (512 KiB) are capped, and `Menu.qml`
  enforces its own 512 KiB ceiling on what it will accumulate from the resolver.

Any of these limits being hit yields an empty result, and the menu renders
exactly as it did before.

## Requirements

Omarchy 4.6.0 with `omarchy-shell`. The resolver uses `lua`, `jq`,
`xdg-settings` and `omarchy-menu-keybindings` (`xkbcli` and `hyprctl` are
optional, used for layout-aware `code:N` key names), and the cache helper uses
`python3` — all of which a stock Omarchy install already has (`uwsm`, which
launches everything on the desktop, depends on python itself). No network
access, no other external dependencies. If `python3` is missing the cache is
skipped and every menu open pays the full resolve; if anything else is missing,
the resolver returns empty maps and the menu renders exactly as it did before.

## Development

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover tests
```

The tests run the resolver against fixture bindings in a throwaway `HOME` and
cache, and need `lua`, `jq` and coreutils; the JS half of the normalization
check also needs `node`.

## License

MIT — see [LICENSE](LICENSE). `Menu.qml`, `MenuModel.js` and `BarWidget.qml`
are derived from the [Omarchy](https://github.com/omacom/omarchy) menu plugin,
Copyright (c) David Heinemeier Hansson, also MIT; see [NOTICE](NOTICE).
