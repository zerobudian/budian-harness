from __future__ import annotations

from pathlib import Path

from budian_harness.skills import SkillManager
from budian_harness.tools.mentions import MAX_CONTENT_BYTES, resolve_mentions


def test_resolve_file_mentions_with_relative_paths(tmp_path: Path):
    (tmp_path / "notes.md").write_text("# 笔记\n内容", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "plan.md").write_text("计划正文", encoding="utf-8")

    text = "请参考 @notes.md 和 @./docs/plan.md。"
    result = resolve_mentions(text, tmp_path)

    assert result["text"] == text
    assert result["unresolved"] == []
    assert [item["name"] for item in result["mentions"]] == ["notes.md", "./docs/plan.md"]

    notes, plan = result["mentions"]
    assert notes["kind"] == "file"
    assert notes["path"] == str((tmp_path / "notes.md").resolve())
    # 产品口径：@引用文件只传路径，不把正文注入提示或事件。
    assert "content" not in notes

    assert plan["kind"] == "file"
    assert plan["path"] == str((docs / "plan.md").resolve())
    assert "content" not in plan


def test_resolve_skill_mentions(tmp_path: Path):
    data_dir = tmp_path / "data"
    manager = SkillManager(data_dir)
    source = tmp_path / "upload.md"
    source.write_text(
        "---\nname: demo-skill\ndescription: 演示技能\n---\n技能正文\n",
        encoding="utf-8",
    )
    manager.install_markdown(source)

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    result = resolve_mentions("使用 @demo-skill 完成任务", workspace, manager)

    assert result["unresolved"] == []
    assert len(result["mentions"]) == 1
    skill = result["mentions"][0]
    assert skill["kind"] == "skill"
    assert skill["name"] == "demo-skill"
    assert skill["path"].endswith("SKILL.md")
    assert "name: demo-skill" in skill["content"]
    assert "技能正文" in skill["content"]


def test_file_wins_over_skill_with_same_name(tmp_path: Path):
    data_dir = tmp_path / "data"
    manager = SkillManager(data_dir)
    source = tmp_path / "upload.md"
    source.write_text(
        "---\nname: shared\ndescription: 同名技能\n---\n技能正文\n",
        encoding="utf-8",
    )
    manager.install_markdown(source)

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "shared").write_text("文件正文", encoding="utf-8")

    result = resolve_mentions("@shared", workspace, manager)
    assert [item["kind"] for item in result["mentions"]] == ["file"]
    assert result["mentions"][0]["path"] == str((workspace / "shared").resolve())
    assert "content" not in result["mentions"][0]


def test_unknown_and_escaping_tokens_are_unresolved(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (tmp_path / "outside.txt").write_text("不应读取", encoding="utf-8")

    result = resolve_mentions("看 @missing.md 和 @../outside.txt", workspace)

    assert result["mentions"] == []
    assert result["unresolved"] == ["missing.md", "../outside.txt"]


def test_large_file_resolves_as_reference_without_reading(tmp_path: Path, monkeypatch):
    (tmp_path / "big.log").write_bytes(b"a" * (MAX_CONTENT_BYTES + 4096))

    def forbidden_read(self, *args, **kwargs):
        raise AssertionError(f"文件引用解析不应读取正文: {self}")

    monkeypatch.setattr(Path, "read_bytes", forbidden_read)
    monkeypatch.setattr(Path, "read_text", forbidden_read)
    result = resolve_mentions("@big.log", tmp_path)

    assert len(result["mentions"]) == 1
    assert result["mentions"][0]["path"] == str((tmp_path / "big.log").resolve())
    assert "content" not in result["mentions"][0]


def test_duplicate_and_email_like_tokens(tmp_path: Path):
    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    text = "@a.txt 和 @a.txt，以及 foo@bar.com"

    result = resolve_mentions(text, tmp_path)

    assert [item["name"] for item in result["mentions"]] == ["a.txt"]
    assert result["unresolved"] == []
    assert result["text"] == text


def test_resolve_mentions_leaves_input_untouched(tmp_path: Path):
    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    text = "前 @a.txt 后"
    snapshot = text

    resolve_mentions(text, tmp_path)

    assert text == snapshot
