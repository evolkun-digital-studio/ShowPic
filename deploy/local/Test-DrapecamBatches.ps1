param(
    [ValidateRange(1, 10)][int]$FilesPerBatch = 3,
    [ValidateRange(1, 1000)][int]$StartAt = 1,
    [ValidateRange(1, 1000)][int]$EndAt = 1000,
    [ValidatePattern('^drapecam_[a-z0-9_]+_test$')][string]$DatabaseName = 'drapecam_batched_validation_test',
    [ValidateRange(2, 14)][int]$RedisDatabase = 13,
    [string]$PlanFile = 'docs/evidence/drapecam-ai/backend-partition-plan.json'
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
Push-Location -LiteralPath $projectRoot
try {
    $plan = Get-Content -LiteralPath $PlanFile -Raw | ConvertFrom-Json
    $targets = @($plan.remaining_files | Sort-Object)
    $taskDirectory = Join-Path $projectRoot '.tmp/test-batches'
    New-Item -ItemType Directory -Path $taskDirectory -Force | Out-Null
    $failedBatches = @()
    for ($offset = 0; $offset -lt $targets.Count; $offset += $FilesPerBatch) {
        $batchNumber = [int]($offset / $FilesPerBatch) + 1
        if ($batchNumber -lt $StartAt) { continue }
        if ($batchNumber -gt $EndAt) { break }
        $end = [Math]::Min($offset + $FilesPerBatch - 1, $targets.Count - 1)
        $targetFile = Join-Path $taskDirectory "batch-$batchNumber.txt"
        $targets[$offset..$end] | Set-Content -LiteralPath $targetFile
        $report = 'drapecam-backend-part-{0:D2}.xml' -f $batchNumber
        Write-Output "Validating local batch $batchNumber ($($end - $offset + 1) files)"
        & pwsh -NoProfile -File deploy/local/Test-DrapecamIntelligence.ps1 -DatabaseName $DatabaseName -RedisDatabase $RedisDatabase -TargetFile $targetFile -ReportName $report
        if ($LASTEXITCODE -ne 0) { $failedBatches += @{ batch = $batchNumber; exit_code = $LASTEXITCODE; report = $report } }
    }
    $summary = @{ start_at = $StartAt; end_at = $EndAt; failed_batches = @($failedBatches) }
    $summary | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath "docs/evidence/drapecam-ai/backend-batches-$StartAt-$EndAt.json"
} finally { Pop-Location }
if ($failedBatches.Count) { exit 1 }
exit 0
