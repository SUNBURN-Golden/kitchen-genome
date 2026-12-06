"""RAW layer: content-addressed files OUTSIDE git (data_store/raw/<host>/<aa>/<sha256>.<ext>). Rows only keep the reference + hash."""
import gzip
import hashlib
import os
import tempfile


class RawStore:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    @staticmethod
    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _plain_path(self, rel: str) -> str:
        return os.path.join(self.root, rel)

    def _locate(self, rel: str) -> tuple[str, bool]:
        """Return (path, compressed). Prefer the uncompressed file if both exist."""
        path = self._plain_path(rel)
        if os.path.exists(path):
            return path, False
        gz = path + '.gz'
        if os.path.exists(gz):
            return gz, True
        return path, False

    def put(self, host: str, data: bytes, ext: str) -> tuple[str, str]:
        h = self.sha(data)
        rel = os.path.join(host or '_', h[:2], f'{h}.{ext}')
        path = self._plain_path(rel)
        if os.path.exists(path) or os.path.exists(path + '.gz'):
            return rel, h
        directory = os.path.dirname(path)
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            pending = f.name
            try:
                f.write(data)
                f.close()
                os.replace(pending, path)
            finally:
                if os.path.exists(pending):
                    os.unlink(pending)
        return rel, h

    def read(self, rel: str) -> bytes:
        path, compressed = self._locate(rel)
        with open(path, 'rb') as f:
            data = f.read()
        return gzip.decompress(data) if compressed else data

    def put_text(self, host: str, text: str) -> str:
        return self.put(host, text.encode('utf-8'), 'txt')[0]

    def read_text(self, rel: str) -> str:
        return self.read(rel).decode('utf-8')
