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
from budian_harness.tools.shell import ShellManager, ShellStartTool, ShellTool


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
        "cat /root/.budian-harness/secrets.json",  # 密钥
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
