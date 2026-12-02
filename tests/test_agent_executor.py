
from unittest.mock import patch

from src.agent.agent_executor import create_agent_executor


class FakeGLPIClient:
    """Simula a resposta da API do GLPI."""

    def __init__(self):
        self.calls = 0

    def knowledgebase_articles(self, start: int, limit: int):
        self.calls += 1

        return {
            "status_code": 200,
            "data": [
                {
                    "id": 1,
                    "name": "Reset password - Como redefinir a senha",
                    "content": (
                        "To reset password in GLPI, access the login screen "
                        "and select the password recovery option. "
                        "Para redefinir a senha, acesse a tela de login "
                        "e selecione a opção de recuperação de senha."
                    ),
                }
            ],
        }


def test_agent_executor_uses_tools():
    """Verifica a criação do agente e o registro das ferramentas."""

    client = FakeGLPIClient()

    with patch.dict("os.environ", {"GROQ_API_KEY": "test-key"}):
        with patch("src.agent.agent_executor.ChatGroq"):
            executor = create_agent_executor(client)

            assert executor is not None
            assert len(executor.tools) > 0

            print("Agente criado com sucesso!")

            for tool in executor.tools:
                print(f"Ferramenta disponível: {tool.name}")


def test_agent_executes_tool_and_generates_answer():
    """Verifica a execução real da ferramenta e a resposta da Groq."""

    client = FakeGLPIClient()
    executor = create_agent_executor(client)

    result = executor.invoke(
        {
            "input": (
                "Como posso redefinir minha senha no GLPI? "
                "Consulte a base de conhecimento e explique o procedimento."
            ),
            "chat_history": [],
        }
    )

    assert client.calls > 0
    assert isinstance(result["output"], str)
    assert len(result["output"]) > 0

    print("\nFerramenta executada com sucesso!")
    print("\nResposta final do agente:")
    print(result["output"])
