$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Push-Location $repo
$failures = 0

function Write-Check([string]$Label, [bool]$Passed) {
    if ($Passed) { Write-Host "PASS  $Label" -ForegroundColor Green }
    else { Write-Host "FAIL  $Label" -ForegroundColor Red; $script:failures++ }
}

function Invoke-SilentCheck([string]$File, [string[]]$Arguments, [string]$WorkingDirectory = $repo) {
    Push-Location $WorkingDirectory
    try {
        & $File @Arguments *> $null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
    finally { Pop-Location }
}

try {
    $tracked = @(& git ls-files)
    $trackedEnv = $tracked | Where-Object { $_ -match '(^|/)\.env($|\.)' -and $_ -notmatch '(^|/)\.env\.example$' }
    Write-Check 'No .env file is tracked' (-not $trackedEnv)

    $secretPattern = 'AIza[0-9A-Za-z_-]{30,}|mongodb\+srv://[^\s"'']+:[^\s"'']+@|app_key\s*=\s*[A-Za-z0-9]{16,}|sk-[A-Za-z0-9]{24,}|SESSION_SECRET\s*=\s*[A-Za-z0-9+/=_-]{32,}'
    $textExtensions = @('.py','.ps1','.md','.txt','.json','.toml','.yaml','.yml','.ts','.tsx','.js','.jsx','.css','.html','.sh')
    $workingTreeSecret = $false
    foreach ($relative in $tracked) {
        if ($relative -match '(^|/)\.env($|\.)' -or [IO.Path]::GetExtension($relative) -notin $textExtensions) { continue }
        $absolute = Join-Path $repo $relative
        if ([IO.File]::Exists($absolute) -and [regex]::IsMatch([IO.File]::ReadAllText($absolute), $secretPattern)) { $workingTreeSecret = $true }
    }
    Write-Check 'No credential patterns in tracked text files' (-not $workingTreeSecret)

    $historyMatches = & git log --all -G $secretPattern --pretty=format:%H -- . ':(exclude).env' ':(exclude)**/.env' ':(exclude)**/.env.*' 2>$null
    Write-Check 'No credential patterns in reachable branch history' (-not $historyMatches)
    $historyEnv = & git log --all --name-only --pretty=format: -- .env '**/.env' .env.* '**/.env.*' 2>$null |
        Where-Object { $_ -match '(^|/)\.env($|\.)' -and $_ -notmatch '(^|/)\.env\.example$' }
    Write-Check 'No historical .env file in reachable branches' (-not $historyEnv)

    $pdfs = @(& git ls-files '*.pdf' '**/*.pdf')
    Write-Check 'No PDF assessment files are tracked' ($pdfs.Count -eq 0)

    $example = Join-Path $repo '.env.example'
    $exampleExists = Test-Path -LiteralPath $example
    $secretKeys = @('GEMINI_API_KEY','ADZUNA_APP_ID','ADZUNA_APP_KEY','JOOBLE_API_KEY','LANGSMITH_API_KEY','MONGODB_URI','SESSION_SECRET')
    $exampleContent = if ($exampleExists) { [IO.File]::ReadAllText($example) } else { '' }
    $secretValuesEmpty = $exampleExists
    foreach ($key in $secretKeys) {
        $match = [regex]::Match($exampleContent, "(?m)^$([regex]::Escape($key))=(.*)$")
        if (-not $match.Success -or $match.Groups[2].Value.Trim().Length -gt 0) { $secretValuesEmpty = $false }
    }
    $readme = [IO.File]::ReadAllText((Join-Path $repo 'README.md'))
    $allNamesDocumented = $exampleExists
    foreach ($line in ($exampleContent -split "`r?`n")) {
        if ($line -match '^([A-Z][A-Z0-9_]*)=') {
            $name = $Matches[1]
            if (-not $readme.Contains($name)) { $allNamesDocumented = $false }
        }
    }
    Write-Check '.env.example exists, credential values are empty, variables are documented' ($exampleExists -and $secretValuesEmpty -and $allNamesDocumented)

    $requiredSampleDirs = @('01_clear_data_analyst_bangalore','02_ambiguous_engineer_texas','03_degraded_mode_example')
    $sampleFiles = @('input.txt','brief.json','brief.md','stats.json','run_log.md','questions.md')
    $samplesComplete = $true
    foreach ($directory in $requiredSampleDirs) {
        foreach ($file in $sampleFiles) {
            if (-not (Test-Path -LiteralPath (Join-Path $repo "samples/$directory/$file"))) { $samplesComplete = $false }
        }
    }
    Write-Check 'Three required sample folders are complete' $samplesComplete

    Write-Check 'Python tests pass' (Invoke-SilentCheck 'python' @('-m','pytest','-q'))
    Write-Check 'Ruff is clean' (Invoke-SilentCheck 'python' @('-m','ruff','check','.'))
    $frontend = Join-Path $repo 'frontend'
    Write-Check 'Frontend lint passes' (Invoke-SilentCheck 'npm' @('run','lint') $frontend)
    Write-Check 'Frontend type-check passes' (Invoke-SilentCheck 'npm' @('run','type-check') $frontend)
    Write-Check 'Frontend build passes' (Invoke-SilentCheck 'npm' @('run','build') $frontend)

    $status = @(& git status --porcelain=v1)
    Write-Check 'Git worktree is clean' ($status.Count -eq 0)
    $remote = & git ls-remote --exit-code origin HEAD 2>$null
    Write-Check 'GitHub remote is reachable (read-only)' ($LASTEXITCODE -eq 0 -and $remote.Count -gt 0)
} finally {
    Pop-Location
}

Write-Host "Audit result: $($failures) failed check(s)."
if ($failures -gt 0) { exit 1 }
exit 0
