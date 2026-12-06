import pytest

import click
from click.testing import CliRunner


def _json_csv_cli(csv_kwargs=None, json_kwargs=None):
    csv_kwargs = csv_kwargs or {}
    json_kwargs = json_kwargs or {}

    @click.command()
    @click.option(
        "--json",
        "as_json",
        is_flag=True,
        mutually_exclusive_with=["as_csv"],
        **json_kwargs,
    )
    @click.option("--csv", "as_csv", is_flag=True, **csv_kwargs)
    def cli(as_json, as_csv):
        click.echo(f"json={as_json} csv={as_csv}")

    return cli


def test_conflict_reports_usage_error_in_standalone_mode():
    cli = _json_csv_cli()
    runner = CliRunner()
    for args in (["--csv", "--json"], ["--json", "--csv"]):
        result = runner.invoke(cli, args)
        assert result.exit_code == 2
        assert "Usage: cli [OPTIONS]" in result.output
        assert "Try 'cli --help' for help." in result.output
        assert (
            "Error: Option '--json' cannot be used together with '--csv'."
            in result.output
        )
        assert "json=" not in result.output


def test_each_option_alone_or_none_is_allowed():
    cli = _json_csv_cli()
    runner = CliRunner()

    result = runner.invoke(cli, ["--json"])
    assert result.exit_code == 0, result.output
    assert "json=True csv=False" in result.output

    result = runner.invoke(cli, ["--csv"])
    assert result.exit_code == 0, result.output
    assert "json=False csv=True" in result.output

    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert "json=False csv=False" in result.output


def test_attribute_is_always_a_list():
    opt = click.Option(["--a"])
    assert opt.mutually_exclusive_with == []

    opt = click.Option(["--a"], mutually_exclusive_with=None)
    assert opt.mutually_exclusive_with == []

    opt = click.Option(["--a"], mutually_exclusive_with="b")
    assert opt.mutually_exclusive_with == ["b"]

    opt = click.Option(["--a"], mutually_exclusive_with=("c", "b"))
    assert opt.mutually_exclusive_with == ["c", "b"]
    assert isinstance(opt.mutually_exclusive_with, list)

    @click.command()
    @click.option("--x", is_flag=True, mutually_exclusive_with=["y", "z"])
    @click.option("--y", is_flag=True)
    @click.option("--z", is_flag=True)
    def cli(x, y, z):
        pass

    x_opt = [p for p in cli.params if p.name == "x"][0]
    assert x_opt.mutually_exclusive_with == ["y", "z"]


def test_environment_is_explicit_but_default_map_and_defaults_are_not():
    cli = _json_csv_cli(csv_kwargs={"envvar": "OUT_CSV"})
    runner = CliRunner()

    result = runner.invoke(cli, ["--json"], env={"OUT_CSV": "1"})
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--csv'."
        in result.output
    )

    cli = _json_csv_cli()
    result = runner.invoke(cli, ["--json"], default_map={"as_csv": True})
    assert result.exit_code == 0, result.output
    assert "json=True csv=True" in result.output

    # A non-flag default and a multiple option given zero times are not explicit.
    @click.command()
    @click.option("--mode", default="x", mutually_exclusive_with=["tag", "level"])
    @click.option("--tag", multiple=True)
    @click.option("--level", default=3, type=int)
    def cli2(mode, tag, level):
        click.echo(f"mode={mode} tag={tag!r} level={level}")

    result = runner.invoke(cli2, ["--mode", "y"])
    assert result.exit_code == 0, result.output
    assert "mode=y tag=() level=3" in result.output

    result = runner.invoke(cli2, ["--mode", "y", "--tag", "a"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--mode' cannot be used together with '--tag'."
        in result.output
    )


def test_prompt_counts_as_explicit():
    @click.command()
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["name"])
    @click.option("--name", prompt=True)
    def cli(as_json, name):
        click.echo(f"name={name}")

    runner = CliRunner()
    result = runner.invoke(cli, ["--json"], input="bob\n")
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--name'."
        in result.output
    )


def test_unknown_name_raises_type_error_on_context_creation():
    @click.command()
    @click.option("--json", is_flag=True, mutually_exclusive_with=["cvs"])
    @click.option("--csv", is_flag=True)
    def cli(json, csv):
        click.echo("ran")

    expected = (
        "Option '--json' lists unknown parameter 'cvs' in 'mutually_exclusive_with'."
    )

    with pytest.raises(TypeError) as exc_info:
        cli.make_context("cli", [])
    assert str(exc_info.value) == expected

    with pytest.raises(TypeError) as exc_info:
        click.Context(cli)
    assert str(exc_info.value) == expected

    runner = CliRunner()
    for args in ([], ["--help"]):
        result = runner.invoke(cli, args)
        assert isinstance(result.exception, TypeError)
        assert str(result.exception) == expected
        assert "ran" not in result.output

    with pytest.raises(TypeError):
        cli.make_context("cli", [], resilient_parsing=True)

    # The help option and option strings do not count as names.
    @click.command()
    @click.option("--json", is_flag=True, mutually_exclusive_with=["help"])
    def cli_help(json):
        pass

    with pytest.raises(TypeError):
        cli_help.make_context("cli", [])

    @click.command()
    @click.option("--json", is_flag=True, mutually_exclusive_with=["--csv"])
    @click.option("--csv", is_flag=True)
    def cli_optstr(json, csv):
        pass

    with pytest.raises(TypeError):
        cli_optstr.make_context("cli", [])

    # Listing its own name is not an error and has no effect.
    @click.command()
    @click.option("--json", is_flag=True, mutually_exclusive_with=["json"])
    def cli_self(json):
        click.echo(f"json={json}")

    result = runner.invoke(cli_self, ["--json"])
    assert result.exit_code == 0, result.output
    assert "json=True" in result.output


def test_one_sided_both_sided_and_check_order():
    runner = CliRunner()

    # Declared only on the later option: still a conflict, it is named first.
    @click.command()
    @click.option("--csv", "as_csv", is_flag=True)
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["as_csv"])
    def cli(as_csv, as_json):
        pass

    result = runner.invoke(cli, ["--csv", "--json"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--csv'."
        in result.output
    )

    # Declared on both sides: one error, from the first declared option.
    @click.command()
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["as_csv"])
    @click.option("--csv", "as_csv", is_flag=True, mutually_exclusive_with=["as_json"])
    def cli2(as_json, as_csv):
        pass

    result = runner.invoke(cli2, ["--csv", "--json"])
    assert result.exit_code == 2
    assert result.output.count("Error:") == 1
    assert (
        "Error: Option '--json' cannot be used together with '--csv'."
        in result.output
    )

    # Names examined in listed order.
    @click.command()
    @click.option("--a", is_flag=True, mutually_exclusive_with=["c", "b"])
    @click.option("--b", is_flag=True)
    @click.option("--c", is_flag=True)
    def cli3(a, b, c):
        pass

    result = runner.invoke(cli3, ["--b", "--c", "--a"])
    assert result.exit_code == 2
    assert "Error: Option '--a' cannot be used together with '--c'." in result.output
    assert "'--b'" not in result.output

    # Conflict check comes before the extra-arguments check.
    cli4 = _json_csv_cli()
    result = runner.invoke(cli4, ["--json", "--csv", "extra"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--csv'."
        in result.output
    )
    assert "unexpected extra argument" not in result.output


def test_display_names_for_arguments_and_options():
    runner = CliRunner()

    @click.command()
    @click.option("-f", "--force", is_flag=True, mutually_exclusive_with=["file"])
    @click.argument("file", required=False)
    def cli(force, file):
        click.echo(f"force={force} file={file}")

    result = runner.invoke(cli, ["--force"])
    assert result.exit_code == 0, result.output
    assert "force=True file=None" in result.output

    result = runner.invoke(cli, ["-f", "data.txt"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--force' cannot be used together with 'FILE'."
        in result.output
    )

    @click.command()
    @click.option("--force", is_flag=True, mutually_exclusive_with=["file"])
    @click.argument("file", required=False, metavar="PATH")
    def cli_meta(force, file):
        pass

    result = runner.invoke(cli_meta, ["--force", "x"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--force' cannot be used together with 'PATH'."
        in result.output
    )

    # Secondary flag form is explicit; secondary strings never used for display.
    @click.command()
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["shout"])
    @click.option("--shout/--no-shout", default=False)
    def cli_shout(as_json, shout):
        pass

    result = runner.invoke(cli_shout, ["--no-shout", "--json"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--shout'."
        in result.output
    )


def test_eager_help_and_resilient_parsing_skip_conflict():
    cli = _json_csv_cli()
    runner = CliRunner()

    result = runner.invoke(cli, ["--json", "--csv", "--help"])
    assert result.exit_code == 0, result.output
    assert "Usage: cli [OPTIONS]" in result.output
    assert "cannot be used together" not in result.output

    ctx = cli.make_context("cli", ["--json", "--csv"], resilient_parsing=True)
    assert ctx.params["as_json"] is True
    assert ctx.params["as_csv"] is True


def test_standalone_false_propagates_usage_error_after_callbacks():
    seen = []

    def record(ctx, param, value):
        seen.append(param.name)
        return value

    @click.command()
    @click.option(
        "--json",
        "as_json",
        is_flag=True,
        callback=record,
        mutually_exclusive_with=["as_csv"],
    )
    @click.option("--csv", "as_csv", is_flag=True, callback=record)
    def cli(as_json, as_csv):
        seen.append("body")

    with pytest.raises(click.UsageError) as exc_info:
        cli.main(["--json", "--csv"], prog_name="cli", standalone_mode=False)

    assert (
        exc_info.value.format_message()
        == "Option '--json' cannot be used together with '--csv'."
    )
    assert exc_info.value.ctx is not None
    assert "as_json" in seen and "as_csv" in seen
    assert "body" not in seen


def test_parameter_errors_take_precedence_and_invoke_is_unchecked():
    runner = CliRunner()

    @click.command()
    @click.option("--count", type=int, mutually_exclusive_with=["as_csv"])
    @click.option("--csv", "as_csv", is_flag=True)
    def cli(count, as_csv):
        click.echo(f"count={count} csv={as_csv}")

    result = runner.invoke(cli, ["--count", "notanint", "--csv"])
    assert result.exit_code == 2
    assert "cannot be used together" not in result.output

    @click.command()
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["need"])
    @click.option("--need", required=True)
    def cli_req(as_json, need):
        pass

    result = runner.invoke(cli_req, ["--json"])
    assert result.exit_code == 2
    assert "cannot be used together" not in result.output

    target = _json_csv_cli()

    @click.command()
    @click.pass_context
    def caller(ctx):
        ctx.invoke(target, as_json=True, as_csv=True)

    result = runner.invoke(caller, [])
    assert result.exit_code == 0, result.output
    assert "json=True csv=True" in result.output


def test_groups_check_own_level_and_argument_rejects_keyword():
    runner = CliRunner()

    @click.group()
    @click.option("--json", "as_json", is_flag=True, mutually_exclusive_with=["as_csv"])
    @click.option("--csv", "as_csv", is_flag=True)
    def grp(as_json, as_csv):
        pass

    @grp.command()
    @click.option("--csv", "as_csv", is_flag=True)
    def sub(as_csv):
        click.echo(f"sub csv={as_csv}")

    result = runner.invoke(grp, ["--json", "sub", "--csv"])
    assert result.exit_code == 0, result.output
    assert "sub csv=True" in result.output

    result = runner.invoke(grp, ["--json", "--csv", "sub"])
    assert result.exit_code == 2
    assert (
        "Error: Option '--json' cannot be used together with '--csv'."
        in result.output
    )

    # A group option cannot reference a subcommand parameter.
    @click.group()
    @click.option("--json", is_flag=True, mutually_exclusive_with=["only_sub"])
    def grp2(json):
        pass

    @grp2.command()
    @click.option("--only-sub", is_flag=True)
    def sub2(only_sub):
        pass

    result = runner.invoke(grp2, ["sub2"])
    assert isinstance(result.exception, TypeError)

    with pytest.raises(TypeError):
        click.Argument(["file"], mutually_exclusive_with=["x"])
