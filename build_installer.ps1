# Builds the Windows installer with Inno Setup 6 and the Visual Studio C++ tools.
param([string]$IsccPath)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Stage = Join-Path $Root "dist\LabelPrintStudio"
$Version = (Select-String -Path (Join-Path $Root "app\meta.py") -Pattern 'VERSION = "([\d.]+)"').Matches[0].Groups[1].Value

if (-not $IsccPath) {
  $IsccPath = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
}
if (-not $IsccPath) {
  foreach ($InstallRoot in @("$env:LOCALAPPDATA\Programs", ${env:ProgramFiles(x86)}, $env:ProgramFiles)) {
    $Candidate = Join-Path $InstallRoot "Inno Setup 6\ISCC.exe"
    if (Test-Path -LiteralPath $Candidate -PathType Leaf) {
      $IsccPath = $Candidate
      break
    }
  }
}
if (-not $IsccPath -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
  throw "Install Inno Setup 6 or supply -IsccPath."
}

& (Join-Path $Root "build_package.ps1") -StageOnly
$Compiler = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$Launcher = Join-Path $Stage "LabelPrintStudio.exe"
$Icon = Join-Path $Root "app\icon.ico"
$LauncherSource = Join-Path $Root "packaging\installer\Launcher.cs"
$VersionSource = Join-Path $Root "build\Launcher.Version.cs"
Set-Content -LiteralPath $VersionSource -Encoding Ascii -Value @(
  '[assembly: System.Reflection.AssemblyVersion("' + $Version + '")]'
  '[assembly: System.Reflection.AssemblyFileVersion("' + $Version + '")]'
)
& $Compiler /nologo /target:winexe /optimize+ /reference:System.Windows.Forms.dll "/out:$Launcher" "/win32icon:$Icon" $LauncherSource $VersionSource
if ($LASTEXITCODE -ne 0) { throw "Launcher compilation failed ($LASTEXITCODE)." }

$VsWhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$Vs = if (Test-Path -LiteralPath $VsWhere) {
  & $VsWhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if (-not $Vs) { throw "Install the Visual Studio C++ desktop build tools and Windows SDK." }
& (Join-Path $Vs "Common7\Tools\Launch-VsDevShell.ps1") -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
$PreviewSource = Join-Path $Root "packaging\installer\DLabelPreview.cpp"
$PreviewObject = Join-Path $Root "build\DLabelPreview.obj"
$PreviewDll = Join-Path $Stage "DLabelPreview.dll"
$PreviewLib = Join-Path $Root "build\DLabelPreview.lib"
& cl.exe /nologo /LD /std:c++17 /EHsc /W4 /O2 /MT /DUNICODE /D_UNICODE "/Fo$PreviewObject" $PreviewSource /link `
  "/OUT:$PreviewDll" "/IMPLIB:$PreviewLib" /EXPORT:DllGetClassObject /EXPORT:DllCanUnloadNow `
  ole32.lib uuid.lib gdi32.lib user32.lib msimg32.lib xmllite.lib crypt32.lib windowscodecs.lib
if ($LASTEXITCODE -ne 0) { throw "DLabel preview compilation failed ($LASTEXITCODE)." }

& $IsccPath "/DAppVersion=$Version" (Join-Path $Root "packaging\installer\LabelPrintStudio.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed ($LASTEXITCODE)." }
