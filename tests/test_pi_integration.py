#!/usr/bin/env python3
"""Pi bridge and installer tests for the root-memory integration."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hooks" / "root-memory-context.py"
PI_MANAGER = REPO / "hooks" / "pi" / "manage.py"
EXTENSION_TEMPLATE = REPO / "hooks" / "pi" / "root-memory-extension.ts"
PACKAGE_ENTRY = REPO / "extensions" / "agent-mem-struct.ts"
PACKAGE_MANIFEST = REPO / "package.json"


def js_safe(value: str) -> str:
    """The spelling the installer bakes into the TS bridge (forward slashes)."""
    return value.replace(os.sep, "/")
SCRATCH_ROOT = Path(
    os.environ.get(
        "AGENT_MEM_STRUCT_TEST_TMP",
        str(Path.home() / ".tmp" / "agent-mem-struct-tests"),
    )
)
# The session-start leftovers report scans the scratch root, so keep the suite
# off the shared ~/.tmp: an empty owned root keeps the pointer tests exact and
# lets an individual test point AMS_SCRATCH_ROOT at its own tree.
SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
os.environ["AMS_SCRATCH_ROOT"] = tempfile.mkdtemp(
    prefix="ams-hook-scratch-", dir=SCRATCH_ROOT
)


def make_shared(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "MEMORY.md").write_text(
        "# Shared\n\n**Scope:** *\n\n## Mandatory conventions\n\n- Verify first.\n",
        encoding="utf-8",
    )
    return path.resolve()


def make_home(path: Path, shared: Path | None = None) -> tuple[Path, Path]:
    if shared is None:
        shared = make_shared(path.parent / f"{path.name} shared memory")
    (path / "memory").mkdir(parents=True)
    (path / "memory" / "MEMORY.md").write_text(
        f"Structure-Version: test-v1\nStructure: ../STRUCTURE.md\nShared: {shared}\n\n# Root\n",
        encoding="utf-8",
    )
    (path / "RULES.md").write_text(
        "# Memory rules\n\n1. **Keep continuity.** Read the agent root header first.\n",
        encoding="utf-8",
    )
    (path / "STRUCTURE.md").write_text("Structure-Version: test-v1\n", encoding="utf-8")
    local = path / "memory" / "local"
    local.mkdir()
    (local / "MEMORY.md").write_text(
        "# Local\n\n**Scope:** this agent\n\n## Mandatory conventions\n\n(none)\n",
        encoding="utf-8",
    )
    return path, shared


def git_run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), text=True, capture_output=True, check=False
    )


def source_digest(path: Path) -> str:
    """The receipt digest of one convention source: the text the hook reads."""
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def load_hook_module(name: str):
    """Import one hook module directly for a deterministic unit-level call."""
    hooks = str(REPO / "hooks")
    if hooks not in sys.path:
        sys.path.insert(0, hooks)
    spec = importlib.util.spec_from_file_location(name, REPO / "hooks" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_git_shared(origin: Path, shared: Path) -> Path:
    """Build a Git-backed shared root with an origin the clone can pull from."""
    origin.mkdir(parents=True)
    git_run("init", "--bare", "-b", "main", cwd=origin)
    seed = origin.parent / f"{origin.name}-seed"
    seed.mkdir()
    git_run("init", "-b", "main", cwd=seed)
    (seed / "MEMORY.md").write_text(
        "# Shared\n\n**Scope:** *\n\n## Mandatory conventions\n\n- Verify first.\n",
        encoding="utf-8",
    )
    git_run("add", "MEMORY.md", cwd=seed)
    git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "seed", cwd=seed)
    git_run("remote", "add", "origin", str(origin), cwd=seed)
    git_run("push", "-u", "origin", "main", cwd=seed)
    git_run("clone", str(origin), str(shared), cwd=shared.parent)
    return shared.resolve()


def raw_invoke(
    home: Path, event: dict[str, object], *, canonical_root: Path | None = None,
    config_home: Path | None = None, agent: str = "pi", bridge: bool = False,
) -> subprocess.CompletedProcess[str]:
    """One hook event exactly as sent, with no test-side protocol around it."""
    command = [sys.executable, str(HOOK), "--agent", agent, "--home", str(home)]
    command.extend(("--canonical-root", str(canonical_root or home)))
    if config_home is not None:
        command.extend(("--config-home", str(config_home)))
    if bridge:
        # The transport a result-reporting host declares on its invocation.
        command.append("--bridge-results")
    return subprocess.run(
        command, input=json.dumps(event), text=True, capture_output=True, check=False,
    )


def update_preview(result: subprocess.CompletedProcess[str]) -> dict | None:
    """The computed plan a refusal carries, or None without one."""
    try:
        text = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    start = text.find("```json\n")
    if start < 0:
        return None
    start += len("```json\n")
    end = text.find("\n```", start)
    if end < 0:
        return None
    try:
        preview = json.loads(text[start:end])
    except json.JSONDecodeError:
        return None
    return preview if isinstance(preview, dict) else None


def invoke_pi(
    home: Path, event: dict[str, object], *, canonical_root: Path | None = None,
    config_home: Path | None = None, audited: bool = True, agent: str = "pi",
    bridge: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run one hook event, completing the acknowledgement for a memory update.

    A memory update is applied only after its caller acknowledged its own
    convention audit, so a test that submits one goes through the same two calls
    an agent must make: the first refusal carries the computed change, the
    commit message and the governing documents, and the second call carries
    `conventions_audited: true`. `audited=False` sends one raw event instead, for
    the tests that check the gate itself.
    """
    name = event.get("hook_event_name")
    if name != "MemoryUpdate" or not audited:
        return raw_invoke(
            home, event, canonical_root=canonical_root, config_home=config_home,
            agent=agent, bridge=bridge,
        )
    event = dict(event)
    event.setdefault("session_id", "pi-session")
    event.setdefault("turn_id", "turn-1")
    first = raw_invoke(
        home, event, canonical_root=canonical_root, config_home=config_home,
        agent=agent, bridge=bridge,
    )
    preview = update_preview(first)
    if preview is None:
        return first
    acknowledged = dict(event)
    acknowledged["conventions_audited"] = True
    return raw_invoke(
        home, acknowledged, canonical_root=canonical_root,
        config_home=config_home, agent=agent,
    )


def read_source_files(
    home: Path, shared: Path, session: str = "pi-session", turn: str = "turn-1"
) -> None:
    """Open every required convention source the way the read tool must."""
    for path in (
        home / "memory" / "MEMORY.md",
        home / "RULES.md",
        home / "memory" / "local" / "MEMORY.md",
        shared / "MEMORY.md",
    ):
        invoke_pi(home, {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": turn,
            "tool_name": "read",
            "tool_input": {"path": str(path)},
            "cwd": str(home),
        })


def record_tree_pi(
    home: Path,
    shared: Path,
    session: str = "pi-session",
    turn: str = "turn-1",
    command: str | None = None,
    tool_name: str = "Bash",
    cwd: Path | None = None,
    escape: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Read the declared shared structure through a `tree`/fallback shell call."""
    event: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "session_id": session,
        "turn_id": turn,
        "tool_name": tool_name,
        "tool_input": {"command": command or f"tree {shared}"},
        "cwd": str(cwd if cwd is not None else home),
    }
    if escape:
        event["pi_gate_escape"] = True
    return invoke_pi(home, event)


def read_conventions(
    home: Path, shared: Path, session: str = "pi-session", turn: str = "turn-1",
    command: str | None = None,
) -> None:
    """Read every source and the declared shared tree; the gate then opens."""
    read_source_files(home, shared, session=session, turn=turn)
    record_tree_pi(home, shared, session=session, turn=turn, command=command)


class PiHookTests(unittest.TestCase):
    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-pi-", dir=SCRATCH_ROOT))
        self.home, self.shared = make_home(self.temp / "home")

    def output(self, result: subprocess.CompletedProcess[str]) -> dict:
        return json.loads(result.stdout)

    def test_session_start_points_at_pre_memory_instead_of_the_bundle(self) -> None:
        result = invoke_pi(self.home, {
            "hook_event_name": "SessionStart",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "source": "startup",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.output(result)["hookSpecificOutput"]
        self.assertEqual(body["hookEventName"], "SessionStart")
        context = body["additionalContext"]
        # Only a one-line pointer; the conventions load through pre_memory.
        self.assertIn("pre_memory", context)
        self.assertNotIn("\n", context)
        for body_text in ("## Mandatory conventions", "Verify first.", "--- BEGIN"):
            self.assertNotIn(body_text, context)
        reminder = invoke_pi(self.home, {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "pi-session",
            "turn_id": "turn-2",
        })
        reminder_context = self.output(reminder)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(reminder_context, context)

    def test_turn_reminder_is_only_the_one_line_pointer(self) -> None:
        reminder = invoke_pi(self.home, {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        context = self.output(reminder)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("pre_memory", context)
        self.assertNotIn("\n", context)
        self.assertNotIn("git pull --ff-only", context)
        self.assertNotIn("Before settling", context)
        self.assertNotIn("Pi keeps no native memory store", context)

    def write(self, target: Path, session: str = "pi-session") -> dict[str, object]:
        return {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": "turn-1",
            "tool_name": "write",
            "cwd": str(self.temp),
            "tool_input": {"path": str(target), "content": "x"},
        }

    def pre_memory(self) -> None:
        loaded = invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(loaded.returncode, 0, loaded.stderr)

    def read(self, path: Path) -> None:
        invoke_pi(self.home, {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "tool_name": "read",
            "tool_input": {"path": str(path)},
            "cwd": str(self.home),
        })

    def requires_read_leaf(self, *requires: str) -> tuple[Path, Path, Path]:
        """A shared group leaf whose frontmatter requires a sibling guide."""
        group = self.shared / "submemory" / "grp"
        nodes = group / "nodes" / "port"
        nodes.mkdir(parents=True)
        manifest = group / "MEMORY.md"
        manifest.write_text(
            "# Group\n\n**Scope:** grp\n\n## Mandatory conventions\n\n(none)\n",
            encoding="utf-8",
        )
        guide = nodes / "guide.md"
        guide.write_text("# Guide\n\nPort carefully.\n", encoding="utf-8")
        listed = "".join(f"  - {name}\n" for name in (requires or ("guide.md",)))
        leaf = nodes / "fix.md"
        leaf.write_text(f"---\nrequires_read:\n{listed}---\n# Fix\n", encoding="utf-8")
        return manifest, guide, leaf

    def decision(self, target: Path) -> tuple[str, str]:
        result = invoke_pi(self.home, self.write(target))
        if not result.stdout.strip():
            return "allow", ""
        body = self.output(result)["hookSpecificOutput"]
        return body["permissionDecision"], body["permissionDecisionReason"]

    def test_requires_read_leaf_is_writable_once_its_prerequisite_is_read(self) -> None:
        manifest, guide, leaf = self.requires_read_leaf()
        self.pre_memory()
        read_conventions(self.home, self.shared)
        self.read(manifest)
        decision, reason = self.decision(leaf)
        self.assertEqual(decision, "deny")
        # Before the fix this was PREMEMORY_DENIAL no matter what was read.
        self.assertNotIn("call pre_memory first", reason)
        self.assertIn(f"- read: {guide}", reason)
        self.read(guide)
        self.assertEqual(self.decision(leaf), ("allow", ""))

    def test_changed_prerequisite_re_requires_its_read(self) -> None:
        manifest, guide, leaf = self.requires_read_leaf()
        self.pre_memory()
        read_conventions(self.home, self.shared)
        self.read(manifest)
        self.read(guide)
        self.assertEqual(self.decision(leaf), ("allow", ""))
        guide.write_text(guide.read_text(encoding="utf-8") + "Changed.\n", encoding="utf-8")
        decision, reason = self.decision(leaf)
        self.assertEqual(decision, "deny")
        self.assertIn(f"- read: {guide}", reason)
        self.read(guide)
        self.assertEqual(self.decision(leaf), ("allow", ""))

    def test_transitive_prerequisite_must_also_be_read(self) -> None:
        manifest, guide, leaf = self.requires_read_leaf()
        deeper = guide.parent / "deeper.md"
        deeper.write_text("# Deeper\n", encoding="utf-8")
        guide.write_text("---\nrequires_read:\n  - deeper.md\n---\n# Guide\n", encoding="utf-8")
        self.pre_memory()
        read_conventions(self.home, self.shared)
        self.read(manifest)
        self.read(guide)
        decision, reason = self.decision(leaf)
        self.assertEqual(decision, "deny")
        self.assertIn(f"- read: {deeper}", reason)
        self.read(deeper)
        self.assertEqual(self.decision(leaf), ("allow", ""))

    def test_reading_everything_without_pre_memory_still_denies(self) -> None:
        manifest, guide, leaf = self.requires_read_leaf()
        read_conventions(self.home, self.shared)
        self.read(manifest)
        self.read(guide)
        decision, reason = self.decision(leaf)
        self.assertEqual(decision, "deny")
        self.assertIn("call pre_memory first", reason)

    def test_changed_manifest_prerequisite_still_re_requires_pre_memory(self) -> None:
        # The leaf lists its own group manifest; it must never be deferred.
        manifest, guide, leaf = self.requires_read_leaf("guide.md", "../../MEMORY.md")
        self.pre_memory()
        read_conventions(self.home, self.shared)
        self.read(manifest)
        self.read(guide)
        self.assertEqual(self.decision(leaf), ("allow", ""))
        manifest.write_text(manifest.read_text(encoding="utf-8") + "- New rule.\n",
                            encoding="utf-8")
        self.read(manifest)
        decision, reason = self.decision(leaf)
        self.assertEqual(decision, "deny")
        self.assertIn("call pre_memory first", reason)

    def test_convention_gate_denies_without_pre_memory_then_allows(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        first = invoke_pi(self.home, self.write(target))
        self.assertEqual(first.returncode, 0, first.stderr)
        denial = self.output(first)["hookSpecificOutput"]
        self.assertEqual(denial["permissionDecision"], "deny")
        self.assertIn("call pre_memory first", denial["permissionDecisionReason"])
        # A denial must not inject the bundle; pre_memory is the only delivery.
        for body_text in ("## Mandatory conventions", "Verify first.", "--- BEGIN"):
            self.assertNotIn(body_text, denial["permissionDecisionReason"])

        # A call a live registration declares as its own prerequisite's escape
        # stays reachable while the receipt is closed: with two prerequisites
        # owing at once, each must pass the tools the other needs. Only the
        # exact top-level true counts, it never acknowledges the session, and
        # it is the pi bridge's own field rather than anything the model sends.
        escaped = dict(self.write(target), pi_gate_escape=True)
        self.assertEqual(invoke_pi(self.home, escaped).stdout.strip(), "")
        self.assertIn("call pre_memory first", self.decision(target)[1])
        for forged in (False, None, "true", 1, {}, [], {"version": 1}):
            with self.subTest(flag=forged):
                held = self.output(invoke_pi(
                    self.home, dict(self.write(target), pi_gate_escape=forged),
                ))["hookSpecificOutput"]
                self.assertEqual(held["permissionDecision"], "deny")
                self.assertIn("call pre_memory first", held["permissionDecisionReason"])
        nested_flag = self.write(target)
        nested_flag["tool_input"] = dict(
            nested_flag["tool_input"], pi_gate_escape=True,
        )
        nested = self.output(invoke_pi(self.home, nested_flag))["hookSpecificOutput"]
        self.assertEqual(nested["permissionDecision"], "deny")
        other_adapter = invoke_pi(
            self.home, dict(self.write(target), pi_gate_escape=True), agent="claude",
        )
        self.assertEqual(
            self.output(other_adapter)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        # The escape skips only the convention receipt; a subagent stays
        # read-only on memory/shared content.
        subagent = dict(
            self.write(self.shared / "MEMORY.md"), pi_gate_escape=True, agent_id="sub-1",
        )
        self.assertIn(
            "Subagents have read-only access",
            self.output(invoke_pi(self.home, subagent))["hookSpecificOutput"][
                "permissionDecisionReason"],
        )

        loaded = invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        catalog = self.output(loaded)["hookSpecificOutput"]["additionalContext"]
        # The catalog names the sources and the rules, never the bodies.
        self.assertIn("ROOT MEMORY CATALOG", catalog)
        self.assertIn("Navigation rules", catalog)
        for path in (self.home / "memory" / "MEMORY.md", self.home / "RULES.md",
                     self.shared / "MEMORY.md"):
            self.assertIn(str(path), catalog)
        for body_text in ("## Mandatory conventions", "Verify first.", "--- BEGIN"):
            self.assertNotIn(body_text, catalog)

        # Acknowledgment is not complete until the sources are read.
        unread = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(unread["permissionDecision"], "deny")
        self.assertIn(
            "Read these sources ENTIRELY with the `read` tool "
            "(the whole file, not a segment or preview)",
            unread["permissionDecisionReason"],
        )
        self.assertIn(str(self.home / "memory" / "MEMORY.md"),
                      unread["permissionDecisionReason"])

        read_conventions(self.home, self.shared)
        second = invoke_pi(self.home, self.write(target))
        # An allowed call prints nothing; the host treats empty stdout as allow.
        self.assertEqual(second.stdout.strip(), "")

    def test_changed_convention_source_re_requires_pre_memory(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        loaded = invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(loaded.returncode, 0, loaded.stderr)
        read_conventions(self.home, self.shared)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")

        shared = self.shared / "MEMORY.md"
        shared.write_text(
            shared.read_text(encoding="utf-8") + "- Recheck changed rules.\n",
            encoding="utf-8",
        )
        changed = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(changed["permissionDecision"], "deny")
        self.assertIn("call pre_memory first", changed["permissionDecisionReason"])

    def test_read_gate_tracks_each_required_source(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        # Reading an unrelated path is not acknowledgment evidence.
        invoke_pi(self.home, {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "tool_name": "read",
            "tool_input": {"path": str(self.temp / "unrelated.txt")},
            "cwd": str(self.home),
        })
        still = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(still["permissionDecision"], "deny")
        self.assertIn(str(self.home / "memory" / "MEMORY.md"),
                      still["permissionDecisionReason"])

        read_conventions(self.home, self.shared)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")

    def test_a_changed_source_re_requires_its_read(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        read_conventions(self.home, self.shared)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")

        rules = self.home / "RULES.md"
        rules.write_text(rules.read_text(encoding="utf-8") + "# Rewritten.\n", encoding="utf-8")
        denied = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(
            "Read these sources ENTIRELY with the `read` tool "
            "(the whole file, not a segment or preview)",
            denied["permissionDecisionReason"],
        )
        self.assertIn(str(rules), denied["permissionDecisionReason"])

        # Re-reading the changed source restores the hash-bound evidence.
        invoke_pi(self.home, {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "tool_name": "read",
            "tool_input": {"path": str(rules)},
            "cwd": str(self.home),
        })
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")

    def test_compound_line_containing_a_tree_segment_is_gated(self) -> None:
        # A mutating segment must not ride in behind a tree acquisition.
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        event = {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "tool_name": "Bash",
            "tool_input": {"command": f'rm -rf {self.temp / "victim"}; tree {self.shared}'},
            "cwd": str(self.temp),
        }
        denied = self.output(invoke_pi(self.home, event))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(self.shared), denied["permissionDecisionReason"])

    def test_embedded_script_read_records_the_source(self) -> None:
        root = self.home / "memory" / "MEMORY.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        script = f"python3 -c \"print(open('{root}').read())\""
        read_event = {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "tool_name": "Bash",
            "tool_input": {"command": script},
            "cwd": str(self.home),
        }
        # A whole-file print(open(...).read()) is a read, not a gated action.
        self.assertEqual(invoke_pi(self.home, read_event).stdout.strip(), "")
        denied = self.output(invoke_pi(self.home, self.write(root)))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertNotIn(str(root), denied["permissionDecisionReason"])
        self.assertIn(str(self.home / "RULES.md"), denied["permissionDecisionReason"])

    def test_gate_requires_the_shared_tree_read(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        # The declared escape carries the acquisition, it does not shortcut it:
        # the flagged reads and the flagged lister still record the receipt
        # they are, so the write runs only once each of them has happened.
        for path in (
            self.home / "memory" / "MEMORY.md",
            self.home / "RULES.md",
            self.home / "memory" / "local" / "MEMORY.md",
            self.shared / "MEMORY.md",
        ):
            invoke_pi(self.home, {
                "hook_event_name": "PreToolUse",
                "session_id": "pi-session",
                "turn_id": "turn-1",
                "tool_name": "read",
                "tool_input": {"path": str(path)},
                "cwd": str(self.home),
                "pi_gate_escape": True,
            })
        denied = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(self.shared), denied["permissionDecisionReason"])
        record_tree_pi(self.home, self.shared, escape=True)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")

    def test_a_read_is_credited_only_for_the_lines_delivered(self) -> None:
        """A truncated or paged read is not a complete one."""
        session = "pi-delivery-read"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        rules = self.home / "RULES.md"
        rules.write_text("# Rules\n\nOne.\nTwo.\nThree.\nFour.\n",
                         encoding="utf-8", newline="\n")
        text = rules.read_text(encoding="utf-8")
        lines = text.split("\n")[:-1]
        target = self.home / "memory" / "local" / "note.md"
        # The read tool's call is not evidence of delivery, even for a bridge.
        invoke_pi(self.home, {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": "turn-1",
            "tool_name": "read",
            "tool_input": {"path": str(rules)},
            "cwd": str(self.home),
        }, bridge=True)
        denied = self.output(
            invoke_pi(self.home, self.write(target, session), bridge=True)
        )["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(rules), denied["permissionDecisionReason"])
        # A first page is credited for exactly what it carried.
        invoke_pi(self.home, {
            "hook_event_name": "ReadDelivered",
            "session_id": session,
            "turn_id": "turn-1",
            "path": str(rules), "offset": 1, "text": lines[0],
        }, bridge=True)
        denied = self.output(
            invoke_pi(self.home, self.write(target, session), bridge=True)
        )["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(rules), denied["permissionDecisionReason"])
        # The rest of the file completes it.
        invoke_pi(self.home, {
            "hook_event_name": "ReadDelivered",
            "session_id": session,
            "turn_id": "turn-1",
            "path": str(rules), "offset": 2, "text": "\n".join(lines[1:]),
        }, bridge=True)
        # The other sources are still unread; this one no longer is.
        denied = self.output(
            invoke_pi(self.home, self.write(target, session), bridge=True)
        )["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertNotIn(str(rules), denied["permissionDecisionReason"])

    def test_a_crlf_source_is_credited_as_its_own_bytes(self) -> None:
        """A CRLF source delivered with its own line endings is complete."""
        session = "pi-delivery-crlf"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        rules = self.home / "RULES.md"
        source = b"# Rules\r\n\r\nOne.\r\nTwo.\r\n"
        rules.write_bytes(source)
        # The text a whole-file delivery carries: its lines as they are.
        delivered = "\n".join(source.decode("utf-8").split("\n")[:-1])
        answer = invoke_pi(self.home, {
            "hook_event_name": "ReadDelivered",
            "session_id": session,
            "turn_id": "turn-1",
            "path": str(rules), "offset": 1,
            "text": delivered,
        }, bridge=True)
        self.assertEqual(json.loads(answer.stdout), {"ok": True, "reason": ""})
        target = self.home / "memory" / "local" / "note.md"
        denied = self.output(
            invoke_pi(self.home, self.write(target, session), bridge=True)
        )["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertNotIn(str(rules), denied["permissionDecisionReason"])

    def test_a_delivery_without_a_bridge_transport_credits_nothing(self) -> None:
        """Only a host that declares it reports results may be credited."""
        session = "pi-delivery-undeclared"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        rules = self.home / "RULES.md"
        text = rules.read_text(encoding="utf-8")
        answer = invoke_pi(self.home, {
            "hook_event_name": "ReadDelivered",
            "session_id": session,
            "turn_id": "turn-1",
            "path": str(rules), "offset": 1, "text": text,
        })
        self.assertEqual(json.loads(answer.stdout)["ok"], False)
        target = self.home / "memory" / "local" / "note.md"
        denied = self.output(invoke_pi(self.home, self.write(target, session)))["hookSpecificOutput"]
        self.assertIn(str(rules), denied["permissionDecisionReason"])

    def test_a_delivery_that_disagrees_with_the_file_credits_nothing(self) -> None:
        session = "pi-delivery-bad"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        rules = self.home / "RULES.md"
        text = rules.read_text(encoding="utf-8")
        # Text that is not this file's slice at that offset earns nothing.
        for offset, delivered in ((1, "not this file\nat all"),
                                  (2, text),
                                  (len(text.split("\n")) + 5, "late")):
            answer = invoke_pi(self.home, {
                "hook_event_name": "ReadDelivered",
                "session_id": session,
                "turn_id": "turn-1",
                "path": str(rules), "offset": offset, "text": delivered,
            }, bridge=True)
            self.assertEqual(json.loads(answer.stdout)["ok"], False, offset)
        target = self.home / "memory" / "local" / "note.md"
        denied = self.output(invoke_pi(self.home, self.write(target, session)))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(rules), denied["permissionDecisionReason"])

    def test_a_source_rewritten_between_delivery_and_receipt_is_not_credited(self) -> None:
        """The receipt binds to the bytes delivered, not to the path."""
        session = "pi-delivery-race"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        rules = self.home / "RULES.md"
        delivered = "the text the model received\n"
        rules.write_text("different bytes entirely\n", encoding="utf-8")
        answer = invoke_pi(self.home, {
            "hook_event_name": "ReadDelivered",
            "session_id": session,
            "turn_id": "turn-1",
            "path": str(rules), "offset": 1, "text": delivered,
        }, bridge=True)
        self.assertEqual(json.loads(answer.stdout)["ok"], False)

    # -- tree fallbacks ------------------------------------------------------

    def structure_fallback_write_output(
        self, command: str | None = None, *, tool_name: str = "Bash",
        cwd: Path | None = None, session: str = "pi-session",
    ) -> str:
        """Acknowledge sources, run one structure command, then attempt a write.

        Each listing form needs its own session: a receipt an earlier form left
        behind would unlock the write without it.
        """
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": "turn-1",
        })
        read_source_files(self.home, self.shared, session=session)
        recorded = record_tree_pi(
            self.home, self.shared, command=command, tool_name=tool_name, cwd=cwd,
            session=session,
        )
        self.assertEqual(recorded.returncode, 0, recorded.stderr)
        self.assertEqual(recorded.stdout.strip(), "")
        return invoke_pi(self.home, self.write(target, session)).stdout.strip()

    def denied_structure_reason(self, output: str) -> str:
        denied = json.loads(output)["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        return denied["permissionDecisionReason"]

    def test_known_listing_forms_record_the_tree_read(self) -> None:
        """An accepted acquisition is never gated, records the tree and unlocks."""
        # The canonical tree is ungated before anything is acknowledged.
        unacknowledged = record_tree_pi(
            self.home, self.shared, session="pi-unacknowledged"
        )
        self.assertEqual(unacknowledged.returncode, 0, unacknowledged.stderr)
        self.assertEqual(
            unacknowledged.stdout.strip(), "", "the canonical tree is never gated"
        )
        for index, (label, command, tool_name) in enumerate((
            ("the canonical `tree`", None, "Bash"),
            ("`find` with `-print`", f'find "{self.shared}" -print', "Bash"),
            ("`find` without `-print`", f'find "{self.shared}"', "Bash"),
            ("`ls -laR`", f'ls -laR "{self.shared}"', "Bash"),
            ("a Windows `tree.com /F`", f'tree.com /F "{self.shared}"', "Bash"),
            ("`tree` with a trailing allowed flag", f'tree "{self.shared}" -F', "Bash"),
            (
                "`Get-ChildItem -LiteralPath` with `-Force`",
                f'Get-ChildItem -LiteralPath "{self.shared}" -Recurse -Force',
                "PowerShell",
            ),
            (
                "the `gci` alias",
                f'gci -LiteralPath "{self.shared}" -Recurse -Force',
                "PowerShell",
            ),
            (
                "the `dir` alias",
                f'dir -LiteralPath "{self.shared}" -Recurse -Force',
                "PowerShell",
            ),
            (
                "the `ls` alias",
                f'ls -LiteralPath "{self.shared}" -Recurse -Force',
                "PowerShell",
            ),
        )):
            with self.subTest(label):
                self.assertEqual(
                    self.structure_fallback_write_output(
                        command,
                        tool_name=tool_name,
                        session=f"pi-listing-{index}",
                    ),
                    "",
                    label,
                )

    def test_listing_forms_off_the_declared_tree_record_nothing(self) -> None:
        """An unaccepted form is ungated but records no tree, so the write is denied."""
        elsewhere = self.temp / "elsewhere"
        elsewhere.mkdir()
        # On a POSIX shell `/a` and `/f` are absolute paths, not Windows flags.
        for index, (label, command, tool_name, cwd, required) in enumerate((
            (
                "a tree of another directory",
                f"tree {elsewhere}", "Bash", None, (str(self.shared),),
            ),
            (
                "a depth-limited tree",
                f"tree -L 2 {self.shared}", "Bash", None, (str(self.shared),),
            ),
            (
                "a `find` with an extra operand",
                f"find {self.shared} extra", "Bash", None, (str(self.shared),),
            ),
            (
                "an `ls` without hidden files",
                f'ls -R "{self.shared}"', "Bash", None, (str(self.shared),),
            ),
            (
                "a Windows tree without `/F`",
                f"tree.com {self.shared}", "Bash", None, (str(self.shared),),
            ),
            (
                "a tree with a rejected trailing flag",
                f'tree "{self.shared}" -L 2', "Bash", None, (str(self.shared),),
            ),
            (
                "a POSIX `tree /a`",
                "tree /a", "Bash", self.shared, (str(self.shared),),
            ),
            (
                "a POSIX `tree /f`",
                "tree /f", "Bash", self.shared, (str(self.shared),),
            ),
            (
                "a `Get-ChildItem` without `-Force`",
                f'Get-ChildItem -Recurse "{self.shared}"', "PowerShell", None,
                (str(self.shared),),
            ),
        )):
            with self.subTest(label):
                reason = self.denied_structure_reason(
                    self.structure_fallback_write_output(
                        command,
                        tool_name=tool_name,
                        cwd=cwd,
                        session=f"pi-listing-{index}",
                    )
                )
                for fragment in required:
                    self.assertIn(fragment, reason, label)
        # A tree whose output is piped records nothing, even after acknowledgment.
        with self.subTest("a piped `tree` after acknowledgment"):
            session = "pi-piped-tree"
            invoke_pi(self.home, {
                "hook_event_name": "PreMemory",
                "session_id": session,
                "turn_id": "turn-1",
            })
            read_source_files(self.home, self.shared, session=session)
            record_tree_pi(
                self.home, self.shared,
                command=f'tree "{self.shared}" | head', session=session,
            )
            target = self.home / "memory" / "local" / "note.md"
            reason = self.denied_structure_reason(
                invoke_pi(self.home, self.write(target, session)).stdout.strip()
            )
            self.assertIn(str(self.shared), reason)

    def test_cd_into_the_shared_tree_records_the_read(self) -> None:
        for index, (label, command) in enumerate((
            ("`tree` from the shared root", f'cd "{self.shared}" && tree'),
            ("`find .` from the shared root", f'cd "{self.shared}" && find .'),
        )):
            with self.subTest(label):
                self.assertEqual(
                    self.structure_fallback_write_output(
                        command, session=f"pi-cd-{index}"
                    ),
                    "",
                    label,
                )

    def test_mutating_listings_are_gated_as_mutations_not_reads(self) -> None:
        """A listing that can mutate is denyable, whatever form it takes."""
        capture = self.temp / "capture.txt"
        for label, command in (
            ("`find -delete`", f'find "{self.shared}" -delete'),
            ("a quoted `find` mutator", f"find \"{self.shared}\" -de'lete'"),
            ("a mutation before the find fallback", f'rm -rf X; find "{self.shared}"'),
            ("a piped `tree`", f'tree "{self.shared}" | head'),
            ("a piped `find`", f'find "{self.shared}" | head'),
            ("a `find` piped into a mutator", f'find "{self.shared}" | xargs rm -rf'),
            ("a redirected `tree`", f'tree "{self.shared}" > {capture}'),
            ("a `find` piped into `tee`", f'find "{self.shared}" | tee {capture}'),
        ):
            with self.subTest(label):
                event = {
                    "hook_event_name": "PreToolUse",
                    "session_id": "pi-session",
                    "turn_id": "turn-1",
                    "tool_name": "Bash",
                    "tool_input": {"command": command},
                    "cwd": str(self.home),
                }
                output = invoke_pi(self.home, event).stdout.strip()
                self.assertNotEqual(output, "", f"{label} must be gated")
                denied = json.loads(output)["hookSpecificOutput"]
                self.assertEqual(denied["permissionDecision"], "deny", label)

    def test_pre_memory_catalog_names_the_find_fallback(self) -> None:
        catalog = self.output(invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }))["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f'find "{self.shared}" -print', catalog)

    def test_session_receipt_is_reused_without_re_reading(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        read_conventions(self.home, self.shared)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")
        # A second gated action in the same session needs no re-read.
        other = self.home / "memory" / "local" / "other.md"
        self.assertEqual(invoke_pi(self.home, self.write(other)).stdout.strip(), "")

    def test_missing_session_id_denies(self) -> None:
        event = self.write(self.home / "memory" / "local" / "note.md")
        event.pop("session_id")
        denied = self.output(invoke_pi(self.home, event))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn("Convention acknowledgment cannot be recorded", denied["permissionDecisionReason"])

    def test_compact_session_start_clears_reads_and_tree(self) -> None:
        target = self.home / "memory" / "local" / "note.md"
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        read_conventions(self.home, self.shared)
        self.assertEqual(invoke_pi(self.home, self.write(target)).stdout.strip(), "")
        invoke_pi(self.home, {
            "hook_event_name": "SessionStart",
            "session_id": "pi-session",
            "source": "compact",
        })
        denied = self.output(invoke_pi(self.home, self.write(target)))["hookSpecificOutput"]
        self.assertEqual(denied["permissionDecision"], "deny")
        self.assertIn(str(self.home / "memory" / "MEMORY.md"), denied["permissionDecisionReason"])
        self.assertIn(str(self.shared), denied["permissionDecisionReason"])

    def test_pre_memory_pulls_shared_and_records_a_session_receipt(self) -> None:
        origin = self.temp / "origin.git"
        shared = make_git_shared(origin, self.temp / "git shared")
        home, _ = make_home(self.temp / "git-home", shared)
        writer = self.temp / "writer"
        self.assertEqual(
            subprocess.run(["git", "clone", str(origin), str(writer)],
                           text=True, capture_output=True, check=False).returncode,
            0,
        )
        with open(writer / "MEMORY.md", "a", encoding="utf-8") as handle:
            handle.write("- Pulled rule.\n")
        git_run("add", "MEMORY.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "change", cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)

        result = invoke_pi(home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Pulled rule.", (shared / "MEMORY.md").read_text(encoding="utf-8"))
        catalog = self.output(result)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("pre_memory", catalog)
        # The catalog lists the pulled source; its bytes are read on demand.
        self.assertIn(str(shared / "MEMORY.md"), catalog)
        self.assertNotIn("Pulled rule.", catalog)

        receipts = list((home / ".agent-mem-struct" / "convention-receipts").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        # The receipt must hash the pulled text, not the pre-pull snapshot.
        recorded = json.loads(receipts[0].read_text(encoding="utf-8"))["sources"]
        pulled = source_digest(shared / "MEMORY.md")
        self.assertEqual(recorded[os.path.normcase(str(shared / "MEMORY.md"))], pulled)
        # The receipt is session-scoped: a later turn reuses the same one.
        again = invoke_pi(home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-2",
        })
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(
            len(list((home / ".agent-mem-struct" / "convention-receipts").glob("*.json"))),
            1,
        )

    def test_pre_memory_pull_failure_still_acknowledges_local_sources(self) -> None:
        origin = self.temp / "origin.git"
        shared = make_git_shared(origin, self.temp / "git shared")
        writer = self.temp / "writer"
        subprocess.run(["git", "clone", str(origin), str(writer)],
                       text=True, capture_output=True, check=False)
        with open(writer / "MEMORY.md", "a", encoding="utf-8") as handle:
            handle.write("- Raced rule.\n")
        git_run("add", "MEMORY.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "raced", cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)
        (shared / "local.md").write_text("local\n", encoding="utf-8")
        git_run("add", "local.md", cwd=shared)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "local", cwd=shared)
        home, _ = make_home(self.temp / "diverged-home", shared)
        result = invoke_pi(home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("shared synchronization failed", result.stdout)
        # The acknowledgment hashes the local bytes, so the reconciliation can
        # read them and then repair the history.
        receipts = list((home / ".agent-mem-struct" / "convention-receipts").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        recorded = json.loads(receipts[0].read_text(encoding="utf-8"))["sources"]
        local = source_digest(shared / "MEMORY.md")
        self.assertEqual(recorded[os.path.normcase(str(shared / "MEMORY.md"))], local)
        # A divergent shared history still blocks the mutation itself.
        update = invoke_pi(home, {
            "hook_event_name": "MemoryUpdate",
            "operation": "set",
            "path": str(shared / "MEMORY.md"),
            "body": "x\n",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertNotEqual(update.returncode, 0)
        self.assertIn("shared-diverged", update.stdout)

    def test_pre_memory_pull_failure_opens_the_repair_operations(self) -> None:
        origin = self.temp / "origin.git"
        shared = make_git_shared(origin, self.temp / "git shared")
        writer = self.temp / "writer"
        self.assertEqual(
            subprocess.run(["git", "clone", str(origin), str(writer)],
                           text=True, capture_output=True, check=False).returncode, 0)
        with open(writer / "MEMORY.md", "a", encoding="utf-8") as handle:
            handle.write("- Raced rule.\n")
        git_run("add", "MEMORY.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "raced", cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)
        (shared / "local.md").write_text("local\n", encoding="utf-8")
        git_run("add", "local.md", cwd=shared)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "local", cwd=shared)
        home, _ = make_home(self.temp / "repair-home", shared)
        result = invoke_pi(home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(result.returncode, 0, result.stderr)

        divergence = git_run(
            "rev-list", "--left-right", "--count", "HEAD...origin/main", cwd=shared,
        )
        self.assertEqual(divergence.returncode, 0, divergence.stderr)
        self.assertEqual(divergence.stdout.split(), ["1", "1"])

        repair = {
            "hook_event_name": "PreToolUse",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "tool_name": "bash",
            "tool_input": {"command": f'git -C "{shared}" rebase origin/main'},
        }
        denied = invoke_pi(home, repair)
        self.assertEqual(denied.returncode, 0, denied.stderr)
        self.assertEqual(
            json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        read_conventions(home, shared)
        allowed = invoke_pi(home, repair)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(allowed.stdout.strip(), "")

    def test_pre_memory_pull_ignores_an_environment_merge_ref(self) -> None:
        origin = self.temp / "origin.git"
        shared = make_git_shared(origin, self.temp / "git shared")
        home, _ = make_home(self.temp / "injected-home", shared)
        writer = self.temp / "writer"
        subprocess.run(["git", "clone", str(origin), str(writer)],
                       text=True, capture_output=True, check=False)
        git_run("checkout", "-b", "extra", cwd=writer)
        (writer / "extra.md").write_text("extra\n", encoding="utf-8")
        git_run("add", "extra.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "extra", cwd=writer)
        self.assertEqual(git_run("push", "origin", "extra", cwd=writer).returncode, 0)
        git_run("checkout", "main", cwd=writer)
        with open(writer / "MEMORY.md", "a", encoding="utf-8") as handle:
            handle.write("- Pulled rule.\n")
        git_run("add", "MEMORY.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "change", cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)

        # A second merge ref from the process environment must not add a head.
        injected = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "branch.main.merge",
            "GIT_CONFIG_VALUE_0": "refs/heads/extra",
        }
        with mock.patch.dict(os.environ, injected):
            result = invoke_pi(home, {
                "hook_event_name": "PreMemory",
                "session_id": "pi-session",
                "turn_id": "turn-1",
            })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("multiple branches", result.stdout)
        self.assertIn("Pulled rule.", (shared / "MEMORY.md").read_text(encoding="utf-8"))
        self.assertFalse((shared / "extra.md").exists())

    def test_pre_memory_pull_survives_a_raced_fetch_head(self) -> None:
        origin = self.temp / "origin.git"
        shared = make_git_shared(origin, self.temp / "git shared")
        home, _ = make_home(self.temp / "raced-home", shared)
        writer = self.temp / "origin.git-seed"
        with open(writer / "MEMORY.md", "a", encoding="utf-8") as handle:
            handle.write("- Pulled rule.\n")
        git_run("add", "MEMORY.md", cwd=writer)
        git_run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "advance", cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)
        expected = git_run("rev-parse", "HEAD", cwd=writer).stdout.strip()

        # A second session's fetch lands between this one's fetch and its merge,
        # leaving two for-merge records in the shared FETCH_HEAD.
        fetch_head = shared / ".git" / "FETCH_HEAD"
        marker = self.temp / "fetch-head-injected"
        record = f"{expected}\t\traced\n".encode("ascii")
        helper = self.temp / "append-fetch-head.py"
        helper.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "updates = [line.split() for line in sys.stdin]\n"
            "if sys.argv[1] == 'committed' and any(\n"
            "    len(fields) == 3 and fields[2] == 'refs/remotes/origin/main'\n"
            "    for fields in updates\n"
            "):\n"
            f"    with Path({str(fetch_head)!r}).open('ab') as handle:\n"
            f"        handle.write({record!r} * 2)\n"
            f"    Path({str(marker)!r}).write_text('injected', encoding='utf-8')\n",
            encoding="utf-8",
        )
        hooks = shared / ".git" / "hooks"
        configured = git_run("config", "--local", "core.hooksPath", str(hooks), cwd=shared)
        self.assertEqual(configured.returncode, 0, configured.stderr)
        hook = hooks / "reference-transaction"
        command = " ".join(
            shlex.quote(value.replace("\\", "/"))
            for value in (sys.executable, str(helper))
        )
        with hook.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(f'#!/bin/sh\nexec {command} "$@"\n')
        hook.chmod(hook.stat().st_mode | 0o111)

        result = invoke_pi(home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertTrue(marker.exists(), result.stdout + result.stderr)
        heads = fetch_head.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(sum("\t\t" in line for line in heads), 2)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("shared synchronization failed", result.stdout)
        self.assertEqual(git_run("rev-parse", "HEAD", cwd=shared).stdout.strip(), expected)
        self.assertIn("Pulled rule.", (shared / "MEMORY.md").read_text(encoding="utf-8"))
        for name in ("MERGE_HEAD", "MERGE_MSG", "MERGE_MODE"):
            self.assertFalse((shared / ".git" / name).exists(), name)

    def test_config_is_active_matches_pi_environment(self) -> None:
        spec = importlib.util.spec_from_file_location("pi_hook_module", HOOK)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        configured = self.temp / "pi-home"
        previous = os.environ.get("PI_CODING_AGENT_DIR")
        os.environ["PI_CODING_AGENT_DIR"] = str(configured)
        try:
            self.assertTrue(module.config_is_active("pi", configured))
            self.assertTrue(module.config_is_active("pi", None))
            self.assertFalse(module.config_is_active("pi", self.temp / "other"))
        finally:
            if previous is None:
                os.environ.pop("PI_CODING_AGENT_DIR", None)
            else:
                os.environ["PI_CODING_AGENT_DIR"] = previous

    def test_checkpoint_from_inline_session_entries(self) -> None:
        entries = [
            {"type": "custom_message", "customType": "x", "content": "injected context"},
            {"type": "message", "message": {"role": "user", "content": "Ship the pi bridge."}},
            {"type": "message", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "Wrote the bridge and the installer."}
            ]}},
        ]
        saved = invoke_pi(self.home, {
            "hook_event_name": "PreCompact",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "triggered_by": "manual",
            "session_entries": entries,
        })
        self.assertEqual(saved.returncode, 0, saved.stderr)
        restored = invoke_pi(self.home, {
            "hook_event_name": "SessionStart",
            "session_id": "pi-session",
            "turn_id": "turn-2",
            "source": "compact",
        })
        self.assertEqual(restored.returncode, 0, restored.stderr)
        context = self.output(restored)["hookSpecificOutput"]["additionalContext"]
        # Silence is the failure mode: the checkpoint must actually appear.
        self.assertIn("SHIP THE PI BRIDGE", context.upper())
        self.assertIn("Wrote the bridge and the installer.", context)
        self.assertIn("PRE-COMPACTION CONTINUITY CHECKPOINT", context)

    def test_manual_compaction_blocked_without_anchors(self) -> None:
        blocked = invoke_pi(self.home, {
            "hook_event_name": "PreCompact",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "triggered_by": "manual",
            "session_entries": [{"type": "model_change"}],
        })
        self.assertEqual(blocked.returncode, 2, blocked.stdout)
        automatic = invoke_pi(self.home, {
            "hook_event_name": "PreCompact",
            "session_id": "pi-session",
            "turn_id": "turn-2",
            "triggered_by": "auto",
            "session_entries": [{"type": "model_change"}],
        })
        self.assertEqual(automatic.returncode, 0, automatic.stderr)
        self.assertIn("without a continuity checkpoint", automatic.stdout)


class ShellSegmentTests(unittest.TestCase):
    """One command line becomes the commands the shell would actually run."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.scan = load_hook_module("rm_scan")

    def calls(self, command: str) -> list[tuple[str, list[str]]]:
        return [
            (subcommand, arguments)
            for _repo, subcommand, arguments in self.scan.MutationScanner.git_calls(
                command, Path.home()
            )
        ]

    def test_an_unquoted_newline_ends_a_command(self) -> None:
        self.assertEqual(
            [subcommand for subcommand, _ in self.calls("git status\ngit push\r\ngit log")],
            ["status", "push", "log"],
        )

    def test_an_operator_written_against_a_word_splits(self) -> None:
        self.assertEqual(
            [subcommand for subcommand, _ in self.calls("git status&&git push")],
            ["status", "push"],
        )

    def test_a_quoted_newline_stays_one_argument(self) -> None:
        calls = self.calls('git commit -m "line one\nline two"')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], ["-m", "line one\nline two"])

    def test_an_empty_quoted_argument_survives(self) -> None:
        self.assertEqual(
            self.scan.MutationScanner._segments('git commit -m "" --allow-empty'),
            [["git", "commit", "-m", "", "--allow-empty"]],
        )

    def test_a_double_quoted_escape_joins_its_argument(self) -> None:
        self.assertEqual(
            self.scan.MutationScanner._segments('echo "say \\"hi\\""'),
            [["echo", 'say "hi"']],
        )

    def test_an_escaped_newline_joins_the_lines(self) -> None:
        self.assertEqual(
            [subcommand for subcommand, _ in self.calls("git \\\nstatus")],
            ["status"],
        )


class PiStructureListerTests(unittest.TestCase):
    """Pi's PreToolUse recognition of the shipped structure lister."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-pi-lister-", dir=SCRATCH_ROOT))
        self.home, self.shared = make_home(self.temp / "home")

    def tearDown(self) -> None:
        shutil.rmtree(self.temp)

    def lister(self, *operands: str) -> str:
        """The lister command, quoting any operand a shell would split."""
        parts = [f'"{sys.executable}"', f'"{REPO / "hooks" / "rm_tree.py"}"']
        parts.extend(f'"{operand}"' if " " in operand else operand for operand in operands)
        return " ".join(parts)

    def write_event(self, session: str, turn: str) -> dict[str, object]:
        return {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": turn,
            "tool_name": "write",
            "cwd": str(self.home),
            "tool_input": {"path": str(self.home / "memory" / "local" / "note.md")},
        }

    def write_output(self, session: str, turn: str) -> str:
        return invoke_pi(self.home, self.write_event(session, turn)).stdout

    def acknowledge(self, session: str, turn: str) -> None:
        """Deliver the conventions the Pi way, then read every source."""
        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": session,
            "turn_id": turn,
        })
        read_source_files(self.home, self.shared, session=session, turn=turn)

    def assert_structure_unread(self, session: str, turn: str) -> None:
        reason = json.loads(self.write_output(session, turn))["hookSpecificOutput"][
            "permissionDecisionReason"
        ]
        self.assertIn("rm_tree.py", reason)

    def test_lister_records_the_structure_and_unblocks_the_write(self) -> None:
        session, turn = "pi-lister", "turn-1"
        self.acknowledge(session, turn)
        self.assert_structure_unread(session, turn)
        allowed = record_tree_pi(
            self.home,
            self.shared,
            session=session,
            turn=turn,
            command=self.lister("--list", str(self.shared)),
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(allowed.stdout, "")
        self.assertEqual(self.write_output(session, turn), "")

    def test_rm_tree_exec_credits_the_structure_read(self) -> None:
        for index, command in enumerate((
            self.lister("--list", str(self.shared)),
            self.lister("--list", "--", str(self.shared)),
        )):
            with self.subTest(command=command):
                session, turn = f"pi-lister-exec-{index}", f"turn-{index}"
                self.acknowledge(session, turn)
                allowed = record_tree_pi(
                    self.home,
                    self.shared,
                    session=session,
                    turn=turn,
                    command=command,
                    tool_name="rm_tree_exec",
                    escape=True,
                )
                self.assertEqual(allowed.returncode, 0, allowed.stderr)
                self.assertEqual(allowed.stdout, "")
                self.assertEqual(self.write_output(session, turn), "")

    def test_untrusted_lister_forms_are_gated_and_record_nothing(self) -> None:
        for index, command in enumerate(
            (
                self.lister("--list", str(self.shared)) + " | head",
                self.lister("--list"),
                self.lister(str(self.shared), str(self.temp)),
            )
        ):
            with self.subTest(command=command):
                session, turn = f"pi-lister-bad-{index}", f"turn-{index}"
                self.acknowledge(session, turn)
                gated = record_tree_pi(
                    self.home, self.shared, session=session, turn=turn, command=command
                )
                self.assertNotEqual(gated.stdout, "")
                self.assertEqual(
                    json.loads(gated.stdout)["hookSpecificOutput"]["permissionDecision"],
                    "deny",
                )
                self.assert_structure_unread(session, turn)

    def test_lister_of_another_directory_records_nothing(self) -> None:
        other = self.temp / "elsewhere"
        other.mkdir()
        session, turn = "pi-lister-other", "turn-other"
        self.acknowledge(session, turn)
        result = record_tree_pi(
            self.home,
            self.shared,
            session=session,
            turn=turn,
            command=self.lister(str(other)),
        )
        self.assertEqual(result.stdout, "")
        self.assert_structure_unread(session, turn)


class PiInstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-pi-install-", dir=SCRATCH_ROOT))
        self.memory_home, self.shared = make_home(self.temp / "memory-home")
        # The installer deploys the canonical root documents; start from
        # byte-identical copies so the fresh install has nothing to refuse.
        (self.memory_home / "RULES.md").write_bytes((REPO / "RULES.md").read_bytes())
        (self.memory_home / "STRUCTURE.md").write_bytes((REPO / "STRUCTURE.md").read_bytes())
        self.pi_home = self.temp / "pi-home"

    def run_manager(self, action: str, home: Path, memory_home: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PI_MANAGER), action,
             "--home", str(home), "--memory-home", str(memory_home)],
            capture_output=True, text=True, check=False,
        )

    def extension_path(self, home: Path) -> Path:
        return home / "extensions" / "agent-mem-struct.ts"

    def run_sync(self, home: Path, memory_home: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(PI_MANAGER), "sync-documents",
             "--home", str(home), "--memory-home", str(memory_home)],
            capture_output=True, text=True, check=False,
        )

    def test_sync_documents_deploys_missing_and_tracks(self) -> None:
        (self.memory_home / "RULES.md").unlink()
        (self.memory_home / "STRUCTURE.md").unlink()
        result = self.run_sync(self.pi_home, self.memory_home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.memory_home / "RULES.md").read_bytes(), (REPO / "RULES.md").read_bytes()
        )
        self.assertEqual(
            (self.memory_home / "STRUCTURE.md").read_bytes(),
            (REPO / "STRUCTURE.md").read_bytes(),
        )
        marker = json.loads(
            (self.pi_home / ".agent-mem-struct" / "pi-package-root-documents.json").read_text()
        )
        self.assertEqual(
            marker["rootDocuments"]["RULES.md"]["sha256"],
            hashlib.sha256((REPO / "RULES.md").read_bytes()).hexdigest(),
        )
        # A second run is a no-op and installs no bridge or installer marker.
        again = self.run_sync(self.pi_home, self.memory_home)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse(self.extension_path(self.pi_home).exists())
        self.assertFalse(
            (self.pi_home / ".agent-mem-struct" / "pi-root-memory-hook.json").exists()
        )

    def test_sync_documents_refreshes_a_tracked_unmodified_copy(self) -> None:
        self.assertEqual(self.run_sync(self.pi_home, self.memory_home).returncode, 0)
        marker_path = self.pi_home / ".agent-mem-struct" / "pi-package-root-documents.json"
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        stale = "# Memory rules\n\nstale managed body\n"
        (self.memory_home / "RULES.md").write_text(stale, encoding="utf-8")
        # A tracked copy whose recorded hash still matches is unmodified, so it
        # is safe to refresh to the canonical bytes. Hash the copy's actual
        # bytes: text-mode writes translate newlines on Windows, so hashing the
        # source string would not match the file that lands on disk there.
        marker["rootDocuments"]["RULES.md"]["sha256"] = hashlib.sha256(
            (self.memory_home / "RULES.md").read_bytes()
        ).hexdigest()
        marker_path.write_text(json.dumps(marker), encoding="utf-8")
        refreshed = self.run_sync(self.pi_home, self.memory_home)
        self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
        self.assertEqual(
            (self.memory_home / "RULES.md").read_bytes(), (REPO / "RULES.md").read_bytes()
        )

    def test_sync_documents_refuses_a_copy_it_does_not_own(self) -> None:
        """A copy the marker does not vouch for is refused and left untouched."""
        rules = self.memory_home / "RULES.md"
        for label, install, edited in (
            ("a tracked copy the user edited", True, "# Memory rules\n\nuser edit\n"),
            ("a foreign copy the installer never wrote", False, "not ours\n"),
        ):
            with self.subTest(label):
                if install:
                    self.assertEqual(
                        self.run_sync(self.pi_home, self.memory_home).returncode, 0
                    )
                else:
                    rules.unlink()
                rules.write_text(edited, encoding="utf-8")
                refused = self.run_sync(self.pi_home, self.memory_home)
                self.assertNotEqual(refused.returncode, 0, label)
                self.assertEqual(rules.read_text(encoding="utf-8"), edited, label)

    def test_install_deploys_baked_bridge_and_marker(self) -> None:
        result = self.run_manager("install", self.pi_home, self.memory_home)
        self.assertEqual(result.returncode, 0, result.stderr)
        extension = self.extension_path(self.pi_home)
        self.assertTrue(extension.is_file())
        content_bytes = extension.read_bytes()
        content = content_bytes.decode("utf-8")
        self.assertNotIn("__AMS_", content)
        self.assertIn('name: "rm_tree_exec"', content)
        # The bridge bakes paths in a JS-safe (forward-slash) spelling on
        # every host; compare against that form, not the native one.
        self.assertIn(js_safe(str(HOOK)), content)
        self.assertIn(js_safe(str(self.memory_home)), content)
        self.assertIn(js_safe(str(self.pi_home)), content)
        marker = json.loads((self.pi_home / ".agent-mem-struct" / "pi-root-memory-hook.json").read_text())
        self.assertEqual(marker["memoryHome"], str(self.memory_home))
        self.assertEqual(
            marker["extension"]["sha256"],
            hashlib.sha256(content_bytes).hexdigest(),
        )
        self.assertTrue((self.memory_home / "RULES.md").is_file())
        # A refresh produces identical bytes: the deploy is idempotent.
        again = self.run_manager("install", self.pi_home, self.memory_home)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(extension.read_bytes(), content_bytes)

    def test_install_refuses_foreign_extension(self) -> None:
        self.pi_home.mkdir(parents=True)
        foreign = self.extension_path(self.pi_home)
        foreign.parent.mkdir(parents=True, exist_ok=True)
        foreign.write_text("export default function () {}\n", encoding="utf-8")
        result = self.run_manager("install", self.pi_home, self.memory_home)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("foreign extension", result.stderr)
        self.assertEqual(foreign.read_text(encoding="utf-8"), "export default function () {}\n")

    def test_uninstall_removes_owned_bridge_and_preserves_edits(self) -> None:
        self.assertEqual(self.run_manager("install", self.pi_home, self.memory_home).returncode, 0)
        extension = self.extension_path(self.pi_home)
        self.run_manager("uninstall", self.pi_home, self.memory_home)
        self.assertFalse(extension.exists())
        self.assertFalse((self.pi_home / ".agent-mem-struct" / "pi-root-memory-hook.json").exists())

        self.run_manager("install", self.pi_home, self.memory_home)
        extension.write_text("// user edited\n", encoding="utf-8")
        kept = self.run_manager("uninstall", self.pi_home, self.memory_home)
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertTrue(extension.exists())
        self.assertEqual(extension.read_text(encoding="utf-8"), "// user edited\n")

    def test_baked_paths_survive_js_literal_semantics(self) -> None:
        """Baked bridge paths must evaluate, in JavaScript, to the real paths.

        Regression: the renderer baked raw Windows paths (single backslashes)
        into TS double-quoted literals, e.g. "C:\Python314\python.exe".
        JavaScript drops the backslash of every unknown escape, so the value
        became C:Python314python.exe, the bridge spawn failed with ENOENT,
        and the memory gate fell open silently on Windows. Decode each baked
        literal the way js/jiti would; any lone backslash makes the test fail
        with the offending constant named.
        """
        self.assertEqual(
            self.run_manager("install", self.pi_home, self.memory_home).returncode, 0
        )
        content = self.extension_path(self.pi_home).read_text(encoding="utf-8")
        expected = {
            "PYTHON": sys.executable,
            "HOOK": str(HOOK),
            "MEMORY_HOME": str(self.memory_home),
            "CONFIG_HOME": str(self.pi_home),
            "CANONICAL_ROOT": str(REPO),
        }
        for name, native in expected.items():
            match = re.search(rf'\bconst {name} = "([^"]*)"\s*;', content)
            self.assertIsNotNone(match, f"missing baked constant {name}")
            literal = match.group(1)
            # js only ever consumes a backslash as part of a \\ pair; any odd
            # run is a swallowed escape that corrupts the path.
            self.assertEqual(
                literal.count("\\") % 2, 0,
                f"{name}: lone backslash in baked literal would be eaten by JS",
            )
            decoded = literal.replace("\\\\", "\\")
            self.assertEqual(decoded, js_safe(native), name)

    def test_template_ownership_header_and_syntax(self) -> None:
        text = EXTENSION_TEMPLATE.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("// agent-mem-struct root memory:"))
        self.assertEqual(
            self.run_manager("install", self.pi_home, self.memory_home).returncode, 0
        )
        out_root = Path(tempfile.mkdtemp(prefix="ams-esbuild-", dir=SCRATCH_ROOT))
        for label, source in (
            ("template", EXTENSION_TEMPLATE),
            ("installed", self.extension_path(self.pi_home)),
        ):
            if not source.is_file():
                continue
            compiled = subprocess.run(
                [shutil.which("npx") or "npx", "--yes", "esbuild", str(source),
                 "--outfile=" + str(out_root / f"{label}.js")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(compiled.returncode, 0, label + ": " + compiled.stderr)


class PiPackageTests(unittest.TestCase):
    """The pi-package deployment mode: manifest, entry, and runtime paths."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-package-", dir=SCRATCH_ROOT))
        self.install_bare_stubs()

    def install_bare_stubs(self) -> None:
        """Stub the bare imports the bridge needs so the bundle can execute.

        Pi resolves `typebox` and `@earendil-works/pi-tui` through its own
        loader aliases; a hermetic bundle test supplies tiny stand-ins.
        """
        typebox = self.temp / "node_modules" / "typebox"
        typebox.mkdir(parents=True)
        (typebox / "package.json").write_text(
            json.dumps({"name": "typebox", "version": "0.0.0", "type": "module", "main": "index.mjs"}),
            encoding="utf-8",
        )
        (typebox / "index.mjs").write_text(
            "const schema = (type, extra = {}) => ({ type, ...extra });\n"
            "export const Type = {\n"
            "  Object: (properties = {}) => ({ type: 'object', properties,\n"
            "    required: Object.keys(properties).filter((key) => properties[key].optional !== true) }),\n"
            "  String: (extra = {}) => schema('string', extra),\n"
            "  Number: () => schema('number'),\n"
            "  Integer: () => schema('integer'),\n"
            "  Boolean: () => schema('boolean'),\n"
            "  Array: (items) => schema('array', { items }),\n"
            "  Optional: (inner) => ({ optional: true, ...(inner || {}) }),\n"
            "  Union: (anyOf) => ({ anyOf }),\n"
            "  Null: () => schema('null'),\n"
            "  Literal: (value) => {\n"
            "    if (!['string', 'number', 'boolean', 'bigint'].includes(typeof value))\n"
            "      throw new Error('Invalid Literal value');\n"
            "    return { const: value };\n"
            "  },\n"
            "};\n",
            encoding="utf-8",
        )
        tui = self.temp / "node_modules" / "@earendil-works" / "pi-tui"
        tui.mkdir(parents=True)
        (tui / "package.json").write_text(
            json.dumps({
                "name": "@earendil-works/pi-tui",
                "version": "0.0.0",
                "type": "module",
                "main": "index.mjs",
            }),
            encoding="utf-8",
        )
        (tui / "index.mjs").write_text(
            "export class Text { constructor(text) { this.text = text; } }\n",
            encoding="utf-8",
        )

    def bundle(self, out_name: str = "entry.mjs") -> Path:
        out = self.temp / out_name
        compiled = subprocess.run(
            [shutil.which("npx") or "npx", "--yes", "esbuild", str(PACKAGE_ENTRY),
             "--bundle", "--format=esm", "--platform=node",
             "--external:typebox", "--external:@earendil-works/pi-tui",
             "--outfile=" + str(out)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        return out

    def run_driver(
        self, bundle: Path, mode: str, env: dict[str, str], argv: list[str] | None = None
    ) -> dict:
        stub = self.temp / "stub_hook.py"
        stub.write_text(
            "import json, os, sys\n"
            "body = json.loads(sys.stdin.read() or '{}')\n"
            "with open(os.environ['STUB_LOG'], 'a', encoding='utf-8') as log:\n"
            "    log.write(json.dumps(body) + '\\n')\n"
            "print(json.dumps({'hookSpecificOutput': {"
            "'hookEventName': 'SessionStart', "
            "'additionalContext': 'PACKAGE-BRIDGE-STUB'}}))\n",
            encoding="utf-8",
        )
        driver = self.temp / "driver.mjs"
        driver.write_text(
            "import { readFileSync, writeFileSync } from 'node:fs';\n"
            "import { pathToFileURL } from 'node:url';\n"
            "const mod = await import(pathToFileURL(process.argv[2]).href);\n"
            "const mode = process.argv[3];\n"
            "const handlers = {};\n"
            "const tools = [];\n"
            "const defs = {};\n"
            "// The registrations the host's registry reports, live and mutable so a\n"
            "// test can add or drop a declaration between calls.\n"
            "const declared = [];\n"
            "let registryThrows = false;\n"
            "const sent = [];\n"
            "// What each gate handler returned: a refusal, or nothing at all.\n"
            "const gate = [];\n"
            "// The session's branch as Pi persists it: custom entries survive a\n"
            "// compaction, so the bridge rebuilds its state from them.\n"
            "let entries = [];\n"
            "try { entries = JSON.parse(readFileSync(process.env.SESSION_ENTRIES, 'utf8')); } catch {}\n"
            "const ctx = { sessionManager: { getSessionId: () => 's1', getBranch: () => entries } };\n"
            "const pi = { on: (n, f) => { handlers[n] = f; },\n"
            "  registerTool: (t) => { tools.push(t.name); defs[t.name] = t; declared.push(t); },\n"
            "  getAllTools: () => {\n"
            "    if (registryThrows) throw new Error('registry unavailable');\n"
            "    return declared.slice();\n"
            "  },\n"
            "  sendMessage: (message, options) => sent.push({ message, options }),\n"
            "  sessionManager: ctx.sessionManager,\n"
            "  appendEntry: (customType, data) => { entries.push({\n"
            "    type: 'custom', customType, data, id: 'e' + entries.length }); } };\n"
            "// A late bridge: the host's api object carries no session identity at\n"
            "// all, while every handler's context does.\n"
            "if (process.env.DROP_API_SESSION === '1') delete pi.sessionManager;\n"
            "if (mode === 'paths') {\n"
            "  const paths = new mod.PackageBridgePaths({ AMS_PYTHON: 'P', AMS_HOOK: 'H',\n"
            "    AMS_MEMORY_HOME: 'M', AMS_CONFIG_HOME: 'C', AMS_CANONICAL_ROOT: 'R' });\n"
            "  process.stdout.write(JSON.stringify(paths.config()));\n"
            "} else {\n"
            "  mod.default(pi);\n"
            "  if (mode === 'register') {\n"
            "    const out = await handlers['before_agent_start']({ prompt: 'hi' }, ctx);\n"
            "    process.stdout.write(JSON.stringify({\n"
            "      registered: Object.keys(handlers).sort(), tools: tools.sort(),\n"
            "      annotations: Object.fromEntries(\n"
            "        Object.keys(defs).map((name) => [name, defs[name].annotations ?? null])),\n"
            "      parameters: defs.memory_update ? defs.memory_update.parameters : null,\n"
            "      out }));\n"
            "  } else if (mode === 'escape') {\n"
            "    // One labelled sequence: each phase installs the registrations it\n"
            "    // names, then dispatches its calls through the same gate handler.\n"
            "    for (const step of JSON.parse(process.argv[4])) {\n"
            "      declared.length = 0;\n"
            "      for (const tool of step.tools || []) declared.push(tool);\n"
            "      registryThrows = step.registry_throws === true;\n"
            "      for (const call of step.calls || []) {\n"
            "        gate.push(await handlers['tool_call']({\n"
            "          toolName: call.name, input: call.input || {} }, ctx));\n"
            "      }\n"
            "    }\n"
            "    let log = [];\n"
            "    // A hook that never answered wrote nothing to the log.\n"
            "    try {\n"
            "      log = readFileSync(process.env.STUB_LOG, 'utf8')\n"
            "        .trim().split('\\n').filter(Boolean).map((line) => JSON.parse(line));\n"
            "    } catch {}\n"
            "    process.stdout.write(JSON.stringify({\n"
            "      declarations: Object.fromEntries(\n"
            "        Object.keys(defs).map((name) => [name, defs[name].annotations ?? null])),\n"
            "      gate: gate.map((value) => (value === undefined ? null : value)),\n"
            "      bodies: log.filter((body) => body.hook_event_name === 'PreToolUse')\n"
            "        .map((body) => ({ name: body.tool_name,\n"
            "          flag: body.pi_gate_escape, input: body.tool_input })) }));\n"
            "  } else if (mode === 'compact') {\n"
            "    await handlers['session_compact']({});\n"
            "    process.stdout.write(JSON.stringify({\n"
            "      registered: Object.keys(handlers).sort(), tools: tools.sort(), sent }));\n"
            "  } else if (mode === 'lister') {\n"
            "    const results = [];\n"
            "    for (const item of JSON.parse(process.argv[4])) {\n"
            "      results.push(await defs.rm_tree_exec.execute('id',\n"
            "        { command: item.command }, undefined, undefined, { cwd: item.cwd }));\n"
            "    }\n"
            "    process.stdout.write(JSON.stringify(results));\n"
            "  } else if (mode === 'result') {\n"
            "    // One tool result through the bridge: the delivery it reports\n"
            "    // comes from this event, never from a fresh read of the path.\n"
            "    const [call] = JSON.parse(process.argv[4]);\n"
            "    const answer = await handlers['tool_result'](call, ctx);\n"
            "    let log = [];\n"
            "    try {\n"
            "      log = readFileSync(process.env.STUB_LOG, 'utf8')\n"
            "        .trim().split('\\n').filter(Boolean).map((line) => JSON.parse(line));\n"
            "    } catch {}\n"
            "    process.stdout.write(JSON.stringify({\n"
            "      out: answer ?? null,\n"
            "      bodies: log.filter((body) => body.hook_event_name === 'ReadDelivered') }));\n"
            "  } else if (mode === 'tool') {\n"
            "    const result = await defs.memory_update.execute('id',\n"
            "      JSON.parse(process.argv[4]), undefined, undefined, undefined);\n"
            "    process.stdout.write(JSON.stringify({ result }));\n"
            "  } else if (mode === 'late') {\n"
            "    await handlers['before_agent_start']({ messageType: 'user', prompt: 'hi' }, ctx);\n"
            "    const log = readFileSync(process.env.STUB_LOG, 'utf8')\n"
            "      .trim().split('\\n').filter(Boolean).map((line) => JSON.parse(line));\n"
            "    process.stdout.write(JSON.stringify({ bodies: log }));\n"
            "  } else {\n"
            "    process.stdout.write(JSON.stringify({ registered: Object.keys(handlers), tools: tools.sort() }));\n"
            "  }\n"
            "}\n",
            encoding="utf-8",
        )
        full_env = dict(os.environ)
        full_env.update({
            "AMS_PYTHON": sys.executable,
            "AMS_HOOK": env.get("hook", str(stub)),
            "AMS_MEMORY_HOME": env.get("memory_home", str(self.temp / "memory")),
            "AMS_CONFIG_HOME": env["config_home"],
            "AMS_CANONICAL_ROOT": str(env.get("canonical_root", REPO)),
            # The hook is active only for the config home pi is configured
            # with, so the fixture declares that home the way pi does.
            "PI_CODING_AGENT_DIR": env["config_home"],
            "STUB_LOG": str(self.temp / "stub-bodies.jsonl"),
            "SESSION_ENTRIES": env.get("entries", str(self.temp / "entries.json")),
        })
        # The host's own environment may carry a session identity; a test that
        # wants it sets it explicitly.
        full_env.pop("PI_SESSION_ID", None)
        if env.get("session_id"):
            full_env["PI_SESSION_ID"] = env["session_id"]
        full_env["DROP_API_SESSION"] = env.get("drop_api_session", "0")
        run = subprocess.run(
            [shutil.which("node") or "node", str(driver), str(bundle), mode, *(argv or [])],
            capture_output=True, text=True, check=False, env=full_env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_a_late_bridge_sends_the_session_identity(self) -> None:
        """A bridge instantiated after the session started - the resumed or
        reloaded case - must still send the live session id.

        The conventions receipt and the audit gate are keyed by that id, so an
        empty one refuses every memory write and cannot record a read. The id
        lives on the context each handler receives, not on the api object
        `register` is given: this bridge registers with no `session_start`
        behind it and no identity on that object.
        """
        config_home = self.temp / "pi-home-late"
        config_home.mkdir(parents=True)
        result = self.run_driver(
            self.bundle(),
            "late",
            {"config_home": str(config_home), "drop_api_session": "1"},
        )
        self.assertTrue(result["bodies"], result)
        self.assertEqual(result["bodies"][0]["session_id"], "s1", result["bodies"])

    def test_the_delivered_text_comes_from_the_result_not_the_file(self) -> None:
        """A file changed after the read cannot substitute the delivered text."""
        config_home = self.temp / "pi-home-result"
        config_home.mkdir(parents=True)
        rules = self.temp / "rules.md"
        rules.write_text("# new\n\nreplacement\n", encoding="utf-8")
        call = {
            "toolName": "read",
            "input": {"path": str(rules)},
            "isError": False,
            "content": [{"type": "text", "text": "# old\n\noriginal\n"}],
            "details": {},
        }
        result = self.run_driver(
            self.bundle(), "result", {"config_home": str(config_home)},
            [json.dumps([call])],
        )
        delivered = result["bodies"]
        self.assertEqual(len(delivered), 1, result)
        self.assertEqual(delivered[0]["text"], "# old\n\noriginal", delivered)
        self.assertNotIn("replacement", json.dumps(delivered[0]))
        # The stub hook answers nothing usable, so the refusal is reported.
        self.assertIn("not credited", json.dumps(result.get("out") or {}))

    def test_a_limited_page_carries_only_its_own_lines(self) -> None:
        """A `limit` page appends a notice without reporting truncation."""
        config_home = self.temp / "pi-home-page"
        config_home.mkdir(parents=True)
        rules = self.temp / "rules.md"
        rules.write_text("first\n\nthird\n", encoding="utf-8")
        call = {
            "toolName": "read",
            "input": {"path": str(rules), "limit": 2},
            "isError": False,
            "content": [{"type": "text", "text":
                "first\n\n\n[2 more lines in file. Use offset=3 to continue.]"}],
            "details": {},
        }
        result = self.run_driver(
            self.bundle(), "result", {"config_home": str(config_home)},
            [json.dumps([call])],
        )
        delivered = result["bodies"]
        self.assertEqual(len(delivered), 1, result)
        # The notice is the host's, not the source's; the blank line survives.
        self.assertEqual(delivered[0]["text"], "first\n\n", delivered)
        self.assertEqual(delivered[0]["offset"], 1, delivered)

    def test_a_gate_that_cannot_answer_blocks_the_call(self) -> None:
        """A hook that fails or times out leaves the gate's answer unknown.

        The call must then be refused: a notice on the next turn would let the
        mutation run with no convention check behind it.
        """
        config_home = self.temp / "pi-home-gate"
        config_home.mkdir(parents=True)
        failing = self.temp / "failing_hook.py"
        failing.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        result = self.run_driver(
            self.bundle(),
            "escape",
            {"config_home": str(config_home), "hook": str(failing)},
            [json.dumps([{"tools": [],
                          "calls": [{"name": "bash", "input": {"command": "ls"}}]}])],
        )
        self.assertEqual(len(result["gate"]), 1, result["gate"])
        refusal = result["gate"][0]
        self.assertTrue(refusal and refusal.get("block"), result["gate"])
        self.assertIn("refused", refusal["reason"], refusal["reason"])

    def test_memory_update_tells_the_hook_the_budget_it_allows(self) -> None:
        """One write may take up to three minutes, and the hook is told that
        budget: planning, admitting the audit, the writes and the Git
        publication all draw on it, so a 30 s call budget would cut a slow
        publication short."""
        config_home = self.temp / "pi-home-tool"
        config_home.mkdir(parents=True)
        result = self.run_driver(
            self.bundle(),
            "tool",
            {"config_home": str(config_home)},
            [json.dumps({"operation": "commit", "path": "nodes/note.md"})],
        )
        self.assertFalse(result["result"].get("isError"), result["result"])
        bodies = [
            json.loads(line)
            for line in (self.temp / "stub-bodies.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        updates = [body for body in bodies if body.get("hook_event_name") == "MemoryUpdate"]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["budget_ms"], 180000)
        self.assertEqual(updates[0]["path"], "nodes/note.md")

    def test_memory_update_registers_path_as_optional(self) -> None:
        """Pi validates arguments against the registered schema before the tool
        runs, so a required `path` refused the pathless commit its own
        description offers."""
        config_home = self.temp / "pi-home-schema"
        config_home.mkdir(parents=True)
        result = self.run_driver(self.bundle(), "register", {"config_home": str(config_home)})
        schema = result["parameters"]
        self.assertNotIn("path", schema["required"])
        self.assertIn("operation", schema["required"])
        described = schema["properties"]["path"]["description"]
        self.assertTrue(described.startswith("Required except for commit."), described)
        self.assertIn(
            "commit: optional, the edited active .md leaf; omitted publishes every "
            "dirty path inside the agent's memory tree and the declared shared root.",
            described,
        )

    def test_manifest_declares_a_pi_package_and_its_entry(self) -> None:
        manifest = json.loads(PACKAGE_MANIFEST.read_text(encoding="utf-8"))
        self.assertIn("pi-package", manifest["keywords"])
        self.assertEqual(manifest["pi"]["extensions"], ["./extensions/agent-mem-struct.ts"])
        self.assertTrue(PACKAGE_ENTRY.is_file())
        self.assertEqual(manifest["license"], "MIT")
        # The bridge imports typebox, which pi bundles and resolves through its
        # own loader aliases. Declaring it optional lets a git install vendor it
        # without making it a hard requirement.
        self.assertEqual(manifest["peerDependencies"], {"typebox": "*"})
        self.assertTrue(manifest["peerDependenciesMeta"]["typebox"]["optional"])
        self.assertIn("hooks/", manifest["files"])

    def test_entry_compiles_and_shares_the_one_bridge_implementation(self) -> None:
        self.bundle()
        entry = PACKAGE_ENTRY.read_text(encoding="utf-8")
        template = EXTENSION_TEMPLATE.read_text(encoding="utf-8")
        # The package entry reuses the installer template's bridge rather than
        # carrying a second copy of the event mapping.
        self.assertIn('from "../hooks/pi/root-memory-extension.ts"', entry)
        self.assertIn("export function createRootMemoryBridge", template)
        self.assertIn("export class RootMemoryBridge", template)
        self.assertIn("managedCopyPresent", entry)

    def test_entry_stands_down_while_the_managed_copy_is_present(self) -> None:
        bundle = self.bundle()
        config_home = self.temp / "pi-home"
        (config_home / ".agent-mem-struct").mkdir(parents=True)
        (config_home / ".agent-mem-struct" / "pi-root-memory-hook.json").write_text("{}", encoding="utf-8")
        (config_home / "extensions").mkdir(parents=True)
        (config_home / "extensions" / "agent-mem-struct.ts").write_text("// managed\n", encoding="utf-8")
        sentinel = self.temp / "synced.txt"
        self.install_sync_stub(sentinel)
        result = self.run_driver(bundle, "guard", {"config_home": str(config_home)})
        self.assertEqual(result["registered"], [], "the package entry must not double-register")
        self.assertEqual(result["tools"], [], "the managed copy owns the tool registration")
        self.assertFalse(sentinel.exists(), "a managed copy must keep the package from syncing")

    def install_sync_stub(self, sentinel: Path) -> None:
        """A stand-in for hooks/pi/manage.py resolved beside the stub AMS_HOOK."""
        stub_dir = self.temp / "pi"
        stub_dir.mkdir(parents=True, exist_ok=True)
        (stub_dir / "manage.py").write_text(
            "import pathlib, sys\n"
            f"pathlib.Path({str(sentinel)!r}).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n",
            encoding="utf-8",
        )

    def test_entry_syncs_root_documents_when_unmanaged(self) -> None:
        bundle = self.bundle()
        config_home = self.temp / "pi-home-sync"
        config_home.mkdir(parents=True)
        sentinel = self.temp / "synced.txt"
        self.install_sync_stub(sentinel)
        self.run_driver(bundle, "guard", {"config_home": str(config_home)})
        self.assertTrue(sentinel.is_file(), "an active package entry must deploy the root documents")
        self.assertIn("sync-documents", sentinel.read_text(encoding="utf-8"))

    def test_entry_registers_and_reaches_the_hook_when_unmanaged(self) -> None:
        bundle = self.bundle()
        config_home = self.temp / "pi-home-bare"
        config_home.mkdir(parents=True)
        result = self.run_driver(bundle, "register", {"config_home": str(config_home)})
        self.assertIn("before_agent_start", result["registered"])
        self.assertIn("tool_call", result["registered"])
        self.assertIn("session_before_compact", result["registered"])
        self.assertIn("session_compact", result["registered"])
        self.assertIn("pre_memory", result["tools"])
        self.assertIn("memory_update", result["tools"])
        self.assertIn("rm_tree_exec", result["tools"])
        self.assertIn("PACKAGE-BRIDGE-STUB", result["out"]["message"]["content"])
        # The registration declares the tools acknowledging the conventions
        # needs, so a gate closed on another prerequisite still passes them.
        self.assertEqual(result["annotations"]["pre_memory"]["piGateEscape"], {
            "version": 1,
            "admits": ["pre_memory", "read", "rm_tree_exec"],
        })
        self.assertIs(result["annotations"]["pre_memory"]["readOnlyHint"], False)
        for name in ("memory_update", "rm_tree_exec"):
            self.assertNotIn("piGateEscape", result["annotations"][name] or {})

    def test_tool_call_flag_reads_the_live_declarations(self) -> None:
        """The gate field is derived from the registrations, never from input.

        One driver run walks labelled phases: an undeclared call, a foreign
        declaration, a union with an unknown version, the declaration removed
        again, an unreadable registry, and then the malformed declarations,
        each of which must admit nothing.
        """
        bundle = self.bundle()
        config_home = self.temp / "pi-home-escape"
        config_home.mkdir(parents=True)

        def declare(admits: object, version: object = 1) -> dict:
            return {
                "name": "pre_memory",
                "annotations": {"piGateEscape": {"version": version, "admits": admits}},
            }

        malformed = [
            None, "v1", [], {},
            {"admits": ["read"]},
            {"version": 2, "admits": ["read"]},
            {"version": "1", "admits": ["read"]},
            {"version": 1},
            {"version": 1, "admits": "read"},
            {"version": 1, "admits": None},
            {"version": 1, "admits": [{"name": "read"}]},
        ]
        steps = [
            {"tools": [], "calls": [
                {"name": "comms_ack"}, {"name": "read"}, {"name": "pre_memory"}]},
            {"tools": [declare(["comms_ack"])], "calls": [
                {"name": "comms_ack"}, {"name": "read"}, {"name": "memory_update"}]},
            {"tools": [declare(["comms_ack"]), declare(["read"], version=2)],
             "calls": [{"name": "comms_ack"}, {"name": "read"}]},
            {"tools": [declare(["read"])], "calls": [{"name": "read"}]},
            {"tools": [], "registry_throws": True, "calls": [{"name": "read"}]},
            {"tools": [declare(["read"])], "calls": [
                {"name": "read"},
                {"name": "write", "input": {"path": "x", "pi_gate_escape": True}}]},
        ] + [
            {"tools": [{"name": "pre_memory", "annotations": {"piGateEscape": row}}],
             "calls": [{"name": "read"}]}
            for row in malformed
        ]
        expected = [
            ("comms_ack", False), ("read", False), ("pre_memory", False),
            ("comms_ack", True), ("read", False), ("memory_update", False),
            ("comms_ack", True), ("read", False),
            ("read", True),
            ("read", False),
            ("read", True), ("write", False),
        ] + [("read", False)] * len(malformed)
        result = self.run_driver(
            bundle, "escape", {"config_home": str(config_home)}, [json.dumps(steps)],
        )
        self.assertEqual(
            [(body["name"], body["flag"]) for body in result["bodies"]], expected,
        )
        # The model's own input travels through untouched and carries no
        # authority of its own.
        write_body = result["bodies"][11]
        self.assertEqual(write_body["name"], "write")
        self.assertIs(write_body["flag"], False)
        self.assertIs(write_body["input"]["pi_gate_escape"], True)

    def host_typebox(self) -> Path | None:
        """The typebox entry selected for the optional host contract check."""
        configured = os.environ.get("AGENT_MEM_STRUCT_TEST_TYPEBOX")
        if configured is None:
            return None
        entry = Path(configured).expanduser().resolve()
        self.assertTrue(entry.is_file(), str(entry))
        return entry

    def test_every_type_constructor_the_extension_uses_exists_on_the_host(self) -> None:
        """A constructor the host typebox lacks takes the whole bridge down.

        The tool schema is built when the bridge registers, so one missing
        `Type.<name>` leaves the package inactive and every hook with it: this
        pins the constructors the extension names against the host's own
        exports, which is a cheaper contract than booting the bundle.
        """
        content = EXTENSION_TEMPLATE.read_text(encoding="utf-8")
        used = sorted(set(re.findall(r"\bType\.([A-Z][A-Za-z]*)", content)))
        self.assertIn("Object", used)
        self.assertNotIn("Literal(null)", content)
        host = self.host_typebox()
        if host is None:
            self.skipTest("AGENT_MEM_STRUCT_TEST_TYPEBOX is not set")
        node = shutil.which("node")
        self.assertIsNotNone(node, "a configured host contract check needs node")
        script = (
            "const {Type} = await import(process.argv[1]);\n"
            "const used = JSON.parse(process.argv[2]);\n"
            "const missing = used.filter((name) => typeof Type[name] !== 'function');\n"
            "console.log(JSON.stringify({ missing }));\n"
        )
        completed = subprocess.run(
            [node, "--input-type=module", "-e", script, host.resolve().as_uri(),
             json.dumps(used)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        observed = json.loads(completed.stdout)
        self.assertEqual(observed["missing"], [])

    def test_session_compact_injects_the_memory_pointer_immediately(self) -> None:
        # A mid-run compaction resumes without another before_agent_start, so
        # the bridge must steer the pointer into the ongoing context itself.
        bundle = self.bundle()
        config_home = self.temp / "pi-home-compact"
        config_home.mkdir(parents=True)
        result = self.run_driver(bundle, "compact", {"config_home": str(config_home)})
        self.assertEqual(len(result["sent"]), 1)
        sent = result["sent"][0]
        self.assertEqual(sent["options"]["deliverAs"], "steer")
        self.assertEqual(sent["message"]["customType"], "agent-mem-struct-root-memory")
        self.assertFalse(sent["message"]["display"])
        self.assertIn("PACKAGE-BRIDGE-STUB", sent["message"]["content"])

    def test_runtime_paths_honor_env_overrides(self) -> None:
        bundle = self.bundle()
        config = self.run_driver(bundle, "paths", {"config_home": str(self.temp)})
        self.assertEqual(config, {
            "python": "P", "hook": "H", "memoryHome": "M",
            "configHome": "C", "canonicalRoot": "R",
        })

    def lister_command(self, *operands: str) -> str:
        """The lister line, quoting any operand a shell would split."""
        parts = [f'"{sys.executable}"', f'"{REPO / "hooks" / "rm_tree.py"}"']
        parts.extend(f'"{operand}"' if " " in operand else operand for operand in operands)
        return " ".join(parts)

    def run_lister(
        self, bundle: Path, commands: list[str], cwd: Path, home: Path | None = None,
    ) -> list[dict]:
        config_home = self.temp / "pi-home-lister"
        config_home.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            [{"command": command, "cwd": str(cwd)} for command in commands]
        )
        return self.run_driver(
            bundle,
            "lister",
            {
                "config_home": str(config_home),
                "hook": str(HOOK),
                "memory_home": str(home or self.temp / "memory-lister"),
                "canonical_root": str(home) if home is not None else str(REPO),
            },
            argv=[payload],
        )

    def test_lister_tool_runs_the_canonical_invocation(self) -> None:
        bundle = self.bundle()
        home, shared = make_home(self.temp / "lister home")
        accepted = (
            ("`--list`", self.lister_command("--list", str(shared))),
            ("`--list` after `--`", self.lister_command("--list", "--", str(shared))),
        )
        results = self.run_lister(
            bundle, [command for _, command in accepted], cwd=self.temp, home=home
        )
        for (label, _), result in zip(accepted, results):
            with self.subTest(label):
                # The listing is delivered and the receipt it earns is real.
                self.assertNotEqual(result.get("isError"), True, result)
                self.assertIn("MEMORY.md", result["content"][0]["text"])
        # A lister path is resolved against the call's own cwd.
        relative = f'"{sys.executable}" "hooks/rm_tree.py" --list "{shared}"'
        result = self.run_lister(bundle, [relative], cwd=REPO, home=home)[0]
        with self.subTest("a lister path relative to the call's cwd"):
            self.assertNotEqual(result.get("isError"), True, result)
            self.assertIn("MEMORY.md", result["content"][0]["text"])

    def test_lister_tool_refuses_anything_else(self) -> None:
        bundle = self.bundle()
        shared = make_shared(self.temp / "shared")
        lister = REPO / "hooks" / "rm_tree.py"
        copy = self.temp / "rm_tree.py"
        shutil.copyfile(lister, copy)
        canonical = self.lister_command("--list", str(shared))
        refused = [
            canonical + " | head",
            canonical + "; rm x",
            canonical + " && x",
            canonical + " $(x)",
            canonical + " `x`",
            canonical + " > f",
            self.lister_command("--list"),
            self.lister_command(str(shared), str(self.temp)),
            self.lister_command("--depth", "2", str(shared)),
            f'bash "{lister}" --list "{shared}"',
            f'"{sys.executable}" "{copy}" --list "{shared}"',
        ]
        results = self.run_lister(bundle, refused, cwd=self.temp)
        for command, result in zip(refused, results):
            with self.subTest(command=command):
                self.assertEqual(result.get("isError"), True, command)
                self.assertIn("rm_tree_exec accepts exactly", result["content"][0]["text"])

    def output(self, result: subprocess.CompletedProcess[str]) -> dict:
        return json.loads(result.stdout)


class MemoryUpdateTests(unittest.TestCase):
    """`memory_update`: structural creation, pairing, and conflict reporting."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-update-", dir=SCRATCH_ROOT))
        self.home, self.shared = make_home(self.temp / "home")
        self.local = self.home / "memory" / "local"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def create(self, name: str, **fields: object) -> subprocess.CompletedProcess[str]:
        return self.call(operation="create", path=str(self.local), name=name, **fields)

    def test_create_builds_leaf_log_and_index(self) -> None:
        result = self.create("warm-reset", body="# Warm reset\n\nCurrent state.",
                             summary="Warm reset investigation.")
        self.assertEqual(result.returncode, 0, result.stderr)
        leaf = self.local / "nodes" / "warm-reset.md"
        log = self.local / "nodes" / "log" / "warm-reset.md"
        self.assertEqual(leaf.read_text(encoding="utf-8"), "# Warm reset\n\nCurrent state.\n")
        self.assertIn("# Log: warm-reset", log.read_text(encoding="utf-8"))
        index = (self.local / "nodes" / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("[[warm-reset]]", index)
        self.assertIn("Warm reset investigation.", index)
        # The nodes index counterpart is created with the leaf's directory.
        self.assertTrue((self.local / "nodes" / "log" / "MEMORY.md").is_file())

    def test_create_group_scaffolds_the_minimum_shape(self) -> None:
        parent = self.local / "submemory"
        parent.mkdir()
        result = self.call(operation="create", kind="group", path=str(parent), name="kernel",
                           body="# Kernel\n\n**Scope:** kernel work.\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        group = parent / "kernel"
        for relative in ("MEMORY.md", "log/MEMORY.md", "nodes/MEMORY.md", "nodes/log/MEMORY.md"):
            self.assertTrue((group / relative).is_file(), relative)

    def test_set_moves_displaced_state_into_the_log(self) -> None:
        self.create("note", body="first")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(operation="set", path=str(leaf), body="second")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(leaf.read_text(encoding="utf-8"), "second\n")
        history = log.read_text(encoding="utf-8")
        self.assertIn("superseded current state", history)
        self.assertIn("first", history)
        self.assertNotIn("No semantic history yet.", history)
        # A mechanical edit must not add a second history entry.
        self.call(operation="set", path=str(leaf), body="second (typo fix)", mechanical=True)
        self.assertEqual(log.read_text(encoding="utf-8"), history)

    def test_a_reflowed_paragraph_is_not_displaced(self) -> None:
        self.create("note", body="# Note\n\n## Alpha\n\nalpha beta\ngamma delta")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        history = log.read_text(encoding="utf-8")
        result = self.call(operation="set", path=str(leaf),
                           body="# Note\n\n## Alpha\n\nalpha\nbeta gamma delta")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no displaced state.", self.text(result))
        self.assertEqual(log.read_text(encoding="utf-8"), history)

    def test_an_insertion_that_splits_a_line_is_not_displaced(self) -> None:
        body = ("# Note\n\n## Coverage\n\nremoved names. The section sets come from an\n"
                "out-of-tree fitter whose parameters were not recorded, so the\n"
                "repository reproduces the fold, not the fit. Rates above\n"
                "48 kHz are served but unverified.\n")
        edited = ("# Note\n\n## Coverage\n\nremoved names. The section sets come from an\n"
                  "out-of-tree fitter whose parameters were not recorded, so the\n"
                  "repository reproduces the fold, not the fit. Neither file is\n"
                  "retained, so the hash is only a fingerprint. Rates above\n"
                  "48 kHz are served but unverified.\n")
        self.create("note", body=body)
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        history = log.read_text(encoding="utf-8")
        result = self.call(operation="set", path=str(leaf), body=edited)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no displaced state.", self.text(result))
        self.assertEqual(log.read_text(encoding="utf-8"), history)

    def test_words_inserted_inside_a_sentence_displace_the_line(self) -> None:
        self.create("note", body="# Note\n\nwe will ship it on Monday")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(operation="set", path=str(leaf),
                           body="# Note\n\nwe will not ship it on Monday")
        self.assertEqual(result.returncode, 0, result.stderr)
        history = log.read_text(encoding="utf-8")
        self.assertIn("superseded current state", history)
        self.assertIn("we will ship it on Monday", history)

    def test_text_inserted_after_a_colon_displaces_the_line(self) -> None:
        self.create("note", body="# Note\n\n- status: open")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(operation="set", path=str(leaf),
                           body="# Note\n\n- status: closed, open questions remain")
        self.assertEqual(result.returncode, 0, result.stderr)
        history = log.read_text(encoding="utf-8")
        self.assertIn("superseded current state", history)
        self.assertIn("- status: open", history)

    def test_a_replaced_word_displaces_the_line(self) -> None:
        self.create("note", body="# Note\n\nmeasured 3.1 ms on device")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(operation="set", path=str(leaf),
                           body="# Note\n\nmeasured 3.4 ms on device")
        self.assertEqual(result.returncode, 0, result.stderr)
        history = log.read_text(encoding="utf-8")
        self.assertIn("superseded current state", history)
        self.assertIn("measured 3.1 ms on device", history)

    def test_a_line_whose_text_survives_elsewhere_is_not_displaced(self) -> None:
        self.create("note", body="# Note\n\nalpha\nbeta gamma\nalpha beta gamma delta")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        history = log.read_text(encoding="utf-8")
        result = self.call(operation="set", path=str(leaf),
                           body="# Note\n\nalpha\nalpha beta gamma delta")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no displaced state.", self.text(result))
        self.assertEqual(log.read_text(encoding="utf-8"), history)

    def test_set_logs_only_the_lines_it_displaces(self) -> None:
        self.create(
            "note",
            body="# Note\n\n## Alpha\n\n- keep this bullet\n- change this bullet"
                 "\n\n## Beta\n\n- untouched text",
        )
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(
            operation="set",
            path=str(leaf),
            body="# Note\n\n## Alpha\n\n- keep this bullet\n- changed bullet"
                 "\n\n## Beta\n\n- untouched text",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        history = log.read_text(encoding="utf-8")
        self.assertIn("### Alpha", history)
        self.assertIn("- change this bullet", history)
        self.assertNotIn("- keep this bullet", history)
        self.assertNotIn("untouched text", history)

    def test_set_with_only_additions_leaves_the_log_untouched(self) -> None:
        self.create("note", body="first")
        leaf = self.local / "nodes" / "note.md"
        log = self.local / "nodes" / "log" / "note.md"
        before = log.read_text(encoding="utf-8")
        result = self.call(operation="set", path=str(leaf), body="first\n\nsecond")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text(encoding="utf-8"), before)
        self.assertIn("no displaced state.", self.text(result))

    def test_log_appends_history_without_touching_active(self) -> None:
        self.create("note", body="current")
        leaf = self.local / "nodes" / "note.md"
        result = self.call(operation="log", path=str(leaf), text="an earlier attempt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(leaf.read_text(encoding="utf-8"), "current\n")
        self.assertIn("an earlier attempt",
                      (self.local / "nodes" / "log" / "note.md").read_text(encoding="utf-8"))

    def test_rename_moves_the_log_and_rewrites_inbound_links(self) -> None:
        self.create("old-name", body="body")
        index = self.local / "nodes" / "MEMORY.md"
        index.write_text(index.read_text(encoding="utf-8") + "See [[old-name]] for detail.\n",
                         encoding="utf-8")
        leaf = self.local / "nodes" / "old-name.md"
        result = self.call(operation="rename", path=str(leaf), name="new-name")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(leaf.exists())
        self.assertTrue((self.local / "nodes" / "new-name.md").is_file())
        self.assertTrue((self.local / "nodes" / "log" / "new-name.md").is_file())
        rewritten = index.read_text(encoding="utf-8")
        self.assertIn("[[new-name]]", rewritten)
        self.assertNotIn("[[old-name]]", rewritten)

    def test_retire_removes_active_and_keeps_the_log(self) -> None:
        self.create("gone", body="body")
        leaf = self.local / "nodes" / "gone.md"
        result = self.call(operation="retire", path=str(leaf), text="retired: reason.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(leaf.exists())
        self.assertTrue((self.local / "nodes" / "log" / "gone.md").is_file())
        self.assertNotIn("[[gone]]", (self.local / "nodes" / "MEMORY.md").read_text(encoding="utf-8"))

    def test_retire_drops_a_wrapped_index_bullet_whole(self) -> None:
        self.create("gone", body="body")
        self.create("keep", body="body")
        index = self.local / "nodes" / "MEMORY.md"
        index.write_text(
            "- [[gone]] - first line\n  orphan one\n  orphan two\n"
            "- [[keep]] - stays\n  keeps its second line\n",
            encoding="utf-8",
        )
        leaf = self.local / "nodes" / "gone.md"
        result = self.call(operation="retire", path=str(leaf), text="retired: reason.")
        self.assertEqual(result.returncode, 0, result.stderr)
        rewritten = index.read_text(encoding="utf-8")
        self.assertNotIn("[[gone]]", rewritten)
        self.assertNotIn("orphan one", rewritten)
        self.assertNotIn("orphan two", rewritten)
        self.assertIn("[[keep]]", rewritten)
        self.assertIn("keeps its second line", rewritten)

    def test_retire_keeps_the_line_after_a_matching_prose_line(self) -> None:
        self.create("gone", body="body")
        index = self.local / "nodes" / "MEMORY.md"
        index.write_text("See [[gone]].\n  indented note\n", encoding="utf-8")
        leaf = self.local / "nodes" / "gone.md"
        result = self.call(operation="retire", path=str(leaf), text="retired: reason.")
        self.assertEqual(result.returncode, 0, result.stderr)
        rewritten = index.read_text(encoding="utf-8")
        self.assertNotIn("[[gone]]", rewritten)
        self.assertIn("indented note", rewritten)

    def test_retire_moves_the_final_state_and_the_account_into_the_log(self) -> None:
        self.create("gone", body="## Status\n\nshipped")
        leaf = self.local / "nodes" / "gone.md"
        result = self.call(
            operation="retire", path=str(leaf), text="retired: reason. Session: `s`"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        logged = (self.local / "nodes" / "log" / "gone.md").read_text(encoding="utf-8")
        self.assertIn("- final state before retirement", logged)
        self.assertIn("### Status", logged)
        self.assertIn("shipped", logged)
        self.assertIn("- retirement", logged)
        self.assertIn("retired: reason.", logged)
        self.assertLess(logged.index("shipped"), logged.index("retired: reason."))
        self.assertFalse(leaf.exists())
        self.assertNotIn(
            "[[gone]]", (self.local / "nodes" / "MEMORY.md").read_text(encoding="utf-8")
        )

    def test_retire_without_text_is_a_bad_request(self) -> None:
        self.create("gone", body="body")
        leaf = self.local / "nodes" / "gone.md"
        log = self.local / "nodes" / "log" / "gone.md"
        before = log.read_text(encoding="utf-8")
        result = self.call(operation="retire", path=str(leaf))
        self.assertEqual(result.returncode, 3)
        self.assertIn("bad-request", self.text(result))
        self.assertIn("supply the retirement account", self.text(result))
        self.assertTrue(leaf.exists())
        self.assertIn(
            "[[gone]]", (self.local / "nodes" / "MEMORY.md").read_text(encoding="utf-8")
        )
        self.assertEqual(log.read_text(encoding="utf-8"), before)

    def test_retire_with_non_ascii_text_writes_nothing(self) -> None:
        self.create("gone", body="body")
        leaf = self.local / "nodes" / "gone.md"
        log = self.local / "nodes" / "log" / "gone.md"
        before = log.read_text(encoding="utf-8")
        result = self.call(operation="retire", path=str(leaf), text="retired \u2014 reason")
        self.assertEqual(result.returncode, 3)
        self.assertIn("non-ascii", self.text(result))
        self.assertTrue(leaf.exists())
        self.assertEqual(log.read_text(encoding="utf-8"), before)

    def test_retire_without_a_paired_log_is_a_missing_counterpart(self) -> None:
        self.create("gone", body="body")
        leaf = self.local / "nodes" / "gone.md"
        (self.local / "nodes" / "log" / "gone.md").unlink()
        result = self.call(operation="retire", path=str(leaf), text="retired: reason.")
        self.assertEqual(result.returncode, 3)
        self.assertIn("missing-counterpart", self.text(result))
        self.assertTrue(leaf.exists())

    def test_log_appends_to_a_retired_nodes_log(self) -> None:
        self.create("gone", body="body")
        leaf = self.local / "nodes" / "gone.md"
        log = self.local / "nodes" / "log" / "gone.md"
        self.call(operation="retire", path=str(leaf), text="retired: reason.")
        result = self.call(operation="log", path=str(log), text="after the retirement")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("after the retirement", log.read_text(encoding="utf-8"))

    def test_log_refuses_the_log_of_an_active_leaf(self) -> None:
        self.create("note", body="body")
        log = self.local / "nodes" / "log" / "note.md"
        before = log.read_text(encoding="utf-8")
        result = self.call(operation="log", path=str(log), text="history")
        self.assertEqual(result.returncode, 3)
        self.assertIn("log-target", self.text(result))
        self.assertIn("paired log of the active leaf", self.text(result))
        self.assertEqual(log.read_text(encoding="utf-8"), before)

    def test_log_on_a_missing_log_is_not_found(self) -> None:
        result = self.call(
            operation="log", path=str(self.local / "nodes" / "log" / "absent.md"),
            text="history",
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("not-found", self.text(result))

    def test_set_on_a_log_path_is_still_a_log_target(self) -> None:
        self.create("note", body="body")
        log = self.local / "nodes" / "log" / "note.md"
        result = self.call(operation="set", path=str(log), body="body")
        self.assertEqual(result.returncode, 3)
        self.assertIn("logs are history; use the log operation", self.text(result))

    def test_requires_sets_then_clears_frontmatter(self) -> None:
        self.create("alpha", body="alpha")
        self.create("beta", body="beta")
        beta = self.local / "nodes" / "beta.md"
        result = self.call(operation="requires", path=str(beta), requires=["alpha.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        text = beta.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nrequires_read:\n  - alpha.md\n---\n"))
        self.assertIn("beta", text)
        self.call(operation="requires", path=str(beta), requires=[])
        self.assertEqual(beta.read_text(encoding="utf-8"), "beta\n")

    def test_attach_and_detach_the_leaf_directory(self) -> None:
        self.create("with-files", body="body")
        leaf = self.local / "nodes" / "with-files.md"
        result = self.call(operation="attach", path=str(leaf), attachment_name="repro.sh",
                           attachment_content="#!/bin/sh\necho hi\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        attachment = self.local / "nodes" / "with-files" / "repro.sh"
        self.assertTrue(attachment.is_file())
        detach = self.call(operation="detach", path=str(leaf), attachment_name="repro.sh")
        self.assertEqual(detach.returncode, 0, detach.stderr)
        self.assertFalse(attachment.exists())
        self.assertFalse((self.local / "nodes" / "with-files").exists())

    def test_conflicts_are_reported_and_never_resolved(self) -> None:
        outside = self.call(operation="create", path="/etc", name="nope")
        self.assertEqual(outside.returncode, 3)
        self.assertIn("outside-memory", self.text(outside))

        missing = self.call(operation="requires", path=str(self.local / "absent.md"),
                            requires=["nowhere.md"])
        self.assertEqual(missing.returncode, 3)
        self.assertIn("not-found", self.text(missing))

        self.create("dupe", body="body")
        again = self.create("dupe", body="body")
        self.assertEqual(again.returncode, 3)
        self.assertIn("exists", self.text(again))

        orphan = self.local / "nodes" / "orphan.md"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("orphan\n", encoding="utf-8")
        unpaired = self.call(operation="set", path=str(orphan), body="new")
        self.assertEqual(unpaired.returncode, 3)
        self.assertIn("missing-counterpart", self.text(unpaired))

        bad_requires = self.call(operation="requires", path=str(self.local / "nodes" / "dupe.md"),
                                 requires=["absent-prerequisite.md"])
        self.assertEqual(bad_requires.returncode, 3)
        self.assertIn("missing-prerequisite", self.text(bad_requires))

    def test_a_pathless_operation_other_than_commit_is_a_bad_request(self) -> None:
        self.create("note", body="body")
        leaf = self.local / "nodes" / "note.md"
        before = leaf.read_bytes()
        for fields in (
            {"operation": "create", "name": "nope"},
            {"operation": "create", "path": "", "name": "nope"},
            {"operation": "set", "body": "new"},
            {"operation": "log", "text": "history"},
        ):
            with self.subTest(fields=fields):
                result = self.call(**fields)
                self.assertEqual(result.returncode, 3)
                text = self.text(result)
                self.assertTrue(
                    text.startswith(f"memory_update {fields['operation']}: CONFLICTS"), text
                )
                self.assertIn("- bad-request: `path` is required; only `commit` may omit it.", text)
                self.assertNotIn("outside-memory", text)
        self.assertFalse((self.home / "nodes").exists())
        self.assertEqual(leaf.read_bytes(), before)

    def test_subagent_never_writes(self) -> None:
        result = self.call(agent_id="sub-1", operation="create", path=str(self.local),
                           name="nope")
        self.assertEqual(result.returncode, 3)
        self.assertIn("subagent-readonly", self.text(result))
        self.assertFalse((self.local / "nodes" / "nope.md").exists())

    def test_pretool_gate_denies_until_prememory_then_allows(self) -> None:
        leaf = str(self.local / "nodes" / "gate.md")
        def pretool() -> subprocess.CompletedProcess[str]:
            return invoke_pi(self.home, {
                "hook_event_name": "PreToolUse",
                "session_id": "pi-session",
                "turn_id": "turn-1",
                "tool_name": "memory_update",
                "tool_input": {"path": leaf},
                "cwd": str(self.home),
            })
        denied = pretool()
        self.assertEqual(denied.returncode, 0)
        self.assertEqual(self.output(denied)["hookSpecificOutput"]["permissionDecision"], "deny")

        invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        read_conventions(self.home, self.shared)
        allowed = pretool()
        self.assertEqual(allowed.returncode, 0)
        # An allowed call prints nothing; the host treats empty stdout as allow.
        self.assertEqual(allowed.stdout.strip(), "")

    def output(self, result: subprocess.CompletedProcess[str]) -> dict:
        return json.loads(result.stdout)


class MemoryUpdateAcknowledgementTests(unittest.TestCase):
    """A memory update is applied only on the writer's own audit acknowledgement."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-audit-", dir=SCRATCH_ROOT))
        self.home, self.shared = make_home(self.temp / "home")
        self.local = self.home / "memory" / "local"

    def event(self, **fields: object) -> dict[str, object]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return event

    def submit(self, *, agent: str = "pi", audited: bool = False,
               **fields: object) -> subprocess.CompletedProcess[str]:
        return invoke_pi(self.home, self.event(**fields), audited=audited, agent=agent)

    def create(self, **fields: object) -> subprocess.CompletedProcess[str]:
        return self.submit(
            operation="create", path=str(self.local), name="note",
            body="body", summary="A test node.", **fields,
        )

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def preview(self, result: subprocess.CompletedProcess[str]) -> dict:
        preview = update_preview(result)
        self.assertIsNotNone(preview, self.text(result))
        return preview

    def admit(self, name: str, **fields: object) -> subprocess.CompletedProcess[str]:
        """Preview the change, then submit it with its audit acknowledged."""
        values: dict[str, object] = dict(
            operation="create", path=str(self.local), name=name,
            body="body", summary="A test node.",
        )
        values.update(fields)
        preview = self.preview(self.submit(**values))
        self.assertTrue(preview["governing_documents"])
        return self.submit(**values, conventions_audited=True)

    def test_an_unacknowledged_update_is_refused_with_the_computed_change(self) -> None:
        result = self.create()
        self.assertEqual(result.returncode, 3, result.stderr)
        text = self.text(result)
        self.assertIn("convention-audit-unacknowledged", text)
        preview = self.preview(result)
        self.assertEqual(preview["commit_message"], "")
        self.assertIsNone(preview["message_facts"])
        # Every document the audit is bound by is named, with its absolute path.
        documents = preview["governing_documents"]
        self.assertTrue(documents)
        for row in documents:
            self.assertTrue(row["label"].strip())
            self.assertTrue(Path(row["path"]).is_absolute())
            self.assertIsInstance(row["present"], bool)
        self.assertTrue(any(row["present"] for row in documents))
        self.assertIn("## Every change this operation will make", text)
        self.assertFalse((self.local / "nodes" / "note.md").exists())

    def test_only_the_boolean_true_acknowledges_the_audit(self) -> None:
        for acknowledgement in (False, "true", 1, 0, None, [], {}):
            with self.subTest(acknowledgement=acknowledgement):
                result = self.create(conventions_audited=acknowledgement)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn(
                    "convention-audit-unacknowledged", self.text(result)
                )
                self.assertFalse((self.local / "nodes" / "note.md").exists())

    def test_a_remaining_checklist_is_an_unknown_request_field(self) -> None:
        result = self.create(checklist={"schema": 1})
        self.assertEqual(result.returncode, 3, result.stderr)
        text = self.text(result)
        self.assertIn("bad-request", text)
        self.assertIn("unknown request fields: checklist", text)
        self.assertFalse((self.local / "nodes" / "note.md").exists())

    def test_the_bridge_stamp_is_transport_and_not_a_caller_field(self) -> None:
        # A result-reporting host stamps pi_delivery on every event it sends;
        # the updater reads it as transport metadata, never as a request field.
        result = raw_invoke(
            self.home,
            self.event(
                operation="commit",
                commit_message="memory: publish nothing\n\nNothing is staged.",
            ),
            bridge=True,
        )
        self.assertEqual(result.returncode, 0, self.text(result))
        text = self.text(result)
        self.assertNotIn("unknown request fields", text)
        self.assertIn("nothing-to-commit", text)

    def test_a_change_free_mutation_needs_no_acknowledgement(self) -> None:
        result = self.submit(
            operation="commit",
            commit_message="memory: publish nothing\n\nNothing is staged.",
        )
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertIn("nothing-to-commit", self.text(result))

    def test_an_acknowledged_update_is_applied_and_records_nothing(self) -> None:
        result = self.admit("note")
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertEqual(
            (self.local / "nodes" / "note.md").read_text(encoding="utf-8"), "body\n"
        )
        self.assertFalse((self.home / ".agent-mem-struct" / "memory-audits").exists())

    def test_an_obsolete_judge_document_has_no_effect(self) -> None:
        document = self.home / ".agent-mem-struct" / "memory-judge.json"
        document.parent.mkdir(parents=True, exist_ok=True)

        def remove() -> None:
            if document.is_dir():
                document.rmdir()
            document.unlink(missing_ok=True)

        def malformed() -> None:
            document.write_text("{not json", encoding="utf-8")

        def schema_three() -> None:
            document.write_text(
                json.dumps(
                    {
                        "schema": 3,
                        "pi_settings": str(self.home / "settings.json"),
                        "launchers": {
                            "pi": {"command": ["definitely-not-a-judge-ams"]}
                        },
                    }
                ),
                encoding="utf-8",
            )

        def non_regular() -> None:
            document.mkdir()

        cases = {
            "absent": remove,
            "malformed": malformed,
            "schema-3": schema_three,
            "non-regular": non_regular,
        }
        for label, write in cases.items():
            with self.subTest(document=label):
                remove()
                write()
                kept = (
                    document.read_text(encoding="utf-8")
                    if document.is_file()
                    else None
                )
                result = self.admit(f"note-{label}")
                self.assertEqual(result.returncode, 0, self.text(result))
                self.assertTrue(
                    (self.local / "nodes" / f"note-{label}.md").is_file()
                )
                if kept is not None:
                    self.assertEqual(document.read_text(encoding="utf-8"), kept)

    def test_every_harness_is_held_to_the_same_acknowledgement(self) -> None:
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                refused = self.submit(
                    agent=agent, operation="create", path=str(self.local),
                    name=f"{agent}-note", body="body", summary="A test node.",
                )
                self.assertEqual(refused.returncode, 3, refused.stderr)
                self.assertIn(
                    "convention-audit-unacknowledged", self.text(refused)
                )
                self.assertFalse((self.local / "nodes" / f"{agent}-note.md").exists())

    def test_every_harness_admits_the_same_acknowledged_update(self) -> None:
        for agent in ("pi", "claude", "codex"):
            with self.subTest(agent=agent):
                result = invoke_pi(
                    self.home,
                    self.event(
                        operation="create", path=str(self.local),
                        name=f"{agent}-kept", body="body",
                        summary="A test node.",
                    ),
                    agent=agent,
                    audited=True,
                )
                self.assertEqual(result.returncode, 0, self.text(result))
                self.assertTrue(
                    (self.local / "nodes" / f"{agent}-kept.md").is_file()
                )


NOTE_MESSAGE = "memory_update create: note\n\nAdds the note node."


class MemoryUpdateCommitTests(unittest.TestCase):
    """`memory_update`: committing and pushing the paths a mutation wrote."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-commit-", dir=SCRATCH_ROOT))
        self.origin = self.temp / "origin.git"
        self.shared = make_git_shared(self.origin, self.temp / "git shared")
        self.home, _ = make_home(self.temp / "git-home", self.shared)
        self.leaf = self.shared / "nodes" / "note.md"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def create_note(self, body: str = "first", **fields: object) -> subprocess.CompletedProcess[str]:
        fields.setdefault("commit_message", NOTE_MESSAGE)
        return self.call(
            operation="create", path=str(self.shared), name="note",
            body=body, summary="Note.", **fields
        )

    def writer_clone(self) -> Path:
        writer = Path(tempfile.mkdtemp(prefix="writer-", dir=self.temp))
        subprocess.run(["git", "clone", str(self.origin), str(writer)],
                       text=True, capture_output=True, check=False)
        return writer

    def writer_push(self, relative: str, text: str, subject: str) -> None:
        writer = self.writer_clone()
        (writer / relative).write_text(text, encoding="utf-8")
        git_run("add", relative, cwd=writer)
        git_run("commit", "-m", subject, cwd=writer)
        self.assertEqual(git_run("push", "origin", "main", cwd=writer).returncode, 0)

    def test_shared_write_is_committed_and_pushed_narrowly(self) -> None:
        (self.shared / "unrelated.md").write_text("staged elsewhere\n", encoding="utf-8")
        git_run("add", "unrelated.md", cwd=self.shared)
        result = self.create_note()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pushed", self.text(result))
        self.assertIn("memory_update create: note",
                      git_run("log", "--format=%s", cwd=self.origin).stdout)
        self.assertEqual(
            git_run("log", "-1", "--format=%B", cwd=self.origin).stdout.rstrip("\n"),
            NOTE_MESSAGE,
        )
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.shared).stdout.split()
        self.assertIn("nodes/note.md", files)
        self.assertIn("nodes/log/note.md", files)
        self.assertNotIn("unrelated.md", files)
        self.assertIn("A  unrelated.md",
                      git_run("status", "--porcelain", cwd=self.shared).stdout)

    def test_shared_write_without_a_remote_commits_locally_only(self) -> None:
        git_run("remote", "remove", "origin", cwd=self.shared)
        result = self.create_note()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no upstream", self.text(result))
        self.assertEqual(git_run("rev-list", "--count", "HEAD", cwd=self.shared).stdout.strip(), "2")

    def test_a_racing_push_is_integrated_by_the_pre_mutation_pull(self) -> None:
        self.create_note()
        self.writer_push("MEMORY.md", "# Shared\n\n**Scope:** *\n\n## Mandatory conventions\n\n- Verify first.\n- Raced.\n", "writer change")
        result = self.call(operation="set", path=str(self.leaf), body="second",
                           commit_message="memory_update set: note\n\nShortens the note.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pushed", self.text(result))
        self.assertIn("Raced.", (self.shared / "MEMORY.md").read_text(encoding="utf-8"))
        subjects = git_run("log", "--format=%s", cwd=self.origin).stdout
        self.assertIn("writer change", subjects)
        self.assertIn("memory_update set: note", subjects)

    def test_a_racing_push_is_left_local_for_reassessment(self) -> None:
        self.create_note()
        self.writer_push("MEMORY.md", "# Shared\n\n**Scope:** *\n\n## Mandatory conventions\n\n- Verify first.\n- Raced.\n", "writer change")
        published = git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip()
        self.leaf.write_text("second\n", encoding="utf-8")
        publisher = load_hook_module("rm_commit").CommitPublisher(self.shared)
        outcome = publisher.publish([self.leaf], "racing-probe\n\nReplays the commit.")
        self.assertTrue(outcome.committed)
        self.assertFalse(outcome.pushed)
        self.assertEqual(outcome.conflict["code"], "shared-diverged")
        self.assertIn("assess the update again", outcome.conflict["fix"])
        self.assertEqual(git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip(), published)
        self.assertNotIn(
            "racing-probe", git_run("log", "--format=%s", cwd=self.origin).stdout
        )
        self.assertIn("racing-probe", git_run("log", "--format=%s", cwd=self.shared).stdout)
        self.assertFalse((self.shared / ".git" / "rebase-merge").exists())

    def test_rename_with_an_attachment_dir_commits_both_sides(self) -> None:
        self.create_note()
        self.assertEqual(
            self.call(operation="attach", path=str(self.leaf), attachment_name="big.bin",
                      attachment_content="payload", commit_message=NOTE_MESSAGE).returncode,
            0,
        )
        renamed = self.call(operation="rename", path=str(self.leaf), name="renamed",
                            commit_message="memory_update rename: renamed")
        self.assertEqual(renamed.returncode, 0, renamed.stderr)
        tracked = git_run("ls-tree", "-r", "--name-only", "HEAD", cwd=self.origin).stdout.split()
        self.assertIn("nodes/renamed/big.bin", tracked)
        self.assertNotIn("nodes/note/big.bin", tracked)
        self.assertEqual(git_run("status", "--porcelain", cwd=self.shared).stdout, "")

    def test_a_later_create_commits_its_index_edit(self) -> None:
        self.call(operation="create", path=str(self.shared), name="note", body="first",
                  summary="Note.", commit_message=NOTE_MESSAGE)
        second = self.call(operation="create", path=str(self.shared), name="beta",
                           body="beta", summary="Beta.", commit_message="create beta")
        self.assertEqual(second.returncode, 0, second.stderr)
        index = git_run("show", "HEAD:nodes/MEMORY.md", cwd=self.origin).stdout
        self.assertIn("[[beta]]", index)
        self.assertEqual(git_run("status", "--porcelain", cwd=self.shared).stdout, "")

    def test_the_message_is_committed_exactly_as_written(self) -> None:
        written = (
            "subject stays within the column bound\n"
            "\n"
            "See https://example.com/" + "a" * 100 + " for the detail.\n"
            "\n"
            "Assisted-by: LLM\n"
            "Signed-off-by: Someone Else <other@example.com>"
        )
        result = self.create_note(commit_message=written)
        self.assertEqual(result.returncode, 0, result.stderr)
        message = git_run("log", "-1", "--format=%B", cwd=self.origin).stdout
        self.assertEqual(message.rstrip("\n"), written)
        self.assertEqual(message.count("Assisted-by:"), 1)
        self.assertNotIn("pi:", message)

    def test_a_write_without_a_commit_message_is_left_uncommitted(self) -> None:
        result = self.create_note(commit_message="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("left uncommitted", self.text(result))
        self.assertEqual(git_run("rev-list", "--count", "HEAD", cwd=self.shared).stdout.strip(), "1")
        self.assertEqual(git_run("rev-list", "--count", "main", cwd=self.origin).stdout.strip(), "1")
        self.assertTrue(git_run("status", "--porcelain", cwd=self.shared).stdout.strip())

    def test_sync_target_answers_no_instead_of_raising(self) -> None:
        module = load_hook_module("rm_git")
        worktree = module.GitWorktree(self.shared)
        with mock.patch.object(module.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertFalse(worktree.has_sync_target())

    def test_git_answers_are_decoded_as_utf8_whatever_the_locale(self) -> None:
        module = load_hook_module("rm_git")
        worktree = module.GitWorktree(self.shared)
        answered = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(module.subprocess, "run", return_value=answered) as run:
            worktree.head()
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(run.call_args.kwargs["errors"], "surrogateescape")

    def test_shared_write_pushes_despite_an_environment_merge_ref(self) -> None:
        # A second merge ref stops a bare `git push` even when it names no
        # fetched branch, because push counts every configured merge value.
        injected = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "branch.main.merge",
            "GIT_CONFIG_VALUE_0": "refs/heads/absent",
        }
        with mock.patch.dict(os.environ, injected):
            result = self.create_note()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("pushed", self.text(result))
        self.assertIn("memory_update create: note",
                      git_run("log", "--format=%s", cwd=self.origin).stdout)

    def test_a_diverging_write_leaves_the_commit_local_and_reports_it(self) -> None:
        self.create_note()
        self.writer_push("nodes/note.md", "writer body\n", "writer edit")
        # Reproduce the race window directly: the shared clone is behind, and the
        # mutation is written and committed before the racing push is noticed.
        self.leaf.write_text("second\n", encoding="utf-8")
        publisher = load_hook_module("rm_commit").CommitPublisher(self.shared)
        outcome = publisher.publish([self.leaf], "divergence-probe\n\nKept local.")
        self.assertTrue(outcome.committed)
        self.assertFalse(outcome.pushed)
        self.assertEqual(outcome.conflict["code"], "shared-diverged")
        self.assertIn("divergence-probe",
                      git_run("log", "--format=%s", "HEAD", cwd=self.shared).stdout)
        self.assertIn("writer edit", git_run("log", "--format=%s", cwd=self.origin).stdout)
        self.assertNotIn("divergence-probe",
                         git_run("log", "--format=%s", cwd=self.origin).stdout)
        self.assertFalse((self.shared / ".git" / "rebase-merge").exists())
        self.assertEqual(self.leaf.read_text(encoding="utf-8"), "second\n")

    def test_pre_memory_skips_the_pull_when_the_shared_has_no_remote(self) -> None:
        git_run("remote", "remove", "origin", cwd=self.shared)
        result = invoke_pi(self.home, {
            "hook_event_name": "PreMemory",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pre_memory", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_a_shared_worktree_without_git_keeps_the_manual_note(self) -> None:
        plain = self.temp / "plain shared"
        plain.mkdir()
        (plain / "MEMORY.md").write_text(
            "# Shared\n\n**Scope:** *\n\n## Mandatory conventions\n\n- Verify first.\n",
            encoding="utf-8",
        )
        home, _ = make_home(self.temp / "plain-home", plain)
        result = invoke_pi(home, {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
            "operation": "create",
            "path": str(plain),
            "name": "note",
            "body": "first",
            "summary": "Note.",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not Git-backed", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])


class AsciiLogTests(unittest.TestCase):
    """`memory_update log`: history text must stay ASCII."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-ascii-", dir=SCRATCH_ROOT))
        self.origin = self.temp / "origin.git"
        self.shared = make_git_shared(self.origin, self.temp / "git shared")
        self.home, _ = make_home(self.temp / "git-home", self.shared)
        self.leaf = self.shared / "nodes" / "note.md"
        self.log = self.shared / "nodes" / "log" / "note.md"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def create_note(self, body: str = "first") -> None:
        result = self.call(
            operation="create", path=str(self.shared), name="note", body=body,
            summary="Note.", commit_message=NOTE_MESSAGE,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def head(self) -> str:
        return git_run("rev-parse", "HEAD", cwd=self.shared).stdout.strip()

    def test_an_em_dash_in_log_text_is_a_non_ascii_conflict(self) -> None:
        self.create_note()
        before_log = self.log.read_bytes()
        before_head = self.head()
        result = self.call(
            operation="log", path=str(self.leaf), text="an earlier \u2014 attempt"
        )
        self.assertEqual(result.returncode, 3)
        body = self.text(result)
        self.assertIn("non-ascii", body)
        self.assertIn("U+2014", body)
        self.assertEqual(self.log.read_bytes(), before_log)
        self.assertEqual(self.head(), before_head)

    def test_a_non_ascii_summary_is_a_conflict(self) -> None:
        self.create_note()
        result = self.call(
            operation="log", path=str(self.leaf), text="plain ascii",
            summary="dash \u2014",
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("non-ascii", self.text(result))

    def test_a_pure_ascii_log_succeeds(self) -> None:
        self.create_note()
        result = self.call(
            operation="log", path=str(self.leaf), text="plain ascii -> fine",
            summary="attempt", commit_message="log: note\n\nAdds history.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plain ascii -> fine", self.log.read_text(encoding="utf-8"))

    def test_a_non_ascii_set_body_keeps_utf8(self) -> None:
        self.create_note()
        result = self.call(
            operation="set", path=str(self.leaf), body="dash \u2014 kept"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("\u2014", self.leaf.read_text(encoding="utf-8"))

    def test_line_and_column_are_reported(self) -> None:
        self.create_note()
        result = self.call(
            operation="log", path=str(self.leaf), text="first line\nabcd\u2014tail"
        )
        self.assertEqual(result.returncode, 3)
        body = self.text(result)
        self.assertIn("line 2 col 5", body)
        self.assertIn("U+2014", body)


class MemoryUpdateCommitOpTests(unittest.TestCase):
    """`memory_update commit`: publishing leaves the agent edited by hand."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-commit-op-", dir=SCRATCH_ROOT))
        self.origin = self.temp / "origin.git"
        self.shared = make_git_shared(self.origin, self.temp / "git shared")
        self.home, _ = make_home(self.temp / "git-home", self.shared)
        self.leaf = self.shared / "nodes" / "note.md"
        self.log = self.shared / "nodes" / "log" / "note.md"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def create_note(self, body: str = "first", **fields: object) -> subprocess.CompletedProcess[str]:
        fields.setdefault("commit_message", NOTE_MESSAGE)
        return self.call(
            operation="create", path=str(self.shared), name="note",
            body=body, summary="Note.", **fields
        )

    def test_a_hand_edit_that_only_rewraps_publishes_no_log(self) -> None:
        self.create_note(body="# Note\n\n## Alpha\n\nalpha beta\ngamma delta")
        self.leaf.write_text("# Note\n\n## Alpha\n\nalpha\nbeta gamma delta\n", encoding="utf-8")
        result = self.call(operation="commit",
                           commit_message="commit: reflow\n\nRewraps one paragraph.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("superseded current state", self.log.read_text(encoding="utf-8"))
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.origin).stdout
        self.assertNotIn("nodes/log/note.md", files)

    def test_inserting_a_bullet_between_bullets_publishes_no_log(self) -> None:
        self.create_note(body="# Note\n\n- one\n- two")
        self.leaf.write_text("# Note\n\n- one\n- added\n- two\n", encoding="utf-8")
        result = self.call(operation="commit",
                           commit_message="commit: bullet\n\nAdds one bullet.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("superseded current state", self.log.read_text(encoding="utf-8"))
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.origin).stdout
        self.assertNotIn("nodes/log/note.md", files)

    def test_a_deleted_line_is_logged_under_its_section(self) -> None:
        self.create_note(body="# Note\n\n## Alpha\n\ndrop this\n\n## Beta\n\nkeep this")
        self.leaf.write_text("# Note\n\n## Alpha\n\n## Beta\n\nkeep this\n", encoding="utf-8")
        result = self.call(operation="commit",
                           commit_message="commit: drop\n\nDrops one line.")
        self.assertEqual(result.returncode, 0, result.stderr)
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn("superseded current state", logged)
        self.assertIn("### Alpha\n\ndrop this", logged)
        self.assertNotIn("keep this", logged)

    def test_a_hand_edit_moves_displaced_lines_into_the_log_and_publishes(self) -> None:
        self.create_note(body="alpha\nbeta\ngamma")
        self.leaf.write_text("alpha\ngamma\ndelta\n", encoding="utf-8")
        message = "commit: hand edit\n\nMoves the dropped line into the log."
        result = self.call(operation="commit", commit_message=message)
        self.assertEqual(result.returncode, 0, result.stderr)
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn("beta", logged)
        self.assertIn("superseded current state", logged)
        self.assertNotIn("delta", logged)
        stored = git_run("log", "-1", "--format=%B", cwd=self.origin).stdout
        self.assertEqual(stored.rstrip("\n"), message)
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.origin).stdout
        self.assertIn("nodes/note.md", files)
        self.assertIn("nodes/log/note.md", files)

    def test_a_hand_edit_keeps_non_ascii_displaced_text_byte_exact(self) -> None:
        displaced = "earlier \u2014 caf\u00e9 \u6f22\u5b57"
        self.create_note(body=f"alpha\n{displaced}\ngamma")
        self.leaf.write_text("alpha\ngamma\n", encoding="utf-8")
        message = "commit: hand edit\n\nMoves the displaced line into the log."
        result = self.call(operation="commit", commit_message=message)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("verified: paired log carries the appended lines", self.text(result))
        logged = self.log.read_bytes()
        self.assertIn(displaced.encode("utf-8"), logged)
        published = subprocess.run(
            ["git", "show", "HEAD:nodes/log/note.md"], cwd=str(self.shared),
            capture_output=True, check=False,
        )
        self.assertEqual(published.stdout.replace(b"\r\n", b"\n"),
                         logged.replace(b"\r\n", b"\n"))

    def test_reordered_lines_displace_nothing_of_their_own(self) -> None:
        self.create_note(body="alpha\nbeta\ngamma")
        before = self.log.read_bytes()
        self.leaf.write_text(
            "beta\ngamma\nalpha\ninserted\nbeta\nother\ngamma\n", encoding="utf-8"
        )
        result = self.call(
            operation="commit", commit_message="commit: reorder\n\nKeeps every line."
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_bytes(), before)

    def test_a_hand_deleted_leaf_is_refused_and_points_at_retire(self) -> None:
        self.create_note(body="alpha\nbeta")
        self.leaf.unlink()
        message = "commit: drop the note\n\nRetires it without a successor."
        result = self.call(operation="commit", commit_message=message)
        self.assertNotEqual(result.returncode, 0, self.text(result))
        self.assertIn("retire-required", self.text(result))
        kept = subprocess.run(
            ["git", "cat-file", "-e", "HEAD:nodes/note.md"],
            cwd=str(self.origin), capture_output=True, check=False,
        )
        self.assertEqual(kept.returncode, 0, "the deletion was published")

    def test_a_named_hand_deleted_leaf_is_refused_the_same_way(self) -> None:
        self.create_note(body="alpha\nbeta")
        self.leaf.unlink()
        message = "commit: drop the note\n\nRetires it without a successor."
        result = self.call(
            operation="commit", path=str(self.leaf), commit_message=message
        )
        self.assertNotEqual(result.returncode, 0, self.text(result))
        self.assertIn("retire-required", self.text(result))
        self.assertNotIn("not-found", self.text(result))

    def test_a_branch_holding_unpublished_commits_is_refused(self) -> None:
        self.create_note()
        extra = self.shared / "unpublished.txt"
        extra.write_text("never published\n", encoding="utf-8")
        git_run("add", "--", "unpublished.txt", cwd=self.shared)
        git_run("commit", "-m", "local: unpublished", cwd=self.shared)
        result = self.call(
            operation="set",
            path=str(self.leaf),
            body="# Note\nalpha\n",
            commit_message="set: note\n\nRefreshes the body.",
        )
        self.assertNotEqual(result.returncode, 0, self.text(result))
        self.assertIn("shared-unpushed", self.text(result))
        published = git_run(
            "show", "--name-only", "--format=", "HEAD", cwd=self.origin
        ).stdout
        self.assertNotIn("unpublished.txt", published)

    def test_an_upstream_with_no_published_tip_keeps_the_commit_local(self) -> None:
        self.create_note()
        git_run("update-ref", "-d", "refs/remotes/origin/main", cwd=self.shared)
        published = git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip()
        result = self.call(
            operation="set",
            path=str(self.leaf),
            body="# Note\nalpha\n",
            commit_message="set: note\n\nRefreshes the body.",
        )
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertIn("no upstream to push to", self.text(result))
        self.assertEqual(git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip(), published)
        local = git_run("rev-parse", "HEAD", cwd=self.shared).stdout.strip()
        self.assertNotEqual(local, published, "the new commit was published")

    def test_a_clean_set_reports_nothing_to_commit(self) -> None:
        self.create_note()
        result = self.call(operation="commit", commit_message="commit: nothing")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nothing-to-commit", self.text(result))

    def test_a_missing_commit_message_is_a_bad_request(self) -> None:
        self.create_note()
        self.leaf.write_text("edited\n", encoding="utf-8")
        result = self.call(operation="commit", path=str(self.leaf))
        self.assertEqual(result.returncode, 3)
        self.assertIn("bad-request", self.text(result))
        self.assertIn("supply the commit message you wrote", self.text(result))

    def test_a_dirty_leaf_without_a_log_is_a_missing_counterpart(self) -> None:
        self.create_note()
        self.log.unlink()
        self.leaf.write_text("edited\n", encoding="utf-8")
        result = self.call(operation="commit", path=str(self.leaf), commit_message="commit: note")
        self.assertEqual(result.returncode, 3)
        self.assertIn("missing-counterpart", self.text(result))

    def test_a_dirty_file_in_an_attachment_directory_needs_no_log(self) -> None:
        self.create_note()
        usage = self.leaf.parent / self.leaf.stem / "usage.md"
        usage.parent.mkdir(parents=True)
        usage.write_text("# Usage\nrun it\n", encoding="utf-8")
        result = self.call(operation="commit", commit_message="commit: usage")
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertFalse((usage.parent / "log").exists())
        published = git_run(
            "show", "--name-only", "--format=", "HEAD", cwd=self.shared
        ).stdout
        self.assertIn(f"{self.leaf.stem}/usage.md", published)

    def test_a_nested_file_in_an_attachment_directory_needs_no_log(self) -> None:
        self.create_note()
        usage = self.leaf.parent / self.leaf.stem / "docs" / "usage.md"
        usage.parent.mkdir(parents=True)
        usage.write_text("# Usage\nrun it\n", encoding="utf-8")
        result = self.call(operation="commit", commit_message="commit: usage")
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertFalse((usage.parent / "log").exists())

    def test_a_hand_retirement_publishes_its_attachment_material(self) -> None:
        self.create_note()
        usage = self.leaf.parent / self.leaf.stem / "usage.md"
        usage.parent.mkdir(parents=True)
        usage.write_text("# Usage\nrun it\n", encoding="utf-8")
        self.call(operation="commit", commit_message="commit: usage")
        self.leaf.unlink()
        usage.unlink()
        with self.log.open("a", encoding="utf-8") as log:
            log.write("2026-11-22: retired with its usage note.\n")
        result = self.call(operation="commit", commit_message="commit: retire note")
        self.assertEqual(result.returncode, 0, self.text(result))
        self.assertEqual(
            [child for child in (self.leaf.parent / self.leaf.stem).rglob("*") if child.is_file()],
            [],
            "the attachment material is gone from the worktree",
        )
        held = git_run(
            "ls-tree", "-r", "--name-only", "HEAD", "--", "nodes/note",
            cwd=self.shared,
        ).stdout.strip()
        self.assertEqual(held, "", "and from the publication")
        for path in (self.leaf, usage):
            kept = git_run(
                "cat-file", "-e", f"HEAD:{path.relative_to(self.shared).as_posix()}",
                cwd=self.shared,
            )
            self.assertNotEqual(kept.returncode, 0, f"{path} is still published")

    def test_a_hand_retirement_leaving_attachment_material_is_refused(self) -> None:
        self.create_note()
        usage = self.leaf.parent / self.leaf.stem / "usage.md"
        usage.parent.mkdir(parents=True)
        usage.write_text("# Usage\nrun it\n", encoding="utf-8")
        self.call(operation="commit", commit_message="commit: usage")
        self.leaf.unlink()
        with self.log.open("a", encoding="utf-8") as log:
            log.write("2026-11-22: retired.\n")
        result = self.call(operation="commit", commit_message="commit: retire note")
        self.assertEqual(result.returncode, 3, self.text(result))
        self.assertIn("retire-required", self.text(result))
        self.assertIn("attachment material", self.text(result))
        kept = git_run(
            "cat-file", "-e", "HEAD:nodes/note.md", cwd=self.shared
        )
        self.assertEqual(kept.returncode, 0, "the refusal published nothing")

    def test_a_named_retirement_cannot_leave_the_deletion_unpublished(self) -> None:
        self.create_note()
        usage = self.leaf.parent / self.leaf.stem / "usage.md"
        usage.parent.mkdir(parents=True)
        usage.write_text("# Usage\nrun it\n", encoding="utf-8")
        self.call(operation="commit", commit_message="commit: usage")
        self.leaf.unlink()
        usage.unlink()
        with self.log.open("a", encoding="utf-8") as log:
            log.write("2026-11-22: retired.\n")
        result = self.call(
            operation="commit", path=str(self.leaf),
            commit_message="commit: retire note",
        )
        self.assertEqual(result.returncode, 3, self.text(result))
        self.assertIn("retire-required", self.text(result))
        self.assertIn("usage.md", self.text(result))

    def test_a_non_git_memory_tree_is_reported_as_not_git(self) -> None:
        orphan = self.home / "memory" / "local" / "nodes" / "orphan.md"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        orphan.write_text("orphan\n", encoding="utf-8")
        result = self.call(operation="commit", path=str(orphan), commit_message="commit: orphan")
        self.assertEqual(result.returncode, 3)
        self.assertIn("not-git", self.text(result))

    def test_a_dirty_non_memory_file_stays_unstaged(self) -> None:
        self.create_note()
        unrelated = self.shared / "unrelated.md"
        unrelated.write_text("outside\n", encoding="utf-8")
        self.leaf.write_text("edited\n", encoding="utf-8")
        result = self.call(
            operation="commit", path=str(self.leaf), commit_message="commit: note only"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.shared).stdout
        self.assertIn("nodes/note.md", files)
        self.assertNotIn("unrelated.md", files)
        self.assertIn("?? unrelated.md",
                      git_run("status", "--porcelain", cwd=self.shared).stdout)

    def test_a_named_path_narrows_to_one_leaf(self) -> None:
        self.create_note()
        self.call(operation="create", path=str(self.shared), name="beta", body="beta",
                  summary="Beta.", commit_message="create beta")
        beta = self.shared / "nodes" / "beta.md"
        self.leaf.write_text("note edited\n", encoding="utf-8")
        beta.write_text("beta edited\n", encoding="utf-8")
        result = self.call(
            operation="commit", path=str(self.leaf),
            commit_message="commit: note only\n\nNarrows to one leaf.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(git_run("show", "HEAD:nodes/note.md", cwd=self.origin).stdout,
                         "note edited\n")
        self.assertEqual(git_run("show", "HEAD:nodes/beta.md", cwd=self.origin).stdout, "beta\n")
        self.assertIn("nodes/beta.md",
                      git_run("status", "--porcelain", cwd=self.shared).stdout)

    def test_an_omitted_path_publishes_every_dirty_leaf(self) -> None:
        self.create_note()
        self.call(operation="create", path=str(self.shared), name="beta", body="beta",
                  summary="Beta.", commit_message="create beta")
        beta = self.shared / "nodes" / "beta.md"
        self.leaf.write_text("note edited\n", encoding="utf-8")
        beta.write_text("beta edited\n", encoding="utf-8")
        result = self.call(
            operation="commit",
            commit_message="commit: every leaf\n\nPublishes every dirty leaf.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(git_run("show", "HEAD:nodes/note.md", cwd=self.origin).stdout,
                         "note edited\n")
        self.assertEqual(git_run("show", "HEAD:nodes/beta.md", cwd=self.origin).stdout,
                         "beta edited\n")
        self.assertEqual(git_run("status", "--porcelain", cwd=self.shared).stdout, "")

    def test_a_no_remote_worktree_commits_locally_and_reports_it(self) -> None:
        self.create_note()
        git_run("remote", "remove", "origin", cwd=self.shared)
        self.leaf.write_text("local only\n", encoding="utf-8")
        result = self.call(operation="commit", commit_message="commit: local\n\nNo remote.")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no upstream", self.text(result))
        self.assertEqual(git_run("show", "HEAD:nodes/note.md", cwd=self.shared).stdout,
                         "local only\n")

    def test_a_dirty_log_suppresses_the_automatic_append(self) -> None:
        self.create_note()
        self.log.write_text("# Log: note\n\n## 2026-01-01 - manual\n\nby hand\n",
                            encoding="utf-8")
        self.leaf.write_text("rewritten\n", encoding="utf-8")
        result = self.call(operation="commit", commit_message="commit: manual log")
        self.assertEqual(result.returncode, 0, result.stderr)
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn("by hand", logged)
        self.assertNotIn("superseded current state", logged)

    def test_retire_publishes_the_log_with_the_final_state(self) -> None:
        self.create_note(body="kept body")
        result = self.call(
            operation="retire",
            path=str(self.leaf),
            text="retired: the node is done. Session: `pi-session`",
            commit_message="memory_update retire: note\n\nDrops the note node.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.origin)
        self.assertEqual(
            sorted(files.stdout.split()),
            ["nodes/MEMORY.md", "nodes/log/note.md", "nodes/note.md"],
        )
        published = git_run("show", "HEAD:nodes/log/note.md", cwd=self.origin).stdout
        self.assertIn("kept body", published)
        self.assertIn("retired: the node is done", published)

    def test_commit_publishes_a_hand_edited_log_of_a_retired_node(self) -> None:
        self.create_note(body="kept body")
        self.call(
            operation="retire",
            path=str(self.leaf),
            text="retired: reason.",
            commit_message="memory_update retire: note\n\nDrops the note node.",
        )
        logged = self.log.read_text(encoding="utf-8")
        self.log.write_text(logged + "\nby hand after\n", encoding="utf-8")
        result = self.call(
            operation="commit", path=str(self.log), commit_message="commit: retired log"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        files = git_run("show", "--name-only", "--format=", "HEAD", cwd=self.origin)
        self.assertEqual(sorted(files.stdout.split()), ["nodes/log/note.md"])
        published = git_run("show", "HEAD:nodes/log/note.md", cwd=self.origin).stdout
        self.assertIn("by hand after", published)
        self.assertNotIn("superseded current state", published)

    def test_commit_refuses_the_log_of_an_active_leaf(self) -> None:
        self.create_note()
        head = git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip()
        self.log.write_text(
            self.log.read_text(encoding="utf-8") + "\nby hand\n", encoding="utf-8"
        )
        result = self.call(
            operation="commit", path=str(self.log), commit_message="commit: the log"
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("log-target", self.text(result))
        self.assertEqual(git_run("rev-parse", "HEAD", cwd=self.origin).stdout.strip(), head)

    def test_an_unbreakable_long_line_is_stored_byte_for_byte(self) -> None:
        self.create_note()
        self.leaf.write_text("edited\n", encoding="utf-8")
        message = "commit: note\n\n" + "x" * 120
        result = self.call(operation="commit", commit_message=message)
        self.assertEqual(result.returncode, 0, result.stderr)
        stored = git_run("log", "-1", "--format=%B", cwd=self.origin).stdout
        self.assertEqual(stored.rstrip("\n"), message)


class DeletedParentDiscoveryTests(unittest.TestCase):
    """A removal whose directories are gone still resolves its own worktree."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="ams-deleted-parent-", dir=SCRATCH_ROOT)
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        enclosing = self.temp / "enclosing"
        enclosing.mkdir()
        git_run("init", "-b", "main", cwd=enclosing)
        (enclosing / "README.md").write_text("# Enclosing\n", encoding="utf-8")
        git_run("add", "README.md", cwd=enclosing)
        git_run(
            "-c", "user.email=t@t", "-c", "user.name=t", "commit",
            "-m", "enclosing: seed", cwd=enclosing,
        )
        self.origin = self.temp / "origin.git"
        self.shared = make_git_shared(self.origin, enclosing / "shared")
        self.home, _ = make_home(self.temp / "home", self.shared)
        self.index = self.shared / "nodes" / "MEMORY.md"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def seed_group(self) -> tuple[list[str], dict[str, bytes]]:
        """Commit a node, its log and their indexes one directory too deep."""
        seeded = {
            "nodes/MEMORY.md": "# Nodes\n- [[note]] - Note.\n",
            "nodes/note.md": "# Note\nfirst\n",
            "nodes/log/note.md": "# Log: note\n\nNone.\n",
            "nodes/nodes/MEMORY.md": "# Nodes\n- [[note]] - Note.\n",
            "nodes/nodes/note.md": "# Note\nfirst\n",
            "nodes/nodes/log/MEMORY.md": "# Log: MEMORY\n",
            "nodes/nodes/log/note.md": "# Log: note\n\nNone.\n",
        }
        for relative, body in seeded.items():
            path = self.shared / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        git_run("add", "-A", cwd=self.shared)
        git_run(
            "-c", "user.email=t@t", "-c", "user.name=t", "commit",
            "-m", "nested: seed", cwd=self.shared,
        )
        git_run("push", "origin", "HEAD:main", cwd=self.shared)
        retained = {
            relative: (self.shared / relative).read_bytes()
            for relative in ("nodes/note.md", "nodes/log/note.md")
        }
        nested = [relative for relative in seeded if relative.startswith("nodes/nodes/")]
        return nested, retained

    def test_a_removal_from_absent_directories_resolves_its_own_worktree(self) -> None:
        removed, retained = self.seed_group()
        shutil.rmtree(self.shared / "nodes" / "nodes")
        self.assertFalse((self.shared / "nodes" / "nodes").exists())
        self.index.write_text(
            "# Nodes\n- [[note]] - Note, in its own group.\n", encoding="utf-8"
        )
        result = self.call(
            operation="commit",
            commit_message="commit: keep the note once\n\nDrops the duplicate copy.",
        )
        self.assertEqual(result.returncode, 0, self.text(result))
        published = git_run(
            "show", "--name-status", "--format=", "HEAD", cwd=self.origin
        ).stdout
        self.assertIn("M\tnodes/MEMORY.md", published)
        for relative in removed:
            self.assertIn(f"D\t{relative}", published)
        remaining = git_run("ls-tree", "-r", "--name-only", "HEAD", cwd=self.origin)
        self.assertNotIn("nodes/nodes/", remaining.stdout)
        for relative, body in retained.items():
            kept = git_run("show", f"HEAD:{relative}", cwd=self.origin).stdout
            self.assertEqual(kept.replace("\r\n", "\n"),
                             body.decode("utf-8").replace("\r\n", "\n"))

    def test_a_surviving_leaf_still_needs_its_deleted_log(self) -> None:
        self.seed_group()
        (self.shared / "nodes" / "log" / "note.md").unlink()
        (self.shared / "nodes" / "note.md").write_text(
            "# Note\nfirst\nsecond\n", encoding="utf-8"
        )
        self.index.write_text(
            "# Nodes\n- [[note]] - Note, edited.\n", encoding="utf-8"
        )
        result = self.call(
            operation="commit",
            commit_message="commit: edit the note\n\nDrops its log, which stays required.",
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("missing-counterpart", self.text(result))

    def test_a_deleted_leaf_without_its_log_is_still_refused(self) -> None:
        self.seed_group()
        (self.shared / "nodes" / "nodes" / "note.md").unlink()
        result = self.call(
            operation="commit",
            commit_message="commit: drop the leaf\n\nKeeps its log in place.",
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("retire-required", self.text(result))


class MemoryUpdateAttestationTests(unittest.TestCase):
    """`memory_update`: a publish reports its own double-check."""

    def setUp(self) -> None:
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp = Path(tempfile.mkdtemp(prefix="ams-attest-", dir=SCRATCH_ROOT))
        self.origin = self.temp / "origin.git"
        self.shared = make_git_shared(self.origin, self.temp / "git shared")
        self.home, _ = make_home(self.temp / "git-home", self.shared)
        self.leaf = self.shared / "nodes" / "note.md"
        self.log = self.shared / "nodes" / "log" / "note.md"

    def call(self, **fields: object) -> subprocess.CompletedProcess[str]:
        event: dict[str, object] = {
            "hook_event_name": "MemoryUpdate",
            "session_id": "pi-session",
            "turn_id": "turn-1",
        }
        event.update(fields)
        return invoke_pi(self.home, event)

    def text(self, result: subprocess.CompletedProcess[str]) -> str:
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def create_note(self, body: str = "first", **fields: object) -> subprocess.CompletedProcess[str]:
        fields.setdefault("commit_message", NOTE_MESSAGE)
        return self.call(
            operation="create", path=str(self.shared), name="note",
            body=body, summary="Note.", **fields
        )

    def head(self) -> str:
        return git_run("rev-parse", "HEAD", cwd=self.shared).stdout.strip()

    def test_a_shared_set_publish_names_clean_head_and_upstream(self) -> None:
        self.create_note(body="alpha\nbeta")
        result = self.call(
            operation="set", path=str(self.leaf), body="alpha\ngamma",
            commit_message="memory_update set: note\n\nDrops beta.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.text(result)
        sha = self.head()
        self.assertEqual(sha, git_run("rev-parse", "origin/main", cwd=self.shared).stdout.strip())
        self.assertIn(
            f"verified: {self.shared} clean, HEAD {sha[:12]} == origin/main", body
        )
        self.assertIn(sha[:12], body)

    def test_a_commit_reports_the_paired_log_carries_the_appended_lines(self) -> None:
        self.create_note(body="alpha\nbeta\ngamma")
        self.leaf.write_text("alpha\ngamma\ndelta\n", encoding="utf-8")
        result = self.call(
            operation="commit",
            commit_message="commit: hand edit\n\nMoves the dropped line into the log.",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("verified: paired log carries the appended lines", self.text(result))

    def test_a_no_remote_publish_reports_no_upstream_to_compare(self) -> None:
        git_run("remote", "remove", "origin", cwd=self.shared)
        result = self.create_note()
        self.assertEqual(result.returncode, 0, result.stderr)
        sha = self.head()
        self.assertIn(
            f"verified: {self.shared} clean, HEAD {sha[:12]}; no upstream to compare",
            self.text(result),
        )

    def test_a_subject_only_message_is_advised_not_failed(self) -> None:
        result = self.create_note(commit_message="commit: note")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "attention: message has no body (subject only)", self.text(result)
        )

    def test_unit_a_dirty_target_is_an_unverified_dirty_conflict(self) -> None:
        self.create_note()
        self.leaf.write_text("dirty\n", encoding="utf-8")
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(), changed=[self.leaf], appended=[]
        )
        self.assertEqual([item["code"] for item in report.conflicts], ["unverified-dirty"])
        self.assertIn("nodes/note.md", report.conflicts[0]["message"])
        self.assertFalse(any("clean" in line for line in report.lines))

    def test_unit_an_unpushed_target_is_an_unverified_unpushed_conflict(self) -> None:
        self.create_note()
        self.leaf.write_text("local only\n", encoding="utf-8")
        git_run("add", "nodes/note.md", cwd=self.shared)
        git_run(
            "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "local",
            cwd=self.shared,
        )
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(), changed=[self.leaf], appended=[]
        )
        self.assertEqual([item["code"] for item in report.conflicts], ["unverified-unpushed"])
        self.assertIn("origin/main", report.conflicts[0]["message"])

    def test_unit_a_repository_trailer_alias_cannot_change_the_attestation(self) -> None:
        self.create_note()
        git_run("config", "trailer.probe.key", "Signed-off-by", cwd=self.shared)
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(), changed=[self.leaf], appended=[]
        )
        self.assertEqual(report.conflicts, [])
        self.assertTrue(
            any("verified: message conforms" in line for line in report.lines)
        )

    def test_unit_a_missing_appended_line_is_an_unverified_log_conflict(self) -> None:
        self.create_note()
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(),
            changed=[self.leaf],
            appended=[(self.log, "a line that was never committed\n")],
        )
        self.assertEqual([item["code"] for item in report.conflicts], ["unverified-log"])
        self.assertIn("nodes/log/note.md", report.conflicts[0]["message"])

    def commit_other(self, name: str) -> Path:
        """One committed, pushed sibling file this publish will not touch."""
        other = self.shared / "nodes" / name
        other.write_text("base\n", encoding="utf-8")
        git_run("add", f"nodes/{name}", cwd=self.shared)
        git_run(
            "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m",
            f"memory_update create: {name}\n\nAdds a sibling node.",
            cwd=self.shared,
        )
        git_run("push", "origin", "main", cwd=self.shared)
        return other

    def test_unit_dirt_outside_the_commit_is_advised_and_keeps_clean_off(self) -> None:
        self.create_note()
        tracked = self.commit_other("tracked.md")
        staged = self.commit_other("staged.md")
        tracked.write_text("edited\n", encoding="utf-8")
        staged.write_text("edited\n", encoding="utf-8")
        git_run("add", "nodes/staged.md", cwd=self.shared)
        (self.shared / "nodes" / "untracked.md").write_text("scratch\n", encoding="utf-8")
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(), changed=[self.leaf], appended=[]
        )
        self.assertEqual(report.conflicts, [])
        self.assertFalse(any("clean" in line for line in report.lines))
        advice = [line for line in report.lines if line.startswith("attention:")]
        self.assertEqual(len(advice), 1)
        for name in ("nodes/tracked.md", "nodes/staged.md", "nodes/untracked.md"):
            self.assertIn(name, advice[0])

    def test_unit_committed_dirt_does_not_hide_dirt_outside_the_commit(self) -> None:
        self.create_note()
        other = self.commit_other("other.md")
        self.leaf.write_text("dirty\n", encoding="utf-8")
        other.write_text("dirty too\n", encoding="utf-8")
        report = load_hook_module("rm_verify").PublishAttestation(self.shared).attest(
            sha=self.head(), changed=[self.leaf], appended=[]
        )
        self.assertEqual([item["code"] for item in report.conflicts], ["unverified-dirty"])
        self.assertFalse(any("clean" in line for line in report.lines))
        self.assertTrue(
            any(
                line.startswith("attention:") and "nodes/other.md" in line
                for line in report.lines
            )
        )
        self.assertEqual(other.read_text(encoding="utf-8"), "dirty too\n")

    def test_unit_an_unanswered_status_query_is_unverified_not_clean(self) -> None:
        self.create_note()
        verify = load_hook_module("rm_verify")
        with mock.patch.object(
            verify.GitWorktree, "status_paths", return_value=(False, [])
        ):
            report = verify.PublishAttestation(self.shared).attest(
                sha=self.head(), changed=[self.leaf], appended=[]
            )
        self.assertEqual(report.conflicts, [])
        self.assertFalse(any("clean" in line for line in report.lines))
        self.assertTrue(
            any("did not answer the status query" in line for line in report.lines)
        )


if __name__ == "__main__":
    unittest.main()
