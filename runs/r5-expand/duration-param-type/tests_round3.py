import datetime

import pytest

import click
from click.testing import CliRunner


td = datetime.timedelta

# Message templates, copied verbatim from the specification.
EMPTY = "Duration cannot be empty."
NEGATIVE = "Duration cannot be negative: {value!r}."
INVALID = "{value!r} is not a valid duration."
UNKNOWN = (
    "Unknown duration unit {unit!r} in {value!r}. Valid units are: w, d, h, m, s, ms."
)
REPEATED = "Duration unit {unit!r} appears more than once in {value!r}."
ORDER = "Duration units must be in descending order (w, d, h, m, s, ms): {value!r}."


def _cli_error(param, message):
    return f"Error: Invalid value for {param!r}: {message}"


def _assert_arg_error(output, message):
    # The argument's display name in the error follows click's usual
    # convention; only the prefix and the exact message are pinned.
    lines = [line for line in output.splitlines() if line.startswith("Error:")]
    assert lines, output
    line = lines[-1]
    assert line.startswith("Error: Invalid value for '"), output
    assert line.endswith("': " + message), output


def _make_option_cli(seen, **kwargs):
    @click.command()
    @click.option("--timeout", type=click.Duration(), **kwargs)
    def cli(timeout):
        seen.append(timeout)
        click.echo(repr(timeout))

    return cli


def _invoke_value(value):
    seen = []
    cli = _make_option_cli(seen)
    result = CliRunner().invoke(cli, ["--timeout", value])
    assert result.exit_code == 0, result.output
    assert len(seen) == 1
    assert isinstance(seen[0], datetime.timedelta)
    return seen[0]


def _convert_error(value):
    with pytest.raises(click.BadParameter) as exc_info:
        click.Duration().convert(value, None, None)
    return exc_info.value.message


def test_option_parses_units_compounds_fractions_and_bare_numbers():
    cases = {
        "1h30m": td(hours=1, minutes=30),
        "45s": td(seconds=45),
        "2w": td(weeks=2),
        "3d": td(days=3),
        "5ms": td(milliseconds=5),
        "1w2d3h4m5s6ms": td(
            weeks=1, days=2, hours=3, minutes=4, seconds=5, milliseconds=6
        ),
        "1d5s": td(days=1, seconds=5),
        "1s5ms": td(seconds=1, milliseconds=5),
        "1.5h": td(minutes=90),
        "0.25s": td(milliseconds=250),
        "0.5ms": td(microseconds=500),
        "90": td(seconds=90),
        "2.5": td(seconds=2.5),
        "0": td(0),
        "0s": td(0),
        "0h0m": td(0),
        "  1h30m  ": td(hours=1, minutes=30),
        "\t45s\n": td(seconds=45),
    }
    for raw, expected in cases.items():
        assert _invoke_value(raw) == expected, raw

    # Output matches the documented example.
    seen = []
    cli = _make_option_cli(seen, default="30s")
    result = CliRunner().invoke(cli, ["--timeout", "1h30m"])
    assert result.exit_code == 0
    assert "datetime.timedelta(seconds=5400)" in result.output
    result = CliRunner().invoke(cli, ["--timeout", "90"])
    assert result.exit_code == 0
    assert "datetime.timedelta(seconds=90)" in result.output


def test_direct_convert_non_string_inputs():
    d = click.Duration()

    original = td(hours=2)
    assert d.convert(original, None, None) is original
    negative = td(seconds=-5)
    assert d.convert(negative, None, None) is negative

    result = d.convert(90, None, None)
    assert isinstance(result, datetime.timedelta)
    assert result == td(seconds=90)
    result = d.convert(2.5, None, None)
    assert isinstance(result, datetime.timedelta)
    assert result == td(seconds=2.5)
    assert d.convert(0, None, None) == td(0)

    for value in [-5, -1.5]:
        assert _convert_error(value) == NEGATIVE.format(value=value), value

    for value in [True, False, [1]]:
        assert _convert_error(value) == INVALID.format(value=value), value

    # Calling with None returns None.
    assert d(None) is None


def test_empty_negative_and_malformed_messages():
    for raw in ["", "   "]:
        assert _convert_error(raw) == EMPTY, raw

    for raw in ["-5", "-5s", "-1h30m", "  -5 ", "-abc", "-"]:
        assert _convert_error(raw) == NEGATIVE.format(value=raw), raw

    for raw in ["abc", "h", "1h 30m", "1h30", "1.s", "1h-5m", ".5s", "+1s", " abc "]:
        assert _convert_error(raw) == INVALID.format(value=raw), raw

    # Listed as invalid numbers; the exact message is not pinned down here.
    exponent = "1e3s"
    with pytest.raises(click.BadParameter):
        click.Duration().convert(exponent, None, None)


def test_unknown_repeated_and_order_messages():
    for raw, unit in [
        ("5x", "x"),
        ("1H", "H"),
        ("5min", "min"),
        ("10sec", "sec"),
        ("1x2y", "x"),
        ("1h2y3x", "y"),
        ("5m1H", "H"),
        ("1x1x", "x"),
        ("30m1x", "x"),
    ]:
        assert _convert_error(raw) == UNKNOWN.format(unit=unit, value=raw), raw

    for raw, unit in [("1h2h", "h"), ("1m1s1m", "m")]:
        assert _convert_error(raw) == REPEATED.format(unit=unit, value=raw), raw

    for raw in ["30m1h", "1m1h1m", "1ms1s", "1s1m", "1d1w"]:
        assert _convert_error(raw) == ORDER.format(value=raw), raw


def test_command_line_usage_errors_for_option_and_argument():
    @click.command()
    @click.option("--timeout", type=click.Duration(), default="30s")
    def cli(timeout):
        click.echo(repr(timeout))

    runner = CliRunner()
    opt = "--timeout"

    value = "30m1h"
    result = runner.invoke(cli, [opt, value])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert _cli_error(opt, ORDER.format(value=value)) in result.output

    value = "5x"
    result = runner.invoke(cli, [opt, value])
    assert result.exit_code == 2
    assert _cli_error(opt, UNKNOWN.format(unit="x", value=value)) in result.output

    value = ""
    result = runner.invoke(cli, [opt, value])
    assert result.exit_code == 2
    assert _cli_error(opt, EMPTY) in result.output

    @click.command("cli")
    @click.argument("arg", type=click.Duration())
    def arg_cli(arg):
        click.echo(repr(arg))

    value = "-5s"
    result = runner.invoke(arg_cli, ["--", value])
    assert result.exit_code == 2
    assert "Try 'cli --help' for help." in result.output
    _assert_arg_error(result.output, NEGATIVE.format(value=value))

    value = "1h30"
    result = runner.invoke(arg_cli, [value])
    assert result.exit_code == 2
    _assert_arg_error(result.output, INVALID.format(value=value))

    value = "1h2h"
    result = runner.invoke(arg_cli, [value])
    assert result.exit_code == 2
    _assert_arg_error(result.output, REPEATED.format(unit="h", value=value))

    result = runner.invoke(arg_cli, ["2d"])
    assert result.exit_code == 0
    assert repr(td(days=2)) in result.output


def _usage_line(output):
    for line in output.splitlines():
        if line.startswith("Usage:"):
            return line
    raise AssertionError(output)


def test_help_metavar_and_override():
    @click.command()
    @click.option("--timeout", type=click.Duration())
    @click.argument("arg", type=click.Duration())
    def cli(timeout, arg):
        pass

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--timeout DURATION" in result.output
    assert _usage_line(result.output).split()[-1] == "DURATION"

    custom = "SPAN"

    @click.command()
    @click.option("--timeout", type=click.Duration(), metavar=custom)
    @click.argument("arg", type=click.Duration(), metavar=custom)
    def cli2(timeout, arg):
        pass

    result = CliRunner().invoke(cli2, ["--help"])
    assert result.exit_code == 0
    timeout_lines = [
        line for line in result.output.splitlines() if "--timeout" in line
    ]
    assert timeout_lines
    assert custom in timeout_lines[0]
    assert "DURATION" not in result.output
    assert _usage_line(result.output).split()[-1] == custom


def test_name_repr_info_dict_and_import_paths():
    d = click.Duration()
    assert isinstance(d, click.ParamType)
    assert d.name == "duration"
    assert repr(d) == "DURATION"
    assert d.to_info_dict() == {"param_type": "Duration", "name": "duration"}
    assert click.types.Duration is click.Duration

    @click.command()
    @click.option("--timeout", type=click.Duration())
    def cli(timeout):
        pass

    with click.Context(cli) as ctx:
        param = cli.params[0]
        assert d.get_metavar(param, ctx) == "DURATION"


def test_defaults_string_timedelta_and_none():
    seen = []
    cli = _make_option_cli(seen, default="5m")
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 0
    assert seen == [td(minutes=5)]

    seen = []
    cli = _make_option_cli(seen, default=td(hours=3))
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 0
    assert seen == [td(hours=3)]
    assert isinstance(seen[0], datetime.timedelta)

    seen = []
    cli = _make_option_cli(seen)
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 0
    assert seen == [None]

    bad = "5x"
    seen = []
    cli = _make_option_cli(seen, default=bad)
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 2
    assert UNKNOWN.format(unit="x", value=bad) in result.output


def test_environment_variables_single_multiple_and_nargs():
    seen = {}

    @click.command()
    @click.option("--timeout", type=click.Duration(), envvar="APP_TIMEOUT")
    @click.option(
        "--interval", type=click.Duration(), envvar="APP_INTERVALS", multiple=True
    )
    @click.option("--pair", type=click.Duration(), envvar="APP_PAIR", nargs=2)
    def cli(timeout, interval, pair):
        seen["timeout"] = timeout
        seen["interval"] = interval
        seen["pair"] = pair

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [],
        env={
            "APP_TIMEOUT": "1h30m",
            "APP_INTERVALS": "1h  30m\t5s",
            "APP_PAIR": "1d 2s",
        },
    )
    assert result.exit_code == 0, result.output
    assert seen["timeout"] == td(hours=1, minutes=30)
    assert tuple(seen["interval"]) == (td(hours=1), td(minutes=30), td(seconds=5))
    assert tuple(seen["pair"]) == (td(days=1), td(seconds=2))

    bad = "30m1h"
    result = runner.invoke(cli, [], env={"APP_TIMEOUT": bad})
    assert result.exit_code == 2
    assert _cli_error("--timeout", ORDER.format(value=bad)) in result.output


def test_multiple_nargs_and_tuple_types():
    seen = {}

    @click.command()
    @click.option("--timeout", type=click.Duration(), multiple=True)
    @click.option("--window", type=click.Duration(), nargs=2)
    @click.option("--mixed", type=(click.Duration(), int))
    @click.option(
        "--span", type=click.Tuple([click.Duration(), click.Duration()])
    )
    def cli(timeout, window, mixed, span):
        seen.update(every=timeout, window=window, mixed=mixed, span=span)

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--timeout", "1h",
            "--timeout", "90",
            "--window", "1w", "0.5ms",
            "--mixed", "2d", "3",
            "--span", "1m", "1s",
        ],
    )
    assert result.exit_code == 0, result.output
    assert tuple(seen["every"]) == (td(hours=1), td(seconds=90))
    assert tuple(seen["window"]) == (td(weeks=1), td(microseconds=500))
    assert tuple(seen["mixed"]) == (td(days=2), 3)
    assert tuple(seen["span"]) == (td(minutes=1), td(seconds=1))

    bad = "1m1h1m"
    result = runner.invoke(cli, ["--timeout", "1h", "--timeout", bad])
    assert result.exit_code == 2
    assert _cli_error("--timeout", ORDER.format(value=bad)) in result.output


def test_prompts_with_duration_type():
    seen = []

    @click.command()
    def cli():
        value = click.prompt("Timeout", type=click.Duration())
        seen.append(value)
        click.echo(repr(value))

    runner = CliRunner()
    bad = "-5"
    result = runner.invoke(cli, input=f"{bad}\n1h30m\n")
    assert result.exit_code == 0, result.output
    assert NEGATIVE.format(value=bad) in result.output
    assert seen == [td(hours=1, minutes=30)]

    seen2 = []

    @click.command()
    @click.option("--timeout", type=click.Duration(), prompt=True)
    def cli2(timeout):
        seen2.append(timeout)

    bad = "5min"
    result = runner.invoke(cli2, input=f"{bad}\n2w\n")
    assert result.exit_code == 0, result.output
    assert UNKNOWN.format(unit="min", value=bad) in result.output
    assert seen2 == [td(weeks=2)]
