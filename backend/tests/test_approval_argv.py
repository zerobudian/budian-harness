"""只读白名单的参数级校验 + 应用数据目录隔离。

审计（2026-12-14）真实缺陷：白名单只按命令名判定，`uniq IN OUT`、`date -s`、
`rg --pre CMD`、`sort --compress-program` 这类能写文件或执行子命令的形式被自动放行，
`cat <data_dir>/secrets.json` 也在同一条通道里；而 `read_file` 接受任意绝对路径、
且不是敏感工具——真实 Key 可进入事件库、上下文和供应商请求。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.approval_rules import classify_shell
from budian_harness.tools.base import ToolContext
from budian_harness.tools.files import EditFileTool, ListDirTool, ReadFileTool, WriteFileTool
from budian_harness.tools.image import ReadImageTool
from budian_harness.tools.shell import (
    ShellManager,
    ShellStartTool,
    ShellTool,
    _secret_command,
)


@pytest.mark.parametrize(
    "command",
    [
        "uniq /home/u/.bashrc /home/u/.bashrc",   # 第二个位置参数是输出文件
        "date -s 20200101",                        # 改系统时钟
        "date 010100002020",                       # 位置参数同样改时钟
        "rg --pre 'sh -c id' x .",                 # --pre 执行任意命令
        "rg -sz foo .",                            # -z 含在合写参数里
        "sort --compress-program='sh -c id' f",    # 执行子进程
        "sort -o out.txt in.txt",                  # 写文件
        "git grep -O vim foo",                     # -O 打开分页器（执行命令）
        "git grep -Oless foo",                     # -O 粘连分页器名
        "git diff --ext-diff",                     # 外部 diff 程序
        "git cat-file --filters HEAD:README.md",   # 过滤器驱动
        "git log --textconv",                      # 文本转换驱动
        "git log --paginate",                      # 强制拉起分页器
        "cat /root/.budian-harness/secrets.json",  # 密钥
        "cat /root/.budian-harness/secrets[.]json",  # 方括号 glob 绕过字面匹配
        "xxd -r dump.hex out.bin",                  # 反转 xxd 到文件
        "xxd -R dump.hex",                          # -R 反转模式
        "xxd in.bin out.bin",                       # 第二个位置参数是输出文件
        "file -C -m magic",                         # 编译 magic 文件
        "printenv BUDIAN_DEEPSEEK_API_KEY",         # 环境转储
        "cat /proc/self/environ",                   # 伪文件系统环境
        "ls /sys/kernel",                           # 伪文件系统
        "cat /dev/null",                            # 伪文件系统
        "find . -exec rm {} ;",
        "ls; rm -rf /",
    ],
)
def test_shell_whitelist_rejects_writing_or_exec_arguments(command: str):
    assert classify_shell(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "rg -n 'foo' src",
        "git status",
        "date +%s",
        "date -d yesterday +%F",
        "sort -k1,1 in.txt",
        "uniq -f 2 in.txt",
        "find . -type f",  # 通配符本身就被语法门禁拦掉，这里只验证只读 find
        "cat README.md",
        "git cat-file -p HEAD",
        "xxd in.bin",
        "file README.md",
        "cat ./dev/notes.txt",  # 工作区内类似 /dev 的相对路径不应误伤
    ],
)
def test_shell_whitelist_still_allows_plain_reads(command: str):
    assert classify_shell(command) is not None


def _ctx(tmp_path: Path, data_dir: Path) -> ToolContext:
    return ToolContext(
        session_id="ses", run_id="run", workspace=tmp_path,
        store=None, data_dir=data_dir,
    )


def test_file_tools_refuse_the_app_data_dir(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    secret.write_text('{"deepseek": "sk-real"}', encoding="utf-8")
    ctx = _ctx(tmp_path / "ws", data_dir)
    (tmp_path / "ws").mkdir()

    read = asyncio.run(ReadFileTool().run({"path": str(secret)}, ctx))
    assert read.is_error and "数据目录" in read.content
    listed = asyncio.run(ListDirTool().run({"path": str(data_dir)}, ctx))
    assert listed.is_error and "数据目录" in listed.content
    written = asyncio.run(WriteFileTool().run({"path": str(data_dir / "x"), "content": "x"}, ctx))
    assert written.is_error
    edited = asyncio.run(EditFileTool().run(
        {"path": str(secret), "old_string": "sk-real", "new_string": "sk-stolen"}, ctx))
    assert edited.is_error
    # 文件本身没有被改
    assert secret.read_text(encoding="utf-8") == '{"deepseek": "sk-real"}'


def test_workspace_file_with_same_name_is_still_readable(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    project_secret = workspace / "secrets.json"
    project_secret.write_text('{"local": true}', encoding="utf-8")
    ctx = _ctx(workspace, data_dir)

    result = asyncio.run(ReadFileTool().run({"path": "secrets.json"}, ctx))
    assert not result.is_error
    assert "local" in result.content


def test_shell_refuses_app_secret_file(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    ctx = _ctx(tmp_path, data_dir)
    manager = ShellManager()
    tool = ShellTool(manager)

    blocked = asyncio.run(tool.run({"command": f"cat {data_dir}/secrets.json"}, ctx))
    assert blocked.is_error and "密钥" in blocked.content

    start = asyncio.run(ShellStartTool(manager).run(
        {"command": f"head -c 100 {data_dir}/secrets.json"}, ctx))
    assert start.is_error and "密钥" in start.content


def test_read_file_refuses_pseudo_filesystems(tmp_path):
    """README/环境变量注入的 Key 会出现在 /proc/self/environ，read_file 必须拒绝。"""
    from budian_harness.tools.files import ReadFileTool

    ctx = _ctx(tmp_path, tmp_path / ".budian-harness")
    for path in ("/proc/self/environ", "/proc/self/cmdline", "/sys/kernel/hostname", "/dev/null"):
        result = asyncio.run(ReadFileTool().run({"path": path}, ctx))
        assert result.is_error, path
        assert "伪文件系统" in result.content


@pytest.mark.asyncio
async def test_shell_subprocesses_do_not_inherit_app_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BUDIAN_DEEPSEEK_API_KEY", "not-a-real-key")
    monkeypatch.setenv("BUDIAN_API_TOKEN", "not-a-real-token")
    manager = ShellManager()
    command = (
        "printf '%s|%s|%s' "
        "\"${BUDIAN_DEEPSEEK_API_KEY-unset}\" "
        "\"${BUDIAN_API_TOKEN-unset}\" "
        "\"${PATH:+path}\""
    )
    try:
        foreground = await manager.run_foreground(command, cwd=tmp_path, timeout=5)
        assert foreground["output"] == "unset|unset|path"

        job = await manager.start_background(command, cwd=tmp_path, session_id="ses_env")
        deadline = asyncio.get_running_loop().time() + 3
        info = manager.read(job.id)
        while info["status"] == "running" and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.02)
            info = manager.read(job.id)
        assert info["status"] == "completed"
        assert info["output"] == "unset|unset|path"
    finally:
        await manager.shutdown()


def test_shell_secret_hard_block_normalizes_globs_and_quotes(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    commands = (
        f"cat {data_dir}/secrets.json",
        f"cat {data_dir}/secrets[.]json",
        f"cat {data_dir}/secret[s].json",
        f"cat {data_dir}/secrets'.'json",
        f"cat {data_dir}/secrets\\.json",
    )
    for command in commands:
        assert _secret_command(command, data_dir), command


def test_file_tools_read_uploads_and_tool_outputs_but_not_other_data(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    ctx = _ctx(workspace, data_dir)
    for name in ("uploads", "tool-outputs"):
        folder = data_dir / name
        folder.mkdir(parents=True)
        target = folder / "note.txt"
        target.write_text(f"content-{name}", encoding="utf-8")
        read = asyncio.run(ReadFileTool().run({"path": str(target)}, ctx))
        assert not read.is_error and f"content-{name}" in read.content
        listed = asyncio.run(ListDirTool().run({"path": str(folder)}, ctx))
        assert not listed.is_error and "note.txt" in listed.content
        written = asyncio.run(WriteFileTool().run(
            {"path": str(folder / "new.txt"), "content": "x"}, ctx))
        assert written.is_error

    secret = data_dir / "secrets.json"
    secret.write_text('{"test": "not-real"}', encoding="utf-8")
    read = asyncio.run(ReadFileTool().run({"path": str(secret)}, ctx))
    assert read.is_error and "数据目录" in read.content


def test_list_dir_does_not_follow_symlinked_directories(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    secret.write_text('{"test": "not-real"}', encoding="utf-8")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "leak").symlink_to(data_dir, target_is_directory=True)
    ctx = _ctx(workspace, data_dir)

    listed = asyncio.run(ListDirTool().run({"path": str(workspace), "depth": 3}, ctx))
    assert not listed.is_error
    assert "secrets.json" not in listed.content
    assert "符号链接" in listed.content


def test_read_image_refuses_pseudo_fs_and_data_secret(tmp_path):
    data_dir = tmp_path / ".budian-harness"
    data_dir.mkdir()
    secret = data_dir / "secrets.json"
    secret.write_text('{"test": "not-real"}', encoding="utf-8")
    ctx = _ctx(tmp_path / "ws", data_dir)
    (tmp_path / "ws").mkdir()

    pseudo = asyncio.run(ReadImageTool().run({"path": "/proc/self/environ"}, ctx))
    assert pseudo.is_error and "伪文件系统" in pseudo.content
    private = asyncio.run(ReadImageTool().run({"path": str(secret)}, ctx))
    assert private.is_error and "数据目录" in private.content
