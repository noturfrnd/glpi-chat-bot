import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.knowledge_service import ArticlesFetchError
from src.rag import (
    BaseNaoIndexadaError,
    HashingEmbeddings,
    _retriever,
    artigos_para_documentos,
    indexar_base_conhecimento,
    obter_retriever,
)
from src.rag_tools import criar_ferramentas_rag

ARTIGOS = [
    {
        "id": 1,
        "name": "Configurar a VPN corporativa no Windows",
        "content": "<p>Abra Configurações, Rede e Internet, VPN e clique em Adicionar VPN. "
        "O servidor é vpn.exemplo.local e o tipo é IKEv2.</p>",
    },
    {
        "id": 2,
        "name": "Redefinir a senha do e-mail",
        "content": "<p>Acesse o portal de senhas e escolha esqueci minha senha para o e-mail.</p>",
    },
    {
        "id": 3,
        "name": "Instalar impressora de rede",
        "content": "<p>Abra Dispositivos e impressoras e adicione a impressora pelo endereço IP.</p>",
    },
]


class ClientStub:
    def __init__(self, artigos=None, status_code=200):
        self.artigos = ARTIGOS if artigos is None else artigos
        self.status_code = status_code

    def knowledgebase_articles(self, *, start, limit):
        if self.status_code >= 400:
            return {"status_code": self.status_code, "data": {"detail": "segredo"}}
        return {"status_code": 200, "data": self.artigos[start:start + limit]}


class RagBase(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caminho = Path(pasta.name) / "vetores.db"
        ambiente = patch.dict("os.environ", {"VECTOR_STORE_PATH": str(self.caminho), "EMBEDDINGS_MODEL": ""})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        _retriever.cache_clear()
        self.addCleanup(_retriever.cache_clear)


class EmbeddingsTests(unittest.TestCase):
    def test_vectors_are_deterministic_normalized_and_fixed_size(self):
        embeddings = HashingEmbeddings(dimensao=64)
        primeiro = embeddings.embed_query("configurar vpn no windows")
        segundo = embeddings.embed_documents(["configurar vpn no windows"])[0]

        self.assertEqual(primeiro, segundo)
        self.assertEqual(len(primeiro), 64)
        self.assertAlmostEqual(math.sqrt(sum(valor * valor for valor in primeiro)), 1.0)

    def test_empty_text_returns_zero_vector(self):
        self.assertEqual(HashingEmbeddings(dimensao=8).embed_query(""), [0.0] * 8)


class DocumentosTests(unittest.TestCase):
    def test_html_is_converted_and_title_and_metadata_are_kept(self):
        documentos = artigos_para_documentos(ARTIGOS[:1])

        self.assertEqual(len(documentos), 1)
        self.assertTrue(documentos[0].page_content.startswith("Configurar a VPN corporativa no Windows"))
        self.assertNotIn("<p>", documentos[0].page_content)
        self.assertEqual(documentos[0].metadata["id"], 1)
        self.assertEqual(documentos[0].metadata["fonte_api"], "/api.php/v2/Knowledgebase/Article/1")

    def test_long_article_is_split_into_chunks_that_keep_the_title(self):
        longo = {"id": 9, "name": "Guia longo", "content": "<p>" + "texto sobre backup. " * 200 + "</p>"}
        documentos = artigos_para_documentos([longo])

        self.assertGreater(len(documentos), 1)
        self.assertEqual([d.metadata["trecho"] for d in documentos], list(range(len(documentos))))
        self.assertTrue(all(d.page_content.startswith("Guia longo") for d in documentos))

    def test_article_without_content_still_becomes_a_document(self):
        documentos = artigos_para_documentos([{"id": 5, "name": "Só título", "content": None}])
        self.assertEqual(documentos[0].page_content, "Só título")


class IndexacaoTests(RagBase):
    def test_index_and_retrieve_relevant_article(self):
        resumo = indexar_base_conhecimento(ClientStub())
        trechos = obter_retriever().invoke("como configurar a VPN no Windows")

        self.assertEqual(resumo, {"artigos": 3, "trechos": 3})
        self.assertEqual(trechos[0].metadata["id"], 1)
        self.assertLessEqual(len(trechos), 4)

    def test_reindex_replaces_previous_content(self):
        indexar_base_conhecimento(ClientStub())
        indexar_base_conhecimento(ClientStub(ARTIGOS[1:2]))
        ids = {trecho.metadata["id"] for trecho in obter_retriever().invoke("vpn")}

        self.assertEqual(ids, {2})

    def test_glpi_failure_does_not_touch_existing_index(self):
        indexar_base_conhecimento(ClientStub())
        with self.assertRaises(ArticlesFetchError):
            indexar_base_conhecimento(ClientStub(status_code=500))

        self.assertEqual(obter_retriever().invoke("vpn")[0].metadata["id"], 1)

    def test_retriever_requires_an_index(self):
        with self.assertRaises(BaseNaoIndexadaError):
            obter_retriever()
        self.assertFalse(self.caminho.exists())

    def test_empty_glpi_knowledge_base_leaves_index_empty(self):
        resumo = indexar_base_conhecimento(ClientStub([]))

        self.assertEqual(resumo, {"artigos": 0, "trechos": 0})
        with self.assertRaises(BaseNaoIndexadaError):
            obter_retriever()


class FerramentaTests(RagBase):
    def ferramenta(self):
        return criar_ferramentas_rag()[0]

    def test_tool_name_and_single_business_argument(self):
        ferramenta = self.ferramenta()

        self.assertEqual(ferramenta.name, "pesquisar_base_conhecimento")
        self.assertEqual(list(ferramenta.args), ["duvida"])

    def test_tool_returns_sources_from_the_index(self):
        indexar_base_conhecimento(ClientStub())
        resposta = json.loads(self.ferramenta().invoke({"duvida": "esqueci minha senha do e-mail"}))

        self.assertEqual(resposta["trechos"][0]["artigo_id"], 2)
        self.assertEqual(resposta["trechos"][0]["titulo"], "Redefinir a senha do e-mail")
        self.assertIn("fonte_api", resposta["trechos"][0])

    def test_tool_reports_missing_index_in_friendly_language(self):
        resposta = self.ferramenta().invoke({"duvida": "como configurar vpn"})

        self.assertIn("ainda não foi indexada", resposta)

    def test_tool_uses_direct_glpi_results_when_index_is_missing(self):
        artigos_glpi = [
            {
                "id": 8,
                "titulo": "Configurar VPN",
                "fonte_api": "/api.php/v2/Knowledgebase/Article/8",
                "conteudo": "Configure a conexão VPN.",
            }
        ]

        resposta = json.loads(
            criar_ferramentas_rag(artigos_glpi=artigos_glpi)[0].invoke(
                {"duvida": "como configurar vpn"}
            )
        )

        self.assertEqual(
            resposta,
            {
                "total": 1,
                "trechos": [
                    {
                        "artigo_id": 8,
                        "titulo": "Configurar VPN",
                        "fonte_api": "/api.php/v2/Knowledgebase/Article/8",
                        "conteudo": "Configure a conexão VPN.",
                    }
                ],
            },
        )

    def test_tool_fetches_direct_glpi_results_when_index_is_missing(self):
        calls = []
        articles = [
            {
                "id": 9,
                "titulo": "Acesso VPN",
                "fonte_api": "/api.php/v2/Knowledgebase/Article/9",
                "conteudo": "Etapas para conectar à VPN.",
            }
        ]

        def fetch_from_glpi(question):
            calls.append(question)
            return articles

        result = json.loads(
            criar_ferramentas_rag(fallback_glpi=fetch_from_glpi)[0].invoke(
                {"duvida": "como configurar vpn"}
            )
        )

        self.assertEqual(calls, ["como configurar vpn"])
        self.assertEqual(result["trechos"][0]["artigo_id"], 9)

    def test_tool_does_not_use_glpi_fallback_for_other_index_errors(self):
        def index_quebrado():
            raise RuntimeError("falha no banco")

        resposta = criar_ferramentas_rag(
            index_quebrado,
            artigos_glpi=[
                {
                    "id": 8,
                    "titulo": "Configurar VPN",
                    "fonte_api": "/api.php/v2/Knowledgebase/Article/8",
                    "conteudo": "Configure a conexão VPN.",
                }
            ],
        )[0].invoke({"duvida": "como configurar vpn"})

        self.assertIn("Não foi possível pesquisar", resposta)
        self.assertNotIn("Configurar VPN", resposta)

    def test_tool_hides_internal_errors(self):
        def quebrado():
            raise RuntimeError("segredo-interno")

        resposta = criar_ferramentas_rag(quebrado)[0].invoke({"duvida": "como configurar vpn"})

        self.assertNotIn("segredo-interno", resposta)
        self.assertIn("Não foi possível pesquisar", resposta)

    def test_tool_rejects_invalid_arguments(self):
        for argumentos in ({"duvida": ""}, {"duvida": "x" * 501}, {"duvida": "vpn", "extra": 1}):
            with self.subTest(argumentos=str(argumentos)[:30]):
                resposta = self.ferramenta().invoke(argumentos)
                self.assertIn("Argumentos inválidos", resposta)

    def test_tool_says_so_when_retriever_finds_nothing(self):
        vazio = SimpleNamespace(invoke=lambda duvida: [])
        resposta = criar_ferramentas_rag(lambda: vazio)[0].invoke({"duvida": "telescópio"})

        self.assertIn("Nenhum trecho relevante", resposta)


class AgenteTests(unittest.TestCase):
    def test_agent_is_created_with_the_rag_tool(self):
        from src.chat_agent import _create_chat_agent

        _create_chat_agent.cache_clear()
        with patch("langchain.agents.create_agent") as criar:
            _create_chat_agent("provedor:modelo-rag")
        _create_chat_agent.cache_clear()

        nomes = [ferramenta.name for ferramenta in criar.call_args.kwargs["tools"]]
        self.assertEqual(nomes, ["pesquisar_base_conhecimento"])
        self.assertIn("pesquisar_base_conhecimento", criar.call_args.kwargs["system_prompt"])


if __name__ == "__main__":
    unittest.main()
