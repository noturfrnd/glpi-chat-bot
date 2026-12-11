# Pipeline RAG da base de conhecimento do GLPI

O agente consulta os artigos do GLPI por busca vetorial local, sem enviar a base inteira ao modelo.

## Fluxo

1. `indexar_base_conhecimento(client)` (`src/rag.py`) lê todos os artigos pela API do GLPI.
2. O HTML vira texto e é dividido em trechos de 800 caracteres, com 100 de sobreposição. Cada trecho mantém o título do artigo.
3. Os trechos viram embeddings e são gravados em `vector_store.db` (SQLite com `sqlite-vec`), na tabela `kb_artigos`.
4. `obter_retriever()` devolve um Retriever do LangChain que busca os 4 trechos mais próximos da pergunta.
5. `pesquisar_base_conhecimento(duvida)` (`src/rag_tools.py`) expõe o Retriever como ferramenta do agente em `src/chat_agent.py`. Ela devolve os trechos com `artigo_id`, `titulo` e `fonte_api`.

## Uso

```bash
pip install -r requirements.txt
python -m src.rag_cli indexar
python -m src.rag_cli consultar "como configurar a VPN no Windows"
```

A indexação reconstrói a base do zero e usa as credenciais do `.env` (`GLPI_CLIENT_ID`, `GLPI_CLIENT_SECRET`, `GLPI_USERNAME`, `GLPI_PASSWORD`). Rode de novo sempre que os artigos mudarem.

## Embeddings

- `EMBEDDINGS_MODEL` vazio: embedding local e offline, baseado em hash de termos. Não precisa de provedor, mas só aproxima trechos que compartilham palavras.
- `EMBEDDINGS_MODEL=provedor:modelo`: usa `langchain.embeddings.init_embeddings`. Exemplos: `ollama:nomic-embed-text` (gratuito, local) ou `google_genai:gemini-embedding-001`. Instale o pacote do provedor (por exemplo `langchain-ollama` ou `langchain-google-genai`).

Ao trocar de modelo, rode `indexar` de novo: os vetores antigos têm outra dimensão.

## Limitações

- A base vetorial é compartilhada por todos os usuários. Indexe com uma conta de serviço que veja apenas artigos públicos.
- Se a base não foi indexada, a ferramenta avisa o agente em vez de falhar.
- O arquivo `vector_store.db` é ignorado pelo Git (`*.db`).

Para a documentação completa dos provedores, prompts, ferramentas e histórico,
consulte [Documentação das APIs e modelos de IA](docs/Documentacao-IA.md).
