# SNIper for Ubuntu GNOME — porting plan

Target: Ubuntu 26.04.1 LTS, GNOME 50 on Wayland, x86_64.

## Milestone 1: Linux proxy control

- Keep the upstream Python proxy engine and desktop UI where they are portable.
- Add a GNOME settings backend that snapshots current per-user proxy values before applying SNIper's local proxy.
- Restore only settings that still match SNIper's own changes.
- Add startup recovery for an interrupted session. Do not require root or change system-wide files.
- Start with one explicit local proxy mode; keep PAC, tray integration, and Linux packaging out until the basic lifecycle is reliable.

## Milestone 2: Ubuntu desktop behavior

- Wire Start, Stop, close, logout, and unexpected server failure into the GNOME backend.
- Make the UI identify unsupported desktop sessions and explain the manual proxy fallback.
- Verify browser and app behavior on GNOME Wayland, including apps that ignore GNOME proxy settings.

## Milestone 3: Build and delivery

- Add a Linux launch entry and package instructions for Ubuntu.
- Decide between a portable Python bundle and a .deb after the runtime dependencies are clear.
- Preserve the upstream MIT license and document Linux-specific limitations.

## Safety constraint

Do not apply proxy settings during development until the existing GNOME proxy values have been recorded and the restore path is in place. All changes must remain per-user and reversible.
