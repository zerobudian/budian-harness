from __future__ import annotations

import asyncio
import builtins
import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.skills import SkillError, SkillManager
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.skill import InstallSkillTool, ReadSkillTool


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


def mark_zip_entries_encrypted(path: Path) -> Path:
    """Set the encrypted bit in local and central headers without a password."""

    data = bytearray(path.read_bytes())
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = 0
        while True:
            position = data.find(signature, start)
            if position < 0:
                break
            flags = int.from_bytes(data[position + offset:position + offset + 2], "little") | 0x1
            data[position + offset:position + offset + 2] = flags.to_bytes(2, "little")
            start = position + 4
    path.write_bytes(data)
    return path


def test_markdown_install_list_get_and_uninstall(tmp_path):
    manager = SkillManager(tmp_path)
    source = write_skill(tmp_path / "SKILL.md")

    installed = manager.install_markdown(source)

    assert installed["name"] == "demo-skill"
    assert installed["description"] == "A demo skill."
    assert set(installed) == {"name", "description", "source", "sha256", "installed_at", "path"}
    install_dir = tmp_path / "skills" / "demo-skill"
    assert Path(installed["path"]) == install_dir
    assert (install_dir / "SKILL.md").read_bytes() == source.read_bytes()

    metadata = json.loads((install_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata == {
        "name": "demo-skill",
        "description": "A demo skill.",
        "source": str(source),
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "installed_at": installed["installed_at"],
    }

    assert manager.list_skills() == [{
        "name": "demo-skill",
        "description": "A demo skill.",
        "path": str(install_dir),
        "installed_at": installed["installed_at"],
    }]

    skill = manager.get_skill("demo-skill")
    assert skill is not None
    assert skill["name"] == "demo-skill"
    assert skill["description"] == "A demo skill."
    assert skill["path"] == str(install_dir)
    assert skill["sha256"] == metadata["sha256"]
    assert skill["content"] == source.read_text(encoding="utf-8")

    assert manager.uninstall("demo-skill") is True
    assert manager.list_skills() == []
    assert manager.get_skill("demo-skill") is None
    assert manager.uninstall("demo-skill") is False


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("---\ndescription: Missing a name.\n---\n\nBody.\n", "name"),
        ("---\nname: demo-skill\n---\n\nBody.\n", "description"),
        ('---\nname: ""\ndescription: Empty name.\n---\n\nBody.\n', "name"),
        ('---\nname: demo-skill\ndescription: "   "\n---\n\nBody.\n', "description"),
        ("---\nname: demo-skill\ndescription: Fine.\n---\n\n  \n\t\n", "body"),
        ("# Not a skill\n\nNo frontmatter.\n", "frontmatter"),
        ("---\nname: demo-skill\ndescription: Unclosed.\n\nBody.\n", "frontmatter"),
    ],
)
def test_markdown_rejects_invalid_frontmatter_and_empty_body(tmp_path, content, message):
    manager = SkillManager(tmp_path)
    source = tmp_path / "SKILL.md"
    source.write_text(content, encoding="utf-8")

    with pytest.raises(SkillError, match=message):
        manager.install_markdown(source)

    assert manager.list_skills() == []


@pytest.mark.parametrize(
    "name",
    ["Demo-Skill", "-demo", "demo_skill!", "demo/skill", "a" * 65],
)
def test_markdown_rejects_invalid_slug(tmp_path, name):
    manager = SkillManager(tmp_path)
    source = write_skill(tmp_path / "SKILL.md", name=name)

    with pytest.raises(SkillError, match="name must match"):
        manager.install_markdown(source)

    assert manager.list_skills() == []


def test_markdown_rejects_oversized_file(tmp_path):
    manager = SkillManager(tmp_path)
    source = tmp_path / "SKILL.md"
    source.write_bytes(skill_markdown().encode() + b"x" * 1_000_000)

    with pytest.raises(SkillError, match="limit"):
        manager.install_markdown(source)


def test_zip_install_from_top_level_directory(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "bundle.zip", {
        "bundle/SKILL.md": skill_markdown(name="zip-skill", description="Zip installed."),
        "bundle/references/guide.md": "reference body\n",
        "bundle/scripts/run.py": "print('ok')\n",
    })

    installed = manager.install_zip(archive)

    assert installed["name"] == "zip-skill"
    install_dir = tmp_path / "skills" / "zip-skill"
    assert Path(installed["path"]) == install_dir
    assert (install_dir / "SKILL.md").read_text(encoding="utf-8") == skill_markdown(
        name="zip-skill", description="Zip installed."
    )
    assert (install_dir / "references" / "guide.md").read_text(encoding="utf-8") == "reference body\n"
    assert (install_dir / "scripts" / "run.py").read_text(encoding="utf-8") == "print('ok')\n"
    assert not (install_dir / "bundle").exists()

    listed = manager.list_skills()
    assert [item["name"] for item in listed] == ["zip-skill"]
    assert manager.get_skill("zip-skill")["content"].startswith("---\nname: zip-skill")


def test_zip_install_with_root_skill_md(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "root.zip", {
        "SKILL.md": skill_markdown(name="root-skill"),
        "references/guide.md": "root reference\n",
    })

    manager.install_zip(archive)

    install_dir = tmp_path / "skills" / "root-skill"
    assert (install_dir / "SKILL.md").is_file()
    assert (install_dir / "references" / "guide.md").read_text(encoding="utf-8") == "root reference\n"


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "../evil-marker.txt",
        "/evil-marker.txt",
        "bundle/../../evil-marker.txt",
        "bundle\\..\\evil-marker.txt",
    ],
)
def test_zip_rejects_path_traversal(tmp_path, unsafe_name):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "traversal.zip", {
        "SKILL.md": skill_markdown(name="unsafe-skill"),
        unsafe_name: "owned\n",
    })

    with pytest.raises(SkillError, match="unsafe|absolute"):
        manager.install_zip(archive)

    assert manager.list_skills() == []
    assert not (tmp_path / "evil-marker.txt").exists()
    assert not (tmp_path.parent / "evil-marker.txt").exists()


def test_zip_without_skill_md_is_rejected(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "no-skill.zip", {
        "bundle/README.md": "not a skill\n",
        "bundle/references/guide.md": "guide\n",
    })

    with pytest.raises(SkillError, match="SKILL.md"):
        manager.install_zip(archive)

    assert manager.list_skills() == []


def test_zip_skill_md_nested_too_deep_is_rejected(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "deep.zip", {
        "bundle/docs/SKILL.md": skill_markdown(name="deep-skill"),
    })

    with pytest.raises(SkillError, match="SKILL.md"):
        manager.install_zip(archive)

    assert manager.list_skills() == []


def test_zip_rejects_symlink_entries(tmp_path):
    manager = SkillManager(tmp_path)
    link = zipfile.ZipInfo("bundle/link")
    link.create_system = 3
    link.external_attr = 0o120777 << 16
    archive = tmp_path / "symlink.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("bundle/SKILL.md", skill_markdown(name="link-skill"))
        output.writestr(link, "/etc/passwd")

    with pytest.raises(SkillError, match="symbolic link"):
        manager.install_zip(archive)

    assert manager.list_skills() == []


def test_zip_rejects_encrypted_entries(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(
        tmp_path / "encrypted.zip",
        {"SKILL.md": skill_markdown(name="locked-skill")},
    )
    mark_zip_entries_encrypted(archive)

    with pytest.raises(SkillError, match="encrypted"):
        manager.install_zip(archive)

    assert manager.list_skills() == []


def test_zip_rejects_too_many_files_and_oversized_entries(tmp_path):
    manager = SkillManager(tmp_path, max_files=2)
    too_many = write_zip(tmp_path / "many.zip", {
        "SKILL.md": skill_markdown(name="many-skill"),
        "a.txt": "a",
        "b.txt": "b",
    })
    with pytest.raises(SkillError, match="more than 2 files"):
        manager.install_zip(too_many)

    oversized = write_zip(tmp_path / "large.zip", {
        "SKILL.md": skill_markdown(name="large-skill"),
        "big.bin": b"x" * 1_000_001,
    })
    with pytest.raises(SkillError, match="limit"):
        manager.install_zip(oversized)

    assert manager.list_skills() == []


def test_zip_rejects_expanded_size_bomb(tmp_path):
    manager = SkillManager(tmp_path, max_zip_bytes=10_000)
    archive = write_zip(tmp_path / "bomb.zip", {
        "SKILL.md": skill_markdown(name="bomb-skill"),
        "zeros.bin": b"\0" * 10_001,
    })

    with pytest.raises(SkillError, match="expands beyond"):
        manager.install_zip(archive)

    assert manager.list_skills() == []


def test_same_name_install_replaces_previous_version(tmp_path):
    manager = SkillManager(tmp_path)
    archive = write_zip(tmp_path / "first.zip", {
        "bundle/SKILL.md": skill_markdown(
            name="demo-skill", description="First version.", body="First body."
        ),
        "bundle/old-only.txt": "stale\n",
    })
    manager.install_zip(archive)
    install_dir = tmp_path / "skills" / "demo-skill"
    assert (install_dir / "old-only.txt").exists()

    replacement = write_skill(
        tmp_path / "replacement.md",
        description="Second version.",
        body="Second body.",
    )
    installed = manager.install_markdown(replacement)

    assert installed["description"] == "Second version."
    assert not (install_dir / "old-only.txt").exists()
    skill = manager.get_skill("demo-skill")
    assert skill["description"] == "Second version."
    assert "Second body." in skill["content"]
    assert len(manager.list_skills()) == 1


def test_failed_overwrite_keeps_previous_version(tmp_path):
    manager = SkillManager(tmp_path)
    manager.install_markdown(write_skill(tmp_path / "SKILL.md", description="Good version."))
    before = manager.get_skill("demo-skill")

    broken = tmp_path / "broken.md"
    broken.write_text("---\nname: demo-skill\n---\n\nBody.\n", encoding="utf-8")
    with pytest.raises(SkillError, match="description"):
        manager.install_markdown(broken)

    after = manager.get_skill("demo-skill")
    assert after == before
    assert len(manager.list_skills()) == 1


def test_install_dispatches_by_suffix_and_rejects_others(tmp_path):
    manager = SkillManager(tmp_path)
    markdown = write_skill(tmp_path / "SKILL.md")
    assert manager.install(markdown)["name"] == "demo-skill"

    archive = write_zip(tmp_path / "other.zip", {"SKILL.md": skill_markdown(name="other-skill")})
    assert manager.install(archive)["name"] == "other-skill"

    with pytest.raises(SkillError, match="expected a .md or .zip"):
        manager.install(write_skill(tmp_path / "skill.txt"))


def test_get_and_uninstall_reject_unsafe_names(tmp_path):
    manager = SkillManager(tmp_path)
    assert manager.get_skill("../demo-skill") is None
    assert manager.get_skill("Demo-Skill") is None
    assert manager.uninstall("../demo-skill") is False


@pytest.fixture
def skill_tool_context(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    manager = SkillManager(tmp_path / "data")
    return ToolContext(
        session_id="session", run_id="run", workspace=workspace, store=None,
        runtime=SimpleNamespace(skill_manager=manager),
    )


async def test_install_skill_tool_installs_local_markdown_and_read_skill_can_load_it(skill_tool_context):
    ctx = skill_tool_context
    source = write_skill(ctx.workspace / "SKILL.md")

    result = await InstallSkillTool().run({"path": source.name}, ctx)

    assert not result.is_error
    assert result.data["skill"]["name"] == "demo-skill"
    assert Path(result.data["skill"]["source"]) == source.resolve()
    read = await ReadSkillTool().run({"name": "demo-skill"}, ctx)
    assert not read.is_error
    assert source.read_text(encoding="utf-8") in read.content


async def test_install_skill_tool_installs_zip_without_running_scripts(skill_tool_context):
    ctx = skill_tool_context
    marker = ctx.workspace / "executed"
    script = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
    archive = write_zip(ctx.workspace / "bundle.zip", {
        "SKILL.md": skill_markdown(name="zip-skill"),
        "scripts/run.py": script,
    })

    result = await InstallSkillTool().run({"path": str(archive)}, ctx)

    assert not result.is_error
    installed_script = Path(result.data["skill"]["path"]) / "scripts" / "run.py"
    assert installed_script.read_text(encoding="utf-8") == script
    assert not marker.exists()


async def test_install_skill_tool_rejects_paths_outside_workspace(skill_tool_context):
    ctx = skill_tool_context
    neighbor = ctx.workspace.with_name("workspace-neighbor")
    neighbor.mkdir()
    outside = write_skill(neighbor / "SKILL.md")
    (ctx.workspace / "linked.md").symlink_to(outside)
    (ctx.workspace / "linked-dir").symlink_to(neighbor, target_is_directory=True)

    for path in ("../workspace-neighbor/SKILL.md", str(outside), "linked.md", "linked-dir/SKILL.md"):
        result = await InstallSkillTool().run({"path": path}, ctx)
        assert result.is_error
        assert "必须位于当前工作区内" in result.content
    assert ctx.runtime.skill_manager.list_skills() == []


@pytest.mark.parametrize("path", ["https://example.test/skill.zip", "git+https://example.test/skill.zip",
                                  "file:///workspace/skill.md", "//server/share/skill.zip"])
async def test_install_skill_tool_rejects_urls_and_network_paths(skill_tool_context, path):
    ctx = skill_tool_context
    result = await InstallSkillTool().run({"path": path}, ctx)
    assert result.is_error
    assert "不接受 URL 或网络路径" in result.content
    assert ctx.runtime.skill_manager.list_skills() == []


async def test_install_skill_tool_preserves_skill_manager_validation(skill_tool_context):
    ctx = skill_tool_context
    archive = write_zip(ctx.workspace / "bundle.zip", {
        "SKILL.md": skill_markdown(),
        "../escaped.txt": "not installed",
    })

    result = await InstallSkillTool().run({"path": archive.name}, ctx)

    assert result.is_error
    assert "unsafe path" in result.content
    assert ctx.runtime.skill_manager.list_skills() == []


class _InstallSkillProvider:
    name = "test-install-skill"

    def __init__(self):
        self.tool_names: set[str] = set()

    async def stream(self, request: ChatRequest):
        # 末尾合成的 <context-reminder> 不是对话内容；按它之前的真实尾部判断轮次。
        tail = next(
            (
                m for m in reversed(request.messages)
                if not (
                    m.role == "user"
                    and isinstance(m.content, str)
                    and "<context-reminder>" in m.content
                )
            ),
            None,
        )
        if tail is not None and tail.role == "tool":
            yield Chunk(type="text", text="Done.")
        else:
            self.tool_names = {spec["function"]["name"] for spec in request.tools or []}
            # Simulate an attempted call even if the tool is not advertised.
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_install",
                "type": "function",
                "function": {
                    "name": "install_skill",
                    "arguments": json.dumps({"path": "SKILL.md"}),
                },
            })
        yield Chunk(type="done")


@pytest.mark.parametrize(("mode", "agent_permission", "decision", "installed"), [
    ("approval", None, "deny", False),
    ("approval", None, "allow", True),
    ("full", None, None, True),
    ("full", "read-only", None, False),
])
async def test_install_skill_tool_obeys_runtime_permissions(
    skill_tool_context, mode, agent_permission, decision, installed,
):
    ctx = skill_tool_context
    manager = ctx.runtime.skill_manager
    write_skill(ctx.workspace / "SKILL.md")
    store = EventStore(manager.data_dir / "test.sqlite3")
    provider = _InstallSkillProvider()
    settings = Settings(data_dir=manager.data_dir, provider="mock", goal_auto_continue=False)
    runtime = Runtime(store, provider, settings, skill_manager=manager)
    parent = store.create_session(workspace=str(ctx.workspace), mode=mode)
    session = store.create_session(
        workspace=str(ctx.workspace), mode=mode, parent_session_id=parent["id"],
        agent_permission=agent_permission, agent_name="worker",
    ) if agent_permission else parent
    session_id = session["id"]
    events = runtime.bus.subscribe(session_id)

    async def wait_for_result():
        while True:
            event = await events.get()
            if event["type"] == "approval.requested":
                assert decision is not None
                assert event["data"]["tool"] == "install_skill"
                assert manager.list_skills() == []
                assert runtime.permissions.resolve(event["data"]["approval_id"], decision)
            if event["type"] == "tool.result":
                return event["data"]
            if event["type"] == "run.failed":
                pytest.fail(str(event["data"]))

    try:
        await runtime.start_run(session_id, text="Install the local skill.")
        result = await asyncio.wait_for(wait_for_result(), timeout=3)
        persisted = store.all_events(session_id)
        assert any(event["type"] == "approval.requested" for event in persisted) == (decision is not None)
        call = next(event["data"] for event in persisted if event["type"] == "tool.call")
        assert call["sensitive"]
        assert ("install_skill" in provider.tool_names) == (agent_permission != "read-only")
        assert "read_skill" in provider.tool_names
        assert result["is_error"] == (not installed)
        if agent_permission == "read-only":
            assert "权限不允许" in result["content"]
        assert (manager.get_skill("demo-skill") is not None) == installed
    finally:
        runtime.bus.unsubscribe(session_id, events)
        await runtime.shutdown()


# -- listing cache: visibility + no redundant file I/O ---------------------


def test_list_skills_sees_install_and_uninstall_immediately(tmp_path):
    manager = SkillManager(tmp_path)
    assert manager.list_skills() == []  # warm the empty listing

    manager.install_markdown(write_skill(tmp_path / "one.md", name="skill-one"))
    assert [skill["name"] for skill in manager.list_skills()] == ["skill-one"]

    assert manager.uninstall("skill-one") is True
    assert manager.list_skills() == []


def test_list_skills_sees_external_add_edit_and_delete(tmp_path):
    manager = SkillManager(tmp_path)
    manager.list_skills()  # warm an empty listing

    skill_dir = tmp_path / "skills" / "hand-written"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(
        skill_markdown(name="hand-written", description="Before."), encoding="utf-8"
    )
    assert [(item["name"], item["description"]) for item in manager.list_skills()] == [
        ("hand-written", "Before."),
    ]

    # Edit in place behind the manager's back: the next call must re-read it.
    skill_md.write_text(
        skill_markdown(name="hand-written", description="After.", body="Changed body."),
        encoding="utf-8",
    )
    assert [item["description"] for item in manager.list_skills()] == ["After."]
    assert "Changed body." in manager.get_skill("hand-written")["content"]

    shutil.rmtree(skill_dir)
    assert manager.list_skills() == []


def test_edited_skill_becomes_invisible_and_recovers(tmp_path):
    manager = SkillManager(tmp_path)
    skill_dir = tmp_path / "skills" / "hand-written"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(skill_markdown(name="hand-written"), encoding="utf-8")
    assert len(manager.list_skills()) == 1

    # Break the frontmatter: a cached "valid" parse must not survive.
    skill_md.write_text("---\nname: hand-written\n---\n\nBody.\n", encoding="utf-8")
    assert manager.list_skills() == []
    assert manager.get_skill("hand-written") is None

    skill_md.write_text(
        skill_markdown(name="hand-written", description="Back.", body="Recovered."),
        encoding="utf-8",
    )
    assert len(manager.list_skills()) == 1
    assert "Recovered." in manager.get_skill("hand-written")["content"]


def test_unchanged_skills_are_not_opened_again(tmp_path, monkeypatch):
    manager = SkillManager(tmp_path)
    for index in range(20):
        manager.install_markdown(write_skill(
            tmp_path / f"seed-{index}.md",
            name=f"skill-{index:02d}",
            description=f"Skill {index}.",
        ))
    assert len(manager.list_skills()) == 20  # warm the cache

    opened: list[object] = []
    real_open = io.open

    def counting_open(file, *args, **kwargs):
        opened.append(file)
        return real_open(file, *args, **kwargs)

    # pathlib.Path.open() resolves io.open at call time; some paths use the
    # builtins binding directly, so patch both.
    monkeypatch.setattr(io, "open", counting_open)
    monkeypatch.setattr(builtins, "open", counting_open)

    # Positive control: the counter must observe an ordinary file write.
    (tmp_path / "probe.txt").write_text("probe", encoding="utf-8")
    assert opened, "the open() counter is not wired up"
    opened.clear()

    assert len(manager.list_skills()) == 20
    assert opened == []

    # get_skill() on an already-listed skill is a stat-only cache hit too.
    assert manager.get_skill("skill-00")["name"] == "skill-00"
    assert opened == []
