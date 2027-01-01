"""Page 3: System Setup, Strata Management, Default Apps & Customization screen."""

from __future__ import annotations

from pathlib import Path
import shutil

from PyQt6 import QtWidgets

from src.core.defaults_manager import DEFAULT_APP_CATEGORIES, DefaultsManager
from src.core.flatpak_repos import (
    FlatpakRemoteSpec,
    build_add_remotes_task,
    get_missing_remotes,
    is_flatpak_available,
    load_flatpak_remotes,
)
from src.core.paths import load_user_settings
from src.core.runner import TaskCommand, TaskRunner
from src.core.theme_manager import ThemeManager
from src.ui.components.adw_card import AdwActionRow, AdwPreferencesGroup, DefaultAppRow
from src.ui.responsive import ContentClamp, ResponsiveState


class SetupPage(QtWidgets.QWidget):
    """Screen 3: System maintenance, Bedrock Linux strata management, Default Apps, and desktop tools."""

    def __init__(
        self,
        theme_manager: ThemeManager,
        runner: TaskRunner,
        defaults_manager: DefaultsManager | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_manager = theme_manager
        self.runner = runner
        self.defaults_manager = defaults_manager or DefaultsManager(
            dry_run=self.runner.dry_run
        )
        self.default_app_rows: dict[str, DefaultAppRow] = {}
        self._action_rows: list[AdwActionRow] = []
        self._is_gnome = self.theme_manager.env_info.ui_mode == "gnome"
        self._flatpak_remotes: list[FlatpakRemoteSpec] = load_flatpak_remotes()
        self._missing_flatpak_remotes: list[FlatpakRemoteSpec] = []
        self._flatpak_system_wide: bool = bool(
            load_user_settings().get("install_flatpaks_system_wide", True)
        )

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        content = QtWidgets.QWidget()
        content.setObjectName("ScrollContents")
        self._content_layout = QtWidgets.QVBoxLayout(content)
        self._content_layout.setContentsMargins(0, 18, 0, 22)
        self._content_layout.setSpacing(16)
        layout = self._content_layout
        horiz_pad = 78 if self._is_gnome else 32

        # Page Header
        title = QtWidgets.QLabel("System Setup & Strata Management", content)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        subtitle = QtWidgets.QLabel(
            "Run initial system updates, fetch or remove Bedrock Linux distribution strata, "
            "and configure your default applications and desktop preferences.",
            content,
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # 1. System Maintenance Group
        maint_group = AdwPreferencesGroup(
            title="System Maintenance & Utilities",
            description="Keep your base packages and Pacman mirrors up to date.",
            parent=content,
        )

        update_row = AdwActionRow(
            title="Update System & Refresh Mirrors",
            subtitle="Synchronize Pacman databases and upgrade installed packages (pacman -Syu)",
            icon_path="images:stratOS_logo.png",
            action_text="Update Now",
            parent=maint_group,
        )
        update_row.activated.connect(self._run_system_update)
        maint_group.add_row(update_row)
        self._action_rows.append(update_row)

        self.flatpak_repos_row = AdwActionRow(
            title="Flatpak Repositories",
            subtitle="Configure Flathub and curated Flatpak repositories",
            icon_path="images:flatpak.png",
            action_text="Add Flathub",
            parent=maint_group,
        )
        self.flatpak_repos_row.activated.connect(self._run_add_flatpak_repos)
        maint_group.add_row(self.flatpak_repos_row)
        self._action_rows.append(self.flatpak_repos_row)
        self.refresh_flatpak_repo_status()

        layout.addWidget(maint_group)

        # 2. Bedrock Linux Strata Management Group
        strata_group = AdwPreferencesGroup(
            title="Bedrock Linux Strata (brl fetch)",
            description="Fetch additional distribution strata to access apt (Ubuntu), dnf (Fedora), or pacman (Arch).",
            parent=content,
        )

        for distro_id, distro_name, desc in [
            (
                "arch",
                "Arch Linux Stratum",
                "Rolling-release stratum providing pacman and AUR compatibility",
            ),
            (
                "fedora",
                "Fedora Linux Stratum",
                "RPM/DNF stratum for Fedora packages and COPR repositories",
            ),
            (
                "ubuntu",
                "Ubuntu Linux Stratum",
                "Debian/Ubuntu APT stratum for .deb packages and PPAs",
            ),
        ]:
            s_row = AdwActionRow(
                title=f"Manage {distro_name}",
                subtitle=desc,
                icon_path="images:BedrockLinux.png",
                sources=["fetch", "remove"],
                default_source="fetch",
                action_text="Execute",
                parent=strata_group,
            )
            if s_row.source_pill_bar is not None:
                for src_key, btn in s_row.source_pill_bar._buttons.items():
                    btn.setText("Fetch" if src_key == "fetch" else "Remove")
            s_row.activated.connect(
                lambda r=s_row, d=distro_id, n=distro_name: self._run_stratum_action(
                    d, n, r.selected_source() or "fetch"
                )
            )
            strata_group.add_row(s_row)
            self._action_rows.append(s_row)

        layout.addWidget(strata_group)

        # 3. Default Applications Group (Browser, Editor, PDF, Document, Spreadsheet, Presentation, Image, Media)
        defaults_group = AdwPreferencesGroup(
            title="Default Applications",
            description=(
                "Select your preferred Web Browser, Text & Code Editor, PDF Viewer, "
                "Document, Spreadsheet, Presentation, Image Viewer, and Media Player."
            ),
            parent=content,
        )

        for spec in DEFAULT_APP_CATEGORIES:
            app_row = DefaultAppRow(
                spec=spec,
                defaults_manager=self.defaults_manager,
                parent=defaults_group,
            )
            defaults_group.add_row(app_row)
            self.default_app_rows[spec.id] = app_row

        layout.addWidget(defaults_group)

        # 4. Desktop & Theme Configuration Group
        desktop_group = AdwPreferencesGroup(
            title="Desktop & Appearance Configuration",
            description="Configure system-wide Qt6 theming and desktop shell preferences.",
            parent=content,
        )

        qt6ct_row = AdwActionRow(
            title="Open qt6ct Configuration Tool",
            subtitle="Customize your system-wide Qt6 color palette and widget style",
            icon_path="images:desktop.png",
            action_text="Launch qt6ct",
            parent=desktop_group,
        )
        qt6ct_row.activated.connect(self._run_open_qt6ct)
        desktop_group.add_row(qt6ct_row)
        self._action_rows.append(qt6ct_row)

        if self._is_gnome:
            tweaks_row = AdwActionRow(
                title="Open GNOME Tweaks",
                subtitle="Change GNOME Shell fonts and GNOME Shell appearance",
                icon_path="images:desktop.png",
                action_text="Open Tweaks",
                parent=desktop_group,
            )
            tweaks_row.activated.connect(self._run_open_gnome_tweaks)
            desktop_group.add_row(tweaks_row)
            self._action_rows.append(tweaks_row)
        else:
            wm_cfg_title, wm_cfg_path = self._resolve_wm_config_info()
            wm_cfg_row = AdwActionRow(
                title=wm_cfg_title,
                subtitle=f"Open {wm_cfg_path} in your default text editor",
                icon_path="images:desktop.png",
                action_text="Edit Config",
                parent=desktop_group,
            )
            wm_cfg_row.activated.connect(
                lambda p=wm_cfg_path: self._run_edit_wm_config(p)
            )
            desktop_group.add_row(wm_cfg_row)
            self._action_rows.append(wm_cfg_row)

            nwg_row = AdwActionRow(
                title="Open GTK Theme Settings (nwg-look)",
                subtitle="Configure GTK3/GTK4 themes, icons, and cursors for Wayland window managers",
                icon_path="images:desktop.png",
                action_text="Launch nwg-look",
                parent=desktop_group,
            )
            nwg_row.activated.connect(self._run_open_nwg_look)
            desktop_group.add_row(nwg_row)
            self._action_rows.append(nwg_row)

        layout.addWidget(desktop_group)
        layout.addStretch(1)

        self.content_clamp = ContentClamp(
            child=content, max_width=ResponsiveState.content_max_width(self._is_gnome)
        )
        self.content_clamp.set_horizontal_margins(horiz_pad, 0, horiz_pad, 0)
        self.scroll.setWidget(self.content_clamp)
        outer.addWidget(self.scroll)

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Adapt SetupPage gutters, vertical padding, and row compact reflow."""
        horiz = state.gutter(self._is_gnome)
        self.content_clamp.set_horizontal_margins(horiz, 0, horiz, 0)
        vert = 12 if state.is_short else 18
        self._content_layout.setContentsMargins(0, vert, 0, vert + 4)

        for row in self._action_rows:
            row.set_responsive_state(state)
        for app_row in self.default_app_rows.values():
            app_row.set_responsive_state(state)

    def refresh_default_apps(self) -> None:
        """Rescan `.desktop` directories and refresh all DefaultAppRow selectors."""
        self.defaults_manager.scan_applications(force=True)
        for row in self.default_app_rows.values():
            row.refresh_candidates()

    def refresh_flatpak_repo_status(
        self,
        system_wide: bool | None = None,
        configured_override: set[str] | None = None,
    ) -> list[FlatpakRemoteSpec]:
        """Update the Flatpak Repositories row based on `data/flatpak_repos.json` and active scope."""
        if system_wide is not None:
            self._flatpak_system_wide = system_wide

        scope_flag = "--system" if self._flatpak_system_wide else "--user"
        btn = self.flatpak_repos_row.action_button

        if configured_override is None and not is_flatpak_available() and not self.runner.dry_run:
            self._missing_flatpak_remotes = []
            self.flatpak_repos_row.set_subtitle(
                "Flatpak is not installed on this system"
            )
            if btn is not None:
                btn.setText("Unavailable")
                btn.setEnabled(False)
            return []

        missing = get_missing_remotes(
            self._flatpak_remotes,
            system_wide=self._flatpak_system_wide,
            configured_override=configured_override,
        )
        self._missing_flatpak_remotes = missing

        if not missing:
            configured_names = ", ".join(
                r.name for r in self._flatpak_remotes if r.enabled_by_default
            ) or "Flathub"
            self.flatpak_repos_row.set_subtitle(
                f"Configured ({scope_flag}): {configured_names}"
            )
            if btn is not None:
                btn.setText("Configured")
                btn.setEnabled(False)
            return []

        missing_names = ", ".join(r.name for r in missing)
        self.flatpak_repos_row.set_subtitle(
            f"Missing ({scope_flag}): {missing_names}"
        )
        if btn is not None:
            btn.setText(
                f"Add {missing[0].name}"
                if len(missing) == 1
                else f"Add Repos ({len(missing)})"
            )
            btn.setEnabled(True)
        return missing

    def _run_add_flatpak_repos(self) -> None:
        task = build_add_remotes_task(
            self._missing_flatpak_remotes,
            system_wide=self._flatpak_system_wide,
        )
        if task is not None:
            self._enqueue_and_start(task)

    def _resolve_wm_config_info(self) -> tuple[str, str]:
        edition = self.theme_manager.env_info.edition.lower()
        if edition == "niri":
            return ("Edit Niri Window Manager Config", "~/.config/niri/config.kdl")
        if edition in ("sway", "swayfx"):
            return ("Edit Sway / SwayFX Window Manager Config", "~/.config/sway/config")
        return ("Edit Hyprland Window Manager Config", "~/.config/hypr/hyprland.conf")

    def _enqueue_and_start(self, task: TaskCommand) -> None:
        self.runner.enqueue(task)
        self.runner.start()

    def _run_system_update(self) -> None:
        self._enqueue_and_start(
            TaskCommand(
                title="Update System & Refresh Mirrors (pacman -Syu)",
                program="pacman",
                args=["-Syu", "--noconfirm"],
                requires_root=True,
            )
        )

    def _run_stratum_action(
        self, distro_id: str, distro_name: str, action: str
    ) -> None:
        if action == "remove":
            self._enqueue_and_start(
                TaskCommand(
                    title=f"Remove {distro_name} (brl remove {distro_id})",
                    program="brl",
                    args=["remove", "-d", distro_id],
                    requires_root=True,
                )
            )
        else:
            self._enqueue_and_start(
                TaskCommand(
                    title=f"Fetch {distro_name} (brl fetch {distro_id})",
                    program="brl",
                    args=["fetch", distro_id],
                    requires_root=True,
                )
            )

    def _run_open_qt6ct(self) -> None:
        self._enqueue_and_start(
            TaskCommand(
                title="Launch qt6ct Configuration Tool",
                program="qt6ct",
                args=[],
                requires_root=False,
            )
        )

    def _run_open_gnome_tweaks(self) -> None:
        tweaks_path = shutil.which("gnome-tweaks") or "/usr/bin/gnome-tweaks"
        system_python = "/usr/bin/python3"
        # `/usr/bin/gnome-tweaks` is a Python script (`#!/usr/bin/env python3`) requiring
        # system PyGObject (`gi`/`gtweak`); invoke with `/usr/bin/python3` when available
        # so pyenv/venv/conda shims never hijack it.
        if Path(system_python).is_file() and Path(tweaks_path).is_file():
            program = system_python
            args = [tweaks_path]
        else:
            program = tweaks_path
            args = []
        self._enqueue_and_start(
            TaskCommand(
                title="Launch GNOME Tweaks",
                program=program,
                args=args,
                requires_root=False,
            )
        )

    def _run_edit_wm_config(self, config_path: str) -> None:
        expanded = str(Path(config_path).expanduser())
        self._enqueue_and_start(
            TaskCommand(
                title=f"Edit Window Manager Config ({config_path})",
                program="xdg-open",
                args=[expanded],
                requires_root=False,
            )
        )

    def _run_open_nwg_look(self) -> None:
        self._enqueue_and_start(
            TaskCommand(
                title="Launch GTK Theme Settings (nwg-look)",
                program="nwg-look",
                args=[],
                requires_root=False,
            )
        )
