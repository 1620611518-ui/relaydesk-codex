# Input is raw Gray8 pixels from stdin. No filenames, shell commands or saved images.
param([int]$Width,[int]$Height)
$ErrorActionPreference="Stop"
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Foundation,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (!$engine) {throw "No OCR language"}
$bytes=[byte[]]::new($Width*$Height)
$stream=[Console]::OpenStandardInput()
$count=0
while ($count -lt $bytes.Length) {
    $n=$stream.Read($bytes,$count,$bytes.Length-$count)
    if (!$n) {throw "Short image"}
    $count+=$n
}
$bitmap=[Windows.Graphics.Imaging.SoftwareBitmap]::new([Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8,$Width,$Height)
$bitmap.CopyFromBuffer([System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes))
try {
    $async=$engine.RecognizeAsync($bitmap)
    $method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1 } | Select-Object -First 1
    $task=$method.MakeGenericMethod([Windows.Media.Ocr.OcrResult]).Invoke($null,@($async))
    $text=($task.GetAwaiter().GetResult().Lines | ForEach-Object { $_.Text }) -join [char]10
    [Console]::Write($text)
} finally {
    $bitmap.Dispose()
}
