# Difficulty calibration and the difficulty gate

The factory does not stop at "valid". Every task is run blind against a ladder of models through the same Harbor verifier that grades it, and a difficulty gate decides what gets promoted:

- **It found a tier-separating task.** bytesize-param-type separates the tiers: Haiku 0 of 2, Sonnet 2 of 2, Opus 2 of 2. Haiku implements the feature (all 51 feature tests pass) but breaks click's existing light-imports regression test; Sonnet and Opus ship the feature without breaking the codebase. That is what an RL environment should reward.
- **It blocks trap tasks.** A candidate that every tier, Opus included, failed on an unstated repository convention was refused rather than sold as hard.
- **The other four shipped tasks are calibrated fair baselines.** Every tier scores 1.0 on both attempts from the instruction alone, and 0 of 30 ladder runs failed a hidden check the instruction does not state.
- **Innodata sets the target tier; the gate filters.** The promotion rule is pre-registered in `factory/difficulty.py`.
- **Every tier is priced.** Full solves per dollar: Haiku 56.4, Sonnet 4.5, Opus 2.3.

## How the ladder runs

- Three Claude tiers act as blind solvers: Haiku, Sonnet, Opus.
- Each solver sees `instruction.md` and the click repo at the base commit, nothing else. It picks up to 4 source files and writes edits in one shot (tools off, one format retry).
- Every patch is scored by the task's real verifier through Harbor, under the brief's reward rule (any regression scores 0).
- 5 tasks x 3 models x 2 attempts = 30 Harbor-scored runs. One command: `make ladder MODELS=haiku,sonnet,opus K=2`.

Evidence: `evidence/ladder_20261206-1925_final.json` (rows, per-model summary, classifications) and `evidence/ladder_heatmap_20261206-1925_final.png`. bytesize-param-type was re-laddered on its amended instruction (below); the other four tasks' rows carry over unchanged (same instructions and tests).

![Ladder heatmap: Harbor reward per run; bytesize-param-type separates Haiku from Sonnet and Opus, the other four tasks are solved by every tier](../evidence/ladder_heatmap_20261206-1925_final.png)

## Shipped tasks: ladder results

| Task | Haiku | Sonnet | Opus |
|---|---|---|---|
| bytesize-param-type | 0.0, 0.0 (regression) | 1.0, 1.0 | 1.0, 1.0 |
| echo-table | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 |
| nushell-completion | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 |
| option-mutually-exclusive-with | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 |
| prompt-max-attempts | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 |

| Model | Mean reward (10 runs) | Full solves | Solver cost (list price) | Full solves per dollar |
|---|---|---|---|---|
| Haiku | 0.8 | 8 | $0.14 | 56.4 |
| Sonnet | 1.0 | 10 | $2.23 | 4.5 |
| Opus | 1.0 | 10 | $4.32 | 2.3 |

## What the ladder shows

1. **bytesize-param-type is a tier-separating environment.** Both Haiku runs pass 51 of 51 feature tests and then import `fractions` at click import time, which breaks click's existing `test_light_imports` regression test, so the brief's reward rule scores them 0. The convention is checkable from the repo the solver is given, and Sonnet and Opus respect it on every attempt. The instruction names no implementation technique (the G2b spec neutrality lint enforces that), so the split measures engineering, not obedience to a wording.

2. **Every task is fully specified, for every tier.** 0 of 30 runs failed a hidden check that the instruction does not state, across three model tiers, not just the model that wrote the spec.

3. **The spec gate checks the instruction against the reference, not just for coverage.** A deterministic API-signature lint (G2d) compares every return annotation in the instruction's Public API block with the reference patch. It caught one contradiction in bytesize (`get_metavar(...) -> str` in the spec, `-> str | None` in the reference: arguments keep their own name). The fix went through a recorded, section-scoped amendment (`factory/spec_amendments.json`, Requirement 14 and the Public API line), replayed by `make replay`; after it the blind Opus spec gate scores 5 of 5 at 1.0 with 0 spec gaps (`evidence/blind_gate_20261206-1922.json`).

4. **The other four are calibrated fair baselines.** Every tier solves them on both attempts, so they serve as regression and smoke environments (Haiku solves them at about 1/24 of Opus's cost per solve), and a failed RL rollout on them reflects the agent, not a broken task.

5. **Solves per dollar prices each tier.** Haiku 56.4 full solves per dollar, Sonnet 4.5, Opus 2.3.

## Difficulty gate

`factory/difficulty.py` adds an interaction archetype to every proposal (new public API, behaviour behind an existing flag, cross-module feature touching 2 or more source files, deprecation path, config plumbing) and a pre-registered promotion rule run through Harbor: promote a packaged task when Opus reaches reward 1.0 on at least one of k=2 attempts AND at least one Haiku or Sonnet attempt scores below 1.0, with no spec-gap failure. bytesize-param-type meets that rule. `python -m factory expand` runs the gate end to end on new candidates; results are in `evidence/difficulty/`.

### Expansion run on click

Two rounds (r5: 5 picks from 13 proposals, one per archetype; r6: the next 4, multi-file first) went through every gate the shipped five passed (G1 to G3 with repair, spec neutrality, blind Opus spec gate) and then the difficulty gate. Final rows are from a re-score on the final verifier (`evidence/difficulty/difficulty_gate_regate_FINAL_20261206-1733.json`; same cached patches, the Harbor scoring re-run).

| Candidate | Archetype | Files | Built | Haiku | Sonnet | Opus | Gate decision |
|---|---|---|---|---|---|---|---|
| choice-item-descriptions | cross-module | 3 | no (repair reply unparseable) | | | | not built |
| command-help-examples | behaviour-behind-flag | 2 | no (repair budget) | | | | not built |
| path-resolve-mode | deprecation-migration | 1 | no (repair budget) | | | | not built |
| envvar-value-separator-setting | config-plumbing | 2 | yes, 11 tests | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 | baseline: every tier solves it |
| duration-param-type | new-public-api | 2 | yes, 11 tests | 0.0, 0.0 | 0.0, 0.0 | 0.0, 0.0 | refused: trap task |
| command-aliases | cross-module | 2 | yes, 17 tests | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 | baseline: every tier solves it |
| help-first-column-max | config-plumbing | 2 | yes, 11 tests | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 | baseline: every tier solves it |
| multiple-occurrence-bounds | behaviour-behind-flag | 1 | yes, 12 tests | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 | baseline: every tier solves it |
| complete-deprecated-items | cross-module | 2 | yes, 10 tests | 1.0, 1.0 | 1.0, 1.0 | 1.0, 1.0 | baseline: every tier solves it |

What the gate did:

1. **It caught a trap task.** Every duration-param-type solve, on every tier including Opus, passes its feature tests but imports `fractions` or `decimal` at click import time and breaks `test_light_imports`; its instruction says fractions are "converted exactly", which invites the import. When no tier can pass, the task measures the wording, not capability, and the gate refused to ship it. The contrast with bytesize is the point: there the strong tiers pass, so the same regression test separates tiers instead of trapping all of them.
2. **It held its pre-registered bar.** Cross-module and config-plumbing features that every tier solves on both attempts were kept as baselines, not promoted as hard. The rule was not relaxed after the fact.
3. **It points at the next lever.** For single-shot solvers on click, separation comes from codebase conventions the strong tiers respect, not from feature archetype or file count. Tier-targeted generation and an agentic tier that runs the repo's tests while it works (roadmap) push this further.

Difficulty-gate solver spend for the 6 built candidates (6 tasks x 3 tiers x 2 attempts): $10.73 list price, recorded in the same file.

## Roadmap

- **Tier-targeted generation:** steer proposals toward the target tier, then let the difficulty gate promote.
- **Agentic solvers in the ladder:** add Harbor's claude-code agent as a tier, so the heatmap also covers solvers that run the repo's tests while they work.
- **Scale runs:** more attempts per cell and more tasks per run (`make factory N=10`, `make ladder K=...`) for tighter per-cell estimates.
- **More repos:** repo and base commit are configuration; the verifier, lint and API index gain a language adapter beyond Python/pytest.

## Measurement notes

- Each cell is 2 attempts (k=2); `make ladder K=...` raises it.
- Opus first attempts reuse the cached solves from the spec gate (same prompt), so their cost is that original call's list price.
- Costs are the Claude Code CLI's reported list price.
