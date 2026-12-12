# One cue to one wav with an installed Windows voice (A = David, B = Zira).
param([string]$Voice, [string]$TextFile, [string]$OutFile, [int]$Rate = -1)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice($(if ($Voice -eq 'A') { 'Microsoft David Desktop' } else { 'Microsoft Zira Desktop' }))
$s.Rate = $Rate
$s.SetOutputToWaveFile($OutFile)
$s.Speak([IO.File]::ReadAllText($TextFile, [Text.Encoding]::UTF8))
$s.Dispose()
