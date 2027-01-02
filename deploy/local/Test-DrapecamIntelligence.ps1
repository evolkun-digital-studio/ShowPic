param(
    [ValidatePattern('^drapecam_[a-z0-9_]+_test$')][string]$DatabaseName = 'drapecam_validation_test',
    [switch]$All,
    [switch]$BootstrapTools,
    [string]$TargetFile = '',
    [ValidateRange(2, 14)][int]$RedisDatabase = 13,
    [ValidatePattern('^drapecam[0-9A-Za-z_.-]*\.xml$')][string]$ReportName = 'drapecam-validation.xml'
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
Push-Location -LiteralPath $projectRoot
try {
    $toolDirectory = Join-Path $projectRoot '.tmp/pytest-tools'
    if (-not (Test-Path -LiteralPath (Join-Path $toolDirectory 'pytest'))) {
        if (-not $BootstrapTools) { throw 'Test tools are missing. Run this script with -BootstrapTools to install the pinned pytest tools in the local Docker cache.' }
        New-Item -ItemType Directory -Path $toolDirectory -Force | Out-Null
        & docker compose run --rm --no-deps -v ./.tmp/pytest-tools:/pytest-tools api python -m pip install --target /pytest-tools pytest==8.3.4 pytest-asyncio==0.25.0
        if ($LASTEXITCODE -ne 0) { throw 'Could not install local test tools.' }
    }
    $exists = & docker compose exec -T db psql -U studio -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$DatabaseName'"
    if ($LASTEXITCODE -ne 0) { throw 'Local Docker Postgres is not available.' }
    if (($exists -join '').Trim() -ne '1') {
        & docker compose exec -T db createdb -U studio $DatabaseName
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated local test database.' }
    }
    $bucket = $DatabaseName.Replace('_', '-')
    $brokerDatabase = $RedisDatabase + 1
    if ($All -and -not $PSBoundParameters.ContainsKey('ReportName')) { $ReportName = 'drapecam-validation-all.xml' }
    $progressName = $ReportName.Replace('.xml', '.jsonl')
    $dockerArgs = @('compose', '-f', 'docker-compose.yml', '-f', 'docker-compose.override.yml',
        '-f', 'deploy/local/docker-compose.tests.yml', 'run', '--rm', '--no-deps', '-v', './backend:/repo/backend',
        '-v', './deploy/local:/test-runner', '-e', "DRAPECAM_TEST_PROGRESS=/repo/backend/$progressName",
        '-v', './.tmp/pytest-tools:/pytest-tools', '-w', '/repo/backend',
        '-e', 'PYTHONPATH=/pytest-tools:/repo/backend:/test-runner', '-e', "DATABASE_URL=postgresql+asyncpg://studio:studio@db:5432/$DatabaseName",
        '-e', "SYNC_DATABASE_URL=postgresql+psycopg://studio:studio@db:5432/$DatabaseName",
        '-e', 'ENVIRONMENT=test', '-e', 'INTELLIGENCE_ENABLED=false', '-e', 'OPENAI_API_KEY=',
        '-e', "REDIS_URL=redis://redis:6379/$RedisDatabase", '-e', "BROKER_URL=redis://redis:6379/$brokerDatabase",
        '-e', "S3_BUCKET=$bucket", '-e', 'S3_ENDPOINT_INTERNAL=http://minio:9000',
        '-e', 'S3_ENDPOINT_PUBLIC=http://minio:9000', '-e', 'S3_ACCESS_KEY=minioadmin', '-e', 'S3_SECRET_KEY=minioadmin',
        '-e', 'DB_POOL_SIZE=2', '-e', 'DB_MAX_OVERFLOW=1', '-e', 'DB_SYNC_POOL_SIZE=3', '-e', 'DB_SYNC_MAX_OVERFLOW=1',
        'api', 'python', '-m', 'pytest', '-p', 'pytest_progress', '-q', '--tb=short', '-o', 'faulthandler_timeout=120')
    if ($TargetFile) {
        $targetPath = (Resolve-Path -LiteralPath $TargetFile).Path
        if (-not $targetPath.StartsWith($projectRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Test target list must be inside the workspace.' }
        $targets = @(Get-Content -LiteralPath $targetPath | Where-Object { $_.Trim() })
        foreach ($target in $targets) {
            $filePart = ($target -split '::')[0]
            if (-not $filePart.StartsWith('tests/') -or $filePart.Contains('..') -or -not $filePart.EndsWith('.py')) { throw 'Only backend test paths are allowed.' }
        }
        $dockerArgs += $targets
    } elseif (-not $All) {
        $dockerArgs += @('tests/test_intelligence_events.py', 'tests/test_intelligence_lifecycle.py',
            'tests/test_intelligence_garment.py', 'tests/test_intelligence_embeddings.py', 'tests/test_garment_confirmation.py',
            'tests/test_fashion_sources.py', 'tests/test_fashion_trends.py', 'tests/test_intelligence_styling.py',
            'tests/test_online_intelligence.py', 'tests/test_style_preferences.py', 'tests/test_intelligence_ratings.py',
            'tests/test_intelligence_diagnostics.py', 'tests/test_learning_guards.py', 'tests/test_training_proof_privacy.py',
            'tests/test_intelligence_migrations.py', 'tests/test_reference_png_cache.py')
    }
    $dockerArgs += "--junitxml=$ReportName"
    & docker @dockerArgs
    $resultCode = $LASTEXITCODE
} finally { Pop-Location }
exit $resultCode
