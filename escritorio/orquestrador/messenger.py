"""Mensageiro: fila local de saída, deduplicação e envio por webhook.

O Mensageiro nunca envia nada sozinho. Cada mensagem passa por uma fila
persistente e só é transmitted quando existe um conector configurado e o
dono escolheu explicitamente a mensagem.

Canais suportados:

* ``telegram``: API oficial via token do bot.
* ``discord``: webhook de canal.

Sem token/webhook configurado, a fila acumula as mensagens como pendentes e
o painel mostra o estado "DESCONECTADO".
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import httpx

from ..dados.repository import Repository
from ..ia.provedores.privacidade import CNPJ_REGEX, CPF_REGEX, EMAIL_REGEX, TELEFONE_BR_REGEX

TELEGRAM_TOKEN_PATTERN = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{20,}$")
DISCORD_WEBHOOK_PATTERN = re.compile(
    r"^https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$"
)


class MessageState(str, Enum):
    PENDING = "PENDENTE"
    SENT = "ENVIADA"
    FAILED = "FALHOU"
    BLOCKED = "BLOQUEADA"


class MessageChannel(str, Enum):
    TELEGRAM = "TELEGRAM"
    DISCORD = "DISCORD"
    LOCAL = "LOCAL"


class MessageError(RuntimeError):
    """Falha ao enfileirar ou enviar uma mensagem."""


@dataclass(slots=True)
class OutboundMessage:
    """Uma mensagem que o dono aprovou para envio."""

    id: str
    channel: str
    recipient: str
    content: str
    state: str
    created_at: str
    sent_at: str | None = None
    error: str | None = None
    attempts: int = 0
    fingerprint: str = ""
    next_try: float | None = None  # epoch: antes disso a mensagem espera (429 / backoff)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "channel": self.channel,
            "recipient": self.recipient,
            "content": self.content,
            "state": self.state,
            "created_at": self.created_at,
            "sent_at": self.sent_at,
            "error": self.error,
            "attempts": self.attempts,
            "fingerprint": self.fingerprint,
            "next_try": self.next_try,
        }


@dataclass(slots=True)
class ChannelStatus:
    """Estado de um canal, sem expor segredos."""

    channel: str
    configured: bool
    enabled: bool
    detail: str
    destination_masked: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "configured": self.configured,
            "enabled": self.enabled,
            "detail": self.detail,
            "destination_masked": self.destination_masked,
        }


def _mask(value: str) -> str:
    """Mostra apenas o começo e o fim, suficiente para o dono identificar."""

    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _fingerprint(channel: str, recipient: str, content: str) -> str:
    seed = f"{channel}|{recipient}|{content.strip()}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


class MessageStore:
    """Fila persistente em arquivo JSON local (fora do banco de ofertas)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._messages: list[OutboundMessage] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            try:
                self._messages.append(OutboundMessage(**item))
            except TypeError:
                continue

    def _save(self) -> None:
        payload = [message.to_dict() for message in self._messages[-500:]]
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, self.path)

    def enqueue(
        self,
        channel: str,
        recipient: str,
        content: str,
        *,
        state: str = MessageState.PENDING.value,
    ) -> OutboundMessage:
        text = content.strip()
        if not text:
            raise MessageError("Mensagem vazia não entra na fila.")
        now = datetime.now(timezone.utc).isoformat()
        message = OutboundMessage(
            id=f"msg-{int(datetime.now(timezone.utc).timestamp() * 1000)}-{uuid.uuid4().hex[:6]}",
            channel=channel.upper(),
            recipient=recipient,
            content=text,
            state=state,
            created_at=now,
            fingerprint=_fingerprint(channel, recipient, text),
        )
        self._messages.append(message)
        self._save()
        return message

    def all(self, limit: int = 50) -> list[OutboundMessage]:
        return list(reversed(self._messages[-limit:]))

    def pending(self) -> list[OutboundMessage]:
        return [m for m in self._messages if m.state == MessageState.PENDING.value]

    def contains_fingerprint(self, fingerprint: str) -> bool:
        return any(m.fingerprint == fingerprint for m in self._messages)

    def update(
        self,
        message_id: str,
        *,
        state: str | None = None,
        error: str | None = None,
        increment_attempts: bool = False,
        next_try: float | None = None,
        zerar_tentativas: bool = False,
    ) -> OutboundMessage | None:
        for message in self._messages:
            if message.id == message_id:
                if state is not None:
                    message.state = state
                if error is not None:
                    message.error = error or None
                if increment_attempts:
                    message.attempts += 1
                if zerar_tentativas:
                    message.attempts = 0
                if next_try is not None:
                    message.next_try = next_try or None
                if state == MessageState.SENT.value:
                    message.sent_at = datetime.now(timezone.utc).isoformat()
                    message.error = None
                self._save()
                return message
        return None

    def stats(self) -> dict[str, int]:
        counts = {state.value: 0 for state in MessageState}
        for message in self._messages:
            counts[message.state] = counts.get(message.state, 0) + 1
        counts["total"] = len(self._messages)
        return counts


COMANDOS_MSG = ("msg_detectar", "msg_escolher_chat", "msg_teste", "msg_tipo", "msg_hora", "msg_retentar")

TIPOS_ENVIO: dict[str, str] = {
    "oferta_validada": "Oferta nova validada",
    "resumo_diario": "Resumo diário",
    "troca_ia": "Troca de IA",
    "precisa_de_voce": "Precisa de você (aprovação)",
    "gasto_teto": "Gasto acima do teto",
}
HORA_RESUMO_PADRAO = "20:00"
MAX_TENTATIVAS = 5
BACKOFF_BASE_S = 5.0
BACKOFF_MAX_S = 600.0
# Tipos que podem disparar em rajada: no máximo um aviso por janela.
COOLDOWN_TIPO_S = {"precisa_de_voce": 1800.0, "troca_ia": 300.0}
TEXTO_TESTE = "Escritório de Ofertas conectado ✅"


def tem_dado_pessoal(texto: str) -> bool:
    """E-mail, telefone, CPF ou CNPJ. (A heurística de palavras do roteador de IA é larga demais aqui:
    marcaria "score 87" como dado pessoal e bloquearia todo aviso de oferta.)"""
    return any(p.search(texto) for p in (EMAIL_REGEX, TELEFONE_BR_REGEX, CPF_REGEX, CNPJ_REGEX))


class EnvioFalhou(MessageError):
    """Falha de envio com o motivo exato e se vale tentar de novo."""

    def __init__(self, texto: str, *, codigo: int | None = None, retry_after: float | None = None,
                 permanente: bool = False) -> None:
        super().__init__(texto)
        self.codigo = codigo
        self.retry_after = retry_after
        self.permanente = permanente


def _json_ou_vazio(response: httpx.Response) -> dict[str, Any]:
    try:
        corpo = response.json()
    except ValueError:
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _retry_after(response: httpx.Response, corpo_valor: Any) -> float:
    for bruto in (corpo_valor, response.headers.get("Retry-After")):
        try:
            if bruto is not None:
                return max(0.0, float(bruto))
        except (TypeError, ValueError):
            continue
    return BACKOFF_BASE_S


def erro_telegram(response: httpx.Response) -> EnvioFalhou:
    """Traduz a resposta de erro da Bot API (core.telegram.org/bots/api)."""
    corpo = _json_ou_vazio(response)
    codigo = response.status_code
    descricao = str(corpo.get("description", ""))
    if codigo == 401:
        return EnvioFalhou("token inválido (401)", codigo=401, permanente=True)
    if codigo == 429:
        espera = _retry_after(response, (corpo.get("parameters") or {}).get("retry_after"))
        return EnvioFalhou(f"limite do Telegram (429), nova tentativa em {espera:g} s", codigo=429,
                           retry_after=espera)
    if codigo == 400 and "chat not found" in descricao.lower():
        return EnvioFalhou("chat não encontrado (400)", codigo=400, permanente=True)
    if codigo == 403:
        return EnvioFalhou("o bot foi bloqueado ou saiu do chat (403)", codigo=403, permanente=True)
    if codigo == 409:
        return EnvioFalhou("outro programa está lendo este bot (409): feche-o e tente de novo", codigo=409)
    texto = f"erro do Telegram ({codigo})" + (f": {descricao[:80]}" if descricao else "")
    return EnvioFalhou(texto, codigo=codigo, permanente=400 <= codigo < 500)


def erro_discord(response: httpx.Response) -> EnvioFalhou:
    """Traduz a resposta de erro do webhook (discord.com/developers/docs/resources/webhook)."""
    corpo = _json_ou_vazio(response)
    codigo = response.status_code
    if codigo in (401, 403, 404):
        return EnvioFalhou(f"webhook inválido ou apagado ({codigo})", codigo=codigo, permanente=True)
    if codigo == 429:
        espera = _retry_after(response, corpo.get("retry_after"))
        return EnvioFalhou(f"limite do Discord (429), nova tentativa em {espera:g} s", codigo=429,
                           retry_after=espera)
    mensagem = str(corpo.get("message", ""))
    texto = f"erro do Discord ({codigo})" + (f": {mensagem[:80]}" if mensagem else "")
    return EnvioFalhou(texto, codigo=codigo, permanente=400 <= codigo < 500)


def _sem_rede(servico: str, exc: Exception) -> EnvioFalhou:
    return EnvioFalhou(f"sem conexão com o {servico} ({type(exc).__name__})")


class TelegramConnector:
    """Cliente da API oficial do Telegram, restrito ao que o dono configurou."""

    def __init__(self, token: str, timeout_seconds: float = 15.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.token = token
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(TELEGRAM_TOKEN_PATTERN.match(self.token.strip()))

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.token}/{method}"

    async def _chamar(self, metodo: str, payload: dict[str, Any] | None = None) -> Any:
        if not self.configured:
            raise EnvioFalhou("token do Telegram ausente ou com formato inválido", permanente=True)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.post(self._url(metodo), json=payload or {})
        except httpx.HTTPError as exc:
            raise _sem_rede("Telegram", exc) from exc
        if response.status_code != 200:
            raise erro_telegram(response)
        corpo = _json_ou_vazio(response)
        if not corpo.get("ok"):
            raise EnvioFalhou(str(corpo.get("description", "resposta não OK do Telegram")))
        return corpo.get("result")

    async def send(self, chat_id: str, content: str) -> str:
        resultado = await self._chamar("sendMessage", {"chat_id": chat_id, "text": content,
                                                       "disable_web_page_preview": True})
        return str((resultado or {}).get("message_id", ""))

    async def detectar_chats(self) -> list[dict[str, str]]:
        """Chats que mandaram mensagem para o bot recentemente (getUpdates)."""
        atualizacoes = await self._chamar("getUpdates", {"limit": 100, "timeout": 0})
        chats: dict[str, dict[str, str]] = {}
        for item in atualizacoes or []:
            if not isinstance(item, dict):
                continue
            for chave in ("message", "edited_message", "channel_post", "my_chat_member"):
                chat = (item.get(chave) or {}).get("chat") if isinstance(item.get(chave), dict) else None
                if not isinstance(chat, dict) or "id" not in chat:
                    continue
                nome = chat.get("title") or " ".join(
                    p for p in (chat.get("first_name"), chat.get("last_name")) if p) or chat.get("username") or "?"
                chats[str(chat["id"])] = {"id": str(chat["id"]), "nome": str(nome), "tipo": str(chat.get("type", ""))}
        return list(chats.values())


class DiscordConnector:
    """Cliente de webhook do Discord."""

    def __init__(self, webhook_url: str, timeout_seconds: float = 15.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    @property
    def configured(self) -> bool:
        return bool(DISCORD_WEBHOOK_PATTERN.match(self.webhook_url.strip()))

    async def send(self, _recipient: str, content: str) -> str:
        if not self.configured:
            raise EnvioFalhou("webhook do Discord ausente ou com formato inválido", permanente=True)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self.transport) as client:
                response = await client.post(self.webhook_url, json={"content": content[:2000]})
        except httpx.HTTPError as exc:
            raise _sem_rede("Discord", exc) from exc
        if response.status_code not in (200, 204):
            raise erro_discord(response)
        return "discord-ok"


def _hora_valida(texto: str) -> bool:
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", texto))


class MessengerService:
    """Fachada do Mensageiro: enfileira, envia e audita tudo localmente."""

    def __init__(
        self,
        repository: Repository,
        store: MessageStore,
        *,
        telegram_token: str = "",
        telegram_chat_id: str = "",
        discord_webhook: str = "",
        enabled: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        relogio: Callable[[], float] = time.time,
    ) -> None:
        self.repository = repository
        self.store = store
        self.enabled = enabled
        self.telegram = TelegramConnector(telegram_token, transport=transport)
        self.discord = DiscordConnector(discord_webhook, transport=transport)
        self.telegram_chat_id = telegram_chat_id.strip()
        self.relogio = relogio
        self.chats_detectados: list[dict[str, str]] = []
        self._ultimo_por_tipo: dict[str, float] = {}

    # ------------------------------------------------------------- preferências

    def prefs(self) -> dict[str, Any]:
        salvo = self.repository.get_state("messenger_prefs", {}) or {}
        tipos = {tipo: bool((salvo.get("tipos") or {}).get(tipo, False)) for tipo in TIPOS_ENVIO}
        hora = str(salvo.get("hora_resumo") or HORA_RESUMO_PADRAO)
        return {"tipos": tipos, "hora_resumo": hora if _hora_valida(hora) else HORA_RESUMO_PADRAO}

    def marcar_tipo(self, tipo: str, marcado: bool) -> None:
        if tipo not in TIPOS_ENVIO:
            raise MessageError(f"Tipo de envio desconhecido: {tipo}")
        prefs = self.prefs()
        prefs["tipos"][tipo] = bool(marcado)
        self.repository.set_state("messenger_prefs", prefs)

    def definir_hora_resumo(self, hora: str) -> None:
        if not _hora_valida(hora):
            raise MessageError("Hora inválida. Use HH:MM, por exemplo 20:00.")
        prefs = self.prefs()
        prefs["hora_resumo"] = hora
        self.repository.set_state("messenger_prefs", prefs)

    def escolher_chat(self, chat_id: str) -> None:
        """O id do chat não é segredo: fica salvo no banco local e vale na hora."""
        chat_id = str(chat_id).strip()
        if not re.fullmatch(r"-?\d{3,20}", chat_id):
            raise MessageError("Id de chat inválido.")
        salvo = self.repository.get_state("messenger", {}) or {}
        salvo = salvo if isinstance(salvo, dict) else {}
        salvo["telegram_chat_id"] = chat_id
        self.repository.set_state("messenger", salvo)
        self.telegram_chat_id = chat_id

    # ------------------------------------------------------------- estado por canal

    def _estado_canais(self) -> dict[str, dict[str, Any]]:
        salvo = self.repository.get_state("messenger_status", {}) or {}
        return salvo if isinstance(salvo, dict) else {}

    def _registrar(self, canal: str, *, ok: bool, erro: str = "") -> None:
        estado = self._estado_canais()
        atual = estado.get(canal, {})
        if ok:
            atual.update({"ultimo_envio": self.relogio(), "ultimo_erro": ""})
        else:
            atual.update({"ultimo_erro": erro, "erro_em": self.relogio()})
        estado[canal] = atual
        self.repository.set_state("messenger_status", estado)

    def _telegram_pronto(self) -> bool:
        return self.telegram.configured and bool(self.telegram_chat_id)

    # ------------------------------------------------------------- status

    def status(self) -> dict[str, Any]:
        telegram_configured = self._telegram_pronto()
        discord_configured = self.discord.configured
        estado = self._estado_canais()
        channels = [
            ChannelStatus(
                channel=MessageChannel.TELEGRAM.value,
                configured=telegram_configured,
                enabled=self.enabled and telegram_configured,
                detail=(
                    "Token e chat_id configurados"
                    if telegram_configured
                    else "Faltam TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID"
                ),
                destination_masked=_mask(self.telegram_chat_id),
            ),
            ChannelStatus(
                channel=MessageChannel.DISCORD.value,
                configured=discord_configured,
                enabled=self.enabled and discord_configured,
                detail=(
                    "Webhook configurado"
                    if discord_configured
                    else "Falta DISCORD_WEBHOOK_URL"
                ),
                destination_masked=_mask(self.discord.webhook_url),
            ),
        ]
        canais = []
        for channel in channels:
            item = channel.to_dict()
            extra = estado.get(channel.channel, {})
            item["ultimo_envio"] = extra.get("ultimo_envio")
            item["ultimo_erro"] = extra.get("ultimo_erro", "")
            if channel.channel == MessageChannel.TELEGRAM.value:
                item["token_presente"] = self.telegram.configured
                item["chat_escolhido"] = bool(self.telegram_chat_id)
            else:
                item["token_presente"] = discord_configured
            canais.append(item)
        recentes = [
            {"canal": m.channel, "estado": m.state, "texto": m.content[:120], "erro": m.error or "",
             "tentativas": m.attempts, "proxima": m.next_try}
            for m in self.store.all(limit=5)
        ]
        connected = any(channel.enabled for channel in channels)
        return {
            "connected": connected,
            "enabled": self.enabled,
            "channels": canais,
            "stats": self.store.stats(),
            "prefs": self.prefs(),
            "recentes": recentes,
            "chats_detectados": list(self.chats_detectados),
        }

    # ---------------------------------------------------------- enfileirar

    def queue(
        self,
        content: str,
        *,
        channel: str = MessageChannel.LOCAL.value,
        recipient: str = "",
        allow_duplicate: bool = False,
    ) -> OutboundMessage:
        """Coloca a mensagem na fila. Não envia nada ainda."""

        text = content.strip()
        if not text:
            raise MessageError("Mensagem vazia não entra na fila.")
        normalized = channel.strip().upper() or MessageChannel.LOCAL.value
        fingerprint = _fingerprint(normalized, recipient, text)
        if not allow_duplicate and self.store.contains_fingerprint(fingerprint):
            raise MessageError("Mensagem idêntica já está no histórico; duplicata bloqueada.")
        if normalized != MessageChannel.LOCAL.value and tem_dado_pessoal(text):
            message = self.store.enqueue(normalized, recipient, text, state=MessageState.BLOCKED.value)
            self.store.update(message.id, error="tem dado pessoal (e-mail, telefone, CPF ou CNPJ): não sai do PC")
            self.repository.add_agent_log("mensageiro", f"Mensagem {message.id} bloqueada: dado pessoal.")
            return message
        message = self.store.enqueue(normalized, recipient, text)
        self.repository.add_agent_log(
            "mensageiro",
            f"Mensagem {message.id} enfileirada em {normalized}.",
        )
        return message

    def notificar(self, tipo: str, texto: str) -> list[OutboundMessage]:
        """Aviso automático. Só entra na fila se o tipo estiver MARCADO e houver canal conectado."""
        if tipo not in TIPOS_ENVIO or not self.prefs()["tipos"].get(tipo):
            return []
        agora = self.relogio()
        janela = COOLDOWN_TIPO_S.get(tipo)
        if janela and agora - self._ultimo_por_tipo.get(tipo, -1e12) < janela:
            return []
        canais = []
        if self._telegram_pronto():
            canais.append(MessageChannel.TELEGRAM.value)
        if self.discord.configured:
            canais.append(MessageChannel.DISCORD.value)
        saida = []
        for canal in canais:
            try:
                saida.append(self.queue(texto, channel=canal, allow_duplicate=True))
            except MessageError:
                continue
        if saida:
            self._ultimo_por_tipo[tipo] = agora
        return saida

    # --------------------------------------------------------------- envio

    def _backoff(self, tentativas: int) -> float:
        return min(BACKOFF_MAX_S, BACKOFF_BASE_S * (2 ** max(0, tentativas - 1)))

    async def flush(self, *, limit: int = 20) -> dict[str, Any]:
        """Envia as pendentes cuja hora chegou. 429 respeita retry_after; erro temporário espera cada vez mais."""

        if not self.enabled:
            return {"sent": 0, "failed": 0, "skipped": 0, "retry": 0, "detail": "Mensageiro desabilitado."}

        sent = failed = skipped = retry = 0
        details: list[str] = []
        agora = self.relogio()

        for message in self.store.pending()[:limit]:
            if message.next_try is not None and message.next_try > agora:
                skipped += 1
                continue
            if message.channel == MessageChannel.TELEGRAM.value:
                if not self._telegram_pronto():
                    skipped += 1
                    details.append(f"{message.id}: Telegram não configurado.")
                    continue
                envio = self.telegram.send(self.telegram_chat_id, message.content)
            elif message.channel == MessageChannel.DISCORD.value:
                if not self.discord.configured:
                    skipped += 1
                    details.append(f"{message.id}: Discord não configurado.")
                    continue
                envio = self.discord.send(message.recipient, message.content)
            else:
                # Canal LOCAL: registra no histórico local do chat, sem rede.
                self.repository.add_chat_message("assistant", message.content, source="LOCAL")
                skipped += 1
                details.append(f"{message.id}: gravado apenas no histórico local.")
                continue

            try:
                await envio
            except Exception as exc:
                falha = exc if isinstance(exc, EnvioFalhou) else EnvioFalhou(str(exc))
                self._registrar(message.channel, ok=False, erro=str(falha))
                tentativas = message.attempts + 1
                if falha.permanente or tentativas >= MAX_TENTATIVAS:
                    failed += 1
                    self.store.update(message.id, state=MessageState.FAILED.value, error=str(falha),
                                      increment_attempts=True)
                    details.append(f"{message.id}: falhou ({falha}).")
                else:
                    retry += 1
                    espera = falha.retry_after if falha.retry_after is not None else self._backoff(tentativas)
                    self.store.update(message.id, error=str(falha), increment_attempts=True,
                                      next_try=agora + espera)
                    details.append(f"{message.id}: nova tentativa em {espera:g} s ({falha}).")
                continue

            self.store.update(message.id, state=MessageState.SENT.value, increment_attempts=True)
            self._registrar(message.channel, ok=True)
            sent += 1
            details.append(f"{message.id}: enviada.")

        if sent or failed or retry:
            self.repository.add_agent_log(
                "mensageiro",
                f"Fila: {sent} enviada(s), {failed} falha(s), {retry} para tentar de novo.",
                level="WARNING" if failed or retry else "INFO",
            )
        return {"sent": sent, "failed": failed, "skipped": skipped, "retry": retry, "details": details}

    async def enviar_teste(self, canal: str) -> str:
        """Manda "Escritório de Ofertas conectado ✅" direto (fora da fila). Erro sobe com o motivo exato."""
        canal = canal.upper()
        try:
            if canal == MessageChannel.TELEGRAM.value:
                if not self.telegram_chat_id:
                    raise EnvioFalhou("escolha o chat primeiro (Detectar chat)", permanente=True)
                await self.telegram.send(self.telegram_chat_id, TEXTO_TESTE)
            elif canal == MessageChannel.DISCORD.value:
                await self.discord.send("", TEXTO_TESTE)
            else:
                raise EnvioFalhou(f"canal desconhecido: {canal}", permanente=True)
        except EnvioFalhou as exc:
            self._registrar(canal, ok=False, erro=str(exc))
            raise
        self._registrar(canal, ok=True)
        return f"Teste enviado para o {canal.capitalize()}."

    async def detectar_chats(self) -> list[dict[str, str]]:
        self.chats_detectados = await self.telegram.detectar_chats()
        return self.chats_detectados

    def retry_failed(self) -> int:
        """Repõe mensagens falhas na fila de pendentes."""

        count = 0
        for message in self.store.all(limit=500):
            if message.state == MessageState.FAILED.value:
                self.store.update(message.id, state=MessageState.PENDING.value, error="", next_try=0.0,
                                  zerar_tentativas=True)
                count += 1
        return count

    def history(self, limit: int = 30) -> list[dict[str, Any]]:
        return [message.to_dict() for message in self.store.all(limit=limit)]


def load_messenger_config(
    repository: Repository,
    store: MessageStore,
    *,
    enabled: bool = True,
) -> MessengerService:
    """Lê segredos do ambiente ou do estado local salvo pelo painel."""

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()

    saved = repository.get_state("messenger", {}) or {}
    if isinstance(saved, dict):
        token = token or str(saved.get("telegram_token", ""))
        chat_id = chat_id or str(saved.get("telegram_chat_id", ""))
        webhook = webhook or str(saved.get("discord_webhook", ""))

    return MessengerService(
        repository,
        store,
        telegram_token=token,
        telegram_chat_id=chat_id,
        discord_webhook=webhook,
        enabled=enabled,
    )
