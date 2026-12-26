# boss CLI 的 PowerShell 原生命令补全。
$BossArgumentCompleter = {
    param($wordToComplete, $commandAst, $cursorPosition)

    $elements = @($commandAst.CommandElements | ForEach-Object { $_.Extent.Text })
    $command = if ($elements.Count -ge 2) { $elements[1] } else { "" }
    $isTopLevel = $elements.Count -eq 1 -or ($elements.Count -eq 2 -and $wordToComplete -ne "")
    $candidates = @()

    if ($isTopLevel) {
        if ($wordToComplete.StartsWith("-")) {
            $candidates = @("-h", "--help")
        } else {
            $candidates = @("kanban", "code", "service", "list-skills", "search-skills", "show-skill", "overview", "list-profiles", "doctor", "install-hooks", "link-claude-skills", "sync-skills", "build-system-prompt", "upgrade", "setup-runtime", "bun", "uv", "python", "node", "npm")
        }
    } else {
        switch ($command) {
            { $_ -in @("kanban", "code") } {
                $candidates = @("stop", "-p", "--port", "-h", "--help")
            }
            "service" {
                $subcommand = if ($elements.Count -ge 3) { $elements[2] } else { "" }
                $isServiceSub = $elements.Count -eq 2 -or ($elements.Count -eq 3 -and $wordToComplete -ne "")
                if ($isServiceSub) {
                    if ($wordToComplete.StartsWith("-")) {
                        $candidates = @("-h", "--help")
                    } else {
                        $candidates = @("start", "stop", "restart", "status", "run", "logs", "uninstall")
                    }
                } else {
                    switch ($subcommand) {
                        { $_ -in @("start", "restart") } {
                            $candidates = @("--at", "--interval", "--only-private", "--all", "-h", "--help")
                        }
                        "status" {
                            $candidates = @("--json", "-h", "--help")
                        }
                        "run" {
                            $candidates = @("--only-private", "--all", "-h", "--help")
                        }
                        "logs" {
                            $candidates = @("-n", "--lines", "-h", "--help")
                        }
                        { $_ -in @("stop", "uninstall") } {
                            $candidates = @("-h", "--help")
                        }
                    }
                }
            }
            "list-skills" {
                $candidates = @(& boss _complete skill-dirs $wordToComplete 2>$null)
            }
            "overview" {
                $options = @("--tree", "--json", "-i", "--interactive", "-h", "--help")
                if ($wordToComplete.StartsWith("-")) {
                    $candidates = $options
                } else {
                    $candidates = @(& boss _complete profiles $wordToComplete 2>$null) + $options
                }
            }
            "search-skills" {
                $candidates = @("--limit", "-h", "--help")
            }
            "doctor" {
                $candidates = @("-s", "--skill", "--all", "--include-synced", "--strict", "-h", "--help")
            }
            "install-hooks" {
                $candidates = @("--client", "--check", "-h", "--help")
            }
            "link-claude-skills" {
                $candidates = @("--replace-claude-skills", "-h", "--help")
            }
            "build-system-prompt" {
                $candidates = @("--replace-system-targets", "--no-link", "-h", "--help")
            }
            "sync-skills" {
                $candidates = @("--check", "--only-private", "-j", "--jobs", "-h", "--help")
            }
            "upgrade" {
                $candidates = @("--check", "-h", "--help")
            }
            "setup-runtime" {
                $candidates = @("-s", "--status", "-h", "--help")
            }
        }
    }

    $candidates |
        Where-Object { $_ -and $_.StartsWith($wordToComplete, [System.StringComparison]::OrdinalIgnoreCase) } |
        Sort-Object -Unique |
        ForEach-Object {
            [System.Management.Automation.CompletionResult]::new($_, $_, "ParameterValue", $_)
        }
}

# 同一终端重复加载时不重复注册补全器。
if (-not $global:BossCompletionIsRegistered) {
    Register-ArgumentCompleter -Native -CommandName boss -ScriptBlock $BossArgumentCompleter
    $global:BossCompletionIsRegistered = $true
}
