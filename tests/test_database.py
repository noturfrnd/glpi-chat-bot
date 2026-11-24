import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import src.database as database
from src.crud import MetricCRUD, UsageLogCRUD, UserSessionCRUD
from src.database import (
    Base,
    ChatMessage,
    Metric,
    UsageLog,
    UserSession,
    get_db_session,
    init_db,
)


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"
        self.engine = create_async_engine(
            f"sqlite+aiosqlite:///{self.db_path.as_posix()}"
        )
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        await self.engine.dispose()
        self.temp_dir.cleanup()

    async def test_init_db_creates_all_expected_tables(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            test_engine = create_async_engine(
                f"sqlite+aiosqlite:///{(Path(temp_dir) / 'init_test.db').as_posix()}"
            )
            try:
                with patch.object(database, "engine", test_engine):
                    await init_db()

                async with test_engine.connect() as connection:
                    table_names = await connection.run_sync(
                        lambda sync_conn: inspect(sync_conn).get_table_names()
                    )

                expected_tables = {
                    "chat_messages",
                    "users_sessions",
                    "usage_logs",
                    "metrics",
                }
                self.assertTrue(expected_tables.issubset(set(table_names)))
            finally:
                await test_engine.dispose()

    async def test_messages_are_persisted_and_queryable_by_conversation(self):
        async with self.session_factory() as session:
            session.add_all(
                [
                    ChatMessage(
                        conversation_id="conversation-1",
                        role="user",
                        content="Olá",
                    ),
                    ChatMessage(
                        conversation_id="conversation-1",
                        role="assistant",
                        content="Como posso ajudar?",
                    ),
                ]
            )
            await session.commit()

        async with self.session_factory() as session:
            result = await session.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == "conversation-1")
                .order_by(ChatMessage.id)
            )
            messages = result.all()

        self.assertEqual(
            [(message.role, message.content) for message in messages],
            [
                ("user", "Olá"),
                ("assistant", "Como posso ajudar?"),
            ],
        )

    async def test_users_sessions_maps_jwt_to_conversation_id(self):
        sample_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.sample_payload"
        async with self.session_factory() as session:
            user_session = UserSession(
                jwt_token=sample_jwt,
                conversation_id="conv-101",
                user_id="user-42",
                session_metadata={"ip": "127.0.0.1", "device": "desktop"},
            )
            session.add(user_session)
            await session.commit()

        async with self.session_factory() as session:
            result = await session.scalars(
                select(UserSession).where(UserSession.conversation_id == "conv-101")
            )
            saved = result.first()

            self.assertIsNotNone(saved)
            self.assertEqual(saved.jwt_token, sample_jwt)
            self.assertEqual(saved.conversation_id, "conv-101")
            self.assertEqual(saved.user_id, "user-42")
            self.assertEqual(saved.session_metadata, {"ip": "127.0.0.1", "device": "desktop"})
            self.assertTrue(saved.is_active)
            self.assertIsNotNone(saved.jwt_hash)
            self.assertEqual(len(saved.jwt_hash), 64)

            session_dict = saved.to_dict()
            self.assertEqual(session_dict["conversation_id"], "conv-101")
            self.assertEqual(session_dict["metadata"], {"ip": "127.0.0.1", "device": "desktop"})

    async def test_user_session_crud_operations(self):
        sample_jwt = "header.payload.signature"
        async with self.session_factory() as session:
            crud = UserSessionCRUD(session)

            session_1 = await crud.create_session(
                jwt_token=sample_jwt,
                conversation_id="conv-alpha",
                user_id="user-1",
                metadata={"browser": "chrome"},
            )
            session_2 = await crud.create_session(
                jwt_token=sample_jwt,
                conversation_id="conv-beta",
                user_id="user-1",
            )

            self.assertEqual(session_1.conversation_id, "conv-alpha")
            self.assertEqual(session_2.conversation_id, "conv-beta")

            by_conv = await crud.get_by_conversation_id("conv-alpha")
            self.assertIsNotNone(by_conv)
            self.assertEqual(by_conv.user_id, "user-1")

            conv_ids = await crud.get_conversation_ids_by_jwt(sample_jwt)
            self.assertEqual(set(conv_ids), {"conv-alpha", "conv-beta"})

            deactivated = await crud.deactivate_session("conv-alpha")
            self.assertTrue(deactivated)

            active_conv_ids = await crud.get_conversation_ids_by_jwt(sample_jwt)
            self.assertEqual(active_conv_ids, ["conv-beta"])

            self.assertIsNone(await crud.get_by_conversation_id("conv-alpha"))
            self.assertFalse(await crud.deactivate_session("conv-nonexistent"))

    async def test_usage_logs_crud_operations(self):
        async with self.session_factory() as session:
            crud = UsageLogCRUD(session)

            log_entry = await crud.log(
                endpoint="/api/chat",
                method="POST",
                user_id="user-7",
                conversation_id="conv-123",
                status_code=200,
                response_time_ms=145.5,
                tokens_used=42,
                details={"model": "gemini"},
            )

            self.assertEqual(log_entry.endpoint, "/api/chat")
            self.assertEqual(log_entry.tokens_used, 42)
            self.assertIsNotNone(log_entry.id)

            logs = await crud.list_logs(user_id="user-7")
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0].conversation_id, "conv-123")
            self.assertEqual(logs[0].response_time_ms, 145.5)

            filtered = await crud.list_logs(endpoint="/api/other")
            self.assertEqual(len(filtered), 0)

            log_dict = logs[0].to_dict()
            self.assertEqual(log_dict["endpoint"], "/api/chat")
            self.assertEqual(log_dict["details"], {"model": "gemini"})

    async def test_metrics_crud_operations(self):
        async with self.session_factory() as session:
            crud = MetricCRUD(session)

            metric = await crud.record(
                name="chat_request_duration_ms",
                value=230.0,
                metric_type="histogram",
                labels={"endpoint": "/api/chat", "status": "200"},
            )

            self.assertEqual(metric.name, "chat_request_duration_ms")
            self.assertEqual(metric.value, 230.0)

            records = await crud.get_metrics("chat_request_duration_ms")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].labels, {"endpoint": "/api/chat", "status": "200"})

            metric_dict = records[0].to_dict()
            self.assertEqual(metric_dict["name"], "chat_request_duration_ms")
            self.assertEqual(metric_dict["value"], 230.0)

    async def test_get_db_session_dependency(self):
        with patch.object(database, "AsyncSessionLocal", self.session_factory):
            sessions = []
            async for session in get_db_session():
                sessions.append(session)
                self.assertTrue(session.is_active)

            self.assertEqual(len(sessions), 1)


if __name__ == "__main__":
    unittest.main()
