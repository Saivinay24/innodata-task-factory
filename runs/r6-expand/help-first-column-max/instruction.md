# Context setting to control maximum width of the option column in help

## Background

Help pages lay out options, positional arguments and subcommands as a two-column definition list. The first column is capped at 30 characters, and users cannot change that cap without subclassing the formatter. When an option spec is longer than 30 characters, such as `--a-really-very-long-option-name TEXT`, its help text is pushed onto the next line. Users need a simple context setting to widen or narrow that first column, configurable through `context_settings` and inherited by subcommands.

## Requirements

1. `click.Context` accepts a new keyword argument `help_first_column_max`, with a default of `None`. It can be supplied in three ways, like other context settings:
   - directly to the `Context` constructor;
   - through a command's `context_settings` dict;
   - as an extra keyword argument to `Command.main()` / `Command.make_context()`.
2. Every context exposes the resolved value as the attribute `Context.help_first_column_max`, which is always an `int`. It is resolved in this order:
   1. If a value is explicitly given (not `None`), that value is used.
   2. Otherwise, if the context has a parent, the parent's `help_first_column_max` is used. This makes it inherited by subcontexts, including subcommand contexts and contexts created by `Context.invoke`.
   3. Otherwise it is `30`.
3. A subcommand whose own `context_settings` contains `help_first_column_max` uses its own value. This overrides the value inherited from the parent group.
4. If the explicitly given value is less than `1` (for example `0` or `-5`), constructing the `Context` raises `ValueError` with the message given in "Exact messages".
   - The check happens at context creation, so it also fires inside `make_context` / `main()` when the value comes from `context_settings`.
   - The error is a plain `ValueError` and not a Click usage error. It is not converted into an `Error:` line or exit code 2. It propagates to the caller, even in standalone mode.
   - The value `1` is valid.
   - Behaviour for non-integer values is unspecified.
5. `Context.make_formatter()` creates the formatter as `formatter_class(width=..., max_width=..., col_max=self.help_first_column_max)`. Width handling is unchanged, and `col_max` is passed as a keyword argument.
6. `click.HelpFormatter` accepts a new keyword argument `col_max: int = 30` and stores it as the attribute `HelpFormatter.col_max`. The formatter itself does not validate this value.
7. `HelpFormatter.write_dl(rows, col_max=None, col_spacing=2)`:
   - When `col_max` is `None` (the default), the formatter's `col_max` attribute is used as the first-column maximum.
   - When an explicit integer is passed, it takes precedence over the attribute.
   - The layout algorithm is otherwise unchanged:
     - The first column width is `min(longest term length, col_max) + col_spacing`.
     - A term longer than `col_max` is written on its own line, and its description starts on the next line, indented to the second column.
8. The "Options" section, the "Positional arguments" section, and a group's "Commands" section all use the context's `help_first_column_max` as the first-column maximum.
9. When `help_first_column_max` is not provided anywhere, all rendered help output is byte-for-byte identical to the output before this change. A `HelpFormatter` constructed without `col_max` also behaves exactly as before.
10. The usage line, help text, epilog, and the wrapping width of the second column (other than its dependence on the first-column width) are unaffected.

## Public API

- `click.Context(command, parent=None, ..., show_default=None, help_first_column_max: int | None = None)`
  - The new keyword argument comes after all existing parameters.
  - New instance attribute: `Context.help_first_column_max: int`.
- `click.Context.make_formatter() -> HelpFormatter` now passes `col_max=` to `formatter_class`.
- `click.HelpFormatter(indent_increment: int = 2, width: int | None = None, max_width: int | None = None, col_max: int = 30)`
  - New instance attribute: `HelpFormatter.col_max: int`.
  - Also importable as `click.formatting.HelpFormatter`.
- `click.HelpFormatter.write_dl(rows: Iterable[tuple[str, str]], col_max: int | None = None, col_spacing: int = 2) -> None`
- `Context` remains importable as `click.Context` (and `click.core.Context`). The setting name used in `context_settings` is the string `"help_first_column_max"`.

## Exact messages

- Invalid value (less than 1), raised as `ValueError` at context creation:

  `help_first_column_max must be at least 1, got {value}.`

  For example, passing `0` gives `help_first_column_max must be at least 1, got 0.` and passing `-5` gives `help_first_column_max must be at least 1, got -5.`
- This is not a usage error. There is no `Error:` prefix and no exit code 2, and the exception propagates.
- No new help-text strings are introduced. Existing strings such as `Options:`, `Commands:`, `Positional arguments:` and `Show this message and exit.` are unchanged.

## Examples

All examples assume a formatter width of 78 (an 80-column terminal).

```python
import click

@click.command()
@click.option("--a-really-very-long-option-name", help="Some help.")
def cli(a_really_very_long_option_name):
    pass
```

**1. Default (setting not provided).** `cli --help` produces the same output as before this change:

```
Usage: cli [OPTIONS]

Options:
  --a-really-very-long-option-name TEXT
                                  Some help.
  --help                          Show this message and exit.
```

(The description column starts at column 34.)

**2. Widened column.** With `@click.command(context_settings={"help_first_column_max": 40})`, `cli --help` prints:

```
Usage: cli [OPTIONS]

Options:
  --a-really-very-long-option-name TEXT  Some help.
  --help                                 Show this message and exit.
```

(The description column starts at column 41. A subcommand of a group configured this way inherits the value 40 unless it sets its own.)

**3. Invalid value.**

```python
click.Context(cli, help_first_column_max=0)
# ValueError: help_first_column_max must be at least 1, got 0.
```

`cli.main([], help_first_column_max=0)` raises the same `ValueError`. It does not print `Error:` and does not exit with code 2.

## Out of scope

- Help output when the setting is not provided must not change in any way. This includes width, wrapping, spacing and section order.
- `Context.to_info_dict()` output is unchanged; the new setting is not added to it.
- No new decorator parameter or CLI option is added. The setting is configured only via `Context` / `context_settings` / `main()` extras.
- Usage-line formatting, `max_content_width` / `terminal_width` semantics, and `col_spacing` defaults are unchanged.
- Existing calls to `write_dl` that pass an explicit `col_max` keep their exact behaviour.
