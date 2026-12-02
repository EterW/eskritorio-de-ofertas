"""Interface de linha de comando da publicação (PASSO 5).

A "interface mínima" da especificação (docs/agente_social_media.md, linha
100): listar fila, aprovar, publicar agora, pausar tudo e ver log.

Este comando **não publica de verdade** nesta etapa: o conector do Instagram
é esqueleto e o padrão é ``dry_run: true``. É a ferramenta de trabalho do
dono para inspecionar a fila, aprovar e ver o log — com o conector falso
quando explicitamente pedido (``--simular``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

from .config import carregar_config_publicacao
from .conectores import ConectorFalso, ConectorInstagram
from .log import LogPublicacao
from .servico import ServicoPublicacao

CAMINHO_LOG_PADRAO = Path("dados") / "publicacoes.jsonl"
CAMINHO_KILL_SWITCH = Path("dados") / "PARAR_PUBLICACAO"


def _criar_servico(
    *,
    config_path: Path | None = None,
    log_path: Path | None = None,
    simular: bool = False,
) -> ServicoPublicacao:
    """Monta o serviço. Com ``simular``, usa o conector falso."""
    from ..dados.database import create_database
    from ..dados.repository import Repository
    from ..config.settings import get_settings

    settings = get_settings()
    engine = create_database(settings.db_path)
    repository = Repository(engine)

    config = carregar_config_publicacao(config_path)
    log = LogPublicacao(log_path or (settings.data_dir / "publicacoes.jsonl"))

    if simular:
        conector: Any = ConectorFalso(rede=config.conector_padrao)
    else:
        conector = ConectorInstagram(
            token=os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip(),
            ig_id=config.conta(config.contas[0].nome).id_publico if config.contas else "",
        )

    return ServicoPublicacao(
        repository=repository,
        config=config,
        conector=conector,
        log=log,
        kill_switch_path=CAMINHO_KILL_SWITCH,
    )


def _imprimir(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


async def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Publicação do agente Social Media (fila, aprovação, log, kill switch)"
    )
    parser.add_argument(
        "acao",
        choices=("fila", "log", "status", "pausar", "retomar", "config"),
        help="fila: lista a fila · log: histórico · status: resumo · pausar/retomar: kill switch",
    )
    parser.add_argument("--config", default=None, help="caminho do publicacao.yaml")
    parser.add_argument("--log", default=None, help="caminho do log de publicações")
    parser.add_argument("--simular", action="store_true", help="usa o conector falso (sem rede)")
    parser.add_argument("--limite", type=int, default=20, help="quantidade de registros")
    args = parser.parse_args(argv)

    servico = _criar_servico(
        config_path=Path(args.config) if args.config else None,
        log_path=Path(args.log) if args.log else None,
        simular=args.simular,
    )

    if args.acao == "fila":
        _imprimir(servico.listar_fila())
        return 0
    if args.acao == "log":
        _imprimir(servico.ver_log(limite=args.limite))
        return 0
    if args.acao == "status":
        _imprimir(servico.status())
        return 0
    if args.acao == "pausar":
        servico.pausar_tudo()
        print("Publicação pausada (kill switch ativo).")
        return 0
    if args.acao == "retomar":
        servico.retomar()
        print("Publicação retomada.")
        return 0
    if args.acao == "config":
        _imprimir(
            {
                "modo_padrao": servico.config.modo_padrao,
                "dry_run": servico.config.dry_run,
                "conector": servico.config.conector_padrao,
                "contas": [
                    {
                        "nome": conta.nome,
                        "rede": conta.rede,
                        "modo": conta.modo,
                        "auto_confirmado": conta.auto_confirmado,
                        "max_por_dia": conta.max_por_dia,
                        "intervalo_min_min": conta.intervalo_min_min,
                        "janela": conta.janela,
                    }
                    for conta in servico.config.contas
                ],
            }
        )
        return 0
    return 2


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_main(argv))


if __name__ == "__main__":
    raise SystemExit(main())
