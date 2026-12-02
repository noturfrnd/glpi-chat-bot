import os
from dotenv import load_dotenv
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from langchain_groq import ChatGroq

from src.agent.prompts import create_agent_prompt
from src.agent.tools import create_tools


def create_agent_executor(client, memory=None, knowledge_result=None):
    """Configura e cria o executor do agente principal."""

    load_dotenv()

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise ValueError("A variável GROQ_API_KEY não foi configurada.")

    model_name = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

    llm = ChatGroq(
        model=model_name,
        api_key=api_key,
    )

    tools = create_tools(
    client,
    knowledge_result=knowledge_result,
)
    prompt = create_agent_prompt()

    agent = create_tool_calling_agent(
        llm=llm,
        tools=tools,
        prompt=prompt,
    )

    executor = AgentExecutor(
        agent=agent,
        tools=tools,
        memory=memory,
        verbose=True,
        handle_parsing_errors=True,
        max_iterations=5,
    )

    return executor
