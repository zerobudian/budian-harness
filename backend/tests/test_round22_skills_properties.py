"""Round 22: SkillManager cache-freshness and archive-validation properties.

The stamp-keyed skill cache must never let a stale parse hide an external edit
from ``skill_names()``; archive extraction must reject unsafe entry names
without leaving files outside the skill tree.
"""
from __future__ import annotations

import random
import shutil
import zipfile
from pathlib import Path

import pytest

from budian_harness.skills import SkillError, SkillManager


def skill_markdown(
    *,
    name: str = "demo-skill",
    description: str = "A demo skill.",
    body: str = "Use this skill when testing.",
) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"


def write_skill(path: Path, **kwargs) -> Path:
    path.write_text(skill_markdown(**kwargs), encoding="utf-8")
    return path


def write_zip(path: Path, entries: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def registry_names(manager: SkillManager) -> list[str]:
    return [item["name"] for item in manager.list_skills()]


def stale_artifacts(manager: SkillManager) -> list[str]:
    return sorted(
        path.name
        for path in manager.skills_dir.iterdir()
        if path.name.startswith((".install-", ".trash-", ".backup-"))
    )


# -- deterministic cache-freshness regressions -----------------------------


def test_skill_names_reflects_warm_cache_external_break_and_repair(tmp_path):
    manager = SkillManager(tmp_path)
    manager.install_markdown(write_skill(tmp_path / "source.md", name="demo"))

    # Warm every cached path first: the bug only appears once a valid parse is
    # cached for a directory that later changes behind the manager's back.
    assert registry_names(manager) == ["demo"]
    assert manager.skill_names() == ["demo"]
    assert manager.get_skill("demo") is not None

    skill_md = manager.skills_dir / "demo" / "SKILL.md"
    skill_md.write_text("---\nname: demo\n---\n\nBody.\n", encoding="utf-8")
    assert manager.skill_names() == []
    assert registry_names(manager) == []
    assert manager.get_skill("demo") is None

    # metadata.json stays authoritative for installed skills' display metadata;
    # drop it so this repair models a hand-managed skill whose frontmatter is
    # the only source of description.
    (manager.skills_dir / "demo" / "metadata.json").unlink()
    skill_md.write_text(
        skill_markdown(name="demo", description="Repaired.", body="Repaired body."),
        encoding="utf-8",
    )
    assert manager.skill_names() == ["demo"]
    assert registry_names(manager) == ["demo"]
    skill = manager.get_skill("demo")
    assert skill is not None
    assert skill["description"] == "Repaired."
    assert "Repaired body." in skill["content"]


def test_skill_names_republishes_previously_cached_invalid_skill(tmp_path):
    manager = SkillManager(tmp_path)
    directory = manager.skills_dir / "broken"
    directory.mkdir(parents=True)
    skill_md = directory / "SKILL.md"
    skill_md.write_text("---\nname: broken\n---\n\nBody.\n", encoding="utf-8")

    # Cache the invalid parse in both access paths.
    assert manager.list_skills() == []
    assert manager.skill_names() == []

    skill_md.write_text(skill_markdown(name="broken", description="Fixed."), encoding="utf-8")
    assert manager.skill_names() == ["broken"]
    assert registry_names(manager) == ["broken"]
    assert manager.get_skill("broken")["description"] == "Fixed."


def test_skill_names_matches_frontmatter_name_not_directory_name(tmp_path):
    manager = SkillManager(tmp_path)
    directory = manager.skills_dir / "folder-name"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        skill_markdown(name="parsed-name", description="Externally supplied."),
        encoding="utf-8",
    )
    # Hidden entries and symlinked skill directories stay invisible.
    (manager.skills_dir / ".hidden").mkdir()
    (manager.skills_dir / "linked").symlink_to(directory, target_is_directory=True)

    assert registry_names(manager) == ["parsed-name"]
    assert manager.skill_names() == registry_names(manager)


def test_cache_results_are_defensive_copies(tmp_path):
    manager = SkillManager(tmp_path)
    manager.install_markdown(write_skill(tmp_path / "source.md", name="demo"))

    first = manager.get_skill("demo")
    assert first is not None
    first["name"] = "mutated"
    first["description"] = "mutated"
    first["content"] = "mutated"

    second = manager.get_skill("demo")
    assert second is not None
    assert second["name"] == "demo"
    assert second["description"] == "A demo skill."
    assert "Use this skill when testing." in second["content"]

    listed = manager.list_skills()
    listed[0]["name"] = "mutated"
    listed.append({"name": "ghost"})
    assert registry_names(manager) == ["demo"]

    names = manager.skill_names()
    names.append("ghost")
    assert manager.skill_names() == ["demo"]


def test_skill_names_stays_sorted_after_external_adds_and_removals(tmp_path):
    manager = SkillManager(tmp_path)
    for name in ("zeta", "alpha", "mid"):
        directory = manager.skills_dir / name
        directory.mkdir()
        (directory / "SKILL.md").write_text(skill_markdown(name=name), encoding="utf-8")
    assert manager.skill_names() == ["alpha", "mid", "zeta"]

    manager.skill_names()  # warm cache
    shutil.rmtree(manager.skills_dir / "mid")
    (manager.skills_dir / "beta").mkdir()
    (manager.skills_dir / "beta" / "SKILL.md").write_text(
        skill_markdown(name="beta"), encoding="utf-8"
    )
    assert manager.skill_names() == ["alpha", "beta", "zeta"]
    assert registry_names(manager) == manager.skill_names()


# -- randomized registry/cache property ------------------------------------


def _check_registry(manager: SkillManager, expected: dict[str, str]) -> None:
    """Invariant: both accessors agree with the modeled valid skill set."""
    expected_names = sorted(expected)
    assert manager.skill_names() == expected_names
    listed = manager.list_skills()
    assert [item["name"] for item in listed] == expected_names
    assert [(item["name"], item["description"]) for item in listed] == sorted(
        expected.items()
    )
    for name, description in expected.items():
        skill = manager.get_skill(name)
        assert skill is not None
        assert skill["name"] == name
        assert skill["description"] == description
    assert stale_artifacts(manager) == []


@pytest.mark.parametrize("seed", [0, 7, 20261222])
def test_random_skill_mutations_keep_registry_and_cache_consistent(tmp_path, seed):
    rng = random.Random(seed)
    manager = SkillManager(tmp_path / f"data-{seed}")
    pool = [f"skill-{index:02d}" for index in range(8)]
    expected: dict[str, str] = {}
    counter = 0
    serial = 0

    def next_body() -> str:
        # Grow the body strictly on every write so the on-disk size changes
        # even on filesystems with coarse timestamp resolution.
        nonlocal serial
        serial += 1
        return "x" * (serial * 100)

    def write_valid(name: str, step: int) -> str:
        description = f"desc-{name}-{step}"
        directory = manager.skills_dir / name
        directory.mkdir(parents=True, exist_ok=True)
        # External edits leave no installer metadata, so frontmatter is the
        # only source of the description and list/get must refresh it.
        (directory / "metadata.json").unlink(missing_ok=True)
        (directory / "SKILL.md").write_text(
            skill_markdown(name=name, description=description, body=next_body()),
            encoding="utf-8",
        )
        return description

    def write_broken(name: str) -> None:
        directory = manager.skills_dir / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name}\n---\n\nBody.\n", encoding="utf-8"
        )

    for step in range(45):
        name = rng.choice(pool)
        directory = manager.skills_dir / name
        operation = rng.choice(
            [
                "install",
                "uninstall",
                "break",
                "repair",
                "rewrite_valid",
                "delete_dir",
                "external_add",
            ]
        )
        if operation == "install":
            counter += 1
            source = tmp_path / f"src-{seed}-{counter}.md"
            description = f"installed-{counter}"
            source.write_text(
                skill_markdown(name=name, description=description, body=next_body()),
                encoding="utf-8",
            )
            manager.install_markdown(source)
            expected[name] = description
        elif operation == "uninstall":
            manager.uninstall(name)
            expected.pop(name, None)
        elif operation == "break":
            write_broken(name)
            expected.pop(name, None)
        elif operation in {"repair", "rewrite_valid", "external_add"}:
            expected[name] = write_valid(name, step)
        elif operation == "delete_dir":
            if directory.is_dir() and not directory.is_symlink():
                shutil.rmtree(directory)
            expected.pop(name, None)

        # Exercise the warm-cache path on every step, including just after an
        # external break/repair that the manager never observed.
        assert manager.skill_names() == sorted(expected)
        _check_registry(manager, expected)


# -- randomized archive safety property ------------------------------------


@pytest.mark.parametrize("seed", [3, 11, 29])
def test_randomized_unsafe_zip_entry_names_are_rejected(tmp_path, seed):
    rng = random.Random(seed)
    manager = SkillManager(tmp_path)
    owners = ["bundle", "a", "nested"]

    for trial in range(5):
        marker = f"escaped-{seed}-{trial}.txt"
        top = rng.choice(["", "bundle/"])
        traversal = rng.choice(
            [
                f"../{marker}",
                f"{rng.choice(owners)}/../../{marker}",
                f"/{marker}",
                f"C:/{marker}",
                f"{rng.choice(owners)}\\\\..\\\\{marker}",
                f"{rng.choice(owners)}//../{marker}",
            ]
        )
        archive = write_zip(
            tmp_path / f"unsafe-{seed}-{trial}.zip",
            {
                f"{top}SKILL.md": skill_markdown(name=f"unsafe-{seed}-{trial}"),
                traversal: "owned\n",
            },
        )
        with pytest.raises(SkillError):
            manager.install_zip(archive)
        assert manager.list_skills() == []
        assert manager.skill_names() == []
        assert stale_artifacts(manager) == []
        assert not (tmp_path / marker).exists()
        assert not (tmp_path.parent / marker).exists()


@pytest.mark.parametrize("seed", [5, 13])
def test_randomized_valid_zip_round_trips_files_and_names(tmp_path, seed):
    rng = random.Random(seed)
    manager = SkillManager(tmp_path)
    installed_names: list[str] = []

    for trial in range(5):
        name = f"zip-skill-{seed}-{trial}"
        root = rng.choice(["", f"pkg-{trial}/"])
        files: dict[str, bytes] = {}
        for index in range(rng.randint(1, 4)):
            directory = rng.choice(["refs", "scripts", "assets", "docs/deep"])
            relative = f"{directory}/file-{index}.txt"
            payload = (f"{trial}:{index}:" + "p" * rng.randint(0, 30)).encode()
            files[relative] = payload

        entries: dict[str, bytes | str] = {
            f"{root}SKILL.md": skill_markdown(
                name=name, description=f"Zip skill {trial}."
            )
        }
        entries.update({f"{root}{relative}": data for relative, data in files.items()})
        archive = write_zip(tmp_path / f"valid-{seed}-{trial}.zip", entries)

        installed = manager.install_zip(archive)
        assert installed["name"] == name
        install_dir = Path(installed["path"])
        assert (install_dir / "SKILL.md").is_file()
        for relative, data in files.items():
            assert (install_dir / relative).read_bytes() == data
        installed_names.append(name)
        assert manager.skill_names() == sorted(installed_names)
        assert registry_names(manager) == sorted(installed_names)
        assert stale_artifacts(manager) == []
