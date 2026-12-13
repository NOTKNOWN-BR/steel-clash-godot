# Baixa o ffmpeg (build essentials do gyan.dev) e deixa em .\ffmpeg\bin
# Chamado pelo INICIAR.bat. Roda com: powershell -ExecutionPolicy Bypass -File baixar-ffmpeg.ps1
$ProgressPreference = 'SilentlyContinue'
Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile 'ffmpeg.zip'
Expand-Archive -Path 'ffmpeg.zip' -DestinationPath 'ffmpeg-tmp' -Force
$bin = Get-ChildItem 'ffmpeg-tmp' -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
if ($null -eq $bin) { exit 1 }
New-Item -ItemType Directory -Force -Path 'ffmpeg\bin' | Out-Null
Copy-Item $bin.FullName 'ffmpeg\bin\ffmpeg.exe'
Copy-Item (Join-Path $bin.DirectoryName 'ffprobe.exe') 'ffmpeg\bin\ffprobe.exe' -ErrorAction SilentlyContinue
Remove-Item 'ffmpeg.zip' -Force
Remove-Item 'ffmpeg-tmp' -Recurse -Force
