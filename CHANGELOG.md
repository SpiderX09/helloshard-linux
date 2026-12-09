# Changelog

This file records changes to the Linux port. It does not repeat the upstream
Windows application's release notes. See the [upstream SNIper project](https://github.com/Reuzola/SNIper)
for its history.

## Unreleased

- Prevent concurrent Linux app instances from competing over GNOME proxy
  settings.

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
assets are listed on the [Releases page](https://github.com/SpiderX09/SNIper-Linux/releases).
