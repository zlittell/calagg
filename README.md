# CalAgg

Calendar Aggregator: shows the whole family's calendars on one page, made for a
Raspberry Pi and a monitor on the kitchen wall. It is view only.

- `backend/`: Python. Downloads each calendar's iCal link on a timer, expands
  repeating events, merges duplicates and serves `/api/calendar`.
- `frontend/`: React and TypeScript, built with Vite. The back end serves the
  built page, so the finished display doesn't need Node.

If a download fails, the last good copy stays on screen and the calendar is
marked as old after an hour. Copies are kept in `cache/`, so this also works
after a restart.

## Using the display

Tap a day to see it in the side panel. To go back to today and tomorrow, use the
button there, tap the day again, tap outside the calendar grid or press Escape.
It also goes back by itself after two minutes. The Month and Week tabs are at the
bottom right, and the last one used is remembered.

Tap a calendar's name at the bottom to hide or show its events. Each browser
remembers its own choice, so hiding one on your phone doesn't change the wall.

## Set up

    python3 -m venv .venv        # Debian/Ubuntu may need: sudo apt install python3-venv
    .venv/bin/pip install -r backend/requirements-dev.txt
    (cd frontend && npm ci && npm run build)

## Run

    cd backend
    ../.venv/bin/python -m calagg --demo    # made-up events
    ../.venv/bin/python -m calagg           # your calendars, from config.toml

Open http://127.0.0.1:8000. If it runs on another machine, forward the port first:
`ssh -L 8000:127.0.0.1:8000 <host>`.

For front-end work, keep the back end running and use `npm run dev` in
`frontend/`, which reloads as you edit (port 5173).

Tests: `cd backend && ../.venv/bin/python -m pytest`

## Add your calendars

Open the **Settings** tab, or edit `config.toml` by hand. Both change the same
file. Comments are kept, and edits to the file are picked up within a few seconds
(only `host` and `port` need a restart). For a hand-written start:

    cp config.example.toml config.toml && chmod 600 config.toml

- **iCloud**: sign in from Settings with an app-specific password made at
  account.apple.com. The calendars stay private, and access can be cancelled there.
  Repeat for each person: there is no limit on the number of accounts.
- **Google**: use the calendar's "Secret address in iCal format". This also leaves
  the calendar private. Don't use the public address.
- **Outlook**: publish the calendar and use its ICS link. Anyone with the link can
  read it, and a work account's administrator may block this.
- **Others**: any `.ics` or `webcal://` link.

`config.toml` holds the links and app-specific passwords as plain text, readable
only by the user that runs CalAgg. **Treat it like a password.** It is ignored by
git, as is `cache/`. Saved links and passwords are never sent back to the browser.

## Home Assistant

In Settings, enter the address (such as `http://10.0.0.7:8123`) and a long-lived
access token, then choose devices. A Home tab then appears with a tile for each.
Create the token as a separate Home Assistant user that isn't an administrator.
A token can do whatever its user can, and it is stored in `config.toml`.

Lights, switches, fans, scenes, scripts and thermostats can be controlled. Locks,
garage doors and alarms only show their status. A scene, script or switch can still
operate a lock or garage door if you set it up that way, so choose those with care.

## Security

CalAgg itself has no login: anyone who can open the page can change its settings.

Changes appear after the provider updates its link and CalAgg next downloads it.
Some providers, Outlook especially, can take hours to update theirs.

## Releases

Everything is built on this machine; no registry or online service is involved.

    scripts/release 0.2.0             # run the tests, set the version, commit, tag
    scripts/package                   # build the image, save dist/calagg-0.2.0.tar.gz
    scripts/package --to root@tower   # the same, and load it on Unraid over SSH

`scripts/package` builds from the Git tag, so an image always matches its version.

The image installs the exact versions in `backend/requirements.lock`. After changing
`requirements.txt`, update the lock from a virtual environment without the test tools.

## Docker

    docker run -d --name calagg --user "$(id -u):$(id -g)" \
      -p 8000:8000 -v /path/to/appdata:/config calagg:latest

`/config` holds `config.toml` and `cache/`. The container runs as 99:100 unless told
otherwise, and that user must own the folder.

## Unraid

First install:

1. Load the image with `scripts/package --to root@<server>`. Without SSH, copy the
   file from `dist/` to the server and run `docker load -i calagg-<version>.tar.gz`
   in its terminal.
2. Copy the template: `scp unraid/my-CalAgg.xml
   root@<server>:/boot/config/plugins/dockerMan/templates-user/`
3. In Unraid: Docker, Add Container, choose CalAgg under Template, Apply.

To keep existing settings, copy `config.toml` into `/mnt/user/appdata/calagg/` and
run `chown 99:100` and `chmod 600` on it.

To update, run step 1 again, then edit the container and press Apply. To go back,
change Repository from `calagg:latest` to an older version such as `calagg:0.1.0`.
Unraid can't check for updates, since the image isn't on a registry.
