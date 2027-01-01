# StratOS Maneki Neko — PyQt5 to PyQt6 Master Porting Plan

> [!IMPORTANT]
> **Goal:** Port [`stratOS-maneki-neko`](file:///home/aadi/stratOS-maneki-neko/main.py) from a monolithic PyQt5 + `.ui` application to a modular, edition-aware **PyQt6 (`QWidgets`)** application in `/home/aadi/stratOS-maneki-neko-qt6`.
> - **Layout & UX:** Replicates a **Libadwaita structural layout on GNOME** and a **keyboard-optimized (`WASD` + Arrow keys) layout on Hyprland, Niri, and SwayFX**.
> - **Theming:** Respects **system-wide `qt6ct` theming** by default (across both GNOME and WM editions), while providing an instant **in-app Theme Switcher** with built-in fallback themes (`tokyonight-dark`, `tokyonight-light`, `gruvbox-dark`, `gruvbox-light`) to guarantee usability even if `qt6ct` is misconfigured.
> - **Typography:** Uses the **GNOME Shell default interface font** when running in GNOME, and **`JetBrains Mono`** in the Window Manager editions.

---

## 1. Audit of the Legacy PyQt5 Codebase

Based on an audit of [`/home/aadi/stratOS-maneki-neko`](file:///home/aadi/stratOS-maneki-neko/README.md), here are the critical bottlenecks and Qt6 breaking points to address during the port:

| Area | Legacy Implementation (`stratOS-maneki-neko`) | Issue / Qt6 Porting Impact |
| :--- | :--- | :--- |
| **Monolithic Entrypoint** | [`main.py`](file:///home/aadi/stratOS-maneki-neko/main.py#L1-L1199) (1,199 lines) | Mixes global state (`AURInstallQueue`, `programInstallQueue`), UI event wiring, and subprocess calls. Instantiates `mainScreen = welcomeScreen()` at import time ([L1182](file:///home/aadi/stratOS-maneki-neko/main.py#L1182)). |
| **Hardcoded QSS Colors Blocking `qt6ct`** | [`welcomeScreen.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/welcomeScreen.ui#L42-L81) & [`main.py`](file:///home/aadi/stratOS-maneki-neko/main.py#L699-L714) | Hardcodes `background-color: rgb(30, 31, 47); color: rgb(118, 159, 240);` directly on `QMainWindow` and `QWidget`, which completely blocks system-wide `qt6ct` palettes from taking effect. |
| **Hardcoded Fonts** | [`welcomeScreen.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/welcomeScreen.ui#L243) & [`creditsDialog.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/creditsDialog.ui#L162) | Hardcodes `font: 24pt "JetBrains Mono"` and `Liberation Mono` inside individual widget stylesheets instead of setting edition-appropriate fonts at the application level. |
| **Hardcoded Working Directory** | `WORK_DIR = os.getcwd()` ([`main.py`](file:///home/aadi/stratOS-maneki-neko/main.py#L186)) | Fails if launched from any directory other than `/opt/maneki-neko` or the repo root. In [`welcomeScreen.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/welcomeScreen.ui#L39), icon paths hardcode `../../../../../opt/maneki-neko/...`. |
| **Qt Resource Files (`.qrc`)** | [`src/png/main.qrc`](file:///home/aadi/stratOS-maneki-neko/src/png/main.qrc) (`:/switch-on.png`) | **Breaking in PyQt6:** `pyrcc5` was removed in PyQt6. `:/` resource URLs inside QSS will fail unless replaced with `QDir.addSearchPath()` or programmatic custom widgets. |
| **Hardcoded Package UI** | [`welcomeScreen.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/welcomeScreen.ui) (5,046 lines) & [`updateProgramSRCPreference`](file:///home/aadi/stratOS-maneki-neko/main.py#L261-L366) | Every app's radio buttons (`braveAURButton`, `firefoxFLATPAKButton_4`) and stacked page index (`refDict` in [`main.py`](file:///home/aadi/stratOS-maneki-neko/main.py#L486-L585)) are hardcoded. Adding or removing a package requires editing both Qt Designer XML and 5 Python methods. |
| **GNOME-Hardcoded Settings** | [`changeDefaultsDialog.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/changeDefaultsDialog.ui#L194-L216) & [`main.py`](file:///home/aadi/stratOS-maneki-neko/main.py#L1133-L1158) | Hardcodes `gnome-control-center` and `gnome-tweaks`, and `depends=('gnome-terminal')` in [`PKGBUILD`](file:///home/aadi/stratOS-maneki-neko/PKGBUILD#L10), which breaks or pulls unwanted GNOME dependencies on Hyprland, Niri, and SwayFX editions. |
| **External Terminal Spawning** | [`invoke_in_terminal`](file:///home/aadi/stratOS-maneki-neko/main.py#L39-L151) & [`DEFAULT_TERMINAL`](file:///home/aadi/stratOS-maneki-neko/main.py#L168) | Reads `$TERM` (which is typically `xterm-256color`, not a binary name), and blocks the Qt event loop with `proc.wait()` ([L123](file:///home/aadi/stratOS-maneki-neko/main.py#L123)), freezing the GUI while the terminal is open. |
| **Unfinished Progress Page** | [`installDialog.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/installDialog.ui#L472-L579) | Contains a second stacked page (`installProgressPage`) with 4 progress bars that were never wired up to [`package_installer.py`](file:///home/aadi/stratOS-maneki-neko/src/scripts/installscripts/package_installer.py). |

---

## 2. Target Architecture & Directory Structure

### Why Decoupling UI from Backend Won't Cause `PKGBUILD` Issues
Currently, [`PKGBUILD`](file:///home/aadi/stratOS-maneki-neko/PKGBUILD#L22-L23) only runs `install -D -m755 ./main.py $pkgdir/usr/local/bin/$pkgname`, which forgets to copy `src/` entirely.
When we organize the codebase under `/opt/maneki-neko` (with a symlink `/usr/bin/maneki-neko -> /opt/maneki-neko/main.py`), Python automatically adds `/opt/maneki-neko` to `sys.path[0]`. Every submodule (`from src.core... import ...`) resolves natively with **zero extra build dependencies**.

```text
/home/aadi/stratOS-maneki-neko-qt6/
├── main.py                          # Lightweight entry point (~45 lines)
├── PKGBUILD                         # Updated Arch Linux package script (Qt6 + edition-agnostic)
├── maneki-neko.desktop              # Desktop entry template
├── data/
│   ├── packages.json                # Enriched package catalog (metadata, icons, sources, defaults)
│   ├── contributors.json            # Contributors data (replaces hardcoded QTableWidget XML)
│   └── themes.json                  # Built-in color palettes (tokyonight-dark/light, gruvbox-dark/light)
├── assets/
│   ├── icons/                       # App & UI icons (registered via QDir.addSearchPath)
│   ├── images/                      # Banner, Bedrock logo, Maneki Neko mascot
│   └── styles/
│       ├── layout_gnome.qss         # Libadwaita structural QSS (uses palette() roles, not hardcoded colors)
│       └── layout_wm.qss            # Tiling WM structural QSS (uses palette() roles + crisp focus rings)
└── src/
    ├── __init__.py
    ├── core/
    │   ├── paths.py                 # Pathlib-based asset & script resolver (no os.getcwd() bugs)
    │   ├── environment.py           # Detects GNOME vs Hyprland/Niri/SwayFX & resolves edition font
    │   ├── theme_manager.py         # Bridges qt6ct system QPalette + built-in fallback themes
    │   ├── autostart.py             # Manages ~/.config/autostart/maneki_neko.desktop
    │   ├── defaults_manager.py      # xdg-mime / edition-specific settings & theme launchers
    │   └── installer_worker.py      # QProcess runner for package_installer & bedrock strata
    ├── ui/
    │   ├── main_window.py           # Adaptive shell (HeaderBar + Theme Switcher + Pages + Footer)
    │   ├── navigation_filter.py     # Global WASD + Arrow Keys + Enter/Esc eventFilter
    │   ├── components/
    │   │   ├── adw_card.py          # Libadwaita ActionRow / PreferencesGroup style QFrame
    │   │   ├── toggle_switch.py     # Custom QPainter animated pill switch (uses active QPalette)
    │   │   └── header_bar.py        # Top bar with step indicator + persistent Theme Switcher pill
    │   ├── pages/
    │   │   ├── welcome_page.py      # Page 1: Hero welcome + Autostart toggle + Community links
    │   │   ├── overview_page.py     # Page 2: Bedrock/StratOS concepts + Edition quick-guide
    │   │   ├── actions_page.py      # Page 3: Install Strata, Change Defaults, Install Apps
    │   │   └── installer_page.py    # Page 4: Data-driven category tabs + app cards + source selector
    │   └── dialogs/
    │       ├── install_dialog.py    # Confirmation + Embedded QProcess Progress & collapsible log view
    │       ├── defaults_dialog.py   # Edition-aware Default Apps & Theme configuration
    │       └── credits_dialog.py    # Contributors list & Bedrock attribution
    └── scripts/
        └── installscripts/          # Existing bash/python helper scripts (cleaned up for QProcess)
```

```mermaid
flowchart TD
    subgraph Entry["Application Bootstrap (main.py)"]
        Env["environment.py\n1. Detect GNOME vs Hyprland/Niri/SwayFX\n2. Apply GNOME Shell Font or JetBrains Mono"]
        TM["theme_manager.py\n1. Capture System qt6ct QPalette\n2. Load Structural QSS (layout_gnome.qss / layout_wm.qss)\n3. Expose Built-in Fallback Themes"]
        Nav["navigation_filter.py\nInstall WASD + Arrow Key EventFilter"]
    end

    subgraph UI["PyQt6 QWidgets UI Layer (src/ui/)"]
        HB["HeaderBar\n(Includes Emergency/Quick Theme Switcher:\nSystem qt6ct | TokyoNight Dark/Light | Gruvbox Dark/Light)"]
        MW["MainWindow\n(Adaptive Shell + QStackedWidget)"]
        Pages["Pages 1-4\n(Welcome, Overview, Actions, Data-Driven Installer)"]
        Dialogs["Dialogs\n(Embedded QProcess InstallDialog, Edition-Aware DefaultsDialog)"]
    end

    Env --> TM --> Nav --> MW
    MW --> HB & Pages & Dialogs
    HB -- "Switch Theme / Fix Broken qt6ct" --> TM
```

---

## 3. Theming, `qt6ct` Integration & Typography Architecture

### 3.1 How System-Wide `qt6ct` + Built-in Fallback Themes Work Together
A common pitfall in Qt apps is writing QSS with hardcoded colors (`background-color: #1e1f2f;`), which completely overrides `qt6ct`. Conversely, relying *only* on `qt6ct` means a misconfigured `qt6ct.conf` (e.g., black-on-black text or missing stylesheet) makes the welcome app unreadable.

`src/core/theme_manager.py` solves both problems cleanly:

1. **Startup Capture & Direct `qt6ct.conf` Color-Only Extraction:**
   - Instead of letting the `qt6ct` platform plugin overwrite fonts or inject broken custom stylesheets, `theme_manager.py` parses `~/.config/qt6ct/qt6ct.conf` directly via Python's `configparser`:
     - Reads `[Appearance] -> color_scheme_path` (e.g., `~/.config/qt6ct/colors/<scheme>.conf` or `/usr/share/qt6ct/colors/<scheme>.conf`).
     - Parses `[ColorScheme] -> active_colors`, `inactive_colors`, and `disabled_colors` (the 20–21 hex values corresponding to Qt's `QPalette.ColorRole` indices `WindowText` through `PlaceholderText`) into a pure `QtGui.QPalette`.
     - Falls back to the startup `QApplication.palette()` if `color_scheme_path` is not set.
   - This extracts **100% of the user's `qt6ct` color scheme** while completely ignoring `[Fonts]` (`general=...`, `fixed=...`) in `qt6ct.conf`!
2. **Color-Agnostic Structural QSS (`layout_gnome.qss` & `layout_wm.qss`):**
   - Because StratOS themes GNOME Shell with the same color scheme as the system-wide Qt theme, the GNOME layout does **not** hardcode GNOME's upstream Adwaita grey colors.
   - Instead, both `layout_gnome.qss` (Libadwaita-style rounded card groups, generous padding, subtle separators) and `layout_wm.qss` (crisp borders, compact tiling margins, high-visibility focus rings) use **Qt `palette()` references** for all colors:
     ```css
     QMainWindow, QDialog {
         background-color: palette(window);
         color: palette(window-text);
     }
     QFrame#AdwCard {
         background-color: palette(base);
         border: 1px solid palette(mid);
         border-radius: 12px; /* 6px in layout_wm.qss */
     }
     QPushButton:focus, QFrame#AdwCard:focus {
         border: 2px solid palette(highlight);
     }
     ```
3. **Built-in Fallback Themes (`data/themes.json`):**
   - Ships with 5 selectable options in the HeaderBar's Theme Switcher (`QComboBox` / menu pill) and via `--theme <name>` CLI flag:
     1. **`System (qt6ct)` (Default):** Restores `SYSTEM_PALETTE` so the app natively matches whatever `qt6ct` color scheme the user or StratOS edition configured.
     2. **`TokyoNight Dark` (`tokyonight-dark`):** Bg `#1a1b26`, Card `#24283b`, Text `#c0caf5`, Accent `#7aa2f7`.
     3. **`TokyoNight Light` (`tokyonight-light`):** Bg `#d5d6db`, Card `#e1e2e7`, Text `#343b58`, Accent `#34548a`.
     4. **`Gruvbox Dark` (`gruvbox-dark`):** Bg `#282828`, Card `#3c3836`, Text `#ebdbb2`, Accent `#fe8019` / `#83a598`.
     5. **`Gruvbox Light` (`gruvbox-light`):** Bg `#fbf1c7`, Card `#ebdbb2`, Text `#3c3836`, Accent `#d65d0e` / `#458588`.
   - When the user picks a built-in theme, `theme_manager.py` constructs a `QtGui.QPalette` from `data/themes.json` and calls `app.setPalette(custom_palette)` + re-polishes the structural QSS.
4. **Misconfigured `qt6ct` Rescue Safeguards:**
   - **Auto-Contrast Sanity Check:** On startup in `System (qt6ct)` mode, `theme_manager.py` computes the luminance contrast ratio between `palette(window)` and `palette(window-text)`. If they are nearly identical (e.g., contrast ratio < 1.8 due to a broken `qt6ct` config), the app logs a warning, automatically falls back to `tokyonight-dark`, and shows a non-intrusive banner: *"Misconfigured system qt6ct palette detected — switched to built-in TokyoNight Dark theme (changeable in top bar)."*
   - **Always-Visible Theme Switcher + Hotkey (`Ctrl+T`):** The top-right HeaderBar always displays a high-contrast `🎨 Theme` selector button (and supports pressing `Ctrl+T` to cycle themes at any time, even without a mouse).

---

### 3.2 Dynamic GNOME Font Tracking vs. WM Font Selector (`JetBrains Mono` / `qt6ct`)

#### Goal
- **On a clean StratOS GNOME build:** GNOME's default font is **`Cantarell`** (with Bold weights for headers/controls), so the app uses `Cantarell`.
- **If the user changes the GNOME font (e.g., to `Rubik` via GNOME Tweaks):** The app automatically detects and uses **`Rubik`** on GNOME (while still ignoring `qt6ct`'s font so `qt6ct` only supplies the color palette).
- **On Window Manager Editions (Hyprland, Niri, SwayFX):**
  - By default on StratOS WM editions, both the app and `qt6ct` use **`JetBrains Mono`**.
  - However, WM users are given an in-app **Font Mode choice**:
    1. **`jetbrains-mono` (Default):** Forces `JetBrains Mono` (10pt) regardless of what is in `qt6ct.conf`.
    2. **`qt6ct-system`:** Reads and applies the system theme font configured under `[Fonts] -> general` in `~/.config/qt6ct/qt6ct.conf` (falling back to `JetBrains Mono` if unset).

#### Why `qt6ct` Normally Conflicts & How We Solve It
When `QT_QPA_PLATFORMTHEME=qt6ct` is active, `libqt6ct.so` hooks into `QPlatformTheme::font()` and reads `[Fonts]` from `~/.config/qt6ct/qt6ct.conf`. If a QSS stylesheet does not explicitly specify `font-family`, Qt's `QStyleSheetStyle` queries `QPlatformTheme::font()` from `qt6ct` instead of `QApplication.setFont()`.

In Qt6's font cascade, **Application Stylesheet (`app.setStyleSheet`) always beats `qt6ct` (`QPlatformTheme`)**:
$$\text{Widget QSS} > \text{Application QSS} > \text{QWidget.setFont()} > \text{QApplication.setFont()} > \text{qt6ct } (\text{QPlatformTheme::font()})$$

We therefore combine **Edition-Specific Font Resolution** with **Runtime `{{FONT_FAMILY}}` QSS Template Injection**:

1. **Step 1 — Resolve the Active Font (`src/core/environment.py`):**
   - **On GNOME (`ui_mode == "gnome"`):**
     - Queries `gsettings get org.gnome.desktop.interface font-name` (cached in `settings.json` for instant startup and refreshed asynchronously).
     - On a clean StratOS GNOME installation, this resolves to **`Cantarell`** (11pt).
     - If the user changes their GNOME font to **`Rubik`** (e.g., `'Rubik 11'`), `query_gnome_interface_font()` parses `"Rubik"` and `11`.
     - `qt6ct`'s font is never used on GNOME—only `qt6ct`'s color palette is loaded.
   - **On Window Manager Editions (`Hyprland`, `niri`, `sway` / SwayFX):**
     - Checks the user's saved `wm_font_mode` preference in `~/.config/maneki-neko/settings.json`:
       - If `"jetbrains-mono"` (default): resolves to **`JetBrains Mono`** (10pt).
       - If `"qt6ct-system"`: parses `[Fonts] -> general` from `~/.config/qt6ct/qt6ct.conf` (which defaults to `JetBrains Mono` on clean StratOS WM builds, or uses the user's custom `qt6ct` font).
2. **Step 2 — Runtime `{{FONT_FAMILY}}` Template Injection into QSS (`src/core/theme_manager.py`):**
   - Both `layout_gnome.qss` and `layout_wm.qss` use a `{{FONT_FAMILY}}` template token at the root `*` selector:
     ```css
     /* layout_gnome.qss — Dynamically populated with GNOME's active font (Cantarell by default, or Rubik if changed) */
     * {
         font-family: "{{FONT_FAMILY}}", "Cantarell", sans-serif;
     }
     QLabel#HeaderTitle, QLabel#SectionTitle, QPushButton {
         font-family: "{{FONT_FAMILY}}", "Cantarell", sans-serif;
         font-weight: bold;
     }
     QPlainTextEdit#TerminalLogView {
         font-family: "JetBrains Mono", monospace;
         font-weight: normal;
     }
     ```
     ```css
     /* layout_wm.qss — Populated with "JetBrains Mono" (default) or the user's qt6ct font when wm_font_mode == "qt6ct-system" */
     * {
         font-family: "{{FONT_FAMILY}}", "JetBrains Mono", monospace;
     }
     ```
   - When `ThemeManager._apply_structural_stylesheet()` loads the `.qss` file, it substitutes `{{FONT_FAMILY}}` with the active font family before calling `app.setStyleSheet(...)`.
3. **Step 3 — Live Font Refresh (`refresh_edition_font()`):**
   - If a GNOME user changes their font in GNOME Tweaks, or a WM user toggles between `JetBrains Mono (Default)` and `System (qt6ct)` font in the UI (or edits `qt6ct`), `ThemeManager` re-renders `{{FONT_FAMILY}}` in the stylesheet immediately!

---

### 3.3 Persistent User Preferences Config (`~/.config/maneki-neko/settings.json`)
To ensure **instant launch times** and provide a single source of truth across all modules (`theme_manager.py`, `environment.py`, `installer_page.py`), Maneki Neko stores user preferences and cached environment state in `~/.config/maneki-neko/settings.json`:

```json
{
  "theme": "system",
  "wm_font_mode": "jetbrains-mono",
  "cached_gnome_font": {
    "family": "Cantarell",
    "size": 11
  },
  "cached_qt6ct_font": {
    "family": "JetBrains Mono",
    "size": 10
  },
  "install_flatpaks_system_wide": true,
  "package_source_preferences": {
    "librewolf": "aur",
    "vlc": "pacman",
    "onlyoffice": "flatpak"
  }
}
```
- **Fast Startup Path:** On launch, Maneki Neko immediately reads `settings.json` (< 1 ms) to apply the user's preferred `theme` (`system` vs `tokyonight-*` / `gruvbox-*`), `wm_font_mode` (`jetbrains-mono` vs `qt6ct-system`), and cached font family without blocking the initial window paint on external subprocesses (`gsettings`), then verifies `gsettings` / `qt6ct.conf` in the background.

---

## 4. Adaptive UX: GNOME Tour Carousel vs. Tiling WMs (Hyprland / Niri / SwayFX)

### 4.1 Layout & Geometry Differences

| Feature | GNOME Edition (`ui_mode == "gnome"`) | Tiling WM Editions (`ui_mode == "wm"`) |
| :--- | :--- | :--- |
| **UI Layout Metaphor** | **GNOME Tour (`AdwCarousel` + `AdwCarouselIndicatorDots`)**: Full-window horizontal animated slide carousel with pagination dots in the `HeaderBar`, floating circular `<` / `>` overlay buttons on the left/right edges, and no bottom footer bar. | **Keyboard-Driven Tiling App**: 4-step `HeaderStepButton` pills in `HeaderBar`, full-width responsive cards (`6px` radius), explicit `2px` focus rings on active card, bottom status bar showing keybind hints (`[WASD/Arrows] Navigate` • `[Space] Toggle` • `[Enter] Continue` • `[Ctrl+T] Theme`). |
| **Window Sizing** | Comfortable floating default (`920x660`), minimum `760x540`. | Tiling-friendly minimum (`600x450`) and **no maximum size cap** (fixes the [`1040x920` maximumSize bug](file:///home/aadi/stratOS-maneki-neko/src/ui/welcomeScreen.ui#L19-L24) that breaks tiling in Niri/Hyprland). |
| **Font** | GNOME's active `gsettings` font (**`Cantarell`** by default on clean StratOS, or e.g. **`Rubik`** if changed by user), injected via `{{FONT_FAMILY}}` in QSS above `qt6ct`. | User-selectable between **`JetBrains Mono` (Default)** and **`System (qt6ct Font)`** (`[Fonts] -> general` in `qt6ct.conf`, which also defaults to `JetBrains Mono` on StratOS WMs). |

---

### 4.2 GNOME Tour Carousel Architecture (`src/ui/components/adw_carousel.py`)

When running in the GNOME Edition (`ui_mode == "gnome"`), Maneki Neko replicates the official **GNOME Tour (`gnome-tour`)** visual layout and smooth horizontal slide physics:

```mermaid
flowchart TD
    subgraph HeaderBar["HeaderBar (GNOME Mode)"]
        Logo["Left: 24px Maneki Neko Emblem"]
        Dots["Center: CarouselIndicatorDots (• • ● • • • •)"]
        Menu["Right: HamburgerMenuButton (☰)\n(Theme, Sync GNOME Font, Autostart, Credits)"]
    end

    subgraph Viewport["AdwCarouselWidget (Full-Bleed Canvas Below HeaderBar)"]
        PrevBtn["Left Edge (y=50%):\nCircular '<' Chevron Button\n(Hidden on Slide 0)"]
        SlideCanvas["Animated Horizontal Slide Track\nx_i = round((i - scrollPosition) * width)\nQEasingCurve.OutCubic (300ms)"]
        NextBtn["Right Edge (y=50%):\nCircular '>' Chevron Button\n(Accent Highlight Fill on Slide 0)"]
    end

    Dots <-->|"scrollPositionChanged(float)\n& dotClicked(int)"| SlideCanvas
    PrevBtn -->|"scroll_to(index - 1)"| SlideCanvas
    NextBtn -->|"scroll_to(index + 1)"| SlideCanvas
```

#### 1. `CarouselIndicatorDots` in the `HeaderBar` (`AdwCarouselIndicatorDots` Equivalent)
- Replaces the text step buttons in the center of `HeaderBar` when `ui_mode == "gnome"`.
- Custom `QPainter` widget that renders `N` circular pagination dots horizontally centered in the `HeaderBar`.
- Driven continuously by the carousel's `scrollPosition: float` property:
  - For each dot `i`, proximity is computed as $p_i = \max(0.0, 1.0 - |i - \text{scrollPosition}|)$.
  - **Radius interpolation:** Smoothly scales between `3.0px` (`6px` diameter when inactive) and `4.5px` (`9px` diameter when active).
  - **Color/Opacity interpolation:** Smoothly blends between `35%` alpha `WindowText` (inactive) and `100%` alpha `WindowText` / `Highlight` (active).
- Clicking any dot triggers `carousel.scroll_to(i, animated=True)`.

#### 2. `AdwCarouselWidget` with Smooth Horizontal Slide Physics
- Standard `QStackedWidget` cannot render two pages side-by-side during a transition. `AdwCarouselWidget` is a custom container widget managing a list of slide widgets with a continuous `QtCore.pyqtProperty(float)` named **`scrollPosition`**:
  - **Side-by-Side Sliding Geometry:** During any frame where `scrollPosition` is $s \in [0, N-1]$, each slide $i$ is sized to `(viewport.width(), viewport.height())` and positioned at:
    $$x_i = \text{round}\big((i - s) \times \text{viewport.width()}\big), \quad y_i = 0$$
  - **Zero Idle Overhead:** Only slides whose horizontal bounds $[x_i, x_i + W)$ intersect $[0, W)$ are set `visible = True` during the animation; all off-screen slides remain hidden.
  - **Mid-Flight Interruption & Easing:** Uses `QtCore.QPropertyAnimation(self, b"scrollPosition")` with `QEasingCurve.Type.OutCubic` (`280–320ms`). Triggering another slide change while an animation is already running starts smoothly from the current fractional `scrollPosition` without snapping.
  - **Supported Navigation Inputs:**
    - Floating `<` and `>` circular chevron buttons.
    - Clicking a dot in `CarouselIndicatorDots`.
    - Keyboard `A` / `D` or `Left` / `Right` Arrow keys (via `NavigationFilter`).
    - Touchpad 2-finger horizontal swipe / horizontal scroll wheel (`QWheelEvent`).

#### 3. Floating Circular `<` and `>` Overlay Buttons (`CarouselNavButton`)
- Custom `QPainter` circular buttons (`40x40px`) anchored vertically centered (`y = height // 2 - 20`) at `22px` from the left and right edges of `AdwCarouselWidget`:
  - **On Slide 0 ("Let's Begin" / Welcome Hero):**
    - The left `<` button is **hidden**.
    - The right `>` button is styled as a **prominent accent circle** (`QPalette.ColorRole.Highlight` fill with crisp `HighlightedText` chevron `>`), replicating the exact call-to-action button on Slide 1 of GNOME Tour.
  - **On Intermediate Slides (`1 .. N-2`):**
    - Both `<` and `>` buttons are visible, rendered as subtle circular pills (`QPalette.ColorRole.Button` / `AlternateBase` fill with a `1px` `Mid` border, brightening on hover).
  - **On Final Slide (`N-1`, Curated Software Installer):**
    - The left `<` button remains visible; the right `>` button hides so focus goes to the **"Install Selected (N)"** primary action pill.

#### 4. The 7 GNOME Tour Slides (`src/ui/pages/gnome_tour_slides.py`)
In GNOME mode, the wizard is presented as a cohesive 7-slide visual tour (with no bottom `FooterBar` clutter):
1. **Slide 0 — Welcome ("Let's Begin"):**
   - Centered high-DPI StratOS / Maneki Neko hero illustration (`~400x240px`), bold `22pt` heading **"Welcome to StratOS Linux"**, muted 2-line subtitle *"Learn about the key features in StratOS Linux (GNOME Edition) and set up your system."*, and a compact row of subtle pill buttons for Quick Links (*Documentation*, *GitHub*, *Discord*, *Credits*).
2. **Slide 1 — Multi-Strata Architecture:**
   - Centered hero artwork (`both apt and pacman.png`), bold `20pt` title **"Multi-Strata Architecture"**, and 2-line caption *"Combine Arch Linux, Fedora, and Ubuntu packages seamlessly on one system powered by Bedrock Linux."*
3. **Slide 2 — Unified Package & Stratum Tooling:**
   - Centered hero artwork (`package manager.png`), bold `20pt` title **"Fetch Strata on Demand"**, and 2-line caption *"Need a package from Ubuntu or Fedora? Fetch its stratum in one click and use apt, dnf, or pacman transparently."*
4. **Slide 3 — Tailored Desktop Experience:**
   - Centered hero artwork (`desktop setup.png`), bold `20pt` title **"Cohesive Desktop Experience"**, and 2-line caption *"Automatically syncs with your GNOME Shell font and system-wide qt6ct color palette."*
5. **Slide 4 — Ready-to-Code Developer Tools:**
   - Centered hero artwork (`neovim config.png`), bold `20pt` title **"StratVIM & Stratmacs"**, and 2-line caption *"Jump straight into development with pre-configured Neovim and Emacs distributions."*
6. **Slide 5 — System Setup & Strata Management (`SetupPage`):**
   - Hosted inside the carousel with `76px` left/right horizontal margins (so the floating `<` and `>` circular buttons sit cleanly in the gutters outside the `AdwPreferencesGroup` cards).
7. **Slide 6 — Curated Software Installer (`PackagesPage`):**
   - Hosted inside the carousel with `76px` left/right horizontal margins, search/category filter bar, package cards, and a centered bottom **"Install Selected (N)"** primary pill button.

---

### 4.3 Keyboard Navigation (`WASD` + Arrow Keys)
Implemented in `src/ui/navigation_filter.py` (~60 lines) via an application-wide `QObject.eventFilter`:
- **Bypassed** only when focus is inside a text input widget (`QLineEdit`, `QPlainTextEdit`).
- **`W` / `Up Arrow`**: Focus previous interactive card or button (`focusPreviousChild()`).
- **`S` / `Down Arrow`**: Focus next interactive card or button (`focusNextChild()`).
- **`A` / `Left Arrow`**: Switch to previous category in Package Installer (or cycle package source `Pacman` ↔ `Flatpak` ↔ `AUR` when focused on a package card).
- **`D` / `Right Arrow`**: Switch to next category in Package Installer (or cycle package source).
- **`Space`**: Toggle the checkbox/switch on the focused package card or autostart row.
- **`Enter` / `Return`**: Trigger primary action (`Next` / `Install`).
- **`Escape` / `Backspace`**: Go back one page or close the current dialog.
- **`Ctrl+T`**: Cycle through `System (qt6ct)` → `tokyonight-dark` → `tokyonight-light` → `gruvbox-dark` → `gruvbox-light`.

### 4.4 Unified `xdg-mime` Default Applications Engine (`src/core/defaults_manager.py`) & Adaptive UI

Because GNOME 47+ merged `default-apps` into a non-CLI-addressable subpage of `gnome-control-center applications`—and because GNOME Settings lacks options for **Default Text Editor**, **Default PDF Viewer**, and **Default Office Suite**—Maneki Neko uses a **single shared `xdg-mime` / `mimeapps.list` backend** (`src/core/defaults_manager.py`) that powers both the GNOME Edition and Window Manager Editions (`Hyprland`, `Niri`, `SwayFX`).

```mermaid
flowchart LR
    subgraph Scanner["1. Multi-Source .desktop Scanner (defaults_manager.py)"]
        SysDir["/usr/share/applications\n/usr/local/share/applications"]
        UserDir["~/.local/share/applications"]
        FpSys["/var/lib/flatpak/exports/share/applications"]
        FpUser["~/.local/share/flatpak/exports/share/applications"]
        BedrockDir["/bedrock/cross/applications"]
    end

    subgraph Parser["2. Metadata, Source & Favicon Extractor"]
        Entry["DesktopAppEntry\n• desktop_id ('firefox.desktop')\n• name ('Mozilla Firefox')\n• source_badge ('Pacman', 'Flatpak (System)', 'Flatpak (User)', 'APT (Ubuntu)')\n• icon (Resolved QIcon / Favicon)\n• mime_types (set[str])"]
    end

    subgraph Applicator["3. XDG MIME Persistence"]
        MimeApps["~/.config/mimeapps.list\n& xdg-mime default <id> <mime>"]
    end

    subgraph UI["4. Edition-Specific UI/UX"]
        GnomeUI["GNOME Edition UX:\nAdwActionRow per category with live Favicon,\n'App • Source' subtitle, Icon+Badge QComboBox,\n+ 'Open GNOME Settings to change default apps'"]
        WMUI["Window Manager Edition UX:\nKeyboard-driven (WASD / A-D cycle or popup)\nDefault App rows with Favicon & Source Pill"]
    end

    Scanner --> Parser
    Parser --> UI
    UI --> Applicator
```

#### 1. Shared Backend: `.desktop` Scanning Across Native, Flatpak & Bedrock Strata
`DefaultsManager` scans the following directories in priority order, deduplicating by canonical `desktop_id` (while keeping separate entries when both a native and a Flatpak version of the same app are installed, e.g. `firefox.desktop` vs `org.mozilla.firefox.desktop`):
1. **`/usr/share/applications`** — System packages installed via `pacman`.
2. **`/var/lib/flatpak/exports/share/applications`** — System-wide Flatpak applications (`--system`).
3. **`~/.local/share/flatpak/exports/share/applications`** — User-space Flatpak applications (`--user`).
4. **`/bedrock/cross/applications`** — Cross-stratum applications exported by Bedrock Linux (e.g. `apt` packages from an Ubuntu stratum or `dnf` packages from a Fedora stratum).
5. **`/usr/local/share/applications`** & **`~/.local/share/applications`** — User/script-installed applications (e.g. StratVIM, custom AppImages, local builds).

*(Ignores entries with `NoDisplay=true` or `Hidden=true` unless they are already the active default handler.)*

#### 2. Detecting Installed Source (Package Source Badge)
For every discovered `.desktop` file, `DefaultsManager` determines its **Installed Source (`source_badge`)** without spawning slow per-file subprocesses:
- **Flatpak (System):** Path is inside `/var/lib/flatpak/...` (or entry has `X-Flatpak=` and resides in system exports) → Badge: **`Flatpak (System)`**
- **Flatpak (User):** Path is inside `~/.local/share/flatpak/...` → Badge: **`Flatpak (User)`**
- **AUR / Script (`/usr/local/bin`, `/usr/local/share/applications`, `~/.local/share/applications`):** Badge: **`AUR/Script`**.
- **Standard Package Manager (`/usr/bin` / `/usr/share/applications` — Pacman, APT, DNF):** Omits the package manager badge (`source_badge == ""`), displaying only the clean application name.

#### 3. Resolving the Program Favicon (`QIcon`)
Each `DesktopAppEntry` resolves its `Icon=` key into a crisp `QtGui.QIcon` using a 4-tier lookup:
1. **Bundled StratOS High-DPI App Icons (via `data/packages.json`):** Dynamically indexes `id`, `sources`, and `desktop_aliases` from `data/packages.json` to `assets/icons/app_icons/`.
2. **Flatpak & Bedrock Exported Icon Themes:** Searches:
   - `/var/lib/flatpak/exports/share/icons/hicolor/{scalable,128x128,64x64,48x48}/apps/<Icon>.{svg,png}`
   - `~/.local/share/flatpak/exports/share/icons/hicolor/{scalable,128x128,64x64,48x48}/apps/<Icon>.{svg,png}`
   - `/bedrock/cross/icons/...` and `/usr/share/pixmaps/<Icon>.{svg,png}`
3. **Absolute Path:** If `Icon=` is an absolute file path (`/.../icon.png`), loads it directly.
4. **System Icon Theme Fallback:** Calls `QtGui.QIcon.fromTheme(icon_name)` with a fallback generic application icon so every item in the GUI always displays a clean favicon.

#### 4. Supported Default Application Categories & Granular Office MIME Type Groups

Why a single **"Default Office Suite"** dropdown breaks down:
- Modular office suites (such as **LibreOffice** and **Craft / Calligra**) ship separate `.desktop` files for each component (`libreoffice-writer.desktop` / `WordCraft`, `libreoffice-calc.desktop` / `GridCraft`, `libreoffice-impress.desktop` / `DeckCraft`), where each `.desktop` file only advertises its specific document, spreadsheet, or presentation MIME types.
- When all office MIME types are pooled into a single `"office"` category using `entry.mime_types & target_mimes`, all three component `.desktop` apps appear in the same dropdown (e.g., `DeckCraft`, `GridCraft`, `LibreOffice Calc`, `LibreOffice Impress`, `LibreOffice Writer`, `WordCraft`). Worse, selecting `LibreOffice Writer` or `DeckCraft` for a single combined category would assign a presentation or word processor `.desktop` handler to spreadsheets!
- Conversely, unified suites like **ONLYOFFICE Desktop Editors** (`org.onlyoffice.desktopeditors.desktop`) or **WPS Office** advertise all three MIME groups in a single `.desktop` file and will naturally appear as a valid candidate in all three rows.

Therefore, Office defaults are split into **3 dedicated, format-complete categories** (**Documents**, **Spreadsheets**, and **Presentations**), giving 8 total Default Application rows:

| Category ID | Display Label | Subtitle / Format Summary | Complete MIME Types Updated in `~/.config/mimeapps.list` & `xdg-mime` |
| :--- | :--- | :--- | :--- |
| **`browser`** | **Default Web Browser** | Handles web links (HTTP/HTTPS) and HTML pages | `x-scheme-handler/http`, `x-scheme-handler/https`, `text/html`, `application/xhtml+xml` |
| **`editor`** | **Default Text & Code Editor** | Handles plain text, Markdown, config files, and source code | `text/plain`, `text/markdown`, `text/x-python`, `text/x-shellscript`, `application/json` |
| **`pdf`** | **Default PDF Viewer** | Handles PDF documents (`application/pdf`) | `application/pdf` |
| **`office_doc`** | **Default Document Viewer & Editor** | Supports OpenDocument Text (`.odt`, `.ott`, `.fodt`), Microsoft Word (`.docx`, `.doc`, `.dotx`, `.docm`), and Rich Text Format (`.rtf`) | • **OpenDocument Text:** `application/vnd.oasis.opendocument.text`, `application/vnd.oasis.opendocument.text-template`, `application/vnd.oasis.opendocument.text-flat-xml`, `application/vnd.oasis.opendocument.text-master`<br>• **Microsoft Word (Modern OOXML & Legacy):** `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `application/vnd.openxmlformats-officedocument.wordprocessingml.template`, `application/vnd.ms-word.document.macroEnabled.12`, `application/msword`, `application/vnd.ms-word`<br>• **Rich Text Format:** `application/rtf`, `text/rtf` |
| **`office_sheet`** | **Default Spreadsheet App** | Supports OpenDocument Spreadsheets (`.ods`, `.ots`, `.fods`), Microsoft Excel (`.xlsx`, `.xls`, `.xlsm`, `.xltx`), and CSV/TSV | • **OpenDocument Spreadsheet:** `application/vnd.oasis.opendocument.spreadsheet`, `application/vnd.oasis.opendocument.spreadsheet-template`, `application/vnd.oasis.opendocument.spreadsheet-flat-xml`<br>• **Microsoft Excel (Modern OOXML & Legacy):** `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `application/vnd.openxmlformats-officedocument.spreadsheetml.template`, `application/vnd.ms-excel.sheet.macroEnabled.12`, `application/vnd.ms-excel.sheet.binary.macroEnabled.12`, `application/vnd.ms-excel`, `application/msexcel`<br>• **Delimited Data:** `text/csv`, `text/tab-separated-values` |
| **`office_pres`** | **Default Presentation App** | Supports OpenDocument Presentations (`.odp`, `.otp`, `.fodp`) and Microsoft PowerPoint (`.pptx`, `.ppsx`, `.ppt`, `.pptm`) | • **OpenDocument Presentation:** `application/vnd.oasis.opendocument.presentation`, `application/vnd.oasis.opendocument.presentation-template`, `application/vnd.oasis.opendocument.presentation-flat-xml`<br>• **Microsoft PowerPoint (Modern OOXML & Legacy):** `application/vnd.openxmlformats-officedocument.presentationml.presentation`, `application/vnd.openxmlformats-officedocument.presentationml.slideshow`, `application/vnd.openxmlformats-officedocument.presentationml.template`, `application/vnd.ms-powerpoint.presentation.macroEnabled.12`, `application/vnd.ms-powerpoint`, `application/mspowerpoint` |
| **`image`** | **Default Image Viewer** | Handles PNG, JPEG, WebP, GIF, and SVG images | `image/png`, `image/jpeg`, `image/webp`, `image/gif`, `image/svg+xml` |
| **`media`** | **Default Video & Media Player** | Handles MP4, MKV, WebM video and MP3, FLAC, Ogg audio | `video/mp4`, `video/x-matroska`, `video/webm`, `audio/mpeg`, `audio/flac`, `audio/ogg` |

#### 5. Strict Candidate Filtering for Document, Spreadsheet & Presentation Apps
- To ensure each of the three Office dropdowns only lists true Document, Spreadsheet, or Presentation applications (and doesn't accidentally list a plain text editor in **Default Spreadsheet App** just because that text editor advertises `text/csv`):
  - Add a `required_match_mimes: tuple[str, ...] | None = None` field to `DefaultCategorySpec`.
  - When `DefaultsManager.get_candidates_for_category(spec)` filters `.desktop` entries, it checks `entry.mime_types & set(spec.required_match_mimes or spec.mime_types)`.
  - When the user selects an app, `DefaultsManager.set_default_for_category(spec, desktop_id)` writes **all** `spec.mime_types` (including `text/csv` for spreadsheets and `application/rtf` / `text/rtf` for documents) to `~/.config/mimeapps.list` and `xdg-mime`.
  - Specifically:
    - **`office_doc` (`required_match_mimes`):** Matches apps advertising at least one core document format (`application/vnd.oasis.opendocument.text`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `application/msword`, `application/rtf`) -> shows `LibreOffice Writer`, `WordCraft`, `ONLYOFFICE Desktop Editors`, `AbiWord`, etc.
    - **`office_sheet` (`required_match_mimes`):** Matches apps advertising at least one core spreadsheet format (`application/vnd.oasis.opendocument.spreadsheet`, `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `application/vnd.ms-excel`) -> shows `LibreOffice Calc`, `GridCraft`, `ONLYOFFICE Desktop Editors`, `Gnumeric`, etc. (excluding plain text editors that only claim `text/csv`).
    - **`office_pres` (`required_match_mimes`):** Matches apps advertising at least one core presentation format (`application/vnd.oasis.opendocument.presentation`, `application/vnd.openxmlformats-officedocument.presentationml.presentation`, `application/vnd.ms-powerpoint`) -> shows `LibreOffice Impress`, `DeckCraft`, `ONLYOFFICE Desktop Editors`, etc.

#### 6. UI/UX Presentation (Both GNOME & Window Manager Editions)
- Uses `NoWheelComboBox` in every `DefaultAppRow` so scrolling the page never accidentally changes a default application, and `WASD`/Arrow cycling is disabled on `DefaultAppRow`.
- In `SetupPage` (`src/ui/pages/setup_page.py`), the **Default Applications** `AdwPreferencesGroup` renders all 8 `DefaultAppRow` cards cleanly with their resolved favicons (`QIcon`) and simplified source badges (`Flatpak (System)`, `Flatpak (User)`, `AUR/Script`, or omitted for `/usr/bin` package manager apps).

---

## 5. Exact PyQt5 → PyQt6 Technical Migration Reference

| Feature / API | PyQt5 (Legacy `main.py`) | PyQt6 (New Target) |
| :--- | :--- | :--- |
| **Imports** | `from PyQt5 import QtWidgets, QtCore, QtGui` | `from PyQt6 import QtWidgets, QtCore, QtGui` |
| **Event Loop Execution** | `app.exec_()` / `dialog.exec_()` / `msg.exec_()` | `app.exec()` / `dialog.exec()` / `msg.exec()` (`.exec_()` was removed in PyQt6) |
| **CheckState Enums** | `QtCore.Qt.Checked` / `QtCore.Qt.Unchecked` | `QtCore.Qt.CheckState.Checked` / `QtCore.Qt.CheckState.Unchecked` |
| **Alignment Enums** | `QtCore.Qt.AlignCenter` | `QtCore.Qt.AlignmentFlag.AlignCenter` |
| **Orientation Enums** | `QtCore.Qt.Horizontal` / `QtCore.Qt.Vertical` | `QtCore.Qt.Orientation.Horizontal` / `QtCore.Qt.Orientation.Vertical` |
| **FocusPolicy Enums** | `QtCore.Qt.StrongFocus` / `QtCore.Qt.NoFocus` | `QtCore.Qt.FocusPolicy.StrongFocus` / `QtCore.Qt.FocusPolicy.NoFocus` |
| **Key Enums** | `QtCore.Qt.Key_W`, `QtCore.Qt.Key_Up` | `QtCore.Qt.Key.Key_W`, `QtCore.Qt.Key.Key_Up` |
| **QPalette Roles** | `QtGui.QPalette.Window`, `QtGui.QPalette.WindowText` | `QtGui.QPalette.ColorRole.Window`, `QtGui.QPalette.ColorRole.WindowText` |
| **QMessageBox Enums** | `QMessageBox.Ok`, `QMessageBox.Information`, `QMessageBox.Warning`, `QMessageBox.Critical` | `QMessageBox.StandardButton.Ok`, `QMessageBox.Icon.Information`, `QMessageBox.Icon.Warning`, `QMessageBox.Icon.Critical` |
| **QFrame Enums** | `QFrame.Box`, `QFrame.NoFrame`, `QFrame.Plain` | `QFrame.Shape.Box`, `QFrame.Shape.NoFrame`, `QFrame.Shadow.Plain` |
| **Resource System** | `main.qrc` compiled with `pyrcc5` (`:/switch-on.png`) | `QtCore.QDir.addSearchPath("icons", str(ASSETS_DIR / "icons"))` + custom `QPainter` `ToggleSwitch` widget |

---

## 6. Data-Driven Package Catalog & Native `QProcess` Installer

### 6.1 Enriched `data/packages.json`
Consolidates package IDs, display names, categories, summaries, icon paths, default checked states, and available sources (`pacman`, `flatpak`, `aur`, `script`) into a single JSON file so the Package Installer page is 100% data-driven and requires zero UI edits when packages change.

### 6.2 Native Qt6 Progress & Log View (`installer_worker.py`)
- Completes the unfinished `installProgressPage` from [`installDialog.ui`](file:///home/aadi/stratOS-maneki-neko/src/ui/installDialog.ui#L472-L579) using `QtCore.QProcess`.
- Runs non-root tasks (`aurPackageBuilder.sh`, user-scope `flatpak`) first, followed by a **single consolidated `pkexec` root step** (`aurPackageInstaller.sh` + `pacmanPackageInstaller.sh` + system-wide `flatpak`) so the user only enters their Polkit password once.
- Streams real-time stdout/stderr into the 4 stage `QProgressBar`s and a collapsible `JetBrains Mono` terminal output drawer.

---

## 7. Phased Implementation Roadmap

1. **Phase 1 — Scaffolding & Environment/Theme Core:**
   - Set up `/home/aadi/stratOS-maneki-neko-qt6` directory layout and copy image/icon assets.
   - Implement `paths.py`, `environment.py` (DE/WM detection + dynamic GNOME `gsettings` font (`Cantarell` default / user custom font like `Rubik`) vs. `JetBrains Mono` on WMs), and `theme_manager.py` (direct `qt6ct.conf` color-only palette extraction + contrast check + `{{FONT_FAMILY}}` QSS template injection).
2. **Phase 2 — Reusable Components, Structural QSS & `WASD`/Arrow Navigation:**
   - Build `ToggleSwitch` (using `palette(highlight)`), `AdwCard` (`AdwActionRow` style), and `HeaderBar` (with the persistent Theme Switcher dropdown).
   - Write `layout_gnome.qss` and `layout_wm.qss` using `palette()` roles and root `* { font-family: ... }` rules that override `qt6ct`'s font config while preserving `qt6ct` colors.
   - Implement `navigation_filter.py` (`WASD` + Arrow keys + `Space`/`Enter`/`Esc`/`Ctrl+T`).
3. **Phase 3 — Porting Pages & Dialogs to Modular PyQt6:**
   - Build `MainWindow`, `WelcomePage`, `OverviewPage`, `ActionsPage`, and data-driven `PackageInstallerPage` (backed by `data/packages.json`).
   - Build edition-aware `DefaultsDialog` and `CreditsDialog`.
4. **Phase 4 — Native `QProcess` Package & Stratum Installer:**
   - Wire `InstallDialog` and `installer_worker.py` to the installation scripts with real-time progress bars and collapsible terminal log view.
5. **Phase 5 — Arch Linux `PKGBUILD` & Multi-Edition Testing:**
   - Update `PKGBUILD` (`python-pyqt6`, `qt6-wayland`, `qt6-svg`, `qt6ct` in `optdepends`, full `/opt/maneki-neko` installation) and test `--mode gnome` and `--mode wm` across all 5 theme modes.

---

## 8. Packaging & Automated `PKGBUILD` Dependencies Reference

Mirrored from `requirements.txt` for use when generating the automated Arch / StratOS `PKGBUILD`.

### 8.1 Python Dependency
- **Only third-party Python package:** `PyQt6>=6.6.0` (verified with `PyQt6 6.12.0` / `PyQt6-Qt6 6.12.0` / `PyQt6-sip 13.13.0`).
- All other imports in `src/` and `test_env/` are strictly Python standard library modules (`argparse`, `configparser`, `copy`, `dataclasses`, `json`, `os`, `pathlib`, `re`, `shutil`, `subprocess`, `sys`, `tempfile`, `typing`).
- **Minimum Python version:** `>= 3.10`.
- On Arch / StratOS Linux, use the system package `python-pyqt6` instead of `pip`.

### 8.2 Suggested `PKGBUILD` `depends` & `optdepends`

```bash
depends=(
    'python>=3.10'
    'python-pyqt6'
    'qt6-wayland'   # Wayland platform plugin (GNOME, Hyprland, Niri, SwayFX)
    'qt6-svg'       # SVG icon rendering (stratmacs.svg, stratvim.svg, hicolor SVGs)
    'qt6ct'         # System-wide Qt6 color palette sync & SetupPage config launcher
    'gnome-tweaks'  # GNOME Shell font & appearance launcher on SetupPage
    'bash'          # Executes src/scripts/installscripts/*.sh
    'polkit'        # Provides pkexec for privileged pacman / AUR / brl actions
    'xdg-utils'     # Provides xdg-mime and xdg-open (default apps & WM configs)
    'pacman'        # System updates and package installation
)

optdepends=(
    'bedrock-linux: fetch/remove Arch, Fedora, and Ubuntu strata (brl)'
    'flatpak: install Flatpak apps and scan Flatpak .desktop exports'
    'yay: build and batch-install AUR packages via privileged_batch_installer.py'
    'glib2: sync GNOME Shell interface font via gsettings'
    'nwg-look: launch GTK theme settings from SetupPage (WM editions)'
    'kitty: optional terminal fallback for interactive TUI scripts'
    'foot: optional terminal fallback for interactive TUI scripts'
    'alacritty: optional terminal fallback for interactive TUI scripts'
    'gnome-terminal: optional terminal fallback for interactive TUI scripts'
    'ptyxis: optional terminal fallback for interactive TUI scripts'
    'xterm: final terminal fallback for interactive TUI scripts'
)
```

*(Note: `detect_preferred_terminal()` also checks `kgx`, `wezterm`, `xfce4-terminal`, and `konsole` before falling back to `xterm`.)*



---

## 9. Responsive UI Architecture & Resolution-Aware Launch Geometry *(Implemented)*

> **Goal:** Eliminate all UI element overlaps/clipping down to minimum window sizes (`680×500` GNOME, `640×480` WM), keep full-screen/maximized layouts readable via a centered max-width content clamp (`AdwClamp` pattern), and launch at an ergonomic, non-intrusive size across `1280×800` VMs, laptops, standard desktops, and HiDPI displays — while keeping the window freely resizable by the user.

### 9.1 Breakpoint System & Reusable Responsive Primitives
- **`ResponsiveState` (`src/ui/responsive.py`):**
  - **Width tiers:** `compact` (`< 780px`), `medium` (`780–919px`), `expanded` (`≥ 920px`).
  - **Height tiers:** `short` (`< 580px`), `regular` (`≥ 580px`).
  - Dynamically adjusts page gutters (`54 / 64 / 78px` GNOME; `16 / 24 / 32px` WM), floating `<` / `>` carousel nav button diameters (`34 / 36 / 40px`) and insets (`10 / 14 / 22px`), vertical margins, and `OverviewPage` reflow (`LeftToRight` at `≥ 860px`, `TopToBottom` with preview card on top below `860px`).
- **`FlowLayout` (`src/ui/components/flow_layout.py`):** Wrapping `QLayout` with `hasHeightForWidth()` and optional centered row alignment — powers `PackagesPage` category filter pills (1 row when wide, 2 crisp rows when narrow) and `GnomeTourSlide` Slide 0 quick-action links.
- **`ContentClamp` (`src/ui/responsive.py`):** Libadwaita `AdwClamp` equivalent capping centered reading width to `980px` (GNOME) / `1040px` (WM) when maximized or full-screen tiled, while keeping scrollbars pinned to the window's outer edge.
- **`ResponsivePixmapLabel` & `ElidingLabel` (`src/ui/responsive.py`):** Aspect-ratio-preserving HiDPI artwork scaling for `GnomeTourSlide` and `OverviewPage`, plus right-eliding labels for `FooterBar` keybind hints and console status so text never overlaps sibling buttons.
- **Component Hardening:**
  - `HeaderStepButton` implements `minimumSizeHint()` with bold font metrics and `Fixed` size policy so category/step pills never crush.
  - `PackagesPage` top filter bar uses 3 semantic rows (Title + Flatpak scope toggle; Expanding search bar + Reset/Clear; `FlowLayout` category pills).
  - `AdwActionRow` supports 2-row compact control stacking; `DefaultAppRow` uses `NoWheelComboBox` with content-aware inline width (`~50%` card width up to `380px`), custom `QStylePainter` `ElideRight` rendering, auto-widened popups, and full-width row-2 stacking below `560px`.
  - `CreditsDialog` sizes proportionally relative to `MainWindow` clamped to screen bounds.

### 9.2 Resolution-Aware Launch Sizing ("Proportional Clamped Viewport") & Wayland/X11 Placement
Implemented in `src/core/window_geometry.py` and wired into `src/main.py` & `src/ui/main_window.py`:
- Queries `QScreen.availableGeometry()` (logical DIPs — excludes panels/Waybar and handles HiDPI scaling automatically) and sizes to **`64%` width × `72%` height**, clamped to edition bounds (`680×500 .. 980×660` GNOME; `640×480 .. 1040×700` WM) with an aspect-ratio guardrail `[1.30, 1.55]`:
  - **`1024×768` (Tiny VM):** `~680×523` (GNOME) / `~655×503` (WM)
  - **`1280×800` (Default StratOS VM):** **`~819×553`** (~44% of total screen area; avoids GNOME Mutter's ~80% auto-maximize threshold)
  - **`1366×768` (Laptop):** `~821×530`
  - **`1920×1080` / `2560×1440` / `4K @ 200%` / Ultrawide:** caps cleanly at **`980×660`** (GNOME) / **`1040×700`** (WM)
- **User-First Window Freedom:** Never calls `setFixedSize()`; users can resize, toggle floating ↔ tiled, or maximize freely.
- **Wayland & X11 Placement:**
  - `src/main.py` sets `app.setDesktopFileName("maneki-neko")` (deterministic Wayland `app_id`) and supports `--simulate-screen WxH` for testing VM launch geometry on larger monitors.
  - Pre-show `resize(w, h)` sends the exact initial `xdg_toplevel` size to Wayland compositors; one-shot `center_window_on_screen()` centers on X11/XWayland in `showEvent()`.
  - Recommended size-agnostic floating + center rules for StratOS default WM dotfiles:
    - **Hyprland:** `windowrulev2 = float, class:^(maneki-neko)$` + `windowrulev2 = center, class:^(maneki-neko)$`
    - **SwayFX:** `for_window [app_id="maneki-neko"] floating enable, move position center`
    - **Niri:** `window-rule { match app-id="^maneki-neko$"; open-floating true; }`

---

## 10. Detachable Right-Side Console & Non-Modal Progress Dialog *(Implemented)*

> **Goal:** Replace the bottom-mounted `TerminalDrawer` with a **right-side dockable installation console** that detaches into a **non-modal floating `QDialog`** (and re-docks back into the side pane) without interrupting running `TaskRunner` queues or losing log output — inheriting 100% of `ThemeManager`'s active `QPalette`, QSS styling, and typography.

### 10.1 Single-Widget Reparenting Architecture
Avoids `QDockWidget` Wayland drag/styling artifacts by reparenting one stateful `ConsolePanel` widget seamlessly between two hosts:

```mermaid
flowchart TD
    TR["TaskRunner\n(QProcess signals)"] --> CP["ConsolePanel (src/ui/components/terminal_drawer.py)\n• Backward-compatible alias: TerminalDrawer = ConsolePanel\n• Vertical layout: Header (Detach/Dock, Close) + Status/Progress + TerminalLogView + Clear/Cancel\n• Zero log loss across detach/re-dock"]

    CP <-->|"dock_console()"| SD["ConsoleSideDock\nRight pane of MainWindow QSplitter#MainContentSplitter\n(resizable 260–520px, hidden when idle/detached)"]
    CP <-->|"detach_console()"| CD["ConsoleDialog (src/ui/dialogs/console_dialog.py)\n• Non-modal child QDialog (auto-floats on Wayland)\n• Inherits QApplication palette, QSS & font\n• Re-polishes live on ThemeManager themeChanged / fontChanged"]

    TM["ThemeManager"] -.->|"Live palette + QSS + font"| SD & CD & CP
```

### 10.2 Layout, Controls, Styling & Responsive Behavior
- **Adaptive Dock vs. Auto-Detach:**
  - Starting a task or toggling the console (`Ctrl+J` or `HeaderBar` pill / hamburger menu) opens **docked on the right** when `MainWindow.width() >= 900px`, and **auto-detaches into `ConsoleDialog`** when `< 900px` (e.g., `1280×800` VM at `~819×553`).
  - Shrinking a docked window below `760px` automatically detaches the console so the main pane is never cramped.
- **Split Window-Level vs. Content-Pane-Level `ResponsiveState`:**
  - `MainWindow` dispatches full window size to `HeaderBar`/`FooterBar`, and dispatches the **left `QSplitter` pane width** to pages whenever the window resizes, the console docks/undocks, or the splitter handle is dragged — guaranteeing zero UI overlaps while the console is docked.
- **Safe Close & Live Status Pill:**
  - Closing `ConsoleDialog` (`×` or `Esc`) or clicking `Close` hides the console without cancelling running tasks or destroying `ConsolePanel`.
  - `HeaderBar` displays a clickable live status pill (`Console (2/3)` / `Console (Done)`) whenever tasks run or logs exist so users can reopen the console in one click.
- **Scoped Keyboard Navigation (`src/ui/navigation_filter.py`):**
  - `Ctrl+T` (cycle theme) and `Ctrl+J` (toggle console) work globally across `MainWindow` and `ConsoleDialog`.
  - Page/row keys (`WASD`, arrows, `Space`, `Enter`, `Esc`) are scoped to `MainWindow` so pressing `Esc` in `ConsoleDialog` hides the dialog without navigating `MainWindow` backwards.
- **Cohesive Styling (`layout_gnome.qss` & `layout_wm.qss`):**
  - Added palette-only QSS rules for `QDialog#ConsoleDialog`, `QFrame#ConsoleSideDock`, `QFrame#ConsolePanel`, `QSplitter#MainContentSplitter::handle`, `QProgressBar#ConsoleProgressBar`, and `QPushButton#ConsoleToolButton`.
- **Automated Verification Suites:**
  - `test_env/test_responsive_layout.py` — launch geometry matrix, `FlowLayout`, `ContentClamp`, and programmatic zero-overlap / zero-pill-crush / zero-horizontal-overflow audit across `640×480` through `1920×1080` in GNOME & Hyprland editions.
  - `test_env/test_console_detach.py` — live `QProcess` streaming across `docked → detached → safe-close → HeaderBar reopen → re-dock`, `1280×800` VM auto-detach, narrow-window auto-undock, live `ConsoleDialog` theme inheritance, and `Ctrl+J` / `Esc` scoping.


---

## 11. Single-`pkexec` Privileged Batch Orchestrator Plan *(Implemented)*

> **Problem:** `pkexec` uses Polkit's `auth_admin` rule by default (which never caches authorization across invocations). Installing a mix of Pacman, system-wide Flatpak, and AUR packages via `yay --sudo pkexec` currently triggers **2–4 separate Polkit password prompts** (`pacmanPackageInstaller.sh`, `yay` repo `makedepends`, `yay` `pacman -U`, `yay` `pacman -D`, and `flatpakPackageInstaller.sh --system`).
>
> **Goal:** Guarantee **at most 1 Polkit password prompt per installation batch** — regardless of how many Pacman, system-wide Flatpak, and AUR packages are selected — while preserving full `yay` dependency resolution (repo + recursive AUR dependencies), non-root `makepkg` builds, `/tmp` vs `~/.cache` build directory selection, and live output streaming in `ConsolePanel`.

### 11.1 Architecture Overview

Instead of invoking `pkexec` separately per package type or per `yay` internal `pacman` call, `TaskRunner.build_package_tasks()` consolidates all privileged work into **one single `pkexec` Python orchestrator** (`src/scripts/installscripts/privileged_batch_installer.py`), while leaving purely user-level tasks unprivileged (0 prompts):

```mermaid
flowchart TD
    TR["TaskRunner.build_package_tasks()"] --> Priv{"Any root work?\n(Pacman OR System Flatpak OR AUR)"}
    TR --> UserTasks["Unprivileged User Tasks (0 prompts)\n• Per-user Flatpaks (--user)\n• Custom scripts (StratVIM, StratMacs)"]

    Priv -- "Yes (1 single pkexec prompt)" --> Orch["pkexec python3 privileged_batch_installer.py\n(Runs as EUID == 0; resolves invoking user via PKEXEC_UID)"]

    Orch --> Step1["Step 1: Pacman Batch (as root)\npacmanPackageInstaller.sh <pacman_pkgs...>"]
    Step1 --> Step2["Step 2: System Flatpaks (as root)\nflatpakPackageInstaller.sh <app_ids...> (--system)"]
    Step2 --> Step3["Step 3: AUR Batch via yay\n1. Start ephemeral Unix socket bridge (pacman-only allowlist + SO_PEERCRED)\n2. Drop privileges (runuser -u <user>) -> yay -S --builddir ... --batchinstall --sudo <bridge>\n3. yay builds as non-root; pacman calls route over bridge to root parent (0 extra prompts)\n4. Destroy socket, bridge & temp build dir in finally/signal handler"]
```

### 11.2 How the Ephemeral `pacman`-Only Bridge Works Safely
Because `makepkg` strictly forbids running as root, the root orchestrator must drop privileges back to the regular user to run `yay`, while still allowing `yay` to install missing repo `makedepends`/`depends` and batch-install built `.pkg.tar.*` archives without prompting for a password again:

1. **Authentic Invoking User Lookup:**
   - The orchestrator reads `PKEXEC_UID` (injected by `pkexec` itself, never trusted from CLI args) and resolves `(username, uid, gid, home_dir)` via `pwd.getpwuid()`.
2. **Scoped Temporary Build Directory & Kernel Lockfile (`flock`):**
   - Checks free space on `/tmp` (`shutil.disk_usage("/tmp").free >= 3 GiB`):
     - If sufficient space exists: creates `/tmp/maneki-neko-aur/run-<pid>/`.
     - Otherwise (e.g., low-RAM VM `tmpfs`): falls back to `<user_home>/.cache/maneki-neko/aur-builds/run-<pid>/`.
   - Sets ownership of the run directory to `uid:gid` so non-root `yay` / `makepkg` can write freely.
   - Immediately acquires a non-blocking exclusive kernel lock (`fcntl.flock(LOCK_EX | LOCK_NB)`) on `<run_dir>/run.lock` for the lifetime of the orchestrator process (see Section 11.3 for crash/power-failure cleanup).
3. **Hardened Ephemeral Unix Domain Socket (`pacman`-Only Allowlist):**
   - Creates a temporary directory (`/run/user/<uid>/...` or `/tmp/maneki-neko-bridge-<pid>`, mode `0700`, owned by `uid:gid`) holding a Unix domain socket `pacman.sock` and a tiny executable client script `pacman_bridge.py` (`0755`).
   - A daemon thread inside the root orchestrator accepts connections on `pacman.sock` and enforces **two strict security checks** on every request:
     1. **Kernel peer credential check (`SO_PEERCRED`):** Rejects any connection whose `peer_uid != target_uid` (prevents any other local user from contacting the socket).
     2. **Strict command allowlist:** Only allows executing **`/usr/bin/pacman`** (`argv[0]` must be `"pacman"` or `"/usr/bin/pacman"`). Any other binary or shell invocation is immediately rejected with exit code `126`.
   - When `yay` calls `<pacman_bridge.py> pacman -S --asdeps ...` or `<pacman_bridge.py> pacman -U ...`, the root parent executes `["/usr/bin/pacman", *args]` directly (inheriting live stdout/stderr so progress streams immediately into `ConsolePanel`) and returns the exact exit code to `yay`.
4. **Privilege-Dropped `yay` Execution:**
   - Runs as the invoking user via `runuser -u <username> --` with `HOME=<user_home>` and `XDG_CACHE_HOME=<user_home>/.cache`:
     ```bash
     yay -S \
       --builddir "$BUILD_DIR" \
       --batchinstall \
       --cleanafter \
       --noconfirm --needed \
       --sudo "$BRIDGE_SCRIPT" --sudoflags "" \
       --sudoloop=false \
       --answerclean None --answerdiff None --answeredit None \
       --noremovemake \
       --mflags "--skippgpcheck" \
       <aur_pkgs...>
     ```
5. **Guaranteed Teardown & Cancel Handling:**
   - Installs `SIGTERM` / `SIGINT` handlers that forward termination to active child processes and always runs `finally:` cleanup removing `pacman.sock`, `pacman_bridge.py`, and `BUILD_DIR`.

### 11.3 Failure Modes, Partial Builds & Orphaned `.cache` Recovery

Because `~/.cache` persists across reboots (unlike RAM-backed `/tmp`), interrupting a multi-package AUR installation can leave gigabytes of half-built `src/` trees or already-compiled `.pkg.tar.zst` archives behind unless every failure mode is explicitly handled:

| Scenario | What Happens to Built / Partial Files in `.cache` | Recovery & Cleanup Strategy |
| :--- | :--- | :--- |
| **1. Network drop, timeout, or build error on App 3 (after Apps 1 & 2 already built)** | `yay -S --batchinstall` exits non-zero *before* installing Apps 1 & 2, leaving valid `.pkg.tar.*` archives for Apps 1 & 2 inside `run-<pid>/` alongside App 3's failed `src/` tree. | **Best-Effort Salvage + Full Cleanup:** Because the orchestrator is still inside its single root session (and the run was **not** user-cancelled), it scans `run-<pid>/<pkg>/` for complete, valid `.pkg.tar.*` archives belonging to the requested AUR targets (excluding `.part` / `*-debug-*` unless requested), installs those already-built packages immediately via `pacman -U --noconfirm --needed`, reports clearly in `ConsolePanel` which packages succeeded vs. failed (e.g., *"Installed 2 already-built package(s); 1 failed — retry just the failed package"*), and then deletes `run-<pid>/` completely in `finally:`. **Zero wasted compile time and zero leftover disk usage.** |
| **2. User clicks `Cancel` in `ConsolePanel`** | `TaskRunner.cancel()` sends `SIGTERM` to the orchestrator while packages may be downloading or compiling. | **Graceful Cancel + Immediate Wipe:** The orchestrator's `SIGTERM` handler sets `cancelled = True`, terminates the child `yay`/`makepkg` build (avoiding `SIGKILL` during any active `pacman` write so `/var/lib/pacman/db.lck` is never corrupted), skips best-effort salvage (respecting the user's intent to abort), and deletes `run-<pid>/` + `pacman.sock` in `finally:`. |
| **3. User closes `MainWindow` mid-installation** | Closing the window abruptly could orphan child processes or leave partial files. | **Quit Confirmation Guard:** `MainWindow.closeEvent()` checks `self.runner.is_running`. If tasks are active, it prompts the user (*"An installation is currently running. Closing will cancel the remaining tasks and clean up temporary build files. Quit anyway?"*). On confirmation, it runs graceful cancellation + cleanup before exiting. |
| **4. Power failure, VM crash, or `SIGKILL`** | `finally:` and `SIGTERM` handlers **never execute** — leaving `run-<old_pid>/` (including `src/`, `pkg/`, and `.pkg.tar.*`) stranded on disk inside `~/.cache/maneki-neko/aur-builds/`. | **Automatic `flock`-Based Orphan Garbage Collector:** Because every run holds an exclusive Linux kernel `fcntl.flock` on `run-<pid>/run.lock`, the kernel **automatically releases the lock** on crash, `SIGKILL`, or reboot (immune to PID reuse bugs!). Both **at Maneki Neko startup** (fast non-blocking sweep) and **at the start of every new batch install**, a sweeper scans `~/.cache/maneki-neko/aur-builds/run-*` and `/tmp/maneki-neko-aur/run-*`: any folder whose `run.lock` can be acquired non-blockingly (`LOCK_EX | LOCK_NB`) is guaranteed dead/orphaned and is **automatically deleted** via `shutil.rmtree()`, reclaiming 100% of wasted space. |

#### Summary of Safety Invariants
- **Never leaks `.cache` storage permanently:** Normal exits, partial failures, user cancels, AND hard power cuts all converge back to zero leftover build directories.
- **Never throws away completed compiles on a flaky 3rd package:** Partial build failures salvage already-built `.pkg.tar.*` packages within the same single `pkexec` session before wiping the build directory.
- **Never leaves a stale `pacman` lock (`db.lck`):** Graceful cancellation terminates build phases immediately but waits for any in-flight `pacman` commit to finish cleanly before shutting down.

### 11.4 Prompt Count Summary

| User Selection | Password Prompts |
| :--- | :---: |
| User-only Flatpaks (`Flatpaks System-Wide` OFF) + StratVIM/StratMacs | **0** |
| Pacman only | **1** |
| System-wide Flatpak only | **1** |
| AUR only (any number of packages, including missing `makedepends` & recursive AUR deps) | **1** |
| **Pacman + System-wide Flatpak + multiple AUR packages + StratVIM** | **1** |

### 11.5 File-by-File Implementation Plan

| File | Action | Details |
| :--- | :--- | :--- |
| `src/scripts/installscripts/privileged_batch_installer.py` | **Create** | Pure stdlib Python 3 orchestrator invoked via `pkexec`. Runs `--pacman` (via `pacmanPackageInstaller.sh`), `--flatpak-system` (via `flatpakPackageInstaller.sh`), and `--aur` (via privilege-dropped `yay` + `SO_PEERCRED` `pacman`-only Unix socket bridge). Includes `fcntl.flock` lockfile, stale orphan GC sweeper, partial-build `.pkg.tar.*` salvage on non-cancelled errors, and graceful `SIGTERM`/`SIGINT` cleanup. |
| [`src/core/runner.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/runner.py) | **Update** | Update `TaskRunner.build_package_tasks()` to group all privileged targets (`pacman`, `system_wide_flatpak=True` flatpaks, and `aur`) into **one** `TaskCommand(requires_root=True)` calling `privileged_batch_installer.py`, followed by any unprivileged user tasks (`system_wide_flatpak=False` flatpaks and `script` installers). Expose `cleanup_orphaned_aur_caches()` for non-blocking startup sweep. |
| [`src/ui/main_window.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py) | **Update** | Trigger non-blocking `cleanup_orphaned_aur_caches()` on startup and add a confirmation prompt in `closeEvent()` if `self.runner.is_running` is True so users don't accidentally abandon an active install. |
| [`src/scripts/installscripts/aurPackageInstaller.sh`](file:///home/aadi/stratos-maneki-neko-qt6/src/scripts/installscripts/aurPackageInstaller.sh) | **Keep** | Keep working as a standalone CLI script for direct manual use. |
| [`test_env/test_full_app.py`](file:///home/aadi/stratos-maneki-neko-qt6/test_env/test_full_app.py) | **Update** | Update `build_package_tasks()` assertions to verify: (a) mixed Pacman + System Flatpak + AUR produces **1** `pkexec` batch task + user script tasks, (b) user-only Flatpak + script produces **0** root tasks, (c) Unix socket bridge `SO_PEERCRED` & `pacman`-only allowlist validation, and (d) `flock` orphan sweeper deletes unlocked dead `run-*` dirs while sparing actively locked ones. |

### 11.6 Complementary Distro-Level Enhancement (Phase 5 `PKGBUILD`)
When building the Arch/StratOS `PKGBUILD`, optionally ship `/usr/share/polkit-1/actions/org.stratos.manekineko.policy` with `<allow_active>auth_admin_keep</allow_active>` for `/opt/maneki-neko/src/scripts/installscripts/privileged_batch_installer.py` so even separate operations triggered back-to-back (e.g., *System Update* → *Install Software*) reuse the cached 5-minute Polkit authorization.


---

## 12. Per-App Progress Tracking & Animated Loop Progress Plan *(Implemented)*

> **Problem:** Because all privileged installs (`pacman`, `--system` Flatpak, and `aur`) now run inside a single consolidated `pkexec` batch task (`total = 1`), the console's progress bar sits frozen at `0/1` (`0%`) during the entire download/compile/install lifecycle and only jumps to `100%` at the very end. Long AUR builds (`makepkg`, `git clone`, `ninja`) also lack an active looping motion cue, making the app appear stalled.
>
> **Goal:** Give users immediate, trustworthy visual feedback at every moment by combining:
> 1. A **custom palette-aware `AnimatedProgressBar`** with a **smooth looping indeterminate animation** during active builds/unknown-duration phases and an **active shimmer overlay** on partial determinate progress (`1/3`, `2/3`, ...).
> 2. A **per-app / per-task live progress checklist** inside `ConsolePanel` showing each app's icon/spinner state (`Queued`, `Downloading…`, `Building…`, `Built`, `Installing…`, `Installed ✓`, `Failed ✗`) in real time.
> 3. A **lightweight structured telemetry channel (`@@PROGRESS ...`)** from the installer scripts to `TaskRunner`, cleanly stripped from the monospace log view.

---

### 12.1 Target Console UX Layout

```text
┌────────────────────────────────────────────────────────┐
│ Installation Console                 [Dock ↙] [Close]  │
│ Building GSConnect (AUR)…                              │
│ [━━━━━━━━━━━▒▒▒░░░░░░░░░░░░░░░░░]  1 / 3               │  <- Determinate + looping shimmer!
│                                                        │
│ ┌────────────────────────────────────────────────────┐ │
│ │ ✓  Mozilla Firefox (Pacman)            Installed   │ │  <- Per-app live checklist
│ │ ◐  GSConnect (AUR)                     Building…   │ │     (animated spinner on active item)
│ │ ○  ONLYOFFICE Desktop Editors (Flatpak) Queued     │ │
│ └────────────────────────────────────────────────────┘ │
│                                                        │
│ ▾ Output Logs                                          │  <- Collapsible raw monospace logs
│ ┌────────────────────────────────────────────────────┐ │
│ │ ==> Building & batch-installing 1 AUR package...   │ │
│ │ ==> Making package: gnome-shell-extension-gs...    │ │
│ └────────────────────────────────────────────────────┘ │
│ [Clear]                                       [Cancel] │
└────────────────────────────────────────────────────────┘
```

- **When a single indeterminate task runs** (e.g., *Update System*, *Fetch Ubuntu Stratum*, *Add Flathub*, or a 1-app AUR build): the progress bar runs a **continuous smooth looping sweep animation** until completion, then transitions smoothly to `100%`!
- **When multiple apps are queued** (e.g., 3 apps across Pacman + AUR + Flatpak):
  - Each app appears immediately in the **Task Progress List** in `Queued` state as soon as the user clicks **Install Selected**.
  - As App 1 finishes, the overall bar smoothly animates to `33%` (`1 / 3`) **while continuing a subtle looping shimmer sweep** as long as App 2 is actively building or installing — so the bar **never looks frozen**.
  - When all apps complete, the animation stops cleanly at `100%`.

---

### 12.2 Structured Progress Telemetry (`@@PROGRESS` Protocol)

```mermaid
flowchart LR
    subgraph Scripts["Installer Scripts (Live Subprocess Output)"]
        PBI["privileged_batch_installer.py\n(monitors pacman, flatpak, yay lines)"]
        PAC["pacmanPackageInstaller.sh\n(emits per-pkg start/done/fail)"]
        FP["flatpakPackageInstaller.sh\n(emits per-app start/pct/done/fail)"]
    end

    subgraph Core["TaskRunner (src/core/runner.py)"]
        LB["Line-buffered stdout parser\n• Extracts '@@PROGRESS {...}' JSON\n• Strips markers from raw logs\n• Emits appProgressUpdated(dict)"]
    end

    subgraph UI["ConsolePanel (src/ui/components/terminal_drawer.py)"]
        BAR["AnimatedProgressBar\n(QPainter loop sweep + determinate fill)"]
        LIST["TaskProgressList\n(Per-app rows with animated QPainter spinner)"]
        LOG["TerminalLogView\n(Clean monospace logs, no raw JSON markers)"]
    end

    Scripts --> LB
    LB -->|"appProgressUpdated(event)"| BAR & LIST
    LB -->|"outputReceived(clean_text)"| LOG
```

#### Non-Negotiable Output & Error Integrity Rule
- **Never mask or swallow subprocess output into dots (`...`) or asterisks (`***`):** Every underlying tool (`pacman`, `yay`, `makepkg`, `flatpak`, `brl`) MUST stream its **complete, unfiltered stdout and stderr** directly to `ConsolePanel`'s `TerminalLogView` with `set -o pipefail` and exact exit-code propagation (`proc.wait()`).
- Any line-monitoring wrapper (such as `privileged_batch_installer.py` observing `yay` lines to detect `Making package:` / `Retrieving sources...`) MUST **tee/forward every line verbatim** without filtering or dropping errors, and ONLY inspect lines side-by-side to emit additive `@@PROGRESS` events.
- Visual motion during long builds/downloads comes strictly from the UI (`AnimatedProgressBar` loop sweep + `StatusSpinner`), never from fake console dots.

#### Event Schema (Single JSON Line Prefixed with `@@PROGRESS `)
```json
{"target": "gnome-shell-extension-gsconnect", "source": "aur", "phase": "building", "state": "running", "percent": null, "detail": "Building from AUR..."}
```

| Field | Values | Meaning |
| :--- | :--- | :--- |
| `target` | Package target ID (e.g. `"firefox"`, `"vscodium-bin"`, `"org.onlyoffice.desktopeditors"`) | Matches the pre-seeded app entry in `TaskProgressList` |
| `source` | `"pacman"`, `"flatpak"`, `"aur"`, `"script"`, `"system"` | Package/task category |
| `phase` | `"queued"`, `"downloading"`, `"building"`, `"built"`, `"installing"`, `"done"`, `"failed"`, `"skipped"` | Granular stage shown on the right of the app row |
| `state` | `"queued"`, `"running"`, `"done"`, `"failed"`, `"skipped"` | Drives row icon (`○`, animated spinner `◐`, `✓`, `✗`, `⊘`) and overall completion count |
| `percent` | `0..100` or `null` | When numeric (e.g., Flatpak download `%`), advances sub-progress; when `null`, activates smooth looping pulse |
| `detail` | Short human-readable status (e.g., `"Compiling…"`, `"Downloading 48%"`, `"Installed"`) | Displayed on the row and console status header |

#### How Each Installer Emits Per-App Progress
1. **`pacmanPackageInstaller.sh`:**
   - Before each `$pkg`: emits `phase="installing", state="running", detail="Installing via Pacman…"`.
   - After `$pkg`: emits `phase="done", state="done", percent=100, detail="Installed"` (or `state="failed"`).
2. **`flatpakPackageInstaller.sh`:**
   - Before each `$pkg`: emits `phase="installing", state="running", detail="Installing via Flatpak…"`.
   - Optionally inspects percentage tokens (`NN%`) from Flatpak output for live `percent` updates, then emits `state="done"` / `state="failed"`.
3. **`privileged_batch_installer.py` (for `yay` AUR batches):**
   - Streams `yay` stdout/stderr line-by-line (while still forwarding every line immediately to `sys.stdout` for `ConsolePanel`'s log view) and detects key `makepkg` / `yay` / `pacman` lifecycle transitions:
     - `==> Making package: <pkg>` → `phase="building", state="running", detail="Building…"`
     - `==> Retrieving sources...` → `phase="downloading", state="running", detail="Downloading sources…"`
     - `==> Starting build()...` / `==> Entering fakeroot environment...` → `phase="building", state="running", detail="Compiling…"` / `"Packaging…"`
     - `==> Finished making: <pkg>` → `phase="built", state="running", detail="Built — waiting for install"`
     - `PacmanBridgeServer` invoking `pacman -U ...` → transitions built targets to `phase="installing", state="running", detail="Installing built package…"`
     - After `yay` succeeds (or partial salvage installs built archives) → marks installed targets `state="done", percent=100, detail="Installed"` and failed targets `state="failed"`.
4. **Custom User Scripts & Setup Tasks (`StratVIM`, `StratMacs`, `pacman -Syu`, `brl fetch`, `Add Flathub`):**
   - `TaskCommand` carries an optional `items: list[TaskItemSpec]` metadata list (`display_name`, `target`, `source`).
   - `TaskRunner` automatically emits synthetic `running` on `taskStarted` and `done`/`failed` on `taskFinished` for any task items that didn't emit explicit `@@PROGRESS` events — so **dry-run mode, custom scripts, and SetupPage actions all get per-item spinners and animated progress automatically**!

---

### 12.3 Custom Palette-Aware UI Components

1. **`AnimatedProgressBar` (`src/ui/components/progress_widgets.py`):**
   - Custom `QPainter` widget (replaces static `QProgressBar#ConsoleProgressBar`) using strictly `QPalette` roles (`window`, `mid`, `highlight`, `bright-text`) so it inherits every theme (`System qt6ct`, `TokyoNight`, `Gruvbox`) automatically.
   - **Modes:**
     - **Idle (`0%`):** Clean empty rounded track (`10px` height).
     - **Indeterminate Loop (`set_indeterminate(True)`):** Smooth `30 FPS` continuous sweeping pill (`32%` track width) travelling smoothly across the track (`1.3s` cycle) — zero stuttering, crisp rounded corners matching GNOME (`5px`) / WM (`3px`).
     - **Determinate + Active Pulse (`0% < value < 100%` while running):** Smoothly eases filled width (`OutCubic`) to the current completion fraction AND draws a subtle translucent highlight pulse travelling across the filled segment while active, stopping cleanly at `100%`.
     - **Pause timer when hidden/idle:** `QTimer` only ticks while actively running and visible (0% idle CPU usage!).
2. **`TaskProgressRow` & `TaskProgressList` (`src/ui/components/progress_widgets.py`):**
   - Compact list widget inside `ConsolePanel` (max height `145px` with smooth vertical scroll when > 4 apps are queued; hidden when idle/cleared).
   - Each `TaskProgressRow` renders:
     - **Leading `StatusSpinner` (`16×16` `QPainter`):** Smoothly rotating 270° arc in `palette(highlight)` when `state == "running"`; crisp `✓` (`highlight`), `✗` (`#f7768e` / `WindowText`), `○` (`mid`) for `done` / `failed` / `queued`.
     - **App Name + Source Pill/Tag:** e.g. **`LibreWolf`** `AUR` (elided safely via `ElidingLabel`).
     - **Right-aligned Phase Label:** e.g. `Building…`, `Downloading 62%`, `Installed`, `Failed`.
   - Shares a **single** lightweight `QTimer` (30 FPS) across all active spinners & `AnimatedProgressBar` so CPU usage stays negligible even with 10+ apps!
3. **Collapsible Output Logs Toggle inside `ConsolePanel`:**
   - Adds a compact header toggle (`▾ Output Logs` / `▸ Output Logs`) right above `TerminalLogView` so users who prefer a clean progress-only view can collapse the raw terminal output while keeping the per-app progress list visible (expanded by default when docked/detached).

---

### 12.4 File-by-File Implementation Roadmap

#### Phase 1 — Telemetry Protocol & `TaskRunner` Line-Buffered Parser
1. Define `TaskItemSpec` (app display name, target ID, source) on `TaskCommand` in [`src/core/runner.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/runner.py).
2. Add line-buffered `@@PROGRESS ` parsing in `TaskRunner._on_ready_read()`, emitting `appProgressUpdated(dict)` and `itemsQueued(list[TaskItemSpec])` while stripping `@@PROGRESS ` lines from `outputReceived`.
3. Populate `items` in `TaskRunner.build_package_tasks()` and Setup/Flatpak-repo tasks so `ConsolePanel` knows every queued app's friendly display name immediately on start (and simulate realistic phased progress in `--dry-run` mode too!).
4. Emit `@@PROGRESS ` markers from [`pacmanPackageInstaller.sh`](file:///home/aadi/stratos-maneki-neko-qt6/src/scripts/installscripts/pacmanPackageInstaller.sh), [`flatpakPackageInstaller.sh`](file:///home/aadi/stratos-maneki-neko-qt6/src/scripts/installscripts/flatpakPackageInstaller.sh), and [`privileged_batch_installer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/scripts/installscripts/privileged_batch_installer.py) (including live `yay`/`makepkg` phase detection and partial-salvage completion events).

#### Phase 2 — `AnimatedProgressBar`, `TaskProgressList` & `ConsolePanel` Integration
1. Create `src/ui/components/progress_widgets.py` with `AnimatedProgressBar` (indeterminate loop + determinate active shimmer), `StatusSpinner`, `TaskProgressRow`, and `TaskProgressList`.
2. Integrate `AnimatedProgressBar`, `TaskProgressList`, and the collapsible `▾ Output Logs` toggle into [`src/ui/components/terminal_drawer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py), keeping backward-compatible `.progress_bar` / `.log_view` attributes and updating `HeaderBar`'s live status pill with per-app progress (e.g., `Installing (1/3)`).
3. Add minimal palette-only QSS rules in [`layout_gnome.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_gnome.qss) and [`layout_wm.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_wm.qss) for `TaskProgressList` and the log toggle header.

#### Phase 3 — Automated & Visual Verification
1. Add unit & integration tests verifying:
   - `TaskRunner` strips `@@PROGRESS ` lines from `log_view` (handling chunked partial lines cleanly) and emits structured `appProgressUpdated` events.
   - `AnimatedProgressBar` enters looping indeterminate mode during builds, updates smoothly on per-app completion (`1/3` → `2/3` → `3/3`), and stops its timer on completion/hide.
   - `TaskProgressList` tracks per-app states (`queued` → `building` → `installing` → `done` / `failed`) accurately across multi-app batches and reparenting (`docked` ↔ `detached`).
   - Visual offscreen screenshot verification across GNOME & WM editions (dark & light themes) with multiple queued/building/completed apps.


---

## 13. Arch Linux Packaging (`/opt/maneki-neko`), Desktop Registration, GitHub Actions CI & StratOS ISO Submodule Plan *(Pending Review)*

> **Goal:** Package **StratOS Maneki Neko (PyQt6)** as a clean, lint-passing Arch Linux package (`stratos-maneki-neko`) installed to **`/opt/maneki-neko`** with full desktop registration (`.desktop`, hicolor icons, `/usr/bin/maneki-neko` launcher, Polkit `auth_admin_keep` policy, XDG autostart), automated **GitHub Actions** `.pkg.tar.zst` builds & releases, and seamless integration as a **Git submodule** inside the StratOS `archiso` build repository.

---

### 13.1 Pre-Packaging Code Cleanup (Required Before Building Package)
Audit of [`src/core/paths.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/paths.py) and [`src/core/autostart.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/autostart.py) found three small items to fix so `/opt/maneki-neko` (read-only `root:root`) works cleanly on any user's machine:

1. **Fix `autostart.py` launcher path & system-autostart override (`Hidden=true`):**
   - Currently [`autostart.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/autostart.py#L22) points `Exec=` at `ROOT_DIR / "main.py"` (which doesn't exist — the entrypoint is `src/main.py` or `/usr/bin/maneki-neko`).
   - Update `autostart.py` to:
     - Prefer `Exec=/usr/bin/maneki-neko` and `Icon=maneki-neko` when installed at `/opt/maneki-neko` (falling back to `f"{sys.executable} {ROOT_DIR / 'src' / 'main.py'}"` and resolved PNG path in dev checkouts).
     - Standardize the autostart filename to `maneki-neko.desktop` (matching `/etc/xdg/autostart/maneki-neko.desktop` and `app.setDesktopFileName("maneki-neko")`).
     - Properly support FreeDesktop system autostart disabling: if `/etc/xdg/autostart/maneki-neko.desktop` is installed by the package, turning **"Launch at Startup"** OFF writes `Hidden=true` into `~/.config/autostart/maneki-neko.desktop` (instead of only unlinking it, which would otherwise let `/etc/xdg/autostart/` keep firing!), and `is_autostart_enabled()` checks both user override and `/etc/xdg/autostart/`.
2. **Remove hardcoded developer fallback path in [`paths.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/paths.py#L26):**
   - Remove `LEGACY_PNG_DIR = Path("/home/aadi/stratOS-maneki-neko/src/png")` since all icons and images are self-contained inside `assets/`.
3. **Ensure `assets/` icon sizes for FreeDesktop `hicolor` theme:**
   - Generate crisp resized PNG icons (`48x48`, `64x64`, `128x128`, `256x256`) from `assets/images/maneki_neko.png` during `PKGBUILD` `package()` (or ship pre-sized icons under `packaging/icons/`) so GNOME Shell, Waybar/launcher menus, and Alt-Tab always display a razor-sharp `maneki-neko` icon.

---

### 13.2 Target Installation Layout (`/opt/maneki-neko` + System Integration)

All packaging templates live in a clean `packaging/` directory inside this repository:

```text
packaging/
├── PKGBUILD                                 # Arch Linux package recipe (arch=('any'))
├── maneki-neko.sh                           # Installed as /usr/bin/maneki-neko
├── maneki-neko.desktop                      # Installed as /usr/share/applications/maneki-neko.desktop
├── maneki-neko-autostart.desktop            # Installed as /etc/xdg/autostart/maneki-neko.desktop
└── org.stratos.manekineko.policy            # Installed as /usr/share/polkit-1/actions/...
```

#### Installed Filesystem Map (Owned by `root:root`)
| Installed Path | Permissions | Purpose |
| :--- | :---: | :--- |
| `/opt/maneki-neko/src/` | `0755` / `0644` | Python application modules + precompiled `__pycache__/*.pyc` (via `python -m compileall`) |
| `/opt/maneki-neko/src/main.py` | `0755` | Executable PyQt6 entrypoint |
| `/opt/maneki-neko/src/scripts/installscripts/*` | `0755` | `privileged_batch_installer.py`, `pacmanPackageInstaller.sh`, `flatpakPackageInstaller.sh`, `aurPackageInstaller.sh`, `aurPackageBuilder.sh` |
| `/opt/maneki-neko/data/` | `0644` | `packages.json`, `flatpak_repos.json`, `themes.json`, `contributors.json` |
| `/opt/maneki-neko/assets/` | `0644` | `icons/`, `images/`, `styles/layout_gnome.qss`, `styles/layout_wm.qss` |
| `/usr/bin/maneki-neko` | `0755` | Wrapper launcher: `#!/bin/sh` → `exec /usr/bin/python3 /opt/maneki-neko/src/main.py "$@"` |
| `/usr/share/applications/maneki-neko.desktop` | `0644` | Desktop app entry (`StartupWMClass=maneki-neko`, `Icon=maneki-neko` — matches `app.setDesktopFileName("maneki-neko")` on Wayland & X11!) |
| `/etc/xdg/autostart/maneki-neko.desktop` | `0644` | First-boot autostart entry (cleanly disableable per-user via `Hidden=true`) |
| `/usr/share/icons/hicolor/{48x48,64x64,128x128,256x256}/apps/maneki-neko.png` | `0644` | Standard FreeDesktop application icon |
| `/usr/share/polkit-1/actions/org.stratos.manekineko.policy` | `0644` | Polkit `auth_admin_keep` policy for `/opt/maneki-neko/src/scripts/installscripts/privileged_batch_installer.py` (5-minute cached admin auth) |

#### Key Desktop & Polkit Config Specs
- **`packaging/maneki-neko.desktop`:**
  ```ini
  [Desktop Entry]
  Type=Application
  Version=1.0
  Name=StratOS Welcome
  GenericName=StratOS Companion & Software Installer
  Comment=Welcome, System Setup & Curated Software Companion for StratOS Linux
  Exec=/usr/bin/maneki-neko
  Icon=maneki-neko
  Terminal=false
  Categories=System;Settings;Utility;
  Keywords=stratos;welcome;maneki;neko;installer;bedrock;strata;software;
  StartupNotify=true
  StartupWMClass=maneki-neko
  ```
- **`packaging/org.stratos.manekineko.policy`:**
  - Action ID: `org.stratos.manekineko.batch-installer`
  - Annotates `org.freedesktop.policykit.exec.path` = `/usr/bin/python3`?
  - **Important Polkit subtlety:** `pkexec` matches `exec.path` against the *first* executable passed to `pkexec`. Because `privileged_batch_installer.py` has `#!/usr/bin/env python3` (changed to `#!/usr/bin/python3` in production!) and `chmod 0755`, invoking `pkexec /opt/maneki-neko/src/scripts/installscripts/privileged_batch_installer.py ...` directly (instead of `pkexec /usr/bin/python3 ...`) lets the Polkit policy scope `auth_admin_keep` **strictly to `/opt/maneki-neko/src/scripts/installscripts/privileged_batch_installer.py`** — NEVER granting broad `auth_admin_keep` to `/usr/bin/python3`! *(Update `TaskRunner.build_package_tasks()` accordingly when invoking the executable script directly!)*

#### `packaging/PKGBUILD` Highlights
- `pkgname=stratos-maneki-neko`
- `arch=('any')` (pure Python + assets — single package supports `x86_64` and `aarch64`)
- `depends`: `'python>=3.10'`, `'python-pyqt6'`, `'qt6-wayland'`, `'qt6-svg'`, `'qt6ct'`, `'gnome-tweaks'`, `'bash'`, `'polkit'`, `'xdg-utils'`, `'pacman'`, `'util-linux'` (for `runuser`)
- `optdepends`: `'bedrock-linux'`, `'flatpak'`, `'yay'`, `'glib2'`, `'nwg-look'`
- `package()` installs `/opt/maneki-neko` (excluding `.git`, `.venv`, `test_env`, `packaging`, `PLAN.md`), precompiles `.pyc` via `python -m compileall -q -f -d /opt/maneki-neko "$pkgdir/opt/maneki-neko/src"`, sets `0755` on scripts, and installs `/usr/bin/maneki-neko`, `.desktop`, autostart, icons, and Polkit `.policy`.
- Works both **locally from a git checkout / ISO submodule** (using local source root `SOURCE_ROOT="${MANEKI_SRC_DIR:-..}"` or git tarball) AND inside **GitHub Actions**!

---

### 13.3 GitHub Actions CI/CD Pipeline (`.github/workflows/build-arch-pkg.yml`)

```mermaid
flowchart LR
    Trigger["GitHub Trigger\n• push to master/main\n• tag v* (e.g. v2.0.0)\n• pull_request / manual dispatch"] --> Job1["Job 1: Headless Test Suite\n(archlinux:base-devel + python-pyqt6)\nRuns all 7 test_env/*.py tests\nwith QT_QPA_PLATFORM=offscreen"]

    Job1 --> Job2["Job 2: Build & Lint Arch Package\n(archlinux:base-devel as non-root 'builder')\n1. Derive pkgver from tag or git rev\n2. makepkg -sf --noconfirm\n3. namcap PKGBUILD & *.pkg.tar.zst\n4. desktop-file-validate & xmllint policy"]

    Job2 --> Job3["Job 3: Clean-Room Install Smoke Test\n1. pacman -U --noconfirm *.pkg.tar.zst\n2. Verify /opt/maneki-neko, /usr/bin/maneki-neko, icons\n3. Offscreen launch test of /usr/bin/maneki-neko --dry-run"]

    Job3 --> Artifacts["Upload *.pkg.tar.zst + SHA256SUMS\n• Always uploaded as Workflow Artifacts\n• On v* tags: Create GitHub Release\n  (and optional dispatch to StratOS repo/ISO)"]
```

#### Pipeline Highlights
- Runs inside the official **`archlinux:base-devel`** Docker container (`pacman -Syu --noconfirm` + `python-pyqt6`, `qt6-svg`, `namcap`, `desktop-file-utils`, `libxml2`, `imagemagick` or `python-pillow` for icon sizing).
- Creates an unprivileged `builder` user (`useradd -m builder`) since `makepkg` forbids root execution.
- Validates:
  1. All 7 automated test suites against Arch's system `python-pyqt6`.
  2. `desktop-file-validate` on `maneki-neko.desktop` and `maneki-neko-autostart.desktop`.
  3. `xmllint --noout` on `org.stratos.manekineko.policy`.
  4. `namcap` on both `PKGBUILD` and the built `stratos-maneki-neko-*.pkg.tar.zst`.
  5. Real `pacman -U` installation + offscreen import/window smoke test from `/usr/bin/maneki-neko`.
- Publishes `stratos-maneki-neko-<ver>-any.pkg.tar.zst` + `SHA256SUMS` as build artifacts on every commit, and creates a versioned **GitHub Release** whenever a `v*` tag is pushed.

---

### 13.4 Shipping via Git Submodule in the StratOS ISO Build Repository (`archiso`)

Using this repository as a **Git submodule** inside the StratOS ISO repo guarantees every Arch/StratOS ISO build ships an exact, pinned, reproducible version of Maneki Neko installed cleanly through `pacman` (never ad-hoc `cp -r` hacks into `airootfs`!).

#### 1. Adding & Updating the Submodule in `stratos-iso`
```bash
# Inside the StratOS ISO repository (one-time setup):
git submodule add https://github.com/adithyasunil04/stratos-maneki-neko-qt6.git subrepos/stratos-maneki-neko-qt6
git commit -m "feat(iso): add stratos-maneki-neko-qt6 submodule"

# Whenever you want a future ISO build to pull the latest Maneki Neko commit:
git submodule update --remote subrepos/stratos-maneki-neko-qt6
git add subrepos/stratos-maneki-neko-qt6
git commit -m "chore(iso): bump stratos-maneki-neko-qt6"
```

#### 2. ISO Build Integration Flow (`mkarchiso` + Local Pacman Repo)
```mermaid
flowchart TD
    ISO["stratos-iso Repo\n(git checkout --recurse-submodules)"] --> Sub["subrepos/stratos-maneki-neko-qt6/packaging/"]
    Sub -->|"1. Non-root makepkg -sf"| Pkg["stratos-maneki-neko-<ver>-any.pkg.tar.zst"]
    Pkg -->|"2. repo-add stratos-local.db.tar.gz"| LocalRepo["work/local-repo/\n(Local Pacman Repository)"]
    LocalRepo -->|"3. Referenced by releng/pacman.conf\n[stratos-local] Server = file://..."| MkArchISO["mkarchiso -v releng/\n(packages.x86_64 includes 'stratos-maneki-neko')"]
    MkArchISO --> OutISO["StratOS Live/Install ISO\n• /opt/maneki-neko installed via pacman\n• All depends auto-resolved (python-pyqt6, qt6ct, gnome-tweaks, ...)\n• Registered in ISO's pacman DB for future upgrades!"]
```

#### 3. Concrete Files Needed in the `stratos-iso` Repository
1. **Local repo builder snippet (in `stratos-iso/scripts/build_subrepos.sh`):**
   ```bash
   #!/usr/bin/env bash
   set -euo pipefail
   REPO_DIR="$(pwd)/work/local-repo"
   mkdir -p "$REPO_DIR"

   # Build stratos-maneki-neko from the pinned Git submodule as non-root builder
   (
     cd subrepos/stratos-maneki-neko-qt6/packaging
     PKGDEST="$REPO_DIR" makepkg -sf --noconfirm --clean
   )

   # Generate/update the local pacman repository database
   repo-add "$REPO_DIR/stratos-local.db.tar.gz" "$REPO_DIR"/*.pkg.tar.zst
   ```
2. **`releng/pacman.conf` (add at the bottom):**
   ```ini
   [stratos-local]
   SigLevel = Optional TrustAll
   Server = file:///workspace/work/local-repo
   ```
   *(Substitute the absolute path dynamically via `sed` in the ISO build script before running `mkarchiso`.)*
3. **`releng/packages.x86_64`:**
   ```text
   stratos-maneki-neko
   ```
   *(Pacman automatically pulls `python-pyqt6`, `qt6-wayland`, `qt6-svg`, `qt6ct`, `gnome-tweaks`, `polkit`, `xdg-utils`, etc. from `depends`!)*
4. **GitHub Actions in `stratos-iso` (`.github/workflows/build-iso.yml`):**
   ```yaml
   - uses: actions/checkout@v4
     with:
       submodules: recursive
   ```
   - Also ship the size-agnostic floating + center window rules from Section 9.2 in `releng/airootfs/etc/skel/.config/{hypr,sway,niri}/...` so Maneki Neko launches floating & centered on first boot across WM editions.
5. **Post-Install Updates via Online `[stratos]` Repo (Optional Bonus):**
   - Because `stratos-maneki-neko` is installed as a proper Pacman package inside the ISO, pushing a tagged release (`v2.x.y`) in this repo lets GitHub Actions publish the same `.pkg.tar.zst` into StratOS's hosted `[stratos]` Pacman repo so existing users receive updates seamlessly via `pacman -Syu`.

---

### 13.5 Implementation Order for This Phase
1. **Step 1 — Packaging Prep:** Fix `src/core/autostart.py` (`/usr/bin/maneki-neko`, `maneki-neko.desktop`, `Hidden=true` system-autostart override), clean up `LEGACY_PNG_DIR` in `src/core/paths.py`, and invoke `privileged_batch_installer.py` directly via `pkexec` (with `#!/usr/bin/python3`) so the Polkit `auth_admin_keep` policy scopes tightly to that single script.
2. **Step 2 — Packaging Files (`packaging/`):** Create `PKGBUILD`, `maneki-neko.sh`, `maneki-neko.desktop`, `maneki-neko-autostart.desktop`, and `org.stratos.manekineko.policy`.
3. **Step 3 — GitHub Actions Workflow:** Create `.github/workflows/build-arch-pkg.yml` with headless test job, `makepkg` + `namcap` + `desktop-file-validate` + `xmllint` job, clean-room `pacman -U` smoke test, and Release upload on `v*` tags.
4. **Step 4 — Local Validation:** Run `makepkg --printsrcinfo`, `desktop-file-validate`, `xmllint`, and local package build test (plus updated `autostart.py` unit tests) to verify everything builds cleanly before pushing.
