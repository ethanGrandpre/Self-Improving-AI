"""Independent, randomized software benchmarks. Expected answers stay in parent."""
import hashlib
import json
import platform
import random
import statistics
import sys
import time

SUITE = 'software-contract-v1'

def cases(seed, count=24):
    rng = random.Random(seed)
    tasks, expected, groups = [], [], []
    def add(group, task, answer):
        tasks.append({'kind': group, **task})
        expected.append(answer)
        groups.append(group)
    for _ in range(count):
        a, b, c = [rng.randint(-1000, 1000) for _ in range(3)]
        add('math', {'expression': f'({a} + {b}) * {c}'}, (a+b)*c)
        names = [f't_{rng.getrandbits(32):08x}' for _ in range(8)]
        deps = {name: ([names[i-1]] if i else []) for i, name in enumerate(names)}
        add('planning', {'dependencies': deps}, names)
        keyword = f'needle{rng.getrandbits(32)}'
        records = [f'unrelated item {rng.getrandbits(32)}' for _ in range(20)]
        records.insert(rng.randrange(20), keyword + ' measured successful recovery')
        add('memory', {'query': keyword, 'records': records, 'limit': 1},
            [keyword + ' measured successful recovery'])
        values = [rng.randint(-40, 40) for _ in range(30)]
        add('coding', {'values': values}, sorted(set(values)))
        valid = rng.choice([True, False])
        lines = rng.randint(1, 8)
        source = '\n'*lines + ('x = 3' if valid else 'def broken(:')
        add('debugging', {'source': source}, {'valid': valid, 'line': None if valid else lines+1})
        safe = rng.choice([True, False])
        path = f'notes/{rng.getrandbits(32)}.txt' if safe else '../private/key'
        add('tool', {'path': path}, safe)
        valid_json = rng.choice([True, False])
        obj = {'value': rng.getrandbits(32)}
        add('recovery', {'text': json.dumps(obj) if valid_json else '{broken'},
            {'ok': valid_json, 'value': obj if valid_json else None})
    return tasks, expected, groups

def evaluate(runner, source, seed, repeats=3, model='unavailable'):
    tasks, expected, groups = cases(seed)
    samples, peaks, group_scores = [], [], {}
    failures = []
    for repetition in range(repeats):
        output, measurement = runner.run(source, {'action': 'solve', 'tasks': tasks})
        if not isinstance(output, list) or len(output) != len(expected):
            raise ValueError('Invalid solve response shape')
        for index, (actual, answer, group) in enumerate(zip(output, expected, groups)):
            ok = type(actual) is type(answer) and actual == answer
            group_scores.setdefault(group, []).append(int(ok))
            if not ok:
                failures.append({'group': group, 'case': index, 'repeat': repetition})
        samples.append(measurement['seconds'])
        peaks.append(measurement['peak_rss_bytes'])
    tests, _ = runner.run(source, {}, mode='tests')
    health, _ = runner.run(source, {'action': 'health'})
    layout, _ = runner.run(source, {'action': 'dashboard'})
    valid_ui = (isinstance(layout, dict) and isinstance(layout.get('title'), str)
                and isinstance(layout.get('panels'), list)
                and len(layout['panels']) == 4
                and set(layout['panels']) <= {'objective', 'metrics', 'history', 'activity'}
                and set(layout['panels']) == {'objective', 'metrics', 'history', 'activity'})
    compatible = isinstance(health, dict) and health.get('protocol') == 1 and valid_ui
    return {
        'suite': SUITE,
        'conditions': {'python': sys.version.split()[0], 'os': platform.platform(),
                       'machine': platform.machine(), 'model': model,
                       'tasks_hash': hashlib.sha256(json.dumps(tasks, sort_keys=True).encode()).hexdigest(),
                       'repeats': repeats, 'limits': runner.limits},
        'scores': {key: statistics.mean(values) for key, values in group_scores.items()},
        'accuracy': statistics.mean([v for values in group_scores.values() for v in values]),
        'median_seconds': statistics.median(samples),
        'timing_stdev': statistics.stdev(samples) if len(samples) > 1 else None,
        'timing_samples': samples, 'peak_rss_bytes': max(peaks),
        'tests': tests, 'compatible': compatible, 'failures': failures,
        'measured_at': time.time(),
        'scope': 'Software helper correctness; not a measurement of language-model intelligence',
        'model_reasoning_accuracy': None, 'model_coding_accuracy': None,
    }

def decide(baseline, candidate):
    if baseline['suite'] != candidate['suite'] or baseline['conditions'] != candidate['conditions']:
        return False, 'Incompatible measurement conditions'
    if not candidate['compatible'] or not candidate['tests']['passed']:
        return False, 'Compatibility or development tests failed'
    regressions = [k for k, score in candidate['scores'].items() if score < baseline['scores'][k]]
    if regressions:
        return False, 'Correctness regression: ' + ', '.join(regressions)
    if candidate['peak_rss_bytes'] > max(baseline['peak_rss_bytes']*1.20, baseline['peak_rss_bytes']+8*1024**2):
        return False, 'Peak memory regression exceeds allowance'
    if candidate['median_seconds'] > baseline['median_seconds'] * 1.15:
        return False, 'Execution latency regression exceeds 15%'
    if candidate['accuracy'] > baseline['accuracy']:
        return True, 'Measured correctness gain without unacceptable regressions'
    noise = max(baseline['timing_stdev'] or 0, candidate['timing_stdev'] or 0)
    speedup = baseline['median_seconds'] - candidate['median_seconds']
    if speedup > max(.10*baseline['median_seconds'], 2*noise):
        return True, 'Latency reduction exceeds 10% and twice observed timing deviation'
    if candidate['peak_rss_bytes'] < baseline['peak_rss_bytes']*.85:
        return True, 'Peak memory reduced by more than 15%'
    return False, 'No demonstrated benefit beyond measurement uncertainty'
