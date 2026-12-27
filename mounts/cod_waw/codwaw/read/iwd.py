"""Read T4 assets from the mounted retail IWD archives."""
from pathlib import Path
from zipfile import ZipFile


class IwdMount:
    """Case-insensitive read-only mount. Higher numbered patch archives win."""

    def __init__(self, install, language="english"):
        main = Path(install) / "main"
        paths = sorted(main.glob("iw_*.iwd")) + sorted(main.glob(f"localized_{language}_iw*.iwd"))
        if not paths:
            raise FileNotFoundError(f"No retail IWD archives in {main}")
        self.entries = {}
        for path in paths:
            with ZipFile(path) as archive:
                for entry in archive.infolist():
                    if not entry.is_dir():
                        self.entries[entry.filename.replace("\\", "/").lower()] = (path, entry.filename)

    def read(self, name):
        key = name.replace("\\", "/").lower()
        try:
            path, entry = self.entries[key]
        except KeyError as error:
            raise FileNotFoundError(f"Missing IWD asset {name}") from error
        with ZipFile(path) as archive:
            return archive.read(entry)
