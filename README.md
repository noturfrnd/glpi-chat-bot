# GLPI Chat Bot

API FastAPI com integração ao GLPI, LangChain e base de conhecimento RAG.
O backend permite consultar chamados e artigos do GLPI e gerar respostas em
português por meio de um modelo de inteligência artificial configurável.

## Pré-requisitos

- Python 3.11 ou superior recomendado
- Uma instância GLPI acessível
- Credenciais válidas da API GLPI
- Uma chave de API do provedor de IA utilizado
- PowerShell no Windows ou terminal equivalente

## Criar o ambiente local

Na raiz do projeto, execute:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Caso a execução de scripts esteja bloqueada no PowerShell, use:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

No Linux ou macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configurar variáveis de ambiente

Crie o arquivo `.env` a partir do exemplo:

```powershell
Copy-Item .env.example .env
```

No Linux ou macOS:

```bash
cp .env.example .env
```

Edite `.env` e substitua todos os valores de exemplo:

| Variável | Obrigatória | Descrição |
|---|---:|---|
| `GLPI_BASE_URL` | Sim | URL da API GLPI, por exemplo `http://127.0.0.1:8080` |
| `GLPI_CLIENT_ID` | Sim | Client ID da aplicação/API GLPI |
| `GLPI_CLIENT_SECRET` | Sim | Client secret da aplicação/API GLPI |
| `GLPI_USERNAME` | Sim | Usuário GLPI usado pelo backend |
| `GLPI_PASSWORD` | Sim | Senha do usuário GLPI |
| `LANGCHAIN_CHAT_MODEL` | Sim | Modelo no formato `provedor:modelo` |
| `GOOGLE_API_KEY` | Depende | Chave exigida quando o provedor Gemini for usado |
| `EMBEDDINGS_MODEL` | Não | Modelo de embeddings ou `local` |
| `VECTOR_STORE_PATH` | Não | Caminho alternativo para a base SQLite vetorial |
| `GROQ_API_KEY` | Não | Chave da integração Groq legada |
| `GROQ_MODEL` | Não | Modelo Groq legado; padrão `openai/gpt-oss-20b` |
| `API_HOST` | Não | Host do servidor; padrão `127.0.0.1` |
| `API_PORT` | Não | Porta do servidor; padrão `8000` |
| `APP_ENV` | Não | Use `development` para ativar o reload automático |

Não envie credenciais reais para o controle de versão. O `.env` está ignorado
pela configuração do Git.

## Configurar Google Gemini

Exemplo funcional no `.env`:

```dotenv
LANGCHAIN_CHAT_MODEL=google_genai:gemini-3.8-flash
GOOGLE_API_KEY=sua_chave_google

EMBEDDINGS_MODEL=google_genai:gemini-embedding-001
```

Obtenha uma chave no Google AI Studio ou no console configurado pela sua
organização e atribua-a apenas à variável `GOOGLE_API_KEY`. A chave não deve
ser enviada no corpo das requisições, logs ou commits.

## Configurar outro provedor LangChain

Use o identificador no formato:

```dotenv
LANGCHAIN_CHAT_MODEL=provedor:modelo
```

Configure também a variável de chave exigida pelo provedor e instale o pacote
LangChain correspondente. Exemplo para Ollama:

```dotenv
LANGCHAIN_CHAT_MODEL=ollama:llama3.2
EMBEDDINGS_MODEL=ollama:nomic-embed-text
```

Instale o pacote específico do provedor, por exemplo:

```powershell
python -m pip install langchain-ollama
```

No modo legado com Groq:

```dotenv
GROQ_API_KEY=sua_chave_groq
GROQ_MODEL=openai/gpt-oss-20b
```

O executor Groq em `src/agent/agent_executor.py` não é utilizado pelas rotas
principais de chat; as rotas `/api/chat` e `/api/v1/chat` usam
`LANGCHAIN_CHAT_MODEL`.

## Configurar a base RAG

Por padrão, os embeddings são locais e não dependem de uma chave externa:

```dotenv
EMBEDDINGS_MODEL=local
VECTOR_STORE_PATH=
```

O modo local usa embeddings de hash com 512 posições e aproxima textos que
compartilham termos. Para usar embeddings semânticos de um provedor, configure
`EMBEDDINGS_MODEL` no formato `provedor:modelo`, instale a integração necessária
e atribua suas credenciais.

Indexe a base de conhecimento antes de usar a busca vetorial:

```powershell
python -m src.rag_cli indexar
```

Teste o retriever:

```powershell
python -m src.rag_cli consultar "como configurar a VPN no Windows"
```

Ao trocar o modelo de embeddings, execute a indexação novamente. Sem índice,
a ferramenta RAG tenta o fallback para os artigos consultados diretamente no
GLPI ou informa que a base não foi indexada.

## Iniciar a API

Com o ambiente virtual ativado:

```powershell
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Alternativamente:

```powershell
python -m src.main
```

Os recursos ficam disponíveis em:

- API: `http://127.0.0.1:8000`
- Documentação Swagger: `http://127.0.0.1:8000/docs`
- OpenAPI: `http://127.0.0.1:8000/openapi.json`

## Validar a instalação

Execute os testes automatizados:

```powershell
python -m pytest
```

Testes focados no agente e no RAG:

```powershell
python -m pytest tests/test_chat_agent.py tests/test_rag.py tests/test_prompts.py
```

## Principais endpoints de IA

| Método | Endpoint | Função |
|---|---|---|
| `POST` | `/api/chat` | Chat com busca de artigos realizada pelo backend |
| `POST` | `/api/v1/chat` | Chat com agente e ferramentas GLPI, incluindo streaming SSE |
| `POST` | `/api/session/identify` | Identificação da conversa por usuário |

As mensagens enviadas ao modelo são limitadas ao histórico recente da conversa,
à pergunta atual e aos resultados necessários das ferramentas. Os prompts e o
funcionamento detalhado estão em
[Documentação das APIs e modelos de IA](docs/Documentacao-IA.md).
