"""
Leitura de PDFs organizados em células "rótulo em negrito / valor embaixo".

Em vez de procurar o valor no texto corrido (que fica ambíguo quando há campos
vazios), localizamos o rótulo na página e pegamos só as palavras que estão
dentro da célula dele: mesma coluna, abaixo do rótulo e acima do próximo rótulo.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pdfplumber

from .ocr import montar_linhas


def normalizar(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().upper()


def chave(s: str) -> str:
    """Forma de comparar rótulos: "C.N.P.J / C.P.F.", "CNPJ/CPF" e "CNPJ / CPF" viram "CNPJCPF"."""
    return re.sub(r"[^A-Z0-9+]", "", normalizar(s))


def _limpar(s: str) -> str:
    """Alguns geradores usam hífen "invisível" (U+00AD) no lugar de "-"."""
    return s.replace("\u00ad", "-").replace("\u2010", "-").replace("\u2011", "-").replace("\xa0", " ")


@dataclass
class Rotulo:
    texto: str
    norm: str
    x0: float
    x1: float
    top: float
    bottom: float


class PaginaCelulas:
    def __init__(self, page: pdfplumber.page.Page | None = None, palavras_ocr: list[dict] | None = None, largura: float = 0):
        """De uma página do PDF, ou das palavras reconhecidas por OCR numa imagem."""
        self.page = page
        self.em_branco = False
        self.ocr = palavras_ocr is not None
        if self.ocr:
            self.largura = largura
            self.palavras = [{**w, "fontname": "", "size": 6.0} for w in palavras_ocr]
            self.texto = "\n".join(" ".join(w["text"] for w in l) for l in montar_linhas(palavras_ocr))
        else:
            self.largura = float(page.width)
            tol = {}
            texto = page.extract_text() or ""
            # PDF em que as palavras saem coladas ("EMPRESATESTELTDA"): aperta a tolerância de espaço
            if len(texto) > 200 and len(texto.split()) / len(texto) < 0.09:
                tol = {"x_tolerance": 1}
                texto = page.extract_text(**tol) or ""
            self.palavras = page.extract_words(extra_attrs=["fontname", "size"], keep_blank_chars=False, **tol)
            for w in self.palavras:
                w["text"] = _limpar(w["text"])
            self.texto = _limpar(texto)
        self.definir_rotulos(lambda w: "bold" in w["fontname"].lower() and not re.search(r"^R\$|\d,\d{2}$", w["text"]))

    def definir_rotulos(self, eh_rotulo) -> None:
        """Diz como reconhecer um rótulo. Padrão: negrito (DANFSe). No DANFE: fonte menor."""
        self.negrito = [w for w in self.palavras if eh_rotulo(w)]
        self.normal = [w for w in self.palavras if not eh_rotulo(w)]
        self.rotulos = self._agrupar_rotulos(self.negrito)

    @staticmethod
    def _agrupar_rotulos(palavras: list[dict]) -> list[Rotulo]:
        """Junta palavras em negrito vizinhas na mesma linha numa frase (o rótulo)."""
        linhas: list[list[dict]] = []
        for w in sorted(palavras, key=lambda w: w["top"]):
            if linhas and w["top"] - linhas[-1][0]["top"] < 1.0:
                linhas[-1].append(w)
            else:
                linhas.append([w])
        palavras = [w for l in linhas for w in sorted(l, key=lambda w: w["x0"])]
        rotulos: list[Rotulo] = []
        atual: list[dict] = []

        def fechar():
            if atual:
                t = " ".join(w["text"] for w in atual)
                rotulos.append(
                    Rotulo(t, chave(t), atual[0]["x0"], atual[-1]["x1"], min(w["top"] for w in atual), max(w["bottom"] for w in atual))
                )

        for w in palavras:
            if atual and abs(w["top"] - atual[-1]["top"]) < 1.5 and w["x0"] - atual[-1]["x1"] < 6:
                atual.append(w)
            else:
                fechar()
                atual = [w]
        fechar()
        return rotulos

    def achar_rotulo(self, texto: str, depois_de: float = -1, antes_de: float = 1e9) -> Rotulo | None:
        alvo = chave(texto)
        candidatos = [r for r in self.rotulos if r.norm == alvo and depois_de < r.top < antes_de]
        if not candidatos:  # tolera rótulo quebrado em mais de uma frase ou com sufixo
            candidatos = [r for r in self.rotulos if r.norm.startswith(alvo) and depois_de < r.top < antes_de]
        return min(candidatos, key=lambda r: r.top) if candidatos else None

    def achar_frase(self, texto: str, depois_de: float = -1, antes_de: float = 1e9) -> Rotulo | None:
        """Procura a frase em TODAS as palavras, sem olhar fonte nem tamanho. Serve para os
        títulos dos quadros (que cada emissor desenha de um tamanho) e para rótulos que o
        agrupamento juntou com o vizinho."""
        alvo = chave(texto)
        achados = []
        for linha in self._linhas():
            for i in range(len(linha)):
                acum = ""
                for j in range(i, len(linha)):
                    if j > i and linha[j]["x0"] - linha[j - 1]["x1"] > 12:
                        break
                    acum += chave(linha[j]["text"])
                    if not alvo.startswith(acum):
                        break
                    if acum == alvo:
                        ws = linha[i : j + 1]
                        r = Rotulo(" ".join(w["text"] for w in ws), alvo, ws[0]["x0"], ws[-1]["x1"], min(w["top"] for w in ws), max(w["bottom"] for w in ws))
                        if depois_de < r.top < antes_de:
                            achados.append(r)
                        break
        return min(achados, key=lambda r: r.top) if achados else None

    def _linhas(self) -> list[list[dict]]:
        if not hasattr(self, "_cache_linhas") or self._cache_linhas[0] != len(self.palavras):
            linhas: list[list[dict]] = []
            for w in sorted(self.palavras, key=lambda w: w["top"]):
                if linhas and abs(w["top"] - linhas[-1][0]["top"]) < 2:
                    linhas[-1].append(w)
                else:
                    linhas.append([w])
            self._cache_linhas = (len(self.palavras), [sorted(l, key=lambda w: w["x0"]) for l in linhas])
        return self._cache_linhas[1]

    def valor(self, texto_rotulo: str, depois_de: float = -1, antes_de: float = 1e9, linhas: int | None = None) -> str | None:
        """Texto da célula do rótulo. None = rótulo não existe; '' = célula vazia."""
        r = self.achar_rotulo(texto_rotulo, depois_de, antes_de)
        if r is None:
            return None
        return self.valor_do_rotulo(r, linhas)

    def valor_do_rotulo(self, r: Rotulo, linhas_max: int | None = None) -> str:
        # Limite direito: próximo rótulo na mesma linha
        mesma_linha = [o for o in self.rotulos if abs(o.top - r.top) < 3 and o.x0 > r.x1]
        direita = min((o.x0 for o in mesma_linha), default=self.largura)
        # Limite inferior: a próxima linha de rótulos da página, em qualquer coluna.
        # (O valor de uma célula larga, como o nome, pode avançar sob a coluna vizinha;
        # por isso não basta olhar só os rótulos da mesma coluna.)
        abaixo = [o for o in self.rotulos if o.top > r.bottom + 0.5]
        fundo = min((o.top for o in abaixo), default=r.bottom + 40)

        ws = [
            w for w in self.normal
            if r.bottom - 0.5 <= w["top"] < fundo - 0.5 and r.x0 - 1.5 <= w["x0"] < direita - 1
        ]
        ws.sort(key=lambda w: (round(w["top"], 0), w["x0"]))
        linhas: list[list[str]] = []
        ultimo_top = None
        for w in ws:
            if ultimo_top is None or abs(w["top"] - ultimo_top) > 1.5:
                linhas.append([])
                ultimo_top = w["top"]
            linhas[-1].append(w["text"])
        if linhas_max:
            linhas = linhas[:linhas_max]
        return " ".join(" ".join(l) for l in linhas).strip()
