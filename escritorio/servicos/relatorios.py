"""Serviço de relatórios: listar, filtrar, ler, exportar e excluir.

Só mexe em arquivos dentro de ``settings.reports_dir``; qualquer caminho fora
dela é recusado (exclusão e exportação inclusive).
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

EXTENSOES = (".md",)
VEREDITOS = ("VALE TESTAR", "TESTAR COM CAUTELA", "NÃO VALE", "DADOS INSUFICIENTES")
FILTRO_TODOS = "todos"
TIPOS = ((FILTRO_TODOS, "Todos"), ("ofertas", "Ofertas"), ("radar", "Radar"), ("social_media", "Social"),
         ("diario", "Diário"))
LIMITE_LEITURA = 400_000  # bytes lidos para o visualizador


@dataclass(slots=True, frozen=True)
class InfoRelatorio:
    caminho: Path
    titulo: str
    tipo: str  # ofertas | radar | social_media | diario
    data: datetime
    veredito: str  # "" quando não se aplica

    @property
    def json(self) -> Path:
        return self.caminho.with_suffix(".json")


class CaminhoForaDaPasta(ValueError):
    """Tentativa de mexer em arquivo fora da pasta de relatórios."""


def _abrir_no_sistema(caminho: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(caminho))  # type: ignore[attr-defined]
    else:
        subprocess.run(["xdg-open", str(caminho)], check=False, timeout=10)


class ServicoRelatorios:
    def __init__(self, pasta: Path, abrir: Callable[[Path], None] = _abrir_no_sistema) -> None:
        self.pasta = Path(pasta)
        self._abrir = abrir

    def _dentro(self, caminho: Path) -> Path:
        real = Path(caminho).resolve()
        if self.pasta.resolve() not in real.parents:
            raise CaminhoForaDaPasta(f"Arquivo fora da pasta de relatórios: {caminho}")
        return real

    def _veredito(self, caminho: Path) -> str:
        json_ = caminho.with_suffix(".json")
        if not json_.exists():
            return ""
        try:
            dados = json.loads(json_.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        veredito = dados.get("veredito") if isinstance(dados, dict) else None
        if isinstance(veredito, dict):
            return str(veredito.get("classe", ""))
        return ""

    def listar(self, busca: str = "", veredito: str = FILTRO_TODOS, tipo: str = FILTRO_TODOS) -> list[InfoRelatorio]:
        if not self.pasta.exists():
            return []
        itens: list[InfoRelatorio] = []
        termo = busca.strip().lower()
        for caminho in self.pasta.rglob("*"):
            if caminho.suffix.lower() not in EXTENSOES or not caminho.is_file():
                continue
            relativo = caminho.relative_to(self.pasta)
            tipo_item = relativo.parts[0] if len(relativo.parts) > 1 else "diario"
            if tipo != FILTRO_TODOS and tipo_item != tipo:
                continue
            classe = self._veredito(caminho) if tipo_item == "ofertas" else ""
            if veredito != FILTRO_TODOS and classe != veredito:
                continue
            titulo = caminho.stem
            if termo and termo not in titulo.lower() and termo not in tipo_item:
                continue
            data = datetime.fromtimestamp(caminho.stat().st_mtime)
            itens.append(InfoRelatorio(caminho, titulo, tipo_item, data, classe))
        return sorted(itens, key=lambda i: i.data, reverse=True)

    def ultimo(self, tipo: str | None = None) -> InfoRelatorio | None:
        for item in self.listar():
            if tipo is None or item.tipo == tipo:
                return item
        return None

    def ler(self, caminho: Path) -> str:
        real = self._dentro(caminho)
        with real.open("rb") as arquivo:
            bruto = arquivo.read(LIMITE_LEITURA)
        texto = bruto.decode("utf-8", errors="replace")
        if real.stat().st_size > LIMITE_LEITURA:
            texto += "\n\n> (relatório cortado no visualizador; abra o arquivo para ver tudo)"
        return texto

    def abrir_pasta(self, caminho: Path | None = None) -> None:
        alvo = self._dentro(caminho).parent if caminho is not None else self.pasta
        self.pasta.mkdir(parents=True, exist_ok=True)
        self._abrir(alvo)

    def abrir(self, caminho: Path) -> None:
        self._abrir(self._dentro(caminho))

    def exportar_json(self, caminho: Path, destino: Path) -> Path:
        """Copia o JSON do relatório para ``destino`` (pasta). Devolve o arquivo criado."""
        origem = self._dentro(Path(caminho).with_suffix(".json"))
        if not origem.exists():
            raise FileNotFoundError(f"Este relatório não tem JSON: {origem.name}")
        destino = Path(destino)
        destino.mkdir(parents=True, exist_ok=True)
        alvo = destino / origem.name
        shutil.copy2(origem, alvo)
        return alvo

    def excluir(self, caminho: Path) -> list[Path]:
        """Exclui o .md e os irmãos (.json, .html) com o mesmo nome. Devolve o que saiu."""
        real = self._dentro(caminho)
        removidos: list[Path] = []
        for sufixo in (".md", ".json", ".html"):
            irmao = real.with_suffix(sufixo)
            if irmao.exists():
                irmao.unlink()
                removidos.append(irmao)
        logger.info("Relatório excluído: %s", real.name)
        return removidos
