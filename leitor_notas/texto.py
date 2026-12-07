"""Leitura de dinheiro, datas e CNPJ/CPF nos vários formatos que aparecem nos documentos."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from .validacao import documento_valido, so_digitos

# 1.234,56 | 1234,56 | 1,234.56 | 1234.56
VALOR = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+)[.,]\d{2}(?!\d)"
DOC = r"(?<![\d.])(?:\d{2}\.?\d{3}\.?\d{3}[/.]?\d{4}[-/]?\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2})(?!\d)"
DATA = r"(?<!\d)\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})(?!\d)"

_MESES = {m: i for i, m in enumerate(
    ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"], start=1)}
_MESES |= {"feb": 2, "apr": 4, "may": 5, "aug": 8, "sep": 9, "oct": 10, "dec": 12}


def dinheiro(s: str | None) -> Decimal | None:
    """Primeiro valor do texto, em formato brasileiro ou americano."""
    m = re.search(r"(-\s*)?(?:R\$|US\$|\$)?\s*(" + VALOR + ")", s or "")
    if not m:
        return None
    n = m.group(2)
    v = Decimal(re.sub(r"[.,]", "", n[:-3]) + "." + n[-2:])
    return -v if m.group(1) else v


def br(v: Decimal | None) -> str:
    """1234.5 -> '1.234,50'"""
    return "" if v is None else f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data(s: str | None) -> str | None:
    """Primeira data do texto -> dd/mm/aaaa. Aceita 25/09/2026, 5/9/26, 'September 2, 2026',
    '27 Aug 2026', '31 de jul. de 2026', '2026-08-13'."""
    s = s or ""
    for padrao, ordem in [
        (r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?!\d)", "dma"),
        (r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", "amd"),
        (r"([A-Za-zç]{3,9})\.?\s+(\d{1,2})\s*,\s*(\d{4})", "Mda"),
        (r"(?<!\d)(\d{1,2})º?\s+(?:de\s+)?([A-Za-zç]{3,9})\.?\s+(?:de\s+)?(\d{4})", "dMa"),
    ]:
        for m in re.finditer(padrao, s):
            p = dict(zip(ordem, m.groups()))
            mes = int(p["m"]) if "m" in p else _MESES.get(p["M"][:3].lower(), 0)
            ano = int(p["a"]) + (2000 if len(p["a"]) == 2 else 0)
            try:
                return date(ano, mes, int(p["d"])).strftime("%d/%m/%Y")
            except ValueError:
                continue
    return None


def como_data(s: str | None) -> date | None:
    try:
        return datetime.strptime(s or "", "%d/%m/%Y").date()
    except ValueError:
        return None


def formatar_doc(d: str | None) -> str | None:
    d = so_digitos(d)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return d or None


def documentos(s: str) -> list[str]:
    """CNPJ/CPF do texto, sem repetição, só os que passam no dígito verificador."""
    vistos: list[str] = []
    for m in re.finditer(DOC, s):
        d = so_digitos(m.group(0))
        if documento_valido(d) and d not in vistos:
            vistos.append(d)
    return vistos


def campo(s: str, rotulo: str) -> str | None:
    """Valor de uma linha 'rótulo: valor'. rotulo é regex. '' vira None."""
    m = re.search(rf"^\s*(?:{rotulo})\s*:[ \t]*(.*)$", s, re.M | re.I)
    return (m.group(1).strip() or None) if m else None


def primeiro(s: str, *padroes: str) -> str | None:
    """Grupo 1 do primeiro padrão que casar."""
    for p in padroes:
        m = re.search(p, s, re.M | re.I)
        if m:
            return m.group(1).strip()
    return None
