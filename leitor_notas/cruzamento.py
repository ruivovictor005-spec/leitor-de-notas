"""
Liga os documentos entre si: qual boleto é de qual nota, qual comprovante pagou qual boleto,
qual lançamento do cartão é de qual nota ou invoice.

Regra geral: só liga quando duas informações independentes batem (linha digitável; ou valor +
CNPJ; ou valor + número da nota escrito no pagamento; ou valor + nome). Valor sozinho nunca
basta para pagamento bancário. Cada ligação guarda como foi feita, para dar para conferir.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import combinations

from .modelo import Documento, Lancamento, Nota
from .pdf_celulas import normalizar
from .texto import br, como_data
from .validacao import so_digitos

Doc = Nota | Documento
CENTAVO = Decimal("0.01")


@dataclass
class Titulo:
    """Uma parcela a pagar: nota (ou recibo, nota de débito, guia...) + boleto + pagamento."""

    origem: Doc | None  # a nota / o documento que gerou a cobrança; None = boleto sem nota na pasta
    boleto: Documento | None
    valor: Decimal | None
    vencimento: str | None
    parcela: str = ""
    comprovante: Documento | None = None
    lancamento: Lancamento | None = None
    data_pagamento: str | None = None
    valor_pago: Decimal | None = None  # a parte deste título, quando um pagamento quita vários
    juros: Decimal = Decimal(0)
    desconto: Decimal = Decimal(0)
    criterio_boleto: str = ""
    criterio: str = ""  # como o pagamento foi identificado
    avisos: list[str] = field(default_factory=list)

    @property
    def doc(self) -> Doc:
        return self.origem or self.boleto

    @property
    def situacao(self) -> str:
        if self.comprovante:
            atraso = como_data(self.data_pagamento), como_data(self.vencimento)
            return "Pago em atraso" if None not in atraso and atraso[0] > atraso[1] else "Pago"
        if self.lancamento:
            return "Pago no cartão"
        if self.data_pagamento:
            return "Pago (recibo)"
        return "Sem comprovante na pasta"


@dataclass
class Resultado:
    documentos: list[Doc]
    titulos: list[Titulo]
    cliente: str | None = None  # CNPJ que mais aparece como tomador/pagador
    cliente_nome: str | None = None
    lancamentos: list[tuple[Documento, Lancamento, Doc | None, str]] = field(default_factory=list)  # (fatura, linha, documento, como)
    pagos: dict[int, list[Titulo]] = field(default_factory=dict)  # id(comprovante) -> títulos
    de: dict[int, list[Titulo]] = field(default_factory=dict)  # id(nota, boleto, invoice...) -> títulos


# ------------------------------------------------------------------ campos comuns
def emitente(d: Doc) -> tuple[str | None, str | None]:
    return (d.prestador_nome, d.prestador_documento) if isinstance(d, Nota) else (d.emitente_nome, d.emitente_documento)


def pagador(d: Doc) -> tuple[str | None, str | None]:
    return (d.tomador_nome, d.tomador_documento) if isinstance(d, Nota) else (d.pagador_nome, d.pagador_documento)


def a_pagar(d: Doc) -> Decimal | None:
    return d.valor_liquido if isinstance(d, Nota) else d.valor


def numero(d: Doc) -> str:
    """'00013021' -> '13021'"""
    return re.sub(r"^0+(?=\d+$)", "", d.numero or "")


def rotulo(d: Doc) -> str:
    """Nome curto do documento para mostrar na planilha."""
    if isinstance(d, Nota):
        return f"{d.tipo} {numero(d) or 's/nº'}"
    return f"{d.tipo} {numero(d)}".strip()


def _raiz(doc: str | None) -> str:
    d = so_digitos(doc)
    return d if len(d) == 11 else d[:8] if len(d) == 14 else ""


def mesmo_documento(a: str | None, b: str | None) -> bool:
    """CNPJ da mesma empresa (filiais valem) ou mesmo CPF; aceita '*****920000-**'."""
    if not a or not b:
        return False
    if "*" in a or "*" in b:
        mascarado, inteiro = (a, b) if "*" in a else (b, a)
        visivel = so_digitos(mascarado)
        return "*" not in inteiro and len(visivel) >= 6 and visivel in so_digitos(inteiro)
    return bool(_raiz(a)) and _raiz(a) == _raiz(b)


_VAZIAS = {"LTDA", "LIMITADA", "SA", "S", "A", "ME", "EPP", "EIRELI", "INC", "LLC", "PBC", "CORP", "CO", "DE", "DO", "DA", "DOS", "DAS", "E", "EM",
           "BRASIL", "COMERCIO", "SERVICOS", "SERVICO", "COMERCIAL", "PARTICIPACOES", "THE"}


def _palavras(nome: str | None) -> set[str]:
    return {p for p in re.findall(r"[A-Z0-9]+", normalizar(nome or "")) if p not in _VAZIAS and len(p) > 2 and not p.isdigit()}


def mesmo_nome(a: str | None, b: str | None) -> bool:
    """Compara a primeira palavra marcante; o banco corta o nome em 30 letras."""
    pa, pb = _palavras(a), _palavras(b)
    if not pa or not pb:
        return False
    comuns = pa & pb
    return len(comuns) >= 2 or (len(comuns) == 1 and (len(pa) == 1 or len(pb) == 1) and len(next(iter(comuns))) >= 4)


# ------------------------------------------------------------------ etapas
def cruzar(documentos: list[Doc]) -> Resultado:
    r = Resultado(documentos, [])
    _achar_cliente(r)
    _repetidos(documentos)
    _agrupar_invoices(documentos)
    unicos = [d for d in documentos if not d.duplicado_de]
    _montar_titulos(r, unicos)
    for t in r.titulos:
        for d in (t.origem, t.boleto):
            if d is not None and all(x is not t for x in r.de.get(id(d), [])):
                r.de.setdefault(id(d), []).append(t)
    _pagamentos(r, [d for d in unicos if isinstance(d, Documento) and d.categoria == "Comprovante"])
    _cartao(r, unicos)
    return r


def _achar_cliente(r: Resultado) -> None:
    """O cliente é o CNPJ que mais aparece pagando. Serve para uniformizar o nome e desfazer
    boleto em que só se achou o CNPJ de quem paga."""
    docs = Counter(so_digitos(x) for d in r.documentos if (x := pagador(d)[1]) and "*" not in x)
    if not docs:
        return
    r.cliente = docs.most_common(1)[0][0]
    nomes = Counter(n for d in r.documentos if not d.ocr and so_digitos(pagador(d)[1]) == r.cliente and (n := pagador(d)[0]))
    r.cliente_nome = nomes.most_common(1)[0][0] if nomes else None
    for d in r.documentos:
        if isinstance(d, Documento) and d.categoria == "Boleto" and so_digitos(d.emitente_documento) == r.cliente and not d.pagador_documento:
            d.pagador_documento, d.emitente_documento = d.emitente_documento, None
            d.problemas = [p for p in d.problemas if not p.startswith("não deu para separar")] + ["CNPJ do beneficiário não encontrado"]
        if so_digitos(pagador(d)[1]) == r.cliente and d.ocr or (so_digitos(pagador(d)[1]) == r.cliente and not pagador(d)[0]):
            if isinstance(d, Nota):
                d.tomador_nome = r.cliente_nome or d.tomador_nome
            else:
                d.pagador_nome = r.cliente_nome or d.pagador_nome


def _repetidos(documentos: list[Doc]) -> None:
    vistos: dict[tuple, Doc] = {}
    for d in sorted(documentos, key=lambda d: d.ocr):  # a versão com texto vale mais que a escaneada
        if isinstance(d, Nota):
            ch = ("nota", d.chave_acesso) if d.chave_acesso else ("nota", d.tipo, numero(d), _raiz(d.prestador_documento)) if d.numero and d.prestador_documento else None
        elif d.categoria == "Comprovante":
            # Sem o ID: dois PIX iguais no mesmo dia são pagamentos diferentes
            ch = ("pgto", d.id_transacao or d.autenticacao) if (d.id_transacao or d.autenticacao) else None
        elif d.linha_digitavel and d.categoria in ("Boleto", "Guia"):
            ch = ("linha", d.linha_digitavel, d.data_vencimento, d.valor)
        elif d.tipo == "Compra Mercado Livre" and d.numero and d.valor:
            ch = ("ml", d.valor, d.referencia) if any("centavos" in p for p in d.problemas) else ("ml", d.numero)
        else:
            ch = None
        if ch is None:
            continue
        if ch in vistos:
            d.duplicado_de = f"{vistos[ch].arquivo} (pág. {vistos[ch].pagina})"
        else:
            vistos[ch] = d


def _agrupar_invoices(documentos: list[Doc]) -> None:
    """Invoice + recibo + ficha interna com o mesmo número são uma compra só."""
    ordem = ["Invoice", "Fatura", "Fatura (pedido de pagamento)", "Recibo", "Ficha interna (resumo de recibo)"]
    grupos: dict[str, list[Documento]] = {}
    for d in documentos:
        if isinstance(d, Documento) and d.categoria == "Invoice" and d.numero and not d.duplicado_de:
            grupos.setdefault(d.numero, []).append(d)
    for grupo in grupos.values():
        grupo.sort(key=lambda d: ordem.index(d.tipo) if d.tipo in ordem else 9)
        principal = grupo[0]
        for outro in grupo[1:]:
            if outro.valor is not None and principal.valor is not None and (outro.valor, outro.moeda) != (principal.valor, principal.moeda):
                principal.problemas.append(f"valor diferente em {outro.arquivo}: {outro.moeda} {br(outro.valor)}")
                continue
            outro.duplicado_de = f"{principal.arquivo} (pág. {principal.pagina})"
            principal.vinculos.append(f"{outro.tipo}: {outro.arquivo}")
            for c in ("data_pagamento", "valor_pago", "valor_brl", "forma_pagamento", "autenticacao", "data_emissao"):
                if getattr(principal, c) is None:
                    setattr(principal, c, getattr(outro, c))


_GERA_PAGAMENTO = {"Nota de débito", "Fatura de locação", "Nota de honorários", "Notificação de débito", "RPA (autônomo)", "Recibo",
                   "Recibo de folha", "Relatório de faturamento"}


def _montar_titulos(r: Resultado, unicos: list[Doc]) -> None:
    boletos = [d for d in unicos if isinstance(d, Documento) and d.categoria == "Boleto"]
    origens = [d for d in unicos if isinstance(d, Nota) or (d.categoria == "Outro" and d.tipo in _GERA_PAGAMENTO)]
    usados: dict[int, list[Titulo]] = {}

    for b in boletos:
        achados = sorted(((p, i, c) for i, o in enumerate(origens) if (pc := _boleto_da_nota(b, o)) for p, c in [pc]), key=lambda x: (-x[0], x[1]))
        o, como = (origens[achados[0][1]], achados[0][2]) if achados else (None, "")
        t = Titulo(o, b, b.valor, b.data_vencimento, _parcela(b, o), criterio_boleto=como)
        if o is not None:
            usados.setdefault(id(o), []).append(t)
            for _, i, _ in achados[1:]:  # nota de honorários + NFS-e do mesmo boleto: uma cobrança só
                if origens[i].arquivo == b.arquivo and a_pagar(origens[i]) == b.valor:
                    usados.setdefault(id(origens[i]), []).append(t)
                    origens[i].vinculos.append(f"mesma cobrança de {rotulo(o)}")
                    r.de.setdefault(id(origens[i]), []).append(t)
        r.titulos.append(t)

    for o in origens:
        if id(o) in usados:
            _faltam_parcelas(o, usados[id(o)], r)
            continue
        if isinstance(o, Nota) and len(o.duplicatas) > 0:
            for num, venc, valor in o.duplicatas:
                r.titulos.append(Titulo(o, None, valor, venc, num))
        else:
            r.titulos.append(Titulo(o, None, a_pagar(o), o.data_vencimento))
    for d in unicos:
        if isinstance(d, Documento) and (d.categoria in ("Guia", "Invoice") or (d.categoria == "Outro" and d.tipo in _COMPRAS)):
            t = Titulo(d, None, d.valor, d.data_vencimento)
            if d.categoria == "Invoice" and d.data_pagamento:
                t.data_pagamento, t.criterio = d.data_pagamento, "recibo do fornecedor"
                t.valor_pago = d.valor_brl if d.moeda != "BRL" else d.valor_pago
            r.titulos.append(t)


_COMPRAS = {"Compra Mercado Livre", "Recibo dos Correios", "Pedido iFood"}


def _faltam_parcelas(o: Doc, titulos: list[Titulo], r: Resultado) -> None:
    """Nota parcelada em que só parte dos boletos veio na pasta: lista também as outras duplicatas."""
    if not isinstance(o, Nota) or len(o.duplicatas) < 2:
        return
    cobertos = {(t.vencimento, t.valor) for t in titulos}
    for num, venc, valor in o.duplicatas:
        if (venc, valor) not in cobertos:
            r.titulos.append(Titulo(o, None, valor, venc, num))


def _numeros(s: str | None) -> list[str]:
    return [re.sub(r"^0+", "", x) for x in re.findall(r"\d+", s or "") if len(re.sub(r"^0+", "", x)) >= 2]


def _boleto_da_nota(b: Documento, o: Doc) -> tuple[int, str] | None:
    """(força, explicação) se o boleto cobra este documento."""
    doc = mesmo_documento(b.emitente_documento, emitente(o)[1])
    nome = mesmo_nome(b.emitente_nome, emitente(o)[0])
    arquivo = b.arquivo == o.arquivo
    num = bool(numero(o)) and numero(o) in _numeros(b.numero)
    valor = b.valor is not None and (a_pagar(o) == b.valor or (isinstance(o, Nota) and any(v == b.valor for _, _, v in o.duplicatas)))
    if b.tipo == "Fatura de cartão" or not (doc or nome or (arquivo and valor)):
        return None
    if b.tipo == "Conta de consumo" and not arquivo:
        return None  # conta mensal: várias iguais do mesmo fornecedor
    if num and (doc or nome):
        return 90 + 5 * valor + 4 * isinstance(o, Nota), "número da nota no boleto + " + ("CNPJ" if doc else "nome") + (" + valor" if valor else "")
    if valor and (doc or nome):
        return 70 + 10 * arquivo + 4 * isinstance(o, Nota), ("CNPJ" if doc else "nome") + " + valor" + (" + mesmo arquivo" if arquivo else "")
    if arquivo and valor:
        return 60, "valor + mesmo arquivo"
    return None


def _parcela(b: Documento, o: Doc | None) -> str:
    """'160629 - 5' -> '5'; '141891/02' -> '02'."""
    m = re.search(r"\d{3,}\s*[-/ ]\s*(\d{1,3})$", b.numero or "")
    if m:
        return m.group(1)
    if isinstance(o, Nota):
        return next((num for num, venc, v in o.duplicatas if v == b.valor and venc == b.data_vencimento), "")
    return ""


# ------------------------------------------------------------------ comprovantes
def _pagamentos(r: Resultado, comprovantes: list[Documento]) -> None:
    abertos = [t for t in r.titulos if not (isinstance(t.origem, Documento) and t.origem.categoria == "Invoice")]
    pares = []
    for i, c in enumerate(comprovantes):
        for j, t in enumerate(abertos):
            if (pc := _paga(c, t)) is not None:
                dias = abs((como_data(c.data_pagamento) - v).days) if (v := como_data(t.vencimento)) and como_data(c.data_pagamento) else 99
                pares.append((-pc[0], dias, i, j, pc[1]))
    usados_c: set[int] = set()
    for forca, _, i, j, como in sorted(pares):
        c, t = comprovantes[i], abertos[j]
        if i in usados_c or t.comprovante:
            continue
        usados_c.add(i)
        _quitar(r, t, c, como, c.valor_pago)
        if c.valor_pago is not None and t.valor is not None and c.valor_pago != t.valor:
            _diferenca(t, c)

    # Um pagamento só para várias notas do mesmo fornecedor
    for i, c in enumerate(comprovantes):
        if i in usados_c or c.valor_pago is None:
            continue
        do_fornecedor = [t for t in abertos if not t.comprovante and t.valor and (
            mesmo_documento(c.emitente_documento, emitente(t.doc)[1]) or (t.boleto and mesmo_documento(c.emitente_documento, t.boleto.emitente_documento)))]
        achados = []
        for n in (2, 3, 4):
            for grupo in combinations(do_fornecedor[:14], n):
                for base, valores in (("líquido", [t.valor for t in grupo]), ("bruto", [_bruto(t) for t in grupo])):
                    if sum(valores) == c.valor_pago and not any(g == grupo for g, _, _ in achados):
                        achados.append((grupo, base, valores))
            if achados:
                break
        if len(achados) == 1:
            grupo, base, valores = achados[0]
            for t, v in zip(grupo, valores):
                _quitar(r, t, c, f"CNPJ + soma de {len(grupo)} documentos = valor pago ({br(c.valor_pago)})", v)
                if base == "bruto" and v != t.valor:
                    t.avisos.append(f"pago pelo valor bruto ({br(v)}); o líquido com retenções é {br(t.valor)}")


def _bruto(t: Titulo) -> Decimal:
    return t.origem.valor_bruto if isinstance(t.origem, Nota) and t.origem.valor_bruto and not t.boleto and t.valor == t.origem.valor_liquido else t.valor


def _paga(c: Documento, t: Titulo) -> tuple[int, str] | None:
    if t.boleto and c.linha_digitavel and c.linha_digitavel == t.boleto.linha_digitavel:
        if t.boleto.valor is not None and not c.linha_digitavel.endswith("0" * 14):
            return 100, "linha digitável"
        return (100, "linha digitável + valor") if c.valor == t.valor else None
    if isinstance(t.origem, Documento) and t.origem.linha_digitavel and c.linha_digitavel == t.origem.linha_digitavel:
        return 100, "código de barras"
    if c.linha_digitavel and t.boleto and t.boleto.linha_digitavel:
        return None  # os dois têm linha digitável e são diferentes
    pago = {c.valor, c.valor_pago} - {None}
    valor, bruto = t.valor in pago, _bruto(t) in pago
    doc = any(mesmo_documento(c.emitente_documento, x) for x in (emitente(t.doc)[1], t.boleto and t.boleto.emitente_documento))
    nome = any(mesmo_nome(c.emitente_nome, x) for x in (emitente(t.doc)[0], t.boleto and t.boleto.emitente_nome))
    num = bool(numero(t.doc)) and len(numero(t.doc)) >= 2 and numero(t.doc) in _numeros(c.referencia)
    if (valor or bruto) and (doc or nome or num):
        como = " + ".join(x for x, ok in (("CNPJ/CPF", doc), ("nome", nome and not doc), ("número citado no pagamento", num), ("valor", valor), ("valor bruto", bruto and not valor)) if ok)
        return 60 + 15 * doc + 15 * num + 5 * nome + 10 * valor, como
    if num and (doc or nome) and t.valor:  # mesmo número e fornecedor, valor diferente (juros, desconto, erro)
        dif = abs(next(iter(pago), Decimal(0)) - t.valor)
        if dif <= t.valor * Decimal("0.15"):
            return 50, "número citado no pagamento + " + ("CNPJ/CPF" if doc else "nome") + ", com valor diferente"
    return None


def _quitar(r: Resultado, t: Titulo, c: Documento, como: str, valor: Decimal | None) -> None:
    t.comprovante, t.criterio, t.data_pagamento, t.valor_pago = c, como, c.data_pagamento, valor
    t.juros, t.desconto = c.acrescimo or Decimal(0), c.desconto or Decimal(0)
    r.pagos.setdefault(id(c), []).append(t)


def _diferenca(t: Titulo, c: Documento) -> None:
    dif = c.valor_pago - t.valor
    if t.juros - t.desconto == dif:
        return
    if _bruto(t) == c.valor_pago:
        t.avisos.append(f"pago pelo valor bruto ({br(c.valor_pago)}); o líquido com retenções é {br(t.valor)}")
    elif dif > 0:
        t.juros = dif
        t.avisos.append(f"pago {br(dif)} a mais que o título; tratado como juros/multa")
    else:
        t.desconto = -dif
        t.avisos.append(f"pago {br(-dif)} a menos que o título; tratado como desconto")


# ------------------------------------------------------------------ cartão
# Nome que aparece na fatura x nome do fornecedor no documento
_APELIDOS = [(r"MERCADOLIVRE|MERCADO ?PAGO|^MP ?\*", None), (r"^AMAZON|^AWS", "AMAZON AWS WEB SERVICES"), (r"^GOOGLE", "GOOGLE CLOUD WORKSPACE"),
             (r"DLKNET|CORREIOS|^AC ", "CORREIOS"), (r"^IFD|IFOOD", "IFOOD TORTA")]


def _nome_no_cartao(l: Lancamento, d: Doc) -> int:
    """2 = o nome bate; 1 = compra por marketplace, que não mostra o vendedor; 0 = não bate."""
    desc = normalizar(l.descricao)
    nome = normalizar(emitente(d)[0] or "")
    for padrao, apelido in _APELIDOS:
        if re.search(padrao, desc):
            if apelido is None:
                vendedor = re.split(r"[*]", desc)[-1].strip()[:7]
                return 2 if len(vendedor) > 3 and vendedor in nome.replace(" ", "") else 1
            if _palavras(nome) & _palavras(apelido):
                return 2
    juntos = re.sub(r"[^A-Z0-9]", "", nome)
    for p in re.findall(r"[A-Z0-9]{4,}", desc):
        if p not in _VAZIAS and (p in juntos or (len(p) >= 6 and p[:6] in juntos)):
            return 2
    return 0


def parcelas(l: Lancamento) -> tuple[int, int] | None:
    """'LOJA*Compra01/03' -> (1, 3)"""
    m = re.search(r"(\d{2})/(\d{2})$", l.descricao)
    return (int(m.group(1)), int(m.group(2))) if m and 1 < int(m.group(2)) <= 24 and int(m.group(1)) <= int(m.group(2)) else None


def _valores_no_cartao(l: Lancamento, d: Doc) -> bool:
    moeda, valor = ("BRL", d.valor_bruto) if isinstance(d, Nota) else (d.moeda, d.valor)
    if valor is None:
        return False
    if l.moeda == moeda and l.valor_origem is not None:
        return l.valor_origem == valor
    if moeda == "BRL":
        if (p := parcelas(l)) and _nome_no_cartao(l, d) == 2 and valor <= l.valor * p[1] <= valor * Decimal("1.2"):
            return True  # parcelado no cartão, às vezes com juros
        if l.valor_origem is None and l.valor == valor:
            return True
        # comprovante do Mercado Livre em que o OCR não leu os centavos
        return isinstance(d, Documento) and any("centavos" in p for p in d.problemas) and valor <= l.valor < valor + 1
    return (moeda == "USD" and l.valor_usd == valor) or (d.valor_brl is not None and l.valor == d.valor_brl)


def _data_no_cartao(l: Lancamento, d: Doc) -> int | None:
    """Dias entre a compra no cartão e o documento; None = longe demais."""
    compra = como_data(l.data)
    doc = como_data((d.data_pagamento if isinstance(d, Documento) else None) or d.data_emissao)
    if doc is None and isinstance(d, Documento) and (m := re.search(r"em (\d{1,2}) de (\w+)", d.referencia or "")):
        meses = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]
        mes = normalizar(m.group(2))
        doc = date(compra.year, meses.index(mes) + 1, int(m.group(1))) if compra and mes in meses else None
    if compra is None:
        return None
    if doc is None:
        return 6
    dias = (doc - compra).days  # a nota costuma sair no dia da compra ou depois
    return abs(dias) if -7 <= dias <= 12 else None


def _cartao(r: Resultado, unicos: list[Doc]) -> None:
    linhas = [(f, l) for f in unicos if isinstance(f, Documento) for l in f.lancamentos]
    titulos = {}
    for t in r.titulos:
        if not t.comprovante and not t.boleto and t.origem is not None:
            titulos.setdefault(id(t.origem), []).append(t)
    docs = [ts[0].origem for ts in titulos.values()]
    pares = []
    for i, (_, l) in enumerate(linhas):
        if l.secao not in ("Nacional", "Internacional") or l.valor <= 0:
            continue
        for j, d in enumerate(docs):
            if _valores_no_cartao(l, d) and (dias := _data_no_cartao(l, d)) is not None:
                nome = _nome_no_cartao(l, d)
                if nome:
                    pares.append((-nome, dias, i, j))
                elif dias <= 3 and l.valor % 10 and sum(x.valor == l.valor for _, x in linhas) == 1 and sum(_valores_no_cartao(l, x) for x in docs) == 1:
                    pares.append((0, dias, i, j))  # nome fantasia na fatura: só vale se o valor for único nos dois lados
    achado: dict[int, tuple[int, str]] = {}
    usados: set[int] = set()
    for nome, dias, i, j in sorted(pares):
        if i in achado or j in usados:
            continue
        como = "valor + data" + {-2: " + nome", -1: " + compra em marketplace (a fatura não mostra o vendedor)", 0: " (o nome na fatura é outro)"}[nome]
        achado[i] = (j, como)
        usados.add(j)
    for i, (f, l) in enumerate(linhas):
        if i not in achado:
            r.lancamentos.append((f, l, None, ""))
            continue
        d, como = docs[achado[i][0]], achado[i][1]
        r.lancamentos.append((f, l, d, como))
        for t in titulos[id(d)]:
            t.lancamento, t.data_pagamento, t.criterio = l, l.data, "fatura do cartão: " + como
            t.valor_pago = l.valor if len(titulos[id(d)]) == 1 else t.valor
            if "o nome na fatura é outro" in como:
                t.avisos.append(f"na fatura do cartão aparece como '{l.descricao}': confirmar que é a mesma compra")
            if p := parcelas(l):
                t.avisos.append(f"parcelado no cartão: parcela {p[0]} de {p[1]}, total {br(l.valor * p[1])}")
