"""
Conferências automáticas. Cada nota só sai como "OK" se passar em todas;
caso contrário vai para "REVISAR" com o motivo, em vez de sair errada.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from .modelo import Nota

TOLERANCIA = Decimal("0.01")  # arredondamento de centavo
MODELOS = {"NF-e": "55", "NFC-e": "65", "NFCom": "62"}  # tipos com chave de 44 dígitos


def so_digitos(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def cnpj_valido(cnpj: str | None) -> bool:
    c = so_digitos(cnpj)
    if len(c) != 14 or c == c[0] * 14:
        return False

    def dv(nums: str, pesos: list[int]) -> str:
        r = sum(int(n) * p for n, p in zip(nums, pesos)) % 11
        return "0" if r < 2 else str(11 - r)

    d1 = dv(c[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(c[:12] + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return c[12:] == d1 + d2


def cpf_valido(cpf: str | None) -> bool:
    c = so_digitos(cpf)
    if len(c) != 11 or c == c[0] * 11:
        return False
    for i in (9, 10):
        s = sum(int(c[j]) * (i + 1 - j) for j in range(i))
        d = (s * 10) % 11 % 10
        if d != int(c[i]):
            return False
    return True


def documento_valido(doc: str | None) -> bool:
    d = so_digitos(doc)
    return cnpj_valido(d) if len(d) == 14 else cpf_valido(d) if len(d) == 11 else False


def dv_chave_nfe(chave43: str) -> int:
    """Dígito verificador da chave da NF-e (módulo 11, pesos 2..9 da direita para a esquerda)."""
    soma = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave43)))
    r = soma % 11
    return 0 if r < 2 else 11 - r


def conferir(nota: Nota) -> None:
    """Preenche nota.problemas. Lista vazia = nota conferida."""
    p = nota.problemas

    obrigatorios = {
        "número": nota.numero,
        "data de emissão": nota.data_emissao,
        "CNPJ/CPF do prestador/emitente": nota.prestador_documento,
        "nome do prestador/emitente": nota.prestador_nome,
        "valor bruto": nota.valor_bruto,
        "valor líquido": nota.valor_liquido,
    }
    for nome, valor in obrigatorios.items():
        if valor in (None, ""):
            p.append(f"{nome} não encontrado")

    if nota.prestador_documento and not documento_valido(nota.prestador_documento):
        p.append("CNPJ/CPF do prestador/emitente com dígito verificador inválido")
    if nota.tomador_documento and not documento_valido(nota.tomador_documento):
        p.append("CNPJ/CPF do tomador/destinatário com dígito verificador inválido")

    if nota.tipo in MODELOS:
        _conferir_nfe(nota)
    else:
        _conferir_nfse(nota)

    if nota.duplicatas:
        for num, venc, _ in nota.duplicatas:
            try:
                datetime.strptime(venc, "%d/%m/%Y")
            except ValueError:
                p.append(f"vencimento ilegível na parcela {num}: {venc!r}")


def _conferir_nfse(nota: Nota) -> None:
    p = nota.problemas
    # A chave de acesso da NFS-e nacional carrega dados da própria nota:
    # cMun(7) ambGer(1) tpInsc(1) inscFederal(14) nNFSe(13) AAMM(4) cNum(9) DV(1)
    ch = so_digitos(nota.chave_acesso)
    if nota.chave_acesso is not None:
        if len(ch) != 50:
            p.append(f"chave de acesso com {len(ch)} dígitos (esperado 50)")
        else:
            insc = ch[9:23]
            doc = so_digitos(nota.prestador_documento)
            if doc and insc.lstrip("0") != doc.lstrip("0"):
                p.append("CNPJ do prestador não bate com a chave de acesso")
            if nota.numero and int(ch[23:36]) != int(so_digitos(nota.numero) or 0):
                p.append("número da nota não bate com a chave de acesso")
            _conferir_aamm(nota, ch[36:40])

    if nota.valor_bruto is not None and nota.valor_liquido is not None:
        soma_ret = nota.soma_retencoes()
        if nota.total_retencoes is not None and abs(soma_ret - nota.total_retencoes) > TOLERANCIA:
            p.append(
                f"soma das retenções lidas ({soma_ret}) difere do total da nota ({nota.total_retencoes})"
            )
        ret = nota.total_retencoes if nota.total_retencoes is not None else soma_ret
        esperado = nota.valor_bruto - (nota.desconto_incondicionado or 0) - (nota.desconto_condicionado or 0) - ret
        if abs(esperado - nota.valor_liquido) > TOLERANCIA:
            p.append(
                f"bruto − descontos − retenções = {esperado}, mas o líquido lido é {nota.valor_liquido}"
            )
        if nota.valor_liquido > nota.valor_bruto:
            p.append("valor líquido maior que o bruto")


def _conferir_nfe(nota: Nota) -> None:
    p = nota.problemas
    # Chave da NF-e: cUF(2) AAMM(4) CNPJ/CPF(14) modelo(2) série(3) nNF(9) tpEmis(1) cNF(8) DV(1)
    ch = so_digitos(nota.chave_acesso)
    if not ch:
        p.append("chave de acesso não encontrada")
        return
    if len(ch) != 44:
        p.append(f"chave de acesso com {len(ch)} dígitos (esperado 44)")
        return
    if dv_chave_nfe(ch[:43]) != int(ch[43]):
        p.append("chave de acesso com dígito verificador inválido (leitura errada)")
    if ch[20:22] != MODELOS[nota.tipo]:
        p.append(f"modelo {ch[20:22]} na chave (esperado {MODELOS[nota.tipo]})")
    doc = so_digitos(nota.prestador_documento)
    if doc and ch[6:20].lstrip("0") != doc.lstrip("0"):
        p.append("CNPJ do emitente não bate com a chave de acesso")
    if nota.numero and int(ch[25:34]) != int(so_digitos(nota.numero) or 0):
        p.append("número da nota não bate com a chave de acesso")
    if nota.serie and int(ch[22:25]) != int(so_digitos(nota.serie) or 0):
        p.append("série não bate com a chave de acesso")
    _conferir_aamm(nota, ch[2:6])
    # As conferências de totais e parcelas da NF-e ficam no leitor do DANFE,
    # que conhece os campos de fatura e de cálculo do imposto.


def _conferir_aamm(nota: Nota, aamm: str) -> None:
    if not nota.data_emissao:
        return
    try:
        d = datetime.strptime(nota.data_emissao, "%d/%m/%Y")
    except ValueError:
        nota.problemas.append("data de emissão em formato inesperado")
        return
    if aamm != d.strftime("%y%m"):
        nota.problemas.append("mês/ano de emissão não bate com a chave de acesso")
