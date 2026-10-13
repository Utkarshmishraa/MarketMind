import hashlib

from file_integrity import sha256_file
from insight_data import archive as insight_archive
from market_observability import archive as ops_archive


def test_archive_modules_share_streaming_sha256_helper(tmp_path):
    path = tmp_path / "large-archive.bin"
    content = b"market data" * 150_000
    path.write_bytes(content)

    expected = hashlib.sha256(content).hexdigest()
    assert ops_archive.sha256_file is sha256_file
    assert insight_archive.sha256_file is sha256_file
    assert ops_archive.sha256_file(path) == expected
    assert insight_archive.sha256_file(path) == expected
