"""
Compara, campo a campo, o que o leitor extraiu dos PDFs com o gabarito (o XML
que gerou cada PDF). Qualquer diferença é listada.

Uso:
    python testes/testar_gabarito.py testes/amostras
"""

from __future__ import annotations

import json
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leitor_notas.leitor import ler_pdf  # noqa: E402

CAMPOS_TEXTO = ["chave", "numero", "data_emissao", "competencia", "prestador_cnpj", "prestador_nome", "tomador_cnpj", "tomador_nome"]
CAMPOS_VALOR = ["valor_bruto", "valor_liquido", "desconto", "iss_valor", "ret_iss", "ret_irrf", "ret_inss", "ret_pis", "ret_cofins", "ret_csll", "ret_contrib_sociais", "total_retencoes"]

MAPA = {
    "chave": "chave_acesso",
    "prestador_cnpj": "prestador_documento",
    "tomador_cnpj": "tomador_documento",
    "desconto": None,
}


def formatar_doc(d: str | None) -> str | None:
    if not d:
        return None
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def lido(nota, campo):
    if campo == "desconto":
        return (nota.desconto_incondicionado or Decimal("0")) + (nota.desconto_condicionado or Decimal("0"))
    return getattr(nota, MAPA.get(campo) or campo)


def esperado_de(g, campo):
    v = g.get(campo)
    if campo in ("prestador_cnpj", "tomador_cnpj"):
        return formatar_doc(v)  # compara o texto exato da célula, não só os dígitos
    return v


def main() -> int:
    pasta = Path(sys.argv[1] if len(sys.argv) > 1 else "testes/amostras")
    gabaritos = json.loads((pasta / "gabarito.json").read_text(encoding="utf-8"))
    erros_total = 0
    nao_ok = 0
    for g in gabaritos:
        [nota] = ler_pdf(pasta / f"{g['arquivo']}.pdf")
        erros = []
        for c in CAMPOS_TEXTO:
            esperado, obtido = esperado_de(g, c), lido(nota, c)
            if (esperado or None) != (obtido or None):
                erros.append(f"{c}: esperado {esperado!r}, lido {obtido!r}")
        for c in CAMPOS_VALOR:
            esperado = Decimal(g.get(c) or "0")
            obtido = lido(nota, c) or Decimal("0")
            if esperado != obtido:
                erros.append(f"{c}: esperado {esperado}, lido {obtido}")
        if g["iss_retido"] != nota.iss_retido:
            erros.append(f"iss_retido: esperado {g['iss_retido']}, lido {nota.iss_retido}")
        if nota.status != "OK":
            nao_ok += 1
        marca = "OK " if not erros else "ERR"
        print(f"{marca} {g['arquivo']} [{g['perfil']:<10}] status={nota.status:<7} {'; '.join(erros)} {'| ' + '; '.join(nota.problemas) if nota.problemas else ''}")
        erros_total += len(erros)

    print(f"\n{len(gabaritos)} notas, {erros_total} campos divergentes, {nao_ok} marcadas para revisar")
    return 1 if erros_total or nao_ok else 0


if __name__ == "__main__":
    sys.exit(main())
