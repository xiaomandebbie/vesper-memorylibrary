$ErrorActionPreference = "Stop"

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$listener = Join-Path $root "scripts\wechat_update_listener.py"
if (-not (Test-Path -LiteralPath $listener)) {
    throw "Listener script not found: $listener"
}

$found = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if (-not $found) { throw "pythonw.exe was not found in PATH." }
$pythonw = $found.Source

$startup = [Environment]::GetFolderPath("Startup")
$linkPath = Join-Path $startup "MemoryLibraryWechatUpdateListener.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($linkPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = '-u "' + $listener + '"'
$shortcut.WorkingDirectory = $root
$shortcut.WindowStyle = 7
$shortcut.Description = "Memory Library WeChat update listener"
$shortcut.Save()

Write-Output "Startup listener installed: $linkPath"
