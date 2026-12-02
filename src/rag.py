"""Pipeline RAG: artigos do GLPI -> trechos -> embeddings -> base vetorial local."""

import hashlib
import math
import os
import sqlite3
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

import sqlite_vec
from langchain_community.vectorstores import SQLiteVec
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.article_search import texto_html, tokens
from src.database import PROJECT_ROOT
from src.knowledge_service import ArticlesClient, fetch_articles

TABELA = "kb_artigos"
TAMANHO_TRECHO = 800
SOBREPOSICAO = 100
TOTAL_TRECHOS = 4
DIMENSAO_LOCAL = 512


class BaseNaoIndexadaError(RuntimeError):
    """A base vetorial ainda não existe ou está vazia."""


class HashingEmbeddings(Embeddings):
    """Embeddings locais, gratuitos e offline, baseados em hash de termos.

    Não são semânticos como os de um modelo de linguagem: aproximam trechos que
    compartilham termos. Servem como padrão sem dependência de provedor.
    """

    def __init__(self, dimensao: int = DIMENSAO_LOCAL) -> None:
        self.dimensao = dimensao

    def _vetor(self, texto: str) -> list[float]:
        vetor = [0.0] * self.dimensao
        for termo, quantidade in Counter(tokens(texto)).items():
            resumo = hashlib.blake2b(termo.encode("utf-8"), digest_size=8).digest()
            valor = int.from_bytes(resumo, "big")
            sinal = 1.0 if valor & 1 else -1.0
            vetor[(valor >> 1) % self.dimensao] += sinal * (1.0 + math.log(quantidade))
        norma = math.sqrt(sum(valor * valor for valor in vetor))
        return [valor / norma for valor in vetor] if norma else vetor

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vetor(texto) for texto in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vetor(text)


def obter_embeddings() -> Embeddings:
    """Usa EMBEDDINGS_MODEL (formato 'provedor:modelo') ou o embedding local."""
    modelo = os.getenv("EMBEDDINGS_MODEL", "").strip()
    if not modelo or modelo.lower() == "local":
        return HashingEmbeddings()
    from langchain.embeddings import init_embeddings

    return init_embeddings(modelo)


def caminho_base_vetorial() -> Path:
    configurado = os.getenv("VECTOR_STORE_PATH", "").strip()
    return Path(configurado) if configurado else PROJECT_ROOT / "vector_store.db"


def artigos_para_documentos(artigos: list[dict[str, Any]]) -> list[Document]:
    """Converte HTML em texto, divide em trechos e mantém o título em cada um."""
    divisor = RecursiveCharacterTextSplitter(
        chunk_size=TAMANHO_TRECHO, chunk_overlap=SOBREPOSICAO
    )
    documentos = []
    for artigo in artigos:
        titulo = artigo["name"].strip()
        corpo = texto_html(artigo.get("content") or "")
        for posicao, trecho in enumerate(divisor.split_text(corpo) or [""]):
            documentos.append(
                Document(
                    page_content=f"{titulo}\n{trecho}".strip(),
                    metadata={
                        "id": artigo["id"],
                        "titulo": titulo,
                        "trecho": posicao,
                        "fonte_api": f"/api.php/v2/Knowledgebase/Article/{artigo['id']}",
                    },
                )
            )
    return documentos


def _abrir_conexao(caminho: Path) -> sqlite3.Connection:
    conexao = sqlite3.connect(caminho, check_same_thread=False)
    conexao.row_factory = sqlite3.Row
    conexao.enable_load_extension(True)
    sqlite_vec.load(conexao)
    conexao.enable_load_extension(False)
    return conexao


def indexar_base_conhecimento(
    client: ArticlesClient,
    *,
    caminho: Path | None = None,
    embeddings: Embeddings | None = None,
) -> dict[str, int]:
    """Consulta os artigos no GLPI e reconstrói a base vetorial do zero."""
    artigos = fetch_articles(client)
    documentos = artigos_para_documentos(artigos)
    caminho = caminho or caminho_base_vetorial()
    embeddings = embeddings or obter_embeddings()

    conexao = _abrir_conexao(caminho)
    try:
        conexao.execute(f"DROP TABLE IF EXISTS {TABELA}_vec")
        conexao.execute(f"DROP TABLE IF EXISTS {TABELA}")
        conexao.commit()
        base = SQLiteVec(table=TABELA, connection=conexao, embedding=embeddings)
        if documentos:
            base.add_texts(
                [documento.page_content for documento in documentos],
                [documento.metadata for documento in documentos],
            )
    finally:
        conexao.close()
    _retriever.cache_clear()
    return {"artigos": len(artigos), "trechos": len(documentos)}


@lru_cache(maxsize=4)
def _retriever(caminho: Path, modelo: str) -> BaseRetriever:
    del modelo
    if not caminho.exists():
        raise BaseNaoIndexadaError("A base de conhecimento ainda não foi indexada.")
    conexao = _abrir_conexao(caminho)
    existe = conexao.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (TABELA,)
    ).fetchone()
    total = conexao.execute(f"SELECT count(*) FROM {TABELA}").fetchone()[0] if existe else 0
    if not total:
        conexao.close()
        raise BaseNaoIndexadaError("A base de conhecimento ainda não foi indexada.")
    base = SQLiteVec(table=TABELA, connection=conexao, embedding=obter_embeddings())
    return base.as_retriever(search_kwargs={"k": TOTAL_TRECHOS})


def obter_retriever() -> BaseRetriever:
    """Retriever do LangChain sobre a base vetorial local (top 4 trechos)."""
    return _retriever(caminho_base_vetorial(), os.getenv("EMBEDDINGS_MODEL", "").strip())

