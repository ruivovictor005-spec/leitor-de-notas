"""
Gera NFS-e fictícias (XML do padrão nacional) com retenções variadas e,
opcionalmente, o PDF (DANFSe) de cada uma usando o gerador oficial da Receita
rodando em http://localhost:18080 (container danfse-go).

O XML é o "gabarito": depois comparamos o que o leitor de PDF extraiu com ele.

Uso:
    python testes/gerar_notas_teste.py --qtd 30 --saida testes/amostras
"""

from __future__ import annotations

import argparse
import json
import random
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

CENT = Decimal("0.01")

MUNICIPIOS = [
    ("4202404", "Blumenau", "SC", "89010000"),
    ("3550308", "São Paulo", "SP", "01310100"),
    ("3304557", "Rio de Janeiro", "RJ", "20040002"),
    ("4106902", "Curitiba", "PR", "80010000"),
    ("3106200", "Belo Horizonte", "MG", "30130000"),
    ("4314902", "Porto Alegre", "RS", "90010000"),
    ("5300108", "Brasília", "DF", "70040000"),
]

PRESTADORES = [
    "CONSULTORIA ALFA SERVIÇOS EMPRESARIAIS LTDA",
    "BETA TECNOLOGIA E SISTEMAS LTDA",
    "GAMA LIMPEZA E CONSERVAÇÃO EIRELI",
    "DELTA ENGENHARIA E MANUTENÇÃO PREDIAL S.A.",
    "ÉPSILON ASSESSORIA CONTÁBIL LTDA - ME",
    "ZETA SEGURANÇA PATRIMONIAL LTDA",
    "ETA MARKETING DIGITAL E COMUNICAÇÃO LTDA",
]

TOMADORES = [
    "INDÚSTRIA DE ALIMENTOS SABOR BOM LTDA",
    "COMÉRCIO DE PEÇAS RODA VIVA LTDA",
    "HOSPITAL SÃO LUCAS S.A.",
    "TRANSPORTADORA CAMINHO CERTO LTDA",
]

SERVICOS = [
    ("010101", "Análise e desenvolvimento de sistemas.", "Desenvolvimento de módulo de faturamento conforme contrato 12/2026"),
    ("170101", "Assessoria ou consultoria de qualquer natureza.", "Consultoria tributária referente ao mês de competência"),
    ("071001", "Limpeza, manutenção e conservação de imóveis.", "Serviços de limpeza e conservação predial - posto 44h"),
    ("110201", "Vigilância, segurança ou monitoramento de bens.", "Vigilância patrimonial desarmada 12x36"),
    ("071701", "Manutenção e reparação de edificações.", "Manutenção corretiva em sistema hidráulico do galpão 3"),
]


# ---------------------------------------------------------------- CNPJ
def _dv_cnpj(base12: str) -> str:
    def calc(nums: str, pesos: list[int]) -> str:
        s = sum(int(n) * p for n, p in zip(nums, pesos))
        r = s % 11
        return "0" if r < 2 else str(11 - r)

    d1 = calc(base12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = calc(base12 + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return d1 + d2


def gerar_cnpj(rng: random.Random) -> str:
    base = "".join(str(rng.randint(0, 9)) for _ in range(8)) + "0001"
    return base + _dv_cnpj(base)


def gerar_cpf(rng: random.Random) -> str:
    c = [rng.randint(0, 9) for _ in range(9)]
    for i in (9, 10):
        s = sum(c[j] * (i + 1 - j) for j in range(i))
        c.append((s * 10) % 11 % 10)
    return "".join(map(str, c))


def q(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- XML
def montar_nota(rng: random.Random, i: int) -> tuple[str, dict]:
    mun = rng.choice(MUNICIPIOS)
    mun_toma = rng.choice(MUNICIPIOS)
    cnpj_prest = gerar_cnpj(rng)
    cnpj_toma = gerar_cnpj(rng)
    nome_prest = rng.choice(PRESTADORES)
    nome_toma = rng.choice(TOMADORES)
    c_trib, x_trib, desc = rng.choice(SERVICOS)

    emissao = datetime(2026, rng.randint(1, 11), rng.randint(1, 28), rng.randint(7, 18), rng.randint(0, 59), rng.randint(0, 59))
    n_nfse = rng.randint(1, 99999)
    n_dps = rng.randint(1, 9999)

    # Prestador pessoa física (autônomo) em parte das notas
    prest_pf = rng.random() < 0.15
    doc_prest = gerar_cpf(rng) if prest_pf else cnpj_prest
    tag_doc_prest = "CPF" if prest_pf else "CNPJ"
    if prest_pf:
        nome_prest = rng.choice(["JOÃO DA SILVA PEREIRA", "MARIA APARECIDA SOUZA", "CARLOS EDUARDO LIMA"])
    tem_tomador = rng.random() >= 0.1

    v_serv = q(Decimal(rng.randint(15000, 4800000)) / 100)
    v_desc = q(v_serv * Decimal(rng.choice(["0.05", "0.10"]))) if rng.random() < 0.25 else Decimal("0")
    v_bc = v_serv - v_desc
    aliq_iss = Decimal(rng.choice(["2.00", "3.00", "5.00"]))
    v_iss = q(v_bc * aliq_iss / 100)

    # Perfis de retenção, do mais simples ao mais carregado
    perfil = rng.choice(["nenhuma", "iss", "irrf", "csrf", "completa", "inss", "agrupado", "pis_cofins"])
    if prest_pf:
        perfil = rng.choice(["nenhuma", "iss", "irrf"])
    iss_retido = perfil in ("iss", "completa", "inss")
    v_irrf = q(v_bc * Decimal("0.015")) if perfil in ("irrf", "csrf", "completa", "agrupado") else Decimal("0")
    v_pis = q(v_bc * Decimal("0.0065"))
    v_cofins = q(v_bc * Decimal("0.03"))
    v_inss = q(v_bc * Decimal("0.11")) if perfil == "inss" else Decimal("0")
    # tpRetPisCofins: 3 = PIS/COFINS/CSLL retidos; 1 = PIS/COFINS retidos (mostrados somados
    # com a CSLL no DANFSe); 4 = PIS/COFINS retidos, CSLL não; 2 = PIS/COFINS não retidos
    tp_ret_pc = {"csrf": "3", "completa": "3", "agrupado": "1", "pis_cofins": "4"}.get(perfil, "2")
    retem_pc = tp_ret_pc in ("1", "3", "4")
    v_csll = q(v_bc * Decimal("0.01")) if tp_ret_pc in ("1", "3") else Decimal("0")

    ret_federais = v_irrf + v_inss + v_csll + ((v_pis + v_cofins) if retem_pc else Decimal("0"))
    ret_iss = v_iss if iss_retido else Decimal("0")
    v_total_ret = q(ret_federais + ret_iss)
    v_liq = q(v_serv - v_desc - v_total_ret)

    # Chave: cMun(7) ambGer(1) tpInsc(1) CNPJ/CPF(14) nNFSe(13) AAMM(4) cNum(9) DV(1)
    c_num = f"{rng.randint(0, 999999999):09d}"
    chave = f"{mun[0]}2{'1' if prest_pf else '2'}{doc_prest:0>14}{n_nfse:013d}{emissao:%y%m}{c_num}{rng.randint(0, 9)}"
    dh = emissao.strftime("%Y-%m-%dT%H:%M:%S-03:00")
    dh_proc = (emissao + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S-03:00")

    def tag(nome, valor):
        return f"<{nome}>{valor}</{nome}>" if valor not in (None, "") else ""

    trib_fed = (
        "<tribFed><piscofins>"
        "<CST>01</CST>"
        f"<vBCPisCofins>{v_bc}</vBCPisCofins><pAliqPis>0.65</pAliqPis><pAliqCofins>3.00</pAliqCofins>"
        f"<vPis>{v_pis}</vPis><vCofins>{v_cofins}</vCofins><tpRetPisCofins>{tp_ret_pc}</tpRetPisCofins>"
        "</piscofins>"
        + (tag("vRetCP", v_inss) if v_inss else "")
        + (tag("vRetIRRF", v_irrf) if v_irrf else "")
        + (tag("vRetCSLL", v_csll) if v_csll else "")
        + "</tribFed>"
    )

    toma_xml = (
        f"<toma><CNPJ>{cnpj_toma}</CNPJ><xNome>{nome_toma}</xNome>"
        f"<end><endNac><cMun>{mun_toma[0]}</cMun><CEP>{mun_toma[3]}</CEP></endNac><xLgr>AVENIDA BRASIL</xLgr>"
        f"<nro>{rng.randint(1, 5000)}</nro><xBairro>DISTRITO INDUSTRIAL</xBairro></end>"
        "<email>fiscal@tomador.com.br</email></toma>"
    ) if tem_tomador else ""
    desc_xml = f"<vDescCondIncond><vDescIncond>{v_desc}</vDescIncond></vDescCondIncond>" if v_desc else ""

    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<NFSe versao="1.01" xmlns="http://www.sped.fazenda.gov.br/nfse">
<infNFSe Id="NFS{chave}">
<xLocEmi>{mun[1]}</xLocEmi><xLocPrestacao>{mun[1]}</xLocPrestacao><nNFSe>{n_nfse}</nNFSe>
<cLocIncid>{mun[0]}</cLocIncid><xLocIncid>{mun[1]}</xLocIncid><xTribNac>{x_trib}</xTribNac>
<verAplic>SefinNac_1.6.0</verAplic><ambGer>2</ambGer><tpEmis>1</tpEmis><procEmi>1</procEmi>
<cStat>100</cStat><dhProc>{dh_proc}</dhProc><nDFSe>{rng.randint(100000, 999999)}</nDFSe>
<emit><{tag_doc_prest}>{doc_prest}</{tag_doc_prest}><IM>{rng.randint(10000, 999999)}</IM><xNome>{nome_prest}</xNome>
<enderNac><xLgr>RUA DAS FLORES</xLgr><nro>{rng.randint(1, 3000)}</nro><xBairro>CENTRO</xBairro><cMun>{mun[0]}</cMun><UF>{mun[2]}</UF><CEP>{mun[3]}</CEP></enderNac>
<fone>4733220000</fone><email>financeiro@prestador.com.br</email></emit>
<valores><vBC>{v_bc}</vBC><pAliqAplic>{aliq_iss}</pAliqAplic><vISSQN>{v_iss}</vISSQN><vTotalRet>{v_total_ret}</vTotalRet><vLiq>{v_liq}</vLiq></valores>
<DPS versao="1.01"><infDPS Id="DPS{mun[0]}{'1' if prest_pf else '2'}{doc_prest:0>14}00001{n_dps:015d}">
<tpAmb>2</tpAmb><dhEmi>{dh}</dhEmi><verAplic>1.0</verAplic><serie>00001</serie><nDPS>{n_dps}</nDPS>
<dCompet>{emissao:%Y-%m-%d}</dCompet><tpEmit>1</tpEmit><cLocEmi>{mun[0]}</cLocEmi>
<prest><{tag_doc_prest}>{doc_prest}</{tag_doc_prest}><regTrib><opSimpNac>1</opSimpNac><regEspTrib>0</regEspTrib></regTrib></prest>
{toma_xml}
<serv><locPrest><cLocPrestacao>{mun[0]}</cLocPrestacao></locPrest>
<cServ><cTribNac>{c_trib}</cTribNac><xDescServ>{desc}</xDescServ></cServ></serv>
<valores><vServPrest><vServ>{v_serv}</vServ></vServPrest>{desc_xml}
<trib><tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>{'2' if iss_retido else '1'}</tpRetISSQN><pAliq>{aliq_iss}</pAliq></tribMun>
{trib_fed}
<totTrib><indTotTrib>0</indTotTrib></totTrib></trib></valores>
</infDPS></DPS>
</infNFSe>
</NFSe>
"""

    gabarito = {
        "arquivo": f"nfse_{i:03d}",
        "chave": chave,
        "numero": str(n_nfse),
        "data_emissao": emissao.strftime("%d/%m/%Y"),
        "competencia": emissao.strftime("%m/%Y"),
        "prestador_cnpj": doc_prest,
        "prestador_nome": nome_prest,
        "tomador_cnpj": cnpj_toma if tem_tomador else None,
        "tomador_nome": nome_toma if tem_tomador else None,
        "valor_bruto": str(v_serv),
        "valor_liquido": str(v_liq),
        "desconto": str(v_desc),
        "iss_valor": str(v_iss),
        "iss_retido": iss_retido,
        "ret_iss": str(ret_iss),
        "ret_irrf": str(v_irrf),
        "ret_inss": str(v_inss),
        "ret_pis": str(v_pis if tp_ret_pc in ("3", "4") else Decimal("0")),
        "ret_cofins": str(v_cofins if tp_ret_pc in ("3", "4") else Decimal("0")),
        "ret_csll": str(v_csll if tp_ret_pc != "1" else Decimal("0")),
        "ret_contrib_sociais": str(q(v_pis + v_cofins + v_csll) if tp_ret_pc == "1" else Decimal("0")),
        "total_retencoes": str(v_total_ret),
        "perfil": perfil,
    }
    return xml, gabarito


def renderizar_pdf(xml: str, url: str) -> bytes:
    req = urllib.request.Request(url, data=xml.encode("utf-8"), headers={"Content-Type": "application/xml"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qtd", type=int, default=30)
    ap.add_argument("--saida", default="testes/amostras")
    ap.add_argument("--semente", type=int, default=2026)
    ap.add_argument("--url", default="http://localhost:18080/api/danfse")
    ap.add_argument("--sem-pdf", action="store_true")
    args = ap.parse_args()

    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.semente)
    gabaritos = []
    for i in range(1, args.qtd + 1):
        xml, gab = montar_nota(rng, i)
        (saida / f"{gab['arquivo']}.xml").write_text(xml, encoding="utf-8")
        if not args.sem_pdf:
            (saida / f"{gab['arquivo']}.pdf").write_bytes(renderizar_pdf(xml, args.url))
        gabaritos.append(gab)
    (saida / "gabarito.json").write_text(json.dumps(gabaritos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(gabaritos)} notas geradas em {saida}")


if __name__ == "__main__":
    main()
