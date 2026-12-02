
from langchain_core.tools import tool

from src.knowledge_service import processar_pergunta


def create_tools(client, knowledge_result=None):
    """Cria as ferramentas disponíveis para o agente."""

    @tool
    def search_knowledge_base(question: str) -> str:
        """
        Pesquisa artigos na base de conhecimento do GLPI.

        Utilize esta ferramenta quando o usuário perguntar sobre
        procedimentos técnicos, soluções ou resolução de problemas.
        """

        if knowledge_result is not None:
            result = knowledge_result
        else:
            result = processar_pergunta(question, client)

        if not result["artigos"]:
            return (
                "Nenhum artigo relevante foi encontrado "
                "na base de conhecimento do GLPI."
            )

        formatted_articles = []

        for article in result["artigos"]:
            formatted_articles.append(
                f"Título: {article['titulo']}\n"
                f"Conteúdo: {article['conteudo']}\n"
                f"Relevância: {article['pontuacao']}"
            )

        return "\n\n".join(formatted_articles)

    return [search_knowledge_base]
