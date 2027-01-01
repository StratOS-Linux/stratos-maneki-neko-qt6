"""Asynchronous QProcess task runner for StratOS Maneki Neko.

Replaces blocking `os.system()` calls and fragile `gnome-terminal` wrappers with
a non-blocking `QtCore.QProcess` queue that streams live stdout/stderr to the UI,
coalesces root elevation into `pkexec` batch scripts when possible, and supports
a `--dry-run` simulation mode for safe testing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import shutil
from typing import Sequence

from PyQt6 import QtCore

from src.core.environment import EnvironmentInfo, detect_preferred_terminal
from src.core.paths import INSTALL_SCRIPTS_DIR

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def strip_ansi(text: str) -> str:
    """Remove ANSI color/cursor escape sequences from terminal output."""
    return ANSI_ESCAPE_RE.sub("", text)


@dataclass
class TaskCommand:
    """Single unit of execution in the TaskRunner queue."""

    title: str
    program: str
    args: list[str] = field(default_factory=list)
    requires_root: bool = False
    use_external_terminal: bool = False
    working_dir: str | None = None
    task_id: str | None = None
    depends_on_id: str | None = None

    def display_command(self) -> str:
        parts = [self.program, *self.args]
        if self.requires_root and os.geteuid() != 0:
            parts = ["pkexec", *parts]
        return " ".join(parts)


class TaskRunner(QtCore.QObject):
    """Sequential non-blocking command queue powered by QtCore.QProcess."""

    queueStarted = QtCore.pyqtSignal(int)               # total tasks
    taskStarted = QtCore.pyqtSignal(int, int, str)      # current_idx (1-based), total, title
    outputReceived = QtCore.pyqtSignal(str)             # streamed log text
    taskFinished = QtCore.pyqtSignal(int, int)          # current_idx (1-based), exit_code
    queueCompleted = QtCore.pyqtSignal(bool, int)       # all_succeeded, failed_count

    def __init__(
        self,
        env_info: EnvironmentInfo,
        dry_run: bool = False,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.env_info = env_info
        self.dry_run = dry_run

        self._queue: list[TaskCommand] = []
        self._total_tasks: int = 0
        self._current_index: int = 0
        self._failed_count: int = 0
        self._running: bool = False
        self._cancelled: bool = False
        self._current_task: TaskCommand | None = None
        self._failed_task_ids: set[str] = set()

        self._process: QtCore.QProcess | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    def enqueue(self, task: TaskCommand) -> None:
        self._queue.append(task)

    def enqueue_many(self, tasks: Sequence[TaskCommand]) -> None:
        self._queue.extend(tasks)

    def start(self) -> None:
        """Begin executing queued tasks sequentially."""
        if self._running or not self._queue:
            return
        self._total_tasks = len(self._queue)
        self._current_index = 0
        self._failed_count = 0
        self._cancelled = False
        self._current_task = None
        self._failed_task_ids.clear()
        self._running = True
        self.queueStarted.emit(self._total_tasks)
        self._run_next()

    def cancel(self) -> None:
        """Abort the active process and clear remaining queued tasks."""
        if not self._running:
            return
        self._cancelled = True
        self._queue.clear()
        if self._process is not None and self._process.state() != QtCore.QProcess.ProcessState.NotRunning:
            self.outputReceived.emit("\n[TaskRunner] Cancelling active process...\n")
            self._process.terminate()
            QtCore.QTimer.singleShot(1500, self._force_kill_if_needed)

    def _force_kill_if_needed(self) -> None:
        if self._process is not None and self._process.state() != QtCore.QProcess.ProcessState.NotRunning:
            self._process.kill()

    def _run_next(self) -> None:
        if self._cancelled or not self._queue:
            self._running = False
            all_ok = (self._failed_count == 0) and not self._cancelled
            self.queueCompleted.emit(all_ok, self._failed_count)
            return

        task = self._queue.pop(0)
        self._current_task = task
        self._current_index += 1
        self.taskStarted.emit(self._current_index, self._total_tasks, task.title)

        # Skip dependent tasks (e.g. root aurPackageInstaller.sh if user aurPackageBuilder.sh failed)
        if task.depends_on_id and task.depends_on_id in self._failed_task_ids:
            self._failed_count += 1
            if task.task_id:
                self._failed_task_ids.add(task.task_id)
            self.outputReceived.emit(
                f"\n==> [{self._current_index}/{self._total_tasks}] {task.title}\n"
                f"    [Skipped: prerequisite task '{task.depends_on_id}' failed]\n"
            )
            self.taskFinished.emit(self._current_index, 1)
            QtCore.QTimer.singleShot(50, self._run_next)
            return

        cmd_preview = task.display_command()
        prefix = "[DRY-RUN] " if self.dry_run else ""
        self.outputReceived.emit(
            f"\n==> [{self._current_index}/{self._total_tasks}] {prefix}{task.title}\n"
            f"    $ {cmd_preview}\n"
        )

        # Dry-run mode simulates execution cleanly via bash echo + brief sleep
        if self.dry_run:
            program = "bash"
            args = [
                "-c",
                f"echo 'Simulating: {task.title}...'; sleep 0.25; echo 'Completed: {task.title} [OK]'",
            ]
        elif task.use_external_terminal:
            term_prefix = detect_preferred_terminal(self.env_info)
            program = term_prefix[0]
            args = [*term_prefix[1:], cmd_preview]
        elif task.requires_root and os.geteuid() != 0:
            if not shutil.which("pkexec"):
                self._failed_count += 1
                if task.task_id:
                    self._failed_task_ids.add(task.task_id)
                self.outputReceived.emit(
                    "[Error] 'pkexec' (polkit) is not installed; cannot run privileged task.\n"
                )
                self.taskFinished.emit(self._current_index, 127)
                QtCore.QTimer.singleShot(50, self._run_next)
                return
            program = "pkexec"
            args = [task.program, *task.args]
        else:
            program = task.program
            args = list(task.args)

        proc = QtCore.QProcess(self)
        proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        if task.working_dir:
            proc.setWorkingDirectory(task.working_dir)

        proc.readyReadStandardOutput.connect(self._on_ready_read)
        proc.finished.connect(self._on_process_finished)
        proc.errorOccurred.connect(self._on_process_error)

        self._process = proc
        proc.start(program, args)

    def _on_ready_read(self) -> None:
        if self._process is None:
            return
        raw_bytes = self._process.readAllStandardOutput().data()
        text = raw_bytes.decode("utf-8", errors="replace")
        cleaned = strip_ansi(text)
        if cleaned:
            self.outputReceived.emit(cleaned)

    def _on_process_error(self, error: QtCore.QProcess.ProcessError) -> None:
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self.outputReceived.emit(
                "[Error] Process failed to start (binary not found or insufficient permissions).\n"
            )
            self._failed_count += 1
            if self._current_task is not None and self._current_task.task_id:
                self._failed_task_ids.add(self._current_task.task_id)
            self.taskFinished.emit(self._current_index, 127)
            self._process = None
            QtCore.QTimer.singleShot(50, self._run_next)

    def _on_process_finished(
        self, exit_code: int, exit_status: QtCore.QProcess.ExitStatus
    ) -> None:
        self._on_ready_read()
        if exit_status != QtCore.QProcess.ExitStatus.NormalExit or exit_code != 0:
            self._failed_count += 1
            if self._current_task is not None and self._current_task.task_id:
                self._failed_task_ids.add(self._current_task.task_id)
            self.outputReceived.emit(
                f"    [Exited with code {exit_code}]\n"
            )
        else:
            self.outputReceived.emit("    [Success]\n")

        self.taskFinished.emit(self._current_index, exit_code)
        self._process = None
        QtCore.QTimer.singleShot(50, self._run_next)

    # ------------------------------------------------------------------
    # Convenience Builders for StratOS System Setup & Software Batches
    # ------------------------------------------------------------------
    @staticmethod
    def build_package_tasks(
        selections: Sequence[tuple[str, str, str]],
        system_wide_flatpak: bool = True,
    ) -> list[TaskCommand]:
        """Build coalesced, privilege-accurate TaskCommands from `(pkg_name, source_type, target)` tuples.

        Execution privilege model:
        - `pacmanPackageInstaller.sh`: Admin (`requires_root=True` via `pkexec`), coalesced batch.
        - `flatpakPackageInstaller.sh`: Detects `$EUID == 0` for `--system` vs non-root for `--user`
          (accepts `<app_id1> <app_id2> ...` directly with NO `--system`/`--user` CLI flag).
          Runs with `requires_root=True` (`pkexec`) when `system_wide_flatpak=True`, or as user when `False`.
        - `aurPackageInstaller.sh`: User-level (`requires_root=False`) — runs `yay -S` with
          `--builddir` (`/tmp` when >=3 GiB free, else `~/.cache`), `--batchinstall`, and
          `--sudo pkexec --sudoflags "" --sudoloop=false` so builds run as non-root and
          built `.pkg.tar.*` archives batch-install via Polkit.
        - `script` installers (e.g. `stratvim_installer`, `stratmacs_installer`): User-level (`requires_root=False`).
        """
        pacman_pkgs: list[str] = []
        flatpak_pkgs: list[tuple[str, str]] = []
        aur_pkgs: list[tuple[str, str]] = []
        script_pkgs: list[tuple[str, str]] = []

        for pkg_name, source_type, target in selections:
            if source_type == "pacman":
                pacman_pkgs.extend(target.split())
            elif source_type == "flatpak":
                flatpak_pkgs.append((pkg_name, target))
            elif source_type == "aur":
                aur_pkgs.append((pkg_name, target))
            elif source_type == "script":
                script_pkgs.append((pkg_name, target))

        tasks: list[TaskCommand] = []

        # 1. Coalesced Pacman batch (Admin via pkexec)
        if pacman_pkgs:
            pacman_script = str(INSTALL_SCRIPTS_DIR / "pacmanPackageInstaller.sh")
            tasks.append(
                TaskCommand(
                    title=f"Install Pacman packages ({', '.join(pacman_pkgs)})",
                    program="bash",
                    args=[pacman_script, *pacman_pkgs],
                    requires_root=True,
                )
            )

        # 2. Coalesced Flatpak batch (Admin via pkexec for --system, User for --user)
        if flatpak_pkgs:
            flatpak_script = str(INSTALL_SCRIPTS_DIR / "flatpakPackageInstaller.sh")
            fp_names = ", ".join(name for name, _app_id in flatpak_pkgs)
            fp_ids = [app_id for _name, app_id in flatpak_pkgs]
            scope_label = "System-Wide" if system_wide_flatpak else "Per-User"
            tasks.append(
                TaskCommand(
                    title=f"Install Flatpak packages ({scope_label}: {fp_names})",
                    program="bash",
                    args=[flatpak_script, *fp_ids],
                    requires_root=system_wide_flatpak,
                )
            )

        # 3. Coalesced AUR batch via yay (--builddir /tmp or ~/.cache, --batchinstall, --sudo pkexec)
        if aur_pkgs:
            aur_names = ", ".join(name for name, _target in aur_pkgs)
            aur_targets = [target for _name, target in aur_pkgs]
            aur_installer = str(INSTALL_SCRIPTS_DIR / "aurPackageInstaller.sh")

            tasks.append(
                TaskCommand(
                    title=f"Build & Install AUR packages ({aur_names})",
                    program="bash",
                    args=[aur_installer, *aur_targets],
                    requires_root=False,
                )
            )

        # 4. Custom user-level script packages (e.g. StratVIM, StratMacs)
        for pkg_name, script_cmd in script_pkgs:
            tasks.append(
                TaskCommand(
                    title=f"Run installer script for {pkg_name}",
                    program="bash",
                    args=["-c", script_cmd],
                    requires_root=False,
                )
            )

        return tasks

