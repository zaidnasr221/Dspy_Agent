$ErrorActionPreference = 'Stop'
$FacadePython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $FacadePython)) {
    throw 'Install the local environment using the README instructions first.'
}
& $FacadePython -m cwc_catalogue @args
exit $LASTEXITCODE
