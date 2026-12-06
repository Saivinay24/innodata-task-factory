# Deprecate Path(resolve_path=) in favour of path_resolve_mode

## Background

`click.Path(resolve_path=True)` always resolves symlinks, as `os.path.realpath` does. Some users only want the value made absolute and need symlinks left in place, and they currently have no option for that. This feature adds a `path_resolve_mode` parameter to `click.Path` with three modes: no resolution, absolute-only, or full real-path resolution. It also deprecates `resolve_path` while keeping existing callers working.

## Requirements

1. `click.Path` accepts a new keyword parameter `path_resolve_mode`. Its allowed values are exactly `None`, `"absolute"` and `"real"`. The default is `None`.

2. **No resolution.** With `path_resolve_mode=None` and `resolve_path` not passed, behaviour is identical to today's default. The value is not made absolute and symlinks are not resolved.

3. **Absolute mode.** With `path_resolve_mode="absolute"`, each non-dash value is converted the way `os.path.abspath` converts it:
   - The value is made absolute relative to the current working directory and normalised.
   - Symlinks are **not** resolved. A path through a symlink keeps the symlink component in the result.

4. **Real mode.** With `path_resolve_mode="real"`, each non-dash value is converted the way `os.path.realpath` converts it. This is exactly today's `resolve_path=True` behaviour: the value is made absolute and symlinks are resolved.

5. **Shared rules for both resolving modes.** These apply to `"absolute"` and `"real"` alike:
   - A leading `~` is not expanded.
   - Resolution happens before any of the existing checks run. Those checks are existence, file/dir, readable, writable and executable.
   - The resolved value is the one returned, after the existing `path_type` coercion.
   - Existing error messages keep showing the original, unresolved value as given by the user.
   - Both modes work for `str`, `bytes` and `os.PathLike` inputs.

6. **Dash values.** When `allow_dash=True`, `file_okay=True` and the value is a single dash (`"-"` or `b"-"`), the value is never resolved in any mode. It is returned as-is.

7. **Unknown mode.** If `path_resolve_mode` is anything other than `None`, `"absolute"` or `"real"`, constructing `click.Path` raises `ValueError` with the message in "Exact messages".
   - This includes values of other types, such as `True`.
   - It also includes other spellings or cases, such as `"Real"` or `"abs"`.
   - The error is raised at construction time, not at conversion time.

8. **Deprecated `resolve_path`.** `resolve_path` remains an accepted keyword parameter. Explicitly passing it with any value (`True` or `False`) emits a `DeprecationWarning` at construction time, with the message in "Exact messages".
   - `resolve_path=True` behaves exactly like `path_resolve_mode="real"`.
   - `resolve_path=False` behaves exactly like `path_resolve_mode=None`.
   - Not passing `resolve_path` at all emits no warning.

9. **Conflicting parameters.** Passing `resolve_path` (any value) together with a non-`None` `path_resolve_mode` raises `TypeError` at construction time, with the message in "Exact messages".
   - The `TypeError` is raised before any `DeprecationWarning` would be emitted. No warning is emitted in this case.
   - Passing `resolve_path` with `path_resolve_mode=None` (explicitly or by default) is not a conflict. It follows requirement 8.

10. **Order of construction-time checks.** Checks happen in this order:
    1. The conflict check (requirement 9).
    2. Mode validation (requirement 7).
    3. The deprecation warning (requirement 8).

11. **Instance attributes.** After construction, a `click.Path` instance exposes two attributes:
    - `path_resolve_mode`: the effective mode (`None`, `"absolute"` or `"real"`), including after mapping from `resolve_path`.
    - `resolve_path`: a `bool` that is `True` if and only if the effective mode is `"real"`. Reading this attribute does not emit a warning.

12. **`to_info_dict()`.** `click.Path.to_info_dict()` returns all existing keys unchanged. These are `param_type`, `name`, `exists`, `file_okay`, `dir_okay`, `writable`, `readable` and `allow_dash`. It also returns two additional keys:
    - `"path_resolve_mode"`: the effective mode (`None`, `"absolute"` or `"real"`).
    - `"resolve_path"`: `True` if and only if the effective mode is `"real"`, otherwise `False`.

    For example, `click.Path().to_info_dict()` returns:

    ```python
    {"param_type": "Path", "name": "path", "exists": False, "file_okay": True, "dir_okay": True, "writable": False, "readable": True, "allow_dash": False, "path_resolve_mode": None, "resolve_path": False}
    ```

13. **Validation failures on the command line.** All existing behaviour of validation failures is unchanged when resolution is enabled. A failure is reported as a usage error, which prints `Error: <message>` and exits with code 2.

## Public API

```python
click.Path(
    exists: bool = False,
    file_okay: bool = True,
    dir_okay: bool = True,
    writable: bool = False,
    readable: bool = True,
    resolve_path: bool = <not passed>,   # deprecated
    allow_dash: bool = False,
    path_type: type | None = None,
    executable: bool = False,
    path_resolve_mode: Literal["absolute", "real"] | None = None,
)
```

- `click.Path` (also `click.types.Path`) gains the parameter `path_resolve_mode`. It is appended after all existing parameters and is intended to be passed by keyword.
- The positional order of the existing parameters is unchanged.
- `resolve_path` keeps its position. Its default must allow detecting whether it was explicitly passed, so that omitting it emits no warning.
- Instance attributes are `Path.path_resolve_mode` (`str | None`) and `Path.resolve_path` (`bool`).
- `Path.to_info_dict()` gains the keys `"path_resolve_mode"` and `"resolve_path"`.

## Exact messages

`DeprecationWarning`, emitted when `resolve_path` is passed:

```
The 'resolve_path' parameter is deprecated and will be removed in Click 9.0. Use 'path_resolve_mode' instead.
```

`TypeError`, raised when both parameters are passed:

```
'resolve_path' and 'path_resolve_mode' cannot be used together.
```

`ValueError`, raised for an unknown mode. Here `{mode!r}` is the `repr()` of the passed value, for example `'abs'` or `True`:

```
Invalid path_resolve_mode {mode!r}; expected None, 'absolute', or 'real'.
```

So `click.Path(path_resolve_mode="abs")` produces:

```
Invalid path_resolve_mode 'abs'; expected None, 'absolute', or 'real'.
```

Existing validation errors are unchanged and still exit with code 2. One example:

```
Error: Invalid value for 'P': Path 'missing.txt' does not exist.
```

## Examples

Given `/work/real/` containing `data.txt`, a symlink `/work/link -> /work/real`, and a current working directory of `/work`:

```python
@click.command()
@click.argument("p", type=click.Path(path_resolve_mode="absolute"))
def cli(p):
    click.echo(p)
```

```
$ cli link/data.txt
/work/link/data.txt
```

The same command with `click.Path(path_resolve_mode="real")`:

```
$ cli link/data.txt
/work/real/data.txt
```

Absolute mode with `exists=True` and a missing file:

```python
@click.command()
@click.argument("p", type=click.Path(exists=True, path_resolve_mode="absolute"))
def cli(p):
    click.echo(p)
```

```
$ cli missing.txt
Usage: cli [OPTIONS] P
Try 'cli --help' for help.

Error: Invalid value for 'P': Path 'missing.txt' does not exist.
```

The exit code is 2.

Construction-time behaviour:

```python
>>> click.Path(resolve_path=True).path_resolve_mode   # emits DeprecationWarning
'real'
>>> click.Path(resolve_path=True, path_resolve_mode="absolute")
TypeError: 'resolve_path' and 'path_resolve_mode' cannot be used together.
>>> click.Path(path_resolve_mode="abs")
ValueError: Invalid path_resolve_mode 'abs'; expected None, 'absolute', or 'real'.
```

## Out of scope

- The default behaviour of `click.Path()` with neither parameter passed must not change.
- No `~` or environment-variable expansion is added in any mode.
- The behaviour of all other parameters must not change. This covers existence, file/dir, readable, writable and executable checks, `allow_dash`, `path_type` coercion, error message wording, shell completion and metavar/name.
- `resolve_path` is not removed, and `resolve_path=True` must keep producing realpath results.
- No other parameter types, including `click.File`, are changed.
- No new top-level names are added to the `click` namespace beyond the new parameter and attribute.
