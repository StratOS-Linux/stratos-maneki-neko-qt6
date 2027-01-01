#!/usr/bin/env python3
"""Single-pkexec privileged batch installer for StratOS Maneki Neko.

Consolidates all privileged software installation tasks (Pacman, system-wide Flatpak,
and AUR packages via privilege-dropped `yay`) into a single `pkexec` session so the
user only authenticates once per installation batch.

Security & reliability invariants:
- Invoking non-root user is resolved exclusively from `PKEXEC_UID` (never CLI args).
- Ephemeral Unix domain socket bridge verifies `SO_PEERCRED` (`peer_uid == target_uid`)
  and strictly allowlists only `/usr/bin/pacman` (rejecting any other binary).
- Build directory prefers `/tmp/maneki-neko-aur/run-<pid>` when >= 3 GiB is free,
  falling back to `<home>/.cache/maneki-neko/aur-builds/run-<pid>`.
- Holds a kernel `fcntl.flock` on `<run_dir>/run.lock`; dead/crashed orphan runs
  whose lock is released by the kernel are automatically garbage-collected.
- On partial AUR build failure (non-cancelled), salvages and installs already-built
  `.pkg.tar.*` archives within the same root session before cleaning up.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from typing import Callable, Sequence

INSTALL_SCRIPTS_DIR = Path(__file__).resolve().parent
MIN_TMP_FREE_BYTES = 3 * 1024 * 1024 * 1024  # 3 GiB
PACMAN_BIN = "/usr/bin/pacman"
ALLOWED_PACMAN_NAMES = frozenset({"pacman", "/usr/bin/pacman"})

# Binary framing tags for socket bridge streaming
FRAME_STDOUT = b"O"
FRAME_STDERR = b"E"
FRAME_EXIT = b"X"

# Linux SO_PEERCRED constant (standard across x86_64/aarch64 Linux kernels)
SO_PEERCRED = getattr(socket, "SO_PEERCRED", 17)

_MAKING_PKG_RE = re.compile(r"Making package:\s+([^\s]+)")
_FINISHED_PKG_RE = re.compile(r"Finished making:\s+([^\s]+)")


def emit_progress(
    target: str,
    source: str,
    phase: str,
    state: str,
    detail: str = "",
    percent: int | None = None,
) -> None:
    """Emit a single-line structured @@PROGRESS marker for TaskRunner (stripped from log view)."""
    payload = json.dumps(
        {
            "target": target,
            "source": source,
            "phase": phase,
            "state": state,
            "percent": percent,
            "detail": detail,
        }
    )
    print(f"@@PROGRESS {payload}", flush=True)


def validate_pacman_argv(argv: object) -> tuple[bool, str]:
    """Strictly allowlist only `/usr/bin/pacman` invocations."""
    if not isinstance(argv, list) or len(argv) < 1:
        return (False, "Empty or invalid argv")
    if not all(isinstance(arg, str) and "\x00" not in arg for arg in argv):
        return (False, "Arguments must be NUL-free strings")
    if argv[0] not in ALLOWED_PACMAN_NAMES:
        return (False, f"Command '{argv[0]}' is not permitted (pacman only)")
    return (True, "")


def cleanup_orphaned_run_dirs(base_dirs: Sequence[Path]) -> int:
    """Remove any `run-*` directories whose `run.lock` is no longer held by a live process."""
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
                # Actively locked by another running batch installer -> spare it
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


def find_built_pkg_archives(
    build_dir: Path,
    requested_pkgs: Sequence[str],
) -> list[Path]:
    """Find complete, valid `.pkg.tar.*` archives built for `requested_pkgs`.

    Excludes partial downloads (`.part`), detached signatures (`.sig`), and
    auto-generated `*-debug-*` split packages unless explicitly requested.
    """
    requested_set = set(requested_pkgs)
    found: list[Path] = []
    seen: set[Path] = set()

    def _is_valid_archive(path: Path) -> bool:
        name = path.name
        if not path.is_file():
            return False
        if ".pkg.tar" not in name:
            return False
        if name.endswith((".part", ".sig", ".tmp")):
            return False
        if "-debug-" in name and not any(req.endswith("-debug") for req in requested_set):
            return False
        return True

    # Prefer per-package subdirectories (<build_dir>/<pkg>/*.pkg.tar.*)
    for pkg in requested_pkgs:
        pkg_dir = build_dir / pkg
        if pkg_dir.is_dir():
            for item in sorted(pkg_dir.iterdir()):
                if _is_valid_archive(item) and item not in seen:
                    seen.add(item)
                    found.append(item)

    # Also check top-level build_dir in case PKGDEST placed archives there
    if build_dir.is_dir():
        for item in sorted(build_dir.iterdir()):
            if _is_valid_archive(item) and item not in seen:
                if any(item.name.startswith(f"{pkg}-") for pkg in requested_pkgs):
                    seen.add(item)
                    found.append(item)

    return found


def _send_frame(sock: socket.socket, lock: threading.Lock, tag: bytes, payload: bytes) -> None:
    header = tag + struct.pack("!I", len(payload))
    with lock:
        sock.sendall(header + payload)


class PacmanBridgeServer:
    """Ephemeral Unix-socket server allowing only `target_uid` to run `/usr/bin/pacman`."""

    def __init__(
        self,
        socket_path: Path,
        target_uid: int,
        target_gid: int,
        *,
        pacman_binary: str = PACMAN_BIN,
        command_runner: Callable[[list[str]], subprocess.Popen[bytes]] | None = None,
        on_pacman_invoke: Callable[[list[str]], None] | None = None,
    ) -> None:
        self.socket_path = socket_path
        self.target_uid = target_uid
        self.target_gid = target_gid
        self.pacman_binary = pacman_binary
        self._command_runner = command_runner
        self._on_pacman_invoke = on_pacman_invoke

        self._stop_event = threading.Event()
        self._server_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._active_lock = threading.Lock()
        self._active_pacman_proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        if self.socket_path.exists():
            self.socket_path.unlink()

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(self.socket_path))
        if os.geteuid() == 0:
            os.chown(self.socket_path, self.target_uid, self.target_gid)
        os.chmod(self.socket_path, 0o600)
        sock.listen(8)
        sock.settimeout(0.3)

        self._server_sock = sock
        self._thread = threading.Thread(
            target=self._serve_loop,
            name="PacmanBridgeServer",
            daemon=True,
        )
        self._thread.start()

    def wait_for_active_pacman(self, timeout: float = 15.0) -> None:
        """Wait cleanly for any in-flight pacman transaction so db.lck is never corrupted."""
        with self._active_lock:
            proc = self._active_pacman_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass

    def _serve_loop(self) -> None:
        assert self._server_sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _addr = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle_connection(conn)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def _verify_peer_uid(self, conn: socket.socket) -> tuple[bool, int]:
        creds = conn.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, struct.calcsize("iII"))
        _peer_pid, peer_uid, _peer_gid = struct.unpack("iII", creds)
        allowed = peer_uid in (self.target_uid, 0)
        return (allowed, peer_uid)

    def _handle_connection(self, conn: socket.socket) -> None:
        send_lock = threading.Lock()
        try:
            ok_uid, peer_uid = self._verify_peer_uid(conn)
            if not ok_uid:
                msg = f"[Bridge] Rejected unauthorized UID {peer_uid}\n".encode("utf-8")
                _send_frame(conn, send_lock, FRAME_STDERR, msg)
                _send_frame(conn, send_lock, FRAME_EXIT, struct.pack("!i", 126))
                return

            # Read newline-delimited JSON request (bounded to 64 KiB)
            buf = bytearray()
            while b"\n" not in buf and len(buf) < 65536:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf.extend(chunk)

            line = bytes(buf.split(b"\n", 1)[0]).decode("utf-8", errors="replace")
            payload = json.loads(line)
            argv = payload.get("argv") if isinstance(payload, dict) else None

            valid, reason = validate_pacman_argv(argv)
            if not valid:
                msg = f"[Bridge] Rejected request: {reason}\n".encode("utf-8")
                _send_frame(conn, send_lock, FRAME_STDERR, msg)
                _send_frame(conn, send_lock, FRAME_EXIT, struct.pack("!i", 126))
                return

            exec_argv = [self.pacman_binary, *argv[1:]]
            if self._on_pacman_invoke is not None:
                try:
                    self._on_pacman_invoke(list(argv[1:]))
                except Exception:
                    pass
            if self._command_runner is not None:
                proc = self._command_runner(exec_argv)
            else:
                proc = subprocess.Popen(
                    exec_argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )

            with self._active_lock:
                self._active_pacman_proc = proc

            def _pump(stream, tag: bytes) -> None:
                if stream is None:
                    return
                try:
                    while True:
                        data = stream.read(4096)
                        if not data:
                            break
                        _send_frame(conn, send_lock, tag, data)
                except OSError:
                    pass

            t_out = threading.Thread(target=_pump, args=(proc.stdout, FRAME_STDOUT), daemon=True)
            t_err = threading.Thread(target=_pump, args=(proc.stderr, FRAME_STDERR), daemon=True)
            t_out.start()
            t_err.start()

            rc = proc.wait()
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)

            with self._active_lock:
                if self._active_pacman_proc is proc:
                    self._active_pacman_proc = None

            _send_frame(conn, send_lock, FRAME_EXIT, struct.pack("!i", rc))
        except Exception as exc:
            try:
                msg = f"[Bridge] Internal error: {exc}\n".encode("utf-8")
                _send_frame(conn, send_lock, FRAME_STDERR, msg)
                _send_frame(conn, send_lock, FRAME_EXIT, struct.pack("!i", 1))
            except OSError:
                pass


def write_bridge_client_script(script_path: Path, socket_path: Path) -> None:
    """Write the minimal root-owned client helper invoked by `yay --sudo`."""
    client_src = f"""#!/usr/bin/env python3
import json
import socket
import struct
import sys

SOCK_PATH = {str(socket_path)!r}

def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)

def main():
    argv = sys.argv[1:]
    if not argv:
        return 1
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(SOCK_PATH)
        req = (json.dumps({{"argv": argv}}) + "\\n").encode("utf-8")
        s.sendall(req)
        while True:
            hdr = recv_exact(s, 5)
            if hdr is None:
                return 1
            tag = hdr[:1]
            length = struct.unpack("!I", hdr[1:])[0]
            payload = recv_exact(s, length) if length > 0 else b""
            if payload is None:
                return 1
            if tag == b"O":
                sys.stdout.buffer.write(payload)
                sys.stdout.buffer.flush()
            elif tag == b"E":
                sys.stderr.buffer.write(payload)
                sys.stderr.buffer.flush()
            elif tag == b"X":
                return struct.unpack("!i", payload)[0]

if __name__ == "__main__":
    raise SystemExit(main())
"""
    script_path.write_text(client_src, encoding="utf-8")
    os.chmod(script_path, 0o755)


def resolve_invoking_user() -> pwd.struct_passwd:
    """Resolve the authentic non-root user from `PKEXEC_UID` (or `SUDO_UID`)."""
    raw_uid = os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID")
    if raw_uid and raw_uid.isdigit():
        uid = int(raw_uid)
        if uid != 0:
            return pwd.getpwuid(uid)
    raise RuntimeError(
        "Could not determine non-root invoking user (PKEXEC_UID not set). "
        "Invoke this orchestrator via pkexec."
    )


def choose_build_parent(user_home: Path) -> tuple[Path, str]:
    """Select `/tmp/maneki-neko-aur` when >= 3 GiB is free, else `<home>/.cache/maneki-neko/aur-builds`."""
    try:
        tmp_free = shutil.disk_usage("/tmp").free
    except OSError:
        tmp_free = 0

    if tmp_free >= MIN_TMP_FREE_BYTES:
        return (
            Path("/tmp/maneki-neko-aur"),
            f"/tmp ({tmp_free // (1024 * 1024)} MiB free)",
        )
    return (
        user_home / ".cache" / "maneki-neko" / "aur-builds",
        "~/.cache fallback (< 3 GiB free in /tmp)",
    )


def _chown_tree_parent(path: Path, uid: int, gid: int, stop_at: Path) -> None:
    """Ensure newly created directories under `stop_at` are owned by `uid:gid`."""
    cur = path
    while cur != stop_at and cur != cur.parent:
        if cur.exists():
            os.chown(cur, uid, gid)
        cur = cur.parent


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Single-pkexec privileged batch installer for StratOS Maneki Neko"
    )
    parser.add_argument("--pacman", nargs="*", default=[], help="Pacman packages to install")
    parser.add_argument(
        "--flatpak-system",
        nargs="*",
        default=[],
        help="Flatpak app IDs to install system-wide (--system)",
    )
    parser.add_argument("--aur", nargs="*", default=[], help="AUR packages to build & batch-install")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    if os.geteuid() != 0:
        print(
            "[ERROR] privileged_batch_installer.py must be run as root via pkexec.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    if not args.pacman and not args.flatpak_system and not args.aur:
        print("[ERROR] No packages specified.", file=sys.stderr, flush=True)
        return 2

    cancelled = False
    active_child: subprocess.Popen[bytes] | None = None
    bridge_server: PacmanBridgeServer | None = None

    def _handle_signal(signum: int, _frame: object) -> None:
        nonlocal cancelled
        cancelled = True
        print(
            f"\n==> Received signal {signum} — cancelling batch and cleaning up...",
            flush=True,
        )
        if active_child is not None and active_child.poll() is None:
            try:
                active_child.terminate()
            except OSError:
                pass

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    overall_failed = False

    def _run_step(cmd: list[str], env: dict[str, str] | None = None) -> int:
        nonlocal active_child
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, env=env)
        active_child = proc
        try:
            return proc.wait()
        finally:
            active_child = None

    # 1. Official Pacman batch (already root -> 0 extra prompts)
    if args.pacman and not cancelled:
        pacman_script = str(INSTALL_SCRIPTS_DIR / "pacmanPackageInstaller.sh")
        rc = _run_step(["bash", pacman_script, *args.pacman])
        if rc != 0:
            overall_failed = True

    # 2. System-wide Flatpak batch (already root -> EUID==0 installs --system, 0 extra prompts)
    if args.flatpak_system and not cancelled:
        flatpak_script = str(INSTALL_SCRIPTS_DIR / "flatpakPackageInstaller.sh")
        rc = _run_step(["bash", flatpak_script, *args.flatpak_system])
        if rc != 0:
            overall_failed = True

    # 3. AUR batch (privilege-dropped yay + ephemeral pacman-only Unix socket bridge -> 0 extra prompts)
    if args.aur and not cancelled:
        if not shutil.which("yay"):
            print("[ERROR] 'yay' AUR helper is not installed.", file=sys.stderr, flush=True)
            overall_failed = True
        elif not shutil.which("runuser"):
            print("[ERROR] 'runuser' utility is not installed.", file=sys.stderr, flush=True)
            overall_failed = True
        else:
            try:
                user_pw = resolve_invoking_user()
            except (RuntimeError, KeyError) as exc:
                print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
                return 1

            user_home = Path(user_pw.pw_dir)
            uid, gid = user_pw.pw_uid, user_pw.pw_gid

            # Sweep any orphaned run-* directories left behind by past crashes/power cuts
            swept = cleanup_orphaned_run_dirs(
                [
                    Path("/tmp/maneki-neko-aur"),
                    user_home / ".cache" / "maneki-neko" / "aur-builds",
                ]
            )
            if swept > 0:
                print(
                    f"==> Cleaned up {swept} orphaned AUR build director{'y' if swept == 1 else 'ies'}.",
                    flush=True,
                )

            build_parent, reason_desc = choose_build_parent(user_home)
            build_parent.mkdir(parents=True, exist_ok=True)
            if str(build_parent).startswith(str(user_home)):
                _chown_tree_parent(build_parent, uid, gid, stop_at=user_home)
            else:
                os.chmod(build_parent, 0o1777)

            run_dir = build_parent / f"run-{os.getpid()}"
            run_dir.mkdir(parents=True, exist_ok=True)
            os.chown(run_dir, uid, gid)
            os.chmod(run_dir, 0o700)

            # Hold exclusive kernel flock on run.lock so orphan GC spares this live run
            lock_fd = os.open(str(run_dir / "run.lock"), os.O_CREAT | os.O_RDWR, 0o600)
            os.chown(run_dir / "run.lock", uid, gid)
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            bridge_dir = Path(tempfile.mkdtemp(prefix=f"maneki-neko-bridge-{os.getpid()}-"))
            os.chmod(bridge_dir, 0o755)
            sock_path = bridge_dir / "pacman.sock"
            client_script = bridge_dir / "pacman_bridge.py"
            write_bridge_client_script(client_script, sock_path)

            aur_targets_list = list(args.aur)
            active_aur_pkg: list[str] = [aur_targets_list[0]]
            built_aur_pkgs: set[str] = set()

            def _match_aur_target(candidate: str) -> str | None:
                for tgt in aur_targets_list:
                    if candidate == tgt or candidate.startswith(f"{tgt}-") or tgt.startswith(candidate):
                        return tgt
                return None

            def _on_pacman_invoke(p_args: list[str]) -> None:
                joined = " ".join(p_args)
                if "-U" in p_args:
                    for tgt in aur_targets_list:
                        if tgt in joined or tgt in built_aur_pkgs:
                            emit_progress(
                                tgt, "aur", "installing", "running", "Installing built package..."
                            )
                elif "-S" in p_args and "--asdeps" in p_args:
                    cur = active_aur_pkg[0]
                    emit_progress(
                        cur, "aur", "downloading", "running", "Installing dependencies..."
                    )

            bridge_server = PacmanBridgeServer(
                socket_path=sock_path,
                target_uid=uid,
                target_gid=gid,
                on_pacman_invoke=_on_pacman_invoke,
            )

            try:
                bridge_server.start()
                print(
                    f"\n==> Building & batch-installing {len(args.aur)} AUR package(s) as '{user_pw.pw_name}' "
                    f"in {run_dir} ({reason_desc})...",
                    flush=True,
                )
                emit_progress(
                    aur_targets_list[0], "aur", "downloading", "running", "Resolving AUR metadata..."
                )

                yay_cmd = [
                    "runuser",
                    "-u",
                    user_pw.pw_name,
                    "--",
                    "env",
                    f"HOME={user_home}",
                    f"XDG_CACHE_HOME={user_home / '.cache'}",
                    f"XDG_CONFIG_HOME={user_home / '.config'}",
                    "yay",
                    "-S",
                    "--builddir",
                    str(run_dir),
                    "--batchinstall",
                    "--cleanafter",
                    "--noconfirm",
                    "--needed",
                    "--sudo",
                    str(client_script),
                    "--sudoflags",
                    "",
                    "--sudoloop=false",
                    "--answerclean",
                    "None",
                    "--answerdiff",
                    "None",
                    "--answeredit",
                    "None",
                    "--noremovemake",
                    "--mflags",
                    "--skippgpcheck",
                    *args.aur,
                ]

                # Stream yay stdout/stderr verbatim (never masking errors!) while observing lifecycle phases
                proc = subprocess.Popen(
                    yay_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                    bufsize=1,
                )
                active_child = proc
                try:
                    assert proc.stdout is not None
                    for raw_line in proc.stdout:
                        sys.stdout.write(raw_line)
                        sys.stdout.flush()

                        m_make = _MAKING_PKG_RE.search(raw_line)
                        if m_make:
                            matched = _match_aur_target(m_make.group(1))
                            if matched:
                                active_aur_pkg[0] = matched
                                emit_progress(matched, "aur", "building", "running", "Building...")
                            continue

                        m_fin = _FINISHED_PKG_RE.search(raw_line)
                        if m_fin:
                            matched = _match_aur_target(m_fin.group(1))
                            if matched:
                                built_aur_pkgs.add(matched)
                                emit_progress(
                                    matched, "aur", "built", "running", "Built — queued for install"
                                )
                            continue

                        if "Retrieving sources..." in raw_line:
                            emit_progress(
                                active_aur_pkg[0],
                                "aur",
                                "downloading",
                                "running",
                                "Downloading sources...",
                            )
                        elif "Starting build()..." in raw_line:
                            emit_progress(
                                active_aur_pkg[0], "aur", "building", "running", "Compiling..."
                            )
                        elif "Entering fakeroot environment..." in raw_line:
                            emit_progress(
                                active_aur_pkg[0], "aur", "building", "running", "Packaging..."
                            )
                    yay_rc = proc.wait()
                finally:
                    active_child = None

                if yay_rc != 0:
                    overall_failed = True
                    salvaged_targets: set[str] = set()
                    # Best-effort salvage: if not cancelled, install any completed .pkg.tar.* archives
                    if not cancelled:
                        built_archives = find_built_pkg_archives(run_dir, args.aur)
                        if built_archives:
                            names = ", ".join(p.name for p in built_archives)
                            print(
                                f"\n==> Partial AUR failure — installing {len(built_archives)} "
                                f"already-built package archive(s): {names}",
                                flush=True,
                            )
                            for arc in built_archives:
                                matched = _match_aur_target(arc.parent.name) or _match_aur_target(arc.name)
                                if matched:
                                    emit_progress(
                                        matched, "aur", "installing", "running", "Installing built package..."
                                    )
                            salvage_rc = _run_step(
                                [
                                    PACMAN_BIN,
                                    "-U",
                                    "--noconfirm",
                                    "--needed",
                                    *[str(p) for p in built_archives],
                                ]
                            )
                            if salvage_rc == 0:
                                for arc in built_archives:
                                    matched = _match_aur_target(arc.parent.name) or _match_aur_target(arc.name)
                                    if matched:
                                        salvaged_targets.add(matched)
                                        emit_progress(matched, "aur", "done", "done", "Installed", 100)
                        for tgt in aur_targets_list:
                            if tgt not in salvaged_targets:
                                emit_progress(tgt, "aur", "failed", "failed", "Build/install failed")
                    else:
                        print("==> AUR installation cancelled by user.", flush=True)
                        for tgt in aur_targets_list:
                            emit_progress(tgt, "aur", "failed", "failed", "Cancelled")
                else:
                    for tgt in aur_targets_list:
                        emit_progress(tgt, "aur", "done", "done", "Installed", 100)
                    print("==> All requested AUR packages built and installed successfully!", flush=True)
            finally:
                # Wait cleanly for any in-flight pacman commit so /var/lib/pacman/db.lck stays clean
                bridge_server.wait_for_active_pacman(timeout=15.0)
                bridge_server.stop()
                shutil.rmtree(bridge_dir, ignore_errors=True)
                try:
                    os.close(lock_fd)
                except OSError:
                    pass
                shutil.rmtree(run_dir, ignore_errors=True)

    return 1 if (overall_failed or cancelled) else 0


if __name__ == "__main__":
    raise SystemExit(main())
