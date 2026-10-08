$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$frontendRoot = Join-Path $projectRoot "frontend"
$pnpmCommand = Get-Command pnpm -ErrorAction SilentlyContinue

if ($null -eq $pnpmCommand) {
    throw "未找到 pnpm。请先安装 Node.js 20.19+，再执行 npm install --global pnpm@11.25.0。"
}
$pnpm = $pnpmCommand.Source

Set-Location -LiteralPath $frontendRoot

if (-not (Test-Path -LiteralPath "node_modules")) {
    & $pnpm install --frozen-lockfile
}

& $pnpm run dev
