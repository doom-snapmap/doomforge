"""Content-addressed files in a staged source extraction."""

import os
from hashlib import sha256
from pathlib import Path

from mounts.sdk.core import paths


class ObjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.written = 0
        self.bytes = 0

    def put(self, body: bytes) -> dict:
        digest = sha256(body).hexdigest()
        path = self.root / digest
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, path)
            self.written += 1
            self.bytes += len(body)
        return {"sha256": digest, "bytes": len(body), "object": paths.object_name(path)}
