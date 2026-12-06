# ByteSize parameter type for human-readable sizes

## Background

CLIs that accept cache sizes, buffer sizes or upload limits want users to type values such as `10MB` or `1.5GiB` instead of raw byte counts. Click has no built-in type for this, so every author writes and maintains their own size parser. This feature adds `click.ByteSize()`, a parameter type that converts human-readable size strings into an `int` number of bytes and reports invalid input consistently.

## Requirements

1. `click.ByteSize()` returns a parameter type instance. It can be used as `type=` for options and arguments, and it can be called directly, like any other click parameter type.

2. **Successful conversion always returns a Python `int`.** The result is a number of bytes and is always greater than or equal to 0.

3. **Accepted string grammar.** After stripping leading and trailing whitespace, the string must consist of:
   - a number,
   - then optional whitespace,
   - then an optional unit.

4. **Number format.**
   - The number is one or more ASCII digits.
   - It may be followed by a `.` and one or more ASCII digits. For example, `10`, `1.5` and `0.25` are valid.
   - These are invalid: a leading sign (`+` or `-`), a missing integer part (`.5`), a trailing bare dot (`5.`), exponent notation (`1e3`), digit separators (`1_000`, `1,000`), and anything else.

5. **No unit.** When the unit is omitted, the number is a count of bytes. For example, `"1024"` returns `1024`.

6. **Decimal units (factor 1000).**

   | Unit | Multiplier |
   |------|------------|
   | `B`  | 1 |
   | `KB` | 1000 |
   | `MB` | 1000² |
   | `GB` | 1000³ |
   | `TB` | 1000⁴ |

7. **Binary units (factor 1024).**

   | Unit  | Multiplier |
   |-------|------------|
   | `KiB` | 1024 |
   | `MiB` | 1024² |
   | `GiB` | 1024³ |
   | `TiB` | 1024⁴ |

8. **Unit matching is case-insensitive.**
   - `kb`, `Kb`, `KB` and `kB` all mean 1000.
   - `kib`, `KIB` and `KiB` all mean 1024.
   - `b` means 1.
   - No other unit spellings are accepted. For example, `K`, `M`, `KiB/s`, `bytes`, `kbit` and `XB` are all rejected.

9. **Whitespace.** Any amount of whitespace is permitted:
   - between the number and the unit (`"10 MB"`, `"10\tMB"`, `"10MB"` are equivalent), and
   - before and after the whole value (`"  10MB  "`).

10. **Fractional results are rounded down.**
    - The result is the floor of (number × multiplier).
    - The result must be exact, computed from the decimal value as written, with no floating point rounding error. For example:
      - `"1.5KB"` → `1500`
      - `"1.5KiB"` → `1536`
      - `"0.29KB"` → `290`
      - `"1.0005KB"` → `1000`
      - `"0.5"` → `0`
      - `"1.9B"` → `1`
    - Arbitrarily large values are computed exactly. For example, `"1000000TiB"` → `1000000 * 1024**4`.

11. **Non-string input.**
    - A value that is already an `int` (excluding `bool`) and is ≥ 0 is returned unchanged.
    - A negative `int` fails.
    - `None` converts to `None`, as with every parameter type.

12. **Every failure raises `click.BadParameter` with the single message given in "Exact messages".** The failure cases are:
    - negative numbers (string or int),
    - unknown units,
    - malformed numbers,
    - an empty or whitespace-only string,
    - a unit with no number (`"MB"`),
    - any other text not matching the grammar.

    The `{value!r}` in the message is the `repr()` of the original value as passed in, before whitespace stripping.

13. **Command-line behaviour.** When used on the command line, an invalid value is a usage error:
    - The command exits with code 2.
    - Output follows click's standard format, `Error: Invalid value for '<param>': <message>`, preceded by the usage line and the "Try ... for help." hint.

14. **Metavar.** The metavar is stated per parameter kind.
    - **Options:** the type's metavar is `SIZE`. An option `--size` with this type is shown in help as `--size SIZE`.
    - **Arguments:** `get_metavar` returns `None`, so the argument keeps click's normal display of its own upper-cased name. An argument named `limit` is shown in usage as `LIMIT`, and its error line names `'LIMIT'`.

15. **Name and info dict.**
    - The type's `name` attribute is `"bytesize"`.
    - `to_info_dict()` returns exactly `{"param_type": "ByteSize", "name": "bytesize"}`.

16. **Interaction with existing option features.** The type works with these features like any other scalar type:
    - **Defaults:** a string default such as `default="1MB"` is converted, as is an int default.
    - **Environment variables:** values are read and converted.
    - **`multiple=True`:** each value is converted independently.
    - **Prompts:** conversion works with `ctx`/`param` set to `None`.
    - **`nargs`:** each item is converted independently.

## Public API

```python
class ByteSize(click.ParamType):  # ParamType[int]
    name = "bytesize"
    def __init__(self) -> None: ...
    def convert(self, value, param: click.Parameter | None, ctx: click.Context | None) -> int: ...
    def get_metavar(self, param: click.Parameter, ctx: click.Context) -> str | None: ...  # "SIZE" for options, None for arguments
    def to_info_dict(self) -> dict: ...  # {"param_type": "ByteSize", "name": "bytesize"}
```

- The constructor takes no arguments.
- The class is importable as `click.ByteSize` and as `click.types.ByteSize`.

## Exact messages

Every conversion failure uses this message, verbatim:

```
{value!r} is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.
```

Examples:
- `"10XB"` → `'10XB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.`
- `"-5MB"` → `'-5MB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.`
- `-5` (int) → `-5 is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.`
- `""` → `'' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.`

On the command line:
- Exit code: `2`.
- Error line format: `Error: Invalid value for '--size': <message>`.
- For an argument, the parameter is named as usual, e.g. `Error: Invalid value for 'LIMIT': <message>`.

Help-text fragment for an option `--size`: `--size SIZE`.

## Examples

All examples use this command:

```python
@click.command()
@click.option("--size", type=click.ByteSize(), default="1MB")
def cli(size):
    click.echo(size)
```

**Example 1: valid values**

```
$ cli --size 1.5GiB
1610612736
$ cli --size "10 kb"
10000
$ cli
1000000
```

**Example 2: unknown unit (exit code 2)**

```
$ cli --size 10XB
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--size': '10XB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.
```

**Example 3: negative value and help**

```
$ cli --size=-1KB
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--size': '-1KB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.
```

`cli --help` contains the fragment `--size SIZE`.

## Out of scope

- Existing parameter types are unchanged, including their names, metavars, messages, `to_info_dict` output and `convert_type` inference.
  - Passing `int` or `str` as a type still maps to `INT` and `STRING`.
  - No Python type is automatically inferred as `ByteSize`.
- No min/max bounds, clamping or constructor options are added.
- No other units are added: no `K`/`M` shorthands, no bits, no PB/EB/PiB.
- Bytes are never formatted back into human-readable strings.
- No shell completion is provided; the type returns no completions.
- Error-handling machinery, exit codes and usage-error formatting are not changed.
