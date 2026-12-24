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
    gcc -O3 -msse2 -fno-math-errno -fno-trapping-math -fno-signed-zeros -fassociative-math -Wall -Wextra -shared -static -s -o $Out "$PSScriptRoot\engine.c" "$PSScriptRoot\decode.c" "$PSScriptRoot\window.c" (Get-ChildItem "$obj\*.o").FullName -lwinmm -lole32 -luuid
    if ($LASTEXITCODE) { throw 'engine build failed' }
} finally { Remove-Item -Recurse -Force $obj }
