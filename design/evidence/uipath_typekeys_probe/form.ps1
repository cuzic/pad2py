# TKProbe: 複数行の TextBox。キーと文字を記録し、内容を 300ms ごとにファイルへ書く。
param([string]$Out = "C:\pad2py-verify\tk_text.txt", [string]$Keys = "C:\pad2py-verify\tk_keys.txt", [int]$Seconds = 60)
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form; $f.Text = "TKProbe"; $f.Width = 500; $f.Height = 300; $f.TopMost = $true
$t = New-Object Windows.Forms.TextBox; $t.Name = "tb"; $t.Multiline = $true; $t.AcceptsReturn = $true; $t.AcceptsTab = $true
$t.Dock = "Fill"; $f.Controls.Add($t)
Remove-Item $Out, $Keys -EA SilentlyContinue
$t.Add_KeyDown({ param($s, $e) Add-Content $Keys ("D " + $e.KeyCode) })
$t.Add_KeyPress({ param($s, $e) Add-Content $Keys ("P " + [int]$e.KeyChar) })
$timer = New-Object Windows.Forms.Timer; $timer.Interval = 300
$script:n = 0
$timer.Add_Tick({ $script:n++; $codes = ($t.Text.ToCharArray() | ForEach-Object { [int]$_ }) -join ","; Set-Content $Out $codes; if ($script:n * 300 -gt $Seconds * 1000) { $f.Close() } })
$timer.Start(); $f.Add_Shown({ $f.Activate() }); [void]$f.ShowDialog()
