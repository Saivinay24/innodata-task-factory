import pytest

import click
from click.testing import CliRunner


MSG_TAIL = "is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB."


def _msg(value):
    return f"{value!r} {MSG_TAIL}"


def _size_cli():
    @click.command()
    @click.option("--size", type=click.ByteSize(), default="1MB")
    def cli(size):
        click.echo(repr(size))

    return cli


def test_type_identity_name_info_dict_and_import_paths():
    t = click.ByteSize()
    assert isinstance(t, click.ParamType)
    assert click.types.ByteSize is click.ByteSize
    assert t.name == "bytesize"
    assert t.to_info_dict() == {"param_type": "ByteSize", "name": "bytesize"}
    # Existing inference is unchanged.
    assert click.types.convert_type(int) is click.INT
    assert click.types.convert_type(str) is click.STRING


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1024", 1024),
        ("0", 0),
        ("1B", 1),
        ("b", None),  # placeholder replaced below; never used
    ][:3]
    + [
        ("5b", 5),
        ("1KB", 1000),
        ("1kb", 1000),
        ("1Kb", 1000),
        ("1kB", 1000),
        ("2MB", 2 * 1000**2),
        ("3GB", 3 * 1000**3),
        ("4TB", 4 * 1000**4),
        ("1KiB", 1024),
        ("1kib", 1024),
        ("1KIB", 1024),
        ("2MiB", 2 * 1024**2),
        ("3GiB", 3 * 1024**3),
        ("4TiB", 4 * 1024**4),
        ("10 MB", 10 * 1000**2),
        ("10\tMB", 10 * 1000**2),
        ("10MB", 10 * 1000**2),
        ("  10MB  ", 10 * 1000**2),
        ("1.5KB", 1500),
        ("1.5KiB", 1536),
        ("0.29KB", 290),
        ("1.0005KB", 1000),
        ("0.5", 0),
        ("1.9B", 1),
        ("0.25KiB", 256),
        ("1000000TiB", 1000000 * 1024**4),
    ],
)
def test_direct_conversion_values(value, expected):
    result = click.ByteSize().convert(value, None, None)
    assert type(result) is int
    assert result == expected
    # Callable like any other param type.
    called = click.ByteSize()(value)
    assert type(called) is int
    assert called == expected


def test_non_string_input():
    t = click.ByteSize()
    assert t.convert(0, None, None) == 0
    r = t.convert(4096, None, None)
    assert type(r) is int and r == 4096
    assert t(None) is None

    with pytest.raises(click.BadParameter) as exc_info:
        t.convert(-5, None, None)
    assert exc_info.value.message == (
        "-5 is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB."
    )


@pytest.mark.parametrize(
    "value",
    [
        "-5MB",
        "-1",
        "+5MB",
        "10XB",
        "10K",
        "10M",
        "10KiB/s",
        "10bytes",
        "10kbit",
        ".5KB",
        "5.KB",
        "5.",
        "1e3",
        "1_000",
        "1,000",
        "",
        "   ",
        "MB",
        "ten MB",
        "10 MB extra",
        "10PB",
        "10PiB",
        "1.2.3KB",
        "  10XB ",
    ],
)
def test_invalid_strings_raise_bad_parameter_with_exact_message(value):
    with pytest.raises(click.BadParameter) as exc_info:
        click.ByteSize().convert(value, None, None)
    assert exc_info.value.message == _msg(value)


def test_exact_message_examples():
    t = click.ByteSize()
    expected = {
        "10XB": "'10XB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.",
        "-5MB": "'-5MB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.",
        "": "'' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB.",
    }
    for value, message in expected.items():
        with pytest.raises(click.BadParameter) as exc_info:
            t.convert(value, None, None)
        assert exc_info.value.message == message


def test_cli_valid_values_and_default():
    cli = _size_cli()
    runner = CliRunner()

    result = runner.invoke(cli, ["--size", "1.5GiB"])
    assert result.exit_code == 0, result.output
    assert result.output == "1610612736\n"

    result = runner.invoke(cli, ["--size", "10 kb"])
    assert result.exit_code == 0, result.output
    assert result.output == "10000\n"

    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert result.output == "1000000\n"

    @click.command()
    @click.option("--size", type=click.ByteSize(), default=2048)
    def cli2(size):
        click.echo(repr(size))

    result = runner.invoke(cli2, [])
    assert result.exit_code == 0, result.output
    assert result.output == "2048\n"


def test_cli_unknown_unit_and_negative_are_usage_errors():
    cli = _size_cli()
    runner = CliRunner()

    result = runner.invoke(cli, ["--size", "10XB"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert "Try 'cli --help' for help." in result.output
    assert (
        "Error: Invalid value for '--size': '10XB' is not a valid size. "
        "Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB." in result.output
    )

    result = runner.invoke(cli, ["--size=-1KB"])
    assert result.exit_code == 2
    assert "Usage: cli [OPTIONS]" in result.output
    assert (
        "Error: Invalid value for '--size': '-1KB' is not a valid size. "
        "Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB." in result.output
    )


def test_argument_usage_metavar_and_error():
    @click.command()
    @click.argument("limit", type=click.ByteSize())
    def cli(limit):
        click.echo(repr(limit))

    runner = CliRunner()
    result = runner.invoke(cli, ["2MiB"])
    assert result.exit_code == 0, result.output
    assert result.output == f"{2 * 1024**2}\n"

    result = runner.invoke(cli, ["MB"])
    assert result.exit_code == 2
    assert "LIMIT" in result.output
    assert (
        "Error: Invalid value for 'LIMIT': 'MB' is not a valid size. "
        "Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB." in result.output
    )

    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "LIMIT" in result.output


def test_help_shows_size_metavar():
    cli = _size_cli()
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--size SIZE" in result.output

    ctx = click.Context(cli)
    param = cli.params[0]
    assert click.ByteSize().get_metavar(param, ctx) == "SIZE"


def test_envvar_and_auto_envvar():
    @click.command()
    @click.option("--size", type=click.ByteSize(), envvar="MY_SIZE")
    def cli(size):
        click.echo(repr(size))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"MY_SIZE": "1KiB"})
    assert result.exit_code == 0, result.output
    assert result.output == "1024\n"

    result = runner.invoke(cli, [], env={"MY_SIZE": "1QB"})
    assert result.exit_code == 2
    assert (
        "'1QB' is not a valid size. Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB."
        in result.output
    )

    @click.command()
    @click.option("--limit", type=click.ByteSize())
    def cli2(limit):
        click.echo(repr(limit))

    result = runner.invoke(
        cli2, [], env={"APP_LIMIT": "3 KB"}, auto_envvar_prefix="APP"
    )
    assert result.exit_code == 0, result.output
    assert result.output == "3000\n"


def test_multiple_and_nargs_convert_each_item():
    @click.command()
    @click.option("--size", type=click.ByteSize(), multiple=True)
    @click.option("--pair", type=click.ByteSize(), nargs=2)
    def cli(size, pair):
        click.echo(repr(tuple(size)))
        click.echo(repr(pair))

    runner = CliRunner()
    result = runner.invoke(
        cli, ["--size", "1KB", "--size", "1KiB", "--size", "7", "--pair", "1MB", "2B"]
    )
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == repr((1000, 1024, 7))
    assert lines[1] == repr((1000000, 2))

    result = runner.invoke(cli, ["--size", "1KB", "--size", "1K"])
    assert result.exit_code == 2
    assert (
        "Error: Invalid value for '--size': '1K' is not a valid size. "
        "Accepted units: B, KB, MB, GB, TB, KiB, MiB, GiB, TiB." in result.output
    )


def test_prompt_converts_input():
    @click.command()
    @click.option("--size", type=click.ByteSize(), prompt=True)
    def cli(size):
        click.echo(f"got={size!r}")

    runner = CliRunner()
    result = runner.invoke(cli, [], input="2 KiB\n")
    assert result.exit_code == 0, result.output
    assert "got=2048" in result.output

    # Direct prompt-style conversion with ctx/param None.
    assert click.ByteSize().convert("  4 kb ", None, None) == 4000
