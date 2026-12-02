"""Serviço do Radar de Reclamações: coleta em thread, importação assistida, ranking, distribuição e agenda.

A tela só fala com este serviço. Rede e disco pesado rodam no ``Executor``;
a distribuição (que mexe na lista de ofertas e nas caixas dos agentes) e o
relatório rodam na thread principal, ao receber o evento de conclusão.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time as hora_do_dia, timedelta
from pathlib import Path
from typing import Any

from ..ia.nsi_fetcher import FetcherSeguro
from ..orquestrador.nsi_estimador import ErroConfigEstimativas, parse_estimativas_yaml
from ..orquestrador.radar_analise import CLASSES, ItemRanking, PesosRanking, Reclamacao, normalizar, rankear
from ..orquestrador.radar_coletor import (
    MODO_ASSISTIDO,
    MODO_AUTOMATICO,
    ColetorRadar,
    ConfigRadar,
    Plataforma,
    ResultadoPlataforma,
    importar_pagina_salva,
    plataformas_da_config,
    url_lista,
)
from ..orquestrador.radar_distribuicao import DistribuidorRadar, EnvioRadar, link_biblioteca_anuncios
from ..orquestrador.radar_relatorio import DadosRelatorioRadar, RelatorioRadar, gravar_relatorio
from ..ui.trabalhos import CANCELADO, CONCLUIDO, ERRO, PROGRESSO, ControleTrabalho, EventoTrabalho, Executor
from .configuracoes import ChaveNaoEncontrada, editar_yaml, formatar_escalar
from .nsi import Notificacao

logger = logging.getLogger(__name__)

TRABALHO_RADAR = "radar"
TRABALHO_IMPORTAR = "radar_importar"
AGENTE_RADAR = "radar"
ARQUIVO_CONFIG = "radar_reclamacoes.yaml"
PERIODOS = (3, 7, 30)
DIAS_GUARDADOS = 30
EXTENSOES_PAGINA = (".html", ".htm")
FASE_VAZIO, FASE_CARREGANDO, FASE_PRONTO, FASE_ERRO = "vazio", "carregando", "pronto", "erro"
_RE_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
ORDENS = ("nota", "volume", "crescimento", "produto")


@dataclass(slots=True)
class EstadoRadar:
    fase: str = FASE_VAZIO
    plataforma_atual: str = ""
    ultima_atualizacao: str = ""
    ultima_execucao_dia: str = ""
    avisos: list[str] = field(default_factory=list)
    relatorio: RelatorioRadar | None = None


class ServicoRadar:
    def __init__(self, executor: Executor, *, pasta_config: Path, pasta_dados: Path, reports_dir: Path,
                 destinos: dict[str, Callable[[dict[str, Any]], None]],
                 fabrica_fetcher: Callable[[ConfigRadar], FetcherSeguro] | None = None,
                 hoje: Callable[[], date] = date.today, agora: Callable[[], datetime] = datetime.now,
                 abrir_link: Callable[[str], Any] = webbrowser.open,
                 config_mudou: Callable[[], None] = lambda: None) -> None:
        self.executor = executor
        self.caminho_config = Path(pasta_config) / ARQUIVO_CONFIG
        self.pasta_dados = Path(pasta_dados)
        self.pasta_importar = self.pasta_dados / "radar_importar"
        self.reports_dir = Path(reports_dir)
        self._fabrica_fetcher = fabrica_fetcher or (lambda c: FetcherSeguro(timeout=c.timeout_s,
                                                                            user_agent=c.user_agent))
        self._hoje = hoje
        self._agora = agora
        self.abrir_link = abrir_link
        self._config_mudou = config_mudou
        self.estado = EstadoRadar()
        self.pausado = False
        self.reclamacoes: list[Reclamacao] = self._ler_reclamacoes()
        self.ignorados: set[str] = set(self._ler_json("radar_ignorados.json", []))
        self.distribuidor = DistribuidorRadar(self.pasta_dados / "radar_envios.json", destinos,
                                              ignorados=lambda: self.ignorados)
        if self.reclamacoes:
            self.estado.fase = FASE_PRONTO

    # ------------------------------------------------------------ config

    def _texto_config(self) -> str:
        try:
            return self.caminho_config.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _dados_config(self) -> dict[str, Any]:
        try:
            return parse_estimativas_yaml(self._texto_config())
        except ErroConfigEstimativas as exc:
            logger.warning("Config do Radar inválida: %s", exc)
            return {}

    def config(self) -> ConfigRadar:
        return ConfigRadar.de_dict(self._dados_config().get("coleta", {}))

    def pesos(self) -> PesosRanking:
        return PesosRanking.de_dict(self._dados_config().get("ranking", {}))

    def plataformas(self) -> list[Plataforma]:
        return plataformas_da_config(self._dados_config())

    def agendamento(self) -> tuple[bool, str]:
        bloco = self._dados_config().get("agendamento", {})
        return bool(bloco.get("ativo", False)), str(bloco.get("horario", "08:00"))

    def _gravar_config(self, texto: str) -> None:
        temporario = self.caminho_config.with_suffix(".yaml.tmp")
        temporario.write_text(texto, encoding="utf-8")
        os.replace(temporario, self.caminho_config)
        self._config_mudou()

    def _editar_plataforma(self, chave: str, **valores: Any) -> None:
        texto = self._texto_config()
        for campo, valor in valores.items():
            try:
                texto = editar_yaml(texto, (f"plataforma_{chave}", campo), valor)
            except ChaveNaoEncontrada:
                logger.warning("Plataforma %s sem o campo %s na config", chave, campo)
        self._gravar_config(texto)

    def adicionar_plataforma(self, nome: str, slug: str) -> str | None:
        nome, slug = nome.strip(), slug.strip().lower()
        if not nome:
            return "Dê um nome para a plataforma."
        if not _RE_SLUG.fullmatch(slug):
            return "Slug inválido: use letras minúsculas, números e hífen (o trecho depois de /empresa/)."
        chave = re.sub(r"[^a-z0-9]", "", slug)
        if any(p.chave == chave or p.slug == slug for p in self.plataformas()):
            return "Essa plataforma já está cadastrada."
        bloco = (f"\nplataforma_{chave}:\n  nome: {formatar_escalar(nome)}\n  slug: {formatar_escalar(slug)}\n"
                 f"  ativo: false\n  confirmado: false\n  modo: \"{MODO_ASSISTIDO}\"\n  motivo: \"\"\n")
        self._gravar_config(self._texto_config().rstrip("\n") + "\n" + bloco)
        return None

    def remover_plataforma(self, chave: str) -> None:
        saida: list[str] = []
        pulando = False
        for linha in self._texto_config().splitlines(keepends=True):
            if not linha.startswith((" ", "\t")) and linha.strip():
                pulando = linha.strip() == f"plataforma_{chave}:"
            if not pulando:
                saida.append(linha)
        self._gravar_config("".join(saida))

    def alternar_plataforma(self, chave: str) -> None:
        atual = next((p for p in self.plataformas() if p.chave == chave), None)
        if atual is not None:
            self._editar_plataforma(chave, ativo=not atual.ativo)

    def automatica(self) -> bool:
        return self.config().automatica

    # ------------------------------------------------------------ persistência

    def _ler_json(self, nome: str, padrao: Any) -> Any:
        try:
            return json.loads((self.pasta_dados / nome).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return padrao

    def _gravar_json(self, nome: str, dados: Any) -> None:
        self.pasta_dados.mkdir(parents=True, exist_ok=True)
        caminho = self.pasta_dados / nome
        temporario = caminho.with_suffix(".tmp")
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporario, caminho)

    def _ler_reclamacoes(self) -> list[Reclamacao]:
        bruto = self._ler_json("radar_reclamacoes.json", {})
        lista = bruto.get("reclamacoes", []) if isinstance(bruto, dict) else []
        self.estado.ultima_atualizacao = str(bruto.get("ultima_atualizacao", "")) if isinstance(bruto, dict) else ""
        itens: list[Reclamacao] = []
        for dados in lista:
            try:
                itens.append(Reclamacao.de_dict(dados))
            except (KeyError, ValueError):
                continue
        return itens

    def _mesclar(self, novas: list[Reclamacao]) -> None:
        limite = self._hoje() - timedelta(days=DIAS_GUARDADOS)
        por_link = {r.link or f"{r.plataforma}|{r.titulo}|{r.data}": r for r in self.reclamacoes if r.data >= limite}
        for r in novas:
            por_link[r.link or f"{r.plataforma}|{r.titulo}|{r.data}"] = r
        self.reclamacoes = sorted(por_link.values(), key=lambda r: r.data, reverse=True)
        self.estado.ultima_atualizacao = self._agora().isoformat(timespec="minutes")
        self._gravar_json("radar_reclamacoes.json", {"ultima_atualizacao": self.estado.ultima_atualizacao,
                                                     "reclamacoes": [r.to_dict() for r in self.reclamacoes]})

    # ------------------------------------------------------------ consultas

    @property
    def rodando(self) -> bool:
        return self.executor.rodando(TRABALHO_RADAR) or self.executor.rodando(TRABALHO_IMPORTAR)

    def agente_ativo(self) -> str | None:
        return AGENTE_RADAR if self.rodando else None

    def lidas(self, dias: int = 3) -> int:
        limite = self._hoje() - timedelta(days=dias - 1)
        return sum(1 for r in self.reclamacoes if r.data >= limite)

    def ranking(self, *, periodo: int = 7, plataforma: str = "", classe: str = "", busca: str = "",
                ordem: str = "nota", incluir_ignorados: bool = False) -> list[ItemRanking]:
        limite = self._hoje() - timedelta(days=periodo - 1)
        base = [r for r in self.reclamacoes if r.data >= limite and (not plataforma or r.plataforma == plataforma)]
        itens = rankear(base, self._hoje(), self.pesos())
        if not incluir_ignorados:
            itens = [i for i in itens if normalizar(i.produto) not in {normalizar(p) for p in self.ignorados}]
        if classe in CLASSES:
            itens = [i for i in itens if i.classe == classe]
        if busca.strip():
            termo = normalizar(busca)
            itens = [i for i in itens if termo in normalizar(i.produto)]
        chaves: dict[str, Callable[[ItemRanking], Any]] = {
            "volume": lambda i: -float(i.volume_7d.valor or 0),
            "crescimento": lambda i: -float(i.crescimento.valor or 0),
            "produto": lambda i: normalizar(i.produto),
        }
        return sorted(itens, key=chaves[ordem]) if ordem in chaves else itens

    def item(self, produto: str, periodo: int = 7) -> ItemRanking | None:
        return next((i for i in self.ranking(periodo=periodo, incluir_ignorados=True) if i.produto == produto),
                    None)

    def envios(self) -> list[EnvioRadar]:
        return list(reversed(self.distribuidor.historico()))

    def aviso_modo(self) -> str:
        """Por que a coleta está como está (mostrado no topo da tela)."""
        if not self.automatica():
            return ("Coleta automática desligada: o Reclame Aqui bloqueia acesso automático (verificação do "
                    "Cloudflare) e os termos de uso não puderam ser lidos. Use Importar página salva.")
        assistidas = [p.nome for p in self.plataformas() if p.ativo and p.modo == MODO_ASSISTIDO]
        if assistidas:
            return f"Modo assistido em: {', '.join(assistidas)} (bloqueio registrado; nada é contornado)."
        return ""

    # ------------------------------------------------------------ ações

    def ignorar(self, produto: str) -> None:
        self.ignorados.add(produto)
        self._gravar_json("radar_ignorados.json", sorted(self.ignorados))

    def deixar_de_ignorar(self, produto: str) -> None:
        self.ignorados.discard(produto)
        self._gravar_json("radar_ignorados.json", sorted(self.ignorados))

    def abrir_anuncios(self, produto: str) -> None:
        self.abrir_link(link_biblioteca_anuncios(produto))

    def abrir_reclamacoes(self, produto: str) -> None:
        item = self.item(produto, periodo=DIAS_GUARDADOS)
        if item is not None and item.links:
            self.abrir_link(item.links[0])
            return
        plataforma = next((p for p in self.plataformas() if item and p.nome in item.plataformas), None)
        if plataforma is not None:
            self.abrir_link(url_lista(plataforma.slug))

    def pausar(self) -> None:
        self.pausado = True

    def retomar(self) -> None:
        self.pausado = False

    def cancelar(self) -> None:
        self.executor.cancelar(TRABALHO_RADAR)
        self.executor.cancelar(TRABALHO_IMPORTAR)

    def atualizar_agora(self) -> str | None:
        if self.rodando:
            return "O Radar já está trabalhando."
        config = self.config()
        if not config.automatica:
            return self.aviso_modo()
        alvos = [p for p in self.plataformas() if p.ativo and p.modo == MODO_AUTOMATICO]
        if not alvos:
            return "Nenhuma plataforma ativa em modo automático. Use Importar página salva."
        fetcher = self._fabrica_fetcher(config)
        hoje = self._hoje()
        pasta_cache = self.pasta_dados / "radar_cache"

        def tarefa(controle: ControleTrabalho) -> list[ResultadoPlataforma]:
            coletor = ColetorRadar(fetcher, config, pasta_cache=pasta_cache, hoje=lambda: hoje,
                                   cancelado=lambda: controle.cancelado)
            resultados: list[ResultadoPlataforma] = []
            for plataforma in alvos:
                if controle.cancelado:
                    break
                controle.emitir(plataforma.nome, f"Lendo {plataforma.nome}")
                resultados.append(coletor.coletar(plataforma))
            return resultados

        self.executor.submeter(TRABALHO_RADAR, tarefa)
        self.estado.fase = FASE_CARREGANDO
        self.estado.ultima_execucao_dia = hoje.isoformat()
        return None

    def importar_paginas(self) -> str | None:
        """Modo assistido: lê as páginas salvas em ``dados/radar_importar`` e move para ``importadas``."""
        if self.rodando:
            return "O Radar já está trabalhando."
        self.pasta_importar.mkdir(parents=True, exist_ok=True)
        arquivos = sorted(p for p in self.pasta_importar.iterdir() if p.suffix.lower() in EXTENSOES_PAGINA)
        if not arquivos:
            return (f"Nenhuma página salva em {self.pasta_importar}. No navegador, abra "
                    "reclameaqui.com.br/empresa/<plataforma>/lista-reclamacoes/, salve com Ctrl+S nessa pasta "
                    "e clique de novo.")
        plataformas = self.plataformas()
        config = self.config()
        hoje = self._hoje()
        destino = self.pasta_importar / "importadas"

        def tarefa(controle: ControleTrabalho) -> list[Any]:
            saida = []
            for arquivo in arquivos:
                if controle.cancelado:
                    break
                controle.emitir(arquivo.name, f"Importando {arquivo.name}")
                lido = importar_pagina_salva(arquivo, plataformas, hoje=hoje, janela_dias=config.janela_dias)
                if lido.plataforma is not None:
                    destino.mkdir(exist_ok=True)
                    shutil.move(str(arquivo), str(destino / arquivo.name))
                saida.append(lido)
            return saida

        self.executor.submeter(TRABALHO_IMPORTAR, tarefa)
        self.estado.fase = FASE_CARREGANDO
        return None

    def tique(self) -> None:
        """Agenda diária: dispara a coleta automática no horário configurado (uma vez por dia)."""
        ativo, horario = self.agendamento()
        if not ativo or self.pausado or self.rodando or not self.automatica():
            return
        agora = self._agora()
        try:
            alvo = hora_do_dia.fromisoformat(horario)
        except ValueError:
            return
        if agora.time() >= alvo and self.estado.ultima_execucao_dia != agora.date().isoformat():
            self.atualizar_agora()

    # ------------------------------------------------------------ eventos

    def ao_evento(self, evento: EventoTrabalho) -> Notificacao | None:
        if evento.tipo == PROGRESSO:
            self.estado.plataforma_atual = str(evento.dados)
            return None
        self.estado.plataforma_atual = ""
        if evento.tipo == CANCELADO:
            self.estado.fase = FASE_PRONTO if self.reclamacoes else FASE_VAZIO
            return Notificacao("Radar cancelado.", "alerta")
        if evento.tipo == ERRO:
            self.estado.fase = FASE_ERRO
            return Notificacao(evento.mensagem, "perigo", evento.detalhe, registrar=True)
        if evento.tipo != CONCLUIDO:
            return None
        avisos: list[str] = []
        novas: list[Reclamacao] = []
        if evento.trabalho == TRABALHO_RADAR:
            for r in evento.dados:
                novas += r.reclamacoes
                avisos += self._aplicar_resultado(r)
        else:
            for lido in evento.dados:
                if lido.plataforma is None:
                    avisos.append(f"{lido.arquivo.name}: {lido.erro}")
                    continue
                novas += lido.reclamacoes
                self._editar_plataforma(lido.plataforma.chave, confirmado=True, ativo=True)
        self._mesclar(novas)
        self.estado.avisos = avisos
        envios, relatorio = self.fechar_dia(avisos)
        self.estado.fase = FASE_PRONTO
        self.estado.relatorio = relatorio
        texto = f"Radar: {len(novas)} reclamações novas, {len(envios)} envio(s) aos agentes."
        if avisos:
            return Notificacao(f"{texto} {avisos[0]}", "alerta", "\n".join(avisos))
        return Notificacao(texto, "sucesso")

    def _aplicar_resultado(self, r: ResultadoPlataforma) -> list[str]:
        chave = r.plataforma.chave
        if r.bloqueado:
            self._editar_plataforma(chave, modo=MODO_ASSISTIDO, motivo=r.motivo[:200])
            return [f"{r.plataforma.nome}: {r.motivo} → modo assistido (Importar página salva)."]
        if r.confirmado:
            self._editar_plataforma(chave, confirmado=True)
        elif r.motivo:
            self._editar_plataforma(chave, ativo=False, motivo=r.motivo[:200])
            return [f"{r.plataforma.nome}: {r.motivo}"]
        return []

    def fechar_dia(self, limitacoes: list[str]) -> tuple[list[EnvioRadar], RelatorioRadar]:
        """Distribui o ranking (sem repetir no dia) e grava o relatório do dia."""
        hoje = self._hoje()
        config = self.config()
        ranking = self.ranking(periodo=PERIODOS[1])
        total = self.lidas(config.janela_dias)
        envios = self.distribuidor.distribuir(ranking, hoje, total)
        hoje_envios = [e for e in self.distribuidor.historico() if e.data == hoje.isoformat()]
        dados = DadosRelatorioRadar(
            hoje=hoje, ranking=ranking, total_lidas=total, janela_dias=config.janela_dias,
            plataformas_lidas=sorted({r.plataforma for r in self.reclamacoes}),
            limitacoes=[*limitacoes, *(f"{p.nome}: modo assistido — {p.motivo or 'sem coleta automática'}"
                                       for p in self.plataformas() if p.modo == MODO_ASSISTIDO and p.ativo)],
            envios=hoje_envios,
        )
        return envios, gravar_relatorio(self.reports_dir, dados)
