"""OS security boundary for untrusted Python. Fails closed on unsupported hosts."""
import ctypes
import errno
import json
import os
from pathlib import Path
import platform
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time

class SandboxUnavailable(RuntimeError):
    pass

def linux_lock(read_paths, write_path):
    """Landlock ABI >=3 confines files; seccomp denies network/process escape."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = libc.syscall(444, 0, 0, 1)
    if abi < 3:
        raise SandboxUnavailable('Linux requires Landlock ABI >=3')
    class Ruleset(ctypes.Structure):
        _fields_ = [('handled_access_fs', ctypes.c_uint64)]
    class PathBeneath(ctypes.Structure):
        _pack_ = 1
        _fields_ = [('allowed_access', ctypes.c_uint64), ('parent_fd', ctypes.c_int)]
    rights = (1 << 15) - 1  # Through TRUNCATE, supported from ABI 3.
    rules = Ruleset(rights)
    fd = libc.syscall(444, ctypes.byref(rules), ctypes.sizeof(rules), 0)
    if fd < 0:
        raise SandboxUnavailable('Cannot create Landlock ruleset')
    try:
        for path, access in [(p, 13) for p in read_paths] + [(write_path, rights)]:
            if not Path(path).exists():
                continue
            parent = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                if not Path(path).is_dir():
                    access &= (1 | 4)
                rule = PathBeneath(access, parent)
                if libc.syscall(445, fd, 1, ctypes.byref(rule), 0) < 0:
                    raise SandboxUnavailable(f'Cannot allow sandbox path: {path}')
            finally:
                os.close(parent)
        if libc.prctl(38, 1, 0, 0, 0) or libc.syscall(446, fd, 0):
            raise SandboxUnavailable('Cannot enforce Landlock')
    finally:
        os.close(fd)
    sec = ctypes.CDLL('libseccomp.so.2', use_errno=True)
    sec.seccomp_init.argtypes = [ctypes.c_uint32]
    sec.seccomp_init.restype = ctypes.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    sec.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    sec.seccomp_load.argtypes = [ctypes.c_void_p]
    sec.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = sec.seccomp_init(0x7fff0000)
    if not ctx:
        raise SandboxUnavailable('Cannot initialize seccomp')
    try:
        for name in ('socket', 'socketpair', 'connect', 'bind', 'listen', 'accept',
                     'ptrace', 'process_vm_readv', 'process_vm_writev', 'pidfd_getfd',
                     'kill', 'tkill', 'tgkill', 'fork', 'vfork', 'clone', 'clone3',
                     'execve', 'execveat', 'mount', 'umount2', 'unshare', 'setns',
                     'bpf', 'io_uring_setup', 'open_by_handle_at'):
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and sec.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, number, 0):
                raise SandboxUnavailable('Cannot add seccomp rule')
        if sec.seccomp_load(ctx):
            raise SandboxUnavailable('Cannot enforce seccomp')
    finally:
        sec.seccomp_release(ctx)

def runtime_paths():
    paths = [sys.prefix, sys.base_prefix, '/usr', '/lib', '/lib64',
             '/System', '/Library/Frameworks', '/private/var/db/dyld', '/dev/null',
             '/dev/urandom', '/dev/random', '/etc/ld.so.cache', '/etc/localtime']
    return [str(Path(p).resolve()) for p in paths if Path(p).exists()]

def mac_profile(source, scratch):
    def quote(value):
        return json.dumps(str(value))
    reads = runtime_paths() + [str(source.resolve())]
    read_rules = '\n'.join('(subpath ' + quote(p) + ')' for p in reads)
    # No inherited network, signal, task-port or general user-directory privileges.
    return f'''(version 1)
(deny default)
(allow process-exec (literal {quote(Path(sys.executable).resolve())}))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* {read_rules})
(allow file-read* file-write* (subpath {quote(scratch)}))
(allow file-write* (literal "/dev/null"))
(allow file-ioctl (literal "/dev/null"))
'''

CHILD = r'''
import sys, os, json, resource, importlib, unittest, contextlib, io
sys.path.insert(0, sys.argv[1])
from protected.sandbox import linux_lock, runtime_paths
source, scratch, mode = sys.argv[2:5]
limits = json.loads(sys.argv[5])
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_CPU, (limits['cpu_seconds'], limits['cpu_seconds']))
resource.setrlimit(resource.RLIMIT_FSIZE, (limits['file_bytes'], limits['file_bytes']))
resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
if sys.platform != 'darwin':
    resource.setrlimit(resource.RLIMIT_AS, (limits['ram_mb']*1024**2,)*2)
    linux_lock(runtime_paths() + [source], scratch)
sys.path = [source] + [p for p in sys.path if p != sys.argv[1]]
os.chdir(scratch)
request = json.load(sys.stdin)
with contextlib.redirect_stdout(sys.stderr):
    if mode == 'tests':
        suite = unittest.TestLoader().discover(source + '/tests', pattern='test*.py') if os.path.isdir(source + '/tests') else unittest.TestSuite()
        result = unittest.TextTestRunner(stream=sys.stderr).run(suite)
        value = {'passed': result.wasSuccessful(), 'count': result.testsRun}
    else:
        module = importlib.import_module('self_ai')
        value = module.handle(request)
print(json.dumps(value, allow_nan=False))
'''

class Runner:
    def __init__(self, limits=None):
        self.limits = {'cpu_seconds': 15, 'wall_seconds': 25, 'ram_mb': 512,
                       'file_bytes': 8*1024*1024, **(limits or {})}
        self.cancelled = threading.Event()
        self.processes = set()
        self.lock = threading.Lock()
        self.peak_rss = 0

    def stop(self):
        self.cancelled.set()
        with self.lock:
            for process in list(self.processes):
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def run(self, source, request, mode='request'):
        if self.cancelled.is_set():
            raise InterruptedError('Stopped')
        import psutil
        source = Path(source).resolve()
        root = str(Path(__file__).resolve().parent.parent)
        with tempfile.TemporaryDirectory(prefix='recursive-candidate-') as scratch:
            env = {'PATH': '/usr/bin:/bin', 'HOME': scratch, 'TMPDIR': scratch,
                   'PYTHONDONTWRITEBYTECODE': '1', 'LANG': 'en_US.UTF-8'}
            command = [sys.executable, '-I', '-B', '-c', CHILD, root, str(source), scratch, mode,
                       json.dumps(self.limits)]
            if platform.system() == 'Darwin':
                if not Path('/usr/bin/sandbox-exec').exists():
                    raise SandboxUnavailable('macOS sandbox-exec is unavailable; refusing execution')
                # Bootstrap must read protected/sandbox.py, but the candidate must not.
                # Load the trusted bootstrap before Seatbelt via an inline exec wrapper.
                bootstrap = CHILD.replace('from protected.sandbox import linux_lock, runtime_paths',
                                          'linux_lock = runtime_paths = None')
                command = ['/usr/bin/sandbox-exec', '-p', mac_profile(source, scratch),
                           sys.executable, '-I', '-B', '-c', bootstrap, root, str(source),
                           scratch, mode, json.dumps(self.limits)]
            elif platform.system() != 'Linux':
                raise SandboxUnavailable('Only macOS and Linux have supported sandbox policies')
            started = time.perf_counter()
            with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as error:
                process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output,
                                           stderr=error, env=env, start_new_session=True,
                                           close_fds=True)
                with self.lock:
                    self.processes.add(process)
                peak = 0
                try:
                    process.stdin.write(json.dumps(request).encode())
                    process.stdin.close()
                    while process.poll() is None:
                        if self.cancelled.is_set():
                            raise InterruptedError('Stopped')
                        if time.perf_counter() - started > self.limits['wall_seconds']:
                            raise TimeoutError('Candidate exceeded wall time')
                        try:
                            peak = max(peak, psutil.Process(process.pid).memory_info().rss)
                        except psutil.NoSuchProcess:
                            pass
                        if peak > self.limits['ram_mb']*1024**2:
                            raise MemoryError('Candidate exceeded RAM limit')
                        size = sum(p.stat().st_size for p in Path(scratch).rglob('*') if p.is_file())
                        if size > self.limits['file_bytes']*4:
                            raise OSError('Candidate scratch disk budget exceeded')
                        time.sleep(.01)
                    output.seek(0)
                    error.seek(0)
                    stdout = output.read(2*1024*1024 + 1)
                    stderr = error.read(16000).decode(errors='replace')
                    if process.returncode:
                        raise RuntimeError(f'Candidate exited {process.returncode}: {stderr}')
                    if len(stdout) > 2*1024*1024:
                        raise ValueError('Candidate output too large')
                    self.peak_rss = max(self.peak_rss, peak)
                    return json.loads(stdout), {'seconds': time.perf_counter()-started,
                                                'peak_rss_bytes': peak, 'stderr': stderr}
                finally:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    with self.lock:
                        self.processes.discard(process)
