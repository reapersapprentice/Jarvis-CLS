Set-Location $PSScriptRoot\..

python assets\icon_generate.py 2>$null
pip install pyinstaller 2>$null
pyinstaller --onefile --windowed --name JarvisUnstoppable `
  --add-data "assets\icons;assets\icons" `
  --hidden-import=app `
  -y `
  app\main.py 2>$null
Write-Host "Build output in dist\"
