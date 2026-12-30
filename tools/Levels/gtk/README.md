# Orbit and Glass for GTK

Run the commands in this directory as the signed-in desktop user. Reopen GTK apps after installing or removing the styles.

| Command | Effect |
| --- | --- |
| `python3 install.py apply` | Add or update the Orbit and Glass section in both existing GTK stylesheets. |
| `python3 install.py check` | Compare both installed sections to this copy. Exit code 0 means both match. |
| `python3 install.py remove` | Remove both managed sections. Other rules and the original Breeze import remain. |
| `python3 test.py` | Test the installer and both native CSS parsers in a temporary configuration. |

The installer uses `gtk-3.0/gtk.css` and `gtk-4.0/gtk.css` under `$XDG_CONFIG_HOME`, which defaults to `~/.config`. It expects the existing regular files used by this Kubuntu setup. It leaves the KDE-generated `colors.css`, `settings.ini`, icon assets and Flatpak permissions untouched. Make any personal edits outside the marked section. If the section was edited manually, the tool stops before replacing either file.

The controls use GTK’s own symbols and a fixed 30-pixel Glass circle. The GTK 4 stylesheet includes palette variables for compatible libadwaita apps. The samples were rendered using GTK 3.24 and GTK 4.24. Libadwaita was unavailable for runtime testing. Sandboxed apps and apps with custom interfaces can use independent colors. An app may need to be fully quit and reopened before a change appears.
