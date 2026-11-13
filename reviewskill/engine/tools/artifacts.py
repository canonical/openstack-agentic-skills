"""Create retained evidence with owner-only POSIX permissions."""
from contextlib import contextmanager
import os
from pathlib import Path


def private_directory(path, exist_ok=False):
    path = Path(path)
    if not path.parent.exists():
        private_directory(path.parent, exist_ok=True)
    path.mkdir(mode=0o700, exist_ok=exist_ok)
    path.chmod(0o700)


@contextmanager
def private_open(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        yield stream


def write_private(path, content):
    with private_open(path) as stream:
        stream.write(content.encode('utf-8') if isinstance(content, str) else content)
