import json

import pytest

import click
import click.shell_completion
from click.testing import CliRunner


def _make_cli():
    @click.group()
    def cli():
        pass

    @cli.command(help="Say hi.")
    def hello():
        pass

    @cli.command()
    def bye():
        pass

    return cli


def _invoke(cli, env):
    runner = CliRunner()
    return runner.invoke(cli, [], prog_name="foo", env=env)


def test_class_is_registered_by_default():
    sc = click.shell_completion
    cls = sc.NushellComplete
    assert issubclass(cls, sc.ShellComplete)
    assert cls.name == "nushell"
    assert sc.get_completion_class("nushell") is cls
    assert isinstance(cls.source_template, str)


def test_source_instruction_prints_script():
    cli = _make_cli()
    result = _invoke(cli, {"_FOO_COMPLETE": "nushell_source"})
    assert result.exit_code == 0

    comp = click.shell_completion.NushellComplete(cli, {}, "foo", "_FOO_COMPLETE")
    script = comp.source()
    assert result.output == script

    assert "foo" in script
    assert "_FOO_COMPLETE" in script
    assert "nushell_complete" in script
    assert "from json" in script


def test_source_script_contains_custom_names():
    cli = _make_cli()
    prog = "my-weird-prog"
    var = "_MY_WEIRD_VAR"
    comp = click.shell_completion.NushellComplete(cli, {}, prog, var)
    script = comp.source()
    assert prog in script
    assert var in script
    assert "nushell_complete" in script
    assert "from json" in script


def test_complete_subcommands():
    cli = _make_cli()
    result = _invoke(
        cli,
        {
            "_FOO_COMPLETE": "nushell_complete",
            "COMP_WORDS": "foo ",
            "COMP_CWORD": "1",
        },
    )
    assert result.exit_code == 0
    assert result.output.endswith("\n")
    assert not result.output.endswith("\n\n")
    lines = result.output[:-1].split("\n")
    assert len(lines) == 2
    assert '{"value": "hello", "description": "Say hi."}' in lines
    assert '{"value": "bye", "description": ""}' in lines


def test_complete_option():
    cli = _make_cli()
    result = _invoke(
        cli,
        {
            "_FOO_COMPLETE": "nushell_complete",
            "COMP_WORDS": "foo --h",
            "COMP_CWORD": "1",
        },
    )
    assert result.exit_code == 0
    assert (
        result.output
        == '{"value": "--help", "description": "Show this message and exit."}\n'
    )


def test_complete_no_results_outputs_newline():
    cli = _make_cli()
    result = _invoke(
        cli,
        {
            "_FOO_COMPLETE": "nushell_complete",
            "COMP_WORDS": "foo zzzz",
            "COMP_CWORD": "1",
        },
    )
    assert result.exit_code == 0
    assert result.output == "\n"


def test_format_completion_json_rules():
    sc = click.shell_completion
    cli = _make_cli()
    comp = sc.NushellComplete(cli, {}, "foo", "_FOO_COMPLETE")

    assert comp.format_completion(sc.CompletionItem("a")) == (
        '{"value": "a", "description": ""}'
    )
    assert comp.format_completion(sc.CompletionItem("a", help="")) == (
        '{"value": "a", "description": ""}'
    )

    value = "caf\u00e9\n\"x\""
    help_ = "line1\nline2\ttab"
    item = sc.CompletionItem(value, help=help_, type="file")
    out = comp.format_completion(item)
    assert out == json.dumps({"value": value, "description": help_})
    assert "\n" not in out
    assert out.isascii()
    assert "file" not in out
    assert out.index('"value"') < out.index('"description"')
    assert list(json.loads(out).keys()) == ["value", "description"]
    assert json.loads(out) == {"value": value, "description": help_}

    dir_item = sc.CompletionItem("a", type="dir")
    assert comp.format_completion(dir_item) == (
        '{"value": "a", "description": ""}'
    )


def test_get_completion_args(monkeypatch):
    sc = click.shell_completion
    cli = _make_cli()
    comp = sc.NushellComplete(cli, {}, "foo", "_FOO_COMPLETE")

    monkeypatch.setenv("COMP_WORDS", "foo a b c")
    monkeypatch.setenv("COMP_CWORD", "3")
    assert comp.get_completion_args() == (["a", "b"], "c")

    monkeypatch.setenv("COMP_CWORD", "1")
    assert comp.get_completion_args() == ([], "a")

    monkeypatch.setenv("COMP_WORDS", "foo a")
    monkeypatch.setenv("COMP_CWORD", "2")
    assert comp.get_completion_args() == (["a"], "")

    monkeypatch.setenv("COMP_WORDS", 'foo "bar')
    monkeypatch.setenv("COMP_CWORD", "1")
    assert comp.get_completion_args() == ([], "bar")


def test_get_completion_args_errors(monkeypatch):
    sc = click.shell_completion
    cli = _make_cli()
    comp = sc.NushellComplete(cli, {}, "foo", "_FOO_COMPLETE")

    monkeypatch.delenv("COMP_WORDS", raising=False)
    monkeypatch.setenv("COMP_CWORD", "1")
    with pytest.raises(KeyError):
        comp.get_completion_args()

    monkeypatch.setenv("COMP_WORDS", "foo a")
    monkeypatch.delenv("COMP_CWORD", raising=False)
    with pytest.raises(KeyError):
        comp.get_completion_args()

    monkeypatch.setenv("COMP_CWORD", "notanint")
    with pytest.raises(ValueError):
        comp.get_completion_args()


def test_unknown_instruction_and_unknown_shell():
    sc = click.shell_completion
    assert sc.get_completion_class("nushell") is sc.NushellComplete

    cli = _make_cli()
    result = _invoke(cli, {"_FOO_COMPLETE": "nushell_foo"})
    assert result.exit_code == 1
    assert result.output == ""

    result = _invoke(cli, {"_FOO_COMPLETE": "nosuchshell_source"})
    assert result.exit_code == 1
    assert result.output == ""
    assert sc.get_completion_class("nosuchshell") is None


def test_user_registration_overrides_nushell():
    sc = click.shell_completion
    original = sc.NushellComplete
    assert sc.get_completion_class("nushell") is original

    class MyNushell(sc.ShellComplete):
        name = "nushell"
        source_template = "custom-nushell-script %(prog_name)s"

        def get_completion_args(self):
            return [], ""

        def format_completion(self, item):
            return f"custom:{item.value}"

    try:
        sc.add_completion_class(MyNushell)
        assert sc.get_completion_class("nushell") is MyNushell
        cli = _make_cli()
        result = _invoke(cli, {"_FOO_COMPLETE": "nushell_source"})
        assert result.exit_code == 0
        expected = MyNushell(cli, {}, "foo", "_FOO_COMPLETE").source()
        assert result.output == expected
        assert result.output != original(cli, {}, "foo", "_FOO_COMPLETE").source()
    finally:
        sc.add_completion_class(original)

    assert sc.get_completion_class("nushell") is original
