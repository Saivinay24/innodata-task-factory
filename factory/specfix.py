"""Spec neutrality gate (G2b): instruction.md states behaviour, never an implementation technique.

The spec writer is told "describe behaviour, never implementation", but nothing checked it. A spec
that prescribes a mechanism ("exact (decimal arithmetic)") steers a solver into one design, and that
design can collide with a repository convention the spec never mentions (click's test_light_imports
forbids new import-time modules such as decimal). The task then measures obedience to a wording, not
skill at the feature.

  lint     deterministic: flags spans that name a stdlib mechanism as the way to compute something.
  repair   one LLM call rewrites ONLY the flagged lines to state the observable behaviour.
  checks   the rewritten text must (1) pass the neutrality lint, (2) differ from the original only on
           flagged lines, (3) still pass the hidden-test lint G2 (every asserted literal and new API
           name stated). Otherwise the original is kept and the finding is reported.

Runs after packaging (before the blind gate) as part of `factory run`, so the instruction the blind
gate and the ladder see is already neutral. Cached like every LLM call, so `make replay` reproduces it.
"""

import difflib
import json
import re
from datetime import datetime
from pathlib import Path

from . import gates, llm
from .config import Config
from .package import normalise_prose

# A named computation mechanism from the standard library, used as the way to do something.
_MECHANISMS = r"(?:decimal|fractions?|regex(?:es)?|regular expressions?|functools|itertools|struct|bisect)"
NEUTRALITY_PATTERNS = (
    re.compile(r"\(\s*" + _MECHANISMS + r"\b[^)\n]{0,30}\)", re.I),                       # "(decimal arithmetic)"
    re.compile(r"\b" + _MECHANISMS + r"\s+(?:arithmetic|module|library|class|objects?)\b", re.I),
    re.compile(r"\b(?:use|using|via|through|with)\s+(?:the\s+)?`?" + _MECHANISMS + r"`?\b", re.I),
)

SYSTEM = (
    "You edit a feature specification so that it states observable behaviour only. You never add, "
    "remove or weaken a requirement; you only remove the naming of an implementation technique."
)

PROMPT = """This specification names an implementation technique where it should only state behaviour.
A solver must be free to choose any implementation that behaves as specified.

=== instruction.md (current) ===
{instruction}

=== lines that prescribe an implementation technique ===
{findings}

Rewrite ONLY the listed lines so they state the observable behaviour (for example "exact, with no
floating point rounding" instead of naming a numeric type or module). Keep every example, value,
message and every other line exactly as it is. Return the COMPLETE instruction.md, markdown only,
no preamble.
"""


def lint(instruction: str) -> list:
    """[(line_no, line, span)] for every implementation-prescribing span."""
    out = []
    for i, line in enumerate(instruction.splitlines(), 1):
        for pat in NEUTRALITY_PATTERNS:
            m = pat.search(line)
            if m:
                out.append((i, line, m.group(0)))
                break
    return out


def _changed_lines(old: str, new: str) -> set:
    changed = set()
    sm = difflib.SequenceMatcher(a=old.splitlines(), b=new.splitlines(), autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":  # an insertion is attributed to the line it follows
            changed.update(range(i1 + 1, i2 + 1) or [max(i1, 1)])
    return changed


def fix_task(cfg: Config, task_dir: Path) -> dict:
    path = task_dir / "instruction.md"
    original = path.read_text()
    findings = lint(original)
    row = {"task": task_dir.name, "findings": [{"line": n, "span": s} for n, _, s in findings]}
    if not findings:
        return {**row, "status": "neutral"}
    text = llm.complete(cfg, "spec_neutrality", cfg.model_spec, SYSTEM, PROMPT.format(
        instruction=original, findings="\n".join(f"line {n}: {line.strip()}" for n, line, _ in findings)))
    text = normalise_prose(re.sub(r"^```(?:markdown|md)?\n|\n```$", "", text.strip()).strip() + "\n")
    problems = []
    if lint(text):
        problems.append(f"still prescribes: {[s for _, _, s in lint(text)]}")
    stray = sorted(_changed_lines(original, text) - {n for n, _, _ in findings})
    if stray:
        problems.append(f"changed lines that were not flagged: {stray[:10]}")
    test_file = next((task_dir / "tests").glob("test_feature_*.py"))
    g2 = gates.lint_tests(test_file.read_text(), text, gates.base_identifiers(cfg))
    if g2:
        problems.append(f"hidden-test lint G2 fails on the rewritten text: {g2[:5]}")
    if problems:
        return {**row, "status": "kept original", "problems": problems}
    path.write_text(text)
    diff = "".join(difflib.unified_diff(original.splitlines(True), text.splitlines(True), "before", "after", n=0))
    return {**row, "status": "rewritten", "diff": diff}


# --- G2d API signature lint: a return annotation in the instruction's Public API block must agree with
# the reference implementation's. The coverage judge only looks for a statement that SUPPORTS each
# hidden check; it cannot see a second statement that contradicts it. bytesize said
# `get_metavar(...) -> str  # returns "SIZE"` while the reference returns None for arguments (so click
# keeps the argument's own name), and the hidden test checks the argument case: 5 of 7 blind runs
# followed the stub. A signature mismatch is deterministic to detect.
_DEF = re.compile(r"def\s+(\w+)\s*\((?:[^()]|\([^()]*\))*\)\s*->\s*([^:\n]+?)\s*:", re.S)


def _norm_type(t: str) -> str:
    t = re.sub(r"\s+", "", t.split("#")[0])
    t = re.sub(r"^(?:t\.|typing\.)?Optional\[(.*)\]$", r"\1|None", t)
    t = re.sub(r"\b[A-Za-z_]\w*\.(?=[A-Za-z_])", "", t)  # module qualifiers: datetime.timedelta -> timedelta
    return "|".join(sorted(t.split("|")))


def api_lint(instruction: str, patch: str) -> list:
    """[(name, spec annotation, reference annotations)] for each Public API def whose return type
    matches none of the reference patch's defs of the same name."""
    m = re.search(r"^## Public API\s*$(.*?)(?=^## |\Z)", instruction, re.M | re.S)
    if not m:
        return []
    added = "\n".join(ln[1:] for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    ref = {}
    for name, ann in _DEF.findall(added):
        ref.setdefault(name, set()).add(_norm_type(ann))
    out = []
    for name, ann in _DEF.findall(m.group(1)):
        if name in ref and _norm_type(ann) not in ref[name]:
            out.append((name, ann.strip(), sorted(ref[name])))
    return out


AMENDMENTS = Path(__file__).resolve().parent / "spec_amendments.json"

AMEND_PROMPT = """Apply this scope amendment to the specification below.

=== instruction.md (current) ===
{instruction}

=== amendment (applies to {scope} and the Out of scope section only) ===
{directive}

Change only {scope} and the Out of scope section; keep every other line exactly as it is
(same numbering, same wording). Return the COMPLETE instruction.md, markdown only, no preamble.
"""


def _scope(req: int, sections=()) -> str:
    return f"Requirement {req}" + "".join(f", the {s} section" for s in sections)


def _allowed_lines(text: str, req: int, sections=()) -> set:
    """Line numbers of Requirement `req`'s block, of each named `## <section>` and of Out of scope."""
    lines, allowed, inside = text.splitlines(), set(), None
    for i, line in enumerate(lines, 1):
        if re.match(rf"^{req}\. ", line):
            inside = "req"
        elif inside == "req" and (re.match(r"^\d+\. ", line) or line.startswith("## ")):
            inside = None
        if line.startswith("## Out of scope") or any(line.strip() == f"## {s}" for s in sections):
            inside = "oos"
        elif inside == "oos" and line.startswith("## "):
            inside = None
        if inside:
            allowed.add(i)
    if inside == "oos":
        allowed.add(len(lines) + 1)  # an appended bullet at the end of the file
    return allowed


def amend_task(cfg: Config, task_dir: Path, amendment: dict) -> dict:
    path = task_dir / "instruction.md"
    original = path.read_text()
    req, sections = amendment["requirement"], tuple(amendment.get("sections", ()))
    row = {"task": task_dir.name, "amendment": "scope", "requirement": req, "reason": amendment["reason"]}
    text = llm.complete(cfg, "spec_amend", cfg.model_spec, SYSTEM, AMEND_PROMPT.format(
        instruction=original, scope=_scope(req, sections), directive=amendment["directive"]))
    text = normalise_prose(re.sub(r"^```(?:markdown|md)?\n|\n```$", "", text.strip()).strip() + "\n")
    problems = []
    if lint(text):
        problems.append(f"prescribes an implementation: {[s for _, _, s in lint(text)]}")
    stray = sorted(_changed_lines(original, text) - _allowed_lines(original, req, sections))
    if stray:
        problems.append(f"changed lines outside {_scope(req, sections)} / Out of scope: {stray[:10]}")
    patch = task_dir / "solution" / "solution.patch"
    if patch.exists() and len(api_lint(text, patch.read_text())) > len(api_lint(original, patch.read_text())):
        problems.append(f"API signature lint G2d gets worse: {api_lint(text, patch.read_text())}")
    test_file = next((task_dir / "tests").glob("test_feature_*.py"))
    g2 = gates.lint_tests(test_file.read_text(), text, gates.base_identifiers(cfg))
    if g2:
        problems.append(f"hidden-test lint G2 fails on the amended text: {g2[:5]}")
    if problems:
        return {**row, "status": "kept original", "problems": problems}
    path.write_text(text)
    diff = "".join(difflib.unified_diff(original.splitlines(True), text.splitlines(True), "before", "after", n=0))
    return {**row, "status": "amended", "diff": diff}


def fix_all(cfg: Config, task_dirs: list, evidence: bool = True) -> dict:
    rows = [fix_task(cfg, d) for d in task_dirs]
    amendments = json.loads(AMENDMENTS.read_text()) if AMENDMENTS.exists() else {}
    for d in task_dirs:
        if d.name in amendments:
            r = amend_task(cfg, d, amendments[d.name])
            print(f"spec-amendment {d.name}: {r['status']} {r.get('problems', '')}", flush=True)
            rows.append({**r, "findings": [{"amendment": r["requirement"]}]})
    for r in rows:
        print(f"spec-neutrality {r['task']}: {r['status']} {[f.get('span', f.get('amendment')) for f in r['findings']]}", flush=True)
    api = {}
    for d in task_dirs:  # G2d: report-only; a finding is fixed through a recorded amendment
        patch = d / "solution" / "solution.patch"
        found = api_lint((d / "instruction.md").read_text(), patch.read_text()) if patch.exists() else []
        api[d.name] = [{"def": n, "spec": a, "reference": r} for n, a, r in found]
        print(f"api-signature-lint {d.name}: {api[d.name] or 'clean'}", flush=True)
    data = {"at": datetime.now().strftime("%Y%m%d-%H%M"), "rows": rows, "api_signature_lint": api}
    if evidence and any(r["findings"] for r in rows):
        cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
        (cfg.evidence_dir / f"spec_neutrality_{data['at']}.json").write_text(json.dumps(data, indent=1))
    return data
