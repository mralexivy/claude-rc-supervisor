# Fixed-folder mode (three LaunchAgents)

The original mode: one folder, three LaunchAgents (remote-control, watchdog, updater). Most people want the simpler [supervisor mode](../README.md). Do not run both for the same folder.

## What goes wrong without it

| Situation | What `claude remote-control` does | What you see |
|---|---|---|
| Offline for 10+ minutes (Wi‑Fi drop, captive portal, laptop in a bag) | Gives up, **deletes its environment**, exits with code 0 | Every session: "Can't reach …" forever |
| Supervised with `KeepAlive {SuccessfulExit=false}` | Not restarted after that clean exit | Machine gone until you log in |
| Restarted while its resume pointer is older than 4 hours | Discards the pointer, registers a **new** environment | Sessions orphaned; machine listed twice |
| Restarted with `launchctl kickstart -k` | New process can start before the old one lets go → new environment | Same as above |
| New Claude Code release installed | Keeps running the old binary until restarted | New models/features never show up |
| Restarted on a new Claude Code version while the project is in a protected folder (`~/Documents`, `~/Desktop`, …) | macOS sees each version (`…/versions/<v>`) as a new program and asks for folder access again; remote control waits on the dialog | Nothing runs (scheduled checks too) until someone clicks Allow, e.g. all night |
| Restarted within ~3 minutes of the previous bridge for that folder stopping, onto any *other* environment (including a brand-new one) | Server refuses it (HTTP 409 "This folder is already served…"); rc exits after ~1 min and is retried | Machine offline for ~3 minutes |

## What it installs

Three LaunchAgents, per user:

- **remote-control** — `claude remote-control` itself, in the folder you choose,
  restarted on every exit (optionally with a debug log).
- **watchdog** — every 20 s:
  - *freezes* every remote-control process while the network is down (so none of
    them reaches the 10‑minute give-up) and resumes them when it is back;
  - keeps the resume pointer younger than the 4‑hour limit, however long remote
    control is stuck, offline or waiting for a login;
  - if remote control comes back on a new environment anyway, restores the old
    one (retrying through the server's ~3‑minute refusal) and removes the extra one;
  - reattaches any session that ended up detached, using its own
    `claude remote-control --session-id` process from a folder you already trust;
  - merges those back under the main process once everything has been idle for
    15 minutes.
- **updater** — every 30 min runs `claude update`; when a new version is installed
  and every session has been idle for 10 minutes, restarts remote control with a
  plain SIGTERM (which keeps the environment) and verifies the result. It only
  restarts between 08:00 and 22:59 local time (`RESTART_HOURS=8-22` in the
  config), so a macOS dialog never waits unseen overnight.

Remote control runs from a fixed path, `~/.local/share/claude-rc-keepalive/claude`:
a hard link to the current version that the updater moves before each restart.
macOS ties folder permissions to that path, so it asks once instead of after
every update.

Plus a few commands: `claude-rc-status`, `claude-rc-consolidate`, `claude-rc-deregister`.

## Requirements

- macOS (launchd). Linux/systemd is not supported yet.
- Fixed-folder mode: the **native** Claude Code install (`~/.local/bin/claude` → `~/.local/share/claude/versions/…`). Supervisor mode also supports Homebrew Cask and npm installs.
- Command Line Tools (for `python3`): `xcode-select --install`.
- The folder you want to serve must be trusted: run `claude` there once.
- Remote Control enabled once interactively: run `claude remote-control` in a
  terminal, answer `y`, then stop it. A background service cannot answer that prompt.
- Stop any other `claude remote-control` you run for that folder (terminal,
  `screen`, your own LaunchAgent).

## Install

With Homebrew:

```sh
brew install mralexivy/tap/claude-rc-supervisor
claude-rc-keepalive install --dir ~/code     # the folder new sessions start in
```

Or from a clone:

```sh
git clone https://github.com/mralexivy/claude-rc-supervisor
cd claude-rc-supervisor
./install.sh --dir ~/code
```

After `brew upgrade` (or pulling an update), run the install command again to switch the running
services to the new version. It leaves remote control itself
running when its settings haven't changed, so sessions are not interrupted.

`--dry-run` shows the generated LaunchAgents without installing anything.
`--prefix com.example.claude-rc` changes the launchd labels.
`--debug-log` also keeps Claude Code's remote-control debug log (see
[Security and privacy](#security-and-privacy) before turning it on).
`--chrome` gives remote-control sessions Claude in Chrome. Sessions that
remote control spawns don't follow the machine's `/chrome` "Enabled by default"
setting, so this is the only way to get browser tools there. It loads the
browser tools into every session, which costs some context.

The first start after installing may show one macOS dialog asking whether
"claude" may access the folder (for example Documents). Click Allow; it isn't
asked again after updates.

Check it any time:

```sh
claude-rc-keepalive status       # or claude-rc-status
```

Uninstall with `claude-rc-keepalive uninstall` (or `./uninstall.sh`) (add `--purge` to delete config, state and logs).
Uninstalling stops remote control with SIGTERM, so its environment is kept and a
later reinstall reconnects the same sessions.

## Things worth knowing

- **Captive portals.** Don't let a VPN override DNS on a laptop that joins
  captive-portal Wi‑Fi (coffee shops, hotels): the portal page never loads and
  the Mac has no internet until you switch the VPN off. With Tailscale, run
  `tailscale set --accept-dns=false` and leave "Override DNS servers" off.
- **FileVault.** After a reboot nothing starts until someone logs in at the Mac.
  Sessions survive the wait (the watchdog keeps the pointer valid once it runs),
  but you can't reach the Mac until then. `sudo fdesetup authrestart` avoids it
  for planned reboots.
- **Restarts interrupt a running turn.** That's why the updater waits for idle.
- **`!command` from the phone app is not executed**; it arrives as plain text.

## Troubleshooting

- `claude-rc-status` first. Logs are in `~/Library/Logs/claude-rc-keepalive/`.
  To see *why* remote control picked an environment, reinstall with `--debug-log`.
- The machine is listed twice and the watchdog hasn't merged it yet (it waits for
  15 idle minutes): run `claude-rc-consolidate` in Terminal.
- A stale extra entry with nothing on it: `claude-rc-deregister env_…`.

## Security and privacy

- Everything runs as your user; nothing needs `sudo`. Only your own processes
  are ever stopped, frozen or restarted.
- Nothing is sent anywhere except what `claude remote-control` itself sends; the
  watchdog only makes a plain HTTPS request to `api.anthropic.com` to see
  whether the network is up.
- State and logs are created private to your user (`umask 077`, folders `700`).
- The watchdog never edits Claude Code's settings. It reads `~/.claude.json`
  to find folders you already trusted, and only starts helper
  `claude remote-control` processes in ones **without** project-level Claude
  config (`.claude/settings*.json`, `.mcp.json`), so no project's hooks or MCP
  servers start in the background. Set `REATTACH_DIRS="/path/a /path/b"` in
  `~/.config/claude-rc-keepalive/config` to choose them yourself.
- `--debug-log` makes Claude Code write a debug log that includes **your
  conversation text** (Claude Code redacts its own tokens). It stays in your
  private log folder and is capped at 20 MB, but never paste it into an issue
  unedited — share `claude-rc-status` output and the `bridge:init` /
  `bridge:pointer` lines instead.
- Deregistering an environment archives the sessions still on it. The tools
  only do that for environments that never held a real conversation, and
  `claude-rc-consolidate` asks first.

## Testing (fixed-folder mode)

`tests/security` runs offline checks: hostile folder names (quotes, `&`, XML,
`$(...)`) can't break the LaunchAgents or execute anything, files are private,
folders with project config are never used as helpers, and the repository holds
no tokens or IDs.

`tests/fault-stale-pointer` reproduces the "came back on a new environment"
failure on purpose (ages the pointer past 4 hours and restarts remote control)
and checks that the watchdog restores the old environment and removes the extra
one by itself. It interrupts sessions for ~5 minutes.

## Tested with

| Claude Code | macOS | Result |
|---|---|---|
| 2.1.272 – 2.1.304 | 26.x, 27.0 (Apple silicon) | fixed-folder mode: outages, updates, restarts, split/merge — see CHANGELOG |
| 2.1.323 (Homebrew Cask) | macOS 27 (Apple silicon) | supervisor mode: **simulated tests only**; real-device acceptance test pending |

If a Claude Code release breaks it, please open an issue with
`claude-rc-status` output and the `bridge:` lines from the debug log (never
the whole log: it contains conversation text).
