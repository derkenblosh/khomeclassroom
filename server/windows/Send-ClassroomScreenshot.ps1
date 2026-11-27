Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$dir = "C:\ProgramData\Classroom"
if (-not (Test-Path $dir)) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$screen = [System.Windows.Forms.SystemInformation]::VirtualScreen
if ($screen.Width -lt 32 -or $screen.Height -lt 32) { exit 0 }

$bmp = New-Object System.Drawing.Bitmap ([int]$screen.Width), ([int]$screen.Height)
$g = [System.Drawing.Graphics]::FromImage($bmp)
try {
    $g.CopyFromScreen([int]$screen.X, [int]$screen.Y, 0, 0, $screen.Size)
} finally {
    $g.Dispose()
}

$maxW = 960
if ($bmp.Width -gt $maxW) {
    $h = [int]([double]$bmp.Height * $maxW / $bmp.Width)
    $small = New-Object System.Drawing.Bitmap $maxW, $h
    $g2 = [System.Drawing.Graphics]::FromImage($small)
    try {
        $g2.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBilinear
        $g2.DrawImage($bmp, 0, 0, $maxW, $h)
    } finally {
        $g2.Dispose()
        $bmp.Dispose()
    }
    $bmp = $small
}

$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq "image/jpeg" }
$ep = New-Object System.Drawing.Imaging.EncoderParameters 1
$ep.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality, [int64]55)
$out = Join-Path $dir "latest.jpg"
$tmp = Join-Path $dir "latest.tmp.jpg"
$bmp.Save($tmp, $codec, $ep)
$bmp.Dispose()
Move-Item -Path $tmp -Destination $out -Force
