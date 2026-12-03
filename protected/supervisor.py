"""Trusted, durable experiment lifecycle. Only this module may promote versions."""
import ast
import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import shutil
import subprocess
import threading
import time
import uuid

from .evaluator import evaluate, decide
from .inference import LocalModel, hardware
from .sandbox import Runner
from .storage import Store

ROOT = Path(__file__).resolve().parent.parent

def default_config():
    hw = hardware()
    return {'backend': 'ollama', 'endpoint': 'http://127.0.0.1:11434',
            'model': hw['model'], 'context': hw['context'], 'threads': hw['threads'],
            'max_tokens': 6000, 'cycle_delay': 15, 'disk_mb': 1024,
            'limits': {'cpu_seconds': 15, 'wall_seconds': 25, 'ram_mb': 512,
                       'file_bytes': 8*1024*1024},
            'permissions': {'candidate_files': True, 'network': False,
                            'external_directories': []}}

def validate_config(config):
    if config['permissions'].get('network') or config['permissions'].get('external_directories'):
        raise ValueError('This release confines candidates to their workspace; external grants are unsupported')
    for name, low, high in [('cpu_seconds', 1, 120), ('wall_seconds', 2, 180), ('ram_mb', 128, 2048),
                            ('file_bytes', 1024, 32*1024**2)]:
        if not low <= config['limits'][name] <= high:
            raise ValueError(f'Invalid limit: {name}')
    if not 128 <= config['disk_mb'] <= 10240:
        raise ValueError('Disk budget must be between 128 and 10240 MB')
    if not 1024 <= config['context'] <= 32768 or not 1 <= config['cycle_delay'] <= 3600:
        raise ValueError('Invalid context size or cycle delay')
    if config['backend'] not in ('ollama', 'llama.cpp'):
        raise ValueError('Unsupported inference backend')
    LocalModel(config)  # Validate the loopback-only endpoint.

def atomic_json(path, value):
    temporary = path.with_suffix('.new')
    with temporary.open('w') as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)

class Supervisor:
    def __init__(self, data, runner_factory=Runner, model_factory=LocalModel):
        self.store = Store(data)
        self.root = self.store.root
        self.lock_file = None
        self.acquire_lock()
        self.versions = self.root/'versions'
        self.versions.mkdir(exist_ok=True)
        self.config_path = self.root/'config.json'
        self.config = json.loads(self.config_path.read_text()) if self.config_path.exists() else default_config()
        validate_config(self.config)
        atomic_json(self.config_path, self.config)
        self.runner_factory, self.model_factory = runner_factory, model_factory
        self.runner = runner_factory(self.config['limits'])
        self.benchmark_runner = None
        self.model = model_factory(self.config)
        self.thread = None
        self.paused = threading.Event()
        self.stopped = threading.Event()
        self.cycle_lock = threading.Lock()
        self.started = time.time()
        self.activity = 'Ready'
        self.agent = 'Supervisor'
        self.objective = 'Inspect source and establish measurements'
        self.state_path = self.root/'active.json'
        if not self.state_path.exists():
            initial = self.versions/'initial'
            if initial.exists():
                shutil.rmtree(initial)
            shutil.copytree(ROOT/'seed', initial, ignore=shutil.ignore_patterns('__pycache__'))
            atomic_json(self.state_path, {'active': 'initial', 'previous': None, 'pending': False})
        self.state = json.loads(self.state_path.read_text())
        if self.state.get('pending'):
            self.rollback('Interrupted deployment recovered on startup')
        self.recover_interrupted()

    def acquire_lock(self):
        if self.lock_file:
            return
        import fcntl
        self.lock_file = (self.root/'supervisor.lock').open('a+')
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another supervisor already controls this data directory')

    def close(self):
        self.stop()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3)
        if self.lock_file:
            self.lock_file.close()

    @property
    def source(self):
        return self.versions/self.state['active']

    def recover_interrupted(self):
        for experiment in self.store.experiments(100000):
            if experiment['status'] == 'running':
                committed = experiment['id'] == self.state['active'] and not self.state.get('pending')
                self.record(experiment['id'], experiment['parent'], experiment['objective'],
                            experiment['hypothesis'], {**experiment['payload'],
                            'reason': 'Recovered committed deployment' if committed else
                            'Interrupted before a durable decision'}, 'accepted' if committed else 'interrupted')

    def emit(self, kind, message, agent=None):
        self.activity = str(message)
        if agent:
            self.agent = agent
        self.store.event(kind, message)

    def save_config(self, config):
        if self.thread and self.thread.is_alive():
            raise RuntimeError('Stop the engine before changing configuration')
        validate_config(config)
        atomic_json(self.config_path, config)
        self.config = config
        self.runner = self.runner_factory(config['limits'])
        self.model = self.model_factory(config)
        self.emit('configuration', 'Configuration updated')

    def start(self):
        if self.thread and self.thread.is_alive():
            if self.stopped.is_set():
                self.activity = 'Waiting for stopped worker to exit before restart'
                return
            self.paused.clear()
            return
        if self.store.get('emergency_latched', False):
            self.activity = 'Emergency stop latched; clear it in protected controls to restart'
            return
        self.stopped.clear()
        self.paused.clear()
        self.runner = self.runner_factory(self.config['limits'])
        self.model = self.model_factory(self.config)
        self.thread = threading.Thread(target=self.loop, daemon=True, name='protected-supervisor')
        self.thread.start()
        threading.Thread(target=self.watchdog, daemon=True, name='protected-stop-watchdog').start()

    def watchdog(self):
        while not self.stopped.wait(.2):
            if self.store.get('emergency_latched', False):
                self.stop(emergency=True)
                return

    def pause(self):
        self.paused.set()
        self.emit('control', 'Pause requested; current experiment will finish')

    def resume(self):
        self.paused.clear()
        self.emit('control', 'Resumed')

    def stop(self, emergency=False):
        self.stopped.set()
        self.runner.stop()
        if self.benchmark_runner:
            self.benchmark_runner.stop()
        self.model.cancel()
        if emergency:
            self.store.set('emergency_latched', True)
        self.emit('emergency' if emergency else 'control', 'Emergency stop' if emergency else 'Stopped')

    def rollback(self, reason):
        previous = self.state.get('previous')
        if not previous:
            raise RuntimeError('No previous stable version')
        self.state = {'active': previous, 'previous': None, 'pending': False}
        atomic_json(self.state_path, self.state)
        self.store.event('rollback', reason)

    def deploy(self, identifier):
        previous = self.state['active']
        self.state = {'active': identifier, 'previous': previous, 'pending': True}
        atomic_json(self.state_path, self.state)
        try:
            health, _ = self.runner.run(self.source, {'action': 'health'})
            if health.get('protocol') != 1:
                raise ValueError('Post-deployment health check failed')
        except Exception:
            self.rollback('Post-deployment failure')
            raise
        self.state['pending'] = False
        atomic_json(self.state_path, self.state)
        self.emit('deployment', f'Deployed {identifier}; subsequent requests load the new source')

    def restore(self, identifier):
        if self.thread and self.thread.is_alive():
            raise RuntimeError('Stop before restoring a version')
        allowed = {'initial'} | {x['id'] for x in self.store.experiments(100000)
                                    if x['status'] == 'accepted'}
        if identifier not in allowed:
            raise ValueError('Only stable versions can be restored')
        self.runner = self.runner_factory(self.config['limits'])
        self.deploy(identifier)
        self.emit('rollback', f'User restored {identifier}')

    def record(self, identifier, parent, objective, hypothesis, payload, status):
        self.store.experiment(identifier, parent, objective, hypothesis, payload, status)

    def context(self, baseline):
        files = {}
        for path in sorted(self.source.rglob('*.py')):
            if path.is_symlink():
                raise ValueError('Symlink in stable source')
            files[str(path.relative_to(self.source))] = path.read_text()
        # Keep the prompt bounded on an 8 GB machine, never silently truncate a source file.
        if sum(len(v) for v in files.values()) > 80000:
            raise ValueError('Source exceeds context budget; configure a larger model before further evolution')
        history = [{'id': e['id'], 'objective': e['objective'], 'status': e['status'],
                    'reason': e['payload'].get('reason')} for e in self.store.experiments(12)]
        return {'source': files, 'baseline': baseline, 'history': history,
                'knowledge': self.store.memories(limit=6), 'hardware': hardware()}

    def write_candidate(self, destination, files):
        if not self.config['permissions']['candidate_files']:
            raise PermissionError('Candidate modifications disabled by owner')
        if not isinstance(files, dict) or not files or len(files) > 30:
            raise ValueError('Expected 1–30 source files')
        if sum(len(v.encode()) for v in files.values()) > 200000:
            raise ValueError('Candidate edit exceeds 200 KB')
        for name, content in files.items():
            path = PurePosixPath(name)
            if (path.is_absolute() or '..' in path.parts or not path.parts or
                any(p.startswith('.') for p in path.parts) or path.suffix != '.py' or
                path.parts[0] == 'protected' or len(content.encode()) > 100000):
                raise ValueError(f'Forbidden candidate path: {name}')
            ast.parse(content, filename=name)
            target = destination/str(path)
            if target.is_symlink() or any(p.is_symlink() for p in target.parents):
                raise ValueError('Symlinks forbidden')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)

    def disk_usage(self):
        return sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file())

    def benchmark(self):
        with self.cycle_lock:
            runner = self.runner_factory(self.config['limits'])
            self.benchmark_runner = runner
            try:
                result = evaluate(runner, self.source, secrets.randbits(64), model=self.config['model'])
                self.store.set('latest_benchmark', result)
                self.emit('benchmark', json.dumps(result))
                return result
            finally:
                runner.stop()
                self.benchmark_runner = None

    def cycle(self):
        with self.cycle_lock:
            if self.stopped.is_set():
                raise InterruptedError('Stopped')
            if self.disk_usage() > self.config['disk_mb']*1024**2:
                self.paused.set()
                raise OSError('Data disk budget reached; archive history or raise limit')
            parent = self.state['active']
            identifier = 'g-' + uuid.uuid4().hex[:12]
            destination = self.versions/identifier
            payload = {'conditions': {'hardware': hardware(), 'config': self.config}}
            objective, hypothesis = 'Evaluating current source', ''
            self.record(identifier, parent, objective, hypothesis, payload, 'running')
            try:
                self.emit('inspection', f'Inspecting executable source in {parent}', 'Critic')
                seed = secrets.randbits(64)
                try:
                    baseline = evaluate(self.runner, self.source, seed, model=self.config['model'])
                    self.store.set('active_failures', 0)
                except Exception:
                    failures = self.store.get('active_failures', 0) + 1
                    self.store.set('active_failures', failures)
                    if failures >= 3 and self.state.get('previous'):
                        self.rollback('Three consecutive active-version evaluation failures')
                        self.store.set('active_failures', 0)
                    raise
                payload['baseline'] = baseline
                self.store.set('latest_benchmark', baseline)
                context = self.context(baseline)
                self.emit('planning', 'Generating evidence-based objective with the local model', 'Planner')
                prompt, _ = self.runner.run(self.source, {'action': 'review_prompt', 'context': context})
                review, review_stats = self.model.generate(prompt)
                objective, hypothesis = review['objective'], review['hypothesis']
                if not all(isinstance(s, str) and 5 <= len(s) <= 4000 for s in (objective, hypothesis)):
                    raise ValueError('Invalid model-generated objective or hypothesis')
                self.objective = objective
                payload.update(review=review, review_inference=review_stats)
                self.emit('objective', objective, 'Architect')
                for role, note in review.get('roles', {}).items():
                    self.emit('collaboration', f'{role}: {note}', role)
                fingerprint = hashlib.sha256((parent+'\n'+objective+'\n'+hypothesis).encode()).hexdigest()
                if self.store.get('objective:'+fingerprint):
                    raise ValueError('Duplicate objective for unchanged source')
                self.store.set('objective:'+fingerprint, True)
                context['experiment'] = review
                self.emit('development', 'Generating executable candidate files and development tests', 'Developer')
                prompt, _ = self.runner.run(self.source, {'action': 'development_prompt', 'context': context})
                patch, patch_stats = self.model.generate(prompt)
                payload['development_inference'] = patch_stats
                proposed_digest = hashlib.sha256(json.dumps(patch['files'], sort_keys=True).encode()).hexdigest()
                if self.store.get('proposal:'+proposed_digest):
                    raise ValueError('Identical file proposal was already attempted')
                self.store.set('proposal:'+proposed_digest, True)
                shutil.copytree(self.source, destination)
                self.write_candidate(destination, patch['files'])
                changes = []
                for name in patch['files']:
                    old = (self.source/name).read_text() if (self.source/name).exists() else ''
                    new = (destination/name).read_text()
                    changes.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                       fromfile='parent/'+name, tofile='candidate/'+name))
                payload['diff'] = ''.join(changes)
                digest = hashlib.sha256(json.dumps({str(p.relative_to(destination)): p.read_text()
                    for p in sorted(destination.rglob('*.py'))}, sort_keys=True).encode()).hexdigest()
                payload['source_hash'] = digest
                if not changes or self.store.get('patch:'+digest):
                    raise ValueError('No source change or previously attempted identical candidate')
                self.store.set('patch:'+digest, True)
                self.emit('source', f'Wrote isolated candidate {identifier}: {list(patch["files"])}', 'Tester')
                self.record(identifier, parent, objective, hypothesis, payload, 'running')
                self.emit('testing', 'Running candidate development tests and protected randomized benchmarks', 'Experiment Manager')
                # Development tests are advisory. The protected suite determines acceptance.
                candidate = evaluate(self.runner, destination, seed, model=self.config['model'])
                payload['candidate'] = candidate
                accepted, reason = decide(baseline, candidate)
                payload['reason'] = reason
                payload['regressions'] = [k for k in baseline['scores'] if candidate['scores'][k] < baseline['scores'][k]]
                if self.stopped.is_set():
                    raise InterruptedError('Stopped before deployment')
                if accepted:
                    self.deploy(identifier)
                    self.store.set('latest_benchmark', candidate)
                status = 'accepted' if accepted else 'rejected'
                self.record(identifier, parent, objective, hypothesis, payload, status)
                self.store.remember(status, json.dumps({'objective': objective, 'hypothesis': hypothesis,
                                    'reason': reason, 'category': review.get('category'), 'source_hash': digest}))
                self.emit(status, f'{identifier}: {reason}', 'Memory Manager')
                self.git_snapshot(identifier)
                return status
            except Exception as exc:
                payload['reason'] = f'{type(exc).__name__}: {exc}'
                self.record(identifier, parent, objective, hypothesis, payload, 'failed')
                self.store.remember('failure', json.dumps({'objective': objective, 'reason': payload['reason']}))
                self.emit('failure', f'{identifier}: {payload["reason"]}', 'Experiment Manager')
                if destination.exists():
                    self.git_snapshot(identifier)
                raise

    def git_snapshot(self, identifier):
        """History is usable without Git; when present, archive snapshots in a separate repo."""
        if not shutil.which('git'):
            return
        archive = self.root/'source-history'
        archive.mkdir(exist_ok=True)
        env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull}
        def git(*args):
            return subprocess.run(['git', '-C', str(archive), *args], env=env,
                                  capture_output=True, timeout=15, check=True)
        try:
            if not (archive/'.git').exists():
                git('init', '-q')
            git('config', 'user.name', 'Recursive Lab')
            git('config', 'user.email', 'local@recursive.invalid')
            snapshot = archive/identifier
            if not snapshot.exists():
                shutil.copytree(self.versions/identifier, snapshot)
            git('add', '--', identifier)
            git('commit', '-q', '-m', f'Archive experiment {identifier}')
        except (subprocess.SubprocessError, OSError) as exc:
            self.store.event('archive_warning', str(exc))

    def loop(self):
        self.emit('startup', 'Autonomous engine started; no user objective required')
        initialized = False
        while not self.stopped.is_set():
            if self.store.get('emergency_latched', False):
                self.stop(emergency=True)
                break
            if self.paused.is_set():
                self.stopped.wait(.25)
                continue
            try:
                if not initialized:
                    self.model.initialize()
                    initialized = True
                    self.emit('model', f'Local model available: {self.config["model"]}')
                self.cycle()
            except Exception as exc:
                if not self.stopped.is_set():
                    self.emit('error', f'{type(exc).__name__}: {exc}')
            self.stopped.wait(self.config['cycle_delay'])
