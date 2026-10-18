"""19 Oct: news.db's migration scripts lived under data/, which Docker mounts the athena-state volume over; the image's
scripts were hidden, every call failed and left a 160 MB copy (85 GB). Scripts ship with the code, outside data/."""
from pathlib import Path

from src.services import platform_service, wealth_db


def test_migration_scripts_exist_outside_the_mounted_data_folder():
    for path in (wealth_db._MIGRATION_SQL, wealth_db._MANUAL_HOLDINGS_SQL):
        assert Path(path).is_file(), path
        assert "data" not in Path(path).parts, f"{path} is under a data/ folder that Docker mounts over"
    assert "data" not in platform_service.get_migrations_dir().parts
