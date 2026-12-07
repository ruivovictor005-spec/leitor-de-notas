"""
DANFE escaneado (OCR). As colunas saem tortas, então a leitura parte da chave de acesso: ela tem
dígito verificador e já traz CNPJ do emitente, número, série e mês de emissão. Do resto da folha
saem só o total, a data, o destinatário e os vencimentos. Sempre sai como REVISAR.
"""

from __future__ import annotations

import re
from decimal import Decimal

from ..modelo import Nota
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, VALOR, data, dinheiro, documentos, formatar_doc, primeiro
from ..validacao import cnpj_valido
from .nfcom import _chave

NOME = "DANFE escaneado"


def reconhece(pagina: PaginaCelulas) -> bool:
    if not pagina.ocr:
        return False
    t = normalizar(pagina.texto)
    ch = _chave(pagina.texto)
    if ch and ch[20:22] == "55":
        return True
    return "NFC-E" not in t and "NFS-E" not in t and "DANFE" in t and "CHAVE" in t


def ler(pagina: PaginaCelulas, arquivo: str) -> Nota:
    texto = pagina.texto
    linhas = texto.splitlines()
    n = Nota(arquivo=arquivo, tipo="NF-e", layout=NOME, total_retencoes=Decimal("0"))
    ch = n.chave_acesso = _chave(texto)
    docs = documentos(texto)
    if ch:
        n.numero, n.serie = str(int(ch[25:34])), str(int(ch[22:25]))
        n.competencia = f"{ch[4:6]}/20{ch[2:4]}"
        if cnpj_valido(ch[6:20]):
            n.prestador_documento = formatar_doc(ch[6:20])
    else:
        n.numero = primeiro(texto, r"\bN[º°oO.]{1,3}\s*(\d{3,9})\b")
        n.prestador_documento = formatar_doc(docs[0]) if docs else None
    tomador = next((d for d in docs if formatar_doc(d) != n.prestador_documento), None)
    n.tomador_documento = formatar_doc(tomador)

    nome = primeiro(texto, r"RECEBEMOS DE\s+(.+?)(?:\s+NF-?e)?(?:\s+OS PRODUTOS.*)?$")
    if not nome:
        empresas = [l for l in linhas[:12] if re.search(r"\b(LTDA|S[./]?A|ME|EPP|EIRELI|CIA)\b", l, re.I)]
        nome = re.sub(r"\s+DANFE.*$", "", empresas[0]) if empresas else None
    n.prestador_nome = nome

    # Nome e data de emissão ficam na linha do CNPJ do destinatário ou na linha de cima
    for i, linha in enumerate(linhas):
        if tomador and formatar_doc(tomador) in linha:
            n.data_emissao = data(linha)
            antes = linha.split(formatar_doc(tomador))[0].strip()
            n.tomador_nome = antes if len(antes) > 3 else (linhas[i - 1].strip() if i else None)
            break

    # Última coluna do quadro de impostos: "... VALOR TOTAL DA NOTA" e os valores na linha seguinte
    for i, linha in enumerate(linhas[:-1]):
        if re.search(r"TOTAL DA NOTA\s*$", normalizar(linha)):
            valores = [dinheiro(v) for v in re.findall(VALOR, linhas[i + 1])]
            n.valor_bruto = n.valor_liquido = valores[-1] if valores else None

    for linha in linhas:  # duplicatas: "001 30/09/2026 4256,78" ou "18/09/26 2.065,08"
        if m := re.fullmatch(rf"\s*((?:\S{{1,12}}\s+)?)({DATA})\s+({VALOR})\s*", linha):
            n.duplicatas.append((m.group(1).strip() or str(len(n.duplicatas) + 1), data(m.group(2)), dinheiro(m.group(3))))
    n.data_vencimento = n.duplicatas[0][1] if n.duplicatas else None
    return n
