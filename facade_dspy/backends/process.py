"""Running a model CLI as a child process that can always be stopped.

A CLI (Claude Code, OpenCode) starts processes of its own that inherit its output pipes. Killing only the
CLI leaves them holding the pipes open, and reading the pipes to the end then waits forever. So the CLI is
started in its own process group, the whole group is killed, and the last read of its output is bounded.
"""

import os
import signal
import subprocess

DRAIN_SECONDS = 10


def group_options():
    """Popen options that start the child in a new process group (and without a window on Windows)."""
    if os.name == 'nt':
        return dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    return dict(start_new_session=True)


def kill_tree(proc):
    """Kill the child and every process it started."""
    try:
        if os.name == 'nt':
            subprocess.run(
                ['taskkill', '/T', '/F', '/PID', str(proc.pid)],
                capture_output=True,
                timeout=DRAIN_SECONDS,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def drain(proc, stdout='', stderr=''):
    """(stdout, stderr) left in the pipes of a killed child, waiting at most DRAIN_SECONDS. A pipe still
    held open by a process that escaped the kill is closed (POSIX) or abandoned (Windows); what was read so
    far is kept."""
    try:
        out, err = proc.communicate(timeout=DRAIN_SECONDS)
        return out or stdout, err or stderr
    except subprocess.TimeoutExpired as late:
        if os.name == 'nt':
            # communicate reads in daemon threads there, and closing a pipe they are reading would wait for
            # them: they are left to end with the process that holds the pipe.
            return _text(late.stdout) or stdout, _text(late.stderr) or stderr
        for pipe in (proc.stdout, proc.stderr, proc.stdin):
            try:
                if pipe:
                    pipe.close()
            except OSError:
                pass
        return _text(late.stdout) or stdout, _text(late.stderr) or stderr


def stop(proc, stdout='', stderr=''):
    """Kill the child's process tree and return its remaining output (drain)."""
    kill_tree(proc)
    return drain(proc, stdout, stderr)


def _text(value):
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    return value or ''
