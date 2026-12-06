import datetime

import pytest

import click
from click.testing import CliRunner


td = datetime.timedelta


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

    assert _convert_error(-5) == "Duration cannot be negative: -5."
    assert _convert_error(-1.5) == "Duration cannot be negative: -1.5."

    assert _convert_error(True) == "True is not a valid duration."
    assert _convert_error(False) == "False is not a valid duration."
    assert _convert_error([1]) == "[1] is not a valid duration."

    # Calling with None returns None.
    assert d(None) is None


def test_empty_negative_and_malformed_messages():
    assert _convert_error("") == "Duration cannot be empty."
    assert _convert_error("   ") == "Duration cannot be empty."

    for raw in ["-5", "-5s", "-1h30m", "  -5 ", "-abc", "-"]:
        assert _convert_error(raw) == f"Duration cannot be negative: {raw!r}.", raw

    for raw in ["abc", "h", "1h 30m", "1h30", "1.s", "1h-5m", ".5s", "+1s", " abc "]:
        assert _convert_error(raw) == f"{raw!r} is not a valid duration.", raw

    # Listed as invalid numbers; the exact message is not pinned down here.
    with pytest.raises(click.BadParameter):
        click.Duration().convert("1e3s", None, None)


def test_unknown_repeated_and_order_messages():
    suffix = ". Valid units are: w, d, h, m, s, ms."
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
        assert (
            _convert_error(raw)
            == f"Unknown duration unit {unit!r} in {raw!r}{suffix}"
        ), raw

    assert (
        _convert_error("1h2h")
        == "Duration unit 'h' appears more than once in '1h2h'."
    )
    assert (
        _convert_error("1m1s1m")
        == "Duration unit 'm' appears more than once in '1m1s1m'."
    )

    order = "Duration units must be in descending order (w, d, h, m, s, ms): {!r}."
    for raw in ["30m1h", "1m1h1m", "1ms1s", "1s1m", "1d1w"]:
        assert _convert_error(raw) == order.format(raw), raw


def test_command_line_usage_errors_for_option_and_argument():
    @click.command()
    @click.option("--timeout", type=click.Duration(), default="30s")
    def cli(timeout):
        click.echo(repr(timeout))

    runner = CliRunner()
    result = runner.invoke(cli, ["--timeout", "30m1h"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert (
        "Error: Invalid value for '--timeout': Duration units must be in "
        "descending order (w, d, h, m, s, ms): '30m1h'." in result.output
    )

    result = runner.invoke(cli, ["--timeout", "5x"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--timeout': Unknown duration unit 'x' in "
        "'5x'. Valid units are: w, d, h, m, s, ms." in result.output
    )

    result = runner.invoke(cli, ["--timeout", ""])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--timeout': Duration cannot be empty."
        in result.output
    )

    @click.command()
    @click.argument("arg", type=click.Duration())
    def cmd(arg):
        click.echo(repr(arg))

    result = runner.invoke(cmd, ["--", "-5s"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for 'ARG': Duration cannot be negative: '-5s'."
        in result.output
    )

    result = runner.invoke(cmd, ["1h30"])
    assert result.exit_code == 2
    assert "Error: Invalid value for 'ARG': '1h30' is not a valid duration." in (
        result.output
    )

    result = runner.invoke(cmd, ["1h2h"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for 'ARG': Duration unit 'h' appears more than "
        "once in '1h2h'." in result.output
    )

    result = runner.invoke(cmd, ["2d"])
    assert result.exit_code == 0
    assert repr(td(days=2)) in result.output


def test_help_metavar_and_override():
    @click.command()
    @click.option("--timeout", type=click.Duration())
    @click.option("--other", type=click.Duration(), metavar="TIME")
    @click.argument("arg", type=click.Duration())
    def cli(timeout, other, arg):
        pass

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--timeout DURATION" in result.output
    assert "--other TIME" in result.output
    assert "Usage: cli [OPTIONS] DURATION" in result.output

    @click.command()
    @click.argument("arg", type=click.Duration(), metavar="SPAN")
    def cli2(arg):
        pass

    result = CliRunner().invoke(cli2, ["--help"])
    assert result.exit_code == 0
    assert "Usage: cli2 [OPTIONS] SPAN" in result.output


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

    seen = []
    cli = _make_option_cli(seen, default="5x")
    result = CliRunner().invoke(cli, [])
    assert result.exit_code == 2
    assert (
        "Unknown duration unit 'x' in '5x'. Valid units are: w, d, h, m, s, ms."
        in result.output
    )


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

    result = runner.invoke(cli, [], env={"APP_TIMEOUT": "30m1h"})
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--timeout': Duration units must be in "
        "descending order (w, d, h, m, s, ms): '30m1h'." in result.output
    )


def test_multiple_nargs_and_tuple_types():
    seen = {}

    @click.command()
    @click.option("--every", type=click.Duration(), multiple=True)
    @click.option("--window", type=click.Duration(), nargs=2)
    @click.option("--mixed", type=(click.Duration(), int))
    @click.option(
        "--span", type=click.Tuple([click.Duration(), click.Duration()])
    )
    def cli(every, window, mixed, span):
        seen.update(every=every, window=window, mixed=mixed, span=span)

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "--every", "1h",
            "--every", "90",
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

    result = runner.invoke(cli, ["--every", "1h", "--every", "1m1h1m"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--every': Duration units must be in "
        "descending order (w, d, h, m, s, ms): '1m1h1m'." in result.output
    )


def test_prompts_with_duration_type():
    seen = []

    @click.command()
    def cli():
        value = click.prompt("Timeout", type=click.Duration())
        seen.append(value)
        click.echo(repr(value))

    runner = CliRunner()
    result = runner.invoke(cli, input="-5\n1h30m\n")
    assert result.exit_code == 0, result.output
    assert "Duration cannot be negative: '-5'." in result.output
    assert seen == [td(hours=1, minutes=30)]

    seen2 = []

    @click.command()
    @click.option("--timeout", type=click.Duration(), prompt=True)
    def cli2(timeout):
        seen2.append(timeout)

    result = runner.invoke(cli2, input="5min\n2w\n")
    assert result.exit_code == 0, result.output
    assert (
        "Unknown duration unit 'min' in '5min'. Valid units are: w, d, h, m, s, ms."
        in result.output
    )
    assert seen2 == [td(weeks=2)]
