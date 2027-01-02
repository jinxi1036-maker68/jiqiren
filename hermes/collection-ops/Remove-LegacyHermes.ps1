#Requires -Version 7.0
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Manifest,[switch]$Apply)
$ErrorActionPreference='Stop'
$record=Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
if($record.schema -ne 'hermes.single-v1.cleanup.v1'){throw 'Unexpected cleanup manifest'}
$formal=[IO.Path]::GetFullPath($record.hermes_home).TrimEnd('\')
$profileRoot=[IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\')
if($formal -ne (Join-Path $profileRoot '.hermes')){throw 'Unexpected formal home'}
$selected=Get-Content -LiteralPath (Join-Path $formal 'state\gateway-runtime.json') -Raw | ConvertFrom-Json
$active=[IO.Path]::GetFullPath($selected.repo_path).TrimEnd('\')
$state=Get-Content -LiteralPath (Join-Path $formal 'gateway_state.json') -Raw | ConvertFrom-Json
if($selected.version -ne '1.0.0' -or $state.code_version -ne '1.0.0' -or $state.gateway_state -ne 'running'){throw 'Formal v1 gateway must be healthy'}
$migration=Get-Content -LiteralPath (Join-Path $formal 'state\collection-ops\single-v1-config.private.json') -Raw | ConvertFrom-Json
if(-not $migration.identity_credentials_retained -or $migration.cron_interpreters_updated -ne 2){throw 'Dependency migration required'}

# Exact authorized directories, not broad recursive discovery/deletion.
$allowedDirectories=@(
 'hermes-agent-v0.21.0','hermes-agent-v0.23.1',
 'AppData\Local\hermes\hermes-agent','AppData\Local\hermes\hermes-agent-backup-20260805-233803',
 'AppData\Local\hermes\test-venv',
 '.hermes\installs\1b16b2e0e063e403','.hermes\installs\4abbda236f731bb6',
 '.hermes\backups\v1-cutover-20261209-1620',
 'AppData\Local\Programs\Python\Python313\Lib\site-packages\hermes_cli',
 'AppData\Local\Programs\Python\Python313\Lib\site-packages\~ermes_agent-0.18.2.dist-info',
 'AppData\Local\Programs\Python\Python313\Lib\site-packages\~cp_adapter',
 'AppData\Local\Programs\Python\Python313\Lib\site-packages\~ui_gateway'
) | ForEach-Object {[IO.Path]::GetFullPath((Join-Path $profileRoot $_)).TrimEnd('\')}
$allowedFiles=@(
 'bin\hermes',
 'AppData\Local\hermes\hermes-setup.exe',
 'AppData\Roaming\Python\Python313\Scripts\hermes.exe.0.19.0.bak',
 'AppData\Roaming\Python\Python313\Scripts\hermes-acp.exe.0.19.0.bak',
 'AppData\Roaming\Python\Python313\Scripts\hermes-agent.exe.0.19.0.bak',
 'AppData\Local\Programs\Python\Python313\Scripts\hermes.exe.bak',
 '.hermes\backups\v1-cutover-20261209-1626\bin\hermes.exe',
 '.hermes\backups\v1-cutover-20261209-1626\bin\hermes-acp.exe',
 '.hermes\backups\bash-cli-20261209-1906\hermes',
 '.hermes\gateway-service\register-watchdogs.ps1'
) | ForEach-Object {[IO.Path]::GetFullPath((Join-Path $profileRoot $_))}
$targets=@($record.targets | ForEach-Object {[IO.Path]::GetFullPath($_).TrimEnd('\')})
foreach($target in $targets){
 if($target -notin $allowedDirectories -and $target -notin $allowedFiles){throw "Unapproved target: $target"}
 if($active -eq $target -or $active.StartsWith($target+'\',[StringComparison]::OrdinalIgnoreCase) -or $target.StartsWith($active+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Active source is protected'}
 if(Test-Path -LiteralPath $target){
  if((Resolve-Path -LiteralPath $target).Path.TrimEnd('\') -ne $target){throw 'Target resolved differently'}
  if((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Top-level target is a link'}
 }
}
Add-Type -TypeDefinition @'
using System;using System.Text;using System.Runtime.InteropServices;
public static class HermesCleanupProcess {
 [DllImport("kernel32.dll",SetLastError=true)]static extern IntPtr OpenProcess(uint access,bool inherit,int pid);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]static extern bool QueryFullProcessImageName(IntPtr handle,int flags,StringBuilder path,ref int size);
 [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr handle);
 public static string Image(int pid){var h=OpenProcess(0x1000,false,pid);if(h==IntPtr.Zero)throw new Exception("Cannot inspect process "+pid);try{var b=new StringBuilder(32768);int n=b.Capacity;if(!QueryFullProcessImageName(h,0,b,ref n))throw new Exception("Cannot inspect process "+pid);return b.ToString();}finally{CloseHandle(h);}}
}
'@
foreach($process in @(Get-Process -Name python,pythonw,hermes,hermes-acp -ErrorAction SilentlyContinue)){
 try {$image=[HermesCleanupProcess]::Image($process.Id)}catch{if(-not (Get-Process -Id $process.Id -ErrorAction SilentlyContinue)){continue};throw}
 foreach($target in $targets){if($image -eq $target -or $image.StartsWith($target+'\',[StringComparison]::OrdinalIgnoreCase)){throw "An approved target is still running: PID=$($process.Id)"}}
}
if(-not $Apply){[pscustomobject]@{preflight='passed';targets=$targets.Count;deleted=0}|ConvertTo-Json;return}
$completed=@($record.completed | Where-Object {$_})
foreach($target in $targets){
 if(Test-Path -LiteralPath $target){
  # PowerShell 7 removes directory links themselves, without following them.
  $deletePath='\\?\'+$target
  if($target -in $allowedDirectories){Remove-Item -LiteralPath $deletePath -Recurse -Force}
  else{Remove-Item -LiteralPath $deletePath -Force}
  if(Test-Path -LiteralPath $target){throw "Target remains: $target"}
  $completed+=$target
  $record | Add-Member -NotePropertyName completed -NotePropertyValue $completed -Force
  $record | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Manifest -Encoding UTF8
  Write-Output ('Removed: '+$target)
 }
}
[pscustomobject]@{removed=$completed.Count;formal_v1_preserved=$true}|ConvertTo-Json
