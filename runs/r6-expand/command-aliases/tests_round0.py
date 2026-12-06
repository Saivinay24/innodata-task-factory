"""Acceptance tests for the ``command_aliases=`` feature on click commands."""

import re

import pytest

import click
from click.testing import CliRunner


def make_cli():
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

    return cli, remove, show


def _snapshot(group):
    ctx = click.Context(group)
    names = ["remove", "rm", "del", "show", "other", "fresh", "x", "alt", "dup"]
    return (
        group.list_commands(ctx),
        sorted(group.commands),
        {n: group.get_command(ctx, n) for n in names},
    )


def test_command_aliases_attribute_defaults_and_tuple():
    plain = click.Command("plain")
    assert plain.command_aliases == ()
    assert isinstance(plain.command_aliases, tuple)

    cmd = click.Command("remove", command_aliases=["rm", "del"])
    assert cmd.command_aliases == ("rm", "del")
    assert isinstance(cmd.command_aliases, tuple)

    cmd2 = click.Command("remove", command_aliases=("del", "rm"))
    assert cmd2.command_aliases == ("del", "rm")

    grp = click.Group("grp", command_aliases=["g"])
    assert grp.command_aliases == ("g",)
    assert click.Group("grp2").command_aliases == ()

    @click.command(command_aliases=["a"])
    def deco_cmd():
        pass

    @click.group(command_aliases=["b"])
    def deco_grp():
        pass

    @deco_grp.command(command_aliases=["c", "cc"])
    def sub_cmd():
        pass

    @deco_grp.group(command_aliases=["d"])
    def sub_grp():
        pass

    assert deco_cmd.command_aliases == ("a",)
    assert deco_grp.command_aliases == ("b",)
    assert sub_cmd.command_aliases == ("c", "cc")
    assert sub_grp.command_aliases == ("d",)
    assert isinstance(sub_grp.command_aliases, tuple)


def test_single_string_aliases_raises_type_error():
    msg = "'command_aliases' must be a sequence of strings, not a single string."
    with pytest.raises(TypeError, match=re.escape(msg)):
        click.Command("remove", command_aliases="rm")

    with pytest.raises(TypeError, match=re.escape(msg)):

        @click.command(command_aliases="rm")
        def remove():
            pass


def test_invoke_via_alias_preserves_typed_name():
    cli, remove, show = make_cli()
    runner = CliRunner()

    result = runner.invoke(cli, ["rm", "a.txt"])
    assert result.exit_code == 0, result.output
    assert "rm: a.txt" in result.output

    result = runner.invoke(cli, ["del", "b.txt"])
    assert result.exit_code == 0, result.output
    assert "del: b.txt" in result.output

    result = runner.invoke(cli, ["remove", "a.txt"])
    assert result.exit_code == 0, result.output
    assert "remove: a.txt" in result.output

    result = runner.invoke(cli, ["rm", "--help"])
    assert result.exit_code == 0, result.output
    assert result.output.startswith("Usage: cli rm [OPTIONS] PATH")

    # invoked_subcommand reflects the typed name
    @click.group()
    @click.pass_context
    def top(ctx):
        click.echo(f"invoked={ctx.invoked_subcommand}")

    @top.command(command_aliases=["ls"])
    @click.pass_context
    def listing(ctx):
        click.echo(f"path={ctx.command_path}")

    result = runner.invoke(top, ["ls"], prog_name="top")
    assert result.exit_code == 0, result.output
    assert "invoked=ls" in result.output
    assert "path=top ls" in result.output


def test_help_shows_alias_labels():
    cli, remove, show = make_cli()
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert "Usage: cli [OPTIONS] COMMAND [ARGS]..." in result.output
    assert "Commands:\n" in result.output
    assert "  remove (rm, del)  Remove a file.\n" in result.output
    assert "  show              Show files.\n" in result.output

    @click.group()
    def g():
        pass

    @g.command(command_aliases=["rm"])
    def remove2():
        """Remove things."""

    @g.command(hidden=True, command_aliases=["sec"])
    def secret():
        """Top secret."""

    result = runner.invoke(g, ["--help"])
    assert result.exit_code == 0, result.output
    assert "remove2 (rm)  Remove things." in result.output
    assert "secret" not in result.output
    assert "sec" not in result.output
    assert "Top secret" not in result.output


def test_listing_lookup_and_completion_exclude_aliases():
    cli, remove, show = make_cli()
    ctx = click.Context(cli)
    assert cli.list_commands(ctx) == ["remove", "show"]
    assert sorted(cli.commands) == ["remove", "show"]
    assert cli.get_command(ctx, "del") is remove
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "remove") is remove
    assert cli.get_command(ctx, "show") is show
    assert cli.get_command(ctx, "nope") is None
    # Command.name is not changed by aliasing
    assert remove.name == "remove"

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [],
        prog_name="cli",
        env={"_CLI_COMPLETE": "bash_complete", "COMP_WORDS": "cli ", "COMP_CWORD": "1"},
    )
    assert result.exit_code == 0, result.output
    assert "plain,remove" in result.output
    assert "plain,show" in result.output
    assert "plain,rm" not in result.output
    assert "plain,del" not in result.output

    result = runner.invoke(
        cli,
        [],
        prog_name="cli",
        env={"_CLI_COMPLETE": "bash_complete", "COMP_WORDS": "cli r", "COMP_CWORD": "1"},
    )
    assert result.exit_code == 0, result.output
    assert "plain,remove" in result.output
    assert "plain,rm" not in result.output


@pytest.mark.parametrize(
    "aliases, name, cmd_name, message",
    [
        # (a) alias equals another command's primary name
        (
            ["show"],
            None,
            "other",
            "The alias 'show' of command 'other' is already used by the command 'show' in this group.",
        ),
        # (b) alias equals an existing alias of another registration
        (
            ["fresh", "rm"],
            None,
            "other",
            "The alias 'rm' of command 'other' is already used by the command 'remove' in this group.",
        ),
        # (c) alias equals the registration name
        (
            ["alt"],
            "alt",
            "other",
            "The alias 'alt' of command 'alt' is already used by the command 'alt' in this group.",
        ),
        # (d) duplicate alias in own aliases
        (
            ["dup", "dup"],
            None,
            "other",
            "The alias 'dup' of command 'other' is already used by the command 'other' in this group.",
        ),
        # (e) name equals an existing alias
        (
            [],
            None,
            "rm",
            "The command name 'rm' is already used as an alias of the command 'remove' in this group.",
        ),
        # (e) via explicit name argument
        (
            ["fresh"],
            "del",
            "other",
            "The command name 'del' is already used as an alias of the command 'remove' in this group.",
        ),
        # replacing 'remove' with a conflicting command must not remove anything
        (
            ["show"],
            None,
            "remove",
            "The alias 'show' of command 'remove' is already used by the command 'show' in this group.",
        ),
    ],
)
def test_add_command_conflicts_raise_and_leave_group_unchanged(
    aliases, name, cmd_name, message
):
    cli, remove, show = make_cli()
    before = _snapshot(cli)

    new_cmd = click.Command(cmd_name, command_aliases=aliases)
    with pytest.raises(ValueError, match=re.escape(message)):
        cli.add_command(new_cmd, name)

    after = _snapshot(cli)
    assert after == before
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "remove") is remove
    assert cli.get_command(ctx, "fresh") is None

    runner = CliRunner()
    result = runner.invoke(cli, ["rm", "a.txt"])
    assert result.exit_code == 0, result.output
    assert "rm: a.txt" in result.output


def test_reregistration_replaces_and_drops_old_aliases():
    cli, remove, show = make_cli()
    ctx = click.Context(cli)

    # re-adding the same command under the same name succeeds
    cli.add_command(remove)
    assert cli.get_command(ctx, "rm") is remove
    assert cli.list_commands(ctx) == ["remove", "show"]

    # replacing with a different command drops the old aliases
    new_remove = click.Command(
        "remove", callback=lambda: click.echo("new"), command_aliases=["erase", "rm"]
    )
    cli.add_command(new_remove)
    assert cli.get_command(ctx, "remove") is new_remove
    assert cli.get_command(ctx, "erase") is new_remove
    assert cli.get_command(ctx, "rm") is new_remove
    assert cli.get_command(ctx, "del") is None
    assert cli.list_commands(ctx) == ["remove", "show"]

    # 'del' is free again and can be used by another command
    other = click.Command("other", command_aliases=["del"])
    cli.add_command(other)
    assert cli.get_command(ctx, "del") is other

    # explicit name registration also registers aliases
    extra = click.Command("extra", command_aliases=["ex"])
    cli.add_command(extra, "alt")
    assert cli.get_command(ctx, "ex") is extra
    assert cli.get_command(ctx, "alt") is extra
    assert "ex" not in cli.list_commands(ctx)

    runner = CliRunner()
    result = runner.invoke(cli, ["erase"])
    assert result.exit_code == 0, result.output
    assert "new" in result.output


def test_group_constructor_registers_aliases():
    a = click.Command("alpha", callback=lambda: click.echo("alpha ran"), command_aliases=["a"])
    b = click.Command("beta", command_aliases=["b", "bb"])

    g1 = click.Group("g1", commands=[a, b])
    ctx = click.Context(g1)
    assert g1.list_commands(ctx) == ["alpha", "beta"]
    assert g1.get_command(ctx, "a") is a
    assert g1.get_command(ctx, "bb") is b
    assert sorted(g1.commands) == ["alpha", "beta"]

    g2 = click.Group("g2", commands={"first": a, "second": b})
    ctx2 = click.Context(g2)
    assert g2.list_commands(ctx2) == ["first", "second"]
    assert g2.get_command(ctx2, "a") is a
    assert g2.get_command(ctx2, "b") is b

    result = CliRunner().invoke(g2, ["a"])
    assert result.exit_code == 0, result.output
    assert "alpha ran" in result.output

    clash = click.Command("gamma", command_aliases=["a"])
    with pytest.raises(
        ValueError,
        match=re.escape(
            "The alias 'a' of command 'gamma' is already used by the command 'alpha' in this group."
        ),
    ):
        click.Group("g3", commands=[a, clash])


def test_chained_and_nested_groups_with_aliases():
    runner = CliRunner()

    @click.group(chain=True)
    def chained():
        pass

    @chained.result_callback()
    def done(results):
        click.echo(f"results={results!r}")

    @chained.command(command_aliases=["a"])
    def alpha():
        return "A"

    @chained.command(command_aliases=["b"])
    @click.pass_context
    def beta(ctx):
        click.echo(f"name={ctx.info_name}")
        return "B"

    result = runner.invoke(chained, ["a", "b", "alpha"])
    assert result.exit_code == 0, result.output
    assert "name=b" in result.output
    assert "results=['A', 'B', 'A']" in result.output

    @click.group()
    def cli():
        pass

    @cli.group(command_aliases=["s"])
    def sub():
        pass

    @sub.command(command_aliases=["l"])
    @click.option("--n", default=1, type=int)
    @click.pass_context
    def lst(ctx, n):
        click.echo(f"path={ctx.command_path} n={n}")

    result = runner.invoke(cli, ["s", "l", "--n", "3"])
    assert result.exit_code == 0, result.output
    assert "path=cli s l n=3" in result.output

    result = runner.invoke(cli, ["sub", "lst"])
    assert result.exit_code == 0, result.output
    assert "path=cli sub lst n=1" in result.output

    result = runner.invoke(cli, ["--help"])
    assert "sub (s)" in result.output


def test_envvar_prefix_and_default_map_follow_typed_name():
    @click.group()
    def g():
        pass

    @g.command(command_aliases=["rm"])
    @click.option("--flag", default="none")
    def remove(flag):
        click.echo(f"flag={flag}")

    runner = CliRunner()
    result = runner.invoke(
        g,
        ["rm"],
        auto_envvar_prefix="G",
        env={"G_RM_FLAG": "env-rm", "G_REMOVE_FLAG": "env-remove"},
    )
    assert result.exit_code == 0, result.output
    assert "flag=env-rm" in result.output

    result = runner.invoke(
        g,
        ["remove"],
        auto_envvar_prefix="G",
        env={"G_RM_FLAG": "env-rm", "G_REMOVE_FLAG": "env-remove"},
    )
    assert result.exit_code == 0, result.output
    assert "flag=env-remove" in result.output

    result = runner.invoke(g, ["rm"], default_map={"rm": {"flag": "dm-rm"}})
    assert result.exit_code == 0, result.output
    assert "flag=dm-rm" in result.output

    result = runner.invoke(g, ["rm"], default_map={"remove": {"flag": "dm-remove"}})
    assert result.exit_code == 0, result.output
    assert "flag=none" in result.output


def test_command_collection_normalize_and_unknown_command():
    cli, remove, show = make_cli()
    runner = CliRunner()

    cc = click.CommandCollection(name="cc", sources=[cli])
    ctx = click.Context(cc)
    assert cc.list_commands(ctx) == ["remove", "show"]
    assert cc.get_command(ctx, "del") is remove
    result = runner.invoke(cc, ["del", "f.txt"])
    assert result.exit_code == 0, result.output
    assert "f.txt" in result.output

    @click.group(context_settings={"token_normalize_func": lambda s: s.lower()})
    def norm():
        pass

    @norm.command(command_aliases=["rm"])
    @click.argument("path")
    def remove2(path):
        click.echo(f"removed {path}")

    result = runner.invoke(norm, ["RM", "x"])
    assert result.exit_code == 0, result.output
    assert "removed x" in result.output

    result = runner.invoke(cli, ["nope"])
    assert result.exit_code == 2
    assert "Error: No such command 'nope'." in result.output
