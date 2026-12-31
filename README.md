# Server Panel

An app for Windows and Android that controls Minecraft servers on a home Linux machine over SSH: start and stop, console and chat, worlds, plugins and datapacks, files, a terminal and a seed search. On Windows it is one `.exe`, nothing to install.

## Download

Get `ServerPanel.exe` from the [latest release](../../releases/latest). Windows may warn about an unknown app the first time: choose More info, then Run anyway. The app offers later versions itself.

For Android 8 or newer, open `ServerPanel.apk` from the same page on the phone. Android asks once to allow installing apps from your browser.

The Linux machine needs an SSH server that accepts passwords, `python3` and `screen`.

## Notifications on Android

They go through Google's push service, from the Linux machine straight to the phone. For that you make a free Firebase project once: the app's Laptop page, Notifications, lists the steps. The key stays on the Linux machine, and Google sees only encrypted text.

## Building and releasing

See [BUILD.txt](BUILD.txt).
