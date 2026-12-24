# Builds everything into dist\: OSP2-Setup.exe (installer) and OSP2-Portable.exe (single file).
# Needs Python 3.10+ with requirements.txt and pyinstaller. Usage: powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root
if (Get-Command gcc -ErrorAction SilentlyContinue) { & "$root\native\build.ps1" } else { Write-Host 'gcc not found, using the engine that is already built' }
$jobs = foreach ($one in '1', '0') {
    Start-Job -ArgumentList $root, $one {
        param($root, $one)
        Set-Location $root
        $env:OSP2_ONEFILE = $one
        $env:SETUPTOOLS_USE_DISTUTILS = 'stdlib'
        $out = if ($one -eq '1') { 'dist' } else { 'build\folder' }
        cmd /c "python -m PyInstaller --noconfirm --log-level WARN --workpath build\work$one --distpath $out packaging\osp2.spec 2>&1"
        if ($LASTEXITCODE) { throw "PyInstaller failed ($one)" }
    }
}
$jobs | Wait-Job | Receive-Job
if ($jobs | Where-Object State -ne 'Completed') { throw 'build failed' }
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$refs = '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll', '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll', '/r:Microsoft.CSharp.dll'
$common = @('/nologo', '/target:winexe', '/optimize', '/codepage:65001', "/win32icon:osp2\ui\icon.ico", "/win32manifest:packaging\setup.manifest") + $refs
& $csc $common "/out:build\folder\app\Uninstall.exe" packaging\Setup.cs
if ($LASTEXITCODE) { throw 'uninstaller build failed' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
Remove-Item build\payload.zip -ErrorAction SilentlyContinue
[IO.Compression.ZipFile]::CreateFromDirectory("$root\build\folder\app", "$root\build\payload.zip", 'Optimal', $false)
& $csc $common "/resource:build\payload.zip,payload" "/out:dist\OSP2-Setup.exe" packaging\Setup.cs
if ($LASTEXITCODE) { throw 'installer build failed' }
Get-ChildItem dist\*.exe | ForEach-Object { '{0}  {1:N1} MB' -f $_.Name, ($_.Length / 1MB) }
