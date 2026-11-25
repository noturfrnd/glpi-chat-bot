"""POST /api/v1/chat: resposta GLPI em eventos SSE."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

import src.chat_memory as chat_memory
from src.chat_stream import stream_chat_events
from src.config.pydantic.request import PydanticRequestValidationMiddleware
from src.main import app
from src.session_store import session_store


def parse_sse(texto: str) -> list[tuple[str, dict]]:
    eventos = []
    for bloco in texto.strip().split("\n\n"):
        linhas = bloco.split("\n")
        nome = next(l[len("event: "):] for l in linhas if l.startswith("event: "))
        dados = next(l[len("data: "):] for l in linhas if l.startswith("data: "))
        eventos.append((nome, json.loads(dados)))
    return eventos


def abrir_sessao(user_id=42, session_id="conv-1", token="token-de-teste") -> str:
    session_store.create_session(session_id, {"id": user_id, "name": "ana"}, token=token)
    return token


class ArticleClientStub:
    def __init__(self):
        self.calls = []

    def knowledgebase_articles(self, *, start, limit):
        self.calls.append((start, limit))
        return {
            "status_code": 200,
            "data": [
                {
                    "id": 17,
                    "name": "Configurar VPN Windows",
                    "content": "<p>Configure a VPN no Windows.</p>",
                }
            ] if start == 0 else [],
        }


class StreamChatEventsTests(unittest.IsolatedAsyncioTestCase):
    async def test_transmite_resposta_em_blocos_e_termina_com_done(self):
        answer = "a" * 130
        eventos = parse_sse(
            "".join([parte async for parte in stream_chat_events(answer, "conv-1")])
        )
        tokens = [dados["text"] for nome, dados in eventos if nome == "token"]
        self.assertEqual("".join(tokens), answer)
        self.assertTrue(all(len(token) <= 64 for token in tokens))
        self.assertEqual(eventos[-1], ("done", {"session_id": "conv-1"}))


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

        agent_patch = patch(
            "src.main.generate_glpi_chat_response",
            return_value="Resposta real baseada no artigo do GLPI.",
        )
        self.agent = agent_patch.start()
        self.addCleanup(agent_patch.stop)
        self.corpo = {"message": "Como configurar VPN?", "session_id": "conv-1"}

    def _post(self, corpo=None, *, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.post(
            "/api/v1/chat",
            json=corpo or self.corpo,
            headers=headers,
        )

    def test_stream_sse_usa_resultados_do_glpi_e_o_agente(self):
        resposta = self._post(token=abrir_sessao())
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(resposta.headers["cache-control"], "no-cache")

        eventos = parse_sse(resposta.text)
        texto = "".join(dados["text"] for nome, dados in eventos if nome == "token")
        self.assertEqual(texto, "Resposta real baseada no artigo do GLPI.")
        self.assertEqual(eventos[-1], ("done", {"session_id": "conv-1"}))
        self.assertEqual(self.glpi_client.calls, [])
        self.agent.assert_called_once()
        self.assertEqual(self.agent.call_args.args[1].user["id"], 42)

    def test_primeira_mensagem_identifica_usuario_e_devolve_token_para_stream(self):
        with patch(
            "src.main._find_chat_user",
            new=AsyncMock(return_value={"id": 42, "name": "ana"}),
        ):
            identificacao = self._post({"message": "ana"}, token=None)

        self.assertEqual(identificacao.status_code, 200)
        dados = identificacao.json()
        self.assertEqual(dados["user"]["id"], 42)
        self.assertTrue(dados["session_token"])

        resposta = self._post(
            {"message": "Como configurar VPN?", "session_id": dados["session_id"]},
            token=dados["session_token"],
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(
            parse_sse(resposta.text)[-1],
            ("done", {"session_id": dados["session_id"]}),
        )

    def test_token_desconhecido_retorna_401_e_nao_consulta_o_glpi(self):
        resposta = self._post(token="token-que-nao-existe")
        self.assertEqual(resposta.status_code, 401)
        self.assertNotIn("text/event-stream", resposta.headers["content-type"])
        self.assertEqual(self.glpi_client.calls, [])

    def test_sem_session_id_no_corpo_usa_o_da_sessao_do_token(self):
        token = abrir_sessao(session_id="sessao-do-token")
        resposta = self._post({"message": "oi"}, token=token)
        self.assertEqual(
            parse_sse(resposta.text)[-1],
            ("done", {"session_id": "sessao-do-token"}),
        )

    def test_entrada_invalida_retorna_422_antes_da_consulta_ao_glpi(self):
        token = abrir_sessao()
        casos = [
            {"message": "   ", "session_id": "conv-1"},
            {"session_id": "conv-1"},
        ]
        for corpo in casos:
            with self.subTest(corpo=corpo):
                resposta = self._post(corpo, token=token)
                self.assertEqual(resposta.status_code, 422)
                self.assertNotIn("text/event-stream", resposta.headers["content-type"])
        self.assertEqual(self.glpi_client.calls, [])


class MiddlewareRepassaDesconexaoTests(unittest.IsolatedAsyncioTestCase):
    async def test_depois_do_corpo_repassa_o_receive_original(self):
        mensagens = [
            {"type": "http.request", "body": b'{"a": 1}', "more_body": False},
            {"type": "http.disconnect"},
        ]

        async def receive():
            return mensagens.pop(0)

        vistos = []

        async def app_falsa(scope, receive, send):
            vistos.append(await receive())
            vistos.append(await receive())

        async def send(_):
            return None

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/x",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
        }
        await PydanticRequestValidationMiddleware(app_falsa)(scope, receive, send)
        self.assertEqual([mensagem["type"] for mensagem in vistos], ["http.request", "http.disconnect"])


if __name__ == "__main__":
    unittest.main()
