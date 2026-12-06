# Limit retry count for invalid prompt input

## Background

`click.prompt` re-prompts forever while the user keeps entering values that fail conversion or validation. It also re-prompts forever when the two entries of a confirmation prompt do not match. Scripts that feed answers through stdin can hang, or fail with an end-of-input abort only after all input is used up. Users need a way to cap the number of failed attempts and fail fast with a clear message.

## Requirements

1. `click.prompt` accepts a new keyword parameter `max_prompt_attempts`, defaulting to `None`.
   - `None` means unlimited attempts, which is the existing behaviour.
   - With the default, behaviour and output are unchanged from before.

2. `click.Option` accepts a new keyword parameter `max_prompt_attempts`, defaulting to `None`.
   - The `@click.option` decorator accepts it too, because it forwards keyword arguments to `Option`.
   - The value is stored on the option as the attribute `max_prompt_attempts`.

3. A failed attempt is any one of the following:
   - (a) The entered value (or the default substituted for empty input) is rejected during conversion or validation. This means a `click.UsageError`, including `click.BadParameter`, is raised by the type conversion, by `value_proc`, or by an option's type or callback.
   - (b) The confirmation entry does not match the first entry when `confirmation_prompt` is enabled.

4. Each failed attempt prints exactly the same error line as today, to the same stream (`err` is respected). This includes the final failed attempt that reaches the limit, which prints its normal error line before the limit error is raised.
   - A conversion failure prints `Error: <message>`. Hidden input is masked as it is today.
   - A confirmation mismatch prints `Error: The two entered values do not match.`

5. Empty input that is re-prompted because there is no default is not a failed attempt and does not count toward the limit. Likewise, empty input on the confirmation prompt that is re-asked is not counted.

6. Conversion failures and confirmation mismatches share a single counter. After a confirmation mismatch, prompting restarts from the first prompt, as it does today, and the counter is not reset.

7. When `max_prompt_attempts` is `N` (a positive integer), the user gets at most `N` failed attempts.
   - Immediately after the `N`th failed attempt, prompting stops and an exception is raised; no further prompt is shown.
   - If a valid value (and a matching confirmation, if enabled) is given on or before the `N`th attempt, it is returned normally.

8. For a plain `click.prompt` call, reaching the limit raises `click.Abort`.
   - `str(exception)` is `Too many invalid attempts (N).`, with `N` replaced by the configured limit.
   - Inside a command run in standalone mode, this follows the normal `Abort` handling: `Aborted!` is printed to stderr and the exit code is 1.

9. For an `Option` that prompts, reaching the limit raises `click.BadParameter`.
   - Its message is `Too many invalid attempts (N).`
   - It is associated with that option, so its parameter hint is the option's error hint, for example `'--count'`.
   - In standalone mode this is a usage error: the usage line and help hint are printed to stderr, followed by `Error: Invalid value for '<opt>': Too many invalid attempts (N).`, and the exit code is 2.
   - With `standalone_mode=False`, the `BadParameter` propagates to the caller.

10. Validation of the value:
    - `max_prompt_attempts` of `0` or any negative integer raises `ValueError`.
    - For `click.prompt`, the error is raised when the function is called, before any prompt is shown or input is read.
    - For `click.Option` (and `@click.option`), the error is raised when the option is constructed.
    - `None` and positive integers are accepted.

11. `max_prompt_attempts` on an option that does not prompt is accepted and has no effect.

12. Boolean flag options that prompt use the yes/no confirmation prompt (`click.confirm`). `max_prompt_attempts` does not affect them.

13. Aborting input (Ctrl+C or end of input) before the limit is reached still raises a plain `click.Abort`, exactly as today.

## Public API

```python
click.prompt(
    text: str,
    default=None,
    hide_input: bool = False,
    confirmation_prompt: bool | str = False,
    type=None,
    value_proc=None,
    prompt_suffix: str = ": ",
    show_default: bool | str = True,
    err: bool = False,
    show_choices: bool = True,
    max_prompt_attempts: int | None = None,
)
```

```python
click.Option(
    param_decls=None,
    ...,                      # all existing parameters unchanged
    max_prompt_attempts: int | None = None,
    **attrs,
)
```

- `max_prompt_attempts` is a keyword parameter on both `click.prompt` and `click.Option`.
- `click.option(..., max_prompt_attempts=N)` forwards the value to `Option`.
- `Option.max_prompt_attempts` is a public attribute holding the configured value, which is `None` by default.
- `click.prompt`, `click.Option`, `click.option`, `click.Abort` and `click.BadParameter` remain importable from `click` as today.

## Exact messages

- Limit reached (message of `Abort` for plain prompts, and of `BadParameter` for options), where `N` is the configured limit:
  `Too many invalid attempts (N).`
  For example: `Too many invalid attempts (3).` The same form is used for `N = 1`: `Too many invalid attempts (1).`
- Option limit reached in standalone mode (stderr, exit code 2):
  ```
  Usage: <prog> [OPTIONS]
  Try '<prog> --help' for help.

  Error: Invalid value for '<opt>': Too many invalid attempts (N).
  ```
- Plain prompt limit reached inside a command in standalone mode (stderr, exit code 1):
  `Aborted!`
- Per-attempt error lines are unchanged:
  - `Error: <conversion error message>`, for example `Error: 'abc' is not a valid integer.`
  - `Error: The two entered values do not match.`
- The `ValueError` for a limit of `0` or lower is raised at call or construction time; its message text is not specified.

## Examples

**Option with a limit** (stdin is `a`, then `b`):

```python
@click.command()
@click.option("--count", type=int, prompt=True, max_prompt_attempts=2)
def cli(count):
    click.echo(count)
```

```
$ printf 'a\nb\n' | cli
Count: a
Error: 'a' is not a valid integer.
Count: b
Error: 'b' is not a valid integer.
Usage: cli [OPTIONS]
Try 'cli --help' for help.

Error: Invalid value for '--count': Too many invalid attempts (2).
```

The exit code is 2.

**Plain prompt with a limit** (stdin is `x`, `y`, `z`):

```python
@click.command()
def cli():
    age = click.prompt("Age", type=int, max_prompt_attempts=3)
    click.echo(age)
```

```
$ printf 'x\ny\nz\n' | cli
Age: x
Error: 'x' is not a valid integer.
Age: y
Error: 'y' is not a valid integer.
Age: z
Error: 'z' is not a valid integer.
Aborted!
```

The exit code is 1. Called directly, `click.prompt(...)` raises `click.Abort`, and `str(exc) == "Too many invalid attempts (3)."`.

**Confirmation mismatches count, and success within the limit** (stdin is `a`, `b`, `c`, `c`):

```python
click.prompt("Password", confirmation_prompt=True, max_prompt_attempts=2)
```

1. `a` is confirmed with `b`, which prints `Error: The two entered values do not match.` and counts as 1 failed attempt.
2. `c` is confirmed with `c`, so `"c"` is returned.

Calling `click.prompt("x", max_prompt_attempts=0)` raises `ValueError` without prompting.

## Out of scope

- The default behaviour (`max_prompt_attempts=None`) and all existing prompt output, error lines, masking of hidden input, default handling, and abort handling must not change.
- `click.confirm` gets no new parameter, and its retry behaviour is unchanged.
- `Argument` gets no new parameter.
- No new exception classes are added.
- `Option.to_info_dict()` output is unchanged.
- Help text output is unchanged; the limit is not shown in `--help`.
- Empty-input re-prompting does not count toward the limit.
