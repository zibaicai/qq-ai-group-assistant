$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
git config core.hooksPath .githooks
$mode = git config --get core.hooksPath
Write-Host "Local git hooks enabled (core.hooksPath=$mode)."
Write-Host "  pre-commit: python lint_imports.py"
Write-Host "  pre-push  : python run_tests.py"
Write-Host "Emergency bypass: set QQ_SKIP_HOOKS=1, or use --no-verify (not recommended)."
