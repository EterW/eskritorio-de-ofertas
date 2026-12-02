"""Radar de Reclamações — distribuição dos resultados aos outros agentes.

Cada destinatário recebe só o que precisa:

* Análise de Ofertas: OPORTUNIDADE (produto, plataformas, volume, crescimento e
  o link de busca na Biblioteca de Anúncios da Meta) — entra na lista de ofertas;
* Revisor de Risco (Compliance): ALERTA (produto, plataformas, % graves, categorias);
* Social Media: nicho, categoria e ângulo — nunca o texto da reclamação;
* Diretor: resumo do dia; Mensageiro: resumo curto (fila existente, canal LOCAL).

Nada é reenviado para o mesmo destinatário no mesmo dia; produto ignorado pelo
dono não sai. Cada envio fica registrado (data, destinatário, produto, status).
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from .radar_analise import (
    CAT_ACESSO,
    CAT_COBRANCA,
    CAT_ENGANOSA,
    CAT_NAO_ENTREGUE,
    CAT_QUALIDADE,
    CAT_REEMBOLSO,
    CAT_SUPORTE,
    CLASSE_ALERTA,
    CLASSE_OBSERVAR,
    CLASSE_OPORTUNIDADE,
    ItemRanking,
    normalizar,
)

logger = logging.getLogger(__name__)

DEST_ANALISE = "Análise de Ofertas"
DEST_RISCO = "Revisor de Risco"
DEST_SOCIAL = "Social Media"
DEST_DIRETOR = "Diretor"
DEST_MENSAGEIRO = "Mensageiro"
PRODUTO_RESUMO = "(resumo do dia)"
STATUS_ENVIADO = "enviado"
MAX_NO_RESUMO = 5
URL_BIBLIOTECA = "https://www.facebook.com/ads/library/"

ANGULOS: dict[str, str] = {
    CAT_ACESSO: "acesso imediato e simples, mostrado no próprio vídeo",
    CAT_REEMBOLSO: "garantia clara e reembolso sem burocracia",
    CAT_COBRANCA: "preço transparente, sem cobrança surpresa",
    CAT_NAO_ENTREGUE: "entrega comprovada: mostre o que a pessoa recebe",
    CAT_ENGANOSA: "promessa realista, com prova e sem exagero",
    CAT_QUALIDADE: "conteúdo atualizado e aprofundado",
    CAT_SUPORTE: "suporte humano e rápido como diferencial",
}
ANGULO_PADRAO = "experiência de compra clara do começo ao fim"
NICHOS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("saúde e emagrecimento", ("dieta", "emagrec", "fitness", "treino", "saude", "jejum")),
    ("finanças e renda extra", ("renda", "dinheiro", "invest", "trade", "cripto", "financ", "lucro")),
    ("marketing digital", ("trafego", "marketing", "afiliad", "lancamento", "copy", "instagram", "turbo")),
    ("relacionamentos", ("conquista", "relacionamento", "namoro", "casamento")),
    ("educação e concursos", ("concurso", "enem", "ingles", "idioma", "estudo")),
)
NICHO_PADRAO = "geral"


def link_biblioteca_anuncios(produto: str) -> str:
    """Busca pública na Biblioteca de Anúncios (o Radar só monta o link; quem abre é o dono)."""
    return URL_BIBLIOTECA + "?" + urlencode({"active_status": "active", "ad_type": "all", "country": "BR",
                                             "q": produto, "search_type": "keyword_unordered"})


def nicho_do_produto(produto: str) -> str:
    texto = normalizar(produto)
    return next((nicho for nicho, chaves in NICHOS if any(c in texto for c in chaves)), NICHO_PADRAO)


def _categoria_principal(item: ItemRanking) -> str:
    return max(item.categorias.items(), key=lambda kv: kv[1])[0] if item.categorias else ""


# ----------------------------------------------------------------- caixa interna


class CaixaAgentes:
    """Fila interna de mensagens para os agentes (arquivo local, sem rede)."""

    def __init__(self, caminho: Path) -> None:
        self.caminho = Path(caminho)

    def _ler(self) -> list[dict[str, Any]]:
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return dados if isinstance(dados, list) else []

    def entregar(self, destinatario: str, conteudo: dict[str, Any]) -> None:
        itens = self._ler()
        itens.append({"quando": datetime.now().isoformat(timespec="seconds"), "destinatario": destinatario,
                      "conteudo": conteudo})
        _gravar_json(self.caminho, itens)

    def de(self, destinatario: str) -> list[dict[str, Any]]:
        return [i for i in self._ler() if i.get("destinatario") == destinatario]


def _gravar_json(caminho: Path, dados: Any) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporario, caminho)


# ----------------------------------------------------------------- distribuidor


@dataclass(slots=True, frozen=True)
class EnvioRadar:
    data: str
    destinatario: str
    produto: str
    status: str
    detalhe: str = ""


def _payload_analise(item: ItemRanking) -> dict[str, Any]:
    return {"produto": item.produto, "plataformas": list(item.plataformas),
            "volume": item.volume_7d.formatado(casas=0) + " em 7 dias",
            "crescimento": item.crescimento.formatado(casas=1), "nota": item.nota.formatado(casas=1),
            "link_anuncios": link_biblioteca_anuncios(item.produto)}


def _payload_risco(item: ItemRanking) -> dict[str, Any]:
    return {"produto": item.produto, "plataformas": list(item.plataformas),
            "pct_graves": item.pct_graves.formatado(casas=1), "categorias": dict(item.categorias)}


def _payload_social(item: ItemRanking) -> dict[str, Any]:
    categoria = _categoria_principal(item)
    return {"nicho": nicho_do_produto(item.produto), "categoria": categoria,
            "angulo": ANGULOS.get(categoria, ANGULO_PADRAO)}


def resumo_do_dia(ranking: list[ItemRanking], total_lidas: int, curto: bool = False) -> str:
    por_classe = {c: [i for i in ranking if i.classe == c] for c in (CLASSE_OPORTUNIDADE, CLASSE_ALERTA)}
    if curto:
        return (f"Radar: {total_lidas} reclamações lidas [medido]; {len(por_classe[CLASSE_OPORTUNIDADE])} "
                f"oportunidade(s), {len(por_classe[CLASSE_ALERTA])} alerta(s).")
    linhas = [f"Radar de Reclamações — {total_lidas} reclamações lidas [medido]."]
    for classe, itens in por_classe.items():
        if itens:
            nomes = ", ".join(f"{i.produto} (nota {i.nota.formatado(casas=0)})" for i in itens[:MAX_NO_RESUMO])
            linhas.append(f"{classe}: {nomes}")
    return " ".join(linhas)


class DistribuidorRadar:
    def __init__(self, caminho_registro: Path, destinos: dict[str, Callable[[dict[str, Any]], None]], *,
                 ignorados: Callable[[], set[str]]) -> None:
        self.caminho = Path(caminho_registro)
        self.destinos = destinos
        self._ignorados = ignorados

    def historico(self) -> list[EnvioRadar]:
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        campos = EnvioRadar.__dataclass_fields__
        return [EnvioRadar(**{k: str(v) for k, v in d.items() if k in campos}) for d in dados
                if isinstance(d, dict)]

    def _ja_enviado(self, hoje: date) -> set[tuple[str, str]]:
        dia = hoje.isoformat()
        return {(e.destinatario, normalizar(e.produto)) for e in self.historico()
                if e.data.startswith(dia) and e.status == STATUS_ENVIADO}

    def _planejar(self, ranking: list[ItemRanking], total_lidas: int) -> list[tuple[str, str, dict[str, Any]]]:
        ignorados = {normalizar(p) for p in self._ignorados()}
        visiveis = [i for i in ranking if normalizar(i.produto) not in ignorados]
        plano: list[tuple[str, str, dict[str, Any]]] = []
        for item in visiveis:
            if item.classe == CLASSE_OPORTUNIDADE:
                plano.append((DEST_ANALISE, item.produto, _payload_analise(item)))
            if item.classe == CLASSE_ALERTA:
                plano.append((DEST_RISCO, item.produto, _payload_risco(item)))
            if item.classe in (CLASSE_OPORTUNIDADE, CLASSE_OBSERVAR):
                plano.append((DEST_SOCIAL, item.produto, _payload_social(item)))
        if visiveis:
            plano.append((DEST_DIRETOR, PRODUTO_RESUMO, {"resumo": resumo_do_dia(visiveis, total_lidas)}))
            plano.append((DEST_MENSAGEIRO, PRODUTO_RESUMO,
                          {"resumo": resumo_do_dia(visiveis, total_lidas, curto=True)}))
        return plano

    def distribuir(self, ranking: list[ItemRanking], hoje: date, total_lidas: int) -> list[EnvioRadar]:
        enviados = self._ja_enviado(hoje)
        novos: list[EnvioRadar] = []
        for destinatario, produto, payload in self._planejar(ranking, total_lidas):
            destino = self.destinos.get(destinatario)
            if destino is None or (destinatario, normalizar(produto)) in enviados:
                continue
            try:
                destino(payload)
                status, detalhe = STATUS_ENVIADO, ""
            except Exception as exc:  # destino com defeito não derruba a distribuição dos outros
                logger.exception("Falha ao entregar resultado do Radar para %s", destinatario)
                status, detalhe = f"falhou: {exc}", str(exc)
            novos.append(EnvioRadar(hoje.isoformat(), destinatario, produto, status, detalhe))
        if novos:
            _gravar_json(self.caminho, [asdict(e) for e in self.historico() + novos])
        return novos
