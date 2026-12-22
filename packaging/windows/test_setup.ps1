# The Windows installer used for real, the way a person would: installed for the current user
# without administrator rights, run from the Start menu folder and from the PATH, installed again
# over itself (an update), and uninstalled. Runs in the packaging CI:
#
#   powershell -File packaging/windows/test_setup.ps1 ispbench-windows-x64-setup.exe
param([Parameter(Mandatory)][string]$Setup)
$ErrorActionPreference = "Stop"

$work = Join-Path $env:RUNNER_TEMP "setup-test"
New-Item -ItemType Directory -Force $work | Out-Null
$dir = Join-Path $env:LOCALAPPDATA "Programs\ISP Bench"
$cli = Join-Path $dir "ispbench.exe"
$gui = Join-Path $dir "ispbench-gui.exe"
$shortcut = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\ISP Bench.lnk"

function Invoke-Setup([string]$Exe, [string[]]$Arguments, [string]$Log) {
    $process = Start-Process -FilePath $Exe -ArgumentList ($Arguments + "/LOG=`"$Log`"") -PassThru -Wait
    if ($process.ExitCode -ne 0) {
        Get-Content $Log -ErrorAction SilentlyContinue | Select-Object -Last 40
        throw "exit $($process.ExitCode): $Exe $Arguments"
    }
}

function Invoke-Installed([string]$Exe, [string[]]$Arguments, [int]$TimeoutS) {
    $out = Join-Path $work "out.txt"
    $err = Join-Path $work "err.txt"
    $options = @{ FilePath = $Exe; PassThru = $true; NoNewWindow = $true
                  RedirectStandardOutput = $out; RedirectStandardError = $err }
    if ($Arguments) { $options.ArgumentList = $Arguments }
    $process = Start-Process @options
    $null = $process.Handle   # without it, ExitCode stays empty
    if (-not $process.WaitForExit($TimeoutS * 1000)) { $process.Kill(); throw "over $TimeoutS s: $Arguments" }
    $text = (Get-Content $out -Raw -Encoding utf8) + (Get-Content $err -Raw -Encoding utf8)
    if ($process.ExitCode -ne 0) { throw "exit $($process.ExitCode): $Exe $Arguments`n$text" }
    $text
}

function Get-UserPath { [Environment]::GetEnvironmentVariable("Path", "User") }

$quiet = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
Write-Output "==> install for this user, without administrator rights"
$before = Get-UserPath
Invoke-Setup $Setup $quiet (Join-Path $work "install.log")
foreach ($file in @($cli, $gui, (Join-Path $dir "unins000.exe"), $shortcut)) {
    if (-not (Test-Path $file)) { throw "missing after install: $file" }
}
$entries = (Get-UserPath) -split ";"
if ($entries -notcontains $dir) { throw "the install folder is not on the user's PATH: $(Get-UserPath)" }
Write-Output "installed in $dir; Start menu shortcut and PATH entry present"

$env:QT_QPA_PLATFORM = "offscreen"
Write-Output "==> version, from the PATH like in a new terminal"
$env:Path = "$(Get-UserPath);$([Environment]::GetEnvironmentVariable('Path', 'Machine'))"
$found = (Get-Command ispbench.exe -ErrorAction Stop).Source
if ($found -ne $cli) { throw "ispbench.exe on the PATH is $found, not $cli" }
$version = Invoke-Installed "ispbench.exe" @("--version") 120
Write-Output $version
if ($version -notmatch "ISP Bench") { throw "no version printed" }

Write-Output "==> doctor knows it came from the installer"
$report = Join-Path $work "doctor.json"
Invoke-Installed $cli @("doctor", "--output", $report) 120 | Out-Null
$doctor = Get-Content $report -Raw -Encoding utf8 | ConvertFrom-Json
Write-Output "install: $($doctor.install); ok: $($doctor.ok)"
if ($doctor.install -ne "setup") { throw "install kind is $($doctor.install), not setup" }

# .NET writes a byte-order mark before the first line here, which the command must ignore.
Write-Output "==> a simulated run, cancelled halfway through the control channel, as the window does"
$sim = Join-Path $work "sim.db"
$info = New-Object System.Diagnostics.ProcessStartInfo
$info.FileName = $cli
$info.Arguments = "run --simulate --profile quick --time-scale 0.3 --progress json --control --db `"$sim`""
$info.UseShellExecute = $false
$info.RedirectStandardInput = $true
$info.RedirectStandardOutput = $true
$info.CreateNoWindow = $true
$run = [System.Diagnostics.Process]::Start($info)
$status = $null
while (($line = $run.StandardOutput.ReadLine()) -ne $null) {
    if ($line -match '"event": "throughput"' -and $run.StandardInput.BaseStream.CanWrite) {
        $run.StandardInput.WriteLine("cancel"); $run.StandardInput.Flush(); $run.StandardInput.Close()
    }
    if ($line -match '"event": "finished"') { $status = ($line | ConvertFrom-Json).status }
}
if (-not $run.WaitForExit(120000)) { $run.Kill(); throw "the run did not stop" }
Write-Output "finished: $status (exit $($run.ExitCode))"
if ($status -ne "cancelled" -or $run.ExitCode -ne 130) { throw "cancel did not work" }

# A scenario on the Wi-Fi: this machine is on the cable, so the scheduled run ends at once, noting
# that it was skipped. Everything else is the real thing: the task, its program and arguments.
Write-Output "==> a campaign in the Task Scheduler, and what its task runs"
Invoke-Installed $cli @("scenario", "add", "Casa", "--medium", "wifi") 120 | Out-Null
Invoke-Installed $cli @("campaign", "add", "Teste", "--at", "00:00", "--days", "30") 120
$tasks = @(Get-ScheduledTask | Where-Object { $_.TaskName -like "ISPBench-campaign-*" })
if ($tasks.Count -ne 1) { throw "expected one task, found $($tasks.Count)" }
$settings = $tasks[0].Settings
if (-not $settings.StartWhenAvailable) { throw "a missed time would not be made up for" }
$action = $tasks[0].Actions[0]
Write-Output "task: $($action.Execute) $($action.Arguments)"
$database = Join-Path $env:LOCALAPPDATA "ispbench\ispbench.db"
python -c "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE campaign SET starts_on = date('now', '-1 day')\"); c.commit()" $database
if ($LASTEXITCODE -ne 0) { throw "could not move the start of the campaign" }
Invoke-Installed $action.Execute.Trim('"') @($action.Arguments) 180 | Out-Null
$list = Invoke-Installed $cli @("campaign", "list", "--json") 120 | ConvertFrom-Json
Write-Output "skipped: $($list[0].skipped); done: $($list[0].done)"
if ($list[0].skipped -ne 1) { throw "the scheduled run left no trace" }

Write-Output "==> the window opens and paints its first frame (offscreen)"
Invoke-Installed $gui @("--exit-on-open") 300

Write-Output "==> install again over itself (an update), with the app's data in place"
Invoke-Setup $Setup $quiet (Join-Path $work "update.log")
Invoke-Installed $cli @("--version") 120 | Out-Null
$count = (((Get-UserPath) -split ";") | Where-Object { $_ -eq $dir }).Count
if ($count -ne 1) { throw "the PATH entry appears $count times after the update" }

Write-Output "==> uninstall"
Invoke-Setup (Join-Path $dir "unins000.exe") $quiet (Join-Path $work "uninstall.log")
# The uninstaller finishes in a copy of itself: wait for the files and the PATH entry to go.
$deadline = (Get-Date).AddSeconds(90)
while (((Test-Path $cli) -or (((Get-UserPath) -split ";") -contains $dir)) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
}
foreach ($file in @($cli, $gui, $shortcut)) {
    if (Test-Path $file) { throw "still there after uninstall: $file" }
}
if (Get-ScheduledTask | Where-Object { $_.TaskName -like "ISPBench-campaign-*" }) {
    throw "a campaign stayed in the Task Scheduler after uninstall"
}
if (((Get-UserPath) -split ";") -contains $dir) { throw "the PATH entry stayed after uninstall" }
if ((Get-UserPath) -ne $before) { Write-Output "PATH before: $before`nPATH after: $(Get-UserPath)" }
Write-Output "installed, run, updated and uninstalled"
