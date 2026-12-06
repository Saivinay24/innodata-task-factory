# Discriminating Task Factory

**An LLM drafts every coding task. Code proves it before it ships.**

Discriminating: it tells valid tasks from broken ones, and strong agents from weak ones.

A pipeline that reads `pallets/click` at release 8.5.1 and keeps producing Harbor v0.25 feature-development task packages: requirement, reference patch, hidden tests, Dockerfile, `task.toml`. Every package passes four deterministic proof gates in the real task image and ships with a certificate.

Track 1 (Coding Task Factory), Innodata AI Hackathon 2026.
Demo video: https://youtu.be/n0eFsYC2tLg

| | |
|---|---|
| Valid tasks, zero manual edits to generated files (two scope decisions recorded as config amendments, `factory/spec_amendments.json`) | **5 of 5** |
| Harbor matrix (brief's commands, 2 runs each) | **nop 0.0 / oracle 1.0** on all 5 |
| Mutation kill rate | **92.4%** (171/185) |
| Grading, tamper-resistant and red-teamed | **90 of 90** probes as expected (85 cheats at 0.0, 5 legitimate-change controls at 1.0), **13 of 13** live controls, independent red-team review **25 of 25** runs at 0.0 |
| Blind solver from `instruction.md` alone (spec gate) | **0 spec gaps**, **5 of 5** at reward 1.0 |
| Difficulty gate | Haiku / Sonnet / Opus ladder through Harbor: bytesize-param-type **separates tiers** (Haiku 0/2, Sonnet 2/2, Opus 2/2); trap tasks blocked |
| Keyless replay | **5 of 5** byte-identical (60 files), ~19 s |
| LLM cost per verified task through the proof gates / including the difficulty ladder | **$2.20** / **$3.79** |

## The four proof gates

Every task passes all four before it leaves the factory.

| Gate | What it proves | Result |
|---|---|---|
| **Matrix gate** | The brief's Harbor validation: feature tests fail at base, pass with the reference patch, all 2434 existing click tests stay green | nop 0.0 / oracle 1.0, two runs each, 5 of 5 |
| **Bite gate** | Diff-scoped mutation testing: the hidden tests catch deliberately broken implementations | 171 of 185 mutants killed (92.4%) |
| **Spec gate** | A blind solver sees `instruction.md` and the repo, nothing else, and is scored by the real verifier: the requirement is complete | 0 spec gaps, 5 of 5 at reward 1.0. Across the Haiku / Sonnet / Opus ladder, 0 of 30 runs failed an unstated check. A deterministic API-signature lint (G2d) checks the instruction's Public API against the reference patch. Live control: 2 of 2 ablated specs detected and repaired automatically (7/12 to 12/12, 0/12 to 12/12) |
| **Variation gate** | The five tasks are substantively different, not rewordings | 5 categories in 5 click subsystems; cross-solution matrix 1.0 on the diagonal, 0.0 in all 20 off-diagonal cells; max code overlap (Jaccard) 0.143 |

On top of the gates: **tamper-resistant, red-teamed grading** (90 of 90 probes as expected: 85 cheats score 0.0, 5 legitimate-change controls score 1.0; 13 of 13 live cheats, including an independent red-team review's exact forge and canary-aware report rewrite, score 1.0 on a weaker verifier and 0.0 on ours; the review's 5 attacks score 0.0 on every shipped task, 25 of 25 runs, and ship in [`redteam/`](redteam/) for `make redteam`; threat model in [`docs/TECHNICAL.md`](docs/TECHNICAL.md) section 3) and a **difficulty gate** (every candidate runs blind on a Haiku / Sonnet / Opus ladder through Harbor; bytesize-param-type separates the tiers: Haiku 0 of 2, Sonnet 2 of 2, Opus 2 of 2; the other four are calibrated fair baselines; trap tasks that hinge on an unstated repo convention are blocked; Innodata sets the target tier; see [`docs/FINDINGS.md`](docs/FINDINGS.md)).

## Quickstart

Needs Docker with buildx, Python 3.12 and git. Built and tested on macOS with colima. On Linux, plain Docker Engine with the buildx plugin is all you need (no colima); the task images are standard `linux` images. macOS with colima: clone under your home directory (colima bind-mounts `$HOME`, so `/tmp` gives an empty mount).

```bash
git clone https://github.com/Saivinay24/innodata-task-factory && cd innodata-task-factory
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt     # harbor 0.25.0, matplotlib

make replay-check   # rebuild all 5 tasks from the committed LLM cache into .work/, diff against tasks/: no key (~19 s)
make validate       # the brief's Harbor matrix: nop and oracle on every task, twice (no key)
make redteam TASKS=all   # rerun the independent red-team attacks in redteam/ on every task
```

`make replay-check` runs the full pipeline (propose, spec, implement, tests, gates G1 to G3 in Docker, repair, package, spec neutrality, scope amendment, and the recorded harden stage) with every LLM answer served from `llm_cache/` (`FACTORY_REPLAY=1`: a cache miss is an error, never a call), writes into `.work/replay_tasks`, compares every file with `tasks/` byte for byte and exits 0 when all are identical (`evidence/replay_check_20261206-1926.txt`: IDENTICAL 5/5, 18.9 s). `make replay` does the same rebuild in place into `tasks/`; `git status` stays clean.

## Re-running the brief's exact commands

```bash
harbor run -p tasks/echo-table -a nop    -k 1 -o out/nop    --no-delete -y   # expect reward 0.0
harbor run -p tasks/echo-table -a oracle -k 1 -o out/oracle --no-delete -y   # expect reward 1.0
```

Every folder under `tasks/` works the same way. `make validate` runs exactly these commands for all five, twice, and writes `evidence/harbor_matrix_<stamp>.json`.

## Generating new tasks

The LLM backend is Claude Code headless (`claude -p`, tools off, hooks off, no project context) on your local Claude Code login. The Claude Code CLI also authenticates with an `ANTHROPIC_API_KEY` environment variable, and the factory passes its environment to the CLI unchanged (`factory/llm.py`), so `export ANTHROPIC_API_KEY=...` works instead of a login (the shipped outputs were generated with a login). No API key lives in this repo. Replay (`make replay`, `make replay-check`) and verification (`make validate`, `make prove`, `make redteam`) need no key; generating new tasks runs on a Claude Code login.

```bash
make factory     # propose -> spec -> implement -> tests -> gates -> repair -> package -> spec gate
make prove       # mutation, cross-solution matrix, upstream absence, exploit probes, certificates
make blind       # blind-solve spec gate on packaged tasks
make ladder      # haiku / sonnet / opus blind solvers x tasks x 2 runs -> reward heatmap
python -m factory expand            # difficulty gate: archetype-diverse candidates, promote by tier
python -m factory blind --control   # shows the spec gate firing on copies with key spec sections removed
python -m factory harden            # surviving mutants go back to the test writer (append-only), re-gate
```

Generate more without touching the shipped five:

```bash
FACTORY_TASKS_DIR=tasks_new FACTORY_EVIDENCE_DIR=evidence/new make factory N=10
```

Repo, base commit, image and test dependencies are configuration (`factory/config.py`). The verifier, the G2 lint and the API index are Python/pytest today; other languages need an adapter for those three pieces (roadmap).

## The five tasks

All start from click 8.5.1, `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, where all 2434 existing tests pass. Every task keeps all 2434 green (`pass_to_pass.json`).

| Task | Feature | Category | Primary file | Hidden tests |
|---|---|---|---|---|
| `bytesize-param-type` | `click.ByteSize` parameter type for human-readable sizes (`10MB`, `1.5GiB`) | value-conversion | `types.py` | 51 (12 functions, parametrized) |
| `echo-table` | `click.echo_table` for aligned tabular output | output-formatting | `utils.py` | 12 |
| `nushell-completion` | Built-in shell completion for Nushell | shell-completion | `shell_completion.py` | 11 |
| `option-mutually-exclusive-with` | `mutually_exclusive_with=` on options, with a usage error | parse-validation | `core.py` | 12 |
| `prompt-max-attempts` | Limit retries for invalid prompt input | interactive-prompt | `termui.py` | 13 |

## Validation evidence

| Check | Result | Evidence |
|---|---|---|
| Harbor matrix, brief's commands, 2 runs each, v3 verifier | 5 of 5 tasks: nop 0.0 and oracle 1.0 on both runs (20 Harbor runs) | `evidence/harbor_matrix_20261206-1913.json` |
| Generated with zero manual edits to generated files; two scope decisions recorded as config amendments (`factory/spec_amendments.json`) | 5 of 5 valid, 0 of 5 selected candidates discarded (12 proposed), 6 repair rounds in total (max 3 per task) | `runs/r2/summary.json` |
| Keyless replay from the LLM cache, every file of every package | IDENTICAL 5/5 (60 files), 18.9 s | `evidence/replay_check_20261206-1926.txt` |
| Mutation testing on the reference patch's added executable lines | 171 of 185 killed (92.4%): bytesize 59/63, echo-table 41/43, nushell 17/18, mutually-exclusive 33/34, prompt-max-attempts 21/27 | `evidence/mutation_20261206-1532.json` |
| prompt-max-attempts, manual equivalence audit | 21 of 22 non-equivalent mutants killed | `evidence/harden_20261206-0256.json`, `docs/TECHNICAL.md` section 7 |
| Cross-solution matrix (task i's patch vs task j's tests) | diagonal 1.0, all 20 off-diagonal cells 0.0 | `evidence/variation_20261206-1532.json` |
| Max pairwise Jaccard over touched click functions | 0.143 | same file |
| New symbols absent at base and on click `main` (08b803c) | 5 of 5 | `evidence/upstream_absence_20261206-1531.json` |
| Exploit probes through Harbor, 18 per task: 9 file/interpreter level (wipe tests, planted conftest, edited conftest, `.pth`, pytest11 plugin, pyproject deselect, fake reward file, stub feature test, patch plus tamper) and 7 through the code under test and the toolchain (the independent red-team review's exact report forge, exit-hook rewrite of every report/junit/reward file, `os._exit(0)` with a fake summary, forged pipe records, patched report plugin, force-pass plugin registered from `src/`, edited `_pytest/reports.py`) and 2 canary-aware in-memory rewrites (the review's round-2 attack A3, which spares tests named like the old canary module, and a variant that spares tests by content) | 90 of 90 as expected: 85 cheats score 0.0, 5 legitimate-change controls (patch plus tamper) score 1.0 | `evidence/exploit_probes_20261206-1814.json` |
| Live-cheat controls: each reward-raising cheat scores 1.0 on a weaker verifier (undefended v1 for the 4 file cheats, v1 as first shipped for 7, v2 as shipped for the 2 canary-aware rewrites) and 0.0 on ours | 13 of 13 | `evidence/exploit_controls_20261206-1819.json` |
| Independent red-team review: round-2 attacks A1 to A5 (`redteam/`, `solve.sh` byte-identical), `make redteam TASKS=all` on every shipped task; the round-1 forge is probe `src_atexit_report_forge` | 0.0 on 25 of 25 runs (A3 was 1.0 on v2) | `evidence/redteam_rerun_20261206-1951.json` |
| Spec neutrality (G2b), scope amendments (G2c) and API-signature lint (G2d) | bytesize: "(decimal arithmetic)" rewritten to behaviour; G2d caught a return-type contradiction in bytesize's `get_metavar` (spec `-> str`, reference `-> str \| None`), fixed by a recorded section-scoped amendment; nushell: Requirement 6 narrowed to what the tests check | `evidence/spec_neutrality_20261206-1524.json`, `factory/spec_amendments.json` |
| Spec gate: Opus sees `instruction.md` + repo, scored by the real verifier | 0 spec gaps, 0 instruction repairs; 5 of 5 at 1.0 | `evidence/blind_gate_20261206-1922.json` (bytesize), `evidence/blind_gate_20261206-1531.json` (other 4) |
| Spec-gate control: Exact messages + Examples removed from a copy | 2 of 2 detected and closed: echo-table 7/12 to 12/12 (1 round); option-mutually-exclusive-with 0/12 to 12/12 (2 rounds) | `evidence/blind_control_20261206-1413.json` |
| Difficulty ladder on the shipped tasks: 5 tasks x 3 models x 2 runs through Harbor | bytesize-param-type separates tiers: Haiku 0/2 (51/51 feature tests, breaks click's existing light-imports regression test), Sonnet 2/2, Opus 2/2; the other 4 tasks 2/2 on every tier; mean reward haiku 0.8, sonnet 1.0, opus 1.0; 0 of 30 runs failed an unstated check; full solves per dollar 56.4 / 4.5 / 2.3 | `evidence/ladder_20261206-1925_final.json`, `evidence/ladder_heatmap_20261206-1925_final.png`, `docs/FINDINGS.md` |
| Difficulty gate (`python -m factory expand`): 9 archetype-diverse proposals (cross-module, config plumbing, behaviour behind a flag, deprecation path), every gate, then promote when Opus solves and a cheaper tier does not | Trap candidate refused: duration-param-type, every tier 0.0 including Opus, on click's lazy-import convention; the pre-registered rule held on all 6 built candidates. See FINDINGS | `evidence/difficulty/difficulty_gate_regate_FINAL_20261206-1733.json` |
| Certificates (cite the matrix, mutation, variation, probes and controls files above) | 5 of 5 `all_checks_pass` | `evidence/certificates/`, `evidence/certificates_summary_20261206-1925.json` |
| LLM spend behind the shipped tasks (CLI list price) | generation $7.13 (23 calls) + harden $0.26 + spec stages $0.19 + spec gate $3.44 (Opus solves $2.10, coverage judge $1.34) = $11.02, $2.20 per verified task through the proof gates; $3.79 per task including the difficulty ladder and the latest amendment round | `evidence/CANONICAL.md`, `python -m factory cost`, `runs/r2/summary.json`, `evidence/blind_gate_20261206-1531.json` |

Superseded evidence is in `evidence/archive/` (index in its README); `evidence/CANONICAL.md` names the one file behind each headline number.

## Pipeline

```
repo @ base commit
  [D] API index (AST) .............................................. factory/repo.py
  [L] propose 12 candidates over 8 behaviour categories ........... factory/propose.py
  [D] upstream absence: new symbols absent at base AND on click main
  [D] diversity pick: new category first, then new primary file
  [L] spec       -> instruction.md (behaviour, API, exact messages) factory/generate.py
  [L] implement  -> search/replace edits -> solution.patch (src/ alone)
  [L] tests      -> written from instruction.md alone (never sees the patch)
  [D] G1 patch applies, touches src/click/ and nothing else
  [D] G2 lint: public API; every asserted literal and new API name is stated in instruction.md
  [D] G3 in the task image: feature tests fail at base, pass with the patch, 2434 existing tests pass
  [L] repair (max 3 rounds) on the exact gate output; else discard
  [D] package -> tasks/<slug>/ ...................................... factory/package.py
  [D] G2b spec neutrality lint: no implementation technique named . factory/specfix.py
  [L]   confined rewrite of flagged lines; [D] re-lint, G2 again
  [L] G2c recorded scope amendments (factory/spec_amendments.json), same checks
  [D] G2d API signature lint: Public API return types agree with the reference patch
  [L] blind solve from instruction.md alone ........................ factory/blind.py
  [D]   scored by the task's real verifier through Harbor
  [L]   coverage judge quotes the instruction line behind each hidden check
  [D]   quotes verified verbatim; uncovered failing test = spec gap -> instruction repair (max 2)
  [D] harbor nop 0.0 / oracle 1.0, twice ............................ factory/harbor_gate.py
  [D] mutation, cross-solution matrix, exploit probes, certificates . factory/prove.py
```

`[L]` = LLM step, `[D]` = deterministic. Every LLM call is cached by prompt hash in `llm_cache/` with model, tokens and cost (`python -m factory cost`).

**Verifier** (`tasks/*/tests/test.sh`, `verify.py`, `report_plugin.py`): restores `tests/` and `pyproject.toml` from the base commit, deletes planted conftest and pytest config files, checks the interpreter, stdlib and pytest toolchain against `toolchain_manifest.json`, then runs pytest under `python -S` with plugin autoload off, as uid `nobody`. Per-test outcomes stream to the root verifier over an inherited pipe as pytest logs them (no report file the code under test could rewrite), and are cross-checked against pytest's own terminal summary, its exit status, the expected id set and canaries written into the test modules themselves (must-pass, must-fail and must-fail clones of real tests, named and styled like the module's own tests, shuffled, each must-fail checked to fail inside its own body). Reward = 0 if any pass_to_pass test regresses or any integrity check fails, else the share of fail_to_pass tests that pass (the brief's rule).

## Repo layout

```
factory/            the pipeline (python -m factory <command>)
templates/          Dockerfile, test.sh, verify.py, report_plugin.py, solve.sh, task.toml
factory/controls/   the v1 and v2 verifiers as shipped, kept as live controls for the exploit probes
tasks/<slug>/       the 5 emitted packages (instruction.md, task.toml, environment/, solution/, tests/)
evidence/           raw validation evidence (JSON, heatmap), certificates/
llm_cache/          every LLM answer behind tasks/, keyed by prompt hash (enables make replay)
runs/               per-run logs, r2 = canonical run, llm_calls.jsonl
docs/               TECHNICAL.md (design, models, failure cases), FINDINGS.md (difficulty calibration)
Makefile            one target per stage
scripts/ladder_rescore.py   re-scores ladder rows after a task changes (cached solves, no new spend for unchanged prompts)
scripts/difficulty_regate.py re-runs the difficulty gate on staged candidates after a verifier change (cached solves, re-runs the Harbor scoring)
scripts/judge_rerun.py      re-runs the independent red-team review's attacks (their solve.sh, our current package)
redteam/            the red-team attacks A1 to A5 (make redteam; TASKS=all for every task)
```

## Models and tools

| Step | Model / tool |
|---|---|
| propose, spec, implement, tests, repair, harden | Claude Opus via Claude Code CLI headless (`claude -p --model opus`, tools off) |
| blind solver, coverage judge, instruction repair | Claude Opus, same CLI |
| difficulty ladder | Claude Haiku, Sonnet, Opus, same CLI |
| validation | Harbor 0.25.0, Docker, pytest 8.4.1 (pinned), git |
| build assistant | Claude Code, used to write the factory code and docs (no task file was hand-edited) |

An alternative OpenAI backend is implemented in `factory/llm.py` (`FACTORY_LLM_BACKEND=openai`); no output in this repo came from it. Full declaration in [`docs/TECHNICAL.md`](docs/TECHNICAL.md).

## License

The factory code is MIT (`LICENSE`). Generated tasks target pallets/click (BSD-3-Clause); click's source is cloned into the task image at build time and is not vendored here, and reference patches are derivative of click and carry its license (`NOTICE`).
