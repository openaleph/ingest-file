import time

from ingestors.exc import ProcessingException
from ingestors.support.shell import ShellSupport

from .support import TestCase


class ShellSupportTest(TestCase):
    def test_exec_command(self):
        ShellSupport().exec_command("sh", "-c", "echo out; echo err >&2")

    def test_exec_command_fails(self):
        with self.assertRaises(ProcessingException):
            ShellSupport().exec_command("sh", "-c", "exit 3")

    def test_exec_command_left_behind_child(self):
        # the command exits at once, the process it forked lives on and keeps
        # the output pipes open. That must not hold up the caller.
        started = time.monotonic()
        ShellSupport().exec_command("sh", "-c", "sleep 30 & exit 0")
        self.assertLess(time.monotonic() - started, 10)

    def test_exec_command_timeout(self):
        shell = ShellSupport()
        shell.COMMAND_TIMEOUT = 1
        with self.assertRaises(ProcessingException):
            shell.exec_command("sleep", "30")
