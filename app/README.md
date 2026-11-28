# Desktop Sidekicks (Mac app)

The app customers download. It shows their pet (made by `petgen`) in the corner of the screen,
using the product player in `petgen/engine/` (synced into `renderer/` by `npm run sync`).
Separate from Chunky's own app (`src/`), which stays as it is.

**Adding a pet:** the customer's "is ready" email has a code like `K7QM-4XTP-9HRC` and a
link to `desktopsidekicks.com/add/<CODE>`, which opens `desktopsidekicks://add/<CODE>`. The app
downloads `https://desktopsidekicks.com/api/pet/<CODE>` (a zip with `manifest.json`, `clips/`,
`stills/`, `look/`) into `~/Library/Application Support/Desktop Sidekicks/pets/<CODE>/`.
Several pets are supported: they're switched from the menu-bar paw.

## Build the signed DMG (on the owner's Mac)

    cd ~/chunky && git pull
    cd app
    npm install
    npm run dist:signed        # signs with the Developer ID cert, notarizes (Keychain profile chunky-notary)

Result: `app/dist/Desktop-Sidekicks.dmg` (universal: Apple silicon + Intel). Upload it to the top
of the R2 bucket `desktopsidekicks-orders` as `Desktop-Sidekicks.dmg` (Cloudflare dashboard → R2 →
the bucket → Upload). The site serves it at `desktopsidekicks.com/download`.

Try it unsigned first: `npm start` (needs a delivered pet code), or `npm run dist`.
Set `SIDEKICKS_SITE=http://localhost:8788` to point it at a local site.

## Windows (testing)
The same app runs on Windows. Differences in `main.js`: pets unzip with PowerShell's `Expand-Archive`, the tray uses
the colour icon (`tray-win.png`; left-click opens the menu) and the "Add your pet" window hides its menu bar.

- The installer (`dist/Desktop-Sidekicks-Setup.exe`, one click: installs for the user, Start menu + desktop shortcuts,
  opens the app) is built on GitHub's Windows runner by `.github/workflows/windows-app.yml` (on every change to `app/` or
  the player on main, or by hand from the Actions tab) and published to the GitHub release `windows-app`; the installer
  is then copied to R2 as `Desktop-Sidekicks-Windows.exe`. On Linux it can't be built: NSIS needs Wine for the
  uninstaller, and Wine crashes in the cloud container.
- What the testers have now (built on Linux): the **portable** app, one unsigned .exe with no installer:
  `npx electron-builder --win portable --x64 -c.win.signAndEditExecutable=false -c.portable.artifactName='Desktop-Sidekicks-Windows.${ext}'`
  (run `npm run sync` first). The Desktop Sidekicks icon and file details (name, version) are written into the app's
  .exe by the afterPack hook `scripts/win-icon.js` (resedit, plain JavaScript: no Wine or rcedit needed); the outer
  portable .exe gets the icon from `build/icon.ico`. Windows SmartScreen still asks "More info -> Run anyway" because
  it isn't signed.
- `/download/windows` serves the installer (R2 `Desktop-Sidekicks-Windows.exe`, copied from the `windows-app` release);
  the portable .exe is kept as R2 `Desktop-Sidekicks-Windows-Portable.exe`. /download sends Windows visitors there.
