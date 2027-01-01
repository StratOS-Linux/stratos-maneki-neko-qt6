"""Data-driven Flatpak repository management backed by `data/flatpak_repos.json`.

Allows StratOS to ship Flathub by default and add custom StratOS Flatpak remotes
later simply by appending entries to `data/flatpak_repos.json`.
"""

from __future__ import annotations

from dataclasses import dataclass
import shlex
import shutil
import subprocess
from typing import Sequence

from src.core.paths import load_json_data
from src.core.runner import TaskCommand


@dataclass(frozen=True)
class FlatpakRemoteSpec:
    """Declarative Flatpak remote definition loaded from `data/flatpak_repos.json`."""

    id: str
    name: str
    url: str
    description: str = ""
    icon: str = "images:flatpak.png"
    enabled_by_default: bool = True


def load_flatpak_remotes() -> list[FlatpakRemoteSpec]:
    """Load all declared Flatpak remotes from `data/flatpak_repos.json`."""
    try:
        raw = load_json_data("flatpak_repos.json")
    except (OSError, ValueError):
        raw = {}

    specs: list[FlatpakRemoteSpec] = []
    for item in raw.get("remotes", []):
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id", "")).strip()
        url = str(item.get("url", "")).strip()
        if not rid or not url:
            continue
        specs.append(
            FlatpakRemoteSpec(
                id=rid,
                name=str(item.get("name") or rid),
                url=url,
                description=str(item.get("description", "")),
                icon=str(item.get("icon") or "images:flatpak.png"),
                enabled_by_default=bool(item.get("enabled_by_default", True)),
            )
        )
    return specs


def is_flatpak_available() -> bool:
    return shutil.which("flatpak") is not None


def get_configured_remotes(*, system_wide: bool) -> set[str]:
    """Query Flatpak remotes already registered for the given scope (`--system` or `--user`)."""
    if not is_flatpak_available():
        return set()

    scope_flag = "--system" if system_wide else "--user"
    try:
        out = subprocess.check_output(
            ["flatpak", "remotes", scope_flag, "--columns=name"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
        )
    except (subprocess.SubprocessError, OSError):
        return set()

    remotes: set[str] = set()
    for line in out.splitlines():
        name = line.strip()
        if name:
            remotes.add(name)
    return remotes


def get_missing_remotes(
    remotes: Sequence[FlatpakRemoteSpec] | None = None,
    *,
    system_wide: bool,
    configured_override: set[str] | None = None,
) -> list[FlatpakRemoteSpec]:
    """Return enabled remotes from `data/flatpak_repos.json` not yet configured in the scope."""
    specs = list(remotes) if remotes is not None else load_flatpak_remotes()
    enabled_specs = [r for r in specs if r.enabled_by_default]
    configured = (
        configured_override
        if configured_override is not None
        else get_configured_remotes(system_wide=system_wide)
    )
    return [r for r in enabled_specs if r.id not in configured]


def build_add_remotes_task(
    remotes: Sequence[FlatpakRemoteSpec],
    *,
    system_wide: bool,
) -> TaskCommand | None:
    """Build a single coalesced `TaskCommand` to add all missing Flatpak remotes.

    - `--system` scope runs via `pkexec` (`requires_root=True`, 1 prompt even for multiple repos).
    - `--user` scope runs unprivileged (`requires_root=False`, 0 prompts).
    """
    target_remotes = [r for r in remotes if r.id and r.url]
    if not target_remotes:
        return None

    scope_flag = "--system" if system_wide else "--user"
    scope_label = "System-Wide" if system_wide else "Per-User"
    names = ", ".join(r.name for r in target_remotes)

    if len(target_remotes) == 1:
        r = target_remotes[0]
        return TaskCommand(
            title=f"Add Flatpak repository: {r.name} ({scope_label})",
            program="flatpak",
            args=["remote-add", "--if-not-exists", scope_flag, r.id, r.url],
            requires_root=system_wide,
        )

    # Coalesce multiple repos into one shell command so `--system` only prompts once via pkexec
    cmds = [
        " ".join(
            [
                "flatpak",
                "remote-add",
                "--if-not-exists",
                scope_flag,
                shlex.quote(r.id),
                shlex.quote(r.url),
            ]
        )
        for r in target_remotes
    ]
    combined = " && ".join(cmds)
    return TaskCommand(
        title=f"Add Flatpak repositories ({scope_label}: {names})",
        program="bash",
        args=["-c", combined],
        requires_root=system_wide,
    )
