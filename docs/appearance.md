# Orbit, Glass and Bloom

The [design slider](choose.html) opens on the selected mix. Use **Reset mix** to compare whole themes or **Your mix** to recover this selection. The preview stays local and does not install anything.

| Component | Selection | How to use it |
| --- | --- | --- |
| Palette and notifications | Orbit | Plasma supplies notification content and actions. The theme colors its surfaces and controls. |
| Window controls | Glass | KWin supplies the application menu, minimize, maximize or restore, and close buttons on server-decorated windows. |
| Desktop controls | Glass | Press Meta+Space. The panel leaves other windows interactive. Click a panel control to return keyboard focus. |
| Performance | Bloom | Choose a graph or use the menu to see application and power readings. Gaps mean sample data was unavailable. |
| Terminal | Glass | Each instance has an independent shell. The header menu opens saved commands. Paste still requires Enter. |
| Alt+Tab | Glass | Hold Alt to browse, then release to switch. Escape cancels. Swipe horizontally with three fingers to preview the next or previous window on a single virtual desktop. Complete the swipe to focus it. The highlight follows the motion of your fingers, including changes of direction. The preview fades within about half a second of release. Repeat quickly to keep cycling in the same order. |
| Alt+F4 | Glass | On the workspace, choose an action and confirm. With a normal application focused, its own close and save handling applies. |

## Switching to Home

The window list adds a **Home** tile for the managed desktop. The tile works with both the Wayland bottom layer and the regular window Qt can create for a native browser surface. A normal click on a desktop widget leaves other windows alone.

Choose **Home** in the Glass grid to minimize the visible, switchable application windows on its output. Selecting an application restores the windows that Home minimized. Previously minimized windows stay minimized unless selected. With multiple virtual desktops the horizontal gesture remains available to Plasma. **Alt+Tab** still includes Home.

On Home, **Alt+F4** offers sleep, restart, shut down and log out. Each needs a separate confirmation. In another application, **Alt+F4** follows that application's own close handling.

## Install order on this Kubuntu setup

The native integration is opt-in and per-user. Use KDE Plasma 6.7 with Wayland, KWin, Plasma audio, PowerDevil, the Konsole part and distribution PyQt6. Review the tools in this repository before applying them. Save any in-progress widget work before restarting the workspace.

When upgrading, stop the managed workspace first so that KWin can remove its session-only window listener. Keep the original tools until the upgrade is complete. If an existing managed package differs, restore that package with its matching earlier tool before applying its replacement. Preserve later personal edits when a tool flags a conflict. Register the persistent swipe script **before** starting the workspace. KWin can otherwise reuse a live script number after removing a lower-numbered script. On this laptop, loading the swipe plugin first gave it slot 0 and the listener slot 1.

From the repository root, with the workspace stopped, the per-user steps are

```sh
/usr/bin/python3 -B tools/appearance.py apply
/usr/bin/python3 -B tools/swipe.py apply
/usr/bin/python3 -B tools/quiet_levels.py apply
/usr/bin/python3 -B tools/deploy.py
```

The installer checks managed launchers, creates a backup, stages the desktop and restarts only the workspace. Allow a few seconds for KWin and Qt to settle. Check both registrations.

```sh
/usr/bin/python3 -B tools/appearance.py verify
/usr/bin/python3 -B tools/swipe.py status
/usr/bin/python3 -B tools/quiet_levels.py status
qdbus6 org.kde.KWin /Scripting org.kde.kwin.Scripting.isScriptLoaded ion-workspace-window-list-v1
```

Expect an active verified swipe script, quiet volume indicators, four managed brightness bindings and a final true result. To revert these three native integrations, run the tools in reverse order with `restore` and restart the workspace. The full rollback script also undoes older panel, screenshot, pointer and scrolling changes.

The dark preference is advertised through KDE, GTK and the desktop portal. Apps that draw their own title bars and web content can choose different colors and controls. With Orbit levels enabled, its own silent indicator shows changes in volume, speaker mute, microphone mute and internal display brightness. Nothing here changes audio processing, disk partitions or boot configuration.

## Firefox, Spotify and ChatGPT

[Client themes and recovery](clients.md) covers the per-app palette, Glass buttons, launchers and restoration steps. Restore these first if rolling back the entire desktop.

[Workspace settings, silent volume and brightness indicators, and Spotify tempo](workspace-controls.md)
