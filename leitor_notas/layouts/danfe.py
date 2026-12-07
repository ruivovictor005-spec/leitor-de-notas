"""
Leitor do DANFE (NF-e modelo 55).

O DANFE não tem um gerador único: cada sistema emissor desenha o seu. O que é fixo
(Manual de Orientação do Contribuinte, Anexo II) são os quadros e os nomes dos campos.
Por isso o leitor procura os campos pelo rótulo — aceitando as variações de escrita mais
comuns — e não por posição fixa na página.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ..modelo import Nota
from ..pdf_celulas import PaginaCelulas, normalizar
from ..validacao import cnpj_valido, dv_chave_nfe, so_digitos

NOME = "DANFE (NF-e)"
TOLERANCIA = Decimal("0.01")

# Variações de rótulo vistas em diferentes emissores (o primeiro encontrado vence)
ROTULOS = {
    "natureza": ["NATUREZA DA OPERAÇÃO", "NATUREZA DE OPERAÇÃO"],
    "cnpj": ["CNPJ / CPF", "CNPJ/CPF", "CNPJ"],
    "nome": ["NOME / RAZÃO SOCIAL", "NOME/RAZÃO SOCIAL", "RAZÃO SOCIAL"],
    "emissao": ["DATA DA EMISSÃO", "DATA DE EMISSÃO", "DT. EMISSÃO", "DATA EMISSÃO"],
    "v_icms": ["VALOR DO ICMS", "V. ICMS", "VALOR ICMS"],
    "v_st": ["VALOR DO ICMS ST", "VALOR DO ICMS SUBSTITUIÇÃO", "V. ICMS ST", "VALOR ICMS ST", "VALOR DO ICMS SUBST."],
    "v_prod": ["VALOR TOTAL DOS PRODUTOS", "V. TOTAL PRODUTOS", "VALOR TOTAL PRODUTOS", "V. TOTAL DOS PRODUTOS"],
    "v_frete": ["VALOR DO FRETE", "V. FRETE", "VALOR FRETE"],
    "v_seg": ["VALOR DO SEGURO", "V. SEGURO", "VALOR SEGURO"],
    "v_desc": ["DESCONTO", "VALOR DO DESCONTO", "V. DESCONTO"],
    "v_outro": ["OUTRAS DESPESAS ACESSÓRIAS", "OUTRAS DESP. ACESS.", "OUTRAS DESP. ACESSÓRIAS", "OUTRAS DESPESAS", "V. OUTRAS DESP."],
    "v_ipi": ["VALOR DO IPI", "V. IPI", "VALOR TOTAL DO IPI", "VALOR IPI", "VALOR TOTAL IPI"],
    "v_nf": ["VALOR TOTAL DA NOTA", "V. TOTAL DA NOTA", "VALOR TOTAL DA NF-E", "VALOR TOTAL NOTA"],
    "fat_orig": ["VALOR ORIGINAL"],
    "fat_desc": ["VALOR DO DESCONTO", "DESCONTO"],
    "fat_liq": ["VALOR LÍQUIDO"],
}

SECOES = {
    "dest": ["DESTINATÁRIO / REMETENTE", "DESTINATÁRIO/REMETENTE", "DESTINATÁRIO"],
    "fatura": ["FATURA / DUPLICATAS", "FATURA/DUPLICATAS", "FATURA / DUPLICATA", "DUPLICATAS", "FATURAS", "FATURA", "DUPLICATA", "COBRANÇA"],
    "imposto": ["CÁLCULO DO IMPOSTO", "CALCULO DO IMPOSTO"],
    "transp": ["TRANSPORTADOR / VOLUMES TRANSPORTADOS", "TRANSPORTADOR/VOLUME TRANSPORTADO", "TRANSPORTADOR / VOLUMES", "TRANSPORTADOR"],
    "produtos": ["DADOS DO PRODUTO / SERVIÇO", "DADOS DOS PRODUTOS / SERVIÇOS", "DADOS DOS PRODUTOS", "DADOS DO PRODUTO", "ITENS DA NOTA FISCAL"],
}

DINHEIRO = r"(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}(?!\d)"
DATA = r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?!\d)"  # 16/08/2018, 16-08-2018, 16.08.2018, 5/9/2026, 18/09/26


def _data(s: str | None) -> str | None:
    m = re.search(DATA, s or "")
    return f"{int(m[1]):02d}/{int(m[2]):02d}/{'20' + m[3] if len(m[3]) == 2 else m[3]}" if m else None


def reconhece(pagina: PaginaCelulas) -> bool:
    t = normalizar(pagina.texto)
    # Não exigir "Documento Auxiliar da Nota Fiscal Eletrônica" contíguo: o nome do emitente
    # quebra no meio. Chave de 44 dígitos do modelo 55 + quadros obrigatórios bastam.
    if "DANFSE" in t or "NFCOM" in t or "IMPOSTO E CONTRIBUICAO SOBRE BENS" in t:
        return False
    return ("DANFE" in t or "DOCUMENTO AUXILIAR" in t) and "NATUREZA D" in t and (
        "TOTAL DA N" in t or "NOTA FISCAL ELETRONICA" in t)


def _dinheiro(s: str | None) -> Decimal | None:
    m = re.search(DINHEIRO, s or "")
    if not m:
        return None
    try:
        return Decimal(m.group(0).replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _z(v: Decimal | None) -> Decimal:
    return v if v is not None else Decimal("0")


def _duplicatas(palavras: list[dict]) -> list[tuple[str, str, Decimal]]:
    """Monta as parcelas pela posição: para cada vencimento, o valor fica à direita na
    mesma linha ("001 25/09/2018 2.890,00") ou logo abaixo na mesma coluna
    ("Núm. 001 / Venc. 25/09/2018 / Valor 2.890,00"); o número, à esquerda ou acima."""
    datas = [w for w in palavras if re.fullmatch(DATA, w["text"])]
    valores = [w for w in palavras if re.fullmatch(DINHEIRO, w["text"].replace("R$", ""))]
    numeros = [w for w in palavras if re.search(r"\d", w["text"]) and w not in datas and w not in valores]
    usados: set[int] = set()

    def mais_proximo(d, cands, lado):
        melhor, dist = None, 1e9
        for c in cands:
            if id(c) in usados:
                continue
            mesma_linha = abs(c["top"] - d["top"]) < 2.5
            mesma_coluna = abs(c["x0"] - d["x0"]) < 45 or (c["x0"] < d["x1"] and c["x1"] > d["x0"])
            if lado == "depois":
                if mesma_linha and c["x0"] >= d["x1"] - 1 and c["x0"] - d["x1"] < 80:
                    dd = c["x0"] - d["x1"]
                elif mesma_coluna and 0 < c["top"] - d["top"] < 16:
                    dd = 100 + c["top"] - d["top"]
                else:
                    continue
            else:
                if mesma_linha and c["x1"] <= d["x0"] + 1 and d["x0"] - c["x1"] < 60:
                    dd = d["x0"] - c["x1"]
                elif mesma_coluna and 0 < d["top"] - c["top"] < 16:
                    dd = 100 + d["top"] - c["top"]
                else:
                    continue
            if dd < dist:
                melhor, dist = c, dd
        return melhor

    parcelas = []
    for d in sorted(datas, key=lambda w: (round(w["top"], 0), w["x0"])):
        v = mais_proximo(d, valores, "depois")
        if v is None:
            continue
        usados.add(id(v))
        num = mais_proximo(d, numeros, "antes")
        if num is not None:
            usados.add(id(num))
        parcelas.append((num["text"] if num else "", _data(d["text"]), _dinheiro(v["text"])))
    return parcelas


def _configurar_rotulos(pagina: PaginaCelulas) -> None:
    """No DANFE os rótulos são a fonte MENOR da página (não necessariamente negrito).
    Medimos o tamanho pelo rótulo 'NATUREZA DA OPERAÇÃO', que todo DANFE tem."""
    ref = [w for w in pagina.palavras if normalizar(w["text"]) == "NATUREZA"]
    tam = min((w["size"] for w in ref), default=6.0)

    def eh_rotulo(w):
        t = w["text"]
        texto_de_rotulo = re.search(r"[A-Za-zÀ-ú]", t) or re.fullmatch(r"[/\-–().:%]+", t)  # "/" de "CNPJ / CPF"
        return w["size"] <= tam + 1.5 and bool(texto_de_rotulo) and not re.search(r"\d{2}", t)

    # Marca d'água ("SEM VALOR FISCAL", "CANCELADA") usa letras enormes: descarta
    pagina.palavras = [w for w in pagina.palavras if w["size"] < 20]
    pagina.definir_rotulos(eh_rotulo)


def _rotulo(pagina: PaginaCelulas, nome: str, a: float = -1, b: float = 1e9):
    if nome in SECOES:  # título de quadro: cada emissor usa um tamanho de letra
        for texto in SECOES[nome]:
            r = pagina.achar_frase(texto, a, b)
            if r is not None:
                return r
        return None
    for texto in ROTULOS[nome]:
        r = pagina.achar_rotulo(texto, a, b)
        if r is not None:
            return r
    return next((r for r in (pagina.achar_frase(t, a, b) for t in ROTULOS[nome]) if r), None)


def _valor(pagina: PaginaCelulas, nome: str, a: float = -1, b: float = 1e9, linhas: int | None = 1) -> str | None:
    r = _rotulo(pagina, nome, a, b)
    return None if r is None else pagina.valor_do_rotulo(r, linhas)


def _abaixo(pagina: PaginaCelulas, r, padrao: str, distancia: float = 22) -> str | None:
    """Primeira palavra no formato pedido logo abaixo do rótulo e na mesma coluna. Usado quando a
    célula não pôde ser delimitada (rótulos em alturas diferentes, colados no vizinho...)."""
    cands = [w for w in pagina.palavras if re.fullmatch(padrao, w["text"]) and -1 < w["top"] - r.top < distancia
             and w["x1"] > r.x0 - 3 and w["x0"] < r.x1 + 45 and w["top"] >= r.bottom - 2.5]
    if not cands:
        return None
    cands.sort(key=lambda w: (round(w["top"] - r.bottom, 0), abs((w["x0"] + w["x1"]) / 2 - (r.x0 + r.x1) / 2)))
    return cands[0]["text"]


DOC = r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}|\d{3}\.?\d{3}\.?\d{3}-?\d{2}"


def _campo(pagina: PaginaCelulas, nome: str, padrao: str, a: float = -1, b: float = 1e9) -> str | None:
    """Valor da célula; se ela não trouxer nada no formato, olha logo abaixo do rótulo."""
    v = _valor(pagina, nome, a, b)
    m = re.search(padrao, v or "")
    if m:
        return m.group(0)
    for t in ROTULOS[nome]:
        for r in (pagina.achar_rotulo(t, a, b), pagina.achar_frase(t, a, b)):
            achado = _abaixo(pagina, r, padrao) if r else None
            if achado:
                return achado
    return None


def _texto_abaixo(pagina: PaginaCelulas, nome: str, a: float = -1, b: float = 1e9) -> str | None:
    """Palavras seguidas (sem buraco entre elas) que começam logo abaixo do rótulo."""
    r = _rotulo(pagina, nome, a, b)
    if r is None:
        return None
    ws = [w for w in pagina.palavras if r.bottom - 1.5 <= w["top"] < r.bottom + 12 and w["x0"] >= r.x0 - 4]
    if not ws:
        return None
    y = min(w["top"] for w in ws)
    saida: list[dict] = []
    for w in sorted((w for w in ws if w["top"] - y < 2), key=lambda w: w["x0"]):
        if saida and w["x0"] - saida[-1]["x1"] > 8:
            break
        saida.append(w)
    return " ".join(w["text"] for w in saida) if saida and saida[0]["x0"] < r.x1 + 5 else None


def _chave(pagina: PaginaCelulas) -> str | None:
    """Chave de 44 dígitos. Entre os candidatos, fica o que passa no dígito verificador."""
    r_ch = pagina.achar_rotulo("CHAVE DE ACESSO")
    cands = [re.sub(r"\D", "", pagina.valor_do_rotulo(r_ch, 1))] if r_ch else []
    for m in re.finditer(r"(?<!\d)\d(?:[ .\-/]?\d){43}(?!\d)", pagina.texto):
        cands.append(re.sub(r"\D", "", m.group(0)))
    for linha in pagina._linhas():  # chave impressa em blocos, com outro texto na mesma linha
        blocos = [w["text"] for w in linha if re.fullmatch(r"\d{4}", w["text"])]
        if len(blocos) == 11:
            cands.append("".join(blocos))
    cands = [c for c in cands if len(c) == 44] or [c for c in cands if c]
    bons = [c for c in cands if len(c) == 44 and dv_chave_nfe(c[:43]) == int(c[43])]
    return (bons or cands or [None])[0]


def ler(pagina: PaginaCelulas, arquivo: str) -> Nota:
    n = Nota(arquivo=arquivo, layout=NOME, tipo="NF-e")
    _configurar_rotulos(pagina)
    texto = pagina.texto
    t1 = re.sub(r"\s+", " ", texto)

    # ---------------- Chave, número, série
    n.chave_acesso = _chave(pagina)
    ch = n.chave_acesso or ""
    ch_ok = len(ch) == 44 and dv_chave_nfe(ch[:43]) == int(ch[43]) and cnpj_valido(ch[6:20])

    m = re.search(r"N[º°o]\.?\s*:?\s*(\d{1,3}(?:\.\d{3}){1,2}|\d{1,9})(?!\d)", t1)
    n.numero = str(int(m.group(1).replace(".", ""))) if m else None
    m = re.search(r"S[ÉE]RIE\s*:?\s*(\d{1,3})(?!\d)", t1, re.I)
    n.serie = str(int(m.group(1))) if m else None

    # ---------------- Faixas verticais dos quadros
    r_nat = _rotulo(pagina, "natureza")
    r_dest = _rotulo(pagina, "dest")
    r_fat = _rotulo(pagina, "fatura", r_dest.bottom if r_dest else -1)
    r_imp = _rotulo(pagina, "imposto")
    r_transp = _rotulo(pagina, "transp")
    r_prod = _rotulo(pagina, "produtos")

    def topo(r, folga=4.0, padrao=1e9):
        return r.top - folga if r else padrao

    n.natureza_operacao = _valor(pagina, "natureza") or _texto_abaixo(pagina, "natureza")

    # Emitente: CNPJ na linha "INSCRIÇÃO ESTADUAL ... CNPJ" acima do destinatário;
    # o nome vem da frase obrigatória do canhoto.
    n.prestador_documento = _campo(pagina, "cnpj", DOC, topo(r_nat, 1, -1), topo(r_dest))
    if ch_ok and so_digitos(n.prestador_documento) != ch[6:20]:
        # O CNPJ do emitente está dentro da chave (protegido por dígito verificador). Se ele também
        # aparece impresso na página, são duas fontes independentes: vale ele.
        impresso = next((x for x in re.findall(DOC, texto) if so_digitos(x) == ch[6:20]), None)
        if impresso:
            n.prestador_documento = impresso
    m = re.search(r"RECEBEMOS\s+D[EAO]S?\s*(?:EMPRESA)?\s+(.+?)\s+(?:,\s*)?OS\s+(?:PRODUTOS|SERVI)", texto, re.S | re.I)
    if m and len(m.group(1)) < 120:
        n.prestador_nome = re.split(r"\s+(?:NF-e|N[º°.])(?:\s|$)", re.sub(r"\s+", " ", m.group(1)).strip(" ,"))[0]
        n.prestador_nome = re.split(r"\s+Documento\b", n.prestador_nome)[0]

    if not n.prestador_nome:  # sem canhoto legível: primeira linha do quadro do emitente
        r = pagina.achar_frase("IDENTIFICAÇÃO DO EMITENTE")
        if r:
            danfe = [w["x0"] for w in pagina.palavras if w["text"].upper() == "DANFE" and w["x0"] > r.x0]
            ws = [w for w in pagina.palavras if r.bottom - 1 < w["top"] < r.bottom + 30 and w["x0"] < min(danfe, default=r.x1 + 100) - 2 and w["x0"] > r.x0 - 150]
            if ws:
                y = min(w["top"] for w in ws)
                nome = " ".join(w["text"] for w in sorted(ws, key=lambda w: w["x0"]) if w["top"] - y < 2)
                n.prestador_nome = re.split(r"\s+Documento\b", nome)[0]

    # Destinatário
    fim_dest = min(topo(r_fat), topo(r_imp))
    a_dest = topo(r_dest, 1, -1)
    n.tomador_nome = _valor(pagina, "nome", a_dest, fim_dest) or _texto_abaixo(pagina, "nome", a_dest, fim_dest)
    n.tomador_documento = _campo(pagina, "cnpj", DOC, a_dest, fim_dest)
    n.data_emissao = _data(_campo(pagina, "emissao", DATA, a_dest, fim_dest))

    # Cálculo do imposto
    a_imp, b_imp = topo(r_imp, 1, -1), topo(r_transp, 4, topo(r_prod))
    vals = {k: _dinheiro(_campo(pagina, k, DINHEIRO, a_imp, b_imp)) for k in
            ("v_icms", "v_st", "v_prod", "v_frete", "v_seg", "v_desc", "v_outro", "v_ipi", "v_nf")}
    n.icms, n.icms_st, n.ipi = vals["v_icms"], vals["v_st"], vals["v_ipi"]
    n.valor_bruto = vals["v_nf"]

    if n.valor_bruto is not None and vals["v_prod"] is not None:
        compoe = (vals["v_prod"] - _z(vals["v_desc"]) + _z(vals["v_st"]) + _z(vals["v_frete"])
                  + _z(vals["v_seg"]) + _z(vals["v_outro"]) + _z(vals["v_ipi"]))
        if abs(compoe - n.valor_bruto) > TOLERANCIA:
            n.problemas.append(
                f"total da nota ({n.valor_bruto}) não fecha com produtos − desconto + ST + frete + seguro + "
                f"outras + IPI ({compoe}); pode haver II, ICMS desonerado ou FCP-ST — conferir"
            )

    # Fatura e duplicatas
    n.valor_liquido = n.valor_bruto
    if r_fat is not None and (r_imp is None or r_fat.top < r_imp.top):
        a_fat, b_fat = r_fat.top - 1, topo(r_imp)
        fat_liq = _dinheiro(_valor(pagina, "fat_liq", a_fat, b_fat))
        fat_orig = _dinheiro(_valor(pagina, "fat_orig", a_fat, b_fat))
        fat_desc = _dinheiro(_valor(pagina, "fat_desc", a_fat, b_fat))
        if fat_liq is not None:
            n.valor_liquido = fat_liq
            if fat_orig is not None and abs(fat_orig - _z(fat_desc) - fat_liq) > TOLERANCIA:
                n.problemas.append(f"fatura: original − desconto ≠ líquido ({fat_orig} − {_z(fat_desc)} ≠ {fat_liq})")

        n.duplicatas = _duplicatas([w for w in pagina.normal if a_fat < w["top"] < b_fat])
        if n.duplicatas:
            n.data_vencimento = n.duplicatas[0][1]
            soma = sum((v for _, _, v in n.duplicatas), Decimal("0"))
            if fat_liq is not None:
                if abs(soma - fat_liq) > TOLERANCIA:
                    n.problemas.append(f"soma das parcelas ({soma}) difere do valor líquido da fatura ({fat_liq})")
            else:
                # Este DANFE não imprime os totais da fatura: o valor a pagar é a soma das parcelas
                n.valor_liquido = soma
                if n.valor_bruto is not None and abs(soma - n.valor_bruto) > TOLERANCIA:
                    n.problemas.append(
                        f"soma das parcelas ({soma}) difere do total da nota ({n.valor_bruto}) e o DANFE não "
                        "mostra o valor líquido da fatura — confirmar o valor a pagar"
                    )

    n.total_retencoes = Decimal("0")  # o DANFE não tem campo de retenções federais
    return n
