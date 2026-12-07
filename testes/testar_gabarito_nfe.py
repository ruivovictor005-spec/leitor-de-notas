"""
Compara o que o leitor extraiu de cada DANFE (PDF) com o XML da NF-e que o gerou.
Cada pasta deve ter pares nome.xml / nome.pdf.

Uso:
    python testes/testar_gabarito_nfe.py testes/nfe_amostras [outra_pasta ...]
"""

from __future__ import annotations

import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gabarito_nfe import extrair  # noqa: E402
from leitor_notas.leitor import ler_pdf  # noqa: E402


def fmt_doc(d):
    if not d:
        return None
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def comparar(xml: Path, pdf: Path) -> tuple[list[str], object]:
    g = extrair(xml)
    notas = ler_pdf(pdf)
    if len(notas) != 1:
        return [f"esperava 1 nota, li {len(notas)}"], notas[0] if notas else None
    n = notas[0]
    homolog = "<tpAmb>2</tpAmb>" in xml.read_text(encoding="utf-8")
    esperado = {
        "chave_acesso": g["chave"],
        "numero": str(int(g["numero"])),
        "serie": str(int(g["serie"])),
        "data_emissao": g["data_emissao"],
        "natureza_operacao": g["natureza"],
        "prestador_documento": fmt_doc(g["emit_doc"]),
        "prestador_nome": re.sub(r"\s+", " ", g["emit_nome"]).strip(),
        "tomador_documento": fmt_doc(g["dest_doc"]),
        "valor_bruto": g["valor_total"],
        "valor_liquido": g["fatura_liquido"] if g["fatura_liquido"] is not None else g["valor_total"],
        "icms": g["icms"],
        "icms_st": g["icms_st"],
        "ipi": g["ipi"],
        "data_vencimento": g["duplicatas"][0][1] if g["duplicatas"] else None,
    }
    if not homolog:  # em homologação o DANFE troca o nome do destinatário por um aviso
        esperado["tomador_nome"] = g["dest_nome"]
    erros = []
    for campo, esp in esperado.items():
        obt = getattr(n, campo)
        if isinstance(esp, Decimal):
            obt = obt if obt is not None else Decimal("0")
        if esp != obt:
            erros.append(f"{campo}: esperado {esp!r}, lido {obt!r}")
    dups_esp = [(d[0] or "", d[1], d[2]) for d in g["duplicatas"]]
    if dups_esp != n.duplicatas:
        erros.append(f"duplicatas: esperado {dups_esp}, lido {n.duplicatas}")
    return erros, n


def main() -> int:
    pastas = [Path(p) for p in (sys.argv[1:] or ["testes/nfe_amostras"])]
    total = div = revisar = 0
    for pasta in pastas:
        for xml in sorted(pasta.glob("*.xml")):
            pdf = xml.with_suffix(".pdf")
            if not pdf.exists():
                continue
            total += 1
            erros, n = comparar(xml, pdf)
            st = n.status if n else "-"
            if st != "OK":
                revisar += 1
            div += len(erros)
            if erros or st != "OK":
                print(f"ERR {xml.name} status={st} {'; '.join(erros)} {'| ' + '; '.join(n.problemas) if n and n.problemas else ''}")
    print(f"\n{total} NF-e, {div} campos divergentes, {revisar} marcadas para revisar")
    return 1 if div or revisar else 0


if __name__ == "__main__":
    sys.exit(main())
