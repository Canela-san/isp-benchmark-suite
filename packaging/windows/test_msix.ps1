# The MSIX installed for real: signed with a certificate made on this machine (Microsoft signs the
# Store one), installed, run through its aliases, run by the Task Scheduler, and removed. Runs in
# the packaging CI, which has administrator rights:
#
#   powershell -File packaging/windows/test_msix.ps1 FILE.msix SDK_FOLDER
param([Parameter(Mandatory)][string]$Msix, [Parameter(Mandatory)][string]$Sdk)
$ErrorActionPreference = "Stop"

$publisher = if ($env:ISPBENCH_STORE_PUBLISHER) { $env:ISPBENCH_STORE_PUBLISHER } else { "CN=ISP Bench Test" }
$work = Join-Path $env:RUNNER_TEMP "msix-test"
New-Item -ItemType Directory -Force $work | Out-Null

Write-Output "==> test certificate ($publisher)"
$certificate = New-SelfSignedCertificate -Type Custom -Subject $publisher -KeyUsage DigitalSignature `
    -FriendlyName "ISP Bench (CI test)" -CertStoreLocation "Cert:\CurrentUser\My" `
    -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
$cer = Join-Path $work "test.cer"
Export-Certificate -Cert $certificate -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation "Cert:\LocalMachine\TrustedPeople" | Out-Null

Write-Output "==> sign a copy and install"
$signed = Join-Path $work "signed.msix"
Copy-Item $Msix $signed -Force
& (Join-Path $Sdk "signtool.exe") sign /fd SHA256 /sha1 $certificate.Thumbprint $signed
if ($LASTEXITCODE -ne 0) { throw "signtool failed ($LASTEXITCODE)" }
Add-AppxPackage -Path $signed
$installed = Get-AppxPackage | Where-Object { $_.Publisher -eq $publisher }
if (-not $installed) { throw "the package is not among the installed ones" }
Write-Output "$($installed.PackageFullName) at $($installed.InstallLocation)"

# Through the names the package puts on the PATH (the aliases), like in a terminal.
$aliases = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps"
$cli = Join-Path $aliases "ispbench.exe"
$gui = Join-Path $aliases "ispbench-gui.exe"
foreach ($alias in @($cli, $gui)) { if (-not (Test-Path $alias)) { throw "alias missing: $alias" } }

function Invoke-Packaged([string]$Exe, [string[]]$Arguments, [int]$TimeoutS) {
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

$env:QT_QPA_PLATFORM = "offscreen"
Write-Output "==> version (alias ispbench.exe)"
$version = Invoke-Packaged $cli @("--version") 120
Write-Output $version
if ($version -notmatch "ISP Bench") { throw "no version printed" }

Write-Output "==> doctor knows it runs from the MSIX"
$report = Join-Path $work "doctor.json"
Invoke-Packaged $cli @("doctor", "--output", $report) 120 | Out-Null
$doctor = Get-Content $report -Raw -Encoding utf8 | ConvertFrom-Json
Write-Output "install: $($doctor.install); ok: $($doctor.ok)"
if ($doctor.install -ne "msix") { throw "install kind is $($doctor.install), not msix" }

Write-Output "==> a simulated run, a report and an export from the package"
$sim = Join-Path $work "sim.db"
Invoke-Packaged $cli @("run", "--simulate", "--profile", "standard", "--time-scale", "0.02", "--progress", "none", "--db", $sim) 300 | Out-Null
Invoke-Packaged $cli @("report", (Join-Path $work "relatorio.html"), "--db", $sim) 120 | Out-Null
Invoke-Packaged $cli @("export", (Join-Path $work "sim.jsonl"), "--db", $sim) 120 | Out-Null
if (-not (Test-Path (Join-Path $work "relatorio.html"))) { throw "no report" }

Write-Output "==> database inside the package's private folder"
$fixtures = Get-ChildItem (Join-Path $PSScriptRoot "..\..\tests\fixtures\legacy") -Filter "Dataset_*.jsonl" | ForEach-Object { $_.FullName }
$imported = Invoke-Packaged $cli (@("import-legacy") + $fixtures) 180
if ($imported -notmatch "8 me(di|asurements)") { throw "import failed:`n$imported" }
$private = Join-Path $env:LOCALAPPDATA "Packages\$($installed.PackageFamilyName)\LocalCache"
Write-Output "private data: $((Get-ChildItem -Recurse $private -Filter ispbench.db | Select-Object -First 1).FullName)"

Write-Output "==> the window opens and paints its first frame (alias ispbench-gui.exe, offscreen)"
Invoke-Packaged $gui @("--exit-on-open") 300

Write-Output "==> the Task Scheduler runs the alias (as a scheduled campaign will)"
$scheduled = Join-Path $work "scheduled.json"
$task = "ISPBench-CI-test"
$action = New-ScheduledTaskAction -Execute $cli -Argument "doctor --output `"$scheduled`""
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $task
$deadline = (Get-Date).AddSeconds(120)
while (-not (Test-Path $scheduled) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
$info = Get-ScheduledTaskInfo -TaskName $task
Unregister-ScheduledTask -TaskName $task -Confirm:$false
if (-not (Test-Path $scheduled)) { throw "the scheduled task did not write its report (last result $($info.LastTaskResult))" }
$fromTask = Get-Content $scheduled -Raw -Encoding utf8 | ConvertFrom-Json
Write-Output "scheduled run: install $($fromTask.install), last result $($info.LastTaskResult)"
if ($fromTask.install -ne "msix") { throw "the scheduled run did not run inside the package" }

Write-Output "==> remove"
Remove-AppxPackage $installed.PackageFullName
if (Get-AppxPackage | Where-Object { $_.Publisher -eq $publisher }) { throw "the package stayed installed" }
Write-Output "installed, run, scheduled and removed"
