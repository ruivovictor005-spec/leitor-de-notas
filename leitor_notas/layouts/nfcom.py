"""NFCom (modelo 62, telecomunicações) e NFC-e (modelo 65, cupom): lidas pela chave de acesso."""

from __future__ import annotations

import re
from decimal import Decimal

from ..modelo import Nota
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, DOC, VALOR, data, dinheiro, documentos, formatar_doc, primeiro
from ..validacao import cnpj_valido, dv_chave_nfe, so_digitos

NOME = "NFCom / NFC-e"


def reconhece(pagina: PaginaCelulas) -> bool:
    t = normalizar(pagina.texto)
    if "FATURA DE SERVICO DE COMUNICACAO ELETRONICA" in t:
        return True
    return "NFC-E" in t and ("CONSUMIDOR" in t) and "NATUREZA DA OPERACAO" not in t


def _chave(texto: str) -> str | None:
    for m in re.finditer(r"(?<!\d)\d(?:[ .]?\d){43}(?!\d)", texto):
        c = re.sub(r"\D", "", m.group(0))
        if dv_chave_nfe(c[:43]) == int(c[43]):
            return c
    return None


def ler(pagina: PaginaCelulas, arquivo: str) -> Nota:
    texto = pagina.texto
    n = Nota(arquivo=arquivo)
    n.chave_acesso = _chave(texto)
    ch = n.chave_acesso or ""
    n.total_retencoes = Decimal("0")
    if "FATURA DE SERVICO DE COMUNICACAO ELETRONICA" in normalizar(texto):
        n.tipo, n.layout = "NFCom", "NFCom (telecom)"
        m = re.search(rf"NFCOM\s+(\d+)\s*-\s*S[ÉE]RIE\s*(\d+)\s*/?\s*DATA DE EMISS[ÃA]O:\s*({DATA})", texto, re.I)
        if m:
            n.numero, n.serie, n.data_emissao = str(int(m.group(1))), str(int(m.group(2))), data(m.group(3))
        n.prestador_nome = texto.strip().splitlines()[0].strip()
        n.prestador_documento = next((x for x in re.findall(DOC, texto) if ch and so_digitos(x) == ch[6:20]), None)
        n.tomador_nome = primeiro(texto, r"^NOME:\s*(.+)$")
        n.tomador_documento = primeiro(texto, rf"^CPF/CNPJ:\s*({DOC})")
        n.data_vencimento = data(primeiro(texto, rf"^VENCIMENTO:\s*({DATA})"))
        n.competencia = primeiro(texto, r"M[ÊE]S DE REFER[ÊE]NCIA:\s*(\d{2}/\d{4})")
        n.valor_bruto = dinheiro(primeiro(texto, rf"VALOR TOTAL NF\s+({VALOR})"))
        n.valor_liquido = dinheiro(primeiro(texto, rf"TOTAL A PAGAR:\s*R\$\s*({VALOR})")) or n.valor_bruto
        n.icms = dinheiro(primeiro(texto, rf"VALOR ICMS\s+({VALOR})"))
        n.descricao_servico = "Serviço de telecomunicações"
        if None not in (n.valor_bruto, n.valor_liquido) and n.valor_bruto != n.valor_liquido:
            n.problemas.append(f"total da nota ({n.valor_bruto}) difere do total a pagar ({n.valor_liquido})")
        return n

    n.tipo, n.layout = "NFC-e", "NFC-e (cupom)"
    linhas = [l.strip() for l in texto.splitlines() if len(re.findall(r"[A-Za-z]", l)) > 6]
    n.prestador_nome = next((l for l in linhas if re.search(r"\b(LTDA|S\.?A|ME|EIRELI|EPP)\b", l)), None)
    docs = documentos(texto)
    n.prestador_documento = formatar_doc(docs[0]) if docs else None
    if ch and cnpj_valido(ch[6:20]):
        n.prestador_documento = formatar_doc(ch[6:20])
    n.numero = primeiro(texto, r"N[úu]?\w*[:.º°]+\s*(\d{1,9})\s+S[ée]rie") or (str(int(ch[25:34])) if ch else None)
    n.serie = primeiro(texto, r"S[ée]rie:?\s*(\d{1,3})\b")
    n.data_emissao = data(primeiro(texto, rf"S[ée]rie[^\n]*?({DATA})", rf"Emiss[ãa]o:?\s*({DATA})")) or data(texto)
    n.valor_bruto = dinheiro(primeiro(texto, rf"Valor (?:Total|a pagar)[^\d\n]*({VALOR})", rf"(?:DINHEIRO|CART[ÃA]O[^\d\n]*|PIX)\s+({VALOR})"))
    if n.valor_bruto is None:  # OCR que perde a vírgula: "644, 16" ou "644 16"
        n.valor_bruto = dinheiro(re.sub(r"[, ]+", ",", primeiro(texto, r"Val\wr Total\s*R\$\s*(\d+[, ]{1,2}\d{2})$", r"PIX\s+(\d+[, ]{1,2}\d{2})$") or ""))
    n.valor_liquido = n.valor_bruto
    n.descricao_servico = "Compra de consumidor (cupom)"
    return n
