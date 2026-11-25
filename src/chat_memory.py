"""Memória conversacional LangChain persistida no SQLite local."""

import json
from typing import Any

from langchain_community.chat_message_histories import SQLChatMessageHistory
from sqlalchemy import create_engine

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
    question: str,
    answer: str,
) -> None:
    memory.add_user_message(question)
    memory.add_ai_message(answer)


def format_answer(result: dict[str, Any]) -> str:
    articles = result["artigos"]
    if not articles:
        return "Não encontrei artigos para esta pergunta."
    titles = "; ".join(f"[Artigo {article['id']}] {article['titulo']}" for article in articles)
    return f"Artigos encontrados: {titles}"