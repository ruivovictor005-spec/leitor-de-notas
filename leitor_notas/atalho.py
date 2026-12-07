"""Cria na Área de Trabalho o atalho que abre o programa pelo Python instalado no computador."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .ocr import _powershell

NOME = "Leitor de Notas.lnk"

# Os caminhos vão por variável de ambiente: assim acentos, espaços e aspas não quebram o comando.
_COMANDO = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false
$pasta=$env:LEITOR_DESTINO
if(-not $pasta){$pasta=[Environment]::GetFolderPath('Desktop')}
$lnk=Join-Path $pasta $env:LEITOR_NOME
$s=(New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath=$env:LEITOR_PYTHONW
$s.Arguments='-m leitor_notas'
$s.WorkingDirectory=$env:USERPROFILE
$s.IconLocation="$env:SystemRoot\System32\imageres.dll,-102"
$s.Description='Leitor de Notas e Documentos'
$s.Save()
$lnk
"""


def criar(destino: Path | None = None) -> Path:
    """Cria (ou atualiza) o atalho e devolve o caminho. destino: pasta; padrão = Área de Trabalho."""
    if os.name != "nt":
        raise OSError("o atalho só pode ser criado no Windows")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        raise OSError(f"não encontrei {pythonw}")
    ambiente = os.environ | {
        "LEITOR_PYTHONW": str(pythonw),
        "LEITOR_NOME": NOME,
        "LEITOR_DESTINO": str(destino) if destino else "",
    }
    r = subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-Command", _COMANDO],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=ambiente,
    )
    if r.returncode != 0:
        raise OSError(r.stderr.decode("utf-8", "replace").strip() or "o Windows não deixou criar o atalho")
    return Path(r.stdout.decode("utf-8", "replace").strip())
