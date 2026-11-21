# Package the API (the mfv source and the API's own requirements) and deploy it
# to the web app made by Terraform:  .\infra\api\deploy.ps1 -App <name> -Group <name>-rg
param([Parameter(Mandatory)][string]$App, [Parameter(Mandatory)][string]$Group)
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$build = Join-Path $root "data\work\api-package"
Remove-Item -Recurse -Force $build -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $build | Out-Null
Copy-Item -Recurse (Join-Path $root "src\mfv") (Join-Path $build "mfv")
Copy-Item (Join-Path $PSScriptRoot "requirements.txt") $build
Get-ChildItem $build -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
$zip = Join-Path $root "data\work\api-package.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $build "*") -DestinationPath $zip
az webapp deploy --resource-group $Group --name $App --src-path $zip --type zip
