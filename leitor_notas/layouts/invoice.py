"""
Invoices e recibos de assinaturas (Stripe, GitHub, Sentry, AWS, Google) e as fichas internas
"COMPROVANTE DE PAGAMENTO — fornecedor" que resumem um recibo recebido por e-mail.
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..modelo import Documento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import VALOR, br, data, dinheiro, documentos, formatar_doc, primeiro

NOME = "Invoice / recibo"


def reconhece(pagina: PaginaCelulas) -> bool:
    return _qual(pagina.texto) is not None


def _qual(texto: str):
    t = normalizar(texto)
    if re.match(r"COMPROVANTE DE PAGAMENTO", t) and "FORNECEDOR:" in t:
        return _ficha_interna
    if re.search(r"(?:INVOICE|RECEIPT) NUMBER", t) and re.search(r"DATE (?:OF ISSUE|PAID|DUE)", t):
        return _stripe
    if "GITHUB" in t and re.search(r"THANKS FOR YOUR PURCHASE|WE RECEIVED PAYMENT FOR YOUR GITHUB", t):
        return _github
    if "AMAZON WEB SERVICES" in t and "TOTAL AMOUNT DUE" in t:
        return _aws
    if t.startswith("SENTRY") and "INVOICE:" in t:
        return _sentry
    if "GOOGLE" in t and "NUMERO DA FATURA" in t and "TOTAL EM BRL" in t.replace("  ", " "):
        return _google
    if re.search(r"\bINVOICE\b", t) and re.search(r"TOTAL|AMOUNT DUE", t) and re.search(r"BILL(?:ED)? TO", t):
        return _generico
    return None


def ler(pagina: PaginaCelulas, arquivo: str) -> Documento:
    d = Documento(arquivo=arquivo, categoria="Invoice")
    _qual(pagina.texto)(pagina.texto, d)
    if d.layout == "Invoice/recibo Stripe":
        d.pagador_nome = _bill_to(pagina)
    for nome, v in (("número", d.numero), ("data", d.data_emissao or d.data_pagamento), ("valor", d.valor), ("fornecedor", d.emitente_nome)):
        if not v:
            d.problemas.append(f"{nome} não encontrado")
    return d


def _hifen(s: str | None) -> str | None:
    """O hífen do número se perde no PDF: 'ABC12345 0001' -> 'ABC12345-0001'."""
    return "-".join(re.findall(r"[A-Za-z0-9]+", s)) if s else None


def _bill_to(pagina: PaginaCelulas) -> str | None:
    """Primeira linha da coluna 'Bill to'."""
    r = pagina.achar_frase("Bill to")
    if r is None:
        return None
    fim = min((w["x0"] for w in pagina.palavras if w["text"] == "Ship" and abs(w["bottom"] - r.bottom) < 3), default=10_000)
    ws = [w for w in pagina.palavras if r.bottom - 2 < w["top"] < r.bottom + 22 and r.x0 - 3 < w["x0"] < fim - 3]
    if not ws:
        return None
    y = min(w["top"] for w in ws)
    return " ".join(w["text"] for w in sorted(ws, key=lambda w: w["x0"]) if abs(w["top"] - y) < 3)


def _moeda(trecho: str) -> str:
    return "BRL" if "R$" in trecho else "EUR" if "€" in trecho else "USD"


def _stripe(texto: str, d: Documento) -> None:
    recibo = bool(re.match(r"\s*Receipt", texto))
    d.tipo, d.layout = ("Recibo" if recibo else "Invoice"), "Invoice/recibo Stripe"
    d.numero = _hifen(primeiro(texto, r"^Invoice number\s+(.+)$"))
    d.data_emissao = data(primeiro(texto, r"^Date of issue\s+(.+)$"))
    d.data_vencimento = data(primeiro(texto, r"^Date due\s+(.+)$"))
    nome = primeiro(texto, r"^Date (?:due|paid)[^\n]*\n(?:[A-Z][a-z]+ \d[^\n]*\n)?(.+?)\s+Bill to")
    d.emitente_nome = re.sub(r"\s*\(?@\w+\)?$", "", nome) if nome else None

    m = re.search(rf"^(\S*?\$|€)\s?({VALOR})(?: [A-Z]{{3}})? (due|paid on) (.+)$", texto, re.M)
    if m:
        d.moeda, d.valor = _moeda(m.group(1)), dinheiro(m.group(2))
        if m.group(3) == "paid on":
            d.data_pagamento, d.valor_pago = data(m.group(4)), d.valor
    total = dinheiro(primeiro(texto, rf"^Amount (?:due|paid)\s+\D{{0,4}}({VALOR})"))
    if total is not None and d.valor is not None and total != d.valor:
        d.problemas.append(f"valor do topo ({br(d.valor)}) difere do 'Amount due/paid' ({br(total)})")
    if recibo:
        d.data_pagamento = data(primeiro(texto, r"^Date paid\s+(.+)$")) or d.data_pagamento
        d.autenticacao = _hifen(primeiro(texto, r"^Receipt number\s+(.+)$"))
        d.forma_pagamento = primeiro(texto, r"^((?:Mastercard|Visa|American Express|Amex|Elo)\s*\W\s*\d{4})\b")
    desc = re.search(r"^Description Qty[^\n]*\n(.+)$", texto, re.M)
    d.descricao = re.sub(rf"\s+[\d.,]+(?:\s+-)?(?:\s+\S*\$\s?{VALOR})*\s*$", "", desc.group(1)).strip() if desc else None


def _github(texto: str, d: Documento) -> None:
    d.tipo, d.layout, d.emitente_nome = "Recibo", "Recibo GitHub", "GitHub, Inc."
    d.data_pagamento = d.data_emissao = data(primeiro(texto, r"^Date\s+(.+)$"))
    d.numero = primeiro(texto, r"^Transaction ID\s+(\S+)")
    d.valor = d.valor_pago = dinheiro(primeiro(texto, rf"^Total\s+\$({VALOR})"))
    d.moeda = "USD"
    cartao = re.search(r"Charged to (\w+) \(.*?(\d{4})\)", texto)
    d.forma_pagamento = f"{cartao.group(1)} - {cartao.group(2)}" if cartao else None
    d.descricao = primeiro(texto, r"^(GitHub .+)$", r"^Description Amount\n(?:\$[^\n]*\n)?(.+)$")


def _sentry(texto: str, d: Documento) -> None:
    d.tipo, d.layout, d.emitente_nome = "Invoice", "Invoice Sentry", "Sentry (Functional Software, Inc.)"
    d.numero = primeiro(texto, r"Invoice:\s*(\w+)")
    d.data_emissao = data(primeiro(texto, r"Date:\s*(.+)$"))
    d.valor = dinheiro(primeiro(texto, rf"^Total\s+\$({VALOR})"))
    d.moeda = "USD"
    if re.search(r"Status:\s*PAID", texto):
        d.data_pagamento, d.valor_pago = d.data_emissao, d.valor
    d.descricao = primeiro(texto, r"^(Subscription to .+)$")


def _aws(texto: str, d: Documento) -> None:
    d.layout = "Invoice AWS"
    pedido = "Request For Payment" in texto
    d.tipo = "Fatura (pedido de pagamento)" if pedido else "Invoice"
    doc = next((x for x in documentos(texto) if x.startswith("23412247")), None)
    d.emitente_nome = "Amazon AWS Serviços Brasil Ltda." if pedido else "Amazon Web Services, Inc."
    d.emitente_documento = formatar_doc(doc)
    d.numero = primeiro(texto, r"(?:Invoice|Bill) Number:\s*(\d+)")
    d.data_emissao = data(primeiro(texto, r"(?:Invoice|Bill) Date:\s*(.+)$"))
    m = re.search(rf"TOTAL AMOUNT DUE ON (.+? \d{{4}})\s+([A-Z]{{3}})\s+({VALOR})", texto)
    if m:
        d.data_vencimento, d.moeda, d.valor = data(m.group(1)), m.group(2), dinheiro(m.group(3))
    m = re.search(rf"Total for this (?:invoice|bill)(?: \(.*?\))?\s+{d.moeda}\s+({VALOR})", texto)
    if m and dinheiro(m.group(1)) != d.valor:
        d.problemas.append(f"total do topo ({br(d.valor)}) difere do detalhado ({m.group(1)})")
    d.descricao = primeiro(texto, r"(billing period .+)$")


def _google(texto: str, d: Documento) -> None:
    d.tipo, d.layout = "Fatura", "Fatura Google"
    d.emitente_nome = texto.strip().splitlines()[0].strip()
    docs = documentos(texto)
    d.emitente_documento = formatar_doc(docs[0]) if docs else None
    d.pagador_documento = formatar_doc(docs[1]) if len(docs) > 1 else None
    d.numero = primeiro(texto, r"N[úu]mero da fatura:\s*(\d+)")
    # "D.a..t.a. .d.a.. .f.a.t.u.r.a......31.. d..e. .j.u.l... d..e. .2..0.2.6": o pontilhado se mistura
    for linha in texto.splitlines():
        limpa = re.sub(r"[.\s]", "", linha)
        if m := re.search(r"Datadafatura(\d{1,2})de([a-zç]+)de(\d{4})", limpa):
            d.data_emissao = data(f"{m.group(1)} de {m.group(2)} de {m.group(3)}")
    totais = [dinheiro(v) for v in re.findall(rf"Total em BRL\s*R\$\s*({VALOR})", texto)]
    d.valor = totais[0] if totais else None
    if len(set(totais)) > 1:
        d.problemas.append("totais diferentes na mesma fatura")
    d.descricao = "Google Workspace" if "Workspace" in texto else "Google"


def _ficha_interna(texto: str, d: Documento) -> None:
    d.tipo, d.layout = "Ficha interna (resumo de recibo)", "Ficha interna"
    campos = [(normalizar(m.group(1)), m.group(2).strip()) for m in re.finditer(r"^([^:\n]{2,45}):\s+(.+)$", texto, re.M)]

    def c(*nomes: str) -> str | None:
        return next((v for k, v in campos for n in nomes if re.match(n, k)), None)

    d.emitente_nome = c("FORNECEDOR")
    d.descricao = c("DESCRICAO")
    d.data_emissao = d.data_pagamento = data(c("DATA"))
    d.numero = c(r"N\W?O? ?(?:DA |DO )?INVOICE", "INVOICE")
    d.autenticacao = c(r"N\W?O? ?(?:DA |DO )?RECIBO", "RECIBO")
    if not d.numero or "NAO HA" in normalizar(d.numero):
        d.numero = d.autenticacao
    d.forma_pagamento = c("FORMA", "CARTAO")
    d.referencia = c("FATURA", "REFERENCIA")
    valores = [(k, v) for k, v in campos if re.search(r"R\$|US\$", k) or re.match(r"VALOR", k)]
    recibo_brl = next((dinheiro(v) for k, v in valores if "R$" in k and "US$" not in k and "RECIBO" in k), None)
    usd = next((dinheiro(v) for k, v in valores if "US$" in k or "US$" in v), None)
    brl = next((dinheiro(v) for k, v in valores if "US$" not in k and "US$" not in v and "RECIBO" not in k), None)
    if recibo_brl is not None:  # cobrado em reais no exterior; US$ é só a conversão do cartão
        d.moeda, d.valor, d.valor_brl = "BRL", recibo_brl, brl
    elif usd is not None:
        d.moeda, d.valor, d.valor_brl = "USD", usd, brl
    else:
        d.valor = brl
    d.valor_pago = d.valor


def _generico(texto: str, d: Documento) -> None:
    d.tipo, d.layout = "Invoice", "Invoice (genérico)"
    d.problemas.append("modelo de invoice ainda sem leitor próprio — conferir os campos")
    d.numero = primeiro(texto, r"Invoice\s*(?:number|no\.?|#|:)\s*:?\s*(\S+)")
    d.data_emissao = data(primeiro(texto, r"(?:Invoice date|Date(?: of issue)?)\s*:?\s*(.+)$")) or data(texto)
    m = re.search(rf"^(?:Amount due|Total(?: due)?|Balance due)\D*?({VALOR})", texto, re.M | re.I)
    d.valor = dinheiro(m.group(1)) if m else None
    d.moeda = _moeda(m.group(0)) if m else "USD"
    d.emitente_nome = texto.strip().splitlines()[0].strip()
