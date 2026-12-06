"""Acceptance tests for the ``help_examples=`` feature on click commands."""

import re

import pytest

import click
from click.testing import CliRunner

HEADING = "Examples:"
BODY = "  "
DESC = "    "


def _help(cli, args):
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    return result.output


def _inv(path, invocation):
    """Expected top-level invocation line per the spec."""
    return BODY + (f"{path} {invocation}" if invocation else path)


def _examples_lines(path, entries):
    """Build expected section lines (heading included) for single-line
    descriptions, following the layout rules in the spec."""
    lines = [HEADING]
    for i, entry in enumerate(entries):
        if i:
            lines.append("")
        if isinstance(entry, str):
            inv, desc = entry, None
        else:
            inv, desc = entry
        lines.append(_inv(path, inv))
        if desc:
            lines.append(DESC + desc)
    return lines


def _section(output):
    lines = output.splitlines()
    idx = lines.index(HEADING)
    return lines, idx


def test_command_help_renders_examples_section():
    @click.command(
        help_examples=[
            ("Alice", "Greet Alice."),
            ("--shout Bob", "Greet Bob loudly."),
            "--help",
        ]
    )
    @click.option("--shout", is_flag=True, help="Use uppercase.")
    @click.argument("name")
    def greet(name, shout):
        """Greet someone."""

    output = _help(greet, ["--help"])

    assert "Usage: greet [OPTIONS] NAME" in output
    assert "  Greet someone." in output
    assert "Options:\n  --shout  Use uppercase.\n  --help   Show this message and exit.\n" in output
    expected_block = (
        "\n\nExamples:\n"
        "  greet Alice\n"
        "    Greet Alice.\n"
        "\n"
        "  greet --shout Bob\n"
        "    Greet Bob loudly.\n"
        "\n"
        "  greet --help\n"
    )
    assert output.endswith(expected_block)
    assert output.index("Usage:") < output.index("Greet someone.")
    assert output.index("Greet someone.") < output.index("Options:")
    assert output.index("Options:") < output.index("Examples:")


def test_help_examples_attribute_storage_and_defaults():
    assert click.Command("a").help_examples == []
    assert click.Command("b", help_examples=None).help_examples == []
    assert click.Command("c", help_examples=[]).help_examples == []
    assert click.Command("d", help_examples=()).help_examples == []
    assert click.Group("g").help_examples == []

    source = ["run", ("go fast", "Go fast.")]
    cmd = click.Command("e", help_examples=source)
    assert isinstance(cmd.help_examples, list)
    assert cmd.help_examples == ["run", ("go fast", "Go fast.")]
    assert isinstance(cmd.help_examples[0], str)
    assert isinstance(cmd.help_examples[1], tuple)
    assert cmd.help_examples is not source

    source.append("later")
    source[0] = "changed"
    assert cmd.help_examples == ["run", ("go fast", "Go fast.")]

    from_tuple = click.Command("f", help_examples=(("x", "y"), "z"))
    assert from_tuple.help_examples == [("x", "y"), "z"]
    assert isinstance(from_tuple.help_examples, list)

    @click.command(help_examples=["one"])
    def deco():
        pass

    assert deco.help_examples == ["one"]

    class MyCommand(click.Command):
        pass

    assert MyCommand("m", help_examples=["q"]).help_examples == ["q"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("run", "'help_examples' must be a sequence of examples, not a string."),
        (
            ["ok", ["a", "b"]],
            "help_examples[1] must be a str or a (invocation, description) tuple, got list.",
        ),
        (
            [None],
            "help_examples[0] must be a str or a (invocation, description) tuple, got NoneType.",
        ),
        (
            ["a", "b", 3],
            "help_examples[2] must be a str or a (invocation, description) tuple, got int.",
        ),
        (
            [{"a": "b"}],
            "help_examples[0] must be a str or a (invocation, description) tuple, got dict.",
        ),
        (
            [("a", "b", "c")],
            "help_examples[0] must be a (invocation, description) tuple of length 2, got length 3.",
        ),
        (
            ["ok", ("a",)],
            "help_examples[1] must be a (invocation, description) tuple of length 2, got length 1.",
        ),
        (
            [()],
            "help_examples[0] must be a (invocation, description) tuple of length 2, got length 0.",
        ),
        (
            [("a", None)],
            "help_examples[0] must contain only strings, got NoneType.",
        ),
        (
            ["x", (1, "desc")],
            "help_examples[1] must contain only strings, got int.",
        ),
        (
            [(1.5, None)],
            "help_examples[0] must contain only strings, got float.",
        ),
        (
            ["ok", 5, ["bad"]],
            "help_examples[1] must be a str or a (invocation, description) tuple, got int.",
        ),
    ],
)
def test_invalid_help_examples_raise_type_error(value, message):
    with pytest.raises(TypeError, match=re.escape(message)) as excinfo:
        click.Command("x", help_examples=value)
    assert str(excinfo.value) == message


def test_invalid_help_examples_rejected_via_decorators_and_group():
    with pytest.raises(
        TypeError,
        match=re.escape("'help_examples' must be a sequence of examples, not a string."),
    ):

        @click.command(help_examples="run")
        def cmd():
            pass

    with pytest.raises(
        TypeError,
        match=re.escape(
            "help_examples[0] must be a str or a (invocation, description) tuple, got list."
        ),
    ):
        click.Group("g", help_examples=[["a", "b"]])


def test_empty_examples_leave_help_output_unchanged():
    def build(**extra):
        @click.group(epilog="Epilog text here.", **extra)
        @click.option("--verbose", is_flag=True, help="Be loud.")
        def cli(verbose):
            """Group help."""

        @cli.command(epilog="Sub epilog.", **extra)
        @click.argument("thing")
        def sub(thing):
            """Sub help."""

        return cli

    plain = build()
    with_none = build(help_examples=None)
    with_empty = build(help_examples=[])

    for args in (["--help"], ["sub", "--help"]):
        baseline = _help(plain, args)
        assert _help(with_none, args) == baseline
        assert _help(with_empty, args) == baseline
        assert "Examples:" not in baseline


def test_subcommand_examples_with_epilog_and_long_invocation():
    long_inv = (
        "--source s3://very-long-bucket-name/with/a/deep/prefix/path "
        "--dest /var/data/backups/nightly --dry-run"
    )

    @click.group()
    def cli():
        pass

    @cli.command(epilog="See the docs for more.", help_examples=[(long_inv, "")])
    def sync():
        pass

    output = _help(cli, ["sync", "--help"])
    assert "Usage: cli sync [OPTIONS]" in output
    assert output.endswith(
        "Options:\n"
        "  --help  Show this message and exit.\n"
        "\n"
        "Examples:\n"
        "  cli sync " + long_inv + "\n"
        "\n"
        "  See the docs for more.\n"
    )
    assert output.index("Examples:") < output.index("See the docs for more.")


def test_group_examples_order_and_not_shown_in_parent_listing():
    group_entries = [("sub run-it", "Run the sub command.")]
    sub_entries = [("--fast", "SUBEXAMPLEDESCRIPTION")]
    nested_entries = ["inner"]
    leaf_entries = ["--deep"]

    @click.group(epilog="Group epilog.", help_examples=group_entries)
    def cli():
        """Top group."""

    @cli.command(help_examples=sub_entries)
    def sub():
        """Sub short help."""

    @cli.group(help_examples=nested_entries)
    def nested():
        """Nested group."""

    @nested.command(help_examples=leaf_entries)
    def leaf():
        pass

    output = _help(cli, ["--help"])
    assert output.index("Options:") < output.index("Commands:")
    assert output.index("Commands:") < output.index("Examples:")
    assert output.index("Examples:") < output.index("Group epilog.")
    lines, idx = _section(output)
    assert lines[idx - 1] == ""
    expected = _examples_lines("cli", group_entries)
    assert lines[idx : idx + len(expected)] == expected
    assert "Sub short help." in output
    assert "SUBEXAMPLEDESCRIPTION" not in output
    assert "--fast" not in output
    assert sub.get_short_help_str() == "Sub short help."

    sub_output = _help(cli, ["sub", "--help"])
    lines, idx = _section(sub_output)
    expected = _examples_lines("cli sub", sub_entries)
    assert lines[idx : idx + len(expected)] == expected
    assert "Run the sub command." not in sub_output

    nested_output = _help(cli, ["nested", "--help"])
    lines, idx = _section(nested_output)
    expected = _examples_lines("cli nested", nested_entries)
    assert lines[idx : idx + len(expected)] == expected

    leaf_output = _help(cli, ["nested", "leaf", "--help"])
    lines, idx = _section(leaf_output)
    expected = _examples_lines("cli nested leaf", leaf_entries)
    assert lines[idx:] == expected
    assert leaf_output.endswith(expected[-1] + "\n")


def test_invocation_verbatim_empty_and_entry_spacing():
    entries = [
        "",
        "  --spaced  ",
        ("plain", ""),
        ("dedent", "\n\n      \n"),
        ("last", "Final."),
    ]

    @click.command(help_examples=entries)
    def cmd():
        pass

    output = _help(cmd, ["--help"])
    lines, idx = _section(output)
    assert lines[idx - 1] == ""
    # Descriptions that are empty after dedenting produce no lines.
    expected = _examples_lines(
        "cmd",
        ["", "  --spaced  ", ("plain", ""), ("dedent", ""), ("last", "Final.")],
    )
    assert lines[idx:] == expected
    assert expected[1] == BODY + "cmd"
    assert expected[3] == BODY + "cmd " + "  --spaced  "
    assert output.endswith(expected[-1] + "\n")
    assert (BODY + "cmd " + "\n") not in output


def test_description_dedented_wrapped_and_paragraphs_preserved():
    words = ["lorem", "ipsum", "dolor", "sitamet", "consectetur"] * 6
    first = " ".join(words)
    description = "\n\n        " + first + "\n\n        Second paragraph here.\n\n    "
    long_inv = "--option-one value-one --option-two value-two --option-three value-three"

    @click.command(
        context_settings={"terminal_width": 40},
        help_examples=[(long_inv, description)],
    )
    def cmd():
        pass

    output = _help(cmd, ["--help"])
    lines = output.splitlines()
    inv_line = _inv("cmd", long_inv)
    assert inv_line in lines
    start = lines.index(inv_line) + 1
    body = lines[start:]
    assert body, output

    paragraphs = []
    current = []
    for line in body:
        if line.strip() == "":
            if current:
                paragraphs.append(current)
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append(current)

    assert len(paragraphs) == 2
    for para in paragraphs:
        for line in para:
            assert line.startswith(DESC)
            assert not line.startswith(DESC + " ")
            assert len(line) <= 40
    assert len(paragraphs[0]) > 1
    assert " ".join(line.strip() for line in paragraphs[0]).split() == words
    second = DESC + "Second paragraph here."
    assert paragraphs[1] == [second]
    assert body[len(paragraphs[0])].strip() == ""
    assert body[len(paragraphs[0]) + 1] == second


def test_get_help_and_format_help_include_examples():
    entries = [("go", "Go now.")]
    cmd = click.Command("tool", help="Tool help.", help_examples=entries)
    ctx = click.Context(cmd, info_name="tool")
    expected = _examples_lines("tool", entries)

    text = cmd.get_help(ctx)
    lines, idx = _section(text)
    assert lines[idx:] == expected

    formatter = ctx.make_formatter()
    cmd.format_help(ctx, formatter)
    rendered = formatter.getvalue()
    lines, idx = _section(rendered)
    assert lines[idx : idx + len(expected)] == expected
    assert rendered.index("Options:") < rendered.index("Examples:")


def test_to_info_dict_includes_help_examples():
    raw_desc = "  Indented\n   description."
    cmd = click.Command("c", help_examples=["a", ("b", raw_desc)])
    info = cmd.to_info_dict(click.Context(cmd))
    assert info["help_examples"] == [
        {"invocation": "a", "description": None},
        {"invocation": "b", "description": raw_desc},
    ]
    assert info["name"] == "c"

    plain = click.Command("p")
    assert plain.to_info_dict(click.Context(plain))["help_examples"] == []

    @click.group(help_examples=[("sub", "Run sub.")])
    def cli():
        pass

    @cli.command(help_examples=["--x"])
    def sub():
        pass

    @cli.command()
    def other():
        pass

    full = click.Context(cli).to_info_dict()
    command_info = full["command"]
    assert command_info["help_examples"] == [
        {"invocation": "sub", "description": "Run sub."}
    ]
    assert command_info["commands"]["sub"]["help_examples"] == [
        {"invocation": "--x", "description": None}
    ]
    assert command_info["commands"]["other"]["help_examples"] == []
