# EvidenceIQ local SQLite backup script (Windows PowerShell) with SHA-256 checksum.
param(
    [string]$DbPath = "c:\Users\prade\EvidenceIQ\backend\data\evidenceiq.db",
    [string]$BackupDir = "c:\Users\prade\EvidenceIQ\backups"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $DbPath)) {
    throw "Database file not found at $DbPath"
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$timestamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$dest = Join-Path $BackupDir "evidenceiq_$timestamp.db"

# Use Python sqlite3 online backup API (safe even under WAL mode)
& "c:\Users\prade\EvidenceIQ\backend\.venv\Scripts\python.exe" -c "import sqlite3; src=sqlite3.connect(r'$DbPath'); dst=sqlite3.connect(r'$dest'); src.backup(dst); dst.close(); src.close()"

$hash = (Get-FileHash -Path $dest -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $dest -Leaf)" | Set-Content -Path "$dest.sha256" -Encoding ASCII

Write-Host "Backup created: $dest"
Write-Host "SHA-256: $hash"
