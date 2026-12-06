import pytest

import click
from click.testing import CliRunner


def _long_option_cli(**context_settings):
    settings = {"terminal_width": 80}
    settings.update(context_settings)

    @click.command(context_settings=settings)
    @click.option("--a-really-very-long-option-name", help="Some help.")
    def cli(a_really_very_long_option_name):
        pass

    return cli


def test_default_help_output_unchanged():
    cli = _long_option_cli()
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    expected = (
        "Options:\n"
        "  --a-really-very-long-option-name TEXT\n"
        + " " * 34
        + "Some help.\n"
        "  --help" + " " * (34 - 8) + "Show this message and exit.\n"
    )
    assert expected in result.output

    ctx = click.Context(cli)
    assert ctx.help_first_column_max == 30
    assert isinstance(ctx.help_first_column_max, int)


def test_widened_column_via_context_settings():
    cli = _long_option_cli(help_first_column_max=40)
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    expected = (
        "Options:\n"
        "  --a-really-very-long-option-name TEXT  Some help.\n"
        "  --help" + " " * (41 - 8) + "Show this message and exit.\n"
    )
    assert expected in result.output


def test_constructor_and_make_formatter_and_min_value_one():
    @click.command()
    def cli():
        pass

    ctx = click.Context(cli, help_first_column_max=40)
    assert ctx.help_first_column_max == 40
    formatter = ctx.make_formatter()
    assert isinstance(formatter, click.HelpFormatter)
    assert formatter.col_max == 40

    ctx_default = click.Context(cli)
    assert ctx_default.make_formatter().col_max == 30

    ctx_one = click.Context(cli, help_first_column_max=1)
    assert ctx_one.help_first_column_max == 1


def test_inherited_by_subcommand_and_child_contexts():
    @click.group(context_settings={"help_first_column_max": 40})
    def grp():
        pass

    @grp.command()
    @click.pass_context
    def sub(ctx):
        click.echo(repr(ctx.help_first_column_max))

    result = CliRunner().invoke(grp, ["sub"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "40"

    parent = click.Context(grp, help_first_column_max=17)
    child = click.Context(sub, parent=parent)
    assert child.help_first_column_max == 17
    child_explicit = click.Context(sub, parent=parent, help_first_column_max=5)
    assert child_explicit.help_first_column_max == 5


def test_inherited_through_context_invoke():
    @click.command()
    @click.pass_context
    def inner(ctx):
        click.echo(repr(ctx.help_first_column_max))

    @click.command(context_settings={"help_first_column_max": 40})
    @click.pass_context
    def outer(ctx):
        ctx.invoke(inner)

    result = CliRunner().invoke(outer, [])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "40"


def test_subcommand_own_setting_overrides_parent():
    @click.group(
        context_settings={"help_first_column_max": 40, "terminal_width": 80}
    )
    def grp():
        pass

    @grp.command(context_settings={"help_first_column_max": 10})
    @click.option("--a-really-very-long-option-name", help="Some help.")
    @click.pass_context
    def sub(ctx, a_really_very_long_option_name):
        click.echo(repr(ctx.help_first_column_max))

    runner = CliRunner()
    result = runner.invoke(grp, ["sub"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "10"

    result = runner.invoke(grp, ["sub", "--help"])
    assert result.exit_code == 0
    # first column = min(37, 10) + 2 = 12, plus indent 2 -> description at 14
    assert (
        "  --a-really-very-long-option-name TEXT\n" + " " * 14 + "Some help.\n"
    ) in result.output


@pytest.mark.parametrize("value", [0, -5])
def test_invalid_value_in_constructor_raises_value_error(value):
    @click.command()
    def cli():
        pass

    with pytest.raises(ValueError) as excinfo:
        click.Context(cli, help_first_column_max=value)
    assert str(excinfo.value) == (
        f"help_first_column_max must be at least 1, got {value}."
    )
    assert not isinstance(excinfo.value, click.ClickException)


def test_invalid_value_via_main_and_context_settings_propagates():
    @click.command()
    def cli():
        pass

    with pytest.raises(ValueError) as excinfo:
        cli.main([], help_first_column_max=0, standalone_mode=True)
    assert str(excinfo.value) == "help_first_column_max must be at least 1, got 0."

    @click.command(context_settings={"help_first_column_max": -5})
    def bad():
        click.echo("ran")

    result = CliRunner().invoke(bad, [])
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == (
        "help_first_column_max must be at least 1, got -5."
    )
    assert result.exit_code != 2
    assert "Error:" not in result.output
    assert "ran" not in result.output

    with pytest.raises(ValueError):
        bad.make_context("bad", [])


def test_help_formatter_col_max_attribute_and_write_dl():
    long_term = "--a-really-very-long-option-name TEXT"
    rows = [(long_term, "Some help."), ("--help", "Show this message and exit.")]

    formatter = click.HelpFormatter(width=78, col_max=10)
    assert formatter.col_max == 10
    formatter.write_dl(rows)
    # first column = min(37, 10) + 2 = 12
    assert formatter.getvalue() == (
        "--a-really-very-long-option-name TEXT\n"
        + " " * 12
        + "Some help.\n"
        + "--help"
        + " " * (12 - 6)
        + "Show this message and exit.\n"
    )

    formatter = click.formatting.HelpFormatter(width=78, col_max=10)
    formatter.write_dl(rows, col_max=40)
    # explicit col_max wins: first column = min(37, 40) + 2 = 39
    assert formatter.getvalue() == (
        "--a-really-very-long-option-name TEXT  Some help.\n"
        + "--help"
        + " " * (39 - 6)
        + "Show this message and exit.\n"
    )

    default = click.HelpFormatter(width=78)
    assert default.col_max == 30


def test_group_commands_section_uses_setting():
    name = "a-really-long-subcommand-name-here"

    def make_group(**settings):
        settings["terminal_width"] = 80

        @click.group(context_settings=settings)
        def grp():
            pass

        @grp.command(name=name, short_help="Some help.")
        def sub():
            pass

        return grp

    runner = CliRunner()
    result = runner.invoke(make_group(help_first_column_max=40), ["--help"])
    assert result.exit_code == 0
    assert "Commands:" in result.output
    assert "  " + name + "  Some help.\n" in result.output

    result = runner.invoke(make_group(), ["--help"])
    assert result.exit_code == 0
    assert "  " + name + "\n" + " " * 34 + "Some help.\n" in result.output
