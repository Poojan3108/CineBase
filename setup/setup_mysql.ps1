# CineBase one-time MySQL setup. Run in an ADMINISTRATOR PowerShell:
#   powershell -ExecutionPolicy Bypass -File C:\CineBase\setup\setup_mysql.ps1
#
# 1. Edits my.ini [mysqld]: innodb_buffer_pool_size=4G, innodb_redo_log_capacity=2G,
#    local_infile=1 (a timestamped backup of my.ini is made first)
# 2. Restarts the MySQL80 service
# 3. Creates MySQL user 'cinebase'@'localhost' with rights on cinebase_small / cinebase_full
#    (asks for the MySQL root password and a new password for cinebase)
# 4. Writes the cinebase password into C:\CineBase\.env

$ErrorActionPreference = "Stop"
$ini     = "C:\ProgramData\MySQL\MySQL Server 8.0\my.ini"
$mysql   = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
$service = "MySQL80"
$root    = Split-Path $PSScriptRoot -Parent
$envFile = Join-Path $root ".env"

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Please run this script from an Administrator PowerShell window." }

# ---- 1. my.ini --------------------------------------------------------------
$backup = "$ini.cinebase-backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
Copy-Item $ini $backup
Write-Host "Backed up my.ini to $backup"

$settings = [ordered]@{
    "innodb_buffer_pool_size"  = "4G"
    "innodb_redo_log_capacity" = "2G"
    "local_infile"             = "1"
}
$lines = [System.Collections.Generic.List[string]](Get-Content $ini)
$mysqldIdx = $lines.FindIndex([Predicate[string]]{ param($l) $l.Trim() -eq "[mysqld]" })
if ($mysqldIdx -lt 0) { throw "[mysqld] section not found in my.ini" }

foreach ($key in $settings.Keys) {
    $line = "$key=$($settings[$key])"
    $idx = $lines.FindIndex([Predicate[string]]{ param($l) $l -match "^\s*$key\s*=" })
    if ($idx -ge 0) { $lines[$idx] = $line } else { $lines.Insert($mysqldIdx + 1, $line) }
    Write-Host "  set $line"
}
# my.ini written by the MySQL installer is ANSI; keep it that way (no BOM).
[IO.File]::WriteAllLines($ini, $lines, (New-Object System.Text.UTF8Encoding($false)))

# ---- 2. restart ---------------------------------------------------------------
Write-Host "Restarting $service ..."
Restart-Service $service
Start-Sleep -Seconds 3
if ((Get-Service $service).Status -ne "Running") {
    Copy-Item $backup $ini -Force
    Start-Service $service
    throw "MySQL did not start with the new settings; my.ini was restored from backup."
}
Write-Host "MySQL is running."

# ---- 3. cinebase user ---------------------------------------------------------
$sec  = Read-Host "Choose a password for the new MySQL user 'cinebase'" -AsSecureString
$pass = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
if ([string]::IsNullOrEmpty($pass)) { throw "Password must not be empty." }
$sqlPass = $pass.Replace("\", "\\").Replace("'", "\'")

$sql = @"
CREATE USER IF NOT EXISTS 'cinebase'@'localhost' IDENTIFIED BY '$sqlPass';
ALTER USER 'cinebase'@'localhost' IDENTIFIED BY '$sqlPass';
GRANT ALL PRIVILEGES ON cinebase_small.* TO 'cinebase'@'localhost';
GRANT ALL PRIVILEGES ON cinebase_full.*  TO 'cinebase'@'localhost';
FLUSH PRIVILEGES;
"@
Write-Host "Now enter the MySQL ROOT password when prompted:"
& $mysql -u root -p -e $sql
if ($LASTEXITCODE -ne 0) { throw "Creating the cinebase user failed (wrong root password?)." }
Write-Host "User 'cinebase'@'localhost' is ready."

# ---- 4. .env --------------------------------------------------------------------
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root ".env.example") $envFile }
$envLines = [System.Collections.Generic.List[string]](Get-Content $envFile)
$i = $envLines.FindIndex([Predicate[string]]{ param($l) $l -match "^MYSQL_PASSWORD=" })
if ($i -ge 0) { $envLines[$i] = "MYSQL_PASSWORD=$pass" } else { $envLines.Add("MYSQL_PASSWORD=$pass") }
[IO.File]::WriteAllLines($envFile, $envLines, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Wrote MYSQL_PASSWORD to $envFile"
Write-Host "`nDone. Back in Claude Code, ask it to verify the MySQL setup."
