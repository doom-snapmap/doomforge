"""Install the pinned offline T4 zone tools into Doomforge's local tools folder."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from urllib.request import urlopen
import zipfile

from mounts.sdk.core import cachefs, paths


VERSION = "v0.34.1"
_RELEASE = f"https://github.com/Laupetin/OpenAssetTools/releases/download/{VERSION}/"
_ARCHIVES = {
    "windows": ("oat-windows.zip", "5475af58be8d9c22e20dab9d4a626925261033daab78bcfc087a925e35ecfa3a"),
    "linux": ("oat-linux.tar.gz", "6cb3c6eaddfa6e55e8e6094964531c12ed1f1460f3ac0dbab965ba27caa1c772"),
}


def _materialize(archive, destination, platform):
    name, digest = _ARCHIVES[platform]
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f"{name} SHA256 differs from the published {VERSION} release")
    if platform == "windows":
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(destination)
    else:
        with tarfile.open(archive, "r:gz") as bundle:
            bundle.extractall(destination, filter="data")


def _verify(folder):
    ext = ".exe" if os.name == "nt" else ""
    for name in ("Unlinker", "Linker"):
        tool = folder / (name + ext)
        if not tool.is_file():
            raise ValueError(f"The release is missing {tool.name}")
        proc = subprocess.run([tool, "--version"], capture_output=True, text=True)
        if proc.returncode or proc.stdout.strip() != f"OpenAssetTools {name} {VERSION}":
            raise ValueError(f"{tool.name} failed its version check")


def install(archive=None):
    platform = "windows" if os.name == "nt" else "linux"
    name = _ARCHIVES[platform][0]
    final = paths.tools() / ("oat-" + VERSION)
    with cachefs.build_lock(final), paths.work_directory() as tmp:
        if archive is None:
            archive = tmp / name
            with urlopen(_RELEASE + name, timeout=45) as response, archive.open("wb") as out:
                shutil.copyfileobj(response, out)
        extracted = tmp / "unpacked"
        _materialize(Path(archive), extracted, platform)
        # The two distributions can use different top-level folder layouts.
        exe = "Unlinker.exe" if os.name == "nt" else "Unlinker"
        tools = list(extracted.rglob(exe))
        if len(tools) != 1:
            raise ValueError(f"Expected one {exe} in the release")
        folder = tools[0].parent
        _verify(folder)
        if final.exists():
            existing_matches = all((final / p.relative_to(folder)).is_file() and
                                   (final / p.relative_to(folder)).read_bytes() == p.read_bytes()
                                   for p in folder.rglob("*") if p.is_file())
            if existing_matches:
                return final
            raise ValueError(f"Existing tools at {final} differ from the release; choose a separate OPENASSETTOOLS_UNLINKER.")
        final.parent.mkdir(parents=True, exist_ok=True)
        cachefs.replace_dir(folder, final)
    return final


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="use a previously downloaded release bundle")
    print(install(parser.parse_args().archive))


if __name__ == "__main__":
    main()
