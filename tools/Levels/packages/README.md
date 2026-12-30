# Orbit app colors and window frames

This installer targets three fresh user Flatpaks. It only creates missing settings and theme files. It leaves existing profiles alone. It makes no network requests and starts no clients.

| App | What changes | Where the app still controls the appearance |
| --- | --- | --- |
| VS Code 1.151.1 | Native title bar and 238 workbench color settings for the built-in Dark 2026 theme | Other color themes, extension webviews and project overrides |
| Teams for Linux 2.36.0 | System title bar and **YRN Orbit** in **Settings → Theme → Custom** | Sign-in, account theme, pages outside the scoped Fluent UI selectors and content controlled by Microsoft |
| Obsidian 1.16.2 | **Native frame** for the app | Vault colors stay unchanged until you enable the optional snippet |
| Discord and Steam | No files changed | Their clients draw their own surfaces. I found no supported local palette for these builds. |

The native frame requests desktop controls. Their appearance depends on what the running client and window manager provide. Teams styles can change as Microsoft updates its web interface.

## Run or undo

Quit the three apps before applying or restoring. From this folder, run the desired command.

```sh
python3 -B packages.py check
python3 -B packages.py apply
python3 -B packages.py verify
python3 -B packages.py restore
```

Use `check` for a read-only check. Run `apply` to install and `verify` to confirm the settings on disk. Use `restore` only to undo. Keep this folder and the install record in `~/.local/state/yrn-orbit-packages/` for rollback. If an app later adds JSON preferences, the restore operation retains those preferences and removes only matching appearance values. Modified Teams theme files, duplicate keys and JSON with comments stop automatic restoration so you can preserve your edits.

## Optional Obsidian colors

In the desired vault, choose **Settings → Appearance → Dark**. In **CSS snippets**, use the folder button, copy `orbit-obsidian.css` into that folder, refresh the list and enable **orbit-obsidian**. Turn it off and remove the copied file there to undo. The installer never enters vault folders.

## Offline checks

Run `python3 -B test_packages.py` on the original Flatpak versions. The tests compare bundled setting names and style variables, check representative text contrast, and exercise installation and rollback in temporary directories. They do not sign in or verify rendered app pages.
