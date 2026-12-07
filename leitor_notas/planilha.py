"""Gera o Excel: uma aba por tipo de documento, o resumo geral, as baixas e o que precisa conferir."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.table import Table, TableStyleInfo

from .codigo_barras import formatar
from .cruzamento import Resultado, Titulo, cruzar, emitente, numero, pagador, rotulo
from .leitor import Arquivo
from .modelo import Documento, Nota
from .texto import br, formatar_doc

MOEDA = '#,##0.00;[Red]-#,##0.00;"-"'
DIA = "dd/mm/yyyy"
VERDE, AMARELO, CINZA, AZUL = (PatternFill("solid", fgColor=c) for c in ("E2F0D9", "FFF2CC", "EDEDED", "DDEBF7"))
CORES = {
    "OK": VERDE, "REVISAR": AMARELO, "Sim": VERDE, "Conferir": AMARELO, "Não": CINZA, "Pago": VERDE, "Pago em atraso": VERDE,
    "Pago no cartão": VERDE, "Pago (recibo)": VERDE, "Sem comprovante na pasta": CINZA, "SEM DOCUMENTO": AMARELO, "Parcial": AMARELO,
}


# ------------------------------------------------------------------ valores das colunas
def _data(s: str | None):
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y")
    except ValueError:
        return s


def _parcelas(n: Nota) -> str | None:
    return "; ".join(f"{num} · {venc} · {br(valor)}" for num, venc, valor in n.duplicatas) or None


def _soma(*vals):
    v = [x for x in vals if x is not None]
    return sum(v, Decimal("0")) if v else None


def _motivo(d) -> str:
    return "; ".join(d.problemas)


class _Dados:
    """Consultas que várias abas usam: situação do pagamento e documentos ligados."""

    def __init__(self, arquivos: list[Arquivo]):
        self.arquivos = arquivos
        self.r: Resultado = cruzar([d for a in arquivos for d in a.documentos])
        self.unicos = [d for d in self.r.documentos if not d.duplicado_de]
        self.cartao = {id(d): l for _, l, d, _ in self.r.lancamentos if d is not None}

    def titulos(self, d) -> list[Titulo]:
        return self.r.de.get(id(d), [])

    def situacao(self, d) -> str:
        if isinstance(d, Documento) and d.categoria == "Comprovante":
            return "Pago"
        ts = self.titulos(d)
        if not ts:
            return ""
        s = {t.situacao for t in ts}
        return s.pop() if len(s) == 1 else "Parcial"

    def pagamento(self, d) -> str | None:
        if isinstance(d, Documento) and d.categoria == "Comprovante":
            return d.data_pagamento
        datas = {t.data_pagamento for t in self.titulos(d) if t.data_pagamento}
        return max(datas, key=lambda x: x[6:] + x[3:5] + x[:2]) if datas else None

    def pago(self, d):
        if isinstance(d, Documento) and d.categoria == "Comprovante":
            return d.valor_pago
        return _soma(*(t.valor_pago for t in self.titulos(d)))

    def em_reais(self, d):
        if isinstance(d, Nota):
            return d.valor_bruto
        if d.moeda == "BRL":
            return d.valor
        return d.valor_brl or (self.cartao[id(d)].valor if id(d) in self.cartao else None)

    def ligados(self, d) -> str:
        if isinstance(d, Documento) and d.categoria == "Comprovante":
            ts = self.r.pagos.get(id(d), [])
            return "; ".join(f"pagou {rotulo(t.doc)}" + (f" (parcela {t.parcela})" if t.parcela else "") for t in ts) or "nenhum documento encontrado na pasta"
        partes = list(d.vinculos)
        for t in self.titulos(d):
            if t.boleto is not None and t.boleto is not d:
                partes.append(f"boleto {t.boleto.numero or ''}".strip() + (f" venc. {t.vencimento}" if t.vencimento else ""))
            if t.origem is not None and t.origem is not d:
                partes.append(rotulo(t.origem))
            if t.comprovante:
                partes.append(f"comprovante: {t.comprovante.arquivo} (pág. {t.comprovante.pagina})")
            if t.lancamento:
                partes.append(f"cartão {t.lancamento.data}: {t.lancamento.descricao}")
        return "; ".join(dict.fromkeys(partes))

    def avisos(self, d) -> str:
        return "; ".join(dict.fromkeys(a for t in self.titulos(d) for a in t.avisos))


# ------------------------------------------------------------------ montagem de uma aba
def _celula(ws, lin: int, col: int, v, fmt=None):
    c = ws.cell(lin, col)
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, str):
        v = ILLEGAL_CHARACTERS_RE.sub("", v)
        c.value = v
        c.data_type = "s"  # texto do PDF que comece com "=" não pode virar fórmula
    else:
        c.value = v
    if fmt and v is not None:
        c.number_format = fmt
    return c


def _aba(wb: Workbook, titulo: str, nome_tabela: str, colunas, linhas: list, congelar: int, links: dict | None = None, inicio: int = 1):
    """colunas = [(cabeçalho, função(linha), formato, largura)]. Sem linhas, a aba não é criada."""
    if not linhas:
        return None
    ws = wb.create_sheet(titulo)
    for j, (cab, _, _, larg) in enumerate(colunas, start=1):
        c = ws.cell(inicio, j, cab)
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(wrap_text=True, vertical="top")  # o botão do filtro ocupa o canto de baixo
        ws.column_dimensions[get_column_letter(j)].width = max(larg, max(map(len, cab.split())) * 1.15 + 2)
    for i, x in enumerate(linhas, start=inicio + 1):
        for j, (cab, f, fmt, _) in enumerate(colunas, start=1):
            v = f(x)
            c = _celula(ws, i, j, v, fmt)
            if isinstance(v, str) and v in CORES and cab in ("Status", "Situação", "Baixar?", "Documento de suporte"):
                c.fill, c.font = CORES[v], Font(bold=True)
            if links and cab.startswith("Arquivo") and isinstance(v, str) and v in links:
                c.hyperlink = links[v]
                c.font = Font(color="0563C1", underline="single")
    ultima = get_column_letter(len(colunas))
    tab = Table(displayName=nome_tabela, ref=f"A{inicio}:{ultima}{inicio + len(linhas)}")
    tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(tab)
    ws.row_dimensions[inicio].height = 48
    ws.freeze_panes = ws.cell(inicio + 1, congelar)
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_title_rows = f"{inicio}:{inicio}"
    return ws


# ------------------------------------------------------------------ abas
def _resumo(wb, D: _Dados, links) -> None:
    ordem = {"Nota fiscal": 0, "Boleto": 1, "Comprovante": 2, "Guia": 3, "Invoice": 4, "Outro": 5}

    def categoria(d):
        return "Nota fiscal" if isinstance(d, Nota) else d.categoria

    linhas = sorted(D.unicos, key=lambda d: ordem[categoria(d)])
    colunas = [
        ("Status", lambda d: d.status, None, 10),
        ("Categoria", categoria, None, 13),
        ("Tipo de documento", lambda d: d.tipo, None, 24),
        ("Fornecedor / beneficiário", lambda d: emitente(d)[0], None, 42),
        ("CNPJ / CPF", lambda d: emitente(d)[1], None, 19),
        ("Nº do documento", lambda d: d.numero, None, 20),
        ("Emissão", lambda d: _data(d.data_emissao), DIA, 12),
        ("Vencimento", lambda d: _data(d.data_vencimento), DIA, 12),
        ("Data de pagamento", lambda d: _data(D.pagamento(d)), DIA, 12),
        ("Situação", D.situacao, None, 24),
        ("Moeda", lambda d: "BRL" if isinstance(d, Nota) else d.moeda, None, 7),
        ("Valor na moeda do documento", lambda d: d.valor_bruto if isinstance(d, Nota) else d.valor, MOEDA, 15),
        ("Valor do documento (R$)", D.em_reais, MOEDA, 15),
        ("Retenções (R$)", lambda d: d.total_retencoes if isinstance(d, Nota) else None, MOEDA, 13),
        ("Valor pago (R$)", D.pago, MOEDA, 15),
        ("Documentos ligados", D.ligados, None, 60),
        ("O que conferir", lambda d: "; ".join(x for x in (_motivo(d), D.avisos(d)) if x), None, 60),
        ("Arquivo", lambda d: d.arquivo, None, 60),
        ("Página", lambda d: d.pagina, None, 8),
    ]
    ws = _aba(wb, "Resumo geral", "Resumo", colunas, linhas, 4, links, inicio=5)
    if ws is None:
        return
    rev = sum(d.status != "OK" for d in linhas)
    ws["A1"] = "Resumo geral dos documentos"
    ws["A1"].font = Font(bold=True, size=14)
    cliente = f"{D.r.cliente_nome or ''} · CNPJ {formatar_doc(D.r.cliente)}" if D.r.cliente else "não identificado"
    _celula(ws, 2, 1, f"Cliente: {cliente} · {len(D.arquivos)} arquivos · {len(linhas)} documentos diferentes: {len(linhas) - rev} conferidos (OK), {rev} para revisar")
    _celula(ws, 3, 1, "Uma mesma compra pode aparecer em mais de uma linha (nota, boleto e comprovante). Filtre a Categoria antes de somar. A linha abaixo soma só o que estiver filtrado.")
    ws["A3"].font = Font(italic=True, color="7F7F7F")
    ws["A4"] = "Soma do que está filtrado"
    ws["A4"].font = Font(bold=True)
    for j, (cab, *_), in enumerate(colunas, start=1):
        if cab.endswith("(R$)"):
            letra = get_column_letter(j)
            c = ws.cell(4, j, f"=SUBTOTAL(109,{letra}6:{letra}{5 + len(linhas)})")
            c.number_format, c.font, c.fill = MOEDA, Font(bold=True), AZUL


def _notas(wb, D: _Dados, links) -> None:
    colunas = [
        ("Status", lambda n: n.status, None, 10),
        ("Motivo para revisar", _motivo, None, 45),
        ("Tipo", lambda n: n.tipo, None, 9),
        ("Nº da nota", lambda n: n.numero, None, 12),
        ("Série", lambda n: n.serie, None, 6),
        ("Prestador / emitente", lambda n: n.prestador_nome, None, 42),
        ("CNPJ/CPF prestador / emitente", lambda n: n.prestador_documento, None, 20),
        ("Data de emissão", lambda n: _data(n.data_emissao), DIA, 13),
        ("Competência", lambda n: n.competencia, None, 11),
        ("1º vencimento", lambda n: _data(n.data_vencimento), DIA, 13),
        ("Parcelas (nº · vencimento · valor)", _parcelas, None, 40),
        ("Valor bruto", lambda n: n.valor_bruto, MOEDA, 14),
        ("Desconto", lambda n: _soma(n.desconto_incondicionado, n.desconto_condicionado), MOEDA, 11),
        ("Tem retenção?", lambda n: "Sim" if n.tem_retencao else "Não", None, 10),
        ("ISS retido", lambda n: n.ret_iss, MOEDA, 12),
        ("IRRF", lambda n: n.ret_irrf, MOEDA, 12),
        ("INSS (CP retida)", lambda n: n.ret_inss, MOEDA, 13),
        ("PIS retido", lambda n: n.ret_pis, MOEDA, 11),
        ("COFINS retida", lambda n: n.ret_cofins, MOEDA, 12),
        ("CSLL retida", lambda n: n.ret_csll, MOEDA, 11),
        ("PIS+COFINS+CSLL (agrupado)", lambda n: n.ret_contrib_sociais, MOEDA, 15),
        ("Total retenções", lambda n: n.total_retencoes, MOEDA, 14),
        ("Valor líquido", lambda n: n.valor_liquido, MOEDA, 14),
        ("Situação", D.situacao, None, 24),
        ("Data de pagamento", lambda n: _data(D.pagamento(n)), DIA, 13),
        ("Valor pago", D.pago, MOEDA, 14),
        ("Documentos ligados", D.ligados, None, 50),
        ("ICMS", lambda n: n.icms, MOEDA, 12),
        ("ICMS ST", lambda n: n.icms_st, MOEDA, 12),
        ("IPI", lambda n: n.ipi, MOEDA, 12),
        ("ISS apurado", lambda n: n.iss_valor, MOEDA, 12),
        ("Alíquota ISS %", lambda n: n.iss_aliquota, "0.00", 10),
        ("Descrição das retenções federais", lambda n: n.ret_contrib_sociais_descricao, None, 30),
        ("Descrição do serviço / natureza da operação", lambda n: n.descricao_servico or n.natureza_operacao, None, 50),
        ("Município prestador", lambda n: n.prestador_municipio, None, 20),
        ("CNPJ/CPF tomador / destinatário", lambda n: n.tomador_documento, None, 20),
        ("Tomador / destinatário", lambda n: n.tomador_nome, None, 36),
        ("Chave de acesso", lambda n: n.chave_acesso, "@", 52),
        ("Modelo lido", lambda n: n.layout, None, 20),
        ("Arquivo", lambda n: n.arquivo, None, 60),
        ("Página", lambda n: n.pagina, None, 8),
    ]
    _aba(wb, "Notas fiscais", "Notas", colunas, [d for d in D.unicos if isinstance(d, Nota)], 5, links)


def _da_categoria(D: _Dados, categoria: str) -> list[Documento]:
    return [d for d in D.unicos if isinstance(d, Documento) and d.categoria == categoria]


def _boletos(wb, D: _Dados, links) -> None:
    def t(d):
        return D.titulos(d)[0]

    def cobrado(d) -> str:
        if t(d).origem:
            return rotulo(t(d).origem)
        return "compras na aba Cartão" if d.tipo == "Fatura de cartão" else "sem nota na pasta"

    colunas = [
        ("Status", lambda d: d.status, None, 10),
        ("Motivo para revisar", _motivo, None, 40),
        ("Tipo", lambda d: d.tipo, None, 17),
        ("Beneficiário", lambda d: d.emitente_nome, None, 44),
        ("CNPJ do beneficiário", lambda d: d.emitente_documento, None, 20),
        ("Nº do documento", lambda d: d.numero, None, 20),
        ("Parcela", lambda d: t(d).parcela, None, 8),
        ("Emissão", lambda d: _data(d.data_emissao), DIA, 12),
        ("Vencimento", lambda d: _data(d.data_vencimento) or d.descricao, DIA, 12),
        ("Valor", lambda d: d.valor, MOEDA, 14),
        ("Nota / documento cobrado", cobrado, None, 30),
        ("Como a nota foi ligada", lambda d: t(d).criterio_boleto, None, 34),
        ("Situação", D.situacao, None, 24),
        ("Data de pagamento", lambda d: _data(D.pagamento(d)), DIA, 13),
        ("Valor pago", D.pago, MOEDA, 14),
        ("Linha digitável", lambda d: formatar(d.linha_digitavel), "@", 58),
        ("Banco", lambda d: d.banco, None, 16),
        ("Nosso número", lambda d: d.nosso_numero, "@", 22),
        ("Pagador", lambda d: d.pagador_nome, None, 28),
        ("CNPJ do pagador", lambda d: d.pagador_documento, None, 20),
        ("Arquivo", lambda d: d.arquivo, None, 60),
        ("Página", lambda d: d.pagina, None, 8),
    ]
    _aba(wb, "Boletos", "Boletos", colunas, _da_categoria(D, "Boleto"), 5, links)


def _comprovantes(wb, D: _Dados, links) -> None:
    def ts(d):
        return D.r.pagos.get(id(d), [])

    colunas = [
        ("Status", lambda d: d.status, None, 10),
        ("Motivo para revisar", _motivo, None, 30),
        ("Data do pagamento", lambda d: _data(d.data_pagamento), DIA, 13),
        ("Forma", lambda d: d.tipo, None, 26),
        ("Favorecido", lambda d: d.emitente_nome, None, 38),
        ("CNPJ/CPF do favorecido", lambda d: d.emitente_documento, None, 20),
        ("Valor do documento", lambda d: d.valor, MOEDA, 15),
        ("Desconto", lambda d: d.desconto, MOEDA, 11),
        ("Juros / multa", lambda d: d.acrescimo, MOEDA, 11),
        ("Valor pago", lambda d: d.valor_pago, MOEDA, 15),
        ("Vencimento", lambda d: _data(d.data_vencimento), DIA, 12),
        ("O que foi pago", lambda d: "; ".join(rotulo(t.doc) for t in ts(d)) or "documento não encontrado na pasta", None, 42),
        ("Como foi identificado", lambda d: "; ".join(dict.fromkeys(t.criterio for t in ts(d))), None, 42),
        ("Mensagem / identificação", lambda d: d.referencia, None, 36),
        ("Pagador", lambda d: d.pagador_nome, None, 28),
        ("CNPJ do pagador", lambda d: d.pagador_documento, None, 20),
        ("Banco", lambda d: d.banco, None, 10),
        ("Autenticação", lambda d: d.autenticacao, "@", 44),
        ("ID da transação PIX", lambda d: d.id_transacao, "@", 36),
        ("Linha digitável", lambda d: formatar(d.linha_digitavel), "@", 58),
        ("Arquivo", lambda d: d.arquivo, None, 60),
        ("Página", lambda d: d.pagina, None, 8),
    ]
    linhas = sorted(_da_categoria(D, "Comprovante"), key=lambda d: (d.data_pagamento or "")[6:] + (d.data_pagamento or "")[3:5] + (d.data_pagamento or "")[:2])
    _aba(wb, "Comprovantes", "Comprovantes", colunas, linhas, 6, links)


def _baixar(t: Titulo) -> str:
    if not t.data_pagamento:
        return "Não"
    certo = isinstance(t.origem, Nota) and t.origem.status == "OK" and (t.boleto is None or t.boleto.status == "OK")
    certo = certo and not t.avisos and (t.comprovante is None or t.comprovante.status == "OK")
    return "Sim" if certo else "Conferir"


def _por_que(t: Titulo) -> str:
    motivos = list(t.avisos)
    if t.data_pagamento:
        if not isinstance(t.origem, Nota):
            motivos.append("não há nota fiscal desta cobrança na pasta")
        motivos += [f"{rotulo(d)}: {_motivo(d)}" for d in (t.origem, t.boleto, t.comprovante) if d is not None and d.status != "OK"]
    return "; ".join(dict.fromkeys(motivos))


def _forma(t: Titulo) -> str | None:
    if t.comprovante:
        return t.comprovante.tipo + (f" · {t.comprovante.banco}" if t.comprovante.banco else "")
    return f"Cartão final {t.lancamento.cartao}" if t.lancamento else None


def _baixas(wb, D: _Dados, links) -> None:
    """Uma linha por parcela de nota ou boleto: é a base para a baixa em lote no Domínio."""
    ordem = {"Sim": 0, "Conferir": 1, "Não": 2}
    linhas = [t for t in D.r.titulos if isinstance(t.origem, Nota) or (t.boleto and t.boleto.tipo != "Fatura de cartão")]
    linhas.sort(key=lambda t: ordem[_baixar(t)])
    colunas = [
        ("Baixar?", _baixar, None, 10),
        ("Tipo", lambda t: t.doc.tipo, None, 18),
        ("Nº da nota / documento", lambda t: numero(t.doc), None, 16),
        ("Série", lambda t: t.origem.serie if isinstance(t.origem, Nota) else None, None, 6),
        ("CNPJ/CPF do fornecedor", lambda t: emitente(t.doc)[1], None, 20),
        ("Fornecedor", lambda t: emitente(t.doc)[0], None, 42),
        ("Emissão", lambda t: _data(t.doc.data_emissao), DIA, 12),
        ("Parcela", lambda t: t.parcela, None, 8),
        ("Vencimento", lambda t: _data(t.vencimento), DIA, 12),
        ("Valor da parcela", lambda t: t.valor, MOEDA, 14),
        ("Data do pagamento", lambda t: _data(t.data_pagamento), DIA, 13),
        ("Valor pago", lambda t: t.valor_pago, MOEDA, 14),
        ("Juros / multa", lambda t: t.juros if t.data_pagamento else None, MOEDA, 11),
        ("Desconto", lambda t: t.desconto if t.data_pagamento else None, MOEDA, 11),
        ("Retenções da nota", lambda t: t.origem.total_retencoes if isinstance(t.origem, Nota) else None, MOEDA, 13),
        ("Forma de pagamento", _forma, None, 26),
        ("Situação", lambda t: t.situacao, None, 24),
        ("O que conferir", _por_que, None, 55),
        ("Como o pagamento foi identificado", lambda t: t.criterio, None, 45),
        ("Nº do boleto", lambda t: t.boleto.numero if t.boleto else None, None, 18),
        ("Linha digitável", lambda t: formatar(t.boleto.linha_digitavel) if t.boleto else None, "@", 58),
        ("Chave de acesso", lambda t: t.origem.chave_acesso if isinstance(t.origem, Nota) else None, "@", 52),
        ("Arquivo da nota / boleto", lambda t: t.doc.arquivo, None, 60),
        ("Arquivo do comprovante", lambda t: t.comprovante.arquivo if t.comprovante else None, None, 60),
    ]
    _aba(wb, "Baixas", "Baixas", colunas, linhas, 4, links)


def _cartao(wb, D: _Dados, links) -> None:
    def suporte(x):
        _, l, d, _ = x
        if d is not None:
            return "OK"
        return "SEM DOCUMENTO" if l.secao in ("Nacional", "Internacional") and l.valor > 0 and "IOF" not in l.descricao.upper() else "não precisa"

    colunas = [
        ("Fatura (vencimento)", lambda x: _data(x[0].data_vencimento), DIA, 13),
        ("Cartão", lambda x: x[1].cartao, None, 8),
        ("Data", lambda x: _data(x[1].data), DIA, 12),
        ("Tipo", lambda x: x[1].secao, None, 13),
        ("Descrição na fatura", lambda x: x[1].descricao, None, 34),
        ("Ramo / cidade", lambda x: x[1].detalhe, None, 26),
        ("Valor (R$)", lambda x: x[1].valor, MOEDA, 14),
        ("Moeda de origem", lambda x: x[1].moeda if x[1].valor_origem is not None else None, None, 10),
        ("Valor na moeda de origem", lambda x: x[1].valor_origem, MOEDA, 14),
        ("Valor em US$", lambda x: x[1].valor_usd, MOEDA, 12),
        ("Documento de suporte", suporte, None, 18),
        ("Nota / invoice", lambda x: rotulo(x[2]) if x[2] is not None else None, None, 32),
        ("Fornecedor no documento", lambda x: emitente(x[2])[0] if x[2] is not None else None, None, 40),
        ("Como foi identificado", lambda x: x[3], None, 40),
        ("Arquivo", lambda x: x[2].arquivo if x[2] is not None else None, None, 60),
    ]
    _aba(wb, "Cartão", "Cartao", colunas, D.r.lancamentos, 6, links)


def _invoices(wb, D: _Dados, links) -> None:
    colunas = [
        ("Status", lambda d: d.status, None, 10),
        ("Motivo para revisar", _motivo, None, 30),
        ("Fornecedor", lambda d: d.emitente_nome, None, 34),
        ("CNPJ", lambda d: d.emitente_documento, None, 20),
        ("Tipo", lambda d: d.tipo, None, 26),
        ("Nº", lambda d: d.numero, None, 30),
        ("Emissão", lambda d: _data(d.data_emissao), DIA, 12),
        ("Moeda", lambda d: d.moeda, None, 7),
        ("Valor", lambda d: d.valor, MOEDA, 14),
        ("Valor cobrado em R$", lambda d: D.cartao[id(d)].valor if id(d) in D.cartao else d.valor_brl or (d.valor if d.moeda == "BRL" else None), MOEDA, 14),
        ("Situação", D.situacao, None, 20),
        ("Data de pagamento", lambda d: _data(D.pagamento(d)), DIA, 13),
        ("Forma de pagamento", lambda d: d.forma_pagamento, None, 22),
        ("Descrição", lambda d: d.descricao, None, 55),
        ("Em nome de", lambda d: d.pagador_nome, None, 26),
        ("Documentos ligados", D.ligados, None, 55),
        ("Arquivo", lambda d: d.arquivo, None, 60),
        ("Página", lambda d: d.pagina, None, 8),
    ]
    _aba(wb, "Invoices", "Invoices", colunas, _da_categoria(D, "Invoice"), 4, links)


def _guias(wb, D: _Dados, links) -> None:
    linhas = [(d, i) for d in _da_categoria(D, "Guia") for i in (d.itens or [(None, None, [d.valor])])]
    colunas = [
        ("Status", lambda x: x[0].status, None, 10),
        ("Motivo para revisar", lambda x: _motivo(x[0]), None, 30),
        ("Guia", lambda x: x[0].tipo, None, 18),
        ("Nº do documento", lambda x: x[0].numero, None, 24),
        ("Período de apuração", lambda x: x[0].competencia, None, 12),
        ("Vencimento", lambda x: _data(x[0].data_vencimento), DIA, 12),
        ("Total da guia", lambda x: x[0].valor, MOEDA, 14),
        ("Código da receita", lambda x: x[1][0], "@", 11),
        ("Denominação", lambda x: x[1][1], None, 46),
        ("Principal", lambda x: x[1][2][0], MOEDA, 13),
        ("Total do código", lambda x: x[1][2][-1], MOEDA, 13),
        ("Situação", lambda x: D.situacao(x[0]), None, 24),
        ("Data de pagamento", lambda x: _data(D.pagamento(x[0])), DIA, 13),
        ("Contribuinte", lambda x: x[0].pagador_nome, None, 28),
        ("CNPJ", lambda x: x[0].pagador_documento, None, 20),
        ("Código de barras", lambda x: formatar(x[0].linha_digitavel), "@", 58),
        ("Arquivo", lambda x: x[0].arquivo, None, 60),
    ]
    _aba(wb, "Guias de tributos", "Guias", colunas, linhas, 5, links)


def _outros(wb, D: _Dados, links) -> None:
    colunas = [
        ("Status", lambda d: d.status, None, 10),
        ("Motivo para revisar", _motivo, None, 45),
        ("Tipo", lambda d: d.tipo, None, 26),
        ("Emitente / favorecido", lambda d: d.emitente_nome, None, 42),
        ("CNPJ / CPF", lambda d: d.emitente_documento, None, 20),
        ("Nº", lambda d: d.numero, None, 20),
        ("Emissão", lambda d: _data(d.data_emissao), DIA, 12),
        ("Competência", lambda d: d.competencia, None, 18),
        ("Vencimento", lambda d: _data(d.data_vencimento), DIA, 12),
        ("Valor", lambda d: d.valor, MOEDA, 14),
        ("Situação", D.situacao, None, 24),
        ("Data de pagamento", lambda d: _data(D.pagamento(d)), DIA, 13),
        ("Valor pago", D.pago, MOEDA, 14),
        ("Descrição", lambda d: "; ".join(x for x in (d.descricao, d.referencia) if x), None, 55),
        ("Forma de pagamento", lambda d: d.forma_pagamento, None, 20),
        ("Documentos ligados", D.ligados, None, 55),
        ("Arquivo", lambda d: d.arquivo, None, 60),
        ("Página", lambda d: d.pagina, None, 8),
    ]
    _aba(wb, "Outros documentos", "Outros", colunas, _da_categoria(D, "Outro"), 5, links)


def _conferir(wb, D: _Dados, links) -> None:
    """Tudo que pede um olhar humano, num lugar só."""
    linhas: list[tuple] = []  # (pendência, documento, fornecedor, valor, o que conferir, arquivo, página)

    def add(pendencia, d, texto, valor=None):
        linhas.append((pendencia, rotulo(d), emitente(d)[0], valor if valor is not None else D.em_reais(d), texto, d.arquivo, d.pagina))

    for d in D.unicos:
        if d.status != "OK":
            add("Leitura para revisar", d, _motivo(d))
    for t in D.r.titulos:
        if t.avisos:
            add("Pagamento para conferir", t.doc, "; ".join(t.avisos), t.valor_pago)
    for d in _da_categoria(D, "Comprovante"):
        if id(d) not in D.r.pagos:
            add("Pagamento sem documento na pasta", d, f"pago em {d.data_pagamento}" + (f"; mensagem: {d.referencia}" if d.referencia else ""), d.valor_pago)
    for d in _da_categoria(D, "Boleto"):
        ts = D.titulos(d)
        if ts and ts[0].origem is None and d.tipo == "Boleto bancário":
            add("Boleto sem nota na pasta", d, f"vencimento {d.data_vencimento or d.descricao or '?'}")
    sem = [l for _, l, d, _ in D.r.lancamentos if d is None and l.secao in ("Nacional", "Internacional") and l.valor > 0 and "IOF" not in l.descricao.upper()]
    if sem:
        linhas.append(("Cartão sem nota / invoice", f"{len(sem)} lançamentos", None, sum((l.valor for l in sem), Decimal(0)), "ver a aba Cartão, filtro SEM DOCUMENTO", None, None))
    colunas = [
        ("Pendência", lambda x: x[0], None, 32),
        ("Documento", lambda x: x[1], None, 34),
        ("Fornecedor", lambda x: x[2], None, 42),
        ("Valor (R$)", lambda x: x[3], MOEDA, 14),
        ("O que conferir", lambda x: x[4], None, 90),
        ("Arquivo", lambda x: x[5], None, 70),
        ("Página", lambda x: x[6], None, 8),
    ]
    _aba(wb, "Conferir", "Conferir", colunas, linhas, 2, links)


def _arquivos(wb, D: _Dados, links) -> None:
    def achado(a: Arquivo) -> str:
        partes = [f"pág. {d.pagina}: {rotulo(d)}" + (f" (repetido de {d.duplicado_de})" if d.duplicado_de else "") for d in a.documentos]
        return "; ".join(partes) or a.situacao

    def lido(a: Arquivo) -> str:
        if a.documentos:
            return "Lido" if any(d.tipo not in ("Não identificado", "Não foi possível abrir", "Escaneado sem leitura") for d in a.documentos) else "Não identificado"
        return "Cópia idêntica" if a.situacao.startswith("Cópia") else "Não lido"

    colunas = [
        ("Arquivo", lambda a: a.nome, None, 90),
        ("Leitura", lido, None, 16),
        ("Páginas", lambda a: a.paginas or None, None, 9),
        ("Documentos encontrados", achado, None, 100),
        ("Páginas anexas (detalhes, relatórios, continuação ou não reconhecidas)", lambda a: ", ".join(map(str, a.paginas_sem_leitura)), None, 36),
    ]
    _aba(wb, "Arquivos", "Arquivos", colunas, D.arquivos, 2, links)


def salvar(arquivos: list[Arquivo], destino: Path) -> Resultado:
    D = _Dados(arquivos)
    base = Path(destino).resolve().parent
    links = {}
    for a in arquivos:  # link relativo: continua valendo se a pasta inteira for copiada
        if a.caminho and a.caminho.resolve().is_relative_to(base):
            rel = a.caminho.resolve().relative_to(base).as_posix()
            links[a.nome] = rel.replace("%", "%25").replace("#", "%23").replace(" ", "%20")  # acento codificado o Excel não abre
    wb = Workbook()
    wb.remove(wb.active)
    for aba in (_resumo, _notas, _boletos, _comprovantes, _baixas, _cartao, _invoices, _guias, _outros, _conferir, _arquivos):
        aba(wb, D, links)
    wb.save(destino)
    return D.r
