import sqlite3
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config

from src.database import PROJECT_ROOT


class AlembicMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_migration.db"
        self.ini_path = PROJECT_ROOT / "alembic.ini"
        self.config = Config(str(self.ini_path))
        self.config.set_main_option(
            "sqlalchemy.url",
            f"sqlite+aiosqlite:///{self.db_path.as_posix()}",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_tables(self) -> set[str]:
        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            return {row[0] for row in cursor.fetchall()}
        finally:
            conn.close()

    def _get_columns(self, table_name: str) -> set[str]:
        conn = sqlite3.connect(self.db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(f"PRAGMA table_info({table_name});")
            return {row[1] for row in cursor.fetchall()}
        finally:
            conn.close()

    def test_upgrade_and_downgrade_migrations(self):
        # 1. Run upgrade to head
        command.upgrade(self.config, "head")

        tables = self._get_tables()
        expected_tables = {
            "alembic_version",
            "users_sessions",
            "usage_logs",
            "metrics",
            "chat_messages",
        }
        self.assertTrue(
            expected_tables.issubset(tables),
            f"Expected tables missing. Found: {tables}",
        )

        # Verify users_sessions columns
        columns = self._get_columns("users_sessions")
        expected_columns = {
            "id",
            "jwt_token",
            "jwt_hash",
            "conversation_id",
            "user_id",
            "metadata",
            "created_at",
            "updated_at",
            "expires_at",
            "is_active",
        }
        self.assertTrue(
            expected_columns.issubset(columns),
            f"Expected columns missing in users_sessions. Found: {columns}",
        )

        # 2. Run downgrade to base
        command.downgrade(self.config, "base")

        tables_after_downgrade = self._get_tables()
        self.assertNotIn("users_sessions", tables_after_downgrade)
        self.assertNotIn("usage_logs", tables_after_downgrade)
        self.assertNotIn("metrics", tables_after_downgrade)
        self.assertNotIn("chat_messages", tables_after_downgrade)

        # 3. Upgrade back to head
        command.upgrade(self.config, "head")
        tables_reupgraded = self._get_tables()
        self.assertTrue(expected_tables.issubset(tables_reupgraded))


if __name__ == "__main__":
    unittest.main()
