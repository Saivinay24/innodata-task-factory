# Canonical evidence: one file per headline number

| Number | File |
|---|---|
| Harbor matrix nop 0.0 / oracle 1.0 x2, 5 of 5 (v3 verifier, amended bytesize) | harbor_matrix_20261206-1913.json |
| Mutation 171/185 (92.4%) | mutation_20261206-1532.json |
| Cross-solution matrix, Jaccard 0.143 | variation_20261206-1532.json |
| Upstream absence 5 of 5 | upstream_absence_20261206-1531.json |
| Exploit probes 90 of 90 as expected (18 per task): 85 cheats expected and scored 0.0 (17 per task) + 5 positive controls expected and scored 1.0 (`ref_patch_plus_test_tamper`: the reference patch plus test tampering, must still score 1.0 because the verifier restores the tests) | exploit_probes_20261206-1814.json |
| Live-cheat controls 13 of 13 (4 vs undefended v1, 7 vs v1 as shipped, 2 vs v2 as shipped) | exploit_controls_20261206-1819.json |
| External reviewer's round-2 attacks A1 to A5 (redteam/, `make redteam TASKS=all`) re-run on every shipped task: 0.0 on 25 of 25 runs (A3 was 1.0 on v2) | redteam_rerun_20261206-1951.json (echo-table only before: judge1_v2_attacks_rerun_20261206-1732.json) |
| Spec gate (Opus blind solve): 0 spec gaps, 5 of 5 at reward 1.0, mean 1.0 (bytesize 51/51 after the metavar amendment; was 50/51) | blind_gate_20261206-1922.json (bytesize), blind_gate_20261206-1531.json (other 4, instructions unchanged) |
| Spec-gate control 2 of 2 | blind_control_20261206-1413.json |
| Spec neutrality + scope amendment | spec_neutrality_20261206-1524.json |
| Ladder, 5 tasks x 3 tiers x k=2 (30 runs): mean reward haiku 0.8, sonnet 1.0, opus 1.0; full solves per dollar 56.4 / 4.5 / 2.3. bytesize separates tiers: Haiku 0/2 (passes 51/51 feature tests but breaks click's existing light-imports regression test with a top-level `import fractions`), Sonnet 2/2, Opus 2/2. The other 4 tasks: every tier 2/2 | ladder_20261206-1925_final.json, ladder_heatmap_20261206-1925_final.png |
| Certificates 5 of 5 all_checks_pass (cite harbor_matrix_20261206-1913) | certificates/, certificates_summary_20261206-1925.json |
| Replay IDENTICAL 5/5 (60 files, includes both spec amendments) | replay_check_20261206-1926.txt |
| Difficulty gate, first run: 0 kept of 9 attempted (6 built) | difficulty/difficulty_gate_regate_FINAL_20261206-1733.json (other files in difficulty/ are the original rows, blind gates and a superseded re-score) |
| Harden stage (replayed by `make replay`) | harden_20261206-0256.json, its survivors from mutation_20261206-0153.json |
| bytesize metavar amendment (G2c, Requirement 14 + Public API) and the G2d API signature lint that flags it | spec_amendments.json in factory/; lint is clean on all 5 after the amendment (replay log) |
| Cost per shipped task: $3.54 including the difficulty ladder ((11.02 + 6.69) / 5); $3.79 including this round's amendment, spec gate and bytesize re-ladder ($1.25) | python -m factory cost; archive/ladder_20261206-1537_final.json total_solver_cost_usd 6.69 |
