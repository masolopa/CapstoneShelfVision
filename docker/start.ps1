param(
    [ValidatePattern('^[a-z0-9][a-z0-9_-]*$')]
    [string]$ProjectName = 'regova-equipo',
    [switch]$PrepareOnly
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).ProviderPath
$stage = Join-Path $root '.docker-build-equipo'
if (Test-Path -LiteralPath $stage) {
    $item = Get-Item -LiteralPath $stage -Force
    if ($item.FullName -ne $stage -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'La carpeta de compilación no es una carpeta local del proyecto.'
    }
    Remove-Item -LiteralPath $stage -Recurse -Force
}
New-Item -ItemType Directory -Path $stage | Out-Null

$files = @(
    'package.json', 'package-lock.json',
    'index.html', 'tsconfig.json', 'tsconfig.app.json', 'tsconfig.node.json',
    'vite.config.ts', 'backend/requirements.txt', 'docker/bootstrap.py'
)
foreach ($file in $files) {
    $target = Join-Path $stage $file
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $root $file) -Destination $target
}
foreach ($folder in @('src', 'public', 'backend/app', 'backend/training')) {
    $target = Join-Path $stage $folder
    Copy-Item -LiteralPath (Join-Path $root $folder) -Destination $target -Recurse
}

Copy-Item -LiteralPath (Join-Path $root 'docker/Dockerfile.regova') -Destination (Join-Path $stage 'Dockerfile')
Copy-Item -LiteralPath (Join-Path $root 'docker/context.dockerignore') -Destination (Join-Path $stage '.dockerignore')

if ($PrepareOnly) { return }
Push-Location -LiteralPath $root
try {
    docker compose --env-file .env.regova -f compose.regova.yaml -p $ProjectName up --build -d
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    docker compose --env-file .env.regova -f compose.regova.yaml -p $ProjectName ps -a
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
