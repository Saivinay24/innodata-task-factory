"""LLM authoring stages: spec (instruction.md), reference implementation, hidden tests, repair.

Isolation by construction: the test writer sees ONLY instruction.md (never the reference
patch), so tests encode the spec, not one implementation. The implementer sees the spec and
the source. The repair step sees everything plus the exact failure output, and must treat
instruction.md as the contract.
"""

import re

from . import llm, repo
from .config import Config
from .constants import MAX_FEATURE_TESTS, MIN_FEATURE_TESTS

SPEC_SYSTEM = (
    "You write precise, implementation-neutral feature specifications for the Python library click. "
    "A competent engineer who has never seen your reference code must be able to implement the "
    "feature from your text alone and pass hidden tests."
)

SPEC_PROMPT = """Feature request for {repo} at release {tag}:

Title: {title}
Category: {category}
Summary: {summary}
New public identifiers: {symbols}

Relevant current source (for accuracy about existing APIs; do not describe internals):
{sources}

Write instruction.md for this task in GitHub-flavoured markdown with exactly these sections:
# <title>
## Background            (the user problem, 2-4 sentences)
## Requirements          (numbered, testable statements of behaviour, including defaults,
                          interaction with existing features, and every error case)
## Public API            (exact names, signatures, parameter names, types, defaults, where the
                          new names are importable from, e.g. `click.Foo`)
## Exact messages        (every user-visible string the behaviour produces that a test could
                          check: error messages verbatim, help-text fragments verbatim, exit codes)
## Examples              (2-3 short CLI examples with the exact expected output or error)
## Out of scope          (what must not change)

Rules: describe behaviour, never implementation (do not name private functions, internal
methods or files to edit). Every message a test could assert on must appear verbatim in
"Exact messages". Usage errors in click exit with code 2 and print "Error: <message>"; say so
where relevant. Reply with the markdown only, no preamble.
"""

IMPL_SYSTEM = (
    "You are an expert Python engineer implementing a feature in the click library. "
    "You produce minimal, idiomatic, fully working code that matches click's existing style, "
    "keeps every existing behaviour and test passing, and emits no warnings."
)

IMPL_PROMPT = """Implement this feature in click (repository root shown; edit only files under src/click/).

=== instruction.md ===
{instruction}

=== current source files ===
{sources}

Return a JSON object in a ```json fence:
{{"edits": [{{"path": "src/click/<file>.py", "search": "<exact existing text, copied verbatim, unique in the file, a few lines long>", "replace": "<new text>"}}],
  "notes": "one paragraph on the design"}}
Rules: each "search" must match the current file byte-for-byte (including indentation) and occur
exactly once; keep edits small and local; to create a new file use an empty "search". Export new
public names from src/click/__init__.py when the spec says they are importable from `click`.
Do not edit tests. Do not emit warnings (pytest runs with filterwarnings=error).
"""

TESTS_SYSTEM = (
    "You write hidden acceptance tests for a feature request against the click library. You only "
    "know the specification; you test observable behaviour through the public API."
)

TESTS_PROMPT = """Write a pytest module that verifies this feature specification.

=== instruction.md ===
{instruction}

Rules:
- Use only the public API: `import click` and `from click.testing import CliRunner`. Never import
  private modules or names starting with an underscore. Do not patch internals.
- Exercise behaviour end to end: define small commands with decorators, invoke them with
  `CliRunner().invoke(cli, [...])`, check `result.exit_code` and `result.output` (stdout and
  stderr combined) or the values the command received (e.g. via click.echo of repr()).
- Only assert on strings, names, exit codes and behaviours that the specification states
  explicitly. Copy expected messages verbatim from the spec; prefer `in result.output` over full
  equality for multi-line output.
- Each test must be independent and must fail on the current click release (the feature does not
  exist yet) and pass on any correct implementation. Reference new names inside the test
  functions (e.g. `click.NewThing`), not at module import time.
- Write between {min_tests} and {max_tests} test functions named test_<behaviour>, covering the happy
  path, defaults, every listed error case and interactions with existing features.
- Deterministic: no network, no sleeps, no randomness, no real terminal; use
  `runner.isolated_filesystem()` for files; emit no warnings (pytest runs with -W error).
Reply with the complete Python module in one ```python fence.
"""

REPAIR_SYSTEM = (
    "You repair a generated click feature task. instruction.md is the contract and is fixed. "
    "You fix whichever side is wrong: the reference implementation or the hidden tests. You never "
    "weaken a test that checks a stated requirement; you only change a test when it asserts "
    "something the spec does not state or contradicts the spec."
)

REPAIR_PROMPT = """The task failed a deterministic gate. Diagnose the root cause from the evidence, then fix it.

=== instruction.md (fixed contract) ===
{instruction}

=== current reference patch (git diff vs base) ===
{patch}

=== current source of touched files (edit against THIS text) ===
{sources}

=== current hidden test module ({test_name}) ===
{tests}

=== gate failure ===
{failure}

Return a JSON object in a ```json fence:
{{"diagnosis": "root cause in 1-3 sentences", "fault": "implementation" | "tests" | "both",
  "src_edits": [{{"path": "src/click/<file>.py", "search": "<exact current text, unique>", "replace": "<new text>"}}],
  "test_module": "<full new test module, or null to keep it>"}}
Rules: search blocks must match the CURRENT source above byte-for-byte and occur exactly once.
Tests must keep the public-API-only, spec-only rules; keep at least {min_tests} tests.
"""


def _sources(cfg: Config, paths, wt=None):
    chunks = []
    for p in paths:
        text = (wt / p).read_text() if wt is not None and (wt / p).exists() else repo.read_at(cfg, cfg.base_commit, p)
        chunks.append(f"--- {p} ---\n{text}")
    return "\n\n".join(chunks)


def write_spec(cfg: Config, cand: dict) -> str:
    prompt = SPEC_PROMPT.format(repo=cfg.repo, tag=cfg.base_tag, title=cand["title"], category=cand["category"],
                                summary=cand["summary"], symbols=", ".join(cand["new_symbols"]),
                                sources=_sources(cfg, cand["files"]))
    text = llm.complete(cfg, "spec", cfg.model_spec, SPEC_SYSTEM, prompt).strip()
    return re.sub(r"^```(?:markdown|md)?\n|\n```$", "", text).strip() + "\n"


def implement(cfg: Config, cand: dict, instruction: str) -> dict:
    files = list(dict.fromkeys(cand["files"] + ["src/click/__init__.py"]))
    prompt = IMPL_PROMPT.format(instruction=instruction, sources=_sources(cfg, files))
    return llm.complete_json(cfg, "implement", cfg.model_implement, IMPL_SYSTEM, prompt)


def _python_block(text):
    m = re.findall(r"```python\s*\n(.*?)\n```", text, re.S)
    return (m[-1] if m else text).strip() + "\n"


def write_tests(cfg: Config, instruction: str) -> str:
    prompt = TESTS_PROMPT.format(instruction=instruction, min_tests=MIN_FEATURE_TESTS + 1, max_tests=MAX_FEATURE_TESTS - 2)
    return _python_block(llm.complete(cfg, "tests", cfg.model_tests, TESTS_SYSTEM, prompt))


def normalize_failure(text: str) -> str:
    """Strip run-to-run noise (timings, addresses, temp paths) from gate output, so the repair
    prompt, and therefore its cache key, is identical when the same failure recurs."""
    text = re.sub(r"\bin \d+\.\d+s\b", "in <t>s", text)
    text = re.sub(r"0x[0-9a-f]{6,}", "0x<addr>", text)
    text = re.sub(r"/tmp/[^\s'\"]+", "/tmp/<path>", text)
    return text


def repair(cfg: Config, cand, instruction, patch, wt, test_name, tests, failure, round_no) -> dict:
    files = sorted(set(cand["files"] + repo.patched_files(patch) + ["src/click/__init__.py"]))
    prompt = REPAIR_PROMPT.format(instruction=instruction, patch=patch or "(empty)", sources=_sources(cfg, files, wt),
                                  test_name=test_name, tests=tests, failure=normalize_failure(failure)[-12000:],
                                  min_tests=MIN_FEATURE_TESTS + 1)
    prompt += f"\n(repair round {round_no})\n"
    return llm.complete_json(cfg, "repair", cfg.model_repair, REPAIR_SYSTEM, prompt)
