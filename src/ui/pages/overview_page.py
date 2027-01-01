"""Page 2: StratOS Architecture & Features Overview screen."""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset
from src.ui.components.adw_card import AdwActionRow, AdwPreferencesGroup
from src.ui.responsive import ContentClamp, ResponsivePixmapLabel, ResponsiveState

FEATURE_SLIDES: list[dict[str, str]] = [
    {
        "id": "strata",
        "title": "Bedrock Linux Multi-Strata Architecture",
        "subtitle": "Combine Arch Linux, Fedora, and Ubuntu packages seamlessly on one system",
        "details": (
            "StratOS is built on top of Bedrock Linux, allowing you to run tools and packages "
            "from multiple Linux distributions side by side without containers or virtual machines. "
            "Use pacman, apt, and dnf natively on the same filesystem."
        ),
        "image": "images:both apt and pacman.png",
        "icon": "images:BedrockLinux.png",
    },
    {
        "id": "pkg_managers",
        "title": "Unified Package & Stratum Tooling",
        "subtitle": "Fetch new distribution strata on demand with brl and Grab",
        "details": (
            "Need a package only packaged for Ubuntu or Fedora while running an Arch base? "
            "Fetch the stratum in one click on the System Setup screen and run its package "
            "manager transparently."
        ),
        "image": "images:package manager.png",
        "icon": "images:ubuntuFedoraArch.png",
    },
    {
        "id": "desktop",
        "title": "Tailored GNOME & Tiling Window Manager Editions",
        "subtitle": "First-class support for GNOME, Hyprland, Niri, and SwayFX",
        "details": (
            "Whether you prefer a cohesive Libadwaita GNOME workflow or a keyboard-driven "
            "Wayland tiling compositor (Hyprland, Niri, SwayFX) with unified qt6ct theming, "
            "StratOS adapts to your workflow out of the box."
        ),
        "image": "images:desktop setup.png",
        "icon": "images:desktop.png",
    },
    {
        "id": "editors",
        "title": "StratVIM & Stratmacs Developer Environments",
        "subtitle": "Pre-configured Neovim and Doom/Stratmacs distributions ready to install",
        "details": (
            "Get started coding immediately with StratVIM or Stratmacs—curated editor configurations "
            "featuring LSP support, treesitter syntax highlighting, and cohesive color schemes."
        ),
        "image": "images:neovim config.png",
        "icon": "appicons:stratvim.png",
    },
    {
        "id": "cli_tools",
        "title": "StratOS Custom CLI Utilities",
        "subtitle": "Includes lugfetch, rock, and curated helper scripts",
        "details": (
            "StratOS ships with fast, ergonomic CLI utilities for system inspection, "
            "mirror ranking, and stratum management."
        ),
        "image": "images:lugfetch.png",
        "icon": "images:stratOS_logo.png",
    },
]


class OverviewPage(QtWidgets.QWidget):
    """Screen 2: Interactive feature deck with live preview card (replaces 5 nested subpages)."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._stacked_split: bool = False

        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        content.setObjectName("ScrollContents")
        self._content_layout = QtWidgets.QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 18, 0, 22)
        self._content_layout.setSpacing(14)

        # Top Header
        title = QtWidgets.QLabel("Discover StratOS Features", content)
        title.setObjectName("PageTitle")
        self._content_layout.addWidget(title)

        subtitle = QtWidgets.QLabel(
            "Select or focus any feature card below (using W/S, ↑/↓, or mouse click) to inspect how StratOS works.",
            content,
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        self._content_layout.addWidget(subtitle)

        # Responsive split view: LeftToRight (>=860px) or TopToBottom (<860px, preview on top)
        self.split_layout = QtWidgets.QBoxLayout(
            QtWidgets.QBoxLayout.Direction.LeftToRight
        )
        self.split_layout.setSpacing(16)

        # Feature rows column
        self.features_group = AdwPreferencesGroup(
            title="Key Highlights",
            parent=content,
        )
        self._rows: list[AdwActionRow] = []
        for idx, feat in enumerate(FEATURE_SLIDES):
            row = AdwActionRow(
                title=feat["title"],
                subtitle=feat["subtitle"],
                icon_path=feat["icon"],
                action_text="Preview",
                row_id=feat["id"],
                parent=self.features_group,
            )
            row.activated.connect(lambda i=idx: self.select_feature(i))
            row.installEventFilter(self)
            self.features_group.add_row(row)
            self._rows.append(row)

        self.split_layout.addWidget(self.features_group, stretch=5)

        # Live Preview Card
        self.preview_card = QtWidgets.QFrame(content)
        self.preview_card.setObjectName("AdwActionRow")
        preview_layout = QtWidgets.QVBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(16, 16, 16, 16)
        preview_layout.setSpacing(10)

        self.preview_image = ResponsivePixmapLabel(
            max_size=(360, 220), parent=self.preview_card
        )
        self.preview_image.setMinimumHeight(140)
        preview_layout.addWidget(self.preview_image)

        self.preview_title = QtWidgets.QLabel(self.preview_card)
        self.preview_title.setObjectName("GroupTitle")
        self.preview_title.setWordWrap(True)
        preview_layout.addWidget(self.preview_title)

        self.preview_details = QtWidgets.QLabel(self.preview_card)
        self.preview_details.setObjectName("RowSubtitle")
        self.preview_details.setWordWrap(True)
        preview_layout.addWidget(self.preview_details)

        preview_layout.addStretch(1)
        self.split_layout.addWidget(self.preview_card, stretch=4)

        self._content_layout.addLayout(self.split_layout)
        self._content_layout.addStretch(1)

        self.content_clamp = ContentClamp(
            child=content, max_width=ResponsiveState.content_max_width(False)
        )
        self.content_clamp.set_horizontal_margins(32, 0, 32, 0)
        self.scroll.setWidget(self.content_clamp)
        outer.addWidget(self.scroll)

        self.select_feature(0)

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Reflow feature deck + preview card vertically below 860px and adapt margins."""
        gutter = state.gutter(is_gnome=False)
        self.content_clamp.set_horizontal_margins(gutter, 0, gutter, 0)
        vert = 12 if state.is_short else 18
        self._content_layout.setContentsMargins(0, vert, 0, vert + 4)

        should_stack = state.width < 860
        if should_stack != self._stacked_split:
            self._stacked_split = should_stack
            self.split_layout.removeWidget(self.features_group)
            self.split_layout.removeWidget(self.preview_card)
            if should_stack:
                self.split_layout.setDirection(
                    QtWidgets.QBoxLayout.Direction.TopToBottom
                )
                self.split_layout.addWidget(self.preview_card, stretch=0)
                self.split_layout.addWidget(self.features_group, stretch=0)
            else:
                self.split_layout.setDirection(
                    QtWidgets.QBoxLayout.Direction.LeftToRight
                )
                self.split_layout.addWidget(self.features_group, stretch=5)
                self.split_layout.addWidget(self.preview_card, stretch=4)

        if should_stack:
            img_w = min(420, max(220, state.width - 2 * gutter - 48))
            img_h = 155 if state.is_short else 185
            self.preview_image.setMinimumHeight(min(130, img_h))
            self.preview_image.set_max_size(img_w, img_h)
        else:
            self.preview_image.setMinimumHeight(180)
            self.preview_image.set_max_size(360, 220)

        for row in self._rows:
            row.set_responsive_state(state)

    def eventFilter(
        self, obj: QtCore.QObject | None, event: QtCore.QEvent | None
    ) -> bool:
        if (
            event is not None
            and event.type() == QtCore.QEvent.Type.FocusIn
            and isinstance(obj, AdwActionRow)
            and obj in self._rows
        ):
            self.select_feature(self._rows.index(obj))
        return super().eventFilter(obj, event)

    def select_feature(self, index: int) -> None:
        if not (0 <= index < len(FEATURE_SLIDES)):
            return
        feat = FEATURE_SLIDES[index]
        self.preview_title.setText(feat["title"])
        self.preview_details.setText(feat["details"])
        self.preview_image.set_image_path(feat["image"], fallback_text=feat["title"])

