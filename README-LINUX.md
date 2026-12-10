# SNIper for Linux

This is a Linux desktop port of [Reuzola/SNIper](https://github.com/Reuzola/SNIper), preserving the upstream MIT license and Python proxy engine. It runs a local HTTP proxy that fragments TLS ClientHello packets to work around some SNI-based filtering. It is not a VPN and does not encrypt or anonymize general traffic.

## Target

- Ubuntu 26.04.1 LTS with GNOME (tested on the author's desktop)
- 64-bit Intel/AMD (`all` Debian package; Python is interpreted)

## How the Linux adapter works

The adapter uses the current user's GNOME settings through `gsettings`. It points both HTTP and HTTPS at SNIper's local port, records the values it intends to change under `~/.local/state/sniper/`, and restores those values on Stop if they still match what SNIper applied. A later launch can recover a saved baseline after an interrupted run.

The app automatically saves your port, fragment size, DoH and verbose settings, and custom resolver URL under `~/.config/sniper/` as you edit them. The app restores these settings the next time it opens.

The optional **Custom DoH URL** field accepts a NextDNS profile endpoint, such as `https://dns.nextdns.io/your-profile-id`. Target-domain lookups go to that resolver only; if it fails, SNIper fails the lookup instead of silently falling back to another resolver. The resolver hostname itself must be resolved to connect, so that bootstrap lookup uses the system resolver. Leave the field blank to use SNIper's built-in resolver chain.

The adapter does not require root or change system-wide files. Avoid using it in a session where proxy settings are centrally managed by an administrator.

## Install the Debian package

Download `sniper-linux_1.2.1+linux10_all.deb` from the [latest GitHub release](https://github.com/SpiderX09/SNIper-Linux/releases/latest), then install it from Downloads:

```sh
sudo apt install "$HOME/Downloads/sniper-linux_1.2.1+linux10_all.deb"
```

For a package built locally, use `sudo apt install ./dist/sniper-linux_1.2.1+linux10_all.deb` from the project folder.

Launch **SNIper** from the Applications menu. Press **Start** to enable the current user's GNOME proxy and **Stop** to restore the previous settings. Remove the package with:

```sh
sudo apt remove sniper-linux
```

Installing the package does not start SNIper or change proxy settings; those change only when you open the app and press **Start**.

## Run from source

Requirements: Python 3, Tkinter, GNOME `gsettings`, and an active GNOME desktop session. From the project directory:

```sh
python3 src/run_sniper.py
```

## Build a `.deb`

Build an architecture-independent package with:

```sh
bash packaging/build-deb.sh
```

The package is written to `dist/`.

## Status and limitations

This is a personal Linux port under active development. The author has confirmed the packaged app launches and works on their Ubuntu desktop; compatibility with other Linux distributions, desktop environments, and network setups has not been established. The source tree contains no Windows tray, registry, or crash-guardian implementation. Review the code before running it, especially because it changes your desktop's proxy settings while active.
