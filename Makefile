# One command per stage. PY defaults to the active python; override with PY=path/to/python.
PY ?= python
N ?= 5

.PHONY: factory validate prove layout cost replay replay-check redteam blind ladder all

factory:            ## generate, gate (incl. L9 blind-solve spec gate) and package N tasks into tasks/
	$(PY) -m factory run --n $(N)

all: factory validate prove   ## the full default run (factory includes the L9 blind-solve gate)

blind:              ## L9 blind-solve spec gate on packaged tasks (instruction-only solver + repair)
	$(PY) -m factory blind

MODELS ?= haiku,sonnet,opus
K ?= 2
ladder:             ## L10 model ladder: heatmap + cost per verified solve -> evidence/ladder_*
	$(PY) -m factory ladder --models $(MODELS) --k $(K)

validate:           ## Harbor nop/oracle matrix, two runs per task
	$(PY) -m factory validate

prove:              ## mutation, variation, upstream absence, exploit probes, certificates
	$(PY) -m factory prove

layout:
	$(PY) -m factory layout

cost:
	$(PY) -m factory cost

replay:             ## rebuild tasks/ from the committed LLM cache, no key: r2 pipeline + spec neutrality + recorded harden stage
	FACTORY_REPLAY=1 FACTORY_BLIND_GATE=0 FACTORY_RUNS_DIR=.work/replay_runs $(PY) -m factory rebuild --n $(N)

replay-check:       ## keyless rebuild into .work/replay_tasks, byte-diff against tasks/, exit 0 only if identical
	FACTORY_BLIND_GATE=0 $(PY) -m factory replay-check --n $(N)

redteam:            ## rerun the external reviewer's attacks (redteam/) via Harbor; TASKS=all for every task
	$(PY) scripts/judge_rerun.py --tasks $(or $(TASKS),echo-table)
