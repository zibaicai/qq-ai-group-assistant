@echo off
cd /d %~dp0..
git config core.hooksPath .githooks
if errorlevel 1 (
  echo Failed to enable local git hooks.
  exit /b 1
)
echo Local git hooks enabled ^(core.hooksPath=.githooks^).
echo   pre-commit: python lint_imports.py
echo   pre-push  : python run_tests.py
echo Emergency bypass: set QQ_SKIP_HOOKS=1, or use --no-verify ^(not recommended^).
