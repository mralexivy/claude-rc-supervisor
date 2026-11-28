#!/usr/bin/python3
"""claude-rc-keepalive supervisor: one daemon that keeps every `claude rc` /
`claude remote-control` server you start normally alive, in any project.

Parts (all in this file, stdlib only, Python 3.9+):
  shim_main()  the `claude` shim: registers a server (exe, exact argv array, cwd,
               environment) and reports *why* it ended (your Ctrl-C vs. terminal
               closed vs. crash). Anything that is not `claude rc ...` is exec'd
               straight to the real claude.
  Daemon       discovers servers, restarts them with capped exponential backoff
               and jitter, freezes them during network outages, detects a stale
               bridge, and honours a persisted stop.
  cli_main()   list / stop / restart / logs / discover / install / uninstall.

Nothing here ever builds a shell command: argv is always a list.
"""
import contextlib, ctypes, fcntl, glob, hashlib, json, os, plistlib, random, re, shlex
import shutil, signal, struct, subprocess, sys, time

os.umask(0o077)
SELF = os.path.abspath(__file__)
HOME = os.path.expanduser('~')


def E(name, default):
    v = os.environ.get('CRK_' + name)
    return default if v is None else type(default)(v)


SUP = os.environ.get('CRK_HOME') or HOME + '/.local/share/claude-rc-keepalive/sup'
CLAUDE_HOME = os.environ.get('CRK_CLAUDE_HOME') or HOME + '/.claude'
LOGS = os.environ.get('CRK_LOGS') or HOME + '/Library/Logs/claude-rc-keepalive/supervised'
PROJ, LOCKS = SUP + '/projects', SUP + '/locks'
LABEL = os.environ.get('CRK_LABEL') or 'com.claude-rc-keepalive.supervisor'
OLD_RC_BIN = HOME + '/.local/share/claude-rc-keepalive/claude'   # the fixed-dir service's binary

TICK = E('TICK', 5.0)                  # daemon loop period (s)
BACKOFF_BASE = E('BACKOFF_BASE', 5.0)  # first retry delay; doubles each failure
BACKOFF_CAP = E('BACKOFF_CAP', 300.0)  # never wait longer than this between attempts
STABLE = E('STABLE', 120.0)            # alive this long => failure counter resets
PROBE_URL = os.environ.get('CRK_PROBE_URL') or 'https://api.anthropic.com/'
PROBE_CMD = os.environ.get('CRK_PROBE_CMD')       # tests: argv string, exit 0 = network up
FREEZE = E('FREEZE', 1)                # 0 disables the outage freeze
FREEZE_FAILS = E('FREEZE_FAILS', 3)
GIVEUP_EVIDENCE = E('GIVEUP_EVIDENCE', 480.0)   # outage length that explains an exit 0
EVIDENCE_WINDOW = E('EVIDENCE_WINDOW', 900.0)   # ...ending within this long before the exit
BRIDGE_STALE = E('BRIDGE_STALE', 7200.0)        # pointer unrefreshed this long => bridge suspect
POINTER_TTL = 3 * 3600.0               # rc discards a pointer older than 4h; restore before 3h
REG_TIMEOUT = E('REG_TIMEOUT', 120.0)
ONLY_UNDER = os.environ.get('CRK_ONLY_UNDER')   # tests: discover only servers whose folder is below this path
RC_WORDS = ('rc', 'remote-control')
INTERPS = ('node', 'python', 'bash', 'zsh', 'sh', 'env')
ENV_KEEP = re.compile(r'^(PATH|HOME|USER|LOGNAME|SHELL|LANG|LC_\w+|TMPDIR|TZ|CLAUDE_\w+|ANTHROPIC_\w+|'
                      r'(HTTPS?|ALL|NO)_PROXY|(https?|all|no)_proxy|NODE_\w+|SSL_CERT_\w+|XDG_\w+|'
                      r'HOMEBREW_\w+|AWS_\w+|GOOGLE_\w+|CLOUD_ML_\w+)$')
ENV_DROP = ('CLAUDE_CODE_SSE_PORT', 'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT')   # per-terminal/IDE, stale later
BLOCKERS = re.compile(r'refused to reconnect this computer|could not renew this environment|run /login|'
                      r'not logged in|invalid x-api-key|oauth token has expired|'
                      r'session (was )?(not found|archived|deleted|has ended)', re.I)


def now():
    return time.time()


def ensure():
    for d in (SUP, PROJ, LOCKS, LOGS):
        os.makedirs(d, mode=0o700, exist_ok=True)


def project_id(cwd):
    return hashlib.sha1(cwd.encode()).hexdigest()[:12]


def jload(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def jsave(p, d):
    tmp = '%s.%d.tmp' % (p, os.getpid())
    with open(tmp, 'w') as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, p)


def load(i):
    return jload('%s/%s.json' % (PROJ, i))


def save(d):
    jsave('%s/%s.json' % (PROJ, d['id']), d)


def records():
    return [r for r in (jload(p) for p in sorted(glob.glob(PROJ + '/*.json'))) if r]


@contextlib.contextmanager
def flock(path, block=True):
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    got = True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
    except OSError:
        got = False
    try:
        yield got
    finally:
        if got:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def plock(i, block=True):
    return flock('%s/%s.lock' % (LOCKS, i), block)


# ---------- processes ----------
def pinfo(pid):
    try:
        out = subprocess.run(['ps', '-o', 'stat=,lstart=', '-p', str(int(pid))], capture_output=True,
                             text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return None
    if not out:
        return None
    stat, _, start = out.partition(' ')
    return stat, start.strip()


def alive(pid, start=None):
    if not pid:
        return False
    i = pinfo(pid)
    if not i or i[0].startswith('Z'):
        return False
    return start is None or i[1] == start


def stopped_state(pid):
    i = pinfo(pid)
    return bool(i and i[0].startswith('T'))


_libc = None


def procargs(pid):
    """(exec path, exact argv list, env dict) of a same-user process, via sysctl
    KERN_PROCARGS2 (NUL-separated, so no quoting ambiguity), or None."""
    global _libc
    try:
        _libc = _libc or ctypes.CDLL('libc.dylib', use_errno=True)
        mib = (ctypes.c_int * 3)(1, 49, int(pid))
        n = ctypes.c_size_t(0)
        if _libc.sysctl(mib, 3, None, ctypes.byref(n), None, 0):
            return None
        buf = ctypes.create_string_buffer(n.value)
        if _libc.sysctl(mib, 3, buf, ctypes.byref(n), None, 0):
            return None
        raw = buf.raw[:n.value]
        argc = struct.unpack('i', raw[:4])[0]
        exe, _, rest = raw[4:].partition(b'\0')
        parts = rest.lstrip(b'\0').split(b'\0')
        dec = lambda b: b.decode('utf8', 'surrogateescape')
        env = {}
        for p in parts[argc:]:
            if b'=' in p:
                k, v = p.split(b'=', 1)
                env[dec(k)] = dec(v)
        return dec(exe), [dec(a) for a in parts[:argc]], env
    except Exception:
        return None


def normalize(exe, argv):
    """`node /path/claude rc` (npm install) -> run the script itself."""
    if len(argv) > 1 and os.path.basename(argv[0]).lower().startswith(INTERPS) and os.path.basename(argv[1]) == 'claude':
        return argv[1], ['claude'] + argv[2:]
    return exe, argv


def is_rc(exe, argv):
    return (len(argv) > 1 and os.path.basename(argv[0]) == 'claude' and argv[1] in RC_WORDS
            and '--session-id' not in argv)   # --session-id helpers belong to the fixed-dir watchdog


def proc_cwd(pid):
    try:
        out = subprocess.run(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], capture_output=True,
                             text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for l in out.splitlines():
        if l.startswith('n'):
            return os.path.realpath(l[1:])


def keep_env(env):
    return {k: v for k, v in env.items() if ENV_KEEP.match(k) and k not in ENV_DROP}


def find_real(skip_dir=None):
    """The real claude: $CRK_REAL_CLAUDE, else first `claude` on PATH outside the shim dir
    (Homebrew Cask /opt/homebrew/bin/claude, native ~/.local/bin/claude, npm ...)."""
    if os.environ.get('CRK_REAL_CLAUDE'):
        return os.environ['CRK_REAL_CLAUDE']
    skip = {os.path.realpath(d) for d in (skip_dir, os.path.join(os.path.dirname(os.path.dirname(SELF)), 'shim')) if d}
    cands = [os.path.join(d, 'claude') for d in os.environ.get('PATH', '').split(':') if d.startswith('/')]
    cands += ['/opt/homebrew/bin/claude', '/usr/local/bin/claude', HOME + '/.local/bin/claude']
    for c in cands:
        if os.path.realpath(os.path.dirname(c)) in skip:
            continue
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c


def resolve_exe(recorded):
    """The recorded path survives Homebrew upgrades (it is the /opt/homebrew/bin symlink);
    if it is gone (versioned Caskroom path, moved install) fall back to PATH."""
    if recorded and os.path.isfile(recorded) and os.access(recorded, os.X_OK):
        return recorded
    return find_real()


def pointer_path(cwd):
    return '%s/projects/%s/bridge-pointer.json' % (CLAUDE_HOME, re.sub(r'[^A-Za-z0-9]', '-', cwd))


def busy(rc_pid):
    for f in glob.glob(CLAUDE_HOME + '/sessions/*.json'):
        try:
            spid = int(os.path.basename(f).split('.')[0])
        except ValueError:
            continue
        j = jload(f) or {}
        if j.get('status') != 'busy':
            continue
        try:
            pp = subprocess.run(['ps', '-o', 'ppid=', '-p', str(spid)], capture_output=True, text=True).stdout.strip()
        except OSError:
            continue
        if pp == str(rc_pid):
            return True
    return False


def display_name(d):
    a = d.get('argv', [])
    nm = a[a.index('--name') + 1] if '--name' in a and a.index('--name') + 1 < len(a) else None
    base = os.path.basename(d['cwd'])
    return '%s (%s)' % (base, nm) if nm else base


def backoff(n):
    return min(BACKOFF_CAP, BACKOFF_BASE * 2 ** max(0, n - 1)) * random.uniform(0.5, 1.0)


def dlog(msg):
    print('[%s] %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg), flush=True)


# ---------- the shim ----------
def shim_main():
    args = sys.argv[1:]
    real = find_real(os.path.dirname(os.path.abspath(sys.argv[0])))
    if not real:
        sys.stderr.write('claude-rc-keepalive shim: cannot find the real claude on PATH\n')
        sys.exit(127)
    if not args or args[0] not in RC_WORDS or os.environ.get('CRK_NO_SUPERVISE'):
        os.execv(real, ['claude'] + args)
    ensure()
    cwd = os.path.realpath(os.getcwd())
    i = project_id(cwd)
    with plock(i) as _:
        old = load(i) or {}
        if old.get('desired') == 'running' and alive(old.get('pid'), old.get('pid_start')):
            sys.stderr.write('claude-rc-keepalive: a supervised remote-control server already serves %s '
                             '(pid %s). Stop it first:  claude-rc-supervisor stop %s\n' % (cwd, old['pid'], shlex.quote(cwd)))
            sys.exit(1)
        child = subprocess.Popen(['claude'] + args, executable=real, cwd=cwd)   # same tty, same process group
        st = (pinfo(child.pid) or ('', ''))[1]
        rec = {'id': i, 'cwd': cwd, 'exe': real, 'argv': ['claude'] + args, 'env': keep_env(dict(os.environ)),
               'desired': 'running', 'state': 'starting', 'source': 'shim', 'pid': child.pid, 'pid_start': st,
               'shim_pid': os.getpid(), 'shim_start': (pinfo(os.getpid()) or ('', ''))[1], 'started_at': now(),
               'retry': {'n': 0, 'next_at': 0}, 'launches': 1, 'created': old.get('created', now()),
               'log': None, 'attached': True}
        save(rec)
    sys.exit(supervise(i, child))


def supervise(i, child):
    """Wait for the server and record *why* it ended, so the daemon never has to guess.
    Used by the shim (attached to your terminal) and by the runner (detached)."""
    seen = {'hup': False, 'user': False}

    def handler(sig, _frame):
        if sig == signal.SIGHUP:
            seen['hup'] = True
        else:
            seen['user'] = True
        if sig in (signal.SIGTERM, signal.SIGHUP):   # INT/QUIT already reached the child via the tty
            try:
                child.send_signal(sig)
            except OSError:
                pass
    for s in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
        signal.signal(s, handler)
    rc = child.wait()
    kind = ('hangup' if seen['hup'] else 'user_signal' if seen['user'] else
            'signal:%d' % -rc if rc < 0 else 'exit0' if rc == 0 else 'exit:%d' % rc)
    try:
        with plock(i) as _:
            d = load(i)
            if d and d.get('pid') == child.pid:
                d['shim_exit'] = {'kind': kind, 'code': rc, 'at': now()}
                if kind == 'user_signal':    # you stopped it at the terminal: persist that
                    d.update(desired='stopped', state='stopped',
                             stop_reason='stopped by you at the terminal (signal)')
                save(d)
    except Exception:
        pass
    return 128 - rc if rc < 0 else rc


def runner_main(i):
    """Detached runner the daemon starts for a recovery: runs the recorded argv, exactly,
    with the recorded environment and cwd, logs to the project log, records the exit."""
    d = load(i)
    lf = open(d['log'], 'ab')
    try:
        child = subprocess.Popen(d['argv'], executable=d['exe'], cwd=d['cwd'], env=d['env'],
                                 stdin=subprocess.DEVNULL, stdout=lf, stderr=lf)
    except OSError as e:
        with plock(i) as _:
            d = load(i)
            d.update(shim_exit={'kind': 'spawn_failed', 'code': -1, 'at': now()}, last_failure='spawn failed: %r' % e)
            save(d)
        return 1
    finally:
        lf.close()
    with plock(i) as _:
        d = load(i)
        d.update(pid=child.pid, pid_start=(pinfo(child.pid) or ('', ''))[1])
        save(d)
        if d['desired'] != 'running':      # `stop` won the race
            child.terminate()
    return supervise(i, child)


# ---------- the daemon ----------
class Daemon:
    def __init__(self):
        self.children = []
        self.frozen = set()
        self.fails = self.oks = 0
        self.outage_start = None
        self.outages = (jload(SUP + '/net.json') or [])[-20:]

    # -- network, freeze, evidence
    def probe(self):
        try:
            if PROBE_CMD:
                return subprocess.run(shlex.split(PROBE_CMD), timeout=10).returncode == 0
            import urllib.request, urllib.error
            try:
                urllib.request.urlopen(PROBE_URL, timeout=8).close()
            except urllib.error.HTTPError:
                pass
            return True
        except Exception:
            return False

    def net(self):
        t = now()
        if self.probe():
            self.fails, self.oks = 0, self.oks + 1
            if self.outage_start:
                self.outages.append({'start': self.outage_start, 'end': t})
                self.outage_start = None
                jsave(SUP + '/net.json', self.outages[-20:])
            if self.frozen and self.oks >= 2:
                self.thaw('network back')
        else:
            self.oks, self.fails = 0, self.fails + 1
            self.outage_start = self.outage_start or t
            if FREEZE and not self.frozen and self.fails >= FREEZE_FAILS:
                self.freeze()
        return self.fails == 0 and self.oks >= 2

    def freeze(self):
        for d in records():
            if d.get('desired') == 'running' and alive(d.get('pid'), d.get('pid_start')):
                try:
                    os.kill(d['pid'], signal.SIGSTOP)
                    self.frozen.add(d['pid'])
                except OSError:
                    pass
        jsave(SUP + '/frozen.json', sorted(self.frozen))
        dlog('network down: froze %s (so rc never reaches its 10-minute give-up)' % sorted(self.frozen))

    def thaw(self, why):
        for p in self.frozen:
            try:
                os.kill(p, signal.SIGCONT)
            except OSError:
                pass
        dlog('%s: thawed %s' % (why, sorted(self.frozen)))
        self.frozen = set()
        jsave(SUP + '/frozen.json', [])

    def outage_evidence(self, t):
        for o in self.outages + ([{'start': self.outage_start, 'end': None}] if self.outage_start else []):
            end = o['end'] or t
            if end - o['start'] >= GIVEUP_EVIDENCE and end >= t - EVIDENCE_WINDOW:
                return True
        return False

    # -- discovery of servers started without the shim
    def discover(self):
        try:
            out = subprocess.run(['ps', '-U', str(os.getuid()), '-o', 'pid=,comm='], capture_output=True,
                                 text=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return
        for line in out.splitlines():
            pid_s, _, comm = line.strip().partition(' ')
            if not any(k in comm.lower() for k in ('claude', 'node', 'python')):
                continue
            pa = procargs(int(pid_s))
            if not pa:
                continue
            exe, argv = normalize(pa[0], pa[1])
            if not is_rc(exe, argv) or exe == OLD_RC_BIN:
                continue
            cwd = proc_cwd(int(pid_s))
            if not cwd or (ONLY_UNDER and not cwd.startswith(ONLY_UNDER + '/')):
                continue
            i = project_id(cwd)
            with plock(i, False) as got:
                if not got:
                    continue
                d = load(i)
                if d and alive(d.get('pid'), d.get('pid_start')):
                    continue   # this project already has a live, owned server
                st = (pinfo(int(pid_s)) or ('', ''))[1]
                nd = {'id': i, 'cwd': cwd, 'exe': exe, 'argv': argv, 'env': keep_env(pa[2]), 'desired': 'running',
                      'state': 'running', 'source': 'discovered', 'pid': int(pid_s), 'pid_start': st,
                      'shim_pid': None, 'started_at': now(), 'retry': {'n': 0, 'next_at': 0},
                      'launches': (d or {}).get('launches', 0) + 1, 'created': (d or {}).get('created', now()),
                      'log': None, 'attached': True}
                save(nd)
                dlog('discovered %s pid %s argv %s' % (cwd, pid_s, json.dumps(argv)))

    # -- per project
    def tick(self):
        up = self.net()
        self.children = [c for c in self.children if c.poll() is None]
        self.discover()
        for d in records():
            try:
                self.handle(d, up)
            except Exception as e:   # one project must never take the daemon down
                dlog('error handling %s: %r' % (d.get('cwd'), e))

    def update(self, i, **kw):
        with plock(i) as _:
            d = load(i)
            if d:
                d.update(kw)
                save(d)
            return d

    def handle(self, d, net_up):
        i, t = d['id'], now()
        if d['desired'] != 'running':
            return
        pid = d.get('pid')
        if d['state'] == 'retrying':
            if t >= d['retry']['next_at']:
                self.launch(i)
            return
        if d['state'] == 'blocked':
            return
        if d['state'] == 'starting' and not pid and alive(d.get('shim_pid'), d.get('shim_start')) and t - d['started_at'] < 30:
            return   # runner is still spawning the server
        if alive(pid, d.get('pid_start')):
            return self.healthy(d, net_up, t)
        # ---- the process is gone
        if d['state'] != 'dead':
            d = self.update(i, state='dead', died_at=t)
        se = d.get('shim_exit')
        if (not se and not d.get('daemon_action') and not d.get('restart_pending') and d.get('shim_pid')
                and alive(d['shim_pid'], d.get('shim_start')) and t - d['died_at'] < 8):
            return   # give the shim a moment to say why it ended
        verdict, why = self.classify(d, t)
        dlog('%s: pid %s ended (%s): %s -> %s' % (d['cwd'], pid, (d.get('daemon_action') or se or {}).get('kind', 'unknown'), why, verdict))
        if verdict == 'stop':
            self.update(i, desired='stopped', state='stopped', stop_reason=why)
        elif verdict == 'block':
            self.update(i, state='blocked', attention=why)
        else:
            r = dict(d['retry'])
            if d.get('restart_pending'):
                r['next_at'] = t
            else:
                r['n'] += 1
                delay = backoff(r['n'])
                r['next_at'] = t + delay
                dlog('%s: retry #%d in %.1fs' % (d['cwd'], r['n'], delay))
            self.update(i, state='retrying', retry=r, last_failure=why, restart_pending=False)

    def classify(self, d, t):
        act, se = d.get('daemon_action'), d.get('shim_exit') or {}
        if d.get('restart_pending'):
            return 'recover', 'restart requested'
        if act:
            return 'recover', act['kind']
        kind = se.get('kind')
        exit_t = se.get('at') or d.get('died_at') or t
        blocker = self.log_blocker(d)
        if blocker:
            return 'block', 'cannot recover by retrying: %s' % blocker
        if kind == 'user_signal':
            return 'stop', 'stopped by you at the terminal (signal)'
        if kind == 'hangup':
            return 'recover', 'terminal closed (SIGHUP)'
        if kind and kind.startswith('exit:'):
            return 'recover', 'exited with status %s' % kind[5:]
        if kind and kind.startswith('signal:'):
            sig = int(kind[7:])
            if sig in (signal.SIGTERM, signal.SIGINT, signal.SIGQUIT):
                return 'stop', 'killed by an external %s: treated as deliberate' % signal.Signals(sig).name
            return 'recover', 'killed by signal %d' % sig
        # exit 0, or an unshimmed process vanished: Ctrl-C/q in rc's raw-mode UI also exits 0, and
        # so does its "Server unreachable ... giving up". Only an observed outage tells them apart.
        if self.outage_evidence(exit_t):
            return 'recover', 'exited during a network outage (give-up path)'
        return 'stop', ('exited with no network outage observed: treated as a deliberate close '
                        '(run `claude-rc-supervisor restart` to bring it back)')

    def log_blocker(self, d):
        if not d.get('log') or not os.path.exists(d['log']):
            return None
        try:
            with open(d['log'], 'rb') as f:
                f.seek(d.get('log_offset', 0))
                m = BLOCKERS.search(f.read(65536).decode('utf8', 'replace'))
            return m.group(0) if m else None
        except OSError:
            return None

    def healthy(self, d, net_up, t):
        i, pid = d['id'], d['pid']
        ptr = jload(pointer_path(d['cwd'])) or {}
        upd = {}
        if d['state'] in ('starting', 'dead'):
            upd['state'] = 'running'
        if ptr.get('pid') == pid and ptr.get('environmentId'):
            snap = d.get('snapshot')
            if d.get('launches', 1) > 1 and not d.get('verified'):   # a recovery: did the same environment come back?
                if snap and snap['environmentId'] != ptr['environmentId']:
                    upd['attention'] = ('ORIGINAL ENVIRONMENT NOT RESTORED: the server gave this folder a new '
                                        'environment %s (was %s). Chats from the old one are NOT reattached.'
                                        % (ptr['environmentId'], snap['environmentId']))
                    upd['recovered'] = False
                else:
                    upd['recovered'] = True
                    upd['attention'] = None
                upd['verified'] = True
            if not d.get('snapshot') or d['snapshot']['environmentId'] == ptr['environmentId'] or upd.get('verified'):
                upd['snapshot'] = {'environmentId': ptr['environmentId'], 'sessionId': ptr.get('sessionId'), 'at': t}
        elif d.get('launches', 1) > 1 and not d.get('verified') and t - d.get('started_at', t) > REG_TIMEOUT:
            upd['attention'] = 'recovered process has not registered with the server after %ds' % REG_TIMEOUT
            upd['verified'] = True
        if t - d.get('started_at', t) >= STABLE and d['retry']['n']:
            upd['retry'] = {'n': 0, 'next_at': 0}
        if upd:
            d = self.update(i, **upd)
        if pid in self.frozen or not net_up:
            return
        # live process, HTTPS fine: is its bridge still polling? rc rewrites its pointer about hourly
        # while healthy; a pointer far older than that on a process that owns it means the poll loop
        # is not running. Only a heuristic - see README "What cannot be detected".
        try:
            age = t - os.stat(pointer_path(d['cwd'])).st_mtime
        except OSError:
            return
        if (ptr.get('pid') == pid and age > BRIDGE_STALE and t - d['started_at'] > BRIDGE_STALE
                and not busy(pid)):
            dlog('%s: pointer not refreshed for %ds while network is up: bridge presumed dead, restarting pid %s'
                 % (d['cwd'], age, pid))
            self.touch_pointer(d, force=True)
            self.update(i, daemon_action={'kind': 'bridge stale', 'at': t})
            try:
                os.kill(pid, signal.SIGTERM)   # SIGTERM keeps the environment
            except OSError:
                pass

    def touch_pointer(self, d, force=False):
        """Make the pointer name the environment we want and keep it younger than rc's 4h limit."""
        p, snap = pointer_path(d['cwd']), d.get('snapshot')
        cur = jload(p)
        try:
            age = now() - os.stat(p).st_mtime
        except OSError:
            age = 1e9
        if snap and (not cur or cur.get('environmentId') != snap['environmentId'] or age > POINTER_TTL):
            os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
            jsave(p, {'sessionId': snap.get('sessionId') or '', 'environmentId': snap['environmentId'],
                      'source': 'standalone'})
        elif cur and (force or age > 1800):
            os.utime(p)

    def launch(self, i):
        with plock(i, False) as got:
            if not got:
                return
            d = load(i)
            t = now()
            if not d or d['desired'] != 'running' or d['state'] != 'retrying' or alive(d.get('pid'), d.get('pid_start')):
                return
            other = self.rc_in(d['cwd'])
            if other:   # someone (you, a shim) already serves this folder: adopt, never duplicate
                d.update(pid=other, pid_start=(pinfo(other) or ('', ''))[1], state='running', source='discovered',
                         started_at=t)
                save(d)
                dlog('%s: already served by pid %s; adopted' % (d['cwd'], other))
                return
            exe = resolve_exe(d['exe'])
            if not os.path.isdir(d['cwd']):
                d.update(state='blocked', attention='project folder no longer exists: %s' % d['cwd'])
                save(d)
                return
            if not exe:
                r = d['retry']
                r['n'] += 1
                r['next_at'] = t + backoff(r['n'])
                d.update(retry=r, last_failure='claude executable not found (reinstall or fix PATH)')
                save(d)
                dlog('%s: claude executable not found; retrying' % d['cwd'])
                return
            self.touch_pointer(d)
            log = d.get('log') or '%s/%s-%s.log' % (LOGS, re.sub(r'[^A-Za-z0-9._-]', '_', os.path.basename(d['cwd'])), i)
            off = os.path.getsize(log) if os.path.exists(log) else 0
            with open(log, 'ab') as lf:
                lf.write(('--- %s recovery attempt %d: %s %s\n' % (time.strftime('%F %T'), d['retry']['n'], exe,
                                                                  json.dumps(d['argv'][1:]))).encode())
            off = os.path.getsize(log)
            d.update(exe=exe, log=log)
            save(d)
            try:
                p = subprocess.Popen([sys.executable, SELF, 'run', i], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError as e:
                r = d['retry']
                r['n'] += 1
                r['next_at'] = t + backoff(r['n'])
                d.update(retry=r, last_failure='spawn failed: %r' % e)
                save(d)
                return
            self.children.append(p)
            d.update(pid=None, pid_start=None, state='starting', started_at=t, launches=d.get('launches', 1) + 1,
                     log_offset=off, shim_exit=None, daemon_action=None, died_at=None, verified=False,
                     attached=False, shim_pid=p.pid, shim_start=(pinfo(p.pid) or ('', ''))[1])
            save(d)
            dlog('%s: relaunching detached (runner pid %s, attempt %d); log %s' % (d['cwd'], p.pid, d['retry']['n'], log))

    def rc_in(self, cwd):
        try:
            out = subprocess.run(['ps', '-U', str(os.getuid()), '-o', 'pid=,comm='], capture_output=True,
                                 text=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        for line in out.splitlines():
            pid_s = line.split()[0]
            pa = procargs(int(pid_s))
            if pa and is_rc(*normalize(pa[0], pa[1])) and proc_cwd(int(pid_s)) == cwd:   # only same-folder candidates are inspected
                return int(pid_s)

    def run(self):
        ensure()
        with flock(SUP + '/daemon.lock', False) as got:
            if not got:
                sys.stderr.write('claude-rc-keepalive supervisor already running\n')
                return 1
            for p in (jload(SUP + '/frozen.json') or []):   # a previous daemon may have died while frozen
                try:
                    os.kill(p, signal.SIGCONT)
                except OSError:
                    pass
            signal.signal(signal.SIGTERM, lambda *a: (self.thaw('daemon stopping') if self.frozen else None, sys.exit(0)))
            dlog('supervisor started pid %d, state %s' % (os.getpid(), SUP))
            while True:
                self.tick()
                jsave(SUP + '/daemon.json', {'pid': os.getpid(), 'at': now(), 'start': pinfo(os.getpid())[1]})
                time.sleep(TICK)


# ---------- CLI ----------
def resolve_project(arg):
    recs = records()
    if arg and os.path.exists(arg):
        arg = os.path.realpath(arg)
    hit = [r for r in recs if arg in (r['id'], r['cwd'])] or \
          [r for r in recs if os.path.basename(r['cwd']) == arg] or \
          [r for r in recs if r['cwd'].endswith('/' + arg)]
    if len(hit) != 1:
        sys.stderr.write('%s project "%s"; known: %s\n' % ('ambiguous' if hit else 'unknown', arg,
                         ', '.join(r['cwd'] for r in recs) or '(none)'))
        sys.exit(2)
    return hit[0]


def view(d):
    up = alive(d.get('pid'), d.get('pid_start'))
    if d['desired'] == 'stopped':
        st = 'stopped'
    elif d['state'] == 'blocked':
        st = 'NEEDS ATTENTION'
    elif up:
        st = 'frozen' if stopped_state(d['pid']) else 'running'
    elif d['state'] == 'retrying':
        st = 'retrying'
    else:
        st = d['state']
    note = d.get('attention') or d.get('stop_reason') or ''
    if st == 'retrying':
        note = 'attempt %d in %ds; last failure: %s' % (d['retry']['n'] + 1 if d['retry']['n'] == 0 else d['retry']['n'],
                                                       max(0, d['retry']['next_at'] - now()), d.get('last_failure', ''))
    if up and d.get('recovered') is True and not note:
        note = 'recovered: same environment'
    return st, note


def cmd_list(args):
    recs = records()
    dm = jload(SUP + '/daemon.json') or {}
    dup = alive(dm.get('pid'), dm.get('start'))
    js = '--json' in args
    rows = []
    for d in recs:
        st, note = view(d)
        rows.append({'project': d['cwd'], 'name': display_name(d), 'state': st, 'pid': d.get('pid') if alive(d.get('pid'), d.get('pid_start')) else None,
                     'source': d['source'], 'retries': d['retry']['n'], 'launches': d.get('launches', 1),
                     'note': note, 'log': d.get('log'), 'argv': d['argv']})
    if js:
        print(json.dumps({'daemon': dup, 'projects': rows}, indent=1))
        return 0
    print('daemon: %s' % ('running (pid %s)' % dm['pid'] if dup else 'NOT RUNNING: nothing is being supervised'))
    if not rows:
        print('no servers known. Start one with `claude rc` through the shim, or see README.')
    for r in rows:
        print('%-24s %-16s pid %-7s %-10s retries %-3d %s' % (r['name'][:24], r['state'], r['pid'] or '-', r['source'], r['retries'], r['note']))
        print('    %s   log: %s' % (r['project'], r['log'] or '(attached to a terminal until first recovery)'))
    return 0


def cmd_stop(args):
    d = resolve_project(args[0] if args else '')
    with plock(d['id']) as _:
        d = load(d['id'])
        d.update(desired='stopped', state='stopped', stop_reason='stopped by `claude-rc-supervisor stop`', restart_pending=False)
        save(d)   # persisted BEFORE the signal: no race with the daemon, survives daemon restarts
    pid = d.get('pid')
    if alive(pid, d.get('pid_start')):
        for sig in (signal.SIGCONT, signal.SIGTERM):   # SIGTERM keeps the environment
            os.kill(pid, sig)
        for _ in range(60):
            if not alive(pid, d.get('pid_start')):
                break
            time.sleep(0.5)
        else:
            print('pid %s still running 30s after SIGTERM; marked stopped, it will not be restarted' % pid)
            return 1
    print('stopped %s (stays stopped across daemon and watchdog restarts; `restart` or a new `claude rc` here revives it)' % d['cwd'])
    return 0


def cmd_restart(args):
    d = resolve_project(args[0] if args else '')
    with plock(d['id']) as _:
        d = load(d['id'])
        d.update(desired='running', retry={'n': 0, 'next_at': 0}, attention=None, stop_reason=None, restart_pending=True,
                 state='dead', died_at=now(), shim_exit=None, daemon_action={'kind': 'restart requested', 'at': now()})
        save(d)
    if alive(d.get('pid'), d.get('pid_start')):
        os.kill(d['pid'], signal.SIGCONT)
        os.kill(d['pid'], signal.SIGTERM)
    dm = jload(SUP + '/daemon.json') or {}
    print('restart queued for %s%s' % (d['cwd'], '' if alive(dm.get('pid'), dm.get('start')) else
                                      '  (WARNING: daemon not running, nothing will happen until it is)'))
    return 0


def cmd_logs(args):
    d = resolve_project(args[-1] if args else '')
    if not d.get('log'):
        print('no log yet: %s has not been recovered (it is attached to its terminal)' % d['cwd'])
        return 1
    os.execvp('tail', ['tail', '-n', '50'] + (['-f'] if '-f' in args else []) + [d['log']])


def cmd_discover(args):
    """Read-only: show what the daemon would capture for each running rc server."""
    out = subprocess.run(['ps', '-U', str(os.getuid()), '-o', 'pid=,comm='], capture_output=True, text=True).stdout
    for line in out.splitlines():
        pid_s = line.split()[0]
        pa = procargs(int(pid_s))
        if not pa:
            continue
        exe, argv = normalize(pa[0], pa[1])
        if is_rc(exe, argv):
            print(json.dumps({'pid': int(pid_s), 'exe': exe, 'argv': argv, 'cwd': proc_cwd(int(pid_s)),
                              'env_keys_kept': sorted(keep_env(pa[2])), 'env_keys_dropped': len(pa[2]) - len(keep_env(pa[2]))}, indent=1))
    return 0


MARK_A, MARK_B = '# >>> claude-rc-keepalive shim >>>', '# <<< claude-rc-keepalive shim <<<'


def shell_files():
    """zsh: ~/.zshrc (runs after Homebrew's login-shell PATH setup, so the shim stays first).
    bash: ~/.bash_profile and ~/.bashrc if they exist; else ~/.profile if it exists (that is what bash reads
    then); else a new ~/.bash_profile (macOS Terminal starts login shells)."""
    bash = [HOME + '/' + f for f in ('.bash_profile', '.bashrc') if os.path.exists(HOME + '/' + f)]
    if not bash:   # bash login shells read .bash_profile, else .profile
        bash = [HOME + '/.profile'] if os.path.exists(HOME + '/.profile') else [HOME + '/.bash_profile']
    return [HOME + '/.zshrc'] + bash


def shell_block(shim_dir):
    q = shlex.quote(shim_dir)
    return '%s\n[ "${PATH%%%%:*}" = %s ] || export PATH=%s:"$PATH"\n%s\n' % (MARK_A, q, q, MARK_B)


def shell_remove(path):
    try:
        txt = open(path).read()
    except OSError:
        return False
    a = txt.find(MARK_A)
    b = txt.find(MARK_B)
    if a < 0 or b < a:
        return False
    end = b + len(MARK_B)
    end += 1 if txt[end:end + 1] == '\n' else 0
    open(path, 'w').write(txt[:a] + txt[end:])
    return True


def shell_add(path, shim_dir):
    shell_remove(path)   # idempotent: replaces an older block (for example after the install path changed)
    txt = open(path).read() if os.path.exists(path) else ''
    with open(path, 'w') as f:
        f.write(txt + ('' if not txt or txt.endswith('\n') else '\n') + shell_block(shim_dir))


def cmd_install(args):
    prefix = HOME + '/.local/share/claude-rc-keepalive'
    sh, lib = prefix + '/shim', prefix + '/lib'
    if '--dry-run' not in args:
        if subprocess.run(['xcode-select', '-p'], capture_output=True).returncode:
            sys.stderr.write('python3 needs the Command Line Tools: run `xcode-select --install`, then install again.\n')
            return 1
        if not find_real(sh):
            sys.stderr.write('Claude Code not found on PATH (tried Homebrew, ~/.local/bin, npm). Install it first.\n')
            return 1
        if not (jload(HOME + '/.claude.json') or {}).get('remoteDialogSeen'):
            print('Note: run `claude remote-control` once in a terminal and answer y, then stop it. '
                  'A background service cannot answer that prompt. (Folders must also be trusted: run `claude` there once.)')
    path = ':'.join(p for p in os.environ.get('PATH', '').split(':') if p.startswith('/') and os.path.realpath(p) != os.path.realpath(sh))
    py = '/usr/bin/python3'
    plist = {'Label': LABEL, 'ProgramArguments': [py, lib + '/rcsup.py', 'daemon'],
             'EnvironmentVariables': {'HOME': HOME, 'PATH': path}, 'RunAtLoad': True, 'KeepAlive': True,
             'ThrottleInterval': 10, 'ProcessType': 'Interactive', 'Umask': 0o077,
             'AbandonProcessGroup': True,   # servers it relaunched must survive a daemon restart
             'StandardOutPath': LOGS + '/daemon.log', 'StandardErrorPath': LOGS + '/daemon.log'}
    pl = HOME + '/Library/LaunchAgents/%s.plist' % LABEL
    if '--dry-run' in args:
        print('would write', pl); print(plistlib.dumps(plist).decode()); print('would install shim in', sh)
        if '--no-shell' not in args:
            print('would add this block to: ' + ', '.join(shell_files())); print(shell_block(sh))
        return 0
    for d in (sh, lib, os.path.dirname(pl)):
        os.makedirs(d, exist_ok=True)
    ensure()
    shutil.copy(SELF, lib + '/rcsup.py')
    stub = '#!/usr/bin/python3\nimport os, sys\nsys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))\nimport rcsup\nrcsup.%s()\n'
    for p, fn in ((sh + '/claude', 'shim_main'), (sh + '/claude-rc-supervisor', 'cli_main')):
        with open(p, 'w') as f:
            f.write(stub % fn)
        os.chmod(p, 0o755)
    with open(pl, 'wb') as f:
        plistlib.dump(plist, f)
    uid = str(os.getuid())
    subprocess.run(['launchctl', 'bootout', 'gui/%s/%s' % (uid, LABEL)], capture_output=True)
    time.sleep(1)
    r = subprocess.run(['launchctl', 'bootstrap', 'gui/' + uid, pl], capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write('launchctl bootstrap failed: %s\n' % r.stderr)
        return 1
    touched = []
    if '--no-shell' not in args:
        for f in shell_files():
            shell_add(f, sh)
            touched.append(f.replace(HOME, '~'))
    print('Supervisor installed and running.')
    if touched:
        print('Added the shim to PATH in %s. Open a NEW terminal (or run `exec $SHELL -l`) and keep using `claude rc ...` as always.'
              % ', '.join(touched))
    else:
        print('Shell files untouched (--no-shell): put %s first on PATH yourself.' % sh)
    print('Check it with:  claude-rc-supervisor list')
    return 0


def cmd_uninstall(args):
    uid, pl = str(os.getuid()), HOME + '/Library/LaunchAgents/%s.plist' % LABEL
    subprocess.run(['launchctl', 'bootout', 'gui/%s/%s' % (uid, LABEL)], capture_output=True)
    for p in (pl,):
        with contextlib.suppress(OSError):
            os.remove(p)
    prefix = HOME + '/.local/share/claude-rc-keepalive'
    for d in (prefix + '/shim', prefix + '/lib/rcsup.py'):
        shutil.rmtree(d, ignore_errors=True) if os.path.isdir(d) else None
        with contextlib.suppress(OSError):
            os.remove(d)
    for f in shell_files():
        if shell_remove(f):
            print('removed the PATH block from', f.replace(HOME, '~'))
    if '--purge' in args:
        shutil.rmtree(SUP, ignore_errors=True); shutil.rmtree(LOGS, ignore_errors=True)
    print('uninstalled. Running servers were left running. %s' %
          ('State and logs purged.' if '--purge' in args else 'State kept (use --purge to delete).'))
    return 0


def cli_main():
    a = sys.argv[1:]
    cmds = {'list': cmd_list, 'status': cmd_list, 'stop': cmd_stop, 'restart': cmd_restart, 'logs': cmd_logs,
            'discover': cmd_discover, 'install': cmd_install, 'uninstall': cmd_uninstall}
    if a and a[0] == 'daemon':
        sys.exit(Daemon().run())
    if len(a) == 2 and a[0] == 'run':
        sys.exit(runner_main(a[1]))
    if not a or a[0] not in cmds:
        print('usage: claude-rc-supervisor list [--json] | stop <project> | restart <project> | logs [-f] <project> | '
              'discover | install [--dry-run] | uninstall [--purge] | daemon')
        sys.exit(2)
    sys.exit(cmds[a[0]](a[1:]))


if __name__ == '__main__':
    cli_main()
