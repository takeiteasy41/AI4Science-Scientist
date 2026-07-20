param(
    [Parameter(Mandatory = $true)]
    [string]$RepoRoot,
    [Parameter(Mandatory = $true)]
    [string]$PythonExe,
    [Parameter(Mandatory = $true)]
    [string]$LogDir,
    [string]$FirstInput = "4",
    [string]$SecondInput = "y"
)

$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$stdoutPath = Join-Path $LogDir "stdout.log"
$stderrPath = Join-Path $LogDir "stderr.log"
$pidPath = Join-Path $LogDir "pid.txt"

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $PythonExe
$psi.Arguments = "main.py"
$psi.WorkingDirectory = $RepoRoot
$psi.UseShellExecute = $false
$psi.RedirectStandardInput = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.CreateNoWindow = $true

$proc = New-Object System.Diagnostics.Process
$proc.StartInfo = $psi

$utf8 = [System.Text.UTF8Encoding]::new($false)
$stdoutWriter = [System.IO.StreamWriter]::new($stdoutPath, $false, $utf8)
$stderrWriter = [System.IO.StreamWriter]::new($stderrPath, $false, $utf8)

$stdoutSubscription = Register-ObjectEvent -InputObject $proc -EventName OutputDataReceived -Action {
    if ($EventArgs.Data -ne $null) {
        $using:stdoutWriter.WriteLine($EventArgs.Data)
        $using:stdoutWriter.Flush()
    }
}
$stderrSubscription = Register-ObjectEvent -InputObject $proc -EventName ErrorDataReceived -Action {
    if ($EventArgs.Data -ne $null) {
        $using:stderrWriter.WriteLine($EventArgs.Data)
        $using:stderrWriter.Flush()
    }
}

try {
    $proc.Start() | Out-Null
    Set-Content -Path $pidPath -Value $proc.Id -Encoding ascii

    $proc.BeginOutputReadLine()
    $proc.BeginErrorReadLine()

    Start-Sleep -Milliseconds 400
    $proc.StandardInput.WriteLine($FirstInput)
    $proc.StandardInput.Flush()

    Start-Sleep -Milliseconds 700
    $proc.StandardInput.WriteLine($SecondInput)
    $proc.StandardInput.Flush()

    $proc.WaitForExit()
}
finally {
    if ($stdoutSubscription) {
        Unregister-Event -SubscriptionId $stdoutSubscription.Id -ErrorAction SilentlyContinue
        Remove-Job -Id $stdoutSubscription.Id -Force -ErrorAction SilentlyContinue
    }
    if ($stderrSubscription) {
        Unregister-Event -SubscriptionId $stderrSubscription.Id -ErrorAction SilentlyContinue
        Remove-Job -Id $stderrSubscription.Id -Force -ErrorAction SilentlyContinue
    }
    $stdoutWriter.Close()
    $stderrWriter.Close()
}
