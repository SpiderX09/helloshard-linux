# Linux port notes

SNIper for Linux is a personal desktop port of [Reuzola/SNIper](https://github.com/Reuzola/SNIper).
It keeps the upstream Python proxy and DNS code, and adds a Linux desktop
adapter for Ubuntu GNOME.

## Linux-specific behavior

- The app runs a local HTTP proxy and uses TLS ClientHello fragmentation.
- Start and Stop update the current user's GNOME proxy settings through
  `gsettings`; the previous values are saved and restored.
- A saved baseline allows recovery after an interrupted session.
- A per-user process lock prevents multiple Linux instances from competing
  over the GNOME proxy settings.
- DNS-over-HTTPS can use the built-in resolver chain or a user-provided DoH
  URL. A custom resolver is used exclusively for target lookups; its hostname
  bootstrap uses the system resolver.
- App preferences are saved under `~/.config/sniper/`.
- The Debian package and launcher are built for Ubuntu GNOME and do not require
  root access at runtime.

## Scope and compatibility

The current package targets Ubuntu 26.04.1 LTS with GNOME on 64-bit Intel/AMD.
Other distributions, desktop environments, and network configurations have
not been established as supported. The source tree contains only the Linux GNOME implementation. Windows tray,
registry, and crash-guardian code has been removed.

This proxy only affects applications that honor the GNOME proxy setting. It is
not a VPN, does not hide the user's IP address, and does not encrypt general
traffic. See [README-LINUX.md](README-LINUX.md) for installation, limitations,
and troubleshooting.
