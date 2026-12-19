$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'toolkit\python.exe'
Set-Location -LiteralPath $root

function Invoke-TowerPauseControl {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments)
    $result = & $python -m tasks.Tower300.pause_control @Arguments | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $null -eq $result) { throw '无法读取爬塔暂停状态' }
    if ($result.error) { throw $result.error }
    return $result
}

$form = New-Object System.Windows.Forms.Form
$form.Text = 'OAS 爬塔300暂停控制'
$form.StartPosition = 'CenterScreen'
$form.ClientSize = New-Object System.Drawing.Size(490, 165)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false

$instances = New-Object System.Windows.Forms.ComboBox
$instances.DropDownStyle = 'DropDownList'
$script:towerPauseRuns = @{}
$instances.SetBounds(16, 15, 260, 30)
$form.Controls.Add($instances)

$toggle = New-Object System.Windows.Forms.Button
$toggle.Text = '暂停'
$toggle.Enabled = $false
$toggle.SetBounds(290, 14, 184, 29)
$form.Controls.Add($toggle)

$status = New-Object System.Windows.Forms.Label
$status.Text = '正在读取状态…'
$status.SetBounds(16, 53, 458, 52)
$form.Controls.Add($status)

$hint = New-Object System.Windows.Forms.Label
$hint.Text = "只控制支持暂停的爬塔300实例。点暂停后不会发送新的点击。`r`n游戏里的战斗可继续。请保留结算页，脚本继续后会重新确认。"
$hint.SetBounds(16, 109, 458, 45)
$form.Controls.Add($hint)

function Update-TowerPauseStatus {
    $item = if ($null -ne $instances.SelectedItem) { $script:towerPauseRuns[$instances.SelectedItem] }
    $toggle.Enabled = $null -ne $item
    if ($null -eq $item) {
        $status.Text = '未发现已加载暂停功能的爬塔300实例。'
        $toggle.Text = '暂停'
    } elseif ($item.paused) {
        $status.Text = '已暂停发送新点击。'
        $toggle.Text = '继续'
    } elseif ($item.blocked) {
        $status.Text = '未确认上局结算。已保留局数，正在等待可核实的画面。'
        $toggle.Text = '暂停'
    } else {
        $status.Text = '运行中。继续后会从新画面确认下一步。'
        $toggle.Text = '暂停'
    }
}

function Update-TowerPauseInstances {
    if ($instances.DroppedDown) { return }
    $selected = if ($null -ne $instances.SelectedItem) { $script:towerPauseRuns[$instances.SelectedItem].run }
    $reply = Invoke-TowerPauseControl list
    $instances.BeginUpdate()
    try {
        $instances.Items.Clear()
        $script:towerPauseRuns = @{}
        foreach ($item in $reply.items) {
            $script:towerPauseRuns[$item.profile] = $item
            $index = $instances.Items.Add([string]$item.profile)
            if ($selected -eq $item.run) { $instances.SelectedIndex = $index }
        }
        if (!$selected -and $instances.Items.Count -eq 1) { $instances.SelectedIndex = 0 }
    } finally {
        $instances.EndUpdate()
    }
    Update-TowerPauseStatus
}

$instances.Add_SelectedIndexChanged({ Update-TowerPauseStatus })
$toggle.Add_Click({
    $item = if ($null -ne $instances.SelectedItem) { $script:towerPauseRuns[$instances.SelectedItem] }
    if ($null -eq $item) { return }
    $timer.Stop()
    try {
        $action = if ($item.paused) { 'resume' } else { 'pause' }
        $null = Invoke-TowerPauseControl $action $item.profile $item.run
        Update-TowerPauseInstances
    } catch {
        $status.Text = $_.Exception.Message
        $toggle.Enabled = $false
    } finally {
        $timer.Start()
    }
})

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 1000
$timer.Add_Tick({
    try { Update-TowerPauseInstances } catch {
        $status.Text = $_.Exception.Message
        $toggle.Enabled = $false
    }
})
$form.Add_Shown({ $timer.Start() })
$form.Add_FormClosed({ $timer.Stop(); $timer.Dispose() })
[void]$form.ShowDialog()
$form.Dispose()
