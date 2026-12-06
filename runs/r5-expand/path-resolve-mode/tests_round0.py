import os
import pathlib
import warnings

import pytest

import click
from click.testing import CliRunner


DEPRECATION_MSG = (
    "The 'resolve_path' parameter is deprecated and will be removed in "
    "Click 9.0. Use 'path_resolve_mode' instead."
)
CONFLICT_MSG = "'resolve_path' and 'path_resolve_mode' cannot be used together."


def _make_cli(path_type):
    @click.command()
    @click.argument("p", type=path_type)
    def cli(p):
        click.echo(repr(p))

    return cli


def _setup_symlink_tree():
    os.mkdir("real")
    with open(os.path.join("real", "data.txt"), "w") as f:
        f.write("x")
    try:
        os.symlink("real", "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported on this platform")


def test_absolute_mode_makes_absolute_and_keeps_symlinks():
    runner = CliRunner()
    with runner.isolated_filesystem():
        _setup_symlink_tree()
        cli = _make_cli(click.Path(path_resolve_mode="absolute"))

        result = runner.invoke(cli, ["link/data.txt"])
        assert result.exit_code == 0, result.output
        expected = os.path.abspath("link/data.txt")
        assert expected != os.path.realpath("link/data.txt")
        assert result.output.strip() == repr(expected)

        # Normalised like os.path.abspath.
        result = runner.invoke(cli, ["real/../link/./data.txt"])
        assert result.exit_code == 0, result.output
        assert result.output.strip() == repr(
            os.path.abspath("real/../link/./data.txt")
        )
        assert result.output.strip() == repr(expected)


def test_real_mode_resolves_symlinks():
    runner = CliRunner()
    with runner.isolated_filesystem():
        _setup_symlink_tree()
        cli = _make_cli(click.Path(path_resolve_mode="real"))
        result = runner.invoke(cli, ["link/data.txt"])
        assert result.exit_code == 0, result.output
        expected = os.path.realpath("link/data.txt")
        assert result.output.strip() == repr(expected)
        assert result.output.strip() != repr(os.path.abspath("link/data.txt"))


def test_default_and_none_mode_do_not_resolve():
    runner = CliRunner()
    with runner.isolated_filesystem():
        default_type = click.Path()
        none_type = click.Path(path_resolve_mode=None)
        for t in (default_type, none_type):
            assert t.path_resolve_mode is None
            assert t.resolve_path is False
            cli = _make_cli(t)
            result = runner.invoke(cli, ["sub/../x.txt"])
            assert result.exit_code == 0, result.output
            assert result.output.strip() == repr("sub/../x.txt")


def test_dash_is_never_resolved():
    runner = CliRunner()
    with runner.isolated_filesystem():
        for mode in ("absolute", "real"):
            t = click.Path(allow_dash=True, path_resolve_mode=mode)
            cli = _make_cli(t)
            result = runner.invoke(cli, ["-"])
            assert result.exit_code == 0, result.output
            assert result.output.strip() == repr("-")
            assert t.convert(b"-", None, None) == b"-"


def test_resolution_before_checks_and_path_type_and_input_types():
    runner = CliRunner()
    with runner.isolated_filesystem():
        with open("data.txt", "w") as f:
            f.write("x")
        os.mkdir("sub")
        expected = os.path.abspath("data.txt")

        # Resolution happens before the existence check.
        t = click.Path(exists=True, dir_okay=False, path_resolve_mode="absolute")
        cli = _make_cli(t)
        result = runner.invoke(cli, ["sub/../data.txt"])
        assert result.exit_code == 0, result.output
        assert result.output.strip() == repr(expected)

        # path_type coercion applied to the resolved value.
        t = click.Path(path_type=pathlib.Path, path_resolve_mode="absolute")
        cli = _make_cli(t)
        result = runner.invoke(cli, ["data.txt"])
        assert result.exit_code == 0, result.output
        assert result.output.strip() == repr(pathlib.Path(expected))

        # str, bytes and PathLike inputs.
        for mode, fn in (("absolute", os.path.abspath), ("real", os.path.realpath)):
            t = click.Path(path_resolve_mode=mode)
            assert t.convert("data.txt", None, None) == fn("data.txt")
            assert t.convert(b"data.txt", None, None) == fn(b"data.txt")
            got = t.convert(pathlib.Path("data.txt"), None, None)
            assert os.fspath(got) == fn("data.txt")


def test_error_message_shows_original_value():
    runner = CliRunner()
    with runner.isolated_filesystem():
        for mode in ("absolute", "real"):
            cli = _make_cli(click.Path(exists=True, path_resolve_mode=mode))
            result = runner.invoke(cli, ["missing.txt"])
            assert result.exit_code == 2
            assert (
                "Error: Invalid value for 'P': Path 'missing.txt' does not exist."
                in result.output
            )


@pytest.mark.parametrize("mode", ["abs", "Real", "ABSOLUTE", True, "", 1])
def test_unknown_mode_raises_value_error(mode):
    expected = (
        f"Invalid path_resolve_mode {mode!r}; expected None, 'absolute', or 'real'."
    )
    with pytest.raises(ValueError) as excinfo:
        click.Path(path_resolve_mode=mode)
    assert str(excinfo.value) == expected


def test_resolve_path_is_deprecated_and_maps_to_modes():
    with pytest.warns(DeprecationWarning) as rec:
        t_true = click.Path(resolve_path=True)
    assert any(str(w.message) == DEPRECATION_MSG for w in rec)
    assert t_true.path_resolve_mode == "real"
    assert t_true.resolve_path is True

    with pytest.warns(DeprecationWarning) as rec:
        t_false = click.Path(resolve_path=False)
    assert any(str(w.message) == DEPRECATION_MSG for w in rec)
    assert t_false.path_resolve_mode is None
    assert t_false.resolve_path is False

    # Explicit None mode is not a conflict.
    with pytest.warns(DeprecationWarning):
        t_none = click.Path(resolve_path=True, path_resolve_mode=None)
    assert t_none.path_resolve_mode == "real"

    # Reading attributes and constructing without resolve_path emits no warning.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert t_true.resolve_path is True
        click.Path(path_resolve_mode="absolute")
        click.Path()
    assert caught == []

    runner = CliRunner()
    with runner.isolated_filesystem():
        _setup_symlink_tree()
        result = runner.invoke(_make_cli(t_true), ["link/data.txt"])
        assert result.exit_code == 0, result.output
        assert result.output.strip() == repr(os.path.realpath("link/data.txt"))
        result = runner.invoke(_make_cli(t_false), ["link/data.txt"])
        assert result.exit_code == 0, result.output
        assert result.output.strip() == repr("link/data.txt")


@pytest.mark.parametrize(
    "resolve_path, mode",
    [(True, "absolute"), (False, "real"), (True, "real"), (False, "absolute")],
)
def test_conflicting_parameters_raise_type_error_without_warning(resolve_path, mode):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(TypeError) as excinfo:
            click.Path(resolve_path=resolve_path, path_resolve_mode=mode)
    assert str(excinfo.value) == CONFLICT_MSG
    assert not any(issubclass(w.category, DeprecationWarning) for w in caught)


def test_conflict_check_precedes_mode_validation():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with pytest.raises(TypeError) as excinfo:
            click.Path(resolve_path=True, path_resolve_mode="abs")
    assert str(excinfo.value) == CONFLICT_MSG
    assert not any(issubclass(w.category, DeprecationWarning) for w in caught)


def test_to_info_dict_includes_new_keys():
    assert click.Path().to_info_dict() == {
        "param_type": "Path",
        "name": "path",
        "exists": False,
        "file_okay": True,
        "dir_okay": True,
        "writable": False,
        "readable": True,
        "allow_dash": False,
        "path_resolve_mode": None,
        "resolve_path": False,
    }

    info = click.Path(path_resolve_mode="absolute").to_info_dict()
    assert info["path_resolve_mode"] == "absolute"
    assert info["resolve_path"] is False

    info = click.Path(path_resolve_mode="real", exists=True).to_info_dict()
    assert info["path_resolve_mode"] == "real"
    assert info["resolve_path"] is True
    assert info["exists"] is True

    with pytest.warns(DeprecationWarning):
        t = click.Path(resolve_path=True)
    info = t.to_info_dict()
    assert info["path_resolve_mode"] == "real"
    assert info["resolve_path"] is True
