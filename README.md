# claude-rc-supervisor

Keep your `claude rc` / `claude remote-control` servers running on a Mac so the
sessions you drive from the Claude app (iPhone, claude.ai/code) **stay attached**,
through network drops, closed terminals, crashes, Claude Code updates and reboots.
Without help, a background Remote Control server loses its sessions in a few common
situations and the app shows *"Can't reach MacBook"* or *"Remote Control
disconnected"* forever, or lists the machine twice.

**Supervisor mode** is one LaunchAgent that supervises every `claude rc` you start
normally, in any project. The older **[fixed-folder mode](#fixed-folder-mode-three-launchagents)**
(three LaunchAgents for one folder) is still included. Based on the MIT-licensed
`claude-rc-keepalive` by VTAkbay; see [License](#license).

> **Status: unofficial stopgap, not affiliated with or endorsed by Anthropic.**
> It relies on how Claude Code's remote control behaves (files, timeouts, server
> responses), as described in the
> [Remote Control docs](https://code.claude.com/docs/en/remote-control) and shown in
> Claude Code's own logs. Parts of that are not a stable interface, so any Claude
> Code release can change it. See [Tested with](#tested-with).

## Supervisor mode: keep every `claude rc` you start alive, in any project

### Requirements

- macOS, and Claude Code installed (native, Homebrew Cask or npm).
- Command Line Tools for `python3`: `xcode-select --install` (install checks this).
- Remote Control enabled once: run `claude remote-control` in a terminal, answer `y`,
  then stop it. A background service cannot answer that prompt.
- Each project folder trusted once: run `claude` there and accept the prompt.

### Quick start

```sh
brew install mralexivy/tap/claude-rc-supervisor
claude-rc-supervisor install            # starts the daemon, puts the shim first on PATH (zsh + bash)
exec $SHELL -l                          # or open a new terminal
claude rc --chrome --name "Reelstrip"   # use claude exactly as before, in any project
claude-rc-supervisor list               # what is supervised
```

Undo it any time with `claude-rc-supervisor uninstall` (servers keep running).
After `brew upgrade claude-rc-supervisor`, run `claude-rc-supervisor install` again to
load the new version (running servers are not interrupted). Without Homebrew:
`git clone https://github.com/mralexivy/claude-rc-supervisor && cd claude-rc-supervisor && ./claude-rc-supervisor install`.

One LaunchAgent watches every `claude rc` / `claude remote-control` you launch the
normal way, with your own options, in any folder. It works with the native
installer, Homebrew Cask (`/opt/homebrew/bin/claude`, which survives upgrades) and
npm installs. It is an alternative to the three fixed-folder agents below: don't
run both for the same folder.

### Why there is a small launcher shim

A background daemon cannot adopt another process's terminal, and it cannot tell
from the outside *why* a process ended. `claude rc` exits with status 0 both when
you press `q`/Ctrl-C (raw-mode UI) and when it "gives up" after an outage, and
closing Terminal kills it with SIGHUP. So `claude` is wrapped by a ~100-line shim
that sits first on your `PATH`:

- anything that is not `claude rc ...` / `claude remote-control ...` is `exec`'d
  straight to the real `claude` (no change in behaviour);
- for `rc` it runs the real `claude` on your terminal exactly as before, records
  its executable, **exact argument array**, folder and environment (a private
  allowlist, mode 0600), and, when it ends, records *why*: your Ctrl-C, terminal
  closed, crash, or exit code.

Servers started **without** the shim (for example a terminal that predates the
install) are still discovered and supervised, with one difference: when such a
process vanishes the daemon cannot know whether you closed it, so it only
restarts it if it had itself observed a network outage that explains a give-up.
Otherwise it is listed as stopped. Nothing is ever started through a shell
string; every launch is an argv list.

### Commands

```sh
claude-rc-supervisor install                # start, and put the shim on PATH (see Quick start)
claude-rc-supervisor list             # status: state, pid, retries, notes, log path per project
claude-rc-supervisor list --json
claude-rc-supervisor logs -f travel-app     # recovered servers log here
claude-rc-supervisor stop travel-app        # persists across daemon restarts and reboots
claude-rc-supervisor restart travel-app     # bring back a stopped/blocked one now
claude-rc-supervisor uninstall [--purge]    # servers keep running; --purge deletes state/logs
```

After install, `claude-rc-supervisor` is on your PATH (it lives next to the shim).
`<project>` is the folder path, its name (`travel-app`) or the id shown by `list`.
`install` appends a small marked block (`# >>> claude-rc-keepalive shim >>>`) to
`~/.zshrc` and to your existing bash files (`~/.bash_profile`, `~/.bashrc`; it
creates `~/.bash_profile` only if you have neither), once, leaving the rest of the
file alone; `uninstall` removes exactly that block. `.zshrc` is used instead of
`.zshenv` because macOS login shells (Homebrew's `shellenv`) would otherwise put
`/opt/homebrew/bin` ahead of the shim. Use `install --no-shell` to skip it and put
`~/.local/share/claude-rc-keepalive/shim` first on PATH yourself. Other shells
(fish, ...) are not edited. `install --dry-run` prints the LaunchAgent and the
block without changing anything.

### What it does

| Situation | Behaviour |
|---|---|
| Network down | Servers are frozen (SIGSTOP) so rc never reaches its 10-minute give-up, then resumed. |
| Server exited: terminal closed, crash, non-zero exit | Relaunched **detached** (it survives Terminal closing and daemon restarts) with the *same* executable, argv, folder, environment. Capped exponential backoff with jitter (5 s doubling to 5 min, `CRK_BACKOFF_BASE/CAP`), retried indefinitely, state persisted. |
| Exit 0 | Treated as the give-up path only if a network outage ≥ 8 min ended within 15 min before it; otherwise as *you* closing it: it stays closed. |
| You press Ctrl-C / `stop` | Persisted as stopped. Not restarted by the daemon, by a daemon restart, or after reboot. A new `claude rc` in that folder, or `restart`, is the only way back. |
| Process alive, HTTPS fine, bridge dead | Restarted (SIGTERM keeps the environment) when its `bridge-pointer.json` has not been refreshed for 2 h, the network is up and no session is busy. See *What cannot be detected*. |
| Recovered on a different environment | Reported as `ORIGINAL ENVIRONMENT NOT RESTORED` in `list`. It is never called recovered. The pointer is restored from a snapshot before every relaunch. |
| Credentials expired / session gone | Retries stop; `list` shows `NEEDS ATTENTION` and the message. Fix it, then `restart`. |
| Second server for a folder | The shim refuses (`already serves …`); per-project file locks and a single-daemon lock prevent duplicates. |

Files: state in `~/.local/share/claude-rc-keepalive/sup/` (0700/0600), logs in
`~/Library/Logs/claude-rc-keepalive/supervised/`.

### What cannot be detected

These are limits of what the CLI exposes (Claude Code 2.1.323), not oversights:

1. **Bridge dead while the pointer is still refreshed.** The CLI has no health file
   or endpoint for the bridge. The only on-disk signal is the pointer's mtime, which
   rc rewrites about hourly while it polls. A bridge that fails in any other way
   (for example the poll loop stuck but the pointer timer still ticking) is not seen.
   Detection also takes up to ~2 h. `--debug-file` has finer `[bridge:poll]` lines
   but records conversation text, so it is not used.
2. **"Give up" vs. you quitting.** Both exit 0. Told apart only by an outage the
   daemon itself saw. If the daemon was not running during the outage (Mac asleep,
   daemon stopped) a give-up looks like a deliberate close: the server stays
   closed and `list` says why.
3. **Unshimmed servers.** `kill -9`, a crash, or `q` look the same from outside.
4. **Credential/session-gone detection** matches known message text in the log of a
   *recovered* server; the first, terminal-attached run's output is not captured.
5. **Original chat after a lost environment.** The server decides; the daemon only
   restores the pointer and reports whether it worked.
6. **Sleep.** A sleeping Mac runs nothing. A locked screen is fine (a LaunchAgent
   keeps running); lid-close/sleep is not.

### Supervisor tests

```sh
tests/supervisor        # SIMULATED, ~3 min, touches nothing real (also: tests/security)
```

`tests/supervisor` drives the real daemon, shim, runner, file locks, signals,
process groups and a pty against a fake `claude` (`tests/fixtures/claude`) in a temp
folder. It **does not use the real CLI, the network, or a device**.

| Scenario | Simulated test | Real CLI / real iPhone |
|---|---|---|
| Discovery of an unshimmed server, exact argv | pass | argv/cwd capture of a live `claude rc --chrome --name Reelstrip` verified read-only (sysctl) |
| Exact option/env/cwd preservation, hostile characters, two projects | pass | not run |
| Repeated outages, capped backoff, same environment | pass | not run |
| Freeze during outage; give-up exit recovered | pass | not run |
| Clean exit stays closed | pass | not run |
| Live process, dead bridge (pointer stops refreshing) vs. healthy idle vs. busy | pass | healthy idle pointer observed refreshing on a real 5 h session; a real dead bridge was **not** reproduced |
| Terminal closed (pty hangup) → detached relaunch | pass | not run |
| Ctrl-C / `stop` persists across daemon restart | pass | not run |
| Credentials refused; new environment | pass (fake messages) | not run |
| Locked screen | LaunchAgent properties only | **not run** |

### Manual acceptance test (real device, ~10 min)

1. `./claude-rc-supervisor install`, open a new terminal, `cd` into a project
   that is already trusted, run `claude rc --chrome --name "Reelstrip"`.
2. In the Claude iPhone app open that machine and send "hi"; confirm the reply.
3. Close the Terminal window. `claude-rc-supervisor list` should show the
   server `running`, source `shim`, launches 2, within about 10 s.
4. Lock the Mac (Ctrl-Cmd-Q). Turn Wi-Fi off for ~1 minute and on again (disconnect
   one); wait for `list` to be `running`; then `kill -TERM` the server pid shown by
   `list` (disconnect two). It should be relaunched.
5. From the iPhone, **in the same chat** as step 2, send "still there?" without
   touching the Mac. A reply in that chat passes. If `list` shows
   `ORIGINAL ENVIRONMENT NOT RESTORED` or the reply appears in a new chat, it failed.
6. `claude-rc-supervisor stop travel-app`; `list` shows `stopped`; lock
   and unlock, run `launchctl kickstart -k gui/$(id -u)/com.claude-rc-keepalive.supervisor`
   (daemon restart); it must still be stopped.

---

# Fixed-folder mode (three LaunchAgents)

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

## License

MIT (see [LICENSE](LICENSE)): the original `claude-rc-keepalive` © 2026 VTAkbay, supervisor mode © 2026 mralexivy.
Claude and Claude Code are trademarks of Anthropic, PBC. This is an
independent community project, not affiliated with, sponsored or endorsed by
Anthropic; the name only describes what it works with.
