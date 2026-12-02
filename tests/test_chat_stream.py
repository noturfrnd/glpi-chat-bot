"""SSE chat endpoint tests that do not depend on GLPI or a real LLM."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import src.chat_memory as chat_memory
from src.chat_memory import build_session_id
from src.chat_stream import stream_chat_events
from src.config.pydantic.request import PydanticRequestValidationMiddleware
from src.main import app
from src.session_store import session_store

STAND_IN_ANSWER = "Resposta incremental do agente."


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        name = next(line[len("event: "):] for line in lines if line.startswith("event: "))
        data = next(line[len("data: "):] for line in lines if line.startswith("data: "))
        events.append((name, json.loads(data)))
    return events


def abrir_sessao(user_id=42, session_id="conv-1", token="token-de-teste") -> str:
    session_store.create_session(session_id, {"id": user_id, "name": "ana"}, token=token)
    return token


class ArticleClientStub:
    def __init__(self):
        self.calls = []


class StreamChatEventsTests(unittest.IsolatedAsyncioTestCase):
    async def test_transmite_resposta_em_blocos_e_termina_com_done(self):
        answer = "a" * 130
        events = parse_sse(
            "".join([part async for part in stream_chat_events(answer, "conv-1")])
        )
        tokens = [data["text"] for name, data in events if name == "token"]
        self.assertEqual("".join(tokens), answer)
        self.assertTrue(all(len(token) <= 64 for token in tokens))
        self.assertEqual(events[-1], ("done", {"session_id": "conv-1"}))


class ChatV1EndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)
        session_store.clear()
        self.addCleanup(session_store.clear)

        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        test_engine = create_engine(
            f"sqlite:///{(Path(temp_dir.name) / 'memory.db').as_posix()}"
        )
        self.addCleanup(test_engine.dispose)
        engine_patch = patch.object(chat_memory, "chat_history_engine", test_engine)
        engine_patch.start()
        self.addCleanup(engine_patch.stop)

        self.glpi_client = ArticleClientStub()
        client_patch = patch("src.main._new_glpi_client", return_value=self.glpi_client)
        client_patch.start()
        self.addCleanup(client_patch.stop)

        self.corpo = {"message": "Como configurar VPN?", "session_id": "conv-1"}
        self.memory = Mock()
        self.memory_factory = patch("src.main.create_chat_memory", return_value=self.memory)
        self.memory_factory_mock = self.memory_factory.start()
        self.addCleanup(self.memory_factory.stop)
        self.memory_saver = patch("src.main.save_chat_exchange")
        self.memory_saver_mock = self.memory_saver.start()
        self.addCleanup(self.memory_saver.stop)
        self.history_loader = patch("src.main.load_history", return_value=[])
        self.history_loader_mock = self.history_loader.start()
        self.addCleanup(self.history_loader.stop)
        self.article_search = patch(
            "src.main.processar_pergunta",
            return_value={
                "pergunta": "Como configurar VPN?",
                "palavras_chave": ["vpn"],
                "artigos": [{"id": 1, "titulo": "Configurar VPN", "conteudo": "Passos"}],
                "total": 1,
            },
        )
        self.article_search_mock = self.article_search.start()
        self.addCleanup(self.article_search.stop)

        async def fake_stream(question, context_or_result, history, *, tools=None):
            self.stream_call = (question, context_or_result, history, tools)
            for character in STAND_IN_ANSWER:
                yield character

        self.agent_stream = patch(
            "src.main.stream_glpi_agent_response",
            side_effect=fake_stream,
        )
        self.agent_stream_mock = self.agent_stream.start()
        self.addCleanup(self.agent_stream.stop)
        self.article_stream = patch("src.main.stream_chat_response", side_effect=fake_stream)
        self.article_stream_mock = self.article_stream.start()
        self.addCleanup(self.article_stream.stop)

    def _post(self, body=None, *, token=None, path="/api/v1/chat", accept=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if accept:
            headers["Accept"] = accept
        return self.client.post(path, json=body or self.corpo, headers=headers)

    def test_stream_sse_sends_incremental_chunks_and_done_metadata(self):
        response = self._post(token=abrir_sessao())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(response.headers["cache-control"], "no-cache")

        events = parse_sse(response.text)
        self.assertEqual(events[-1][0], "done")
        self.assertEqual(
            events[-1][1],
            {"session_id": "conv-1", "message": STAND_IN_ANSWER},
        )
        text = "".join(data["text"] for name, data in events if name == "token")
        self.assertEqual(text, STAND_IN_ANSWER)
        self.memory_saver_mock.assert_called_once_with(
            self.memory,
            "Como configurar VPN?",
            STAND_IN_ANSWER,
        )
        self.agent_stream_mock.assert_called_once()
        self.article_search_mock.assert_not_called()

    def test_chat_endpoint_negotiates_sse_from_accept_header(self):
        response = self._post(
            token=abrir_sessao(),
            path="/api/chat",
            accept="text/event-stream",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(parse_sse(response.text)[-1][0], "done")

    def test_initial_message_identifies_user_then_token_allows_sse(self):
        user = {"id": 42, "name": "ana", "email": None, "is_active": True}
        with patch("src.main._find_chat_user", new=AsyncMock(return_value=user)) as find_user:
            initial = self._post(
                {"message": "ana", "session_id": "conv-1"},
                path="/api/v1/chat",
            )

        self.assertEqual(initial.status_code, 200)
        self.assertTrue(initial.headers["content-type"].startswith("application/json"))
        initial_body = initial.json()
        self.assertTrue(initial_body["session_token"])
        self.assertEqual(initial_body["session_id"], "conv-1")
        find_user.assert_awaited_once_with("ana", None)

        response = self._post(token=initial_body["session_token"])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(parse_sse(response.text)[-1][0], "done")

    def test_invalid_token_returns_401_without_streaming(self):
        response = self._post(token="token-que-nao-existe")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("text/event-stream", response.headers["content-type"])
        self.article_search_mock.assert_not_called()

    def test_session_id_from_token_is_used_when_request_omits_it(self):
        token = abrir_sessao(session_id="sessao-do-token")
        response = self._post({"message": "oi"}, token=token)
        self.assertEqual(parse_sse(response.text)[-1][1]["session_id"], "sessao-do-token")

    def test_memory_is_scoped_by_authenticated_user_and_conversation(self):
        self._post(token=abrir_sessao(user_id=42))
        expected = build_session_id({"sub": "42"}, "conv-1")
        self.memory_factory_mock.assert_called_once_with(expected)

    def test_invalid_input_returns_422_before_glpi_query(self):
        token = abrir_sessao()
        for body in ({"message": "   ", "session_id": "conv-1"}, {"session_id": "conv-1"}):
            with self.subTest(body=body):
                response = self._post(body, token=token)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("text/event-stream", response.headers["content-type"])
        self.article_search_mock.assert_not_called()

    def test_unexpected_stream_error_is_returned_without_internal_details(self):
        async def failing_stream(*args, **kwargs):
            raise RuntimeError("segredo do provedor")
            yield "never"

        with patch("src.main.stream_glpi_agent_response", side_effect=failing_stream):
            response = self._post(token=abrir_sessao())

        events = parse_sse(response.text)
        self.assertEqual(events[-1][0], "error")
        self.assertNotIn("segredo do provedor", response.text)


class MiddlewareRepassaDesconexaoTests(unittest.IsolatedAsyncioTestCase):
    async def test_depois_do_corpo_repassa_o_receive_original(self):
        messages = [
            {"type": "http.request", "body": b'{"a": 1}', "more_body": False},
            {"type": "http.disconnect"},
        ]

        async def receive():
            return messages.pop(0)

        seen = []

        async def fake_app(scope, receive, send):
            seen.append(await receive())
            seen.append(await receive())

        async def send(_):
            return None

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
        }
        await PydanticRequestValidationMiddleware(fake_app)(scope, receive, send)
        self.assertEqual(
            [message["type"] for message in seen],
            ["http.request", "http.disconnect"],
        )


if __name__ == "__main__":
    unittest.main()
