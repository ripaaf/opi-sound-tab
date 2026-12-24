# Compiles the audio engine. Needs gcc (MinGW-w64) on PATH. Only required when something in this folder changes.
param([string]$Out = "$(Split-Path $PSScriptRoot)\osp2\bin\osp_engine.dll")
$ErrorActionPreference = 'Stop'
$obj = Join-Path ([IO.Path]::GetTempPath()) "osp-engine-$PID"
New-Item -ItemType Directory -Force $obj | Out-Null
$rnn = "$PSScriptRoot\rnnoise"
$def = '-DUSE_WEIGHTS_FILE', '-DRNN_ENABLE_X86_RTCD', '-DCPU_INFO_BY_ASM', "-I$rnn", "-I$rnn\x86"
try {
    # Voice isolation. The fast versions are picked while running, so older processors work too.
    foreach ($f in Get-ChildItem "$rnn\*.c", "$rnn\x86\*.c") {
        $cpu = @(switch ($f.Name) { 'nnet_avx2.c' { '-mavx2', '-mfma', '-Wa,-muse-unaligned-vector-move' } 'nnet_sse4_1.c' { '-msse4.1' } default { '-msse2' } })
        gcc -O3 -w -c @cpu @def -o "$obj\$($f.BaseName).o" $f.FullName
        if ($LASTEXITCODE) { throw "engine build failed: $($f.Name)" }
    }
    Push-Location $rnn
    gcc -c -o "$obj\model.o" model.S
    Pop-Location
    if ($LASTEXITCODE) { throw 'engine build failed: model' }
    # The networks for the microphone. Once for every processor, once for those with AVX2.
    $net = '-O3', '-fno-math-errno', '-fno-trapping-math', '-ffp-contract=fast', '-Wall', '-Wextra', '-Wno-psabi'
    gcc @net -msse2 -c -o "$obj\net.o" "$PSScriptRoot\net\net.c"
    if (-not $LASTEXITCODE) { gcc @net -mavx2 -mfma '-Wa,-muse-unaligned-vector-move' -DNET_AVX2 -c -o "$obj\net_avx2.o" "$PSScriptRoot\net\net.c" }
    if (-not $LASTEXITCODE) { gcc -O3 -msse2 -fno-math-errno -fno-trapping-math -Wall -Wextra @def -c -o "$obj\echo.o" "$PSScriptRoot\echo.c" }
    if (-not $LASTEXITCODE) { gcc -O3 -msse2 -fno-math-errno -fno-trapping-math -Wall -Wextra -c -o "$obj\clean.o" "$PSScriptRoot\clean.c" }
    if ($LASTEXITCODE) { throw 'engine build failed: networks' }
    $ver = [regex]::Match((Get-Content -Raw "$(Split-Path $PSScriptRoot)\osp2\__init__.py"), "__version__ = '([\d.]+)'").Groups[1].Value
    "#define VER_NUMS $($ver -replace '\.', ','),0`n#define VER_TEXT `"$ver`"`n$(Get-Content -Raw "$PSScriptRoot\version.rc")" | Set-Content -Encoding ascii "$obj\ver.rc"
    windres -i "$obj\ver.rc" -o "$obj\ver.o"
    if ($LASTEXITCODE) { throw 'engine build failed: version' }
    gcc -O3 -msse2 -fno-math-errno -fno-trapping-math -fno-signed-zeros -fassociative-math -Wall -Wextra -shared -static -s -o $Out "$PSScriptRoot\engine.c" "$PSScriptRoot\decode.c" "$PSScriptRoot\window.c" (Get-ChildItem "$obj\*.o").FullName -lwinmm -lole32 -luuid
    if ($LASTEXITCODE) { throw 'engine build failed' }
} finally { Remove-Item -Recurse -Force $obj }
