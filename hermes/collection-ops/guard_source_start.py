"""Render a staged watcher. Never writes to the active service or launches it."""
from argparse import ArgumentParser
from pathlib import Path


FUNCTION = """function Test-SourceLaunchPending {
    param($Launcher, [double]$ElapsedSeconds)
    return ($null -ne $Launcher -and $ElapsedSeconds -ge 0 -and
            $ElapsedSeconds -lt 150 -and -not $Launcher.HasExited)
}

"""
START = """        $script:pendingSourceLauncher = $proc
        $script:sourceLaunchClock = [Diagnostics.Stopwatch]::StartNew()
"""
WAIT = """            # The PM bootstrap can run before the first published identity.
            # Keep ticking the watchdog. Never treat a launcher as a gateway.
            if ($null -ne $script:pendingSourceLauncher) {
                if (Test-SourceLaunchPending $script:pendingSourceLauncher $script:sourceLaunchClock.Elapsed.TotalSeconds) {
                    Start-Sleep -Seconds $CheckIntervalSeconds
                    continue
                }
                $script:pendingSourceLauncher = $null
            }

"""


def render(source):
    text = source.replace('\r\n', '\n')
    if 'Test-SourceLaunchPending' in text:
        raise ValueError('Source launch guard already present')
    edits = [
        ('function Test-GatewayHealthy {', FUNCTION, ''),
        ('        Write-WatchdogLog "Source gateway launcher started PID=', START, ''),
        ('            if (Test-GatewayHealthy) {\n', '', '                $script:pendingSourceLauncher = $null\n'),
        ('            $failures++\n', WAIT, ''),
    ]
    for anchor, before, after in edits:
        if text.count(anchor) != 1:
            raise ValueError('Unexpected watcher layout at ' + anchor.strip())
        text = text.replace(anchor, before + anchor + after)
    return text.replace('\n', '\r\n') if '\r\n' in source else text


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--backup', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    original = args.backup / 'gateway-service/Watch-HermesGateway.ps1'
    rendered = render(original.read_bytes().decode('utf-8-sig'))
    with args.output.open('xb') as target:
        target.write(rendered.encode('utf-8-sig'))
