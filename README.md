<p align="center">
  <img src="docs/readme/banner.svg" alt="claude-rc-supervisor: keep every Claude Remote Control server attached" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-22d3ee"></a>
  <img alt="Version 0.2.1" src="https://img.shields.io/badge/version-0.2.1-a78bfa">
  <img alt="macOS" src="https://img.shields.io/badge/platform-macOS-38bdf8">
  <img alt="Homebrew" src="https://img.shields.io/badge/brew-mralexivy%2Ftap-fbbf24">
  <img alt="13 simulated tests passing" src="https://img.shields.io/badge/simulated%20tests-13%20passing-34d399">
  <img alt="Inspected against Claude Code 2.1.323" src="https://img.shields.io/badge/Claude%20Code-2.1.323%20inspected-8b5cf6">
</p>

<p align="center">
  <a href="#install"><b>Install</b></a> ·
  <a href="#why-we-built-it"><b>Why</b></a> ·
  <a href="#how-it-protects-you"><b>Protection</b></a> ·
  <a href="#commands"><b>Commands</b></a> ·
  <a href="#what-it-cannot-detect"><b>Limits</b></a> ·
  <a href="#tested"><b>Tested</b></a> ·
  <a href="docs/fixed-folder-mode.md"><b>Fixed-folder mode</b></a>
</p>

# claude-rc-supervisor

**Keeps your `claude rc` servers alive on a Mac, so the Claude app on your phone can always reach them.**

Start `claude rc` the way you always do, in any project. If the terminal closes, the network drops, or the server crashes, it comes back on its own, with the same options, in the same folder. If you stop it on purpose, it stays stopped.

<sub>Unofficial community project. Not affiliated with or endorsed by Anthropic.</sub>

## Install

```sh
brew install mralexivy/tap/claude-rc-supervisor
claude-rc-supervisor install     # starts the daemon, puts a small shim first on PATH (zsh + bash)
exec $SHELL -l                   # or open a new terminal
```

That is all. Keep typing `claude rc --chrome --name "Reelstrip"` exactly as before.

**Needs:** macOS, Claude Code (native, Homebrew Cask or npm), Command Line Tools (`xcode-select --install`), Remote Control enabled once (run `claude remote-control`, answer `y`, stop it), and each project folder trusted once (run `claude` there). `install` checks the Command Line Tools and that Claude Code is found, and reminds you about the two one-time steps.

<p align="center">
  <img src="docs/readme/demo.gif" alt="Animated overview: Remote Control drops, install in three commands, what protects you" width="100%">
  <br><sub>The whole idea in 28 seconds. <a href="https://github.com/mralexivy/claude-rc-supervisor/releases/download/v0.2.1/claude-rc-supervisor-demo.mp4">MP4</a> · source: <a href="video/">video/</a> (Remotion).</sub>
</p>

<table>
<tr>
<td width="33%" valign="top"><b>Nothing new to learn.</b><br>Your own command, options and project folders. No config file. One install command, one uninstall command.</td>
<td width="33%" valign="top"><b>Never restarts what you closed.</b><br>Ctrl-C and <code>stop</code> are remembered across daemon restarts and reboots. Recovery only happens when something broke.</td>
<td width="33%" valign="top"><b>Honest about failure.</b><br>Lost environment or expired login? It says so. It never calls a brand-new chat "recovered".</td>
</tr>
</table>

## Why we built it

A background `claude remote-control` loses your sessions in a few ordinary situations. The phone then shows *"Can't reach MacBook"* or *"Remote Control disconnected"*, or lists your Mac twice.

| What happens | What you see | What this does |
|---|---|---|
| You close the Terminal window | Server killed, phone cannot reach it | Relaunches it in the background, same options |
| Wi-Fi is out for 10+ minutes | Server gives up, **deletes its environment**, exits 0 | Freezes it during the outage so it never gives up |
| The server crashes or exits with an error | Offline until you notice | Retries with backoff, indefinitely |
| It restarts after more than 4 hours | New environment; old chats orphaned | Keeps the environment pointer fresh and restores it |
| It comes back on a *different* environment | Chats from before are gone | Says so in `list`; never claims it recovered |
| Login expired, session gone | Retry loops forever | Stops retrying and shows `NEEDS ATTENTION` |

## How it protects you

One LaunchAgent plus a small `claude` shim. The shim runs the real `claude` unchanged, and records the exact argument list, folder and a private allowlist of environment variables (mode `0600`), and *why* the server ended: your Ctrl-C, terminal closed, crash, or exit code. A background daemon cannot learn that from outside, and `claude rc` exits 0 both when you quit and when it gives up, which is why the shim exists.

- **Exact recovery.** The saved argument list is relaunched directly (never through a shell string), detached from any terminal, with capped exponential backoff and jitter (5 s up to 5 min), forever.
- **Outage freeze.** While the network is down, servers are paused instead of killed, then resumed.
- **Intentional stop is sacred.** Persisted on disk before any signal is sent.
- **Stale bridge check.** A live process whose bridge pointer stopped refreshing for 2 hours (network up, no busy session) is restarted gracefully.
- **No duplicates.** Per-project locks and a single-daemon lock; the shim refuses a second server for a folder.
- **Servers survive the daemon.** Recovered servers run detached, so restarting or upgrading the supervisor never interrupts them.

Servers started without the shim (an old terminal) are still discovered and supervised, with one difference: if such a process vanishes, the daemon cannot know whether you closed it, so it restarts it only when it had itself seen a network outage that explains a give-up.

## Commands

```sh
claude-rc-supervisor list                 # state, pid, retries, notes and log path for each project
claude-rc-supervisor logs -f travel-app   # follow a recovered server's log
claude-rc-supervisor stop travel-app      # stays stopped across restarts and reboots
claude-rc-supervisor restart travel-app   # bring back a stopped or blocked server now
claude-rc-supervisor uninstall            # servers keep running; --purge also deletes state and logs
```

`<project>` is a folder path, its name, or the id shown by `list`. Example `list` output (illustrative):

```text
daemon: running (pid 4242)
travel-app (Reelstrip)   running          pid 8123    shim       retries 0   recovered: same environment
    /Users/you/ai/travel-app   log: ~/Library/Logs/claude-rc-keepalive/supervised/travel-app-1a2b3c.log
```

**What `install` changes.** It writes one LaunchAgent (`com.claude-rc-keepalive.supervisor`), installs the shim under `~/.local/share/claude-rc-keepalive/`, and appends a marked block to `~/.zshrc` and your existing bash files so the shim comes first on `PATH` (`.zshrc`, not `.zshenv`, because Homebrew's login-shell setup would otherwise put `/opt/homebrew/bin` ahead of it). `uninstall` removes exactly that. `install --no-shell` skips the edit, `install --dry-run` shows everything without changing anything. After `brew upgrade`, run `claude-rc-supervisor install` again (running servers are not interrupted). Without Homebrew: `git clone https://github.com/mralexivy/claude-rc-supervisor && cd claude-rc-supervisor && ./claude-rc-supervisor install`.

State lives in `~/.local/share/claude-rc-keepalive/sup/` (private), logs in `~/Library/Logs/claude-rc-keepalive/supervised/`. Everything runs as your user; nothing needs `sudo`; nothing is sent anywhere except by `claude` itself and one plain HTTPS probe of `api.anthropic.com` to check the network.

## What it cannot detect

These are limits of what Claude Code 2.1.323 exposes, not oversights:

1. **A dead bridge that still refreshes its pointer.** The CLI has no bridge health signal. The only on-disk hint is the pointer file's age (rewritten about hourly while healthy). Detection takes up to ~2 h and misses a stuck poll loop whose timer still ticks. `--debug-file` has finer signals but records conversation text, so it is not used.
2. **"Gave up" versus "you quit".** Both exit 0. They are told apart only by an outage the daemon itself watched. If the daemon was not running through the outage (Mac asleep, daemon stopped), a give-up looks like a deliberate close: the server stays closed and `list` says why.
3. **Servers started without the shim.** `kill -9`, a crash, or quitting look identical from outside.
4. **Expired login or vanished session** is recognised from known message text in a *recovered* server's log; the first, terminal-attached run's output is not captured.
5. **Which chat you land in after a lost environment.** The server decides; the supervisor only restores the pointer and reports whether it worked.
6. **Sleep.** A sleeping Mac runs nothing. A locked screen is fine; lid-close is not.

## Tested

```sh
tests/supervisor    # 13 simulated scenarios, about 3 minutes, touches nothing real
tests/security      # 16 offline checks (hostile folder names, file modes, no secrets in the repo)
```

`tests/supervisor` drives the real daemon, shim, runner, file locks, signals, process groups and a pty against a fake `claude` in a temp folder. It does **not** use the real CLI, the network or a phone.

| Scenario | Simulated | Real CLI / iPhone |
|---|---|---|
| Discovery and exact argv of an unshimmed server | pass | argv and folder of a live `claude rc --chrome --name Reelstrip` read back exactly (read-only) |
| Option, env and folder preservation; hostile characters; two projects | pass | not run |
| Repeated outages, capped backoff, same environment | pass | not run |
| Freeze during outage; give-up exit recovered | pass | not run |
| Clean exit stays closed; Ctrl-C and `stop` persist across daemon restart | pass | not run |
| Dead bridge vs. healthy idle vs. busy session | pass | idle pointer observed refreshing on a real multi-hour session; a real dead bridge was **not** reproduced |
| Terminal closed, detached relaunch | pass (pty hangup) | not run |
| Credentials refused; new environment | pass (fake messages) | not run |
| Locked screen | LaunchAgent properties only | **not run** |

**Real-device acceptance test (about 10 minutes).**

1. Install, open a new terminal, `cd` into a trusted project, run `claude rc --chrome --name "Reelstrip"`.
2. In the Claude iPhone app, open that machine, send "hi", confirm the reply.
3. Close the Terminal window. `claude-rc-supervisor list` should show `running`, source `shim`, within ~10 s.
4. Lock the Mac. Turn Wi-Fi off for a minute and on again (disconnect one), then `kill -TERM` the pid shown by `list` (disconnect two). It should be relaunched.
5. From the iPhone, **in the same chat**, send "still there?" without touching the Mac. A reply in that chat passes. `ORIGINAL ENVIRONMENT NOT RESTORED` in `list`, or a reply in a new chat, fails.
6. `claude-rc-supervisor stop travel-app`, then `launchctl kickstart -k gui/$(id -u)/com.claude-rc-keepalive.supervisor`. It must still be stopped.

## Fixed-folder mode

The original three-LaunchAgent setup for a single folder (watchdog, updater, fixed binary path) is still included: see [docs/fixed-folder-mode.md](docs/fixed-folder-mode.md). Do not run it and supervisor mode for the same folder.

## Development

The README animation is a [Remotion](https://www.remotion.dev) project in [`video/`](video/): `cd video && npm install && npm run dev` to preview, `npm run render:gif` to rebuild `docs/readme/demo.gif` (needs `ffmpeg`). See [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE): the original `claude-rc-keepalive` © 2026 VTAkbay, supervisor mode © 2026 mralexivy. Claude and Claude Code are trademarks of Anthropic, PBC; this is an independent project and the name only describes what it works with.
