"""Serviço de publicação do agente Social Media (PASSO 5).

Aplica, **em código**, as travas da especificação (docs/agente_social_media.md,
linhas 90-100):

1. Linter sem ``bloqueia`` antes de qualquer publicação, em qualquer modo.
2. ``dry_run: true`` por padrão: monta e valida, não envia.
3. Limites por conta: posts por dia, intervalo mínimo e janela de horário.
4. Kill switch: arquivo ``dados/PARAR_PUBLICACAO`` ou flag no config.
5. Idempotência: ``id_publicacao`` único; nunca publica duas vezes, nem
   após falha. Falha de rede vira ``falhou``, com no máximo 2 retentativas
   e backoff.
6. Divulgação de afiliado conferida de novo ao publicar.
7. Log local sem tokens.
8. Credenciais só pelo mecanismo de segredos — nunca no prompt, no log ou
   no relatório.
9. Fora de escopo: comentar, responder DM ou curtir em massa.

Este módulo não importa rede. O transporte HTTP entra no conector.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..agentes_reais.social_media import ItemSocialMedia
from ..ia.linter_social import NIVEL_AVISO, NIVEL_BLOQUEIA, LinterCompliance
from ..ia.schemas_social import STATUS_APROVADO
from .config import (
    MODO_AGENDADO,
    MODO_AUTOMATICO,
    MODO_MANUAL,
    ConfigPublicacao,
    ContaPublicacao,
)
from .conectores import (
    FORMATOS_COM_MIDIA,
    ConectorRede,
    ResultadoPublicacao,
)
from .log import LogPublicacao, RegistroPublicacao, agora_iso, redigir_segredos

logger = logging.getLogger(__name__)

ESTADO_PENDENTE = "pendente"
ESTADO_ENVIADO = "enviado"
ESTADO_FALHOU = "falhou"
ESTADO_BLOQUEADO = "bloqueado"
ESTADO_AGENDADO = "agendado"

ESTADOS_VALIDOS: tuple[str, ...] = (
    ESTADO_PENDENTE,
    ESTADO_ENVIADO,
    ESTADO_FALHOU,
    ESTADO_BLOQUEADO,
    ESTADO_AGENDADO,
)

MAX_RETENTATIVAS = 2
BACKOFF_BASE_S = 60.0

CAMINHO_KILL_SWITCH_PADRAO = Path("dados") / "PARAR_PUBLICACAO"


class ErroPublicacao(RuntimeError):
    """Operação de publicação recusada por uma trava."""


class StatusPublicacao:
    """Desfecho de uma operação de publicação, visto pelo dono."""

    __slots__ = ("id", "estado", "item_id", "conta", "rede", "modo", "motivo",
                 "id_publicacao", "id_post", "dry_run", "tentativas", "quando")

    def __init__(
        self,
        id: str,
        estado: str,
        item_id: str,
        conta: str,
        rede: str,
        modo: str,
        motivo: str = "",
        id_publicacao: str = "",
        id_post: str = "",
        dry_run: bool = False,
        tentativas: int = 0,
        quando: str = "",
    ) -> None:
        self.id = id
        self.estado = estado
        self.item_id = item_id
        self.conta = conta
        self.rede = rede
        self.modo = modo
        self.motivo = motivo
        self.id_publicacao = id_publicacao
        self.id_post = id_post
        self.dry_run = dry_run
        self.tentativas = tentativas
        self.quando = quando or agora_iso()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "estado": self.estado,
            "item_id": self.item_id,
            "conta": self.conta,
            "rede": self.rede,
            "modo": self.modo,
            "motivo": self.motivo,
            "id_publicacao": self.id_publicacao,
            "id_post": self.id_post,
            "dry_run": self.dry_run,
            "tentativas": self.tentativas,
            "quando": self.quando,
        }


@dataclass(slots=True)
class _Entrada:
    """Registro interno da fila de publicação."""

    id: str
    item: ItemSocialMedia
    conta: str
    rede: str
    modo: str
    estado: str = ESTADO_PENDENTE
    id_publicacao: str = ""
    id_post: str = ""
    motivo: str = ""
    tentativas: int = 0
    dry_run: bool = False
    criado_em: str = field(default_factory=agora_iso)
    enviado_em: str = ""
    proxima_tentativa: float = 0.0


def _id_publicacao_estavel(item_id: str, conta: str, rede: str) -> str:
    """Chave de idempotência: mesmo item + conta + rede = mesma chave."""
    semente = f"{rede}|{conta}|{item_id}"
    return "pub-" + hashlib.sha256(semente.encode("utf-8")).hexdigest()[:24]


def _tem_divulgacao(texto: str) -> bool:
    from ..ia.schemas_social import Divulgacao

    return Divulgacao.detectado(texto)


def _parse_janela(janela: str) -> tuple[int, int]:
    """'09:00-21:00' → (540, 1260) em minutos desde a meia-noite."""
    inicio, _, fim = janela.partition("-")
    hora_i, _, minuto_i = inicio.strip().partition(":")
    hora_f, _, minuto_f = fim.strip().partition(":")
    return int(hora_i) * 60 + int(minuto_i), int(hora_f) * 60 + int(minuto_f)


class ServicoPublicacao:
    """Fachada de publicação: fila, travas, limites e log."""

    def __init__(
        self,
        repository: Any,
        config: ConfigPublicacao,
        conector: ConectorRede,
        log: LogPublicacao,
        *,
        relogio: Callable[[], float] = time.time,
        kill_switch_path: Path | str | None = None,
    ) -> None:
        self.repository = repository
        self.config = config
        self.conector = conector
        self.log = log
        self.relogio = relogio
        self.kill_switch_path = Path(kill_switch_path) if kill_switch_path else None
        self.linter = LinterCompliance.da_base()
        self._fila: dict[str, _Entrada] = {}
        self._por_id_publicacao: dict[str, str] = {}
        self._ultimo_envio_por_conta: dict[str, float] = {}
        self._envios_do_dia_por_conta: dict[str, tuple[str, int]] = {}
        self._credenciais: dict[str, str] = {}
        # O log é persistente: as chaves já gastas entram aqui, senão um
        # reinício do serviço republicaria o mesmo item.
        self._por_id_publicacao.update(
            {chave: "log" for chave in self.log.id_publicacoes_usadas()}
        )

    # ===== Configuração em tempo de uso =====

    def definir_credenciais(self, credenciais: dict[str, str]) -> None:
        """Recebe as credenciais do mecanismo de segredos.

        Ficam em memória: não vão para o log, nem para o status, nem para o
        relatório.
        """
        self._credenciais = {chave: str(valor) for chave, valor in credenciais.items()}

    def definir_kill_switch(self, caminho: Path | str) -> None:
        self.kill_switch_path = Path(caminho)

    def pausar_tudo(self) -> None:
        """Kill switch: cria o arquivo que interrompe a fila."""
        if self.kill_switch_path is None:
            self.kill_switch_path = CAMINHO_KILL_SWITCH_PADRAO
        self.kill_switch_path.parent.mkdir(parents=True, exist_ok=True)
        self.kill_switch_path.write_text(
            f"Publicação pausada pelo dono em {agora_iso()}\n", encoding="utf-8"
        )

    def retomar(self) -> None:
        """Tira o kill switch."""
        if self.kill_switch_path is not None and self.kill_switch_path.exists():
            self.kill_switch_path.unlink()

    def _parado(self) -> bool:
        if self.config.parar:
            return True
        return bool(self.kill_switch_path and self.kill_switch_path.exists())

    # ===== Travas =====

    def _texto_publicavel(self, item: Any) -> str:
        """Texto real do item, para o linter e para a publicação.

        O item do PASSO 4 guarda o conteúdo em ``conteudo`` (dict); o modelo
        do PASSO 2 tem os campos soltos. O linter recebe sempre o texto
        completo, nunca um item vazio.

        Quando o item sabe dizer o que vai ao ar (``texto_publicavel``),
        é esse texto que vale: é o mesmo que o conector publica.
        """
        getter = getattr(item, "texto_publicavel", None)
        if callable(getter):
            return str(getter())
        conteudo = getattr(item, "conteudo", None)
        if isinstance(conteudo, dict):
            partes: list[str] = []
            for chave in ("headline", "corpo", "cta", "tema", "palavra_cta"):
                valor = conteudo.get(chave)
                if isinstance(valor, str):
                    partes.append(valor)
            for chave in ("ganchos", "hashtags"):
                valores = conteudo.get(chave)
                if isinstance(valores, list):
                    partes.extend(str(valor) for valor in valores)
            for bloco in conteudo.get("blocos") or []:
                if isinstance(bloco, dict):
                    partes.extend(str(bloco.get(campo, "")) for campo in ("fala", "visual"))
            for slide in conteudo.get("slides") or []:
                if isinstance(slide, dict):
                    partes.extend(str(slide.get(campo, "")) for campo in ("titulo", "corpo"))
            return "\n".join(parte for parte in partes if parte)
        return str(item)

    def _texto_que_vai_ao_ar(self, item: Any) -> str:
        """O texto que **sai** para a rede.

        A divulgação de afiliado vale só aqui: se o texto publicado não
        tem ``#publi``, o público não viu a divulgação — e a trava
        precisa recusar. Por isso esta função é mais estrita que
        ``_texto_publicavel``: ela não inclui campo nenhum que não vá
        ao ar.
        """
        getter = getattr(item, "texto_publicavel", None)
        if callable(getter):
            return str(getter())
        conteudo = getattr(item, "conteudo", None)
        if isinstance(conteudo, dict):
            partes: list[str] = []
            for chave in ("headline", "corpo", "cta"):
                valor = conteudo.get(chave)
                if isinstance(valor, str):
                    partes.append(valor)
            for chave in ("hashtags",):
                valores = conteudo.get(chave)
                if isinstance(valores, list):
                    partes.extend(str(valor) for valor in valores)
            for bloco in conteudo.get("blocos") or []:
                if isinstance(bloco, dict):
                    partes.extend(str(bloco.get(campo, "")) for campo in ("fala", "visual"))
            for slide in conteudo.get("slides") or []:
                if isinstance(slide, dict):
                    partes.extend(str(slide.get(campo, "")) for campo in ("titulo", "corpo"))
            return "\n".join(parte for parte in partes if parte)
        return str(item)

    def _bloqueios_do_linter(self, item: Any) -> list[str]:
        """Roda o linter de novo no instante da publicação (trava 1)."""
        achados = self.linter.lintar(self._texto_publicavel(item))
        motivos = [achado.mensagem for achado in achados if achado.nivel == NIVEL_BLOQUEIA]
        if getattr(item, "avisos", None):
            for achado in item.avisos:
                if getattr(achado, "nivel", "") == NIVEL_BLOQUEIA:
                    motivos.append(getattr(achado, "mensagem", "") or achado.trecho)
        return motivos

    def _avisos_do_linter(self, item: Any) -> list[str]:
        achados = self.linter.lintar(self._texto_publicavel(item))
        motivos = [achado.mensagem for achado in achados if achado.nivel == NIVEL_AVISO]
        if getattr(item, "avisos", None):
            for achado in item.avisos:
                if getattr(achado, "nivel", "") == NIVEL_AVISO:
                    motivos.append(getattr(achado, "mensagem", "") or achado.trecho)
        return motivos

    def _modo_efetivo(self, conta: str | None) -> str:
        """Modo da conta; ``automatico`` sem ``auto_confirmado`` cai para manual."""
        modo = self.config.modo_da_conta(conta)
        if modo == MODO_AUTOMATICO:
            dados = self.config.conta(conta) if conta else None
            if dados is None or not dados.auto_confirmado:
                return MODO_MANUAL
        return modo

    def _conta_efetiva(self, conta: str | None) -> ContaPublicacao | None:
        return self.config.conta(conta) if conta else None

    def _limites_ok(self, conta: str, dados: ContaPublicacao | None) -> str:
        """Devolve o motivo da recusa, ou string vazia se pode publicar."""
        agora = self.relogio()
        hoje = datetime.fromtimestamp(agora, tz=timezone.utc).date().isoformat()

        dia_anterior, enviados = self._envios_do_dia_por_conta.get(conta, ("", 0))
        if dia_anterior != hoje:
            enviados = 0
        if dados is not None and enviados >= dados.max_por_dia:
            return f"limite diário atingido ({enviados}/{dados.max_por_dia} posts nesta conta)"

        if dados is not None and dados.intervalo_min_min > 0:
            ultimo = self._ultimo_envio_por_conta.get(conta)
            if ultimo is not None:
                decorrido = (agora - ultimo) / 60.0
                if decorrido < dados.intervalo_min_min:
                    faltam = dados.intervalo_min_min - decorrido
                    return f"intervalo mínimo de {dados.intervalo_min_min} min ainda não passou (faltam {faltam:.1f} min)"

        if dados is not None and dados.janela:
            inicio, fim = _parse_janela(dados.janela)
            minuto = datetime.fromtimestamp(agora, tz=timezone.utc).hour * 60 + datetime.fromtimestamp(
                agora, tz=timezone.utc
            ).minute
            if not (inicio <= minuto <= fim):
                return f"fora da janela de horário ({dados.janela})"

        return ""

    def _registrar_envio(self, conta: str) -> None:
        agora = self.relogio()
        hoje = datetime.fromtimestamp(agora, tz=timezone.utc).date().isoformat()
        dia_anterior, enviados = self._envios_do_dia_por_conta.get(conta, ("", 0))
        self._envios_do_dia_por_conta[conta] = (hoje, enviados + 1 if dia_anterior == hoje else 1)
        self._ultimo_envio_por_conta[conta] = agora

    def _midia_ok(self, item: Any, midia_path: str | None) -> str:
        """Devolve o motivo da recusa, ou string vazia se a mídia serve.

        O motivo nunca carrega o caminho **nem o nome** do arquivo: ele vai
        para o log e para o relatório, e o nome do arquivo do dono
        (usuário, pastas de segredo, nome do token) não tem business
        nenhum ali. Só a extensão, que basta para o dono entender.
        """
        formato = str(getattr(item, "formato", ""))
        if formato not in FORMATOS_COM_MIDIA:
            return ""
        if not midia_path:
            return f"mídia ausente: {formato} exige arquivo (midia_path) para publicar"
        caminho = Path(midia_path)
        extensao = caminho.suffix.casefold().lstrip(".")
        tipo = extensao or "arquivo"
        if not caminho.exists():
            return f"mídia ausente: arquivo {tipo} não encontrado"
        if not caminho.is_file():
            return f"mídia ausente: o caminho informado não é um arquivo {tipo}"
        return ""

    # ===== Fila =====

    def _em_retentativa(self, id_publicacao: str, *, excluir: str = "") -> bool:
        """True se já existe uma tentativa (pendente ou feita) com esta chave."""
        if id_publicacao in self._por_id_publicacao:
            return True
        return any(
            entrada.id_publicacao == id_publicacao
            and entrada.id != excluir
            and entrada.estado in (ESTADO_PENDENTE, ESTADO_ENVIADO, ESTADO_FALHOU, ESTADO_AGENDADO)
            for entrada in self._fila.values()
        )

    async def publicar_item(
        self,
        item: ItemSocialMedia,
        *,
        conta: str | None = None,
        midia_path: str | None = None,
        forcar_confirmacao: bool = False,
    ) -> StatusPublicacao:
        """Põe o item na fila e publica se as travas permitirem."""
        nome_conta = conta or ""
        dados = self._conta_efetiva(conta)
        modo = self._modo_efetivo(conta)
        rede = dados.rede if dados else self.config.conector_padrao
        id_publicacao = _id_publicacao_estavel(item.id, nome_conta, rede)

        entrada = _Entrada(
            id=f"pub-tentativa-{hashlib.sha256((id_publicacao + str(len(self._fila))).encode()).hexdigest()[:10]}",
            item=item,
            conta=nome_conta,
            rede=rede,
            modo=modo,
            id_publicacao=id_publicacao,
        )
        entrada.dry_run = self.config.dry_run
        self._fila[entrada.id] = entrada

        # --- Trava 4: kill switch interrompe tudo, na hora.
        if self._parado():
            return self._recusar(entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)")

        # --- Trava 1: linter sem bloqueia, em qualquer modo.
        bloqueios = self._bloqueios_do_linter(item)
        if bloqueios:
            return self._recusar(entrada, "bloqueado pelo linter: " + "; ".join(bloqueios))

        # --- Trava 6: divulgação de afiliado conferida de novo.
        if getattr(item, "eh_afiliado", False) and not _tem_divulgacao(
            self._texto_que_vai_ao_ar(item)
        ):
            return self._recusar(
                entrada, "afiliado sem divulgação: use '#publi' ou 'link de afiliado'"
            )

        # --- Item aprovado por humano (modo agendado e automático exigem).
        if getattr(item, "status", "") != STATUS_APROVADO and modo != MODO_MANUAL:
            return self._recusar(entrada, "item não está aprovado por humano")

        # --- Idempotência: já publicado (ou tentado) com esta chave.
        if self._em_retentativa(id_publicacao, excluir=entrada.id):
            return self._recusar(
                entrada, "duplicado: este item já foi publicado (id_publicacao já usado)"
            )

        # --- Modo manual: só sai com confirmação do dono.
        if modo == MODO_MANUAL and not forcar_confirmacao:
            return self._pendente(entrada, "aguardando confirmação do dono (modo manual)")

        # --- Modo automático: zero aviso também é exigido.
        if modo == MODO_AUTOMATICO:
            avisos = self._avisos_do_linter(item)
            if avisos:
                return self._recusar(entrada, "modo automático exige zero aviso: " + "; ".join(avisos))

        # --- Limites por conta.
        limite = self._limites_ok(nome_conta, dados)
        if limite:
            return self._recusar(entrada, limite)

        # --- Mídia exigida.
        midia = midia_path if midia_path is not None else getattr(item, "midia_path", None)
        problema_midia = self._midia_ok(item, midia)
        if problema_midia:
            entrada.estado = ESTADO_FALHOU
            entrada.motivo = problema_midia
            self._gravar_log(entrada, ESTADO_FALHOU)
            return self._status(entrada)

        # --- Trava 2: dry_run monta e valida, não envia.
        if self.config.dry_run:
            return self._pendente(entrada, "dry_run: montagem validada, nada enviado")

        return await self._enviar(entrada, midia)

    async def _enviar(self, entrada: _Entrada, midia: str | None) -> StatusPublicacao:
        """Chama o conector. Falha de rede vira ``falhou`` com retentativa.

        A retentativa automática respeita o teto de ``MAX_RETENTATIVAS`` e o
        backoff: o item volta para a fila com ``proxima_tentativa`` no
        futuro, e ``reprocessar_fila`` o manda de novo quando a hora chega.

        O kill switch é conferido **aqui**, no ponto exato da chamada de
        rede — e não só na entrada da fila. Quem chama pode ter conferido
        antes de o arquivo de parada aparecer.
        """
        if self._parado():
            return self._recusar(
                entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)"
            )

        conector = self.conector
        if hasattr(conector, "conta_atual"):
            conector.conta_atual = entrada.conta

        resultado: ResultadoPublicacao = conector.publicar(entrada.item, midia_path=midia)
        entrada.tentativas += 1
        entrada.id_post = resultado.id_post

        if resultado.ok:
            self._por_id_publicacao[entrada.id_publicacao] = entrada.id
            self._registrar_envio(entrada.conta)
            entrada.estado = ESTADO_ENVIADO
            entrada.enviado_em = agora_iso()
            entrada.motivo = resultado.detalhe
            self._gravar_log(entrada, ESTADO_ENVIADO)
            return self._status(entrada)

        entrada.motivo = redigir_segredos(resultado.erro or "falha ao publicar")

        if entrada.tentativas < MAX_RETENTATIVAS:
            # Ainda cabe retentativa: a tentativa FALHOU, mas o item fica
            # marcado para nova tentativa com backoff. O estado é "falhou"
            # (a tentativa falhou); a retentativa é o que a fila faz depois.
            espera = self._backoff(entrada.tentativas)
            entrada.estado = ESTADO_FALHOU
            entrada.proxima_tentativa = self.relogio() + espera
            entrada.motivo = f"{entrada.motivo} (nova tentativa em {espera:.0f} s)"
            self._gravar_log(entrada, ESTADO_FALHOU)
            return self._status(entrada)

        # Acabaram as tentativas: registra a chave para que o mesmo
        # id_publicacao nunca vire um segundo post.
        self._por_id_publicacao[entrada.id_publicacao] = entrada.id
        entrada.estado = ESTADO_FALHOU
        entrada.proxima_tentativa = 0.0
        self._gravar_log(entrada, ESTADO_FALHOU)
        return self._status(entrada)

    def _backoff(self, tentativas: int) -> float:
        """Espera antes da próxima tentativa: 60 s, 120 s, 240 s…"""
        return BACKOFF_BASE_S * (2 ** max(0, tentativas - 1))

    async def reprocessar_fila(self, *, limite: int = 20) -> list[StatusPublicacao]:
        """Manda de novo o que falhou e a hora da retentativa chegou.

        Só entra quem tem ``proxima_tentativa`` marcada e vencida — o item
        que esgotou as tentativas não volta sozinho.
        """
        agora = self.relogio()
        saida: list[StatusPublicacao] = []
        pendentes = [
            entrada
            for entrada in self._fila.values()
            if entrada.estado == ESTADO_FALHOU
            and entrada.proxima_tentativa
            and entrada.proxima_tentativa <= agora
        ]
        for entrada in pendentes[:limite]:
            if self._parado():
                saida.append(self._recusar(entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)"))
                continue
            # A chave só está registrada depois do envio ou do esgotamento das
            # tentativas; enquanto isso, o item volta para a fila.
            if entrada.id_publicacao in self._por_id_publicacao:
                saida.append(self._recusar(entrada, "duplicado: este item já foi publicado"))
                continue
            saida.append(await self._enviar(entrada, getattr(entrada.item, "midia_path", None)))
        return saida

    async def confirmar(self, id_entrada: str) -> StatusPublicacao:
        """O dono confirma: manda o que estava pendente."""
        entrada = self._fila.get(id_entrada)
        if entrada is None:
            raise ErroPublicacao(f"Publicação {id_entrada!r} não está na fila.")

        if self._parado():
            return self._recusar(entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)")

        if entrada.id_publicacao in self._por_id_publicacao:
            return self._recusar(entrada, "duplicado: este item já foi publicado")

        bloqueios = self._bloqueios_do_linter(entrada.item)
        if bloqueios:
            return self._recusar(entrada, "bloqueado pelo linter: " + "; ".join(bloqueios))

        if getattr(entrada.item, "eh_afiliado", False) and not _tem_divulgacao(
            self._texto_que_vai_ao_ar(entrada.item)
        ):
            return self._recusar(
                entrada, "afiliado sem divulgação: use '#publi' ou 'link de afiliado'"
            )

        limite = self._limites_ok(entrada.conta, self._conta_efetiva(entrada.conta))
        if limite:
            return self._recusar(entrada, limite)

        midia = getattr(entrada.item, "midia_path", None)
        problema_midia = self._midia_ok(entrada.item, midia)
        if problema_midia:
            entrada.estado = ESTADO_FALHOU
            entrada.motivo = problema_midia
            self._gravar_log(entrada, ESTADO_FALHOU)
            return self._status(entrada)

        if self.config.dry_run:
            return self._pendente(entrada, "dry_run: montagem validada, nada enviado")

        return await self._enviar(entrada, midia)

    async def retry(
        self,
        resultado_id: str | None,
        *,
        item: ItemSocialMedia | None = None,
        conta: str | None = None,
    ) -> StatusPublicacao:
        """Retentativa explícita do dono: nova tentativa, deliberada.

        A retentativa automática (com backoff) acontece dentro da fila; aqui
        o dono decide. A chave de idempotência é liberada de propósito — é
        uma tentativa nova autorizada — e o registro anterior continua no log.
        """
        if resultado_id is not None:
            entrada_anterior = self._fila.get(resultado_id)
            if entrada_anterior is None:
                raise ErroPublicacao(f"Publicação {resultado_id!r} não está na fila.")
            item = entrada_anterior.item
            conta = entrada_anterior.conta
            # Libera a chave da tentativa anterior: o dono pediu de novo.
            self._por_id_publicacao.pop(entrada_anterior.id_publicacao, None)

        if item is None:
            raise ErroPublicacao("Nada para tentar de novo: informe o item.")

        nome_conta = conta or ""
        dados = self._conta_efetiva(conta)
        rede = dados.rede if dados else self.config.conector_padrao
        id_publicacao = _id_publicacao_estavel(item.id, nome_conta, rede)
        # Libera a chave anterior: o dono pediu de novo, mesmo sem o id da fila.
        self._por_id_publicacao.pop(id_publicacao, None)

        entrada = _Entrada(
            id=f"pub-tentativa-{hashlib.sha256((id_publicacao + str(len(self._fila))).encode()).hexdigest()[:10]}",
            item=item,
            conta=nome_conta,
            rede=rede,
            modo=self._modo_efetivo(conta),
            id_publicacao=id_publicacao,
        )
        entrada.dry_run = self.config.dry_run
        self._fila[entrada.id] = entrada

        if self._parado():
            return self._recusar(entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)")

        bloqueios = self._bloqueios_do_linter(item)
        if bloqueios:
            return self._recusar(entrada, "bloqueado pelo linter: " + "; ".join(bloqueios))

        limite = self._limites_ok(nome_conta, dados)
        if limite:
            return self._recusar(entrada, limite)

        midia = getattr(item, "midia_path", None)
        problema_midia = self._midia_ok(item, midia)
        if problema_midia:
            entrada.estado = ESTADO_FALHOU
            entrada.motivo = problema_midia
            self._gravar_log(entrada, ESTADO_FALHOU)
            return self._status(entrada)

        if self.config.dry_run:
            return self._pendente(entrada, "dry_run: montagem validada, nada enviado")

        return await self._enviar(entrada, midia)

    async def publicar_agora(self, id_entrada: str, *, conta: str | None = None) -> StatusPublicacao:
        """Interface mínima: publica agora o que está na fila."""
        return await self.confirmar(id_entrada)

    # ===== Registro =====

    def _recusar(self, entrada: _Entrada, motivo: str) -> StatusPublicacao:
        entrada.estado = ESTADO_BLOQUEADO
        entrada.motivo = motivo
        self._gravar_log(entrada, ESTADO_BLOQUEADO)
        return self._status(entrada)

    def _pendente(self, entrada: _Entrada, motivo: str) -> StatusPublicacao:
        entrada.estado = ESTADO_PENDENTE
        entrada.motivo = motivo
        self._gravar_log(entrada, ESTADO_PENDENTE)
        return self._status(entrada)

    def _status(self, entrada: _Entrada) -> StatusPublicacao:
        return StatusPublicacao(
            id=entrada.id,
            estado=entrada.estado,
            item_id=entrada.item.id,
            conta=entrada.conta,
            rede=entrada.rede,
            modo=entrada.modo,
            motivo=redigir_segredos(entrada.motivo),
            id_publicacao=entrada.id_publicacao,
            id_post=entrada.id_post,
            dry_run=entrada.dry_run,
            tentativas=entrada.tentativas,
            quando=entrada.criado_em,
        )

    def _gravar_log(self, entrada: _Entrada, resultado: str) -> None:
        """Grava no log local. O motivo passa pelo filtro de segredo."""
        self.log.registrar(
            RegistroPublicacao(
                quando=agora_iso(),
                conta=entrada.conta,
                rede=entrada.rede,
                item_id=entrada.item.id,
                resultado=resultado,
                id_publicacao=entrada.id_publicacao,
                id_post=entrada.id_post,
                modo=entrada.modo,
                dry_run=entrada.dry_run,
                motivo=redigir_segredos(entrada.motivo),
                extras={
                    "tentativas": str(entrada.tentativas),
                    # Chave que ainda pode virar post: o log não pode gastar
                    # a idempotência enquanto há retentativa marcada.
                    "retentativa_pendente": "sim" if entrada.proxima_tentativa else "nao",
                },
            )
        )

    # ===== Interface mínima =====

    def listar_fila(self, estado: str | None = None) -> list[dict[str, Any]]:
        """Fila de publicação (pendentes por padrão)."""
        entradas = list(self._fila.values())
        if estado is not None:
            entradas = [entrada for entrada in entradas if entrada.estado == estado]
        entradas.sort(key=lambda entrada: entrada.criado_em, reverse=True)
        return [self._status(entrada).to_dict() for entrada in entradas]

    def ver_log(self, limite: int = 50) -> list[dict[str, Any]]:
        """Histórico do log de publicação."""
        return self.log.registros(limite=limite)

    def status(self) -> dict[str, Any]:
        """Resumo local. Nunca inclui credencial."""
        estados: dict[str, int] = {estado: 0 for estado in ESTADOS_VALIDOS}
        for entrada in self._fila.values():
            estados[entrada.estado] = estados.get(entrada.estado, 0) + 1
        return {
            "total": len(self._fila),
            "modo_padrao": self.config.modo_padrao,
            "dry_run": self.config.dry_run,
            "parado": self._parado(),
            "rede_padrao": self.config.conector_padrao,
            "estados": estados,
            "contas": [conta.nome for conta in self.config.contas],
            "credenciais_carregadas": sorted(self._credenciais.keys()),
        }

    def agendados(self) -> list[dict[str, Any]]:
        """Itens com horário marcado (modo agendado)."""
        return [
            self._status(entrada).to_dict()
            for entrada in self._fila.values()
            if entrada.estado == ESTADO_AGENDADO
        ]

    async def agendar(
        self,
        item: ItemSocialMedia,
        *,
        conta: str | None = None,
        quando: Any = None,
    ) -> StatusPublicacao:
        """Agenda a publicação. Só modo agendado usa isto."""
        nome_conta = conta or ""
        dados = self._conta_efetiva(conta)
        rede = dados.rede if dados else self.config.conector_padrao
        id_publicacao = _id_publicacao_estavel(item.id, nome_conta, rede)
        entrada = _Entrada(
            id=f"pub-agenda-{hashlib.sha256((id_publicacao + str(len(self._fila))).encode()).hexdigest()[:10]}",
            item=item,
            conta=nome_conta,
            rede=rede,
            modo=MODO_AGENDADO,
            id_publicacao=id_publicacao,
        )
        entrada.dry_run = self.config.dry_run
        self._fila[entrada.id] = entrada

        if self._parado():
            return self._recusar(entrada, "publicação parada: kill switch ativo (PARAR_PUBLICACAO)")

        bloqueios = self._bloqueios_do_linter(item)
        if bloqueios:
            return self._recusar(entrada, "bloqueado pelo linter: " + "; ".join(bloqueios))

        if getattr(item, "status", "") != STATUS_APROVADO:
            return self._recusar(entrada, "agendamento exige item aprovado por humano")

        entrada.estado = ESTADO_AGENDADO
        entrada.motivo = f"agendado para {quando}" if quando else "agendado"
        self._gravar_log(entrada, ESTADO_AGENDADO)
        return self._status(entrada)
