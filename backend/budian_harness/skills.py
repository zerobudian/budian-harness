from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

try:  # PyYAML ships with uvicorn[standard], but keep a fallback for lean installs.
    import yaml
except ImportError:  # pragma: no cover - exercised only without PyYAML
    yaml = None  # type: ignore[assignment]

SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-_]{0,63}$")
MAX_SKILL_BYTES = 1_000_000
SKILL_FILENAME = "SKILL.md"
METADATA_FILENAME = "metadata.json"
_CHUNK_SIZE = 64 * 1024


class SkillError(Exception):
    """Raised when a skill file or archive fails validation."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


_SKILL_LOCKS_GUARD = threading.Lock()
_SKILL_LOCKS: dict[str, threading.RLock] = {}


def _lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _SKILL_LOCKS_GUARD:
        lock = _SKILL_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _SKILL_LOCKS[key] = lock
        return lock


def _sync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _sync_tree(root: Path) -> None:
    for base, dirs, files in os.walk(root, topdown=False):
        for name in files:
            path = Path(base) / name
            fd = os.open(path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        for name in dirs:
            _sync_directory(Path(base) / name)
    _sync_directory(root)


def _backup_target_name(entry_name: str) -> str | None:
    prefix = ".backup-"
    if not entry_name.startswith(prefix):
        return None
    rest = entry_name[len(prefix):]
    if len(rest) < 34 or rest[-33] != "-":
        return None
    suffix = rest[-32:]
    if any(char not in "0123456789abcdef" for char in suffix):
        return None
    target_name = rest[:-33]
    return target_name if SLUG_PATTERN.fullmatch(target_name) else None


def _entry_mtime_ns(path: Path) -> int:
    try:
        return path.lstat().st_mtime_ns
    except OSError:
        return -1


def _read_limited(path: Path, limit: int, label: str) -> bytes:
    try:
        if not path.is_file():
            raise SkillError(f"{label} is not a file: {path}")
        size = path.stat().st_size
    except OSError as exc:
        raise SkillError(f"cannot read {label}: {exc}") from exc
    if size > limit:
        raise SkillError(f"{label} exceeds the {limit}-byte limit")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SkillError(f"cannot read {label}: {exc}") from exc
    if len(data) > limit:
        raise SkillError(f"{label} exceeds the {limit}-byte limit")
    return data


def _decode_skill(raw: bytes, label: str) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SkillError(f"{label} must be valid UTF-8") from exc


def _split_frontmatter(text: str, label: str) -> tuple[str, str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SkillError(f"{label} must start with a '---' YAML frontmatter block")
    closing: int | None = None
    for index in range(1, len(lines)):
        # The closing delimiter must be at column zero; indented '---' may be
        # part of a YAML block scalar.
        if lines[index].rstrip() in {"---", "..."}:
            closing = index
            break
    if closing is None:
        raise SkillError(f"{label} frontmatter is not closed with '---'")
    return "".join(lines[1:closing]), "".join(lines[closing + 1:])


def _parse_simple_yaml(raw: str) -> dict[str, Any]:
    """Small YAML subset used only when PyYAML is unavailable.

    Supports top-level ``key: value`` pairs, quoted scalars and block scalars.
    Anything nested or more exotic is rejected rather than guessed at.
    """

    data: dict[str, Any] = {}
    lines = raw.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line[:1].isspace():
            raise SkillError("skill frontmatter must use top-level YAML keys")
        key, separator, value = line.partition(":")
        if not separator or not key.strip():
            raise SkillError(f"invalid YAML frontmatter line: {line!r}")
        key = key.strip()
        value = value.strip()
        if value in {"|", ">", "|-", ">-", "|+", ">+"}:
            block: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                if candidate.strip() and not candidate[:1].isspace():
                    break
                block.append(candidate.strip())
                index += 1
            value = ("\n" if value.startswith("|") else " ").join(block).strip()
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        elif value.startswith("#"):
            value = ""
        data[key] = value
    return data


def _parse_yaml(raw: str) -> dict[str, Any]:
    if yaml is not None:
        try:
            parsed = yaml.safe_load(raw)
        except Exception as exc:  # yaml.YAMLError, but do not require PyYAML here
            raise SkillError(f"invalid YAML frontmatter: {exc}") from exc
        if parsed is None:
            return {}
        if not isinstance(parsed, dict):
            raise SkillError("skill frontmatter must be a YAML mapping")
        return {str(key): value for key, value in parsed.items()}
    return _parse_simple_yaml(raw)


def _parse_skill(raw: bytes, label: str) -> dict[str, str]:
    text = _decode_skill(raw, label)
    frontmatter_text, body = _split_frontmatter(text, label)
    frontmatter = _parse_yaml(frontmatter_text)

    name = frontmatter.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SkillError("SKILL.md frontmatter must define a non-empty 'name'")
    name = name.strip()
    if not SLUG_PATTERN.fullmatch(name):
        raise SkillError("skill name must match [a-z0-9][a-z0-9-_]{0,63}")

    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        raise SkillError("SKILL.md frontmatter must define a non-empty 'description'")

    if not body.strip():
        raise SkillError("SKILL.md body must not be empty")

    return {
        "name": name,
        "description": description.strip(),
        "content": text,
    }


def _validate_slug(name: str) -> str:
    if not isinstance(name, str) or not SLUG_PATTERN.fullmatch(name):
        raise SkillError("skill name must match [a-z0-9][a-z0-9-_]{0,63}")
    return name


def _validate_zip_entry_name(info: zipfile.ZipInfo) -> PurePosixPath:
    raw_name = info.filename
    if not raw_name:
        raise SkillError("zip contains an entry with an empty name")
    if "\x00" in raw_name:
        raise SkillError("zip contains an entry with a NUL byte in its name")
    if "\\" in raw_name:
        raise SkillError(f"zip contains an unsafe path: {raw_name!r}")
    if raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
        raise SkillError(f"zip contains an absolute path: {raw_name!r}")
    path = PurePosixPath(raw_name)
    if path.is_absolute():
        raise SkillError(f"zip contains an absolute path: {raw_name!r}")
    if any(part in {".", ".."} for part in path.parts):
        raise SkillError(f"zip contains an unsafe path: {raw_name!r}")
    if not path.parts:
        raise SkillError("zip contains an entry with an empty path")
    return path


def _zip_entry_is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _read_zip_entry(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        with archive.open(info, "r") as source:
            while True:
                chunk = source.read(_CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SKILL_BYTES:
                    raise SkillError(f"zip entry exceeds the {MAX_SKILL_BYTES}-byte limit: {info.filename}")
                chunks.append(chunk)
    except SkillError:
        raise
    except (RuntimeError, zipfile.BadZipFile, NotImplementedError, EOFError, ValueError) as exc:
        raise SkillError(f"cannot read zip entry {info.filename!r}: {exc}") from exc
    return b"".join(chunks)


class SkillManager:
    """Validate, install, list and remove locally supplied Skills.

    Layout: ``<data_dir>/skills/<slug>/SKILL.md`` plus ``metadata.json``.
    Installation is staged in a hidden sibling directory and only renamed into
    place after the entire skill passed validation, so a failed overwrite never
    damages the currently installed version.
    """

    def __init__(
        self,
        data_dir: Path,
        max_zip_bytes: int = 5_000_000,
        max_files: int = 100,
    ):
        self.data_dir = Path(data_dir)
        self.skills_dir = self.data_dir / "skills"
        self.max_zip_bytes = int(max_zip_bytes)
        self.max_files = int(max_files)
        if self.max_zip_bytes <= 0:
            raise ValueError("max_zip_bytes must be positive")
        if self.max_files <= 0:
            raise ValueError("max_files must be positive")
        self._lock = _lock_for(self.skills_dir)
        with self._lock:
            self.skills_dir.mkdir(parents=True, exist_ok=True)
            self._recover_leftovers()
        # Cache layout (invalidated by install/uninstall and keyed by on-disk
        # stamps, so external edits are still picked up on the next call):
        #   _skill_cache[name] = ((SKILL.md st_mtime_ns, st_ctime_ns, st_size,
        #                          st_ino), parsed|None, str(SKILL.md path))
        self._skill_cache: dict[
            str, tuple[tuple[int, int, int, int], dict[str, Any] | None, str]
        ] = {}

    def _recover_leftovers(self) -> None:
        """Clean crashed staging/trash and restore a swapped-out backup."""
        try:
            names = os.listdir(self.skills_dir)
        except OSError:
            return
        backups: dict[str, list[Path]] = {}
        for name in names:
            path = self.skills_dir / name
            if name.startswith((".install-", ".trash-")):
                try:
                    if path.is_symlink() or not path.is_dir():
                        if path.is_symlink() or path.is_file():
                            path.unlink()
                    else:
                        shutil.rmtree(path, ignore_errors=True)
                except OSError:
                    pass
            elif name.startswith(".backup-"):
                target_name = _backup_target_name(name)
                if target_name is not None:
                    backups.setdefault(target_name, []).append(path)
        for target_name, saved in backups.items():
            target = self.skills_dir / target_name
            if target.exists() or target.is_symlink():
                for backup in saved:
                    self._remove_leftover(backup)
                continue
            saved.sort(key=_entry_mtime_ns, reverse=True)
            chosen = saved[0]
            if chosen.is_symlink() or not chosen.is_dir():
                self._remove_leftover(chosen)
                continue
            try:
                chosen.rename(target)
                _sync_directory(self.skills_dir)
            except OSError:
                continue
            for backup in saved[1:]:
                self._remove_leftover(backup)

    @staticmethod
    def _remove_leftover(path: Path) -> None:
        try:
            if path.is_symlink() or not path.is_dir():
                path.unlink(missing_ok=True)
            else:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass

    # -- installation -----------------------------------------------------
    def install(self, path: Path) -> dict[str, Any]:
        source = Path(path)
        suffix = source.suffix.lower()
        if suffix == ".md":
            return self.install_markdown(source)
        if suffix == ".zip":
            return self.install_zip(source)
        raise SkillError("unsupported skill file; expected a .md or .zip file")

    def install_markdown(self, path: Path) -> dict[str, Any]:
        with self._lock:
            source = Path(path)
            raw = _read_limited(source, MAX_SKILL_BYTES, "SKILL.md")
            parsed = _parse_skill(raw, str(source))

            staging = self._staging_dir()
            try:
                (staging / SKILL_FILENAME).write_bytes(raw)
                return self._commit(
                    staging,
                    name=parsed["name"],
                    description=parsed["description"],
                    source=str(source),
                    sha256=hashlib.sha256(raw).hexdigest(),
                )
            finally:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)

    def install_zip(self, path: Path) -> dict[str, Any]:
        with self._lock:
            source = Path(path)
            try:
                if not source.is_file():
                    raise SkillError(f"zip is not a file: {source}")
                archive_size = source.stat().st_size
            except OSError as exc:
                raise SkillError(f"cannot read zip: {exc}") from exc
            if archive_size > self.max_zip_bytes:
                raise SkillError(f"zip exceeds the {self.max_zip_bytes}-byte limit")
            try:
                with zipfile.ZipFile(source) as archive:
                    return self._install_zip_archive(archive, source)
            except SkillError:
                raise
            except zipfile.BadZipFile as exc:
                raise SkillError(f"invalid zip archive: {exc}") from exc
            except OSError as exc:
                raise SkillError(f"cannot read zip: {exc}") from exc

    def _install_zip_archive(self, archive: zipfile.ZipFile, source: Path) -> dict[str, Any]:
        infos = archive.infolist()
        if not infos:
            raise SkillError("zip archive is empty")

        entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
        seen_paths: set[str] = set()
        entry_count = 0
        total_size = 0

        for info in infos:
            if info.flag_bits & 0x1 or info.flag_bits & 0x40:
                raise SkillError(f"zip contains an encrypted entry: {info.filename!r}")
            if _zip_entry_is_symlink(info):
                raise SkillError(f"zip contains a symbolic link: {info.filename!r}")

            path = _validate_zip_entry_name(info)
            normalized = str(path)
            if normalized in seen_paths:
                raise SkillError(f"zip contains a duplicate entry: {info.filename!r}")
            seen_paths.add(normalized)

            mode = (info.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode)
            # Modes without type bits are common on Windows-created archives.
            if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                raise SkillError(f"zip contains an unsupported file type: {info.filename!r}")

            # Count every entry (including directory entries) so a zip made
            # mostly of empty directories cannot bypass max_files or inflate
            # the staging tree without bound.
            entry_count += 1
            total_size += max(0, int(info.file_size))
            if info.file_size > MAX_SKILL_BYTES:
                raise SkillError(
                    f"zip entry exceeds the {MAX_SKILL_BYTES}-byte limit: {info.filename!r}"
                )
            if entry_count > self.max_files:
                raise SkillError(f"zip contains more than {self.max_files} files")
            if total_size > self.max_zip_bytes:
                raise SkillError(f"zip expands beyond the {self.max_zip_bytes}-byte limit")

            entries.append((info, path))

        prefix_parts = self._locate_skill_root(entries)
        staging = self._staging_dir()
        try:
            skill_raw: bytes | None = None
            extracted_size = 0
            for info, path in entries:
                parts = path.parts
                if prefix_parts:
                    if parts[: len(prefix_parts)] != prefix_parts:
                        raise SkillError("zip contains entries outside its top-level directory")
                    parts = parts[len(prefix_parts):]
                if not parts:
                    continue

                destination = staging.joinpath(*parts)
                try:
                    destination.resolve().relative_to(staging.resolve())
                except ValueError as exc:
                    raise SkillError(f"zip entry escapes the install directory: {info.filename!r}") from exc

                if info.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue

                data = _read_zip_entry(archive, info)
                extracted_size += len(data)
                if extracted_size > self.max_zip_bytes:
                    raise SkillError(f"zip expands beyond the {self.max_zip_bytes}-byte limit")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                if parts == (SKILL_FILENAME,):
                    skill_raw = data

            if skill_raw is None:
                raise SkillError("zip must contain SKILL.md at its root or in a unique top-level directory")

            parsed = _parse_skill(skill_raw, f"{source.name}:{SKILL_FILENAME}")
            return self._commit(
                staging,
                name=parsed["name"],
                description=parsed["description"],
                source=str(source),
                sha256=hashlib.sha256(skill_raw).hexdigest(),
            )
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def _locate_skill_root(
        self,
        entries: list[tuple[zipfile.ZipInfo, PurePosixPath]],
    ) -> tuple[str, ...]:
        files = [(info, path) for info, path in entries if not info.is_dir()]

        if any(len(path.parts) == 1 and path.name == SKILL_FILENAME for _, path in files):
            return ()

        candidates = [
            (info, path)
            for info, path in files
            if len(path.parts) == 2 and path.name == SKILL_FILENAME
        ]
        tops = {path.parts[0] for _, path in candidates}
        if not candidates:
            raise SkillError("zip must contain SKILL.md at its root or in a unique top-level directory")
        if len(tops) != 1:
            raise SkillError("zip must contain SKILL.md in a single top-level directory")

        top = next(iter(tops))
        for _, path in entries:
            if path.parts[:1] != (top,):
                raise SkillError("zip must contain a single top-level directory")
        return (top,)

    def _staging_dir(self) -> Path:
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=".install-", dir=self.skills_dir))

    def _commit(
        self,
        staging: Path,
        *,
        name: str,
        description: str,
        source: str,
        sha256: str,
    ) -> dict[str, Any]:
        with self._lock:
            installed_at = _utc_now()
            metadata = {
                "name": name,
                "description": description,
                "source": source,
                "sha256": sha256,
                "installed_at": installed_at,
            }
            (staging / METADATA_FILENAME).write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            target = self._skill_dir(name)
            self._replace_directory(staging, target)
            self._invalidate()
            return {**metadata, "path": str(target)}

    def _skill_dir(self, name: str) -> Path:
        return self.skills_dir / _validate_slug(name)

    def _replace_directory(self, staging: Path, target: Path) -> None:
        with self._lock:
            if target.is_symlink():
                raise SkillError(f"refusing to replace symlinked skill directory: {target}")
            if target.exists() and not target.is_dir():
                raise SkillError(f"skill path exists and is not a directory: {target}")

            # 先把暂存目录里的所有文件/目录 fsync 落盘，再做目录交换。
            _sync_tree(staging)

            backup: Path | None = None
            if target.exists():
                backup = self.skills_dir / f".backup-{target.name}-{uuid4().hex}"
                try:
                    target.rename(backup)
                except BaseException:
                    if backup.exists() and not target.exists():
                        try:
                            backup.rename(target)
                            _sync_directory(self.skills_dir)
                        except OSError:
                            pass
                    raise
                _sync_directory(self.skills_dir)
            try:
                staging.rename(target)
            except BaseException:
                if backup is not None and backup.exists() and not target.exists():
                    try:
                        backup.rename(target)
                        _sync_directory(self.skills_dir)
                    except OSError:
                        pass
                raise
            _sync_directory(self.skills_dir)
            if backup is not None:
                shutil.rmtree(backup, ignore_errors=True)
                _sync_directory(self.skills_dir)

    # -- registry ---------------------------------------------------------
    def _invalidate(self) -> None:
        """Drop cached parses after this manager changed the tree."""
        self._skill_cache.clear()

    def _skill_names(self) -> list[str]:
        """List valid skill directories from the current entry set.

        The entry set is re-read on every call: directory ``st_mtime_ns`` is
        not a reliable change signal on coarse-timestamp filesystems (this
        device reports 50 ms granularity, so a rapid add/remove can leave the
        mtime untouched). One ``readdir`` per call costs ~1 ms for 20 skills and
        never opens a file; there is no TTL. The per-entry ``is_symlink``/``is_dir``
        checks preserve the original refusal to follow skill-directory links.
        """
        names: list[str] = []
        try:
            with os.scandir(self.skills_dir) as entries:
                for entry in entries:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    names.append(entry.name)
        except OSError:
            return []
        names.sort()
        if self._skill_cache:
            keep = set(names)
            for stale in [name for name in self._skill_cache if name not in keep]:
                del self._skill_cache[stale]
        return names

    def list_skills(self) -> list[dict[str, Any]]:
        with self._lock:
            skills: list[dict[str, Any]] = []
            for name in self._skill_names():
                skill = self._cached_skill(name)
                if skill is None:
                    continue
                skills.append({
                    "name": skill["name"],
                    "description": skill["description"],
                    "path": skill["path"],
                    "installed_at": skill["installed_at"],
                })
            return sorted(skills, key=lambda item: item["name"])

    def skill_names(self) -> list[str]:
        """Sorted valid skill names for cheap change detection.

        Scans the skill directory once and validates every entry through the
        stamp-keyed cache (one ``stat`` of ``SKILL.md`` per skill, no file
        reads while unchanged). External in-place edits that invalidate or
        repair a skill are therefore reflected exactly like ``list_skills()``,
        including the parsed name rather than the directory name.
        """
        with self._lock:
            names: list[str] = []
            for name in self._skill_names():
                skill = self._cached_skill(name)
                if skill is not None:
                    names.append(skill["name"])
            return sorted(names)

    def _cached_skill(self, name: str) -> dict[str, Any] | None:
        """Cache-hit fast path: one ``stat`` and no path building or file I/O."""
        cached = self._skill_cache.get(name)
        if cached is not None:
            try:
                file_stat = os.stat(cached[2])
            except OSError:
                return None
            if (
                file_stat.st_mtime_ns,
                file_stat.st_ctime_ns,
                file_stat.st_size,
                file_stat.st_ino,
            ) == cached[0]:
                skill = cached[1]
                return dict(skill) if skill is not None else None
        return self._load_skill(name, self.skills_dir / name)

    def get_skill(self, name: str) -> dict[str, Any] | None:
        """Fetch by listed name, keeping the directory slug as an alias.

        ``list_skills()`` and ``skill_names()`` expose the metadata/frontmatter
        name, which can differ from the directory slug for externally managed
        skills or after a directory rename. Resolve any such listed name back
        to its actual directory so every listed skill is fetchable, while still
        accepting a directory slug when it does not shadow a listed name.
        """
        with self._lock:
            if not isinstance(name, str) or not SLUG_PATTERN.fullmatch(name):
                return None

            # Fast path: an installed skill normally has slug == listed name.
            directory = self.skills_dir / name
            direct: dict[str, Any] | None = None
            try:
                info = os.lstat(directory)
            except OSError:
                info = None
            if (
                info is not None
                and not stat.S_ISLNK(info.st_mode)
                and stat.S_ISDIR(info.st_mode)
            ):
                direct = self._load_skill(name, directory)
                if direct is not None and direct["name"] == name:
                    return direct

            # A listed name takes precedence over a directory-slug collision;
            # otherwise fall back to the direct directory alias below.
            for directory_name in self._skill_names():
                if directory_name == name:
                    continue
                skill = self._load_skill(
                    directory_name, self.skills_dir / directory_name
                )
                if skill is not None and skill["name"] == name:
                    return skill
            return direct

    def _load_skill(self, name: str, directory: Path) -> dict[str, Any] | None:
        """Parse one skill, reusing the cached copy while its stamps are unchanged.

        The hot path costs one ``stat`` per ``SKILL.md``: unchanged files are
        never opened, re-decoded, re-YAML-parsed or re-hashed. The stamp
        ``(st_mtime_ns, st_ctime_ns, st_size, st_ino)`` catches in-place edits
        (ctime cannot be restored with ``utime``) and file replacement on the
        next call; install/uninstall additionally invalidates explicitly, so
        no TTL is involved.
        """
        skill_md = directory / SKILL_FILENAME
        try:
            file_stat = os.stat(skill_md)
        except OSError:
            return None
        stamp = (
            file_stat.st_mtime_ns,
            file_stat.st_ctime_ns,
            file_stat.st_size,
            file_stat.st_ino,
        )
        cached = self._skill_cache.get(name)
        if cached is not None and cached[0] == stamp:
            skill = cached[1]
            return dict(skill) if skill is not None else None
        skill = self._read_skill(directory, skill_md, stamp)
        self._skill_cache[name] = (stamp, skill, str(skill_md))
        return dict(skill) if skill is not None else None

    def _read_skill(
        self,
        directory: Path,
        skill_md: Path,
        stamp: tuple[int, int, int, int],
    ) -> dict[str, Any] | None:
        if stamp[2] > MAX_SKILL_BYTES:
            return None
        try:
            raw = skill_md.read_bytes()
        except OSError:
            return None
        if len(raw) > MAX_SKILL_BYTES:
            return None
        try:
            parsed = _parse_skill(raw, str(skill_md))
        except SkillError:
            return None

        metadata = self._read_metadata(directory)
        metadata_name = metadata.get("name")
        if not isinstance(metadata_name, str) or not SLUG_PATTERN.fullmatch(metadata_name):
            metadata_name = parsed["name"]
        metadata_description = metadata.get("description")
        if not isinstance(metadata_description, str) or not metadata_description:
            metadata_description = parsed["description"]
        installed_at = metadata.get("installed_at")
        source = metadata.get("source")
        sha256 = metadata.get("sha256")
        return {
            "name": metadata_name,
            "description": metadata_description,
            "path": str(directory),
            "installed_at": installed_at if isinstance(installed_at, str) else "",
            "source": source if isinstance(source, str) else "",
            "sha256": sha256 if isinstance(sha256, str) else hashlib.sha256(raw).hexdigest(),
            "content": parsed["content"],
        }

    def _read_metadata(self, directory: Path) -> dict[str, Any]:
        try:
            raw = (directory / METADATA_FILENAME).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return {}
        try:
            metadata = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return metadata if isinstance(metadata, dict) else {}

    def uninstall(self, name: str) -> bool:
        with self._lock:
            if not isinstance(name, str) or not SLUG_PATTERN.fullmatch(name):
                return False
            target = self.skills_dir / name
            if target.is_symlink() or not target.is_dir():
                return False
            trash = self.skills_dir / f".trash-{name}-{uuid4().hex}"
            try:
                target.rename(trash)
            except OSError:
                return False
            _sync_directory(self.skills_dir)
            self._invalidate()
            shutil.rmtree(trash, ignore_errors=True)
            _sync_directory(self.skills_dir)
            return True
