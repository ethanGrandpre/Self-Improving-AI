# Recursive Lab

## Temporary browser edition

The separate [browser edition](https://ethangrandpre.github.io/Self-Improving-AI/) runs real JavaScript algorithm benchmarks with local history, source viewing, paired comparisons and emergency stopping. It requires no installation. It has no AI model or autonomous source modification; see [browser limitations](docs/README.md). All Python desktop application code and installers are preserved below and outside `docs/`.

A local Python application for **bounded autonomous software experimentation**. A local language model chooses an objective from the actual source, benchmark measurements and persistent experiment history, then returns executable source changes. A separate supervisor tests each candidate, records the evidence and either rejects it or atomically changes the active version.

This release is an implementation to validate on macOS, **not a demonstrated general self-improving intelligence**. No neural weights are trained. Better software is possible; continuous improvement is not guaranteed. Read [VALIDATION.md](VALIDATION.md) for the exact evidence and remaining blockers.

## Requirements and installation

- macOS 13 or newer; Apple Silicon recommended; 8 GB RAM minimum recommended.
- No paid API, administrator privileges or Homebrew required.
- Ollama is installed into a user-owned directory if absent. Default model: `qwen2.5-coder:1.5b` (quantized). One model and one inference request at a time.
- Allow several GB of free storage for Python, Qt, the local model and retained experiments.

For the downloadable source release, inspect `scripts/install.sh`, then run:

```sh
sh scripts/install.sh
```

The archive contains `SHA256SUMS`. The installer checks its source manifest, creates a Python environment, installs pinned dependencies, configures Ollama, pulls the model, initializes SQLite, and runs a sandbox/model preflight **before** activating its launcher. Existing evolution data is preserved on updates. Python 3.11–3.13 is used if available; otherwise a verified uv bootstrap installs Python 3.12. Runtime downloads need internet; inference itself is local.

`dist/install.sh`, produced by `python3 scripts/build_release.py`, embeds the complete source archive and verifies its SHA-256 before extraction. It supports delivery as a single HTTPS script. A public installation URL is not asserted in this documentation; the repository was private during development.

Launch `~/Applications/Recursive Lab.app`, or:

```sh
"$HOME/Library/Application Support/RecursiveLabInstall/recursive-lab"
```

Launching automatically starts experiments. The local model must produce valid JSON and a complete source replacement; a small model may frequently fail this. Failures are recorded, stable source stays active, and the engine tries again with history available. There is no hardcoded first improvement.

For manual setup with an existing local backend:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ollama serve
# In another terminal:
ollama pull qwen2.5-coder:1.5b
.venv/bin/python main.py --check
.venv/bin/python main.py
```

An OpenAI-compatible llama.cpp server works by setting `backend` to `llama.cpp`, `endpoint` to its loopback URL and `model` to its served model name in Settings. Remote endpoints are rejected. A model/backend change starts new measurement conditions.

## What the application does

`seed/self_ai.py` is copied into the initial editable version. Its `handle(request)` protocol provides software helper functions, collaboration/development prompt construction and a declarative dashboard layout. Ten logical roles share a model call: Planner, Architect, Researcher, Critic, Developer, Tester, Optimizer, Memory Manager, Interface Designer and Experiment Manager. Their notes are model-produced and logged. They are logical perspectives, not separately loaded neural models. Editable source can change the roles and prompt strategy.

The supervisor repeatedly:

1. Benchmarks stable code on newly randomized tasks and inspects its real Python files.
2. Asks the local model to identify an objective and measurable hypothesis using the source, measurements and past failures.
3. Asks it to implement complete changed files and optional development tests.
4. Copies stable source into an isolated candidate directory and validates file paths, size and syntax.
5. Executes the candidate in an OS sandbox, runs development tests and repeats protected benchmarks.
6. Rejects regressions and insignificant changes, or promotes a measured improvement and checks its health.
7. Preserves the source, diff, role notes, results and decision in local history, then starts another experiment.

Exact objective, proposal and source fingerprints suppress identical attempts. SQLite FTS5 retrieves persistent knowledge. Snapshots and parent identifiers preserve experimental branches, including rejected candidates; Git archives are also created if Git is available. Version numbers never count as improvement.

## Independent evaluation

Expected answers and scoring stay outside candidate processes. Each comparison uses identical randomized inputs, limits, hardware, Python version and model metadata for baseline and candidate. Three repetitions measure externally observed wall time and sampled RSS. Results include timing samples and their standard deviation.

The protected suite checks bounded application helpers:

| Category | Actual task |
| --- | --- |
| Math | Evaluate generated arithmetic expressions |
| Planning | Order randomized dependency chains |
| Memory | Retrieve a uniquely relevant record among distractors |
| Coding helper | Sort and deduplicate randomized integer lists |
| Debugging helper | Identify syntax errors and their line numbers |
| Tool reliability | Reject unsafe relative paths |
| Error recovery | Parse valid JSON and handle malformed JSON |
| Functionality | Health protocol, dashboard schema, development tests |

These tests **do not measure open-ended reasoning, code synthesis accuracy or general intelligence**. Those scores are unavailable in the UI. The tasks are narrow and not an adequate evaluator for arbitrary newly invented capabilities. Randomized inputs reduce exact answer memorization, but do not eliminate benchmark overfitting or specification gaming. The supervisor does not accept unsupported claims about new capabilities.

Acceptance requires compatibility and passing development tests; no category may decline. A candidate must improve correctness, reduce wall time by more than 10% and twice observed sample deviation, or reduce sampled peak RSS by more than 15%. More than 15% latency regression or substantial memory growth is rejected. These are conservative engineering thresholds, not statistical proof of improvement. Short-process RSS sampling and three timing repetitions have limited resolution. History may show unchanged, declined or uncertain results.

## Security boundary and recovery

The AI cannot write source directly: it returns a JSON file proposal. Candidate paths cannot escape their snapshot, contain symlinks, change protected files or introduce non-Python files. Candidate Python runs in a new process with a sanitized environment, closed inherited descriptors, CPU/time/RAM/file limits, bounded output and bounded scratch storage.

- **macOS:** a deny-by-default Seatbelt profile (`sandbox-exec`) allows runtime/source reads and scratch writes. It denies networking, process forks, signals to the supervisor, user-directory reads and protected data access. Python requests are bounded and cannot execute arbitrary terminal commands in the initial release.
- **Linux development support:** Landlock ABI 3+ and libseccomp are required; filesystem access is allowlisted and networking, process spawning, signals and tracing are denied. If either mechanism cannot be activated, execution fails closed.
- **Unsupported host:** candidate execution is refused. There is no production switch that disables the sandbox.

Seatbelt is a deprecated Apple interface; availability and exact behavior must be tested on the target macOS version. This is defense in depth for locally generated code, not a claim of resistance to unknown kernel, interpreter or sandbox vulnerabilities. Inference servers themselves are trusted local applications outside the candidate sandbox.

Only the supervisor changes `active.json`. Updates are atomic and have a pending-deployment checkpoint. Failed health checks or interrupted deployment recover the previous stable source. Three consecutive active-version evaluation failures trigger rollback if a previous stable version exists. An independent watchdog polls the persistent emergency latch while an inference request or experiment is running.

The protected Qt shell always owns emergency stop and settings. Editable code may change dashboard titles and panel order through a validated declarative schema; **arbitrary native GUI code cannot run with supervisor privileges**. Broader GUI redesign needs a richer validated schema or a separately sandboxed GUI architecture. The source viewer, results, controls and fallback cannot be hidden by candidates.

Candidate network access and external-directory grants are disabled. Configuration exposes these restrictions but rejects unsupported grants. Broad terminal execution, optional web research and arbitrary filesystem permissions were deliberately not implemented without a verified sandbox policy for them.

## Controls and storage

- Start / Pause / Resume / Stop / Emergency stop; pause finishes the current experiment.
- Benchmark, persistent memory search, source navigation, parent comparisons and unified diffs.
- Experiment decisions, raw measurements, role notes, live events and stable-version restoration.
- Model and resource configuration while stopped. Emergency latch must be explicitly cleared before restarting.

Default paths:

| Path | Contents |
| --- | --- |
| `~/Library/Application Support/RecursiveLab` | SQLite memory/history, candidate snapshots, active pointer, configuration |
| `~/Library/Application Support/RecursiveLabInstall` | Immutable application releases, Python environment, launcher and optional Ollama binary |
| `~/Applications/Recursive Lab.app` | Native desktop launcher |

Fallback commands work independently of editable code:

```sh
python main.py --headless
python main.py --status
python main.py --emergency-stop
python main.py --benchmark
python main.py --check
```

Use `--data /absolute/path` consistently for a separate profile. Emergency stop writes a persistent latch observed by the protected watchdog; it does not depend on the editable GUI. Stop the application before restoring a stable version or changing configuration. Snapshot retention is bounded by the configured disk budget; exceeding it pauses experiments instead of deleting evidence.

## Development and release verification

```sh
python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p 'test_gui.py' -v
python scripts/build_release.py
```

Tests explicitly distinguish trusted deterministic fixtures from production sandbox execution. Fixtures are not a substitute for autonomous validation. On a target Mac, run `main.py --check`, launch the GUI, observe at least two model-generated objectives, retain an actual candidate decision and confirm an intentionally failing candidate leaves the active version intact. Do not advertise the project as fully validated before those checks succeed.

Uninstall with `sh scripts/uninstall.sh`. It removes application files and preserves evolution data and shared Ollama models. Stop the app and its private Ollama service before removing binaries. Deleting persistent data is a separate user action.

## Future fine-tuning boundary

Future local fine-tuning should be an optional, separate process: export consented successful/failed experiments, curate train/validation splits, train a versioned adapter using MLX on a sufficiently provisioned Mac, then run held-out model evaluations before selecting the adapter. Record dataset, base model, training configuration and actual metrics. An 8 GB machine may not have enough memory. This release contains no training job and makes no neural improvement claims.
