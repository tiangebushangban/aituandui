#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板.py：任务板命令行。只用标准库，Python 3.9 以上，Mac、Windows、Linux 通用，文件一律 UTF-8。

用法：python3 工具包/板.py 子命令 ...    （板.py 放在项目文件夹的「工具包」里，项目文件夹就是板的根）
子命令：初始化 建卡 领卡 进展 交卡 改状态 收回 合并 看板 检查 循环 提示词
退出码：0 成功；1 失败（其他）；2 参数不对或缺必填项；3 没有可领的卡；4 这个工位已有在做的卡；5 在做数到上限；
        6 主分支暂时推不进（卡的状态没变，处理完重试）；7 没过关（测试红、测试超时而主线没超时、有冲突、分支上没有新提交）；
        8 找不到分支或主分支；9 卡的状态不对或不是你的卡；10 板正忙（锁）；11 建不出临时工作区；
        12 这张卡要老板亲自放行；13 测试命令还是初始化的默认值；14 主线本身的测试也红（卡已改成卡住）；
        15 板远端或代码远端连不上、或抢不过别的电脑（这次没改板）；16 循环要用的「AI 命令」没配好；17 循环因连续失败停下；
        18 合并时测试超时、主线同样的测试也超时（多半机器太慢，卡仍是待合并，把「测试超时秒」调大再来）
        19 这条分支现在不能用（是别的卡的，或在本机和远端对不上；卡没动）
环境变量：BOARD_ROOT（板的根目录）、BOARD_WORKER（默认工位名）、BOARD_NOW（YYYY-MM-DD HH:MM，只给测试用）、
          BOARD_LOCK_WAIT（等锁最多几秒，只给测试用）、BOARD_TTY（1＝当交互终端、0＝当非交互，只给测试用）
"""
import argparse
import contextlib
import datetime as dt
import html
import json
import os
import random
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

状态集 = ["待做", "在做", "待合并", "卡住", "等老板", "等生效", "完成", "作废"]
活类集 = ["拍板", "复核", "开发", "拆卡", "查证", "例行"]
优先级集 = ["P0", "P1", "P2", "P3"]
时间格式 = "%Y-%m-%d %H:%M"
卡头顺序 = ["编号", "标题", "活类", "优先级", "状态", "负责", "开工", "预计完成", "最后进展", "证据", "阻塞于", "父卡",
        "老板原话", "等生效", "人工放行"]
空值 = ("", "无", "没有", "-", "—", "空", "none", "None")
默认配置 = {
    "任务卡目录": "任务卡",
    "在做上限": 3,
    "无进展小时数": 2,
    "等待分钟数": 5,
    "测试命令": "echo 请改成你的测试命令 && exit 1",
    "主分支": "main",
    "仓库目录": ".",
    "测试超时秒": 300,
    "板远端": "",          # 空＝一台电脑用；填一个 git 仓库地址，几台电脑共用一块板
    "代码远端": "",        # 空＝代码只在本机；填 git 远端名（如 origin），领卡提示推分支，合并取分支、合完推主分支
    "AI 命令": [],         # 循环用：命令列表，其中一项写 {提示词文件}
    "验收 AI 命令": [],    # 循环 --验收 用；空＝不用 AI，直接合并
    "活类命令": {},        # 活类 → 命令列表；卡头的「活类」对得上就用它，对不上用「AI 命令」
    "AI 超时分钟": 60,
    "连续失败上限": 3,
    "通知命令": [],        # 命令列表，其中一项写 {消息}；空＝不通知
    "到顶字样": ["session limit", "weekly limit", "usage limit", "opus limit"],  # 不分大小写；AI 命令非 0 退出、且输出最后 50 行里有任何一个，就算用量到顶
    "到顶歇多久分钟": 300,  # 会话到顶：卡留在手上，歇这么久再接着做
    "周到顶歇多久小时": 24,  # 周到顶：卡退回待做让别的工位接，这个工位歇这么久
    "到顶换用": [],        # 命令列表的列表：主命令到顶时，同一轮按顺序试这些，都到顶了才歇
    "工作区根目录": "",    # 提示词里每张卡的工作区放哪；空＝项目文件夹旁边的「项目名-工作区」
    "验收工作区根目录": "",  # 提示词里验收窗口的只读检出放哪；空＝项目文件夹旁边的「项目名-验收区」
}
码 = {"参数": 2, "无卡": 3, "已有": 4, "上限": 5, "推不进": 6, "没过关": 7, "找不到": 8, "状态": 9, "忙": 10, "工作区": 11, "需放行": 12, "默认命令": 13, "主线红": 14, "远端": 15, "无AI": 16, "连败": 17, "暂失": 18, "分支": 19}


class 板错误(Exception):
    def __init__(self, 信息, 码=1):
        Exception.__init__(self, 信息)
        self.信息, self.码 = 信息, 码

# ---------- 时间、路径、配置 ----------
时间正则 = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2})(?: ([+-])(\d{2}):(\d{2}))?")

def 现在():
    环境 = os.environ.get("BOARD_NOW")
    if 环境:
        t = 解析时间(环境)
        if not t:
            raise 板错误("BOARD_NOW 的格式要是 YYYY-MM-DD HH:MM（可再加 +08:00 这样的偏移）", 码["参数"])
        return t
    return dt.datetime.now().astimezone().replace(second=0, microsecond=0)

def 解析时间(文本):
    """认两种写法：「2026-12-12 20:10 +08:00」（程序写的，带偏移）和「2026-12-12 20:10」（旧格式或手写，按本机时间）。
    返回带时区的时间，所以不同时区的时间可以直接比。"""
    m = 时间正则.match((文本 or "").strip())
    if not m:
        return None
    try:
        t = dt.datetime.strptime(m.group(1), 时间格式)
    except ValueError:
        return None
    if m.group(2):
        偏 = dt.timedelta(hours=int(m.group(3)), minutes=int(m.group(4))) * (-1 if m.group(2) == "-" else 1)
        return t.replace(tzinfo=dt.timezone(偏))
    return t.astimezone()

def 时间串(t):
    分 = int((t.utcoffset() or dt.timedelta(0)).total_seconds() // 60)
    return t.strftime(时间格式) + " %s%02d:%02d" % ("+" if 分 >= 0 else "-", abs(分) // 60, abs(分) % 60)

def 找根(a):
    根 = getattr(a, "根", None) or os.environ.get("BOARD_ROOT")
    return os.path.abspath(根) if 根 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def 配置路径(根):
    return os.path.join(根, "工具包", "配置.json")

def 读配置(根, 只读文件=False):
    配 = {} if 只读文件 else dict(默认配置)
    if os.path.exists(配置路径(根)):
        try:
            with open(配置路径(根), encoding="utf-8-sig") as f:
                配.update(json.load(f))
        except ValueError as e:
            raise 板错误("配置.json 不是合法的 JSON：%s" % e)
    return 配

def 写配置(根, 改):
    配 = 读配置(根, 只读文件=True) or dict(默认配置)
    配.update(改)
    os.makedirs(os.path.dirname(配置路径(根)), exist_ok=True)
    with open(配置路径(根), "w", encoding="utf-8", newline="\n") as f:
        json.dump(配, f, ensure_ascii=False, indent=2)
        f.write("\n")

def 绝对(根, 路径):
    return 路径 if os.path.isabs(路径) else os.path.normpath(os.path.join(根, 路径))

def 工作区根(根, 配, 键="工作区根目录", 后缀="-工作区"):
    """每张卡的工作区放哪（绝对路径）：配置里的「工作区根目录」，空＝项目文件夹旁边的「项目名-工作区」。
    领卡打印的建工作区命令、提示词都用这一个函数，路径才对得上（AI 白名单的 --add-dir 会写进配置，仍用相对路径，指的是同一个文件夹）。"""
    项目名 = os.path.basename(根.rstrip("/\\")) or "项目"
    旁边 = os.path.dirname(根.rstrip("/\\")) or 根
    return 绝对(根, str(配.get(键) or "").strip() or os.path.join(旁边, 项目名 + 后缀))

def 卡目录(根, 配):
    目录 = 绝对(根, 配["任务卡目录"])
    if not os.path.isdir(目录):
        raise 板错误("找不到任务卡目录 %s，请先运行：初始化" % 目录)
    return 目录

def 取工位(a, 必填=True):
    w = (getattr(a, "工位", None) or os.environ.get("BOARD_WORKER") or "").strip()
    if 必填 and not w:
        raise 板错误("要写工位名：加 --工位 名字，或设环境变量 BOARD_WORKER", 码["参数"])
    return w

def 核工位名(w):
    """工位名会变成分支名（工位名-编号）和文件夹名，还要印进让人照抄的命令：git 分支名不收的、终端里有特殊意思的符号都不能有。"""
    段 = w.split("/")
    if re.search(r"""[\s"'`$&|;<>()\[\]{}\\!*?~^:%,；\x00-\x1f\x7f]""", w) or w[0] in "-@#=+" or ".." in w or any(not x or x.startswith(".") or x.endswith((".", ".lock")) for x in 段):
        raise 板错误("工位名「%s」不能用：它要拿去当分支名，不能有空格、引号和 $ & ; : 这类符号，也不能用 - / @ # = + 开头。换一个，比如「工位一」。" % w, 码["参数"])
    return w

# ---------- 这台机器上怎么叫 Python、要不要问人、命令里的路径怎么写 ----------
脚本目录 = os.path.dirname(os.path.abspath(__file__))

def 是交互():
    """人在终端前（输入和输出都是终端）才算交互；被 AI 工具或脚本调用时不是，也就不会停下来问。BOARD_TTY=1/0 只给测试用。"""
    环 = os.environ.get("BOARD_TTY")
    if 环 in ("0", "1"):
        return 环 == "1"
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False

def 问一行(提示, 读=None):
    """问一行，返回去掉首尾空白的回答；输入流到头了（EOF）返回 None。读 是「读(提示)→字符串」的函数，默认 input，测试里可以换。"""
    try:
        return (读 or input)(提示).strip()
    except EOFError:
        return None

_要引号 = re.compile(r"[\s'\"\\$`&|;<>()*?\[\]{}#~!^%]")

def 显示路径(p):
    return str(p).replace("\\", "/") if os.name == "nt" else str(p)

def 强删(路径):
    """删掉一个文件夹，Windows 上 .git 里的文件是只读的，shutil.rmtree 默认删不掉也不吭声（ignore_errors=True 更是悄悄留半截）；
    删不掉就把它和它所在的文件夹改成可写再删一次。路径不存在不报错。"""
    def 改权限重试(函数, 路, *_):
        try:
            os.chmod(os.path.dirname(路) or ".", stat.S_IRWXU)
            os.chmod(路, stat.S_IRWXU)
            函数(路)
        except OSError:
            pass
    if not os.path.lexists(路径):
        return
    shutil.rmtree(路径, **{("onexc" if sys.version_info >= (3, 12) else "onerror"): 改权限重试})


def 引(s):
    """放进命令行的一段字：没有特殊字符就原样，有就按本系统的 shell 规矩加引号（Mac、Linux 用单引号，Windows 用双引号）。"""
    s = 显示路径(s)
    if s and not _要引号.search(s):
        return s
    return '"%s"' % s.replace('"', '\\"') if os.name == "nt" else shlex.quote(s)

_python名缓存 = {}

def 可用python名():
    """这台机器的终端里真能用、版本不低于 3.9 的 Python 叫法：Mac、Linux 先 python3 再 python，Windows 先 py 再 python、python3。
    都没有（或都太旧）才退回当前这个解释器的完整路径。提示词、白名单里写这个名字，才和用户平时敲的、AI 工具里放行的 python3 对得上。"""
    键 = os.environ.get("PATH", "")
    if 键 in _python名缓存:
        return _python名缓存[键]
    结果 = 引(sys.executable)
    for 名 in (["py", "python", "python3"] if os.name == "nt" else ["python3", "python"]):
        路 = shutil.which(名)
        if not 路:
            continue
        try:
            r = subprocess.run([路, "-c", "import sys;print(sys.version_info>=(3,9))"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, timeout=20, encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and r.stdout.strip() == "True":
            结果 = 名
            break
    _python名缓存[键] = 结果
    return 结果

def 板命令串():
    """提示词里的〈板命令〉：可用的 Python 叫法（python3 之类）加 板.py 的绝对路径。"""
    return "%s %s" % (可用python名(), 引(os.path.join(脚本目录, "板.py")))

def 展开测试命令(命令):
    """配置里的测试命令可以写 {python}（配置会提交、几台电脑共用，写死 python3 在 Windows 上跑不了）。真跑的时候换成当前这个解释器。"""
    解释器 = subprocess.list2cmdline([sys.executable]) if os.name == "nt" else 引(sys.executable)  # Windows 上保持反斜杠，只在有空格时加双引号
    return str(命令).replace("{python}", 解释器)

def 提示用命令(命令):
    """写进提示词和白名单的测试命令：{python} 换成 可用python名()，和〈板命令〉用同一个叫法。"""
    return str(命令).replace("{python}", 可用python名())

# ---------- 锁文件：os.open + O_CREAT|O_EXCL，处理残留 ----------
def _删(路径):
    try:
        os.remove(路径)
    except OSError:
        pass

def _锁内容(路径):
    try:
        with open(路径, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None

def _进程已死(pid):
    if os.name != "posix":
        return False  # Windows 上不发信号探测，只按时间判断
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False

def _是残留(路径, 内容, 过期秒):
    try:
        老 = time.time() - os.path.getmtime(路径)
        return 老 > 过期秒 or _进程已死(int(内容.split()[0]))
    except OSError:
        return False
    except (ValueError, IndexError):
        return 老 > 5

def _清残留(路径, 旧内容):
    临时 = "%s.残留.%d" % (路径, os.getpid())
    try:
        os.rename(路径, 临时)  # 几个进程同时清，只有一个改名成功
    except OSError:
        return
    if _锁内容(临时) == 旧内容:
        _删(临时)
    else:  # 改走的是别人刚建的锁，还回去
        try:
            os.rename(临时, 路径)
        except OSError:
            pass

@contextlib.contextmanager
def 锁(路径, 过期秒=30):
    标记 = "%d %.3f" % (os.getpid(), time.time())
    截止 = time.time() + float(os.environ.get("BOARD_LOCK_WAIT") or 过期秒 + 15)  # 等得比判残留的时间长，残留一定先被清掉
    while True:
        try:
            fd = os.open(路径, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, 标记.encode("utf-8"))
            os.close(fd)
            break
        except FileExistsError:
            内容 = _锁内容(路径)
            if 内容 is not None and _是残留(路径, 内容, 过期秒):
                _清残留(路径, 内容)
            elif time.time() > 截止:
                raise 板错误("板正忙：等不到锁 %s（别的命令在跑；确认没有就删掉它）" % 路径, 码["忙"])
            else:
                time.sleep(0.03)
    放手 = threading.Event()

    def 续():  # 还占着就一直刷新时间：干得久的（比如网慢）不会被当成残留抢走；进程没了自然就不刷了
        while not 放手.wait(max(过期秒 / 5.0, 0.05)):
            try:
                if _锁内容(路径) == 标记:
                    os.utime(路径)
            except OSError:
                pass
    线 = threading.Thread(target=续, daemon=True)
    线.start()
    try:
        yield
    finally:
        放手.set()
        线.join()
        if _锁内容(路径) == 标记:
            _删(路径)

# ---------- 几台电脑共用一块板（板远端）、通知 ----------
def 板远端(配):
    return str(配.get("板远端") or "").strip()

def 身份参数(目录):  # 这台电脑没配 git 身份时临时给一个，免得提交失败
    参 = ["-c", "commit.gpgsign=false"]
    for 项, 值 in (("user.name", "板"), ("user.email", "board@localhost")):
        if not 跑git(目录, "config", 项)[1]:
            参 += ["-c", "%s=%s" % (项, 值)]
    return 参

def 有提交(目录):
    return 跑git(目录, "rev-parse", "--verify", "-q", "HEAD")[0] == 0

def 对齐远端(目录, 配=None):
    """从板远端拉最新。本机没提交的手改先替你提交成「本机手改」，再把本机的提交接到远端后面（变基）；
    撞了就把本机那几个文件原样备份到 .冲突备份/时间/，这几个文件改用远端的版本，板照常能用，并通知你。
    从不 reset --hard 到远端、不 clean。连不上返回 False。"""
    if not os.path.isdir(os.path.join(目录, ".git")):
        raise 板错误("配了「板远端」，但任务卡目录还没接上它，先运行：初始化", 码["参数"])
    if 跑git(目录, "fetch", "-q", "origin")[0]:
        return False
    if 跑git(目录, "status", "--porcelain")[1]:
        跑git(目录, "add", "-A")
        码值, 出 = 跑git(目录, *(身份参数(目录) + ["commit", "-q", "-m", "本机手改"]))
        if 码值:
            raise 板错误("把本机的手改提交起来失败，没动它：" + 出, 码["远端"])
    if 跑git(目录, "rev-parse", "--verify", "-q", "refs/remotes/origin/main")[0] != 0:
        return True
    if not 有提交(目录):
        码值, 出 = 跑git(目录, "checkout", "-q", "-B", "main", "origin/main")
        if 码值:
            raise 板错误("接板远端的卡失败，本机原样没动。git 的原话：" + 出, 码["远端"])
        return True
    if 跑git(目录, "merge-base", "--is-ancestor", "origin/main", "HEAD")[0] == 0:
        return True
    码值, 出 = 跑git(目录, *(身份参数(目录) + ["rebase", "origin/main"]))
    if 码值:
        文件 = [x for x in 跑git(目录, "diff", "--name-only", "--diff-filter=U")[1].splitlines() if x]
        跑git(目录, "rebase", "--abort")
        if 文件:  # 先备份，再让 git 在撞的地方采用远端（变基里的 ours 就是远端），最后撞的文件整份用远端的
            备份 = os.path.join(目录, ".冲突备份", dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex())
            for 名 in 文件:
                if os.path.exists(os.path.join(目录, 名)):
                    os.makedirs(os.path.dirname(os.path.join(备份, 名)), exist_ok=True)
                    shutil.copy2(os.path.join(目录, 名), os.path.join(备份, 名))
            os.makedirs(os.path.join(目录, ".git", "info"), exist_ok=True)
            with open(os.path.join(目录, ".git", "info", "exclude"), "a", encoding="utf-8", newline="\n") as f:
                f.write("\n.冲突备份/\n")
            if 跑git(目录, *(身份参数(目录) + ["rebase", "-X", "ours", "origin/main"]))[0] == 0:
                for 名 in 文件:
                    跑git(目录, "checkout", "origin/main", "--", 名)
                if 跑git(目录, "status", "--porcelain")[1]:
                    跑git(目录, *(身份参数(目录) + ["commit", "-q", "-m", "冲突的文件采用远端版本，本机手改已备份"]))
                信息 = ("拉最新时，本机手改的 %s 和别的电脑改的撞了。已把你的版本原样备份在 %s ，这几个文件现在用的是远端的版本，板照常能用。"
                      "要保留你的手改，对着备份把想留的几行补回去。" % ("、".join(文件), 备份))
                print(信息, file=sys.stderr)
                if 配:
                    通知(配, 信息)
                return True
            跑git(目录, "rebase", "--abort")
        raise 板错误("拉最新时，本机的内容和别的电脑改的撞了，没法自动处理，已中止，本机原样留着，这次没做。撞的文件：%s。"
                  "到任务卡目录里用 git 手工合并后再运行。" % ("、".join(文件) or "（git 没说是哪个）"), 码["远端"])
    return True

def 还原本命令(目录):
    """命令中途失败：只撤这条命令自己改的。动作开始前本机内容都已提交，所以现在没提交的就全是它的。"""
    if 有提交(目录):
        跑git(目录, "checkout", "-q", "--", ".")
    for 名 in 跑git(目录, "ls-files", "--others", "--exclude-standard")[1].splitlines():
        try:
            os.remove(os.path.join(目录, 名))
        except OSError:
            pass

def 事务(目录, 配, 说明, 动作):
    """改板的命令都走这里。没配板远端：只加本机锁。配了：拉最新 → 做动作 → 提交 → 推；
    推被拒（别的电脑刚推过）就只撤掉自己这一个提交，重新拉、重做动作，最多 8 次；从不强推。动作里只改文件、不打印。"""
    with 锁(os.path.join(目录, ".板.锁")):
        if not 板远端(配):
            return 动作()
        for 次 in range(8):
            if not 对齐远端(目录, 配):
                raise 板错误("板远端连不上（%s），这次没改板。网通了再运行一次。" % 板远端(配), 码["远端"])
            起 = 跑git(目录, "rev-parse", "HEAD")[1]
            try:
                结果 = 动作()
            except BaseException:
                还原本命令(目录)
                raise
            if not 跑git(目录, "status", "--porcelain")[1]:
                return 结果
            跑git(目录, "add", "-A")
            码值, 出 = 跑git(目录, *(身份参数(目录) + ["commit", "-q", "-m", 说明(结果) if callable(说明) else 说明]))
            if 码值:
                还原本命令(目录)
                raise 板错误("提交板的改动失败：" + 出)
            推码, 推出 = 跑git(目录, "push", "-q", "origin", "HEAD:main")
            if 推码 == 0:
                return 结果
            前进了 = 跑git(目录, "fetch", "-q", "origin")[0] != 0 or 跑git(目录, "merge-base", "--is-ancestor", "origin/main", "HEAD")[0] != 0
            跑git(目录, "reset", "--hard", "-q", 起)  # 只撤自己这一个提交，回到它之前的样子
            if not 前进了:  # 远端没有往前走，却不收：是远端的规定（钩子、权限等），重试没用，原话告诉你
                raise 板错误("板远端拒收了这次改动，不是因为别的电脑抢先，所以没有重试，板没改。git 的原话：\n%s" % 推出, 码["远端"])
            time.sleep(random.uniform(0.05, 0.3) * (次 + 1))
        raise 板错误("板远端上同时改的人太多，重试 8 次都没推上去，这次没改板。过一会儿再运行一次。", 码["远端"])

def 同步板(目录, 配, 必须=False):
    """读板之前先拉最新。返回 True＝是最新的（或没配板远端）；连不上：必须＝True 报 15，否则用本地副本、返回 False。"""
    if not 板远端(配):
        return True
    with 锁(os.path.join(目录, ".板.锁")):
        try:
            好 = 对齐远端(目录, 配)
        except 板错误 as e:
            if 必须:
                raise
            print(e.信息, file=sys.stderr)
            好 = False
    if not 好 and 必须:
        raise 板错误("板远端连不上（%s），这次没做。网通了再运行一次。" % 板远端(配), 码["远端"])
    return 好

def 通知(配, 消息):
    命令 = 配.get("通知命令") or []
    if not 命令:
        return
    try:
        if not isinstance(命令, list):
            raise ValueError("「通知命令」要写成列表")
        r = subprocess.run([str(x).replace("{消息}", 单行(消息, 300)) for x in 命令], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if r.returncode:
            print("通知命令退出码是 %d，通知可能没发出去（不影响别的）。" % r.returncode, file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print("通知没发出去：%s（不影响别的）" % e, file=sys.stderr)

板仓库忽略 = ".板.锁\n.合并.锁\n.编号\n.写入*\n.停\n.冲突备份/\n"

def 初始化板仓库(目录, 配):
    远端 = 板远端(配)
    if not 远端:
        return
    新建 = not os.path.isdir(os.path.join(目录, ".git"))
    if 新建:
        跑git(目录, "init", "-q")
        跑git(目录, "symbolic-ref", "HEAD", "refs/heads/main")
    跑git(目录, "remote", "set-url" if 跑git(目录, "remote", "get-url", "origin")[0] == 0 else "add", "origin", 远端)

    def 失败(信息):
        if 新建 and not 有提交(目录):
            强删(os.path.join(目录, ".git"))  # 这一步自己建的空仓库，撤掉，本机别的东西没动
        raise 板错误(信息, 码["远端"])
    卡文件 = lambda 名单: [x for x in 名单 if re.fullmatch(r"\d+\.md", x)]
    for _ in range(3):  # 两台电脑同时初始化时，后到的会推被拒，再来一遍就接上了
        if 跑git(目录, "fetch", "-q", "origin")[0]:
            失败("板远端连不上（%s）。检查地址和网络后重新运行 初始化。" % 远端)
        if 跑git(目录, "rev-parse", "--verify", "-q", "refs/remotes/origin/main")[0] == 0:
            本机卡 = 卡文件(os.listdir(目录))
            远端卡 = 卡文件(跑git(目录, "ls-tree", "--name-only", "origin/main")[1].splitlines())
            if 本机卡 and 远端卡 and (not 有提交(目录) or 跑git(目录, "merge-base", "HEAD", "origin/main")[0] != 0):
                失败("拒绝接上板远端：远端已经有 %d 张卡，这台电脑本机也有 %d 张（%s…），编号会撞、会盖掉。什么都没改。"
                   "先把本机任务卡文件夹里的 NNN.md 卡挪开（挪到别的文件夹），再运行 初始化。" % (len(远端卡), len(本机卡), "、".join(本机卡[:3])))
            try:
                对齐远端(目录, 配)
            except 板错误 as e:
                失败(e.信息)
            if not os.path.exists(os.path.join(目录, ".gitignore")):
                with open(os.path.join(目录, ".gitignore"), "w", encoding="utf-8", newline="\n") as f:
                    f.write(板仓库忽略)
                跑git(目录, "add", ".gitignore")
                跑git(目录, *(身份参数(目录) + ["commit", "-q", "-m", "补 .gitignore"]))
            return
        if not os.path.exists(os.path.join(目录, ".gitignore")):
            with open(os.path.join(目录, ".gitignore"), "w", encoding="utf-8", newline="\n") as f:
                f.write(板仓库忽略)
        跑git(目录, "add", "-A")
        跑git(目录, *(身份参数(目录) + ["commit", "-q", "--allow-empty", "-m", "初始化板"]))
        if 跑git(目录, "push", "-q", "origin", "HEAD:main")[0] == 0:
            return
    失败("初始化板远端失败，稍后重试。")

# ---------- 卡的读写 ----------
def 展平(s):
    return re.sub(r"\s*[\r\n]+\s*", " ", str(s or "")).strip()

def 单行(s, 上限=120):
    s = 展平(s)
    return s if len(s) <= 上限 else s[:上限] + "…"

def 重试(动作, 次数=8):
    for i in range(次数):  # Windows 上文件被别的程序占着时会短暂拒绝，稍等再试
        try:
            return 动作()
        except PermissionError:
            if i == 次数 - 1:
                raise
            time.sleep(0.05 * (i + 1))

class 卡:
    def __init__(self, 路径, 头, 体, 有头=True):
        self.路径, self.头, self.体, self.有头 = 路径, 头, 体, 有头

    def 取(self, 键):
        return self.头.get(键, "").strip()

    @property
    def 编号(self):
        return self.取("编号") or os.path.basename(self.路径)[:-3]

    def 存(self):
        键 = [k for k in 卡头顺序 if k in self.头] + [k for k in self.头 if k not in 卡头顺序]
        行 = ["%s:%s" % (k, (" " + 展平(self.头[k])) if 展平(self.头[k]) else "") for k in 键]  # 卡头每个值只占一行
        文本 = "---\n" + "\n".join(行) + "\n---\n" + self.体
        临时 = os.path.join(os.path.dirname(self.路径), ".写入.%d.tmp" % os.getpid())
        with open(临时, "w", encoding="utf-8", newline="\n") as f:
            f.write(文本)
        重试(lambda: os.replace(临时, self.路径))

def 读卡(路径):
    def 读():
        with open(路径, encoding="utf-8-sig") as f:  # utf-8-sig：带 BOM 的卡也认
            return f.read()
    文本 = 重试(读)
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", 文本, re.S)
    头, 体 = {}, 文本
    if m:
        体 = m.group(2)
        for 行 in m.group(1).splitlines():
            n = re.match(r"^([^:：\s][^:：]*?)\s*[:：]\s?(.*)$", 行)
            if n:
                头[n.group(1)] = n.group(2).strip()
    return 卡(路径, 头, 体, bool(m))

def 全部卡(目录, 坏=None):
    """读全部卡。读不了的卡（文件被占用、不是 UTF-8 等）不拖垮整块板：记进 坏 列表，其余照常返回。"""
    名 = [n for n in os.listdir(目录) if re.match(r"^\d+\.md$", n)]
    卡们 = []
    for n in sorted(名, key=lambda n: int(n[:-3])):
        try:
            卡们.append(读卡(os.path.join(目录, n)))
        except (OSError, ValueError) as e:
            if 坏 is not None:
                坏.append((n, str(e)))
    return 卡们

def 规范编号(s):
    s = str(s).strip()
    if not re.fullmatch(r"[0-9]+", s):
        raise 板错误("编号要是数字：%s" % s, 码["参数"])
    return "%03d" % int(s)

def 取卡(目录, 编号):
    路径 = os.path.join(目录, "%s.md" % 规范编号(编号))
    if not os.path.exists(路径):
        raise 板错误("没有这张卡：%s" % 规范编号(编号))
    try:
        c = 读卡(路径)
    except (OSError, ValueError) as e:
        raise 板错误("卡 %s 读不了：%s" % (规范编号(编号), e))
    if not c.有头:
        raise 板错误("卡 %s 没有卡头（开头要有一对 --- 包着的「键: 值」几行），不改写它，请先手工补好，再运行 检查。" % 规范编号(编号))
    return c

def 取段(体, 标题):
    m = re.search(r"^## %s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(标题), 体, re.S | re.M)
    return m.group(1) if m else ""

def 验收有效(c):
    行 = [x.strip().lstrip("-*").strip() for x in 取段(c.体, "验收标准").splitlines()]
    行 = [x for x in 行 if x]
    return bool(行) and not any("〈" in x for x in 行)

def 来源有效(c):
    if c.取("老板原话") and "〈" not in c.取("老板原话"):
        return True
    m = re.search(r"^来源[:：]\s*(\S.*)$", c.体, re.M)
    return bool(m) and "〈" not in m.group(1)

def 加进展(c, 工位, 文本, t, 附=()):
    新 = ["- %s %s：%s" % (时间串(t), 工位, 展平(文本))] + ["    " + 展平(x) for x in 附]
    体 = c.体
    m = re.search(r"^## 进展记录[^\n]*\n", 体, re.M)
    if not m:
        体 = 体.rstrip("\n") + "\n\n## 进展记录\n"
        点 = len(体)
    else:
        n = re.search(r"^## ", 体[m.end():], re.M)
        点 = m.end() + n.start() if n else len(体)
    前, 后 = 体[:点].rstrip("\n") + "\n", 体[点:]
    前 += "\n" if 前.splitlines()[-1].startswith("## ") else ""
    c.体 = 前 + "\n".join(新) + "\n" + ("\n" + 后 if 后 else "")
    c.头["最后进展"] = "%s %s" % (时间串(t), 单行(文本))

def 优先级序(c):
    p = c.取("优先级")
    return 优先级集.index(p) if p in 优先级集 else 优先级集.index("P2")

def 引用(c, 键):
    """读「阻塞于」「父卡」这类引用别的卡的字段。返回（卡号列表，认不出的值列表）；空、无、没有都当没填。"""
    号, 坏 = [], []
    for x in re.split(r"[,，、;；\s]+", c.取(键)):
        if x not in 空值:
            (号 if re.fullmatch(r"[0-9]+", x) else 坏).append(规范编号(x) if re.fullmatch(r"[0-9]+", x) else x)
    return 号, 坏

def 被阻塞(c, 按号):
    号, 坏 = 引用(c, "阻塞于")
    return bool(坏) or any(x not in 按号 or 按号[x].取("状态") != "完成" for x in 号)

def 停滞小时(c, t):
    起 = 解析时间(c.取("最后进展")) or 解析时间(c.取("开工"))
    return (t - 起).total_seconds() / 3600 if 起 else 0

def 已逾期(c, t):
    止 = 解析时间(c.取("预计完成"))
    return bool(止) and t > 止 and c.取("状态") not in ("完成", "作废")

def 卡上分支(c):
    """卡上记的工作分支名：领卡时写进「证据」最前面，格式「分支 名字；……」。"""
    m = re.match(r"分支 ([^；\s]+)", c.取("证据"))
    return m.group(1) if m else ""

def 核对分支不是别卡的(目录, 编号, 分支):
    """一条分支是别的卡的（领那张卡时给的，或正记在它上面），而那张卡还没合进主线、也没作废时，不许拿来给这张卡交差。领这张卡时给的分支，不管别的卡记着什么，都算这张卡自己的。"""
    记过 = re.compile("领卡，工作分支：%s[ \\t]*$" % re.escape(分支), re.M)
    领时给的 = lambda x: 分支.endswith("-" + x.编号) and 记过.search(x.体)
    按号 = {x.编号: x for x in 全部卡(目录)}
    if not 分支 or (编号 in 按号 and 领时给的(按号[编号])):
        return
    for x in 按号.values():
        if x.编号 != 编号 and x.取("状态") not in ("完成", "等生效", "作废") and (卡上分支(x) == 分支 or 领时给的(x)):
            raise 板错误("拒绝：分支「%s」是卡 %s（%s，负责人「%s」）的，不能拿来给卡 %s 交差。两张卡都没动。真要换给这张卡用，先把卡 %s 改成作废。"
                      % (分支, x.编号, x.取("状态"), x.取("负责") or "无人", 编号, x.编号), 码["分支"])

def 核对本人(c, 工位):
    if c.取("状态") != "在做" or c.取("负责") != 工位:
        raise 板错误("拒绝：卡 %s 现在的状态是「%s」，负责人是「%s」，你是「%s」。只有负责这张卡、且它在做的工位能写。"
                  % (c.编号, c.取("状态"), c.取("负责") or "无人", 工位), 码["状态"])

# ---------- 子命令 ----------
def 加忽略(根, 配):
    目录 = 绝对(根, 配["任务卡目录"])
    相对 = os.path.relpath(目录, 根).replace(os.sep, "/")
    要写 = ([相对 + "/"] if not 相对.startswith("..") else []) + ["看板.md", "看板.html"]
    路径 = os.path.join(根, ".gitignore")
    # 读的时候去掉 BOM，写回时不带 BOM，读者原来的换行（CRLF 还是 LF）保持原样
    字节 = open(路径, "rb").read() if os.path.exists(路径) else b""
    原 = 字节.decode("utf-8-sig", errors="replace")
    换行 = "\r\n" if b"\r\n" in 字节 else "\n"
    缺 = [x for x in 要写 if x not in [y.strip() for y in 原.splitlines()]]
    if 缺:
        with open(路径, "wb") as f:
            f.write((原 + ("" if not 原 or 原.endswith("\n") else 换行) + 换行.join(缺) + 换行).encode("utf-8"))
    return 缺

跳过的目录 = {"工具包", "node_modules", "venv", "env", "dist", "build", "target", "site-packages", "__pycache__"}

def 认测试命令(仓库, 跳过=("任务卡",)):
    """看项目文件夹里有什么，认出最可能的测试命令。返回（命令, 依据），认不出返回 None。跳过 工具包/（那是我们自己的测试）、隐藏文件夹和依赖文件夹。
    Python 的命令用 {python} 开头（真跑时换成当前解释器）。只认真有测试的写法：unittest 要文件里出现 unittest 或 TestCase；
    光是 test_ 开头的普通脚本不算。"""
    def 有(名):
        return os.path.isfile(os.path.join(仓库, 名))
    def 读(名, 上限=200000):
        try:
            with open(os.path.join(仓库, 名), encoding="utf-8", errors="replace") as f:
                return f.read(上限)
        except OSError:
            return ""
    py = "{python}"
    有conftest, 看了 = False, 0
    有unittest证据, 有pytest证据 = {}, False   # 有unittest证据：{文件夹: 是否有 test_ 开头的文件}
    for 夹, 子, 文件 in os.walk(仓库):
        相对 = os.path.relpath(夹, 仓库)
        深 = 0 if 相对 == "." else 相对.count(os.sep) + 1
        子[:] = sorted(x for x in 子 if not x.startswith(".") and x not in 跳过的目录 and x not in 跳过) if 深 < 5 else []
        看了 += 1
        if 看了 > 3000:
            break
        for 名 in 文件:
            if 名 == "conftest.py":
                有conftest = True
            if not (名.endswith(".py") and (名.startswith("test") or 名.endswith("_test.py"))):
                continue
            内容 = 读(os.path.join(相对, 名) if 相对 != "." else 名)
            if re.search(r"^\s*(import|from)\s+pytest\b|^\s*@pytest\.|^(async\s+)?def\s+test", 内容, re.M):
                有pytest证据 = True
            if "unittest" in 内容 or "TestCase" in 内容:
                有unittest证据[相对] = 有unittest证据.get(相对, False) or 名.startswith("test")
    if 有("package.json"):
        try:
            脚本们 = (json.loads(读("package.json")) or {}).get("scripts") or {}
            测 = str(脚本们.get("test") or "")
        except (ValueError, AttributeError):
            测 = ""
        if 测.strip() and "no test specified" not in 测:
            # 合并和验收在没装过依赖的全新工作区里跑测试，所以命令里要先装依赖
            if 有("pnpm-lock.yaml"):
                return "pnpm install --frozen-lockfile && pnpm test", "package.json 里有 scripts.test"
            if 有("yarn.lock"):
                return "yarn install --frozen-lockfile && yarn test", "package.json 里有 scripts.test"
            if 有("package-lock.json") or 有("npm-shrinkwrap.json"):
                return "npm ci && npm test", "package.json 里有 scripts.test"
            return "npm install && npm test", "package.json 里有 scripts.test"
    提到pytest = any("pytest" in 读(x).lower() for x in ("pyproject.toml", "setup.cfg", "tox.ini", "Pipfile"))
    if not 提到pytest:
        try:
            提到pytest = any(re.match(r"requirements.*\.txt$", x) and "pytest" in 读(x).lower() for x in os.listdir(仓库))
        except OSError:
            pass
    if 有("pytest.ini") or 有conftest or 提到pytest or 有pytest证据:
        return "%s -m pytest -q" % py, "有 pytest 的配置、conftest.py 或 pytest 写法的测试"
    if 有("manage.py") and "django" in 读("manage.py").lower():
        return "%s manage.py test" % py, "有 Django 的 manage.py"
    if 有unittest证据:
        夹们 = sorted(有unittest证据)
        起 = "." if "." in 夹们 else (os.path.commonpath(夹们) or ".")  # 几个并列的文件夹没有共同的上级：从最上层找
        是包链 = lambda 夹: all(os.path.isfile(os.path.join(仓库, *夹.split(os.sep)[:i + 1], "__init__.py")) for i in range(len(夹.split(os.sep))))
        if 起 == "." and "." not in 夹们 and not all(是包链(x) for x in 夹们):
            起 = None  # 从最上层找不到不是包的子文件夹里的测试：这样认出的命令会「一个测试都没跑也算过」，宁可不认
        if 起 is not None:
            参 = ""
            if 起 != ".":
                参 += " -s %s" % 引(起)
            if not any(有unittest证据.values()):
                参 += ' -p "*_test.py"'
            return ("%s -m unittest%s" % (py, (" discover" + 参) if 参 else "")), "有用 unittest 写的测试文件"
    if 有("go.mod"):
        return "go test ./...", "有 go.mod"
    if 有("Cargo.toml"):
        return "cargo test", "有 Cargo.toml"
    if 有("pom.xml"):
        return "mvn -q test", "有 pom.xml"
    if 有("build.gradle") or 有("build.gradle.kts"):
        if os.name == "nt":
            return ("gradlew.bat test" if 有("gradlew.bat") else "gradle test"), "有 build.gradle"
        return ("./gradlew test" if 有("gradlew") else "gradle test"), "有 build.gradle"
    for 名 in ("Makefile", "makefile", "GNUmakefile"):
        if 有(名) and re.search(r"^test\s*:(?!=)", 读(名), re.M):
            return "make test", "%s 里有 test 目标" % 名
    return None

def 是空跑(输出, 返回码):
    """测试命令跑完一个测试都没跑到（unittest 的「Ran 0 tests」、pytest 的「collected 0 items」或退出码 5）。"""
    出 = str(输出 or "")
    if re.search(r"\bRan 0 tests\b|NO TESTS RAN|collected 0 items", 出, re.I):
        return True
    return 返回码 == 5 and bool(re.search(r"no tests|pytest", 出, re.I))

def 试跑一遍(命令, 目录, 超时=60):
    """认出 Python 的测试命令后真跑一次，免得一个测试都没跑到也算「通过」。返回（结论, 说明）：可用 / 空跑 / 超时 / 没过。"""
    码值, 出 = 跑测试(展开测试命令(命令), 目录, 超时)
    行们 = 出.splitlines()
    尾 = "\n".join(行们[-6:])
    if 码值 == 124 and "测试超过" in 出:
        return "超时", 尾
    if 是空跑(出, 码值):
        return "空跑", 尾
    if 码值 != 0:
        # 最后 6 行常常只剩一串 FAIL，真正的原因在更前面：先找「没有这个模块」这类直接说明原因的，找不到再退回第一条带 Error 的
        首错 = next((x for x in 行们 if re.search(r"No module named|ModuleNotFoundError|cannot find module", x, re.I)), None) \
            or next((x for x in 行们 if "Error" in x), None)
        if 首错 and 首错 not in 行们[-6:]:
            尾 = "最像原因的一行：%s\n%s" % (首错.strip(), 尾)
        return "没过", 尾
    return "可用", 尾

def 没提交的测试文件(仓库):
    """工作区里还没提交（新建的、改过的）的测试文件。临时副本里是看不到它们的。"""
    名们 = set()
    for 参 in (["ls-files", "--others", "--exclude-standard"], ["diff", "--name-only", "HEAD"]):
        码值, 出 = 跑git(仓库, *参, 允许缺git=True)
        if 码值 == 0:
            名们 |= {x for x in 出.splitlines() if x.strip()}
    return sorted(x for x in 名们 if x.endswith(".py") and (os.path.basename(x).startswith("test") or x.endswith("_test.py")))

def 在临时副本里试跑(根, 配, 命令, 超时=60):
    """在一份从当前提交新建的临时工作区里试跑（和合并时的环境一样），不在你自己的文件夹里跑，所以不会留下 test.db、报告、__pycache__ 这类东西。
    跑完一定删掉，包括 git worktree prune。仓库还没有任何提交就不跑，返回（"没提交", ""）。"""
    仓库 = 绝对(根, 配["仓库目录"])
    if 跑git(仓库, "rev-parse", "--verify", "-q", "HEAD", 允许缺git=True)[0] != 0:
        return "没提交", ""
    临时 = tempfile.mkdtemp(prefix="板试跑-")
    try:
        码值, 出 = 跑git(仓库, "worktree", "add", "--detach", "-q", 临时, "HEAD", 允许缺git=True)
        if 码值:
            return "没试成", 出
        return 试跑一遍(命令, 临时, 超时)
    finally:
        跑git(仓库, "worktree", "remove", "--force", 临时, 允许缺git=True)
        强删(临时)
        跑git(仓库, "worktree", "prune", 允许缺git=True)

def AI白名单命令(测, 根=None, 配=None):
    """给 claude -p 的白名单。Write：Edit 只管改已有文件，新建文件要 Write（Claude Code 2.1.311 实测）。
    --add-dir：每张卡的工作区在项目文件夹旁边，不在启动目录里，不加的话 AI 没法 cd 进去跑测试（实测 cd 被拒）；
    写相对路径，配置提交以后几台电脑共用也对得上；这个文件夹还不存在也没关系。
    （领卡、提示词是每次运行时现算的，用 工作区根() 给本机的绝对路径；这里会写进配置，所以不能用绝对路径。）"""
    白 = ["Read", "Edit", "Write", "Bash(git *)", "Bash(%s *)" % 可用python名()]
    if 测 != 默认配置["测试命令"]:
        for 段 in 提示用命令(测).split("&&"):  # 「先装依赖再测」这类用 && 连起来的，每一段单独放行
            段 = 段.strip()
            if 段 and "Bash(%s)" % 段 not in 白:
                白.append("Bash(%s)" % 段)
    命令 = ["claude", "-p", "--allowedTools", ",".join(白)]
    if 根:
        工作区 = str((配 or {}).get("工作区根目录") or "").strip() or "../%s-工作区" % (os.path.basename(根.rstrip("/\\")) or "项目")
        命令 += ["--add-dir", 工作区]
    return 命令

def 试跑并处理(根, 配, 测, 说话=True):
    """Python 的测试命令真跑一遍。返回 False＝一个测试都没跑到，这条命令不该留。"""
    仓库 = 绝对(根, 配["仓库目录"])
    if 跑git(仓库, "rev-parse", "--verify", "-q", "HEAD", 允许缺git=True)[0] != 0:
        if 说话:
            print("没试跑，没法确认真跑到了测试（这个仓库还没有任何提交）。提交一次以后，可以再运行：python3 工具包/板.py 初始化 --只试跑确认")
        return True
    if 说话:
        print("正在试跑你的测试确认它真能跑，最多 60 秒…（在临时副本里跑，不会弄脏你的文件夹；有副作用的测试用 --不试跑 跳过）", flush=True)
    结论, 尾 = 在临时副本里试跑(根, 配, 测, 60)
    if 结论 == "空跑":
        没提交 = 没提交的测试文件(仓库)
        if 没提交:  # 临时副本里只有提交过的东西：测试文件还没提交，不是命令不对
            print("试跑时一个测试都没跑到，因为测试文件还没提交（%s）：先提交它们，再运行 python3 工具包/板.py 初始化 --只试跑确认 试跑一遍。认出的命令「%s」照写进配置。" % ("、".join(没提交[:5]), 测))
            return True
        print("没认成测试命令：试着跑了一下「%s」，一个测试都没跑到。输出最后几行：\n%s" % (测, 尾))
        return False
    if 结论 == "超时":
        print("提示：试跑「%s」超过 60 秒没跑完，先照这条记下；它要是不对，改 工具包/配置.json。" % 测)
    elif 结论 == "没过":
        print("提示：试跑「%s」退出码不是 0（也许有测试本来就红，也许缺依赖）；先照这条记下，合并前要让它能过。也可能是要用的文件没提交，或者被 .gitignore 挡了，所以临时副本里缺文件。输出最后几行：\n%s" % (测, 尾))
    elif 结论 == "可用" and 说话:
        print("试跑通过。输出最后几行：\n%s" % 尾)
    elif 结论 == "没试成":
        print("没试跑成（建临时副本失败：%s）。没法确认真跑到了测试。" % 尾)
    return True

def 试跑确认(根, 配):
    """装完、提交过以后单独确认一遍：认出的 Python 测试命令要是一个测试都没跑到，就退回默认值。"""
    测 = str(配["测试命令"]).strip()
    if not 测.startswith("{python}"):
        return
    if not 试跑并处理(根, 配, 测):
        改 = {"测试命令": 默认配置["测试命令"]}
        if 配.get("AI 命令") == AI白名单命令(测, 根, 配):
            改["AI 命令"] = AI白名单命令(默认配置["测试命令"], 根, 配)
        写配置(根, 改)
        print("测试命令已退回默认值；你自己的测试命令请改 工具包/配置.json。")

def 自动认配置(根, 配, 试跑=True, 说话=True):
    """配置还是默认值时，替读者填测试命令和 AI 命令；读者自己改过的不动。"""
    仓库 = 绝对(根, 配["仓库目录"])
    测 = str(配["测试命令"]).strip()
    if 测 == 默认配置["测试命令"]:
        认 = 认测试命令(仓库, (os.path.relpath(绝对(根, 配["任务卡目录"]), 仓库),))
        if 认 and 认[0].startswith("{python}"):
            if not 试跑:
                if 说话:
                    print("没试跑（用了 --不试跑），没法确认真跑到了测试。")
            elif not 试跑并处理(根, 配, 认[0], 说话):
                认 = None
        if 认:
            测 = 认[0]
            写配置(根, {"测试命令": 测})
            print("测试命令：自动认成 %s；不对就改 工具包/配置.json" % 测)
        elif 是交互():
            答 = 问一行("没认出你的测试命令。你的项目用哪条命令跑测试（一条通过就退出码 0 的命令）？直接回车先跳过：")
            if 答:
                测 = 答
                写配置(根, {"测试命令": 测})
                print("测试命令：已记成 %s；不对就改 工具包/配置.json" % 测)
    if not 配.get("AI 命令") and shutil.which("claude"):
        写配置(根, {"AI 命令": AI白名单命令(测, 根, 配)})
        print("AI 命令：已按 claude 填好（无人值守才用到；用别的工具就改这一项）")
        if 测 == 默认配置["测试命令"]:
            print("  测试命令定下来以后，记得把它也加进 AI 命令的 --allowedTools 里，不然无人值守的 AI 跑不了测试。")
    return 测

def 命令_初始化(a, 根, 配):
    if getattr(a, "只试跑确认", False):
        试跑确认(根, 配)
        return
    新建 = []
    不动配置 = getattr(a, "不动配置", False)
    os.makedirs(绝对(根, 配["任务卡目录"]), exist_ok=True)
    os.makedirs(os.path.join(根, "工具包"), exist_ok=True)
    初始化板仓库(绝对(根, 配["任务卡目录"]), 配)
    for 名, 内容 in (("规矩.md", 规矩文本), ("手册.md", 手册文本), ("进度.md", 进度文本), ("决定记录.md", 决定文本)):
        路径 = os.path.join(根, 名)
        if not os.path.exists(路径):
            with open(路径, "w", encoding="utf-8", newline="\n") as f:
                f.write(内容)
            新建.append(名)
    if not os.path.exists(配置路径(根)):
        写配置(根, {})
        新建.append("工具包/配置.json")
    仓库 = 绝对(根, 配["仓库目录"])
    当前 = 跑git(仓库, "symbolic-ref", "--short", "-q", "HEAD", 允许缺git=True)
    if 当前[0] == 0 and 当前[1] and 配["主分支"] != 当前[1] and 跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 配["主分支"], 允许缺git=True)[0] != 0:
        if 不动配置:
            print("提示：配置里的「主分支」是「%s」，但仓库当前在「%s」；要对上就改 工具包/配置.json。" % (配["主分支"], 当前[1]))
        else:
            写配置(根, {"主分支": 当前[1]})  # 仓库里没有配置写的那个分支：改成当前分支（新仓库的默认分支可能叫 master 等）
            print("主分支已按当前分支改成「%s」。" % 当前[1])
    忽略 = 加忽略(根, 配)
    print("初始化完成。新建：%s" % ("、".join(新建) if 新建 else "无（都已存在，没有覆盖）"))
    print("已写进 .gitignore：%s" % ("、".join(忽略) if 忽略 else "无（已有）"))
    if 板远端(配):
        print("任务卡目录已接上板远端：%s（任务卡在这个仓库里同步，不进你的代码仓库）。" % 板远端(配))
    测 = 配["测试命令"] if 不动配置 else 自动认配置(根, 配, not getattr(a, "不试跑", False), not getattr(a, "静默提示", False))
    if str(测).strip() == 默认配置["测试命令"] and not getattr(a, "静默提示", False):
        print("下一步：把 工具包/配置.json 里的「测试命令」改成你自己的（一条通过就退出码 0 的命令），再提交一次：git add 工具包 规矩.md 手册.md 进度.md 决定记录.md .gitignore，然后 git commit。")

def 下个编号(目录):
    最大 = 0
    for c in os.listdir(目录):
        if re.match(r"^\d+\.md$", c):
            最大 = max(最大, int(c[:-3]))
    计数 = os.path.join(目录, ".编号")
    try:
        with open(计数, encoding="utf-8") as f:
            最大 = max(最大, int(f.read().strip() or 0))
    except (OSError, ValueError):
        pass
    n = 最大 + 1
    with open(计数, "w", encoding="utf-8") as f:
        f.write(str(n))
    return "%03d" % n

最晚格式 = re.compile(r"\d{4}-\d\d-\d\d [0-9][0-9]:[0-9][0-9]( [+-][0-9][0-9]:[0-9][0-9])?")

def 最晚有效(文本):
    return bool(文本) and bool(解析时间(文本)) and bool(最晚格式.fullmatch(文本.strip()))

def 默认最晚():
    """不填最晚时，建议的是三天后的 18:00，带上本机的时区偏移（和程序自己写的时间格式一样）。"""
    return 时间串((现在() + dt.timedelta(days=3)).replace(hour=18, minute=0))

def 问卡(a, 读=None):
    """建卡不带标题、又在终端里：一步一步问标题、怎么算做完、最晚、原话（原话空就问来源），填进 a。命令行里已经给了的不再问、也不覆盖。
    校验和带参数时一样（至少一条验收、最晚格式对、原话和来源至少一样）。读 是「读(提示)→字符串」的函数，默认 input；输入流到头了就拒建。"""
    def 问(提示, 允许到头=False):
        答 = 问一行(提示, 读)
        if 答 is None:
            if 允许到头:
                return ""
            raise 板错误("拒建：输入中断了，没建卡。", 码["参数"])
        return 答
    步 = [0]
    def 序():
        步[0] += 1
        return "%d. " % 步[0]
    print("建一张卡，回答几个问题：")
    while True:
        标题 = 展平(问(序() + "标题（这件事叫什么）："))
        if 标题:
            break
        步[0] -= 1
        print("   标题不能空。")
    a.标题 = 标题
    if not [x for x in (a.验收 or []) if x and x.strip()]:
        print(序() + "怎么算做完？一行写一条（跑哪条命令、看到什么），写完空一行结束。至少写一条。")
        验收 = []
        while True:
            行 = 展平(问("   > ", 允许到头=bool(验收)))
            if 行:
                验收.append(行)
            elif 验收:
                break
            else:
                print("   至少要写一条：说不清怎么算做完，就说明这件事还没想清楚。")
        a.验收 = 验收
    if not a.最晚:
        默认 = 默认最晚()
        前缀 = 序()
        while True:
            答 = 问(前缀 + "最晚什么时候交？直接回车就是 %s：" % 默认) or 默认
            if 最晚有效(答):
                break
            print("   格式要是 YYYY-MM-DD HH:MM，比如 %s。" % 默认)
        a.最晚 = 答.strip()
    if not 展平(a.原话 or ""):
        a.原话 = 展平(问(序() + "你的原话（可以空，直接回车）：")) or None
    if not 展平(a.原话 or "") and not 展平(getattr(a, "来源", None) or ""):
        while True:
            来 = 展平(问(序() + "来源（为什么做这件事，一句话；原话和来源至少写一样）："))
            if 来:
                break
            print("   原话和来源至少写一样，不然这张卡过不了检查。")
        a.来源 = 来

def 命令_建卡(a, 根, 配, 读=None):
    目录 = 卡目录(根, 配)
    if not a.标题:
        if 读 is None and not 是交互():
            raise 板错误("拒建：缺标题。写成：建卡 \"标题\" --验收 \"怎么算做完\" --最晚 \"YYYY-MM-DD HH:MM\"。"
                      "（在终端里直接运行 建卡、不带标题，会一步一步问你。）", 码["参数"])
        问卡(a, 读)
    验收 = [展平(x) for x in (a.验收 or []) if x and x.strip()]
    if not 验收:
        raise 板错误("拒建：缺验收标准。用 --验收 写怎么算做完（跑哪条命令、看到什么）。", 码["参数"])
    if not a.最晚:
        raise 板错误("拒建：缺最晚时间。用 --最晚 \"YYYY-MM-DD HH:MM\" 写最晚什么时候交。", 码["参数"])
    优先级 = a.优先级 or "P2"
    for 错, 信息 in ((not 最晚有效(a.最晚), "--最晚 的格式要是 YYYY-MM-DD HH:MM，比如 2026-01-31 18:00"),
                    (not 展平(a.标题), "标题不能空"), (优先级 not in 优先级集, "优先级只能是 P0 到 P3"),
                    (a.活类 and a.活类 not in 活类集, "活类只能是：" + "、".join(活类集))):
        if 错:
            raise 板错误("拒建：%s。" % 信息, 码["参数"])
    阻塞, 坏1 = 引用(卡("", {"x": a.阻塞于 or ""}, ""), "x")
    父, 坏2 = 引用(卡("", {"x": a.父卡 or ""}, ""), "x")
    if 坏1 + 坏2:
        raise 板错误("拒建：--阻塞于 / --父卡 要写卡号（比如 001），认不出：%s。" % "、".join(坏1 + 坏2), 码["参数"])
    def 动作():
        已有 = {c.编号 for c in 全部卡(目录)}
        for 号 in 阻塞 + 父:
            if 号 not in 已有:
                raise 板错误("拒建：引用的卡 %s 不存在。" % 号)
        编号 = 下个编号(目录)
        头 = {"编号": 编号, "标题": 展平(a.标题), "活类": a.活类 or "", "优先级": 优先级, "状态": "待做",
              "负责": "", "开工": "", "预计完成": a.最晚.strip(), "最后进展": "", "证据": "", "阻塞于": " ".join(阻塞)}
        if 父:
            头["父卡"] = 父[0]
        头["老板原话"] = 展平(a.原话)
        if a.等生效:
            头["等生效"] = 展平(a.等生效)
        if a.人工放行:
            头["人工放行"] = "是"
        来源 = ""
        if not 头["老板原话"]:
            来源 = "来源: %s\n\n" % (展平(a.来源) or "〈待补：老板原话 / 路线图第 N 条 / 线上报错的位置，三选一〉")
        体 = "## 任务\n\n%s- 做成什么样：见验收标准\n- 背景：\n- 在哪做：\n- 不要动：\n- 回退办法：\n\n## 验收标准\n\n%s\n\n## 进展记录\n" % (
            来源, "\n".join("- " + x for x in 验收))
        c = 卡(os.path.join(目录, 编号 + ".md"), 头, 体)
        加进展(c, "板", "建卡", 现在())
        c.头["最后进展"] = ""
        c.存()
        return 编号, 头, 来源, c.路径
    编号, 头, 来源, 路径 = 事务(目录, 配, lambda r: "建卡 %s" % r[0], 动作)
    print("已建卡 %s：%s\n文件：%s" % (编号, 头["标题"], 路径))
    if 来源 and "〈" in 来源:
        print("提醒：这张卡还没有来源，检查会报；用 --原话 或 --来源 补上。")
    if 优先级 == "P0":
        print("提醒：P0 要在卡里写明挤掉哪件（或写「不挤」）。")

def 命令_领卡(a, 根, 配):
    目录 = 卡目录(根, 配)
    工位 = 核工位名(取工位(a))
    t = 现在()

    def 动作():
        卡们 = 全部卡(目录)
        按号 = {c.编号: c for c in 卡们}
        在做 = [c for c in 卡们 if c.取("状态") == "在做"]
        我的 = [c for c in 在做 if c.取("负责") == 工位]
        if 我的:
            raise 板错误("拒领：工位「%s」手上已有在做的卡 %s，一个工位同一时刻只做一张。" % (工位, 我的[0].编号), 码["已有"])
        if len(在做) >= int(配["在做上限"]):
            raise 板错误("拒领：全板在做的卡已有 %d 张，到了上限 %s。先做完手上的再领。" % (len(在做), 配["在做上限"]), 码["上限"])
        可领, 挡住 = [], 0
        for c in 卡们:
            if c.取("状态") != "待做":
                continue
            不早于 = 解析时间(c.取("不早于"))
            # 退回待做、负责人不变的卡：无进展小时数之内只留给原工位，过了谁都能领
            留给别人 = c.取("负责") not in ("", 工位) and 解析时间(c.取("最后进展") or c.取("开工")) and 停滞小时(c, t) <= float(配["无进展小时数"])
            if 留给别人 or not 验收有效(c) or 被阻塞(c, 按号) or 引用(c, "父卡")[1] or (不早于 and t < 不早于):
                挡住 += 1
                continue
            可领.append(c)
        if not 可领:
            return None, 挡住, "", ""
        c = sorted(可领, key=lambda x: (优先级序(x), int(x.编号)))[0]
        旧支, 新支 = 卡上分支(c), "%s-%s" % (工位, c.编号)
        余 = re.sub(r"^分支 [^；\s]+；?", "", c.取("证据"))
        c.头.update({"状态": "在做", "负责": 工位, "开工": 时间串(t), "证据": 单行("分支 " + 新支 + ("；" + 余 if 余 else ""), 300)})
        加进展(c, 工位, "领卡，工作分支：" + 新支, t)
        c.存()
        return c, 挡住, 旧支, 新支
    c, 挡住, 旧支, 新支 = 事务(目录, 配, lambda r: "领卡 %s" % r[0].编号, 动作)
    if not c:
        print("没有可领的卡（待做的卡里有 %d 张因缺验收标准、被阻塞、字段认不出或没到时间暂时不能领；运行 检查 看原因）。\n请等待 %s 分钟后再运行 领卡。" % (挡住, 配["等待分钟数"]))
        return 码["无卡"]
    仓库 = 绝对(根, 配["仓库目录"])
    有 = lambda 名: 跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 名, 允许缺git=True)[0] == 0
    起点 = "" if 有(新支) else (旧支 if 旧支 and 旧支 != 新支 and 有(旧支) else 配["主分支"])
    print("领到卡 %s：%s\n文件：%s\n优先级：%s　预计完成：%s" % (c.编号, c.取("标题"), c.路径, c.取("优先级") or "P2", c.取("预计完成")))
    print("验收标准：\n" + 取段(c.体, "验收标准").strip())
    print("这张卡的工作分支：%s（已记进卡的证据）。建自己的工作区，照下面这条命令；不要强行让同一条分支在两处同时检出：" % 新支)
    print('git -C "%s" worktree add "%s" %s' % (仓库, os.path.join(工作区根(根, 配), 新支), "-b %s %s" % (新支, 起点) if 起点 else 新支))
    if 起点 and 起点 == 旧支:
        print("提示：这张卡以前是「%s」的，上面是从他的分支另开一条新分支，他已提交的内容都在里面；以后只在新分支上干。" % 旧支)
    远 = str(配.get("代码远端") or "").strip()
    if 远:
        print("配了「代码远端」：做完、交卡之前，把分支推上去（验收的电脑从那里取）：")
        print('git -C "%s" push -u %s %s' % (仓库, 远, 新支))
    return 0

def 命令_进展(a, 根, 配):
    目录, 工位 = 卡目录(根, 配), 取工位(a)
    if not 展平(a.内容):
        raise 板错误("进展内容不能空：写「做到哪；下一步是什么」。", 码["参数"])
    def 动作():
        c = 取卡(目录, a.编号)
        核对本人(c, 工位)
        加进展(c, 工位, a.内容, 现在())
        c.存()
        return c
    c = 事务(目录, 配, "进展 %s" % 规范编号(a.编号), 动作)
    print("已记进展：%s" % c.编号)

def 命令_交卡(a, 根, 配):
    目录, 工位 = 卡目录(根, 配), 取工位(a)
    if not 展平(a.证据):
        raise 板错误("拒交：缺证据。用 --证据 写分支名、测试输出要点或截图路径。", 码["参数"])
    def 动作():
        c = 取卡(目录, a.编号)
        核对本人(c, 工位)
        分支 = 展平(a.分支) or 卡上分支(c)  # 没写 --分支就沿用领卡时记在卡上的
        核对分支不是别卡的(目录, c.编号, 分支)
        证据 = ("分支 %s；" % 分支 if 分支 else "") + 展平(a.证据)  # 分支名记在证据最前面，换工位接手时照它找分支
        c.头.update({"状态": "待合并", "证据": 单行(证据, 300), "交卡标记": os.urandom(6).hex()})  # 每次交卡换一个随机串，合并提交里会带上它
        加进展(c, 工位, "交卡，待合并。证据：" + 证据, 现在())
        c.存()
        return c
    c = 事务(目录, 配, "交卡 %s" % 规范编号(a.编号), 动作)
    print("卡 %s 已交，状态：待合并" % c.编号)

def 命令_改状态(a, 根, 配):
    目录, 工位 = 卡目录(根, 配), 取工位(a, False)
    if a.状态 not in 状态集:
        raise 板错误("状态只能是：%s" % "、".join(状态集), 码["参数"])
    if a.状态 == "在做":
        raise 板错误("要改成在做请用 领卡。", 码["参数"])
    def 动作():
        c = 取卡(目录, a.编号)
        if c.取("状态") == "在做" and 工位 != c.取("负责"):
            raise 板错误("拒绝：卡 %s 正在做，负责人是「%s」，只有他能改（用 --工位 带上工位名）。你是「%s」。想让别人接手，用 收回。"
                      % (c.编号, c.取("负责") or "无人", 工位 or "没写工位"), 码["状态"])
        if a.状态 == "完成" and c.取("人工放行") == "是" and not a.老板亲自放行:
            raise 板错误("拒绝：卡 %s 写了「人工放行: 是」，改成完成要老板本人看过后，自己加 --老板亲自放行。" % c.编号, 码["需放行"])
        原 = c.取("状态")
        if a.原状态 and 原 != a.原状态:
            raise 板错误("没改：卡 %s 现在是「%s」，不是「%s」了。" % (c.编号, 原, a.原状态), 码["状态"])
        c.头["状态"] = a.状态
        if a.清负责:
            c.头["负责"], c.头["开工"] = "", ""
        加进展(c, c.取("负责") or 工位 or "板", "状态 %s → %s。%s" % (原, a.状态, a.说明 or ""), 现在())
        c.存()
        return c, 原
    c, 原 = 事务(目录, 配, "改状态 %s → %s" % (规范编号(a.编号), a.状态), 动作)
    print("卡 %s：%s → %s" % (c.编号, 原, a.状态))
    if a.状态 in ("等老板", "卡住"):
        通知(配, "卡 %s「%s」改成了「%s」：%s" % (c.编号, c.取("标题"), a.状态, 展平(a.说明) or "没写说明"))

def 命令_收回(a, 根, 配):
    目录 = 卡目录(根, 配)
    t, 小时 = 现在(), float(配["无进展小时数"])
    def 动作():
        收回 = []
        for c in 全部卡(目录):
            if c.取("状态") == "在做" and 停滞小时(c, t) > 小时 and c.有头 and not 有效歇到(c, t, 配):  # 写着还在歇（用量到顶）的卡不收
                原 = c.取("负责") or "无人"
                c.头.update({"状态": "待做", "负责": "", "开工": ""})
                加进展(c, "板", "收回：超过 %s 小时没有新进展，退回待做（原负责 %s）" % (配["无进展小时数"], 原), t)
                c.存()
                收回.append(c.编号)
        return 收回
    收回 = 事务(目录, 配, lambda r: "收回 %s" % "、".join(r), 动作)
    print("收回 %d 张：%s" % (len(收回), "、".join(收回)) if 收回 else "没有要收回的卡。")

def 跑git(仓库, *参数, 允许缺git=False):
    try:
        r = subprocess.run(["git", "-C", 仓库, "-c", "core.quotepath=false"] + list(参数), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError:
        if 允许缺git:
            return 127, ""
        raise 板错误("找不到 git，合并需要先安装 git。")
    return r.returncode, r.stdout.decode("utf-8", "replace").strip()

def 杀树(p):
    try:
        if os.name == "posix":
            os.killpg(p.pid, signal.SIGKILL)
        else:  # Windows：连孙进程一起杀
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p.kill()
    except OSError:
        pass

def 跑测试(命令, 目录, 超时):
    额外 = {"start_new_session": True} if os.name == "posix" else {}
    with tempfile.TemporaryFile() as f:  # 输出写进文件，不用管道：测试命令留了后台程序时，管道要等到后台的也退出才算读完
        p = subprocess.Popen(命令, shell=True, cwd=目录, stdout=f, stderr=subprocess.STDOUT, **额外)
        try:
            码值, 尾巴 = p.wait(timeout=超时), ""
        except subprocess.TimeoutExpired:
            码值, 尾巴 = 124, "\n测试超过 %d 秒，已终止" % 超时
        finally:  # 正常结束、超时、被 Ctrl+C 或终止信号打断都收一遍：留在后台的程序用的是马上要删的临时工作区
            杀树(p)
            p.wait()
        f.seek(0)
        return 码值, f.read().decode("utf-8", "replace") + 尾巴

def 合并锁过期秒(超时):
    return 2 * 超时 + 300  # 最坏：分支和主线两次测试都跑满，再加建、删工作区和 git 操作的时间

def 检出主分支的目录(仓库, 主):
    _, 出 = 跑git(仓库, "worktree", "list", "--porcelain")
    当前 = None
    for 行 in 出.splitlines():
        if 行.startswith("worktree "):
            当前 = 行[len("worktree "):]
        elif 行.strip() == "branch refs/heads/" + 主:
            return 当前
    return None

def 改卡(目录, 配, 编号, 改, 说明="改卡"):
    def 动作():
        c = 取卡(目录, 编号)
        改(c)
        c.存()
    事务(目录, 配, "%s %s" % (说明, 编号), 动作)

def 已并入主线(仓库, 主, 要合, 标记):
    """上一次合并其实成功了（代码已进主线）、只是后来写板失败：只认「本卡最近一次交卡之后、合并命令做出来的」那个合并提交：
    它的说明里带着卡上现在的交卡标记（随机串），而且它的第二个父提交正是这条分支现在的末端。
    别的（手工合并、旧卡、同号新卡、合并之后分支又有新提交）都不认。"""
    随机 = 标记.split(" ")[0]
    if not 随机:
        return ""
    末端 = 跑git(仓库, "rev-parse", 要合)[1]
    for 行 in 跑git(仓库, "log", "refs/heads/" + 主, "--merges", "--fixed-strings", "--grep=交卡标记 " + 随机, "-n", "5", "--format=%H %P")[1].splitlines():
        部分 = 行.split()
        if len(部分) >= 3 and 部分[2] == 末端:
            return 部分[0]
    return ""

def 推进主分支(仓库, 主, 新, 旧):
    检出 = 检出主分支的目录(仓库, 主)
    if 检出:  # 不先判断脏不脏：交给 git 的 --ff-only，会被覆盖的改动它自己拒绝，不重叠的它原样保留
        return 跑git(检出, "merge", "--ff-only", "--no-overwrite-ignore", 新)
    return 跑git(仓库, "update-ref", "refs/heads/" + 主, 新, 旧)

远端命名空间 = "refs/remotes/板代码远端/"

def 曾经是(仓库, 分支引用, 提交):
    """这条分支以前是不是停在这个提交上（查本机 git 记的流水）：是，那个提交就只是它的旧版，没有别处独有的改动。"""
    return 提交 in 跑git(仓库, "log", "-g", "--format=%H", 分支引用, "--")[1].split()

def 命令_合并(a, 根, 配):
    目录, 工位 = 卡目录(根, 配), 取工位(a, False)
    仓库, 主, 分支 = 绝对(根, 配["仓库目录"]), 配["主分支"], a.分支
    编号 = 规范编号(a.编号)
    if 分支 == 主:
        raise 板错误("--分支 不能是主分支 %s。" % 主, 码["参数"])
    超时 = int(配["测试超时秒"])
    if str(配["测试命令"]).strip() == 默认配置["测试命令"]:
        raise 板错误("拒合：「测试命令」还是初始化时的默认值（它会故意失败）。到 工具包/配置.json 把「测试命令」改成你自己的那一条。卡没动。", 码["默认命令"])
    远 = str(配.get("代码远端") or "").strip()
    with 锁(os.path.join(目录, ".合并.锁"), 过期秒=合并锁过期秒(超时)):
        同步板(目录, 配, 必须=True)
        c = 取卡(目录, 编号)
        if c.取("状态") != "待合并" and not (c.取("状态") == "等老板" and a.老板亲自放行):
            raise 板错误("拒合：卡 %s 的状态是「%s」，要先由负责的工位交卡变成待合并。" % (编号, c.取("状态")), 码["状态"])
        if 工位 and 工位 == c.取("负责"):
            raise 板错误("拒合：写这张卡的工位「%s」不合自己的卡，请交给验收窗口。" % 工位, 码["状态"])
        if c.取("人工放行") == "是" and not a.老板亲自放行:
            raise 板错误("拒合：卡 %s 的卡头写了「人工放行: 是」，不自动合。要老板本人看过以后，由老板自己加 --老板亲自放行 再运行。" % 编号, 码["需放行"])
        核对分支不是别卡的(目录, 编号, 分支)
        t = 现在()

        def 记(文本, 状态="", 证据="", 附=()):
            def f(x):
                x.头.update({k: v for k, v in (("状态", 状态), ("证据", 单行(证据, 300) if 证据 else "")) if v})
                加进展(x, "板", 文本, t, 附)
            改卡(目录, 配, 编号, f, "合并")

        def 拦(文本, 状态="待做", 附=(), 屏=None, 退出=码["没过关"]):
            记(文本, 状态, 附=附)  # 没过关：退回待做，负责人不变（状态传空则不改状态）
            raise 板错误(屏 or 文本, 退出)

        按号 = {x.编号: x for x in 全部卡(目录)}
        if 被阻塞(c, 按号):
            记("合并暂停：这张卡叠在别的卡上，那些卡还没完成，先等着")
            raise 板错误("拒合：卡 %s 的「阻塞于」（%s）还没完成，先合那几张。" % (编号, c.取("阻塞于")), 码["状态"])
        if 跑git(仓库, "rev-parse", "--git-dir")[0] != 0:
            raise 板错误("「仓库目录」（%s）不是 git 仓库。到 工具包/配置.json 改「仓库目录」。" % 仓库, 码["找不到"])
        if 跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 主)[0] != 0:
            raise 板错误("仓库里没有主分支「%s」。到 工具包/配置.json 把「主分支」改成你仓库真正的主分支名（当前分支：%s）。"
                      % (主, 跑git(仓库, "symbolic-ref", "--short", "-q", "HEAD")[1] or "没有"), 码["找不到"])
        if 跑git(仓库, "check-ref-format", "refs/heads/" + 分支)[0] != 0:  # 比如「甲-001~0」：指得到提交，但不是分支名
            raise 板错误("找不到分支「%s」：这不是分支名。" % 分支, 码["找不到"])
        要合 = "refs/heads/" + 分支  # 这次合哪个提交：平常就是本机这条分支的末端
        if 远:  # 配了代码远端：先取最新的远端分支；本地没有这条分支就从远端建；本机主分支落后就先追上
            if 跑git(仓库, "fetch", "-q", 远, "+refs/heads/*:" + 远端命名空间 + "*")[0]:
                raise 板错误("代码远端连不上（%s），这次没合，卡没动。网通了再运行一次。" % 远, 码["远端"])
            远分支, 远主 = 远端命名空间 + 分支, 远端命名空间 + 主
            有远 = lambda 名: 跑git(仓库, "rev-parse", "--verify", "-q", 名)[0] == 0
            if 有远(远分支):
                if 跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 分支)[0] != 0:
                    跑git(仓库, "branch", 分支, 远分支)
                else:
                    本机, 远端上 = 跑git(仓库, "rev-parse", "refs/heads/" + 分支)[1], 跑git(仓库, "rev-parse", 远分支)[1]
                    是祖先 = lambda 前, 后: 跑git(仓库, "merge-base", "--is-ancestor", 前, 后)[0] == 0
                    # 哪边更新：一边包含另一边，或者一边以前就停在另一边那个提交上（改写、强推过，旧的那份没有自己的改动）
                    本机新 = 是祖先(远端上, 本机) or 曾经是(仓库, "refs/heads/" + 分支, 远端上)
                    远端新 = 是祖先(本机, 远端上) or 曾经是(仓库, 远分支, 本机) or 曾经是(仓库, "refs/remotes/%s/%s" % (远, 分支), 本机)
                    if 本机 != 远端上 and 本机新 == 远端新:
                        raise 板错误("分支「%s」在本机（%s）和远端（%s）对不上，看不出该合哪一份，这次没合，卡和主分支都没动。多半是有人改写或退回过它，另一边还留着没推、没取的改动。\n"
                                  "先让两边一样，再重新运行合并：两份都要，就在这条分支的文件夹里运行 git merge %s，合到一起再推上去；只要其中一份，就让另一边改成跟它一样。" % (分支, 本机[:7], 远端上[:7], 远端上[:7]), 码["分支"])
                    if 本机 != 远端上 and 远端新:
                        要合 = 远端上
                        if "branch refs/heads/" + 分支 not in 跑git(仓库, "worktree", "list", "--porcelain")[1].splitlines():
                            跑git(仓库, "update-ref", "refs/heads/" + 分支, 远端上)  # 有人正开着这条分支的文件夹就不挪：挪了，他下次提交会把新版冲掉
            if 有远(远主) and 跑git(仓库, "merge-base", "--is-ancestor", "refs/heads/" + 主, 远主)[0] == 0:
                老, 新远 = 跑git(仓库, "rev-parse", "refs/heads/" + 主)[1], 跑git(仓库, "rev-parse", 远主)[1]
                码值, 出 = (0, "") if 老 == 新远 else 推进主分支(仓库, 主, 新远, 老)
                if 码值:
                    raise 板错误("本机主分支落后于远端，想先追上远端，git 拒绝了：\n%s\n先自己处理，再重新运行合并。卡没动。" % 出, 码["推不进"])
        if 跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 分支)[0] != 0:
            raise 板错误("找不到分支「%s」（仓库：%s）。" % (分支, 仓库), 码["找不到"])
        if 跑git(仓库, "rev-list", "--count", "refs/heads/%s..%s" % (主, 要合))[1] == "0":
            已有 = 已并入主线(仓库, 主, 要合, c.取("交卡标记"))
            if 已有:  # 重跑：上次代码已经进了主线，只是写板失败。补记完成，不退回
                终 = "等生效" if c.取("等生效") else "完成"
                记("补记：分支 %s 早已并入 %s（合并提交 %s），上一次合并写板失败，这次只补写；卡进入%s" % (分支, 主, 已有[:7], 终), 终,
                   "合并提交 %s；分支 %s；补记（上一次合并已进主线，写板失败）" % (已有[:7], 分支))
                print("补记完成：分支 %s 早已并入 %s（合并提交 %s），卡 %s 进入「%s」。" % (分支, 主, 已有[:7], 编号, 终))
                return 0
            拦("合并没做：分支上没有新提交", 屏="分支上没有新提交：「%s」相对 %s 没有新的提交，不合，卡已退回待做。先在工作区里提交改动。" % (分支, 主))
        码值, 旧 = 跑git(仓库, "rev-parse", "refs/heads/" + 主)
        if 码值:
            raise 板错误("读主分支的提交失败：" + 旧, 码["工作区"])
        临时们 = []

        def 新工作区(提交):  # 每一遍测试都在一份从指定提交新建的独立临时工作区里跑，不在同一份里来回切换
            try:
                路径 = tempfile.mkdtemp(prefix="板合并-")
            except OSError as e:
                raise 板错误("建临时目录失败：%s" % e, 码["工作区"])
            临时们.append(路径)
            码值, 出 = 跑git(仓库, "worktree", "add", "--detach", 路径, 提交)
            if 码值:
                raise 板错误("建临时工作区失败：" + 出, 码["工作区"])
            return 路径

        try:
            临时 = 新工作区(旧)
            身份 = []
            for 项, 值 in (("user.name", "板"), ("user.email", "board@localhost")):
                if not 跑git(临时, "config", 项)[1]:
                    身份 += ["-c", "%s=%s" % (项, 值)]
            码值, 出 = 跑git(临时, *(身份 + ["merge", "--no-ff", "--no-edit", "-m", "合并卡 %s：%s\n\n交卡标记 %s" % (编号, c.取("标题"), c.取("交卡标记").split(" ")[0]), 要合]))
            if 码值:
                跑git(临时, "merge", "--abort")
                拦("合并没过关：和主分支有冲突，主分支没动，卡退回待做", 附=出.splitlines()[-20:], 屏="合并没过关：和主分支有冲突。主分支没动，卡已退回待做（负责人不变）。")
            码值, 新 = 跑git(临时, "rev-parse", "HEAD")
            if 码值:
                raise 板错误("读合并结果的提交失败：" + 新, 码["工作区"])
            码值, 出 = 跑测试(展开测试命令(配["测试命令"]), 临时, 超时)

            if 码值 != 0:
                尾 = 出.splitlines()[-20:]
                主码 = 跑测试(展开测试命令(配["测试命令"]), 新工作区(旧), 超时)[0]  # 先在主线上用同样的命令、同样的超时也跑一遍，分清是分支的问题还是机器的问题
                if 主码 == 124:  # 主线也超时：多半是机器太慢，一时的毛病，不退回待做，也不当成测试红
                    记("合并暂停：测试超过 %d 秒被终止，主线上同样的测试也超时（多半是机器太慢），不当成测试红，卡仍是待合并，稍后重试。输出最后几行：" % 超时, 附=尾)
                    raise 板错误("测试超过 %d 秒被终止，主线上同样的测试也超时（多半是机器太慢）。没当成测试红：主分支没动，卡还是待合并；把配置里的「测试超时秒」调大再来。" % 超时, 码["暂失"])
                if 主码 != 0:  # 主线本身就红
                    通知(配, "主线本身测试红了，合并已停（卡 %s 改成卡住）。先修主线，再把这张卡改回待合并。" % 编号)
                    拦("合并暂停：主线本身测试不过，先修主线（同一条测试命令在主分支上也红）。分支上的测试输出最后 20 行：",
                      "卡住", 尾, "主线本身测试不过，先修主线。卡已改成卡住，合并先停下，不要再合别的卡。分支上的测试输出最后几行：\n" + "\n".join(尾), 码["主线红"])
                if 码值 == 124:  # 主线在同样的时间里跑完且是绿的：是分支的测试自己写成了死循环或太慢
                    拦("合并没过关：测试超时，主线同样的测试没超时（分支的测试多半写成了死循环或太慢），主分支没动，卡退回待做。输出最后 20 行：", 附=尾,
                      屏="测试超时，主线同样的测试没超时：分支的测试多半有死循环或太慢。主分支没动，卡已退回待做（负责人不变）。输出最后几行：\n%s" % "\n".join(尾))
                拦("合并没过关：测试退出码 %d，主分支没动，卡退回待做。输出最后 20 行：" % 码值, 附=尾,
                  屏="测试没过（退出码 %d），主分支没动，卡已退回待做（负责人不变）。输出最后几行：\n%s" % (码值, "\n".join(尾)))
            if 新 != 旧:
                推过, 警告 = False, ""
                if 远:  # 先推远端：远端主分支如果在别处前进过会被拒（不强推），这时本机主分支和卡都不动
                    码值, 出 = 跑git(仓库, "push", "-q", 远, "%s:refs/heads/%s" % (新, 主))
                    if 码值:
                        记("合并暂停：测试通过，但推不进代码远端的 %s，git 的原话：%s" % (主, 单行(出, 300)))
                        raise 板错误("推不进代码远端的 %s（多半是别处刚推过）。主分支和卡都没动，git 的原话：\n%s\n先把远端的主分支取回本机，再重新运行合并。" % (主, 出), 码["推不进"])
                    推过 = True
                码值, 出 = 推进主分支(仓库, 主, 新, 旧)
                if 码值 and 推过:
                    警告 = "远端的 %s 已推进，但本机主分支没动，git 的原话：%s。先处理那几个文件，再运行 git merge --ff-only 把本机追上。" % (主, 单行(出, 200))
                    print("提醒：" + 警告, file=sys.stderr)
                elif 码值:
                    记("合并暂停：测试通过但主分支没推进，git 的原话：%s" % 单行(出, 300))
                    raise 板错误("主分支没推进，卡的状态没变。git 的原话：\n%s\n多半是主分支所在的文件夹里，有未提交的改动正好在这次合并要改的文件上，git 为了保住它们拒绝了；"
                              "先自己处理那几个文件，再重新运行合并。也可能只是主分支刚前进，直接重试。" % 出, 码["推不进"])
            终 = "等生效" if c.取("等生效") else "完成"
            记("合并完成：分支 %s 并入 %s，提交 %s，测试通过；卡进入%s" % (分支, 主, 新[:7], 终), 终,
               "合并提交 %s；分支 %s；测试命令退出码 0" % (新[:7], 分支))
            print("合并完成：%s %s → %s，卡 %s 进入「%s」。" % (主, 旧[:7], 新[:7], 编号, 终))
            return 0
        finally:
            for 路径 in 临时们:
                跑git(仓库, "worktree", "remove", "--force", 路径)
                强删(路径)
            跑git(仓库, "worktree", "prune")

# ---------- 提示词：把模板里的空填好 ----------
留给AI的空 = ("〈卡号〉", "〈分支名〉")
提示词类型 = ("工位循环", "验收窗口")

def 提示词模板(名):
    路径 = os.path.join(脚本目录, "提示词", 名 + ".md")
    try:
        with open(路径, encoding="utf-8-sig") as f:
            文 = f.read()
    except OSError:
        raise 板错误("找不到提示词模板：%s（工具包/提示词/ 文件夹被动过吗？）" % 路径)
    m = re.search(r"##\s*提示词（从这里开始复制）.*?```text\n(.*?)\n```", 文, re.S)
    if not m:
        raise 板错误("提示词模板 %s 里找不到「提示词（从这里开始复制）」下面的那段代码块。" % 路径)
    return m.group(1)

def 提示词填空(根, 配, 类型, 名字):
    """把「工位循环」或「验收窗口」模板里要用户填的空都填好，只留 〈卡号〉〈分支名〉 给 AI 每一轮自己换。
    没配「代码远端」时，模板里带【代码远端】的几行整行去掉。"""
    if 类型 not in 提示词类型:
        raise 板错误("提示词只有两种：%s" % "、".join(提示词类型), 码["参数"])
    名字 = 名字.strip()
    if not 名字 or re.search(r"[\s'\"\\$`&|;<>()*?\[\]{}]", 名字):
        raise 板错误("名字不能空，也别带空格和引号、括号这类符号：%s" % (名字 or "（空）"), 码["参数"])
    有远端 = bool(str(配.get("代码远端") or "").strip())
    行们 = []
    for 行 in 提示词模板(类型).split("\n"):
        if "【代码远端】" in 行:
            if not 有远端:
                continue
            行 = 行.replace("【代码远端】", "")
        行们.append(行)
    文 = "\n".join(行们)
    工作区, 验收区 = 工作区根(根, 配), 工作区根(根, 配, "验收工作区根目录", "-验收区")
    代码 = 绝对(根, 配["仓库目录"])
    表 = {"〈工位名〉": 名字, "〈验收窗口名〉": 名字, "〈板命令〉": 板命令串(), "〈项目文件夹〉": 引(根), "〈代码仓库〉": 引(代码),
         "〈工作区根目录〉": 引(工作区), "〈验收工作区根目录〉": 引(验收区), "〈主分支名〉": str(配["主分支"]),
         "〈测试命令〉": 提示用命令(配["测试命令"]), "〈等待分钟数〉": str(配["等待分钟数"]), "〈代码远端名〉": str(配.get("代码远端") or "").strip()}
    for 空, 值 in 表.items():
        文 = 文.replace(空, 值)
    剩 = sorted(set(re.findall(r"〈[^〉\n]*〉", 文)) - set(留给AI的空))
    if 剩:
        raise 板错误("提示词里还有没填的空：%s（模板被改过？）" % "、".join(剩))
    return 文

def 复制到剪贴板(文):
    """能复制就复制，返回是否成功。Windows 上不自动复制：clip 对中文的编码拿不准，宁可不复制。"""
    if os.name == "nt":
        return False
    环境 = dict(os.environ, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")  # pbcopy 按系统语言解码，没设语言时中文会乱
    for 名, 参数 in (("pbcopy", []), ("wl-copy", []), ("xclip", ["-selection", "clipboard"])):
        路 = shutil.which(名)
        if not 路:
            continue
        try:
            r = subprocess.run([路] + 参数, input=文.encode("utf-8"), env=环境, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0:
            return True
    return False

def 命令_提示词(a, 根, 配):
    类型 = "验收窗口" if a.验收 else "工位循环"
    名 = (a.名字 or "").strip() or ("验收窗口" if a.验收 else "工位一")
    if not a.验收:
        核工位名(名)
    文 = 提示词填空(根, 配, 类型, 名)
    if str(配["测试命令"]).strip() == 默认配置["测试命令"]:
        print("提示：「测试命令」还是默认值，先到 工具包/配置.json 改好，AI 才合得进去。", file=sys.stderr)
    print(文)
    if not a.不复制 and 是交互():
        if 复制到剪贴板(文 + "\n"):
            print("已复制，去 AI 窗口粘贴。", file=sys.stderr)
        else:
            print("没能自动复制：把上面的字选中复制，贴到 AI 窗口。", file=sys.stderr)

# ---------- 看板与检查 ----------
def 卡标记(c, t, 配):
    标 = []
    歇到 = 有效歇到(c, t, 配) if c.取("状态") == "在做" else None
    if 歇到:
        标.append("歇到 %s" % 时间串(歇到))  # 用量到顶歇着，不算停滞
    elif c.取("状态") == "在做" and 停滞小时(c, t) > float(配["无进展小时数"]):
        标.append("无进展 %.1f 小时" % 停滞小时(c, t))
    if 已逾期(c, t):
        标.append("已过最晚时间")
    return 标

def 卡摘要(c):
    部分 = ["%s [%s] %s" % (c.编号, c.取("优先级") or "P2", c.取("标题"))]
    if c.取("状态") == "在做":
        部分.append("负责 %s" % c.取("负责"))
        部分.append("最后进展 %s" % c.取("最后进展"))
    部分.append("最晚 %s" % c.取("预计完成"))
    return "　".join(部分)

def 命令_循环(a, 根, 配):
    sys.modules.setdefault("板", sys.modules[__name__])  # 让 循环.py 里 import 板 拿到的是同一个模块
    import 循环  # 同目录的 循环.py；放在这里导入，不用循环的人不需要它
    return 循环.运行(a, 根, 配)

def 有效歇到(c, t, 配):
    """卡头「到顶等到」还在将来、而且没远得离谱（晚于 现在 + 两种到顶里歇得最久的 + 1 小时，就是手滑写错了）才算还在歇；否则返回 None。"""
    歇到 = 解析时间(c.取("到顶等到"))
    return 歇到 if 歇到 and t < 歇到 <= t + 有效歇上限(配) else None

def 有效歇上限(配):
    return dt.timedelta(seconds=max(float(配["到顶歇多久分钟"]) * 60, float(配["周到顶歇多久小时"]) * 3600) + 3600)

def 读工位状态们(目录):
    """循环写在 任务卡/工位状态/ 里的每个工位的状态，跟着板远端同步；读不了的跳过。"""
    结果 = []
    文件夹 = os.path.join(目录, "工位状态")
    for 名 in sorted(os.listdir(文件夹)) if os.path.isdir(文件夹) else []:
        if 名.endswith(".json"):
            try:
                with open(os.path.join(文件夹, 名), encoding="utf-8-sig") as f:
                    结果.append((名[:-5], json.load(f)))
            except (OSError, ValueError):
                pass
    return 结果

def 命令_看板(a, 根, 配):
    目录, t = 卡目录(根, 配), 现在()
    最新 = 同步板(目录, 配)
    坏 = []
    卡们 = 全部卡(目录, 坏)
    分栏 = [(s, [c for c in 卡们 if c.取("状态") == s]) for s in 状态集]
    分栏.append(("状态不明", [c for c in 卡们 if c.取("状态") not in 状态集]))
    提示 = ("有 %d 个卡文件读不了，已跳过（运行 检查 看是哪几个）。" % len(坏) if 坏 else "") + ("" if 最新 else "注意：板远端连不上，这是本地的副本，不是最新。")
    if not 最新:
        print("注意：板远端连不上，下面用的是本地副本，不是最新。")
    md = ["# 看板", "", "生成时间：%s　共 %d 张卡　在做上限 %s　无进展 %s 小时算停滞　%s" % (时间串(t), len(卡们), 配["在做上限"], 配["无进展小时数"], 提示), ""]
    块 = []
    工位们 = 读工位状态们(目录)
    行们 = ["%s　%s%s%s%s" % (n, v.get("状态", "?"), "　卡 " + v["卡"] if v.get("卡") else "", "　歇到 " + v["歇到"] if v.get("歇到") else "",
                           "　（%s）" % v["原因"] if v.get("原因") else "") for n, v in 工位们]
    if 行们:
        md += ["## 工位（%d 个）" % len(行们), ""] + ["- " + x for x in 行们] + [""]
        块.append("<section><h2>工位（%d 个）</h2><ul>%s</ul></section>" % (len(行们), "".join("<li>%s</li>" % html.escape(x) for x in 行们)))
    for 栏, 列 in [x for x in 分栏 if x[1] or x[0] != "状态不明"]:
        md += ["## %s（%d 张）" % (栏, len(列)), ""] + ["- %s %s" % (卡摘要(c), "".join("【%s】" % x for x in 卡标记(c, t, 配))) for c in 列]
        md.append("" if 列 else "（没有）\n")
        项 = ['<li%s>%s%s</li>' % (' class="警"' if 卡标记(c, t, 配) else "", html.escape(卡摘要(c)),
                                 "".join("<b>%s</b>" % html.escape(x) for x in 卡标记(c, t, 配))) for c in 列]
        块.append("<section><h2>%s（%d 张）</h2><ul>%s</ul></section>" % (html.escape(栏), len(列), "".join(项) or "<li>没有</li>"))
    页 = ('<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"><title>看板</title><style>'
          'body{font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;margin:1.2em;background:#f6f6f4;color:#222}'
          '.栏{display:flex;gap:.8em;flex-wrap:wrap;align-items:flex-start}'
          'section{flex:1 1 15em;background:#fff;border:1px solid #ddd;border-radius:6px;padding:.4em .8em}'
          'h2{font-size:1em;border-bottom:1px solid #eee}ul{padding-left:1.1em}li{margin:.4em 0;font-size:.9em}'
          'li.警{color:#8a1c1c}b{margin-left:.5em;color:#b00020}</style></head>'
          '<body><h1>看板</h1><p>生成时间：%s　共 %d 张卡　%s</p><div class="栏">%s</div></body></html>\n' % (时间串(t), len(卡们), html.escape(提示), "".join(块)))
    for 名, 内容 in (("看板.md", "\n".join(md).rstrip("\n") + "\n"), ("看板.html", 页)):
        with open(os.path.join(根, 名), "w", encoding="utf-8", newline="\n") as f:
            f.write(内容)
    print("已生成：%s 和 %s" % (os.path.join(根, "看板.md"), os.path.join(根, "看板.html")))

def 命令_检查(a, 根, 配):
    坏 = []
    目录 = 卡目录(根, 配)
    if not 同步板(目录, 配):
        print("注意：板远端连不上，下面检查的是本地副本，不是最新。")
    卡们 = 全部卡(目录, 坏)
    号集 = {c.编号 for c in 卡们}
    问题 = ["卡 %s：文件读不了：%s" % (n[:-3], e) for n, e in 坏]
    for c in 卡们:
        缺 = [键 for 键 in ("编号", "标题", "状态", "预计完成") if not c.取(键)]
        缺 += [msg for 错, msg in (
            (not c.有头, "没有卡头（开头要有一对 --- 包着的「键: 值」几行）"),
            (c.取("状态") not in 状态集 + [""], "状态「%s」不在状态表里" % c.取("状态")),
            (c.取("预计完成") and not 解析时间(c.取("预计完成")), "预计完成格式要是 YYYY-MM-DD HH:MM"),
            (c.取("优先级") not in 优先级集 + [""], "优先级不是 P0 到 P3"),
            (c.取("活类") not in 活类集 + [""], "活类不在活类表里"),
            (c.取("编号") and c.取("编号") != os.path.basename(c.路径)[:-3], "编号和文件名对不上"),
            (not 来源有效(c), "来源（卡头「老板原话」或正文「来源:」）"),
            (not 验收有效(c), "验收标准"),
            (c.取("状态") == "在做" and not c.取("负责"), "状态是在做但负责为空"),
            (c.取("到顶等到") and not 解析时间(c.取("到顶等到")), "到顶等到「%s」格式不对，要像 2026-12-12 20:10 +08:00" % c.取("到顶等到")),
            (c.取("到顶等到") and 解析时间(c.取("到顶等到")) and 解析时间(c.取("到顶等到")) > 现在() + (有效歇上限(配)),
             "到顶等到「%s」远得离谱（超过现在加最长的歇多久再加 1 小时），收回和工位都不会按它算，请改掉或清空" % c.取("到顶等到"))) if 错]
        for 键 in ("阻塞于", "父卡"):
            号, 错值 = 引用(c, 键)
            缺 += ["字段「%s」的值「%s」认不出（要写卡号，比如 001；没有就留空）" % (键, x) for x in 错值]
            缺 += ["字段「%s」引用的卡 %s 不存在" % (键, x) for x in 号 if x not in 号集]
        if 缺:
            问题.append("卡 %s：缺或有问题：%s" % (c.编号, "；".join(缺)))
    print("\n".join(问题 + ["共 %d 处有问题。" % len(问题)]) if 问题 else "检查通过：%d 张卡。" % len(卡们))
    return 1 if 问题 else 0

# ---------- 初始化用的文本 ----------
规矩文本 = """# 规矩（一页，每次开工先读）

先写五条以内用起来；超过一页先删，不加。规矩只写怎么做，理由另记。

## 绝对不许做的

- AI 不转账、不付款；动钱的开关只有我能开。
- AI 不碰密钥，要用先问我。
- 遇到验证码、滑块、扫脸、实名核验，AI 不代过、不绕过：记下卡在哪，交给我。
- 不直接改主分支，只在自己的工作区副本里改，只推自己的分支。

## 每次必须做的

- 开工先读 规矩.md、手册.md、进度.md，再读要做的那张卡；在卡的第一条进展里写读了哪几份。
- 一次只做一张卡。每做完一步，用 进展 命令写一行：做到哪了，下一步是什么。
- 发现另一件事，另开一张小卡，不在这张卡里夹带。

## 做完怎么检查

- 对着卡上的验收标准逐条核对，每条都有证据：命令输出、截图或文件。
- 跑配置里的测试命令，退出码 0；用 交卡 命令交卡，把证据写进去。
- 另开一个只挑毛病、不动手改的验收窗口看一遍，由它用 合并 命令进主分支；写这张卡的工位不合自己的卡。

## 实在做不了才交给我

只有三类：动钱的；证明我是人的（验证码、扫脸、实名）；必须我本人到场、或只有我本人有的东西。
其余的 AI 做完再来回话，不把步骤丢给我。
"""

手册文本 = """# 手册（这个项目自己的做法）

写只属于这个项目、不常变的东西：代码在哪、怎么跑、怎么测、哪些文件不能动。进度写在 进度.md。
"""

进度文本 = """# 进度

保持在 150 行以内。每轮开工先读，收工前更新。

## 目标
## 在跑
## 卡住
## 下一步
"""

决定文本 = """# 决定记录

我拍过的板、否掉的建议，一事一行，格式：

日期 | 哪件事 | 我定了什么：照办 / 不做 / 先试一周 | 出现什么新情况再来问我

AI 要问我、要提建议之前，先查这里：同一件事定过的，照办，不再问。
有了新情况，或风险变大了，照样要提、照样要问。

## 记录

"""

def 造解析器():
    公共 = argparse.ArgumentParser(add_help=False)
    公共.add_argument("--根", help="板的根目录，默认是 工具包 的上一级")
    p = argparse.ArgumentParser(prog="板.py", description="任务板命令行：建卡、领卡、进展、交卡、收回、合并、看板、检查")
    子 = p.add_subparsers(dest="命令", metavar="子命令")
    子.required = True

    def 加(名, 说明, *参数):
        s = 子.add_parser(名, parents=[公共], help=说明, description=说明)
        for 项 in 参数:
            s.add_argument(*项[0], **项[1])
        return s

    加("初始化", "建任务卡文件夹、规矩.md、进度.md、决定记录.md、手册.md、配置.json；已有的不覆盖；配置还是默认值时自动认测试命令和 AI 命令",
       (["--不动配置"], {"action": "store_true", "help": "升级时用：配置.json 一个字都不动，也不自动认"}),
       (["--不试跑"], {"action": "store_true", "help": "认出 Python 的测试命令后，不在临时副本里真跑一遍确认（测试会连数据库、调外部服务的项目用）"}),
       (["--只试跑确认"], {"action": "store_true", "help": argparse.SUPPRESS}),  # install.py 用：提交以后再试跑
       (["--静默提示"], {"action": "store_true", "help": argparse.SUPPRESS}))  # install.py 用：它自己在最后统一说下一步
    加("建卡", "新建一张任务卡（在终端里不带标题，会一步一步问）", (["标题"], {"nargs": "?"}), (["--验收"], {"action": "append", "help": "怎么算做完，可重复写多条"}),
       (["--最晚"], {"help": "YYYY-MM-DD HH:MM"}), (["--优先级"], {"help": "P0 到 P3，默认 P2"}),
       (["--活类"], {}), (["--原话"], {"help": "老板原话"}), (["--来源"], {"help": "没有原话时写来源"}),
       (["--父卡"], {}), (["--阻塞于"], {"help": "依赖的卡号，多个用逗号分开"}),
       (["--人工放行"], {"action": "store_true", "help": "卡头写「人工放行: 是」：合并时不自动合"}),
       (["--等生效"], {"help": "合并后还要等读数：写等什么读数、谁来读、读到什么算过"}))
    加("领卡", "领一张能领的卡", (["--工位"], {"help": "工位名（也可用环境变量 BOARD_WORKER）"}))
    加("进展", "在卡末追加一行进展", (["编号"], {}), (["内容"], {"help": "做到哪；下一步"}), (["--工位"], {"help": "你的工位名，要和卡的负责人一致"}))
    加("交卡", "交卡，状态改待合并", (["编号"], {}), (["--证据"], {}), (["--分支"], {"help": "这张卡的工作分支名，会记进证据"}),
       (["--工位"], {"help": "你的工位名，要和卡的负责人一致"}))
    加("改状态", "把卡改成某个状态（卡住、等老板、等生效、完成、作废等）", (["编号"], {}), (["状态"], {}), (["--说明"], {}), (["--工位"], {}), (["--原状态"], {"help": "只有卡现在还是这个状态才改，不然退出码 9"}), (["--清负责"], {"action": "store_true", "help": "同时清掉负责人和开工时间，让谁都能领"}),
       (["--老板亲自放行"], {"action": "store_true", "help": "只给老板本人用：把「人工放行: 是」的卡改成完成。AI 不许加"}))
    加("收回", "把超过无进展小时数的在做卡退回待做")
    加("合并", "验收关口：在临时工作区合并并跑测试，绿了才推进主分支", (["编号"], {}), (["--分支"], {"required": True}),
       (["--工位"], {"help": "验收窗口的工位名；写这张卡的工位不能合自己的卡"}),
       (["--老板亲自放行"], {"action": "store_true", "help": "只给老板本人用：合「人工放行: 是」的卡。AI 不许加"}))
    加("看板", "生成 看板.md 和 看板.html")
    加("检查", "列出缺必填字段的卡，有问题就非 0 退出")
    加("循环", "让工位或验收窗口自己一轮一轮转（要先在 配置.json 里配 AI 命令）", (["--工位"], {"help": "工位名（也可用环境变量 BOARD_WORKER）"}),
       (["--验收"], {"action": "store_true", "help": "转验收窗口：每轮取一张待合并的卡，验过再合并"}),
       (["--一次"], {"action": "store_true", "help": "只转一轮就退出"}))
    加("提示词", "打出填好的提示词（工位的，加 --验收 是验收窗口的），贴给 AI 窗口", (["名字"], {"nargs": "?", "help": "工位名，默认「工位一」；加 --验收 时是验收窗口名，默认「验收窗口」"}),
       (["--验收"], {"action": "store_true", "help": "要验收窗口的提示词"}), (["--不复制"], {"action": "store_true", "help": "不要复制到剪贴板，只打印"}))
    return p

命令表 = {"初始化": 命令_初始化, "建卡": 命令_建卡, "领卡": 命令_领卡, "进展": 命令_进展, "交卡": 命令_交卡,
          "改状态": 命令_改状态, "收回": 命令_收回, "合并": 命令_合并, "看板": 命令_看板, "检查": 命令_检查, "循环": 命令_循环, "提示词": 命令_提示词}

def main(argv=None):
    for 流 in (sys.stdin, sys.stdout, sys.stderr):
        try:
            if not 流.isatty():  # 管道和重定向用 UTF-8；终端交给 Python 自己处理
                流.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    a = 造解析器().parse_args(argv)
    try:
        根 = 找根(a)
        return 命令表[a.命令](a, 根, 读配置(根)) or 0
    except 板错误 as e:
        print(e.信息, file=sys.stderr)
        return e.码

if __name__ == "__main__":
    sys.exit(main())
