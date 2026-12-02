"""Memória conversacional LangChain persistida no SQLite local."""

import json
from typing import Any

from langchain_community.chat_message_histories import SQLChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import create_engine, inspect, text

from src.database import PROJECT_ROOT

DATABASE_URL = f"sqlite:///{(PROJECT_ROOT / 'database.db').as_posix()}"
chat_history_engine = create_engine(DATABASE_URL)
HISTORY_TABLE = "langchain_chat_history"
WINDOW_MESSAGE_COUNT = 10


def build_session_id(
    jwt_claims: dict[str, Any] | None,
    conversation_id: str | int | None,
) -> str:
    """Combina o subject do JWT com o ID da conversa sem colisões de separador."""
    if not isinstance(jwt_claims, dict):
        raise ValueError("Não foi possível obter claims do JWT para identificar o usuário.")
    user_id = jwt_claims.get("sub")
    if user_id is None or not str(user_id).strip():
        raise ValueError("O JWT precisa conter o claim 'sub' para identificar o usuário.")
    if conversation_id is None or not str(conversation_id).strip():
        raise ValueError("O ID da conversa não pode ser vazio.")
    return json.dumps([str(user_id), str(conversation_id)], separators=(",", ":"))


def create_chat_memory(session_id: str) -> SQLChatMessageHistory:
    """Abre o histórico conversacional persistido no SQLite."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("session_id não pode ser vazio.")

    return SQLChatMessageHistory(
        session_id=session_id,
        connection=chat_history_engine,
        table_name=HISTORY_TABLE,
    )


def load_history(memory: SQLChatMessageHistory) -> list[dict[str, str]]:
    messages = memory.messages[-WINDOW_MESSAGE_COUNT:]
    return [
        {"role": "user" if message.type == "human" else "assistant", "content": message.content}
        for message in messages
    ]


def save_chat_exchange(
    memory: SQLChatMessageHistory,
    user_message: str,
    assistant_message: str,
) -> None:
    memory.add_messages(
        [
            HumanMessage(content=user_message),
            AIMessage(content=assistant_message),
        ]
    )


def _deserialize_history_message(raw_message: Any) -> dict[str, str] | None:
    if not isinstance(raw_message, str):
        return None
    try:
        payload = json.loads(raw_message)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None

    data = payload.get("data")
    if not isinstance(data, dict):
        data = payload
    message_type = payload.get("type") or data.get("type")
    content = data.get("content")
    if not isinstance(content, str):
        return None

    role = "user" if message_type == "human" or message_type == "user" else "assistant"
    return {"role": role, "content": content}


def list_user_conversations(user_id: str | int) -> list[dict[str, Any]]:
    """Lista todas as conversas persistidas para um usuário."""
    normalized_user_id = str(user_id).strip()
    if not normalized_user_id:
        return []

    with chat_history_engine.connect() as connection:
        table_names = inspect(chat_history_engine).get_table_names()
        if HISTORY_TABLE not in table_names:
            return []
        rows = connection.execute(
            text(
                f"SELECT id, session_id, message FROM {HISTORY_TABLE} "
                "ORDER BY id ASC"
            )
        ).fetchall()

    conversations: dict[str, dict[str, Any]] = {}
    for _, session_id, raw_message in rows:
        if not isinstance(session_id, str):
            continue
        try:
            parsed_session_id = json.loads(session_id)
        except json.JSONDecodeError:
            continue
        if (
            not isinstance(parsed_session_id, list)
            or len(parsed_session_id) != 2
            or str(parsed_session_id[0]) != normalized_user_id
        ):
            continue

        conversation_id = str(parsed_session_id[1])
        conversation = conversations.setdefault(
            conversation_id,
            {"session_id": conversation_id, "title": "", "messages": []},
        )
        message = _deserialize_history_message(raw_message)
        if message is None:
            continue
        conversation["messages"].append(message)
        if not conversation["title"] and message["role"] == "user":
            conversation["title"] = message["content"][:80]

    return list(conversations.values())


def get_user_conversation(
    user_id: str | int,
    conversation_id: str,
) -> dict[str, Any] | None:
    """Recupera uma conversa somente se ela pertencer ao usuário informado."""
    for conversation in list_user_conversations(user_id):
        if conversation["session_id"] == conversation_id:
            return conversation
    return None


def format_answer(result: dict[str, Any]) -> str:
    articles = result["artigos"]
    if not articles:
        return "Não encontrei artigos para esta pergunta."
    titles = "; ".join(f"[Artigo {article['id']}] {article['titulo']}" for article in articles)
    return f"Artigos encontrados: {titles}"