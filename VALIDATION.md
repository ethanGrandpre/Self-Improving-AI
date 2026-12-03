# Validation record

This release does **not** satisfy the request's full completion criteria yet. It supplies a runnable implementation and installer, with the boundaries below. No autonomous local-model experiment was represented as completed.

## Environment and executed checks

- Build host: Linux x86_64, Python 3.12.14, approximately 9.73 GiB host RAM. No macOS computer was available.
- Installed PySide6 6.8.3 and psutil 7.0.0 into an isolated environment.
- Native Qt application launched with its offscreen platform, rendered a screenshot, and exposed all protected controls.
- **15 automated tests passed**: two GUI integration checks, one HTTP inference protocol check, one release-integrity check, and eleven evaluator/storage/lifecycle/security checks.
- Actual randomized software helper execution achieved 100% correctness on the tested seeded fixtures. This measures helper correctness; it is not a local language model benchmark.
- Deterministic fixture source edits were executed and recorded. An intentional fixture exception preserved the stable version. Post-deployment fixture failure rolled back. Interrupted deployment recovered the prior version.
- Tested exact duplicate memory suppression, SQLite restart persistence, FTS retrieval, forbidden paths/symlinks, incompatible benchmark rejection, no-gain rejection and durable emergency stopping.
- Source compiled; shell scripts passed `sh -n`. Generated release manifests and embedded payload are verified in packaging tests.
- The Ollama v0.13.0 macOS archive was retrieved over HTTPS; its actual SHA-256 matched `fa4ca04c48453c5ff81447d0630e996ee3e6b6af76a9eba52c69c0732f748161`. Its expected `ollama` binary exists in the archive.
- Verified both pinned uv macOS asset digests against actual upstream checksum files.

The HTTP protocol tests use a fake loopback server and the lifecycle tests use explicit deterministic test doubles. Those are engineering tests, **not evidence of autonomous model-driven improvement**. Their bypass of isolation exists only inside `tests/test_system.py`; no production configuration supports unsandboxed candidates.

## Production preflight result

`main.py --check` on this build host returned failure, as intended:

1. The host does not allow the required Landlock ABI; candidate execution refused before importing editable code.
2. There was no local model server; the loopback connection was refused.

An attempted model-download request to Hugging Face was denied by the environment network policy. No paid API or remote model substituted for local inference.

## Initial validation checklist

| Requested operation | Evidence/status |
| --- | --- |
| Launch graphical interface | Executed offscreen on Linux; screenshot retained |
| Initialize a real local model | **Not validated**; no installed model/server |
| Generate first objective independently | Implemented; **not validated with a real model** |
| Inspect actual source | Executed in trusted fixture lifecycle tests |
| Create experimental version | Executed in trusted fixture lifecycle tests |
| Modify executable source | Executed in trusted fixture lifecycle tests |
| Execute tests | 15 project tests passed; candidate test discovery implemented |
| Produce benchmarks | Actual helper execution/timing/RSS measured in trusted fixtures; production sandbox unavailable here |
| Accept/reject from results | Comparison rules and fixture decisions tested; real-model candidate not validated |
| Update evolution display | GUI tests populated history, source diff, memory and plot from real fixture records |
| Continue to a second independent objective | Implemented loop; **not validated with a real model** |
| Recover from failing modification | Intentional fixture crash, failed deployment and interrupted deployment tested |

## Remaining requirements and limitations

- Clean macOS installation, Seatbelt confinement, Apple Silicon memory use, model initialization and at least two autonomous experiments need execution on compatible hardware.
- Randomized protected helper benchmarks are narrow; they do not evaluate arbitrary reasoning, general code generation, newly invented capabilities or general intelligence. Model reasoning/coding metrics remain unavailable.
- Editable GUI changes are restricted to a validated title and panel-order schema; arbitrary Qt rewrites are not deployed. Protected controls and truthful measurements remain in the supervisor shell.
- Candidate tools can use Python and scratch files within the sandbox. General terminal execution, user-granted external directories, candidate network access and optional web research are unsupported in this release.
- The disk quota pauses when accumulated data exceeds budget; automatic archival/export is not implemented. History is preserved and the UI shows the latest 200 experiments.
- Small-model code-generation quality and useful improvement yield are unproven. The system may repeatedly reject experiments. There is no promise that an accepted improvement will occur.
- Fine-tuning is documented as a future separate architecture; no model training is performed.
- The repository was private during development. Publication must retain that privacy unless explicitly authorized otherwise. A no-login installer URL cannot be verified for a private GitHub release.

Do not describe this version as a completed or demonstrated general recursive self-improving AI. The next required validation is a clean macOS run with local inference and preserved actual experiment evidence.
