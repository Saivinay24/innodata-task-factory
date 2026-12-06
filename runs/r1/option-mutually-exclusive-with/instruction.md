# Declare mutually exclusive options with `mutually_exclusive_with=`

## Background

Command line tools often have options that must not be combined, such as `--json` and `--csv`. Click users currently enforce this with a custom callback that inspects `ctx.params`. That check is fragile because it depends on the order in which parameters are processed. Click should let an option declare which other parameters it conflicts with, and report a clear usage error when the user provides both.

## Requirements

1. `click.Option` (and therefore `@click.option`) accepts a new keyword parameter, `mutually_exclusive_with`. It takes a sequence of parameter names and defaults to `None`.

2. The names refer to the parameter `name` (the Python identifier the value is stored under, e.g. `"csv"`), not to option strings such as `"--csv"`. A name may refer to any parameter declared on the same command, whether an option or an argument.

3. After construction, the option exposes the names as the attribute `mutually_exclusive_with`. This attribute is a `list[str]` in the order given. It is an empty list when the parameter was omitted or `None`. A single `str` is treated as a list containing that one name.

4. The declaration is one-sided. If option A lists B, combining A and B is an error even when B does not list A. Declaring the relationship on both sides is allowed and produces exactly one error.

5. **Validation at context creation.** When a `click.Context` is created for a command, every name in every option's `mutually_exclusive_with` is checked.
   - Each name must match the `name` of a parameter declared on that command.
   - The automatic help option does not count.
   - Parameters of parent or child commands do not count.
   - If a name does not match, `TypeError` is raised from the `Context` constructor.
   - The `TypeError` happens on every path that creates a context: `Command.make_context`, `Command.main`, the test runner, direct `Context(cmd)` construction, `--help`, and shell completion.
   - The error is not converted into a usage error.
   - Listing the option's own name is not an error and has no effect.

6. **Conflict detection.** The check runs after all of the command's parameters have been parsed and processed, including type conversion, callbacks and prompts. For an option O and a listed name N, a conflict exists when both of the following are true:
   - The parameter source of O's name is "explicit".
   - The parameter source of N is "explicit".

7. "Explicit" means the source, as returned by `ctx.get_parameter_source(name)`, is one of:
   - `ParameterSource.COMMANDLINE`
   - `ParameterSource.ENVIRONMENT`, including automatic envvar prefixes
   - `ParameterSource.PROMPT`

   The following sources never count as explicit:
   - `ParameterSource.DEFAULT`
   - `ParameterSource.DEFAULT_MAP`
   - `None` (no source recorded)

   Some consequences:
   - A `multiple=True` option given zero times is not explicit.
   - A flag set through `default_map` is not explicit.
   - A boolean flag given in its secondary form (e.g. `--no-shout`) on the command line is explicit.

8. On a conflict, Click raises `click.UsageError` with the context attached. The message names O first and the conflicting parameter second, as specified in "Exact messages". In standalone mode this prints the usage line, the "Try ... for help." hint and `Error: <message>` to stderr, and exits with code 2. With `standalone_mode=False` the `UsageError` propagates to the caller.

9. **Order of checks.**
   - Options are examined in the command's parameter declaration order.
   - For each option, names are examined in the order listed.
   - The first conflict found is reported and only one error is raised.
   - The check happens before the "Got unexpected extra argument(s)" check.
   - The check happens after each parameter's own processing. Errors raised while processing a single parameter, such as `BadParameter` or `MissingParameter`, take precedence.
   - Callbacks of the conflicting options will already have run when the conflict error is raised.

10. Eager parameters that exit during processing exit before the conflict check, so `--json --csv --help` shows help and exits 0. This includes `--help` and `--version`.

11. When the context uses `resilient_parsing=True`, no conflict error is raised. This applies, for example, during shell completion. The unknown-name `TypeError` from requirement 5 is still raised.

12. Values supplied programmatically through `Context.invoke` or `Context.forward` are not checked.

13. In groups, each command checks only its own parameters, at its own level. A group option that conflicts with a subcommand option cannot be declared.

14. Help output, usage lines, `to_info_dict()` output and shell completion candidates are unchanged by this feature.

15. `click.Argument` does not accept `mutually_exclusive_with`. Passing it raises `TypeError`, as for any unexpected keyword argument.

## Public API

- `click.Option(..., mutually_exclusive_with: collections.abc.Sequence[str] | str | None = None, ...)` is a new keyword-only-in-practice parameter, accepted alongside the existing `Option` parameters.
- `@click.option(*param_decls, mutually_exclusive_with=[...], ...)` forwards the parameter to `Option`.
- `Option.mutually_exclusive_with: list[str]` is a public instance attribute that is always a list.
- No new importable names are added. The feature is reached through `click.Option` / `click.option`, and is also available as `click.core.Option`.

## Exact messages

**Display names.** The messages identify parameters as follows:
- **Option:** the longest of its primary option strings. If several are equally long, the earliest declared is used. For example, `-j`/`--json` gives `--json`. Secondary (`/--no-x`) strings are never used.
- **Argument:** its human-readable name, which is the `metavar` if set and otherwise the upper-cased name, e.g. `FILE`.
- **Several parameters sharing name N:** the first such parameter in declaration order is used. This happens with feature switches.

**Conflict error.** This is a `UsageError`, exit code 2, printed as `Error: <message>`:

```
Option '<option display>' cannot be used together with '<other display>'.
```

For example: `Option '--json' cannot be used together with '--csv'.`

**Unknown name.** This is a `TypeError` raised when the context is created:

```
Option '<option display>' lists unknown parameter '<name>' in 'mutually_exclusive_with'.
```

For example: `Option '--json' lists unknown parameter 'cvs' in 'mutually_exclusive_with'.`

**Standalone output for a conflict.** This goes to stderr with exit code 2:

```
Usage: <command path> [OPTIONS] ...
Try '<command path> --help' for help.

Error: Option '--json' cannot be used together with '--csv'.
```

## Examples

```python
import click

@click.command()
@click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["as_csv"])
@click.option("--csv", "as_csv", is_flag=True)
def cli(as_json, as_csv):
    click.echo(f"json={as_json} csv={as_csv}")
```

Combining both options fails:

```
$ cli --csv --json
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Option '--json' cannot be used together with '--csv'.
$ echo $?
2
```

The error names `--json` first because it declares the exclusion, regardless of command line order.

Either option alone works:

```
$ cli --json
json=True csv=False
$ cli --csv
json=False csv=True
```

The rule also applies across environment variables and the command line. With `@click.option("--csv", "as_csv", is_flag=True, envvar="OUT_CSV")`:

```
$ OUT_CSV=1 cli --json
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Option '--json' cannot be used together with '--csv'.
```

A value from `default_map` does not count, so running with `default_map={"as_csv": True}` and `--json` prints `json=True csv=True`.

An unknown name fails when the context is created:

```python
@click.command()
@click.option("--json", is_flag=True, mutually_exclusive_with=["cvs"])
@click.option("--csv", is_flag=True)
def cli(json, csv): ...

cli.make_context("cli", [])
# TypeError: Option '--json' lists unknown parameter 'cvs' in 'mutually_exclusive_with'.
```

## Out of scope

- Behaviour of commands whose options do not use `mutually_exclusive_with` must not change in any way. This covers parsing, processing order, parameter sources, error messages and exit codes.
- No changes to help text, usage strings, `to_info_dict()`, or shell completion.
- No "at least one of" or "required group" semantics. Providing none of the options is always allowed.
- No cross-command (parent/subcommand) exclusivity.
- `ParameterSource`, `Context.get_parameter_source`, existing `UsageError` formatting, and callback evaluation order remain as they are.
