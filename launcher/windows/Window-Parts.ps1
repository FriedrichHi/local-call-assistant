# Shared by the source launcher and the installer build. Everything lives
# beside the private interpreter, so even first-start setup has a window.
function Install-WindowParts([string]$Uv, [string]$Python) {
    $requirements = Join-Path $PSScriptRoot 'requirements-window.txt'
    if (Select-String -LiteralPath $requirements -SimpleMatch 'sha256:TODO' -Quiet) {
        throw 'The Windows window package hashes are incomplete.'
    }
    $target = Join-Path (Split-Path -Parent $Python) 'webview2'
    & $Uv pip install --python $Python --target $target --require-hashes --only-binary ':all:' -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'The window packages could not be installed.' }

    # Microsoft.Web.WebView2 1.0.4443.33. Only these three entries, each
    # checked against the x64 SDK, never extract the rest of the archive.
    $files = @{
        'lib/net462/Microsoft.Web.WebView2.Core.dll' = '93698a7f03ad4eb61e011223bb705e3c1a2a8b8d0585208b0db3fb09c6367816'
        'lib/net462/Microsoft.Web.WebView2.WinForms.dll' = 'ef557532dbb4c668cb3a0d56b8aae45266ec7a2e175da6c20180abf9a97787e0'
        'runtimes/win-x64/native/WebView2Loader.dll' = 'dd047a017443d2464760e48a135908e95a87d4b2a08e12e2b60ce54d94596044'
    }
    $zip = Join-Path $target 'sdk.zip'
    $url = 'https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.4443.33/microsoft.web.webview2.1.0.4443.33.nupkg'
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    try {
        foreach ($name in $files.Keys) {
            $entry = $archive.GetEntry($name)
            if (-not $entry -or $entry.Length -gt 2MB) { throw "Missing or unexpected SDK file: $name" }
            $file = Join-Path $target $entry.Name
            $stream = $entry.Open()
            try { $hash = (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash }
            finally { $stream.Dispose() }
            if ($hash -ne $files[$name]) { throw "Wrong checksum for $name" }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $file)
        }
    } finally {
        $archive.Dispose()
        Remove-Item -LiteralPath $zip
    }
    Copy-Item -Path (Join-Path $PSScriptRoot 'WebView2-*.txt') -Destination $target
}
