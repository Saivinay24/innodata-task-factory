# Duration parameter type returning `datetime.timedelta`

## Background

Command-line tools often take timeouts, intervals and retention periods. Users naturally write these as `1h30m`, `45s` or `2w`. Click currently offers only numeric types for such values, so every application has to parse the string itself and decide on its own rules and error messages. This feature adds `click.Duration()`, a parameter type that parses compound duration strings into `datetime.timedelta` objects and reports consistent, explanatory errors.

## Requirements

1. `click.Duration()` is a parameter type instance. It can be passed as `type=` to `click.option`, `click.argument` and `click.prompt`. The converted value is always a `datetime.timedelta`, except for `None`, which stays `None` as with every click type.

2. **Supported units.** Matching is case-sensitive, and only these lowercase units are recognised:

   | unit | meaning |
   |------|---------|
   | `w`  | weeks (7 days) |
   | `d`  | days |
   | `h`  | hours |
   | `m`  | minutes |
   | `s`  | seconds |
   | `ms` | milliseconds |

   The unit suffix is the complete run of ASCII letters that follows a number. So `5ms` means 5 milliseconds, not 5 minutes followed by a stray `s`.

3. **Numbers.** Each number is one or more ASCII digits. It may be followed by a fractional part: a `.` and one or more digits.
   - Valid: `1.5h`, `0.25s`.
   - Invalid: `.5s`, `1.s`, `+1s`, `1e3s`.
   - Fractions are converted exactly through `timedelta` arithmetic. For example, `1.5h` equals `timedelta(minutes=90)` and `0.5ms` equals `timedelta(microseconds=500)`.

4. **Compound durations.** A string may contain one or more `<number><unit>` components written back to back, with no separators and no internal whitespace. The result is the sum of all components.
   - `1h30m` → `timedelta(hours=1, minutes=30)`.
   - `1w2d3h4m5s6ms` → `timedelta(weeks=1, days=2, hours=3, minutes=4, seconds=5, milliseconds=6)`.

5. **Unit order.** Units must appear in strictly descending order of size: `w`, `d`, `h`, `m`, `s`, `ms`. Each unit may appear at most once. Gaps are allowed, so `1d5s` is valid.

6. **Bare numbers.** A string made only of a number, with no unit, is interpreted as seconds.
   - `90` → `timedelta(seconds=90)`.
   - `2.5` → `timedelta(seconds=2.5)`.
   - A number without a unit after other components, such as `1h30`, is not allowed and fails as an invalid duration (Requirement 9.6).

7. **Zero and whitespace.** Zero is valid: `0`, `0s` and `0h0m` all give `timedelta(0)`. Leading and trailing whitespace is stripped before parsing.

8. **Non-string inputs.**
   - A `datetime.timedelta` is returned unchanged, as the same object, even if it is negative.
   - An `int` or `float` (but not `bool`) is interpreted as seconds. Negative numbers fail with the negative error.
   - Any other type, including `bool`, fails with the generic invalid-duration message.

9. **Errors.** All failures raise `click.BadParameter`. For string input, checks run in the order below, and the first one that applies decides the message. In every message, `{value!r}` is the `repr()` of the original value as passed, before stripping.
   1. **Empty.** The stripped string is empty: "empty" message.
   2. **Negative.** The stripped string starts with `-`, for example `-5`, `-5s` or `-1h30m`: "negative" message. A negative `int` or `float` also produces this message.
   3. **Malformed.** The stripped string is neither a bare number (Requirement 6) nor a full sequence of `<number><letters>` components (Requirement 4). This produces the "invalid" message. Examples: `abc`, `h`, `1h 30m`, `1h30`, `1.s`, `1h-5m`.
   4. **Unknown unit.** A component's letter run is not one of the supported units (for example `x`, `H`, `min`, `sec`): "unknown unit" message. It names the first unknown unit, scanning left to right.
   5. **Repeated or out of order.** With all units known, components are scanned left to right:
      - If a unit was already seen, the "repeated" message is raised for that unit.
      - Otherwise, if the unit is larger than or equal in size to the previous one, the "order" message is raised.
      - Examples: `1h2h` → repeated `'h'`. `30m1h` → order. `1m1h1m` → order, because the `h` is detected before the second `m`.

10. **Command-line errors.** When conversion fails during command-line parsing, click reports a usage error in the usual way. It prints the usage line, the `Try '<prog> --help' for help.` hint, a blank line, then `Error: Invalid value for '<param>': <message>`, and exits with code 2.

11. **Metavar and help.**
    - The metavar is `DURATION` for options and arguments alike. Help shows, for example, `--timeout DURATION`.
    - An explicit `metavar=` on the parameter still overrides it.

12. **Name, repr and info dict.**
    - The type's `name` attribute is `"duration"`.
    - `repr(click.Duration())` is `"DURATION"`.
    - `to_info_dict()` returns `{"param_type": "Duration", "name": "duration"}`.

13. **Interaction with existing features.**
    - Defaults given as strings (for example `default="5m"`) or as `timedelta` are converted by the same rules.
    - Environment variable values are converted the same way. With `multiple=True` or `nargs`, an environment variable value is split on whitespace, as with other non-path types.
    - Works with `multiple=True`, `nargs`, prompts (where `ctx` and `param` may be `None`), and `Tuple` types.

## Public API

```python
class click.Duration(click.ParamType[datetime.timedelta]):
    name = "duration"

    def __init__(self) -> None: ...
    def convert(self, value: t.Any, param: click.Parameter | None,
                ctx: click.Context | None) -> datetime.timedelta: ...
    def get_metavar(self, param: click.Parameter, ctx: click.Context) -> str: ...  # returns "DURATION"
```

- The constructor takes no arguments.
- Importable as `click.Duration` and `click.types.Duration`.
- No module-level singleton constant is added.
- Calling an instance with `None` returns `None`, as inherited from `ParamType`.

## Exact messages

Each line shows the message template, followed by the condition that triggers it.

- `Duration cannot be empty.` — the empty string or only whitespace.
- `Duration cannot be negative: {value!r}.` — a leading `-`, or a negative int/float.
- `{value!r} is not a valid duration.` — a malformed string, or an unsupported input type.
- `Unknown duration unit {unit!r} in {value!r}. Valid units are: w, d, h, m, s, ms.`
- `Duration unit {unit!r} appears more than once in {value!r}.`
- `Duration units must be in descending order (w, d, h, m, s, ms): {value!r}.`

On the command line these appear as `Error: Invalid value for '--opt': <message>` for options and `Error: Invalid value for 'ARG': <message>` for arguments. The exit code is **2**.

Successful invocations exit with code 0. The help metavar fragment is `DURATION`.

## Examples

```python
import click

@click.command()
@click.option("--timeout", type=click.Duration(), default="30s")
def cli(timeout):
    click.echo(repr(timeout))
```

```
$ cli --timeout 1h30m
datetime.timedelta(seconds=5400)
$ cli --timeout 90
datetime.timedelta(seconds=90)
```

```
$ cli --timeout 30m1h
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--timeout': Duration units must be in descending order (w, d, h, m, s, ms): '30m1h'.
$ echo $?
2
```

```
$ cli --timeout 5x
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--timeout': Unknown duration unit 'x' in '5x'. Valid units are: w, d, h, m, s, ms.
```

```
$ cli --help
Usage: cli [OPTIONS]

Options:
  --timeout DURATION
  --help              Show this message and exit.
```

Direct use:

| Call | Result |
|------|--------|
| `click.Duration().convert("1h2h", None, None)` | raises `BadParameter("Duration unit 'h' appears more than once in '1h2h'.")` |
| `click.Duration().convert("-5s", None, None)` | raises `BadParameter("Duration cannot be negative: '-5s'.")` |
| `click.Duration().convert("", None, None)` | raises `BadParameter("Duration cannot be empty.")` |

## Out of scope

- No changes to existing types (`INT`, `FLOAT`, `DateTime`, etc.) or their messages, metavars or reprs.
- `convert_type` and type inference from defaults are unchanged. Passing `type=datetime.timedelta`, or a `timedelta` default without an explicit type, does **not** select `Duration` automatically.
- No support for:
  - other unit spellings (`min`, `sec`, `hr`, uppercase) or units larger than weeks or smaller than milliseconds;
  - ISO 8601 durations (`PT1H`);
  - separators or internal whitespace between components;
  - signed (`+`/`-`) components.
- No range or limit options (no min/max/clamp) on `Duration`.
- No shell completion behaviour beyond the default (no suggestions).
- No formatting of `timedelta` values back into duration strings.
