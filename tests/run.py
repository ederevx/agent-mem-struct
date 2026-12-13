#!/usr/bin/env python3
"""agent-mem-struct validation runner: the link guard, then every manifest
module through the pinned test kit.

The kit is vendored whole under `tests/kit/` and verified against its pin
before any module of it is imported; a copy that has drifted cannot be
trusted to schedule the suite. The manifest names modules, not files, so it
is read here: a declared module is checked against the tree in place, and a
`test_*.py` module the manifest forgot is an error rather than a silent gap
in coverage. `link_guard.py` is a helper, not a test, so the module prefix
excludes it and it runs as its own step.

One pool schedules every job under the host's own processor ceiling, each in
a process and scratch tree of its own, and the module documents are combined
in manifest order. Exit codes: 0 when every step passed, 1 when any job,
case, document or cleanup failed.

Usage:
    python3 tests/run.py
"""

import argparse
import os
import shlex
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS)
KIT = os.path.join(TESTS, "kit")

sys.path.insert(0, TESTS)

from kit import verify  # noqa: E402

# What this gate runs must be the kit its owner published, decided before
# any module of it - or of the suite that uses it - is imported.
verify.verify(KIT)

from kit import configuration  # noqa: E402
from kit import environment  # noqa: E402
from kit import pool as scheduler  # noqa: E402
from kit import process as supervisor  # noqa: E402
from kit import result  # noqa: E402

MANIFEST = "manifest.txt"
GUARD = "link_guard.py"
MODULE_PREFIX = "test_"
MODULE_SUFFIX = ".py"
WORKER = os.path.join("kit", "run-unittest.py")
SCRATCH_VARIABLE = "AGENT_MEM_STRUCT_TEST_TMP"
SCRATCH_DEFAULT = os.path.join(os.path.expanduser("~"), ".tmp",
                               "agent-mem-struct-tests")
RUN_PREFIX = "gate-"
SEPARATORS = ("/", "\\")

# Match the identity the suite's seed commits already use. Repository and
# command-line configuration must still be able to select a different author.
GIT_CONFIG = "[user]\n\tname = t\n\temail = t@t\n"
GIT_IDENTITY_VARIABLES = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
)


def git_environment(directory):
    """Give hook-created commits a default identity inside this job."""
    path = os.path.abspath(os.path.join(directory, ".gitconfig"))
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(GIT_CONFIG)
    return {"GIT_CONFIG_GLOBAL": path}


class ManifestError(ValueError):
    """A declared suite that the tree does not match."""


class SuiteManifest:
    """The ordered modules a manifest declares, each checked in place."""

    def __init__(self, path, directory):
        self.path = path
        self.directory = directory

    def load(self):
        """Every declared module, and no test module the tree holds."""
        if os.path.islink(self.path) or not os.path.isfile(self.path):
            raise ManifestError(
                "%s is missing, linked or not a regular file" % (self.path,))
        names = []
        declared = set()
        try:
            with open(self.path, encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError as error:
            raise ManifestError("cannot read %s: %s" % (self.path, error))
        for number, line in enumerate(lines, 1):
            entry = line.split("#", 1)[0].strip()
            if not entry:
                continue
            self._check(entry, number)
            if entry in declared:
                raise ManifestError("%s line %d names %s twice"
                                    % (self.path, number, entry))
            declared.add(entry)
            names.append(entry)
        if not names:
            raise ManifestError("%s declares no modules" % (self.path,))
        omitted = self.omitted(names)
        if omitted:
            raise ManifestError("%s omits test modules: %s"
                                % (self.path, ", ".join(omitted)))
        return tuple(names)

    def omitted(self, names):
        """Test modules the tree holds that the manifest does not declare."""
        declared = {name + MODULE_SUFFIX for name in names}
        try:
            entries = os.listdir(self.directory)
        except OSError as error:
            raise ManifestError("cannot read %s: %s"
                                % (self.directory, error))
        return tuple(sorted(
            entry for entry in entries
            if entry.startswith(MODULE_PREFIX)
            and entry.endswith(MODULE_SUFFIX)
            and entry not in declared))

    def _check(self, entry, number):
        """One declared module: a name of this suite, present as a file."""
        where = "%s line %d" % (self.path, number)
        if (entry in (".", "..") or os.path.isabs(entry)
                or any(separator in entry for separator in SEPARATORS)
                or os.path.splitdrive(entry)[0]):
            raise ManifestError("%s names a path, not a module: %s"
                                % (where, entry))
        if entry.endswith(MODULE_SUFFIX):
            raise ManifestError("%s names a file, not a module: %s"
                                % (where, entry))
        if not entry.startswith(MODULE_PREFIX):
            raise ManifestError("%s names %s, which is not a test module"
                                % (where, entry))
        full = os.path.join(self.directory, entry + MODULE_SUFFIX)
        if os.path.islink(full) or not os.path.isfile(full):
            raise ManifestError("%s names a missing module: %s"
                                % (where, entry))


class Runner:
    """The whole gate: the link guard, then every module through one pool."""

    def __init__(self, directory, settings, scratch_root):
        self.directory = directory
        self.settings = settings
        # The suite's own scratch variable would name one directory for
        # every module; each job gets its own tree instead.
        self.process = supervisor.Process(
            scratch_root, settings,
            environment.JobEnvironment(
                cleared=(SCRATCH_VARIABLE, *GIT_IDENTITY_VARIABLES),
                extra=git_environment))
        self.pool = scheduler.TestPool(process=self.process, settings=settings)

    def run(self):
        """Run both steps in manifest order, report, and return an exit code."""
        names = SuiteManifest(os.path.join(self.directory, MANIFEST),
                              self.directory).load()
        guard = self.pool.run((self._guard_job(),))[0]
        try:
            passed = self._read(guard)
        finally:
            guard_clean = self._release((guard,))
        passed = guard_clean and passed

        outcomes = self.pool.run(self._module_jobs(names))
        measured = []
        try:
            for outcome in outcomes:
                passed = self._read(outcome) and passed
                passed = self._measure(outcome, measured) and passed
        finally:
            modules_clean = self._release(outcomes)
        passed = modules_clean and passed
        total = result.combine(measured) if measured else result.SuiteResult()
        for name in total.failed:
            print("failed: %s" % (name,))
        print()
        print("tests: %d ran, %d passed, %d failed, %d skipped"
              % (total.ran, total.passed, len(total.failed),
                 len(total.skipped)))
        return 0 if passed and not total.failed else 1

    def _guard_job(self):
        """The repository's own lint, as the one command step before tests."""
        return result.Job(
            index=0, name=GUARD,
            command=(sys.executable, os.path.join("tests", GUARD)),
            cwd=REPO, timeout_seconds=self.settings.timeout)

    def _module_jobs(self, names):
        """One unittest worker job per declared module, in order."""
        worker = os.path.join(self.directory, WORKER)
        return tuple(
            result.Job(index=index, name=name,
                       command=(sys.executable, worker, self.directory,
                                name + MODULE_SUFFIX),
                       cwd=REPO, timeout_seconds=self.settings.timeout,
                       kind=result.UNITTEST)
            for index, name in enumerate(names))

    def _read(self, outcome):
        """Print one job's command and output; whether its process passed."""
        print("command: " + shlex.join(outcome.job.command))
        sys.stdout.write(self._log(outcome))
        if outcome.error:
            print("  problem: %s" % (outcome.error,))
        return not outcome.failed

    def _measure(self, outcome, measured):
        """Read one module's document into `measured`; whether it did."""
        try:
            measured.append(result.read_result(outcome))
        except ValueError as error:
            print("  problem: %s" % (error,))
            return False
        return True

    def _release(self, outcomes):
        """Release every job's scratch tree through its owner."""
        passed = True
        for outcome in outcomes:
            try:
                self.process.cleanup(outcome)
            except (OSError, ValueError) as error:
                print("  problem: %s: cleanup: %s"
                      % (outcome.job.name, error))
                passed = False
        return passed

    def _log(self, outcome):
        """A job's own output, newline-terminated for the report."""
        text = ""
        if outcome.log_path:
            try:
                with open(outcome.log_path, encoding="utf-8",
                          errors="replace") as handle:
                    text = handle.read()
            except OSError:
                text = ""
        return text if not text or text.endswith("\n") else text + "\n"


def scratch_parent():
    """The per-user directory a run's scratch trees are created under."""
    parent = os.environ.get(SCRATCH_VARIABLE) or SCRATCH_DEFAULT
    os.makedirs(parent, exist_ok=True)
    return parent


def main(arguments):
    """Run the gate this invocation asked for, and report what it measured."""
    parser = argparse.ArgumentParser(description="Validate agent-mem-struct.")
    parser.parse_args(arguments)
    settings = configuration.Configuration.from_environment()
    scratch_root = tempfile.mkdtemp(prefix=RUN_PREFIX, dir=scratch_parent())
    try:
        status = Runner(TESTS, settings, scratch_root).run()
    finally:
        try:
            os.rmdir(scratch_root)
        except OSError as error:
            print("  problem: cleanup: %s" % (error,), file=sys.stderr)
            status = 1
    print("validation passed" if status == 0 else "validation failed")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
