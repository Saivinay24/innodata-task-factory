# Superseded evidence (kept for lineage)

Every file here was the number of record at some point on 2026-12-06 and was replaced by a later run
on changed code or changed tasks. The current files sit one level up; `evidence/CANONICAL.md` maps
each headline number to its one current file.

| File(s) | What it was | Superseded by | Why |
|---|---|---|---|
| harbor_matrix_0134, 0137, 0145, 0212, 1412 | Harbor nop/oracle matrix x2 | harbor_matrix_20261206-1524 | v2 verifier (streamed outcomes, uid drop, canaries, toolchain manifest) and regenerated packages |
| exploit_probes_0210, 1111; exploit_controls_0211, 1216 | 9 probes x 5 tasks; 4 live controls | exploit_probes / exploit_controls of the v2 round | 7 new probes through the code under test and the toolchain, each with a v1 control |
| certificates_summary_0219, 1216 | certificate rollups | the v2 round's certificates_summary | certificates now cite the final matrix |
| mutation_0138 | mutation v1 (44 to 81%, docstring and script-string equivalents) | mutation_20261206-1532 | generator mutates executable lines only |
| mutation_0256, 0309 | mutation after harden | mutation_20261206-1532 (same 171/185) | re-run on the regenerated packages |
| variation_0138, 0153, 0309; upstream_absence_0137, 0153, 0305 | variation and upstream absence | variation_20261206-1532, upstream_absence_20261206-1531 | re-run on the regenerated packages |
| blind_gate_0236, 1412 | spec gate, v1 verifier | blind_gate_20261206-1531 | neutral bytesize wording, narrowed nushell requirement, v2 verifier |
| ladder_0252, 0252_relabelled, 1409_final (+ heatmaps) | difficulty ladder | ladder_20261206-1537_final | bytesize and nushell re-laddered on their changed instructions |
| harden_0253, 0254 | harden v1 and v2 (rejected) | harden_20261206-0256 (kept one level up: `make replay` re-applies it) | v3 keeps a test only if it passes the lint alone |
| prove_summary_0138, 0210 | early proof rollups | certificates_summary | replaced by certificates |
| replay_check_0145, 1521 | replay checks | the latest replay_check one level up | tasks changed after each |
| spec_neutrality_1521 | first neutrality run (before the nushell amendment) | spec_neutrality_20261206-1524 | adds the scope amendment row |

`mutation_20261206-0153.json` stays one level up because `make replay` feeds its survivors to the recorded harden stage.

## Round 2 (v3 verifier, canaries inside the test modules)

| Archived | What | Superseded by | Why |
|---|---|---|---|
| harbor_matrix_1524, exploit_probes_1601, exploit_controls_1605, certificates_summary_1605, replay_check_1606 | v2 round matrix, 80 probes, 11 controls, certificates, replay | harbor_matrix_20261206-1732, exploit_probes_20261206-1814, exploit_controls_20261206-1819, certificates_summary_20261206-1819, replay_check_20261206-1820 | v3 verifier; 2 new probes (canary-aware rewrites) with v2 controls |
| judge1_forge_rerun_1544 | reviewer's round-1 forge on v2 packages | judge1_v2_attacks_rerun_20261206-1732 (round-2 attacks A1 to A5) and probe src_atexit_report_forge in exploit_probes_20261206-1814 | v3 packages |
| harbor_matrix_1638, judge1_v2_attacks_rerun_1638, exploit_probes_1720, exploit_controls_1725, certificates_summary_1725 | first v3 build | the 1732 to 1820 files above | that build picked canary host modules among all test modules; with ~0.7% per run both picks could not carry canaries and the run failed integrity (it hit one oracle run in matrix_1638). Fixed, everything rerun |

## Round 3 (bytesize metavar amendment after the judge recheck)

| Archived | Superseded by | Why |
|---|---|---|
| harbor_matrix_1732, certificates_summary_1819, replay_check_1820 | harbor_matrix_20261206-1913, certificates_summary_20261206-1925, replay_check_20261206-1926 | bytesize instruction amended (Requirement 14 + Public API: metavar None for arguments) |
| ladder_1537_final (+ heatmap) | ladder_20261206-1925_final (+ heatmap) | bytesize re-laddered on the amended instruction; other 4 tasks' rows carried over unchanged |
