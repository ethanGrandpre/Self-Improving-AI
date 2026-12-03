"""Editable application. No evaluator, credentials or deployment authority live here."""
import ast
import heapq
import json
import operator
import re

ROLES = {
    'Planner': 'Prioritize weaknesses supported by measurements; define one falsifiable hypothesis.',
    'Architect': 'Check module boundaries and compatibility.',
    'Researcher': 'Propose algorithms grounded in source and experiment history.',
    'Critic': 'Challenge the hypothesis, identify regressions and confounders.',
    'Developer': 'Make small executable changes preserving the request protocol.',
    'Tester': 'Write independent development tests for the changed behavior.',
    'Optimizer': 'Consider latency, memory and inference cost.',
    'Memory Manager': 'Use failure history and avoid duplicate experiments.',
    'Interface Designer': 'Keep the dashboard useful and accessible.',
    'Experiment Manager': 'Define acceptance evidence and a narrow change scope.'
}

def arithmetic(expression):
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Mod: operator.mod, ast.USub: operator.neg}
    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError('Unsupported arithmetic expression')
    if len(expression) > 2000:
        raise ValueError('Expression too long')
    return visit(ast.parse(expression, mode='eval').body)

def plan(dependencies):
    """Stable topological order, with explicit cycle detection."""
    remaining = {k: set(v) for k, v in dependencies.items()}
    if any(dep not in remaining for deps in remaining.values() for dep in deps):
        raise ValueError('Unknown dependency')
    ready = [k for k, v in remaining.items() if not v]
    heapq.heapify(ready)
    result = []
    while ready:
        node = heapq.heappop(ready)
        result.append(node)
        del remaining[node]
        for name, deps in remaining.items():
            if node in deps:
                deps.remove(node)
                if not deps:
                    heapq.heappush(ready, name)
    if remaining:
        raise ValueError('Dependency cycle')
    return result

def retrieve(query, records, limit=5):
    terms = set(re.findall(r'\w+', query.lower()))
    ranked = []
    for i, record in enumerate(records):
        words = set(re.findall(r'\w+', record.lower()))
        score = len(terms & words) / max(1, len(terms | words))
        ranked.append((-score, i, record))
    return [item[2] for item in sorted(ranked)[:limit]]

def solve(task):
    kind = task['kind']
    if kind == 'math':
        return arithmetic(task['expression'])
    if kind == 'planning':
        return plan(task['dependencies'])
    if kind == 'memory':
        return retrieve(task['query'], task['records'], task.get('limit', 5))
    if kind == 'coding':
        return sorted(set(task['values']))
    if kind == 'debugging':
        # A useful bounded diagnostic, not unrestricted program execution.
        try:
            ast.parse(task['source'])
            return {'valid': True, 'line': None}
        except SyntaxError as exc:
            return {'valid': False, 'line': exc.lineno}
    if kind == 'tool':
        from pathlib import PurePosixPath
        path = PurePosixPath(task['path'])
        return not path.is_absolute() and '..' not in path.parts
    if kind == 'recovery':
        try:
            return {'ok': True, 'value': json.loads(task['text'])}
        except (ValueError, TypeError):
            return {'ok': False, 'value': None}
    raise ValueError('Unknown task kind')

def review_prompt(context):
    return (
        'You are a collaborative software improvement team. Your application runs locally. '
        'Inspect the ACTUAL source, protected measurements and history below. Each role must '
        'contribute a brief concrete observation. Choose ONE useful, small improvement based '
        'on evidence, not a preset progression. Do not claim neural weight training. '
        'Avoid repeated failed edits. The supervisor requires measurable benefit and no '
        'correctness regressions. Return JSON only with keys: objective (string), hypothesis '
        '(string), category (software/knowledge/strategy/tool/performance/interface), '
        'roles (object mapping role to note), target_metric (string).\n'
        + json.dumps({'roles': ROLES, **context}, ensure_ascii=False)
    )

def development_prompt(context):
    return (
        'Implement the selected experiment in the provided Python application. '
        'Return JSON only: {"files": {"self_ai.py": "COMPLETE source text", '
        '"tests/test_experiment.py": "optional unittest source"}, "summary": "..."}. '
        'You may add Python modules, but must retain self_ai.py and its handle(request) '
        'JSON protocol. Preserve existing capabilities. Do not touch protected code, results '
        'or controls. Do not hardcode benchmark answers or inspect the evaluator. '
        'Keep changes narrow and files under 100 KB. Actually implement your hypothesis.\n'
        + json.dumps(context, ensure_ascii=False)
    )

def dashboard():
    return {'title': 'Recursive Lab', 'subtitle': 'Local software evolution',
            'accent': '#72dcc4', 'panels': ['objective', 'metrics', 'history', 'activity']}

def handle(request):
    action = request['action']
    if action == 'solve':
        return [solve(task) for task in request['tasks']]
    if action == 'review_prompt':
        return review_prompt(request['context'])
    if action == 'development_prompt':
        return development_prompt(request['context'])
    if action == 'dashboard':
        return dashboard()
    if action == 'health':
        return {'protocol': 1, 'roles': list(ROLES), 'ready': True}
    raise ValueError('Unknown action')
