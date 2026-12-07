"""
Lê os documentos de uma pasta (notas fiscais, boletos, comprovantes, guias, invoices, fatura de
cartão, recibos) e gera uma planilha Excel com uma aba para cada tipo, as baixas e um resumo geral.
Aceita PDF, imagem e .zip, com subpastas. Funciona offline e sem IA.

Uso:
    LeitorDeNotas.exe                       -> abre uma janela para escolher a pasta
    (ou arraste a pasta, ou o .zip, para cima do LeitorDeNotas.exe)

    python ler_notas.py "C:\\caminho\\da\\pasta"            -> gera "LEITURA - <pasta>.xlsx" dentro da pasta
    python ler_notas.py "C:\\pasta" --saida resultado.xlsx
    python ler_notas.py "C:\\pasta" --sem-ocr               -> não tenta ler documentos escaneados
    python -m leitor_notas --criar-atalho                  -> cria o atalho na Área de Trabalho
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from leitor_notas import ocr
from leitor_notas.leitor import ler_pasta, listar_arquivos
from leitor_notas.planilha import salvar

TITULO = "Leitor de Notas e Documentos"


def salvar_planilha(arquivos, destino: Path):
    """Salva; se o arquivo estiver aberto no Excel, salva com outro nome em vez de falhar."""
    try:
        return salvar(arquivos, destino), destino
    except PermissionError:
        alternativo = destino.with_name(f"{destino.stem}_{datetime.now():%Y%m%d_%H%M%S}{destino.suffix}")
        return salvar(arquivos, alternativo), alternativo


def destino_padrao(entrada: Path) -> Path:
    pasta = entrada if entrada.is_dir() else entrada.parent
    nome = entrada.resolve().name if entrada.is_dir() else entrada.stem
    return pasta / f"LEITURA - {nome}.xlsx"


def entrada_valida(entrada: Path) -> bool:
    return entrada.is_dir() or (entrada.is_file() and entrada.suffix.lower() == ".zip")


def contagem(r) -> tuple[str, int, int]:
    """Texto com as quantidades por tipo, total OK e total para revisar."""
    from leitor_notas.modelo import Nota

    unicos = [d for d in r.documentos if not d.duplicado_de]
    nomes = [("notas fiscais", "Nota"), ("boletos e contas", "Boleto"), ("comprovantes", "Comprovante"), ("guias", "Guia"), ("invoices", "Invoice"), ("outros", "Outro")]
    qtd = {k: sum(("Nota" if isinstance(d, Nota) else d.categoria) == k for d in unicos) for _, k in nomes}
    ok = sum(d.status == "OK" for d in unicos)
    texto = " · ".join(f"{qtd[k]} {n}" for n, k in nomes if qtd[k])
    if ocr.indisponivel:
        texto += f"\n\nATENÇÃO: os documentos escaneados não foram lidos: {ocr.indisponivel}."
    return texto, ok, len(unicos) - ok


# ----------------------------------------------------------------- terminal
def modo_terminal(entrada: Path, saida: str | None, usar_ocr: bool) -> int:
    if not entrada_valida(entrada):
        print(f"Pasta ou .zip não encontrado: {entrada}")
        return 1
    arquivos = ler_pasta(entrada, lambda i, t, nome: print(f"[{i}/{t}] {nome}"), usar_ocr)
    if not any(a.documentos for a in arquivos):
        print(f"Nenhum PDF ou imagem encontrado em {entrada}")
        return 1
    r, destino = salvar_planilha(arquivos, Path(saida) if saida else destino_padrao(entrada))
    texto, ok, rev = contagem(r)
    print(f"\n{texto}\n{ok} conferidos (OK), {rev} para revisar.\nPlanilha: {destino}")
    for d in r.documentos:
        if d.status != "OK" and not d.duplicado_de:
            print(f"  REVISAR  {d.arquivo} (pág. {d.pagina}): {'; '.join(d.problemas)}")
    return 0


# ----------------------------------------------------------------- janelas
def modo_janela(entrada: Path | None, usar_ocr: bool) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(TITULO)
    root.resizable(False, False)
    root.withdraw()

    if entrada is None:
        escolhida = filedialog.askdirectory(title="Escolha a pasta com os documentos do cliente", parent=root)
        if not escolhida:
            return 0
        entrada = Path(escolhida)
    if not entrada_valida(entrada):
        messagebox.showerror(TITULO, f"Escolha uma pasta ou um arquivo .zip:\n{entrada}", parent=root)
        return 1
    if entrada.is_dir() and not listar_arquivos(entrada):
        messagebox.showwarning(TITULO, f"A pasta está vazia:\n{entrada}", parent=root)
        return 1

    # Janela de progresso
    root.deiconify()
    frame = ttk.Frame(root, padding=16)
    frame.pack()
    rotulo = ttk.Label(frame, text="Abrindo os arquivos…", width=80)
    rotulo.pack(anchor="w")
    barra = ttk.Progressbar(frame, length=540)
    barra.pack(pady=(8, 0))
    root.update()

    resultado: dict = {}

    def progresso(i, t, nome):
        texto = f"[{i}/{t}] {nome.split('/')[-1]}"
        root.after(0, lambda: (barra.configure(value=i - 1, maximum=t), rotulo.configure(text=texto[:90])))

    def trabalhar():
        try:
            arquivos = ler_pasta(entrada, progresso, usar_ocr)
            if any(a.documentos for a in arquivos):
                resultado["r"], resultado["destino"] = salvar_planilha(arquivos, destino_padrao(entrada))
        except Exception as e:  # mostra o erro em vez de fechar em silêncio
            resultado["erro"] = e
        root.after(0, terminar)

    def terminar():
        root.withdraw()
        if "erro" in resultado:
            messagebox.showerror(TITULO, f"Erro ao processar os documentos:\n{resultado['erro']}", parent=root)
        elif "r" not in resultado:
            messagebox.showwarning(TITULO, f"Nenhum PDF ou imagem encontrado em:\n{entrada}", parent=root)
        else:
            texto, ok, rev = contagem(resultado["r"])
            mensagem = f"{texto}\n\n✔ {ok} conferidos\n⚠ {rev} para revisar\n\nPlanilha salva em:\n{resultado['destino']}\n\nAbrir a planilha agora?"
            if messagebox.askyesno(TITULO, mensagem, parent=root):
                os.startfile(resultado["destino"])  # abre no Excel
        root.destroy()

    threading.Thread(target=trabalhar, daemon=True).start()
    root.mainloop()
    return 0


def criar_atalho() -> int:
    from leitor_notas import atalho

    try:
        print(f"Atalho criado: {atalho.criar()}")
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Não foi possível criar o atalho: {e}")
        print("Para abrir sem ele: py -V:3.14 -m leitor_notas")
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pasta", nargs="?", help="pasta (ou .zip) com os documentos")
    ap.add_argument("--saida", help='arquivo .xlsx de saída (padrão: "LEITURA - <pasta>.xlsx" dentro da pasta)')
    ap.add_argument("--sem-ocr", action="store_true", help="não ler documentos escaneados")
    ap.add_argument("--terminal", action="store_true", help="forçar o modo texto")
    ap.add_argument("--criar-atalho", action="store_true", help="criar o atalho na Área de Trabalho e sair")
    args = ap.parse_args()

    if args.criar_atalho:
        return criar_atalho()

    # O .exe roda sem console (sys.stdout é None): nesse caso usa janelas.
    tem_console = sys.stdout is not None
    if args.terminal or (tem_console and args.pasta):
        return modo_terminal(Path(args.pasta or "."), args.saida, not args.sem_ocr)
    return modo_janela(Path(args.pasta) if args.pasta else None, not args.sem_ocr)


if __name__ == "__main__":
    sys.exit(main())
