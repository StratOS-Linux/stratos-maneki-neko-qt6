"""Page 1: Welcome & Quick Links screen for StratOS Maneki Neko."""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.autostart import is_autostart_enabled, set_autostart_enabled
from src.core.paths import resolve_asset
from src.core.theme_manager import ThemeManager
from src.ui.components.adw_card import AdwActionRow, AdwPreferencesGroup
from src.ui.responsive import ContentClamp, ResponsiveState


class WelcomePage(QtWidgets.QWidget):
    """Screen 1: Hero banner, community/documentation quick links, and autostart toggle."""

    openCreditsRequested = QtCore.pyqtSignal()
    nextStepRequested = QtCore.pyqtSignal()

    def __init__(
        self,
        theme_manager: ThemeManager,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_manager = theme_manager

        self._rows: list[AdwActionRow] = []
        self._logo_pixmap: QtGui.QPixmap | None = None
        self._logo_label: QtWidgets.QLabel | None = None
        self._logo_px: int = 84

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        content.setObjectName("ScrollContents")
        self._content_layout = QtWidgets.QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 20, 0, 22)
        self._content_layout.setSpacing(16)
        layout = self._content_layout

        # 1. Hero Header Card
        hero_row = QtWidgets.QHBoxLayout()
        hero_row.setSpacing(18)

        logo_path = resolve_asset("images:maneki_neko.png")
        if logo_path.is_file():
            pix = QtGui.QPixmap(str(logo_path))
            if not pix.isNull():
                self._logo_pixmap = pix
                self._logo_label = QtWidgets.QLabel(content)
                self._apply_logo_size(84)
                hero_row.addWidget(self._logo_label)

        hero_text_col = QtWidgets.QVBoxLayout()
        hero_text_col.setSpacing(6)

        env = self.theme_manager.env_info
        self.title_label = QtWidgets.QLabel("Welcome to StratOS Linux!", content)
        self.title_label.setObjectName("PageTitle")
        hero_text_col.addWidget(self.title_label)

        self.subtitle_label = QtWidgets.QLabel(
            f"Maneki Neko is your guided setup and software companion for the {env.edition_label}. "
            "Use the mouse or WASD / Arrow keys to explore features, configure strata, and install curated packages.",
            content,
        )
        self.subtitle_label.setObjectName("PageSubtitle")
        self.subtitle_label.setWordWrap(True)
        hero_text_col.addWidget(self.subtitle_label)

        hero_row.addLayout(hero_text_col, stretch=1)
        layout.addLayout(hero_row)

        # 2. Resources & Community Links Group
        links_group = AdwPreferencesGroup(
            title="Resources & Community",
            description="Official documentation, source repositories, and community support channels.",
            parent=content,
        )

        quick_links = [
            (
                "StratOS Documentation & Wiki",
                "Read the official StratOS user guide, Bedrock Linux strata workflow, and FAQ",
                "images:stratOS_logo.png",
                "https://stratos-linux.github.io/",
            ),
            (
                "StratOS GitHub Organization",
                "Browse source code, report issues, and contribute to StratOS packages",
                "images:GitHub-logo.png",
                "https://github.com/StratOS-Linux",
            ),
            (
                "Discord Community Server",
                "Chat with the StratOS development team and community members",
                "appicons:discord.png",
                "https://discord.gg/stratos",
            ),
            (
                "Mastodon Social",
                "Follow StratOS release announcements on the Fediverse",
                "appicons:mastodon.png",
                "https://fosstodon.org/@stratos",
            ),
        ]

        for title, subtitle, icon, url in quick_links:
            row = AdwActionRow(
                title=title,
                subtitle=subtitle,
                icon_path=icon,
                action_text="Open Link",
                parent=links_group,
            )
            row.activated.connect(
                lambda u=url: QtGui.QDesktopServices.openUrl(QtCore.QUrl(u))
            )
            links_group.add_row(row)
            self._rows.append(row)

        credits_row = AdwActionRow(
            title="About StratOS & Credits",
            subtitle="Meet the StratOS maintainers and upstream Bedrock Linux contributors",
            icon_path="images:BedrockLinux.png",
            action_text="View Credits",
            parent=links_group,
        )
        credits_row.activated.connect(self.openCreditsRequested.emit)
        links_group.add_row(credits_row)
        self._rows.append(credits_row)

        layout.addWidget(links_group)
        layout.addStretch(1)

        self.content_clamp = ContentClamp(
            child=content, max_width=ResponsiveState.content_max_width(False)
        )
        self.content_clamp.set_horizontal_margins(32, 0, 32, 0)
        self.scroll.setWidget(self.content_clamp)
        outer.addWidget(self.scroll)

    def _apply_logo_size(self, px: int) -> None:
        if self._logo_label is None or self._logo_pixmap is None:
            return
        self._logo_px = px
        self._logo_label.setPixmap(
            self._logo_pixmap.scaled(
                px,
                px,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
        )

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Adapt WelcomePage gutters, hero mascot scale, and row density."""
        horiz = state.gutter(is_gnome=False)
        self.content_clamp.set_horizontal_margins(horiz, 0, horiz, 0)
        vert = 12 if state.is_short else 20
        self._content_layout.setContentsMargins(0, vert, 0, vert + 4)

        target_logo = 64 if (state.is_compact or state.is_short) else 84
        if target_logo != self._logo_px:
            self._apply_logo_size(target_logo)

        for row in self._rows:
            row.set_responsive_state(state)

