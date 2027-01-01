# StratOS Welcome — Maneki Neko (PyQt6 Edition)

**Maneki Neko** is the revamped PyQt6 welcome, post-install setup, and curated software companion for **StratOS Linux**.

### Key Highlights
- **Edition-Aware Adaptive UX:**
  - **GNOME Edition:** 7-slide animated Libadwaita/GNOME Tour carousel (`AdwCarousel`) with header indicator dots, floating `<` / `>` chevrons, and dynamic GNOME Shell font tracking (`Cantarell` / `Adwaita Sans` / user `gsettings` font).
  - **Tiling WM Editions (Hyprland, Niri, SwayFX):** 4-step keyboard-first layout (`WASD` + Arrow keys), crisp focus rings, and selectable `JetBrains Mono` / `qt6ct` typography.
- **System `qt6ct` Theming + Built-In Fallbacks:** Inherits your system `qt6ct` color palette automatically (with contrast rescue fallback) plus 4 built-in themes (`TokyoNight Dark/Light`, `Gruvbox Dark/Light`) switchable live with `Ctrl+T`.
- **Responsive & VM-Friendly:** Adapts smoothly from narrow split-tiles (`640×480` WM / `680×500` GNOME) to maximized screens (`ContentClamp`), and launches at an ergonomic centered size on low-resolution VMs (`1280×800`).
- **Detachable Side Installation Console:** Resizable right-side console with a grab pill handle that detaches into a theme-matched non-modal dialog (`Ctrl+J`), featuring per-app progress tracking, an animated looping progress bar, collapsible logs, and a **single-`pkexec` batch installer** (Pacman + system Flatpak + AUR via `yay`).

---

## 1. Prerequisites

- **Python `>= 3.10`** with `venv` and `pip`
- **Core / Important System Packages** (on Arch / StratOS Linux):
  ```bash
  sudo pacman -S --needed python qt6-wayland qt6-svg qt6ct gnome-tweaks bash polkit xdg-utils
  ```
- **Optional Packages** (for testing live installs & extra features):
  ```bash
  sudo pacman -S --needed flatpak yay nwg-look
  ```
  *(Note: On non-Arch distros or VMs without `yay`/`flatpak`/`brl`, you can still test the entire UI safely using `--dry-run` mode below!)*

---

## 2. Setup in a Virtual Environment (`.venv`)

Clone the repository and install PyQt6 inside an isolated virtual environment:

```bash
git clone https://github.com/adithyasunil04/stratos-maneki-neko-qt6.git
cd stratos-maneki-neko-qt6

# Create and activate the virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install PyQt6
pip install --upgrade pip
pip install -r requirements.txt
```

> **Tip:** Use `source .venv/bin/activate` in the terminal to activate the virtual environment (or invoke `./.venv/bin/python` directly).

---

## 3. Running the App

### Safe Dry-Run Mode *(Recommended First)*
`test_env/run_app_test.py` defaults to `--dry-run`, which safely simulates package installations, stratum fetches, and system updates in the live Installation Console **without modifying your system**:

```bash
# Auto-detect your current desktop / window manager
python test_env/run_app_test.py
```

#### Preview Specific Editions, Themes & VM Resolutions
```bash
# Preview the GNOME Tour Carousel UX
python test_env/run_app_test.py --edition gnome

# Preview Tiling WM UX (hyprland, niri, or swayfx)
python test_env/run_app_test.py --edition hyprland

# Try a specific built-in theme (system, tokyonight-dark, tokyonight-light, gruvbox-dark, gruvbox-light)
python test_env/run_app_test.py --edition gnome --theme gruvbox-light

# Simulate how the app launches on a default 1280x800 VM display
python test_env/run_app_test.py --edition gnome --simulate-screen 1280x800
python test_env/run_app_test.py --edition hyprland --simulate-screen 1280x800
```

### Live Mode *(Real System Actions)*
> **Important:** Live mode runs real `pacman`, `yay`, `flatpak`, `brl`, and `xdg-mime` commands on your system (prompting via Polkit `pkexec` when admin privileges are needed).

```bash
# Run live via the test wrapper
python test_env/run_app_test.py --live

# Or run the main entry point directly
python src/main.py
```

*(System Python apps like `gnome-tweaks` are automatically launched with `/usr/bin/python3` and a sanitized environment so running Maneki Neko inside `.venv` won't interfere with them.)*

---

## 4. Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `W` / `S` or `↑` / `↓` | Move focus between cards and controls |
| `A` / `D` or `←` / `→` | Cycle package source (`Pacman` / `AUR` / `Flatpak`) on a focused app card, or switch pages/slides |
| `Space` | Toggle focused app switch / activate focused button |
| `Enter` | Continue to next step or trigger primary action |
| `Esc` / `Backspace` | Go back one step (or hide the detached Installation Console when focused) |
| `Ctrl + T` | Cycle color themes live (updates both main window & detached console) |
| `Ctrl + J` | Show / hide the Installation Console |

---



## 5. Running the Automated Test Suite

All automated tests run headlessly (`QT_QPA_PLATFORM=offscreen`) inside `.venv`:

```bash
python test_env/test_core_env.py
python test_env/test_phase2_ui.py
python test_env/test_full_app.py
python test_env/test_responsive_layout.py
python test_env/test_console_detach.py
python test_env/test_batch_orchestrator.py
python test_env/test_progress_display.py
```

---

## 6. Troubleshooting

- **App fails to start on Wayland (`could not find the Qt platform plugin "wayland"`):**
  Install `qt6-wayland` (`sudo pacman -S qt6-wayland`), or force XWayland/X11 temporarily with:
  ```bash
  QT_QPA_PLATFORM=xcb python test_env/run_app_test.py
  ```
- **Colors look unreadable on `System (qt6ct)`:**
  Maneki Neko automatically detects system-wide `qt6ct` palettes and switches to `TokyoNight Dark` theme setup in StratOS, if you are testing the app in that environment directly. You can also cycle with the built-in fallback themes anytime with `Ctrl+T` or via the top-right `☰` menu.
- **Want to reset saved in-app preferences:**
  Remove `~/.config/maneki-neko/settings.json` and relaunch.
