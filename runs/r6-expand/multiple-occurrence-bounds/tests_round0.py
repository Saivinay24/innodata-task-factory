import re

import pytest

import click
from click.testing import CliRunner


def _tag_cli(**opt_kwargs):
    opt_kwargs.setdefault("multiple", True)

    @click.command()
    @click.option("--tag", **opt_kwargs)
    def cli(tag):
        click.echo(repr(tag))

    return cli


def test_attributes_stored_and_default_to_none():
    opt = click.Option(["--tag"], multiple=True, min_occurrences=2, max_occurrences=3)
    assert opt.min_occurrences == 2
    assert opt.max_occurrences == 3

    plain = click.Option(["--tag"], multiple=True)
    assert plain.min_occurrences is None
    assert plain.max_occurrences is None

    via_core = click.core.Option(["--x"], multiple=True, min_occurrences=1)
    assert via_core.min_occurrences == 1
    assert via_core.max_occurrences is None

    # Explicit None is allowed with or without multiple.
    none_opt = click.Option(["--tag"], min_occurrences=None, max_occurrences=None)
    assert none_opt.min_occurrences is None
    assert none_opt.max_occurrences is None

    # Equal bounds are allowed; zero is not validated.
    eq = click.Option(["--tag"], multiple=True, min_occurrences=2, max_occurrences=2)
    assert (eq.min_occurrences, eq.max_occurrences) == (2, 2)
    zero = click.Option(["--tag"], multiple=True, min_occurrences=0, max_occurrences=0)
    assert (zero.min_occurrences, zero.max_occurrences) == (0, 0)


def test_declaration_errors_without_multiple():
    with pytest.raises(
        TypeError, match=re.escape("'min_occurrences' is only valid with 'multiple'.")
    ):
        click.Option(["--tag"], min_occurrences=1)

    with pytest.raises(
        TypeError, match=re.escape("'max_occurrences' is only valid with 'multiple'.")
    ):
        click.Option(["--tag"], max_occurrences=1)

    # Both invalid: min error first.
    with pytest.raises(
        TypeError, match=re.escape("'min_occurrences' is only valid with 'multiple'.")
    ):
        click.Option(["--tag"], min_occurrences=1, max_occurrences=2)

    # Raised when the decorator is applied.
    with pytest.raises(
        TypeError, match=re.escape("'max_occurrences' is only valid with 'multiple'.")
    ):

        @click.command()
        @click.option("--tag", max_occurrences=3)
        def cli(tag):
            pass


def test_declaration_error_min_greater_than_max():
    with pytest.raises(
        ValueError,
        match=re.escape("'min_occurrences' cannot be greater than 'max_occurrences'."),
    ):
        click.Option(["--tag"], multiple=True, min_occurrences=3, max_occurrences=2)


def test_within_range_succeeds():
    cli = _tag_cli(min_occurrences=2, max_occurrences=3)
    runner = CliRunner()

    result = runner.invoke(cli, ["--tag", "a", "--tag", "b"])
    assert result.exit_code == 0, result.output
    assert repr(("a", "b")) in result.output

    result = runner.invoke(cli, ["--tag", "a", "--tag", "b", "--tag", "c"])
    assert result.exit_code == 0, result.output
    assert repr(("a", "b", "c")) in result.output


def test_too_few_and_zero_occurrences():
    @click.command()
    @click.option("--tag", multiple=True, min_occurrences=2, max_occurrences=3)
    def cli(tag):
        click.echo(",".join(tag))

    runner = CliRunner()
    result = runner.invoke(cli, ["--tag", "a"])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert (
        "Error: Invalid value for '--tag': requires at least 2 values, got 1"
        in result.output
    )

    result = runner.invoke(cli, [])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--tag': requires at least 2 values, got 0"
        in result.output
    )


def test_too_many_with_multiple_names_and_singular():
    @click.command()
    @click.option("-t", "--tag", multiple=True, max_occurrences=3)
    def cli(tag):
        click.echo(",".join(tag))

    runner = CliRunner()
    result = runner.invoke(cli, ["-t", "a", "-t", "b", "-t", "c", "--tag", "d"])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert (
        "Error: Invalid value for '-t' / '--tag': requires at most 3 values, got 4"
        in result.output
    )

    one = _tag_cli(max_occurrences=1)
    result = runner.invoke(one, ["--tag", "a", "--tag", "b"])
    assert result.exit_code == 2
    assert "requires at most 1 value, got 2" in result.output

    least_one = _tag_cli(min_occurrences=1)
    result = runner.invoke(least_one, [])
    assert result.exit_code == 2
    assert "requires at least 1 value, got 0" in result.output


def test_envvar_and_auto_envvar_sources_are_validated():
    runner = CliRunner()

    cli = _tag_cli(min_occurrences=2, max_occurrences=3, envvar="TAGS")
    result = runner.invoke(cli, [], env={"TAGS": "a b c d"})
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--tag': requires at most 3 values, got 4"
        in result.output
    )

    result = runner.invoke(cli, [], env={"TAGS": "a b"})
    assert result.exit_code == 0, result.output
    assert repr(("a", "b")) in result.output

    auto = _tag_cli(min_occurrences=2)
    result = runner.invoke(auto, [], auto_envvar_prefix="APP", env={"APP_TAG": "x"})
    assert result.exit_code == 2
    assert "requires at least 2 values, got 1" in result.output


def test_default_and_default_map_sources_are_validated():
    runner = CliRunner()

    cli = _tag_cli(min_occurrences=2, default=("x",))
    result = runner.invoke(cli, [])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--tag': requires at least 2 values, got 1"
        in result.output
    )

    cli2 = _tag_cli(max_occurrences=2)
    result = runner.invoke(cli2, [], default_map={"tag": ["a", "b", "c"]})
    assert result.exit_code == 2
    assert "requires at most 2 values, got 3" in result.output

    result = runner.invoke(cli2, [], default_map={"tag": ["a", "b"]})
    assert result.exit_code == 0, result.output
    assert repr(("a", "b")) in result.output


def test_required_check_takes_precedence():
    cli = _tag_cli(min_occurrences=2, required=True)
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 2
    assert "Missing option" in result.output
    assert "requires at least" not in result.output


def test_callback_not_called_on_failure_and_receives_converted_tuple():
    calls = []

    def cb(ctx, param, value):
        calls.append(value)
        return value

    @click.command()
    @click.option(
        "--num",
        type=int,
        multiple=True,
        min_occurrences=2,
        max_occurrences=2,
        callback=cb,
    )
    def cli(num):
        click.echo(repr(num))

    runner = CliRunner()
    result = runner.invoke(cli, ["--num", "1"])
    assert result.exit_code == 2
    assert "requires at least 2 values, got 1" in result.output
    assert calls == []

    result = runner.invoke(cli, ["--num", "1", "--num", "2"])
    assert result.exit_code == 0, result.output
    assert calls == [(1, 2)]
    assert repr((1, 2)) in result.output


def test_nargs_occurrences_counted_as_one_each():
    @click.command()
    @click.option("--pt", nargs=2, type=int, multiple=True, max_occurrences=2)
    def cli(pt):
        click.echo(repr(pt))

    runner = CliRunner()
    result = runner.invoke(cli, ["--pt", "1", "2", "--pt", "3", "4"])
    assert result.exit_code == 0, result.output
    assert repr(((1, 2), (3, 4))) in result.output

    result = runner.invoke(cli, ["--pt", "1", "2", "--pt", "3", "4", "--pt", "5", "6"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--pt': requires at most 2 values, got 3"
        in result.output
    )


def test_resilient_parsing_does_not_fail():
    cli = _tag_cli(min_occurrences=2, max_occurrences=3)
    ctx = cli.make_context("cli", ["--tag", "a"], resilient_parsing=True)
    assert ctx.resilient_parsing is True

    ctx2 = cli.make_context(
        "cli",
        ["--tag", "a", "--tag", "b", "--tag", "c", "--tag", "d"],
        resilient_parsing=True,
    )
    assert ctx2.resilient_parsing is True

    # Without resilient parsing the same input is rejected.
    with pytest.raises(click.BadParameter):
        cli.make_context("cli", ["--tag", "a"])
