param(
    [string]$EventFile,
    [ValidateSet('open', 'selection')][string]$DelayEvent = 'open',
    [ValidateRange(1, 10000)][int]$DelayMilliseconds = 4000
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
function Write-Mark([string]$Name) {
    [IO.File]::AppendAllText($EventFile, ([DateTimeOffset]::UtcNow.ToString('O') + ' ' + $Name + [Environment]::NewLine))
}
$window = New-Object Windows.Window
$window.Title = 'Slow ComboBox probe'
$window.Width = 400
$window.Height = 180
$combo = New-Object Windows.Controls.ComboBox
[Windows.Automation.AutomationProperties]::SetAutomationId($combo, 'cmbKind')
$combo.Width = 180
$combo.IsEditable = $false
[void]$combo.Items.Add(([string][char]0x901a + [char]0x5e38))
[void]$combo.Items.Add(([string][char]0x81f3 + [char]0x6025))
$combo.SelectedIndex = 0
$combo.Add_DropDownOpened({
    Write-Mark 'open-start'
    if ($DelayEvent -eq 'open') { Start-Sleep -Milliseconds $DelayMilliseconds }
    Write-Mark 'open-end'
})
$combo.Add_DropDownClosed({ Write-Mark 'closed' })
$combo.Add_SelectionChanged({
    if ($DelayEvent -eq 'selection') {
        Write-Mark 'selection-start'
        Start-Sleep -Milliseconds $DelayMilliseconds
        Write-Mark 'selection-end'
    } else {
        Write-Mark 'selection-changed'
    }
})
$window.Content = $combo
$window.Add_ContentRendered({ Write-Mark 'ready' })
[void]$window.ShowDialog()
