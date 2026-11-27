"""Provedor Claude Code — usa a assinatura pessoal do usuário via CLI.

Usa a assinatura pessoal do usuário via Claude Code. Não usar em versão distribuída/comercial;
para isso use a API oficial da Anthropic (https://docs.anthropic.com/claude/reference/getting-started-with-the-api).

Requisitos:
- `claude` CLI instalado e autenticado (`claude login` ou variável ANTHROPIC_API_KEY)
- Modo não interativo: `claude -p` (print mode)
- Saída JSON via flag `--output-format json`
- Semáforo de concorrência = 1 (sequencial)
- Limites locais configuráveis: max_por_hora, max_por_dia

Flags verificadas (claude --help):
- `-p, --print` : Print mode (não interativo)
- `--output-format json` : Saída JSON
- `--max-turns N` : Limite de turnos
- `--dangerously-skip-permissions` : Pula confirmações (NÃO USAR - segurança)
- `--allowed-tools` : Restringe ferramentas (ex: "Read,Grep" - só leitura)

O agente NÃO pode editar arquivos nem rodar comandos: é só texto entrando e texto saindo.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .base import (
    LimiteAtingido,
    ProvedorIndisponivel,
    ProvedorIA,
    RespostaIA,
    RespostaInvalida,
    StatusProvedor,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _ClaudeCodeRateLimit:
    """Controle de taxa local para Claude Code."""
    chamadas_hora: list[datetime] = field(default_factory=list)
    chamadas_dia: list[datetime] = field(default_factory=list)
    max_por_hora: int = 30
    max_por_dia: int = 200
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def verificar_e_registrar(self) -> datetime | None:
        """Verifica limites. Retorna reset_em se limite atingido, senão None."""
        async with self._lock:
            agora = datetime.now()
            # Limpar chamadas antigas
            self.chamadas_hora = [t for t in self.chamadas_hora if agora - t < timedelta(hours=1)]
            self.chamadas_dia = [t for t in self.chamadas_dia if agora - t < timedelta(days=1)]

            if len(self.chamadas_hora) >= self.max_por_hora:
                # Retorna quando a mais antiga expira
                mais_antiga = min(self.chamadas_hora)
                return mais_antiga + timedelta(hours=1)
            if len(self.chamadas_dia) >= self.max_por_dia:
                mais_antiga = min(self.chamadas_dia)
                return mais_antiga + timedelta(days=1)

            self.chamadas_hora.append(agora)
            self.chamadas_dia.append(agora)
            return None


class ClaudeCodeProvedor(ProvedorIA):
    id = "claude_code"
    nome_exibicao = "Claude Code (assinatura pessoal)"
    categoria = "assinatura"

    def __init__(
        self,
        cli_path: str | None = None,
        modelo: str = "claude-3-5-sonnet-20241022",  # Modelo padrão do CLI
        timeout: float = 120.0,
        max_por_hora: int = 30,
        max_por_dia: int = 200,
        allowed_tools: str = "Read,Grep,Glob",  # Apenas leitura
        max_turns: int = 3,
    ) -> None:
        self.cli_path = cli_path or shutil.which("claude") or "claude"
        self.modelo = modelo
        self.timeout = timeout
        self.max_por_hora = max_por_hora
        self.max_por_dia = max_por_dia
        self.allowed_tools = allowed_tools
        self.max_turns = max_turns
        # Por nome: os dois primeiros campos posicionais da dataclass são as LISTAS
        # de chamadas; passar os números por posição quebrava na primeira chamada.
        self._rate_limit = _ClaudeCodeRateLimit(max_por_hora=max_por_hora, max_por_dia=max_por_dia)
        self._semaphore = asyncio.Semaphore(1)  # Concorrência = 1
        self._verify_cache: tuple[datetime, StatusProvedor] | None = None
        self._verify_cache_ttl = timedelta(minutes=10)

    def _build_command(
        self,
        prompt: str,
        sistema: str,
        json_schema: dict[str, Any] | None = None,
    ) -> list[str]:
        """Constrói comando claude -p com flags seguras."""
        # Combinar system prompt + user prompt
        full_prompt = f"System: {sistema}\n\nUser: {prompt}"

        if json_schema:
            full_prompt += f"\n\nResponda SOMENTE com JSON válido conforme este schema:\n{json.dumps(json_schema, ensure_ascii=False)}"

        cmd = [
            self.cli_path,
            "-p",  # print mode (não interativo)
            "--output-format", "json",
            "--max-turns", str(self.max_turns),
            "--allowed-tools", self.allowed_tools,
            full_prompt,
        ]
        return cmd

    async def responder(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
    ) -> RespostaIA:
        # Verificar limites locais
        reset_em = await self._rate_limit.verificar_e_registrar()
        if reset_em:
            raise LimiteAtingido(
                f"Limite local Claude Code atingido ({self.max_por_hora}/h ou {self.max_por_dia}/dia)",
                reset_em=reset_em,
            )

        # Combinar mensagens em um prompt único
        prompt = "\n".join(f"{m['role']}: {m['content']}" for m in mensagens)

        start = time.perf_counter()

        async with self._semaphore:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self._build_command(prompt, sistema, json_schema),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    stdin=asyncio.subprocess.DEVNULL,
                )

                try:
                    stdout, stderr = await asyncio.wait_for(
                        process.communicate(),
                        timeout=timeout,
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
                    raise ProvedorIndisponivel(f"Timeout Claude Code ({timeout}s)")

            except FileNotFoundError:
                raise ProvedorIndisponivel("CLI 'claude' não encontrado no PATH")
            except PermissionError:
                raise ProvedorIndisponivel("Sem permissão para executar 'claude'")
            except OSError as exc:
                raise ProvedorIndisponivel(f"Erro ao executar claude: {exc}")

        latencia_ms = int((time.perf_counter() - start) * 1000)

        if process.returncode != 0:
            stderr_text = stderr.decode("utf-8", errors="replace") if stderr else ""
            # Verificar se é erro de limite de uso
            if "rate limit" in stderr_text.lower() or "usage limit" in stderr_text.lower():
                # Tentar extrair tempo de reset
                reset_em = datetime.now() + timedelta(minutes=5)
                raise LimiteAtingido(f"Limite de uso Claude Code: {stderr_text[:200]}", reset_em=reset_em)
            if "not authenticated" in stderr_text.lower() or "login" in stderr_text.lower():
                raise ProvedorIndisponivel("Claude Code não autenticado. Rode 'claude login'")
            raise ProvedorIndisponivel(f"Claude Code falhou (exit {process.returncode}): {stderr_text[:200]}")

        try:
            output = json.loads(stdout.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise RespostaInvalida(f"Claude Code não devolveu JSON válido: {exc}")

        return self._parse_response(output, latencia_ms)

    def _parse_response(self, output: dict[str, Any], latencia_ms: int) -> RespostaIA:
        # Formato esperado do claude -p --output-format json
        # {"type": "result", "result": "...", "session_id": "...", "cost_usd": ..., "duration_ms": ..., "usage": {...}}
        result = output.get("result", "")
        if not result:
            # Tentar outros formatos
            result = output.get("content", "") or output.get("text", "")
        if not result:
            raise RespostaInvalida("Claude Code não devolveu conteúdo no campo 'result'")

        usage = output.get("usage", {})
        tokens_in = usage.get("input_tokens", 0)
        tokens_out = usage.get("output_tokens", 0)
        cost_usd = output.get("cost_usd", 0.0)

        # Custo em "requisições" (1 por chamada)
        custo = 1.0

        return RespostaIA(
            texto=result,
            provedor=self.id,
            modelo=self.modelo,
            latencia_ms=latencia_ms,
            tokens_entrada=tokens_in,
            tokens_saida=tokens_out,
            custo_unidades=custo,
            headers_limite={
                "cost_usd": str(cost_usd),
                "duration_ms": str(output.get("duration_ms", 0)),
            },
        )

    async def verificar(self) -> StatusProvedor:
        # Cache de 10 minutos
        agora = datetime.now()
        if self._verify_cache:
            cache_time, cached_status = self._verify_cache
            if agora - cache_time < self._verify_cache_ttl:
                return cached_status

        start = time.perf_counter()
        try:
            # Verifica se CLI existe
            if not shutil.which(self.cli_path):
                latencia_ms = int((time.perf_counter() - start) * 1000)
                status = StatusProvedor(
                    online=False,
                    motivo=f"CLI 'claude' não encontrado em {self.cli_path}",
                    latencia_ms=latencia_ms,
                    modelo=self.modelo,
                )
                self._verify_cache = (agora, status)
                return status

            # Ping barato: --version
            process = await asyncio.create_subprocess_exec(
                self.cli_path, "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=5.0)
            latencia_ms = int((time.perf_counter() - start) * 1000)

            if process.returncode == 0:
                version = stdout.decode("utf-8").strip()
                status = StatusProvedor(
                    online=True,
                    motivo=f"OK ({version})",
                    latencia_ms=latencia_ms,
                    modelo=self.modelo,
                )
            else:
                stderr_text = stderr.decode("utf-8", errors="replace")
                status = StatusProvedor(
                    online=False,
                    motivo=f"Claude Code erro: {stderr_text[:100]}",
                    latencia_ms=latencia_ms,
                    modelo=self.modelo,
                )
        except asyncio.TimeoutError:
            latencia_ms = int((time.perf_counter() - start) * 1000)
            status = StatusProvedor(
                online=False,
                motivo="Timeout ao verificar Claude Code",
                latencia_ms=latencia_ms,
                modelo=self.modelo,
            )
        except Exception as exc:
            latencia_ms = int((time.perf_counter() - start) * 1000)
            status = StatusProvedor(
                online=False,
                motivo=f"Erro ao verificar: {exc}",
                latencia_ms=latencia_ms,
                modelo=self.modelo,
            )

        self._verify_cache = (agora, status)
        return status
