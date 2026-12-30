# Orbit in Firefox, Spotify and ChatGPT

Use these integrations with the [Orbit palette and Glass window controls](appearance.md). They target the installed Linux packages on this Kubuntu laptop. The tools require an ordinary KDE user session. The integration deliberately leaves the vendor executables, browser history, cookies, audio settings and boot configuration alone.

| App | How the theme works | Scope |
| --- | --- | --- |
| Firefox Snap | Three browser preferences enable local stylesheets, request a dark website theme and select the KWin title bar. | Tabs, toolbars, the address field, panels and built-in home and new-tab pages. The web version of ChatGPT uses scoped Orbit colors. Other websites may override dark mode. |
| Spotify Flatpak | The menu entry and the Spotify widget start a private copy of the installed app with color declarations appended to three stylesheets. | Main interface, mini-player and login styles. Album art, artist colors and brand marks can still differ. Running Flatpak directly uses the vendor launcher. |
| ChatGPT desktop | Four dark-theme fields set the surface, text, accent and accent source. A small user service draws circular, input-transparent faces on the existing controls. | The main XWayland window of the packaged Linux client. The client retains input, shortcuts and close confirmation. Pop-outs, full-screen windows and dialogs keep their own controls. |

## Install on the target laptop

Install the base appearance first. Close Firefox normally. This setup expects a single default Snap profile without existing custom stylesheets or a user.js file, a per-user x86-64 stable Spotify Flatpak, and the ChatGPT desktop app with its existing dark theme. The service uses systemd, PyQt6, libX11 and libXext.

Run these commands once from the source tree root.

```sh
/usr/bin/python3 -B tools/Clients/firefox/firefox_theme.py apply
/usr/bin/python3 -B tools/Clients/clients.py apply
```

Open Firefox normally. Quit Spotify first if a stock instance was running, then open Spotify from the app menu. Quit and reopen ChatGPT after finishing active work if its surface retains the previous color. Window controls load independently.

## Verify

```sh
/usr/bin/python3 -B tools/Clients/firefox/firefox_theme.py verify
/usr/bin/python3 -B tools/Clients/clients.py verify
systemctl --user is-active yrn-chat-glass.service
```

Firefox reports installed when the three profile files match. The preferences_saved flag can stay false until Firefox has launched and written its preferences. The second command checks the settings, launcher, service and full cached file inventory. A direct `flatpak run com.spotify.Client` bypasses the menu entry. If an update changes the expected Spotify assets, the themed launcher falls back to the stock app. A versioned cache under `~/.cache/yrn-spotify` requires about 384 MiB per build for this release.

## Remove only the client themes

Close Firefox normally first. The two restoration tools are independent. To remove both, run the following from the source tree root.

```sh
/usr/bin/python3 -B tools/Clients/firefox/firefox_theme.py restore
/usr/bin/python3 -B tools/Clients/clients.py restore
```

The first tool uses the original preference values under `~/.local/state/yrn-firefox`. The second checks the managed files and restores the four ChatGPT fields from `~/.local/state/yrn-clients`, then removes the Spotify launcher and the Glass service. Later conflicting customizations are protected. Current Spotify caches are left available to running clients. Reopen the apps to see the restored appearance.

Use these commands before a full desktop rollback. Restoring the desktop alone leaves these optional client integrations in place.
