"""Abre cada arquivo, descobre o que é cada página e chama o leitor certo."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
from PIL import Image

from . import ocr
from .layouts import boleto, cartao, comprovante, danfe, danfe_ocr, danfse_nacional, guia, invoice, nfcom, nfse_municipal, outros
from .modelo import Documento, Nota
from .pdf_celulas import PaginaCelulas, normalizar
from .validacao import conferir

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # avisos de fonte sem importância

# A ordem importa: o primeiro que reconhecer a página lê. Para um modelo novo, crie um módulo
# em layouts/ com reconhece(pagina) e ler(pagina, arquivo) e inclua-o aqui.
LAYOUTS = [danfse_nacional, nfse_municipal, nfcom, danfe_ocr, danfe, comprovante, guia, boleto, invoice, outros]

IMAGENS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
AVISO_OCR = "lido por OCR (documento escaneado ou foto) — conferir com o original"
PONTOS_LARGURA = 595.0  # páginas de OCR são convertidas para a largura de uma folha A4 em pontos


@dataclass
class Arquivo:
    """O que aconteceu com cada arquivo da pasta, para nenhum sumir em silêncio."""

    nome: str  # caminho relativo à pasta lida
    caminho: Path | None = None  # None = veio de dentro de um .zip
    paginas: int = 0
    documentos: list = field(default_factory=list)
    paginas_sem_leitura: list[int] = field(default_factory=list)  # anexos, continuações e páginas não reconhecidas
    situacao: str = ""


def ler_pdf(caminho: Path, usar_ocr: bool = True) -> list[Nota | Documento]:
    return ler_arquivo(caminho, usar_ocr).documentos


def ler_arquivo(caminho: Path, usar_ocr: bool = True, nome: str | None = None) -> Arquivo:
    arq = Arquivo(nome or caminho.name, caminho)
    try:
        if caminho.suffix.lower() in IMAGENS:
            with Image.open(caminho) as im:
                paginas = _por_ocr([im.copy()]) if usar_ocr else [None]
        else:
            paginas = _abrir_pdf(caminho, usar_ocr)
    except Exception as e:  # corrompido, protegido por senha etc.
        d = Documento(arq.nome, tipo="Não foi possível abrir")
        d.problemas.append(f"não foi possível abrir o arquivo: {e or type(e).__name__}")
        arq.documentos, arq.situacao = [d], "Erro ao abrir"
        return arq
    arq.paginas = len(paginas)

    escaneadas: list[int] = []  # páginas com imagem que não puderam ser lidas
    for i, pagina in enumerate(paginas, start=1):
        if pagina is None or len(pagina.texto.strip()) < 30:
            (arq.paginas_sem_leitura if pagina is not None and pagina.em_branco else escaneadas).append(i)
            continue

        if cartao.reconhece(pagina):  # a fatura usa todas as páginas seguintes
            _guardar(arq, cartao.ler([p for p in paginas[i - 1:] if p], arq.nome), i, pagina)
            break
        leitor = next((l for l in LAYOUTS if l.reconhece(pagina)), None)
        if leitor is None:
            arq.paginas_sem_leitura.append(i)
            continue
        try:
            d = leitor.ler(pagina, arq.nome)
        except Exception as e:
            d = Documento(arq.nome, tipo=leitor.NOME)
            d.problemas.append(f"erro ao ler: {type(e).__name__}: {e}")
        if _continuacao(arq.documentos, d):
            arq.paginas_sem_leitura.append(i)
            continue
        if isinstance(d, Nota):
            conferir(d)
        _guardar(arq, d, i, pagina)

    if escaneadas:  # sempre vira pendência, mesmo que o resto do arquivo tenha sido lido
        d = Documento(arq.nome, tipo="Escaneado sem leitura")
        quais = "documento escaneado" if len(paginas) == 1 else f"página(s) {', '.join(map(str, escaneadas))} escaneada(s)"
        motivo = "leitura de escaneados desligada" if not usar_ocr else ocr.indisponivel or "o OCR não conseguiu ler"
        d.problemas.append(f"{quais} sem leitura: {motivo} — abrir e conferir")
        _guardar(arq, d, escaneadas[0], None)

    if not arq.documentos:
        d = Documento(arq.nome, tipo="Não identificado")
        d.problemas.append("tipo de documento não reconhecido — abrir e conferir")
        texto = next((p.texto for p in paginas if p and p.texto.strip()), "")
        d.descricao = re.sub(r"\s+", " ", texto)[:200]
        _guardar(arq, d, 1, next((p for p in paginas if p), None))
        arq.paginas_sem_leitura = arq.paginas_sem_leitura[1:]
    return arq


def _guardar(arq: Arquivo, d, pagina: int, origem: PaginaCelulas | None) -> None:
    d.pagina = pagina
    if origem is not None and origem.ocr:
        d.ocr = True
        d.problemas.insert(0, AVISO_OCR)
    arq.documentos.append(d)


def _continuacao(anteriores: list, d) -> bool:
    """Folha 2 em diante da mesma nota, ou segunda via do mesmo boleto no mesmo arquivo."""
    if isinstance(d, Nota):
        return bool(d.chave_acesso) and any(isinstance(a, Nota) and a.chave_acesso == d.chave_acesso for a in anteriores)
    docs = [a for a in anteriores if isinstance(a, Documento)]
    if d.tipo in outros.ANEXOS and anteriores:  # relatório ou log junto do documento principal
        return True
    if d.categoria == "Invoice" and any(a.categoria == "Invoice" and a.numero == d.numero and a.tipo == d.tipo for a in docs):
        return True
    return d.categoria == "Boleto" and bool(d.linha_digitavel) and any(
        isinstance(a, Documento) and a.categoria == "Boleto" and a.linha_digitavel == d.linha_digitavel and a.data_vencimento == d.data_vencimento
        for a in anteriores)


# ----------------------------------------------------------------- páginas
def _abrir_pdf(caminho: Path, usar_ocr: bool) -> list[PaginaCelulas | None]:
    paginas: list[PaginaCelulas | None] = []
    imagens: dict[int, Image.Image] = {}
    with pdfplumber.open(caminho) as pdf:
        for i, page in enumerate(pdf.pages):
            p = PaginaCelulas(page)
            p.page = None
            paginas.append(p)
            if _escaneada(page, p.texto):
                im = page.to_image(resolution=200).original
                if _em_branco(im):
                    p.em_branco = True
                else:
                    imagens[i] = im
            page.close()
    if imagens:
        lidas = _por_ocr(list(imagens.values())) if usar_ocr else [None] * len(imagens)
        for i, p in zip(imagens, lidas):
            paginas[i] = p
    return paginas


def _em_branco(im: Image.Image) -> bool:
    """Verso de folha: quase nenhum ponto escuro."""
    tons = im.convert("L").histogram()
    return sum(tons[:160]) < sum(tons) * 0.0005


def _escaneada(page, texto: str) -> bool:
    """Quase sem texto e com imagem grande (ou sem texto nenhum)."""
    t = texto.strip()
    if len(t) < 30:
        return True
    area = float(page.width) * float(page.height)
    grande = any((im["x1"] - im["x0"]) * (im["bottom"] - im["top"]) > area * 0.35 for im in page.images)
    return len(t) < 250 and grande


_COMUNS = {"DE", "DO", "DA", "VALOR", "TOTAL", "DATA", "CNPJ", "NOTA", "FISCAL", "PARA", "NUMERO", "R$", "SAO", "PAULO", "CEP",
           "PAGAMENTO", "LTDA", "VENCIMENTO", "CPF", "SERIE", "COM", "EM", "ITENS", "CLIENTE"}


def _legivel(palavras: list[dict]) -> int:
    return sum(normalizar(w["text"]).strip(":.,") in _COMUNS for w in palavras)


def _corrigir(t: str) -> str:
    """Trocas típicas do OCR dentro de números: '1.040,OO' -> '1.040,00'; '25109/2026' -> '25/09/2026'."""
    if m := re.fullmatch(r"([0-3]\d)[/1,.]([01]\d)[/1,.](20\d\d)", t):
        return "/".join(m.groups())
    if re.fullmatch(r"[\dOolI.]*\d[\dOolI.]*,[\dOo]{2}", t) or re.fullmatch(r"\d{2}\.\d{3}\.\d{3}/[\dOoDlI]{4}-[\dOoDlI]{2}", t):
        return t.translate(str.maketrans("OoDlI", "00011"))
    return t


def _por_ocr(imagens: list[Image.Image]) -> list[PaginaCelulas | None]:
    lidas = ocr.reconhecer(imagens)
    if lidas is None:
        return [None] * len(imagens)
    saida: list[PaginaCelulas | None] = []
    for im, palavras in zip(imagens, lidas):
        if _legivel(palavras) < 5:  # escaneada de cabeça para baixo ou deitada: tenta girar
            giros = [im.rotate(g, expand=True) for g in (180, 90, 270)]
            opcoes = list(zip(giros, ocr.reconhecer(giros) or []))
            melhor = max(opcoes, key=lambda o: _legivel(o[1]), default=(im, palavras))
            if _legivel(melhor[1]) > _legivel(palavras):
                im, palavras = melhor
        f = PONTOS_LARGURA / im.width
        pontos = [{"text": _corrigir(w["text"]), **{k: w[k] * f for k in ("x0", "x1", "top", "bottom")}} for w in palavras]
        saida.append(PaginaCelulas(palavras_ocr=pontos, largura=PONTOS_LARGURA))
    return saida


# ----------------------------------------------------------------- pastas e zips
def listar_arquivos(pasta: Path) -> list[Path]:
    """Todos os arquivos da pasta e das subpastas, menos planilhas geradas por este programa."""
    return sorted(
        (p for p in pasta.rglob("*") if p.is_file() and not p.name.startswith(("~$", ".")) and not p.name.startswith("LEITURA - ")),
        key=lambda p: str(p.relative_to(pasta)).lower(),
    )


def ler_pasta(entrada: Path, progresso=None, usar_ocr: bool = True) -> list[Arquivo]:
    """Lê uma pasta (com subpastas) ou um .zip. progresso(i, total, nome) antes de cada arquivo."""
    temporarias: list[Path] = []
    try:
        fila: list[tuple[str, Path, bool]] = []  # (nome mostrado, caminho real, veio de zip)

        def incluir(raiz: Path, prefixo: str, de_zip: bool) -> None:
            for p in listar_arquivos(raiz):
                nome = prefixo + p.relative_to(raiz).as_posix()
                if p.suffix.lower() == ".zip":
                    abrir_zip(p, nome + "/")
                else:
                    fila.append((nome, p, de_zip))

        def abrir_zip(z: Path, prefixo: str) -> None:
            destino = Path(tempfile.mkdtemp(prefix="leitor_zip_"))
            temporarias.append(destino)
            with zipfile.ZipFile(z) as arq_zip:
                arq_zip.extractall(destino)
            incluir(destino, prefixo, True)

        if entrada.is_file():
            abrir_zip(entrada, "")
        else:
            incluir(entrada, "", False)

        fila.sort(key=lambda x: (x[2] and entrada.is_dir(), x[0].lower()))  # cópias de dentro de zip por último
        vistos: dict[str, str] = {}
        saida: list[Arquivo] = []
        for i, (nome, p, de_zip) in enumerate(fila, start=1):
            if progresso:
                progresso(i, len(fila), nome)
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h in vistos:
                arq = Arquivo(nome, p, situacao=f"Cópia idêntica de: {vistos[h]}")
            elif p.suffix.lower() == ".pdf" or p.suffix.lower() in IMAGENS:
                arq = ler_arquivo(p, usar_ocr, nome)
            else:
                arq = Arquivo(nome, p, situacao=f"Não lido (arquivo {p.suffix.upper().lstrip('.') or 'sem extensão'})")
            vistos.setdefault(h, nome)
            if de_zip:
                arq.caminho = None
            saida.append(arq)
        return saida
    finally:
        for t in temporarias:
            shutil.rmtree(t, ignore_errors=True)
