"""Serviço de configurações: lê e edita ``config/*.yaml`` linha a linha.

A tela de Configurações nunca reescreve um YAML inteiro: cada valor é trocado
na sua própria linha, e comentários, ordem e linhas em branco ficam como
estavam (os YAML do projeto são documentação para o dono). O leitor é o
mesmo subconjunto de YAML que o resto do projeto usa
(:func:`parse_estimativas_yaml`).
"""

from __future__ import annotations

import logging
import re
from datetime import date
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..orquestrador.nsi_estimador import ErroConfigEstimativas, _sem_comentario, parse_estimativas_yaml

logger = logging.getLogger(__name__)

PASTA_PADRAO = Path(__file__).resolve().parents[2] / "config"

ARQ_INTERFACE = "interface.yaml"
ARQ_ESTIMATIVAS = "estimativas.yaml"
ARQ_FONTES = "fontes_ofertas.yaml"
ARQ_RADAR = "radar_reclamacoes.yaml"

GRUPO_INTERFACE = "Interface e Natal"
GRUPO_GERACAO = "Material original"
GRUPO_FONTES = "Fontes de ofertas ativas"
GRUPO_PREMISSAS = "Premissas de estimativa"
GRUPO_RADAR = "Radar de Reclamações"

MODOS_NATAL = ("auto", "ligado", "desligado")
AGENTES_GORRO_PADRAO = ("diretor", "mensageiro", "verificador", "tesoureiro", "analista_metricas", "social")
QTD_GORROS_PADRAO = len(AGENTES_GORRO_PADRAO)
INDENTACAO = 2
RE_HORARIO = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
CARACTERES_PROIBIDOS = ('"', "\n", "\r")

MODELO_INTERFACE = """# Preferências da interface do Escritório (editáveis pela tela Configurações)
#
# A tela troca cada valor na própria linha: estes comentários continuam aqui.

natal:
  modo: "ligado"          # auto (1 dez a 6 jan) | ligado | desligado
  agentes_com_gorro: "{gorros}"   # ids separados por vírgula
""".format(gorros=", ".join(AGENTES_GORRO_PADRAO))

MOTIVO_RADAR_PADRAO = "bloqueio: verificação do Cloudflare (HTTP 403) em 2026-12-02; termos de uso ilegíveis por automação"
PLATAFORMAS_RADAR: tuple[tuple[str, str, str], ...] = (
    ("hotmart", "Hotmart", "hotmart"),
    ("kiwify", "Kiwify", "kiwify"),
    ("eduzz", "Eduzz", "eduzz"),
    ("monetizze", "Monetizze", "monetizze"),
    ("braip", "Braip", "braip"),
    ("ticto", "Ticto", "ticto"),
    ("perfectpay", "Perfect Pay", "perfect-pay"),
    ("lastlink", "Lastlink", "lastlink"),
    ("cakto", "Cakto", "cakto"),
    ("yampi", "Yampi", "yampi"),
    ("appmax", "Appmax", "appmax"),
)


def _modelo_radar() -> str:
    partes = ["""# Radar de Reclamações (Reclame Aqui) — docs/radar_reclamacoes.md
#
# O Radar lê só páginas públicas de empresa (/empresa/<slug>/) e as listas de
# reclamações delas. Nunca /busca/, /respondendo/, /confieaqui/ nem /reclamar/.
# Ritmo fixo, robots.txt respeitado, sem contornar bloqueio: se o site
# bloquear, a plataforma passa para o modo assistido (página salva pelo dono).
# Nenhum dado pessoal de consumidor é guardado.

coleta:
  automatica: false       # desligada: o site bloqueia automação e os termos não puderam ser lidos
                          # (docs/radar_reclamacoes_termos.md). false = só modo assistido.
  janela_dias: 3          # reclamações dos últimos N dias
  intervalo_s: 3.0        # 1 requisição a cada N segundos
  max_paginas: 10         # páginas por plataforma por execução
  timeout_s: 20.0
  user_agent: "apex-zero-radar/1.0 (+agente local de pesquisa; respeita robots.txt)"

agendamento:
  ativo: true
  horario: "08:00"        # HH:MM, horário local

ranking:
  peso_volume: 35         # pesos da nota de oportunidade (somam 100)
  peso_crescimento: 30
  peso_plataformas: 15
  peso_gravidade: 20
  limite_graves: 0.4      # acima desta fração de graves a classe é ALERTA
  minimo_reclamacoes: 3   # abaixo disso: DADOS INSUFICIENTES
  oportunidade_min: 55    # nota mínima para OPORTUNIDADE
  volume_referencia: 20   # volume de 7 dias que vale nota cheia

# Plataformas: o Radar abre /empresa/<slug>/ e confirma o slug na primeira
# execução. Slug não confirmado fica ativo: false.
"""]
    for chave, nome, slug in PLATAFORMAS_RADAR:
        partes.append(
            f"plataforma_{chave}:\n"
            f'  nome: "{nome}"\n'
            f'  slug: "{slug}"\n'
            "  ativo: false\n"
            "  confirmado: false\n"
            '  modo: "assistido"     # automatico | assistido\n'
            f'  motivo: "{MOTIVO_RADAR_PADRAO}"\n'
        )
    return "\n".join(partes)


MODELOS: dict[str, Callable[[], str]] = {
    ARQ_INTERFACE: lambda: MODELO_INTERFACE,
    ARQ_RADAR: _modelo_radar,
}


class ChaveNaoEncontrada(KeyError):
    """O caminho pedido não existe no YAML."""


# ===================================================================== YAML linha a linha

def formatar_escalar(valor: Any) -> str:
    """Valor Python → texto YAML do subconjunto do projeto."""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        return repr(valor)
    texto = str(valor)
    if any(c in texto for c in CARACTERES_PROIBIDOS):
        raise ValueError("Texto com aspas ou quebra de linha não cabe neste YAML.")
    return f'"{texto}"'


def _trocar_valor(linha: str, valor: Any) -> str:
    fim = "\r\n" if linha.endswith("\r\n") else ("\n" if linha.endswith("\n") else "")
    bruta = linha[: len(linha) - len(fim)]
    sem = _sem_comentario(bruta)
    comentario = bruta[len(sem):]
    prefixo = sem[: sem.index(":") + 1]
    return f"{prefixo} {formatar_escalar(valor)}{comentario}{fim}"


def editar_yaml(texto: str, caminho: tuple[str, ...], valor: Any) -> str:
    """Troca o valor de ``caminho`` (1 ou 2 níveis) mantendo o resto do texto intacto."""
    if not 1 <= len(caminho) <= 2:
        raise ValueError("Caminho de configuração com 1 ou 2 níveis.")
    linhas = texto.splitlines(keepends=True)
    na_secao = False
    for indice, linha in enumerate(linhas):
        sem = _sem_comentario(linha.rstrip("\r\n"))
        if not sem.strip() or ":" not in sem:
            continue
        recuo = len(sem) - len(sem.lstrip(" "))
        chave = sem.strip().split(":", 1)[0].strip()
        if recuo == 0:
            na_secao = chave == caminho[0] and len(caminho) == 2
            if chave == caminho[0] and len(caminho) == 1:
                linhas[indice] = _trocar_valor(linha, valor)
                return "".join(linhas)
            continue
        if na_secao and recuo == INDENTACAO and chave == caminho[1]:
            linhas[indice] = _trocar_valor(linha, valor)
            return "".join(linhas)
    raise ChaveNaoEncontrada(".".join(caminho))


def _ler(dados: dict[str, Any], caminho: tuple[str, ...]) -> Any:
    atual: Any = dados
    for parte in caminho:
        if not isinstance(atual, dict) or parte not in atual:
            raise ChaveNaoEncontrada(".".join(caminho))
        atual = atual[parte]
    return atual


# ===================================================================== campos

def _numero(texto: str) -> float:
    return float(texto.strip().replace(",", "."))


@dataclass(slots=True, frozen=True)
class CampoConfig:
    ident: str
    rotulo: str
    grupo: str
    arquivo: str
    caminho: tuple[str, ...]
    tipo: str  # booleano | fracao | numero | inteiro | escolha | horario | lista_agentes
    padrao: Any
    minimo: float | None = None
    maximo: float | None = None
    opcoes: tuple[str, ...] = ()
    ajuda: str = ""

    def converter(self, entrada: Any) -> tuple[Any, str | None]:
        """Texto digitado (ou valor) → (valor, erro). Erro é a mensagem inline."""
        if self.tipo == "booleano":
            if isinstance(entrada, bool):
                return entrada, None
            texto = str(entrada).strip().lower()
            if texto in ("true", "false"):
                return texto == "true", None
            return None, "Use ligado ou desligado."
        texto = str(entrada).strip()
        if self.tipo == "escolha":
            return (texto, None) if texto in self.opcoes else (None, f"Escolha: {', '.join(self.opcoes)}.")
        if self.tipo == "horario":
            return (texto, None) if RE_HORARIO.match(texto) else (None, "Use HH:MM (ex.: 08:00).")
        if self.tipo == "lista_agentes":
            return self._lista(texto)
        return self._numerico(texto)

    def _lista(self, texto: str) -> tuple[Any, str | None]:
        ids = tuple(dict.fromkeys(p.strip() for p in texto.split(",") if p.strip()))
        invalidos = [i for i in ids if self.opcoes and i not in self.opcoes]
        if invalidos:
            return None, f"Agente desconhecido: {', '.join(invalidos)}."
        return ", ".join(ids), None

    def _numerico(self, texto: str) -> tuple[Any, str | None]:
        if not texto:
            return None, "Digite um número."
        try:
            numero = _numero(texto)
        except ValueError:
            return None, "Digite só o número (ex.: 0,08)."
        if self.tipo == "inteiro":
            if numero != int(numero):
                return None, "Use um número inteiro."
            numero = int(numero)
        if self.minimo is not None and numero < self.minimo:
            return None, f"Mínimo: {self.minimo:g}."
        if self.maximo is not None and numero > self.maximo:
            return None, f"Máximo: {self.maximo:g}."
        return (int(numero) if self.tipo == "inteiro" else float(numero)), None

    def exibir(self, valor: Any) -> str:
        if self.tipo == "booleano":
            return "true" if valor else "false"
        if isinstance(valor, float):
            return f"{valor:g}".replace(".", ",")
        return str(valor)


def _campos_fixos(agentes_validos: tuple[str, ...]) -> list[CampoConfig]:
    i, e, r = ARQ_INTERFACE, ARQ_ESTIMATIVAS, ARQ_RADAR
    return [
        CampoConfig("natal.modo", "Modo Natal", GRUPO_INTERFACE, i, ("natal", "modo"), "escolha", "ligado",
                    opcoes=MODOS_NATAL, ajuda="auto liga de 1 dez a 6 jan."),
        CampoConfig("natal.agentes_com_gorro", "Agentes com gorro", GRUPO_INTERFACE, i,
                    ("natal", "agentes_com_gorro"), "lista_agentes", ", ".join(AGENTES_GORRO_PADRAO),
                    opcoes=agentes_validos, ajuda="Ids separados por vírgula."),
        CampoConfig("material.perguntar_antes_de_gerar", "Perguntar antes de gerar material", GRUPO_GERACAO, e,
                    ("material", "perguntar_antes_de_gerar"), "booleano", True),
        CampoConfig("margem.taxas", "Taxas (fração)", GRUPO_PREMISSAS, e, ("margem", "taxas"), "fracao", 0.08,
                    0.0, 0.9),
        CampoConfig("margem.reembolso", "Reembolso (fração)", GRUPO_PREMISSAS, e, ("margem", "reembolso"), "fracao",
                    0.05, 0.0, 0.9),
        CampoConfig("margem.lucro_desejado", "Lucro desejado (fração)", GRUPO_PREMISSAS, e,
                    ("margem", "lucro_desejado"), "fracao", 0.3, 0.0, 0.95),
        CampoConfig("ctr", "CTR (fração)", GRUPO_PREMISSAS, e, ("ctr",), "fracao", 0.01, 0.0001, 1.0),
        CampoConfig("cvr", "CVR (fração)", GRUPO_PREMISSAS, e, ("cvr",), "fracao", 0.02, 0.0001, 1.0),
        CampoConfig("cpm", "CPM (R$)", GRUPO_PREMISSAS, e, ("cpm",), "numero", 20.0, 0.1, 10_000.0),
        CampoConfig("orcamento.n_criativos", "Criativos no teste", GRUPO_PREMISSAS, e, ("orcamento", "n_criativos"),
                    "inteiro", 3, 1, 20),
        CampoConfig("orcamento.k_cpa", "k × CPA alvo", GRUPO_PREMISSAS, e, ("orcamento", "k_cpa"), "numero", 2.5,
                    0.5, 10.0),
        CampoConfig("orcamento.faixa_minima", "Orçamento mínimo (R$)", GRUPO_PREMISSAS, e,
                    ("orcamento", "faixa_minima"), "numero", 50.0, 0.0, 100_000.0),
        CampoConfig("orcamento.faixa_recomendada", "Orçamento recomendado (R$)", GRUPO_PREMISSAS, e,
                    ("orcamento", "faixa_recomendada"), "numero", 150.0, 0.0, 100_000.0),
        CampoConfig("radar.automatica", "Coleta automática", GRUPO_RADAR, r, ("coleta", "automatica"), "booleano",
                    False, ajuda="Desligada: só modo assistido (o site bloqueia automação)."),
        CampoConfig("radar.agendamento", "Atualizar todo dia", GRUPO_RADAR, r, ("agendamento", "ativo"), "booleano",
                    True),
        CampoConfig("radar.horario", "Horário diário", GRUPO_RADAR, r, ("agendamento", "horario"), "horario",
                    "08:00"),
        CampoConfig("radar.janela_dias", "Janela (dias)", GRUPO_RADAR, r, ("coleta", "janela_dias"), "inteiro", 3,
                    1, 30),
    ]


# ===================================================================== serviço

class ServicoConfiguracoes:
    """Valores em memória + gravação linha a linha. ``salvar`` grava o que mudou."""

    def __init__(self, pasta: Path = PASTA_PADRAO, *, agentes_validos: tuple[str, ...] = ()) -> None:
        self.pasta = Path(pasta)
        self.agentes_validos = agentes_validos
        self.erros_leitura: list[str] = []
        self._garantir_arquivos()
        self._campos = _campos_fixos(agentes_validos) + self._campos_fontes()
        self._por_id = {c.ident: c for c in self._campos}
        self._salvos: dict[str, Any] = {}
        self._valores: dict[str, Any] = {}
        self.recarregar()

    # ------------------------------------------------------------ arquivos

    def _garantir_arquivos(self) -> None:
        self.pasta.mkdir(parents=True, exist_ok=True)
        for nome, modelo in MODELOS.items():
            caminho = self.pasta / nome
            if not caminho.exists():
                caminho.write_text(modelo(), encoding="utf-8")

    def _dados(self, arquivo: str) -> dict[str, Any]:
        caminho = self.pasta / arquivo
        try:
            return parse_estimativas_yaml(caminho.read_text(encoding="utf-8"))
        except (OSError, ErroConfigEstimativas) as exc:
            self.erros_leitura.append(f"{arquivo}: {exc}")
            logger.warning("Config %s ilegível (%s); usando padrões.", arquivo, exc)
            return {}

    def _campos_fontes(self) -> list[CampoConfig]:
        dados = self._dados(ARQ_FONTES)
        return [
            CampoConfig(f"fonte.{chave}", str(valor.get("nome", chave)), GRUPO_FONTES, ARQ_FONTES, (chave, "ativa"),
                        "booleano", True, ajuda=str(valor.get("metodo", "")))
            for chave, valor in dados.items() if isinstance(valor, dict) and "ativa" in valor
        ]

    def recarregar(self) -> None:
        self.erros_leitura = []
        cache: dict[str, dict[str, Any]] = {}
        for campo in self._campos:
            dados = cache.setdefault(campo.arquivo, self._dados(campo.arquivo))
            try:
                bruto = _ler(dados, campo.caminho)
            except ChaveNaoEncontrada:
                bruto = campo.padrao
            valor, erro = campo.converter(bruto)
            self._salvos[campo.ident] = campo.padrao if erro else valor
        self._valores = dict(self._salvos)

    # ------------------------------------------------------------ consulta e edição

    def campos(self) -> list[CampoConfig]:
        return list(self._campos)

    def campo(self, ident: str) -> CampoConfig:
        return self._por_id[ident]

    def valor(self, ident: str) -> Any:
        return self._valores[ident]

    def definir(self, ident: str, entrada: Any) -> str | None:
        """Valida e guarda em memória. Devolve a mensagem de erro inline (ou None)."""
        campo = self._por_id[ident]
        valor, erro = campo.converter(entrada)
        if erro is None:
            self._valores[ident] = valor
        return erro

    def pendente(self) -> bool:
        return self._valores != self._salvos

    def descartar(self) -> None:
        self._valores = dict(self._salvos)

    def salvar(self) -> list[str]:
        """Grava cada valor alterado na sua linha. Devolve os ids gravados."""
        mudados = [c for c in self._campos if self._valores[c.ident] != self._salvos[c.ident]]
        por_arquivo: dict[str, list[CampoConfig]] = {}
        for campo in mudados:
            por_arquivo.setdefault(campo.arquivo, []).append(campo)
        for arquivo, campos in por_arquivo.items():
            caminho = self.pasta / arquivo
            texto = caminho.read_text(encoding="utf-8")
            for campo in campos:
                texto = editar_yaml(texto, campo.caminho, self._valores[campo.ident])
            temporario = caminho.with_suffix(".tmp")
            temporario.write_text(texto, encoding="utf-8", newline="")
            temporario.replace(caminho)
        for campo in mudados:
            self._salvos[campo.ident] = self._valores[campo.ident]
        return [c.ident for c in mudados]

    def restaurar_padrao(self) -> list[str]:
        for campo in self._campos:
            self._valores[campo.ident] = campo.padrao
        return self.salvar()

    # ------------------------------------------------------------ atalhos usados pelo app

    def modo_natal(self) -> str:
        return str(self._salvos["natal.modo"])

    def alternar_natal(self, ativo_agora: bool | None = None) -> str:
        """Botão da barra superior: liga/desliga na hora e grava (só esse valor).

        ``ativo_agora`` é o estado visível (o modo auto pode estar fora da época).
        """
        ativo = self.modo_natal() in ("ligado", "auto") if ativo_agora is None else ativo_agora
        novo = "desligado" if ativo else "ligado"
        self._valores["natal.modo"] = novo
        anteriores = {k: v for k, v in self._valores.items() if k != "natal.modo" and v != self._salvos[k]}
        for chave in anteriores:
            self._valores[chave] = self._salvos[chave]
        self.salvar()
        self._valores.update(anteriores)
        return novo

    def agentes_com_gorro(self) -> tuple[str, ...]:
        return tuple(p.strip() for p in str(self._salvos["natal.agentes_com_gorro"]).split(",") if p.strip())

    def perguntar_antes_de_gerar(self) -> bool:
        return bool(self._salvos["material.perguntar_antes_de_gerar"])

    def radar_horario(self) -> str:
        return str(self._salvos["radar.horario"])

    def radar_agendado(self) -> bool:
        return bool(self._salvos["radar.agendamento"])


DIA_FIM_NATAL = 6  # o modo auto vai de 1º de dezembro a 6 de janeiro
MES_DEZEMBRO, MES_JANEIRO = 12, 1


def natal_ativo(modo: str, hoje: date) -> bool:
    if modo == "ligado":
        return True
    if modo != "auto":
        return False
    return hoje.month == MES_DEZEMBRO or (hoje.month == MES_JANEIRO and hoje.day <= DIA_FIM_NATAL)
