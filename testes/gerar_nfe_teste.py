"""
Gera NF-e fictícias (XML 4.00, nfeProc) com itens, frete, desconto, IPI, ICMS ST e
duplicatas variadas, e o DANFE de cada uma com o BrazilFiscalReport.

Uso:
    python testes/gerar_nfe_teste.py --qtd 40 --saida testes/nfe_amostras
"""

from __future__ import annotations

import argparse
from xml.sax.saxutils import escape
import random
import sys
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gerar_notas_teste import gerar_cnpj, gerar_cpf  # noqa: E402
from leitor_notas.validacao import dv_chave_nfe  # noqa: E402

CENT = Decimal("0.01")
UFS = [("35", "SP", "3550308", "São Paulo"), ("41", "PR", "4106902", "Curitiba"), ("42", "SC", "4202404", "Blumenau"),
       ("31", "MG", "3106200", "Belo Horizonte"), ("43", "RS", "4314902", "Porto Alegre"), ("26", "PE", "2611606", "Recife")]
EMITENTES = ["DISTRIBUIDORA DE PAPÉIS FOLHA BRANCA LTDA", "METALÚRGICA AÇO FORTE INDÚSTRIA E COMÉRCIO S.A.",
             "ATACADÃO DE MATERIAIS ELÉTRICOS LUZ & CIA LTDA", "QUÍMICA LIMPEZA TOTAL EIRELI",
             "COMERCIAL DE ALIMENTOS BOM PREÇO LTDA - EPP"]
DESTINATARIOS = ["INDÚSTRIA DE ALIMENTOS SABOR BOM LTDA", "HOSPITAL SÃO LUCAS S.A.", "CONSTRUTORA ALICERCE FIRME LTDA",
                 "TRANSPORTADORA CAMINHO CERTO LTDA"]
PRODUTOS = [("Papel sulfite A4 75g caixa c/ 10 resmas", "48025610"), ("Parafuso sextavado zincado M10 x 50", "73181500"),
            ("Cabo flexível 2,5mm² rolo 100m", "85444900"), ("Detergente neutro 5L", "34022000"),
            ("Óleo de soja refinado 900ml caixa 20un", "15079011"), ("Disjuntor bipolar 32A curva C", "85362000")]
NATUREZAS = ["Venda de mercadoria", "Venda de produção do estabelecimento", "Remessa em bonificação", "Venda para entrega futura"]


def q(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def montar(rng: random.Random, i: int) -> str:
    uf = rng.choice(UFS)
    uf_dest = rng.choice(UFS)
    cnpj_emit = gerar_cnpj(rng)
    dest_pf = rng.random() < 0.15
    doc_dest = gerar_cpf(rng) if dest_pf else gerar_cnpj(rng)
    nome_dest = rng.choice(["JOSÉ CARLOS MENDES", "ANA PAULA RODRIGUES"]) if dest_pf else rng.choice(DESTINATARIOS)
    emissao = datetime(2026, rng.randint(1, 11), rng.randint(1, 28), rng.randint(7, 18), rng.randint(0, 59), rng.randint(0, 59))
    serie = rng.choice([1, 1, 1, 2, 3])
    n_nf = rng.randint(1, 999999)

    n_itens = rng.choice([1, 2, 3, 5, 8, 15, 40, 120])  # 120 itens força DANFE com mais de uma folha
    com_ipi = rng.random() < 0.4
    com_st = rng.random() < 0.25
    itens, v_prod, v_icms, v_ipi, v_st, v_bc = [], Decimal(0), Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    for k in range(1, n_itens + 1):
        desc, ncm = rng.choice(PRODUTOS)
        qtd = Decimal(rng.randint(1, 50))
        vun = q(Decimal(rng.randint(500, 90000)) / 100)
        vt = q(qtd * vun)
        icms = q(vt * Decimal("0.18"))
        ipi = q(vt * Decimal("0.05")) if com_ipi else Decimal(0)
        st = q(vt * Decimal("0.08")) if com_st else Decimal(0)
        v_prod += vt; v_icms += icms; v_ipi += ipi; v_st += st; v_bc += vt
        ipi_xml = (f"<IPI><cEnq>999</cEnq><IPITrib><CST>50</CST><vBC>{vt}</vBC><pIPI>5.00</pIPI><vIPI>{ipi}</vIPI></IPITrib></IPI>"
                   if com_ipi else "")
        st_xml = (f"<modBCST>4</modBCST><vBCST>{q(vt * Decimal('1.4'))}</vBCST><pICMSST>18.00</pICMSST><vICMSST>{st}</vICMSST>"
                  if com_st else "")
        cst = "10" if com_st else "00"
        itens.append(
            f'<det nItem="{k}"><prod><cProd>{1000 + k}</cProd><cEAN>SEM GTIN</cEAN><xProd>{desc}</xProd><NCM>{ncm}</NCM>'
            f'<CFOP>{"5102" if uf == uf_dest else "6102"}</CFOP><uCom>UN</uCom><qCom>{qtd}.0000</qCom><vUnCom>{vun}</vUnCom>'
            f"<vProd>{vt}</vProd><cEANTrib>SEM GTIN</cEANTrib><uTrib>UN</uTrib><qTrib>{qtd}.0000</qTrib><vUnTrib>{vun}</vUnTrib><indTot>1</indTot></prod>"
            f"<imposto><ICMS><ICMS{cst}><orig>0</orig><CST>{cst}</CST><modBC>3</modBC><vBC>{vt}</vBC><pICMS>18.00</pICMS><vICMS>{icms}</vICMS>{st_xml}</ICMS{cst}></ICMS>"
            f"{ipi_xml}<PIS><PISAliq><CST>01</CST><vBC>{vt}</vBC><pPIS>1.65</pPIS><vPIS>{q(vt * Decimal('0.0165'))}</vPIS></PISAliq></PIS>"
            f"<COFINS><COFINSAliq><CST>01</CST><vBC>{vt}</vBC><pCOFINS>7.60</pCOFINS><vCOFINS>{q(vt * Decimal('0.076'))}</vCOFINS></COFINSAliq></COFINS></imposto></det>"
        )

    v_desc = q(v_prod * Decimal(rng.choice(["0.02", "0.05"]))) if rng.random() < 0.3 else Decimal(0)
    v_frete = q(Decimal(rng.randint(2000, 90000)) / 100) if rng.random() < 0.4 else Decimal(0)
    v_outro = q(Decimal(rng.randint(500, 9000)) / 100) if rng.random() < 0.15 else Decimal(0)
    v_nf = q(v_prod - v_desc + v_st + v_frete + v_outro + v_ipi)

    # Duplicatas: sem cobrança, à vista ou parcelado (às vezes com desconto na fatura)
    n_dup = rng.choice([0, 0, 1, 2, 3, 4, 6])
    cobr = ""
    if n_dup:
        desc_fat = q(v_nf * Decimal("0.03")) if rng.random() < 0.2 else Decimal(0)
        v_liq = v_nf - desc_fat
        parcela = q(v_liq / n_dup)
        valores = [parcela] * (n_dup - 1) + [v_liq - parcela * (n_dup - 1)]
        dups = "".join(
            f"<dup><nDup>{k:03d}</nDup><dVenc>{(emissao + timedelta(days=30 * k)):%Y-%m-%d}</dVenc><vDup>{v}</vDup></dup>"
            for k, v in enumerate(valores, start=1)
        )
        cobr = f"<cobr><fat><nFat>{n_nf}</nFat><vOrig>{v_nf}</vOrig><vDesc>{desc_fat}</vDesc><vLiq>{v_liq}</vLiq></fat>{dups}</cobr>"

    c_nf = f"{rng.randint(0, 99999999):08d}"
    chave43 = f"{uf[0]}{emissao:%y%m}{cnpj_emit}55{serie:03d}{n_nf:09d}1{c_nf}"
    chave = chave43 + str(dv_chave_nfe(chave43))
    dh = emissao.strftime("%Y-%m-%dT%H:%M:%S-03:00")
    tag_dest = "CPF" if dest_pf else "CNPJ"
    tp_amb = 2 if rng.random() < 0.2 else 1  # 20% com marca d'água de homologação
    ind_ie = "9" if dest_pf else "1"
    ie_dest = "" if dest_pf else f"<IE>{rng.randint(100000000, 999999999)}</IE>"

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00">
<ide><cUF>{uf[0]}</cUF><cNF>{c_nf}</cNF><natOp>{rng.choice(NATUREZAS)}</natOp><mod>55</mod><serie>{serie}</serie><nNF>{n_nf}</nNF>
<dhEmi>{dh}</dhEmi><dhSaiEnt>{dh}</dhSaiEnt><tpNF>1</tpNF><idDest>{1 if uf == uf_dest else 2}</idDest><cMunFG>{uf[2]}</cMunFG><tpImp>1</tpImp><tpEmis>1</tpEmis>
<cDV>{chave[-1]}</cDV><tpAmb>{tp_amb}</tpAmb><finNFe>1</finNFe><indFinal>{1 if dest_pf else 0}</indFinal><indPres>9</indPres><procEmi>0</procEmi><verProc>1.0</verProc></ide>
<emit><CNPJ>{cnpj_emit}</CNPJ><xNome>{escape(rng.choice(EMITENTES))}</xNome><enderEmit><xLgr>RUA DA INDÚSTRIA</xLgr><nro>{rng.randint(1, 3000)}</nro>
<xBairro>DISTRITO INDUSTRIAL</xBairro><cMun>{uf[2]}</cMun><xMun>{uf[3]}</xMun><UF>{uf[1]}</UF><CEP>01001000</CEP><cPais>1058</cPais><xPais>BRASIL</xPais><fone>1133334444</fone></enderEmit>
<IE>{rng.randint(100000000, 999999999)}</IE><CRT>3</CRT></emit>
<dest><{tag_dest}>{doc_dest}</{tag_dest}><xNome>{nome_dest}</xNome><enderDest><xLgr>AVENIDA BRASIL</xLgr><nro>{rng.randint(1, 5000)}</nro><xBairro>CENTRO</xBairro>
<cMun>{uf_dest[2]}</cMun><xMun>{uf_dest[3]}</xMun><UF>{uf_dest[1]}</UF><CEP>80010000</CEP><cPais>1058</cPais><xPais>BRASIL</xPais></enderDest><indIEDest>{ind_ie}</indIEDest>{ie_dest}</dest>
{''.join(itens)}
<total><ICMSTot><vBC>{v_bc}</vBC><vICMS>{v_icms}</vICMS><vICMSDeson>0.00</vICMSDeson><vFCP>0.00</vFCP><vBCST>{q(v_bc * Decimal('1.4')) if com_st else '0.00'}</vBCST><vST>{v_st}</vST>
<vFCPST>0.00</vFCPST><vFCPSTRet>0.00</vFCPSTRet><vProd>{v_prod}</vProd><vFrete>{v_frete}</vFrete><vSeg>0.00</vSeg><vDesc>{v_desc}</vDesc><vII>0.00</vII><vIPI>{v_ipi}</vIPI>
<vIPIDevol>0.00</vIPIDevol><vPIS>{q(v_prod * Decimal('0.0165'))}</vPIS><vCOFINS>{q(v_prod * Decimal('0.076'))}</vCOFINS><vOutro>{v_outro}</vOutro><vNF>{v_nf}</vNF></ICMSTot></total>
<transp><modFrete>{0 if v_frete else 9}</modFrete></transp>
{cobr}
<pag><detPag><tPag>{'15' if n_dup else '01'}</tPag><vPag>{v_nf}</vPag></detPag></pag>
<infAdic><infCpl>Pedido {rng.randint(1000, 99999)}. Documento emitido para testes.</infCpl></infAdic>
</infNFe></NFe>
<protNFe versao="4.00"><infProt><tpAmb>{tp_amb}</tpAmb><verAplic>SVRS</verAplic><chNFe>{chave}</chNFe><dhRecbto>{dh}</dhRecbto><nProt>1{uf[0]}{rng.randint(10**11, 10**12 - 1)}</nProt><cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe>
</nfeProc>
"""


def main() -> None:
    from brazilfiscalreport.danfe import Danfe

    ap = argparse.ArgumentParser()
    ap.add_argument("--qtd", type=int, default=40)
    ap.add_argument("--saida", default="testes/nfe_amostras")
    ap.add_argument("--semente", type=int, default=55)
    args = ap.parse_args()
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.semente)
    for i in range(1, args.qtd + 1):
        xml = montar(rng, i)
        (saida / f"nfe_{i:03d}.xml").write_text(xml, encoding="utf-8")
        Danfe(xml=xml).output(str(saida / f"nfe_{i:03d}.pdf"))
    print(f"{args.qtd} NF-e geradas em {saida}")


if __name__ == "__main__":
    main()
