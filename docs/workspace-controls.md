# Workspace controls and application colors

The desktop includes local pages for the 34 settings topics. The **Open in system settings** section is for advanced changes such as editing VPN profiles or pairing a new device. These open the named system module only when selected. Screen locking, sign-in, permission questions and controls inside websites remain with their owners.

## Fullscreen video

In the built-in browser, click the player’s fullscreen button. On YouTube you can also focus the player and press **F**. The browser briefly shows the requesting site and an **Esc** hint. Press **Esc** to return to the same tab without reloading the page. A tab that is hidden or in the background cannot take over the screen.

Choosing Brave for search changes where queries go. The built-in tabs use Qt WebEngine. A separately launched browser handles its own fullscreen requests.

## Volume and display

At sign-in, brightness shortcuts wait up to two seconds for PowerDevil to become available. Each press sends one request once the service is ready. Running `/usr/bin/python3 -B tools/quiet_levels.py apply` updates an older managed launcher and keeps its original backup. Check the four shortcuts with `/usr/bin/python3 -B tools/quiet_levels.py status`.

**Red Light** follows the original color temperatures through 60% (2,000 K). Each step from 61% through 100% lowers the target by 25 K, reaching 1,000 K. The slider reads back the target from KWin. Changes to other hardware levels also appear in open control panels. The power menu lists the modes available on the current machine.


The level indicator is a per-user Qt Wayland overlay. It follows changes to the default output volume, mute status and the laptop's internal display. It also shows microphone mute state without accessing microphone audio. The window takes no keyboard or mouse input. KDE feedback sound and duplicate volume and mute indicators are disabled while the replacement is installed. Apply the base Orbit appearance and quiet display bindings before the following steps.

```sh
/usr/bin/python3 -B tools/Levels/manage.py apply
/usr/bin/python3 -B tools/Levels/alerts.py apply
/usr/bin/python3 -B tools/Levels/gtk/install.py apply
```

The notification frame uses a local Plasma dialog asset. Notification actions and expiry stay with the original sender and Plasma. The GTK additions are delimited in the existing user stylesheets and preserve the existing imports.

## Spotify tempo

The Spotify widget prefers a saved manual value, then track metadata. If neither is available, the visible widget can estimate tempo from 12 seconds of audio from the Spotify Flatpak. It requires one active identified playback stream, uses a specific PipeWire serial and disables fallback and reconnection. It stores no audio files. Pausing, hiding the widget or changing tracks cancels the job. Duplicate tiles share work. Estimates are held in memory.

The badge displays **≈** for estimates. Rhythmically ambiguous music may appear at half or double speed. Click the badge or **This laptop** to enter a BPM value or tap at least four times. **Reset** returns to automatic selection. Switch off **Estimate BPM** under Spotify widget settings to disable analysis.

The can spins once every 8 beats and the record turns once every 64 beats. At 120 BPM a turn takes 4 seconds for the can and 32 seconds for the record. While the tempo is unknown both rotate once every 32 seconds. Pausing playback, hiding the widget or enabling reduced motion stops the spin. Audio playback speed and equalization stay unchanged.

## Client coverage

See [Firefox, Spotify and ChatGPT](clients.md), the [GTK notes](../tools/Levels/gtk/README.md) and [Flatpak notes](../tools/Levels/packages/README.md). Native frames and colors take effect as applications load their settings. The ChatGPT desktop app can keep its old colors until fully quit. Opening another chat in the running app does not restart its renderer.

## Recovery

For an individual change use the matching command below. The settings and application files use independent restoration records. Save your work and close Firefox normally before restoring its profile.

```sh
/usr/bin/python3 -B tools/Levels/manage.py restore
/usr/bin/python3 -B tools/Levels/alerts.py restore
/usr/bin/python3 -B tools/Levels/gtk/install.py remove
/usr/bin/python3 -B tools/Levels/packages/packages.py restore
/usr/bin/python3 -B tools/Clients/firefox/firefox_theme.py restore
/usr/bin/python3 -B tools/Clients/clients.py restore
```

The desktop installer checks for active processes before a restart. A terminal session should exit normally first. Installing files while a session is running does not reload Python modules already in memory. The workspace autostart entry loads the current directory at the next sign-in.
