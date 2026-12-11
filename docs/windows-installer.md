# Windows installer

Releases ship two things built from the same PyInstaller binary:

| File | Purpose |
| --- | --- |
| `AppTracker-Setup.exe` | Inno Setup installer for first-time installs. |
| `AppTracker.exe` + `AppTracker.exe.sha256` | What the in-app updater downloads. Always publish both. |

The installer installs **per user** to `%LOCALAPPDATA%\Programs\AppTracker` (no
admin prompt). That matters: the updater replaces `AppTracker.exe` in place and
must be able to write it. Your data lives in `%LOCALAPPDATA%\AppTracker` and is
never touched by installing, updating or uninstalling.

## Build (unsigned)

No certificate is needed.

```powershell
cd frontend; npm ci; npm run build; cd ..
backend\.venv\Scripts\pip install pyinstaller
winget install JRSoftware.InnoSetup      # once; provides ISCC.exe
powershell -File scripts\build-windows.ps1
```

Output in `dist\`: `AppTracker.exe`, `AppTracker-Setup.exe` and a `.sha256`
for each. Use `-SkipInstaller` to build only the exe (no Inno Setup needed).

Unsigned builds trigger a SmartScreen warning: **More info → Run anyway**.

## Optional code signing

Signing is controlled only by environment variables, so certificates and
passwords are never in the repo. If both of the first two are set, the script
signs `AppTracker.exe` (before packaging and hashing) and `AppTracker-Setup.exe`
with `signtool` (Windows SDK); otherwise it builds unsigned.

| Variable | Meaning |
| --- | --- |
| `APPTRACKER_SIGN_CERT_PATH` | Path to the `.pfx` certificate. |
| `APPTRACKER_SIGN_CERT_PASSWORD` | Its password. |
| `APPTRACKER_SIGN_TIMESTAMP_URL` | Optional; defaults to `http://timestamp.digicert.com`. |

```powershell
$env:APPTRACKER_SIGN_CERT_PATH = 'C:\secure\codesign.pfx'
$env:APPTRACKER_SIGN_CERT_PASSWORD = Read-Host 'PFX password'
powershell -File scripts\build-windows.ps1
```

In CI, store the certificate and password as secrets and expose them as these
variables; do not commit them.

## Updater checksum verification

The in-app updater requires `AppTracker.exe.sha256` (`<hex>  AppTracker.exe`)
in the release. If it is missing, unreadable, or does not match the downloaded
file, the download is discarded and nothing is installed. A release without the
checksum is reported as not installable. The build script always writes the
checksum after signing, so it matches the published binary.
