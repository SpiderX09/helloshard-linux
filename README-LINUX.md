# HelloShard for Linux

HelloShard is a Linux desktop rebrand of the personal port based on [Reuzola/SNIper](https://github.com/Reuzola/SNIper). It preserves the upstream MIT license and Python proxy engine. It runs a local HTTP proxy that fragments TLS ClientHello packets; it is not a VPN and does not anonymize general internet traffic.

## Target

- Ubuntu 26.04.1 LTS with GNOME
- 64-bit Intel/AMD (`all` Debian package; Python is interpreted)

## How the Linux adapter works

The adapter uses the current user's GNOME settings through `gsettings`. It points both HTTP and HTTPS at HelloShard's local port, records the values it intends to change under `~/.local/state/sniper/`, and restores those values on Stop if they still match what HelloShard applied. A later launch can recover a saved baseline after an interrupted run.

Preferences stay in the legacy `~/.config/sniper/` directory so an update from the old SNIper-branded package keeps the user's port, fragment size, DoH and verbose settings, and custom resolver URL.

The optional **Custom DoH URL** field accepts a NextDNS profile endpoint, such as `https://dns.nextdns.io/your-profile-id`. Target-domain lookups go to that resolver only; if it fails, HelloShard fails the lookup instead of silently falling back to another resolver. The resolver hostname itself must be resolved to connect, so that bootstrap lookup uses the system resolver. Leave the field blank to use HelloShard's built-in resolver chain.

The adapter does not require root or change system-wide files. Avoid using it in a session where proxy settings are centrally managed by an administrator.

## Install the Debian package

Download `helloshard-linux_1.2.1+linux13_all.deb` from the [latest GitHub release](https://github.com/SpiderX09/helloshard-linux/releases/latest), then install it from Downloads:

```sh
sudo apt install "$HOME/Downloads/helloshard-linux_1.2.1+linux13_all.deb"
```

This package replaces the old `sniper-linux` package and preserves saved settings. Launch **HelloShard** from the Applications menu. Press **Start proxy** to enable the current user's GNOME proxy and **Stop proxy** to restore the previous settings. Remove it with:

```sh
sudo apt purge helloshard-linux
```

Installing the package does not start HelloShard or change proxy settings; those change only when you open the app and press **Start proxy**.

## Run from source

Requirements: Python 3, Tkinter, GNOME `gsettings`, and an active GNOME desktop session. From the project directory:

```sh
python3 src/run_helloshard.py
```

## Build a `.deb`

Build an architecture-independent package with:

```sh
bash packaging/build-deb.sh
```

The package is written to `dist/`.

## Status and limitations

This is a personal Linux port under active development. Compatibility with other Linux distributions, desktop environments, and network setups has not been established. The source tree contains only the Linux GNOME implementation. Review the code before running it, especially because it changes your desktop's proxy settings while active.
