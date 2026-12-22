# 設定 Windows 每小時在背景更新房源。不需要系統管理員權限，只在你登入 Windows 時執行（鎖定畫面也可以）。
#   安裝：powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
#   移除：powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Remove
param([switch]$Remove)
$name = 'RentWise 房源更新'
if ($Remove) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "已移除「$name」"
    return
}
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\pythonw.exe'      # pythonw 不會跳出視窗
if (-not (Test-Path $python)) { throw '找不到 .venv，請先執行 uv sync' }
$action = New-ScheduledTaskAction -Execute $python -Argument '-m rentwise.update' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours 1)
# 上一輪還沒跑完就不重複啟動；錯過的時間（例如關機）開機後補跑；用電池時也執行
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$me = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $me -Force `
    -Description '每小時抓取新房源、偵測下架並更新價格區間' | Out-Null
Write-Output "已設定「$name」：每小時一次，一分鐘後開始第一次"