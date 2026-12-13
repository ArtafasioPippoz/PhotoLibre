> **🚧 Early version.** PhotoLibre is young and has had little testing on real photo collections. It never changes your original photos (it works on copies), but keep a backup of your library and check the results that matter to you.

## Download

Python and every library are already inside: nothing else to install. The AI models (a few hundred MB) are downloaded the first time each one is used, so the first analysis needs an internet connection.

| System | Installer | Portable (no install, e.g. on a USB drive) |
|---|---|---|
| **macOS** (Apple Silicon: M1, M2, M3…) | `PhotoLibre-Mac.dmg` | `PhotoLibre-Mac-Portable.zip` |
| **Windows** 10/11, 64-bit — *untested* | `PhotoLibre-Windows-Setup.exe` | `PhotoLibre-Windows-Portable.zip` |
| **Linux** x86-64 — *untested* | `PhotoLibre-Linux-Installer.run` | `PhotoLibre-Linux-Portable.tar.gz` |

**macOS**: open the `.dmg`, drag the **PhotoLibre** folder onto **Applications**, then open `PhotoLibre.app` inside that folder. The first time macOS may say it cannot check the app: open *System Settings › Privacy & Security* and press **Open Anyway**. Intel Macs are not supported.

**Windows**: run `PhotoLibre-Windows-Setup.exe` (no administrator rights needed). If Windows says it protected your PC: **More info › Run anyway**. Portable: unzip anywhere and open `PhotoLibre.exe`.

**Linux**: in a terminal, `sh PhotoLibre-Linux-Installer.run` — PhotoLibre goes into `~/.local/share/PhotoLibre` and into the applications menu. Portable: `tar -xzf PhotoLibre-Linux-Portable.tar.gz`, then `PhotoLibre/PhotoLibre.sh`.

The portable versions keep their settings and thumbnail cache in a `data` folder next to the program; the installed versions keep them in a `PhotoLibre` folder in your home folder.

📖 Step-by-step manual: [English](https://github.com/ArtafasioPippoz/PhotoLibre/blob/main/docs/manual.html) · [Italiano](https://github.com/ArtafasioPippoz/PhotoLibre/blob/main/docs/manuale.html) (also in the app: **Help › PhotoLibre manual**).

Windows and Linux builds are made automatically and have not been tried on a real computer yet: reports in the [issues](https://github.com/ArtafasioPippoz/PhotoLibre/issues) are very welcome.
