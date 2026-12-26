# Starts the previous Windows build, then puts the newest one in the same folder and starts that, as
# an update on a PC does. result/STATUS says whether both stayed open; pictures and the app's own log
# are beside it.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force result, app | Out-Null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing

function Shot($name) {
    try {
        $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
        $bmp.Save((Join-Path $PWD "result/$name.png"))
    } catch { "no picture: $_" }
}

function Try-Build($name) {
    $zip = Get-ChildItem "$name/*-win64.zip" | Select-Object -First 1
    Expand-Archive -Path $zip.FullName -DestinationPath app -Force
    $exe = Get-ChildItem app/*.exe | Select-Object -First 1
    $version = $exe.VersionInfo
    $p = Start-Process $exe.FullName -PassThru -WorkingDirectory $exe.DirectoryName
    Start-Sleep 40
    $p.Refresh()
    $alive = -not $p.HasExited
    $line = "$name=" + $(if ($alive) { 'alive' } else { "ended with code $($p.ExitCode)" }) +
        " file=$($exe.Name) version=$($version.FileVersion) product=$($version.ProductName)"
    if ($alive) { $line += " window='$($p.MainWindowTitle)' memory=$([int]($p.WorkingSet64 / 1MB))MB" }
    $line | Tee-Object -FilePath result/STATUS -Append
    Shot $name
    if ($alive) {
        # Closing the window only hides it in the tray; end the process as Windows does at shutdown.
        Stop-Process -Id $p.Id -Force
        Start-Sleep 4
    }
    return $alive
}

$old = (Try-Build 'old') | Select-Object -Last 1
$new = (Try-Build 'new') | Select-Object -Last 1
Get-ChildItem app -Recurse -Depth 2 | ForEach-Object { "$($_.FullName.Substring($PWD.Path.Length))  $($_.Length)" } | Set-Content result/files.txt
if (Test-Path app/log.txt) { Get-Content app/log.txt -Tail 200 | Set-Content result/log.txt }
Get-WinEvent -FilterHashtable @{ LogName = 'Application'; Level = 1, 2; StartTime = (Get-Date).AddMinutes(-10) } -ErrorAction SilentlyContinue |
    Where-Object { $_.Message -match 'Chihuahua' } | Select-Object -First 5 | ForEach-Object { $_.Message } | Set-Content result/windows-errors.txt
Get-Content result/STATUS
if (-not $new) { exit 1 }
exit 0
