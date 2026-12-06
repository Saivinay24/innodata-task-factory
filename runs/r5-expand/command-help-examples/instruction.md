# Examples section in command help via `help_examples=`

## Background

Users want an "Examples:" block in their command's `--help` output. Today the only place to put examples is the epilog, but the epilog is re-wrapped as prose. Command lines get joined or broken mid-invocation, and their alignment is lost. Click should let a command declare usage examples that render as a dedicated, correctly aligned help section.

## Requirements

1. `Command` (and therefore `Group`, `CommandCollection`, and any subclass) accepts a new keyword argument, `help_examples`. It defaults to `None`.
2. `help_examples` is passed through unchanged by the `@click.command(...)`, `@click.group(...)`, `Group.command(...)`, and `Group.group(...)` decorators. It works the same way as other `Command` keyword arguments.
3. Each entry in `help_examples` is one of the following:
   - **A plain `str`.** It is an invocation with no description.
   - **A `tuple` of exactly two `str` values, `(invocation, description)`.**
4. The value is stored on the instance as the attribute `help_examples`:
   - It is always a `list` containing the entries in the order and form given. Strings stay strings and tuples stay tuples. No normalization is applied.
   - It is a new list, so later mutation of the caller's sequence does not affect the command.
   - When `help_examples` is `None` or empty, the attribute is an empty list (`[]`).
5. Validation happens when the command is constructed. Each failure raises `TypeError` with the exact message given in "Exact messages".
   - If `help_examples` is itself a `str`, `TypeError` is raised. A bare string is not treated as a sequence of characters.
   - If any entry is neither a `str` nor a `tuple`, `TypeError` is raised. This includes lists, `None`, ints, and dicts. A two-item `list` is rejected.
   - If any entry is a `tuple` whose length is not 2, `TypeError` is raised.
   - If any entry is a 2-tuple where either item is not a `str`, `TypeError` is raised. This includes a description of `None`.
   - Entries are checked in order, and the error refers to the first invalid entry by its zero-based index.
6. When `help_examples` is non-empty, the full help page contains an `Examples:` section. This is the output of `--help`, `Command.get_help(ctx)`, and `Command.format_help(ctx, formatter)`.
   - The section appears after the options section. For groups, it also appears after the `Commands:` section.
   - The section appears before the epilog.
   - The full order is: usage, help text, positional arguments, options, commands (groups only), examples, epilog.
7. When `help_examples` is empty, no `Examples:` section and no extra blank lines are emitted. Help output is byte-for-byte identical to the output before this feature.
8. The section has the same layout as the built-in `Options:` and `Commands:` sections:
   - It is preceded by one blank line.
   - It has a heading line `Examples:` at the current indentation.
   - Its body is indented by 2 additional spaces. At top level, this places the body at column 2.
9. For each entry, an invocation line is written at the section's body indentation:
   - The line is the command path followed by a single space and the invocation text, used verbatim with no stripping.
   - The command path is the same string shown after `Usage:` for this command. For example, `cli sub` for a subcommand `sub` of group `cli`.
   - If the invocation text is the empty string, the line is just the command path with no trailing space.
   - The invocation line is **never wrapped or truncated**, even if it exceeds the formatter width.
10. If an entry has a description, the description is written beneath its invocation line.
    - It is indented 2 spaces further than the invocation line. At top level, this places it at column 4.
    - The description text is dedented the same way as command help text, with common leading whitespace removed and leading and trailing blank lines stripped.
    - It is wrapped to the formatter width, using the same wrapping rules as command help text. No line exceeds the formatter width unless a single word is longer than the available space.
    - Paragraphs separated by blank lines are preserved.
    - A description that is empty after dedenting produces no description lines.
11. Consecutive entries are separated by exactly one blank line. There is no blank line between the heading and the first entry, and none after the last entry beyond what the following section or epilog normally adds.
12. The section heading text is translatable through gettext, like `Options` and `Commands`.
13. `Command.to_info_dict(ctx)` (and so `Context.to_info_dict()`) includes a new key, `"help_examples"`.
    - Its value is a list with one dict per entry, in order, each with the keys `"invocation"` and `"description"`.
    - For a plain-string entry, `"description"` is `None`.
    - For a tuple entry, `"description"` is the description string exactly as given, not dedented.
    - When there are no examples, the value is `[]`.
    - Groups include the key for themselves and, recursively, for each subcommand.
14. A command's examples appear only in that command's own help page. They are not shown in a parent group's command listing and do not affect `short_help`.

## Public API

- `click.Command.__init__(..., deprecated: bool | str = False, help_examples: collections.abc.Sequence[str | tuple[str, str]] | None = None)`
  - This is a new keyword argument, placed after all existing parameters.
- `click.Command.help_examples: list[str | tuple[str, str]]`
  - This is an instance attribute. It defaults to `[]`.
- `click.Group` and `click.CommandCollection` accept `help_examples` through `**kwargs` forwarded to `Command`.
- `click.command(..., help_examples=...)` and `click.group(..., help_examples=...)` forward the argument to the command class.
- `Command.to_info_dict(ctx)` gains the key `"help_examples"`, with the value type `list[dict[str, str | None]]`.

No new top-level names are exported. `help_examples` is reached through the classes and decorators above, all importable from `click`.

## Exact messages

The `TypeError` messages are raised at construction time. Here, `{i}` is the zero-based index of the offending entry and `{type}` is `type(entry).__name__`.

- `help_examples` is a `str`:
  `'help_examples' must be a sequence of examples, not a string.`
- An entry that is neither a `str` nor a `tuple`:
  `help_examples[{i}] must be a str or a (invocation, description) tuple, got {type}.`
  - Example: `help_examples[1] must be a str or a (invocation, description) tuple, got list.`
- A tuple entry whose length is not 2 (`{n}` is the tuple's length):
  `help_examples[{i}] must be a (invocation, description) tuple of length 2, got length {n}.`
- A 2-tuple entry where an item is not a `str` (`{type}` is the type name of the first non-`str` item):
  `help_examples[{i}] must contain only strings, got {type}.`
  - Example: `help_examples[0] must contain only strings, got NoneType.`

Help-text fragments:

- The section heading line: `Examples:`
- A top-level invocation line: `  <command path> <invocation>` (2 leading spaces)
- A top-level description line: `    <description text>` (4 leading spaces)

Exit codes are unchanged: `--help` exits with code 0. Construction errors are plain Python `TypeError` exceptions, not usage errors.

## Examples

**1. A command with tuple and string examples**

Default width, invoked as `greet --help`:

```python
@click.command(help_examples=[
    ("Alice", "Greet Alice."),
    ("--shout Bob", "Greet Bob loudly."),
    "--help",
])
@click.option("--shout", is_flag=True, help="Use uppercase.")
@click.argument("name")
def greet(name, shout):
    """Greet someone."""
```

```
Usage: greet [OPTIONS] NAME

  Greet someone.

Options:
  --shout  Use uppercase.
  --help   Show this message and exit.

Examples:
  greet Alice
    Greet Alice.

  greet --shout Bob
    Greet Bob loudly.

  greet --help
```

Exit code: 0.

**2. Examples on a subcommand, with an epilog and a long invocation**

Invoked as `cli sync --help`:

```python
@click.group()
def cli():
    pass

@cli.command(
    epilog="See the docs for more.",
    help_examples=[("--source s3://very-long-bucket-name/with/a/deep/prefix/path --dest /var/data/backups/nightly --dry-run", "")],
)
def sync():
    pass
```

```
Usage: cli sync [OPTIONS]

Options:
  --help  Show this message and exit.

Examples:
  cli sync --source s3://very-long-bucket-name/with/a/deep/prefix/path --dest /var/data/backups/nightly --dry-run

  See the docs for more.
```

The invocation line is not wrapped, even though it exceeds the formatter width. The empty description produces no line.

**3. Invalid entries**

```python
click.Command("x", help_examples=["ok", ["a", "b"]])
# TypeError: help_examples[1] must be a str or a (invocation, description) tuple, got list.

click.Command("x", help_examples="run")
# TypeError: 'help_examples' must be a sequence of examples, not a string.

click.Command("x", help_examples=[("a", "b", "c")])
# TypeError: help_examples[0] must be a (invocation, description) tuple of length 2, got length 3.
```

## Out of scope

- Help output for commands without `help_examples` (or with an empty one) must not change in any way. This covers spacing, section order, and the existing `to_info_dict` keys and values, except for the added `"help_examples"` key.
- Epilog rendering and wrapping behaviour are unchanged. Examples are not merged into the epilog.
- Usage lines, error messages, parsing, shell completion, `short_help` generation, and the group `Commands:` listing are unchanged.
- No new options are added to the help page, and no new `HelpFormatter` public methods or parameters are required.
- No styling or colouring is applied to examples.
