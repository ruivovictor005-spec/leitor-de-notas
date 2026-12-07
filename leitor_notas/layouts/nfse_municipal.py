"""NFS-e com layout próprio da prefeitura: São Paulo, Barueri e Osasco (NF de Repasse)."""

from __future__ import annotations

import re
from decimal import Decimal

from ..modelo import Nota
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, DOC, VALOR, br, data, dinheiro, primeiro

NOME = "NFS-e de prefeitura"
ZERO = Decimal("0")


def reconhece(pagina: PaginaCelulas) -> bool:
    return _qual(pagina) is not None


def _qual(pagina: PaginaCelulas):
    t = normalizar(pagina.texto)
    if "PREFEITURA DO MUNICIPIO DE SAO PAULO" in t and "PRESTADOR DE SERVICOS" in t:
        return _sao_paulo
    if "PREFEITURA MUNICIPAL DE BARUERI" in t and "VALOR TOTAL DA NOTA" in t:
        return _barueri
    if "NOTA FISCAL ELETRONICA DE REPASSE" in t:
        return _osasco
    return None


def ler(pagina: PaginaCelulas, arquivo: str) -> Nota:
    n = Nota(arquivo=arquivo, tipo="NFS-e")
    _qual(pagina)(pagina.texto, n)
    return n


def _entre(texto: str, inicio: str, fim: str) -> str:
    m = re.search(rf"{inicio}(.*?)(?:{fim}|\Z)", texto, re.S | re.I)
    return m.group(1) if m else ""


def _valores(s: str) -> list[Decimal]:
    return [dinheiro(v) for v in re.findall(VALOR, s)]


def _sao_paulo(texto: str, n: Nota) -> None:
    n.layout = "NFS-e São Paulo"
    n.chave_acesso = primeiro(texto, r"Identificador(?: Nacional)?:\s*(\d{50})\b")
    cab = _entre(texto, r"N[úu]mero da Nota", r"PRESTADOR DE SERVI")
    n.numero = primeiro(cab, r"(?<!\d)(\d{8})(?!\d)")
    n.data_emissao = data(primeiro(cab, rf"Emiss[ãa]o\s*({DATA})") or cab)
    prest = _entre(texto, r"PRESTADOR DE SERVI[ÇC]OS", r"TOMADOR DE SERVI")
    toma = _entre(texto, r"TOMADOR DE SERVI[ÇC]OS", r"INTERMEDI")
    n.prestador_documento = primeiro(prest, rf"({DOC})")
    n.prestador_nome = primeiro(prest, r"Raz[ãa]o Social:\s*(.+)$", r"Social:\s*(.+)$")
    n.prestador_municipio = primeiro(prest, r"Munic[íi]pio:\s*(.+?)(?:\s+UF:|$)")
    n.tomador_documento = primeiro(toma, rf"({DOC})")
    n.tomador_nome = primeiro(toma, r"Raz[ãa]o Social:\s*(.+)$", r"Social:\s*(.+)$")
    disc = _entre(texto, r"DISCRIMINA[ÇC][ÃA]O D[EO]S? SERVI[ÇC]OS", r"VALOR TOTAL DO SERVI")
    n.descricao_servico = re.sub(r"\s+", " ", disc).strip()[:500] or None
    n.data_vencimento = data(primeiro(disc, rf"Vencimento\W{{0,5}}({DATA})"))
    n.valor_bruto = dinheiro(primeiro(texto, rf"VALOR TOTAL DO SERVI[ÇC]O\s*=\s*R\$\s*({VALOR})"))

    # Linha "Contribuição Previdenciária - Retida | IRRF | COFINS | PIS/PASEP | IPI"
    linha = primeiro(texto, r"^Contribui[çc][ãa]o Previdenci[áa]ria[^\n]*\n([^\n]+)$")
    v = _valores(linha or "")
    if len(v) >= 4:
        n.ret_inss, n.ret_irrf = v[0], v[1]
    else:
        n.problemas.append("não foi possível ler a linha de retenções (INSS / IRRF)")
    # O campo traz a soma do que foi retido de PIS/COFINS/CSLL; a descrição diz quais.
    m = re.search(rf"^Contribui[çc][õo]es Sociais - Retidas[^\n]*\n\s*({VALOR})?[ \t]*([^\n]*)$", texto, re.M)
    if m and m.group(1):
        n.ret_contrib_sociais = dinheiro(m.group(1))
        n.ret_contrib_sociais_descricao = m.group(2).strip() or None
    else:
        n.problemas.append("não foi possível ler as contribuições sociais retidas")

    m = re.search(r"^Valor Total das Dedu[çc][õo]es[^\n]*\n([^\n]+)$", texto, re.M)
    iss = re.findall(rf"{VALOR}|\*", m.group(1)) if m else []
    if len(iss) >= 4 and iss[3] != "*":
        n.iss_aliquota, n.iss_valor = dinheiro(iss[2]), dinheiro(iss[3])
    if re.search(r"ISS(?:QN)?\b[^.;]{0,80}\bRETID[OA]", normalizar(texto)):
        n.iss_retido, n.ret_iss = True, n.iss_valor or ZERO
        n.problemas.append("a nota menciona ISS retido — conferir o valor do ISS")
    else:
        n.iss_retido = False

    # O layout de São Paulo não imprime o líquido: é calculado
    if n.valor_bruto is not None:
        n.total_retencoes = n.soma_retencoes()
        n.valor_liquido = n.valor_bruto - n.total_retencoes
        n.liquido_calculado = True


def _barueri(texto: str, n: Nota) -> None:
    n.layout = "NFS-e Barueri"
    n.data_emissao = data(primeiro(texto, rf"Data Emiss[ãa]o[^\n]*\n\s*({DATA})"))
    bloco = _entre(texto, r"N[úu]mero da Nota S[ée]rie da Nota", r"Prestador de Servi")
    n.numero = primeiro(bloco, r"-[A-Z]\s+(\d{3,9})\b", r"^(\d{3,9})$", r"(?<![\d.])(\d{5,9})(?![\d.])")
    canhoto = primeiro(texto, r"(?:FISCAL ELETR[ÔO]NICA DE SERVI[ÇC]OS)\s+(\d{3,9})\s*$")
    if n.numero and canhoto and int(canhoto) != int(n.numero):
        n.problemas.append(f"número no topo ({n.numero}) difere do canhoto ({canhoto})")
    n.numero = n.numero or canhoto
    n.prestador_nome = primeiro(texto, r"^Prestador de Servi[çc]os\s+(.+)$")
    n.prestador_documento = primeiro(texto, rf"^CNPJ/CPF:?\s*({DOC})")
    n.prestador_municipio = "Barueri/SP"
    m = re.search(rf"^Nome Tomador de Servi[çc]os[^\n]*\n(.+?)\s+({DOC})\s*$", texto, re.M)
    if m:
        n.tomador_nome, n.tomador_documento = m.group(1), m.group(2)
    desc = _entre(texto, r"DISCRIMINA[ÇC][ÃA]O DOS SERVI[ÇC]OS[^\n]*\n", r"VALORES DE REPASSE")
    if not desc:
        desc = _entre(texto, r"Qtde Descri[çc][ãa]o[^\n]*\n", r"VALORES DE REPASSE")
    n.descricao_servico = re.sub(r"\s+", " ", desc).strip()[:500] or None
    vencs = re.findall(DATA, primeiro(texto, r"Vencimento:\s*([\d/, ]+)") or "")
    n.data_vencimento = data(vencs[0]) if vencs else None
    n.valor_bruto = dinheiro(primeiro(texto, rf"^VALOR TOTAL DA NOTA\s*(?:R\$)?\s*({VALOR})"))

    cab = re.search(r"^IRRF PIS/PASEP COFINS CSLL[^\n]*\n([^\n]+)$", texto, re.M)
    v = _valores(cab.group(1)) if cab and not cab.group(1).startswith("VALOR TOTAL") else []
    if len(v) == 4:
        n.ret_irrf, n.ret_pis, n.ret_cofins, n.ret_csll = v
    elif v:
        n.problemas.append("linha de retenções com menos de 4 valores — conferir IRRF / PIS / COFINS / CSLL")
    if n.valor_bruto is None:
        return
    n.total_retencoes = n.soma_retencoes()
    n.valor_liquido = n.valor_bruto - n.total_retencoes
    m = re.search(r"^Fatura N[º°o]?\s*Valor da Fatura[^\n]*\n\S+\s+(?:R\$)?\s*([\d.,]+)", texto, re.M)
    fatura = dinheiro(m.group(1)) if m else None
    if fatura is None:
        n.liquido_calculado = True
        n.problemas.append(f"valor da fatura não está legível na nota{f' ({m.group(1)})' if m else ''}; líquido calculado")
    elif abs(fatura - n.valor_liquido) > Decimal("0.01"):
        n.problemas.append(f"valor da fatura ({br(fatura)}) difere de bruto − retenções ({br(n.valor_liquido)})")


def _osasco(texto: str, n: Nota) -> None:
    n.layout, n.tipo = "NF-R Osasco", "NF-R (repasse)"
    n.numero = primeiro(texto, r"Nota N\S*\s*(\d{4,})")
    n.data_emissao = data(primeiro(texto, rf"Emiss[ãa]o:\s*({DATA})"))
    emit, recep = _entre(texto, r"EMITENTE", r"REC\s?EPTOR"), _entre(texto, r"REC\s?EPTOR", r"DISCRIMINA")
    n.prestador_documento, n.tomador_documento = primeiro(emit, rf"({DOC})"), primeiro(recep, rf"({DOC})")
    nome = r"^Raz[ãa]o[^:\n]*:\s*(.+)$"
    n.prestador_nome, n.tomador_nome = primeiro(emit, nome), primeiro(recep, nome)
    n.descricao_servico = re.sub(r"\s+", " ", _entre(texto, r"DISCRIMINA\S+", r"IMPOSTOS ADICIONAIS")).strip()[:500] or None
    n.data_vencimento = data(primeiro(texto, rf"Vencimento[^\n\d]*({DATA})"))
    n.valor_bruto = dinheiro(primeiro(texto, rf"Valor da Nota:\s*({VALOR})"))
    repasse = dinheiro(primeiro(texto, rf"Valor do Repasse\s*:\s*({VALOR})"))
    n.valor_liquido, n.total_retencoes = n.valor_bruto, ZERO
    if None not in (n.valor_bruto, repasse) and repasse > n.valor_bruto:
        n.problemas.append(f"valor do repasse ({br(repasse)}) maior que o valor da nota ({br(n.valor_bruto)})")
