"""Ferramenta LangChain que expõe o Retriever da base de conhecimento ao agente."""

import json
import logging
from typing import Any, Callable

from langchain_core.retrievers import BaseRetriever
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.rag import BaseNaoIndexadaError, obter_retriever

logger = logging.getLogger("glpi_chat_bot")

MSG_BASE_VAZIA = (
    "A base de conhecimento ainda não foi indexada. Peça ao administrador "
    "para executar a indexação."
)
MSG_FALHA_BUSCA = "Não foi possível pesquisar a base de conhecimento. Tente novamente."


class PesquisarBaseConhecimentoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    duvida: str = Field(
        min_length=3,
        max_length=500,
        description="Dúvida do usuário, escrita como uma frase de busca.",
    )


def _mensagem_validacao(exc: ValidationError) -> str:
    detalhes = "; ".join(
        f"{'.'.join(str(parte) for parte in erro['loc'])}: {erro['msg']}"
        for erro in exc.errors()
    )
    return f"Argumentos inválidos para a busca. {detalhes}"


def _resposta_glpi(artigos: list[dict[str, Any]]) -> str:
    if not artigos:
        return "Nenhum trecho relevante foi encontrado na base de conhecimento."
    return json.dumps(
        {
            "total": len(artigos),
            "trechos": [
                {
                    "artigo_id": artigo["id"],
                    "titulo": artigo["titulo"],
                    "fonte_api": artigo["fonte_api"],
                    "conteudo": artigo["conteudo"],
                }
                for artigo in artigos
            ],
        },
        ensure_ascii=False,
    )


def _pesquisar(
    duvida: str,
    obter: Callable[[], BaseRetriever],
    artigos_glpi: list[dict[str, Any]] | None = None,
    fallback_glpi: Callable[[str], list[dict[str, Any]]] | None = None,
) -> str:
    try:
        trechos = obter().invoke(duvida)
    except BaseNaoIndexadaError as exc:
        if artigos_glpi is not None:
            return _resposta_glpi(artigos_glpi)
        if fallback_glpi is not None:
            try:
                artigos = fallback_glpi(duvida)
            except Exception as fallback_exc:
                logger.error("Falha na busca direta da base GLPI: %s", fallback_exc)
                raise ToolException(MSG_FALHA_BUSCA) from fallback_exc
            if not isinstance(artigos, list) or not all(
                isinstance(artigo, dict) for artigo in artigos
            ):
                raise ToolException(MSG_FALHA_BUSCA)
            return _resposta_glpi(artigos)
        raise ToolException(MSG_BASE_VAZIA) from exc
    except Exception as exc:
        logger.error("Falha ao consultar a base vetorial: %s", exc)
        raise ToolException(MSG_FALHA_BUSCA) from exc

    if not trechos:
        return "Nenhum trecho relevante foi encontrado na base de conhecimento."
    return json.dumps(
        {
            "total": len(trechos),
            "trechos": [
                {
                    "artigo_id": trecho.metadata.get("id"),
                    "titulo": trecho.metadata.get("titulo"),
                    "fonte_api": trecho.metadata.get("fonte_api"),
                    "conteudo": trecho.page_content,
                }
                for trecho in trechos
            ],
        },
        ensure_ascii=False,
    )


def criar_ferramentas_rag(
    obter: Callable[[], BaseRetriever] = obter_retriever,
    artigos_glpi: list[dict[str, Any]] | None = None,
    fallback_glpi: Callable[[str], list[dict[str, Any]]] | None = None,
) -> list[BaseTool]:
    @tool(args_schema=PesquisarBaseConhecimentoInput)
    def pesquisar_base_conhecimento(duvida: str) -> str:
        """Pesquisa na base local e, sem índice, consulta o GLPI se disponível.

        Use para dúvidas técnicas e procedimentos, como configurar VPN, e-mail,
        Wi-Fi ou impressora. Não use para consultar chamados: para isso, use as
        ferramentas de chamados. Responda somente com o que os trechos
        retornados sustentam e cite o título do artigo.

        Args:
            duvida: Dúvida do usuário, escrita como uma frase de busca.
        """
        return _pesquisar(duvida, obter, artigos_glpi, fallback_glpi)

    pesquisar_base_conhecimento.handle_tool_error = True
    pesquisar_base_conhecimento.handle_validation_error = _mensagem_validacao
    return [pesquisar_base_conhecimento]
