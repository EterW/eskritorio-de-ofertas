"""Roda a analise NSI de ponta a ponta, sem interface.

Uso:
    .\\.venv\\Scripts\\python scripts\\nsi_e2e.py <url> [--nivel N] [--material]

O script:
1. roda o pipeline NSI completo;
2. imprime cada evento de progresso (etapa, status, mensagem);
3. grava o relatorio em ``settings.reports_dir / "ofertas"``;
4. imprime o relatorio completo;
5. lista os campos que ficaram "indisponivel" e por que.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from escritorio.config.settings import get_settings
from escritorio.ia.client import OllamaClient
from escritorio.ia.nsi_comando import ComandoNSI, interpretar_nsi
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.orquestrador.nsi_relatorio import GeradorRelatorioNSI

INDISPONIVEL = "indisponível"


def _campos_indisponiveis(dados: dict) -> list[str]:
    """Varre o JSON do resultado e lista onde faltou dado, com o motivo."""

    achados: list[str] = []

    ficha = dados.get("ficha") or {}
    for campo, rotulo in (
        ("preco", "Preço"),
        ("preco_original", "Preço original"),
        ("comissao", "Comissão"),
        ("garantia", "Garantia"),
        ("urgencia", "Urgência"),
        ("prova_social", "Prova social"),
        ("nome", "Nome da oferta"),
    ):
        bloco = ficha.get(campo) or {}
        if not bloco.get("valor"):
            nota = bloco.get("nota") or "não encontrado no HTML público da página"
            achados.append(f"{rotulo}: {INDISPONIVEL} — {nota}")

    if not ficha.get("cnpj"):
        achados.append("CNPJ: indisponível — não apareceu no HTML público da página")
    if not ficha.get("contatos"):
        achados.append("Contatos: indisponível — nenhum e-mail visível no HTML")
    if not ficha.get("links_funil"):
        achados.append("Links de funil: indisponível — nenhum link de carrinho/checkout no HTML")
    if not ficha.get("pixels"):
        achados.append("Pixels: indisponível — nenhum pixel carregado via script no HTML")
    if not ficha.get("utms"):
        achados.append("UTMs: indisponível — a URL de entrada não traz parâmetro de campanha")

    trafego = dados.get("trafego") or {}
    for lacuna in trafego.get("lacunas", []):
        achados.append(f"Origem real do tráfego: {INDISPONIVEL} — {lacuna}")

    risco = dados.get("risco") or {}
    for item in risco.get("invalidadores", []):
        achados.append(f"Invalidador do veredito: {item}")

    return achados


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analise NSI de ponta a ponta (sem UI)")
    parser.add_argument("url")
    parser.add_argument("--nivel", type=int, default=3, choices=(1, 2, 3))
    parser.add_argument("--material", action="store_true", help="simula o botao de gerar confirmado")
    parser.add_argument("--sem-llm", action="store_true", help="roda sem o Ollama local")
    args = parser.parse_args(argv)

    parsed = interpretar_nsi(args.url)
    if isinstance(parsed, str):
        print(parsed)
        return 1
    comando, _ = parsed

    parametros = dict(comando.parametros)
    if args.material:
        parametros["gerar_material"] = "sim"
    comando = ComandoNSI(
        url=comando.url,
        nivel=args.nivel,
        observacoes=comando.observacoes,
        texto_original=comando.texto_original,
        parametros=parametros,
    )

    settings = get_settings()
    cliente = None if args.sem_llm else OllamaClient(
        settings.ollama_url, settings.ollama_timeout_seconds
    )
    pipeline = PipelineNSI(
        cliente_llm=cliente,
        pocket_cap=settings.pocket_cap,
    )

    print(f"=== NSI {comando.url} (nivel {comando.nivel}) ===")
    print(f"Relatorios em: {settings.reports_dir / 'ofertas'}")
    print()

    resultado = pipeline.executar(comando)

    print("--- Progresso ---")
    for evento in resultado.etapas:
        print(f"[{evento.status:>9}] {evento.etapa}: {evento.mensagem}")
    print()

    relatorio = GeradorRelatorioNSI(settings.reports_dir).gerar(resultado)
    print("--- Relatorio ---")
    print(relatorio.markdown)
    print("--- Arquivos ---")
    print(f"MD:   {relatorio.caminho_md}")
    print(f"JSON: {relatorio.caminho_json}")
    print()

    dados = json.loads(relatorio.caminho_json.read_text(encoding="utf-8"))
    indisponiveis = _campos_indisponiveis(dados.get("resultado") or {})
    print("--- Campos indisponiveis (e por que) ---")
    for item in indisponiveis:
        print(f"- {item}")
    print(f"({len(indisponiveis)} item(ns))")

    if resultado.erros:
        print()
        print("--- Erros ---")
        for erro in resultado.erros:
            print(f"- {erro}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
