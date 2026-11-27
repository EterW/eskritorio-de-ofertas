"""Move chaves do settings.json para variáveis de ambiente do Windows (como o setx).

Uso (PowerShell, na pasta do projeto):
    python -m escritorio.config.mover_chaves

Para cada chave preenchida no settings.json:
1. grava na variável de ambiente do usuário (HKCU\\Environment, igual ao ``setx``);
2. lê de volta e confere que ficou igual;
3. só então apaga a chave do arquivo (deixa "").

Nunca imprime o valor de nenhuma chave. O app já dá prioridade à variável de ambiente.
Depois de rodar, feche e abra o terminal/app para eles enxergarem as variáveis novas.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

# campo no settings.json -> variável de ambiente que o app lê
CAMPOS: dict[str, str] = {
    "groq_api_key": "GROQ_API_KEY",
    "cloudflare_account_id": "CLOUDFLARE_ACCOUNT_ID",
    "cloudflare_api_token": "CLOUDFLARE_API_TOKEN",
    "meta_access_token": "META_ACCESS_TOKEN",
    "hotmart_client_id": "HOTMART_CLIENT_ID",
    "hotmart_client_secret": "HOTMART_CLIENT_SECRET",
    "serpapi_key": "SERPAPI_KEY",
}

ARQUIVO_PADRAO = Path(__file__).resolve().parent / "settings.json"


def _gravar_windows(nome: str, valor: str) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as chave:
        winreg.SetValueEx(chave, nome, 0, winreg.REG_SZ, valor)


def _ler_windows(nome: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as chave:
            return str(winreg.QueryValueEx(chave, nome)[0])
    except OSError:
        return None


def _avisar_windows() -> None:
    """Avisa o Windows que o ambiente mudou (programas abertos depois já enxergam)."""
    try:
        import ctypes

        resultado = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000,
                                                 ctypes.byref(resultado))
    except Exception:  # noqa: BLE001 - só um aviso; a variável já foi gravada
        pass


def mover(arquivo: Path = ARQUIVO_PADRAO, *, gravar: Callable[[str, str], None] = _gravar_windows,
          ler: Callable[[str], str | None] = _ler_windows) -> list[tuple[str, str]]:
    """Devolve [(variável, situação)] sem nenhum valor. Só apaga do arquivo o que conferiu."""
    if not arquivo.exists():
        return [("settings.json", "não encontrado")]
    dados = json.loads(arquivo.read_text(encoding="utf-8-sig"))
    relatorio: list[tuple[str, str]] = []
    mudou = False
    for campo, variavel in CAMPOS.items():
        valor = str(dados.get(campo) or "").strip()
        if not valor:
            continue
        existente = ler(variavel)
        if existente and existente != valor:
            relatorio.append((variavel, "já existe com OUTRO valor no Windows: não mexi (confira qual é o certo)"))
            continue
        if existente != valor:
            gravar(variavel, valor)
        if ler(variavel) == valor:
            dados[campo] = ""
            mudou = True
            relatorio.append((variavel, f"movida ({len(valor)} caracteres) e apagada do settings.json"))
        else:
            relatorio.append((variavel, "não consegui conferir no Windows: mantive no arquivo"))
    if mudou:
        arquivo.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if gravar is _gravar_windows:
            _avisar_windows()
    return relatorio or [("settings.json", "nenhuma chave preenchida: nada a mover")]


def main() -> int:
    for variavel, situacao in mover():
        print(f"{variavel}: {situacao}")
    print("Pronto. Feche e abra o terminal e o app para eles enxergarem as variáveis.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
