"""Named constants. Each has a one-line reason."""

# Repair rounds before a candidate is discarded: the brief rewards pipeline reliability,
# and three rounds is where repeated repairs stopped converging in practice; past that we drop.
MAX_REPAIR_ROUNDS = 3

# Minimum number of fail-to-pass feature tests per task: fewer cannot cover a feature's
# happy path, error path and edge cases, and partial credit becomes too coarse.
MIN_FEATURE_TESTS = 5

# Maximum feature tests per task: keeps the hidden suite focused on the spec, not a fishing net.
MAX_FEATURE_TESTS = 14

# Shortest asserted string literal checked against instruction.md by the spec-coverage lint:
# shorter literals ("ok", "1") are too generic to be a hidden contract.
MIN_ASSERTED_LITERAL_LEN = 4

# Number of feature candidates requested from the proposer per run: more than the target
# so the diversity selector and the upstream-absence check have room to reject.
PROPOSAL_POOL_SIZE = 12

# Harbor runs per agent (nop, oracle) during validation: two runs prove the reward is deterministic.
HARBOR_REPEATS = 2

# Wall-clock limit for one pytest run inside the local gate container (seconds); the full click
# suite takes ~2 s, so 600 s only trips on a hung test.
PYTEST_TIMEOUT_SEC = 600

# Directory inside src/ that a reference patch may touch; tests and config are off limits.
PATCH_ALLOWED_PREFIX = "src/click/"

# Behaviour categories used by the diversity gate (one task per category where possible).
CATEGORIES = (
    "parse-validation",
    "value-conversion",
    "help-rendering",
    "interactive-prompt",
    "command-dispatch",
    "shell-completion",
    "output-formatting",
    "context-config",
)

# Source files the blind solver may ask to read: enough for any feature in this pool (the
# reference patches touch at most 3 files), small enough to fit a weak model's context.
MAX_BLIND_FILES = 4

# Instruction-repair rounds in the blind-solve spec gate: one round should state a missing
# behaviour; a second catches a repair that was itself incomplete; past that we report, not loop.
MAX_INSTRUCTION_REPAIRS = 2

# Shortest judge quote accepted as evidence that instruction.md states a behaviour: shorter
# spans ("exit code", "Error:") match by accident and prove nothing.
MIN_QUOTE_CHARS = 12

# A hung `git fetch origin main` stalled a control run for 1h44m on 2026-12-06; the fetch is best effort.
UPSTREAM_FETCH_TIMEOUT_S = 120
