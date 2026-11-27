"""Importador de métricas do Gerenciador de Anúncios do Meta (CSV/XLSX)."""

from __future__ import annotations

import csv
import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl

from escritorio.dados.models import AdMetric

logger = logging.getLogger(__name__)

# Mapeamento de sinônimos de colunas (PT/EN)
COLUMN_SYNONYMS = {
    "data": ["data", "day", "date", "dia"],
    "campanha": ["campanha", "campaign", "campaign name", "nome da campanha"],
    "conjunto": ["conjunto", "ad set", "adset", "ad set name", "nome do conjunto"],
    "anuncio": ["anúncio", "anuncio", "ad", "ad name", "nome do anúncio", "nome do anuncio"],
    "gasto": ["valor usado (brl)", "valor usado", "amount spent", "amount_spent", "gasto", "spend", "custo"],
    "impressoes": ["impressões", "impressoes", "impressions", "imps"],
    "cliques": ["cliques no link", "cliques", "link clicks", "link_clicks", "clicks", "cliques (todos)", "clicks (all)"],
    "compras": ["compras", "purchases", "purchase", "conversões de compra", "conversoes de compra"],
    "receita": [
        "valor de conversão de compras", "valor de conversao de compras",
        "purchase conversion value", "purchase_conversion_value",
        "receita", "revenue", "valor de conversão", "valor de conversao"
    ],
    "plays_3s": [
        "reproduções de 3 segundos do vídeo", "reproducoes de 3 segundos do video",
        "3-second video plays", "3_second_video_plays", "video_3s_plays",
        "reproduções de vídeo de 3s", "reproducoes de video de 3s"
    ],
}

# Mapeamento reverso: nome normalizado -> sinônimos
NORMALIZED_TO_SYNONYMS = {k: v for k, v in COLUMN_SYNONYMS.items()}


def normalize_header(header: str) -> str:
    """Normaliza cabeçalho: minúsculas, sem acentos, sem parênteses, underscores."""
    h = header.strip().lower()
    # Remove acentos básicos
    replacements = {
        "á": "a", "à": "a", "ã": "a", "â": "a",
        "é": "e", "ê": "e",
        "í": "i",
        "ó": "o", "ô": "o", "õ": "o",
        "ú": "u", "ü": "u",
        "ç": "c",
    }
    for a, b in replacements.items():
        h = h.replace(a, b)
    # Remove caracteres especiais
    h = re.sub(r"[()\[\]{}]", "", h)
    h = re.sub(r"[\s/-]+", "_", h)
    h = h.strip("_")
    return h


def find_column(headers: list[str], target: str) -> int | None:
    """Encontra índice da coluna pelos sinônimos (match exato ou prefixo/sufixo com underscore)."""
    normalized_headers = [normalize_header(h) for h in headers]
    synonyms = NORMALIZED_TO_SYNONYMS.get(target, [target])

    for syn in synonyms:
        syn_norm = normalize_header(syn)
        for i, nh in enumerate(normalized_headers):
            # Match exato
            if nh == syn_norm:
                return i
            # Match prefixo/sufixo com fronteira de palavra (underscore)
            if nh.startswith(syn_norm + "_") or nh.endswith("_" + syn_norm):
                return i
    return None


def parse_br_number(value: str) -> float:
    """Converte número brasileiro (1.234,56) ou americano (1,234.56) para float."""
    if not value or not value.strip():
        return 0.0
    v = value.strip()
    # Remove símbolos de moeda e espaços
    v = re.sub(r"[R$\s]", "", v)
    # Se tem vírgula e ponto, assume formato BR se vírgula depois do último ponto
    if "," in v and "." in v:
        last_comma = v.rfind(",")
        last_dot = v.rfind(".")
        if last_comma > last_dot:
            # BR: 1.234,56 -> remove pontos, troca vírgula por ponto
            v = v.replace(".", "").replace(",", ".")
        else:
            # US: 1,234.56 -> remove vírgulas
            v = v.replace(",", "")
    elif "," in v:
        # Só vírgula: pode ser BR (1234,56) ou US com separador de milhar (1,234)
        parts = v.split(",")
        if len(parts[-1]) == 2 and len(parts) == 2:
            # Provavelmente decimal BR
            v = v.replace(",", ".")
        else:
            # Separador de milhar US
            v = v.replace(",", "")
    elif "." in v:
        # Só ponto: pode ser decimal US (1234.56) ou separador BR (1.234)
        parts = v.split(".")
        if len(parts[-1]) == 3 and len(parts) == 2:
            # Provavelmente separador de milhar BR
            v = v.replace(".", "")
    try:
        return float(v)
    except ValueError:
        return 0.0


def parse_date(value: str) -> datetime | None:
    """Converte data dd/mm/aaaa ou aaaa-mm-dd para datetime UTC."""
    if not value or not value.strip():
        return None
    v = value.strip()
    # Tenta formatos comuns
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            dt = datetime.strptime(v, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    logger.warning(f"Formato de data não reconhecido: {value}")
    return None


def make_row_hash(row_data: dict[str, Any], arquivo_origem: str) -> str:
    """Gera hash determinístico da linha para deduplicação."""
    # Usa campos principais que identificam única a linha
    key_parts = [
        str(row_data.get("data", "")),
        str(row_data.get("campanha", "")),
        str(row_data.get("conjunto", "")),
        str(row_data.get("anuncio", "")),
        str(row_data.get("gasto", "")),
        arquivo_origem,
    ]
    base = "|".join(key_parts)
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def parse_meta_ads_csv(filepath: str | Path) -> list[AdMetric]:
    """Importa CSV exportado do Gerenciador de Anúncios do Meta."""
    path = Path(filepath)
    metrics: list[AdMetric] = []

    with open(path, "r", encoding="utf-8-sig") as f:
        # Detecta delimitador
        sample = f.read(4096)
        f.seek(0)
        sniffer = csv.Sniffer()
        delimiter = sniffer.sniff(sample).delimiter
        reader = csv.reader(f, delimiter=delimiter)
        headers = next(reader, [])
        if not headers:
            return metrics

        # Encontra índices das colunas
        col_idx = {}
        for field in COLUMN_SYNONYMS.keys():
            idx = find_column(headers, field)
            if idx is not None:
                col_idx[field] = idx

        logger.info(f"Colunas mapeadas: {col_idx}")

        for row_num, row in enumerate(reader, start=2):
            if not row or all(not cell.strip() for cell in row):
                continue

            row_data = {}
            for field, idx in col_idx.items():
                if idx < len(row):
                    row_data[field] = row[idx]
                else:
                    row_data[field] = ""

            # Parseia valores
            data_dt = parse_date(row_data.get("data", ""))
            if not data_dt:
                logger.warning(f"Linha {row_num}: data inválida, pulando")
                continue

            gasto = parse_br_number(row_data.get("gasto", "0"))
            impressoes = int(parse_br_number(row_data.get("impressoes", "0")))
            cliques = int(parse_br_number(row_data.get("cliques", "0")))
            compras = int(parse_br_number(row_data.get("compras", "0")))
            receita = parse_br_number(row_data.get("receita", "0"))
            plays_3s = int(parse_br_number(row_data.get("plays_3s", "0")))

            metric = AdMetric(
                data=data_dt,
                campanha=row_data.get("campanha", "")[:200],
                conjunto=row_data.get("conjunto", "")[:200],
                anuncio=row_data.get("anuncio", "")[:200],
                gasto=gasto,
                impressoes=impressoes,
                cliques=cliques,
                compras=compras,
                receita=receita,
                plays_3s=plays_3s,
                fonte="meta_ads",
                arquivo_origem=path.name,
                row_hash=make_row_hash(row_data, path.name),
            )
            metrics.append(metric)

    logger.info(f"Importados {len(metrics)} registros de {path.name}")
    return metrics


def parse_generic_csv(filepath: str | Path) -> list[AdMetric]:
    """Importa CSV genérico com as mesmas colunas esperadas."""
    return parse_meta_ads_csv(filepath)


def parse_xlsx(filepath: str | Path) -> list[AdMetric]:
    """Importa XLSX (Excel) - converte para CSV temporário e processa."""
    path = Path(filepath)
    metrics: list[AdMetric] = []

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active

    if not ws:
        wb.close()
        return metrics

    # Lê cabeçalhos da primeira linha
    headers = []
    for cell in ws[1]:
        headers.append(str(cell.value) if cell.value is not None else "")

    # Encontra índices
    col_idx = {}
    for field in COLUMN_SYNONYMS.keys():
        idx = find_column(headers, field)
        if idx is not None:
            col_idx[field] = idx

    logger.info(f"XLSX colunas mapeadas: {col_idx}")

    for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue

        row_data = {}
        for field, idx in col_idx.items():
            if idx < len(row):
                val = row[idx]
                row_data[field] = str(val) if val is not None else ""
            else:
                row_data[field] = ""

        data_dt = parse_date(row_data.get("data", ""))
        if not data_dt:
            continue

        gasto = parse_br_number(row_data.get("gasto", "0"))
        impressoes = int(parse_br_number(row_data.get("impressoes", "0")))
        cliques = int(parse_br_number(row_data.get("cliques", "0")))
        compras = int(parse_br_number(row_data.get("compras", "0")))
        receita = parse_br_number(row_data.get("receita", "0"))
        plays_3s = int(parse_br_number(row_data.get("plays_3s", "0")))

        metric = AdMetric(
            data=data_dt,
            campanha=row_data.get("campanha", "")[:200],
            conjunto=row_data.get("conjunto", "")[:200],
            anuncio=row_data.get("anuncio", "")[:200],
            gasto=gasto,
            impressoes=impressoes,
            cliques=cliques,
            compras=compras,
            receita=receita,
            plays_3s=plays_3s,
            fonte="meta_ads",
            arquivo_origem=path.name,
            row_hash=make_row_hash(row_data, path.name),
        )
        metrics.append(metric)

    wb.close()
    logger.info(f"Importados {len(metrics)} registros de {path.name} (XLSX)")
    return metrics
