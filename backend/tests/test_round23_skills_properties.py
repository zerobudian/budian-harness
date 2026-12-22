"""Round 23: SkillManager listed-name/get_skill symmetry and cache properties.

``list_skills()`` and ``skill_names()`` expose the metadata or frontmatter
name, which need not equal the directory slug for externally managed skills
(or after a directory rename). Every listed name must resolve through
``get_skill()`` deterministically, while a directory slug remains usable as an
alias when it does not shadow another skill's listed name.
"""

from __future__ import annotations

import json
import os
import random
import shutil
from pathlib import Path

import pytest
from budian_harness.skills import SkillManager


def skill_markdown(
    *,
    name: str,
    description: str,
    body: str,
) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"


def write_external_skill(
    manager: SkillManager,
    directory_name: str,
    *,
    name: str,
    description: str,
    body: str,
) -> None:
    """Write an unmanaged skill whose listed name may differ from its slug."""
    directory = manager.skills_dir / directory_name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metadata.json").unlink(missing_ok=True)
    skill_md = directory / "SKILL.md"
    previous_size = skill_md.stat().st_size if skill_md.is_file() else None
    while True:
        text = skill_markdown(name=name, description=description, body=body)
        # Change the byte size on every rewrite so the property test exercises
        # name resolution rather than coarse filesystem timestamp ticks.
        if previous_size is None or len(text.encode("utf-8")) != previous_size:
            break
        body += "x"
    skill_md.write_text(text, encoding="utf-8")


def write_broken_external_skill(
    manager: SkillManager, directory_name: str, marker: int
) -> None:
    directory = manager.skills_dir / directory_name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metadata.json").unlink(missing_ok=True)
    skill_md = directory / "SKILL.md"
    previous_size = skill_md.stat().st_size if skill_md.is_file() else None
    padding = f"bad-{marker}"
    while True:
        text = f"---\nname: broken-{marker}\n---\n\n{padding}\n"
        if previous_size is None or len(text.encode("utf-8")) != previous_size:
            break
        padding += "z"
    skill_md.write_text(text, encoding="utf-8")


# -- deterministic listed-name resolution regressions ----------------------


def test_get_skill_resolves_listed_frontmatter_name_from_different_slug(tmp_path):
    manager = SkillManager(tmp_path / "data")
    write_external_skill(
        manager,
        "folder-name",
        name="parsed-name",
        description="External.",
        body="Use this skill.",
    )

    assert manager.skill_names() == ["parsed-name"]
    assert [
        (item["name"], item["description"], Path(item["path"]).name)
        for item in manager.list_skills()
    ] == [("parsed-name", "External.", "folder-name")]

    skill = manager.get_skill("parsed-name")
    assert skill is not None
    assert skill["name"] == "parsed-name"
    assert skill["description"] == "External."
    assert Path(skill["path"]).name == "folder-name"
    assert "Use this skill." in skill["content"]

    # The old directory-slug lookup still works when it shadows nothing.
    alias = manager.get_skill("folder-name")
    assert alias is not None
    assert alias["name"] == "parsed-name"
    assert manager.get_skill("missing") is None
    assert manager.get_skill("../parsed-name") is None


def test_get_skill_prefers_listed_name_over_colliding_directory_slug(tmp_path):
    manager = SkillManager(tmp_path / "data")
    write_external_skill(
        manager,
        "shared",
        name="actual-other",
        description="Other.",
        body="Other body.",
    )
    write_external_skill(
        manager,
        "real-dir",
        name="shared",
        description="Target.",
        body="Target body.",
    )
    assert manager.skill_names() == ["actual-other", "shared"]

    target = manager.get_skill("shared")
    assert target is not None
    assert target["name"] == "shared"
    assert target["description"] == "Target."
    assert Path(target["path"]).name == "real-dir"

    other = manager.get_skill("actual-other")
    assert other is not None
    assert other["description"] == "Other."
    assert Path(other["path"]).name == "shared"

    # A slug that is not itself a listed name still resolves as an alias.
    alias = manager.get_skill("real-dir")
    assert alias is not None
    assert alias["name"] == "shared"


def test_get_skill_uses_valid_listed_entry_when_slug_directory_is_broken(tmp_path):
    manager = SkillManager(tmp_path / "data")
    write_external_skill(
        manager,
        "source",
        name="target",
        description="Valid.",
        body="Valid body.",
    )
    write_broken_external_skill(manager, "target", 1)

    assert [item["name"] for item in manager.list_skills()] == ["target"]
    skill = manager.get_skill("target")
    assert skill is not None
    assert skill["name"] == "target"
    assert skill["description"] == "Valid."
    assert Path(skill["path"]).name == "source"


def test_get_skill_follows_externally_renamed_installed_directory(tmp_path):
    manager = SkillManager(tmp_path / "data")
    source = tmp_path / "source.md"
    source.write_text(
        skill_markdown(name="demo-skill", description="Installed.", body="Body."),
        encoding="utf-8",
    )
    manager.install_markdown(source)
    assert manager.skill_names() == ["demo-skill"]  # Warm the per-slug cache.

    (manager.skills_dir / "demo-skill").rename(manager.skills_dir / "moved-dir")

    assert manager.skill_names() == ["demo-skill"]
    assert [
        (item["name"], Path(item["path"]).name) for item in manager.list_skills()
    ] == [("demo-skill", "moved-dir")]
    skill = manager.get_skill("demo-skill")
    assert skill is not None
    assert skill["name"] == "demo-skill"
    assert skill["description"] == "Installed."
    assert Path(skill["path"]).name == "moved-dir"

    alias = manager.get_skill("moved-dir")
    assert alias is not None
    assert alias["name"] == "demo-skill"


def test_get_skill_resolves_metadata_name_from_different_slug(tmp_path):
    manager = SkillManager(tmp_path / "data")
    source = tmp_path / "source.md"
    source.write_text(
        skill_markdown(name="demo-skill", description="Installed.", body="Body."),
        encoding="utf-8",
    )
    manager.install_markdown(source)  # invalidates the cache
    metadata_path = manager.skills_dir / "demo-skill" / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["name"] = "metadata-name"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

    assert manager.skill_names() == ["metadata-name"]
    skill = manager.get_skill("metadata-name")
    assert skill is not None
    assert skill["name"] == "metadata-name"
    assert skill["description"] == "Installed."
    assert Path(skill["path"]).name == "demo-skill"


# -- randomized listed-name/get_skill property -----------------------------


def assert_registry_consistent(
    manager: SkillManager,
    expected: dict[str, tuple[str, str]],
) -> None:
    listed = manager.list_skills()
    actual = sorted(
        (Path(item["path"]).name, item["name"], item["description"]) for item in listed
    )
    wanted = sorted(
        (directory_name, name, description)
        for directory_name, (name, description) in expected.items()
    )
    assert actual == wanted
    assert manager.skill_names() == sorted(item["name"] for item in listed)

    by_name: dict[str, list[dict[str, object]]] = {}
    for item in listed:
        by_name.setdefault(str(item["name"]), []).append(item)

    for name, entries in by_name.items():
        skill = manager.get_skill(name)
        assert skill is not None, f"listed skill {name!r} is not fetchable"
        assert skill["name"] == name
        assert any(
            item["path"] == skill["path"]
            and item["description"] == skill["description"]
            for item in entries
        ), f"get_skill({name!r}) returned an entry not present in list_skills()"

        # Repeated calls must resolve to the same directory/description even
        # when multiple directories expose the same listed name.
        again = manager.get_skill(name)
        assert again is not None
        assert (again["path"], again["description"]) == (
            skill["path"],
            skill["description"],
        )
        disk_md = Path(str(skill["path"])) / "SKILL.md"
        assert skill["content"] == disk_md.read_text(encoding="utf-8")


@pytest.mark.parametrize("seed", [0, 7, 20261223])
def test_random_name_slug_mismatches_keep_registry_get_symmetric(tmp_path, seed):
    rng = random.Random(seed)
    manager = SkillManager(tmp_path / f"data-{seed}")
    pool = [f"slug-{index}" for index in range(7)]
    # directory slug -> (listed name, description)
    expected: dict[str, tuple[str, str]] = {}
    counter = 0
    serial = 0

    def next_body() -> str:
        nonlocal serial
        serial += 1
        # Strictly grow the file so coarse timestamps cannot mask a rewrite.
        return "b" * (40 + serial * 13)

    def occupied(slug: str) -> bool:
        path = manager.skills_dir / slug
        return path.exists() or path.is_symlink()

    for step in range(60):
        operation = rng.choice(
            [
                "external",
                "external",
                "install",
                "uninstall",
                "break",
                "delete",
                "rename",
                "symlink",
            ]
        )
        if operation == "external":
            slug = rng.choice(pool)
            listed_name = rng.choice(pool)
            description = f"ext-{step}-{rng.randrange(1000)}"
            write_external_skill(
                manager,
                slug,
                name=listed_name,
                description=description,
                body=next_body(),
            )
            expected[slug] = (listed_name, description)
        elif operation == "install":
            name = rng.choice(pool)
            counter += 1
            description = f"inst-{step}-{counter}"
            source = tmp_path / f"src-{seed}-{counter}.md"
            source.write_text(
                skill_markdown(name=name, description=description, body=next_body()),
                encoding="utf-8",
            )
            manager.install_markdown(source)
            expected[name] = (name, description)
        elif operation == "uninstall":
            slug = rng.choice(pool)
            path = manager.skills_dir / slug
            should_remove = path.is_dir() and not path.is_symlink()
            assert manager.uninstall(slug) is should_remove
            expected.pop(slug, None)
        elif operation == "break":
            slug = rng.choice(pool)
            write_broken_external_skill(manager, slug, step)
            expected.pop(slug, None)
        elif operation == "delete":
            slug = rng.choice(pool)
            path = manager.skills_dir / slug
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
            expected.pop(slug, None)
        elif operation == "rename":
            sources = list(expected)
            if sources:
                src = rng.choice(sources)
                destinations = [
                    slug for slug in pool if slug not in expected and not occupied(slug)
                ]
                if destinations:
                    dst = rng.choice(destinations)
                    os.rename(manager.skills_dir / src, manager.skills_dir / dst)
                    expected[dst] = expected.pop(src)
        elif operation == "symlink":
            target = manager.skills_dir / rng.choice(pool)
            if not target.is_dir():
                target = tmp_path
            link = manager.skills_dir / f"link-{step}"
            link.symlink_to(target, target_is_directory=True)
            # Symlinked skill directories stay invisible even when they point
            # at a valid skill directory.
            assert f"link-{step}" not in manager.skill_names()

        assert_registry_consistent(manager, expected)
        assert manager.get_skill("not-a-skill") is None
        assert not [
            path.name
            for path in manager.skills_dir.iterdir()
            if path.name.startswith((".install-", ".trash-", ".backup-"))
        ]
