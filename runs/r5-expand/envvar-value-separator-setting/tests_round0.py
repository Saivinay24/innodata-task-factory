import re

import click
import pytest
from click.testing import CliRunner


EMPTY_SEP_MSG = "'envvar_value_separator' must be a non-empty string or None."


def _hosts_cli(**opt_kwargs):
    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--host", multiple=True, envvar="HOSTS", **opt_kwargs)
    def cli(host):
        click.echo(repr(host))

    return cli


def test_comma_separated_multiple_option_drops_empty_items():
    runner = CliRunner()
    cli = _hosts_cli()

    result = runner.invoke(cli, [], env={"HOSTS": "a,b,,c,"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", "b", "c"))

    result = runner.invoke(cli, [], env={"HOSTS": "a b"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a b",))

    result = runner.invoke(cli, [], env={"HOSTS": ",a,,b,"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", "b"))


def test_items_not_stripped_and_separator_is_literal():
    runner = CliRunner()
    cli = _hosts_cli()

    result = runner.invoke(cli, [], env={"HOSTS": "a, b,  ,c"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", " b", "  ", "c"))

    @click.command(context_settings={"envvar_value_separator": "::"})
    @click.argument("items", nargs=-1, envvar="ITEMS")
    def multi(items):
        click.echo(repr(items))

    result = runner.invoke(multi, [], env={"ITEMS": "a::b:c::::d"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", "b:c", "d"))

    @click.command(context_settings={"envvar_value_separator": "|"})
    @click.option("--x", multiple=True, envvar="XS")
    def regexy(x):
        click.echo(repr(x))

    result = runner.invoke(regexy, [], env={"XS": "a|b c|d"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", "b c", "d"))


def test_group_inheritance_with_nargs_two():
    @click.group(context_settings={"envvar_value_separator": ";"})
    def cli():
        pass

    @cli.command()
    @click.option("--point", nargs=2, type=int, envvar="POINT")
    def draw(point):
        click.echo(point)

    runner = CliRunner()
    result = runner.invoke(cli, ["draw"], env={"POINT": "1;2"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "(1, 2)"

    result = runner.invoke(cli, ["draw"], env={"POINT": "1;2;3"})
    assert result.exit_code == 2
    assert "Usage: cli draw [OPTIONS]" in result.output
    assert "Try 'cli draw --help' for help." in result.output
    assert (
        "Error: Invalid value for '--point': Takes 2 values but 3 were given."
        in result.output
    )

    result = runner.invoke(cli, ["draw"], env={"POINT": "1"})
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--point': Takes 2 values but 1 was given."
        in result.output
    )


def test_chained_group_auto_envvar_and_child_override():
    @click.group(chain=True, context_settings={"envvar_value_separator": ","})
    def cli():
        pass

    @cli.command()
    @click.option("--item", multiple=True)
    def sub1(item):
        click.echo("sub1=" + repr(item))

    @cli.command(context_settings={"envvar_value_separator": ";"})
    @click.option("--item", multiple=True)
    def sub2(item):
        click.echo("sub2=" + repr(item))

    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["sub1", "sub2"],
        auto_envvar_prefix="APP",
        env={"APP_SUB1_ITEM": "a,b", "APP_SUB2_ITEM": "c;d,e"},
    )
    assert result.exit_code == 0, result.output
    assert "sub1=" + repr(("a", "b")) in result.output
    assert "sub2=" + repr(("c", "d,e")) in result.output


def test_context_attribute_default_inheritance_and_invoke():
    @click.command()
    def cmd():
        pass

    ctx = click.Context(cmd)
    assert ctx.envvar_value_separator is None

    parent = click.Context(cmd, envvar_value_separator=",")
    assert parent.envvar_value_separator == ","
    child = click.Context(cmd, parent=parent)
    assert child.envvar_value_separator == ","
    override = click.Context(cmd, parent=parent, envvar_value_separator=";")
    assert override.envvar_value_separator == ";"
    grandchild = click.Context(cmd, parent=override)
    assert grandchild.envvar_value_separator == ";"

    seen = []

    @click.command()
    def other():
        seen.append(click.get_current_context().envvar_value_separator)

    @click.command(context_settings={"envvar_value_separator": "::"})
    @click.pass_context
    def outer(ctx):
        ctx.invoke(other)
        ctx.forward(other)

    result = CliRunner().invoke(outer, [])
    assert result.exit_code == 0, result.output
    assert seen == ["::", "::"]

    # Also accepted as an extra keyword to main()/make_context().
    made = outer.make_context("outer", [], envvar_value_separator="#")
    assert made.envvar_value_separator == "#"


def test_empty_separator_raises_value_error():
    @click.command()
    def cmd():
        click.echo("ran")

    with pytest.raises(ValueError, match=re.escape(EMPTY_SEP_MSG)):
        click.Context(cmd, envvar_value_separator="")

    @click.command(context_settings={"envvar_value_separator": ""})
    def bad():
        click.echo("ran")

    result = CliRunner().invoke(bad, [])
    assert result.exit_code != 0
    assert isinstance(result.exception, ValueError)
    assert EMPTY_SEP_MSG in str(result.exception)
    assert "ran" not in result.output


def test_separator_overrides_path_and_custom_type_splitting():
    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--path", multiple=True, type=click.Path(), envvar="PATHS")
    def cli(path):
        click.echo(repr(path))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PATHS": "/a,/b"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("/a", "/b"))

    class DashType(click.ParamType):
        name = "dash"

        def split_envvar_value(self, rv):
            return rv.split("-")

    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--v", multiple=True, type=DashType(), envvar="VS")
    def with_sep(v):
        click.echo(repr(v))

    @click.command()
    @click.option("--v", multiple=True, type=DashType(), envvar="VS")
    def without_sep(v):
        click.echo(repr(v))

    result = runner.invoke(with_sep, [], env={"VS": "a-b,c"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a-b", "c"))

    result = runner.invoke(without_sep, [], env={"VS": "a-b,c"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(("a", "b,c"))


def test_multiple_with_nargs_groups_and_discards_incomplete():
    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--pair", multiple=True, nargs=2, type=int, envvar="PAIRS")
    def cli(pair):
        click.echo(repr(pair))

    result = CliRunner().invoke(cli, [], env={"PAIRS": "1,2,,3,4,5"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == repr(((1, 2), (3, 4)))


def test_split_envvar_value_uses_active_context():
    @click.command()
    def cmd():
        pass

    with click.Context(cmd, envvar_value_separator=","):
        assert list(click.STRING.split_envvar_value(",a,,b,")) == ["a", "b"]
        assert list(click.STRING.split_envvar_value("a, b")) == ["a", " b"]
        assert list(click.Path().split_envvar_value("/x,/y")) == ["/x", "/y"]

    with click.Context(cmd):
        assert list(click.STRING.split_envvar_value("a b,c")) == ["a", "b,c"]


def test_unaffected_behaviours_and_parameter_source():
    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--name", envvar="NAME")
    @click.option("--host", multiple=True, envvar="HOSTS")
    @click.option("--verbose", is_flag=True, envvar="VERBOSE")
    @click.pass_context
    def cli(ctx, name, host, verbose):
        click.echo("name=" + repr(name))
        click.echo("host=" + repr(host))
        click.echo("verbose=" + repr(verbose))
        click.echo(
            "src="
            + repr(
                ctx.get_parameter_source("host")
                == click.core.ParameterSource.ENVIRONMENT
            )
        )

    runner = CliRunner()
    result = runner.invoke(
        cli, [], env={"NAME": "x,y", "HOSTS": "a,b", "VERBOSE": "1"}
    )
    assert result.exit_code == 0, result.output
    assert "name=" + repr("x,y") in result.output
    assert "host=" + repr(("a", "b")) in result.output
    assert "verbose=True" in result.output
    assert "src=True" in result.output

    result = runner.invoke(cli, ["--host", "a,b"], env={"HOSTS": ""})
    assert result.exit_code == 0, result.output
    assert "host=" + repr(("a,b",)) in result.output

    result = runner.invoke(cli, [], env={"HOSTS": ""})
    assert result.exit_code == 0, result.output
    assert "host=()" in result.output
    assert "src=False" in result.output


def test_no_items_after_splitting():
    runner = CliRunner()

    cli = _hosts_cli()
    result = runner.invoke(cli, [], env={"HOSTS": ",,,"})
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "()"

    required = _hosts_cli(required=True)
    result = runner.invoke(required, [], env={"HOSTS": ",,,"})
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert "Error: Missing option '--host'." in result.output

    @click.command(context_settings={"envvar_value_separator": ","})
    @click.option("--point", nargs=2, type=int, envvar="POINT")
    def point_cli(point):
        click.echo(repr(point))

    result = runner.invoke(point_cli, [], env={"POINT": ",,,"})
    assert result.exit_code == 2
    assert "Error: Invalid value for '--point': Takes 2 values" in result.output
