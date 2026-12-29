import subprocess,sys
sys.stdout.reconfigure(encoding='utf-8')
print(subprocess.run(['powershell','-NoProfile','-Command',"Get-Process | ? {$_.Path -like '*AnalysisSuite*' -or $_.Path -like '*onefile*' -or $_.Path -like '*plain*'} | % { \"$($_.Id) $($_.ProcessName) prio=$($_.PriorityClass) aff=$($_.ProcessorAffinity) cpu=$($_.CPU) ws=$([int]($_.WorkingSet64/1MB))MB read=$((Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").ReadTransferCount/1MB) $($_.Path)\" }"],capture_output=True,encoding='utf-8',errors='replace').stdout)
