"""Opens a file in the real Word, PowerPoint or Excel, invisibly, and returns what the app sees."""
import json
import subprocess
import winreg

SCRIPTS = {
    "Word": """
$app = New-Object -ComObject Word.Application; $app.DisplayAlerts = 0
try { $d = $app.Documents.Open($file, $false, $true)
  $r = @{ equations = $d.OMaths.Count; text = $d.Content.Text }
  $d.Close([ref]0) } finally { $app.Quit([ref]0) }""",
    # PowerPoint runs only once per user: leave it open if the user has something open in it.
    "PowerPoint": """
$app = New-Object -ComObject PowerPoint.Application
try { $d = $app.Presentations.Open($file, -1, 0, 0)
  $r = @{ slides = $d.Slides.Count; text = (@($d.Slides | % { $_.Shapes | % { $_.TextFrame.TextRange.Text } }) -join "`n") }
  $d.Close() } finally { if ($app.Presentations.Count -eq 0) { $app.Quit() } }""",
    "Excel": """
$app = New-Object -ComObject Excel.Application; $app.DisplayAlerts = $false
try { $d = $app.Workbooks.Open($file, 0, $true); $s = $d.Worksheets.Item(1)
  $r = @{ charts = $s.ChartObjects().Count; a1 = [string]$s.Range('A1').Text; b2 = $s.Range('B2').Value2; b2text = [string]$s.Range('B2').Text }
  $d.Close($false) } finally { $app.Quit() }""",
}


def installed(app: str) -> bool:
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{app}.Application"))
        return True
    except OSError:
        return False


def open_in(app: str, path) -> dict:
    script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              f"$file='{path}'; {SCRIPTS[app]}; $r | ConvertTo-Json -Compress")
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=55)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return json.loads(done.stdout.decode("utf-8"))
