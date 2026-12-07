"""
Comprovantes de pagamento: PIX, PIX QR Code, transferência entre contas, boleto e tributos.
Os formatos do Itaú (Sispag) são lidos campo a campo. Para outros bancos há uma leitura
genérica pelos nomes de campo mais comuns, que sempre sai como REVISAR.
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..codigo_barras import achar_linhas
from ..modelo import Documento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, DOC, VALOR, br, campo, data, dinheiro, documentos, formatar_doc, primeiro
from ..validacao import documento_valido, so_digitos

NOME = "Comprovante"


def reconhece(pagina: PaginaCelulas) -> bool:
    inicio = normalizar(pagina.texto[:700])
    if "GERADO DO RECIBO" in inicio or "GERADO A PARTIR DO RECIBO" in inicio:
        return False  # ficha interna de invoice, lida em invoice.py
    titulo = r"COMPROVANTE DE (?:TRANSFERENCIA|PAGAMENTO|PIX|TED|DOC)|COMPROVANTE (?:DO )?(?:PIX|TED)|RECIBO DE TRANSFERENCIA"
    prova = r"AUTENTICA|ID DA TRANSACAO|E2E|EFETUAD[OA] EM|PROTOCOLO"
    return bool(re.search(titulo, inicio) and re.search(prova, normalizar(pagina.texto)))


def ler(pagina: PaginaCelulas, arquivo: str) -> Documento:
    texto = pagina.texto
    t = normalizar(texto)
    d = Documento(arquivo=arquivo, categoria="Comprovante")
    d.banco = "Itaú" if "ITAU.COM.BR" in t or "BANCO ITAU" in t else None
    d.autenticacao = primeiro(texto, r"\b([0-9A-F]{40})\b")
    d.id_transacao = primeiro(texto, r"\b(E\d{20}[A-Za-z0-9]{11})\b")
    efetuada = data(primeiro(texto, rf"efetuad[ao] em\s*({DATA})"))

    if "COMPROVANTE DE PAGAMENTO DE BOLETO" in t and d.banco == "Itaú":
        _boleto(texto, d)
    elif re.search(r"COMPROVANTE DE PAGAMENTO\W+(?:SEFAZ|DARE|DARF|DAS|GPS|DE TRIBUTO)", t):
        _tributo(texto, d, efetuada)
    elif "DE CONTA CORRENTE PARA CONTA CORRENTE" in t:
        d.tipo = "Transferência entre contas"
        d.pagador_nome = campo(texto, "Nome da empresa")
        d.emitente_nome = campo(texto, "Nome")
        d.valor = d.valor_pago = dinheiro(campo(texto, "Valor"))
        d.data_pagamento = efetuada
        d.referencia = campo(texto, "Identificação no extrato")
    elif campo(texto, "nome do recebedor"):
        _pix(texto, d, efetuada)
    else:
        _generico(texto, d, efetuada)

    if d.data_pagamento and efetuada and d.data_pagamento != efetuada:
        d.problemas.append(f"data do pagamento ({d.data_pagamento}) diferente da data da operação ({efetuada})")
    for nome, v in (("data do pagamento", d.data_pagamento), ("valor pago", d.valor_pago), ("favorecido", d.emitente_nome)):
        if not v:
            d.problemas.append(f"{nome} não encontrado")
    if not (d.autenticacao or d.id_transacao):
        d.problemas.append("autenticação não encontrada")
    return d


def _pix(texto: str, d: Documento, efetuada: str | None) -> None:
    tipo = campo(texto, "tipo de pagamento|tipo da transação") or "PIX"
    d.tipo = "PIX QR Code" if "QR" in tipo.upper() else "PIX" if "PIX" in tipo.upper() else tipo.title()
    d.pagador_nome = campo(texto, "nome do pagador")
    d.pagador_documento = campo(texto, "CPF / CNPJ do pagador")
    d.emitente_nome = campo(texto, "nome do recebedor")
    doc = campo(texto, "CPF / CNPJ do recebedor") or ""
    chave = so_digitos(campo(texto, "chave"))
    if "*" in doc and documento_valido(chave) and so_digitos(doc) in chave:
        doc = formatar_doc(chave)  # a chave PIX é o próprio CNPJ/CPF, sem máscara
    d.emitente_documento = doc or None
    d.valor = d.valor_pago = dinheiro(campo(texto, "valor da transação|valor"))
    d.data_pagamento = data(campo(texto, "data da transferência")) or efetuada
    msgs = [campo(texto, r) for r in ("mensagem ao recebedor", "identificação no comprovante", "descrição")]
    d.referencia = " | ".join(dict.fromkeys(m for m in msgs if m)) or None


def _boleto(texto: str, d: Documento) -> None:
    d.tipo = "Pagamento de boleto"
    linhas = achar_linhas(texto)
    if not linhas:
        d.problemas.append("linha digitável não encontrada")
    else:
        d.linha_digitavel = linhas[0].digitos
        if not linhas[0].valida:
            d.problemas.append("linha digitável com dígito verificador inválido")
    d.pagador_nome = primeiro(texto, r"Empresa:\s*(.+)$")
    d.emitente_nome = primeiro(texto, r"^Benefici[áa]rio:\s*(.+?)\s+CPF/CNPJ")
    m = re.search(rf"^Raz[ãa]o Social:\s*(.*?)\s*({DOC})\s+({DATA})", texto, re.M)
    if m:
        d.emitente_documento, d.data_vencimento = m.group(2), data(m.group(3))
        if len(m.group(1)) > len(d.emitente_nome or ""):
            d.emitente_nome = m.group(1)
    d.pagador_documento = primeiro(texto, rf"CPF/CNPJ:\s*({DOC})")
    d.valor = dinheiro(primeiro(texto, rf"Valor do boleto \(R\$\)[;:]?\s*({VALOR})"))
    d.desconto = dinheiro(primeiro(texto, rf"Desconto \(R\$\):?\s*({VALOR})"))
    d.acrescimo = dinheiro(primeiro(texto, rf"Mora/Multa \(R\$\):?\s*({VALOR})"))
    d.valor_pago = dinheiro(primeiro(texto, rf"Valor do pagamento \(R\$\):?[^\n]*\n[^\n]*?({VALOR})\s*$"))
    d.data_pagamento = data(primeiro(texto, rf"Data de pagamento:\s*({DATA})"))
    d.referencia = primeiro(texto, r"Identifica[çc][ãa]o no meu comprovante:[ \t]*(\S.*)$")
    if None not in (d.valor, d.valor_pago):
        esperado = d.valor - (d.desconto or 0) + (d.acrescimo or 0)
        if abs(esperado - d.valor_pago) > Decimal("0.01"):
            d.problemas.append(f"boleto − desconto + mora/multa = {br(esperado)}, mas o valor pago é {br(d.valor_pago)}")
    original = linhas[0].valor if linhas else None
    if original is not None and d.valor is not None and original != d.valor:
        d.descricao = f"Valor original do boleto: {br(original)} (pago com valor atualizado)"


def _tributo(texto: str, d: Documento, efetuada: str | None) -> None:
    t = normalizar(texto)
    d.tipo = "Pagamento de DARE-SP" if "DARE" in t else "Pagamento de DARF" if "DARF" in t else "Pagamento de tributo"
    d.emitente_nome = "SEFAZ-SP" if "SEFAZ" in t else "Receita Federal"
    d.numero = campo(texto, "número de controle do DARE|número do documento")
    d.pagador_nome = campo(texto, "nome")
    d.pagador_documento = campo(texto, "CNPJ|CPF/CNPJ")
    d.valor = d.valor_pago = dinheiro(campo(texto, "valor|valor total"))
    d.data_pagamento = efetuada or data(campo(texto, "data do pagamento|data de pagamento"))
    d.referencia = campo(texto, "identificação do comprovante|identificação no meu comprovante")
    linhas = achar_linhas(texto)
    if linhas:
        d.linha_digitavel = linhas[0].digitos
        if not linhas[0].valida:
            d.problemas.append("código de barras com dígito verificador inválido")
        elif linhas[0].valor is not None and d.valor is not None and linhas[0].valor != d.valor:
            d.problemas.append(f"valor do código de barras ({br(linhas[0].valor)}) difere do valor pago ({br(d.valor)})")


def _generico(texto: str, d: Documento, efetuada: str | None) -> None:
    t = normalizar(texto)
    linhas = achar_linhas(texto)
    d.linha_digitavel = linhas[0].digitos if linhas else None
    d.tipo = "Pagamento de boleto" if linhas else "PIX" if "PIX" in t else "TED" if "TED" in t else "Pagamento"
    d.problemas.append("comprovante de um banco ainda sem leitor próprio — conferir os campos")
    d.valor = d.valor_pago = dinheiro(primeiro(
        texto, rf"Valor (?:pago|total|do pagamento|da transfer[êe]ncia|cobrado)\D{{0,40}}({VALOR})", rf"Valor\D{{0,40}}({VALOR})", rf"R\$\s*({VALOR})"))
    d.data_pagamento = efetuada or data(primeiro(
        texto, rf"Data (?:d[eoa] (?:pagamento|transfer[êe]ncia|transa[çc][ãa]o|opera[çc][ãa]o)|e hora)\D{{0,30}}({DATA})")) or data(texto)
    d.emitente_nome = primeiro(
        texto, r"(?:Favorecido|Benefici[áa]rio|Recebedor|Destinat[áa]rio|Quem recebeu|Para)\s*:?\s*\n?\s*(?:Nome:?\s*)?([A-Za-zÀ-ú][^\n]{3,60})")
    docs = documentos(texto)
    d.emitente_documento = formatar_doc(docs[-1]) if docs else None
    d.autenticacao = d.autenticacao or primeiro(texto, r"Autentica[çc][ãa]o[^\n:]*:?\s*\n?\s*([A-Za-z0-9.\-]{8,})")
