"""
Leitor do DANFSe v2.0 — layout único nacional da NFS-e (NT 008 SE/CGNFS-e),
o mesmo gerado pelo gerador oficial da Receita (ReceitaFederal/calculadora-rtc-gerador-danfse).

Os rótulos usados aqui são exatamente os do código-fonte oficial (renderer/labels.go), mais as
variações vistas em documentos reais: DANFSe v1.0, GissOnline (Guarulhos) e Barueri.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ..modelo import Nota
from ..pdf_celulas import PaginaCelulas, chave, normalizar

NOME = "DANFSe nacional"


def reconhece(pagina: PaginaCelulas) -> bool:
    t = chave(pagina.texto)
    return "DOCUMENTOAUXILIARDANFSE" in t and "NUMERODANFSE" in t and "VALORLIQUIDODANFSE" in t


def _dinheiro(s: str | None) -> Decimal | None:
    """'R$ 26.509,78' -> Decimal('26509.78'); '-' ou vazio -> None."""
    if s is None:
        return None
    m = re.search(r"-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2}", s)
    if not m:
        return None
    try:
        return Decimal(m.group(0).replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _zero(v: Decimal | None) -> Decimal:
    return v if v is not None else Decimal("0")


def _vazio(s: str | None) -> str | None:
    if s is None:
        return None
    s = s.strip()
    return None if s in ("", "-") else s


def _documento(s: str | None, nota: Nota, quem: str) -> str | None:
    """Aceita só um CNPJ/CPF limpo; qualquer texto a mais na célula vira alerta."""
    s = _vazio(s)
    if s is None:
        return None
    if re.fullmatch(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11}|\d{14}", s):
        return s
    nota.problemas.append(f"CNPJ/CPF do {quem} com texto inesperado: {s!r}")
    return s


def _data(s: str | None) -> str | None:
    m = re.search(r"\d{2}/\d{2}/\d{4}", s or "")
    return m.group(0) if m else None


# "PIS/COFINS/CSLL Retidos", "PIS Retido, COFINS/CSLL Não Retido", ...
def _quais_retidos(descricao: str | None) -> dict[str, bool]:
    ret = {"PIS": False, "COFINS": False, "CSLL": False}
    for parte in normalizar(descricao or "").split(","):
        parte = parte.strip()
        nao = "NAO RETID" in parte
        for trib in ret:
            if re.search(rf"\b{trib}\b", parte):
                ret[trib] = not nao
    return ret


def ler(pagina: PaginaCelulas, arquivo: str) -> Nota:
    n = Nota(arquivo=arquivo, layout=NOME, tipo="NFS-e")

    def v(rotulos, *faixa):
        for r in [rotulos] if isinstance(rotulos, str) else rotulos:
            x = pagina.valor(r, *faixa)
            if x is not None:
                return x
        return None

    def r_(*rotulos):
        return next((r for r in (pagina.achar_rotulo(t) for t in rotulos) if r), None)

    # ---------------- Identificação
    n.chave_acesso = (re.sub(r"\D", "", v(["CHAVE DE ACESSO DA NFS-E", "CHAVE DE ACESSO"]) or "") or None)
    n.numero = _vazio(v("NÚMERO DA NFS-E"))
    n.competencia = _vazio(v("COMPETÊNCIA DA NFS-E"))
    if n.competencia and re.fullmatch(r"\d{2}/\d{2}/\d{4}", n.competencia):
        n.competencia = n.competencia[3:]
    n.data_emissao = _data(v(["DATA E HORA DA EMISSÃO DA NFS-E", "DATA/HORA DA EMISSÃO DA NFS-E"]))

    # ---------------- Prestador / Tomador (cada um numa faixa vertical da página)
    r_prest = r_("PRESTADOR / FORNECEDOR", "EMITENTE DA NFS-E")
    r_toma = r_("TOMADOR / ADQUIRENTE", "TOMADOR DO SERVIÇO")
    r_dest = r_("DESTINATÁRIO DA OPERAÇÃO", "O DESTINATÁRIO É O PRÓPRIO", "INTERMEDIÁRIO DA OPERAÇÃO", "INTERMEDIÁRIO DO SERVIÇO", "SERVIÇO PRESTADO")
    # Os rótulos da primeira linha de cada bloco ficam ~2pt ACIMA do título do bloco
    # (fonte menor), por isso a margem de 4pt.
    topo_prest = r_prest.top - 4 if r_prest else -1
    topo_toma = r_toma.top - (4 if "FORNECEDOR" in (r_prest.norm if r_prest else "") else 9) if r_toma else 1e9
    fim_toma = r_dest.top - 4 if r_dest else 1e9

    n.prestador_documento = _documento(v("CNPJ / CPF / NIF", topo_prest, topo_toma), n, "prestador")
    n.prestador_nome = _vazio(v("Nome / Nome Empresarial", topo_prest, topo_toma))
    n.prestador_municipio = _vazio(v(["Município / Sigla UF", "Município / UF", "Município"], topo_prest, topo_toma))
    if r_toma:
        n.tomador_documento = _documento(v("CNPJ / CPF / NIF", topo_toma, fim_toma), n, "tomador")
        n.tomador_nome = _vazio(v("Nome / Nome Empresarial", topo_toma, fim_toma))

    n.descricao_servico = _vazio(v("Descrição do Serviço"))

    # ---------------- ISSQN
    n.iss_valor = _dinheiro(v("ISSQN Apurado"))
    aliq = _vazio(v("Alíquota Aplicada"))
    if aliq:
        try:
            n.iss_aliquota = Decimal(aliq.replace("%", "").replace(".", "").replace(",", ".").strip())
        except InvalidOperation:
            n.problemas.append(f"alíquota do ISS ilegível: {aliq!r}")
    ret_iss_txt = normalizar(v("Retenção do ISSQN") or "")
    if ret_iss_txt.startswith(("RETIDO", "SIM")):
        n.iss_retido = True
        n.ret_iss = _zero(n.iss_valor)
    elif ret_iss_txt.startswith("NAO"):
        n.iss_retido = False
    else:
        n.problemas.append("não foi possível saber se o ISS é retido")

    # ---------------- Federais
    r_fed = r_("TRIBUTAÇÃO FEDERAL")
    r_ibs = r_("TRIBUTAÇÃO IBS / CBS", "VALOR TOTAL DA NFS-E")
    a, b = (r_fed.top - 3 if r_fed else -1), (r_ibs.top - 3 if r_ibs else 1e9)
    n.ret_irrf = _zero(_dinheiro(v("IRRF", a, b)))
    n.ret_inss = _zero(_dinheiro(v("Contribuição Previdenciária - Retida", a, b)))
    contrib_ret = _zero(_dinheiro(v("Contribuições Sociais - Retidas", a, b)))
    pis_proprio = _zero(_dinheiro(v("PIS - Débito Apuração Própria", a, b)))
    cofins_proprio = _zero(_dinheiro(v("COFINS - Débito Apuração Própria", a, b)))
    desc = _vazio(v("Descrição Contrib. Sociais - Retidas", a, b))
    n.ret_contrib_sociais_descricao = desc
    retidos = _quais_retidos(desc)

    # Regra do gerador oficial (NT 008 §2.4.5):
    #  - "PIS/COFINS Retidos" (tpRetPisCofins=1): PIS/COFINS próprios = 0,00 e o campo
    #    "Contribuições Sociais - Retidas" traz PIS+COFINS+CSLL somados (não dá pra separar).
    #  - Demais casos: "Contribuições Sociais - Retidas" = CSLL retida, e PIS/COFINS aparecem
    #    nos campos "Débito Apuração Própria"; a descrição diz se foram retidos.
    #  - DANFSe de prefeituras ("3 - PIS/COFINS/CSLL Retidos"): o campo também traz a soma, e os
    #    débitos próprios continuam impressos. O fechamento com o líquido diz qual é o caso.
    bruto = _dinheiro(v(["VALOR DA OPERAÇÃO / SERVIÇO", "Valor do Serviço"]))
    liquido = _dinheiro(v("VALOR LÍQUIDO DA NFS-e"))
    descontos = _zero(_dinheiro(v("Desconto Incondicionado", (r_ibs.top if r_ibs else -1)))) + _zero(_dinheiro(v("Desconto Condicionado")))
    soma_no_campo = (
        all(retidos.values()) and bruto is not None and liquido is not None
        and abs(bruto - descontos - n.ret_iss - n.ret_irrf - n.ret_inss - contrib_ret - liquido) <= Decimal("0.01")
    )
    if soma_no_campo or ((retidos["PIS"] or retidos["COFINS"]) and pis_proprio == 0 and cofins_proprio == 0):
        n.ret_contrib_sociais = contrib_ret
    else:
        n.ret_csll = contrib_ret
        n.ret_pis = pis_proprio if retidos["PIS"] else Decimal("0")
        n.ret_cofins = cofins_proprio if retidos["COFINS"] else Decimal("0")

    # ---------------- Totais
    n.valor_bruto = bruto
    n.desconto_incondicionado = _dinheiro(v("Desconto Incondicionado", (r_ibs.top if r_ibs else -1)))
    n.desconto_condicionado = _dinheiro(v("Desconto Condicionado"))
    n.total_retencoes = _dinheiro(v("Total das Retenções (ISSQN / Federais)"))
    if n.total_retencoes is None:  # DANFSe v1.0 separa as federais do ISS
        fed, iss = _dinheiro(v("Total das Retenções Federais")), _dinheiro(v("ISSQN Retido"))
        if fed is not None or iss is not None:
            n.total_retencoes = _zero(fed) + _zero(iss)
    if n.total_retencoes is None:
        n.total_retencoes = Decimal("0")
    n.valor_liquido = liquido

    return n
