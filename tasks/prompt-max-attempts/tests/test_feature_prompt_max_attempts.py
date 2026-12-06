import pytest

import click
from click.testing import CliRunner


def test_option_limit_reached_in_standalone_mode():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=2)
    def cli(count):
        return count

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
    assert result.output.count("is not a valid integer.") == 2
    assert result.output.count("Count:") == 2


def test_option_limit_propagates_bad_parameter_without_standalone():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=2)
    def cli(count):
        return count

    result = CliRunner().invoke(cli, [], input="a\nb\n", standalone_mode=False)
    exc = result.exception
    assert isinstance(exc, click.BadParameter)
    assert str(exc) == "Too many invalid attempts (2)."
    assert exc.param is not None
    assert exc.param.name == "count"
    assert exc.param.get_error_hint(exc.ctx) == "'--count'"


def test_plain_prompt_limit_raises_abort_and_standalone_aborts():
    @click.command()
    def catching():
        try:
            click.prompt("Age", type=int, max_prompt_attempts=3)
        except click.Abort as e:
            return str(e)
        return None

    result = CliRunner().invoke(
        catching, [], input="x\ny\nz\nw\n", standalone_mode=False
    )
    assert result.exception is None
    assert "Error: 'x' is not a valid integer." in result.output
    assert "Error: 'y' is not a valid integer." in result.output
    assert "Error: 'z' is not a valid integer." in result.output
    assert result.output.count("is not a valid integer.") == 3
    assert result.return_value == "Too many invalid attempts (3)."

    @click.command()
    def cli():
        click.prompt("Age", type=int, max_prompt_attempts=3)

    result = CliRunner().invoke(cli, [], input="x\ny\nz\n")
    assert result.exit_code == 1
    assert "Error: 'z' is not a valid integer." in result.output
    assert "Aborted!" in result.output


def test_valid_value_within_limit_is_returned():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=3)
    def cli(count):
        return count

    result = CliRunner().invoke(cli, [], input="a\nb\n7\n", standalone_mode=False)
    assert result.exception is None
    assert "Error: 'a' is not a valid integer." in result.output
    assert "Error: 'b' is not a valid integer." in result.output
    assert result.return_value == 7

    @click.command()
    def plain():
        return click.prompt("Age", type=int, max_prompt_attempts=1)

    result = CliRunner().invoke(plain, [], input="42\n", standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 42


def test_default_none_keeps_unlimited_retries():
    @click.command()
    @click.option("--count", type=int, prompt=True)
    def cli(count):
        return count

    assert cli.params[0].max_prompt_attempts is None

    @click.command()
    def plain():
        return click.prompt("Age", type=int, max_prompt_attempts=None)

    bad = "".join(f"bad{i}\n" for i in range(10))
    result = CliRunner().invoke(plain, [], input=bad + "5\n", standalone_mode=False)
    assert result.exception is None
    assert result.output.count("is not a valid integer.") == 10
    assert result.return_value == 5

    result = CliRunner().invoke(cli, [], input=bad + "6\n", standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 6


def test_confirmation_mismatch_counts_and_shares_counter():
    @click.command()
    def ok():
        return click.prompt(
            "Password", confirmation_prompt=True, max_prompt_attempts=2
        )

    result = CliRunner().invoke(ok, [], input="a\nb\nc\nc\n", standalone_mode=False)
    assert result.exception is None
    assert result.output.count("Error: The two entered values do not match.") == 1
    assert result.return_value == "c"

    @click.command()
    def mixed():
        try:
            click.prompt(
                "Num", type=int, confirmation_prompt=True, max_prompt_attempts=2
            )
        except click.Abort as e:
            return str(e)
        return None

    # 1 mismatch + 1 conversion failure = 2 failed attempts.
    result = CliRunner().invoke(
        mixed, [], input="1\n2\nx\n3\n3\n", standalone_mode=False
    )
    assert "Error: The two entered values do not match." in result.output
    assert "Error: 'x' is not a valid integer." in result.output
    assert result.return_value == "Too many invalid attempts (2)."

    @click.command()
    @click.option(
        "--count",
        type=int,
        prompt=True,
        confirmation_prompt=True,
        max_prompt_attempts=1,
    )
    def opt(count):
        return count

    result = CliRunner().invoke(opt, [], input="1\n2\n1\n1\n")
    assert result.exit_code == 2
    assert "Error: The two entered values do not match." in result.output
    assert "Too many invalid attempts (1)." in result.output

    result = CliRunner().invoke(
        opt, [], input="1\n2\n1\n1\n", standalone_mode=False
    )
    exc = result.exception
    assert isinstance(exc, click.BadParameter)
    assert str(exc) == "Too many invalid attempts (1)."
    assert exc.param.get_error_hint(exc.ctx) == "'--count'"


def test_empty_input_not_counted_but_invalid_default_is():
    @click.command()
    def cli():
        try:
            return click.prompt("Age", type=int, max_prompt_attempts=1)
        except click.Abort as e:
            return str(e)

    result = CliRunner().invoke(cli, [], input="\n\n\n5\n", standalone_mode=False)
    assert result.return_value == 5

    result = CliRunner().invoke(cli, [], input="\n\nx\n5\n", standalone_mode=False)
    assert result.return_value == "Too many invalid attempts (1)."

    @click.command()
    def dflt():
        try:
            return click.prompt(
                "Age", type=int, default="abc", max_prompt_attempts=1
            )
        except click.Abort as e:
            return str(e)

    result = CliRunner().invoke(dflt, [], input="\n5\n", standalone_mode=False)
    assert "Error: 'abc' is not a valid integer." in result.output
    assert result.return_value == "Too many invalid attempts (1)."


def test_callback_and_value_proc_failures_count():
    def cb(ctx, param, value):
        if value < 10:
            raise click.BadParameter("too small")
        return value

    @click.command()
    @click.option(
        "--count", type=int, prompt=True, callback=cb, max_prompt_attempts=2
    )
    def cli(count):
        return count

    result = CliRunner().invoke(cli, [], input="1\n2\n50\n")
    assert result.exit_code == 2
    # Two per-attempt error lines plus the final usage error line.
    assert result.output.count("Error:") == 3
    assert (
        "Error: Invalid value for '--count': Too many invalid attempts (2)."
        in result.output
    )

    result = CliRunner().invoke(cli, [], input="1\n50\n", standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 50

    def proc(value):
        raise click.UsageError("rejected")

    @click.command()
    def plain():
        try:
            click.prompt("X", value_proc=proc, max_prompt_attempts=2)
        except click.Abort as e:
            return str(e)
        return None

    result = CliRunner().invoke(plain, [], input="a\nb\nc\n", standalone_mode=False)
    assert result.output.count("Error:") == 2
    assert result.return_value == "Too many invalid attempts (2)."


def test_invalid_limit_values_raise_value_error():
    caught = []

    @click.command()
    def cli():
        for bad in (0, -1, -5):
            try:
                click.prompt("Question", max_prompt_attempts=bad)
            except ValueError:
                caught.append(bad)

    result = CliRunner().invoke(cli, [], input="hello\nhello\nhello\n")
    assert result.exit_code == 0
    assert caught == [0, -1, -5]
    # No prompt was shown.
    assert result.output == ""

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
        return count

    assert cli.params[0].max_prompt_attempts == 2

    result = CliRunner().invoke(cli, [], standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 3

    result = CliRunner().invoke(cli, ["--count", "9"], standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 9

    result = CliRunner().invoke(cli, ["--count", "zz"])
    assert result.exit_code == 2
    assert "Too many invalid attempts" not in result.output


def test_boolean_flag_prompt_not_limited():
    @click.command()
    @click.option("--yes/--no", "flag", prompt=True, max_prompt_attempts=1)
    def cli(flag):
        return flag

    result = CliRunner().invoke(
        cli, [], input="maybe\nperhaps\ny\n", standalone_mode=False
    )
    assert result.exception is None
    assert result.return_value is True
    assert "Too many invalid attempts" not in result.output


def test_abort_before_limit_and_hidden_input_masked():
    @click.command()
    def cli():
        try:
            click.prompt("Age", type=int, max_prompt_attempts=3)
        except click.Abort as e:
            return e
        return None

    # End of input after one failure: plain Abort, not the limit message.
    result = CliRunner().invoke(cli, [], input="x\n", standalone_mode=False)
    assert "Error: 'x' is not a valid integer." in result.output
    assert isinstance(result.return_value, click.Abort)
    assert "Too many invalid attempts" not in str(result.return_value)
    assert "Too many invalid attempts" not in result.output

    @click.command()
    def hidden():
        try:
            click.prompt("Pin", type=int, hide_input=True, max_prompt_attempts=2)
        except click.Abort as e:
            return str(e)
        return None

    first_secret = "secretabc"
    second_secret = "secretdef"
    result = CliRunner().invoke(
        hidden,
        [],
        input=f"{first_secret}\n{second_secret}\n",
        standalone_mode=False,
    )
    assert first_secret not in result.output
    assert second_secret not in result.output
    assert result.output.count("Error:") == 2
    assert result.return_value == "Too many invalid attempts (2)."


def test_option_prompt_errors_go_to_stdout_with_limit():
    @click.command()
    @click.option("--count", type=int, prompt=True, max_prompt_attempts=3)
    def cli(count):
        return count

    result = CliRunner().invoke(cli, [], input="a\n4\n", standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 4
    assert "Error: 'a' is not a valid integer." in result.stdout
    assert "Error: 'a' is not a valid integer." not in result.stderr
    assert "Count:" in result.stdout
    assert "Count:" not in result.stderr
