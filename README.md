<div align="center">

<img src="packaging/helloshard.png" alt="HelloShard pixel icon" width="112">

# HelloShard for Linux

**A small GNOME desktop proxy that splits TLS ClientHello traffic into tiny pieces.**

[Download for Ubuntu](https://github.com/SpiderX09/helloshard-linux/releases/latest) · [How it works and limitations](README-LINUX.md) · [Upstream project](https://github.com/Reuzola/SNIper)

</div>

HelloShard runs a local HTTP proxy and fragments the TLS ClientHello during connection setup. This can help on networks that block connections by inspecting the TLS SNI hostname. It is an application-layer proxy, not a VPN.

## Install

Download `helloshard-linux_1.2.1+linux12_all.deb` from [Releases](https://github.com/SpiderX09/helloshard-linux/releases/latest), then install it:

```sh
sudo apt install "$HOME/Downloads/helloshard-linux_1.2.1+linux12_all.deb"
```

Open **HelloShard** from the Applications menu. Press **Start proxy** to enable the proxy for your GNOME session, then **Stop proxy** to restore the previous settings. Remove the app with:

```sh
sudo apt purge helloshard-linux
```

Installing the new package replaces the old `sniper-linux` package and keeps its saved preferences and proxy recovery state.

## What it does

- Sets the current user's GNOME HTTP and HTTPS proxy to HelloShard while it is running.
- Restores the previous proxy values when stopped, and can recover them after an interrupted session.
- Uses DNS-over-HTTPS by default. You can enter a custom DoH endpoint, such as a NextDNS profile URL.
- Automatically saves your settings for the next launch.
- Includes a one-click desktop launcher and needs no root access to run.

For compatibility with existing installations, saved settings and proxy recovery data remain under `~/.config/sniper/` and `~/.local/state/sniper/`.

## Requirements and limits

The package targets Ubuntu 26.04.1 LTS with GNOME on 64-bit Intel/AMD. Other distributions and desktop environments have not been tested.

HelloShard does not hide your IP address or encrypt general internet traffic. It only handles traffic from applications that use the GNOME system proxy; some apps use their own proxy settings, and HTTP/3 traffic does not pass through this proxy. Results depend on the network and filtering method. See [README-LINUX.md](README-LINUX.md) for details and troubleshooting.

## Run or build from source

Requirements: Python 3, Tkinter, GNOME `gsettings`, and an active GNOME desktop session.

```sh
python3 src/run_helloshard.py
bash packaging/build-deb.sh
```

## Credit

HelloShard's proxy engine builds on the Python code and work of [Reuzola's SNIper project](https://github.com/Reuzola/SNIper). The original project and this Linux port are released under the MIT License; see [LICENSE](LICENSE).
