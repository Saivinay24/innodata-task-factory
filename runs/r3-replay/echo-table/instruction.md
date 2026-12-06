# click.echo_table for aligned tabular output

## Background

CLI tools often need to print small aligned tables, such as lists of resources with their status and size. Click already measures text internally while ignoring ANSI styling, but it gives users no public way to print aligned columns. Users currently write their own padding code, which often breaks when cells contain `click.style()` output. A new `click.echo_table` function should print aligned tables through `click.echo`.

## Requirements

1. `click.echo_table(rows, headers=None, col_align=None, file=None, err=False)` writes a table and returns `None`.

2. **Cell conversion.** Every cell value and every header value is converted with the built-in `str()` before it is measured or printed.
   - `None` becomes `"None"`.
   - `5` becomes `"5"`.
   - `b"x"` becomes `"b'x'"`.

3. **Number of columns.**
   - If `headers` is not `None`, the number of columns is `len(headers)`.
   - Otherwise, the number of columns is the length of the first row.

4. **Display width.** The display width of a cell is the number of characters in its string after all ANSI escape sequences are removed, the same way `click.unstyle` removes them. For example, `click.style("ok", fg="green")` has a display width of 2.

5. **Column width.** The width of each column is the largest display width among all cells in that column. The header cell counts when headers are given. An empty string has width 0.

6. **Padding and alignment.**
   - Each cell, including header cells, is padded with spaces to its column's width.
   - A `"left"` column adds the spaces after the text. A `"right"` column adds them before the text.
   - Every column is padded, including the last one. Trailing spaces are kept and not stripped.
   - The original text of each cell, including any ANSI codes, is kept unchanged. Only spaces are added.

7. **Line format.**
   - Each row becomes one line. Its padded cells are joined by exactly two spaces (`"  "`).
   - Each line ends with a newline.
   - No leading indentation, borders, or extra separators are added.

8. **Header and rule.** When `headers` is not `None`, the output has this order:
   1. The header line, formatted like a row.
   2. A rule line made of one group of `-` characters per column. Each group is exactly as long as the column's width. Groups are joined by two spaces.
   3. The data rows, in their original order.

   Without headers, no header line or rule line is printed.

9. **Default alignment.** When `col_align` is `None`, every column is left-aligned.

10. **Explicit alignment.** When `col_align` is given, it must be a sequence with exactly one entry per column. Entry *i* sets the alignment of column *i*. Each entry must be exactly the string `"left"` or `"right"`. The check is case-sensitive.

11. **Error: `col_align` length.** If `col_align` has a different length than the number of columns, a `ValueError` is raised.

12. **Error: invalid alignment value.** If any `col_align` entry is not `"left"` or `"right"`, a `ValueError` is raised. When both the length and a value are wrong, the length error is reported.

13. **Error: row length.**
    - If any row has a different number of cells than the number of columns, a `ValueError` is raised.
    - The message gives the row's 0-based index among the data rows. The header row is not counted.
    - The first mismatching row is the one reported.

14. **Validation happens before output.** All validation finishes before anything is written. When a `ValueError` is raised, nothing has been written to the output stream.

15. **Validation order.** Checks run in this order:
    1. `col_align` length.
    2. `col_align` values.
    3. Row lengths.

16. **Empty input.**
    - If `rows` is empty and `headers` is given, only the header line and the rule line are written.
    - If `rows` is empty and `headers` is `None`, nothing is written and no error is raised. `col_align` is not validated in this case.

17. **Accepted input types.**
    - `rows` may be any iterable of sequences, including a generator. It is consumed only once.
    - `headers` and `col_align` may be any sequence, such as a list or a tuple.

18. **Output stream.** Every line is written through `click.echo`, using the same `file` and `err` arguments.
    - `file=None` and `err=False` write to stdout.
    - `err=True` writes to stderr.
    - A given `file` receives the output.

19. **Interaction with existing features.**
    - Output is captured by `click.testing.CliRunner`.
    - ANSI styles are removed when the destination is not a terminal, exactly as `click.echo` does.
    - Column widths are always computed from the unstyled text. Columns therefore line up both with and without styling.

20. **Errors are not usage errors.** A `ValueError` from `echo_table` is a programming error.
    - It propagates as a normal Python exception and is not turned into a click usage error.
    - Under `CliRunner.invoke`, `result.exception` is the `ValueError` and `result.exit_code` is `1`.

## Public API

```python
click.echo_table(
    rows: collections.abc.Iterable[collections.abc.Sequence[typing.Any]],
    headers: collections.abc.Sequence[typing.Any] | None = None,
    col_align: collections.abc.Sequence[str] | None = None,
    file: typing.IO[typing.Any] | None = None,
    err: bool = False,
) -> None
```

- Import it from the top-level package as `click.echo_table` (`from click import echo_table`).
- All parameters may be passed by position or by keyword, using the names shown above.
- `click.echo_table` is the only new public name.

## Exact messages

In the messages below, `{...}` placeholders are replaced with plain integers, and `{value!r}` is the `repr()` of the bad entry.

| Error case | `ValueError` message |
|---|---|
| `col_align` has the wrong length | `col_align has {got} entries, expected {expected}.` |
| A `col_align` entry is invalid | `Invalid alignment {value!r}, expected 'left' or 'right'.` |
| A row has the wrong number of cells (`{index}` is 0-based) | `Row {index} has {got} columns, expected {expected}.` |

Concrete instances:

- `col_align has 1 entries, expected 2.`
- `Invalid alignment 'center', expected 'left' or 'right'.`
- `Row 1 has 3 columns, expected 2.`

Exit code under `CliRunner` when one of these errors escapes a command: `1`. These are not usage errors, so exit code 2 and an `Error:` prefix do not apply.

## Examples

**1. Headers with default left alignment.** Trailing spaces are significant.

```python
@click.command()
def cli():
    click.echo_table([["alice", 30], ["bob", 4]], headers=["name", "age"])

result = CliRunner().invoke(cli)
assert result.output == (
    "name   age\n"
    "-----  ---\n"
    "alice  30 \n"
    "bob    4  \n"
)
```

**2. Right alignment, no headers, and styled cells.** The output is not a tty, so the styles are removed.

```python
@click.command()
def cli():
    click.echo_table(
        [[click.style("ok", fg="green"), 1500], ["failed", 7]],
        col_align=["left", "right"],
    )

result = CliRunner().invoke(cli)
assert result.output == (
    "ok      1500\n"
    "failed     7\n"
)
```

**3. Error cases.**

```python
click.echo_table([["a", "b"], ["c", "d", "e"]])
# ValueError: Row 1 has 3 columns, expected 2.

click.echo_table([["a", "b"]], col_align=["center", "left"])
# ValueError: Invalid alignment 'center', expected 'left' or 'right'.

click.echo_table([["a", "b"]], col_align=["left"])
# ValueError: col_align has 1 entries, expected 2.
```

In each of these cases nothing is written to the output.

## Out of scope

- The behaviour and signature of `click.echo`, `click.secho`, `click.style`, and `click.unstyle` do not change.
- No changes to help formatting, `HelpFormatter`, or `wrap_text`.
- No `color` parameter. Use the existing `click.echo` color resolution, such as forcing color via `CliRunner(...).invoke(..., color=True)`.
- No borders, box drawing, wrapping, truncation, maximum widths, or `"center"` alignment.
- No East Asian wide-character width calculation. Width is the character count after ANSI codes are removed.
- No paging and no automatic terminal-width fitting.
