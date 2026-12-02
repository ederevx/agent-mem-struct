"""Convention acknowledgment receipts.

One owner for the convention-gate state: the per-turn event identity, the
receipt records that prove a bundle was acknowledged, the scoped convention
bundle (manifests and required reads), and the gate that refuses the first
mutation or turn completion for a new bundle digest.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from rm_control import RootState
from rm_scan import MutationScanner
from rm_support import TEMP_MAX_AGE, read_text, safe_identity, under
from rm_tree import SharedTree

RECEIPT_MAX_AGE = 7 * 24 * 60 * 60
RECEIPT_MAX_FILES = 512
# A larger receipt is refused on read, so every writer bounds itself by it.
RECEIPT_MAX_BYTES = 1024 * 1024
PREMEMORY_DENIAL = (
    "Convention acknowledgment required: call pre_memory first "
    "(it pulls the shared worktree and lists the conventions to read)."
)
READ_DENIAL = (
    "Convention acknowledgment incomplete: the conventions are not inlined. "
    "Read these sources ENTIRELY with the `read` tool (the whole file, not "
    "a segment or preview), then retry: "
)


class ReceiptTooLarge(OSError):
    """A receipt payload the reader would discard, refused before it replaces one."""


def _pi_lines(text: str) -> list[str]:
    """The lines Pi's read tool indexes: one per LF, a final LF not a line."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _read_is_complete(record: Any, digest: str, *, verified_only: bool) -> bool:
    """Whether one read record credits the whole of the source at `digest`.

    A bare digest is a host whose reads this hook cannot observe; a host that
    reports deliveries must show the coverage instead, because its calls alone
    prove nothing.
    """
    if isinstance(record, str):
        return not verified_only and record == digest
    if not isinstance(record, dict) or record.get("digest") != digest:
        return False
    if record.get("verified") is not True:
        return False
    ranges = record.get("ranges")
    total = record.get("total")
    if not isinstance(ranges, list) or not isinstance(total, int) or total < 1:
        return False
    return bool(ranges) and _merge_ranges(ranges) == [[1, total]]


def _merge_ranges(ranges: list[list[int]]) -> list[list[int]]:
    """The union of one-based, inclusive line ranges, in order."""
    merged: list[list[int]] = []
    for start, end in sorted((int(a), int(b)) for a, b in ranges):
        if end < start:
            continue
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged



class ConventionGate:
    """Owns receipt records and the convention acknowledgment gate."""

    def __init__(self, state: RootState) -> None:
        self.state = state

    def identity(self, event: dict[str, Any]) -> str | None:
        """The session-scoped, agent-isolated receipt identity.

        Every host reads the conventions once per session and re-reads only a
        changed source; a per-prompt identity would force a full re-read every
        turn, and including the agent id keeps a subagent from inheriting the
        parent's reads.
        """
        session = event.get("session_id") or event.get("sessionId")
        agent = event.get("agent_id") or event.get("agentId") or "parent"
        host = self.state.agent or "unknown"
        if not isinstance(session, str) or not session.strip():
            return None
        identity_parts = (host, session, agent)
        raw = "\0".join(str(value) for value in identity_parts)
        readable = "--".join(
            safe_identity(value)[:32] for value in identity_parts
        )
        return readable + "--" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def dir(self) -> Path:
        return self.state.home / ".agent-mem-struct" / "convention-receipts"

    def path(self, event: dict[str, Any]) -> Path:
        identity = self.identity(event)
        if identity is None:
            raise ValueError("hook event lacks a stable session_id")
        return self.dir() / f"{identity}.json"

    def reset_receipt(self, event: dict[str, Any]) -> None:
        """A session starting over drops its read evidence."""
        if self.identity(event) is None:
            return
        self._store_receipt(event, {}, {}, tree=None)

    def prune_receipts(self) -> None:
        directory = self.dir()
        now = time.time()
        try:
            entries = list(directory.iterdir())
        except OSError:
            return
        survivors: list[tuple[float, Path]] = []
        for entry in entries:
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                modified = entry.stat().st_mtime
                age = now - modified
                if age > (TEMP_MAX_AGE if ".tmp." in entry.name else RECEIPT_MAX_AGE):
                    entry.unlink()
                elif entry.suffix == ".json":
                    survivors.append((modified, entry))
            except OSError:
                continue
        survivors.sort(key=lambda item: item[0], reverse=True)
        for _, entry in survivors[RECEIPT_MAX_FILES:]:
            try:
                entry.unlink()
            except OSError:
                pass
        try:
            directory.rmdir()
        except OSError:
            pass

    def manifest_chain(self, candidate: Path) -> list[Path]:
        resolved = candidate.resolve(strict=False)
        roots = (
            (self.state.shared_resolved, self.state.shared_resolved),
            ((self.state.memory_root / "local").resolve(strict=False), self.state.memory_root / "local"),
        )
        for resolved_root, display_root in roots:
            if resolved_root is None or not under(resolved, resolved_root):
                continue
                continue
            relative = resolved.relative_to(resolved_root)
            directory_parts = relative.parts[:-1] if candidate.suffix else relative.parts
            manifests = [display_root / "MEMORY.md"]
            current = display_root
            index = 0
            # Only a contiguous submemory/<name> chain denotes scoped groups.
            # Once traversal enters nodes/, log/, or an attachment, any MEMORY.md
            # there is a routing index or historical counterpart, not authority.
            while index + 1 < len(directory_parts) and directory_parts[index] == "submemory":
                current /= directory_parts[index]
                current /= directory_parts[index + 1]
                manifest = current / "MEMORY.md"
                if manifest.exists():
                    manifests.append(manifest)
                index += 2
            return manifests
        return []

    def required_reads(self, path: Path) -> tuple[list[Path], str | None]:
        resolved = path.resolve(strict=False)
        for root in (self.state.memory_root, self.state.shared_resolved):
            if root is None:
                continue
            root_resolved = root.resolve(strict=False)
            if under(resolved, root_resolved) and "log" in resolved.relative_to(root_resolved).parts:
                # Logs are non-authoritative history and cannot add prerequisites.
                return [], None
        if path.suffix.lower() != ".md" or not path.exists():
            return [], None
        text, error = read_text(path)
        if error or text is None or not text.startswith("---\n"):
            return [], None
        end = text.find("\n---\n", 4)
        if end < 0:
            return [], None
        frontmatter = text[4:end]
        match = re.search(r"(?ms)^requires_read:\s*\n((?:\s+-\s+[^\n]+\n?)+)", frontmatter)
        if not match:
            return [], None
        result: list[Path] = []
        for value in re.findall(r"(?m)^\s+-\s+(.+?)\s*$", match.group(1)):
            required = Path(value.strip().strip("'\""))
            candidate = required if required.is_absolute() else path.parent / required
            resolved = candidate.resolve(strict=False)
            active_root = next(
                (
                    root.resolve(strict=False)
                    for root in (self.state.memory_root, self.state.shared_resolved)
                    if root is not None and under(resolved, root)
                ),
                None,
            )
            if active_root is None:
                return [], f"requires_read escapes the active memory roots: {candidate}"
            if "log" in resolved.relative_to(active_root).parts:
                return [], f"requires_read points to non-authoritative log memory: {candidate}"
            if candidate.suffix.lower() != ".md" or not candidate.is_file():
                return [], f"requires_read is not an active memory Markdown file: {candidate}"
            result.append(candidate)
        return result, None

    def bundle(
        self, event: dict[str, Any], *, scoped: bool
    ) -> tuple[str | None, str | None, list[Path], dict[str, str]]:
        if self.state.shared_memory is None:
            return None, "shared directory declaration is invalid", [], {}
        paths = [self.state.shared_memory]
        prerequisite_error = None
        if scoped:
            tool_input = event.get("tool_input")
            cwd = Path(str(event.get("cwd") or os.getcwd())).expanduser()
            if isinstance(tool_input, dict):
                for raw in MutationScanner.target_strings(tool_input):
                    for candidate in MutationScanner.candidate_paths(raw, cwd):
                        paths.extend(self.manifest_chain(candidate))
                        prerequisites, error = self.required_reads(candidate)
                        paths.extend(prerequisites)
                        prerequisite_error = prerequisite_error or error

        if prerequisite_error:
            return None, prerequisite_error, [], {}
        return self._digest(paths)

    def union_paths(self) -> list[Path]:
        """Every convention source a Pi session acknowledges with pre_memory."""
        paths: list[Path] = []
        if self.state.shared_memory is not None:
            paths.append(self.state.shared_memory)
        paths.append(self.state.root_memory)
        paths.append(self.state.root_rules)
        local = self.state.memory_root / "local" / "MEMORY.md"
        if local.is_file():
            paths.append(local)
        roots = [self.state.memory_root]
        if self.state.shared_resolved is not None:
            roots.append(self.state.shared_resolved)
        for root in roots:
            paths.extend(sorted(root.glob("**/submemory/*/MEMORY.md")))
        return paths

    def acknowledge_union(
        self, event: dict[str, Any]
    ) -> tuple[str | None, str | None, list[Path], str | None]:
        """Build the session convention union, acknowledge it, and return it."""
        digest, body, paths, source_digests = self._digest(self.union_paths())
        if digest is None or body is None:
            return None, None, [], body or "required convention bundle could not be built"
        try:
            self.acknowledge_receipt(event, source_digests)
        except (OSError, ValueError) as exc:
            return None, None, [], f"Convention acknowledgment could not be recorded safely: {exc}"
        return digest, body, paths, None

    def receipt_covers(self, event: dict[str, Any], *, scoped: bool) -> tuple[bool, str]:
        """Whether this session has read every current convention source.

        The gate seeds the source digests when the session has no receipt yet
        (Codex and Claude have no pre_memory to do it), then denies until every
        required source has been opened with its read tool and the declared
        shared tree has been read.
        """
        if self.identity(event) is None:
            return False, (
                "Convention acknowledgment cannot be recorded: the hook event "
                "lacks a stable session_id."
            )
        digest, body, _paths, source_digests = self.bundle(event, scoped=scoped)
        if digest is None or body is None:
            return False, body or "required convention bundle could not be built"
        if self.state.agent == "pi":
            source_digests = self._pre_memory_scope(event, source_digests, scoped=scoped)
        if not self.receipt_is_current(event, source_digests):
            if self.state.agent == "pi":
                return False, PREMEMORY_DENIAL
            try:
                self.acknowledge_receipt(event, source_digests)
            except (OSError, ValueError) as exc:
                return False, f"Convention acknowledgment could not be recorded safely: {exc}"
        missing = self.missing_reads(event, scoped=scoped)
        tree = self.missing_tree(event)
        if missing or tree is not None:
            return False, self.read_denial(missing, tree)
        return True, ""

    def _pre_memory_scope(
        self, event: dict[str, Any], source_digests: dict[str, str], *, scoped: bool
    ) -> dict[str, str]:
        """The bundle sources a Pi receipt must hold from pre_memory.

        pre_memory acknowledges the manifest union, which can never contain a
        leaf's `requires_read` prerequisite. Such a prerequisite is left to
        missing_reads, which requires it read at its current bytes. Manifests
        and the rules are never deferred, so a changed convention source still
        re-requires pre_memory.
        """
        tool_input = event.get("tool_input")
        if not scoped or not isinstance(tool_input, dict):
            return source_digests
        cwd = Path(str(event.get("cwd") or os.getcwd())).expanduser()
        rules = os.path.normcase(str(self.state.root_rules.resolve(strict=False)))
        deferred: set[str] = set()
        for raw in MutationScanner.target_strings(tool_input):
            for candidate in MutationScanner.candidate_paths(raw, cwd):
                for path in self._prerequisite_closure(candidate):
                    key = os.path.normcase(str(path.resolve(strict=False)))
                    if path.name != "MEMORY.md" and key != rules:
                        deferred.add(key)
        return {key: value for key, value in source_digests.items() if key not in deferred}

    def read_denial(self, missing: list[Path], tree: Path | None) -> str:
        """A short denial naming the sources still to read, never the bodies."""
        lines = [READ_DENIAL.rstrip()]
        for path in missing:
            lines.append(f"- read: {path}")
        if tree is not None:
            primary = self.state.lister_command or f"find {tree} -print"
            lines.append(
                f"- shared structure: run `{primary}`, or call `rm_tree_exec` "
                f"with that command; only a listing that is fully delivered "
                "counts"
            )
        lines.append("Then retry the same action.")
        return "\n".join(lines)

    def missing_tree(self, event: dict[str, Any]) -> Path | None:
        """The declared shared root until this session has read its structure."""
        shared = self.state.shared_resolved
        if shared is None:
            return None
        recorded = self.read_receipt(event).get("tree")
        if isinstance(recorded, dict) and recorded.get("root") == os.path.normcase(
            str(shared.resolve(strict=False))
        ):
            return None
        return shared

    def record_tree(self, event: dict[str, Any], target: Path) -> None:
        """Record a `tree` read of exactly the declared shared root.

        The digest is kept for the record; the requirement is a per-session
        structural acknowledgment, so the agent's own later writes do not force
        another tree read.
        """
        shared = self.state.shared_resolved
        if shared is None or not SharedTree(shared).names_root(target):
            return
        digest = SharedTree(shared).digest()
        if digest is None:
            return
        current = self.read_receipt(event)
        sources = current.get("sources")
        reads = current.get("reads")
        self._store_receipt(
            event,
            sources if isinstance(sources, dict) else {},
            reads if isinstance(reads, dict) else {},
            tree={
                "root": os.path.normcase(str(shared.resolve(strict=False))),
                "digest": digest,
            },
        )

    def record_tree_digest(self, event: dict[str, Any], root: Any, digest: Any) -> bool:
        """Record the tree a lister already delivered, from its own digest.

        The bridge reports the listing it actually returned, so the receipt is
        bound to that snapshot instead of to a second read of a tree that may
        have moved between the two.
        """
        shared = self.state.shared_resolved
        if shared is None or digest is None:
            return False
        text = str(digest).strip().lower()
        if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
            return False
        if not isinstance(root, str) or not root.strip():
            return False
        declared = os.path.normcase(str(shared.resolve(strict=False)))
        delivered = os.path.normcase(str(Path(root).expanduser().resolve(strict=False)))
        if delivered != declared:
            return False
        current = self.read_receipt(event)
        sources = current.get("sources")
        reads = current.get("reads")
        self._store_receipt(
            event,
            sources if isinstance(sources, dict) else {},
            reads if isinstance(reads, dict) else {},
            tree={"root": declared, "digest": text},
        )
        return True

    def clear_reads(self, event: dict[str, Any]) -> None:
        """Drop read and tree evidence after a compaction loses that context."""
        if self.identity(event) is None:
            return
        current = self.read_receipt(event)
        sources = current.get("sources")
        self._store_receipt(
            event,
            sources if isinstance(sources, dict) else {},
            {},
            tree=None,
        )

    def _is_convention_source(self, resolved: Path) -> bool:
        """Whether a read opened a convention source worth recording."""
        controls = {
            path.resolve(strict=False)
            for path in (self.state.root_memory, self.state.root_rules, self.state.structure)
        }
        if resolved in controls:
            return True
        roots = [self.state.memory_root, self.state.shared_resolved]
        return any(
            root is not None and under(resolved, root.resolve(strict=False))
            for root in roots
        )

    @staticmethod
    def _source_digest(path: Path) -> str | None:
        """The sha256 of one source's bytes, or None when unreadable.

        Raw bytes, the same thing a delivered read is hashed from: a text
        read would normalize line endings and a credited CRLF source could
        then be refused by the very gate that credited it.
        """
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return None

    def required_read_paths(self, event: dict[str, Any], *, scoped: bool) -> list[Path]:
        """The sources the model must open before this action is allowed."""
        paths = [self.state.root_memory, self.state.root_rules]
        local = self.state.memory_root / "local" / "MEMORY.md"
        if local.is_file():
            paths.append(local)
        if self.state.shared_memory is not None:
            paths.append(self.state.shared_memory)
        if scoped:
            tool_input = event.get("tool_input")
            cwd = Path(str(event.get("cwd") or os.getcwd())).expanduser()
            if isinstance(tool_input, dict):
                for raw in MutationScanner.target_strings(tool_input):
                    for candidate in MutationScanner.candidate_paths(raw, cwd):
                        paths.extend(self.manifest_chain(candidate))
                        paths.extend(self._prerequisite_closure(candidate))
        unique: list[Path] = []
        seen: set[str] = set()
        for path in paths:
            key = os.path.normcase(str(path.resolve(strict=False)))
            if key in seen:
                continue
            seen.add(key)
            if path.is_file():
                unique.append(path)
        return unique

    def _prerequisite_closure(self, candidate: Path) -> list[Path]:
        """Every active `requires_read` source a candidate declares, recursively."""
        found: list[Path] = []
        pending = [candidate]
        while pending:
            current = pending.pop(0)
            prerequisites, error = self.required_reads(current)
            if error:
                continue
            for path in prerequisites:
                if path not in found:
                    found.append(path)
                    pending.append(path)
        return found

    def missing_reads(self, event: dict[str, Any], *, scoped: bool) -> list[Path]:
        """Required sources whose current bytes this session has not read.

        A record is the digest alone for a host whose reads this hook cannot
        observe, or `{"digest", "ranges", "total"}` for a host that reports the
        range it delivered: only a coverage that reaches the file's last line
        counts, so a truncated or paged read is not a complete one.
        """
        reads = self.read_receipt(event).get("reads")
        recorded = reads if isinstance(reads, dict) else {}
        missing: list[Path] = []
        for path in self.required_read_paths(event, scoped=scoped):
            digest = self._source_digest(path)
            key = os.path.normcase(str(path.resolve(strict=False)))
            verified_only = bool(event.get("pi_delivery"))
            if digest is None or not _read_is_complete(
                recorded.get(key), digest, verified_only=verified_only
            ):
                missing.append(path)
        return missing

    def record_read(self, event: dict[str, Any]) -> None:
        """Record the memory sources opened by this read-tool call.

        Best-effort evidence only: a read under the memory roots is hashed
        into the session receipt so the mutation gate can prove it happened.
        """
        tool_name = str(event.get("tool_name") or "")
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict):
            return
        cwd = Path(str(event.get("cwd") or os.getcwd())).expanduser()
        if event.get("pi_delivery"):
            # This host reports what it delivered; crediting the call itself
            # would let a truncated read satisfy the requirement.
            return
        current = self.read_receipt(event)
        prior = current.get("reads")
        reads = dict(prior) if isinstance(prior, dict) else {}
        changed = False
        for candidate in MutationScanner.acquisition_targets(tool_name, tool_input, cwd):
            resolved = candidate.resolve(strict=False)
            if not self._is_convention_source(resolved):
                continue
            digest = self._source_digest(resolved)
            if digest is None:
                continue
            key = os.path.normcase(str(resolved))
            if reads.get(key) != digest:
                reads[key] = digest
                changed = True
        if changed:
            sources = current.get("sources")
            tree = current.get("tree")
            self._store_receipt(
                event,
                sources if isinstance(sources, dict) else {},
                reads,
                tree=tree if isinstance(tree, dict) else None,
            )

    def record_read_delivery(
        self,
        event: dict[str, Any],
        path: Any,
        offset: Any,
        text: Any,
    ) -> bool:
        """Credit the range of one source a host delivered, after verification.

        The event carries the requested one-based offset and the exact source
        lines it delivered. One snapshot of the source is read here, its slice
        at that offset must equal the delivered text, and the digest and line
        total are derived from that same snapshot, so a source that changed
        between delivery and this call credits nothing. Only a coverage whose
        union reaches the last line is a complete read.
        """
        if not isinstance(text, str):
            return False
        try:
            first = int(offset)
        except (TypeError, ValueError):
            return False
        if first < 1:
            return False
        source = Path(str(path or "")).expanduser()
        try:
            resolved = source.resolve(strict=False)
        except OSError:
            return False
        if not self._is_convention_source(resolved):
            return False
        try:
            snapshot = resolved.read_bytes()
        except OSError:
            return False
        delivered = _pi_lines(text)
        if not delivered:
            return False
        lines = _pi_lines(snapshot.decode("utf-8", errors="replace"))
        last = first + len(delivered) - 1
        if lines[first - 1: last] != delivered:
            return False
        digest = hashlib.sha256(snapshot).hexdigest()
        key = os.path.normcase(str(resolved))
        current = self.read_receipt(event)
        prior = current.get("reads")
        reads = dict(prior) if isinstance(prior, dict) else {}
        previous = reads.get(key)
        ranges: list[list[int]] = []
        if isinstance(previous, dict) and previous.get("digest") == digest:
            stored = previous.get("ranges")
            if isinstance(stored, list):
                ranges = [
                    [int(item[0]), int(item[1])]
                    for item in stored
                    if isinstance(item, list) and len(item) == 2
                ]
        ranges.append([first, last])
        reads[key] = {"digest": digest, "ranges": _merge_ranges(ranges),
                      "total": len(lines), "verified": True}
        sources = current.get("sources")
        tree = current.get("tree")
        self._store_receipt(
            event,
            sources if isinstance(sources, dict) else {},
            reads,
            tree=tree if isinstance(tree, dict) else None,
        )
        return True

    def _digest(
        self, paths: list[Path]
    ) -> tuple[str | None, str | None, list[Path], dict[str, str]]:
        """Read, validate, and hash the given sources and their prerequisites."""
        unique: list[Path] = []
        seen: set[str] = set()
        chunks: list[str] = []
        source_digests: dict[str, str] = {}
        pending = list(paths)
        while pending:
            path = pending.pop(0)
            key = os.path.normcase(str(path.resolve(strict=False)))
            if key in seen:
                continue
            seen.add(key)
            text, error = read_text(path)
            if error or text is None:
                return None, f"required convention source unavailable: {error or path}", unique, {}
            if (
                path.name == "MEMORY.md"
                and path != self.state.root_memory
                and "## Mandatory conventions" not in text
            ):
                return None, f"required convention manifest is malformed: {path}", unique, {}
            unique.append(path)
            source_digests[key] = hashlib.sha256(text.encode("utf-8")).hexdigest()
            chunks.append(f"--- BEGIN {path} ---\n{text.rstrip()}\n--- END {path} ---")
            prerequisites, error = self.required_reads(path)
            if error:
                return None, error, unique, {}
            pending.extend(prerequisites)
        body = "\n\n".join(chunks)
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        return digest, body, unique, source_digests

    def read_receipt(self, event: dict[str, Any]) -> dict[str, Any]:
        path = self.path(event)
        try:
            if path.parent.is_symlink() or not under(path.parent, self.state.home):
                return {}
            if path.is_symlink() or (path.exists() and not path.is_file()):
                return {}
            if path.exists() and path.stat().st_size > RECEIPT_MAX_BYTES:
                return {}
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        shared_root = os.path.normcase(str(self.state.shared_resolved))
        return data if isinstance(data, dict) and data.get("shared_root") == shared_root else {}

    def receipt_is_current(
        self, event: dict[str, Any], source_digests: dict[str, str]
    ) -> bool:
        acknowledged = self.read_receipt(event).get("sources")
        return isinstance(acknowledged, dict) and all(
            acknowledged.get(path) == digest for path, digest in source_digests.items()
        )

    def acknowledge_receipt(self, event: dict[str, Any], source_digests: dict[str, str]) -> None:
        prior = self.read_receipt(event)
        prior_sources = prior.get("sources")
        sources = dict(prior_sources) if isinstance(prior_sources, dict) else {}
        sources.update(source_digests)
        prior_reads = prior.get("reads")
        reads = dict(prior_reads) if isinstance(prior_reads, dict) else {}
        prior_tree = prior.get("tree")
        self._store_receipt(
            event,
            sources,
            reads,
            tree=prior_tree if isinstance(prior_tree, dict) else None,
        )

    def payload(
        self,
        sources: dict[str, str],
        reads: dict[str, str],
        tree: dict[str, str] | None = None,
    ) -> str:
        """The exact text of one receipt, so its size is measured as written."""
        return json.dumps({
            "shared_root": os.path.normcase(str(self.state.shared_resolved)),
            "sources": sources,
            "reads": reads,
            "tree": tree,
        }, separators=(",", ":")) + "\n"

    def _store_receipt(
        self,
        event: dict[str, Any],
        sources: dict[str, str],
        reads: dict[str, str],
        tree: dict[str, str] | None = None,
    ) -> None:
        """Atomically write one session receipt; the only receipt writer."""
        directory = self.dir()
        if directory.is_symlink() or not under(directory, self.state.home):
            raise OSError(f"unsafe convention receipt directory: {directory}")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(directory.parent, 0o700)
            os.chmod(directory, 0o700)
        except OSError:
            pass
        path = self.path(event)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise OSError(f"unsafe convention receipt path: {path}")
        text = self.payload(sources, reads, tree)
        # The reader discards a larger receipt, so the writer refuses one here:
        # the previous receipt stays in place and every mutator is bound alike.
        if len(text.encode("utf-8")) > RECEIPT_MAX_BYTES:
            raise ReceiptTooLarge(f"convention receipt over {RECEIPT_MAX_BYTES} bytes")
        temporary = path.with_name(path.name + f".tmp.{os.getpid()}")
        try:
            temporary.write_text(text, encoding="utf-8")
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, path)
        finally:
            # A failed acknowledgment must not strand an orphan beside the target.
            temporary.unlink(missing_ok=True)
