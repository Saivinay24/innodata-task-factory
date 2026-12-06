# Per-choice descriptions for `Choice` in `--help` and shell completion

## Background

A `click.Choice` parameter lists only bare values such as `[fast|safe]`. Users cannot see what each value means, either in `--help` or in shell completion menus. Zsh and fish can already show a description next to each completion candidate, but `Choice` never supplies one. This feature lets authors attach a short description to individual choices. Those descriptions then appear in option help text and in completion menus.

## Requirements

1. `click.Choice` accepts a new optional parameter `choice_descriptions`, a mapping from choice to description string. It defaults to `None`, which means "no descriptions".

2. After construction, the instance exposes a public attribute `choice_descriptions`, which is always a plain `dict`:
   * If `None` or an empty mapping was passed, it is `{}`.
   * Otherwise it is a new `dict` with the same keys and values as the mapping passed in, in the same order. It is a copy, so later changes to the caller's mapping do not affect the type.

3. **Key validation at construction.** Each key must identify one of the declared `choices`. A key identifies a choice when either of these holds:
   * the key is equal (`==`) to the choice, or
   * the key and the choice normalize to the same string. Normalization uses the type's own choice normalization without a context:
     * an `enum.Enum` member normalizes to its `.name`;
     * any other value normalizes to `str(value)`;
     * when `case_sensitive=False`, the result is then casefolded.

   Consequences of this rule:
   * With `case_sensitive=False`, `Choice(["Fast"], case_sensitive=False, choice_descriptions={"fast": "..."})` is valid.
   * With the default `case_sensitive=True`, the same call raises an error.
   * For enum choices, a key may be either the enum member or its name string.

4. **Invalid keys.** If any key does not identify a declared choice, construction raises `ValueError` and the message names the offending key (see Exact messages). When several keys are invalid, the error reports the first invalid key in the mapping's iteration order. This check runs regardless of Python's `-O` flag.

5. **Description lookup for a choice.**
   * A choice's description is the value of the key that identifies it, using the matching rule in requirement 3.
   * If more than one key identifies the same choice (possible with `case_sensitive=False`), the key that comes later in the mapping wins.
   * A choice has no description if no key identifies it, or if its description is the empty string `""`.

6. **Shell completion.** `Choice.shell_complete(ctx, param, incomplete)` behaves as before in three respects:
   * which values match;
   * the order of the values;
   * the completion value strings, which are the normalized choice strings, casefolded when `case_sensitive=False`.

   The one change: every returned `CompletionItem` now has its `help` attribute set to that choice's description, or `None` if the choice has no description. The item `type` stays `"plain"`.

7. Because of requirement 6, completion output changes as follows:
   * **Zsh** emits `plain`, the value, and the description on three lines. A choice without a description still uses the existing `_` placeholder.
   * **Fish** emits `plain,<value>` followed by a tab and the description.
   * **PowerShell** uses the description as the tooltip line.
   * **Bash** output is unchanged.

   As already happens for items with help text, zsh escapes colons in values that have a description.

8. A parameter with a custom `shell_complete` callback still uses that callback instead of the type's completion. Its behaviour is unchanged.

9. **Option help text.**
   * Applies when an `Option`:
     * has a `Choice` type,
     * has `show_choices=True` (the default), and
     * has at least one choice with a description.
   * Effect on help extras: `Option.get_help_extra(ctx)` returns an additional key `"choice_descriptions"`. Its value is a tuple of strings of the form `"<value>: <description>"`.
   * Which entries are included: there is one entry per choice that has a description, in the declared order of `choices`. The order of the mapping does not matter. Choices without a description are omitted.
   * What `<value>` is: the same normalized string shown in the option's metavar. That means the `str()` form or the enum name, after the context's `token_normalize_func`, and casefolded when `case_sensitive=False`.
   * When the key is absent: if `show_choices=False`, or if no choice has a description, the `"choice_descriptions"` key is not present.

10. In the option's help record (the right-hand column of `--help`):
    * The entries from requirement 9 are joined with `", "` and form one item in the existing bracketed extras section.
    * Items in that section are still separated by `"; "`.
    * The item order is: env var, default, range, choice descriptions, required.
    * If the option has no other help text, the bracketed section stands alone, as it does today for other extras.

11. The metavar is unchanged. For example, it is still `[fast|safe]` with `show_choices=True`, and the type-name form such as `[TEXT]` with `show_choices=False`.

12. Arguments with a `Choice` type do not show descriptions in their help row. Their help output is unchanged. Hidden options still produce no help record.

13. `Choice.to_info_dict()` always includes the key `"choice_descriptions"`, whose value is the `choice_descriptions` dict. That dict is `{}` when no descriptions were given. All existing keys (`param_type`, `name`, `choices`, `case_sensitive`) are unchanged. This key therefore also appears in `Context.to_info_dict()` output wherever a `Choice` type appears.

14. `OptionHelpExtra` (the typed dict returned by `get_help_extra`) gains an optional key `choice_descriptions` of type `tuple[str, ...]`.

## Public API

* `click.Choice` (also `click.types.Choice`):

  ```python
  Choice(
      choices: Iterable[T],
      case_sensitive: bool = True,
      choice_descriptions: Mapping[Any, str] | None = None,
  )
  ```

  * The new attribute is `Choice.choice_descriptions: dict[Any, str]`.
  * `choice_descriptions` may be passed positionally as the third argument or by keyword.

* `Choice.shell_complete(ctx, param, incomplete) -> list[CompletionItem]`. The signature is unchanged; items now carry `help`.

* `Choice.to_info_dict()` now returns the additional key `"choice_descriptions"`.

* `Option.get_help_extra(ctx)` may now return the additional key `"choice_descriptions": tuple[str, ...]`.

* `click.types.OptionHelpExtra` gains the optional key `choice_descriptions: tuple[str, ...]`.

## Exact messages

* `ValueError` raised by `Choice(...)` for a key that does not identify a declared choice. `<key>` is the `repr()` of the offending key:

  ```
  Description key <key> is not one of the declared choices.
  ```

  Example: `Description key 'bogus' is not one of the declared choices.`

* Help-text entry for each described choice: `<value>: <description>`.
* Entries are joined with `, ` (comma and space).
* Within the bracketed extras, items are separated by `; ` as before. Example: `[default: fast; fast: Skip checks, safe: Run all checks; required]`.
* Invalid choice values on the command line are still a usage error. The process exits with code 2 and prints the existing message, for example:

  ```
  Error: Invalid value for '--mode': 'x' is not one of 'fast', 'safe'.
  ```

* Shell completion requests exit with code 0.

## Examples

All examples use this program:

```python
import click

@click.command()
@click.option(
    "--mode",
    type=click.Choice(
        ["fast", "safe"],
        choice_descriptions={"fast": "Skip checks", "safe": "Run all checks"},
    ),
    help="Run mode.",
)
def cli(mode):
    click.echo(mode)
```

**1. Help output** (`cli --help`, exit code 0):

```
Usage: cli [OPTIONS]

Options:
  --mode [fast|safe]  Run mode.  [fast: Skip checks, safe: Run all checks]
  --help              Show this message and exit.
```

**2. Zsh and fish completion** (exit code 0):

```
$ env _CLI_COMPLETE=zsh_complete COMP_WORDS="cli --mode " COMP_CWORD=2 cli
plain
fast
Skip checks
plain
safe
Run all checks
```

```
$ env _CLI_COMPLETE=fish_complete COMP_WORDS="cli --mode " COMP_CWORD="" cli
plain,fast	Skip checks
plain,safe	Run all checks
```

The gap in each fish line is a single tab character.

**3. Invalid key and info dict**:

```python
>>> click.Choice(["fast", "safe"], choice_descriptions={"bogus": "x"})
Traceback (most recent call last):
  ...
ValueError: Description key 'bogus' is not one of the declared choices.

>>> click.Choice(["A"], case_sensitive=False, choice_descriptions={"a": "Alpha"}).to_info_dict()
{'choices': ('A',), 'case_sensitive': False, 'choice_descriptions': {'a': 'Alpha'}, 'param_type': 'Choice', 'name': 'choice'}
```

## Out of scope

* Conversion, normalization and matching of command-line values by `Choice`, and its invalid-choice and missing-value messages, are unchanged.
* Metavars, usage lines, and `repr(Choice(...))` are unchanged.
* Help rows for `Argument`, and prompt text (including the `show_choices` list shown in prompts), are unchanged.
* Bash completion output format and the shell completion scripts themselves are unchanged.
* `CompletionItem` and all other parameter types are unchanged.
* `Choice` instances created without `choice_descriptions` behave exactly as before, with two exceptions: `to_info_dict()` now includes `"choice_descriptions": {}`, and the new attribute exists.
