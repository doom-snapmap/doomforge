import pytest

from mounts.sdk import local_paths
from mounts.sdk.core import paths
from tools import checkout


def test_main_checkout_owns_output_even_with_old_overrides(tmp_path, monkeypatch):
    primary = tmp_path / "research"
    monkeypatch.setattr(checkout, "main_checkout", lambda: primary)
    monkeypatch.setenv("DOOMFORGE_HOME", str(tmp_path / "old-env"))
    monkeypatch.setattr(local_paths, "resolve_local_path", lambda name: str(tmp_path / "old-map"))
    assert paths.home() == primary / ".local/doomforge"
    assert paths.scratch() == paths.home() / "t"
    assert paths.scratch().is_dir()


def test_outputs_are_relative_to_the_home_or_explicitly_inside_it(tmp_path, monkeypatch):
    root = tmp_path / "home"
    monkeypatch.setattr(paths, "primary_home", lambda: root)
    monkeypatch.chdir(tmp_path)
    assert paths.output_path("proof/run") == root / "proof/run"
    assert paths.output_path("home/proof/run") == root / "proof/run"
    extended = paths.io_path(root / "proof/run")
    assert paths.output_path(extended) == root / "proof/run"
    assert paths.object_name(extended) == "home:proof/run"
    for escaped in [tmp_path / "outside", "../outside", root, root / "mods/../../outside"]:
        with pytest.raises(ValueError):
            paths.output_path(escaped)
    with pytest.raises(ValueError):
        paths.mods("../other")


def test_archived_output_resolves_only_its_original_root(tmp_path, monkeypatch):
    profile = tmp_path / "old"
    primary = tmp_path / "research/.local/doomforge"
    monkeypatch.setenv("LOCALAPPDATA", str(profile))
    monkeypatch.setenv("DOOMFORGE_HOME", str(tmp_path / "active-trial"))
    monkeypatch.setattr(paths, "primary_home", lambda: primary)
    assert paths.recorded_file(profile / "doomforge/one/mods/a") == primary / "one/mods/a"
    other = profile / "doomforge-another/mods/a"
    assert paths.recorded_file(other) == other
