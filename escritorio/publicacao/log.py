"""Log local de publicações (PASSO 5).

Grava em JSONL, um registro por tentativa: quando, conta, item, resultado e o
id do post. **Nunca** grava token, senha ou qualquer credencial — o texto
passa por um filtro antes de ser escrito.

O log é a trilha de auditoria do dono: o que saiu, de qual conta, para qual
item e com que resultado.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ia.privacidade_texto import sanitizar_texto

# O filtro de credencial é o mesmo do prompt do LLM (fonte única).
redigir_segredos = sanitizar_texto


@dataclass(slots=True)
class RegistroPublicacao:
    """Uma linha do log de publicação."""

    quando: str
    conta: str
    rede: str
    item_id: str
    resultado: str
    id_publicacao: str = ""
    id_post: str = ""
    modo: str = ""
    dry_run: bool = False
    motivo: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "quando": self.quando,
            "conta": self.conta,
            "rede": self.rede,
            "item_id": self.item_id,
            "resultado": self.resultado,
            "id_publicacao": self.id_publicacao,
            "id_post": self.id_post,
            "modo": self.modo,
            "dry_run": self.dry_run,
            "motivo": self.motivo,
            "extras": dict(self.extras),
        }


class LogPublicacao:
    """Log de publicações em arquivo JSONL local."""

    def __init__(self, caminho: Path | str) -> None:
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)

    def registrar(self, registro: RegistroPublicacao) -> RegistroPublicacao:
        """Grava um registro. O texto passa pelo filtro de segredo antes."""
        limpo = RegistroPublicacao(
            quando=registro.quando,
            conta=redigir_segredos(registro.conta),
            rede=registro.rede,
            item_id=redigir_segredos(registro.item_id),
            resultado=redigir_segredos(registro.resultado),
            id_publicacao=redigir_segredos(registro.id_publicacao),
            id_post=redigir_segredos(registro.id_post),
            modo=registro.modo,
            dry_run=registro.dry_run,
            motivo=redigir_segredos(registro.motivo),
            extras={chave: redigir_segredos(str(valor)) for chave, valor in registro.extras.items()},
        )
        with self.caminho.open("a", encoding="utf-8") as arquivo:
            arquivo.write(json.dumps(limpo.to_dict(), ensure_ascii=False) + "\n")
        return limpo

    def ler(self) -> str:
        """Conteúdo bruto do log (para conferência)."""
        if not self.caminho.exists():
            return ""
        return self.caminho.read_text(encoding="utf-8")

    def registros(self, limite: int = 100) -> list[dict[str, Any]]:
        """Registros em ordem cronológica."""
        if not self.caminho.exists():
            return []
        saida: list[dict[str, Any]] = []
        for linha in self.caminho.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if not linha:
                continue
            try:
                dado = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if isinstance(dado, dict):
                saida.append(dado)
        return saida[-limite:]

    def id_publicacoes_usadas(self) -> set[str]:
        """Chaves de idempotência já gastas, lidas do log persistente.

        O log é a **fonte da verdade** da idempotência: ele sobrevive ao
        reinício do serviço, que a memória não sobrevive. Só entram as
        chaves de envio confirmado e de falha que esgotou as tentativas —
        uma falha com retentativa pendente ainda pode virar post.
        """
        usadas: set[str] = set()
        for registro in self.registros(limite=100_000):
            chave = str(registro.get("id_publicacao") or "")
            if not chave:
                continue
            resultado = str(registro.get("resultado") or "")
            if resultado == "enviado":
                usadas.add(chave)
                continue
            if resultado == "falhou" and not registro.get("retentativa_pendente"):
                usadas.add(chave)
        return usadas

    def limpar(self) -> None:
        """Apaga o log (uso manual do dono)."""
        if self.caminho.exists():
            os.remove(self.caminho)


def agora_iso() -> str:
    """Timestamp UTC em ISO 8601."""
    return datetime.now(timezone.utc).isoformat()
