"""Boleto bancário, conta de consumo com código de barras e cobrança por PIX copia-e-cola."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from ..codigo_barras import Linha, achar_linhas
from ..modelo import Documento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, DOC, VALOR, como_data, data, dinheiro, documentos, formatar_doc, primeiro
from ..validacao import so_digitos

NOME = "Boleto"

NUM_DOC = ["Número do Documento", "Nº do Documento", "Nr. do Documento", "Nr. Documento", "No. documento",
           "Número Documento", "Número do Título"]
DATA_DOC = ["Data do Documento", "Data Documento", "Data Docto"]
NOSSO = ["Nosso Número"]


def reconhece(pagina: PaginaCelulas) -> bool:
    if achar_linhas(pagina.texto):
        return True
    t = normalizar(pagina.texto)
    if "BR.GOV.BCB.PIX" in t.replace(" ", "") and ("VENCIMENTO" in t or "PAGADOR" in t):
        return True
    if _conta_de_consumo(t):
        return True
    return "NOSSO NUMERO" in t and ("BENEFICIARIO" in t or "CEDENTE" in t) and "VENCIMENTO" in t


def _conta_de_consumo(t: str) -> bool:
    return bool(re.search(r"\b(VIVO|CLARO|TIM|ENEL|SABESP|COMGAS|CPFL|CEMIG|COPEL|LIGHT)\b", t) and "TOTAL A PAGAR" in t and "VENC" in t)


def abaixo(pagina: PaginaCelulas, rotulos: list[str]) -> list[str]:
    """Textos impressos logo abaixo do rótulo, na mesma coluna (um por ocorrência do rótulo)."""
    achados = []
    for rot in rotulos:
        y = -1.0
        while (r := pagina.achar_frase(rot, y)) is not None:
            y = r.top
            ws = [w for w in pagina.palavras if r.bottom - 2 <= w["top"] < r.bottom + 14 and w["x1"] > r.x0 - 4]
            na_coluna = [w["top"] for w in ws if w["x0"] < r.x1 + 6]
            if not na_coluna:
                continue
            saida: list[dict] = []
            for w in sorted((w for w in ws if abs(w["top"] - min(na_coluna)) < 3), key=lambda w: w["x0"]):
                if (not saida and w["x0"] > r.x1 + 6) or (saida and w["x0"] - saida[-1]["x1"] > 7):
                    break
                saida.append(w)
            if saida:
                achados.append(" ".join(w["text"] for w in saida))
    return achados


def _vencimento(linha: Linha, texto: str) -> tuple[str | None, bool]:
    """(vencimento, confirmado). Confirmado = a data do código de barras está impressa na página."""
    impressas = {como_data(data(d)) for d in re.findall(DATA, texto)}
    for v in linha.vencimentos:
        if v in impressas:
            return v.strftime("%d/%m/%Y"), True
    if linha.vencimentos:
        perto = min(linha.vencimentos, key=lambda v: abs((v - date.today()).days))
        return perto.strftime("%d/%m/%Y"), False
    return None, False


def _nome_do_beneficiario(texto: str, doc: str | None) -> str | None:
    linhas = texto.splitlines()
    cands = []
    for linha in linhas:
        for m in re.finditer(DOC, linha):
            if so_digitos(m.group(0)) == doc:
                cands.append(linha[: m.start()])
                break
    for i, linha in enumerate(linhas[:-1]):
        if re.match(r"^\s*(?:Nome do )?(?:Benefici[aá]rio|Cedente)\b(?!.*\d{3})", linha, re.I):
            cands.append(linhas[i + 1])
    bons = []
    for c in cands:
        c = re.sub(r"^\s*(?:Nome do\s+)?(?:Benefici[aá]rio?|Cedente)\b(?:\s*/\s*(?:CPF|CNPJ)[/CPFNJ]*)?\s*:?", "", c, flags=re.I)
        c = re.split(r"\b(?:CPF|CNPJ|CEI)\b|\s\d{2}\.\d{3}\.\d{3}/|\s\d{3,5}-?[\dXx]?\s*/\s*\d", c)[0]
        c = c.strip(" -–:/|")
        if len(re.findall(r"[A-Za-zÀ-ú]", c)) >= 4 and not re.search(r"Ag[êe]ncia|Endere|Esp[ée]cie|Autentica|Ficha de Comp|^Pagador|^Sacad|^Recibo", c, re.I):
            bons.append(re.sub(r"\s+", " ", c))
    return max(bons, key=len) if bons else None


def _pagador(texto: str, docs: list[str]) -> tuple[str | None, str | None]:
    """(nome, CNPJ) de quem paga: o CNPJ impresso na linha do rótulo Pagador/Sacado ou nas duas seguintes."""
    rotulo = r"^\W*(?:Nome do |Dados do )?(?:Pagador|Sacado)\b(?!\s*/\s*Avalista)"
    outro = r"^\W*(?:Nome do )?(?:Benefici|Cedente|Sacador)"
    linhas = texto.splitlines()
    for i, inicio in enumerate(linhas):
        if not re.match(rotulo, inicio, re.I):
            continue
        for linha in linhas[i: i + 3]:
            if linha is not inicio and re.match(outro, linha, re.I):
                break
            for m in re.finditer(DOC, linha):
                if so_digitos(m.group(0)) not in docs:
                    continue
                nome = re.split(r"\b(?:CPF|CNPJ)\b", re.sub(rotulo, "", linha[: m.start()], flags=re.I))[0]
                nome = re.sub(r"^[\s/:]*(?:CPF|CNPJ|/)*\s*(?:\d{4,}\s*-\s*|Nome:)?", "", nome).strip(" -:/")
                if len(nome) < 3:  # "12345678/0001-95-EMPRESA LTDA": nome depois do CNPJ
                    nome = re.split(r"\s{3,}| A FALTA ", linha[m.end():])[0].strip(" -:")
                return (nome if len(nome) > 2 else None), so_digitos(m.group(0))
    return None, None


def ler(pagina: PaginaCelulas, arquivo: str) -> Documento:
    texto = pagina.texto
    linhas = achar_linhas(texto)
    docs = documentos(texto)
    d = Documento(arquivo=arquivo, categoria="Boleto", tipo="Boleto bancário")
    boleto = next((l for l in linhas if l.tipo == "boleto"), None)
    conta = None if boleto else next((l for l in linhas if l.tipo == "arrecadacao"), None)
    pix = not linhas and "BR.GOV.BCB.PIX" in re.sub(r"\s", "", texto)
    linha = boleto or conta

    impressos = {dinheiro(v) for v in re.findall(VALOR, texto)}
    venc_impresso = data(primeiro(texto, rf"Vencimento\s*:?\s*({DATA})", rf"Vencimento[^\n]*\n[^\n]*?({DATA})"))

    if linha:
        d.linha_digitavel, d.banco = linha.digitos, linha.banco
        if not linha.valida:
            d.problemas.append("linha digitável com dígito verificador inválido (leitura errada)")

    if boleto:
        _ler_boleto(pagina, d, boleto, texto, impressos, venc_impresso)
    elif conta:
        d.tipo = "Conta de consumo"
        ultima = primeiro(texto, rf"VENCIMENTO\s*\n[^\n]*?({DATA})[ \t]*$")  # no fim da linha; antes vem o período de uso
        d.data_vencimento, d.valor = data(ultima) or venc_impresso, conta.valor
        if conta.valor is not None and conta.valor not in impressos:
            d.problemas.append(f"valor do código de barras ({conta.valor}) não aparece impresso na página")
        d.numero = primeiro(texto, r"N[úu]mero da Fatura:?\s*(\d+)")
        d.competencia = primeiro(texto, r"(?<!\d/)\b(\d{2}/\d{4})\b")
    elif pix:
        d.tipo = "Cobrança PIX"
        d.data_vencimento = venc_impresso
        # Campo 54 do código PIX: tamanho (2 dígitos) + valor, entre a moeda (986) e o país (BR)
        m = re.search(r"530398654(\d{2})(\d+\.\d{2})5802BR", re.sub(r"\s", "", texto))
        valor_emv = Decimal(m.group(2)) if m else None
        d.valor = dinheiro(primeiro(texto, rf"TOTAL A PAGAR[^\n\d]*({VALOR})", rf"Valor[^\n\d]*({VALOR})"))
        if None not in (valor_emv, d.valor) and valor_emv != d.valor:
            d.problemas.append(f"valor do código PIX ({valor_emv}) difere do impresso ({d.valor})")
        d.valor = d.valor or valor_emv
        d.data_emissao = data(primeiro(texto, r"Data de emiss[ãa]o:\s*(\S+)"))
        d.numero = primeiro(texto, r"^C[óo]digo:\s*(\S+)")
    else:
        d.problemas.append("linha digitável não encontrada")
        d.data_vencimento = venc_impresso
        if _conta_de_consumo(normalizar(texto)):
            d.tipo = "Conta de consumo"
            d.data_vencimento = data(primeiro(texto, rf"Venc\w*[^\n]*\n[^\n]*?({DATA})")) or venc_impresso
            d.emitente_nome = "Vivo (Telefônica Brasil)" if "VIVO" in normalizar(texto) else None
            d.numero = primeiro(texto, r"N\S* da C\w+\s+(\d{6,})\s+M", r"N\S* da Conta\D{0,3}(\d{6,})")
            d.competencia = primeiro(texto, r"M[êe]s Refer\S*\s*(\d{2}/\d{4})")
            total = primeiro(texto, rf"TOTAL A PAGAR\D{{0,12}}({VALOR})")
        d.valor = dinheiro(total if d.tipo == "Conta de consumo" else None) or dinheiro(primeiro(texto, rf"Valor (?:do )?Documento[^\n]*\n[^\n]*?({VALOR})\s*$"))
        _campos_do_boleto(pagina, d)

    # ---------------- Quem cobra e quem paga
    if pix:
        benef = docs[0] if docs else None
        d.pagador_documento = docs[1] if len(docs) > 1 else None
        m = re.search(r"Benefici[aá]rio:\s*Nome:\s*\n(.+?(?:LTDA\.?|S\.?A\.?|ME|EPP|EIRELI))\s+(.+)", texto, re.I)
        if m:
            d.emitente_nome, d.pagador_nome = m.group(1).strip(), m.group(2).strip()
    elif conta:
        benef = docs[0] if docs else None
        d.pagador_documento = docs[1] if len(docs) > 1 else None
        d.emitente_nome = texto.strip().splitlines()[0].strip()
        d.pagador_nome = primeiro(texto, r"Raz[ãa]o Social:\s*(.+?)(?:\s+M[ÊE]S\b|$)")
    else:
        d.pagador_nome, d.pagador_documento = _pagador(texto, docs)
        benef = next((x for x in docs if x != d.pagador_documento and len(x) == 14), None)
        if not d.pagador_documento:
            d.problemas.append("não deu para separar quem cobra de quem paga — conferir beneficiário")
        d.emitente_nome = d.emitente_nome or _nome_do_beneficiario(texto, benef)
    d.emitente_documento = formatar_doc(benef)
    d.pagador_documento = formatar_doc(d.pagador_documento)

    for nome, v in (("valor", d.valor), ("beneficiário", d.emitente_nome), ("CNPJ do beneficiário", d.emitente_documento)):
        if not v:
            d.problemas.append(f"{nome} não encontrado")
    if not d.data_vencimento and d.descricao != "À vista":
        d.problemas.append("vencimento não encontrado")
    return d


def _ler_boleto(pagina, d: Documento, boleto: Linha, texto: str, impressos: set, venc_impresso: str | None) -> None:
    venc, confirmado = _vencimento(boleto, texto)
    if confirmado:
        d.data_vencimento = venc
    elif re.search(r"\b[ÀA]\s+vista\b|contra[ -]apresenta", texto, re.I):
        d.descricao = "À vista"
    else:
        d.data_vencimento = venc_impresso or venc
        if venc:  # fator zerado (fatura de cartão) não permite conferir: vale o impresso
            d.problemas.append(f"vencimento do código de barras ({venc}) não aparece impresso na página")
    d.valor = boleto.valor
    if boleto.valor is None:  # cartão: a linha digitável não traz valor
        d.valor = dinheiro(primeiro(texto, rf"Valor do documento\s*(?:R\$)?\s*({VALOR})", rf"Total desta fatura\s*({VALOR})"))
    elif boleto.valor not in impressos:
        d.problemas.append(f"valor do código de barras ({boleto.valor}) não aparece impresso na página")
    _campos_do_boleto(pagina, d)


def _campos_do_boleto(pagina: PaginaCelulas, d: Documento) -> None:
    nums = [n for n in abaixo(pagina, NUM_DOC) if re.match(r"[A-Z]{0,4}\d", n) and not re.fullmatch(DATA, n)]
    d.numero = nums[-1] if nums else None
    datas = [x for x in (data(x) for x in abaixo(pagina, DATA_DOC)) if x]
    d.data_emissao = datas[-1] if datas else None
    nossos = [n for n in abaixo(pagina, NOSSO) if re.search(r"\d{4}", n)]
    d.nosso_numero = nossos[-1] if nossos else None
