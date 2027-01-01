"""Page 4: Data-Driven Software Installer screen powered by data/packages.json."""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.flatpak_repos import (
    FlatpakRemoteSpec,
    build_add_remotes_task,
    get_missing_remotes,
    is_flatpak_available,
    load_flatpak_remotes,
)
from src.core.paths import (
    load_json_data,
    load_user_settings,
    resolve_asset,
    save_user_settings,
    update_user_setting,
)
from src.core.runner import TaskRunner
from src.ui.components.adw_card import AdwActionRow, AdwPreferencesGroup
from src.ui.components.flow_layout import FlowLayout
from src.ui.components.header_bar import HeaderStepButton
from src.ui.components.toggle_switch import ToggleSwitch
from src.ui.responsive import ContentClamp, ElidingLabel, ResponsiveState


class PackagesPage(QtWidgets.QWidget):
    """Screen 4: Curated software browser with search filter, category tabs, Flatpak scope toggle, and inline source pills."""

    selectionCountChanged = QtCore.pyqtSignal(int)

    def __init__(
        self,
        runner: TaskRunner,
        parent: QtWidgets.QWidget | None = None,
        *,
        carousel_mode: bool = False,
        on_install_requested=None,
    ) -> None:
        super().__init__(parent)
        self.runner = runner
        self._carousel_mode = carousel_mode
        self._on_install_requested = on_install_requested
        self._catalog = load_json_data("packages.json")
        self._settings = load_user_settings()
        self._saved_sources: dict[str, str] = dict(
            self._settings.get("package_source_preferences", {})
        )
        self._install_flatpaks_system_wide: bool = bool(
            self._settings.get("install_flatpaks_system_wide", True)
        )

        self._rows_by_id: dict[str, AdwActionRow] = {}
        self._pkg_meta_by_id: dict[str, dict] = {}
        self._groups_by_cat: dict[str, AdwPreferencesGroup] = {}
        self._cat_buttons: dict[str, HeaderStepButton] = {}
        self._active_category: str = "all"
        self._flatpak_remotes: list[FlatpakRemoteSpec] = load_flatpak_remotes()
        self._missing_flatpak_remotes: list[FlatpakRemoteSpec] = []

        horiz_pad = 78 if self._carousel_mode else 32
        max_content_w = ResponsiveState.content_max_width(self._carousel_mode)

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top Filter Bar (3 clean semantic rows inside ContentClamp so nothing overlaps at any width)
        self.filter_frame = QtWidgets.QWidget(self)
        self.filter_layout = QtWidgets.QVBoxLayout(self.filter_frame)
        self.filter_layout.setContentsMargins(0, 14, 0, 8)
        self.filter_layout.setSpacing(8)

        # Row 1: Title + Flatpaks System-Wide Toggle
        header_row = QtWidgets.QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(10)

        self.title_label = QtWidgets.QLabel("Curated Software Installer", self.filter_frame)
        self.title_label.setObjectName("PageTitle")
        self.title_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        header_row.addWidget(self.title_label, stretch=1)

        self.flatpak_lbl = QtWidgets.QLabel("Flatpaks System-Wide:", self.filter_frame)
        self.flatpak_lbl.setObjectName("RowTitle")
        self.flatpak_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.flatpak_lbl.setToolTip(
            "When enabled, Flatpak apps are installed system-wide (--system) instead of per-user (--user)"
        )
        header_row.addWidget(self.flatpak_lbl)

        self.flatpak_scope_switch = ToggleSwitch(
            parent=self.filter_frame,
            checked=self._install_flatpaks_system_wide,
        )
        self.flatpak_scope_switch.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.flatpak_scope_switch.setToolTip(
            "Toggle between --system (ON) and --user (OFF) for Flatpak package installations"
        )
        self.flatpak_scope_switch.toggled.connect(self._on_flatpak_scope_toggled)
        header_row.addWidget(self.flatpak_scope_switch)

        self.filter_layout.addLayout(header_row)

        # Row 2: Expanding Search Field + Reset Defaults + Clear All
        search_row = QtWidgets.QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(8)

        self.search_entry = QtWidgets.QLineEdit(self.filter_frame)
        self.search_entry.setPlaceholderText(
            "Search applications (e.g. Firefox, VSCodium, StratVIM)..."
        )
        self.search_entry.setMinimumWidth(140)
        self.search_entry.setClearButtonEnabled(True)
        self.search_entry.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.search_entry.textChanged.connect(self._apply_filters)
        search_row.addWidget(self.search_entry, stretch=1)

        self.defaults_btn = QtWidgets.QPushButton("Reset Defaults", self.filter_frame)
        self.defaults_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.defaults_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.defaults_btn.clicked.connect(self.reset_to_defaults)
        search_row.addWidget(self.defaults_btn)

        self.clear_btn = QtWidgets.QPushButton("Clear All", self.filter_frame)
        self.clear_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.clear_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.clear_btn.clicked.connect(self.clear_all_selections)
        search_row.addWidget(self.clear_btn)

        self.filter_layout.addLayout(search_row)

        # Row 3: Wrapping Category Pill Strip (FlowLayout — 1 row when wide, 2 rows when narrow)
        self.cat_container = QtWidgets.QWidget(self.filter_frame)
        self.cat_flow = FlowLayout(self.cat_container, margin=0, h_spacing=6, v_spacing=6)

        all_btn = self._create_category_pill("all", "All", self.cat_container)
        all_btn.setChecked(True)
        self.cat_flow.addWidget(all_btn)

        for cat in self._catalog.get("categories", []):
            cat_id = cat["id"]
            cat_label = cat.get("label") or cat.get("title") or cat_id
            btn = self._create_category_pill(cat_id, cat_label, self.cat_container)
            self.cat_flow.addWidget(btn)

        self.filter_layout.addWidget(self.cat_container)

        # Row 4 (Contextual): Flatpak Repository Setup Bar (only shown if a repo in flatpak_repos.json is missing)
        self.flatpak_repo_bar = QtWidgets.QFrame(self.filter_frame)
        self.flatpak_repo_bar.setObjectName("AdwActionRow")
        repo_bar_layout = QtWidgets.QHBoxLayout(self.flatpak_repo_bar)
        repo_bar_layout.setContentsMargins(10, 6, 10, 6)
        repo_bar_layout.setSpacing(10)

        fp_icon_path = resolve_asset("images:flatpak.png")
        if fp_icon_path.is_file():
            fp_pix = QtGui.QPixmap(str(fp_icon_path))
            if not fp_pix.isNull():
                fp_icon_lbl = QtWidgets.QLabel(self.flatpak_repo_bar)
                fp_icon_lbl.setFixedSize(18, 18)
                fp_icon_lbl.setPixmap(
                    fp_pix.scaled(
                        18,
                        18,
                        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                        QtCore.Qt.TransformationMode.SmoothTransformation,
                    )
                )
                repo_bar_layout.addWidget(fp_icon_lbl)

        self.flatpak_repo_label = ElidingLabel("", self.flatpak_repo_bar)
        self.flatpak_repo_label.setObjectName("RowSubtitle")
        repo_bar_layout.addWidget(self.flatpak_repo_label, stretch=1)

        self.add_flatpak_repo_btn = QtWidgets.QPushButton(
            "Add Flathub", self.flatpak_repo_bar
        )
        self.add_flatpak_repo_btn.setObjectName("ConsoleToolButton")
        self.add_flatpak_repo_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.add_flatpak_repo_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.add_flatpak_repo_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.add_flatpak_repo_btn.clicked.connect(self.add_missing_flatpak_repos)
        repo_bar_layout.addWidget(self.add_flatpak_repo_btn)

        self.flatpak_repo_bar.hide()
        self.filter_layout.addWidget(self.flatpak_repo_bar)

        self.filter_clamp = ContentClamp(
            child=self.filter_frame, max_width=max_content_w, parent=self
        )
        self.filter_clamp.set_horizontal_margins(horiz_pad, 0, horiz_pad, 0)
        outer.addWidget(self.filter_clamp)

        # Scrollable Package Groups (centered inside ContentClamp, scrollbar stays on outer edge)
        self.scroll = QtWidgets.QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll_content = QtWidgets.QWidget()
        self.scroll_content.setObjectName("ScrollContents")
        self.scroll_layout = QtWidgets.QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(0, 6, 0, 20)
        self.scroll_layout.setSpacing(16)

        self._populate_catalog()
        self.scroll_layout.addStretch(1)

        self.scroll_clamp = ContentClamp(
            child=self.scroll_content, max_width=max_content_w
        )
        self.scroll_clamp.set_horizontal_margins(horiz_pad, 0, horiz_pad, 0)
        self.scroll.setWidget(self.scroll_clamp)
        outer.addWidget(self.scroll, stretch=1)

        # In GNOME Tour Carousel mode (no global FooterBar), show a centered Install CTA bar at the bottom
        self.inline_install_btn: QtWidgets.QPushButton | None = None
        self._cta_layout: QtWidgets.QHBoxLayout | None = None
        if self._carousel_mode:
            cta_bar = QtWidgets.QWidget(self)
            cta_layout = QtWidgets.QHBoxLayout(cta_bar)
            cta_layout.setContentsMargins(horiz_pad, 8, horiz_pad, 14)
            cta_layout.addStretch(1)
            self._cta_layout = cta_layout

            self.inline_install_btn = QtWidgets.QPushButton(cta_bar)
            self.inline_install_btn.setObjectName("PrimaryButton")
            self.inline_install_btn.setMinimumWidth(220)
            self.inline_install_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            if self._on_install_requested is not None:
                self.inline_install_btn.clicked.connect(self._on_install_requested)
            else:
                self.inline_install_btn.clicked.connect(lambda: self.install_selected())
            cta_layout.addWidget(self.inline_install_btn)
            cta_layout.addStretch(1)
            outer.addWidget(cta_bar)
            self._sync_inline_install_btn()

        self.refresh_flatpak_repo_status()

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Adapt gutters, filter spacing, labels, and row reflow to the active window size."""
        horiz_pad = state.gutter(self._carousel_mode)
        top_pad = 10 if state.is_short else 14
        bot_pad = 6 if state.is_short else 8

        self.filter_clamp.set_horizontal_margins(horiz_pad, 0, horiz_pad, 0)
        self.filter_layout.setContentsMargins(0, top_pad, 0, bot_pad)
        self.scroll_clamp.set_horizontal_margins(horiz_pad, 0, horiz_pad, 0)

        if self._cta_layout is not None:
            self._cta_layout.setContentsMargins(
                horiz_pad, 6 if state.is_short else 8, horiz_pad, 10 if state.is_short else 14
            )

        if state.is_compact:
            self.flatpak_lbl.setText(
                "System Flatpaks:" if state.width < 700 else "Flatpaks System-Wide:"
            )
            self.search_entry.setPlaceholderText("Search applications...")
        else:
            self.flatpak_lbl.setText("Flatpaks System-Wide:")
            self.search_entry.setPlaceholderText(
                "Search applications (e.g. Firefox, VSCodium, StratVIM)..."
            )

        for row in self._rows_by_id.values():
            row.set_responsive_state(state)

    @property
    def install_flatpaks_system_wide(self) -> bool:
        return self._install_flatpaks_system_wide

    def _on_flatpak_scope_toggled(self, checked: bool) -> None:
        self._install_flatpaks_system_wide = checked
        update_user_setting("install_flatpaks_system_wide", checked)
        self.refresh_flatpak_repo_status()

    def refresh_flatpak_repo_status(
        self, configured_override: set[str] | None = None
    ) -> list[FlatpakRemoteSpec]:
        """Show the contextual Add Flatpak Repo bar when enabled remotes from flatpak_repos.json are missing."""
        if configured_override is None and not is_flatpak_available() and not self.runner.dry_run:
            self._missing_flatpak_remotes = []
            self.flatpak_repo_bar.hide()
            return []

        missing = get_missing_remotes(
            self._flatpak_remotes,
            system_wide=self._install_flatpaks_system_wide,
            configured_override=configured_override,
        )
        self._missing_flatpak_remotes = missing

        if not missing:
            self.flatpak_repo_bar.hide()
            return []

        scope_flag = "--system" if self._install_flatpaks_system_wide else "--user"
        names = ", ".join(r.name for r in missing)
        urls = "\n".join(f"{r.name} ({r.id}): {r.url}" for r in missing)

        self.flatpak_repo_label.setText(
            f"Flatpak repository not configured ({scope_flag}): {names}"
        )
        if len(missing) == 1:
            self.add_flatpak_repo_btn.setText(f"Add {missing[0].name}")
        else:
            self.add_flatpak_repo_btn.setText(f"Add Flatpak Repos ({len(missing)})")
        self.add_flatpak_repo_btn.setToolTip(
            f"Add missing Flatpak remote(s) for {scope_flag}:\n{urls}"
        )
        self.flatpak_repo_bar.show()
        return missing

    def add_missing_flatpak_repos(self) -> int:
        """Enqueue and run the TaskCommand to register missing Flatpak remotes for the active scope."""
        task = build_add_remotes_task(
            self._missing_flatpak_remotes,
            system_wide=self._install_flatpaks_system_wide,
        )
        if task is None:
            return 0
        self.runner.enqueue(task)
        self.runner.start()
        return 1

    def _create_category_pill(
        self, cat_id: str, label: str, parent: QtWidgets.QWidget
    ) -> HeaderStepButton:
        btn = HeaderStepButton(label, parent, compact=True)
        btn.clicked.connect(lambda _checked=False, cid=cat_id: self.set_category_filter(cid))
        self._cat_buttons[cat_id] = btn
        return btn

    def _populate_catalog(self) -> None:
        all_pkgs = self._catalog.get("packages", [])
        for cat in self._catalog.get("categories", []):
            cat_id = cat["id"]
            cat_label = cat.get("label") or cat.get("title") or cat_id
            cat_pkgs = cat.get("packages") or [
                p for p in all_pkgs if p.get("category") == cat_id
            ]
            group = AdwPreferencesGroup(
                title=cat_label,
                description=cat.get("description", ""),
                parent=self.scroll_content,
            )
            for pkg in cat_pkgs:
                pkg_id = pkg["id"]
                sources_dict: dict[str, str] = pkg.get("sources", {})
                source_keys = list(sources_dict.keys())
                default_src = self._saved_sources.get(
                    pkg_id, pkg.get("default_source", source_keys[0] if source_keys else "")
                )
                if default_src not in source_keys and source_keys:
                    default_src = source_keys[0]

                subtitle = pkg.get("summary") or pkg.get("description", "")
                row = AdwActionRow(
                    title=pkg["name"],
                    subtitle=subtitle,
                    icon_path=pkg.get("icon"),
                    has_toggle=True,
                    checked=bool(pkg.get("default_checked", False)),
                    sources=source_keys,
                    default_source=default_src,
                    row_id=pkg_id,
                    parent=group,
                )
                row.toggled.connect(self._on_row_toggled)
                row.sourceChanged.connect(
                    lambda src, pid=pkg_id: self._on_package_source_changed(pid, src)
                )
                group.add_row(row)
                self._rows_by_id[pkg_id] = row
                self._pkg_meta_by_id[pkg_id] = pkg

            self._groups_by_cat[cat_id] = group
            self.scroll_layout.addWidget(group)

    def set_category_filter(self, category_id: str) -> None:
        self._active_category = category_id
        for cid, btn in self._cat_buttons.items():
            btn.setChecked(cid == category_id)
        self._apply_filters()

    def _apply_filters(self) -> None:
        query = self.search_entry.text().strip().lower()
        all_pkgs = self._catalog.get("packages", [])
        for cat in self._catalog.get("categories", []):
            cat_id = cat["id"]
            group = self._groups_by_cat.get(cat_id)
            if group is None:
                continue

            if self._active_category not in ("all", cat_id):
                group.setVisible(False)
                continue

            cat_pkgs = cat.get("packages") or [
                p for p in all_pkgs if p.get("category") == cat_id
            ]
            any_visible = False
            for pkg in cat_pkgs:
                row = self._rows_by_id.get(pkg["id"])
                if row is None:
                    continue
                match = (
                    not query
                    or query in pkg["name"].lower()
                    or query in pkg.get("summary", "").lower()
                    or query in pkg.get("description", "").lower()
                    or query in pkg["id"].lower()
                )
                row.setVisible(match)
                if match:
                    any_visible = True
            group.setVisible(any_visible)

    def _sync_inline_install_btn(self) -> None:
        if self.inline_install_btn is None:
            return
        count = self.selected_count()
        if count > 0:
            self.inline_install_btn.setText(f"Install Selected ({count})")
            self.inline_install_btn.setEnabled(True)
        else:
            self.inline_install_btn.setText("No Packages Selected")
            self.inline_install_btn.setEnabled(False)

    def _on_row_toggled(self, _checked: bool) -> None:
        self._sync_inline_install_btn()
        self.selectionCountChanged.emit(self.selected_count())

    def _on_package_source_changed(self, pkg_id: str, source: str) -> None:
        self._saved_sources[pkg_id] = source
        settings = load_user_settings()
        prefs = dict(settings.get("package_source_preferences", {}))
        prefs[pkg_id] = source
        settings["package_source_preferences"] = prefs
        save_user_settings(settings)

    def selected_count(self) -> int:
        return sum(1 for row in self._rows_by_id.values() if row.is_checked())

    def get_selected_packages(self) -> list[tuple[str, str, str]]:
        """Return list of `(pkg_name, source_type, target_spec)` for all checked rows."""
        selections: list[tuple[str, str, str]] = []
        for pkg_id, row in self._rows_by_id.items():
            if not row.is_checked():
                continue
            pkg = self._pkg_meta_by_id[pkg_id]
            sources = pkg.get("sources", {})
            src_type = row.selected_source() or pkg.get("default_source", "")
            target = sources.get(src_type, "")
            if src_type and target:
                selections.append((pkg["name"], src_type, target))
        return selections

    def clear_all_selections(self) -> None:
        for row in self._rows_by_id.values():
            row.set_checked(False, immediate=True)
        self._sync_inline_install_btn()
        self.selectionCountChanged.emit(0)

    def reset_to_defaults(self) -> None:
        for pkg_id, row in self._rows_by_id.items():
            pkg = self._pkg_meta_by_id[pkg_id]
            row.set_checked(bool(pkg.get("default_checked", False)), immediate=True)
            default_src = pkg.get("default_source")
            if default_src:
                row.set_selected_source(default_src)
        self._sync_inline_install_btn()
        self.selectionCountChanged.emit(self.selected_count())

    def install_selected(self, system_wide_flatpak: bool | None = None) -> int:
        """Build coalesced tasks for all checked packages and start the TaskRunner."""
        selections = self.get_selected_packages()
        if not selections:
            return 0
        sys_wide = (
            self._install_flatpaks_system_wide
            if system_wide_flatpak is None
            else system_wide_flatpak
        )
        tasks = TaskRunner.build_package_tasks(
            selections, system_wide_flatpak=sys_wide
        )
        self.runner.enqueue_many(tasks)
        self.runner.start()
        return len(tasks)
