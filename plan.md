# Detachable Side Console & Installation Progress Dialog Plan (`plan.md`)

> **Goal:** Replace the bottom-mounted `TerminalDrawer` in [`MainWindow`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py) with a **right-side dockable installation console** that can **detach into a non-modal floating `QDialog`** (and re-dock back into the side pane at any time) without interrupting running tasks or losing log output — while **inheriting 100% of the app's active `ThemeManager` palette, QSS geometry, and typography** across GNOME and Tiling WM editions.

---

## 1. UX Vision & Why Side-Dock + Detachable Dialog

### Problems with the Current Bottom `TerminalDrawer`
- Consumes vertical viewport height right underneath scrollable lists (`PackagesPage`, `SetupPage`), squeezing visible rows down to 1–2 items on `1280×800` VMs and laptops.
- Cannot be moved aside to read long `pacman` / `yay` / `flatpak` / `brl` build output while continuing to inspect packages or settings.

### Target Experience
```text
Docked Mode (Wide Windows >= 900px, resizable via subtle splitter):
┌──────────────────────────────────────────────┬───────────────────────────┐
│ HeaderBar (Logo | Steps/Dots | [>_] | ☰)     │                           │
├──────────────────────────────────────────────┤                           │
│                                              │  Installation Console     │
│   Main Content Pane                          │  [Status]  [↗ Detach] [×] │
│   (AdwCarouselWidget / QStackedWidget)       │  [████████░░░░░░░] 2/4    │
│                                              │  ┌─────────────────────┐  │
│   • Adapts responsively to left pane width   │  │ ==> [2/4] Install…  │  │
│   • Floating '<' / '>' stay inside left pane │  │     $ pacman -S ... │  │
│                                              │  │     [Success]       │  │
│                                              │  └─────────────────────┘  │
│                                              │  [Clear]        [Cancel]  │
├──────────────────────────────────────────────┴───────────────────────────┤
│ FooterBar (WM Edition only)                                              │
└──────────────────────────────────────────────────────────────────────────┘

Detached Mode (Non-Modal QDialog — automatic on narrow/VM screens or via "Detach"):
┌──────────────────────────────────────┐    ┌─────────────────────────────┐
│ MainWindow (100% full content width) │    │ Installation Console   [↙][×]│
│                                      │    │ [Status] [██████░░░░] 2/4   │
│ User keeps browsing Setup / Software │    │ ┌─────────────────────────┐ │
│ freely while install runs live!      │    │ │ Live monospace output…  │ │
│                                      │    │ └─────────────────────────┘ │
│                                      │    │ [Clear]           [Cancel]  │
└──────────────────────────────────────┘    └─────────────────────────────┘
```

---

## 2. Architecture: Single-Widget Reparenting (Why Not `QDockWidget`?)

Using Qt's built-in `QDockWidget` introduces legacy Motif/Fusion titlebar artifacts that clash with Libadwaita (`layout_gnome.qss`) and TokyoNight/Gruvbox WM styling, and its drag-to-undock gesture breaks unpredictably under Wayland (`xdg-shell` forbids client-tracked window drags).

Instead, we use a clean **Single-Widget Reparenting Pattern** with three cooperating pieces:

```mermaid
flowchart TD
    TR["TaskRunner\n(queueStarted, taskStarted,\noutputReceived, taskFinished,\nqueueCompleted)"] --> CP["ConsolePanel (QFrame)\n• Single stateful widget\n• Owns QPlainTextEdit#TerminalLogView\n• Owns QProgressBar, status, Clear/Cancel\n• Zero log loss on detach/re-dock"]

    CP <-->|"dock_into_side_pane()\n(reparent, show right pane)"| SD["ConsoleSideDock\nRight pane of MainWindow QSplitter\n(resizable 300–480px, hidden when idle)"]
    CP <-->|"detach_to_dialog()\n(reparent, hide right pane)"| CD["ConsoleDialog (Non-Modal QDialog)\n• parent=MainWindow (auto-floats on Wayland)\n• Inherits QApplication QPalette + QSS + Font\n• 'Dock ↙' returns ConsolePanel to side pane"]

    TM["ThemeManager\n(QApplication palette + QSS +\nthemeChanged / fontChanged)"] -.->|"Live style inheritance"| SD & CD & CP
```

### Key Architectural Components

1. **`ConsolePanel` (refactored from [`TerminalDrawer`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py)):**
   - Single widget holding the live `TaskRunner` signal connections, `QPlainTextEdit#TerminalLogView`, `ElidingLabel` status header, `QProgressBar`, and action buttons (`Detach`/`Dock`, `Clear`, `Cancel`, `Close`).
   - Designed for **vertical side-panel proportions** (vertical header stack: Title + Detach/Close icons on Row 1, Status + Progress Bar on Row 2, expanding monospace `TerminalLogView` in the middle, `Clear` + `Cancel` footer row at the bottom).
   - **Backward compatibility:** Keep `TerminalDrawer = ConsolePanel` (and `win.terminal_drawer` property/attribute) so existing code and tests referencing `terminal_drawer`, `log_view`, `progress_bar`, `status_label`, `cancel_btn`, and `close_btn` continue working seamlessly.

2. **`ConsoleSideDock` (inside `MainWindow`'s horizontal `QSplitter`):**
   - Placed as the second widget in `self.content_splitter = QtWidgets.QSplitter(Qt.Orientation.Horizontal)` alongside the main content widget (`self.carousel` in GNOME, `self.stack` in WM).
   - `setChildrenCollapsible(False)`, `setHandleWidth(6)` (styled with a subtle 1px `palette(mid)` divider line that highlights with `palette(highlight)` on hover).
   - Width bounds: `min 280px`, default `340px` (or ~34% of window width), `max 520px`.
   - Hidden (`setVisible(False)`) when idle or when detached so the main content uses 100% width.

3. **`ConsoleDialog(QtWidgets.QDialog)` (`src/ui/dialogs/console_dialog.py`):**
   - **Non-modal** (`setModal(False)`), parented to `MainWindow` (`super().__init__(parent)`).
   - Sets window title `"Installation Console — StratOS Maneki Neko"` and the same `maneki_neko.png` window icon.
   - **Wayland & X11 placement:**
     - Because it is a child `QDialog` (`parent=MainWindow`), Qt6 sets `xdg_toplevel.set_parent` on Wayland — causing **GNOME Mutter, Hyprland, SwayFX, and Niri** to automatically open it as a **floating window** rather than tiling it full-screen!
     - Because it is **non-modal**, GNOME Mutter does **not** lock it to `MainWindow` via `attach-modal-dialogs`; users can drag it freely to the side and keep interacting with `MainWindow`.
     - Sized proportionally to the screen (`clamp(420, int(avail.w * 0.42), 560)` × `clamp(340, int(avail.h * 0.56), 520)`), with `minimumSize(360, 300)`.
     - On X11/XWayland, positions neatly to the right of `MainWindow` if space permits, or centered on the screen if `MainWindow` is near the right edge.

4. **`ConsoleController` (or methods on `MainWindow`):**
   - Manages the 3 clean states: `hidden`, `docked`, `detached`.
   - **`show_console(prefer_mode=None)`:**
     - If already `detached` and visible → raises & activates `ConsoleDialog`.
     - If `prefer_mode == "detached"` OR (`prefer_mode is None` and `MainWindow.width() < 900` — e.g., `1280×800` VM at `820×554` or compact tile) → opens **detached** in `ConsoleDialog` so the main UI isn't squeezed!
     - Otherwise (`MainWindow.width() >= 900` and user hasn't pinned detached preference) → opens **docked** in the right side pane!
   - **`detach()`:** Removes `ConsolePanel` from `ConsoleSideDock`, hides `ConsoleSideDock`, inserts `ConsolePanel` into `ConsoleDialog`, toggles button text/icon to **`Dock`**, and shows `ConsoleDialog`.
   - **`attach()` (Re-dock):** Removes `ConsolePanel` from `ConsoleDialog`, hides `ConsoleDialog`, inserts `ConsolePanel` into `ConsoleSideDock`, toggles button text/icon to **`Detach`**, shows `ConsoleSideDock`, and restores splitter sizes.
   - **Safe Close While Tasks Are Running:**
     - Closing `ConsoleDialog` via the window `×` button (`closeEvent`) or clicking `Close` in `ConsolePanel` **never kills a running `TaskRunner`** and never destroys `ConsolePanel`.
     - Instead, it hides the dialog/side-pane (`event.ignore(); self.hide()`) and displays a clickable **live console indicator pill in `HeaderBar`** (e.g., `"Console (2/4)"` while running, or `"Console"` after completion) so the user can reopen it in 1 click!
   - **Clean Shutdown:** When `MainWindow.closeEvent()` fires, `ConsoleDialog` is also closed cleanly.

---

## 3. Inheriting Program Styling Across Both Docked & Detached States

To ensure the detached `ConsoleDialog` and docked `ConsoleSideDock` look **indistinguishable from native parts of Maneki Neko** across all 5 themes (`System (qt6ct)`, `TokyoNight Dark/Light`, `Gruvbox Dark/Light`) and both editions (`GNOME` & `WM`):

### 3.1 Automatic `QApplication` Cascade + Live Theme Sync
- [`ThemeManager`](file:///home/aadi/stratos-maneki-neko-qt6/src/core/theme_manager.py#L406-L438) installs the active `QPalette` and rendered QSS (`layout_gnome.qss` or `layout_wm.qss` with `{{FONT_FAMILY}}` & `{{FONT_SIZE}}`) at the `QApplication` level.
- Because `ConsoleDialog` is a `QDialog` inside the same `QApplication`, it **automatically inherits**:
  - Background (`palette(window)`), surface cards (`palette(base)` / `palette(alternate-base)`), text (`palette(window-text)` / `palette(text)`), accent (`palette(highlight)`), and border (`palette(mid)`).
  - Edition typography (`Cantarell` / `Adwaita Sans` / `Rubik` on GNOME; `JetBrains Mono` / `qt6ct` font on WM) for titles, status, and buttons, while `QPlainTextEdit#TerminalLogView` stays crisp monospace (`JetBrains Mono`, monospace).
- **Live updates (`Ctrl+T` / Hamburger Menu while detached):**
  - Connect `theme_manager.themeChanged` and `theme_manager.fontChanged` to re-polish `ConsoleDialog` and `ConsolePanel` (`style().unpolish()` / `polish()` / `update()`) so switching themes or WM fonts updates the detached dialog instantaneously.

### 3.2 Dedicated Cohesive QSS Additions (`layout_gnome.qss` & `layout_wm.qss`)
Add palette-only structural rules matching each edition's border radius & visual weight:
- **`QDialog#ConsoleDialog`:** `background-color: palette(window); color: palette(window-text);`
- **`QFrame#ConsoleSideDock`:**
  - GNOME: `background-color: palette(base); border-left: 1px solid palette(mid);`
  - WM: `background-color: palette(alternate-base); border-left: 2px solid palette(mid);`
- **`QFrame#ConsolePanel`:** Transparent inside `ConsoleSideDock` / `ConsoleDialog` (no awkward double-boxed card inside a dialog!).
- **`QSplitter#MainContentSplitter::handle`:** Clean `1px` `palette(mid)` vertical divider that illuminates with `palette(highlight)` on hover so users discover it's resizable.
- **`QProgressBar#ConsoleProgressBar`:** Custom palette-styled progress bar (`border: 1px solid palette(mid); background-color: palette(window); border-radius: 6px (GNOME) / 4px (WM);` with `::chunk { background-color: palette(highlight); border-radius: ...; }`) — fixing Qt's default unstyled progress bar so it matches `ToggleSwitch` and `PrimaryButton`!
- **Compact icon/pill header buttons** (`Detach` / `Dock` / `Close`) styled consistently with `HeaderBar` buttons (`QPushButton#ConsoleToolButton`).

### 3.3 Keyboard Navigation (`NavigationFilter`) Compatibility
Update [`src/ui/navigation_filter.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/navigation_filter.py):
- When `ConsoleDialog` is the active window (`QtWidgets.QApplication.activeWindow() is not self.window`):
  - Keep **`Ctrl+T`** working globally so users can cycle themes from either window!
  - Let **`Escape`** close/hide `ConsoleDialog` naturally instead of triggering `MainWindow.go_previous_step()`.
  - Do not intercept `WASD` / `Space` / `Enter` on `MainWindow` while the user is interacting with `ConsoleDialog`.
- Add **`Ctrl+J`** (or **`Ctrl+L`**) global shortcut to toggle the Installation Console visibility, plus a **"Show Installation Console"** toggle in `HeaderBar`'s hamburger menu.

---

## 4. Responsive Behavior When Side Console Is Docked

A crucial detail from our responsive layout architecture: when `ConsoleSideDock` is visible on the right side of `QSplitter`, the main pages (`PackagesPage`, `SetupPage`, `OverviewPage`, `GnomeTourSlide`) have width equal to the **left splitter pane**, NOT the full `MainWindow.width()`!

1. **Split `ResponsiveState` Dispatch in [`MainWindow`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py):**
   - `window_state = ResponsiveState.from_size(self.width(), self.height())` → dispatched to `HeaderBar` and `FooterBar`.
   - `content_state = ResponsiveState.from_size(left_pane_w, left_pane_h)` → dispatched to `AdwCarouselWidget`, `GnomeTourSlide`s, `WelcomePage`, `OverviewPage`, `SetupPage`, and `PackagesPage`.
   - Re-dispatch `content_state` whenever:
     - `MainWindow.resizeEvent()` fires,
     - `ConsoleSideDock` is shown, hidden, docked, or detached,
     - The user drags `content_splitter` (`splitterMoved` signal).
2. **Smart Auto-Detach / Re-Dock Threshold:**
   - Opening the console automatically on `runner.queueStarted`:
     - If `MainWindow.width() >= 900`: docks cleanly on the right side (`~340px` console + `>= 560px` content pane, where compact responsive layouts prevent any overlap!).
     - If `MainWindow.width() < 900` (e.g., `820×554` on a `1280×800` VM or `680×500` minimum size): opens directly in **Detached `ConsoleDialog`** so the main window isn't cramped!
   - If the user manually clicks **Dock** on a narrow window (`< 900px`), allow it if `MainWindow.width() >= 760` (shrinking side pane to `260px`), or smoothly keep the Dock button tooltip informative if the window is at absolute minimum (`< 760px`) so the left pane never gets crushed below usability.

---

## 5. Exact File-by-File Implementation Map

| File | Action | Details |
| :--- | :--- | :--- |
| [`src/ui/components/terminal_drawer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py) | **Refactor** | Redesign `TerminalDrawer` into a vertical side-pane/dialog-friendly `ConsolePanel` (alias `TerminalDrawer = ConsolePanel`). Add `detachRequested`, `dockRequested`, and `hideRequested` signals; `set_detached_mode(bool)` switching button between `Detach ↗` and `Dock ↙`; `Clear` button; flexible vertical `QPlainTextEdit#TerminalLogView` (`Expanding` height instead of fixed 150px); styled `QProgressBar#ConsoleProgressBar`. |
| `src/ui/dialogs/console_dialog.py` | **Create** | Non-modal `ConsoleDialog(QtWidgets.QDialog)` hosting `ConsolePanel` when detached. Sets `objectName="ConsoleDialog"`, inherits `QApplication` palette/QSS/font, re-polishes on `ThemeManager.themeChanged`/`fontChanged`, intercepts `closeEvent` to hide safely without destroying `ConsolePanel` or cancelling tasks, handles X11 beside-parent positioning and proportional screen-clamped sizing. |
| [`src/ui/dialogs/__init__.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/dialogs/__init__.py) | **Update** | Export `ConsoleDialog`. |
| [`src/ui/components/header_bar.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/header_bar.py) | **Update** | Add subtle `consoleToggleRequested` signal, a compact clickable console status pill (visible when a task is running or has output, e.g., `"Console (2/4)"` / `">_"`), and a `"Show Installation Console (Ctrl+J)"` entry in the hamburger menu. |
| [`src/ui/main_window.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py) | **Update** | Remove bottom `_drawer_clamp`; wrap main content (`carousel` or `stack`) + `ConsoleSideDock` in horizontal `QSplitter#MainContentSplitter`; add `show_console()`, `detach_console()`, `dock_console()`, `toggle_console()`; wire `content_state` dispatch on `splitterMoved` & dock visibility changes; clean up `ConsoleDialog` in `closeEvent()`. |
| [`src/ui/navigation_filter.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/navigation_filter.py) | **Update** | Scope page/row navigation keys to `MainWindow` when `ConsoleDialog` is active while keeping `Ctrl+T` (theme cycle) and adding `Ctrl+J` (toggle console) globally. |
| [`assets/styles/layout_gnome.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_gnome.qss) & [`assets/styles/layout_wm.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_wm.qss) | **Update** | Add palette-driven rules for `QDialog#ConsoleDialog`, `QFrame#ConsoleSideDock`, `QFrame#ConsolePanel`, `QSplitter#MainContentSplitter::handle`, `QProgressBar#ConsoleProgressBar`, and `QPushButton#ConsoleToolButton`. |
| `test_env/test_console_detach.py` (or extend [`test_responsive_layout.py`](file:///home/aadi/stratos-maneki-neko-qt6/test_env/test_responsive_layout.py)) | **Add Tests** | Verify docking, detaching, re-docking with log preservation, auto-detach on `820×554` VM size, docked side-pane responsiveness on `1040×700`, theme/font inheritance on `ConsoleDialog` across all 5 themes, safe hide during active `QProcess`, and zero regressions in `test_full_app.py`. |

---

## 6. Phased Implementation Roadmap

### Phase 1 — Vertical `ConsolePanel` & Non-Modal `ConsoleDialog`
1. Refactor [`src/ui/components/terminal_drawer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py) into vertical-first `ConsolePanel` (keeping `TerminalDrawer` alias and existing public widget attributes).
2. Create `src/ui/dialogs/console_dialog.py` (`ConsoleDialog`) with theme/font re-polish hooks, proportional sizing, non-modal Wayland-friendly dialog setup, and safe `closeEvent` hiding.
3. Add matching palette-only QSS rules for `ConsoleDialog`, `ConsoleSideDock`, `QSplitter::handle`, and `QProgressBar#ConsoleProgressBar` in [`layout_gnome.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_gnome.qss) and [`layout_wm.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_wm.qss).

### Phase 2 — `MainWindow` Right-Side `QSplitter` Integration & Controls
1. Replace the bottom drawer in [`src/ui/main_window.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py) with `QSplitter#MainContentSplitter` (`main content` | `ConsoleSideDock`).
2. Implement `show_console()`, `detach_console()`, `dock_console()`, `toggle_console()`, and automatic docked-vs-detached launch threshold (`width >= 900` → docked right; `< 900` → detached dialog).
3. Split `ResponsiveState` dispatch into window-level (`HeaderBar`/`FooterBar`) vs. content-pane-level (all pages + `splitterMoved` hook).
4. Add `HeaderBar` live console indicator pill + hamburger menu item (`Ctrl+J`), and scope [`navigation_filter.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/navigation_filter.py) cleanly when `ConsoleDialog` has focus.

### Phase 3 — Automated & Visual Verification
1. Add automated tests covering:
   - Live dry-run installation streaming while detaching (`docked → detached → docked`) — asserting zero lost log lines and continuous progress updates.
   - Auto-detach behavior on `820×554` (`1280×800` VM) vs. right-side docked behavior on `1040×700` / `1600×900`.
   - Zero UI overlaps in `PackagesPage` / `SetupPage` while `ConsoleSideDock` is open on the right.
   - Styling inheritance: switching themes (`tokyonight-dark` → `gruvbox-light` → `tokyonight-light`) and WM font modes while `ConsoleDialog` is detached updates palette & font immediately.
   - Closing `ConsoleDialog` mid-run hides it without cancelling `TaskRunner`, and clicking the `HeaderBar` pill reopens it with live output intact.
2. Re-run `test_full_app.py`, `test_phase2_ui.py`, `test_responsive_layout.py`, and render verification screenshots of both the docked right-side console and the detached dialog in GNOME and Hyprland editions.
