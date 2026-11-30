param(
    [Parameter(Mandatory)][string]$Payload,
    [string]$Cli,
    [switch]$Repeat
)

$ErrorActionPreference = 'Stop'
$dotnet = "$env:USERPROFILE\dotnet\dotnet.exe"
if (-not $Cli) { $Cli = "$Payload\cli\dotrec.dll" }
$files = @(Get-ChildItem "$Payload\journals" -Filter '*.journal.jsonl' | Sort-Object Name)
$expected = if ($Repeat) { 52 } else { 26 }
if ($files.Count -ne $expected) { throw "Expected $expected captured journals, found $($files.Count)" }
foreach ($file in $files) {
    if ($file.Name.StartsWith('gauntlet-modal-')) { $graphName = 'gauntlet-modal' }
    elseif ($file.Name.StartsWith('gauntlet-plain-')) { $graphName = 'gauntlet-plain' }
    else { throw "Unexpected fixture $($file.Name)" }
    $graph = "$Payload\tests\golden\real\$graphName.ir.json"
    foreach ($mode in @('strict', 'regression')) {
        $flags = @()
        if ($mode -eq 'strict') { $flags += '--strict' }
        $ErrorActionPreference = 'Continue'
        $output = & $dotnet $Cli replay $file.FullName --graph $graph --verify --accept-unverified @flags 2>&1
        $code = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        $report = ($output -join "`n") | ConvertFrom-Json
        $summary = [ordered]@{
            file=$file.Name; mode=$mode; exit=$code
        }
        if ($code -eq 0) {
            $summary['states'] = @($report.outcomes | Where-Object { $_ -ne $null }).Count
            $summary['unused'] = @($report.unusedDispatches | Where-Object { $_ -ne $null }).Count
            $summary['state_results'] = @(
                foreach ($state in $report.outcomes) {
                    $attempts = @(
                        foreach ($attempt in $state.outcome.attempts) {
                            $kind = if ($attempt.dispatch.kind) { $attempt.dispatch.kind } else { $attempt.dispatch }
                            [ordered]@{ path=$attempt.path; dispatch=$kind }
                        }
                    )
                    [ordered]@{
                        state=$state.state; outcome=$state.outcome.outcome
                        acceptedUnverified=$(if ($state.outcome.acceptedUnverified) { $state.outcome.acceptedUnverified } else { $false })
                        attempts=$attempts
                    }
                }
            )
        } else {
            if (-not $report.divergence) { throw "Missing replay divergence for $($file.Name) $mode" }
            $summary['divergence'] = $report.divergence
        }
        $summary | ConvertTo-Json -Depth 10 -Compress
    }
}
