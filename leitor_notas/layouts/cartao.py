"""Fatura de cartão de crédito empresarial do Itaú: total + cada lançamento, com conferência da soma."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from ..modelo import Documento, Lancamento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import VALOR, br, como_data, data, dinheiro, primeiro
from . import boleto

NOME = "Fatura de cartão"


def reconhece(pagina: PaginaCelulas) -> bool:
    t = normalizar(pagina.texto)
    return "TOTAL DESTA FATURA" in t and "LANCAMENTOS ATUAIS" in t


def ler(paginas: list[PaginaCelulas], arquivo: str) -> Documento:
    capa = paginas[0].texto
    d = boleto.ler(paginas[0], arquivo)
    d.tipo, d.layout = "Fatura de cartão", NOME
    d.problemas = [p for p in d.problemas if not p.startswith("não deu para separar")]
    d.pagador_nome = primeiro(capa, r"^Titular\s+(.+)$", r"^Empresa\s+(.+)$")
    d.numero = primeiro(capa, r"Numero da conta\s+(\S+)") or d.numero
    d.data_emissao = data(primeiro(capa, r"Emiss[ãa]o:\s*(\S+)")) or d.data_emissao
    total = dinheiro(primeiro(capa, rf"Total desta fatura\s+({VALOR})"))
    if total is not None and d.valor is not None and total != d.valor:
        d.problemas.append(f"total da fatura ({br(total)}) difere do valor do boleto ({br(d.valor)})")
    d.valor = d.valor or total
    atuais = dinheiro(primeiro(capa, rf"Lan[çc]amentos atuais\s+({VALOR})"))

    emissao = como_data(d.data_emissao) or date.today()
    secao, cartao = None, ""
    soma_impressa: dict[str, Decimal] = {}
    for pagina in paginas[1:]:
        for linha in _em_ordem(pagina):
            t = normalizar(linha)
            if (nova := _secao(t)) is not None:
                secao = nova or None
                continue
            if m := re.search(r"\(FINAL (\d{4})\)", t):
                cartao = m.group(1)
            if m := re.match(rf"LANCAMENTOS NO CARTAO .*?({VALOR})$", t):
                soma_impressa["Nacional"] = soma_impressa.get("Nacional", Decimal(0)) + dinheiro(m.group(1))
                secao = None
            elif m := re.match(rf"TOTAL TRANSACOES INTER\. EM R\$ ({VALOR})", t):
                soma_impressa["Internacional"] = dinheiro(m.group(1))
                secao = None
            elif m := re.match(rf"REPASSE DE IOF EM R\$ ({VALOR})", t):
                d.lancamentos.append(Lancamento(d.data_emissao, "Repasse de IOF (transações internacionais)", dinheiro(m.group(1)), "IOF", cartao=cartao))
            elif secao and (m := re.match(rf"(\d{{2}})/(\d{{2}}) (.+?) (- ?)?({VALOR})(?: \w)?$", linha)):  # às vezes sobra uma letra da coluna vizinha
                dia, mes = int(m.group(1)), int(m.group(2))
                ano = emissao.year - (1 if mes > emissao.month else 0)
                v = dinheiro(m.group(5))
                d.lancamentos.append(Lancamento(f"{dia:02d}/{mes:02d}/{ano}", m.group(3).strip(), -v if m.group(4) else v, secao, cartao=cartao))
            elif secao and d.lancamentos and not d.lancamentos[-1].detalhe and d.lancamentos[-1].secao == secao and secao != "Pagamento":
                l = d.lancamentos[-1]
                if m := re.match(rf"(.+?) ({VALOR}) ([A-Z]{{3}}) ({VALOR})$", linha):
                    l.detalhe, l.valor_origem, l.moeda, l.valor_usd = m.group(1), dinheiro(m.group(2)), m.group(3), dinheiro(m.group(4))
                elif not t.startswith(("DATA ", "DOLAR DE")):
                    l.detalhe = linha

    for nome, impresso in soma_impressa.items():
        lido = sum((l.valor for l in d.lancamentos if l.secao == nome), Decimal(0))
        if lido != impresso:
            d.problemas.append(f"lançamentos {nome.lower()}: soma lida {br(lido)} difere do impresso {br(impresso)}")
    lido = sum((l.valor for l in d.lancamentos if l.secao != "Pagamento"), Decimal(0))
    if atuais is not None and lido != atuais:
        d.problemas.append(f"soma dos lançamentos ({br(lido)}) difere do total impresso ({br(atuais)})")
    d.descricao = f"Cartão final {cartao} · {sum(l.secao != 'Pagamento' for l in d.lancamentos)} lançamentos somando {br(lido)}"
    return d


def _secao(t: str) -> str | None:
    """Nome da seção que começa nesta linha; '' = seção que não interessa; None = não é título."""
    if t.startswith("PAGAMENTOS EFETUADOS"):
        return "Pagamento"
    if t.startswith("LANCAMENTOS INTERNACIONAIS"):
        return "Internacional"
    if t.startswith(("LANCAMENTOS: COMPRAS E SAQUES", "LANCAMENTOS: PRODUTOS E SERVICOS")):
        return "Nacional"
    if t.startswith(("COMPRAS PARCELADAS", "LIMITES DE CREDITO", "ENCARGOS COBRADOS", "CENTRO DE CUSTO", "P TOTAL DOS PAGAMENTOS", "CONTINUA")):
        return ""
    return None


def _em_ordem(pagina: PaginaCelulas) -> list[str]:
    """A fatura tem duas colunas: devolve as linhas da esquerda e depois as da direita."""
    xs = sorted(w["x0"] for w in pagina.palavras if re.fullmatch(r"\d{2}/\d{2}", w["text"]) and w["x0"] > pagina.largura * 0.5)
    corte = (xs[0] if xs else pagina.largura * 0.61) - 4
    saida = []
    for lado in (lambda w: w["x0"] < corte, lambda w: w["x0"] >= corte):
        linhas: list[list[dict]] = []
        for w in sorted((w for w in pagina.palavras if lado(w)), key=lambda w: w["bottom"]):
            if linhas and abs(w["bottom"] - linhas[-1][0]["bottom"]) < 2.5:
                linhas[-1].append(w)
            else:
                linhas.append([w])
        saida += [" ".join(w["text"] for w in sorted(l, key=lambda w: w["x0"])) for l in linhas]
    return saida
