$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = $utf8
[Console]::OutputEncoding = $utf8

function Send-Result($value) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $value -Depth 6 -Compress))
}

function Wait-WinRT($operation, [Type] $resultType) {
    $task = $script:asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    if (-not $task.Wait(7000)) {
        throw 'Windows OCR timed out.'
    }
    return $task.GetAwaiter().GetResult()
}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
            $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } |
        Select-Object -First 1

    $engineType = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
    $resultType = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
    $languageType = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
    $decoderType = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
    $bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
    $streamType = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime]
    $writerType = [Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType=WindowsRuntime]

    $language = $languageType::new('en-US')
    $engine = $engineType::TryCreateFromLanguage($language)
    if ($null -eq $engine) {
        $engine = $engineType::TryCreateFromUserProfileLanguages()
    }
    if ($null -eq $engine) {
        throw 'Windows OCR needs an installed text recognition language, such as English (United States).'
    }
    Send-Result @{ language = $engine.RecognizerLanguage.LanguageTag }
} catch {
    Send-Result @{ error = $_.Exception.GetBaseException().Message }
    exit 1
}

while ($null -ne ($request = [Console]::ReadLine())) {
    $stream = $null
    $writer = $null
    $bitmap = $null
    try {
        $stream = $streamType::new()
        $writer = $writerType::new($stream)
        $writer.WriteBytes([Convert]::FromBase64String($request))
        $null = Wait-WinRT ($writer.StoreAsync()) ([uint32])
        $null = $writer.DetachStream()
        $stream.Seek(0)
        $decoder = Wait-WinRT ($decoderType::CreateAsync($stream)) $decoderType
        $bitmap = Wait-WinRT ($decoder.GetSoftwareBitmapAsync()) $bitmapType
        $recognized = Wait-WinRT ($engine.RecognizeAsync($bitmap)) $resultType
        $lines = @(foreach ($line in $recognized.Lines) {
            $left = [double]::PositiveInfinity
            $top = [double]::PositiveInfinity
            $right = 0.0
            $bottom = 0.0
            $words = @(foreach ($word in $line.Words) {
                $box = $word.BoundingRect
                $left = [Math]::Min($left, $box.X)
                $top = [Math]::Min($top, $box.Y)
                $right = [Math]::Max($right, $box.X + $box.Width)
                $bottom = [Math]::Max($bottom, $box.Y + $box.Height)
                @{ text = $word.Text; box = @($box.X, $box.Y, ($box.X+$box.Width), ($box.Y+$box.Height)) }
            })
            if ($right -gt $left -and $bottom -gt $top) {
                @{ text = $line.Text; box = @($left, $top, $right, $bottom); words = $words }
            }
        })
        Send-Result @{ lines = $lines }
    } catch {
        Send-Result @{ error = $_.Exception.GetBaseException().Message }
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $writer) { $writer.Dispose() }
        if ($null -ne $stream) { $stream.Dispose() }
    }
}
