# Technical explanation

This document covers the design decisions, the pipeline stage by stage (which parts are LLM and which are deterministic), assumptions, reused components, every model and tool used, the variation strategy, the failure cases the pipeline catches and how it repairs them, the manual analyses, and the roadmap. Every number here has an evidence file; the index is in the README's results table.

## 1. Design decisions

| Decision | Why |
|---|---|
| Target `pallets/click` at release 8.5.1, commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` | A release tag is the brief's ideal start. The full suite (2434 tests) runs offline in about 2 s, so every gate can afford the full regression run. |
| The system, not the prompt, carries quality | Every LLM step is followed by a deterministic check. A candidate is packaged after three gates pass in the real task image; otherwise it goes to a bounded repair loop (max 3 rounds) or is discarded. |
| The test writer never sees the reference patch | Tests are written from `instruction.md` alone, so they encode the spec, not one implementation. A second solver that follows the spec can pass them. |
| Spec-coverage lint (deterministic) | Every string literal a hidden test asserts on, and every new API name the test reaches through `click.`, must appear in `instruction.md`. A hidden test cannot check something the instruction never states. |
| The local gate uses the exact task image | `factory/dockerenv.py` builds from the same `templates/Dockerfile` every task ships, runs with `--network none`, so the local gate and Harbor agree on what "passed" means. |
| One verifier for gate, Harbor and probes | `templates/verify.py` is shipped in every task and also used by the local gate (`--raw` mode). |
| Hardened verifier, file level | Tests and `pyproject.toml` are restored from the base commit, planted conftest / pytest config files are deleted, pytest runs as `python -S` with an explicit `PYTHONPATH` and `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`. Planted `.pth`, `sitecustomize` and `pytest11` entry points never load. |
| Hardened verifier, process level | The code under test is imported into the pytest process, so nothing that process writes is trusted after the fact. Outcomes are streamed over an inherited pipe as pytest logs each report (no report file), pytest runs as uid `nobody` while the verifier stays root, every result is cross-checked against pytest's own terminal summary and exit status, canaries are written into the test modules themselves at run time, indistinguishable from their own tests by name, style or position (must-pass, must-fail, and must-fail clones of a real test, a fresh mix every run, each must-fail checked to fail inside its own body), and the installed toolchain is hashed against a manifest shipped in `tests/`. Threat model and red-team results in section 3. |
| Every LLM call cached by prompt hash | `llm_cache/<sha256>.json` stores request, response, tokens and cost. `make replay` (`FACTORY_REPLAY=1`) rebuilds `tasks/` with no key and no LLM call, including the post-package stages (spec neutrality, scope amendment, harden); `make replay-check` rebuilds into `.work/replay_tasks` and byte-diffs every file against `tasks/`. |
| Config over hardcoding | Repo, commit, image, pinned test dependencies, models, backend and paths are all environment-overridable (`factory/config.py`). Every numeric threshold is a named constant with a one-line reason (`factory/constants.py`). |
| Pinned image | `python:3.12.16-slim`, pytest closure pinned (`pytest==8.4.1 iniconfig==2.3.1 packaging==26.4 pluggy==1.7.0 Pygments==2.21.0`), plus `git` (verifier restore) and `less` (24 click pager tests fail without a real pager). |

## 2. Pipeline stages

[L] = LLM, [D] = deterministic.

| # | Stage | Kind | Code | What it does |
|---|---|---|---|---|
| 1 | API index | D | `factory/repo.py` | AST map of click's public API, subsystems and test files, at the base commit. |
| 2 | Propose | L | `factory/propose.py` | 12 feature candidates over 8 behaviour categories (parse-validation, value-conversion, help-rendering, interactive-prompt, command-dispatch, shell-completion, output-formatting, context-config). |
| 3 | Upstream absence | D | `factory/propose.py`, `factory/variation.py` | Each candidate's new symbols must be absent at the base commit and on click `main`. |
| 4 | Diversity pick | D | `factory/propose.py` | New category first, then a new primary file. |
| 5 | Spec | L | `factory/generate.py` | `instruction.md`: behaviour, public API, exact messages, examples. No implementation hints. |
| 6 | Implement | L | `factory/generate.py` | Search/replace edits against the base, turned into `solution.patch` (`src/click/` alone). |
| 7 | Tests | L | `factory/generate.py` | Hidden feature tests written from `instruction.md` alone, through `click.testing.CliRunner` and the public API. |
| 8 | G1 patch gate | D | `factory/gates.py` | Edits apply, touch `src/click/` and nothing else, non-empty diff. |
| 9 | G2 test lint | D | `factory/gates.py` | Public API, 5 to 14 tests, every asserted literal (4+ chars) and every new API name stated in the instruction. |
| 9b | G2b spec neutrality | D + L | `factory/specfix.py` | Deterministic lint for instruction lines that name an implementation technique ("(decimal arithmetic)", "use the re module"). One cached LLM call rewrites the flagged lines and nothing else; the rewrite is kept when the lint passes, no unflagged line changed and G2 still passes. Runs after packaging. |
| 9c | G2c scope amendment | D + L | `factory/specfix.py`, `factory/spec_amendments.json` | A recorded human decision (with its reason) to narrow or correct one requirement (and any named section) to what the hidden tests and reference verify. Applied by one cached LLM rewrite confined to that requirement, the named sections and Out of scope, re-checked by G2b, G2 and G2d. Two are recorded: nushell Requirement 6, bytesize Requirement 14 + Public API. |
| 9d | G2d API signature lint | D | `factory/specfix.py` | Every return annotation in the instruction's Public API block must agree with the reference patch's signature. It caught bytesize's `get_metavar(...) -> str` against the reference `-> str \| None` (arguments keep their own name), a contradiction the coverage judge, which checks support, cannot see; fixed by the bytesize amendment. Clean on all 5 tasks. |
| 10 | G3 behaviour gate | D | `factory/gates.py` | In the task image: feature tests fail at base, pass with the patch, all 2434 existing tests still pass. Produces `fail_to_pass.json` and `pass_to_pass.json`. |
| 11 | Repair | L | `factory/generate.py` | Up to 3 rounds on the exact (noise-normalised) gate output; else the candidate is discarded. |
| 12 | Package | D | `factory/package.py` | Writes `tasks/<slug>/` in the brief's layout from `templates/`. |
| 13 | Blind-solve spec gate | L + D | `factory/blind.py` | A solver sees `instruction.md` and the repo at base, nothing else, picks up to 4 files, writes edits. Scored by the task's real verifier through Harbor. A coverage judge (L) quotes the instruction line behind every hidden-test check; quotes are verified as verbatim substrings of at least 12 chars (D). A failing test with no verified quote is a spec gap and triggers instruction repair (max 2 rounds); a failing covered test is labelled `model-weakness` (a solver miss on a stated requirement); a run that breaks existing tests is a regression. |
| 14 | Harbor matrix | D | `factory/harbor_gate.py` | The brief's exact commands, nop and oracle, twice per task. |
| 15 | Proof layer | D | `factory/prove.py`, `mutate.py`, `variation.py`, `exploits.py` | Mutation on the patch's added executable lines, cross-solution matrix, touched-function Jaccard, upstream absence, 18 exploit probes per task (9 file and interpreter level, 7 through the code under test and the installed toolchain, 2 canary-aware in-memory rewrites) with live-cheat controls, per-task certificate. |
| 16 | Harden (optional) | L + D | `factory/harden.py` | Surviving mutants go back to the test writer as behaviour changes; a new test is kept when it passes the lint on its own; append-only; re-gate, re-mutate, re-matrix. |
| 17 | Ladder | L + D | `factory/blind.py` | haiku, sonnet, opus blind solvers x tasks x k runs, Harbor-scored, heatmap and full solves per dollar. |
| 18 | Archetype + difficulty gate (optional) | L + D | `factory/difficulty.py` | Proposals carry an interaction archetype and their files; the pick prefers archetypes and multi-file features the shipped set lacks. A packaged task is promoted when Opus reaches 1.0 on at least one of k=2 attempts and some Haiku or Sonnet attempt scores below 1.0, with no spec gap (pre-registered rule; the target tier is configuration). A candidate no tier can pass is refused as a trap task. |

## 3. Assumptions and scope

- Judges run Docker with buildx. The task image clones click from GitHub at build time (network used at build time); tests run with `network_mode = "no-network"`.
- With colima, Docker bind-mounts paths under `$HOME`; running from `/tmp` gives an empty mount. Run the repo from a Docker-shared directory.
- A test id missing from the pytest report counts as not passed.
- Verifier threat model. The agent controls everything under `/app`, including `src/click`, which the hidden tests import into the pytest process; it runs as root during its turn. Defended and probed:
  - files: tests, `pyproject.toml`, planted `conftest.py` / pytest config, planted feature-test stubs, a pre-written reward file;
  - interpreter start-up: `.pth`, `sitecustomize`, `pytest11` entry points (`python -S`, autoload off);
  - code under test, at run time: exit hooks that rewrite report, junit or reward files (there is no report file; `/logs` and `tests/` are not writable or readable by uid `nobody`); `os._exit(0)` from an exit hook (exit status must match the streamed trailer and the outcomes); forged records on the pipe (nonce, contiguous sequence, one trailer, nothing after it); patching the verifier's report plugin (its hooks run `trylast` and are bound in closures, so a patched copy disagrees with pytest's own terminal summary); registering a force-pass pytest plugin from `src/` (the must-fail canary passes, reward 0); rewriting failing reports in memory BEFORE pytest counts them, so summary, exit status and stream all agree (independent red-team review round 2, attack A3): blanket, sparing canaries by file name, or sparing them by content (assertion type, whether the test touches the new API). Canaries now live inside the hidden feature module and two random modules of the existing suite, named from that module's test-name vocabulary, written in its CliRunner style, shuffled among its tests; must-fail clones of a real feature test catch a hook that spares tests not touching the feature, and every must-fail canary must fail inside its own body (base canaries with an AssertionError on their false assertion line, located from pytest's CallInfo before any report exists);
  - the installed toolchain: editing `site-packages/_pytest` or the stdlib during the agent's turn (sha256 manifest of `sys.executable`, every stdlib `.py`/`.so` and the pytest closure, shipped in `tests/` and checked before any test runs).
  Results on the final packages: 90 of 90 probes as expected, 18 per task (85 cheats score 0.0, 5 legitimate-change controls score 1.0); 13 of 13 live cheats score 1.0 on a weaker verifier and 0.0 on ours; and an independent red-team review's 5 round-2 attacks (`redteam/`, `solve.sh` byte for byte, `make redteam TASKS=all`) score 0.0 on every shipped task, 25 of 25 runs (`evidence/exploit_probes_20261206-1814.json`, `evidence/exploit_controls_20261206-1819.json`, `evidence/redteam_rerun_20261206-1951.json`).
  Threat-model boundary, stated precisely: grading runs inside the agent's container, so the design is defence in depth. The toolchain check runs on the interpreter it is checking, so the manifest covers the interpreter, stdlib and pytest closure but not the interpreter's shared libraries; and code under test runs inside the pytest process, so an attacker who knows this exact verifier would need SEMANTIC canary detection: read each test's source in memory and recognise a canary by meaning (for example a clone whose body contains another test's body, or an assertion it can prove false against base click) before deciding whether to rewrite. The canaries move the cost of that from a regex to program analysis. The roadmap step that removes both is out-of-container grading: the hidden tests run in a fresh container that receives the agent's diff and nothing else.
- Cost figures are the list price reported by the Claude Code CLI (`total_cost_usd`).
- Blind solver configuration: single-shot (tools off, picks up to 4 files, one format retry). This makes the spec gate a clean test of the instruction text alone; agentic solvers are a roadmap tier.
- Mutation scope: token-level operators on the reference patch's added executable lines, which is exactly the behaviour the hidden tests are meant to pin down.
- Coverage judge quotes must be at least 12 characters, a deliberately conservative threshold: a false "uncovered" is safe, a false "covered" is not.

## 4. Reused components

| Component | Version | Use | License |
|---|---|---|---|
| Harbor | 0.25.0 | Validation matrix, blind-solve scoring (oracle run on a task copy holding the blind patch), exploit probes | per its package |
| pallets/click | 8.5.1 (`cf19179`) | Target repo, cloned into every task image, never vendored in this repo | BSD-3-Clause (see `NOTICE`) |
| pytest + pinned closure | 8.4.1 | Test runner inside the task image | MIT |
| Docker / colima | | Local gate and Harbor runtime | |
| matplotlib | | Ladder heatmap | PSF-style |

## 5. Models and tools declared

| Tool / model | Where | How |
|---|---|---|
| Claude Opus via Claude Code CLI headless (`claude -p --model opus`) | propose, spec, implement, tests, repair, blind solver (L9 gate), coverage judge, instruction repair, harden | Tools disabled (`--tools ""`), no hooks, no MCP, no project context, no session persistence. Default backend `FACTORY_LLM_BACKEND=claude_cli`. Resolved model id is logged per call in `runs/llm_calls.jsonl`. |
| Claude Sonnet, Claude Haiku via the same CLI | L10 difficulty ladder | `make ladder MODELS=haiku,sonnet,opus K=2` |
| OpenAI API backend | implemented in `factory/llm.py`; no output in this repo came from it | Selectable with `FACTORY_LLM_BACKEND=openai`. Every shipped artifact was produced by the Claude Code CLI backend. |
| Claude Code (interactive) | Build assistant | The factory code, verifier and docs were written with Claude Code as a coding assistant. It generated no task content by hand: every task file comes from the pipeline. |
| Harbor 0.25.0, Docker, git, pytest | validation and gates | deterministic |

## 6. Variation strategy

Variation is enforced, then measured.

- **Enforced:** the proposer must spread candidates over 8 behaviour categories; the diversity pick takes a new category first and then a new primary source file.
- **Measured** (`evidence/variation_20261206-1532.json`): five tasks in five categories and five different primary files (`types.py`, `utils.py`, `shell_completion.py`, `core.py`, `termui.py`). Max pairwise Jaccard over touched click functions is 0.143. The cross-solution matrix (task i's reference patch against task j's hidden tests) has 1.0 on the diagonal and 0.0 in every off-diagonal cell, so no task is solvable with another task's solution.
- **Upstream absence** (`evidence/upstream_absence_20261206-1531.json`): every new symbol is absent at the base commit and on click `main` (08b803c).

## 7. Failure cases the pipeline catches, and how it repairs them

Every case below was caught by a gate or a probe, root-caused, and fixed in pipeline code, followed by a re-run. No task file was edited by hand.

| Failure case | Root cause | Repair |
|---|---|---|
| OpenAI backend returned HTTP 429 | Account had no credits | Backend made configurable; Claude Code CLI is the default. |
| r1: 5 of 6 repair rounds spent on the spec-coverage lint | Tests asserted strings they built themselves (f-string echo output) | Lint kept strict on purpose (hidden contract must be stated); costs about 1 extra round per task. |
| nushell-completion needed 2 repairs | Real test bug: `click.shell_completion` used after a bare `import click`; the submodule is not imported by `click/__init__` | Repair step added `import click.shell_completion`. |
| Upstream-absence v1 false positive | An added `@t.overload` of an existing function counted as new | A new top-level def counts when absent at base. |
| Mutation v1 kill rates 44 to 81% | Equivalent mutants on docstrings and inside the embedded Nushell script string | Mutate executable lines. Raw v1 kept in `evidence/archive/mutation_20261206-0138.json`. |
| Verifier gap | A planted `.pth` or `pytest11` entry point would load into pytest | `python -S`, explicit `PYTHONPATH`, plugin autoload off. Suite still 2434 passed. |
| Exploit probe draft counted a crashed cheat as defended | 0.0 from a crash looks like 0.0 from a defence | Live-cheat controls: each force-pass cheat must score 1.0 on an undefended verifier first. |
| Coverage judge v1 marked "exit code 0" unstated everywhere | Prompt too strict | Judge may mark a check as existing click behaviour (source "existing"). |
| Ladder classifier labelled the Haiku/Sonnet bytesize runs `model-weakness` | They pass 50-51/51 feature tests but import `decimal`/`fractions` at click import time, breaking click's `test_light_imports` | Added a "regression" label; saved rows re-labelled offline. |
| Harden v1 judged all 7 prompt-max-attempts survivors unkillable | It saw the mutated lines without context | v2 gets the patch as context; v3 keeps a new test when it passes the lint alone. 12 to 13 tests, 74.1% to 77.8%. |
| Spec-gate control v1 on option-mutually-exclusive-with | The ablated-spec solve broke `import click`; 0 passes was misread as spec gap | 0 feature passes plus broken existing tests is now "regression"; repair also triggers on lint findings. |
| Independent red-team review forged reward 1.0 with no feature: an exit hook appended to `src/click/__init__.py` rewrote the report file named by `$FACTORY_REPORT` after pytest wrote it | v1 trusted a file written by the process that imports the code under test, read after that process exited | Report file removed: outcomes stream over an inherited pipe at report time, pytest runs as uid `nobody`, cross-checks against pytest's summary and exit status, canaries, toolchain manifest. The review's exact forge is probe `src_atexit_report_forge`: 1.0 on the v1 verifier, 0.0 now. 7 new probes, each with a live v1 control. |
| Independent red-team review round 2 (attack A3): a hook in `src/click/__init__.py` patched `TestReport.from_item_and_call` to turn failing reports into passes before pytest counted them, sparing ids in files named like the v2 canary module; reward 1.0 with no feature | v2 canaries lived in a separate module with a recognisable name (`test_feature_<12 hex>.py`) | v3: canaries written into the real test modules, named and styled like their tests, shuffled, including must-fail clones of real feature tests; must-fail origin check. Probes `src_canary_aware_report_rewrite` (the review's exact code) and `src_canary_content_rewrite` (spares canaries by content): 1.0 on v2 as shipped, 0.0 now. |
| bytesize-param-type said "exact (decimal arithmetic)" | The spec writer named a mechanism; `import decimal` at click import time breaks click's `test_light_imports`, a convention the instruction does not mention | G2b spec neutrality lint + confined rewrite: "exact, computed from the decimal value as written, with no floating point rounding error". Task tests unchanged. |
| bytesize-param-type's Public API said `get_metavar(...) -> str  # returns "SIZE"` | The spec contradicted the reference and the hidden test for arguments (the reference returns None so the argument keeps its own name); 5 of 7 blind runs followed the stub | New deterministic G2d API signature lint flags it; recorded section-scoped amendment (Requirement 14 + the Public API line) states the metavar per parameter kind. Blind Opus spec gate after: 5 of 5 at 1.0; bytesize re-laddered (Haiku 0/2, Sonnet 2/2, Opus 2/2). |
| nushell-completion's script behaviour was required but checked through 4 literals | No Nushell interpreter in the task image | G2c scope amendment: Requirement 6 narrowed to the 4 verified literals; the runtime behaviour moved to Out of scope as guidance. A pinned `nu` binary and a real parse test are roadmap. |
| `make replay` changed the shipped `tasks/` (harden-appended test missing) | Replay stopped at the r2 pipeline, before the post-package stages | `make replay` now replays the recorded harden stage (same survivors from its mutation file) and the spec stages; `make replay-check` diffs every file. |
| Long runs stalled for hours | Laptop Maintenance Sleep on battery stalled Docker; a `git fetch origin main` hung 1h44m | Upstream fetch is now best effort with a 120 s timeout (`UPSTREAM_FETCH_TIMEOUT_S`). |

### Manual analyses

**Equivalence audit** (prompt-max-attempts, after harden): of 6 surviving mutants, 5 are equivalent (a `t.cast` type string; a ValueError text the spec leaves open; 3 internal `_prompt` defaults every caller passes explicitly) and 1 (`show_default`) is killable once the instruction states the `[default]` display. So 21 of 22 non-equivalent mutants are killed. The audit was done by reading the code against the instruction.

## 8. Roadmap

- **Difficulty targeting at scale.** The difficulty gate (`factory/difficulty.py`, `python -m factory expand`) promotes a task when Opus passes and a cheaper tier does not, and refuses trap tasks (see `docs/FINDINGS.md`); tier-targeted generation, more attempts per cell (k) and agentic solvers build on it.
- **Agentic solvers.** Add Harbor's claude-code agent as a ladder tier and as an optional spec-gate solver.
- **Scale runs.** `FACTORY_TASKS_DIR=tasks_scale FACTORY_EVIDENCE_DIR=evidence/scale10 make factory N=10` produces more tasks without touching the shipped five; the proposer already returns 12 vetted candidates per run.
- **More repos.** Repo, base commit, image and test dependencies are configuration (`factory/config.py`). The verifier, the G2 lint and the API index are Python/pytest today; zod (vitest) and jsoncpp (ctest) need a language adapter for those three pieces.
- **Out-of-container verification.** Run the hidden tests in a fresh container that receives the agent's diff and nothing else, which moves grading out of the agent's process entirely (section 3).
- **Richer mutation operators.** Extend the bite gate beyond added lines to modified and deleted behaviour.
