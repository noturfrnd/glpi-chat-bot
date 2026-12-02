"""Ferramentas LangChain somente de leitura para consultar o GLPI.

As ferramentas são criadas por requisição. A identidade do usuário vem do
contexto autenticado do backend, nunca dos argumentos fornecidos pelo modelo.
"""

import json
import logging
from typing import Any, Callable, Protocol

import requests
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.errors import GLPIConfigError, erro_glpi_por_status

logger = logging.getLogger("glpi_chat_bot")

TICKET_SOLVED_STATUS = 5
TICKET_CLOSED_STATUS = 6
MSG_RESPOSTA_INESPERADA = "O GLPI retornou uma resposta inesperada. Tente novamente."
MSG_CHAMADO_NAO_ENCONTRADO = (
    "Não encontrei esse chamado entre os chamados do usuário autenticado."
)


class ContextoGLPI(Protocol):
    """Contexto de uma requisição autenticada, fornecido pelo backend."""

    client: Any
    user: Any
    jwt_claims: dict[str, Any] | None


class ConsultarStatusChamadoInput(BaseModel):
    """Argumentos permitidos para a consulta de status de um chamado."""

    model_config = ConfigDict(extra="forbid")

    ticket_id: int = Field(ge=1, description="Número (ID) do chamado no GLPI.")


def _mensagem_erro_rede(exc: requests.RequestException) -> str:
    if isinstance(exc, requests.Timeout):
        return "O GLPI demorou demais para responder. Tente novamente em instantes."
    if isinstance(exc, requests.ConnectionError):
        return "Não foi possível conectar ao GLPI. Ele pode estar fora do ar."
    return "Não foi possível acessar o GLPI. Tente novamente em instantes."


def _mensagem_validacao(exc: ValidationError) -> str:
    detalhes = "; ".join(
        f"{'.'.join(str(parte) for parte in erro['loc'])}: {erro['msg']}"
        for erro in exc.errors()
    )
    return f"Argumentos inválidos para a consulta. {detalhes}"


def _validar_resultado(result: Any) -> Any:
    """Extrai dados de uma resposta do cliente e traduz erros HTTP do GLPI."""
    if not isinstance(result, dict):
        raise ToolException(MSG_RESPOSTA_INESPERADA)

    status_code = result.get("status_code")
    if not isinstance(status_code, int):
        raise ToolException(MSG_RESPOSTA_INESPERADA)
    if not 200 <= status_code < 300:
        raise ToolException(erro_glpi_por_status(status_code, result.get("data")).mensagem)
    if "data" not in result:
        raise ToolException(MSG_RESPOSTA_INESPERADA)
    return result["data"]


def _executar_consulta(
    consulta: Callable[[], Any],
    *,
    mensagem_sem_acesso: str | None = None,
) -> Any:
    """Executa leitura do GLPI sem propagar falhas da integração para o agente."""
    try:
        result = consulta()
        if (
            mensagem_sem_acesso
            and isinstance(result, dict)
            and result.get("status_code") in {403, 404}
        ):
            raise ToolException(mensagem_sem_acesso)
        return _validar_resultado(result)
    except ToolException:
        raise
    except requests.RequestException as exc:
        logger.error("Falha de comunicação com o GLPI na ferramenta de leitura.", exc_info=exc)
        raise ToolException(_mensagem_erro_rede(exc)) from exc
    except ValueError as exc:
        logger.error("Falha ao consultar o GLPI: %s", exc)
        mensagem = str(exc).lower()
        if "credencial" in mensagem or "glpi_" in mensagem:
            raise ToolException(GLPIConfigError().mensagem) from exc
        raise ToolException(MSG_RESPOSTA_INESPERADA) from exc
    except (KeyError, TypeError) as exc:
        logger.error("Resposta inválida do GLPI na ferramenta de leitura.", exc_info=exc)
        raise ToolException(MSG_RESPOSTA_INESPERADA) from exc


def _status_id(chamado: dict[str, Any]) -> int | None:
    status = chamado.get("status")
    if isinstance(status, dict):
        status = status.get("id")
    try:
        return int(status)
    except (TypeError, ValueError):
        return None


def _resumo_status(chamado: dict[str, Any]) -> dict[str, Any]:
    status = chamado.get("status")
    if isinstance(status, dict):
        return {"id": _status_id(chamado), "nome": status.get("name")}
    return {"id": _status_id(chamado), "nome": None}


def _resumo_chamado(chamado: dict[str, Any]) -> dict[str, Any]:
    """Mantém somente os campos úteis para uma resposta do agente."""
    return {
        "id": chamado.get("id"),
        "titulo": chamado.get("name") or chamado.get("title"),
        "status": _resumo_status(chamado),
    }


def _chamado_esta_ativo(chamado: dict[str, Any]) -> bool:
    """Considera encerrados os chamados resolvidos ou fechados no GLPI."""
    return _status_id(chamado) not in {TICKET_SOLVED_STATUS, TICKET_CLOSED_STATUS}


def _numeric_user_id(value: Any) -> int | None:
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def _authenticated_user_id(context: ContextoGLPI) -> int | None:
    if isinstance(context.user, dict):
        user_id = _numeric_user_id(context.user.get("id"))
        if user_id is not None:
            return user_id
    if isinstance(context.jwt_claims, dict):
        return _numeric_user_id(context.jwt_claims.get("sub"))
    return None


def _is_ticket_user(ticket: dict[str, Any], user_id: int) -> bool:
    team = ticket.get("team")
    return isinstance(team, list) and any(
        isinstance(member, dict)
        and member.get("role") in {"requester", "assigned", "observer"}
        and member.get("type", "User") == "User"
        and _numeric_user_id(member.get("id")) == user_id
        for member in team
    )


def _buscar_meus_chamados_ativos(context: ContextoGLPI, user_id: int) -> str:
    data = _executar_consulta(
        lambda: context.client.tickets_by_user(user_id=user_id, limit=100)
    )
    if not isinstance(data, list) or not all(isinstance(chamado, dict) for chamado in data):
        raise ToolException(MSG_RESPOSTA_INESPERADA)

    chamados_ativos = [
        _resumo_chamado(chamado) for chamado in data if _chamado_esta_ativo(chamado)
    ]
    if not chamados_ativos:
        return f"Nenhum chamado ativo foi encontrado para o usuário #{user_id}."

    return json.dumps(
        {"user_id": user_id, "total": len(chamados_ativos), "chamados": chamados_ativos},
        ensure_ascii=False,
    )


def _consultar_status_chamado(context: ContextoGLPI, ticket_id: int) -> str:
    user_id = _authenticated_user_id(context)
    if user_id is None:
        raise ToolException("Não foi possível identificar o usuário autenticado.")

    chamado = _executar_consulta(
        lambda: context.client.ticket_detail(ticket_id),
        mensagem_sem_acesso=MSG_CHAMADO_NAO_ENCONTRADO,
    )
    if not isinstance(chamado, dict):
        raise ToolException(MSG_RESPOSTA_INESPERADA)
    if not _is_ticket_user(chamado, user_id):
        raise ToolException(MSG_CHAMADO_NAO_ENCONTRADO)

    historico = _executar_consulta(lambda: context.client.ticket_timeline(ticket_id))
    if not isinstance(historico, list) or not all(
        isinstance(item, dict) for item in historico
    ):
        raise ToolException(MSG_RESPOSTA_INESPERADA)
    historico_visivel = [
        item
        for item in historico
        if not (
            item.get("type") == "Followup"
            and isinstance(item.get("item"), dict)
            and item["item"].get("is_private") is True
        )
    ]

    return json.dumps(
        {"chamado": chamado, "historico": historico_visivel},
        ensure_ascii=False,
    )


def criar_ferramentas_leitura(context: ContextoGLPI) -> list[BaseTool]:
    """Cria as ferramentas de consulta presas ao cliente da requisição atual.

    O backend deve chamar esta fábrica após autenticar a requisição. O token e a
    URL do GLPI permanecem no ``context`` e não podem ser fornecidos nem alterados
    pelo modelo de linguagem.
    """
    user_id = _authenticated_user_id(context)

    @tool
    def buscar_meus_chamados_ativos() -> str:
        """Lista os chamados ativos solicitados, atribuídos ou observados pelo usuário autenticado.

        Use quando a pergunta for sobre chamados abertos, pendentes ou em
        atendimento que o usuário abriu, que foram atribuídos a ele ou nos quais
        participa como observador. Não use para consultar um chamado específico:
        nesse caso, use ``consultar_status_chamado``. Não use esta ferramenta
        para pesquisar artigos ou respostas da base de conhecimento.
        """
        if user_id is None:
            raise ToolException("Não foi possível identificar o usuário autenticado.")
        return _buscar_meus_chamados_ativos(context, user_id)

    @tool(args_schema=ConsultarStatusChamadoInput)
    def consultar_status_chamado(ticket_id: int) -> str:
        """Consulta todos os dados e o histórico de um chamado específico no GLPI.

        Use quando o usuário pedir o status, andamento, descrição, comentários,
        histórico ou outros dados de um chamado e tiver informado seu número.
        Retorna todos os campos do chamado e os itens da timeline, incluindo
        comentários e soluções. Não invente dados e não use esta ferramenta
        para listar vários chamados: para isso, use ``buscar_meus_chamados_ativos``.

        Args:
            ticket_id: Número (ID) do chamado informado pelo usuário.
        """
        return _consultar_status_chamado(context, ticket_id)

    ferramentas = [buscar_meus_chamados_ativos, consultar_status_chamado]
    for ferramenta in ferramentas:
        ferramenta.handle_tool_error = True
        ferramenta.handle_validation_error = _mensagem_validacao
    return ferramentas
