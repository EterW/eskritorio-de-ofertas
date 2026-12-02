"""Configuração de publicação do agente Social Media (PASSO 5).

Lê ``config/publicacao.yaml`` — modos por conta, limites, janela de horário e
o kill switch. O padrão é MANUAL com ``dry_run: true``: nada sai do PC sem
confirmação do dono.

O parser é um subconjunto mínimo de YAML escrito para este arquivo (mapa de
topo + listas de mapas). Não depende de PyYAML, que não está no
``requirements.txt`` do projeto.

Credenciais NÃO moram aqui. Este arquivo tem nome de conta, modo e limites —
nunca token. O token chega pelo mecanismo de segredos (env/``.env.age``) e é
injetado pelo serviço em tempo de uso.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MODO_MANUAL = "manual"
MODO_AGENDADO = "agendado"
MODO_AUTOMATICO = "automatico"

MODOS_VALIDOS: tuple[str, ...] = (MODO_MANUAL, MODO_AGENDADO, MODO_AUTOMATICO)

REDE_INSTAGRAM = "instagram"
REDE_TIKTOK = "tiktok"
REDE_YOUTUBE = "youtube"
REDES_VALIDAS: tuple[str, ...] = (REDE_INSTAGRAM, REDE_TIKTOK, REDE_YOUTUBE)

CAMINHO_PADRAO = Path(__file__).resolve().parents[2] / "config" / "publicacao.yaml"

MAX_POR_DIA_PADRAO = 5
INTERVALO_MIN_MIN_PADRAO = 60
JANELA_PADRAO = "09:00-21:00"


class ErroConfigPublicacao(ValueError):
    """Configuração de publicação ausente ou inválida."""


@dataclass(slots=True)
class ContaPublicacao:
    """Uma conta do dono em uma rede."""

    nome: str
    rede: str = REDE_INSTAGRAM
    modo: str = MODO_MANUAL
    auto_confirmado: bool = False
    max_por_dia: int = MAX_POR_DIA_PADRAO
    intervalo_min_min: int = INTERVALO_MIN_MIN_PADRAO
    janela: str = JANELA_PADRAO
    id_publico: str = ""  # ex.: ig_user_id. Não é segredo.

    @property
    def exige_midia(self) -> bool:
        """Instagram só publica texto em legenda; vídeo/carrossel exigem mídia."""
        return self.rede == REDE_INSTAGRAM


@dataclass(slots=True)
class ConfigPublicacao:
    """Configuração completa de publicação."""

    modo_padrao: str = MODO_MANUAL
    dry_run: bool = True
    conector_padrao: str = REDE_INSTAGRAM
    parar: bool = False
    contas: list[ContaPublicacao] = field(default_factory=list)
    caminho: Path | None = None

    @classmethod
    def padrao(cls) -> "ConfigPublicacao":
        return cls()

    def conta(self, nome: str) -> ContaPublicacao | None:
        for conta in self.contas:
            if conta.nome == nome:
                return conta
        return None

    def modo_da_conta(self, conta: str | None) -> str:
        """Modo efetivo: o da conta, senão o padrão global."""
        if conta:
            achada = self.conta(conta)
            if achada is not None:
                return achada.modo
        return self.modo_padrao

    def to_yaml(self) -> str:
        """Serializa no mesmo formato que o loader lê."""
        linhas = [
            f"modo_padrao: {self.modo_padrao}",
            f"dry_run: {str(self.dry_run).lower()}",
            f"conector: {self.conector_padrao}",
            f"parar: {str(self.parar).lower()}",
        ]
        if not self.contas:
            linhas.append("contas: []")
            return "\n".join(linhas) + "\n"

        linhas.append("contas:")
        for conta in self.contas:
            linhas.append(f"  - nome: {conta.nome}")
            linhas.append(f"    rede: {conta.rede}")
            linhas.append(f"    modo: {conta.modo}")
            linhas.append(f"    auto_confirmado: {str(conta.auto_confirmado).lower()}")
            linhas.append(f"    max_por_dia: {conta.max_por_dia}")
            linhas.append(f"    intervalo_min_min: {conta.intervalo_min_min}")
            linhas.append(f"    janela: {conta.janela}")
            if conta.id_publico:
                linhas.append(f"    id_publico: {conta.id_publico}")
        return "\n".join(linhas) + "\n"


# ===== Parser YAML mínimo =====

_ESCALAR = re.compile(r"""^(?P<valor>"[^"]*"|'[^']*'|[^:#]+?)\s*(?:#.*)?$""")
_JANELA = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)\s*-\s*([01]\d|2[0-3]):([0-5]\d)$")


def _sem_comentario(linha: str) -> str:
    resultado: list[str] = []
    aspas: str | None = None
    for indice, caractere in enumerate(linha):
        if aspas is None and caractere in ("'", '"'):
            aspas = caractere
            resultado.append(caractere)
            continue
        if aspas is not None and caractere == aspas:
            aspas = None
            resultado.append(caractere)
            continue
        if aspas is None and caractere == "#":
            break
        resultado.append(caractere)
    return "".join(resultado).rstrip()


def _escalar(valor: str, linha: int) -> Any:
    texto = valor.strip()
    if not texto:
        return ""
    if texto[0] == '"' and texto[-1] == '"' and len(texto) >= 2:
        return texto[1:-1]
    if texto[0] == "'" and texto[-1] == "'" and len(texto) >= 2:
        return texto[1:-1]
    if texto in ("true", "True", "yes"):
        return True
    if texto in ("false", "False", "no"):
        return False
    if texto == "[]":
        return []
    if texto.startswith("[") and texto.endswith("]"):
        interno = texto[1:-1].strip()
        if not interno:
            return []
        return [_escalar(parte, linha) for parte in interno.split(",")]
    try:
        return int(texto)
    except ValueError:
        pass
    try:
        return float(texto)
    except ValueError:
        pass
    return texto


def _parse_publicacao_yaml(texto: str) -> dict[str, Any]:
    """Lê o subconjunto de YAML do arquivo de publicação.

    Aceita: mapa de topo com escalares, a chave ``contas`` como lista de mapas
    indentados e comentários ``#``.
    """
    dados: dict[str, Any] = {}
    em_contas = False
    conta_atual: dict[str, Any] | None = None

    for numero, linha_bruta in enumerate(texto.splitlines(), start=1):
        if "\t" in linha_bruta:
            raise ErroConfigPublicacao(f"Linha {numero}: tabulação não é permitida no YAML.")

        linha = _sem_comentario(linha_bruta)
        if not linha.strip():
            continue

        indentacao = len(linha) - len(linha.lstrip(" "))
        conteudo = linha.strip()

        if indentacao == 0:
            em_contas = False
            conta_atual = None
            if conteudo == "contas: []":
                dados["contas"] = []
                continue
            if conteudo.endswith(":") and conteudo[:-1].strip():
                chave = conteudo[:-1].strip()
                em_contas = chave == "contas"
                if em_contas:
                    dados.setdefault("contas", [])
                else:
                    dados[chave] = {}
                continue
            if ":" not in conteudo:
                raise ErroConfigPublicacao(
                    f"Linha {numero}: esperado 'chave: valor', veio {conteudo!r}."
                )
            chave, _, valor = conteudo.partition(":")
            chave = chave.strip()
            if not chave:
                raise ErroConfigPublicacao(f"Linha {numero}: propriedade sem nome.")
            dados[chave] = _escalar(valor, numero)
            continue

        if not em_contas:
            raise ErroConfigPublicacao(
                f"Linha {numero}: indentação inesperada fora de 'contas' ({indentacao} espaços)."
            )

        if conteudo.startswith("- "):
            conta_atual = {}
            dados["contas"].append(conta_atual)
            conteudo = conteudo[2:].strip()
            if not conteudo:
                continue
        elif conta_atual is None:
            raise ErroConfigPublicacao(f"Linha {numero}: propriedade sem conta.")

        if ":" not in conteudo:
            raise ErroConfigPublicacao(
                f"Linha {numero}: esperado 'chave: valor', veio {conteudo!r}."
            )
        chave, _, valor = conteudo.partition(":")
        chave = chave.strip()
        if not chave:
            raise ErroConfigPublicacao(f"Linha {numero}: propriedade sem nome.")
        conta_atual[chave] = _escalar(valor.strip(), numero)

    return dados


def _validar_modo(modo: Any, linha: str) -> str:
    texto = str(modo).strip().lower()
    if texto not in MODOS_VALIDOS:
        raise ErroConfigPublicacao(
            f"{linha}: modo inválido {texto!r}. Use {', '.join(MODOS_VALIDOS)}."
        )
    return texto


def _validar_janela(janela: Any) -> str:
    texto = str(janela).strip()
    if not _JANELA.match(texto):
        raise ErroConfigPublicacao(f"Janela de horário inválida: {texto!r}. Use HH:MM-HH:MM.")
    return texto


def carregar_config_publicacao(caminho: Path | str | None = None) -> ConfigPublicacao:
    """Lê a configuração. Arquivo ausente → padrões (manual + dry_run)."""
    alvo = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    if not alvo.exists():
        return ConfigPublicacao()

    try:
        texto = alvo.read_text(encoding="utf-8")
    except OSError as exc:
        raise ErroConfigPublicacao(f"Não consegui ler {alvo}: {exc}") from exc

    dados = _parse_publicacao_yaml(texto)

    modo_padrao = _validar_modo(dados.get("modo_padrao", MODO_MANUAL), "modo_padrao")
    dry_run = bool(dados.get("dry_run", True))
    conector = str(dados.get("conector", REDE_INSTAGRAM)).strip().lower()
    if conector not in REDES_VALIDAS:
        raise ErroConfigPublicacao(
            f"conector inválido {conector!r}. Use {', '.join(REDES_VALIDAS)}."
        )
    parar = bool(dados.get("parar", False))

    contas: list[ContaPublicacao] = []
    for bruto in dados.get("contas") or []:
        if not isinstance(bruto, dict):
            raise ErroConfigPublicacao("Cada conta precisa ser um mapa com 'nome'.")
        nome = str(bruto.get("nome", "")).strip()
        if not nome:
            raise ErroConfigPublicacao("Conta sem nome.")
        rede = str(bruto.get("rede", REDE_INSTAGRAM)).strip().lower()
        if rede not in REDES_VALIDAS:
            raise ErroConfigPublicacao(
                f"Conta {nome!r}: rede inválida {rede!r}. Use {', '.join(REDES_VALIDAS)}."
            )
        contas.append(
            ContaPublicacao(
                nome=nome,
                rede=rede,
                modo=_validar_modo(bruto.get("modo", modo_padrao), f"conta {nome!r} modo"),
                auto_confirmado=bool(bruto.get("auto_confirmado", False)),
                max_por_dia=int(bruto.get("max_por_dia", MAX_POR_DIA_PADRAO)),
                intervalo_min_min=int(bruto.get("intervalo_min_min", INTERVALO_MIN_MIN_PADRAO)),
                janela=_validar_janela(bruto.get("janela", JANELA_PADRAO)),
                id_publico=str(bruto.get("id_publico", "")).strip(),
            )
        )

    return ConfigPublicacao(
        modo_padrao=modo_padrao,
        dry_run=dry_run,
        conector_padrao=conector,
        parar=parar,
        contas=contas,
        caminho=alvo,
    )
