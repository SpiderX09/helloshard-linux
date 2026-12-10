<div align="center">

<img src="packaging/sniper.png" alt="SNIper icon" width="112">

# SNIper for Linux

**A small GNOME desktop app for working around some SNI-based website blocks.**

[Download for Ubuntu](https://github.com/SpiderX09/SNIper-Linux/releases/latest) · [How it works and limitations](README-LINUX.md) · [Upstream project](https://github.com/Reuzola/SNIper)

</div>

SNIper runs a local proxy on your computer and splits the TLS ClientHello into smaller pieces. This can help on networks that block connections by inspecting the TLS SNI hostname. It is an application-layer proxy, not a VPN.

## Install

Download `sniper-linux_1.2.1+linux10_all.deb` from [Releases](https://github.com/SpiderX09/SNIper-Linux/releases/latest), then install it:

```sh
sudo apt install "$HOME/Downloads/sniper-linux_1.2.1+linux10_all.deb"
```

Open **SNIper** from the Applications menu. Press **Start** to enable the proxy for your GNOME session, then **Stop** to restore the previous settings. Remove it with:

```sh
sudo apt remove sniper-linux
```

## What it does

- Sets the current user's GNOME HTTP and HTTPS proxy to SNIper while it is running.
- Restores the previous proxy values when stopped, and can recover them after an interrupted session.
- Uses DNS-over-HTTPS by default. You can enter a custom DoH endpoint, such as a NextDNS profile URL.
- Automatically saves your settings for the next launch.
- Includes a one-click desktop launcher and needs no root access to run.

Settings, including the custom DoH endpoint, are saved for your user under `~/.config/sniper/`. When a custom resolver is selected, SNIper uses it exclusively for target lookups rather than silently switching to another resolver if a lookup fails.

## Requirements and limits

The package targets Ubuntu 26.04.1 LTS with GNOME on 64-bit Intel/AMD. Other distributions and desktop environments have not been tested.

SNIper does not hide your IP address or encrypt general internet traffic. It only handles traffic from applications that use the GNOME system proxy; some apps use their own proxy settings, and HTTP/3 traffic does not pass through this proxy. Results depend on the network and filtering method. See [README-LINUX.md](README-LINUX.md) for details and troubleshooting.

## Run or build from source

Requirements: Python 3, Tkinter, GNOME `gsettings`, and an active GNOME desktop session.

```sh
python3 src/run_sniper.py
bash packaging/build-deb.sh
```

## Credit

This Linux port builds on the Python proxy engine and work of [Reuzola's SNIper project](https://github.com/Reuzola/SNIper). The original project and this port are released under the MIT License; see [LICENSE](LICENSE).
