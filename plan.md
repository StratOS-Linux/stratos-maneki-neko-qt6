# Responsive UI & Resolution-Aware Launch Plan (`plan.md`)

> **Scope:** Eliminate all UI element overlaps/clipping at minimum window sizes across both **GNOME Edition** and **Tiling WM Editions (Hyprland, Niri, SwayFX)**, ensure tasteful centered presentation when maximized or tiled full-screen via a max-width content clamp (`AdwClamp` pattern), and introduce a **resolution-aware launch sizing & centering paradigm** tailored for low-resolution VMs (`1280×800`) as well as standard and HiDPI monitors — while keeping the window freely resizable so users stay in full control of floating/tiling placement.

---

## 1. Root-Cause Audit (Screenshots & Full Codebase)

Inspecting the minimum-size (`760×540`) screenshots of the Software Installer alongside every layout in `src/ui/` reveals **9 concrete layout bottlenecks**:

### 1.1 Confirmed Overlaps & Clipping in Screenshots (`PackagesPage` & `FooterBar`)

| # | Location | Observed Symptom at `760×540` | Root Cause in Code |
| :--- | :--- | :--- | :--- |
| **1** | [`packages_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/packages_page.py#L62-L88) (`top_row`) | Title clips (`Curated Softwa` in GNOME); search box overlaps underneath `Reset Defaults` in both GNOME and Hyprland. | Single `QHBoxLayout` packs `PageTitle` (~220px) + `search_entry` (`setMinimumWidth(260)`) + `Reset Defaults` (~135px) + `Clear All` (~95px) + spacing (36px) ≈ **746px minimum**, exceeding inner width (`604px` in GNOME with `78px×2` gutters, `696px` in WM). |
| **2** | [`packages_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/packages_page.py#L91-L124) (`cat_row`) + [`header_bar.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/header_bar.py#L104-L109) | Category pills crush and clip text (`eb Browse`, `edia Player`, `& Code Ed`, `lities & Ext`); `Flatpaks System-Wide:` truncates to `Flatpaks Sy`. | 6 category pills + label + `ToggleSwitch` (~800px+ total) sit in one non-wrapping `QHBoxLayout`, AND `HeaderStepButton` overrides `sizeHint()` without overriding `minimumSizeHint()`, allowing Qt to shrink buttons narrower than their painted text. |
| **3** | [`main_window.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py#L156-L177) (`FooterBar`) | Keybind hint cuts off after `Space: Toggle` (`• Enter: Continue • Ctrl+T: Theme` disappears under `Back` / `Install Selected (5)`). | Long single-line `QLabel` (`keybind_label`) has no responsive text tier or elision policy, colliding with the right-hand buttons at narrow widths. |
| **4** | [`packages_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/packages_page.py#L50), [`setup_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/setup_page.py#L41), [`adw_carousel.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/adw_carousel.py#L368-L372) | GNOME edition loses `156px` horizontally (`78px` per side = **20.5% of a `760px` window**), severely squeezing inner content. | Fixed `horiz_pad = 78` and fixed `40×40px` nav buttons at `22px` edge offset never shrink at compact window widths. |

### 1.2 Additional Latent Responsiveness Issues Across Other Views

| # | Location | Issue at Small / Compact Sizes (`640–780px` wide or `< 580px` tall) |
| :--- | :--- | :--- |
| **5** | [`adw_card.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/adw_card.py#L375-L380) (`DefaultAppRow`) | `app_combo.setMinimumWidth(260)` with `SizeAdjustPolicy.AdjustToContents` expands to `360–420px+` for long names (e.g., `Current Default: ONLYOFFICE Desktop Editors (Flatpak (System))`), starving the title/subtitle column or forcing horizontal scrolling. |
| **6** | [`adw_card.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/adw_card.py#L97-L181) (`AdwActionRow`) | Rows with 3 source pills (`VLC`, `MPV`: `Pacman \| AUR \| Flatpak`) + `ToggleSwitch`, or Bedrock strata rows (`Fetch \| Remove` + `Execute`), crowd descriptions into narrow vertical columns below `~660px` width. |
| **7** | [`overview_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/overview_page.py#L103-L189) (`OverviewPage`) | Rigid horizontal `split_layout` (`QHBoxLayout`) with a fixed `360×220px` preview image leaves `< 300px` for the left feature card list at `760px` width (and breaks completely in `600–680px` WM split tiles). |
| **8** | [`gnome_tour_slides.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/gnome_tour_slides.py#L29-L97) (`GnomeTourSlide`) | Hardcodes `image_label.setFixedSize(430, 240)`, `body_label.setFixedWidth(560)`, and `88px` side margins (`560 + 176 = 736px` horizontal, `~520px` vertical). Clips immediately if width `< 740px` or height `< 530px` (such as a `1280×800` VM or `1366×768` laptop). |
| **9** | [`terminal_drawer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py#L36-L65) & [`credits_dialog.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/dialogs/credits_dialog.py#L18) | `TerminalDrawer` uses fixed `log_view.setFixedHeight(170)` (~35–40% of a `540px` window) and `progress_bar.setFixedWidth(180)`; `CreditsDialog` hardcodes `resize(620, 540)` without clamping to parent/screen bounds. |

---

## 2. Responsive Architecture & Breakpoint System

Rather than patching one screen with ad-hoc magic numbers, introduce a lightweight, Libadwaita-inspired **Breakpoint System** plus two reusable PyQt6 layout primitives.

### 2.1 Width & Height Breakpoints (`src/ui/responsive.py`)

```mermaid
flowchart LR
    RW["MainWindow.resizeEvent(QResizeEvent)"] --> BP["ResponsiveState.from_size(w, h)"]
    BP -->|"width_tier: compact / medium / expanded\nheight_tier: short / regular"| Dispatch["Notify Child Views & Components"]
    Dispatch --> HB["HeaderBar\n(pill padding & spacing)"]
    Dispatch --> CAR["AdwCarouselWidget\n(nav button size & gutter)"]
    Dispatch --> PAGES["Pages\n(margins, reflow, pixmap scale)"]
    Dispatch --> TD["TerminalDrawer & FooterBar\n(log height, hint tier)"]
```

#### Width Tiers
| Tier | Width Range | Primary Real-World Context | Gutter (`GNOME` / `WM`) | Carousel Nav Button |
| :--- | :--- | :--- | :--- | :--- |
| **`compact`** | `< 780px` | Minimum window size (`640–760px`), narrow tiling WM split, `1024×768` VM | `54px` / `16px` | `34×34px` @ `10px` edge offset |
| **`medium`** | `780px – 919px` | **`1280×800` VM default launch (`~820×554`)**, `1366×768` laptop | `64px` / `24px` | `36×36px` @ `14px` edge offset |
| **`expanded`** | `≥ 920px` | `1080p`, `1440p`, `4K` desktop (`960×660`+) | `78px` / `32px` | `40×40px` @ `22px` edge offset |

#### Height Tiers
| Tier | Height Range | Adaptations |
| :--- | :--- | :--- |
| **`short`** | `< 580px` | Tighter vertical margins (`10–12px`), `GnomeTourSlide` image max height `170–190px`, `TerminalDrawer` log height `110px`, compact `HeaderBar` (`min-height: 42px`). |
| **`regular`** | `≥ 580px` | Standard vertical spacing (`16–20px`), `GnomeTourSlide` image max height `240px`, `TerminalDrawer` log height `150–170px`, standard `HeaderBar` (`min-height: 46px`). |

> **Why gutters matter in GNOME mode:** Reducing the GNOME carousel gutter from `78px` → `54px` in `compact` mode reclaims **`48px` of horizontal content width** while still leaving `10px` clearance between the `34px` circular chevron button (`10 + 34 = 44px`) and the card edge (`54px`).

---

### 2.2 New Reusable Responsive Primitives

1. **`FlowLayout` (`src/ui/components/flow_layout.py`):**
   - Standard Qt `QLayout` subclass implementing `hasHeightForWidth() -> True`, `heightForWidth(int)`, `doLayout(QRect, test_only)`, `sizeHint()`, and `minimumSize()`.
   - Automatically wraps child widgets left-to-right onto additional rows whenever the container narrows, and collapses back to a single row when widened.
   - Used for:
     - `PackagesPage` category filter pills (`All`, `Web Browsers`, `Media Players`, `Office Suites`, `Text & Code Editors`, `Utilities & Extras`).
     - `GnomeTourSlide` Slide 0 quick-action link pills (`Documentation`, `GitHub`, `Discord`, `Credits`).
2. **`ResponsivePixmapLabel` (`src/ui/components/responsive_media.py` or inside `src/ui/responsive.py`):**
   - Stores the source `QPixmap` once and scales smoothly with `KeepAspectRatio` inside `resizeEvent()` bounded by `(max_width, max_height)` without ever imposing a rigid `setFixedSize()` that breaks smaller layouts.
   - Used by `GnomeTourSlide` and `OverviewPage` preview artwork.
3. **`ElidingLabel` (small `QLabel` subclass in `src/ui/responsive.py`):**
   - Uses `QFontMetrics.elidedText(..., ElideRight, self.width())` in `paintEvent()` with `QSizePolicy(Ignored, Preferred)` so status/keybind text **never** pushes sibling buttons off-screen or overlaps them.
4. **`ContentClamp` (`AdwClamp` equivalent in `src/ui/responsive.py`):**
   - Lightweight wrapper widget/layout helper that lets its child fill 100% of available width up to `max_width` (`980px` in GNOME mode, `1040px` in WM mode) and horizontally centers it when the window grows wider (e.g., when a user maximizes the window or tiles it full-screen on a `1080p`, `1440p`, or ultrawide monitor).
   - Ensures cards, search bars, and text columns never stretch awkwardly edge-to-edge while keeping the full-window scroll bar on the outer edge of the window (not floating mid-screen).

---

## 3. Component-by-Component Responsive Implementation Plan

### 3.1 `HeaderStepButton` Fix (`src/ui/components/header_bar.py`)
- **Fix text clipping permanently:**
  - Override `minimumSizeHint()` to return `self.sizeHint()`.
  - Set `self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)` so layouts never squash a pill narrower than its text.
  - Compute `text_w` in `sizeHint()` using the **bold** `QFont` metrics (since active/non-compact pills draw bold text), eliminating 2–4px right-edge clipping.
- **WM `HeaderBar` compact adaptation:**
  - Add `set_responsive_state(state: ResponsiveState)` to `HeaderBar`: in `compact` mode (`< 780px`), tighten `steps_layout` spacing (`8px → 5px`) and pill horizontal padding (`22px → 14px`) so all 4 step pills (`1. Welcome` .. `4. Software`), the mascot emblem, and the hamburger menu fit cleanly down to `600px` width.

### 3.2 `PackagesPage` Redesign (`src/ui/pages/packages_page.py`)

Reorganize `filter_frame` from **2 overcrowded rows** into **3 clean semantic rows** that fit comfortably even at `572px` inner width (`680px` GNOME window with `54px×2` gutters):

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Row 1:  Curated Software Installer          Flatpaks System-Wide: (●─)  │
│         (~220px)                  (stretch) (~155px + 46px = ~201px)    │
├─────────────────────────────────────────────────────────────────────────┤
│ Row 2:  [ 🔍 Search applications...           ] [Reset Defaults][Clear] │
│         (Expanding, min 140px)                  (~125px)       (~88px)  │
├─────────────────────────────────────────────────────────────────────────┤
│ Row 3 (FlowLayout — 1 line when wide, auto-wraps cleanly when narrow):  │
│         [All] [Web Browsers] [Media Players] [Office Suites]            │
│         [Text & Code Editors] [Utilities & Extras]                      │
└─────────────────────────────────────────────────────────────────────────┘
```

- **Pixel Budget Verification at Minimum GNOME Size (`680px` window → `572px` inner width):**
  - **Row 1:** `Curated Software Installer` (`~220px`) + `Flatpaks System-Wide:` (`~155px`) + `ToggleSwitch` (`46px`) + spacing (`16px`) = **`437px` ≤ `572px`** (135px headroom! If `< 640px` or huge system font, shorten label to `System Flatpaks:` or wrap cleanly).
  - **Row 2:** `search_entry` (`min 140px`, expanding to `~330px`) + `Reset Defaults` (`~125px`) + `Clear All` (`~88px`) + spacing (`16px`) = **`369px` min ≤ `572px`** (203px headroom!). Enable `self.search_entry.setClearButtonEnabled(True)` for fast filtering.
  - **Row 3 (`FlowLayout`):** Each pill retains its exact `sizeHint()` width (`minimumSizeHint() == sizeHint()`). Wraps seamlessly into 2 balanced rows at `572–820px` and flattens onto 1 row at `≥ 920px`. **Zero overlap, zero clipped text.**
- **Dynamic Gutter Sync & Max-Width Clamp:** Implement `set_responsive_state(state)` to update `filter_layout`, `scroll_layout`, and `cta_layout` horizontal margins (`54 / 64 / 78px` in GNOME; `16 / 24 / 32px` in WM), and wrap the inner filter bar & package card column in `ContentClamp` (`max_width = 980px` GNOME / `1040px` WM) so the page stays centered and readable if maximized or tiled full-screen.

### 3.3 `AdwActionRow`, `SourcePillBar` & `DefaultAppRow` (`src/ui/components/adw_card.py`)
- **`SourcePillBar`:** Set `QSizePolicy(Fixed, Fixed)` so inline source pills (`Pacman | AUR | Flatpak`, `Fetch | Remove`) never compress.
- **`AdwActionRow`:**
  - Ensure `title_label` and `subtitle_label` have `wordWrap=True` and `QSizePolicy(Expanding, Preferred)`.
  - Support **2-row compact reflow** (via a lightweight `QGridLayout` inside `AdwActionRow`) when `card_width < 500px` **and** the row contains wide trailing controls (`source_pill_bar` alongside a `toggle_switch` or `action_button`):
    - **Normal (`≥ 500px`):** `[Icon] [Title / Subtitle (stretch)] [SourcePillBar] [Toggle/Action]`
    - **Compact (`< 500px`):**
      - Row 0: `[Icon] [Title / Subtitle (span remaining cols)]`
      - Row 1: `[spacer] [SourcePillBar] [Toggle/Action (right-aligned)]`
- **`DefaultAppRow`:**
  - Replace `SizeAdjustPolicy.AdjustToContents` with `SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon` and `setMinimumContentsLength(14)`.
  - Replace rigid `setMinimumWidth(260)` with responsive bounds:
    - `expanded`: `min 220px`, `max 280px`
    - `medium`: `min 190px`, `max 240px`
    - `compact`: drop `app_combo` onto Row 1 (full-width below the icon + title/subtitle) so long names like `Current Default: ONLYOFFICE Desktop Editors (Flatpak (System))` stay completely readable without squeezing the category title or triggering a horizontal scrollbar!
  - Set `self.app_combo.view().setTextElideMode(Qt.TextElideMode.ElideRight)` and keep full untruncated text in `ToolTipRole` (already populated!).

### 3.4 `AdwCarouselWidget` & `GnomeTourSlide` (`adw_carousel.py` & `gnome_tour_slides.py`)
- **`AdwCarouselWidget`:**
  - Add `set_responsive_state(state)` to resize `prev_button` / `next_button` (`34 / 36 / 40px`) and adjust edge offset (`10 / 14 / 22px`), then call `_layout_slides()`.
- **`GnomeTourSlide`:**
  - Replace `self.image_label.setFixedSize(w, h)` with `ResponsivePixmapLabel(max_size=image_size)` whose vertical budget adapts to the `short` height tier (e.g., max height `165–185px` when `window.height() < 580px`, `240px` when `≥ 580px`).
  - Replace `self.body_label.setFixedWidth(560)` with `self.body_label.setMaximumWidth(560)` and `QSizePolicy(Expanding, Minimum)` so body text smoothly narrows inside `680px` windows instead of overflowing.
  - Replace `pills_layout` (`QHBoxLayout`) on Slide 0 with centered `FlowLayout` so quick-action links (`Documentation`, `GitHub`, `Discord`, `Credits`) never clip.
  - Adapt slide horizontal margins (`56 / 68 / 88px`) and vertical paddings (`12 / 16 / 20px`) via `set_responsive_state()`.

### 3.5 `OverviewPage`, `SetupPage` & `WelcomePage`
- **`OverviewPage` (`overview_page.py`):**
  - Replace fixed horizontal `split_layout` with a `QBoxLayout` whose direction toggles dynamically on breakpoint:
    - `width ≥ 860px`: `QBoxLayout.Direction.LeftToRight` (5:4 split, preview image max `360×220`).
    - `width < 860px`: `QBoxLayout.Direction.TopToBottom` (compact preview card on top with `ResponsivePixmapLabel` scaled to `min(420, inner_w - 36) × 175`, feature list cleanly below — zero squished columns!).
  - Wrap inner scroll content in `ContentClamp(max_width=1040)` so maximized/tiled wide windows stay balanced.
- **`SetupPage` (`setup_page.py`) & `WelcomePage` (`welcome_page.py`):**
  - Connect `set_responsive_state(state)` to adapt horizontal margins (`54 / 64 / 78px` GNOME; `16 / 24 / 32px` WM) and scale `WelcomePage`'s hero icon (`84px → 64px` in `compact` mode).
  - Wrap inner scroll content in `ContentClamp` (`980px` GNOME / `1040px` WM) so cards remain centered at a comfortable reading width even when maximized or tiled full-screen, while the vertical scrollbar stays cleanly pinned to the window's right edge.
  - Propagate breakpoint changes down to every `DefaultAppRow` and `AdwActionRow`.

### 3.6 `MainWindow`, `FooterBar`, `TerminalDrawer` & `CreditsDialog`
- **`FooterBar` (`main_window.py`):**
  - Replace `self.keybind_label` with `ElidingLabel` and adapt copy by width tier:
    - `expanded` (`≥ 920px`): `"WASD / Arrows: Navigate & Switch Source • Space: Toggle • Enter: Continue • Ctrl+T: Theme"`
    - `medium` (`780–919px`): `"WASD/Arrows: Nav • Space: Toggle • Enter: Next • Ctrl+T: Theme"`
    - `compact` (`< 780px`): `"WASD • Space: Toggle • Enter • Ctrl+T: Theme"`
  - Append ` [DRY-RUN]` compactly when in dry-run mode.
- **`TerminalDrawer` (`terminal_drawer.py`):**
  - Replace `self.log_view.setFixedHeight(170)` with dynamic height scaled to window height: `clamp(100, int(win_h * 0.24), 170)`.
  - Replace `self.progress_bar.setFixedWidth(180)` with `setMinimumWidth(90)` and `setMaximumWidth(180)`.
  - Use `ElidingLabel` for `self.status_label` so long task titles never push `Hide Logs` / `Cancel` / `Close` off-screen.
- **`CreditsDialog` (`credits_dialog.py`):**
  - Size relative to parent window (`w = clamp(460, int(parent_w * 0.78), 640)`, `h = clamp(400, int(parent_h * 0.82), 560)`) and center over parent.
- **Lowered Safe `minimumSize` (`main_window.py`):**
  - Once responsive layouts are in place:
    - **GNOME Edition:** `minimumSize = (680, 500)` (down from `760×540`)
    - **WM Editions:** `minimumSize = (640, 480)` (down from `760×540`, ideal for half-screen tiles on `1280×800` / `1366×768` monitors!)

---

## 4. Resolution-Aware Launch Sizing & Centering Paradigm

### 4.1 Why Fixed `resize(960, 660)` Fails on `1280×800` VMs

On a freshly installed StratOS VM (QEMU/KVM VirtIO, SPICE, VirtualBox, VMware), the guest display typically defaults to **`1280×800`** before guest tools or display settings are adjusted:
- Subtracting the top bar (GNOME top panel ~32px or Waybar ~36px) leaves an **`availableGeometry` of `~1280×768`**.
- Subtracting window decorations / titlebar (`~36px`), launching at `960×660` yields an outer window of `~960×696`:
  - Occupies **75% of width** and **91% of usable height** (~68% of total desktop area!).
  - On **GNOME Mutter**, windows exceeding ~80% of the work area often trigger **automatic maximization**, destroying the calm "welcome card" aesthetic on first boot.
- Conversely, scaling blindly by a fixed percentage (e.g., 70% of screen) without upper clamps would create an absurdly stretched `1790×1000` window on a `2560×1440` monitor.

---

### 4.2 Recommended Paradigm: **Proportional Clamped Viewport ("Golden Frame")**

Implement a pure, unit-testable geometry calculator in **`src/core/window_geometry.py`**.

#### Core Principles
1. **Work in Logical Device-Independent Pixels (`QScreen.availableGeometry()`):**
   - Resolve the target screen via `QGuiApplication.screenAt(QCursor.pos())` → fallback `QGuiApplication.primaryScreen()`.
   - Use `screen.availableGeometry()` (not `geometry()`): it automatically excludes panels/docks (GNOME top bar, Waybar struts) and automatically accounts for **HiDPI & fractional display scaling** (e.g., a `2560×1600` laptop at `200%` scaling reports `1280×800` logical px and gets the exact same ergonomic sizing!).
2. **Proportional Target Occupancy with Hard Clamps & Aspect-Ratio Guardrail:**
   - Target occupancy aims for **~45–50% total screen area** on compact screens (`1280×800` / `1366×768`), leaving generous desktop breathing room around all four edges and staying safely below Mutter's ~80% auto-maximize threshold.
   - **Algorithm:**
     ```python
     # Edition profiles (logical pixels)
     # GNOME: slightly tighter floating tour card; WM: slightly wider for 4-step bar & Overview split
     WIDTH_RATIO  = 0.64                      # ~64% of available width
     HEIGHT_RATIO = 0.72                      # ~72% of available height (leaves room for titlebar + wallpaper)

     MIN_LAUNCH_W = 680 if is_gnome else 640
     MAX_LAUNCH_W = 980 if is_gnome else 1040
     MIN_LAUNCH_H = 500 if is_gnome else 480
     MAX_LAUNCH_H = 660 if is_gnome else 700

     # Safety ceiling: never exceed (avail - frame_margin) even on tiny 800x600 / 1024x600 displays
     max_safe_w = max(MIN_LAUNCH_W, avail.width() - 48)
     max_safe_h = max(MIN_LAUNCH_H, avail.height() - 72)  # accounts for ~36px titlebar + top/bottom air

     raw_w = round(avail.width() * WIDTH_RATIO)
     raw_h = round(avail.height() * HEIGHT_RATIO)

     w = max(MIN_LAUNCH_W, min(raw_w, MAX_LAUNCH_W, max_safe_w))
     h = max(MIN_LAUNCH_H, min(raw_h, MAX_LAUNCH_H, max_safe_h))

     # Aspect-ratio guardrail [1.30, 1.55] prevents thin ribbons on ultrawides or tall boxes on portrait screens
     MIN_ASPECT, MAX_ASPECT = 1.30, 1.55
     if w / h > MAX_ASPECT:
         w = max(MIN_LAUNCH_W, round(h * MAX_ASPECT))
     elif w / h < MIN_ASPECT:
         h = max(MIN_LAUNCH_H, round(w / MIN_ASPECT))
     ```

#### Resulting Launch Dimensions Across Real-World Screens

| Screen Resolution (Logical) | Usable `availableGeometry` (est.) | Computed Launch Size (GNOME / WM) | Screen Occupancy (W × H / Area) | Breakpoint Tier | Visual Feel |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`1024×768`** (Tiny VM) | `1024×736` | **`680×530`** / **`655×530`** | 66% × 72% (48% area) | `compact` + `short` | Crisp, zero overlap, clear desktop margin |
| **`1280×800`** (**Default StratOS VM**) | `1280×768` | **`820×554`** / **`820×554`** | **64% × 72% (46% area)** | `medium` + `short` | **Centered floating card; wallpaper & panel clearly visible; avoids Mutter auto-max** |
| **`1366×768`** (Budget Laptop) | `1366×736` | **`822×530`** / **`822×530`** | 60% × 72% (43% area) | `medium` + `short` | Balanced 1.55:1 proportion, plenty of margin |
| **`1920×1080`** (1080p Desktop) | `1920×1048` | **`980×660`** / **`1040×700`** | 51% × 63% (32% area) | `expanded` + `regular` | Classic generous welcome card |
| **`2560×1440`** (1440p) | `2560×1408` | **`980×660`** / **`1040×700`** | 38% × 47% (18% area) | `expanded` + `regular` | Capped cleanly; never bloated |
| **`3840×2160 @ 200%`** (4K HiDPI) | `1920×1048` (DIPs) | **`980×660`** / **`1040×700`** | 51% × 63% (32% area) | `expanded` + `regular` | Identical crispness to 1080p |
| **`3440×1440`** (Ultrawide 21:9) | `3440×1408` | **`980×660`** / **`1040×700`** | 28% × 47% (13% area) | `expanded` + `regular` | Focused center card; aspect ratio preserved |

---

### 4.3 Centering Strategy Across Wayland & X11 (Critical for StratOS Editions)

> [!IMPORTANT]
> **Wayland Protocol Constraint:** Under Wayland's `xdg-shell` specification, **clients cannot position their own top-level windows**—calling `QWidget.move(x, y)` is silently ignored by Wayland compositors (`Mutter`, `Hyprland`, `Niri`, `SwayFX`). Only the compositor decides placement, while the client controls **initial window size** (`resize(w, h)` before `show()`) and **desktop app ID** (`app_id`).

To guarantee centered, non-intrusive launching across **every** StratOS edition, implement a **Two-Layer Placement Paradigm**:

#### Layer 1 — In-App Qt Layer (`src/main.py` & `src/core/window_geometry.py`)
1. **Set a Deterministic Wayland `app_id` in [`src/main.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/main.py#L64-L66):**
   ```python
   app.setApplicationName("StratOS Maneki Neko")
   app.setOrganizationName("StratOS")
   app.setDesktopFileName("maneki-neko")  # Sets Wayland xdg_toplevel app_id = "maneki-neko"
   ```
   *(Must match the installed desktop entry `/usr/share/applications/maneki-neko.desktop` so Wayland compositors & docks resolve both the icon and window rules reliably.)*
2. **Apply Computed Size BEFORE `window.show()`:**
   - Call `apply_initial_window_geometry(self, is_gnome=self._is_gnome_carousel)` in `MainWindow.__init__()` so the very first Wayland `xdg_toplevel` configure uses the exact computed `(w, h)` (e.g., `820×554` on `1280×800`).
3. **One-Shot Centering for X11 / XWayland:**
   - Pre-position via `self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)` before `show()`.
   - In `MainWindow.showEvent()` (guarded by `self._initial_center_done = False`), if running on X11 (`QGuiApplication.platformName() == "xcb"`), re-center using `frameGeometry().moveCenter(avail.center())` so exact window-manager titlebar height is accounted for.
   - **Never fight the user:** Only run on initial startup; once shown, the user is free to drag, resize, tile, or maximize.
4. **Developer/QA Simulation Flag (`src/main.py`):**
   - Add an optional `--simulate-screen WxH` CLI flag (e.g., `python test_env/run_app_test.py --edition gnome --simulate-screen 1280x800`) that feeds a synthetic `QRect(0, 0, W, H - 32)` into `compute_initial_window_geometry()` so you can verify `1280×800` VM launch behavior directly on any host monitor!

#### Layer 2 — StratOS Compositor Window Rules (Shipped in Distro Dotfiles)
Because tiling compositors (`Hyprland`, `SwayFX`, `Niri`) tile new windows to 100% of the screen by default when Maneki Neko autostarts as the first window after login, ship **size-agnostic floating + center rules** targeting `maneki-neko`—leaving the exact resolution-aware dimensions to Maneki Neko itself:

- **Hyprland (`~/.config/hypr/hyprland.conf`):**
  ```ini
  # Float and center StratOS Welcome (Maneki Neko) at its own resolution-aware size
  windowrulev2 = float, class:^(maneki-neko)$
  windowrulev2 = center, class:^(maneki-neko)$
  ```
- **SwayFX (`~/.config/sway/config`):**
  ```ini
  for_window [app_id="maneki-neko"] floating enable, move position center
  ```
- **Niri (`~/.config/niri/config.kdl`):**
  ```kdl
  window-rule {
      match app-id="^maneki-neko$"
      open-floating true
  }
  ```
  *(Niri automatically centers floating windows on open.)*
- **GNOME (Mutter):**
  - No custom rule required! Staying at `820×554` on `1280×800` (~64% W × ~72% H) keeps the window well below Mutter's ~80% auto-maximize threshold, and Mutter centers new windows naturally when `org.gnome.mutter center-new-windows` is enabled (recommended default in StratOS GNOME schemas).

#### User-First Window Freedom (No `setFixedSize` Lock)
- **Never lock the window to a fixed size.** The resolution-aware geometry only establishes an ergonomic initial launch size.
- After launch, users retain 100% control via their DE or tiling WM shortcuts (e.g., toggle floating ↔ tiled, drag-resize to inspect `TerminalDrawer` build logs, half-screen split-tile, or maximize).
- Pairing **responsive compact breakpoints** (for narrow tiles / minimum sizes) with **`ContentClamp` (`980–1040px`)** (for full-screen tiled / maximized windows) guarantees the UI looks intentional in *every* state—even on custom user dotfiles without a float rule.

---

## 5. Phased Implementation Roadmap

### Phase 1 — Core Layout & Window Geometry Primitives
1. Create `src/ui/components/flow_layout.py` (`FlowLayout` with `hasHeightForWidth`).
2. Create `src/ui/responsive.py` (`ResponsiveState`, width/height breakpoint tiers, `ResponsivePixmapLabel`, `ElidingLabel`, `ContentClamp`).
3. Create `src/core/window_geometry.py` (`compute_initial_window_geometry`, `apply_initial_window_geometry`, `center_window_on_screen`).
4. Update [`src/main.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/main.py) to set `app.setDesktopFileName("maneki-neko")` and add `--simulate-screen WxH`.

### Phase 2 — Fix Confirmed Overlaps (`HeaderStepButton`, `PackagesPage`, `FooterBar`)
1. Fix `HeaderStepButton.minimumSizeHint()` and bold font metric measurement in [`src/ui/components/header_bar.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/header_bar.py), plus compact WM step pill padding.
2. Refactor [`src/ui/pages/packages_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/packages_page.py) `filter_frame` into the 3-row semantic layout (Title + Flatpak scope toggle; Expanding Search + Reset/Clear; `FlowLayout` Category Pills) with dynamic gutters.
3. Update [`src/ui/main_window.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/main_window.py) `FooterBar` to use `ElidingLabel` + 3-tier keybind hints, wire `resizeEvent()` breakpoint propagation, apply resolution-aware startup geometry, and lower `minimumSize` (`680×500` GNOME, `640×480` WM).

### Phase 3 — Full-App Responsive Hardening (Cards, Carousel, Slides, Overview, Drawer, Dialogs)
1. Upgrade `AdwActionRow`, `SourcePillBar`, and `DefaultAppRow` in [`src/ui/components/adw_card.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/adw_card.py) for compact reflow and bounded/elided combo boxes.
2. Make `AdwCarouselWidget` nav buttons & gutters responsive in [`src/ui/components/adw_carousel.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/adw_carousel.py).
3. Upgrade [`src/ui/pages/gnome_tour_slides.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/gnome_tour_slides.py) (`ResponsivePixmapLabel`, `setMaximumWidth(560)`, `FlowLayout` action pills, height-aware margins).
4. Upgrade [`src/ui/pages/overview_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/overview_page.py) (responsive `LeftToRight` ↔ `TopToBottom` reflow + `ResponsivePixmapLabel`).
5. Update [`src/ui/pages/setup_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/setup_page.py), [`src/ui/pages/welcome_page.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/pages/welcome_page.py), [`src/ui/components/terminal_drawer.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/components/terminal_drawer.py), and [`src/ui/dialogs/credits_dialog.py`](file:///home/aadi/stratos-maneki-neko-qt6/src/ui/dialogs/credits_dialog.py).
6. Audit [`assets/styles/layout_gnome.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_gnome.qss) and [`assets/styles/layout_wm.qss`](file:///home/aadi/stratos-maneki-neko-qt6/assets/styles/layout_wm.qss) for any fixed `min-height` / padding tweaks needed in `short` or `compact` states.

---

## 6. Verification & Automated Testing Plan

### 6.1 Automated Geometry & Zero-Overlap Tests (`test_env/test_responsive_layout.py`)
Run headless with `QT_QPA_PLATFORM=offscreen`:
1. **Launch Sizing Matrix Unit Tests:**
   - Assert `compute_initial_window_geometry()` outputs expected clamped dimensions and aspect ratio `[1.30, 1.55]` across `1024×768`, `1280×800`, `1366×768`, `1920×1080`, `2560×1440`, and `3440×1440` for both `gnome` and `wm` modes.
   - Verify on `1280×800` (`avail=1280×768`) that launch area is `< 52%` of total screen area and height is `< 75%` of `availableGeometry().height()`.
2. **Programmatic Sibling Overlap, Clipping & Clamp Assertions:**
   - Instantiate `MainWindow` in both `--edition gnome` and `--edition hyprland` modes across sizes `(640, 480)` (WM), `(680, 500)` (GNOME), `(760, 540)`, `(820, 554)`, `(960, 660)`, and `(1920, 1080)` (maximized / full-screen tiled).
   - Iterate through every page/slide (`Welcome`, `Overview` / Tour Slides 0–4, `Setup`, `Software`), force layout (`processEvents()`), and verify:
     - **No sibling overlap:** For every pair of visible sibling controls in `PackagesPage.filter_frame`, `HeaderBar`, `FooterBar`, and `AdwActionRow`, `rect_a.intersects(rect_b)` is `False`.
     - **No pill/button text crush:** Every visible `HeaderStepButton` satisfies `btn.width() >= btn.minimumSizeHint().width()`.
     - **No horizontal scroll overflow:** Every `QScrollArea` content widget satisfies `scroll.widget().width() <= scroll.viewport().width() + 2`.
     - **Centered `ContentClamp` when wide:** At `(1920, 1080)`, clamped page containers stay `≤ max_width` (`980px` GNOME / `1040px` WM) and remain horizontally centered within the viewport.

### 6.2 Interactive Visual Smoke Tests
```bash
# 1. Verify simulated 1280x800 VM launch in GNOME & Hyprland editions
python test_env/run_app_test.py --edition gnome --simulate-screen 1280x800
python test_env/run_app_test.py --edition hyprland --simulate-screen 1280x800

# 2. Resize manually down to minimum size (680x500 GNOME / 640x480 WM) and inspect:
#    - Software Installer: search bar, Reset/Clear, wrapped category pills, Flatpak switch, VLC 3-pill row
#    - Setup Page: Default Applications dropdowns with long app names, Bedrock strata rows
#    - Overview Page (WM): vertical reflow of preview card at < 860px
#    - GNOME Tour Slides 0–4: scaled artwork, wrapped body text, wrapped Slide 0 quick links
#    - TerminalDrawer: open during a dry-run install at minimum height and verify log view + progress bar fit cleanly
```
