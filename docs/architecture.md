# Inside YRN Signature

[Back to the desktop](../README.md)

The windowed preview and the installed desktop share the same Qt widgets. The launcher decides whether to open a regular window or attach a desktop surface to the running Plasma session.

| Component | Responsibility |
| --- | --- |
| [Launcher](../desktop/ion_native.py) | Creates the app, separates live and preview state and attaches the optional LayerShellQt surface. |
| [Desktop](../desktop/desktop.py) and [workspace](../desktop/workspace.py) | Manage focus, widget copies, the six-tile limit, saved layouts and transitions. |
| [Stories](../desktop/stories.py) and [previews](../desktop/thumbnails.py) | Group running windows, display internal snapshots and manage a temporary portal session for an external window. |
| [Window links](../desktop/window_links.py) and [joined windows](../desktop/joined.py) | Receive KWin events and fit chosen native windows into the space below a tab strip. |
| [External tabs](../desktop/external_tabs.py) | Match a window to an accessibility tree and select the next enabled tab with AT-SPI. |
| [Browser](../desktop/browser_tabs.py) and [Horizon](../desktop/browser_horizon.py) | Provide an isolated Qt WebEngine profile, navigation and the painted start page. |
| [System controls](../desktop/controls.py) and [native services](../desktop/system_native.py) | Connect the panel to Plasma, WirePlumber, NetworkManager and other desktop services. |
| [Snipping](../desktop/snip.py) | Coordinates Spectacle, the selection overlay and clipboard ownership. |

## Restoring a group

1. The saved record contains ordered desktop IDs and an active index. KWin handles are temporary.
2. The matching screen lists eligible windows and excludes clients already in a group.
3. A single exact match can be preselected. Repeated apps and ambiguous matches require explicit selections.
4. The app checks that each chosen window still exists, is distinct and belongs to the right app. It submits the initial placement and minimization in one KWin request.
5. Detaching restores the windows parked by the group. Previously minimized windows keep their state.

The keyboard regression uses four tabs on a 352 × 488 surface. It navigates to the restore action and verifies that it has scrolled into view before activation.

## Machine integration

The scripts in `tools/` are maintenance tools for the original laptop. The launcher and service identifiers remain compatible with its pre-existing installation under `/opt/ion-workspace`. The deployment helper expects the original autostart and application entries, a running user session and a matching systemd unit. The panel and scrolling helpers refer to the original layout and device IDs. Review those assumptions before adapting them.

A clean clone contains no prior session archive or recovery data. Restore operations need the corresponding private backups from the machine that created them. Keep those files outside version control.

The live setup also uses LayerShellQt, KDE GlobalAccel, KWin, Spectacle, the desktop portal, PipeWire and GStreamer. Dictation needs `arecord`, `whisper-cli` and a local model. Browser profiles, models, installed apps and sign-in credentials are separate from the repository.

## Scope

The screenshots show the Qt interface with sample data. The included tests do not move personal windows or change system power settings. Real app behavior varies with KWin rules, minimum sizes, available accessibility interfaces and user-granted permissions.
