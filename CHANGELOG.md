# Changelog

## 1.2.1

- The menu card now widens (up to the existing wide width) when a label and its hint would not fit side by side, so a label is never cut off by its hint (for example Trigger > Clipboard History). Views without hints keep their stock width.

## 1.2.0

### Compatibility & UI (Omarchy 4.6.0)
- Rebased `Menu.qml` and `MenuModel.js` onto Omarchy 4.6.0 (including keybindings mode, kernels/snapshots, Alt stand-ins, and mid-write guard).
- Restricted `byName` matching to unique English labels and excluded `Install`, `Remove`, `Update`, and `Setup > Defaults` submenus.
- Hid keybinding hints on disabled rows and capped hint width at 40% of row width (eliding modifiers first).
- Avoided unnecessary menu rebuilds on identical resolver answers and refreshed hints on Hyprland config reload.

### Resolver, Security & Performance
- Fixed Omarchy 4.6 heredoc parsing, newline/modmask injection in bindings, and `lua` execution inside a private temporary directory.
- Added first-level caching on Hyprland/Omarchy Lua config files so config replay runs only on cache miss (~0.45 s cold, ~0.08 s warm).
- Hardened `bin/keycap-cache.py` with `O_DIRECTORY|O_NOFOLLOW` directory descriptors, strict shape validation, and automatic pruning of stale `.keycap.*` temporaries.
- Added layout-aware `code:N` key resolution via `xkbcli`/`hyprctl`, panel binding support (`hl.dsp.global("omarchy:panel.<id>")`), `folio` file manager support, `AltGr` normalization, and tie-breaking that prefers user-defined bindings over defaults.
- Added byte/count/timeout caps across config files, shim output, `xdg-settings`, and `hyprctl`/`xkbcli`.

### Documentation
- Updated `README.md`, `NOTICE`, and `manifest.json` for Keycap 1.2.0 and Omarchy 4.6.0 (`omacom/omarchy`).
