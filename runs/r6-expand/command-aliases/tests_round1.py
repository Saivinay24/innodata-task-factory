"""Acceptance tests for the ``command_aliases=`` feature on click commands."""

import re

import pytest

import click
from click.testing import CliRunner


def make_cli(calls=None):
    if calls is None:
        calls = []

    @click.group()
    def cli():
        pass

    @cli.command(command_aliases=["rm", "del"])
    @click.argument("path")
    @click.pass_context
    def remove(ctx, path):
        """Remove a file."""
        calls.append((ctx.info_name, path))
        click.echo(f"{ctx.info_name}: {path}")

    @cli.command()
    def show():
        """Show files."""

    return cli, remove, show


PROBE_NAMES = ["remove", "rm", "del", "show", "other", "fresh", "x", "alt", "dup"]


def _snapshot(group):
    ctx = click.Context(group)
    return (
        group.list_commands(ctx),
        sorted(group.commands),
        {n: group.get_command(ctx, n) for n in PROBE_NAMES},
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

    grp = click.Group("grp", command_aliases=["rm"])
    assert grp.command_aliases == ("rm",)
    bare_group = click.Group("bare")
    assert bare_group.command_aliases == ()

    first, second, third, fourth = "one", "two", "three", "four"

    @click.command(command_aliases=[first])
    def deco_cmd():
        pass

    @click.group(command_aliases=[second])
    def deco_grp():
        pass

    @deco_grp.command(command_aliases=[third, first])
    def sub_cmd():
        pass

    @deco_grp.group(command_aliases=[fourth])
    def sub_grp():
        pass

    assert deco_cmd.command_aliases == (first,)
    assert deco_grp.command_aliases == (second,)
    assert sub_cmd.command_aliases == (third, first)
    assert sub_grp.command_aliases == (fourth,)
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
    calls = []
    cli, remove, show = make_cli(calls)
    runner = CliRunner()

    result = runner.invoke(cli, ["rm", "a.txt"])
    assert result.exit_code == 0, result.output
    assert "rm: a.txt" in result.output

    result = runner.invoke(cli, ["del", "a.txt"])
    assert result.exit_code == 0, result.output
    assert calls[-1] == ("del", "a.txt")

    result = runner.invoke(cli, ["remove", "a.txt"])
    assert result.exit_code == 0, result.output
    assert "remove: a.txt" in result.output

    result = runner.invoke(cli, ["rm", "--help"])
    assert result.exit_code == 0, result.output
    assert result.output.startswith("Usage: cli rm [OPTIONS] PATH")

    # invoked_subcommand and command_path reflect the typed name
    seen = []
    prog = "top"
    typed = "ls"

    @click.group()
    @click.pass_context
    def top(ctx):
        seen.append(ctx.invoked_subcommand)

    @top.command(command_aliases=[typed])
    @click.pass_context
    def listing(ctx):
        seen.append(ctx.command_path)

    result = runner.invoke(top, [typed], prog_name=prog)
    assert result.exit_code == 0, result.output
    assert seen == [typed, f"{prog} {typed}"]


def test_help_shows_alias_labels():
    cli, remove, show = make_cli()
    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert "Usage: cli [OPTIONS] COMMAND [ARGS]..." in result.output
    assert "Commands:\n" in result.output
    assert "  remove (rm, del)  Remove a file.\n" in result.output
    assert "  show              Show files.\n" in result.output

    hidden_name = "zzhidden"
    hidden_alias = "qqalias"
    hidden_help = "Unique hidden text."

    @click.group()
    def g():
        pass

    @g.command(command_aliases=["rm"])
    def remove():
        """Remove a file."""

    @g.command(name=hidden_name, hidden=True, command_aliases=[hidden_alias])
    def secret():
        pass

    secret.help = hidden_help

    result = runner.invoke(g, ["--help"])
    assert result.exit_code == 0, result.output
    assert "remove (rm)" in result.output
    assert hidden_name not in result.output
    assert hidden_alias not in result.output
    assert hidden_help not in result.output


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

    values = [item.value for item in cli.shell_complete(ctx, "")]
    assert "remove" in values
    assert "show" in values
    assert "rm" not in values
    assert "del" not in values

    prefix = "r"
    values = [item.value for item in cli.shell_complete(ctx, prefix)]
    assert values == ["remove"]


CONFLICT_CASES = [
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
]


@pytest.mark.parametrize("aliases, name, cmd_name, message", CONFLICT_CASES)
def test_add_command_conflicts_raise_and_leave_group_unchanged(
    aliases, name, cmd_name, message
):
    calls = []
    cli, remove, show = make_cli(calls)
    before = _snapshot(cli)

    new_cmd = click.Command(cmd_name, command_aliases=aliases)
    with pytest.raises(ValueError, match=re.escape(message)):
        cli.add_command(new_cmd, name)

    after = _snapshot(cli)
    assert after == before
    ctx = click.Context(cli)
    assert cli.get_command(ctx, "rm") is remove
    assert cli.get_command(ctx, "remove") is remove
    for alias in aliases:
        if alias not in ("show", "rm"):
            assert cli.get_command(ctx, alias) is None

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

    ran = []
    new_alias = "erase"
    new_remove = click.Command(
        "remove", callback=lambda: ran.append(True), command_aliases=[new_alias, "rm"]
    )
    cli.add_command(new_remove)
    assert cli.get_command(ctx, "remove") is new_remove
    assert cli.get_command(ctx, new_alias) is new_remove
    assert cli.get_command(ctx, "rm") is new_remove
    assert cli.get_command(ctx, "del") is None
    assert cli.list_commands(ctx) == ["remove", "show"]

    # 'del' is free again and can be used by another command
    other = click.Command("other", command_aliases=["del"])
    cli.add_command(other)
    assert cli.get_command(ctx, "del") is other

    # explicit name registration also registers aliases
    extra_alias = "ex"
    reg_name = "alt"
    extra = click.Command("extra", command_aliases=[extra_alias])
    cli.add_command(extra, reg_name)
    assert cli.get_command(ctx, extra_alias) is extra
    assert cli.get_command(ctx, reg_name) is extra
    assert extra_alias not in cli.list_commands(ctx)

    runner = CliRunner()
    result = runner.invoke(cli, [new_alias])
    assert result.exit_code == 0, result.output
    assert ran == [True]


def test_group_constructor_registers_aliases():
    ran = []
    a = click.Command(
        "alpha", callback=lambda: ran.append("alpha"), command_aliases=["a"]
    )
    b = click.Command("beta", command_aliases=["b", "bb"])

    g1 = click.Group("g1", commands=[a, b])
    ctx = click.Context(g1)
    assert g1.list_commands(ctx) == [a.name, b.name]
    assert g1.get_command(ctx, a.command_aliases[0]) is a
    assert g1.get_command(ctx, b.command_aliases[1]) is b
    assert sorted(g1.commands) == [a.name, b.name]

    first, second = "first", "second"
    g2 = click.Group("g2", commands={first: a, second: b})
    ctx2 = click.Context(g2)
    assert g2.list_commands(ctx2) == [first, second]
    assert g2.get_command(ctx2, a.command_aliases[0]) is a
    assert g2.get_command(ctx2, b.command_aliases[0]) is b

    result = CliRunner().invoke(g2, [a.command_aliases[0]])
    assert result.exit_code == 0, result.output
    assert ran == [a.name]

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
    collected = []
    names = []
    ret_a, ret_b = "A", "B"

    @click.group(chain=True)
    def chained():
        pass

    @chained.result_callback()
    def done(results):
        collected.append(results)

    @chained.command(command_aliases=["a"])
    def alpha():
        return ret_a

    @chained.command(command_aliases=["b"])
    @click.pass_context
    def beta(ctx):
        names.append(ctx.info_name)
        return ret_b

    result = runner.invoke(chained, ["a", "b", "alpha"])
    assert result.exit_code == 0, result.output
    assert names == [beta.command_aliases[0]]
    assert collected == [[ret_a, ret_b, ret_a]]

    seen = []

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
        seen.append((ctx.command_path, n))

    alias_path = ["s", "l"]
    primary_path = ["sub", "lst"]

    result = runner.invoke(cli, [*alias_path, "--n", "3"])
    assert result.exit_code == 0, result.output
    assert seen[-1] == (" ".join(["cli", *alias_path]), 3)

    result = runner.invoke(cli, primary_path)
    assert result.exit_code == 0, result.output
    assert seen[-1] == (" ".join(["cli", *primary_path]), 1)

    expected_label = "sub (s)"
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert expected_label in result.output


def test_envvar_prefix_and_default_map_follow_typed_name():
    seen = []
    unset = "unset-value"
    env_rm, env_remove = "env-rm", "env-remove"
    dm_rm, dm_remove = "dm-rm", "dm-remove"

    @click.group()
    def g():
        pass

    @g.command(command_aliases=["rm"])
    @click.option("--flag", default=unset)
    def remove(flag):
        seen.append(flag)

    env = {"G_RM_FLAG": env_rm, "G_REMOVE_FLAG": env_remove}
    runner = CliRunner()

    result = runner.invoke(g, ["rm"], auto_envvar_prefix="G", env=env)
    assert result.exit_code == 0, result.output
    assert seen[-1] == env_rm

    result = runner.invoke(g, ["remove"], auto_envvar_prefix="G", env=env)
    assert result.exit_code == 0, result.output
    assert seen[-1] == env_remove

    result = runner.invoke(g, ["rm"], default_map={"rm": {"flag": dm_rm}})
    assert result.exit_code == 0, result.output
    assert seen[-1] == dm_rm

    result = runner.invoke(g, ["rm"], default_map={"remove": {"flag": dm_remove}})
    assert result.exit_code == 0, result.output
    assert seen[-1] == unset


def test_command_collection_normalize_and_unknown_command():
    calls = []
    cli, remove, show = make_cli(calls)
    runner = CliRunner()

    cc = click.CommandCollection(name="cc", sources=[cli])
    ctx = click.Context(cc)
    assert cc.list_commands(ctx) == ["remove", "show"]
    assert cc.get_command(ctx, "del") is remove
    result = runner.invoke(cc, ["del", "a.txt"])
    assert result.exit_code == 0, result.output
    assert calls[-1] == ("del", "a.txt")

    normalized = []

    @click.group(context_settings={"token_normalize_func": lambda s: s.lower()})
    def norm():
        pass

    @norm.command(command_aliases=["rm"])
    @click.argument("path")
    def remove2(path):
        normalized.append(path)

    result = runner.invoke(norm, ["RM", "x"])
    assert result.exit_code == 0, result.output
    assert normalized == ["x"]

    result = runner.invoke(cli, ["nope"])
    assert result.exit_code == 2
    assert "Error: No such command 'nope'." in result.output
