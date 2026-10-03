"""
Unit tests for files copied from the upstream LIGHTER-R repository.

Each file must stay byte for byte identical to its upstream version.
"""

import hashlib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Git blob hashes of the files in upstream commit
# 146608220e30e47a4521947933b618e20f53f624.
UPSTREAM_BLOBS = {
    "test_sbox_from_implementation_c.py": "6d63e165ba053a84b7a832905bea131afb4e0c7b",
}


def blob_hash(path: Path) -> str:
    """Compute the Git blob hash of a file from its raw bytes."""
    data = path.read_bytes()
    header = f"blob {len(data)}\0".encode()
    return hashlib.sha1(header + data).hexdigest()


class UpstreamFileTests(unittest.TestCase):
    def test_files_match_upstream(self):
        for name, expected in UPSTREAM_BLOBS.items():
            with self.subTest(name=name):
                self.assertEqual(blob_hash(REPO / name), expected)


if __name__ == "__main__":
    unittest.main()
