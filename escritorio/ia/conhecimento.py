"""Base de conhecimento versionada do agente Social Media (PASSO 1).

Carrega a base em YAML e valida o status de cada fato. Os status aceitos são:

- ``confirmado``: verificado em fonte oficial.
- ``informado``: dito pelo responsável, ainda falta fonte oficial.
- ``confirmar``: não pode ser afirmado como verdade; exige revisão humana.

O projeto não tem dependência de YAML e a instalação é offline, então este
módulo traz um parser mínimo e estrito do subconjunto usado pela base:
mapa de listas de mapas com valores escalares. Formato não suportado é erro
explícito — nunca um palpite silencioso.

Tudo é local: nenhuma rede, nenhum arquivo de segredo lido.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STATUS_CONFIRMADO = "confirmado"
STATUS_INFORMADO = "informado"
STATUS_CONFIRMAR = "confirmar"

STATUS_VALIDOS: tuple[str, ...] = (STATUS_CONFIRMADO, STATUS_INFORMADO, STATUS_CONFIRMAR)

CAMINHO_BASE_PADRAO = Path(__file__).resolve().parents[2] / "config" / "conhecimento" / "fuzenix_orbita.yaml"


class ErroBaseConhecimento(ValueError):
    """Base de conhecimento ausente, ilegível ou com status inválido."""


@dataclass(frozen=True, slots=True)
class Fato:
    """Um fato da base, com a categoria (chave de topo) em que foi declarado."""

    categoria: str
    fato: str
    status: str

    @property
    def confirmado(self) -> bool:
        return self.status == STATUS_CONFIRMADO

    @property
    def informado(self) -> bool:
        return self.status == STATUS_INFORMADO

    @property
    def para_confirmar(self) -> bool:
        return self.status == STATUS_CONFIRMAR

    @property
    def afirmavel(self) -> bool:
        """Fatos confirmado e informado podem ser afirmados pelo agente."""
        return self.status in (STATUS_CONFIRMADO, STATUS_INFORMADO)


@dataclass(frozen=True, slots=True)
class BaseConhecimento:
    """Base carregada, indexada por categoria."""

    fatos: tuple[Fato, ...]
    caminho: Path | None = None

    # ===== Consultas =====

    def listar_por_status(self, status: str) -> list[Fato]:
        """Fatos com o status exato. Status desconhecido devolve lista vazia."""
        return [fato for fato in self.fatos if fato.status == status]

    def listar_por_categoria(self, categoria: str) -> list[Fato]:
        return [fato for fato in self.fatos if fato.categoria == categoria]

    def fatos_para_confirmar(self) -> list[Fato]:
        """Fatos que exigem revisão humana antes de virar afirmação."""
        return self.listar_por_status(STATUS_CONFIRMAR)

    def fatos_afirmaveis(self) -> list[Fato]:
        """Somente confirmado e informado — o que o agente pode afirmar."""
        return [fato for fato in self.fatos if fato.afirmavel]

    def total_por_status(self, status: str) -> int:
        return len(self.listar_por_status(status))

    @property
    def total_fatos(self) -> int:
        return len(self.fatos)

    def buscar_fatos(self, termo: str) -> list[Fato]:
        """Fatos cujo texto contém o termo (comparação sem acento e sem caixa)."""
        alvo = _normalizar(termo)
        if not alvo:
            return []
        return [fato for fato in self.fatos if alvo in _normalizar(fato.fato)]

    def termo_na_base(self, termo: str) -> bool:
        """Diz se o termo pertence à base (exato no texto de algum fato)."""
        alvo = _normalizar(termo)
        if not alvo:
            return False
        return any(alvo in _normalizar(fato.fato) for fato in self.fatos)


# ===== Parser YAML mínimo =====

_ESCALAR = re.compile(r"""^(?P<valor>"[^"]*"|'[^']*'|[^:#]+?)\s*(?:#.*)?$""")


def parse_yaml(texto: str) -> dict[str, Any]:
    """Lê o subconjunto de YAML usado pelas bases do projeto.

    Aceita: mapa de topo, listas de mapas com ``- chave: valor`` e valores
    escalares (aspas simples, duplas ou sem aspas). Comentários ``#`` e
    linhas em branco são ignorados.

    Qualquer estrutura fora desse subconjunto levanta ``ErroBaseConhecimento``.
    """
    dados: dict[str, Any] = {}
    categoria_atual: str | None = None
    item_atual: dict[str, Any] | None = None

    for numero, linha_bruta in enumerate(texto.splitlines(), start=1):
        if "\t" in linha_bruta:
            raise ErroBaseConhecimento(f"Linha {numero}: tabulação não é permitida no YAML.")

        linha = _sem_comentario(linha_bruta)
        if not linha.strip():
            continue

        indentacao = len(linha) - len(linha.lstrip(" "))
        conteudo = linha.strip()

        if indentacao == 0:
            if conteudo.endswith(": []"):
                categoria_atual = conteudo[:-4].strip()
                lista_vazia = True
            elif conteudo.endswith(":"):
                categoria_atual = conteudo[:-1].strip()
                lista_vazia = False
            else:
                raise ErroBaseConhecimento(f"Linha {numero}: esperado 'chave:' no topo, veio {conteudo!r}.")
            if not categoria_atual:
                raise ErroBaseConhecimento(f"Linha {numero}: chave de categoria vazia.")
            if categoria_atual in dados:
                raise ErroBaseConhecimento(f"Linha {numero}: categoria duplicada {categoria_atual!r}.")
            dados[categoria_atual] = []
            item_atual = None
            if lista_vazia:
                continue
            continue

        if categoria_atual is None:
            raise ErroBaseConhecimento(f"Linha {numero}: item sem categoria no topo.")

        if conteudo == "[]":
            if indentacao != 2:
                raise ErroBaseConhecimento(f"Linha {numero}: lista vazia fora da indentação esperada.")
            dados[categoria_atual] = []
            item_atual = None
            continue

        if conteudo.startswith("- "):
            if indentacao != 2:
                raise ErroBaseConhecimento(f"Linha {numero}: item de lista fora da indentação esperada.")
            item_atual = {}
            dados[categoria_atual].append(item_atual)
            conteudo = conteudo[2:].strip()
            if not conteudo:
                continue
        elif item_atual is None:
            raise ErroBaseConhecimento(f"Linha {numero}: propriedade sem item de lista.")
        elif indentacao != 4:
            raise ErroBaseConhecimento(f"Linha {numero}: indentação inesperada ({indentacao} espaços).")

        if ":" not in conteudo:
            raise ErroBaseConhecimento(f"Linha {numero}: esperado 'chave: valor', veio {conteudo!r}.")

        chave, _, valor = conteudo.partition(":")
        chave = chave.strip()
        if not chave:
            raise ErroBaseConhecimento(f"Linha {numero}: propriedade sem nome.")
        item_atual[chave] = _escalar(valor.strip(), numero)

    if not dados:
        raise ErroBaseConhecimento("Base de conhecimento vazia.")

    return dados


def _sem_comentario(linha: str) -> str:
    """Remove comentário fora de aspas."""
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
            if indice == 0 or linha[indice - 1] in (" ", "\t"):
                break
            resultado.append(caractere)
            continue
        resultado.append(caractere)
    return "".join(resultado).rstrip()


def _escalar(valor: str, numero: int) -> str:
    if valor.startswith('"') and valor.endswith('"') and len(valor) >= 2:
        return valor[1:-1]
    if valor.startswith("'") and valor.endswith("'") and len(valor) >= 2:
        return valor[1:-1].replace("''", "'")
    if valor.startswith("[") or valor.startswith("{") or valor.startswith("&") or valor.startswith("*"):
        raise ErroBaseConhecimento(f"Linha {numero}: valor {valor!r} fora do subconjunto suportado.")
    return valor.strip()


# ===== Validação e carga =====


def validar_base(dados: dict[str, Any], caminho: Path | None = None) -> BaseConhecimento:
    """Converte o dict do YAML em :class:`BaseConhecimento`, validando status."""
    fatos: list[Fato] = []

    for categoria, itens in dados.items():
        if not isinstance(itens, list):
            raise ErroBaseConhecimento(f"Categoria {categoria!r}: esperado lista de fatos, veio {type(itens).__name__}.")

        for indice, item in enumerate(itens):
            if not isinstance(item, dict):
                raise ErroBaseConhecimento(f"Categoria {categoria!r}, item {indice}: esperado mapa com 'fato' e 'status'.")

            texto = str(item.get("fato", "")).strip()
            if not texto:
                raise ErroBaseConhecimento(f"Categoria {categoria!r}, item {indice}: campo 'fato' vazio ou ausente.")

            status = str(item.get("status", "")).strip().lower()
            if not status:
                raise ErroBaseConhecimento(f"Categoria {categoria!r}, item {indice}: campo 'status' vazio ou ausente.")
            if status not in STATUS_VALIDOS:
                raise ErroBaseConhecimento(
                    f"Categoria {categoria!r}, item {indice}: status inválido {status!r}. "
                    f"Use um de: {', '.join(STATUS_VALIDOS)}."
                )

            fatos.append(Fato(categoria=categoria, fato=texto, status=status))

    base = BaseConhecimento(fatos=tuple(fatos), caminho=caminho)
    logger.info(
        "Base de conhecimento carregada: %d fatos (%d confirmados, %d informados, %d para confirmar).",
        base.total_fatos,
        base.total_por_status(STATUS_CONFIRMADO),
        base.total_por_status(STATUS_INFORMADO),
        base.total_por_status(STATUS_CONFIRMAR),
    )
    return base


def carregar_base(caminho: Path | str | None = None) -> BaseConhecimento:
    """Carrega e valida a base de conhecimento a partir de um arquivo YAML."""
    arquivo = Path(caminho) if caminho is not None else CAMINHO_BASE_PADRAO

    if not arquivo.exists():
        raise ErroBaseConhecimento(f"Base de conhecimento não encontrada: {arquivo}")

    try:
        texto = arquivo.read_text(encoding="utf-8")
    except OSError as exc:
        raise ErroBaseConhecimento(f"Erro lendo base de conhecimento {arquivo}: {exc}") from exc

    return validar_base(parse_yaml(texto), caminho=arquivo)


def _normalizar(texto: str) -> str:
    """Minúsculas, sem acento, espaços colapsados."""
    decomposto = unicodedata.normalize("NFKD", texto.casefold())
    sem_acento = "".join(caractere for caractere in decomposto if not unicodedata.combining(caractere))
    return " ".join(sem_acento.split())
