"""
OCR para páginas escaneadas e fotos, usando o reconhecedor que já vem no Windows 10/11
(Windows.Media.Ocr). Roda no próprio computador, sem internet. Se não estiver disponível,
devolve None e o documento sai como "escaneado".

O OCR pode trocar um dígito. Por isso todo documento lido assim sai como REVISAR.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_SCRIPT = r"""
param([string]$dir)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false
[Threading.Thread]::CurrentThread.CurrentCulture=[Globalization.CultureInfo]::InvariantCulture
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Wait-Op($op,$tipo){$t=$asTask.MakeGenericMethod($tipo).Invoke($null,@($op));$null=$t.Wait();$t.Result}
$motor=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if($null -eq $motor){exit 3}
foreach($f in (Get-ChildItem -LiteralPath $dir -Filter *.png | Sort-Object Name)){
  $arq=Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
  $st=Wait-Op ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $dec=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($st)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bmp=Wait-Op ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $res=Wait-Op ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
  "#`t$($f.BaseName)"
  foreach($l in $res.Lines){foreach($w in $l.Words){$b=$w.BoundingRect
    [string]::Join("`t",@([string]$b.X,[string]$b.Y,[string]$b.Width,[string]$b.Height,$w.Text))}}
  $st.Dispose()
}
"""

LADO_MAXIMO = 2600  # limite do reconhecedor do Windows
indisponivel = ""  # preenchido quando o OCR não roda neste computador: o motivo, para mostrar ao usuário


def _powershell() -> str:
    """Caminho completo: não depende do PATH do computador."""
    p = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return str(p) if p.exists() else "powershell"


def reconhecer(imagens: list) -> list[list[dict]] | None:
    """imagens: lista de PIL.Image. Devolve, para cada uma, as palavras com posição em pixels
    da imagem original. None = OCR indisponível neste computador."""
    global indisponivel
    if os.name != "nt" or not imagens:
        return None
    pasta = Path(tempfile.mkdtemp(prefix="leitor_ocr_"))
    try:
        escalas = []
        for i, im in enumerate(imagens):
            im = im.convert("RGB")
            esc = min(1.0, LADO_MAXIMO / max(im.size))
            if max(im.size) < 1400:
                esc = 2.0  # print de tela: ampliar melhora muito a leitura
            if esc != 1.0:
                im = im.resize((max(1, int(im.width * esc)), max(1, int(im.height * esc))))
            im.save(pasta / f"{i:04d}.png")
            escalas.append(esc)
        script = pasta / "ocr.ps1"
        script.write_text(_SCRIPT, encoding="utf-8-sig")
        r = subprocess.run(
            [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), str(pasta)],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0:
            indisponivel = ("falta no Windows o pacote de idioma com reconhecimento de texto" if r.returncode == 3
                            else "o Windows não deixou rodar o reconhecedor de texto (PowerShell bloqueado?)")
            return None
        indisponivel = ""
        saida: list[list[dict]] = [[] for _ in imagens]
        atual = None
        for linha in r.stdout.decode("utf-8", "replace").splitlines():
            c = linha.split("\t")
            if c[0] == "#":
                atual = int(c[1])
            elif len(c) == 5 and atual is not None:
                x, y, w, h = (float(v) / escalas[atual] for v in c[:4])
                saida[atual].append({"text": c[4], "x0": x, "x1": x + w, "top": y, "bottom": y + h})
        return saida
    except OSError:
        indisponivel = "o reconhecedor de texto do Windows não foi encontrado"
        return None
    except (subprocess.SubprocessError, ValueError):
        return None
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def montar_linhas(palavras: list[dict]) -> list[list[dict]]:
    """Agrupa palavras em linhas visuais (mesma altura), da esquerda para a direita."""
    linhas: list[list[dict]] = []
    for w in sorted(palavras, key=lambda w: (w["top"] + w["bottom"]) / 2):
        meio = (w["top"] + w["bottom"]) / 2
        if linhas:
            u = linhas[-1]
            meio_u = sum((p["top"] + p["bottom"]) / 2 for p in u) / len(u)
            alt = sum(p["bottom"] - p["top"] for p in u) / len(u)
            if abs(meio - meio_u) < alt * 0.5:
                u.append(w)
                continue
        linhas.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in linhas]
