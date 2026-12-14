# Tests the Ubisoft-account login used for club tags, from your own computer (no Python needed).
# Run (in PowerShell, in the folder of this file):
#   powershell -ExecutionPolicy Bypass -File .\test_ubi_login.ps1
# Asks for the separate Ubisoft account's email and password (hidden while typing) and makes 3 requests:
# Ubisoft login -> Nadeo token -> club tag of that same account. Nothing is saved; the password and tokens aren't printed.

$UA = "campaign-leaderboard club tag login test / github.com/arttumts"
$AppId = "86263886-327a-4328-ac69-527f0d20a237"

function Show-Fail($err) {
    $code = $null; $body = ""
    if ($err.Exception.Response) {
        $code = [int]$err.Exception.Response.StatusCode
        try { $body = (New-Object System.IO.StreamReader($err.Exception.Response.GetResponseStream())).ReadToEnd() } catch {}
        if (-not $body -and $err.ErrorDetails) { $body = $err.ErrorDetails.Message }
    }
    if ($body.Length -gt 300) { $body = $body.Substring(0, 300) }
    Write-Host "   FAILED: HTTP $code $body" -ForegroundColor Red
    return $code
}

$email = (Read-Host "Ubisoft email").Trim()
$sec = Read-Host "Password (not shown)" -AsSecureString
$pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${email}:${pw}"))
$pw = $null

Write-Host "`n1/3 Ubisoft login ..."
try {
    $s = Invoke-RestMethod -Method Post -Uri "https://public-ubiservices.ubi.com/v3/profiles/sessions" -UserAgent $UA `
        -ContentType "application/json" -Body "{}" -Headers @{ "Ubi-AppId" = $AppId; "Authorization" = "Basic $auth" }
    Write-Host "   OK" -ForegroundColor Green
} catch {
    $c = Show-Fail $_
    if ($c -eq 403) { Write-Host "   -> Ubisoft refuses this account's login from here too, so it's the account, not GitHub's IP." }
    if ($c -eq 401) { Write-Host "   -> Wrong email or password." }
    Read-Host "`nPress Enter to close"; exit
}
$account = if ($s.userId) { $s.userId } else { $s.profileId }

Write-Host "2/3 Nadeo token ..."
try {
    $t = Invoke-RestMethod -Method Post -Uri "https://prod.trackmania.core.nadeo.online/v2/authentication/token/ubiservices" -UserAgent $UA `
        -ContentType "application/json" -Body '{"audience":"NadeoServices"}' -Headers @{ "Authorization" = "ubi_v1 t=$($s.ticket)" }
    Write-Host "   OK" -ForegroundColor Green
} catch { Show-Fail $_ | Out-Null; Read-Host "`nPress Enter to close"; exit }

Write-Host "3/3 Club tag request ..."
try {
    $r = Invoke-RestMethod -Method Get -Uri "https://prod.trackmania.core.nadeo.online/accounts/clubTags/?accountIdList=$account" -UserAgent $UA `
        -Headers @{ "Authorization" = "nadeo_v1 t=$($t.accessToken)" }
    Write-Host "   OK: $($r | ConvertTo-Json -Compress)" -ForegroundColor Green
    Write-Host "`nEverything works from this computer: the block on GitHub is about its IP addresses."
} catch { Show-Fail $_ | Out-Null }
Read-Host "`nPress Enter to close"
