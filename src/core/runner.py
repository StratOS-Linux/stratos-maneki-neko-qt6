"""Asynchronous QProcess task runner for StratOS Maneki Neko.

Replaces blocking `os.system()` calls and fragile `gnome-terminal` wrappers with
a non-blocking `QtCore.QProcess` queue that streams live stdout/stderr to the UI,
coalesces root elevation into `pkexec` batch scripts when possible, and supports
a `--dry-run` simulation mode for safe testing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
from typing import Sequence

from PyQt6 import QtCore

from src.core.environment import EnvironmentInfo, detect_preferred_terminal
from src.core.paths import INSTALL_SCRIPTS_DIR

PROGRESS_PREFIX = "@@PROGRESS "


def build_system_process_environment() -> QtCore.QProcessEnvironment:
    """Build a QProcessEnvironment stripped of active Python virtualenv overrides.

    Prevents system Python applications (such as `/usr/bin/gnome-tweaks` with
    `#!/usr/bin/env python3`) and external desktop tools from accidentally
    resolving a dev `.venv/bin/python3` that lacks system packages like `gi`/`gtweak`.
    """
    env = QtCore.QProcessEnvironment.systemEnvironment()

    venv_bins: set[str] = set()
    venv_root = os.environ.get("VIRTUAL_ENV")
    if venv_root:
        venv_bins.add(str((Path(venv_root) / "bin").resolve()))
    if sys.prefix != sys.base_prefix:
        venv_bins.add(str((Path(sys.prefix) / "bin").resolve()))

    for var in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "CONDA_PREFIX"):
        env.remove(var)

    if venv_bins and env.contains("PATH"):
        raw_path = env.value("PATH", "")
        cleaned_entries: list[str] = []
        for entry in raw_path.split(os.pathsep):
            if not entry:
                continue
            try:
                resolved = str(Path(entry).resolve())
            except OSError:
                resolved = entry
            if resolved in venv_bins:
                continue
            cleaned_entries.append(entry)
        env.insert("PATH", os.pathsep.join(cleaned_entries))

    return env


def cleanup_orphaned_aur_caches(user_home: Path | None = None) -> int:
    """Sweep dead `run-*` AUR build folders whose `run.lock` is no longer held.

    Safe to call at app startup as a non-root user: any directory actively locked
    by a running installer (`fcntl.flock(LOCK_EX | LOCK_NB)`) is spared.
    """
    home = user_home or Path.home()
    base_dirs = (
        Path("/tmp/maneki-neko-aur"),
        home / ".cache" / "maneki-neko" / "aur-builds",
    )
    removed = 0
    for base in base_dirs:
        if not base.is_dir():
            continue
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir() or not entry.name.startswith("run-"):
                continue
            lock_path = entry / "run.lock"
            fd: int | None = None
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            except OSError:
                continue
            finally:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            try:
                shutil.rmtree(entry, ignore_errors=False)
                removed += 1
            except OSError:
                shutil.rmtree(entry, ignore_errors=True)
                if not entry.exists():
                    removed += 1
    return removed

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def strip_ansi(text: str) -> str:
    """Remove ANSI color/cursor escape sequences from terminal output."""
    return ANSI_ESCAPE_RE.sub("", text)


@dataclass(frozen=True)
class TaskItemSpec:
    """Individual application or action entry tracked in the per-app progress list."""

    target: str
    display_name: str
    source: str = "system"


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
    items: list[TaskItemSpec] = field(default_factory=list)

    def effective_items(self) -> list[TaskItemSpec]:
        if self.items:
            return list(self.items)
        return [TaskItemSpec(target=self.title, display_name=self.title, source="system")]

    def display_command(self) -> str:
        parts = [self.program, *self.args]
        if self.requires_root and os.geteuid() != 0:
            parts = ["pkexec", *parts]
        return " ".join(parts)


class TaskRunner(QtCore.QObject):
    """Sequential non-blocking command queue powered by QtCore.QProcess."""

    queueStarted = QtCore.pyqtSignal(int)               # total tasks
    itemsQueued = QtCore.pyqtSignal(list)               # list[TaskItemSpec] for per-app UI
    taskStarted = QtCore.pyqtSignal(int, int, str)      # current_idx (1-based), total, title
    outputReceived = QtCore.pyqtSignal(str)             # streamed log text (@@PROGRESS stripped)
    appProgressUpdated = QtCore.pyqtSignal(dict)        # structured per-app progress event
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
        self._stdout_buffer: str = ""
        self._terminal_targets: set[str] = set()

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
        self._stdout_buffer = ""
        self._terminal_targets.clear()
        self._running = True

        all_items: list[TaskItemSpec] = []
        for task in self._queue:
            all_items.extend(task.effective_items())

        self.queueStarted.emit(self._total_tasks)
        self.itemsQueued.emit(all_items)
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
            QtCore.QTimer.singleShot(5000, self._force_kill_if_needed)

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
        self._stdout_buffer = ""
        self._current_index += 1
        self.taskStarted.emit(self._current_index, self._total_tasks, task.title)

        # Skip dependent tasks (e.g. root aurPackageInstaller.sh if user aurPackageBuilder.sh failed)
        if task.depends_on_id and task.depends_on_id in self._failed_task_ids:
            self._failed_count += 1
            if task.task_id:
                self._failed_task_ids.add(task.task_id)
            for item in task.effective_items():
                self._emit_app_event(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "skipped",
                        "state": "skipped",
                        "percent": None,
                        "detail": "Skipped",
                    }
                )
            self.outputReceived.emit(
                f"\n==> [{self._current_index}/{self._total_tasks}] {task.title}\n"
                f"    [Skipped: prerequisite task '{task.depends_on_id}' failed]\n"
            )
            self.taskFinished.emit(self._current_index, 1)
            QtCore.QTimer.singleShot(50, self._run_next)
            return

        # For single-item tasks without custom per-item emitters, mark running immediately
        task_items = task.effective_items()
        if len(task_items) == 1:
            only = task_items[0]
            self._emit_app_event(
                {
                    "target": only.target,
                    "source": only.source,
                    "phase": "building" if only.source == "aur" else "installing",
                    "state": "running",
                    "percent": None,
                    "detail": "Building..." if only.source == "aur" else "Running...",
                }
            )

        cmd_preview = task.display_command()
        prefix = "[DRY-RUN] " if self.dry_run else ""
        self.outputReceived.emit(
            f"\n==> [{self._current_index}/{self._total_tasks}] {prefix}{task.title}\n"
            f"    $ {cmd_preview}\n"
        )

        # Dry-run mode simulates realistic per-app @@PROGRESS transitions cleanly
        if self.dry_run:
            program = "bash"
            args = ["-c", self._build_dry_run_script(task)]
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
        proc.setProcessEnvironment(build_system_process_environment())
        proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        if task.working_dir:
            proc.setWorkingDirectory(task.working_dir)

        proc.readyReadStandardOutput.connect(self._on_ready_read)
        proc.finished.connect(self._on_process_finished)
        proc.errorOccurred.connect(self._on_process_error)

        self._process = proc
        proc.start(program, args)

    @staticmethod
    def _build_dry_run_script(task: TaskCommand) -> str:
        """Build a realistic dry-run shell snippet emitting per-item @@PROGRESS events."""
        items = task.effective_items()
        lines: list[str] = [f"echo {shlex.quote(f'Simulating: {task.title}...')}"]
        for item in items:
            if item.source == "aur":
                ev_build = json.dumps(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "building",
                        "state": "running",
                        "percent": None,
                        "detail": "Building from AUR...",
                    }
                )
                ev_inst = json.dumps(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "installing",
                        "state": "running",
                        "percent": None,
                        "detail": "Installing built package...",
                    }
                )
                lines.append(f"printf '%s\\n' {shlex.quote(PROGRESS_PREFIX + ev_build)}")
                lines.append(f"echo {shlex.quote(f'==> Building {item.display_name} ({item.target})...')}")
                lines.append("sleep 0.15")
                lines.append(f"printf '%s\\n' {shlex.quote(PROGRESS_PREFIX + ev_inst)}")
                lines.append("sleep 0.10")
            else:
                ev_run = json.dumps(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "installing",
                        "state": "running",
                        "percent": None,
                        "detail": f"Installing ({item.source})..."
                        if item.source != "system"
                        else "Running...",
                    }
                )
                lines.append(f"printf '%s\\n' {shlex.quote(PROGRESS_PREFIX + ev_run)}")
                lines.append(f"echo {shlex.quote(f'==> Processing {item.display_name}...')}")
                lines.append("sleep 0.15")

            ev_done = json.dumps(
                {
                    "target": item.target,
                    "source": item.source,
                    "phase": "done",
                    "state": "done",
                    "percent": 100,
                    "detail": "Installed" if item.source != "system" else "Done",
                }
            )
            lines.append(f"printf '%s\\n' {shlex.quote(PROGRESS_PREFIX + ev_done)}")
        lines.append(f"echo {shlex.quote(f'Completed: {task.title} [OK]')}")
        return "\n".join(lines)

    def _emit_app_event(self, event: dict) -> None:
        target = str(event.get("target", ""))
        state = str(event.get("state", ""))
        if target and state in ("done", "failed", "skipped"):
            self._terminal_targets.add(target)
        self.appProgressUpdated.emit(event)

    def _process_stream_chunk(self, raw_text: str, *, flush: bool = False) -> None:
        """Line-buffer incoming output, intercepting `@@PROGRESS {...}` without losing raw text."""
        if raw_text:
            self._stdout_buffer += raw_text

        visible_parts: list[str] = []
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            cleaned = strip_ansi(line)
            stripped = cleaned.lstrip()
            if stripped.startswith(PROGRESS_PREFIX):
                raw_json = stripped[len(PROGRESS_PREFIX) :].strip()
                try:
                    event = json.loads(raw_json)
                    if isinstance(event, dict) and event.get("target"):
                        self._emit_app_event(event)
                        continue
                except ValueError:
                    pass
            visible_parts.append(cleaned + "\n")

        if flush and self._stdout_buffer:
            tail = strip_ansi(self._stdout_buffer)
            self._stdout_buffer = ""
            stripped = tail.lstrip()
            if stripped.startswith(PROGRESS_PREFIX):
                raw_json = stripped[len(PROGRESS_PREFIX) :].strip()
                try:
                    event = json.loads(raw_json)
                    if isinstance(event, dict) and event.get("target"):
                        self._emit_app_event(event)
                        tail = ""
                except ValueError:
                    pass
            if tail:
                visible_parts.append(tail)

        if visible_parts:
            self.outputReceived.emit("".join(visible_parts))

    def _finalize_current_task_items(self, succeeded: bool, exit_code: int) -> None:
        if self._current_task is None:
            return
        for item in self._current_task.effective_items():
            if item.target in self._terminal_targets:
                continue
            if succeeded:
                self._emit_app_event(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "done",
                        "state": "done",
                        "percent": 100,
                        "detail": "Installed" if item.source != "system" else "Done",
                    }
                )
            else:
                self._emit_app_event(
                    {
                        "target": item.target,
                        "source": item.source,
                        "phase": "failed",
                        "state": "failed",
                        "percent": None,
                        "detail": f"Failed (code {exit_code})",
                    }
                )

    def _on_ready_read(self) -> None:
        if self._process is None:
            return
        raw_bytes = self._process.readAllStandardOutput().data()
        text = raw_bytes.decode("utf-8", errors="replace")
        if text:
            self._process_stream_chunk(text, flush=False)

    def _on_process_error(self, error: QtCore.QProcess.ProcessError) -> None:
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self._process_stream_chunk("", flush=True)
            self.outputReceived.emit(
                "[Error] Process failed to start (binary not found or insufficient permissions).\n"
            )
            self._failed_count += 1
            if self._current_task is not None and self._current_task.task_id:
                self._failed_task_ids.add(self._current_task.task_id)
            self._finalize_current_task_items(succeeded=False, exit_code=127)
            self.taskFinished.emit(self._current_index, 127)
            self._process = None
            QtCore.QTimer.singleShot(50, self._run_next)

    def _on_process_finished(
        self, exit_code: int, exit_status: QtCore.QProcess.ExitStatus
    ) -> None:
        self._on_ready_read()
        self._process_stream_chunk("", flush=True)
        succeeded = exit_status == QtCore.QProcess.ExitStatus.NormalExit and exit_code == 0
        if not succeeded:
            self._failed_count += 1
            if self._current_task is not None and self._current_task.task_id:
                self._failed_task_ids.add(self._current_task.task_id)
            self.outputReceived.emit(
                f"    [Exited with code {exit_code}]\n"
            )
        else:
            self.outputReceived.emit("    [Success]\n")

        self._finalize_current_task_items(succeeded=succeeded, exit_code=exit_code)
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
        """Build coalesced, single-pkexec TaskCommands from `(pkg_name, source_type, target)` tuples.

        Execution privilege model (at most 1 Polkit prompt per batch):
        - All privileged work (`pacman`, `system_wide_flatpak=True` Flatpaks, and `aur`) is
          grouped into ONE `pkexec python3 privileged_batch_installer.py` invocation so the
          user authenticates only once. Inside that root session, AUR packages build as the
          invoking non-root user (`yay --builddir ... --batchinstall`) while routing internal
          `pacman` calls back through an ephemeral `SO_PEERCRED` `pacman`-only Unix socket.
        - Purely unprivileged work (`system_wide_flatpak=False` Flatpaks and custom user
          `script` installers like StratVIM / StratMacs) runs directly as the current user
          with 0 password prompts.
        """
        pacman_entries: list[tuple[str, str]] = []
        flatpak_pkgs: list[tuple[str, str]] = []
        aur_pkgs: list[tuple[str, str]] = []
        script_pkgs: list[tuple[str, str]] = []

        for pkg_name, source_type, target in selections:
            if source_type == "pacman":
                for tok in target.split():
                    pacman_entries.append((pkg_name, tok))
            elif source_type == "flatpak":
                flatpak_pkgs.append((pkg_name, target))
            elif source_type == "aur":
                aur_pkgs.append((pkg_name, target))
            elif source_type == "script":
                script_pkgs.append((pkg_name, target))

        pacman_pkgs = [tok for _name, tok in pacman_entries]
        tasks: list[TaskCommand] = []

        system_flatpaks = flatpak_pkgs if system_wide_flatpak else []
        user_flatpaks = [] if system_wide_flatpak else flatpak_pkgs

        # 1. Single consolidated pkexec batch for Pacman + System Flatpak + AUR (1 password prompt)
        if pacman_pkgs or system_flatpaks or aur_pkgs:
            orchestrator = str(INSTALL_SCRIPTS_DIR / "privileged_batch_installer.py")
            python_bin = (
                "/usr/bin/python3"
                if Path("/usr/bin/python3").is_file()
                else (shutil.which("python3") or sys.executable)
            )
            batch_args: list[str] = [orchestrator]
            summary_parts: list[str] = []
            batch_items: list[TaskItemSpec] = []

            if pacman_pkgs:
                batch_args.extend(["--pacman", *pacman_pkgs])
                summary_parts.append(f"{len(pacman_pkgs)} Pacman")
                for name, tok in pacman_entries:
                    batch_items.append(
                        TaskItemSpec(target=tok, display_name=name, source="pacman")
                    )
            if system_flatpaks:
                fp_ids = [app_id for _name, app_id in system_flatpaks]
                batch_args.extend(["--flatpak-system", *fp_ids])
                summary_parts.append(f"{len(fp_ids)} Flatpak (System)")
                for name, app_id in system_flatpaks:
                    batch_items.append(
                        TaskItemSpec(target=app_id, display_name=name, source="flatpak")
                    )
            if aur_pkgs:
                aur_targets = [target for _name, target in aur_pkgs]
                batch_args.extend(["--aur", *aur_targets])
                summary_parts.append(f"{len(aur_targets)} AUR")
                for name, target in aur_pkgs:
                    batch_items.append(
                        TaskItemSpec(target=target, display_name=name, source="aur")
                    )

            tasks.append(
                TaskCommand(
                    title=f"Install system packages ({', '.join(summary_parts)})",
                    program=python_bin,
                    args=batch_args,
                    requires_root=True,
                    items=batch_items,
                )
            )

        # 2. Per-user Flatpak batch (unprivileged, 0 prompts)
        if user_flatpaks:
            flatpak_script = str(INSTALL_SCRIPTS_DIR / "flatpakPackageInstaller.sh")
            fp_names = ", ".join(name for name, _app_id in user_flatpaks)
            fp_ids = [app_id for _name, app_id in user_flatpaks]
            tasks.append(
                TaskCommand(
                    title=f"Install Flatpak packages (Per-User: {fp_names})",
                    program="bash",
                    args=[flatpak_script, *fp_ids],
                    requires_root=False,
                    items=[
                        TaskItemSpec(target=app_id, display_name=name, source="flatpak")
                        for name, app_id in user_flatpaks
                    ],
                )
            )

        # 3. Custom user-level script packages (e.g. StratVIM, StratMacs — unprivileged, 0 prompts)
        for pkg_name, script_cmd in script_pkgs:
            tasks.append(
                TaskCommand(
                    title=f"Run installer script for {pkg_name}",
                    program="bash",
                    args=["-c", script_cmd],
                    requires_root=False,
                    items=[
                        TaskItemSpec(
                            target=script_cmd, display_name=pkg_name, source="script"
                        )
                    ],
                )
            )

        return tasks

