# Built-in shell completion support for Nushell

## Background

Click ships shell completion for Bash, Zsh, Fish and PowerShell. Nushell users currently have to write their own external-completer glue to use a Click program's completions. Click should support Nushell out of the box. It should work like the other shells: a `source` instruction prints a script for the user to load, and a `complete` instruction returns completion data in a format Nushell can parse. Nushell's preferred format is structured records with `value` and `description` fields.

## Requirements

1. **New class.** A new shell completion class `NushellComplete` exists. It is a subclass of `click.shell_completion.ShellComplete`.

2. **Registration name.** The class attribute `NushellComplete.name` equals `"nushell"`.

3. **Pre-registered by default.** The class is registered without any user action:
   - `click.shell_completion.get_completion_class("nushell")` returns `NushellComplete`.
   - Completion instructions of the form `nushell_source` and `nushell_complete` are recognised in the completion environment variable (for example `_FOO_COMPLETE`).

4. **Constructor.** `NushellComplete` is constructed like every other completion class: `NushellComplete(cli, ctx_args, prog_name, complete_var)`.

5. **Source instruction output.** Setting the completion variable to `nushell_source` and running the program does the following:
   - It prints a Nushell script to standard output.
   - It exits with code 0.
   - The output is the completion class's `source()` result, written without an extra trailing newline, consistent with the other shells.

6. **Source script content.** The script returned by `source()` defines a Nushell external-completer closure. The script must satisfy all of the following:
   - It contains the program name (`prog_name`) verbatim.
   - It contains the completion variable name (`complete_var`) verbatim.
   - It contains the literal text `nushell_complete`.
   - It parses each output line as JSON. The literal text `from json` must appear in the script.
   - When invoked, it runs the program with these environment variables:
     - `<complete_var>=nushell_complete`
     - `COMP_WORDS` set to the command-line words joined by spaces
     - `COMP_CWORD` set to the 0-based index of the word being completed
   - It parses each non-empty line of the program's output as a JSON record and returns the list of records to Nushell.

7. **Reading the command line.** `get_completion_args()` reads the environment variables `COMP_WORDS` and `COMP_CWORD` exactly as the Bash, Zsh and PowerShell completers do:
   - `COMP_WORDS` is split using shell-like word splitting. This is the same splitting as `click.shell_completion.split_arg_string`, so an unterminated quote or a trailing escape does not cause an error and the partial token is used.
   - `COMP_CWORD` is parsed as an integer.
   - The returned `args` are the split words from index 1 up to, but not including, index `COMP_CWORD`. Index 0, the program name, is dropped.
   - The returned `incomplete` is the word at index `COMP_CWORD`, or `""` if that index is beyond the end of the word list.
   - The method returns the tuple `(args, incomplete)`.
   - If either environment variable is missing, a `KeyError` propagates. If `COMP_CWORD` is not an integer, a `ValueError` propagates. This matches the existing shells.

8. **Formatting a completion item.** `format_completion(item)` returns a single line containing a JSON object with exactly two keys, in this order:
   - `"value"`: the item's `value`.
   - `"description"`: the item's `help`. If `help` is `None` or an empty string, the value is the empty string `""`.

9. **JSON serialization rules.** The object is serialized with Python's standard `json.dumps` using default settings. This means:
   - Separators are `", "` and `": "`.
   - Non-ASCII characters are escaped.
   - Newlines, tabs and quotes inside the value or description are JSON-escaped, so the result never contains a literal newline.
   - The item's `type` (for example `"file"` or `"dir"`) is not included in the output.

10. **Complete instruction output.** Setting the completion variable to `nushell_complete` and running the program does the following:
    - It prints one formatted line per completion item, in the order Click produced them.
    - Lines are joined by `"\n"` and followed by a single trailing newline.
    - It exits with code 0.
    - If there are no completions, the output is just a newline.

11. **Unknown instruction.** An unknown instruction suffix for the shell (for example `nushell_foo`) behaves exactly as for other shells: nothing is printed and the exit code is 1.

12. **Unknown shell.** Requesting a shell name that is not registered (for example `_FOO_COMPLETE=nosuchshell_source`) keeps the existing behaviour: nothing is printed and the exit code is 1. `get_completion_class` returns `None` for unregistered names.

13. **Override by user registration.** `add_completion_class` can still override the `"nushell"` registration with a user-supplied class.

## Public API

- `click.shell_completion.NushellComplete`: `class NushellComplete(ShellComplete)`
  - `name: ClassVar[str] = "nushell"`
  - `source_template: ClassVar[str]`: the Nushell script template. It is `%`-formatted with the standard source variables `complete_func`, `complete_var` and `prog_name`.
  - `__init__(self, cli: Command, ctx_args: MutableMapping[str, Any], prog_name: str, complete_var: str) -> None`: inherited.
  - `source(self) -> str`: inherited behaviour; returns the formatted script.
  - `get_completion_args(self) -> tuple[list[str], str]`
  - `format_completion(self, item: CompletionItem[str]) -> str`
- `click.shell_completion.get_completion_class("nushell")` returns `NushellComplete`.
- No new names are added to the top-level `click` namespace.

## Exact messages

| Situation | Output | Exit code |
|---|---|---|
| `nushell_source` | The Nushell script on stdout | 0 |
| `nushell_complete` | One JSON line per item, for example `{"value": "--help", "description": "Show this message and exit."}` | 0 |
| Item with no help | `{"value": "a", "description": ""}` | — |
| Unknown shell or unknown instruction | No output | 1 |

## Examples

Given this program, installed as `foo`:

```python
import click

@click.group()
def cli():
    pass

@cli.command(help="Say hi.")
def hello():
    pass

@cli.command()
def bye():
    pass
```

**Example 1: subcommand completion.**

```
$ env _FOO_COMPLETE=nushell_complete COMP_WORDS="foo " COMP_CWORD=1 foo
{"value": "hello", "description": "Say hi."}
{"value": "bye", "description": ""}
```

Exit code: 0.

**Example 2: option completion.**

```
$ env _FOO_COMPLETE=nushell_complete COMP_WORDS="foo --h" COMP_CWORD=1 foo
{"value": "--help", "description": "Show this message and exit."}
```

Exit code: 0.

**Example 3: unknown shell.**

```
$ env _FOO_COMPLETE=nosuchshell_source foo
```

There is no output. Exit code: 1.

## Out of scope

- The behaviour and output format of the Bash, Zsh, Fish and PowerShell completers must not change, including their source scripts.
- The `ShellComplete` base class API, `CompletionItem`, `add_completion_class`, `split_arg_string`, and the existing handling of unknown shells and instructions must not change.
- Native Nushell file or directory completion for `type="file"` / `type="dir"` items is not required; such items are emitted like any other item.
- No new public names are exported from the top-level `click` package.
