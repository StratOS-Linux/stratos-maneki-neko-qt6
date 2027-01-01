#!/usr/bin/env python3
"""Automated security & recovery tests for the single-pkexec privileged batch orchestrator."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core.flatpak_repos import (
    FlatpakRemoteSpec,
    build_add_remotes_task,
    get_missing_remotes,
    load_flatpak_remotes,
)
from src.core.runner import TaskRunner, cleanup_orphaned_aur_caches
from src.scripts.installscripts.privileged_batch_installer import (
    PacmanBridgeServer,
    cleanup_orphaned_run_dirs,
    find_built_pkg_archives,
    validate_pacman_argv,
    write_bridge_client_script,
)


def test_pacman_allowlist_validation() -> None:
    """Ensure only `pacman` / `/usr/bin/pacman` with NUL-free string args pass."""
    ok, _ = validate_pacman_argv(["pacman", "-U", "--noconfirm", "/tmp/foo.pkg.tar.zst"])
    assert ok
    ok, _ = validate_pacman_argv(["/usr/bin/pacman", "-S", "--asdeps", "meson"])
    assert ok

    for bad in (
        [],
        ["bash", "-c", "id"],
        ["/bin/sh", "-c", "whoami"],
        ["rm", "-rf", "/"],
        ["sudo", "pacman", "-S", "vim"],
        ["pacman", "bad\x00arg"],
        "pacman -S vim",
    ):
        ok, _reason = validate_pacman_argv(bad)
        assert not ok, f"Expected allowlist to reject: {bad!r}"
    print("[PASS] Pacman-only allowlist validation verified.")


def test_socket_bridge_roundtrip_and_security() -> None:
    """Verify live Unix socket bridge streams stdout/stderr/rc and rejects non-pacman commands."""
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        sock_path = tmp / "pacman.sock"
        client_script = tmp / "pacman_bridge.py"
        write_bridge_client_script(client_script, sock_path)

        # Mock runner echoes args to stdout/stderr so we test the real socket protocol without root
        def mock_runner(exec_argv: list[str]) -> subprocess.Popen[bytes]:
            return subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    "import sys; print('OUT:' + ' '.join(sys.argv[1:])); "
                    "print('ERR:ok', file=sys.stderr); sys.exit(42 if '--fail' in sys.argv else 0)",
                    *exec_argv,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        uid = os.getuid()
        gid = os.getgid()
        server = PacmanBridgeServer(
            socket_path=sock_path,
            target_uid=uid,
            target_gid=gid,
            command_runner=mock_runner,
        )
        server.start()
        try:
            # 1. Valid pacman command succeeds & streams stdout + stderr cleanly
            res = subprocess.run(
                [str(client_script), "pacman", "-U", "--noconfirm", "demo.pkg.tar.zst"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert res.returncode == 0, f"Unexpected rc={res.returncode}, err={res.stderr}"
            assert "OUT:/usr/bin/pacman -U --noconfirm demo.pkg.tar.zst" in res.stdout
            assert "ERR:ok" in res.stderr

            # 2. Propagates non-zero pacman exit codes accurately
            res_fail = subprocess.run(
                [str(client_script), "pacman", "--fail"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert res_fail.returncode == 42

            # 3. Non-pacman command is rejected with exit code 126
            res_bad = subprocess.run(
                [str(client_script), "bash", "-c", "echo pwned"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            assert res_bad.returncode == 126
            assert "pwned" not in res_bad.stdout
            assert "not permitted" in res_bad.stderr
        finally:
            server.stop()
            assert not sock_path.exists()

    # 4. Verify SO_PEERCRED rejects mismatched UIDs
    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        sock_path = tmp / "pacman_unauth.sock"
        client_script = tmp / "pacman_bridge.py"
        write_bridge_client_script(client_script, sock_path)

        wrong_uid = os.getuid() + 12345
        server = PacmanBridgeServer(
            socket_path=sock_path,
            target_uid=wrong_uid,
            target_gid=os.getgid(),
            command_runner=mock_runner,
        )
        server.start()
        try:
            res_unauth = subprocess.run(
                [str(client_script), "pacman", "-V"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if os.geteuid() != 0:
                assert res_unauth.returncode == 126
                assert "unauthorized UID" in res_unauth.stderr
        finally:
            server.stop()

    print("[PASS] Ephemeral Unix socket bridge (SO_PEERCRED, allowlist, stdout/stderr/exit framing) verified.")


def test_partial_build_salvage_discovery() -> None:
    """Verify completed .pkg.tar.* archives are found while .part/.sig/-debug- are ignored."""
    with tempfile.TemporaryDirectory() as tmp_str:
        build_dir = Path(tmp_str)
        lw_dir = build_dir / "librewolf-bin"
        gs_dir = build_dir / "gnome-shell-extension-gsconnect"
        fail_dir = build_dir / "vlc-git"
        for d in (lw_dir, gs_dir, fail_dir):
            d.mkdir(parents=True)

        good1 = lw_dir / "librewolf-bin-135.0-1-x86_64.pkg.tar.zst"
        good2 = gs_dir / "gnome-shell-extension-gsconnect-58-1-any.pkg.tar.zst"
        debug_pkg = gs_dir / "gnome-shell-extension-gsconnect-debug-58-1-any.pkg.tar.zst"
        sig_file = lw_dir / "librewolf-bin-135.0-1-x86_64.pkg.tar.zst.sig"
        part_file = fail_dir / "vlc-git-4.0-1-x86_64.pkg.tar.zst.part"

        for f in (good1, good2, debug_pkg, sig_file, part_file):
            f.write_bytes(b"mock")

        found = find_built_pkg_archives(
            build_dir,
            ["librewolf-bin", "gnome-shell-extension-gsconnect", "vlc-git"],
        )
        assert found == [good1, good2], f"Unexpected salvaged archives: {found}"
    print("[PASS] Partial-build .pkg.tar.* archive salvage filtering verified.")


def test_flock_orphan_sweeper() -> None:
    """Verify unlocked dead run-* dirs are swept while actively locked run-* dirs are spared."""
    with tempfile.TemporaryDirectory() as tmp_str:
        fake_home = Path(tmp_str)
        cache_base = fake_home / ".cache" / "maneki-neko" / "aur-builds"
        dead_run = cache_base / "run-99999"
        live_run = cache_base / "run-88888"
        dead_run.mkdir(parents=True)
        live_run.mkdir(parents=True)

        # Simulate leftover files from a power failure
        (dead_run / "run.lock").write_text("", encoding="utf-8")
        (dead_run / "stale.pkg.tar.zst").write_bytes(b"orphan")

        # Hold active flock on live_run/run.lock
        live_lock_fd = os.open(str(live_run / "run.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(live_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            removed = cleanup_orphaned_run_dirs([cache_base])
            assert removed == 1, f"Expected 1 dead run removed, got {removed}"
            assert not dead_run.exists(), "Unlocked orphaned run dir must be deleted"
            assert live_run.exists(), "Actively flock-locked run dir must be spared"

            # Recreate another dead orphan and test runner.cleanup_orphaned_aur_caches(user_home=...)
            dead_run2 = cache_base / "run-77777"
            dead_run2.mkdir(parents=True)
            (dead_run2 / "leftover.txt").write_text("x", encoding="utf-8")
            removed2 = cleanup_orphaned_aur_caches(user_home=fake_home)
            assert removed2 >= 1
            assert not dead_run2.exists()
            assert live_run.exists()
        finally:
            os.close(live_lock_fd)

        # Once unlocked, live_run is now cleanly sweepable
        removed3 = cleanup_orphaned_run_dirs([cache_base])
        assert removed3 == 1
        assert not live_run.exists()

    print("[PASS] Kernel flock orphan build directory sweeper verified.")


def test_single_pkexec_batch_count() -> None:
    """Verify at most 1 root TaskCommand is generated for any mix of Pacman/System-Flatpak/AUR."""
    # Mixed: Pacman + System Flatpak + 3 AUR -> exactly 1 root task
    tasks = TaskRunner.build_package_tasks(
        [
            ("Firefox", "pacman", "firefox"),
            ("OnlyOffice", "flatpak", "org.onlyoffice.desktopeditors"),
            ("LibreWolf", "aur", "librewolf-bin"),
            ("GSConnect", "aur", "gnome-shell-extension-gsconnect"),
            ("Brave", "aur", "brave-bin"),
        ],
        system_wide_flatpak=True,
    )
    root_tasks = [t for t in tasks if t.requires_root]
    assert len(root_tasks) == 1
    assert len(tasks) == 1

    # User-only Flatpak + StratMacs -> 0 root tasks
    tasks_user = TaskRunner.build_package_tasks(
        [
            ("OnlyOffice", "flatpak", "org.onlyoffice.desktopeditors"),
            ("StratMacs", "script", "stratmacs_installer"),
        ],
        system_wide_flatpak=False,
    )
    assert all(not t.requires_root for t in tasks_user)
    print("[PASS] Single-pkexec prompt count guarantee (max 1 root task, 0 for user-only) verified.")


def test_flatpak_repos_json_and_tasks() -> None:
    """Verify data/flatpak_repos.json loading, missing detection, and system/user remote-add tasks."""
    remotes = load_flatpak_remotes()
    assert any(r.id == "flathub" and "flathub.flatpakrepo" in r.url for r in remotes), (
        f"Expected flathub entry in data/flatpak_repos.json, got {remotes}"
    )

    # Missing when not in configured set, hidden when already configured
    missing_none = get_missing_remotes(remotes, system_wide=False, configured_override=set())
    assert [r.id for r in missing_none] == ["flathub"]
    missing_all = get_missing_remotes(remotes, system_wide=False, configured_override={"flathub"})
    assert missing_all == []

    # Single remote: --user (requires_root=False) vs --system (requires_root=True)
    t_user = build_add_remotes_task(missing_none, system_wide=False)
    assert t_user is not None and t_user.requires_root is False
    assert t_user.program == "flatpak"
    assert t_user.args[:3] == ["remote-add", "--if-not-exists", "--user"]
    assert "flathub" in t_user.args

    t_sys = build_add_remotes_task(missing_none, system_wide=True)
    assert t_sys is not None and t_sys.requires_root is True
    assert t_sys.display_command().startswith("pkexec ")
    assert t_sys.args[:3] == ["remote-add", "--if-not-exists", "--system"]

    # Future-proof multi-repo check (e.g. Flathub + custom StratOS repo in JSON) -> 1 coalesced task
    custom_remotes = [
        remotes[0],
        FlatpakRemoteSpec(
            id="stratos-flatpak",
            name="StratOS Repo",
            url="https://repo.stratos-linux.org/flatpak/stratos.flatpakrepo",
        ),
    ]
    t_multi = build_add_remotes_task(custom_remotes, system_wide=True)
    assert t_multi is not None and t_multi.requires_root is True
    assert t_multi.program == "bash" and t_multi.args[0] == "-c"
    assert "flathub" in t_multi.args[1] and "stratos-flatpak" in t_multi.args[1]
    print("[PASS] Data-driven Flatpak repos (data/flatpak_repos.json, system/user tasks, multi-repo coalescing) verified.")


def main() -> int:
    print("=== StratOS Maneki Neko — Single-pkexec Batch Orchestrator Test Suite ===")
    test_pacman_allowlist_validation()
    test_socket_bridge_roundtrip_and_security()
    test_partial_build_salvage_discovery()
    test_flock_orphan_sweeper()
    test_single_pkexec_batch_count()
    test_flatpak_repos_json_and_tasks()
    print("=== ALL BATCH ORCHESTRATOR TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
