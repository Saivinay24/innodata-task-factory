import enum
import re

import pytest

import click
from click.testing import CliRunner


def _mode_cli():
    @click.command()
    @click.option(
        "--mode",
        type=click.Choice(
            ["fast", "safe"],
            choice_descriptions={"fast": "Skip checks", "safe": "Run all checks"},
        ),
        help="Run mode.",
    )
    def cli(mode):
        click.echo(mode)

    return cli


def test_help_output_shows_choice_descriptions():
    cli = _mode_cli()
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert (
        "  --mode [fast|safe]  Run mode.  [fast: Skip checks, safe: Run all checks]"
        in result.output
    )
    assert "--help" in result.output
    assert "Show this message and exit." in result.output


def test_zsh_and_fish_completion_include_descriptions():
    cli = _mode_cli()
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [],
        prog_name="cli",
        env={
            "_CLI_COMPLETE": "zsh_complete",
            "COMP_WORDS": "cli --mode ",
            "COMP_CWORD": "2",
        },
    )
    assert result.exit_code == 0
    assert "plain\nfast\nSkip checks\nplain\nsafe\nRun all checks" in result.output

    result = runner.invoke(
        cli,
        [],
        prog_name="cli",
        env={
            "_CLI_COMPLETE": "fish_complete",
            "COMP_WORDS": "cli --mode ",
            "COMP_CWORD": "",
        },
    )
    assert result.exit_code == 0
    assert "plain,fast\tSkip checks\nplain,safe\tRun all checks" in result.output


def test_invalid_key_raises_value_error_first_invalid_reported():
    with pytest.raises(ValueError) as excinfo:
        click.Choice(["fast", "safe"], choice_descriptions={"bogus": "x"})
    assert str(excinfo.value) == (
        "Description key 'bogus' is not one of the declared choices."
    )

    with pytest.raises(ValueError) as excinfo:
        click.Choice(
            ["fast", "safe"],
            choice_descriptions={"fast": "ok", "bogus": "x", "another": "y"},
        )
    assert str(excinfo.value) == (
        "Description key 'bogus' is not one of the declared choices."
    )


def test_case_sensitivity_controls_key_validation():
    t = click.Choice(["Fast"], case_sensitive=False, choice_descriptions={"fast": "x"})
    assert t.choice_descriptions == {"fast": "x"}

    with pytest.raises(
        ValueError,
        match=re.escape("Description key 'fast' is not one of the declared choices."),
    ):
        click.Choice(["Fast"], choice_descriptions={"fast": "x"})


def test_attribute_defaults_copy_and_positional_argument():
    assert click.Choice(["a", "b"]).choice_descriptions == {}
    assert type(click.Choice(["a"], choice_descriptions=None).choice_descriptions) is dict
    assert click.Choice(["a"], choice_descriptions={}).choice_descriptions == {}

    source = {"safe": "Run all checks", "fast": "Skip checks"}
    t = click.Choice(["fast", "safe"], True, source)
    assert type(t.choice_descriptions) is dict
    assert list(t.choice_descriptions.items()) == [
        ("safe", "Run all checks"),
        ("fast", "Skip checks"),
    ]
    source["fast"] = "changed"
    source["bogus"] = "new"
    assert t.choice_descriptions == {"safe": "Run all checks", "fast": "Skip checks"}


def test_to_info_dict_includes_choice_descriptions():
    info = click.Choice(
        ["A"], case_sensitive=False, choice_descriptions={"a": "Alpha"}
    ).to_info_dict()
    assert info == {
        "choices": ("A",),
        "case_sensitive": False,
        "choice_descriptions": {"a": "Alpha"},
        "param_type": "Choice",
        "name": "choice",
    }

    plain = click.Choice(["fast", "safe"]).to_info_dict()
    assert plain["choice_descriptions"] == {}
    assert plain["param_type"] == "Choice"
    assert plain["name"] == "choice"
    assert plain["case_sensitive"] is True

    cli = _mode_cli()
    ctx = click.Context(cli)
    ctx_info = ctx.to_info_dict()
    params = ctx_info["command"]["params"]
    mode = next(p for p in params if p["name"] == "mode")
    assert mode["type"]["choice_descriptions"] == {
        "fast": "Skip checks",
        "safe": "Run all checks",
    }


def test_shell_complete_items_carry_help_with_later_key_winning():
    t = click.Choice(
        ["Fast", "Safe"],
        case_sensitive=False,
        choice_descriptions={"FAST": "earlier", "fast": "Skip checks", "Safe": ""},
    )

    @click.command()
    @click.option("--mode", type=t)
    def cli(mode):
        pass

    ctx = click.Context(cli)
    param = cli.params[0]
    items = t.shell_complete(ctx, param, "")
    assert [i.value for i in items] == ["fast", "safe"]
    assert [i.help for i in items] == ["Skip checks", None]
    assert all(i.type == "plain" for i in items)

    items = t.shell_complete(ctx, param, "s")
    assert [i.value for i in items] == ["safe"]
    assert [i.help for i in items] == [None]


def test_help_extra_order_partial_and_combined_with_default_required():
    @click.command()
    @click.option(
        "--mode",
        type=click.Choice(
            ["fast", "safe"],
            choice_descriptions={"safe": "Run all checks", "fast": "Skip checks"},
        ),
        default="fast",
        show_default=True,
        required=True,
    )
    @click.option(
        "--partial",
        type=click.Choice(
            ["fast", "safe"], choice_descriptions={"safe": "Run all checks"}
        ),
    )
    def cli(mode, partial):
        click.echo(mode)

    ctx = click.Context(cli)
    extra = cli.params[0].get_help_extra(ctx)
    assert extra["choice_descriptions"] == (
        "fast: Skip checks",
        "safe: Run all checks",
    )
    partial_extra = cli.params[1].get_help_extra(ctx)
    assert partial_extra["choice_descriptions"] == ("safe: Run all checks",)

    result = CliRunner().invoke(cli, ["--help"], terminal_width=200)
    assert result.exit_code == 0
    assert "[default: fast; fast: Skip checks, safe: Run all checks; required]" in (
        result.output
    )
    assert "[fast|safe]" in result.output


def test_enum_choices_keys_and_help():
    class Mode(enum.Enum):
        fast = "f"
        safe = "s"

    t = click.Choice(
        Mode, choice_descriptions={Mode.fast: "Skip checks", "safe": "Run all checks"}
    )

    @click.command()
    @click.option("--mode", type=t)
    def cli(mode):
        pass

    ctx = click.Context(cli)
    extra = cli.params[0].get_help_extra(ctx)
    assert extra["choice_descriptions"] == (
        "fast: Skip checks",
        "safe: Run all checks",
    )
    items = t.shell_complete(ctx, cli.params[0], "")
    assert [(i.value, i.help) for i in items] == [
        ("fast", "Skip checks"),
        ("safe", "Run all checks"),
    ]

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "[fast: Skip checks, safe: Run all checks]" in result.output


def test_no_descriptions_when_hidden_or_show_choices_false_or_empty():
    descs = {"fast": "Skip checks", "safe": "Run all checks"}

    @click.command()
    @click.option(
        "--a", type=click.Choice(["fast", "safe"], choice_descriptions=descs),
        show_choices=False,
    )
    @click.option(
        "--b", type=click.Choice(["fast", "safe"], choice_descriptions={"fast": ""})
    )
    @click.option(
        "--c", type=click.Choice(["fast", "safe"], choice_descriptions=descs),
        hidden=True,
    )
    def cli(a, b, c):
        pass

    ctx = click.Context(cli)
    by_name = {p.name: p for p in cli.params}
    assert "choice_descriptions" not in by_name["a"].get_help_extra(ctx)
    assert "choice_descriptions" not in by_name["b"].get_help_extra(ctx)
    assert by_name["c"].get_help_record(ctx) is None

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Skip checks" not in result.output
    assert "Run all checks" not in result.output
    assert "--c" not in result.output
    assert "[fast|safe]" in result.output


def test_argument_help_unchanged_and_invalid_value_still_errors():
    @click.command()
    @click.argument(
        "target",
        type=click.Choice(["x1", "y1"], choice_descriptions={"x1": "Ex one"}),
    )
    @click.option(
        "--mode",
        type=click.Choice(
            ["fast", "safe"],
            choice_descriptions={"fast": "Skip checks", "safe": "Run all checks"},
        ),
    )
    def cli(target, mode):
        click.echo(mode)

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Ex one" not in result.output

    result = runner.invoke(cli, ["x1", "--mode", "x"])
    assert result.exit_code == 2
    assert "Error: Invalid value for '--mode': 'x' is not one of 'fast', 'safe'." in (
        result.output
    )

    result = runner.invoke(cli, ["x1", "--mode", "safe"])
    assert result.exit_code == 0
    assert "safe" in result.output


def test_custom_shell_complete_callback_takes_precedence():
    def custom(ctx, param, incomplete):
        return ["custom-value"]

    @click.command()
    @click.option(
        "--mode",
        type=click.Choice(["fast", "safe"], choice_descriptions={"fast": "Skip checks"}),
        shell_complete=custom,
    )
    def cli(mode):
        pass

    result = CliRunner().invoke(
        cli,
        [],
        prog_name="cli",
        env={
            "_CLI_COMPLETE": "zsh_complete",
            "COMP_WORDS": "cli --mode ",
            "COMP_CWORD": "2",
        },
    )
    assert result.exit_code == 0
    assert "custom-value" in result.output
    assert "Skip checks" not in result.output
    assert "fast" not in result.output
