"""Indexa a base de conhecimento do GLPI e testa o Retriever pelo terminal."""

import argparse
import sys

from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    comandos = parser.add_subparsers(dest="comando", required=True)
    comandos.add_parser("indexar", help="Reconstrói a base vetorial a partir da API do GLPI.")
    consulta = comandos.add_parser("consultar", help="Mostra os trechos que o Retriever devolve.")
    consulta.add_argument("pergunta")
    args = parser.parse_args()

    from src.rag import BaseNaoIndexadaError, indexar_base_conhecimento, obter_retriever

    try:
        if args.comando == "indexar":
            from src.glpi_client import GLPIClient
            from src.knowledge_service import ArticlesFetchError

            try:
                resumo = indexar_base_conhecimento(GLPIClient())
            except ArticlesFetchError as erro:
                parser.error(str(erro))
            print(f"Indexados {resumo['artigos']} artigos em {resumo['trechos']} trechos.")
        else:
            for trecho in obter_retriever().invoke(args.pergunta):
                print(f"\nArtigo {trecho.metadata['id']}: {trecho.metadata['titulo']}")
                print(trecho.page_content)
    except BaseNaoIndexadaError as erro:
        parser.error(f"{erro} Rode: python -m src.rag_cli indexar")
    except (ImportError, ValueError) as erro:
        parser.error(str(erro))


if __name__ == "__main__":
    main()
