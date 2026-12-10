# Changelog

This file records changes to the Linux port. It does not repeat the upstream
Windows application's release notes. See the [upstream SNIper project](https://github.com/Reuzola/SNIper)
for its history. The Linux application has been rebranded from SNIper to
HelloShard; saved preferences and proxy recovery files retain their old paths
to keep existing installations working.

## 1.2.1+linux14 — 2026-12-10

- Add a clean scalable SVG master for the selected HelloShard mark.
- Use a pre-rendered, antialiased 48 px header icon instead of Tk's coarse pixel
  subsampling; keep the SVG available to the desktop icon theme and README.

## 1.2.1+linux13 — 2026-12-10

- Replace the pixel mark with HelloShard's new refracted-signal and shard icon
  across the app window, launcher, README, and Debian package.
- Keep the icon transparent and legible at desktop launcher sizes.

## 1.2.1+linux12 — 2026-12-10

- Rebrand the Linux application and repository as HelloShard, including its
  Python package, desktop launcher, command, Debian package, and pixel icon.
- Replace the old Debian package on installation while preserving user
  settings and interrupted-session proxy recovery.
- Keep the upstream SNIper attribution and MIT license.

## 1.2.1+linux11 — 2026-12-10

- Replace the launcher icon with a crisp pixel-style mark and show it in the
  app header.
- Make the DNS control state its enabled behavior directly and improve the
  start/stop labels.
- Bound incomplete proxy request headers and reject oversized headers with
  HTTP 431.
- Restrict UDP DNS replies to the selected resolver, use unpredictable query
  IDs, and validate response/question flags.
- Prevent duplicate tooltips and keep them within the visible screen.

## 1.2.1+linux10 — 2026-12-10

- Preserve chunked HTTP request framing when forwarding plain HTTP proxy
  requests, and remove headers nominated by `Connection`.
- Preserve WebSocket upgrade headers through the HTTP proxy.
- Add regression coverage for chunked bodies, connection-nominated headers,
  and protocol upgrades.

## 1.2.1+linux9 — 2026-12-10

- Correctly parse HTTP proxy URLs that have a query but no explicit path.
- Reject malformed HTTP proxy requests and out-of-range destination ports with HTTP 400.
- Add focused regression checks for absolute-form URL parsing.

## 1.2.1+linux8 — 2026-12-10

- Fall back from empty or relative `XDG_STATE_HOME` values to the default
  per-user state directory.
- Sync preference and proxy recovery directory changes for durable updates.

## 1.2.1+linux7 — 2026-12-10

- Remove Windows-only tray, session-watcher, crash-guardian, registry-proxy,
  PAC, and diagnostic code from the Linux source and package.
- Keep Linux proxy lifecycle behavior and add focused Linux server checks.
- Simplify the launcher, UI, and package contents for the GNOME-only target.

## 1.2.1+linux6 — 2026-12-09

- Prevent concurrent Linux app instances from competing over GNOME proxy
  settings.
- Ensure a failed Start closes and joins its listener before returning.
- Update stale platform-specific documentation and align the regression suite
  with the current Linux package and shared server behavior.

## 1.2.1+linux5 — 2026-12-09

- Save Linux app settings automatically in the current user's configuration
  directory and restore them on the next launch.
- Include the custom DNS-over-HTTPS endpoint in saved settings.
- Publish the updated Ubuntu `.deb` package as a GitHub release asset.
- Clarify Linux installation, resolver behavior, limitations, and upstream
  attribution in the documentation.

## Earlier Linux package revisions

Linux package revisions `1.2.1+linux1` through `1.2.1+linux4` delivered the
initial Ubuntu GNOME port and subsequent packaging and documentation fixes.
Their source history is available in the repository commits and their package
assets are listed on the [Releases page](https://github.com/SpiderX09/helloshard-linux/releases).
