# Alternate names for subcommands via `command_aliases=`

## Background

Users want two names to run the same subcommand, for example `cli rm` and `cli remove`. Today the only way to do this is to register the command twice. That lists it twice in `--help` and doubles it in shell completion. This feature adds a `command_aliases` parameter to `Command`, a sequence of extra names. A `Group` resolves these names to the command but does not list them as separate commands. Help shows them next to the command's name.

## Requirements

### Declaring aliases

1. `Command` accepts a new keyword parameter `command_aliases`, a sequence of strings.
   - It defaults to `None`, which means "no aliases".
   - The value is stored on the instance as the public attribute `command_aliases`.
   - The attribute is always a `tuple` of strings in the order given. It is `()` when no aliases were given.
2. `Group`, and any `Command` or `Group` subclass, accepts `command_aliases` through the keyword arguments it forwards to `Command`.
3. All of these decorators forward `command_aliases` to the created command, because they forward keyword arguments unchanged:
   - `@click.command(...)`
   - `@click.group(...)`
   - `@<group>.command(...)`
   - `@<group>.group(...)`
4. Passing a single `str` as `command_aliases` raises `TypeError` with the message given in "Exact messages". Passing a list or tuple of strings is accepted.

### Registering commands with aliases

5. `Group.add_command(cmd, name=None)` registers the command under `name`. If `name` is not given, it uses `cmd.name`, as before. It also registers every entry of `cmd.command_aliases` as an alias in that group.
6. Commands passed to the `Group(commands=...)` constructor have their aliases registered too. This applies to both the list form and the mapping form. Each entry is handled as if `add_command(cmd, name)` were called in iteration order, with the same conflict checks.
7. Re-registering a command under a primary name that is already registered still replaces the previous command, as before.
   - The aliases belonging to the replaced command are removed from the group.
   - The new command's aliases are then registered.
   - Re-adding the same command object under the same name therefore succeeds.

### Conflict errors

8. `add_command` raises `ValueError` in each of these cases:
   - **(a)** An alias equals the primary name of a different command already registered in the group.
   - **(b)** An alias equals an alias already registered in the group for a different registration.
   - **(c)** An alias equals the name under which this command is being registered.
   - **(d)** The same alias appears more than once in the command's own `command_aliases`.
   - **(e)** The name being registered equals an alias already registered in the group for a different command.

   Entries belonging to the registration being replaced (requirement 7) are not counted as conflicts.
9. When `add_command` raises `ValueError`, the group is left completely unchanged. Neither the command nor any of its aliases are registered, and nothing is removed.

### Lookup and listing

10. `Group.get_command(ctx, name)` returns the command when `name` is either its registered primary name or one of its registered aliases. Primary names take precedence.
11. `Group.list_commands(ctx)` returns only primary names, sorted as before. Aliases never appear in it.
12. `Group.commands` contains only primary names as keys.
13. Shell completion of subcommand names offers only primary names, not aliases.
14. `CommandCollection` resolves aliases registered in any of its source groups, because it delegates lookup to those sources. Its `list_commands` still contains only primary names.

### Invocation

15. When a subcommand is invoked through an alias:
    - It runs exactly as if invoked by its primary name, with the same callback, parameters and result-callback behaviour.
    - This works for both normal and chained groups.
    - It works for nested groups that have aliases.
16. The name the user actually typed is preserved:
    - The sub-context's `ctx.info_name` is the typed name. For `cli rm x` it is `"rm"`, not `"remove"`.
    - The parent's `ctx.invoked_subcommand` is also the typed name, for non-chained groups.
    - Values derived from `info_name` follow the typed name. These include `ctx.command_path` (and therefore the usage line, for example `Usage: cli rm [OPTIONS] PATH`), the auto env-var prefix, and the `default_map` sub-key lookup.
17. The existing `token_normalize_func` fallback also applies to aliases. If the raw token does not match, the normalized token is looked up among both names and aliases.
18. An unknown command name produces the existing usage error. It exits with code 2 and prints `Error: No such command '<name>'.`. "Did you mean" suggestions continue to be drawn from primary names only.

### Help output

19. In the "Commands" section of a group's `--help`, a command with aliases is labelled as follows:
    - The registered name is followed by a space, `(`, the aliases joined with `", "` in declaration order, and `)`.
    - Examples: `remove (rm)` and `remove (rm, del)`.
    - A command without aliases is labelled with its name only, as before.
    - The left column width and the short-help truncation limit are computed from these full labels.
    - Hidden commands remain omitted, aliases included.
20. A command's own help page is unchanged apart from the usage line reflecting the typed name (requirement 16).

## Public API

- `click.Command(name, ..., command_aliases: collections.abc.Sequence[str] | None = None)`
  - New keyword parameter, added after the existing parameters.
- `click.Command.command_aliases: tuple[str, ...]`
  - Public instance attribute. Defaults to `()`.
- `click.Group(...)` and `click.CommandCollection(...)`
  - Accept `command_aliases` through their `**kwargs`, which are forwarded to `Command`.
- `click.Group.add_command(cmd: Command, name: str | None = None) -> None`
  - Signature unchanged. It now registers aliases and may raise `ValueError`.
- `click.Group.get_command(ctx, cmd_name) -> Command | None`
  - Signature unchanged. It now also resolves aliases.
- `click.Group.list_commands(ctx) -> list[str]`
  - Unchanged. It excludes aliases.
- Decorators accept the parameter as a keyword: `click.command(command_aliases=...)`, `click.group(command_aliases=...)`, `Group.command(command_aliases=...)` and `Group.group(command_aliases=...)`.
- No new importable names. `command_aliases` is a parameter and attribute name only.

## Exact messages

- `TypeError` when `command_aliases` is a single string:
  `'command_aliases' must be a sequence of strings, not a single string.`
- `ValueError` for requirement 8 (a)–(d), an alias conflict. `<alias>` is the offending alias, `<name>` is the name under which the command is being registered, and `<other>` is the primary name of the command that already uses it (equal to `<name>` in cases (c) and (d)):
  `The alias '<alias>' of command '<name>' is already used by the command '<other>' in this group.`
- `ValueError` for requirement 8 (e), a new name that equals an existing alias. `<other>` is the primary name of the command owning that alias:
  `The command name '<name>' is already used as an alias of the command '<other>' in this group.`
- In these messages, names are rendered with Python `repr` quoting, for example `'rm'`.
- Help label format: `<name> (<alias1>, <alias2>, ...)`, for example `remove (rm, del)`.
- Unknown subcommand (unchanged): prints `Error: No such command '<name>'.` and exits with code 2.

## Examples

Setup:

```python
import click

@click.group()
def cli():
    pass

@cli.command(command_aliases=["rm", "del"])
@click.argument("path")
@click.pass_context
def remove(ctx, path):
    """Remove a file."""
    click.echo(f"{ctx.info_name}: {path}")

@cli.command()
def show():
    """Show files."""
```

1. `cli --help` (exit code 0):

```
Usage: cli [OPTIONS] COMMAND [ARGS]...

Options:
  --help  Show this message and exit.

Commands:
  remove (rm, del)  Remove a file.
  show              Show files.
```

2. `cli rm a.txt` prints `rm: a.txt` and exits with code 0. `cli remove a.txt` prints `remove: a.txt`. `cli rm --help` starts with `Usage: cli rm [OPTIONS] PATH`. In Python, `cli.list_commands(ctx)` returns `["remove", "show"]` and `cli.get_command(ctx, "del") is remove`.

3. A conflicting registration raises an error:

```python
@click.command(command_aliases=["show"])
def other():
    pass

cli.add_command(other)
# ValueError: The alias 'show' of command 'other' is already used by the command 'show' in this group.
```

`cli` is unchanged afterwards. `cli nope` prints `Error: No such command 'nope'.` and exits with code 2.

## Out of scope

- `Command.to_info_dict` and `Context.to_info_dict` output are unchanged. No aliases key is added.
- `Command.name` is never changed by aliasing.
- The deprecation warning for a deprecated command still uses `Command.name`.
- No prefix matching or fuzzy resolution of command names is added.
- Error suggestions and shell completion are not extended to aliases.
- Behaviour of groups and commands that declare no aliases is identical to before. This covers help output, listing, lookup and replacement on re-registration.
- Parameter (option or argument) aliasing is not part of this feature.
