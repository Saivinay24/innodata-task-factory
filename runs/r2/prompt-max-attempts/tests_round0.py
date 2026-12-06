import pytest

import click
from click.testing import CliRunner


def test_option_limit_reached_in_standalone_mode():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=2)
    def cli(count):
        click.echo(f"GOT:{count!r}")

    result = CliRunner().invoke(cli, [], input="a\nb\nc\n")
    assert result.exit_code == 2
    assert "Error: 'a' is not a valid integer." in result.output
    assert "Error: 'b' is not a valid integer." in result.output
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert (
        "Error: Invalid value for '--count': Too many invalid attempts (2)."
        in result.output
    )
    # No third prompt after the limit was reached.
    assert "'c' is not a valid integer." not in result.output
    assert result.output.count("Count:") == 2
    assert "GOT:" not in result.output


def test_option_limit_propagates_bad_parameter_without_standalone():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=2)
    def cli(count):
        click.echo(f"GOT:{count!r}")

    result = CliRunner().invoke(cli, [], input="a\nb\n", standalone_mode=False)
    exc = result.exception
    assert isinstance(exc, click.BadParameter)
    assert str(exc) == "Too many invalid attempts (2)."
    assert exc.param is not None
    assert exc.param.name == "count"
    assert "Invalid value for '--count': Too many invalid attempts (2)." in (
        exc.format_message()
    )


def test_plain_prompt_limit_raises_abort_and_standalone_aborts():
    @click.command()
    def catching():
        try:
            click.prompt("Age", type=int, max_prompt_attempts=3)
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    result = CliRunner().invoke(catching, [], input="x\ny\nz\nw\n")
    assert result.exit_code == 0
    assert "Error: 'x' is not a valid integer." in result.output
    assert "Error: 'y' is not a valid integer." in result.output
    assert "Error: 'z' is not a valid integer." in result.output
    assert "'w' is not a valid integer." not in result.output
    assert "ABORT:Too many invalid attempts (3)." in result.output

    @click.command()
    def cli():
        age = click.prompt("Age", type=int, max_prompt_attempts=3)
        click.echo(f"GOT:{age!r}")

    result = CliRunner().invoke(cli, [], input="x\ny\nz\n")
    assert result.exit_code == 1
    assert "Error: 'z' is not a valid integer." in result.output
    assert "Aborted!" in result.output
    assert "GOT:" not in result.output


def test_valid_value_within_limit_is_returned():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=3)
    def cli(count):
        click.echo(f"GOT:{count!r}")

    result = CliRunner().invoke(cli, [], input="a\nb\n7\n")
    assert result.exit_code == 0
    assert "Error: 'a' is not a valid integer." in result.output
    assert "Error: 'b' is not a valid integer." in result.output
    assert "GOT:7" in result.output

    @click.command()
    def plain():
        click.echo(f"GOT:{click.prompt('Age', type=int, max_prompt_attempts=1)!r}")

    result = CliRunner().invoke(plain, [], input="42\n")
    assert result.exit_code == 0
    assert "GOT:42" in result.output


def test_default_none_keeps_unlimited_retries():
    @click.command()
    @click.option("--count", type=int, prompt=True)
    def cli(count):
        click.echo(f"GOT:{count!r}")

    assert cli.params[0].max_prompt_attempts is None

    @click.command()
    def plain():
        click.echo(
            f"GOT:{click.prompt('Age', type=int, max_prompt_attempts=None)!r}"
        )

    bad = "".join(f"bad{i}\n" for i in range(10))
    result = CliRunner().invoke(plain, [], input=bad + "5\n")
    assert result.exit_code == 0
    assert "Error: 'bad9' is not a valid integer." in result.output
    assert "GOT:5" in result.output

    result = CliRunner().invoke(cli, [], input=bad + "6\n")
    assert result.exit_code == 0
    assert "GOT:6" in result.output


def test_confirmation_mismatch_counts_and_shares_counter():
    @click.command()
    def ok():
        v = click.prompt("Password", confirmation_prompt=True, max_prompt_attempts=2)
        click.echo(f"GOT:{v!r}")

    result = CliRunner().invoke(ok, [], input="a\nb\nc\nc\n")
    assert result.exit_code == 0
    assert result.output.count("Error: The two entered values do not match.") == 1
    assert "GOT:'c'" in result.output

    @click.command()
    def mixed():
        try:
            click.prompt(
                "Num", type=int, confirmation_prompt=True, max_prompt_attempts=2
            )
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    # 1 mismatch + 1 conversion failure = 2 failed attempts.
    result = CliRunner().invoke(mixed, [], input="1\n2\nx\n3\n3\n")
    assert "Error: The two entered values do not match." in result.output
    assert "Error: 'x' is not a valid integer." in result.output
    assert "ABORT:Too many invalid attempts (2)." in result.output

    @click.command()
    @click.option(
        "--pw", prompt=True, confirmation_prompt=True, max_prompt_attempts=1
    )
    def opt(pw):
        click.echo(f"GOT:{pw!r}")

    result = CliRunner().invoke(opt, [], input="a\nb\na\na\n")
    assert result.exit_code == 2
    assert "Error: The two entered values do not match." in result.output
    assert (
        "Error: Invalid value for '--pw': Too many invalid attempts (1)."
        in result.output
    )
    assert "GOT:" not in result.output


def test_empty_input_not_counted_but_invalid_default_is():
    @click.command()
    def cli():
        try:
            v = click.prompt("Age", type=int, max_prompt_attempts=1)
            click.echo(f"GOT:{v!r}")
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    result = CliRunner().invoke(cli, [], input="\n\n\n5\n")
    assert "GOT:5" in result.output
    assert "ABORT:" not in result.output

    result = CliRunner().invoke(cli, [], input="\n\nx\n5\n")
    assert "ABORT:Too many invalid attempts (1)." in result.output
    assert "GOT:" not in result.output

    @click.command()
    def dflt():
        try:
            v = click.prompt("Age", type=int, default="abc", max_prompt_attempts=1)
            click.echo(f"GOT:{v!r}")
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    result = CliRunner().invoke(dflt, [], input="\n5\n")
    assert "Error: 'abc' is not a valid integer." in result.output
    assert "ABORT:Too many invalid attempts (1)." in result.output


def test_callback_and_value_proc_failures_count():
    def cb(ctx, param, value):
        if value < 10:
            raise click.BadParameter("must be at least 10")
        return value

    @click.command()
    @click.option("--n", type=int, prompt=True, callback=cb, max_prompt_attempts=2)
    def cli(n):
        click.echo(f"GOT:{n!r}")

    result = CliRunner().invoke(cli, [], input="1\n2\n50\n")
    assert result.exit_code == 2
    assert "must be at least 10" in result.output
    assert (
        "Error: Invalid value for '--n': Too many invalid attempts (2)."
        in result.output
    )
    assert "GOT:" not in result.output

    result = CliRunner().invoke(cli, [], input="1\n50\n")
    assert result.exit_code == 0
    assert "GOT:50" in result.output

    def proc(value):
        raise click.UsageError("nope")

    @click.command()
    def plain():
        try:
            click.prompt("X", value_proc=proc, max_prompt_attempts=2)
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    result = CliRunner().invoke(plain, [], input="a\nb\nc\n")
    assert result.output.count("Error: nope") == 2
    assert "ABORT:Too many invalid attempts (2)." in result.output


def test_invalid_limit_values_raise_value_error():
    @click.command()
    def cli():
        for bad in (0, -1, -5):
            try:
                click.prompt("Distinctive question", max_prompt_attempts=bad)
            except ValueError:
                click.echo(f"VE:{bad}")

    result = CliRunner().invoke(cli, [], input="hello\nhello\nhello\n")
    assert result.exit_code == 0
    assert "VE:0" in result.output
    assert "VE:-1" in result.output
    assert "VE:-5" in result.output
    assert "Distinctive question" not in result.output

    for bad in (0, -3):
        with pytest.raises(ValueError):
            click.Option(["--x"], prompt=True, max_prompt_attempts=bad)
        with pytest.raises(ValueError):

            @click.command()
            @click.option("--x", prompt=True, max_prompt_attempts=bad)
            def c(x):
                pass

    # None and positive integers are accepted.
    assert click.Option(["--x"], max_prompt_attempts=None).max_prompt_attempts is None
    assert click.Option(["--x"], max_prompt_attempts=1).max_prompt_attempts == 1


def test_attribute_and_non_prompting_option_unaffected():
    opt = click.Option(["--count"], type=int, prompt=True, max_prompt_attempts=4)
    assert opt.max_prompt_attempts == 4
    assert click.Option(["--y"]).max_prompt_attempts is None

    @click.command()
    @click.option("--count", type=int, default=3, max_prompt_attempts=2)
    def cli(count):
        click.echo(f"GOT:{count!r}")

    assert cli.params[0].max_prompt_attempts == 2

    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 0
    assert "GOT:3" in result.output

    result = CliRunner().invoke(cli, ["--count", "9"])
    assert result.exit_code == 0
    assert "GOT:9" in result.output

    result = CliRunner().invoke(cli, ["--count", "zz"])
    assert result.exit_code == 2
    assert "Too many invalid attempts" not in result.output


def test_boolean_flag_prompt_not_limited():
    @click.command()
    @click.option("--yes/--no", "flag", prompt=True, max_prompt_attempts=1)
    def cli(flag):
        click.echo(f"GOT:{flag!r}")

    result = CliRunner().invoke(cli, [], input="maybe\nperhaps\ny\n")
    assert result.exit_code == 0
    assert "GOT:True" in result.output
    assert "Too many invalid attempts" not in result.output


def test_abort_before_limit_and_hidden_input_masked():
    @click.command()
    def cli():
        try:
            click.prompt("Age", type=int, max_prompt_attempts=3)
        except click.Abort as e:
            click.echo(f"ABORT:[{e}]")

    # End of input after one failure: plain Abort, not the limit message.
    result = CliRunner().invoke(cli, [], input="x\n")
    assert "Error: 'x' is not a valid integer." in result.output
    assert "ABORT:[" in result.output
    assert "Too many invalid attempts" not in result.output

    @click.command()
    def hidden():
        try:
            click.prompt("Pin", type=int, hide_input=True, max_prompt_attempts=2)
        except click.Abort as e:
            click.echo(f"ABORT:{e}")

    result = CliRunner().invoke(hidden, [], input="secretabc\nsecretdef\n")
    assert "secretabc" not in result.output
    assert "secretdef" not in result.output
    assert result.output.count("Error:") == 2
    assert "ABORT:Too many invalid attempts (2)." in result.output
