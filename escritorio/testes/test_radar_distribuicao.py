"""Radar — distribuição: cada agente recebe só o que precisa, sem reenvio no dia e sem texto de reclamação."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from escritorio.orquestrador.radar_analise import CAT_ACESSO, CAT_COBRANCA, CAT_QUALIDADE, Reclamacao, rankear
from escritorio.orquestrador.radar_distribuicao import (
    DEST_ANALISE,
    DEST_DIRETOR,
    DEST_MENSAGEIRO,
    DEST_RISCO,
    DEST_SOCIAL,
    CaixaAgentes,
    DistribuidorRadar,
    link_biblioteca_anuncios,
)

HOJE = date(2026, 12, 2)
TEXTO_DO_CONSUMIDOR = "TEXTO-SECRETO-DO-CONSUMIDOR"


def _r(produto: str, dias: int, categoria: str = CAT_QUALIDADE, plataforma: str = "Hotmart") -> Reclamacao:
    return Reclamacao(plataforma, f"{produto}: {TEXTO_DO_CONSUMIDOR}", produto, categoria,
                      HOJE - timedelta(days=dias), "Não respondida", f"https://www.reclameaqui.com.br/x/{produto}_1/")


def _ranking() -> list[Any]:
    oportunidade = [_r("Dieta 21 Dias", d % 3, plataforma=p) for d in range(12) for p in ("Hotmart", "Kiwify", "Eduzz")]
    alerta = [_r("Método Turbo", 0, CAT_COBRANCA), _r("Método Turbo", 1, CAT_ACESSO), _r("Método Turbo", 2)]
    return rankear(oportunidade + alerta, HOJE)


def _distribuidor(tmp_path: Path, ignorados: set[str] | None = None) -> tuple[DistribuidorRadar, dict[str, list]]:
    recebidos: dict[str, list] = {d: [] for d in (DEST_ANALISE, DEST_RISCO, DEST_SOCIAL, DEST_DIRETOR, DEST_MENSAGEIRO)}
    destinos = {d: (lambda payload, d=d: recebidos[d].append(payload)) for d in recebidos}
    return DistribuidorRadar(tmp_path / "envios.json", destinos, ignorados=lambda: ignorados or set()), recebidos


def test_cada_agente_recebe_o_que_precisa(tmp_path: Path) -> None:
    distribuidor, recebidos = _distribuidor(tmp_path)
    envios = distribuidor.distribuir(_ranking(), HOJE, total_lidas=39)
    analise = recebidos[DEST_ANALISE]
    assert [p["produto"] for p in analise] == ["Dieta 21 Dias"]
    assert analise[0]["link_anuncios"] == link_biblioteca_anuncios("Dieta 21 Dias")
    assert "[medido]" in analise[0]["volume"] and "[estimado]" in analise[0]["crescimento"]
    assert [p["produto"] for p in recebidos[DEST_RISCO]] == ["Método Turbo"]
    social = recebidos[DEST_SOCIAL]
    assert social and set(social[0]) == {"nicho", "categoria", "angulo"}
    assert len(recebidos[DEST_DIRETOR]) == 1 and len(recebidos[DEST_MENSAGEIRO]) == 1
    assert all(e.status == "enviado" for e in envios)
    tudo = json.dumps(recebidos, ensure_ascii=False)
    assert TEXTO_DO_CONSUMIDOR not in tudo  # texto de reclamação nunca sai do Radar


def test_nao_reenvia_o_mesmo_produto_no_mesmo_dia(tmp_path: Path) -> None:
    distribuidor, recebidos = _distribuidor(tmp_path)
    distribuidor.distribuir(_ranking(), HOJE, total_lidas=39)
    segundo, recebidos2 = _distribuidor(tmp_path)  # outro processo, mesmo registro em disco
    assert segundo.distribuir(_ranking(), HOJE, total_lidas=39) == []
    assert all(not v for v in recebidos2.values())
    terceiro, recebidos3 = _distribuidor(tmp_path)
    terceiro.distribuir(_ranking(), HOJE + timedelta(days=1), total_lidas=39)
    assert recebidos3[DEST_DIRETOR]


def test_produto_ignorado_nao_e_distribuido(tmp_path: Path) -> None:
    distribuidor, recebidos = _distribuidor(tmp_path, ignorados={"Dieta 21 Dias"})
    distribuidor.distribuir(_ranking(), HOJE, total_lidas=39)
    assert recebidos[DEST_ANALISE] == []
    assert all(p.get("produto") != "Dieta 21 Dias" for p in recebidos[DEST_RISCO])


def test_registro_de_envios_e_falha_de_destino(tmp_path: Path) -> None:
    def quebra(payload: dict) -> None:
        raise RuntimeError("caixa cheia")

    distribuidor = DistribuidorRadar(tmp_path / "envios.json", {DEST_ANALISE: quebra}, ignorados=set)
    envios = distribuidor.distribuir(_ranking(), HOJE, total_lidas=39)
    assert envios and envios[0].status.startswith("falhou")
    registro = json.loads((tmp_path / "envios.json").read_text(encoding="utf-8"))
    assert {"data", "destinatario", "produto", "status"} <= set(registro[0])
    assert distribuidor.historico()[0].destinatario == DEST_ANALISE


def test_caixa_dos_agentes_persiste(tmp_path: Path) -> None:
    caixa = CaixaAgentes(tmp_path / "caixa.json")
    caixa.entregar(DEST_SOCIAL, {"nicho": "saúde", "categoria": "qualidade", "angulo": "x"})
    assert CaixaAgentes(tmp_path / "caixa.json").de(DEST_SOCIAL)[0]["conteudo"]["nicho"] == "saúde"
