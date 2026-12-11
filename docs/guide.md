# HelloShard guide

## Using it

Press the power button to turn the proxy on, and press it again to turn it off. Closing the window while it is on asks whether to stop it or keep it running in the background. Open HelloShard again to get the window back.

| Shortcut | Action |
| --- | --- |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | Turn the proxy on or off |
| <kbd>Ctrl</kbd>+<kbd>F</kbd> | Search activity |
| <kbd>Alt</kbd>+<kbd>1</kbd> / <kbd>2</kbd> / <kbd>3</kbd> | Home / Activity / Settings |
| <kbd>Ctrl</kbd>+<kbd>W</kbd> | Close the window |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Stop the proxy and quit |

## Settings

| Setting | Default | When to change it |
| --- | --- | --- |
| Fragment size | 2 bytes | Try 1 if sites stay blocked, or 4 to 8 if pages load slowly. |
| Port | 8881 | Only if another app already uses it. |
| Secure DNS | On | Turn it off to use your system's DNS. |
| Allow ordinary DNS as a backup | Off | If sites stop loading because your network blocks secure DNS. Your network can then read and alter lookups. |
| Custom resolver URL | Empty | To use your own DNS-over-HTTPS service, such as `https://dns.nextdns.io/your-profile-id`. |
| Turn on at login | Off | To start the proxy in the background when you log in. |
| Check for updates | On | Turn it off to stop the daily request to GitHub for the latest version number. |
| Detailed activity | Off | When tracking down a problem. |

You can change settings while the proxy is on. HelloShard offers to restart it when a change needs that.

### How names are looked up

With secure DNS on, HelloShard tries its built-in DNS-over-HTTPS servers in turn. If all of them fail, the site does not load. It uses ordinary DNS, which your network can read and alter, only if you turn on **Allow ordinary DNS as a backup**.

Your network can still see the IP addresses you connect to.

A **custom resolver** is used on its own. If it fails, the lookup fails rather than fall back to another service. Finding the resolver itself uses your system's DNS.

Names that only your computer or network knows use your system's DNS instead: anything in `/etc/hosts`, single-word names, and endings such as `.local` and `.lan`.

## Limits

- **It is not a VPN.** It does not hide your IP address or add encryption.
- **It will not beat every filter.** It helps against filters that read the site name from the first packets. It does not help when a site's IP address is blocked, or when the filter reassembles the pieces.
- **Only apps that use the GNOME proxy settings are covered.** Some apps ignore them or have their own.
- **HTTP/3 traffic does not pass through it.**
- **Only Ubuntu 24.04 and 26.04 with GNOME are tested.** Avoid it where an administrator manages your proxy settings.

Rules about getting around network filters differ by place and by network. Check the ones that apply to you.

## Troubleshooting

**A site is still blocked.** Set the fragment size to 1, then restart the proxy and the browser. If it stays blocked, the network is probably using a method HelloShard cannot get past.

**"Secure DNS cannot be reached."** Check that you are online. If other apps work, your network is blocking secure DNS. Try a custom resolver, or allow ordinary DNS as a backup if you accept that your network can read and alter lookups.

**"Port is already in use."** Choose another port in Settings, such as 8882.

**"The system proxy was changed outside HelloShard."** Another app, often a VPN or a second proxy, took over. Press **Use HelloShard** to take it back.

**No internet after something went wrong.** Open HelloShard, which repairs leftover settings as it starts. You can also turn the proxy off in **Settings → Network → Proxy**.

## What it changes on your computer

While on, HelloShard sets your user's GNOME HTTP and HTTPS proxy to its own address. It first records the old values, and later puts back each one that nothing else has changed since. That happens when you turn it off, quit, or log out.

The package also adds a login task that restores the old values after a crash or power loss. It does nothing otherwise.

| Location | Contents |
| --- | --- |
| `~/.config/sniper/` | Your settings |
| `~/.config/autostart/` | The login entry, if **Turn on at login** is on |
| `~/.local/state/sniper/` | Proxy values to restore |

The folder names come from the app's earlier name. They stay the same so that upgrades keep your settings.

## Source layout

| Path | Purpose |
| --- | --- |
| `src/helloshard/ui.py`, `style.css` | The GTK interface |
| `src/helloshard/app.py` | Startup and command-line options |
| `src/helloshard/server.py` | The listening server and session lifecycle |
| `src/helloshard/proxy.py` | One connection: parsing, fragmenting, relaying |
| `src/helloshard/dns.py` | Name lookups and caching |
| `src/helloshard/autostart.py`, `updates.py`, `diagnostics.py` | Turn on at login, update check, bug report details |
| `src/helloshard/linuxproxy.py` | Reading and restoring GNOME proxy settings |
| `packaging/` | The Debian package and icons |
| `tests/` | Automated tests |

## Making a release

1. Set the new version in `src/helloshard/__init__.py`, `packaging/debian/control`, the README's install steps and `CHANGELOG.md`.
2. Once the change is on `main` and its tests pass, push a tag: `git tag v2.0.0 && git push origin v2.0.0`.

GitHub then tests it, builds the package and publishes the release.
