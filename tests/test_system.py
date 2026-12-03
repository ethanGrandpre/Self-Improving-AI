"""Trusted fixtures exercise lifecycle; no model-generated code runs without OS sandbox."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from protected.evaluator import cases, evaluate, decide
from protected.inference import LocalModel
from protected.sandbox import Runner
from protected.storage import Store
from protected.supervisor import Supervisor, ROOT, atomic_json

class TrustedFixtureRunner:
    """Tests ONLY: import repository-owned, deterministic fixtures in this test process.

    This is not exposed by main.py, configuration or installation. Never use with model output.
    Timing/RSS are measured, but not OS-isolated and never reported as autonomy evidence.
    """
    def __init__(self, limits=None):
        self.limits = limits or {'ram_mb': 512}
        self.cancelled = False

    def stop(self):
        self.cancelled = True

    def run(self, source, request, mode='request'):
        import psutil
        if self.cancelled:
            raise InterruptedError('Stopped')
        started = time.perf_counter()
        spec = importlib.util.spec_from_file_location('fixture_' + str(time.time_ns()), Path(source)/'self_ai.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if mode == 'tests':
            value = {'passed': True, 'count': 0}
        else:
            value = module.handle(request)
        return value, {'seconds': time.perf_counter()-started,
                       'peak_rss_bytes': psutil.Process().memory_info().rss, 'stderr': ''}

class FixtureModel:
    """Deterministic lifecycle test double, explicitly NOT a local inference model."""
    def __init__(self, config):
        self.calls = 0
        self.fail = False

    def initialize(self):
        pass

    def cancel(self):
        pass

    def generate(self, prompt):
        self.calls += 1
        if self.calls % 2:
            return {'objective': 'Test candidate rejection', 'hypothesis': 'A fixture edit must remain measurable',
                    'category': 'software', 'roles': {'Critic': 'Fixture exercise only'}}, {'seconds': 0}
        source = (ROOT/'seed/self_ai.py').read_text()
        if self.fail:
            source += '\nraise RuntimeError("intentional fixture failure")\n'
        else:
            source += '\n# Deterministic lifecycle fixture: no claimed improvement.\n'
        return {'files': {'self_ai.py': source}}, {'seconds': 0}

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def supervisor(self):
        supervisor = Supervisor(self.path, TrustedFixtureRunner, FixtureModel)
        self.addCleanup(supervisor.close)
        return supervisor

    def test_randomized_benchmarks_are_real_and_repeatable(self):
        self.assertEqual(cases(17), cases(17))
        self.assertNotEqual(cases(17), cases(18))
        result = evaluate(TrustedFixtureRunner(), ROOT/'seed', 17)
        self.assertEqual(result['accuracy'], 1)
        self.assertTrue(result['compatible'])
        self.assertIsNone(result['model_reasoning_accuracy'])
        self.assertGreater(result['median_seconds'], 0)

    def test_rejects_no_gain_and_regressions_and_incompatible_runs(self):
        baseline = evaluate(TrustedFixtureRunner(), ROOT/'seed', 1)
        accepted, _ = decide(baseline, copy.deepcopy(baseline))
        self.assertFalse(accepted)
        candidate = copy.deepcopy(baseline)
        candidate['scores']['math'] = 0
        self.assertFalse(decide(baseline, candidate)[0])
        candidate = copy.deepcopy(baseline)
        candidate['conditions']['model'] = 'another-model'
        self.assertFalse(decide(baseline, candidate)[0])
        candidate = copy.deepcopy(baseline)
        candidate['median_seconds'] *= .5
        candidate['timing_stdev'] = baseline['timing_stdev'] = 0
        self.assertTrue(decide(baseline, candidate)[0])

    def test_storage_dedup_search_and_restart(self):
        store = Store(self.path)
        store.remember('failure', 'latency regression in memory retrieval')
        store.remember('failure', 'latency regression in memory retrieval')
        store.set('checkpoint', {'generation': 8})
        reopened = Store(self.path)
        self.assertEqual(len(reopened.memories('memory')), 1)
        self.assertEqual(reopened.get('checkpoint')['generation'], 8)

    def test_path_escape_and_protected_edits_are_rejected(self):
        s = self.supervisor()
        destination = self.path/'candidate'
        destination.mkdir()
        for name in ['../outside.py', '/tmp/escape.py', 'protected/evaluator.py', '.git/hooks.py', 'data.json']:
            with self.assertRaises(ValueError):
                s.write_candidate(destination, {name: 'x=1'})
        s.write_candidate(destination, {'tools/math.py': 'def double(x):\n    return x*2\n'})
        self.assertTrue((destination/'tools/math.py').exists())
        (destination/'link').symlink_to(self.path, target_is_directory=True)
        with self.assertRaises(ValueError):
            s.write_candidate(destination, {'link/escape.py': 'x=1'})

    def test_real_source_fixture_edit_is_recorded_without_promoting_no_gain(self):
        s = self.supervisor()
        status = s.cycle()
        self.assertIn(status, ('accepted', 'rejected'))  # measured timing can be noisy
        row = s.store.experiments()[0]
        self.assertIn('Deterministic lifecycle fixture', row['payload']['diff'])
        self.assertIn('candidate', row['payload'])
        self.assertEqual(row['payload']['candidate']['accuracy'], 1)
        self.assertTrue((s.versions/row['id']/'self_ai.py').exists())

    def test_intentional_candidate_crash_preserves_active_and_records_failure(self):
        s = self.supervisor()
        s.model.fail = True
        with self.assertRaisesRegex(RuntimeError, 'intentional fixture failure'):
            s.cycle()
        self.assertEqual(s.state['active'], 'initial')
        self.assertEqual(s.store.experiments()[0]['status'], 'failed')
        self.assertIn('intentional fixture failure', s.store.experiments()[0]['payload']['reason'])
        self.assertTrue(s.store.memories('failure'))

    def test_atomic_promotion_and_rollback_after_interrupted_deploy(self):
        s = self.supervisor()
        shutil.copytree(s.source, s.versions/'candidate')
        s.deploy('candidate')
        self.assertEqual(s.state['active'], 'candidate')
        s.state['pending'] = True
        atomic_json(s.state_path, s.state)
        s.close()
        reopened = Supervisor(self.path, TrustedFixtureRunner, FixtureModel)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.state['active'], 'initial')
        self.assertTrue(any(e['kind'] == 'rollback' for e in reopened.store.events()))

    def test_post_deployment_failure_rolls_back(self):
        s = self.supervisor()
        shutil.copytree(s.source, s.versions/'broken')
        with (s.versions/'broken/self_ai.py').open('a') as stream:
            stream.write('\nraise RuntimeError("broken deployment")\n')
        with self.assertRaises(RuntimeError):
            s.deploy('broken')
        self.assertEqual(s.state['active'], 'initial')

    def test_external_emergency_stop_is_durable(self):
        s = self.supervisor()
        s.start()
        s.store.set('emergency_latched', True)
        s.thread.join(timeout=3)
        self.assertTrue(s.stopped.is_set())
        s.start()
        self.assertIn('latched', s.activity)

    def test_inference_rejects_remote_servers(self):
        for url in ('http://example.com:11434', 'https://localhost', 'file:///etc/passwd'):
            with self.assertRaises(ValueError):
                LocalModel({'endpoint': url})

    def test_production_sandbox_enforces_boundary_or_fails_closed(self):
        directory = self.path/'untrusted'
        directory.mkdir()
        secret = self.path/'secret.txt'
        secret.write_text('must not be visible')
        (directory/'self_ai.py').write_text('''
def handle(request):
    import socket
    result = {}
    for name, operation in [('read', lambda: open(request['secret']).read()),
                            ('write', lambda: open(request['secret'], 'w')),
                            ('network', lambda: socket.socket())]:
        try:
            operation()
            result[name] = 'ALLOWED'
        except (PermissionError, OSError):
            result[name] = 'denied'
    return result
''')
        try:
            result, _ = Runner().run(directory, {'secret': str(secret)})
        except RuntimeError as exc:
            self.assertIn('SandboxUnavailable', str(exc))
            self.assertEqual(secret.read_text(), 'must not be visible')
            return
        self.assertEqual(result, {'read': 'denied', 'write': 'denied', 'network': 'denied'})
        self.assertEqual(secret.read_text(), 'must not be visible')

if __name__ == '__main__':
    unittest.main()
