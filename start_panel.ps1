param([switch]$NoOpen, [switch]$LocalOnly)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$port = 8897
$listenHost = if ($LocalOnly) { '127.0.0.1' } else { '0.0.0.0' }
$url = "http://127.0.0.1:$port"
$logDir = Join-Path $root 'data\logs'
$outLog = Join-Path $logDir 'server.out.log'
$errLog = Join-Path $logDir 'server.err.log'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# 快捷方式经 Explorer 启动时 PATH 可能不含 Git；补上常见安装目录，同步远端才能执行 git。
$gitDirs = @(
    (Join-Path $env:ProgramFiles 'Git\cmd'),
    (Join-Path ${env:ProgramFiles(x86)} 'Git\cmd'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd')
)
foreach ($dir in $gitDirs) {
    if ($dir -and (Test-Path (Join-Path $dir 'git.exe'))) {
        $env:Path = "$dir;$env:Path"
        break
    }
}

function Test-Panel {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "$url/api/system" -TimeoutSec 2
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Show-Error([string]$message) {
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($message, 'Panel Metrics', 'OK', 'Error') | Out-Null
    } catch {
        Write-Output $message
    }
}

if (-not (Test-Panel)) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        # 端口已被占用但健康检查未通过，等待它完成启动，避免重复拉起。
        for ($i = 0; $i -lt 15; $i++) {
            Start-Sleep -Seconds 1
            if (Test-Panel) { break }
        }
        if (-not (Test-Panel)) {
            Show-Error "端口 $port 已被占用，但服务健康检查失败。请查看日志：`n$errLog"
            exit 1
        }
    } else {
        $siteIndex = Join-Path $root 'dist\pwa-site\index.html'
        if (-not (Test-Path $siteIndex)) {
            $nodeCandidates = @()
            $nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
            if ($nodeCommand) { $nodeCandidates += $nodeCommand.Source }
            $nodeCandidates += (Join-Path $env:ProgramFiles 'nodejs\node.exe')
            $runtimeBase = Join-Path $env:LOCALAPPDATA 'DoubaoWork\User Data\sandbox_runtime\bases'
            $nodeCandidates += Get-ChildItem -Path (Join-Path $runtimeBase '*\node\node.exe') -File -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending | Select-Object -ExpandProperty FullName
            $node = $nodeCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
            $npmCli = if ($node) { Join-Path (Split-Path $node) 'node_modules\npm\bin\npm-cli.js' } else { '' }
            if (-not $node -or -not (Test-Path $npmCli)) {
                Show-Error "未找到 Node.js 22 与 npm，无法构建前端。请先运行：npm ci；npm run build"
                exit 1
            }
            $env:Path = "$(Split-Path $node);$env:Path"
            if (-not (Test-Path (Join-Path $root 'frontend\node_modules'))) {
                & $node $npmCli ci --prefix (Join-Path $root 'frontend') >> $outLog 2>> $errLog
                if ($LASTEXITCODE -ne 0) { Show-Error "前端依赖安装失败，请查看日志：`n$errLog"; exit 1 }
            }
            & $node $npmCli run build --prefix (Join-Path $root 'frontend') >> $outLog 2>> $errLog
            if ($LASTEXITCODE -ne 0) { Show-Error "前端构建失败，请查看日志：`n$errLog"; exit 1 }
        }

        # 优先使用 Doubao 自带运行时的 pythonw，避免弹出黑色控制台窗口。
        $python = $null
        $runtimeBase = Join-Path $env:LOCALAPPDATA 'DoubaoWork\User Data\sandbox_runtime\bases'
        $patterns = @(
            (Join-Path $runtimeBase '*\python\pythonw.exe'),
            (Join-Path $runtimeBase '*\python\python.exe')
        )
        foreach ($pattern in $patterns) {
            $found = Get-ChildItem -Path $pattern -File -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending |
                Select-Object -First 1
            if ($found -and $found.Length -gt 0) {
                $python = $found.FullName
                break
            }
        }
        if (-not $python) {
            foreach ($name in @('pythonw.exe', 'python.exe')) {
                $command = Get-Command $name -ErrorAction SilentlyContinue
                if ($command -and $command.Source -and (Test-Path $command.Source)) {
                    $candidate = Get-Item -LiteralPath $command.Source
                    if ($candidate.Length -gt 0) {
                        $python = $candidate.FullName
                        break
                    }
                }
            }
        }
        if (-not $python) {
            Show-Error "找不到可用的 Python 运行时，无法启动 Panel Metrics。"
            exit 1
        }

        try {
            Start-Process -FilePath $python `
                -ArgumentList @('app.py', '--host', $listenHost) `
                -WorkingDirectory $root `
                -WindowStyle Hidden `
                -RedirectStandardOutput $outLog `
                -RedirectStandardError $errLog | Out-Null
        } catch {
            Show-Error "启动 Panel Metrics 失败：`n$($_.Exception.Message)`n`n日志：$errLog"
            exit 1
        }

        for ($i = 0; $i -lt 25; $i++) {
            Start-Sleep -Seconds 1
            if (Test-Panel) { break }
        }
        if (-not (Test-Panel)) {
            Show-Error "服务启动超时。请查看日志：`n$errLog"
            exit 1
        }
    }
}

if (-not $NoOpen) {
    Start-Process -FilePath $url | Out-Null
}
