"""Tests for the `dsh` wrapper that reports a hook bridge which cannot match the runtime.

The wrapper is a shell function, so it is exercised the way a shell reads it: `zsh -f` sources the
tracked file and calls `dsh`, with a stand-in `dsh` earlier on `PATH` and a throwaway `HOME` holding
the profile tree. `-f` keeps the caller's `~/.zshenv` out of the run, which could otherwise put the
real binary back in front of the stand-in.

The wait has three outcomes, so it has three cases, each on a pseudo-terminal: a pipe on stdin
with a terminal on stderr must not wait and must keep the caller's input; a terminal on stdin with a
file on stderr must not hang either; and both ends on a terminal must wait, which is proved by the
process still running until Enter arrives. The other cases run in their own session with no
controlling terminal at all.

Cases that need a pty skip where none can be opened, saying so: some sandboxes have none.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "tools" / "hook-liveness" / "dsh.zsh"
STAND_IN = """#!/bin/sh
# A stand-in for the real dsh: it records the call, keeps any stdin, and reports a version.
# --version drains a piped stdin too, so a probe that stopped closing it would lose the payload.
echo "standin-ran" >> "$DSH_STANDIN_LOG"
if [ "$1" = "--version" ]; then
    [ -t 0 ] || cat > /dev/null
    cat "$DSH_STANDIN_VERSION" 2>/dev/null
else
    cat > "$DSH_STANDIN_STDIN"
fi
exit 0
"""
BRIDGE = "node_modules/@deepseek-ai/dsh-hooks-claude-code/package.json"
WARNING = "DSH hook bridge mismatch"
PROMPT = "Press Enter to run anyway"
UNREADABLE = "unreadable"
MISSING = [name for name in ("zsh", "node") if shutil.which(name) is None]


@unittest.skipIf(MISSING, "missing: " + ", ".join(MISSING))
class WrapperTest(unittest.TestCase):
    """The warnings the wrapper prints, and the three ways its wait must behave."""

    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)

        self.home = self.workspace / "home"
        self.bin = self.workspace / "bin"
        self.bin.mkdir()

        stand_in = self.bin / "dsh"
        stand_in.write_text(STAND_IN, encoding="utf-8")
        stand_in.chmod(0o755)

        self.version_file = self.workspace / "runtime-version"
        self.version_file.write_text("0.3.0-rc.1\n", encoding="utf-8")

        self.log = self.workspace / "ran"
        self.stdin_file = self.workspace / "stdin"

    def add_profile(self, name: str, version: str) -> Path:
        """A profile holding a bridge package at the version given."""
        package = self.home / ".dsh" / "profiles" / name / BRIDGE
        package.parent.mkdir(parents=True, exist_ok=True)
        package.write_text(f'{{"name": "bridge", "version": "{version}"}}', encoding="utf-8")

        return package

    def environment(self, bridge: Path | None = None) -> dict:
        environment = dict(os.environ)
        environment["PATH"] = f"{self.bin}{os.pathsep}{environment['PATH']}"
        environment["HOME"] = str(self.home)

        environment["DSH_STANDIN_LOG"] = str(self.log)
        environment["DSH_STANDIN_STDIN"] = str(self.stdin_file)
        environment["DSH_STANDIN_VERSION"] = str(self.version_file)

        environment.pop("DSH_HOOK_BRIDGE", None)

        if bridge is not None:
            environment["DSH_HOOK_BRIDGE"] = str(bridge)

        return environment

    def command(self, *arguments: str) -> list[str]:
        call = " ".join(arguments) if arguments else "--version"

        return ["zsh", "-f", "-c", f'source "{WRAPPER}"; dsh {call}']

    def run_piped(
        self, *arguments: str, stdin: str = "", bridge: Path | None = None
    ) -> subprocess.CompletedProcess:
        """Both ends on pipes, and no controlling terminal: the ordinary test run."""
        return subprocess.run(
            self.command(*arguments),
            input=stdin,
            capture_output=True,
            text=True,
            env=self.environment(bridge),
            cwd=self.workspace,
            start_new_session=True,
            check=False,
            timeout=30,
        )

    def open_pty(self) -> tuple[int, int]:
        """A pseudo-terminal pair, or a skip where the platform allows none."""
        try:
            import pty  # Imported here: Windows has no termios, and the module must still load.

            master, slave = pty.openpty()

        except (ImportError, OSError) as error:
            self.skipTest(f"no pty available: {error}")

        self.addCleanup(os.close, master)

        return master, slave

    def start_terminal(self, master: int) -> tuple[threading.Thread, list[bytes]]:
        """Collect what the terminal side receives, while the child still holds it.

        Reading the master after the child exits returns nothing on macOS, so the collection has to
        run beside the child rather than after it.
        """
        chunks: list[bytes] = []

        def collect() -> None:
            while True:
                try:
                    chunk = os.read(master, 4096)

                except OSError:
                    break

                if not chunk:
                    break

                chunks.append(chunk)

        thread = threading.Thread(target=collect, daemon=True)
        thread.start()

        return thread, chunks

    def terminal_text(self, thread: threading.Thread, chunks: list[bytes]) -> str:
        """Everything the terminal side received, once the reader has finished."""
        thread.join(timeout=10)

        return b"".join(chunks).decode("utf-8", "replace")

    def wait_for_terminal(self, chunks: list[bytes], wanted: str, deadline: float = 5.0) -> str:
        """The terminal output once it holds what the wrapper should have written."""
        stop = time.monotonic() + deadline

        while time.monotonic() < stop:
            seen = b"".join(list(chunks)).decode("utf-8", "replace")

            if wanted in seen:
                return seen

            time.sleep(0.02)

        return b"".join(list(chunks)).decode("utf-8", "replace")

    def assert_the_command_ran(self) -> None:
        """The probe runs the binary once to read its version, and the call runs it again."""
        self.assertEqual(self.log.read_text(encoding="utf-8").count("standin-ran"), 2)

    def test_a_pipe_on_stdin_with_a_terminal_on_stderr_does_not_wait(self) -> None:
        self.add_profile("web", "0.2.2-rc.5")
        master, slave = self.open_pty()
        process = subprocess.Popen(
            self.command("consume"),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=slave,
            env=self.environment(),
            cwd=self.workspace,
            start_new_session=True,
        )
        reader, chunks = self.start_terminal(master)
        os.close(slave)

        process.communicate(input=b"payload line\n", timeout=30)
        terminal = self.terminal_text(reader, chunks)

        self.assertEqual(process.returncode, 0)
        self.assertIn(WARNING, terminal)
        self.assertNotIn(PROMPT, terminal)
        self.assertEqual(
            self.stdin_file.read_text(encoding="utf-8").strip(), "payload line", "input was eaten"
        )
        self.assert_the_command_ran()

    def test_a_matching_bridge_stays_silent(self) -> None:
        self.add_profile("web", "0.3.0-rc.1")
        result = self.run_piped()

        self.assertEqual(result.returncode, 0)
        self.assertNotIn(WARNING, result.stderr)
        self.assert_the_command_ran()

    def test_a_stale_profile_warns_even_when_another_matches(self) -> None:
        self.add_profile("web", "0.3.0-rc.1")
        self.add_profile("acp", "0.2.2-rc.5")
        result = self.run_piped()

        self.assertIn(WARNING, result.stderr)
        self.assertIn("0.2.2-rc.5", result.stderr)
        self.assertIn("(acp)", result.stderr)
        self.assert_the_command_ran()

    def test_an_unreadable_bridge_warns_rather_than_passing(self) -> None:
        result = self.run_piped()

        self.assertIn(WARNING, result.stderr)
        self.assertIn(f"bridge={UNREADABLE} (no profile holds a bridge)", result.stderr)
        self.assert_the_command_ran()

    def test_a_bridge_without_a_version_warns(self) -> None:
        package = self.add_profile("web", "0.3.0-rc.1")
        package.write_text('{"name": "bridge"}', encoding="utf-8")
        result = self.run_piped()

        self.assertIn(WARNING, result.stderr)
        self.assertIn(f"bridge={UNREADABLE} (web)", result.stderr)
        self.assert_the_command_ran()

    def test_a_half_installed_bridge_warns_even_when_another_matches(self) -> None:
        self.add_profile("web", "0.3.0-rc.1")
        self.add_profile("empty", "0.3.0-rc.1").unlink()
        dangling = self.add_profile("dangling", "0.3.0-rc.1").parent
        shutil.rmtree(dangling)
        dangling.symlink_to(self.workspace / "gone")
        result = self.run_piped()

        self.assertIn(f"bridge={UNREADABLE} (empty)", result.stderr)
        self.assertIn(f"bridge={UNREADABLE} (dangling)", result.stderr)
        self.assertNotIn("(web)", result.stderr)
        self.assert_the_command_ran()

    def test_an_unreadable_runtime_warns_too(self) -> None:
        self.add_profile("web", "0.3.0-rc.1")
        self.version_file.unlink()
        result = self.run_piped()

        self.assertIn(WARNING, result.stderr)
        self.assertIn(f"runtime={UNREADABLE}", result.stderr)
        self.assert_the_command_ran()

    def test_a_relative_override_is_read_as_a_file(self) -> None:
        package = self.add_profile("acp", "0.2.2-rc.5")
        relative = package.relative_to(self.workspace)
        result = self.run_piped(bridge=Path(relative))

        self.assertIn(WARNING, result.stderr)
        self.assertIn("0.2.2-rc.5", result.stderr)
        self.assertIn(f"({(self.workspace / relative).resolve()})", result.stderr)
        self.assertNotIn(f"bridge={UNREADABLE}", result.stderr)

    def test_a_file_on_stderr_does_not_hang(self) -> None:
        """Stdin is a terminal here, so only the check on stderr keeps the wrapper from waiting."""
        self.add_profile("web", "0.2.2-rc.5")
        master, slave = self.open_pty()
        log_file = self.workspace / "stderr"
        with log_file.open("w", encoding="utf-8") as handle:
            process = subprocess.Popen(
                self.command(),
                stdin=slave,
                stdout=subprocess.DEVNULL,
                stderr=handle,
                env=self.environment(),
                cwd=self.workspace,
                start_new_session=True,
            )

        os.close(slave)

        try:
            returncode = process.wait(timeout=10)

        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            self.fail("the wrapper waited on a prompt that only the file could show")

        written = log_file.read_text(encoding="utf-8")

        self.assertEqual(returncode, 0)
        self.assertIn(WARNING, written)
        self.assertNotIn(PROMPT, written)
        self.assert_the_command_ran()

    def test_two_terminals_wait_for_enter(self) -> None:
        self.add_profile("web", "0.2.2-rc.5")
        master, slave = self.open_pty()
        process = subprocess.Popen(
            self.command(),
            stdin=slave,
            stdout=subprocess.DEVNULL,
            stderr=slave,
            env=self.environment(),
            cwd=self.workspace,
            start_new_session=True,
        )
        reader, chunks = self.start_terminal(master)
        os.close(slave)

        self.assertIn(PROMPT, self.wait_for_terminal(chunks, PROMPT), "no prompt appeared")
        self.assertIsNone(process.poll(), "the wrapper did not wait after its prompt")
        os.write(master, b"\n")

        self.assertEqual(process.wait(timeout=30), 0)
        self.assertIn(PROMPT, self.terminal_text(reader, chunks))
        self.assert_the_command_ran()
