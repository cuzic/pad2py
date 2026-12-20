$robot = "C:\Program Files\UiPathPlatform\Robot\27.0.207-cloud.26353\UiRobot.exe"
$cli = "C:\Program Files\UiPathPlatform\Studio\27.0.207-cloud.26353\UiPath.Studio.CommandLine.exe"
$py = "C:\Users\tomoya_kaw\pad2py\.venv\Scripts\python.exe"
$log = "C:\pad2py-verify\robot.log"; $cl = "C:\pad2py-verify\cmd.log"
Remove-Item C:\pad2py-verify\out.txt, $log -EA SilentlyContinue
Remove-Item C:\pad2py-verify\pkg -Recurse -EA SilentlyContinue
New-Item -ItemType Directory C:\pad2py-verify\pkg | Out-Null
$ver = "1.0." + [int]((Get-Date) - (Get-Date "2026-12-16")).TotalSeconds
$j = Start-Job { param($cli, $ver) & $cli publish -p C:\pad2py-verify\proj38\project.json -g Custom -f C:\pad2py-verify\pkg -v $ver -t 900 --incl-all-feeds 2>&1 } -ArgumentList $cli, $ver
Wait-Job $j -Timeout 1000 | Out-Null; Receive-Job $j *> $log; Stop-Job $j
$pkg = Get-ChildItem C:\pad2py-verify\pkg -Filter *.nupkg -EA SilentlyContinue | Select -First 1
"pkg=$pkg" | Add-Content $cl
function Run-Case($label, [scriptblock]$act) {
  $p = Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File C:\pad2py-verify\form.ps1 -Seconds 40" -PassThru
  Start-Sleep 5
  & $act
  Start-Sleep 2
  "== $label" | Add-Content $cl
  "TEXT " + (Get-Content C:\pad2py-verify\tk_text.txt -EA SilentlyContinue) | Add-Content $cl
  "KEYS " + ((Get-Content C:\pad2py-verify\tk_keys.txt -EA SilentlyContinue) -join " | ") | Add-Content $cl
  Stop-Process $p -EA SilentlyContinue; Start-Sleep 1
}
Run-Case "uipath" { if ($pkg) { & $robot execute --file $pkg.FullName *>> $log; "exec exit=$LASTEXITCODE" | Add-Content $cl } }
Run-Case "pywinauto-default" { & $py C:\pad2py-verify\tk.py 0 *>> $cl }
Run-Case "pywinauto-flags" { & $py C:\pad2py-verify\tk.py 1 *>> $cl }
Run-Case "pywinauto-helper" { & $py C:\pad2py-verify\tk2.py *>> $cl }
Get-Content C:\pad2py-verify\out.txt -EA SilentlyContinue | Add-Content $cl
"---ROBOT" | Add-Content $cl
Get-Content $log -Tail 15 | Add-Content $cl
