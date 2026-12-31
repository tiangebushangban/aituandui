# -*- coding: utf-8 -*-
"""install.py：把「工具包」装进你的项目文件夹。只用 Python 标准库，3.9 以上，Mac、Windows、Linux 通用。

两种用法，效果一样：
  python3 install.py                       下载下来以后直接跑（Windows 把 python3 换成 py，没有 py 就用 python）；下载到临时文件夹，别下到项目里
  python3 -I -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/tiangebushangban/aituandui/main/install.py').read())"
                                           不下载文件，一条命令装（参数写在引号后面，比如 --建仓库）

在项目文件夹里运行，装到当前文件夹；用 --到 路径 可以换一个文件夹。它会：
  1. 检查 git（没有就告诉你怎么装）；当前文件夹不是 git 仓库时，问你要不要建一个（被 AI 调用、没人能回答时，要带 --建仓库 才建）。
     在仓库的子文件夹里不装（请在仓库最上层装，或带 --建仓库 在这里单独建一个）；在家目录、磁盘根目录也不装；
  2. 取最新的工具包（先 git clone，不行再下压缩包），只拷「工具包」文件夹，不拷我们自己的测试；
  3. 已经有工具包就是升级：配置.json 一个字不动，你改过的文件先备份成「同名.旧」再覆盖；
  4. 运行 板.py 初始化（自动认测试命令）；
  5. 提交。你自己的仓库：只提交我们新建、更新的这几份文件（交互时问你；没人能回答时要带 --提交），你别的改动一概不碰，没提交的会提醒你；
     这次由我们新建的仓库：第一次提交把文件夹里现有的文件也一起提交（先写好 .gitignore，不带 .env、密钥、依赖文件夹这类），因为 AI 干活的副本只看得到提交过的东西
     （交互时问你；带了 --建仓库 就等于答应了）；
  6. 打印下一步。
不删你的任何文件；规矩.md 这类已经有的不覆盖。

环境变量 AITUANDUI_SOURCE：指向本地的仓库文件夹，或结构和 GitHub 压缩包一样的 zip 文件，用来离线装和测试。
参数：--到 路径　--建仓库　--提交　--不提交　--不问（不管有没有终端都不问任何问题，被 AI 调用时加上）
　　　--只列（只列出「建仓库」时会一起提交哪些文件，什么都不改、不建，然后退出）　--不试跑（装完不在临时副本里试跑你的测试）。
装的时候会在一份临时副本里真跑一遍你的测试（最多 60 秒），确认它真能跑到测试；测试会连数据库、调外部服务的项目用 --不试跑 跳过。
退出码：0 成功；1 失败（原因会打印）；2 需要你补一个参数（比如非交互时要不要建仓库）。
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

首页 = "https://github.com/tiangebushangban/aituandui"
仓库地址 = 首页 + ".git"
压缩包地址 = 首页 + "/archive/refs/heads/main.zip"
默认测试命令 = "echo 请改成你的测试命令 && exit 1"
记录文件 = ".安装记录.json"
大文件上限 = 20 * 1024 * 1024      # 单个文件超过这么大不提交
清单太大的文件数 = 200             # 超过这么多个文件、或总共超过下面这么大，交互时「一起提交？」默认答 N
清单太大的字节数 = 50 * 1024 * 1024
自身路径 = os.path.realpath(__file__) if "__file__" in globals() else None   # 读者要是把 install.py 下载进了项目，它自己不提交、也不当成「没提交的文件」


class 装不了(Exception):
    def __init__(self, 信息, 码=1):
        Exception.__init__(self, 信息)
        self.信息, self.码 = 信息, 码


# ---------- 小工具 ----------
def 说(文本=""):
    print(文本, flush=True)


def 是交互():
    """人在终端前才算交互；被 AI 工具或脚本调用时不是。BOARD_TTY=1/0 只给测试用。"""
    环 = os.environ.get("BOARD_TTY")
    if 环 in ("0", "1"):
        return 环 == "1"
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def 问是否(提示, 默认=True):
    """问一句是/否。直接回车按默认；输入流到头了按「不」。"""
    try:
        答 = input(提示 + (" [Y/n] " if 默认 else " [y/N] ")).strip().lower()
    except EOFError:
        return False
    return 默认 if not 答 else 答 in ("y", "yes", "是", "好", "要")


def python叫法():
    """这台机器的终端里真能用的 Python 叫法。Windows 是 py（没有就 python），其余先 python3 再 python。"""
    if os.name == "nt":
        候选 = ["py", "python", "python3"]
    else:
        真 = os.path.realpath(sys.executable)
        候选 = sorted(["python3", "python"], key=lambda 名: 0 if shutil.which(名) and os.path.realpath(shutil.which(名)) == 真 else 1)
    for 名 in 候选:
        if shutil.which(名):
            return 名
    return '"%s"' % sys.executable


def 同一个地方(甲, 乙):
    """两个路径是不是同一个文件夹。Mac、Windows 的磁盘不分大小写，所以不能比字符串；比不了就退回比规范化后的路径。"""
    try:
        return os.path.samefile(甲, 乙)
    except OSError:
        return os.path.normcase(os.path.realpath(甲)) == os.path.normcase(os.path.realpath(乙))


def 跑git(目录, *参数, 超时=120, 环境=None, 原样=False):
    try:
        r = subprocess.run(["git", "-C", 目录, "-c", "core.quotepath=false"] + list(参数), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=超时, env=环境)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    出 = r.stdout.decode("utf-8", "replace")
    return r.returncode, 出 if 原样 else 出.strip()


def 删树(路径):
    def 改权限重试(函数, 路, _):  # Windows 上 .git 里的文件是只读的
        try:
            os.chmod(路, stat.S_IWRITE)
            函数(路)
        except OSError:
            pass
    shutil.rmtree(路径, onerror=改权限重试)


def 规范内容(字节):
    return 字节.replace(b"\r\n", b"\n")


def 指纹(字节):
    return hashlib.sha256(规范内容(字节)).hexdigest()


def 读字节(路径):
    with open(路径, "rb") as f:
        return f.read()


# ---------- 第 1 步：git ----------
def 查git():
    if shutil.which("git"):
        return
    raise 装不了("没找到 git。这套工具靠 git 分工作区和合并，先装好它：\n"
              "  Mac：在终端运行  xcode-select --install\n"
              "  Windows：运行  winget install Git.Git  ，装完关掉终端重新打开\n"
              "  Linux：Debian、Ubuntu 运行  sudo apt install git  ；Fedora 运行  sudo dnf install git\n"
              "装好以后，重新运行刚才那条命令。")


def 是仓库(目录):
    return 跑git(目录, "rev-parse", "--is-inside-work-tree")[1] == "true"


def 仓库顶层(目录):
    代码, 出 = 跑git(目录, "rev-parse", "--show-toplevel")
    return 出 if 代码 == 0 and 出 else None


def 不装在这里的文件夹(目标):
    """家目录和磁盘根目录：装进去会把整个家当成一个项目。"""
    if 同一个地方(目标, os.path.expanduser("~")):
        raise 装不了("这是你的家目录：%s\n工具包要装进某一个项目的文件夹里（那个文件夹会变成 git 仓库），装在家目录会把你所有的东西都算进去。\n"
                  "先 cd 进你的项目文件夹再运行，或者用 --到 指一个项目文件夹。" % 目标)
    真 = os.path.realpath(目标)
    if os.path.dirname(真) == 真:
        raise 装不了("这是磁盘的根目录：%s\n工具包要装进某一个项目的文件夹里。先 cd 进你的项目文件夹再运行，或者用 --到 指一个项目文件夹。" % 目标)


def 外层管着(目标, 顶):
    """目标在别人的仓库里面：这个仓库管不管目标里的文件？里面有已跟踪的文件、或者没被忽略（而且没关掉未跟踪文件的显示），就算管着。"""
    if 跑git(目标, "ls-files", "--", ".")[1].strip():
        return True
    相对 = os.path.relpath(os.path.realpath(目标), os.path.realpath(顶))
    if 跑git(顶, "check-ignore", "-q", "--", 相对)[0] == 0:
        return False
    return 跑git(目标, "config", "status.showUntrackedFiles")[1].strip().lower() != "no"


def 看仓库情况(目标):
    """返回（情况, 外层仓库的路径）：情况是 已是仓库／外层管着／外层没管／不是仓库。什么都不改。"""
    顶 = 仓库顶层(目标)
    if not 顶:
        return "不是仓库", None
    if 同一个地方(顶, 目标):
        return "已是仓库", 顶
    return ("外层管着" if 外层管着(目标, 顶) else "外层没管"), 顶


def 回到最上层(顶):
    return 装不了("这个文件夹在另一个 git 仓库里面（仓库在 %s），那个仓库已经管着这里的文件。\n"
              "请回到仓库最上层的文件夹里装。（装在子文件夹里，AI 的工作副本和合并会对不上，所以先不动它。）" % 顶)


def 要有仓库(目标, 建仓库, 交互):
    """返回 True＝这次由我们新建了仓库。已经是仓库的，一律不新建（--建仓库 在这时什么都不做，只说一声）。"""
    情况, 顶 = 看仓库情况(目标)
    if 情况 == "已是仓库":
        if 建仓库:
            说("这里已经是 git 仓库（%s），--建仓库 什么都没做。" % 顶)
        return False
    if 情况 == "外层管着":
        raise 回到最上层(顶)
    if 情况 == "外层没管":
        说("外层有个仓库（%s），但它没管这个文件夹。" % 顶)
    if 建仓库:
        pass
    elif 交互:
        说("这个文件夹还不是 git 仓库（%s）。" % 目标)
        if not 问是否("建一个？（只是在这里运行 git init，不会动你已有的文件）"):
            raise 装不了("没建 git 仓库，所以没装。想装的话，先在这个文件夹里运行 git init，再重新运行。")
    else:
        raise 装不了("这个文件夹还不是 git 仓库：%s\n"
                  "这套工具要靠 git 分工作区和合并，所以先要有一个仓库。没人能回答「要不要建」，我先不动它。\n"
                  "同意在这里建的话，把 --建仓库 加在命令最后面再运行一次（它只会运行 git init）。" % 目标, 2)
    代码, 出 = 跑git(目标, "init", "-q")
    if 代码:
        raise 装不了("git init 失败：" + 出)
    跑git(目标, "symbolic-ref", "HEAD", "refs/heads/main")  # 新仓库的默认分支统一叫 main，和配置的默认值对上
    说("已在这里建了 git 仓库。")
    return True


# 写进读者 .gitignore 的只有两类：几乎一定是密钥的，和依赖、缓存文件夹。别的一律不写（build/、dist/、*.db、*.log 这些是正常文件，照常提交）。
# 顺序有讲究：后面的「!」把前面挡掉的又放回来（示例配置、公钥）。我们这一段写在 .gitignore 的最前面，读者自己的规则在后面，起冲突时读者的算数。
安全忽略 = [".env", ".env.*", "!.env.example", "!.env.sample", "!.env.template", "!.env.dist",
        "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "!*.pub", "*.ppk", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
        ".aws/", ".ssh/", ".netrc", ".npmrc", ".pypirc", ".git-credentials", "*credentials*.json", "client_secret*.json", "*service-account*.json",
        "*.tfstate", "*.tfstate.*", "node_modules/", "__pycache__/", ".DS_Store", ".venv/"]
我们那段的开头 = "# 任务板安装脚本加的：常见的密钥和依赖（开始）"
我们那段的结尾 = "# 任务板安装脚本加的（结束）"


def 读忽略文件(路):
    """读 .gitignore：用 utf-8-sig 去掉 Windows 记事本带的 BOM，换行（CRLF 还是 LF）原样保留。返回（文字, 换行符）。"""
    with open(路, "rb") as f:
        字节 = f.read()
    文 = 字节.decode("utf-8-sig", errors="replace")
    return 文, ("\r\n" if b"\r\n" in 字节 else "\n")


def 写安全忽略(目标):
    """新建仓库、要把现有文件一起提交之前：先挡掉常见的密钥和依赖文件夹。我们这一段写在 .gitignore 的最前面（读者自己的规则在后面，冲突时他的算数）；
    没有这个文件就建，有就只补缺的几行，他已经写了的我们不重复写。已经有我们的起止注释（上一次装的，或者删了 .git 重装）：当那段是读者的，不再补。
    写回时不带 BOM，读者原来的换行保持原样。"""
    路 = os.path.join(目标, ".gitignore")
    原, 换行 = "", "\n"
    if os.path.exists(路):
        原, 换行 = 读忽略文件(路)
    有 = [x.strip() for x in 原.splitlines()]
    if 我们那段的开头 in 有:
        return []
    缺 = [x for x in 安全忽略 if x not in 有]
    if 缺:
        with open(路, "wb") as f:
            f.write((换行.join([我们那段的开头] + 缺 + [我们那段的结尾]) + 换行 + 原).encode("utf-8"))
    return 缺


def 我们那段的行号范围(目标):
    """.gitignore 里我们那一段占哪几行（1 起算）。"""
    try:
        文, _ = 读忽略文件(os.path.join(目标, ".gitignore"))
    except OSError:
        return None
    行们 = [x.strip() for x in 文.splitlines()]
    if 我们那段的开头 in 行们 and 我们那段的结尾 in 行们:
        return 行们.index(我们那段的开头) + 1, 行们.index(我们那段的结尾) + 1
    return None


def 排除行(路径, 是夹):
    return "/" + re.sub(r"([*?\[\\])", r"\\\1", 路径.rstrip("/")) + ("/" if 是夹 else "")


def 写本机排除(目标, 要排除):
    """故意不提交的（虚拟环境、大文件、嵌套仓库、看内容像私钥的）写进 .git/info/exclude：只在读者这台电脑上生效，不改他的 .gitignore，
    以后他自己 git add -A 也不会把它们带进去。"""
    if not 要排除:
        return
    代码, 出 = 跑git(目标, "rev-parse", "--git-path", "info/exclude")
    if 代码 or not 出:
        return
    路 = 出 if os.path.isabs(出) else os.path.join(目标, 出)
    原 = ""
    if os.path.exists(路):
        with open(路, encoding="utf-8", errors="replace") as f:
            原 = f.read()
    有 = [x.strip() for x in 原.splitlines()]
    新 = [排除行(p, 夹) for p, 夹 in 要排除]
    缺 = [x for x in 新 if x not in 有]
    if 缺:
        os.makedirs(os.path.dirname(路), exist_ok=True)
        with open(路, "w", encoding="utf-8", newline="\n") as f:
            f.write(原 + ("" if not 原 or 原.endswith("\n") else "\n") + "\n".join(缺) + "\n")


def 大小串(n):
    return "%.1f MB" % (n / 1048576.0) if n >= 1048576 else "%.1f KB" % (n / 1024.0)


def 看内容像私钥(路径):
    """看文件开头 1KB：第一个有内容的行是「-----BEGIN ……PRIVATE KEY-----」（PGP 私钥是 PRIVATE KEY BLOCK-----），或者以 PuTTY-User-Key-File 开头，
    才算私钥。在这一行之前只允许：空行、# 开头的注释、openssl 导出时带的属性行（Bag Attributes、Key Attributes 开头的行，和它们下面缩进的行）；
    遇到别的内容（比如 TEST_KEY = 这样的代码、一句说明）就不算：测试文件里内嵌的示例私钥、文档里写的「私钥第一行长这样」都不会被误拦。
    超过 1MB 的、明显是二进制的不读。"""
    try:
        if os.path.getsize(路径) > 1024 * 1024:
            return False
        with open(路径, "rb") as f:
            头 = f.read(1024)
    except OSError:
        return False
    if b"\0" in 头:
        return False
    属性中 = False
    for 行 in 头.lstrip(b"\xef\xbb\xbf").splitlines():
        干净 = 行.strip()
        if not 干净 or 干净.startswith(b"#"):
            continue
        if 行.startswith((b"Bag Attributes", b"Key Attributes")):
            属性中 = True
            continue
        if 属性中 and 行[:1] in (b" ", b"\t"):
            continue
        属性中 = False
        if 干净.startswith(b"PuTTY-User-Key-File"):
            return True
        return 干净.startswith(b"-----BEGIN") and (干净.endswith(b"PRIVATE KEY-----") or 干净.endswith(b"PRIVATE KEY BLOCK-----"))
    return False


def 算清单(目标, 模拟=False):
    """文件夹里现有的、会被「一起提交」的文件。直接问 git（不覆盖 core.excludesFile，所以读者的全局忽略、.gitignore 都算数）：
    真跑时在真仓库里问；--只列（模拟）不能建任何东西，就在一个临时的 git 目录里问，我们的规则放进它的 info/exclude（优先级比 .gitignore 低）。
    再去掉超过 20MB 的、自带 .git 的子文件夹、虚拟环境（里面有 pyvenv.cfg 或 conda-meta 的文件夹）、看内容像私钥的。
    返回（文件们, 总字节数, [(挡掉或跳过的, 原因)], [(要写进本机 info/exclude 的路径, 是不是文件夹)]）。"""
    临时 = tempfile.mkdtemp(prefix="aituandui-清单-") if 模拟 else None
    try:
        if 模拟:
            git目录 = os.path.join(临时, "g")
            if subprocess.run(["git", "init", "-q", git目录], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                raise 装不了("没能列出文件清单（git init 临时目录失败）。")
            os.makedirs(os.path.join(git目录, ".git", "info"), exist_ok=True)
            with open(os.path.join(git目录, ".git", "info", "exclude"), "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(安全忽略) + "\n")
            前缀 = ["git", "--git-dir", os.path.join(git目录, ".git"), "--work-tree", 目标]
        else:
            前缀 = ["git", "-C", 目标]
        前缀 += ["-c", "core.quotepath=false"]

        def 问(*参, 输入=None):
            额外 = {"stdin": subprocess.DEVNULL} if 输入 is None else {"input": 输入}
            r = subprocess.run(前缀 + list(参), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, **额外)
            return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")

        代码, 出, 错 = 问("ls-files", "--others", "--exclude-standard", "-z")
        if 代码:
            raise 装不了("没能列出文件清单：" + 错.strip())
        候选 = [x for x in 出.split("\0") if x]
        代码, 出, 错 = 问("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "--no-empty-directory", "-z")
        被挡 = [x for x in 出.split("\0") if x] if not 代码 else []
        # --directory 把整个被挡的文件夹合并成一行，但不会进「一半被挡」的文件夹里看（config/ 里有 app.py 和 .env 时，.env 不会出现）：
        # 再列一遍全部被挡的文件，去掉已经被合并行盖住的，补上漏的
        if not 代码:
            代码2, 出2, 错2 = 问("ls-files", "--others", "--ignored", "--exclude-standard", "-z")
            夹们 = tuple(x for x in 被挡 if x.endswith("/"))
            if not 代码2:
                已有 = set(被挡)
                被挡 += [x for x in 出2.split("\0") if x and x not in 已有 and not x.startswith(夹们)][:5000]
        规则们 = {}   # 路径 → (来源文件, 行号, 规则文字)

        def 查规则(路径们):
            代码, 出, 错 = 问("check-ignore", "-v", "-z", "--stdin", 输入="\0".join(路径们).encode("utf-8") + b"\0")
            项 = 出.split("\0")
            for i in range(0, len(项) - 3, 4):
                规则们[项[i + 3]] = (项[i], 项[i + 1], 项[i + 2])

        if 被挡:
            查规则(被挡)
            # 整个文件夹被挡、但没有一条规则直接写着它（是里面的文件各自被挡，比如一堆 *.pem）：展开，逐个说清是哪条规则
            展开 = [x for x in 被挡 if x.endswith("/") and x not in 规则们]
            if 展开:
                新们 = []
                for 夹 in 展开:
                    代码, 出, 错 = 问("--literal-pathspecs", "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", 夹)
                    新们 += [x for x in 出.split("\0") if x][:2000]
                被挡 = [x for x in 被挡 if x not in 展开] + 新们
                if 新们:
                    查规则(新们)
    finally:
        if 临时:
            删树(临时)
    我们那段 = 我们那段的行号范围(目标)

    def 是我们加的(来源, 行号):
        来源 = 来源.replace("\\", "/")
        if 来源.endswith("info/exclude"):
            return True   # 模拟时是我们放的规则；真跑时 .git/info/exclude 里是我们写的故意不提交
        try:
            return 来源 == ".gitignore" and 我们那段 is not None and 我们那段[0] < int(行号) < 我们那段[1]
        except ValueError:
            return False

    跳过, 要排除 = [], []
    for 路径 in 被挡:
        规则 = 规则们.get(路径)
        if 规则 is None:
            跳过.append((路径, "被忽略规则挡掉"))
        else:
            跳过.append((路径, "被规则 `%s` 挡掉（%s）" % (规则[2], "我们加的" if 是我们加的(规则[0], 规则[1]) else "你自己的")))
    文件们, 总, 虚拟环境们, 查过 = [], 0, set(), {}

    def 是虚拟环境(相对夹):
        if 相对夹 not in 查过:
            夹 = os.path.join(目标, *相对夹.split("/"))
            查过[相对夹] = os.path.isfile(os.path.join(夹, "pyvenv.cfg")) or os.path.isdir(os.path.join(夹, "conda-meta"))
        return 查过[相对夹]

    for 项 in 候选:
        段们 = 项.rstrip("/").split("/")
        路 = os.path.join(目标, *段们)
        虚 = next(("/".join(段们[:i + 1]) for i in range(len(段们) - (0 if 项.endswith("/") else 1)) if 是虚拟环境("/".join(段们[:i + 1]))), None)
        if 虚:
            虚拟环境们.add(虚)
            continue
        if 项.endswith("/") or os.path.exists(os.path.join(路, ".git")):
            跳过.append((项.rstrip("/") + "/", "自带 .git 的文件夹"))
            要排除.append((项.rstrip("/"), True))
            continue
        if 自身路径 and os.path.exists(路) and 同一个地方(路, 自身路径):
            continue
        try:
            大小 = os.lstat(路).st_size
        except OSError:
            continue
        if 大小 > 大文件上限:
            跳过.append((项, "超过 20MB（%s）" % 大小串(大小)))
            要排除.append((项, False))
            continue
        if 看内容像私钥(路):
            跳过.append((项, "看内容像私钥"))
            要排除.append((项, False))
            continue
        文件们.append(项)
        总 += 大小
    for 虚 in 虚拟环境们:
        跳过.append((虚 + "/", "是虚拟环境（里面有 pyvenv.cfg 或 conda-meta）"))
        要排除.append((虚, True))
    return sorted(文件们), 总, sorted(跳过), sorted(要排除)


def 打印清单(文件们, 总, 跳过):
    说("会一起提交 %d 个文件，共 %s。前 30 个：%s" % (len(文件们), 大小串(总), 列出(文件们, 30) if 文件们 else "（一个也没有）"))
    if 跳过:
        说("这次不提交，共 %d 个（最多列 30 个，路径和原因）：%s" % (len(跳过), "、".join("%s（%s）" % x for x in 跳过[:30])))
    if any(原因 == "看内容像私钥" for _, 原因 in 跳过):
        说("要是拦错了：删掉 .git/info/exclude 里这一行，再 git add 它（「看内容像私钥」的文件都会写进 .git/info/exclude；--只列时还没写，不用撤）。")
    说("只挡了常见的密钥和依赖文件，挡不全：清单请你过目；有不想提交的，先写进 .gitignore。")


def 只列清单(目标, 建仓库):
    """--只列：什么都不改、什么都不建，只说「建仓库」时会一起提交哪些文件。"""
    情况, 顶 = 看仓库情况(目标)
    if 情况 == "外层管着":
        raise 回到最上层(顶)
    if 情况 == "已是仓库":
        说("这里已经是 git 仓库（%s）：我们不会提交你自己的文件，只提交我们新建、更新的那几份（工具包、规矩.md、手册.md、进度.md、决定记录.md、.gitignore 里我们加的几行）。" % 顶)
        没 = 读者没提交的(目标)
        if 没:
            说("你现在这几个文件还没提交（AI 的工作副本看不到它们）：%s（共 %d 个，最多列 10 个）。" % ("、".join(没[:10]), len(没)))
        说("这只是清单，什么都没改。")
        return
    文件们, 总, 跳过, 要排除 = 算清单(目标, 模拟=True)
    if 情况 == "外层没管":
        说("外层有个仓库（%s），但它没管这个文件夹；要在这里单独建一个仓库。" % 顶)
    打印清单(文件们, 总, 跳过)
    说("这只是清单，什么都没改、没建。同意的话，去掉 --只列，加上 --建仓库 正式运行一次；其中不想提交的，先写进 .gitignore。")
    if len(文件们) > 清单太大的文件数 or 总 > 清单太大的字节数:
        说("文件很多或很大：先确认里面没有不该提交的东西。")


# ---------- 第 2 步：取工具包 ----------
def 从zip取出(压缩包, 到):
    """只取 <顶层文件夹>/工具包/ 下面的文件，路径先检查，不会写到 到 的外面。返回 到/工具包。"""
    根 = os.path.realpath(到)
    取了 = 0
    with zipfile.ZipFile(压缩包) as z:
        for 项 in z.infolist():
            名 = 项.filename.replace("\\", "/")
            段 = [x for x in 名.split("/") if x]
            if 项.is_dir() or len(段) < 3 or 段[1] != "工具包" or ".." in 段:
                continue
            目标 = os.path.realpath(os.path.join(根, *段[1:]))
            if not (目标 == 根 or 目标.startswith(根 + os.sep)):
                continue
            os.makedirs(os.path.dirname(目标), exist_ok=True)
            with z.open(项) as 源, open(目标, "wb") as 出:
                shutil.copyfileobj(源, 出)
            取了 += 1
    if not 取了 or not os.path.isfile(os.path.join(根, "工具包", "板.py")):
        raise 装不了("压缩包里没有「工具包」文件夹（找不到 工具包/板.py）：%s" % 压缩包)
    return os.path.join(根, "工具包")


def 手动下载说明(原因):
    return ("没能从网上取到工具包（%s）。\n手动装：\n"
            "  1. 浏览器打开 %s ，点绿色的 Code，再点 Download ZIP；\n"
            "  2. 解压，把里面的「工具包」文件夹整个拷进你的项目文件夹（里面的「测试」文件夹不用拷）；\n"
            "  3. 在项目文件夹里运行：%s 工具包/板.py 初始化\n"
            "已经下好了压缩包的话，也可以用 AITUANDUI_SOURCE 指给安装脚本（离线装）。" % (原因, 首页, python叫法()))


def 取到工具包(临时):
    """返回（源「工具包」文件夹的路径, 来源说明）。AITUANDUI_SOURCE 指了就只用它，不联网。"""
    本地 = os.environ.get("AITUANDUI_SOURCE", "").strip()
    if 本地:
        if os.path.isdir(本地):
            for 候选 in (os.path.join(本地, "工具包"), 本地):
                if os.path.isfile(os.path.join(候选, "板.py")):
                    return 候选, "本地文件夹"
            raise 装不了("AITUANDUI_SOURCE 指的文件夹里找不到 工具包/板.py：%s" % 本地)
        if os.path.isfile(本地):
            try:
                return 从zip取出(本地, 临时), "本地压缩包"
            except zipfile.BadZipFile:
                raise 装不了("AITUANDUI_SOURCE 指的不是有效的 zip 文件：%s" % 本地)
        raise 装不了("AITUANDUI_SOURCE 指的路径不存在：%s" % 本地)
    原因 = []
    克隆到 = os.path.join(临时, "克隆")
    try:
        r = subprocess.run(["git", "clone", "--depth", "1", "-q", 仓库地址, 克隆到], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=180, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        if r.returncode == 0 and os.path.isfile(os.path.join(克隆到, "工具包", "板.py")):
            return os.path.join(克隆到, "工具包"), "git clone"
        原因.append("git clone 失败：" + (r.stdout.decode("utf-8", "replace").strip().splitlines() or ["没有说明"])[-1])
    except (OSError, subprocess.SubprocessError) as e:
        原因.append("git clone 失败：%s" % e)
    try:
        import urllib.request
        包 = os.path.join(临时, "main.zip")
        with urllib.request.urlopen(压缩包地址, timeout=60) as 响应, open(包, "wb") as f:
            shutil.copyfileobj(响应, f)
        return 从zip取出(包, os.path.join(临时, "压缩包")), "压缩包"
    except (OSError, ValueError, zipfile.BadZipFile, 装不了) as e:
        原因.append("下载压缩包失败：%s" % (getattr(e, "信息", None) or e))
    raise 装不了(手动下载说明("；".join(原因)))


@contextlib.contextmanager
def 取工具包():
    """yield (源「工具包」文件夹, 来源说明)；用完自动清掉临时文件。"""
    临时 = tempfile.mkdtemp(prefix="aituandui-")
    try:
        结果 = 取到工具包(临时)
        yield 结果
    finally:
        删树(临时)


# ---------- 第 3 步：拷工具包（新装或升级） ----------
def 要拷吗(相对):
    段 = 相对.split("/")
    return not ("测试" in 段 or "__pycache__" in 段 or 段[-1].endswith(".pyc") or 段[-1] in ("配置.json", 记录文件) or 段[-1].endswith(".旧"))


def 源文件们(源):
    结果 = []
    for 夹, 子, 文件 in os.walk(源):
        子[:] = [x for x in 子 if x not in ("测试", "__pycache__")]
        for 名 in 文件:
            相对 = os.path.relpath(os.path.join(夹, 名), 源).replace(os.sep, "/")
            if 要拷吗(相对):
                结果.append(相对)
    return sorted(结果)


def 备份名(路径):
    名 = 路径 + ".旧"
    序 = 2
    while os.path.exists(名):
        名 = "%s.旧%d" % (路径, 序)
        序 += 1
    return 名


def 读记录(目标):
    try:
        记 = json.loads(读字节(os.path.join(目标, "工具包", 记录文件)).decode("utf-8"))
        return {"文件": dict(记.get("文件", {})), "建的": dict(记.get("建的", {}))}
    except (OSError, ValueError, AttributeError, TypeError):
        return {"文件": {}, "建的": {}}


def 写记录(目标, 记):
    os.makedirs(os.path.join(目标, "工具包"), exist_ok=True)
    with open(os.path.join(目标, "工具包", 记录文件), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"说明": "install.py 写的：每个文件装进来时的指纹，升级时用它认出你改过的文件。别删。", "文件": 记["文件"], "建的": 记["建的"]},
                  f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def 拷工具包(源, 目标):
    """返回 (是升级, 新增的, 更新的, 备份了的)。读者改过的文件（和新版不同、又不是我们上一版原样的，判断不了就算改过）先备份成「同名.旧」。"""
    去 = os.path.join(目标, "工具包")
    if os.path.exists(去) and not os.path.isdir(去):
        raise 装不了("%s 是个文件，不是文件夹，没法装进去。把它改个名再来。" % 去)
    升级 = os.path.isfile(os.path.join(去, "板.py"))
    记 = 读记录(目标)
    新记录, 新增, 更新, 备份 = {}, [], [], []
    for 相对 in 源文件们(源):
        来, 到 = os.path.join(源, *相对.split("/")), os.path.join(去, *相对.split("/"))
        新字节 = 读字节(来)
        新记录[相对] = 指纹(新字节)
        if not os.path.exists(到):
            新增.append(相对)
        else:
            旧字节 = 读字节(到)
            if 规范内容(旧字节) == 规范内容(新字节):
                continue
            if 记["文件"].get(相对) != 指纹(旧字节):  # 不是我们上一版原样的：当成读者改过的
                备份到 = 备份名(到)
                shutil.copy2(到, 备份到)
                备份.append(os.path.relpath(备份到, 目标).replace(os.sep, "/"))
            更新.append(相对)
        os.makedirs(os.path.dirname(到), exist_ok=True)
        shutil.copyfile(来, 到)
    记["文件"] = 新记录
    写记录(目标, 记)
    return 升级, 新增, 更新, 备份


# ---------- 第 4、5 步：初始化、提交 ----------
def 我们碰的文件(目标):
    """装之前和装之后各拍一张：工具包里的文件，加上初始化会建的那几份，每个文件的指纹。"""
    快照 = {}
    候选 = ["规矩.md", "手册.md", "进度.md", "决定记录.md", ".gitignore"]
    for 夹, 子, 文件 in os.walk(os.path.join(目标, "工具包")):
        子[:] = [x for x in 子 if x != "__pycache__"]
        for 名 in 文件:
            相对 = os.path.relpath(os.path.join(夹, 名), 目标).replace(os.sep, "/")
            if not 相对.endswith(".旧") and ".旧" not in 名 and not 名.endswith(".pyc"):
                候选.append(相对)
    for 相对 in 候选:
        路 = os.path.join(目标, *相对.split("/"))
        if os.path.isfile(路):
            快照[相对] = 指纹(读字节(路))
    return 快照


def 运行初始化(目标, 升级, 不问=False):
    板 = os.path.join(目标, "工具包", "板.py")
    环境 = dict(os.environ)
    环境.pop("BOARD_ROOT", None)  # 别让以前设过的环境变量把初始化带到别的项目里去
    说("")
    sys.stdout.flush()
    命令 = [sys.executable, 板, "初始化", "--根", 目标, "--静默提示", "--不试跑"] + (["--不动配置"] if 升级 else [])
    额外 = {}
    if 不问:  # 有终端但没人回答的环境：子进程的标准输入给空的，也告诉它别问
        环境["BOARD_TTY"] = "0"
        额外["stdin"] = subprocess.DEVNULL
    if subprocess.run(命令, cwd=目标, env=环境, **额外).returncode:
        raise 装不了("板.py 初始化没成功，原因在上面。文件已经拷好了，处理完原因后可以单独重新运行：%s 工具包/板.py 初始化" % python叫法())


def 有提交(目标):
    return 跑git(目标, "rev-parse", "--verify", "-q", "HEAD")[0] == 0


def 身份参数(目标):
    参 = []
    for 项, 值 in (("user.name", "任务板"), ("user.email", "board@localhost")):
        if not 跑git(目标, "config", 项)[1]:
            参 += ["-c", "%s=%s" % (项, 值)]
    return 参


def 分批(名们, 每批=300):
    名们 = list(名们)
    for i in range(0, len(名们), 每批):
        yield 名们[i:i + 每批]


def 取消暂存(目标, 路径们, 全部=False):
    if 全部:
        跑git(目标, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", ".")
        return
    for 批 in 分批(路径们):
        if 有提交(目标):
            跑git(目标, "--literal-pathspecs", "reset", "-q", "--", *批)
        else:
            跑git(目标, "--literal-pathspecs", "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", *批)


def 找被忽略的(目标, 路径们):
    r = subprocess.run(["git", "-C", 目标, "check-ignore", "-z", "--stdin"], input="\0".join(路径们).encode("utf-8") + b"\0",
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120)
    return {x for x in r.stdout.decode("utf-8", "replace").split("\0") if x}


def 提交这些(目标, 路径们, 清单=None):
    """只提交这几个路径：先 add 它们，再用 commit -- 路径 限定，所以你暂存的、改了没暂存的别的东西都原样不动。
    清单 不是 None（只用在我们刚建的仓库）：把这份文件清单也一起提交，而且不用 git add -A，只加清单上的。失败时把刚暂存的撤回，返回（成没成, git 的原话, 提交了哪些）。"""
    全部 = 清单 is not None
    要加 = sorted(set(路径们) | set(清单 or []))
    去掉了 = []
    for 批 in 分批(要加):
        代码, 出 = 跑git(目标, "--literal-pathspecs", "add", "--", *批)
        if 代码:
            # 只因为路径被忽略规则挡着而失败（比如读者的全局忽略）：去掉那几个，告诉用户，接着提交
            被忽略 = 找被忽略的(目标, 批)
            if 被忽略:
                批 = [x for x in 批 if x not in 被忽略]
                去掉了 += sorted(被忽略)
                代码, 出 = (跑git(目标, "--literal-pathspecs", "add", "--", *批) if 批 else (0, ""))
        if 代码:
            取消暂存(目标, 要加, 全部)
            return False, 出, []
    if 去掉了:
        说("这几个被忽略规则挡着，git 不让加，这次没提交：%s" % 列出(去掉了, 10))
    名单 = [x for x in 跑git(目标, "diff", "--cached", "--name-only", "-z", 原样=True)[1].split("\0") if x]
    if 全部:
        代码, 出 = 跑git(目标, *(身份参数(目标) + ["commit", "-q", "-m", "加上任务板"]))
    else:
        名单 = [x for x in 名单 if x in 路径们] or 路径们
        代码, 出 = 跑git(目标, *(身份参数(目标) + ["--literal-pathspecs", "commit", "-q", "-m", "加上任务板", "--"] + 路径们))
    if 代码:
        取消暂存(目标, 要加, 全部)
        return False, 出, []
    return True, 出, sorted(名单)


def 记下我们建的(目标, 前):
    """初始化新建的那几份（规矩.md 这类、配置.json、新建的 .gitignore）记进安装记录：以后重跑时，没被读者改过的还能认出是我们的。"""
    记 = 读记录(目标)
    for 相对 in ["规矩.md", "手册.md", "进度.md", "决定记录.md", ".gitignore", "工具包/配置.json"]:
        路 = os.path.join(目标, *相对.split("/"))
        if 相对 not in 前 and os.path.isfile(路):
            记["建的"][相对] = 指纹(读字节(路))
    写记录(目标, 记)


def 脏文件们(目标, 路径们=None):
    """git status 里有改动或没跟踪的文件（相对仓库最上层的路径，装的时候目标就是最上层）。用 -z 读：行首的空格不会被吃掉，路径里的特殊字符也不转义。"""
    参 = ["status", "--porcelain", "-z", "--untracked-files=all"] + (["--"] + sorted(路径们) if 路径们 else [])
    代码, 出 = 跑git(目标, *参, 原样=True)
    if 代码:
        return []
    项 = 出.split("\0")
    结果, i = [], 0
    while i < len(项):
        行 = 项[i]
        i += 1
        if len(行) < 4:
            continue
        结果.append(行[3:])
        if 行[0] in "RC" or 行[1] in "RC":
            i += 1  # 改名、复制的记录后面跟着一项原来的路径
    return sorted(set(结果))


def 该提交的(目标, 本次改了, 忽略有未提交):
    """要提交的 = 这次装进来、改了的 ＋ 以前装过、一直没提交、也没被读者改过的（重跑 --提交 也能补上），再筛一遍：确实有没提交的改动才算。"""
    候选 = set(本次改了) | {"工具包/" + 记录文件}
    记 = 读记录(目标)
    for 相对, 指 in list(("工具包/" + k, v) for k, v in 记["文件"].items()) + list(记["建的"].items()):
        路 = os.path.join(目标, *相对.split("/"))
        if os.path.isfile(路) and 指纹(读字节(路)) == 指:
            候选.add(相对)
    if 忽略有未提交:
        候选.discard(".gitignore")
    if not 候选:
        return []
    return sorted(set(脏文件们(目标, 候选)) & 候选)


我们的几份 = ["规矩.md", "手册.md", "进度.md", "决定记录.md", ".gitignore"]
手动提交命令 = "git add 工具包 规矩.md 手册.md 进度.md 决定记录.md .gitignore ，再 git commit -m 加上任务板"


def 是自己(目标, 相对):
    路 = os.path.join(目标, *相对.split("/"))
    return bool(自身路径) and os.path.exists(路) and 同一个地方(路, 自身路径)


def 读者没提交的(目标):
    return [x for x in 脏文件们(目标) if not x.startswith("工具包/") and x not in 我们的几份 and not x.endswith(".旧")
            and ".旧" not in os.path.basename(x) and not 是自己(目标, x)]


def 列出(名们, 最多):
    名们 = list(名们)
    行 = "、".join(名们[:最多])
    return 行 + ("，还有 %d 个没列出来" % (len(名们) - 最多) if len(名们) > 最多 else "")


def 提示没提交的(目标, 故意不提交的=()):
    if 故意不提交的:
        说("这些是故意不提交的（虚拟环境、超过 20MB 的大文件、自带 .git 的子文件夹、看内容像私钥的），已写进 .git/info/exclude，只在你这台电脑上生效，没改你的 .gitignore：%s" % 列出(list(故意不提交的), 10))
    没 = 读者没提交的(目标)
    if 没:
        说("注意：AI 的工作副本只看得到提交过的东西，你这几个还没提交：%s（共 %d 个，最多列 10 个）。要让 AI 能用到它们，先自己提交一次。" % (
            "、".join(没[:10]), len(没)))


def 提交步骤(目标, 路径们, 要提交, 不提交, 交互, 我们建的仓库, 清单):
    """返回（这次有没有提交, 提交了哪些）。清单 不是 None＝新建的仓库、把现有文件也一起提交。"""
    无提交 = not 有提交(目标)
    后果 = "（这个仓库现在还没有任何提交：AI 开工、合并都要先有一次提交，用之前先提交一次。）" if 无提交 else ""
    if 不提交:
        说("没有提交（你说了不提交）。%s想提交时：%s" % (后果, 手动提交命令))
        return False, []
    if not 路径们 and 清单 is None:
        if 要提交:
            说("没有要提交的：工具包和那几份文件都已经提交过了，没有新的改动。")
        return False, []
    要 = 要提交 or 我们建的仓库  # 只有我们刚建的仓库直接提交：读者自己的仓库要他点头
    if not 要 and 交互:
        说("新建、更新了这几份：%s" % "、".join(路径们[:6] + (["…共 %d 个" % len(路径们)] if len(路径们) > 6 else [])))
        要 = 问是否("提交它们吗？（只提交这几个文件，你别的改动不碰）")
    if not 要:
        说("没有提交。%s要提交的话，把刚才那条命令再运行一次、在最后加上 --提交；或者自己：%s" % (后果, 手动提交命令))
        return False, []
    成, 出, 名单 = 提交这些(目标, 路径们, 清单)
    if not 成:
        raise 装不了("提交没成功，git 的原话：\n%s\n刚才暂存的已经撤回了，文件都已经装好了；处理好 git 的问题后，自己提交一次：%s" % (出, 手动提交命令))
    if 清单 is not None:
        说("已提交「加上任务板」，提交了 %d 个文件（你的 %d 个现有文件，加上工具包等我们自己的）。%s" % (len(名单), len(清单), "\n（这是这个仓库的第一次提交。）" if 无提交 else ""))
    else:
        说("已提交「加上任务板」，提交了 %d 个文件：%s%s" % (len(名单), 列出(名单, 20), "\n（这是这个仓库的第一次提交。）" if 无提交 else ""))
    return True, 名单


def 试跑确认步骤(目标, 不问, 不试跑):
    """提交以后（临时副本里要有提交才能建）：认出的 Python 测试命令真跑一遍，一个测试都没跑到就退回默认值。"""
    测 = 读测试命令(目标)
    if not 测.startswith("{python}"):
        return
    if 不试跑:
        说("没试跑（你说了 --不试跑），没法确认真跑到了测试。")
        return
    环境 = dict(os.environ)
    环境.pop("BOARD_ROOT", None)
    额外 = {}
    if 不问:
        环境["BOARD_TTY"] = "0"
        额外["stdin"] = subprocess.DEVNULL
    sys.stdout.flush()
    subprocess.run([sys.executable, os.path.join(目标, "工具包", "板.py"), "初始化", "--根", 目标, "--只试跑确认"], cwd=目标, env=环境, **额外)


def 补进上一次提交(目标, 相对):
    """试跑确认改了配置.json（退回默认值）：刚才那次提交是我们做的，直接并进去，不让读者的仓库里多一次零碎提交。"""
    if 脏文件们(目标, [相对]):
        代码, 出 = 跑git(目标, "--literal-pathspecs", "add", "--", 相对)
        if not 代码:
            跑git(目标, *(身份参数(目标) + ["--literal-pathspecs", "commit", "-q", "--amend", "--no-edit", "--", 相对]))


def 读测试命令(目标):
    try:
        with open(os.path.join(目标, "工具包", "配置.json"), encoding="utf-8-sig") as f:
            return str(json.load(f).get("测试命令") or "").strip()
    except (OSError, ValueError):
        return ""


def 打印下一步(目标, 升级):
    py = python叫法()
    测 = 读测试命令(目标)
    if 升级:
        说("下一步照旧：%s 工具包/板.py 看板  看一眼进度。" % py)
        return
    说("下一步（都在这个文件夹里做）：")
    说("  1. 建第一张卡（会一步一步问你）：%s 工具包/板.py 建卡" % py)
    说("  2. 开一个 AI 窗口，对它说：运行 %s 工具包/板.py 提示词 工位一，照打出来的做。" % py)
    说("  3. 再开一个窗口做验收，对它说：运行 %s 工具包/板.py 提示词 --验收 验收窗口，照打出来的做。" % py)
    说("  4. 看进度：%s 工具包/板.py 看板 ，然后打开 看板.html" % py)
    if not 测 or 测 == 默认测试命令:
        说("测试命令还没认出来：打开 工具包/配置.json，把「测试命令」改成你的（一条通过就退出码 0 的命令），再提交一次。")
    else:
        说("测试命令是「%s」；不对就改 工具包/配置.json。" % 测)


def 安装(目标, 建仓库=False, 提交=False, 不问=False, 不提交=False, 只列=False, 不试跑=False):
    if sys.version_info < (3, 9):
        raise 装不了("Python 版本太旧（%s），需要 3.9 以上。" % sys.version.split()[0])
    查git()
    if not os.path.isdir(目标):
        raise 装不了("这个文件夹不存在：%s\n先把它建好，或者用 --到 指一个已有的项目文件夹。" % 目标)
    不装在这里的文件夹(目标)
    交互 = 是交互() and not 不问
    if 只列:
        只列清单(目标, 建仓库)
        return
    新建 = 要有仓库(目标, 建仓库, 交互)
    # 提交前先记下 .gitignore 有没有读者没提交的改动：有的话我们不替他提交它。上一次装时我们自己写的（指纹和安装记录里一样）不算读者的
    忽略路 = os.path.join(目标, ".gitignore")
    代码, 状态 = 跑git(目标, "status", "--porcelain", "--", ".gitignore")
    忽略有未提交 = bool(状态.strip()) and os.path.exists(忽略路) and 读记录(目标)["建的"].get(".gitignore") != 指纹(读字节(忽略路))
    清单 = None
    故意不提交的 = []
    if 新建:
        补了 = 写安全忽略(目标)
        if 补了:
            说("已往 .gitignore 里补了几行，常见的密钥和依赖文件夹不会被提交：%s" % "、".join(补了))
        if not 不提交:
            # 刚建的仓库：AI 干活的副本只看得到提交过的东西，所以第一次提交把文件夹里现有的文件也带上。先把清单摆出来
            文件们, 总, 跳过, 要排除 = 算清单(目标)
            打印清单(文件们, 总, 跳过)
            太大 = len(文件们) > 清单太大的文件数 or 总 > 清单太大的字节数
            if 建仓库 or not 交互 or 问是否("把上面这些现有的文件也一起提交成第一次提交？（AI 干活的副本只看得到提交过的东西）", 默认=not 太大):
                清单 = 文件们
                写本机排除(目标, 要排除)
                故意不提交的 = [x[0] + ("/" if x[1] else "") for x in 要排除]
                忽略有未提交 = False   # 读者原有的 .gitignore 在清单里，会和别的现有文件一起进第一次提交
    无提交前 = not 有提交(目标)
    with 取工具包() as (源, 来源):
        前 = 我们碰的文件(目标)
        升级, 新增, 更新, 备份 = 拷工具包(源, 目标)
    if 升级:
        说("已升级工具包（来源：%s）：新增 %d 个文件，更新 %d 个。配置没动。" % (来源, len(新增), len(更新)))
        说("备份了：%s" % ("、".join(备份) if 备份 else "没有（你没改过里面的文件）"))
    else:
        说("已把工具包装到 %s（来源：%s，%d 个文件）。" % (os.path.join(目标, "工具包"), 来源, len(新增)))
    运行初始化(目标, 升级, 不问)
    记下我们建的(目标, 前)
    if not 忽略有未提交 and os.path.isfile(忽略路):  # 这份 .gitignore 是我们写的（或读者已提交过的）：记下指纹，下次重跑认得出
        记 = 读记录(目标)
        记["建的"][".gitignore"] = 指纹(读字节(忽略路))
        写记录(目标, 记)
    后 = 我们碰的文件(目标)
    本次改了 = [x for x in 后 if 后[x] != 前.get(x)]
    if 忽略有未提交:
        说("你的 .gitignore 里有没提交的改动：我加的几行留在里面，没替你提交它。")
    提交了, 名单 = 提交步骤(目标, 该提交的(目标, 本次改了, 忽略有未提交), 提交, 不提交, 交互, 新建, 清单)
    if not 升级 or (无提交前 and 提交了):
        试跑确认步骤(目标, 不问, 不试跑)
        if 提交了 and "工具包/配置.json" in 名单:
            补进上一次提交(目标, "工具包/配置.json")
    提示没提交的(目标, 故意不提交的)
    打印下一步(目标, 升级)


def 造解析器():
    p = argparse.ArgumentParser(prog="install.py", description="把工具包装进你的项目文件夹（装到当前文件夹，可用 --到 换）")
    p.add_argument("--到", metavar="路径", help="装到哪个文件夹，默认当前文件夹")
    p.add_argument("--建仓库", action="store_true", help="当前文件夹不是 git 仓库时，直接建一个（只运行 git init）；交互时不用加，会问你")
    p.add_argument("--提交", action="store_true", help="装好后提交新建的文件（只提交它们）；交互时不用加，会问你")
    p.add_argument("--不提交", action="store_true", help="装好后不提交，也不问")
    p.add_argument("--只列", action="store_true", help="只列出「建仓库」时会一起提交哪些文件，什么都不改、不建，然后退出")
    p.add_argument("--不试跑", action="store_true", help="装完不在临时副本里试跑你的测试（测试会连数据库、调外部服务的项目用）")
    p.add_argument("--不问", action="store_true", help="不管有没有终端，都不问任何问题（被 AI 调用时加上）；要建仓库、要提交就得自己带 --建仓库、--提交")
    return p


def main(argv=None):
    for 流 in (sys.stdout, sys.stderr):
        try:
            if not 流.isatty():
                流.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    解析器 = 造解析器()
    a = 解析器.parse_args(argv)
    if a.提交 and a.不提交:
        解析器.error("--提交 和 --不提交 不能一起用。")
    try:
        安装(os.path.abspath(a.到 or os.getcwd()), a.建仓库, a.提交, a.不问, a.不提交, a.只列, a.不试跑)
    except 装不了 as e:
        print(e.信息, file=sys.stderr)
        return e.码
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
