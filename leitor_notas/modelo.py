"""Os campos que vão para a planilha."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class Nota:
    arquivo: str
    layout: str = ""  # qual leitor reconheceu o PDF (ex.: "DANFSe nacional v2")
    tipo: str = ""  # "NFS-e" ou "NF-e"

    numero: str | None = None
    serie: str | None = None
    chave_acesso: str | None = None
    data_emissao: str | None = None  # dd/mm/aaaa
    competencia: str | None = None  # mm/aaaa
    data_vencimento: str | None = None  # primeiro vencimento (NFS-e normalmente não tem)
    duplicatas: list[tuple[str, str, Decimal]] = field(default_factory=list)  # (número, vencimento, valor)

    prestador_documento: str | None = None
    prestador_nome: str | None = None
    prestador_municipio: str | None = None
    tomador_documento: str | None = None
    tomador_nome: str | None = None

    descricao_servico: str | None = None
    natureza_operacao: str | None = None  # NF-e

    # Impostos destacados na NF-e (não são retenções)
    icms: Decimal | None = None
    icms_st: Decimal | None = None
    ipi: Decimal | None = None

    valor_bruto: Decimal | None = None
    desconto_incondicionado: Decimal | None = None
    desconto_condicionado: Decimal | None = None
    valor_liquido: Decimal | None = None
    liquido_calculado: bool = False  # a nota não imprime o líquido: bruto − retenções
    total_retencoes: Decimal | None = None

    iss_valor: Decimal | None = None  # ISS apurado (retido ou não)
    iss_aliquota: Decimal | None = None
    iss_retido: bool | None = None

    # Retenções individualizadas (valores retidos pelo tomador)
    ret_iss: Decimal = Decimal("0")
    ret_irrf: Decimal = Decimal("0")
    ret_inss: Decimal = Decimal("0")  # contribuição previdenciária retida
    ret_pis: Decimal = Decimal("0")
    ret_cofins: Decimal = Decimal("0")
    ret_csll: Decimal = Decimal("0")
    ret_contrib_sociais: Decimal = Decimal("0")  # PIS+COFINS+CSLL retidos (o DANFSe mostra somado)
    ret_contrib_sociais_descricao: str | None = None

    problemas: list[str] = field(default_factory=list)
    pagina: int = 1
    ocr: bool = False
    duplicado_de: str | None = None  # mesmo documento já lido em outro arquivo: não somar de novo
    vinculos: list[str] = field(default_factory=list)  # documentos relacionados, em texto para a planilha

    def soma_retencoes(self) -> Decimal:
        sociais = self.ret_contrib_sociais or (self.ret_pis + self.ret_cofins + self.ret_csll)
        return self.ret_iss + self.ret_irrf + self.ret_inss + sociais

    @property
    def tem_retencao(self) -> bool:
        return self.soma_retencoes() > 0

    @property
    def status(self) -> str:
        return "OK" if not self.problemas else "REVISAR"


@dataclass
class Documento:
    """Tudo que não é nota fiscal: boleto, comprovante, guia, invoice, recibo..."""

    arquivo: str
    categoria: str = "Outro"  # Boleto | Comprovante | Guia | Invoice | Outro
    tipo: str = ""  # como o usuário conhece: "Boleto bancário", "PIX", "DARF"...
    layout: str = ""

    numero: str | None = None
    emitente_nome: str | None = None  # beneficiário / recebedor / fornecedor
    emitente_documento: str | None = None
    pagador_nome: str | None = None
    pagador_documento: str | None = None

    data_emissao: str | None = None  # datas sempre dd/mm/aaaa
    data_vencimento: str | None = None
    data_pagamento: str | None = None
    competencia: str | None = None

    moeda: str = "BRL"
    valor: Decimal | None = None
    desconto: Decimal | None = None
    acrescimo: Decimal | None = None  # juros + multa
    valor_pago: Decimal | None = None
    valor_brl: Decimal | None = None  # invoice em moeda estrangeira: valor em reais, se impresso

    linha_digitavel: str | None = None  # só dígitos
    banco: str | None = None
    nosso_numero: str | None = None
    autenticacao: str | None = None
    id_transacao: str | None = None
    referencia: str | None = None  # mensagem ao recebedor / identificação no comprovante
    forma_pagamento: str | None = None
    descricao: str | None = None

    itens: list[tuple] = field(default_factory=list)  # guia: (código, denominação, valores)
    lancamentos: list["Lancamento"] = field(default_factory=list)  # fatura de cartão
    problemas: list[str] = field(default_factory=list)
    pagina: int = 1
    ocr: bool = False
    duplicado_de: str | None = None  # mesmo documento já lido em outro arquivo: não somar de novo
    vinculos: list[str] = field(default_factory=list)  # documentos relacionados, em texto para a planilha

    @property
    def status(self) -> str:
        return "OK" if not self.problemas else "REVISAR"


@dataclass
class Lancamento:
    """Uma linha da fatura do cartão."""

    data: str  # dd/mm/aaaa
    descricao: str
    valor: Decimal  # em reais, como lançado
    secao: str  # "Nacional" | "Internacional" | "IOF" | "Pagamento"
    detalhe: str = ""  # cidade / ramo
    moeda: str = "BRL"
    valor_origem: Decimal | None = None
    valor_usd: Decimal | None = None
    cartao: str = ""
