# Minimum and maximum occurrence counts for `multiple=True` options

## Background

An option declared with `multiple=True`, such as `--tag`, collects every occurrence into a tuple. Click has no built-in way to require "at least 2 tags" or "at most 3 tags". Today users must write a custom callback that counts the values and raises `BadParameter`. This feature adds declarative lower and upper bounds on the number of collected values, validated the same way for every value source.

## Requirements

1. `click.Option` (and therefore `@click.option`) accepts two new keyword parameters, `min_occurrences` and `max_occurrences`. Both are `int | None` and default to `None`. `None` means no bound on that side.
2. Both values are stored unchanged on the option instance as the attributes `min_occurrences` and `max_occurrences`.
3. **Declaration-time errors** are raised when the `Option` is constructed, which is when the decorator is applied:
   1. If `min_occurrences` is not `None` and `multiple` is not `True`, raise `TypeError` with the message in "Exact messages".
   2. If `max_occurrences` is not `None` and `multiple` is not `True`, raise `TypeError` with the message in "Exact messages".
   3. If both are given and neither error above applies, but `min_occurrences > max_occurrences`, raise `ValueError` with the message in "Exact messages".
   4. If both bounds are invalid without `multiple`, the `min_occurrences` error is raised first.
   5. `min_occurrences == max_occurrences` is allowed.
   6. Passing `None` explicitly is always allowed, with or without `multiple`.
   7. No other validation of the integers is required, for example of zero or negative values.
4. **Runtime validation** uses the processed value of the option. This is the tuple after type conversion, wherever the value came from: the command line, an environment variable (including auto envvar prefix), `default_map`, the option's `default`, or an interactive prompt.
   1. "Number of values" means the length of that tuple, which is the number of occurrences. For `multiple=True` with `nargs > 1`, each occurrence is one inner tuple and counts as one value.
   2. If `min_occurrences` is set and the count is less than it, raise `click.BadParameter`.
   3. If `max_occurrences` is set and the count is greater than it, raise `click.BadParameter`.
   4. The error is attributed to the option. When run as a CLI, it is a usage error: the command exits with code **2** and prints the usage line, a "Try ... for help." line, and `Error: Invalid value for '<opt>': <message>` to stderr.
5. **Zero occurrences count.** If the option is not given anywhere, its value is the empty tuple. With `min_occurrences=2`, this is an error reporting `got 0`.
   1. Exception: when `required=True` and the value is missing, the existing `Missing option` error is raised instead. The required check takes precedence over the occurrence check.
6. The occurrence check runs after type conversion and after the required check, and before the user `callback`. If the check fails, the callback is not invoked. If it passes, the callback receives the tuple as usual.
7. In resilient parsing mode, for example during shell completion, an occurrence violation does not fail. This follows existing behaviour for value-processing errors.
8. Options without these parameters behave exactly as before.
9. `click.Argument` does not accept these parameters.

## Public API

```python
click.Option(
    param_decls=None,
    ...,                       # all existing parameters unchanged
    multiple: bool = False,
    min_occurrences: int | None = None,
    max_occurrences: int | None = None,
    **attrs,
)
```

- Both are keyword parameters of `click.Option` (importable as `click.Option` and `click.core.Option`). They are forwarded by `click.option(...)`.
- Instance attributes: `Option.min_occurrences: int | None` and `Option.max_occurrences: int | None`.
- No new top-level names are exported from `click`.

## Exact messages

**Declaration errors**

- `TypeError`: `'min_occurrences' is only valid with 'multiple'.`
- `TypeError`: `'max_occurrences' is only valid with 'multiple'.`
- `ValueError`: `'min_occurrences' cannot be greater than 'max_occurrences'.`

**Runtime `BadParameter` messages**

`{min}` and `{max}` are the bounds and `{count}` is the actual number of values. The word "value" is singular when the bound is 1, otherwise "values".

- `requires at least {min} values, got {count}`. For example `requires at least 2 values, got 1`, or `requires at least 1 value, got 0`.
- `requires at most {max} values, got {count}`. For example `requires at most 3 values, got 4`, or `requires at most 1 value, got 2`.

**CLI output**

The error line is the standard `BadParameter` form, and the exit code is `2`:

```
Error: Invalid value for '--tag': requires at least 2 values, got 1
```

When the option has several names, the hint joins them as usual, for example `'-t' / '--tag'`.

## Examples

```python
import click

@click.command()
@click.option("--tag", multiple=True, min_occurrences=2, max_occurrences=3)
def cli(tag):
    click.echo(",".join(tag))
```

Within range:

```
$ cli --tag a --tag b
a,b
```

Exit code 0.

Too few values:

```
$ cli --tag a
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--tag': requires at least 2 values, got 1
```

Exit code 2. Running `cli` with no `--tag` at all gives `... requires at least 2 values, got 0`.

Too many values:

```
$ cli --tag a --tag b --tag c --tag d
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--tag': requires at most 3 values, got 4
```

Exit code 2. The same applies when the values come from an envvar, for example `TAGS="a b c d"` with `envvar="TAGS"`.

Declaration errors:

```python
click.Option(["--tag"], min_occurrences=1)
# TypeError: 'min_occurrences' is only valid with 'multiple'.

click.Option(["--tag"], multiple=True, min_occurrences=3, max_occurrences=2)
# ValueError: 'min_occurrences' cannot be greater than 'max_occurrences'.
```

## Out of scope

- Help output: no new text, range hint, or metavar change is added to `--help`.
- `Option.to_info_dict()` / `Context.to_info_dict()` output is unchanged; no new keys are added.
- `Argument`, `nargs=-1`, and `nargs` validation are unchanged.
- Behaviour of options without the new parameters is unchanged, including defaults, sources, callbacks, and error messages.
- Values supplied directly through `Context.invoke` / `Context.forward` are not validated against these bounds.
