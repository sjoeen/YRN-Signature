<div align="center">
  <img src="desktop/assets/workspace.png" alt="Purple YRN medallion" width="104">
  <h1>YRN Signature</h1>
  <p><strong>A custom laptop desktop built in Python and PyQt6 for KDE Plasma on Wayland.</strong></p>
  <p><a href="#the-desktop">Desktop</a> &nbsp; · &nbsp; <a href="#try-it-in-a-window">Run locally</a> &nbsp; · &nbsp; <a href="docs/architecture.md">Architecture</a> &nbsp; · &nbsp; <a href="#testing">Tests</a></p>
</div>

![YRN Signature with the Horizon browser, a notes pinboard and the Today widget](docs/images/desktop.png)

I built Signature around how I use my laptop. When I’m writing, I want a browser, notes and a calendar on one screen. When I’m coding, I want the editor and terminal to take their place without having to reopen everything. The sidebar and layout switcher let me move between those arrangements.

## The desktop

| Stories | Quick switch |
| --- | --- |
| ![Sidebar with three browser cards](docs/images/stories.png) | ![Layout picker over the workspace](docs/images/quick-switch.png) |
| Group open apps and widget copies along the left edge. Hover to see their cards, then scroll to switch windows. | Save a layout, preview it from the keyboard and undo a switch if you change your mind. |

### Apps and window controls

Open **Apps** on the left or press **Ctrl+K**. The icon grid has a row for workspace tools and a row for installed applications. Search both by name, page through either row with its arrows, or use the keyboard to select an app and press **Enter**.

Use **−** to minimize a widget and reopen it from the sidebar. **×** closes that copy and ends its session, including any shell running in it. To close an external application window, right-click its sidebar icon and choose **Close window** under the right title. The app can still ask you to save.

Switching layouts keeps active shells, browser tabs, timers and unfinished drafts available in the sidebar for this session. They stay out of the new preset. If six widgets already fill the layout, close one to bring a background widget back.

### One tab strip for different apps

![Window group with Firefox, Konsole and Dolphin](docs/images/window-tabs.png)

A group can hold a browser, a terminal and a file manager. KWin fits the selected window below the tab strip and minimizes the other group members. Detach a tab and the app keeps running.

A saved group remembers the app IDs, order and selected position. When several windows match, you choose the right one. Window titles and document names stay out of the saved group. [How the matching works →](desktop/saved_groups.py)

### Horizon and Prism

| Horizon browser | Prism pointers |
| --- | --- |
| ![Horizon browser with a purple mountain landscape](docs/images/horizon.png) | ![Prism cursor set on dark and light surfaces](docs/images/prism.png) |
| A Qt WebEngine browser with its own profile, reorderable tabs and a night landscape drawn with Qt. | A faceted cursor set with matching resize, selection, drag and busy states. |

Horizon can also open pages in **Brave** and fit the new window to the Browser widget. A live desktop prefers installed Brave unless you’ve chosen another browser. Select the browser and search engine separately in **Settings → Widgets → Browser**. Search suggestions include local shortcuts and recent visits. Enable online suggestions there to include results from your search engine.

### Home in the window switcher

![Glass switcher showing the YRN Home tile over the purple desktop](docs/images/home.png)

Use **Alt+Tab** or swipe horizontally with three fingers to choose **Home**. Home reveals the desktop even under fullscreen video or an app set to stay on top. Switch back to an app to restore the windows that Home tucked away. Previously minimized windows stay minimized unless you choose them. On Home, **Alt+F4** opens the power menu. In an application it keeps the usual close and save behavior.

### Native controls

- **Desktop controls** bring audio, brightness, network, Bluetooth and app switching into a compact panel. Other windows stay interactive while it’s open.
- The [Signature lock screen](docs/appearance.md#signature-lock-screen) pairs the YRN wallpaper with Plasma’s clock and unlock controls.
- [Escapement Focus](docs/appearance.md#escapement-focus-sign-in) carries the animated YRN medallion from SDDM sign-in into the Plasma splash.
- **Volume and brightness** share a silent Orbit indicator. [Setup and recovery](docs/workspace-controls.md) covers the indicator, notification frames and app themes.
- **Fullscreen video** fills the current widget in built-in tabs and fitted Brave windows. Press **Esc** to return. Choose **Fill display** in Browser settings for monitor-wide playback.
- **Spotify** opens the song, album or artist when you click a credit. The can makes one turn every eight beats. [Tempo and links](docs/workspace-controls.md#spotify-tempo) covers estimation, manual tempo and how missing IDs are resolved.
- **Screenshots** support rectangle, freehand, window and full-screen capture through Qt and KDE Spectacle.
- **Window previews** use the KDE portal and PipeWire. Choose a window to share and dismiss the preview to stop it.
- **Offline dictation** uses Whisper locally. Review the transcript before sending it.

The [interactive design chooser](docs/choose.html) includes five visual styles. [Orbit, Glass and Bloom](docs/appearance.md) describes the selected palette, window controls, terminal and live charts.

| Bloom performance widget | Glass power options |
| --- | --- |
| ![CPU history with sample memory, GPU clock and temperature readings](docs/images/bloom.png) | ![Sleep, restart, shut down, log out and cancel controls](docs/images/power.png) |

## Try it in a window

The development target is Kubuntu 26.10 with Plasma 6. Use the distribution’s Python interpreter and Qt packages so the bindings match the system libraries.

```bash
sudo apt install python3-pyqt6 python3-pyqt6.qtwebengine python3-pyqt6.qtwebchannel python3-dbus python3-gi
/usr/bin/python3 -B desktop/ion_native.py --window --test
```

Run from the repository root as a regular user. The preview uses a separate state directory. Test mode limits native actions and does not install the desktop, replace a panel or register global shortcuts. To try Horizon, choose **Settings → Widgets → Browser → Built-in tabs** and reopen Browser.

The [machine integration scripts](tools/) target an existing custom Plasma installation. A fresh installation can run the windowed preview without them. See the [integration notes](docs/architecture.md#machine-integration) before using the scripts.

## Keyboard and mouse

Open **Apps → ⋯ → Shortcuts** to review or change the workspace keys. Choose **KDE shortcuts** there for global bindings.

| Action | Default |
| --- | --- |
| Open apps | <kbd>Ctrl</kbd> + <kbd>K</kbd> |
| Hide or restore widgets | <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Space</kbd> |
| Open controls in the workspace | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>C</kbd> |
| Previous or next widget | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>←</kbd> or <kbd>→</kbd> |
| Toggle the sidebar | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>S</kbd> |
| Duplicate a widget | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>D</kbd> or middle-click its pin |
| Switch windows | <kbd>Alt</kbd> + <kbd>Tab</kbd> or swipe horizontally with three fingers on a single desktop |
| Open power options with the workspace focused | <kbd>Alt</kbd> + <kbd>F4</kbd> |
| Switch layouts | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>L</kbd> |
| Switch tabs in a compatible external app | <kbd>Ctrl</kbd> + wheel over its window card |
| Open controls globally in a configured session | <kbd>Meta</kbd> + <kbd>Space</kbd> |
| Capture in a configured session | <kbd>Meta</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> or <kbd>Print</kbd> |

The desktop shortcuts require focus. Window sizing depends on the app. External tab switching requires an accessible tab bar and an unambiguous window match.

## Testing

```bash
bash tests/run.sh
```

The full suite targets a configured Kubuntu laptop. It requires Plasma, System Settings, Konsole, GTK 3 and 4, and the per-user Flatpak packages for Visual Studio Code, Teams for Linux and Obsidian. Package tests inspect the installed resources. The runner copies the code into a temporary directory. Individual tests use temporary profiles, offscreen Qt, mocked system calls or isolated D-Bus addresses as appropriate. The suite exercises the desktop, duplicate widgets, keyboard navigation, grouped windows, screenshot selection, alerts and simulated system controls. Hardware, account sign-in and real compositor permissions require separate checks.
