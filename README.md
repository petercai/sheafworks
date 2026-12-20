# Sheafworks

<img src="assets/icon-source.svg" alt="Sheafworks logo: three steel rods bound by a yellow band" width="96">

**Every browser profile, bundled and bound.**

Sheafworks is a desktop app for your Chrome, Edge and Firefox profiles. Launch any profile in one click,
clean out the gigabytes of cache, and pack your profiles into one file that you can restore on a new
computer, still signed in.

[Download Sheafworks for Windows or macOS](https://github.com/petercai/sheafworks/releases)

![Sheafworks showing Edge, Chrome and Firefox profiles in one list, three of them ticked, with Export and Clean up in the bar below](assets/screenshots/profile-list.png)

## Getting a new computer?

Your browser holds years of setup: saved logins, open tabs, history, extensions, bookmarks, and one
profile each for work, home and side projects. Browser sync brings back some of it, one browser at a time.

With Sheafworks you tick the profiles you want, from any mix of Chrome, Edge and Firefox, and export
them to a single `.sheaf.zip` file. On the new computer, import that file. Each profile lands in the
browser you choose, with its cookies and saved passwords, so most sites still know you.

## What you can do

### Launch

**Every profile from every browser in one list**

Sheafworks finds Google Chrome (stable, beta, dev, canary and Chromium), Microsoft Edge (all channels)
and Mozilla Firefox, installed or portable. All their profiles appear in one list with their name,
picture, size on disk and when you last used them. Double-click a row, or press Enter, and that
profile opens.

- Pin the profiles you use most to a quick-launch bar.
- Put a desktop shortcut for any profile on your desktop. Its icon is the browser's logo with the
  profile's picture as a badge.
- Choose which profile a browser opens when you start it the normal way.
- Search by profile name, email or folder.

### Clean up

**Get back the space caches take, and keep your logins**

Browser profiles grow. A single Edge profile can pass 2 GB, most of it caches the browser rebuilds on
its own. Clean up shows how much each kind of data takes for the profiles you ticked, then deletes only
what you choose.

![Clean up dialog with Safe, Recommended, Maximum and Custom presets, and data grouped into Safe, You may notice, and Signs you out](assets/screenshots/clean-up.png)

| Preset | What it removes |
|---|---|
| **Safe** | Caches and other data the browser rebuilds by itself |
| **Recommended** | Safe, plus old bookmark backups |
| **Maximum** | Recommended, plus history, open tabs, form history and site settings |

Cookies, saved passwords and site storage would sign you out, so no preset ticks them. You can tick
them yourself, and Sheafworks asks again before deleting. On a 623 MB Firefox profile, Recommended
found 419 MB to free.

### Back up

**One file for all your profiles, without the cache**

Tick profiles from any browser and click **Export…**. Sheafworks writes one compressed `.sheaf.zip`
file. It leaves out caches and other data the browser rebuilds, so the file is far smaller than the
profiles: a 623 MB Firefox profile became a 357 MB archive.

![Export dialog listing Work (Edge), Personal (Chrome) and default (Firefox), each with its size on disk and its estimated size in the archive](assets/screenshots/export.png)

Export only reads your profiles and never changes them. Chrome and Edge keep their logins locked to
your Windows account, so Export asks for a passphrase and uses it to lock those logins inside the file.
Firefox logins move without one.

### Restore

**Pick where each profile goes**

On the new computer (or the same one), click **Import…** and open the file. For each profile, choose the
browser install it goes into, and whether it comes in as a new profile or replaces one you already have.
If a name is taken, the imported profile becomes "Personal (2)" instead of overwriting it.

![Import dialog matching each profile in the archive to an install on this computer: Microsoft Edge, Google Chrome and Firefox Portable](assets/screenshots/import.png)

Enter the passphrase you chose at export, and Chrome and Edge profiles come back signed in. If you
skip it, the profiles still import, and Chrome and Edge sites ask you to sign in once.

*The screens on this page come from the Sheafworks design mockups and show sample profiles.*

## Move your profiles to a new computer in four steps

1. On the old computer, close your browsers, open Sheafworks and tick the profiles you want to move.
2. Click **Export…**, choose a passphrase, and save the `.sheaf.zip` file to a USB drive or cloud folder.
3. On the new computer, install the browsers you use, then install and open Sheafworks.
4. Click **Import…**, open the file, enter the passphrase, and click **Import**.

The file holds your logins. Keep it somewhere private, and delete it once the import is done.

### What comes with you

| | Firefox | Chrome | Edge |
|---|---|---|---|
| Bookmarks, history, extensions, settings | Yes | Yes | Yes |
| Saved passwords | Yes | Yes, with your passphrase | Yes, with your passphrase |
| Cookies (staying signed in to sites) | Yes | Yes, with your passphrase | Some (see below) |
| Pins and pictures you set in Sheafworks | Yes | Yes | Yes |

Edge locks some cookies to the PC they were made on, and no tool can move those. Sheafworks tells you
how many it had to leave behind, and those sites ask you to sign in once.

On a new PC, Chrome may reset a few protected settings of an imported profile, such as start-up pages
and the default search engine. Set them again once.

## More features

- **Portable browsers.** Click **Add portable browser** and pick the folder of a portable Chrome,
  Edge or Firefox (PortableApps.com builds included). Its profiles show up with the rest, and never mix
  with your installed browser's.
- **Firefox Portable and installed Firefox together.** See profiles from both places under one install,
  and move a profile from one to the other.
- **Rename and set a picture.** Give any profile a new name or your own picture or logo (F2).
- **Delete safely.** Deleted profiles go to the Recycle Bin or Trash, so you can get them back.
- **Sizes at a glance.** Each profile's size on disk, plus the total for what's on screen.
- **Light, dark or system appearance.**

## Keyboard shortcuts

| Action | macOS | Windows / Linux |
|--------|-------|-----------------|
| Launch selected profile | Enter | Enter |
| Refresh profiles | Cmd+R | Ctrl+R |
| New profile | Cmd+N | Ctrl+N |
| Search | Cmd+F | Ctrl+F |
| Pin or unpin selected | Cmd+P | Ctrl+P |
| Edit name and picture | F2 | F2 |
| Delete selected | Delete | Delete |
| Tick or untick selected | Space | Space |
| Tick every profile shown | Cmd+A | Ctrl+A |
| Clear ticks | Esc | Esc |

## Questions

**Do I need to close my browser first?**
Yes, for anything that changes a profile: export, import, clean up, rename and delete. Launching works
any time. If a browser is open, Sheafworks skips its profiles and tells you, and goes ahead with the
rest.

**Can Sheafworks damage my profiles?**
Export opens your profiles read-only and writes nothing next to them. Clean up deletes only the
categories you tick, and asks a second time before anything that signs you out. Delete moves the
folder to the Recycle Bin or Trash. If an import fails partway, Sheafworks removes the half-imported
profile, and when replacing a profile it puts the old one back.

**Which systems does it run on?**
Windows and macOS have ready-to-run apps: `Sheafworks.exe` and `Sheafworks.app`. Sheafworks also runs
on Linux; see [Run from source](#run-from-source).

**A new Chrome or Edge profile isn't in the list. Why?**
Click **Refresh** (Ctrl+R / Cmd+R) after creating a profile in the browser.

**Where are my Sheafworks settings and log?**
In `%APPDATA%\Sheafworks` on Windows, `~/Library/Application Support/Sheafworks` on macOS and
`~/.config/sheafworks` on Linux. The log file, `sheafworks.log`, is in the same folder; attach it if
you report a problem.

## Run from source

You need [uv](https://docs.astral.sh/uv/), which installs the right Python for you.

```bash
uv sync
uv run python packaging/generate_icons.py
uv run python -m sheafworks
```

To build `Sheafworks.exe`, `Sheafworks.app` or a Linux binary, see [packaging/README.md](packaging/README.md).
Design and implementation notes for each feature are in [docs/](docs/).

## License

MIT
