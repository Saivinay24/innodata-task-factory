# Hide or mark deprecated commands and options in shell completion

## Background

Commands and options declared with `deprecated=...` still appear in shell completion results. Nothing in those results shows that they are deprecated, so users keep discovering and using them. CLI authors need a way to either hide deprecated items from completion or label them as deprecated. Today's behaviour must stay the default.

## Requirements

1. `click.Context` accepts a new keyword argument `complete_deprecated_items`. Its default is `None`.
   - If the value is `None` and there is a parent context, the parent's resolved value is inherited.
   - If the value is `None` and there is no parent context, the value is `"show"`.
   - The resolved value is stored on the context as the attribute `complete_deprecated_items`.
   - The setting can also be supplied through a command's `context_settings`, for example `@click.group(context_settings={"complete_deprecated_items": "hide"})`. It then applies to that command's context and to every descendant context that does not override it.

2. The valid values are exactly the strings `"show"`, `"mark"` and `"hide"`.
   - Constructing a `Context` with any other value must **not** raise. The value is stored as given.
   - Whenever `Command.shell_complete(ctx, incomplete)` or `Group.shell_complete(ctx, incomplete)` is called and `ctx.complete_deprecated_items` holds any other value, a `ValueError` is raised. This applies on every call, whether or not deprecated items exist. The message is given under "Exact messages".

3. A command counts as deprecated when its `deprecated` attribute is truthy, meaning `True` or a non-empty string. An option counts as deprecated under the same rule.

4. **`"show"` (default).** Completion results are identical to current behaviour:
   - the same items;
   - in the same order;
   - with the same `value`, `type` and `help`.

5. **`"hide"`.** Deprecated items are left out of completion results.
   - **Subcommands.** When a group completes subcommand names, a deprecated subcommand is left out. The exception is when the incomplete value is exactly equal to that subcommand's name.
   - **Chained sibling commands.** When a command inside a chained group completes sibling command names, the same rule applies.
   - **Options.** When a command completes option names (the incomplete value starts with a non-alphanumeric character), each name of a deprecated option is left out. This covers both its primary and secondary option strings. A name is kept only if it is exactly equal to the incomplete value. The rule is applied per name: other names of the same option that merely start with the incomplete value are still left out.
   - Non-deprecated items are unaffected, including the automatic help option. Their order is unchanged.

6. **`"mark"`.** All items appear exactly as with `"show"`, in the same order. The only difference is the `help` of each `CompletionItem` for a deprecated command or option:
   - If the existing help text is a non-empty string `H`, the new help is `"(Deprecated) " + H`.
   - If the existing help is `None` or empty, the new help is exactly `"(Deprecated)"`.
   - The existing help text is whatever completion produces today:
     - for a subcommand, its short help string, which already ends with the `(DEPRECATED)` / `(DEPRECATED: reason)` label;
     - for an option, its `help`, which already carries that label.
   - Those existing labels are kept. The prefix is added in front of them.
   - Non-deprecated items keep their help unchanged.

7. Items that are hidden (`hidden=True`) are never offered, regardless of this setting.

8. The setting affects only the completion results of `Command.shell_complete` and `Group.shell_complete`. It does not affect:
   - completion of option values or argument values (parameter or type `shell_complete`);
   - help output;
   - deprecation warnings at invocation;
   - parsing.

9. The setting is read from the context passed to the `shell_complete` call. For chained sibling commands, the same context is used, not the parent group's context. Because the value is inherited, a value set on the root group applies everywhere unless a subcommand's `context_settings` overrides it.

## Public API

- `click.Context(command, parent=None, ..., show_default=None, complete_deprecated_items=None)`
  - New keyword parameter `complete_deprecated_items: str | None = None`.
  - New instance attribute `Context.complete_deprecated_items: str`. It holds the resolved value: `"show"`, `"mark"`, `"hide"`, or whatever invalid value was given.
- No change to the signatures of these methods, which now honour the setting:
  - `click.Command.shell_complete(ctx: Context, incomplete: str) -> list[CompletionItem]`
  - `click.Group.shell_complete(ctx: Context, incomplete: str) -> list[CompletionItem]`
- `CompletionItem` is still `click.shell_completion.CompletionItem`, unchanged.

## Exact messages

- Marked help prefix: `(Deprecated)`.
  - With existing help `H`, the help is `(Deprecated) H`, with a single space.
  - Without existing help, the help is exactly `(Deprecated)`.
- Invalid setting: raises `ValueError` with the message
  `complete_deprecated_items must be 'show', 'mark' or 'hide', got 'bogus'.`
  - In this example the invalid value was `"bogus"`. The value is rendered with `repr()`.
- No usage error, exit code, or new help-page text is introduced.

## Examples

All three examples use this CLI:

```python
import click

@click.group(context_settings={"complete_deprecated_items": "hide"})
def cli():
    pass

@cli.command(help="New thing.")
def new():
    pass

@cli.command(deprecated=True)
@click.option("--old", deprecated=True, help="Old.")
@click.option("--name")
def old(old, name):
    pass
```

**Example 1: `"hide"` with an empty incomplete value.**

```
$ COMP_WORDS="cli " COMP_CWORD=1 _CLI_COMPLETE=bash_complete cli
plain,new
```

**Example 2: `"hide"` when the incomplete value exactly matches.**

The incomplete value `old` exactly matches the deprecated subcommand, so it is offered:

```
$ COMP_WORDS="cli old" COMP_CWORD=1 _CLI_COMPLETE=bash_complete cli
plain,old
```

Completing options of `old` with `--` leaves out `--old` but keeps the others:

```
$ COMP_WORDS="cli old --" COMP_CWORD=2 _CLI_COMPLETE=bash_complete cli
plain,--name
plain,--help
```

**Example 3: `"mark"`.**

The same CLI with `context_settings={"complete_deprecated_items": "mark"}`, using zsh output (type, value, help):

```
$ COMP_WORDS="cli " COMP_CWORD=1 _CLI_COMPLETE=zsh_complete cli
plain
new
New thing.
plain
old
(Deprecated) (DEPRECATED)
```

Completing `--o` within `old` gives an option item with help `(Deprecated) Old. (DEPRECATED)`.

## Out of scope

- The default behaviour (`"show"`) must not change in any way.
- Help pages are unchanged:
  - the `(DEPRECATED)` labels;
  - deprecation warning text;
  - `get_short_help_str`.
- No changes to the shell scripts, `format_completion` output formats, or `CompletionItem`.
- Deprecated arguments, and completion of option or argument values, are not affected.
- Parsing and invocation of deprecated commands and options are unchanged. They remain usable when typed.
