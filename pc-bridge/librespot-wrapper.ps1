$AudioDevice   = 'B22W-7 LED'
$LibrespotExe  = 'C:\Users\RDB_Shleb\.cargo\bin\librespot.exe'
$LibrespotArgs = '--name', 'Janko-PCPlayer', '--bitrate', '320',
                 '--zeroconf-port', '62082', '--cache', 'C:\librespot-cache'

$MqttPub  = 'C:\Program Files\mosquitto\mosquitto_pub.exe'
$MqttHost = '127.0.0.1'
$MqttPort = 1883
$Ini = @{}
$section = ''
foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'config.ini')) {
    if ($line -match '^\s*\[(.+)\]') { $section = $Matches[1] }
    elseif ($section -eq 'mqtt' -and $line -match '^\s*(\w+)\s*=\s*(.*?)\s*$') { $Ini[$Matches[1]] = $Matches[2] }
}
$MqttUser = $Ini['username']
$MqttPass = $Ini['password']
$Topic    = 'spotify/pc/status'

function Log($msg) {
    Write-Output "[wrapper $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ss')] $msg"
}

function Publish-Status($state) {
    & $MqttPub -h $MqttHost -p $MqttPort -u $MqttUser -P $MqttPass `
               -t $Topic -m $state -r 2>$null
    if ($LASTEXITCODE -ne 0) { Log "mosquitto_pub nije uspeo (exit $LASTEXITCODE)" }
    else { Log "MQTT status -> $state" }
}

function Test-AudioDeviceReady {
    $ep = Get-PnpDevice -Class AudioEndpoint -ErrorAction SilentlyContinue |
          Where-Object { $_.Status -eq 'OK' -and $_.FriendlyName -like "$AudioDevice*" }
    return [bool]$ep
}

Publish-Status 'waiting'
Log "Cekam audio uredjaj '$AudioDevice'..."

while (-not (Test-AudioDeviceReady)) {
    Start-Sleep -Seconds 2
}
Log "Audio uredjaj '$AudioDevice' je spreman."

$proc = Start-Process -FilePath $LibrespotExe -ArgumentList $LibrespotArgs `
                      -NoNewWindow -PassThru
Log "librespot pokrenut (PID $($proc.Id))."

Start-Sleep -Seconds 3
if ($proc.HasExited) {
    Log "librespot je odmah izasao (exit $($proc.ExitCode))!"
    Publish-Status 'waiting'
    exit 1
}
Publish-Status 'ready'

$proc.WaitForExit()
Log "librespot izasao (exit $($proc.ExitCode))."
Publish-Status 'waiting'
exit $proc.ExitCode
