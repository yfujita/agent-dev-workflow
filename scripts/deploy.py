#!/usr/bin/env python3
"""Install/update the workflow from this checkout; never overwrite local edits."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

SOURCE = Path(__file__).resolve().parent.parent
LOCK = ".agent-dev-workflow.lock.json"
SETTINGS = ".claude/settings.json"
PROJECT_CONTEXT = "CLAUDE_PROJECT.md"
PROJECT_IMPORT = "@CLAUDE_PROJECT.md"
IGNORE = (
    ".claude/audit/",
    "agent_tasks/**/audit/",
    ".playwright-cli/",
    "human-readable/",
    ".claude/settings.local.json",
)
ALLOWED_DIRS = (
    ".claude/agents/", ".claude/rules/", ".claude/hooks/", ".claude/skills/",
)
ALLOWED_SCRIPTS = {"scripts/new-task.sh", "scripts/archive_task.sh"}


class DeployError(Exception):
    pass


def managed_path(name: str) -> str:
    if not isinstance(name, str):
        raise DeployError("Invalid managed file name")
    p = PurePosixPath(name)
    if (
        p.is_absolute() or ".." in p.parts or p.as_posix() != name
        or not (name in ALLOWED_SCRIPTS or any(name.startswith(d) for d in ALLOWED_DIRS))
    ):
        raise DeployError(f"Invalid managed file path: {name}")
    return name


def checked_path(root: Path, name: str) -> Path:
    """Reject symlinks and non-directory ancestors, even for missing files."""
    path = root
    parts = PurePosixPath(name).parts
    for i, part in enumerate(parts):
        path = path / part
        if path.is_symlink():
            raise DeployError(f"Symlink is not managed: {path}")
        if path.exists() and i < len(parts) - 1 and not path.is_dir():
            raise DeployError(f"Not a directory: {path}")
    if path.exists() and not path.is_file():
        raise DeployError(f"Not a regular file: {path}")
    return path


def read(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=False) + "\n").encode()


def json_object(data: bytes | None, name: str) -> dict:
    if data is None:
        return {}
    def unique_pairs(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise DeployError(f"Duplicate JSON key in {name}: {key}")
            obj[key] = value
        return obj
    try:
        value = json.loads(data, object_pairs_hook=unique_pairs)
    except (ValueError, UnicodeError) as exc:
        raise DeployError(f"Invalid JSON in {name}: {exc}") from exc
    if not isinstance(value, dict):
        raise DeployError(f"Expected JSON object: {name}")
    return value


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@dataclass(frozen=True)
class Change:
    path: Path
    content: bytes | None
    permissions: int = 0o644
    create_only: bool = False

    def apply(self) -> None:
        if self.content is None:
            self.path.unlink()
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A failure while writing a file does not leave that file truncated.
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".workflow-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(self.content)
            os.chmod(tmp, self.permissions)
            if self.create_only:
                # Atomic creation: if the project creates the file after preflight,
                # do not replace it. The existing file always wins.
                os.link(tmp, self.path)
            else:
                os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def queue(changes: list[Change], path: Path, content: bytes, permissions: int | None = None) -> None:
    current = read(path)
    desired_mode = permissions if permissions is not None else (mode(path) if current is not None else 0o644)
    if current != content or mode(path) != desired_mode:
        changes.append(Change(path, content, desired_mode))


def hook_map(value: Any, name: str) -> dict[str, list[dict]]:
    if not isinstance(value, dict) or not all(
        isinstance(event, str) and isinstance(entries, list)
        and all(isinstance(entry, dict) for entry in entries)
        for event, entries in value.items()
    ):
        raise DeployError(f"Invalid hooks in {name}")
    return value


def contains_audit_hook(entry: dict) -> bool:
    # Avoid installing a second copy beside a locally customized audit hook.
    return "audit.py" in json.dumps(entry, ensure_ascii=False)


def merge_settings(data: bytes | None, old_hooks: dict, new_hooks: dict) -> bytes:
    settings = json_object(data, SETTINGS)
    hooks = hook_map(settings.get("hooks", {}), SETTINGS)
    before = json_bytes(settings)
    for event, entries in old_hooks.items():
        current = hooks.get(event, [])
        for entry in entries:
            if current.count(entry) != 1:
                raise DeployError(f"Managed hook in {event} was changed, removed or duplicated; resolve {SETTINGS} first")
            if entry not in new_hooks.get(event, []):
                current.remove(entry)
        if not current:
            hooks.pop(event, None)
    for event, entries in new_hooks.items():
        current = hooks.setdefault(event, [])
        for entry in entries:
            if current.count(entry) > 1 or any(
                contains_audit_hook(other) and other not in entries for other in current
            ):
                raise DeployError(f"Conflicting audit hook in {event}; resolve {SETTINGS} first")
            if entry not in current:
                current.append(entry)
    if hooks:
        settings["hooks"] = hooks
    elif "hooks" in settings:
        settings.pop("hooks")
    return data if data is not None and before == json_bytes(settings) else json_bytes(settings)


def ensure_project_import(data: bytes) -> bytes:
    """Preserve existing bytes and add an active import only if missing."""
    # Imports in fenced blocks, inline code and HTML comments are examples,
    # not active project instructions.
    text = data.decode("utf-8-sig")
    prose = []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
        else:
            prose.append(line)

    visible = "\n".join(prose)
    # Remove comments and literal inline code before detecting the import.
    visible = re.sub(r"<!--.*?(?:-->|$)", "", visible, flags=re.DOTALL)
    visible = re.sub(r"(?P<ticks>`+).*?(?P=ticks)", "", visible, flags=re.DOTALL)
    if re.search(r"(?<![\w@\\])@(?:\./)?CLAUDE_PROJECT\.md(?=\s|$)", visible):
        return data
    if fence is not None or "<!--" in re.sub(r"<!--.*?-->", "", "\n".join(prose), flags=re.DOTALL):
        raise DeployError("CLAUDE.md contains an unclosed code fence or comment; add the import manually first")

    newline = b"\r\n" if b"\r\n" in data else b"\n"
    # Keep all original bytes, including any CRLF or trailing whitespace.
    separator = b"" if not data else newline if data.endswith(b"\n") else newline * 2
    return data + separator + PROJECT_IMPORT.encode() + newline


def plan(source: Path, target: Path, action: str) -> tuple[list[Change], str]:
    version = (source / "VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version):
        raise DeployError("Invalid VERSION")
    lock_path = checked_path(target, LOCK)
    lock_data = read(lock_path)
    old_lock = json_object(lock_data, LOCK)
    if action == "update" and lock_data is None:
        raise DeployError("No installation found. Run install.sh first.")
    if lock_data is not None and old_lock.get("schema") != 1:
        raise DeployError(f"Unsupported lock schema in {LOCK}")
    old_files = old_lock.get("files", {})
    if not isinstance(old_files, dict) or not all(
        isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v) for v in old_files.values()
    ):
        raise DeployError(f"Invalid file hashes in {LOCK}")
    old_hooks = hook_map(old_lock.get("hooks", {}), LOCK)
    names = json.loads((source / "managed-files.json").read_bytes())
    if not isinstance(names, list):
        raise DeployError("managed-files.json must be a list")
    names = [managed_path(n) for n in names]
    if len(set(names)) != len(names):
        raise DeployError("Duplicate entries in managed-files.json")
    for name in old_files:
        managed_path(name)

    changes: list[Change] = []
    conflicts: list[str] = []
    new_files: dict[str, str] = {}
    for name in sorted(set(names) | set(old_files)):
        dest = checked_path(target, name)
        current = read(dest)
        old_hash = old_files.get(name)
        if name not in names:
            if current is not None:
                if old_hash != digest(current):
                    conflicts.append(name + " (locally modified, removed upstream)")
                else:
                    changes.append(Change(dest, None))
            continue
        src = checked_path(source, name)
        desired = src.read_bytes()
        new_files[name] = digest(desired)
        if current is not None and current != desired and old_hash != digest(current):
            conflicts.append(name + " (existing or locally modified)")
        elif current is None and old_hash is not None:
            conflicts.append(name + " (locally deleted)")
        else:
            queue(changes, dest, desired, 0o755 if name in ALLOWED_SCRIPTS else 0o644)
    if conflicts:
        raise DeployError("Conflicts (nothing changed):\n  " + "\n  ".join(conflicts))

    settings_path = checked_path(target, SETTINGS)
    source_settings = json_object((source / SETTINGS).read_bytes(), SETTINGS)
    new_hooks = hook_map(source_settings["hooks"], SETTINGS)
    queue(changes, settings_path, merge_settings(read(settings_path), old_hooks, new_hooks))

    ignore_path = checked_path(target, ".gitignore")
    existing_ignore = read(ignore_path) or b""
    ignore_lines = existing_ignore.decode("utf-8").splitlines()
    missing = [line for line in IGNORE if line not in ignore_lines]
    if missing:
        separator = b"\n" if existing_ignore.endswith(b"\n") or not existing_ignore else b"\n\n"
        new_ignore = existing_ignore + separator + ("# agent-dev-workflow\n" + "\n".join(missing) + "\n").encode()
        queue(changes, ignore_path, new_ignore)

    claude_path = checked_path(target, "CLAUDE.md")
    existing_claude = read(claude_path)
    if existing_claude is None:
        changes.append(Change(claude_path, (source / "templates/CLAUDE.md").read_bytes(), create_only=True))
    else:
        queue(changes, claude_path, ensure_project_import(existing_claude))

    project_context = checked_path(target, PROJECT_CONTEXT)
    if not project_context.exists():
        changes.append(Change(project_context, (source / "templates" / PROJECT_CONTEXT).read_bytes(), create_only=True))

    # Commit alongside managed files. CLAUDE.md, CLAUDE_PROJECT.md, .gitignore
    # and unrelated settings are deliberately not owned by the lock.
    new_lock = {"schema": 1, "version": version, "files": new_files, "hooks": new_hooks}
    queue(changes, lock_path, json_bytes(new_lock))
    return changes, version


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "update"))
    parser.add_argument("target", nargs="?", default=".", help="existing project directory (default: cwd)")
    parser.add_argument("--dry-run", action="store_true", help="validate and list changes without writing")
    args = parser.parse_args()
    try:
        target = Path(args.target).resolve(strict=True)
        if not target.is_dir() or target == SOURCE:
            raise DeployError("Target must be an existing project directory other than the workflow source")
        changes, version = plan(SOURCE, target, args.action)
        print(f"agent-dev-workflow {version}: {target}")
        for change in changes:
            label = "remove" if change.content is None else ("update" if change.path.exists() else "create")
            print(f"  {label}: {change.path.relative_to(target)}")
        if not args.dry_run:
            for change in changes:
                change.apply()
        print("Dry run (no files written)." if args.dry_run else (
            "Done. Review the Git diff and restart Claude Code." if changes else "Already up to date."
        ))
        return 0
    except (DeployError, OSError, ValueError, KeyError, UnicodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
