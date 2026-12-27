"""Course-provided terminal sandbox.

``run_terminal(cmd)`` runs one shell command written by the model and returns
a ``TerminalResult``. It applies four layers. Each is listed with what it
stops and what it does not.

1. Allowlist check (``check_command``). The command is split into simple
   commands at unquoted ``|``, ``&``, ``;``, parentheses and newlines. Each
   one must start with a name in ``ALLOWED_PROGRAMS`` or ``SHELL_BUILTINS``.
   Rejected: a program given as a path (``/bin/rm``, ``./x.py``), a variable
   assignment (``X=1 cmd``), command substitution (``$(...)``, backticks),
   ``$'...'`` strings and here-documents (``<<``). A rejected command is
   never started.
   Not covered: the arguments. ``python3``, ``awk`` (``system()``),
   ``find -exec`` and ``xargs`` can start other programs or open any path,
   and a redirection such as ``> ~/notes.txt`` passes the check.

2. Restricted environment. The command runs under bash in the workspace,
   with none of your process's environment variables (so no API keys) and
   with PATH set to one directory that holds only links to the allowed
   programs. ``python3`` is the base interpreter, without the project's
   packages.
   Not covered: a program started by its absolute path.

3. Timeout and output cap. The command runs in its own process group. When
   the timeout expires, or the command exits, every process still in the
   group is killed. Up to ``MAX_OUTPUT_BYTES`` of stdout and of stderr are
   kept; shorter output is returned in full.
   Not covered: a process that leaves the group (``os.setsid()``); memory,
   CPU and disk use.

4. Operating-system jail, if one is available (``jail()`` says which). Only
   this layer also constrains ``python3`` and absolute paths.
   * macOS, ``sandbox-exec``: no network; no writes outside the workspace; no
     reads of your home directory or this repository (so not of ``.env``),
     except the workspace and the Python installation. Other files on the
     machine stay readable.
   * Linux, ``bwrap`` (bubblewrap), if installed and permitted: the same
     rules, and the command cannot see other processes.
   * Otherwise "none": layers 1 to 3 still apply, but a command that runs
     ``python3`` can use the network and read or write any file you can.

The workspace holds the corpus: ``docs/`` is a copy, and ``emails.jsonl`` is
a copy-on-write clone where the file system supports one (macOS APFS; Linux
btrfs and XFS). Elsewhere it is a symlink to the real archive, which is then
made read-only.

On Windows (without WSL), layers 1 to 3 apply with these differences, and
there is no layer 4: ``jail()`` is "none", so a command that runs
``python3`` can use the network and read or write any file you can.
* The shell is the ``bash.exe`` of Git for Windows, and the allowed
  programs are the ones in its ``usr/bin``. If Git for Windows is not
  installed, every command is rejected with a message that says so.
* The PATH directory holds one small script per allowed program instead of
  a link (a plain Windows user cannot create symlinks).
* The command runs in a job object, which is what is killed at the timeout.
* Windows line endings (``\\r\\n``) in the output are turned into ``\\n``.
* ``emails.jsonl`` is a hard link to the real archive, which is made
  read-only until this process exits (a copy, if the link cannot be made).
The details are in ``sandbox_windows.py``.
"""

from __future__ import annotations

import atexit
import functools
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from cs329z_hw1 import data, sandbox_windows

# 白名单
ALLOWED_PROGRAMS = (
    "python3", "python", "cat", "head", "tail", "grep", "wc", "sort", "uniq", "cut",
    "sed", "awk", "tr", "ls", "find", "jq", "diff", "comm", "paste", "join", "nl",
    "tee", "xargs", "basename", "dirname", "date", "seq", "mkdir",
)  # fmt: skip
# shell自己执行的命令，能单独运行，算程序名，检查时放行
SHELL_BUILTINS = ("cd", "echo", "printf", "pwd", "read", "test", "[", "true", "false")
# 输出上限
MAX_OUTPUT_BYTES = 4_000_000  # per stream
# 组织命令的语法词，不能单独运行，不算程序名，检查时会跳过接着向后查找
_KEYWORDS = {"if", "then", "elif", "else", "fi", "while", "until", "do", "done", "!", "{", "}"}
# 系统路径
_WINDOWS = sys.platform == "win32"
if _WINDOWS:  # the programs and the shell come from Git for Windows; None if it is not installed
    _SYSTEM_PATH = str(sandbox_windows.git_usr_bin() or "")
    _SHELL = os.path.join(_SYSTEM_PATH, "bash.exe") if _SYSTEM_PATH else None
else:
    # 去哪些目录找白名单程序的真实位置
    _SYSTEM_PATH = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
    # 用哪个 shell 运行命令
    _SHELL = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"


# run_terminal 的返回值。四种情况：
#   成功：exit_code=0
#   运行了但失败：exit_code 非 0，原因通常在 stderr 里
#   超时：timed_out=True，exit_code=None，超时前的输出会保留
#   被拒绝：rejected=True，exit_code=None，命令根本没启动
# 注意：0 和 None 都算假，判断成功要写 exit_code == 0
@dataclass
class TerminalResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None  # None if the command was rejected or timed out，成功时是0，运行了但失败非零
    timed_out: bool = False
    rejected: bool = False  # True if the allowlist check refused the command, or there is no shell
    reason: str = ""  # why it was rejected or killed; "" otherwise


# 第一层防护 1/3：切分。把整条命令在没加引号的 | & ; ( ) 和换行处切成小段。
# 例：cat a.txt | grep "x|y"; rm b  ->  ['cat a.txt ', '  grep "x|y"', '  rm b']
# 做法：逐字符扫描，用 quote 记住现在是否在引号里。各个分支的先后顺序很重要。
# 遇到不支持的写法就 raise ValueError，由 check_command 转成拒绝原因。
def _simple_commands(cmd: str) -> list[str]:
    """Split ``cmd`` at unquoted | & ; ( ) and newlines, dropping comments."""
    # parts：切好的段；cur：正在积累的这一段；quote：在哪种引号里（"" 表示不在）；i：读到第几个字符
    parts, cur, quote, i = [], [], "", 0
    while i < len(cmd):
        c = cmd[i]
        # 单引号里全是普通文字，只等下一个 ' 来结束
        if quote == "'":  # inside single quotes nothing is special
            quote = "" if c == "'" else quote
        # 反斜杠和它后面的字符一起取走，所以 \| 不会被当成管道
        elif c == "\\":  # keep the backslash and the character it escapes together
            c = cmd[i : i + 2]
        # 命令替换：拒绝。要放在双引号判断之前，因为双引号里的 $(...) 仍会执行
        elif c == "`" or cmd.startswith(("$(", "$'"), i):
            raise ValueError("command substitution ($(...) or backticks) and $'...' are not supported")
        # 双引号里的其他字符是普通文字，等下一个 " 来结束
        elif quote == '"':
            quote = "" if c == '"' else quote
        # 遇到引号：记住进入了哪种引号
        elif c in "'\"":
            quote = c
        # here-document：拒绝
        elif cmd.startswith("<<", i):
            raise ValueError("here-documents (<<) are not supported; use python3 -c '...' instead")
        # 注释：直接跳到行尾，不放进 cur
        elif c == "#" and (i == 0 or cmd[i - 1] in " \t\n;|&()"):  # comment: skip to end of line
            i = cmd.find("\n", i) if "\n" in cmd[i:] else len(cmd)
            continue
        # 分隔符：把 cur 存进 parts，开始新的一段。2>&1 和 &> 里的 & 属于重定向，不切
        elif c in "|;()\n" or (c == "&" and cmd[i - 1 : i] not in ("<", ">") and cmd[i + 1 : i + 2] != ">"):
            parts.append("".join(cur))  # "&" in 2>&1 and &> is a redirection, not a separator
            cur, c = [], " "
        # 把字符加进当前这一段
        cur.append(c)
        i += len(c)
    # 扫描完还在引号里，说明引号没配对
    if quote:
        raise ValueError("unbalanced quote")
    # 别忘了最后一段
    return parts + ["".join(cur)]


# 第一层防护 2/3：提取。从一小段命令里找出程序名，没有就返回 None。
# 例：'2>err.txt cat a' -> 'cat'；'then rm x' -> 'rm'；'> out.txt' -> None
# 局限：找到程序名就返回，不看后面的参数，所以 'xargs rm' 只返回 'xargs'。
def _program(simple_command: str) -> str | None:
    """The word the shell would run as the program, or None if there is none."""
    # 按 shell 的规则切成单词，并去掉引号：'"rm" x' -> ['rm', 'x']
    words = shlex.split(simple_command)
    while words:
        # 取出最左边的单词
        word = words.pop(0)
        if word == "for":  # "for x in a b c": the remaining words are not commands
            return None
        # 以 >、<、2>、&> 等开头的是重定向，不是程序，跳过
        if re.match(r"\d*[<>]|&>", word):  # a redirection
            # 符号和文件名分开写（"> out.txt"）时，文件名也要跳过
            if word[-1] in "<>&":  # operator and target are separate words
                words = words[1:]
        # 不是语法词，那就是程序名；是语法词（then、do 等）就继续往后找
        elif word not in _KEYWORDS:
            return word
    return None


# 第一层防护 3/3：判断。合格返回 ""，不合格返回拒绝原因（注意："假"的值代表通过）。
# 只要有一段不合格，整条命令都不会启动。
def check_command(cmd: str) -> str:
    """Return "" if ``cmd`` passes the allowlist check, else the reason it does not."""
    allowed = ALLOWED_PROGRAMS + SHELL_BUILTINS
    try:
        # 先切分，再对每一段提取程序名
        programs = [_program(part) for part in _simple_commands(cmd)]
    # 切分时遇到了不支持的写法，或引号没配对
    except ValueError as e:
        return f"Command rejected: {e}."
    # 每个程序名都要在白名单里；None（没有程序的段）跳过
    for program in programs:
        if program is not None and program not in allowed:
            return f"Command rejected: {program!r} is not an allowed program. Allowed: {', '.join(allowed)}."
    if not any(programs):#如果列表里一个真值都没有
        return "Command rejected: it contains no program to run."
    # 最后返回空字符串表示 经过两道检查之后没有发现不合规，所以没有拒绝原因
    return ""


# 临时目录的结构（Python 退出时整个删除）：
# cs329z_hw1_sandbox_xxxx/      ← _state_dir
# ├─ bin/                       ← _bin_dir，用作 PATH
# │   ├─ cat  -> 真正的 cat
# │   └─ grep -> 真正的 grep
# └─ workspace/                 ← default_workspace，默认工作目录
@functools.cache # 会记住第一次的返回值，之后再调用就直接返回它。没有它，每次调用都会新建一个目录，路径就对不上了。
def _state_dir() -> Path: # 创建临时目录
    """A temporary directory for this process, removed when the process exits."""
    path = Path(tempfile.mkdtemp(prefix="cs329z_hw1_sandbox_")).resolve() # 建一个名字不重复的临时目录，.resolve()转成真实的绝对路径
    atexit.register(_remove_tree, path) # 登记一件事：Python 退出时再运行 _remove_tree(path)
    return path


def _remove_tree(path: Path) -> None:
    if _WINDOWS:  # a read-only file (the archive's hard link) cannot be deleted as it is
        for file in path.rglob("*"):
            file.chmod(0o666)
    shutil.rmtree(path, ignore_errors=True) # 删除整个树，删不掉也不报错

# 第二层防护：建一个只放白名单程序的 bin/ 文件夹，返回它的路径，给沙箱当 PATH 用。
# 做法：对 ALLOWED_PROGRAMS 里的每个程序，找到它的真实位置（如 /bin/cat），
#       在 bin/ 里建一个指向它的链接；机器上没装的就跳过。
# python3 / python 指向基础解释器，不是 .venv 里的，所以用不到项目装的包。
# 效果：沙箱里按名字找不到 rm、curl 等不在白名单里的程序。
# 局限：写绝对路径（如 /bin/rm）不查 PATH，这里拦不住，要靠第四层。
# @functools.cache：只在第一次调用时创建，之后直接返回同一个路径。
@functools.cache
def _bin_dir() -> Path:
    """The directory used as PATH: one symlink per allowed program found on this
    machine (on Windows, a script that runs the program)."""
    bin_dir = _state_dir() / "bin" # 在_state_dir()新建的文件夹下面再新建bin文件夹
    bin_dir.mkdir() #创建文件夹
    python = os.path.realpath(getattr(sys, "_base_executable", "") or sys.executable) # 基础 Python 解释器的真实路径（不是 .venv 里的）
    for name in ALLOWED_PROGRAMS:
        target = python if name.startswith("python") else shutil.which(name, path=_SYSTEM_PATH)
        if target and _WINDOWS: # WINDOWS相关不管
            sandbox_windows.write_shim(bin_dir / name, target)
        elif target: # 当前这个 name 对应的程序存在
            (bin_dir / name).symlink_to(target)
    return bin_dir


# 准备模型干活的文件夹：建好文件夹，放入邮件和文档，返回它的路径。
# 传了 path 就用它，没传就新建一个临时文件夹。
# 放进去的一般是副本，模型改坏了也不影响原文件。
# 对同一个 path 可以反复调用：已有的文件不会被清掉，之前写的 note.txt 还在。
def make_workspace(path: str | Path | None = None) -> Path:
    """Create the directory ``path`` (a new temporary directory if None), put
    the corpus in it as ``emails.jsonl`` and ``docs/`` unless they are already
    there, and return it. ``emails.jsonl`` is left out if the archive has not
    been downloaded."""
    ws = Path(path).resolve() if path is not None else Path(tempfile.mkdtemp(prefix="cs329z_hw1_ws_"))
    # parents=True：上级文件夹不存在也一起建；exist_ok=True：已经存在也不报错
    ws.mkdir(parents=True, exist_ok=True)
    emails, docs = ws / "emails.jsonl", ws / "docs"
    # 原邮件文件存在，而且工作目录里还没有，才放进去
    if data.EMAILS_PATH.exists() and not os.path.lexists(emails):
        # Windows 相关，不管
        if _WINDOWS:  # no clone: a hard link to the real file, made read-only; else a copy
            try:
                os.link(data.EMAILS_PATH, emails)
            except OSError:
                shutil.copyfile(data.EMAILS_PATH, emails)
            else:
                _read_only_until_exit(data.EMAILS_PATH)
        else:
            # macOS 用 cp -c 克隆：几乎不花时间和空间，之后的修改互不影响
            clone = ["cp", "-c"] if sys.platform == "darwin" else ["cp", "--reflink=always"]
            # 克隆失败时的备用方案：改成链接，并把原文件设为只读
            if subprocess.run([*clone, data.EMAILS_PATH, emails], capture_output=True).returncode != 0:
                emails.unlink(missing_ok=True)  # no clone: link to the real file, made read-only
                os.chmod(data.EMAILS_PATH, 0o444)
                emails.symlink_to(data.EMAILS_PATH.resolve())
    # 文档也一样：还没有才复制
    if data.DOCS_DIR.is_dir() and not docs.exists():
        shutil.copytree(data.DOCS_DIR, docs)
    return ws


# 只有 Windows 会用到，可以跳过。
@functools.cache
def _read_only_until_exit(path: Path) -> None:
    """Make ``path`` read-only, and writable again when this process exits
    (so that ``data/download.py`` can replace the archive)."""
    os.chmod(path, 0o444)
    atexit.register(lambda: path.exists() and os.chmod(path, 0o666))


# 没指定 workspace 时用的默认工作目录，在 _state_dir 里，Python 退出时删除。
def default_workspace() -> Path:
    """The workspace ``run_terminal`` uses when it is not given one: a
    temporary directory created for this process and removed when it exits."""
    return make_workspace(_state_dir() / "workspace")


# 第四层防护：生成启动系统隔离的命令前缀，没有可用的隔离就返回 []。
# 这是唯一能管住 python3 和绝对路径的一层。看懂规则就行，不用细究语法。
def _jail_argv(workspace: Path) -> list[str]:
    """The command prefix that starts the OS jail for ``workspace`` ([] if there is none)."""
    # 把要用到的路径都转成真实的绝对路径
    ws, home, repo, py, bin_dir, emails = (
        str(Path(p).resolve())
        for p in (workspace, Path.home(), data.REPO_ROOT, sys.base_prefix, _bin_dir(), data.EMAILS_PATH)
    )
    if sys.platform == "darwin" and os.path.exists("/usr/bin/sandbox-exec"):
        q = json.dumps  # quotes a path for the profile
        # 规则：禁止联网；只能写工作目录（和 /dev/null 等）；
        # 不能读主目录和本仓库，但工作目录、Python 安装目录和邮件文件除外
        profile = (
            "(version 1)(allow default)(deny network*)"
            f'(deny file-write*)(allow file-write* (subpath {q(ws)}) (subpath "/dev/fd")'
            '(literal "/dev/null") (literal "/dev/stdout") (literal "/dev/stderr"))'
            f"(deny file-read* (subpath {q(home)}) (subpath {q(repo)}))"
            f"(allow file-read* (subpath {q(ws)}) (subpath {q(py)}) (literal {q(emails)}))"
        )
        return ["/usr/bin/sandbox-exec", "-p", profile]
    # Linux 用 bwrap，规则相同
    if sys.platform == "linux" and shutil.which("bwrap"):
        return [
            shutil.which("bwrap"), "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", home, "--tmpfs", repo, "--ro-bind", py, py, "--ro-bind", bin_dir, bin_dir,
            "--ro-bind-try", emails, emails, "--bind", ws, ws,
            "--unshare-net", "--unshare-pid", "--die-with-parent",
        ]  # fmt: skip
    return []


# 返回正在用的隔离："sandbox-exec"（macOS）、"bwrap"（Linux）或 "none"。
# 先用它试跑一条 true，成功才算可用；@functools.cache 让它只试一次。
@functools.cache
def jail() -> str:
    """Which OS jail is in use: "sandbox-exec", "bwrap" or "none". The jail
    is tried once on a trivial command. If that fails (for example because
    this process is itself sandboxed), no jail is used. Windows has none."""
    if _WINDOWS:
        return "none"
    argv = _jail_argv(_state_dir())
    try:
        if argv and subprocess.run([*argv, _SHELL, "-c", "true"], capture_output=True, timeout=10).returncode == 0:
            return Path(argv[0]).name
    except (OSError, subprocess.SubprocessError):
        pass
    return "none"


# 第三层防护之一：输出上限。一直读到输出结束，但最多保留 MAX_OUTPUT_BYTES（4 MB）。
# 超出的部分读出来就丢掉；不能停下不读，否则管道写满后命令会卡住。
def _drain(pipe, buf: bytearray) -> None:
    """Read ``pipe`` to the end, keeping at most MAX_OUTPUT_BYTES in ``buf``."""
    # := 一边赋值一边判断：每次最多读 64 KB，读到空就结束
    while chunk := os.read(pipe.fileno(), 65536):
        # 只补到上限为止，满了以后加的是空内容
        buf += chunk[: MAX_OUTPUT_BYTES - len(buf)]


# 把字节转成文字；达到上限时，在末尾注明输出被截断。
def _text(buf: bytearray) -> str:
    note = f"\n[sandbox: output cut off after {MAX_OUTPUT_BYTES} bytes]" if len(buf) >= MAX_OUTPUT_BYTES else ""
    # errors="replace"：无法解码的字节用替代符号表示，不报错
    text = bytes(buf).decode("utf-8", errors="replace")
    return (text.replace("\r\n", "\n") if _WINDOWS else text) + note


# 总装：把四层防护串起来，运行一条命令。agent 的工具直接调用它。
# 参数里的 * 表示 workspace 和 timeout 必须写名字：run_terminal(cmd, timeout=5)
# 超时和被拒绝都写在返回值里，不抛异常，所以调用方要自己检查 timed_out、rejected、exit_code。
def run_terminal(cmd: str, *, workspace: str | Path | None = None, timeout: float = 10.0) -> TerminalResult:
    """Run ``cmd`` in the sandbox and return what happened.

    ``workspace`` is the working directory; ``make_workspace`` is applied to
    it, so a new or empty directory gets the corpus. ``None`` means
    ``default_workspace()``. A timeout or an allowlist rejection is reported
    in the result, not raised.
    """
    # 第一层：检查不合格就直接返回，后面都不执行
    reason = check_command(cmd)
    if reason:
        return TerminalResult(rejected=True, reason=reason)
    if _SHELL is None:  # Windows without Git for Windows
        return TerminalResult(rejected=True, reason=sandbox_windows.INSTALL_HINT)
    # 准备工作目录：指定了就用指定的，没指定就用默认的
    ws = make_workspace(workspace) if workspace is not None else default_workspace()
    # 第二层：全新的环境变量，没有复制你的，所以不含 API key；PATH 里只有白名单程序
    env = {
        "PATH": str(_bin_dir()), "HOME": str(ws), "TMPDIR": str(ws),
        "LC_ALL": "C", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        **(sandbox_windows.child_env(ws) if _WINDOWS else {}),
    }  # fmt: skip
    # 第四层：在 bash 外面套上隔离，相当于 sandbox-exec -p 规则 /bin/bash -c "命令"
    argv = (_jail_argv(ws) if jail() != "none" else []) + [_SHELL, "-c", cmd]
    # job 相关的都是 Windows，不管
    job = sandbox_windows.Job() if _WINDOWS else None  # Windows: a job object stands in for the process group
    # 启动命令；start_new_session 让它自成一个进程组，方便之后整组杀掉
    proc = subprocess.Popen(
        argv, cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=not _WINDOWS,  # new session = own process group
        creationflags=subprocess.CREATE_NO_WINDOW if _WINDOWS else 0,
    )  # fmt: skip
    if job:
        job.add(proc)
    # 两个线程分别读 stdout 和 stderr，边运行边读
    out, err = bytearray(), bytearray()
    readers = [
        threading.Thread(target=_drain, args=(pipe, buf), daemon=True)
        for pipe, buf in ((proc.stdout, out), (proc.stderr, err))
    ]
    for reader in readers:
        reader.start()
    # 第三层：最多等 timeout 秒
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    # 无论是否超时，都杀掉整组进程，包括留在后台的
    if job:  # kill whatever is left in the group: the command itself, or jobs it left behind
        job.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    # 等进程真正结束，再等读输出的线程收尾
    proc.wait()
    for reader in readers:
        reader.join(timeout=1.0)
    # 装进结果；超时没有退出码，所以是 None
    return TerminalResult(
        stdout=_text(out),
        stderr=_text(err),
        exit_code=None if timed_out else proc.returncode,
        timed_out=timed_out,
        reason=f"Timed out after {timeout:g} seconds; the command was killed." if timed_out else "",
    )
