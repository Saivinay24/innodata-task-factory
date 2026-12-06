import pytest

import click
from click.testing import CliRunner


def _invoke(func, **invoke_kwargs):
    @click.command()
    def cli():
        func()

    return CliRunner().invoke(cli, [], **invoke_kwargs)


def test_headers_default_left_alignment_and_return_none():
    def body():
        rv = click.echo_table([["alice", 30], ["bob", 4]], headers=["name", "age"])
        click.echo(f"RV={rv!r}")

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert result.output == (
        "name   age\n"
        "-----  ---\n"
        "alice  30 \n"
        "bob    4  \n"
        "RV=None\n"
    )


def test_right_alignment_no_headers_styled_cells_unstyled_output():
    def body():
        click.echo_table(
            [[click.style("ok", fg="green"), 1500], ["failed", 7]],
            col_align=["left", "right"],
        )

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert result.output == "ok      1500\nfailed     7\n"


def test_headers_with_right_aligned_column_positional_args_and_tuples():
    def body():
        rows = [["a", 100], ["bcdef", 2]]
        click.echo_table(rows, ("item", "n"), ("left", "right"), None, False)

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert result.output == (
        "item     n\n"
        "-----  ---\n"
        "a      100\n"
        "bcdef    2\n"
    )


def test_cell_conversion_with_str_empty_cells_and_generator_rows():
    def body():
        def gen():
            yield [None, b"x"]
            yield [5, "abc"]

        click.echo_table(gen())
        click.echo_table(row for row in [["", "x"], ["", "y"]])

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert result.output == (
        "None  b'x'\n"
        "5     abc \n"
        "  x\n"
        "  y\n"
    )


def test_styles_kept_with_color_and_widths_from_unstyled_text():
    ok = click.style("ok", fg="green")

    def body():
        click.echo_table(
            [[ok, 1500], ["failed", 7]],
            headers=["state", "size"],
            col_align=["left", "right"],
        )

    result = _invoke(body, color=True)
    assert result.exit_code == 0, result.output
    assert "\x1b[" in result.output
    assert ok + "    " + "  " + "1500\n" in result.output
    assert click.unstyle(result.output) == (
        "state   size\n"
        "------  ----\n"
        "ok      1500\n"
        "failed     7\n"
    )


def test_empty_rows():
    def body():
        click.echo_table([], headers=("a", "bb"))
        # No headers and no rows: nothing written, col_align not validated.
        click.echo_table([], col_align=["center"])
        click.echo_table(iter([]))

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert result.output == "a  bb\n-  --\n"


def test_err_and_file_destinations():
    def body():
        click.echo_table([["x", "yy"]], err=True)

    result = _invoke(body)
    assert result.exit_code == 0, result.output
    assert "x  yy\n" in result.output
    assert "x  yy\n" in result.stderr
    assert "x  yy" not in result.stdout

    runner = CliRunner()

    @click.command()
    def cli():
        with open("out.txt", "w") as f:
            click.echo_table([["k", "v"]], headers=["key", "val"], file=f)

    with runner.isolated_filesystem():
        result = runner.invoke(cli, [])
        assert result.exit_code == 0, result.output
        assert result.output == ""
        with open("out.txt") as f:
            content = f.read()
    assert content == "key  val\n---  ---\nk    v  \n"


def test_row_length_error_reports_first_bad_row_and_writes_nothing():
    def body():
        click.echo_table(
            [["a", "b"], ["c", "d", "e"], ["f"]], headers=["h1", "h2"]
        )

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "Row 1 has 3 columns, expected 2."
    assert result.output == ""
    assert "Error:" not in result.output


def test_row_length_error_without_headers_uses_first_row():
    def body():
        click.echo_table([["a", "b"], ["c", "d", "e"]])

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "Row 1 has 3 columns, expected 2."
    assert result.output == ""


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
    assert result.output == ""

    def body_case():
        click.echo_table([["a", "b"]], col_align=("left", "Right"))

    result = _invoke(body_case)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert (
        str(result.exception)
        == "Invalid alignment 'Right', expected 'left' or 'right'."
    )
    assert result.output == ""


def test_col_align_length_error():
    def body():
        click.echo_table([["a", "b"]], col_align=["left"])

    result = _invoke(body)
    assert result.exit_code == 1
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == "col_align has 1 entries, expected 2."
    assert result.output == ""

    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a"]], headers=["x", "y", "z"], col_align=["left"])
    assert str(excinfo.value) == "col_align has 1 entries, expected 3."


def test_validation_order():
    # Length error wins over invalid value.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"]], col_align=["center"])
    assert str(excinfo.value) == "col_align has 1 entries, expected 2."

    # Invalid value wins over bad row length.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table([["a", "b"], ["c"]], col_align=["left", "middle"])
    assert (
        str(excinfo.value)
        == "Invalid alignment 'middle', expected 'left' or 'right'."
    )

    # Length error wins over bad row length.
    with pytest.raises(ValueError) as excinfo:
        click.echo_table(
            [["a", "b"], ["c"]], headers=["h1", "h2"], col_align=["left"] * 3
        )
    assert str(excinfo.value) == "col_align has 3 entries, expected 2."
