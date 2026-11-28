from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import tempfile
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
        self.skills_dir.mkdir(parents=True, exist_ok=True)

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
        file_count = 0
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

            if not info.is_dir():
                file_count += 1
                total_size += info.file_size
                if info.file_size > MAX_SKILL_BYTES:
                    raise SkillError(
                        f"zip entry exceeds the {MAX_SKILL_BYTES}-byte limit: {info.filename!r}"
                    )
            if file_count > self.max_files:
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
        return {**metadata, "path": str(target)}

    def _skill_dir(self, name: str) -> Path:
        return self.skills_dir / _validate_slug(name)

    def _replace_directory(self, staging: Path, target: Path) -> None:
        if target.is_symlink():
            raise SkillError(f"refusing to replace symlinked skill directory: {target}")
        if target.exists() and not target.is_dir():
            raise SkillError(f"skill path exists and is not a directory: {target}")

        backup: Path | None = None
        if target.exists():
            backup = self.skills_dir / f".backup-{target.name}-{uuid4().hex}"
            target.rename(backup)
        try:
            staging.rename(target)
        except OSError:
            if backup is not None and backup.exists() and not target.exists():
                backup.rename(target)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)

    # -- registry ---------------------------------------------------------
    def list_skills(self) -> list[dict[str, Any]]:
        if not self.skills_dir.is_dir():
            return []
        skills: list[dict[str, Any]] = []
        for child in sorted(self.skills_dir.iterdir(), key=lambda item: item.name):
            if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                continue
            skill = self.get_skill(child.name)
            if skill is None:
                continue
            skills.append({
                "name": skill["name"],
                "description": skill["description"],
                "path": skill["path"],
                "installed_at": skill["installed_at"],
            })
        return sorted(skills, key=lambda item: item["name"])

    def get_skill(self, name: str) -> dict[str, Any] | None:
        if not isinstance(name, str) or not SLUG_PATTERN.fullmatch(name):
            return None
        directory = self.skills_dir / name
        if directory.is_symlink() or not directory.is_dir():
            return None
        skill_md = directory / SKILL_FILENAME
        try:
            if skill_md.stat().st_size > MAX_SKILL_BYTES:
                return None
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
        shutil.rmtree(trash, ignore_errors=True)
        return True
