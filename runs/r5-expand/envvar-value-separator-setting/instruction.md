# Configurable separator for splitting multi-value environment variables

## Background

Click splits environment variable values for multi-value parameters (`multiple=True`, or `nargs` other than 1) on whitespace. For `click.Path` and `click.File` it splits on `os.pathsep`. Teams that store lists as comma-separated values (for example `HOSTS=a,b,c`) currently have to write a custom parameter type for every such option. This feature adds a context setting, `envvar_value_separator`, which sets a single separator for a command and all of its subcommands.

## Requirements

1. `click.Context` accepts a new keyword argument `envvar_value_separator`. Its type is `str | None` and its default is `None`. The value is stored on the context as the attribute `envvar_value_separator`.

2. The setting can be supplied through `context_settings` on any command or group. It can also be supplied as an extra keyword to `Command.main()` or `Command.make_context()`, like any other context argument.

3. **Inheritance:** if `envvar_value_separator` is `None` (not given) when a context is created and the context has a parent, the context takes its parent's `envvar_value_separator` value.
   - This applies to subcommand contexts created during normal group invocation, including chained groups.
   - It also applies to contexts created by `Context.invoke` and `Context.forward`.
   - A child command that sets its own non-`None` value in `context_settings` overrides the inherited value for itself and its descendants.

4. **Validation:** passing an empty string `""` as `envvar_value_separator` raises `ValueError` when the `Context` is constructed. This includes construction triggered by invoking a command whose `context_settings` contain `"envvar_value_separator": ""`.
   - The error is not a usage error.
   - It propagates as a `ValueError`.
   - Under `CliRunner.invoke` it is captured as `result.exception`, with a non-zero exit code.

5. **Splitting when the setting is set:** when the current context's `envvar_value_separator` is a non-empty string, an environment variable value for a multi-value parameter is split on that exact string.
   - Multi-character separators such as `"::"` or `", "` are allowed. They are matched literally, not as a regular expression.
   - The rule applies to all of these:
     - options with `multiple=True`;
     - options with `nargs > 1`;
     - options with both (the split items are grouped into tuples of `nargs`, exactly as today);
     - arguments with `nargs != 1`, including `nargs=-1`.
   - It applies whether the variable was named explicitly through `envvar=` or derived from `auto_envvar_prefix`.

6. **Empty items are dropped:** after splitting with the configured separator, any item that is exactly the empty string is removed.
   - Leading, trailing, or repeated separators therefore produce no empty items. For example, with `","`, the value `",a,,b,"` yields `["a", "b"]`.
   - Items are otherwise kept verbatim. Surrounding whitespace is **not** stripped: `"a, b"` with `","` yields `["a", " b"]`.
   - A whitespace-only item is not empty and is kept.

7. **The separator overrides type-specific splitting:** when the setting is set, it takes precedence over all type-specific splitting.
   - It overrides `envvar_list_splitter` on built-in types, including the `os.pathsep` splitting of `click.Path` and `click.File`.
   - It overrides custom `ParamType` subclasses that override `split_envvar_value`. A custom override is used **only** when the context setting is unset (`None`).

8. **Behaviour when the setting is unset:** when `envvar_value_separator` is `None` on the current context, or there is no current context, splitting behaves exactly as before.
   - Values are split on whitespace by default, or on the type's `envvar_list_splitter`.
   - A type's own `split_envvar_value` override is honoured.
   - The existing handling of empty items for non-whitespace splitters is unchanged in this mode.

9. **`ParamType.split_envvar_value(rv)` checks the current context:** when it is called directly while a context with a non-empty `envvar_value_separator` is active (for example inside `with ctx:`), it splits on that separator and drops empty items, as in requirement 6. Otherwise it keeps its existing behaviour.

10. **String values from `default_map`:** when Click splits a string value from `default_map` for a parameter with `nargs != 1`, it follows the same rules as requirements 5–8.

11. **Behaviour that is not affected:**
    - Single-value parameters (`nargs == 1` and not `multiple`) always receive the raw environment string unsplit, even if it contains the separator.
    - Flag options (boolean and non-boolean) interpret their environment value exactly as before.
    - Command-line values are never split by this setting.
    - Empty or unset environment variables are still ignored, as before.

12. **Parameter source:** the parameter source for values obtained from the environment remains `ParameterSource.ENVIRONMENT`.

13. **When splitting leaves no items:** if splitting yields no items at all (for example, the value `",,,"` with separator `","`), the parameter receives an empty sequence from the environment.
    - A `multiple=True` option gets `()`.
    - A required multi-value parameter then fails with the normal missing-parameter usage error.
    - A fixed `nargs > 1` parameter fails with the normal "Takes N values" error.

14. **Wrong number of items for fixed `nargs`:** if a fixed `nargs > 1` parameter receives a number of split items other than `nargs`, it raises the existing `BadParameter` error.
    - With `multiple=True` and `nargs > 1`, the items are grouped into tuples of `nargs` and any incomplete trailing group is discarded, exactly as today.
    - As with all click usage errors, standalone mode prints `Error: <message>` to stderr and exits with code 2.

## Public API

- `click.Context(command, parent=None, ..., show_default=None, envvar_value_separator=None)`
  - New keyword parameter `envvar_value_separator: str | None = None`.
  - New instance attribute `Context.envvar_value_separator: str | None`. It holds the effective value after inheritance from the parent.
  - Raises `ValueError` if `envvar_value_separator == ""`.
- Usage through context settings: `@click.command(context_settings={"envvar_value_separator": ","})` or `@click.group(context_settings={"envvar_value_separator": ","})`.
- `click.ParamType.split_envvar_value(self, rv: str) -> Sequence[str]`. The signature is unchanged. The behaviour depends on the active context, as described in requirement 9.
- No new importable names. The class is `click.Context`, also available as `click.core.Context`.

## Exact messages

- Empty separator, raised as `ValueError` at `Context` construction:
  `'envvar_value_separator' must be a non-empty string or None.`
- Wrong number of values for a fixed `nargs` option. This is the existing message; it exits with code 2 and goes to stderr:
  `Error: Invalid value for '--point': Takes 2 values but 3 were given.`
  The singular form is `Takes {nargs} values but 1 was given.`
- Required multi-value option with no items after splitting. This is the existing message; it exits with code 2:
  `Error: Missing option '--host'.`
- Usage errors are preceded by the usual usage lines, for example:

  ```
  Usage: cli [OPTIONS]
  Try 'cli --help' for help.

  Error: <message>
  ```

## Examples

**1. Comma-separated hosts**

```python
@click.command(context_settings={"envvar_value_separator": ","})
@click.option("--host", multiple=True, envvar="HOSTS")
def cli(host):
    click.echo(repr(host))
```

```
$ HOSTS="a,b,,c," cli
('a', 'b', 'c')
$ HOSTS="a b" cli
('a b',)
```

**2. Inheritance by a subcommand, with `nargs=2`**

```python
@click.group(context_settings={"envvar_value_separator": ";"})
def cli():
    pass

@cli.command()
@click.option("--point", nargs=2, type=int, envvar="POINT")
def draw(point):
    click.echo(point)
```

```
$ POINT="1;2" cli draw
(1, 2)
$ POINT="1;2;3" cli draw
Usage: cli draw [OPTIONS]
Try 'cli draw --help' for help.

Error: Invalid value for '--point': Takes 2 values but 3 were given.
```

The second invocation exits with code 2.

**3. Override of path splitting, and the empty separator**

```python
@click.command(context_settings={"envvar_value_separator": ","})
@click.option("--path", multiple=True, type=click.Path(), envvar="PATHS")
def cli(path):
    click.echo(repr(path))
```

```
$ PATHS="/a,/b" cli
('/a', '/b')
```

Separately, `click.Context(cli, envvar_value_separator="")` raises:

```
ValueError: 'envvar_value_separator' must be a non-empty string or None.
```

## Out of scope

- The default behaviour when the setting is unset must not change:
  - whitespace splitting;
  - `os.pathsep` splitting for `Path` and `File`;
  - `envvar_list_splitter` semantics;
  - custom `split_envvar_value` overrides.
- There is no per-parameter separator argument on `Option`, `Argument`, or `Parameter`.
- Values given on the command line are never split.
- Single-value parameters and flag options are unaffected.
- There is no whitespace stripping of split items.
- `Context.to_info_dict()`, help output, `show_envvar` text, and shell completion are unchanged.
- No changes to the public names exported from `click`.
