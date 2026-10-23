# Pre-commit hygiene hook (PowerShell).
# Invoked by git via scripts/pre-commit (sh shim) when core.hooksPath=scripts.
#
# Behavior:
#   1. Auto-clean pure-temp dirs (__pycache__/) and stray .pyc/.pyo files anywhere
#      in the working tree (excluding .git/ and any virtualenv path).
#   2. Reject the commit if any STAGED path matches the denylist
#      (.venv/, venv/, env/, *.log, OS junk, .claude/cache+local+lock).
#
# This hook does NOT enforce a file-size threshold (per user preference).
# To bypass in an emergency: git commit --no-verify (forbidden by CLAUDE.md
# without explicit user authorization — see "WHAT YOU MAY NOT DO").

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# 1. Auto-clean pure-temp artifacts (delete from disk; unstage if staged)
# ---------------------------------------------------------------------------

$excludePathRegex = '\\\.git\\|\\\.venv\\|\\venv\\|\\env\\'

# __pycache__ directories
$pyCacheDirs = Get-ChildItem -Path . -Recurse -Force -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch $excludePathRegex }

foreach ($dir in $pyCacheDirs) {
    Remove-Item -LiteralPath $dir.FullName -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "[pre-commit] removed $($dir.FullName)"
}

# Stray *.pyc / *.pyo files outside excluded paths
$strayBytecode = @()
$strayBytecode += Get-ChildItem -Path . -Recurse -Force -File -Filter '*.pyc' -ErrorAction SilentlyContinue
$strayBytecode += Get-ChildItem -Path . -Recurse -Force -File -Filter '*.pyo' -ErrorAction SilentlyContinue
$strayBytecode = $strayBytecode | Where-Object { $_.FullName -notmatch $excludePathRegex }

foreach ($f in $strayBytecode) {
    Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
    Write-Host "[pre-commit] removed $($f.FullName)"
}

# Unstage any __pycache__ / .pyc / .pyo paths that were staged before cleanup.
# --ignore-unmatch means it's a no-op if nothing matches.
& git rm --cached -r --quiet --ignore-unmatch '*__pycache__*' 2>$null | Out-Null
& git rm --cached --quiet --ignore-unmatch '*.pyc' '*.pyo' 2>$null | Out-Null

# ---------------------------------------------------------------------------
# 2. Reject staged paths matching the denylist
# ---------------------------------------------------------------------------

$staged = & git diff --cached --name-only

if ($null -eq $staged -or $staged.Count -eq 0) {
    exit 0
}

$denyPatterns = @(
    @{ pattern = '^\.venv/';                    reason = 'virtualenv directory'        },
    @{ pattern = '^venv/';                      reason = 'virtualenv directory'        },
    @{ pattern = '^env/';                       reason = 'virtualenv directory'        },
    @{ pattern = '\.log$';                      reason = 'log file (regenerable)'      },
    @{ pattern = '(^|/)\.DS_Store$';            reason = 'macOS junk'                  },
    @{ pattern = '(^|/)Thumbs\.db$';            reason = 'Windows junk'                },
    @{ pattern = '(^|/)desktop\.ini$';          reason = 'Windows junk'                },
    @{ pattern = '^\.claude/cache/';            reason = 'Claude Code cache'           },
    @{ pattern = '^\.claude/local/';            reason = 'Claude Code local state'     },
    @{ pattern = '^\.claude/.*\.lock$';         reason = 'Claude Code lock file'       },
    @{ pattern = '(^|/)credentials\.json$';     reason = 'OAuth client secret'         },
    @{ pattern = '(^|/)gmail_token\.json$';     reason = 'OAuth token'                 },
    @{ pattern = '(^|/)token\.json$';           reason = 'OAuth token'                 },
    @{ pattern = '(^|/)\.env(\..*)?$';          reason = 'environment secrets file'    }
)

$violations = New-Object System.Collections.Generic.List[object]

foreach ($file in $staged) {
    foreach ($d in $denyPatterns) {
        if ($file -match $d.pattern) {
            $violations.Add([PSCustomObject]@{ File = $file; Reason = $d.reason })
            break
        }
    }
}

if ($violations.Count -gt 0) {
    Write-Host ''
    Write-Host '[pre-commit] COMMIT REJECTED — staged files match the denylist:' -ForegroundColor Red
    foreach ($v in $violations) {
        Write-Host ('  - {0,-60} ({1})' -f $v.File, $v.Reason) -ForegroundColor Red
    }
    Write-Host ''
    Write-Host 'Fix:' -ForegroundColor Yellow
    Write-Host '  git rm --cached -r <path>      # untrack the offending file/dir'
    Write-Host '  Then ensure .gitignore covers it before re-committing.'
    Write-Host ''
    Write-Host 'Bypass (forbidden without user authorization per CLAUDE.md):'
    Write-Host '  git commit --no-verify'
    exit 1
}

exit 0
