"""
Linha digitável. É a parte mais confiável de um boleto: traz banco, vencimento e valor
protegidos por dígitos verificadores (4 no boleto bancário, 4 nas guias/contas de consumo).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

BANCOS = {
    "001": "Banco do Brasil", "033": "Santander", "041": "Banrisul", "077": "Inter", "104": "Caixa",
    "197": "Stone", "208": "BTG Pactual", "212": "Original", "237": "Bradesco", "260": "Nubank",
    "290": "PagSeguro", "323": "Mercado Pago", "336": "C6", "341": "Itaú", "422": "Safra", "461": "Asaas",
    "633": "Rendimento", "707": "Daycoval", "745": "Citibank", "748": "Sicredi", "756": "Sicoob",
}


@dataclass
class Linha:
    digitos: str
    tipo: str  # "boleto" | "arrecadacao"
    valida: bool
    valor: Decimal | None
    vencimentos: tuple[date, ...] = ()  # o fator recomeçou em 22/02/2025: há duas leituras possíveis
    banco: str | None = None


def _mod10(s: str) -> int:
    soma = 0
    for i, c in enumerate(reversed(s)):
        p = int(c) * (2 if i % 2 == 0 else 1)
        soma += p // 10 + p % 10
    return (10 - soma % 10) % 10


def _mod11(s: str, arrecadacao: bool) -> int:
    soma = sum(int(c) * (2 + i % 8) for i, c in enumerate(reversed(s)))
    d = 11 - soma % 11
    if arrecadacao:
        return 0 if d >= 10 else d
    return 1 if d in (0, 10, 11) else d


def ler_boleto(d: str) -> Linha:
    ok = all(_mod10(d[a:b]) == int(d[b]) for a, b in ((0, 9), (10, 20), (21, 31)))
    livre = d[4:9] + d[10:20] + d[21:31]
    ok = ok and _mod11(d[:4] + d[33:47] + livre, False) == int(d[32])
    fator, centavos = int(d[33:37]), int(d[37:47])
    vencs: tuple[date, ...] = ()
    if fator >= 1000:
        vencs = (date(2025, 2, 22) + timedelta(days=fator - 1000), date(1997, 10, 7) + timedelta(days=fator))
    return Linha(d, "boleto", ok, Decimal(centavos) / 100 if centavos else None, vencs, BANCOS.get(d[:3], d[:3]))


def ler_arrecadacao(d: str) -> Linha:
    blocos = [d[i:i + 12] for i in range(0, 48, 12)]
    dv = _mod10 if d[2] in "67" else (lambda s: _mod11(s, True))
    ok = d[2] in "6789" and all(dv(b[:11]) == int(b[11]) for b in blocos)
    barra = "".join(b[:11] for b in blocos)
    return Linha(d, "arrecadacao", ok, Decimal(int(barra[4:15])) / 100 if d[2] in "68" else None)


def achar_linhas(texto: str) -> list[Linha]:
    """Todas as linhas digitáveis do texto (sem repetição); as válidas primeiro."""
    achadas: dict[str, Linha] = {}
    for m in re.finditer(r"(?<!\d)\d{5}[. ]?\d{5}\s*\d{5}[. ]?\d{6}\s*\d{5}[. ]?\d{6}\s*\d\s*\d{14}(?!\d)", texto):
        d = re.sub(r"\D", "", m.group(0))
        achadas.setdefault(d, ler_boleto(d))
    for m in re.finditer(r"(?<!\d)8\d{10}[ -]{0,3}\d(?:\s*\d{11}[ -]{0,3}\d){3}(?!\d)", texto):
        d = re.sub(r"\D", "", m.group(0))
        achadas.setdefault(d, ler_arrecadacao(d))
    return sorted(achadas.values(), key=lambda l: not l.valida)


def formatar(d: str | None) -> str | None:
    if d and len(d) == 47:
        return f"{d[:5]}.{d[5:10]} {d[10:15]}.{d[15:21]} {d[21:26]}.{d[26:32]} {d[32]} {d[33:]}"
    if d and len(d) == 48:
        return " ".join(f"{d[i:i + 11]}-{d[i + 11]}" for i in range(0, 48, 12))
    return d
