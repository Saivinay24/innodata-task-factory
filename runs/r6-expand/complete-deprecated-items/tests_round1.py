import re

import click
import pytest
from click.testing import CliRunner


def _complete(cli, words, cword, shell="bash"):
    runner = CliRunner()
    return runner.invoke(
        cli,
        [],
        env={
            "COMP_WORDS": words,
            "COMP_CWORD": str(cword),
            "_CLI_COMPLETE": f"{shell}_complete",
        },
        prog_name="cli",
    )


def _spec_cli(mode):
    @click.group(context_settings={"complete_deprecated_items": mode})
    def cli():
        pass

    @cli.command(help="New thing.")
    def new():
        pass

    @cli.command(deprecated=True)
    @click.option("--old", deprecated=True, help="Old.")
    @click.option("--name")
    def old(old, name):
        pass

    return cli


def _triples(items):
    return [(i.value, i.type, i.help) for i in items]


def test_context_default_inheritance_and_context_settings():
    @click.group()
    def grp():
        pass

    @grp.command()
    def sub():
        pass

    root = click.Context(grp)
    assert root.complete_deprecated_items == "show"
    assert click.Context(sub, parent=root).complete_deprecated_items == "show"

    marked = click.Context(grp, complete_deprecated_items="mark")
    assert marked.complete_deprecated_items == "mark"
    child = click.Context(sub, parent=marked)
    assert child.complete_deprecated_items == "mark"
    grandchild = click.Context(sub, parent=child)
    assert grandchild.complete_deprecated_items == "mark"

    overridden = click.Context(sub, parent=marked, complete_deprecated_items="hide")
    assert overridden.complete_deprecated_items == "hide"

    @click.command(context_settings={"complete_deprecated_items": "hide"})
    def single():
        pass

    ctx = single.make_context("single", [])
    assert ctx.complete_deprecated_items == "hide"


def test_hide_subcommands_and_options_end_to_end():
    cli = _spec_cli("hide")

    result = _complete(cli, "cli ", 1)
    assert result.exit_code == 0
    assert result.output.splitlines() == ["plain,new"]

    result = _complete(cli, "cli old", 1)
    assert result.exit_code == 0
    assert result.output.splitlines() == ["plain,old"]

    result = _complete(cli, "cli old --", 2)
    assert result.exit_code == 0
    assert result.output.splitlines() == ["plain,--name", "plain,--help"]


def test_mark_zsh_end_to_end():
    cli = _spec_cli("mark")

    result = _complete(cli, "cli ", 1, shell="zsh")
    assert result.exit_code == 0
    assert "plain\nnew\nNew thing." in result.output
    assert "plain\nold\n(Deprecated) (DEPRECATED)" in result.output
    assert result.output.index("\nnew\n") < result.output.index("\nold\n")

    result = _complete(cli, "cli old --o", 2, shell="zsh")
    assert result.exit_code == 0
    assert "(Deprecated) Old. (DEPRECATED)" in result.output


def test_show_default_is_identical_to_explicit_show():
    cli = _spec_cli("show")
    old = cli.get_command(click.Context(cli), "old")

    default_ctx = click.Context(cli)
    show_ctx = click.Context(cli, complete_deprecated_items="show")
    default_items = _triples(cli.shell_complete(default_ctx, ""))
    assert default_items == _triples(cli.shell_complete(show_ctx, ""))
    assert [v for v, _, _ in default_items] == ["new", "old"]

    d_old = click.Context(old, parent=default_ctx)
    s_old = click.Context(old, parent=show_ctx)
    default_opts = _triples(old.shell_complete(d_old, "--"))
    assert default_opts == _triples(old.shell_complete(s_old, "--"))
    assert "--old" in [v for v, _, _ in default_opts]

    # mark changes only help, values/types/order stay identical
    mark_ctx = click.Context(cli, complete_deprecated_items="mark")
    mark_items = _triples(cli.shell_complete(mark_ctx, ""))
    assert [(v, t) for v, t, _ in mark_items] == [(v, t) for v, t, _ in default_items]


def test_mark_prefix_rules_relative_to_show():
    @click.group()
    def cli():
        pass

    @cli.command(help="Fine.")
    def alpha():
        pass

    @cli.command(deprecated="use alpha", help="Beta cmd.")
    def beta():
        pass

    @cli.command(deprecated=True)
    def gamma():
        pass

    @cli.command(deprecated="")
    def delta():
        pass

    @cli.command()
    @click.option("--keep", help="Keep me.")
    @click.option("--gone", deprecated=True)
    @click.option("--why", deprecated="reason", help="Why.")
    def opts(keep, gone, why):
        pass

    def expected(help_text):
        return "(Deprecated) " + help_text if help_text else "(Deprecated)"

    show_ctx = click.Context(cli)
    mark_ctx = click.Context(cli, complete_deprecated_items="mark")
    show = cli.shell_complete(show_ctx, "")
    mark = cli.shell_complete(mark_ctx, "")
    assert [i.value for i in show] == [i.value for i in mark]
    deprecated_cmds = {beta.name, gamma.name}
    for s, m in zip(show, mark):
        assert s.type == m.type
        if s.value in deprecated_cmds:
            assert m.help == expected(s.help)
        else:
            assert m.help == s.help

    show_o = opts.shell_complete(click.Context(opts, parent=show_ctx), "--")
    mark_o = opts.shell_complete(click.Context(opts, parent=mark_ctx), "--")
    assert [i.value for i in show_o] == [i.value for i in mark_o]
    deprecated_opts = {
        name
        for p in opts.params
        if getattr(p, "deprecated", False)
        for name in (*p.opts, *p.secondary_opts)
    }
    for s, m in zip(show_o, mark_o):
        if s.value in deprecated_opts:
            assert m.help == expected(s.help)
            assert m.help.startswith("(Deprecated)")
        else:
            assert m.help == s.help


def test_hide_option_names_per_name_exact_match():
    @click.command()
    @click.option("--old", "--old-x", deprecated=True, help="Old.")
    @click.option("--legacy/--no-legacy", deprecated=True)
    @click.option("--name")
    def cmd(old, legacy, name):
        pass

    ctx = click.Context(cmd, complete_deprecated_items="hide")
    values = [i.value for i in cmd.shell_complete(ctx, "--")]
    assert values == ["--name", "--help"]

    values = [i.value for i in cmd.shell_complete(ctx, "--old")]
    assert values == ["--old"]

    legacy = next(p for p in cmd.params if p.name == "legacy")
    secondary = legacy.secondary_opts[0]
    primary = legacy.opts[0]
    values = [i.value for i in cmd.shell_complete(ctx, secondary)]
    assert values == [secondary]

    values = [i.value for i in cmd.shell_complete(ctx, primary)]
    assert values == [primary]

    # show still offers everything
    show = [i.value for i in cmd.shell_complete(click.Context(cmd), "--")]
    all_names = [
        n for p in cmd.get_params(click.Context(cmd)) for n in (*p.opts, *p.secondary_opts)
    ]
    for name in all_names:
        assert name in show
    assert "--old" in show
    assert "--name" in show
    assert "--help" in show


def test_hide_chained_siblings_uses_subcommand_context():
    def build(sub_settings):
        @click.group(chain=True, context_settings={"complete_deprecated_items": "hide"})
        def cli():
            pass

        @cli.command(context_settings=sub_settings)
        def first():
            pass

        @cli.command(deprecated=True)
        def old():
            pass

        @cli.command()
        def new():
            pass

        return cli

    result = _complete(build({}), "cli first ", 2)
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert "plain,new" in lines
    assert "plain,old" not in lines

    result = _complete(build({}), "cli first old", 2)
    assert result.exit_code == 0
    assert "plain,old" in result.output.splitlines()

    result = _complete(build({"complete_deprecated_items": "show"}), "cli first ", 2)
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert "plain,old" in lines
    assert "plain,new" in lines


def test_invalid_value_stored_and_raises_on_shell_complete():
    @click.group()
    def grp():
        pass

    @grp.command()
    @click.option("--x")
    def sub(x):
        pass

    ctx = click.Context(grp, complete_deprecated_items="bogus")
    assert ctx.complete_deprecated_items == "bogus"
    msg = "complete_deprecated_items must be 'show', 'mark' or 'hide', got 'bogus'."
    with pytest.raises(ValueError, match=re.escape(msg)):
        grp.shell_complete(ctx, "")

    sub_ctx = click.Context(sub, parent=ctx)
    assert sub_ctx.complete_deprecated_items == "bogus"
    with pytest.raises(ValueError, match=re.escape(msg)):
        sub.shell_complete(sub_ctx, "--")
    with pytest.raises(ValueError, match=re.escape(msg)):
        sub.shell_complete(sub_ctx, "")

    upper = click.Context(sub, complete_deprecated_items="HIDE")
    with pytest.raises(
        ValueError,
        match=re.escape(
            "complete_deprecated_items must be 'show', 'mark' or 'hide', got 'HIDE'."
        ),
    ):
        sub.shell_complete(upper, "--")


def test_hidden_items_never_offered_in_any_mode():
    @click.group()
    def cli():
        pass

    @cli.command(hidden=True, deprecated=True)
    def old():
        pass

    @cli.command()
    @click.option("--old", hidden=True, deprecated=True)
    @click.option("--name")
    def new(old, name):
        pass

    for mode in ("show", "mark", "hide"):
        ctx = click.Context(cli, complete_deprecated_items=mode)
        values = [i.value for i in cli.shell_complete(ctx, "")]
        assert values == ["new"]
        assert cli.shell_complete(ctx, "old") == []
        sub_ctx = click.Context(new, parent=ctx)
        opt_values = [i.value for i in new.shell_complete(sub_ctx, "--")]
        assert "--old" not in opt_values
        assert "--name" in opt_values
        assert new.shell_complete(sub_ctx, "--old") == []


def test_hide_does_not_affect_value_completion_help_or_invocation():
    @click.group(context_settings={"complete_deprecated_items": "hide"})
    def cli():
        pass

    @cli.command(deprecated=True)
    @click.option("--old", deprecated=True, type=click.Choice(["new", "old"]))
    def old(old):
        click.echo(old)

    result = _complete(cli, "cli old --old ", 3)
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert "plain,new" in lines
    assert "plain,old" in lines

    runner = CliRunner()
    result = runner.invoke(cli, ["old", "--old", "new"])
    assert result.exit_code == 0
    assert "new" in result.output.splitlines()

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "old" in result.output
    assert "(DEPRECATED)" in result.output
