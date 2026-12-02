"""Formata a resposta do chat como eventos SSE.

Eventos enviados ao cliente (nomes provisórios, a confirmar com o front):
    token  -> {"text": "<pedaço da resposta>"}
    done   -> {"session_id": "<id>"}   (fim normal)
"""

import json
from typing import Any, AsyncIterator


def sse_event(event: str, data: Any) -> str:
    """Monta um evento SSE. O JSON fica em uma linha só (quebras viram \\n escapado)."""
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


async def stream_chat_events(
    answer: str,
    session_id: str,
) -> AsyncIterator[str]:
    """Emite a resposta gerada em blocos SSE e encerra com o ID da sessão."""
    for offset in range(0, len(answer), 64):
        yield sse_event("token", {"text": answer[offset:offset + 64]})
    yield sse_event("done", {"session_id": session_id})
