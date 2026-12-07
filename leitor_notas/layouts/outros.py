"""
Demais papéis que os clientes mandam: nota de débito, fatura de locação, recibo, RPA, folha,
relatórios, comprovantes de compra. Cada tipo é uma linha da tabela: como reconhecer e onde
estão número, valor e datas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..modelo import Documento
from ..pdf_celulas import PaginaCelulas, normalizar
from ..texto import DATA, VALOR, data, dinheiro, documentos, formatar_doc, primeiro

NOME = "Outros"
V = rf"(?:R\$)?\s*({VALOR})"


@dataclass
class Tipo:
    nome: str
    reconhece: str  # regex no texto normalizado (sem acento, maiúsculo)
    numero: tuple[str, ...] = ()
    valor: tuple[str, ...] = ()
    emissao: tuple[str, ...] = ()
    vencimento: tuple[str, ...] = (rf"Vencimento\D{{0,40}}({DATA})",)
    emitente: tuple[str, ...] = ()
    a_pagar: bool = True  # documento que gera pagamento (entra no cruzamento das baixas)


TIPOS = [
    Tipo("Nota de débito", r"^\W*NOTA DE DEBITO", (r"Nota de D[ée]bito\s*n\S*\s*(\d+)",), (rf"VALOR DA NOTA\s*=\s*{V}",),
         (rf"Emiss[ãa]o\s*({DATA})",), emitente=(r"^Nome/Raz[ãa]o Social:\s*(.+)$",)),
    Tipo("Fatura de locação", r"NOTA\s*/\s*FATURA DE LOCACAO|FATURA DE LOCACAO", (r"LOCA[ÇC][ÃA]O N\S*\s*(\d+)",),
         (rf"Valor Total\s*{V}", rf"Valor do\s*{V}"), (rf"Emiss[ãa]o:\s*({DATA})",),
         emitente=(r"recebi\(emos\) da empresa\s+(.+)$", r"^(.+? LTDA\.?)\s+Presta")),
    Tipo("Nota de honorários", r"NOTA DE HONORARIOS", (r"Profissionais N\S*\s*([\d/]+)",), (rf"Total a Pagar\s*{V}",),
         (rf"Data de Emiss[ãa]o:\s*({DATA})",), emitente=(r"Atenciosamente,\n[^\n]+\n(.+)$",)),
    Tipo("Notificação de débito", r"NOTIFICACAO DE DEBITO", (r"D[ée]bito n\S*\s*([\d/]+)",), (rf"Valor Total[^\n]*\n\s*{V}",),
         (r"Campinas, \S+ (\d{1,2} de \w+ de \d{4})",), (rf"Vencimento[^\n]*\n[^\n]*?({DATA})",), emitente=(r"\A\s*(.+)$",)),
    Tipo("RPA (autônomo)", r"RECIBO DE PAGAMENTO A AUTONOMO", (r"N\S{0,2}\s*(\d{3}/\d{4})",),
         (rf"L[ÍI]QUIDO GARANTIDO\s*{V}", rf"VALOR L[ÍI]QUIDO\D{{0,40}}{V}"), (rf"Emitido em\s*({DATA})",),
         emitente=(r"CHAVE PIX\s*\n(.+?)\s+\d{3}\.\d{3}", r"^NOME[^\n]*\n(.+?)(?:\s+\d{3}\.\d{3}.*)?$")),
    Tipo("Recibo de folha", r"FOLHA MENSAL.*SALARIO BASE|RECIBO DE PAGAMENTO DE SALARIO", (),
         (rf"Valor L[íi]quido\s*{V}",), (), (), emitente=(r"^\d+ ([A-ZÀ-Ú][\wÀ-ú]+(?: [\wÀ-ú]+)+) \d{6}",)),
    Tipo("Recibo", r"\bRECIBO\b.*(?:RECEBEU|RECEBI|RECEBEMOS)", (), (rf"import[âa]ncia de\s*{V}", rf"R\$\s*({VALOR})"),
         (r"(\d{1,2} de \w+ de \d{4})",), (rf"vencimento em\s*({DATA})",), emitente=(r"\A\s*(.+)$",)),
    Tipo("Relatório de faturamento", r"RELATORIO DE (?:CONFERENCIA DO )?FATURAMENTO", (),
         (rf"Total Cliente[^\n]*?{V}", rf"Total geral para faturamento\s*{V}"), (rf"Data de Faturamento:\s*({DATA})", rf"Gerado em\s*:\s*({DATA})"), (), a_pagar=False),
    Tipo("Compra Mercado Livre", r"DETALHE DA COMPRA", (r"\b(2000\d{12})\b",), (), (r"(\d{1,2} de [a-zç]+) \S 2000",), ()),
    Tipo("Recibo dos Correios", r"CORREIOS.*TELEGRAFOS|SERV\S* POSTAIS", (r"T\w*quete\W+(\d{8,})",),
         (rf"CREDITO\(R\$\):\s*({VALOR})", rf"ATENDIMENTO\(R\$\)\s*({VALOR})"), (rf"Movime\w+\W+({DATA})",), ()),
    Tipo("Pedido iFood", r"\bI ?FOOD\b.*(?:PEDIDO|ENTREGA)", (), (rf"iFood:\s*-?R?\$?\s*({VALOR})", rf"total do\D{{0,12}}({VALOR})"), (rf"Data:\s*({DATA})",), ()),
    Tipo("Log de assinatura digital", r"LOG GERADO EM .*(?:ASSINATURAS|DOCUMENTO NUMERO)", a_pagar=False, vencimento=()),
]


ANEXOS = {t.nome for t in TIPOS if not t.a_pagar}


def _tipo(texto: str) -> Tipo | None:
    t = normalizar(texto)
    return next((x for x in TIPOS if re.search(x.reconhece, t)), None)


def reconhece(pagina: PaginaCelulas) -> bool:
    return _tipo(pagina.texto) is not None


def ler(pagina: PaginaCelulas, arquivo: str) -> Documento:
    texto = pagina.texto
    tipo = _tipo(texto)
    d = Documento(arquivo=arquivo, categoria="Outro", tipo=tipo.nome, layout=tipo.nome)
    d.numero = primeiro(texto, *tipo.numero) if tipo.numero else None
    d.valor = dinheiro(primeiro(texto, *tipo.valor)) if tipo.valor else None
    d.data_emissao = data(primeiro(texto, *tipo.emissao)) if tipo.emissao else None
    d.data_vencimento = data(primeiro(texto, *tipo.vencimento)) if tipo.vencimento else None
    docs = documentos(texto)
    if tipo.emitente:
        d.emitente_nome = primeiro(texto, *tipo.emitente)
    extra = {"Recibo de folha": _folha, "Compra Mercado Livre": _mercado_livre}.get(tipo.nome)
    if extra:
        extra(texto, d, docs)
    else:
        d.emitente_documento, d.pagador_documento = _quem(texto, docs, tipo.nome)
    if tipo.nome == "Nota de débito":
        d.pagador_nome = (re.findall(r"^Nome/Raz[ãa]o Social:\s*(.+)$", texto, re.M) + [None, None])[1]
    if tipo.nome == "RPA (autônomo)":
        d.data_pagamento = data(primeiro(texto, rf"({DATA}) \[ANEXAR", rf"DATA DO PAGAMENTO[^\d]*({DATA})"))
        partes = [("bruto", rf"gross-up\)[^\n]*R\$ ({VALOR})\s*$"), ("INSS", rf"INSS[^\n]*R\$ ({VALOR})\s*$"), ("ISS", rf"ISS retido[^\n]*R\$ ({VALOR})\s*$")]
        d.descricao = " · ".join(f"{k} {v}" for k, p in partes if (v := primeiro(texto, p))) or None
    if tipo.nome == "Relatório de faturamento":
        d.emitente_documento = d.pagador_documento = None  # só traz o CNPJ do cliente e o CPF de funcionários
    if tipo.nome == "Recibo dos Correios":
        d.emitente_nome, d.pagador_documento = "Correios", None
        d.data_emissao = d.data_emissao or data(texto)
        valores = [dinheiro(v) for v in re.findall(VALOR, texto)]
        if d.valor is None and valores and valores.count(max(valores, key=valores.count)) > 1:
            d.valor = max(valores, key=valores.count)  # o total se repete no recibo
    if tipo.nome == "Pedido iFood":
        d.emitente_nome = primeiro(texto, r"\Ai ?Food\s*\n(.+)$") or "iFood"
    if tipo.valor and d.valor is None:
        d.problemas.append("valor não encontrado")
    return d


def _quem(texto: str, docs: list[str], tipo: str) -> tuple[str | None, str | None]:
    """(emitente, pagador). Nesses papéis quem emite costuma vir primeiro; a exceção é quando o
    cliente está no cabeçalho (nota de honorários) ou é a fonte pagadora (RPA)."""
    if not docs:
        return None, None
    if tipo in ("Nota de honorários", "RPA (autônomo)") and len(docs) > 1:
        docs = [docs[1], docs[0]]
    return formatar_doc(docs[0]), formatar_doc(docs[1]) if len(docs) > 1 else None


def _folha(texto: str, d: Documento, docs: list[str]) -> None:
    d.pagador_documento = formatar_doc(docs[0]) if docs else None
    d.pagador_nome = primeiro(texto, r"^(.+)\nCNPJ:")
    d.competencia = primeiro(texto, r"Mensalista\s+(\w+ de \d{4})", r"((?:Janeiro|Fevereiro|Março|Abril|Maio|Junho|Julho|Agosto|Setembro|Outubro|Novembro|Dezembro) de \d{4})")
    d.descricao = primeiro(texto, r"^(.+?)\s+Admiss[ãa]o:")


def _mercado_livre(texto: str, d: Documento, docs: list[str]) -> None:
    d.emitente_nome = "Mercado Livre"
    linhas = texto.splitlines()
    i = next((k for k, l in enumerate(linhas) if "Detalhe da compra" in l), 0)
    if i + 1 < len(linhas):
        d.descricao = re.split(r"\s+\d{1,2} de [a-zç]+ ", linhas[i + 1])[0]
    quando = primeiro(texto, r"(\d{1,2} de [a-zç]+) \S 2000")
    d.referencia = f"compra em {quando} (a tela não mostra o ano)" if quando else None
    d.forma_pagamento = primeiro(texto, r"((?:Mastercard|Visa|Elo) \d{4})")
    d.valor = _preco_ml(primeiro(texto, r"Total\D*?\S{1,2}x\s*R\$\s*(\S+)"))
    if d.valor is None and (m := re.search(r"Total\D*?\S{1,2}x\s*R\$\s*([\d.]+)\D", texto)):
        d.valor = dinheiro(m.group(1) + ",00")
        d.problemas.append("os centavos não ficaram legíveis na imagem")
    if d.valor is None:
        d.problemas.append("valor não encontrado")


def _preco_ml(s: str | None):
    """O site imprime os centavos pequenos e sem vírgula: 'R$ 10.27901' = 10.279,01; 'R$ 420' = 420,00."""
    s = s or ""
    if m := re.fullmatch(r"(\d{1,3}(?:\.\d{3})+)(\d{2})?", s) or re.fullmatch(r"(\d{2,3})(\d{2})", s):
        return dinheiro(f"{m.group(1)},{m.group(2) or '00'}")
    if re.fullmatch(r"\d{1,3}", s):
        return dinheiro(s + ",00")
    return dinheiro(s)
