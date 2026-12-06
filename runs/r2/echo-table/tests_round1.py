import io

import pytest

import click
from click.testing import CliRunner


EXAMPLE1_ROWS = [["alice", 30], ["bob", 4]]
EXAMPLE1_HEADERS = ["name", "age"]
EXAMPLE1_LINES = [
    "name   age\n",
    "-----  ---\n",
    "alice  30 \n",
    "bob    4  \n",
]
EXAMPLE2_LINES = [
    "ok      1500\n",
    "failed     7\n",
]


def _example2_rows():
    return [[click.style("ok", fg="green"), 1500], ["failed", 7]]


def _invoke(func, **invoke_kwargs):
    @click.command()
    def cli():
        func()

    return CliRunner().invoke(cli, [], **invoke_kwargs)


def _lines(text):
    return text.splitlines(keepends=True)


def test_headers_default_left_alignment_and_return_none():
    returned = []

    def body():
        returned.append(click.echo_table(EXAMPLE1_ROWS, headers=EXAMPLE1_HEADERS))

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert _lines(result.output) == EXAMPLE1_LINES
    assert returned == [None]


def test_right_alignment_no_headers_styled_cells_unstyled_output():
    def body():
        click.echo_table(_example2_rows(), col_align=["left", "right"])

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert _lines(result.output) == EXAMPLE2_LINES


def test_positional_args_tuples_and_generator_rows():
    def body():
        click.echo_table(
            (row for row in EXAMPLE1_ROWS),
            tuple(EXAMPLE1_HEADERS),
            ("left", "left"),
            None,
            False,
        )
        click.echo_table(
            rows=iter(_example2_rows()),
            headers=None,
            col_align=("left", "right"),
            file=None,
            err=False,
        )

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert _lines(result.output) == EXAMPLE1_LINES + EXAMPLE2_LINES


def test_cell_conversion_with_str():
    buf = io.StringIO()
    click.echo_table([[None], [5], [b"x"]], file=buf)
    lines = buf.getvalue().splitlines()
    assert [line.rstrip(" ") for line in lines] == ["None", "5", "b'x'"]
    # Every cell is padded to the column width (the last column too).
    width = max(len(str(v)) for v in (None, 5, b"x"))
    assert all(len(line) == width for line in lines)
    assert buf.getvalue().count("\n") == 3


def test_styles_kept_with_color_and_widths_from_unstyled_text():
    ok = click.style("ok", fg="green")

    def body():
        click.echo_table(_example2_rows(), col_align=["left", "right"])

    result = _invoke(body, color=True)
    assert result.exit_code == 0, result.output
    assert ok in result.output
    assert result.output != click.unstyle(result.output)
    assert _lines(click.unstyle(result.output)) == EXAMPLE2_LINES


def test_empty_rows():
    headers = ("name", "age")

    def body():
        click.echo_table([], headers=headers)

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    expected_header = "  ".join(headers)
    expected_rule = "  ".join("-" * len(h) for h in headers)
    assert result.output.splitlines() == [expected_header, expected_rule]
    assert result.output.endswith("\n")

    def body_nothing():
        # No headers and no rows: nothing written, col_align not validated.
        click.echo_table([], col_align=["center"])
        click.echo_table(iter([]))

    result = _invoke(body_nothing)
    assert result.exit_code == 0, result.output
    assert not result.output


def test_err_and_file_destinations():
    def body():
        click.echo_table(EXAMPLE1_ROWS, headers=EXAMPLE1_HEADERS, err=True)

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert _lines(result.stderr) == EXAMPLE1_LINES
    assert not result.stdout

    buf = io.StringIO()

    def body_file():
        click.echo_table(EXAMPLE1_ROWS, headers=EXAMPLE1_HEADERS, file=buf)

    result = _invoke(body_file)
    assert result.exit_code == 0, result.output
    assert not result.output
    assert _lines(buf.getvalue()) == EXAMPLE1_LINES


def test_row_length_error_reports_first_bad_row_and_writes_nothing():
    def body():
        click.echo_table([["a", "b"], ["c", "d", "e"], ["f"]], headers=["h1", "h2"])

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "Row 1 has 3 columns, expected 2."
    assert not result.output
    assert "Error:" not in result.output


def test_row_length_error_without_headers_uses_first_row():
    def body():
        click.echo_table([["a", "b"], ["c", "d", "e"]])

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "Row 1 has 3 columns, expected 2."
    assert not result.output


def test_invalid_alignment_value_is_case_sensitive():
    def body_center():
        click.echo_table([["a", "b"]], col_align=["center", "left"])

    result = _invoke(body_center)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert (
        str(result.exception)
        == "Invalid alignment 'center', expected 'left' or 'right'."
    )
    assert not result.output

    bad = "right".capitalize()

    def body_case():
        click.echo_table([["a", "b"]], col_align=("left", bad))

    result = _invoke(body_case)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert (
        str(result.exception).replace(repr(bad), repr("center"))
        == "Invalid alignment 'center', expected 'left' or 'right'."
    )
    assert not result.output


def test_col_align_length_error():
    def body():
        click.echo_table([["a", "b"]], col_align=["left"])

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "col_align has 1 entries, expected 2."
    assert not result.output

    # Number of columns comes from headers when given.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"]], headers=["x", "y"], col_align=("left",))
    assert str(excinfo.value) == "col_align has 1 entries, expected 2."


def test_validation_order():
    # Length error wins over invalid value.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"]], col_align=["center"])
    assert str(excinfo.value) == "col_align has 1 entries, expected 2."

    # Invalid value wins over bad row length.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"], ["c"]], col_align=["center", "left"])
    assert (
        str(excinfo.value)
        == "Invalid alignment 'center', expected 'left' or 'right'."
    )

    # Length error wins over bad row length.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"], ["c"]], headers=["h1", "h2"], col_align=["left"])
    assert str(excinfo.value) == "col_align has 1 entries, expected 2."
