"""Guias de tributos. O DARF é lido campo a campo; DAS, DARE, FGTS e DAMSP, pelos rótulos comuns."""

from __future__ import annotations

import re
from decimal import Decimal

from ..codigo_barras import achar_linhas
from ..modelo import Documento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, DOC, VALOR, br, data, dinheiro, documentos, formatar_doc, primeiro

NOME = "Guia"
TIPOS = [
    ("DARF", "Receita Federal", r"DOCUMENTO DE ARRECADACAO\s+DE RECEITAS FEDERAIS"),
    ("DAS (Simples Nacional)", "Receita Federal", r"DOCUMENTO DE ARRECADACAO DO SIMPLES"),
    ("DARE-SP", "SEFAZ-SP", r"DOCUMENTO DE ARRECADACAO DE RECEITAS ESTADUAIS"),
    ("Guia do FGTS", "FGTS / Caixa", r"GUIA DO FGTS DIGITAL|GUIA DE RECOLHIMENTO DO FGTS"),
    ("DAMSP / ISS", "Prefeitura", r"DOCUMENTO DE ARRECADACAO DO MUNICIPIO|\bDAMSP\b"),
]
MESES = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]


def _tipo(texto: str):
    t = normalizar(texto)
    return next(((nome, orgao) for nome, orgao, p in TIPOS if re.search(p, t)), None)


def reconhece(pagina: PaginaCelulas) -> bool:
    t = normalizar(pagina.texto)
    return "COMPROVANTE" not in t[:200] and "VENCIMENTO" in t and _tipo(pagina.texto) is not None


def ler(pagina: PaginaCelulas, arquivo: str) -> Documento:
    texto = pagina.texto
    tipo, orgao = _tipo(texto)
    d = Documento(arquivo=arquivo, categoria="Guia", tipo=tipo, emitente_nome=orgao)
    linhas = achar_linhas(texto)
    if linhas:
        d.linha_digitavel = linhas[0].digitos
        if not linhas[0].valida:
            d.problemas.append("código de barras com dígito verificador inválido")
    else:
        d.problemas.append("código de barras não encontrado")

    m = re.search(rf"^({DOC})\s+(.+)$", texto, re.M)
    if m:
        d.pagador_documento, d.pagador_nome = m.group(1), m.group(2).strip()
    else:
        docs = documentos(texto)
        d.pagador_documento = formatar_doc(docs[0]) if docs else None

    m = re.search(rf"Per[íi]odo de Apura[çc][ãa]o[^\n]*\n\s*(\S+/\d{{4}})\s+({DATA})\s+(\d[\d.\-]+)", texto)
    if m:
        d.competencia, d.data_vencimento, d.numero = _mes(m.group(1)), data(m.group(2)), m.group(3)
    else:
        d.data_vencimento = data(primeiro(texto, rf"Vencimento\D{{0,60}}({DATA})"))
        d.numero = primeiro(texto, r"N[úu]mero(?: do Documento)?:?\s*(\d[\d.\-/]{6,})")
    limite = data(primeiro(texto, rf"Pagar at[ée]:\s*({DATA})"))
    if limite and limite != d.data_vencimento:
        d.descricao = f"Pagar até {limite}"
    d.valor = dinheiro(primeiro(texto, rf"Valor Total(?: do Documento)?\D{{0,20}}({VALOR})", rf"^Valor:\s*({VALOR})"))

    # Composição: "1708 IRRF - REMUNER ... 1.576,95 1.576,95" (principal [multa] [juros] total)
    for m in re.finditer(rf"^(\d{{4}}) (.+?)((?:\s+{VALOR})+)\s*$", texto, re.M):
        d.itens.append((m.group(1), m.group(2).strip(), [dinheiro(v) for v in re.findall(VALOR, m.group(3))]))
    if d.itens and d.valor is not None:
        soma = sum((i[2][-1] for i in d.itens), Decimal("0"))
        if abs(soma - d.valor) > Decimal("0.01"):
            d.problemas.append(f"soma dos códigos de receita ({br(soma)}) difere do total ({br(d.valor)})")
        principal = sum((i[2][0] for i in d.itens), Decimal("0"))
        d.acrescimo = d.valor - principal if principal < d.valor else None
    if linhas and linhas[0].valor is not None and d.valor != linhas[0].valor:
        d.problemas.append(f"valor do código de barras ({br(linhas[0].valor)}) difere do impresso ({br(d.valor)})")
    for nome, v in (("valor", d.valor), ("vencimento", d.data_vencimento), ("CNPJ do contribuinte", d.pagador_documento)):
        if not v:
            d.problemas.append(f"{nome} não encontrado")
    return d


def _mes(s: str) -> str:
    """'Agosto/2026' -> '08/2026'"""
    mes, _, ano = s.partition("/")
    n = normalizar(mes)
    return f"{MESES.index(n) + 1:02d}/{ano}" if n in MESES else s
