"""GNOME Tour style centered hero & feature slides for the GNOME Edition carousel."""

from __future__ import annotations

from typing import Callable, Sequence

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset
from src.ui.components.flow_layout import FlowLayout
from src.ui.components.header_bar import HeaderStepButton
from src.ui.responsive import ResponsivePixmapLabel, ResponsiveState


class GnomeTourSlide(QtWidgets.QWidget):
    """Single full-canvas centered slide replicating GNOME Tour's visual hierarchy."""

    def __init__(
        self,
        title: str,
        body: str,
        image_path: str,
        image_size: tuple[int, int] = (420, 240),
        action_pills: Sequence[tuple[str, Callable[[], None]]] | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GnomeTourSlide")
        self._image_path = image_path
        self._image_size = image_size

        self._root = QtWidgets.QVBoxLayout(self)
        self._root.setContentsMargins(88, 20, 88, 28)
        self._root.setSpacing(0)

        self._root.addStretch(2)

        # 1. Centered Hero Illustration / Feature Artwork (scales smoothly without fixed-size clipping)
        self.image_label = ResponsivePixmapLabel(max_size=image_size, parent=self)
        self._load_artwork()
        self._root.addWidget(self.image_label)

        self._img_gap = QtWidgets.QSpacerItem(
            0, 22, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Fixed
        )
        self._root.addSpacerItem(self._img_gap)

        # 2. Bold Centered Title — spans full width (no layout-item AlignCenter clipping)
        self.title_label = QtWidgets.QLabel(title, self)
        self.title_label.setObjectName("TourSlideTitle")
        self.title_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignVCenter
        )
        self.title_label.setWordWrap(True)
        self.title_label.setMinimumHeight(44)
        self.title_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Minimum,
        )
        self._root.addWidget(self.title_label)

        self._root.addSpacing(8)

        # 3. Centered Subtitle / Body Caption (bounded to <=560px, shrinks cleanly on compact screens)
        body_row = QtWidgets.QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.addStretch(1)

        self.body_label = QtWidgets.QLabel(body, self)
        self.body_label.setObjectName("TourSlideBody")
        self.body_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop
        )
        self.body_label.setWordWrap(True)
        self.body_label.setMaximumWidth(560)
        self.body_label.setMinimumHeight(58)
        self.body_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.MinimumExpanding,
        )
        body_row.addWidget(self.body_label, stretch=100)
        body_row.addStretch(1)
        self._root.addLayout(body_row)

        # 4. Optional Subtle Quick-Action Pills (on Slide 0 Welcome Hero, wraps cleanly via FlowLayout)
        self._pills_gap: QtWidgets.QSpacerItem | None = None
        if action_pills:
            self._pills_gap = QtWidgets.QSpacerItem(
                0,
                14,
                QtWidgets.QSizePolicy.Policy.Minimum,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            self._root.addSpacerItem(self._pills_gap)
            pills_container = QtWidgets.QWidget(self)
            pills_layout = FlowLayout(
                pills_container,
                margin=4,
                h_spacing=10,
                v_spacing=8,
                alignment=QtCore.Qt.AlignmentFlag.AlignHCenter,
            )

            for label, callback in action_pills:
                btn = HeaderStepButton(label, pills_container, compact=True)
                btn.setCheckable(False)
                btn.clicked.connect(lambda _checked=False, cb=callback: cb())
                pills_layout.addWidget(btn)

            self._root.addWidget(pills_container)

        self._root.addStretch(3)

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Adapt slide gutters, vertical spacing, and artwork bounds to window dimensions."""
        horiz = 56 if state.is_compact else (68 if state.is_medium else 88)
        top_m = 10 if state.is_short else 20
        bot_m = 14 if state.is_short else 28
        self._root.setContentsMargins(horiz, top_m, horiz, bot_m)

        gap_h = 12 if state.is_short else 22
        self._img_gap.changeSize(
            0, gap_h, QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Fixed
        )
        if self._pills_gap is not None:
            self._pills_gap.changeSize(
                0,
                8 if state.is_short else 14,
                QtWidgets.QSizePolicy.Policy.Minimum,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )

        orig_w, orig_h = self._image_size
        max_w = min(orig_w, max(160, state.width - 2 * horiz - 16))
        max_h = min(orig_h, 165 if state.is_short else orig_h)
        self.image_label.set_max_size(max_w, max_h)
        self._root.invalidate()

    def _load_artwork(self) -> None:
        self.image_label.set_image_path(self._image_path)


def build_gnome_tour_slides(
    open_credits_callback: Callable[[], None],
    parent: QtWidgets.QWidget | None = None,
) -> list[GnomeTourSlide]:
    """Create the 5 introductory & feature tour slides for the GNOME Edition carousel."""

    def _open_url(url: str) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    welcome_links: list[tuple[str, Callable[[], None]]] = [
        ("Documentation", lambda: _open_url("https://stratos-linux.github.io/")),
        ("GitHub", lambda: _open_url("https://github.com/StratOS-Linux")),
        ("Discord", lambda: _open_url("https://discord.gg/stratos")),
        ("Credits", open_credits_callback),
    ]

    slides_spec = [
        {
            "title": "Welcome to StratOS Linux",
            "body": (
                "Learn about the key features in StratOS Linux (GNOME Edition), "
                "configure your system strata, and install curated applications."
            ),
            "image": "images:maneki_neko.png",
            "size": (200, 200),
            "links": welcome_links,
        },
        {
            "title": "Multi-Strata Architecture",
            "body": (
                "StratOS is powered by Bedrock Linux, allowing you to combine Arch Linux, "
                "Fedora, and Ubuntu packages seamlessly on one system without containers."
            ),
            "image": "images:both apt and pacman.png",
            "size": (430, 240),
            "links": None,
        },
        {
            "title": "Fetch Strata on Demand",
            "body": (
                "Need a package only available in Ubuntu or Fedora? Fetch its distribution "
                "stratum in a single click and run apt, dnf, and pacman side by side."
            ),
            "image": "images:package manager.png",
            "size": (430, 240),
            "links": None,
        },
        {
            "title": "Cohesive Desktop Experience",
            "body": (
                "Designed for a distraction-free workflow, automatically syncing with your "
                "GNOME Shell typography and system-wide qt6ct color palette."
            ),
            "image": "images:desktop setup.png",
            "size": (430, 240),
            "links": None,
        },
        {
            "title": "Ready for Development",
            "body": (
                "Jump straight into coding with StratVIM and Stratmacs—curated Neovim and "
                "Emacs environments with built-in LSP and syntax highlighting."
            ),
            "image": "images:neovim config.png",
            "size": (430, 240),
            "links": None,
        },
    ]

    slides: list[GnomeTourSlide] = []
    for spec in slides_spec:
        slide = GnomeTourSlide(
            title=spec["title"],  # type: ignore[arg-type]
            body=spec["body"],  # type: ignore[arg-type]
            image_path=spec["image"],  # type: ignore[arg-type]
            image_size=spec["size"],  # type: ignore[arg-type]
            action_pills=spec["links"],  # type: ignore[arg-type]
            parent=parent,
        )
        slides.append(slide)
    return slides
