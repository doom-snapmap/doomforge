"""Exercise the weapon hooks using the same Lua interpreter as the product SDK."""
from pathlib import Path
import subprocess

from mounts.sdk.core import paths


def test_plasma_rifle_runtime():
    fixture = Path(__file__).with_name("plasma_rifle_runtime.lua")
    entry = Path(__file__).resolve().parents[3] / "packages/weapons/plasma-rifle/lua/main.lua"
    runtime = paths.home() / "tools/lua/lua54.exe"
    result = subprocess.run([str(runtime), str(fixture), str(entry)], text=True,
                            capture_output=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "plasma rifle runtime passed" in result.stdout
