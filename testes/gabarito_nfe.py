"""Extrai do XML da NF-e (layout 4.00) os mesmos campos que o leitor tira do DANFE."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal
from pathlib import Path

NS = {"n": "http://www.portalfiscal.inf.br/nfe"}


def _t(el, caminho):
    if el is None:
        return None
    x = el.find(caminho, NS)
    return x.text.strip() if x is not None and x.text else None


def _d(el, caminho) -> Decimal:
    v = _t(el, caminho)
    return Decimal(v) if v else Decimal("0")


def _data(iso: str | None) -> str | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso[:19] if "T" in iso else iso).strftime("%d/%m/%Y")


def extrair(xml_path: Path) -> dict:
    raiz = ET.parse(xml_path).getroot()
    inf = raiz.find(".//n:infNFe", NS)
    ide, emit, dest = inf.find("n:ide", NS), inf.find("n:emit", NS), inf.find("n:dest", NS)
    tot = inf.find("n:total/n:ICMSTot", NS)
    cobr = inf.find("n:cobr", NS)
    fat = cobr.find("n:fat", NS) if cobr is not None else None

    dups = []
    if cobr is not None:
        for dup in cobr.findall("n:dup", NS):
            dups.append((_t(dup, "n:nDup"), _data(_t(dup, "n:dVenc")), Decimal(_t(dup, "n:vDup"))))

    v_nf = _d(tot, "n:vNF")
    return {
        "chave": inf.get("Id").replace("NFe", ""),
        "numero": _t(ide, "n:nNF"),
        "serie": _t(ide, "n:serie"),
        "data_emissao": _data(_t(ide, "n:dhEmi") or _t(ide, "n:dEmi")),
        "natureza": _t(ide, "n:natOp"),
        "emit_doc": _t(emit, "n:CNPJ") or _t(emit, "n:CPF"),
        "emit_nome": _t(emit, "n:xNome"),
        "dest_doc": _t(dest, "n:CNPJ") or _t(dest, "n:CPF"),
        "dest_nome": _t(dest, "n:xNome"),
        "valor_produtos": _d(tot, "n:vProd"),
        "valor_total": v_nf,
        "desconto": _d(tot, "n:vDesc"),
        "frete": _d(tot, "n:vFrete"),
        "icms": _d(tot, "n:vICMS"),
        "icms_st": _d(tot, "n:vST"),
        "ipi": _d(tot, "n:vIPI"),
        "fatura_liquido": _d(fat, "n:vLiq") if fat is not None else None,
        "duplicatas": dups,
    }
