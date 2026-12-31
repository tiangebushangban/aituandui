# -*- coding: utf-8 -*-
"""第四版的测试：让用的人尽量省事。install.py（一条命令装）、初始化自动认测试命令和 AI 命令、建卡一步一步问、提示词子命令、
循环喂给 AI 的提示词已经填好。
在「工具包」的上一级目录运行：python3 -m unittest discover -s 工具包/测试 -v
"""
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import unittest
import unittest.mock
import zipfile
import importlib.util

import test_远端与循环 as 基
from test_板 import 合并基类, 板测试基类, 带超时跑, 新临时目录, 读文本, 写文本, 进程根, 脚本

工具包目录 = os.path.dirname(脚本)
仓库根 = os.path.dirname(工具包目录)
安装脚本 = os.path.join(仓库根, "install.py")
sys.path.insert(0, 工具包目录)
import 板  # noqa: E402  进程内直接调函数用

不是windows = unittest.skipIf(os.name == "nt", "这几条用 shell 脚本当假命令，Windows 上不测")
身份环境 = dict(GIT_AUTHOR_NAME="测试", GIT_COMMITTER_NAME="测试", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_EMAIL="t@t")


def 跑git(目录, *参数, 检查=True):
    r = subprocess.run(["git", "-C", 目录, "-c", "core.quotepath=false"] + list(参数), env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, **身份环境), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    if 检查 and r.returncode != 0:
        raise AssertionError("git %s 失败：%s" % (参数, r.stdout))
    return r.stdout.strip()


def 造源(目录):
    """照真工具包的样子造一份「仓库」：工具包里有 板.py、循环.py、README、提示词，外加一个 测试/ 和一个 __pycache__/，用来确认它们不会被装进读者的项目。"""
    工具 = os.path.join(目录, "工具包")
    os.makedirs(os.path.join(工具, "测试"))
    os.makedirs(os.path.join(工具, "__pycache__"))
    for 名 in ("板.py", "循环.py", "README.md"):
        shutil.copy(os.path.join(工具包目录, 名), 工具)
    shutil.copytree(os.path.join(工具包目录, "提示词"), os.path.join(工具, "提示词"))
    写文本(os.path.join(工具, "测试", "test_我们自己的.py"), "raise SystemExit('这个测试不该出现在读者的项目里')\n")
    with open(os.path.join(工具, "__pycache__", "板.cpython-39.pyc"), "wb") as f:
        f.write(b"\0\0")
    写文本(os.path.join(工具, "配置.json"), json.dumps({"测试命令": "源里不该被拷的"}))  # 谁在源仓库里跑过初始化就会有：读者的配置只能是读者自己的
    写文本(os.path.join(目录, "README.md"), "# 仓库首页\n")
    return 目录


def 打zip(源目录, zip路径, 顶层="aituandui-main"):
    with zipfile.ZipFile(zip路径, "w", zipfile.ZIP_DEFLATED) as z:
        for 夹, _, 文件 in os.walk(源目录):
            for 名 in 文件:
                全 = os.path.join(夹, 名)
                z.write(全, 顶层 + "/" + os.path.relpath(全, 源目录).replace(os.sep, "/"))
    return zip路径


def 读字节(路径):
    with open(路径, "rb") as f:
        return f.read()


def 装假命令(目录, 名, 脚本内容="exit 0"):
    路径 = os.path.join(目录, 名)
    写文本(路径, "#!/bin/sh\n" + 脚本内容 + "\n")
    os.chmod(路径, os.stat(路径).st_mode | stat.S_IXUSR)
    return 路径


class 安装基类(unittest.TestCase):
    def setUp(self):
        self.外层 = 新临时目录("安装-")
        self.addCleanup(shutil.rmtree, self.外层, True)
        self.项目 = os.path.join(self.外层, "我的项目")
        os.makedirs(self.项目)
        self.源 = 造源(os.path.join(self.外层, "源仓库"))

    def 环境(self, **额外):
        环 = dict(os.environ, PYTHONIOENCODING="utf-8", TMPDIR=进程根, TEMP=进程根, TMP=进程根, HOME=self.外层, USERPROFILE=self.外层, XDG_CONFIG_HOME=self.外层,
                 GIT_CONFIG_NOSYSTEM="1", AITUANDUI_SOURCE=self.源, BOARD_TTY="0")
        for 键 in ("BOARD_ROOT", "BOARD_WORKER", "BOARD_NOW"):
            环.pop(键, None)
        环.update(额外)
        return 环

    def 装(self, *参数, 输入=None, 目录=None, 环境额外=None):
        r = 带超时跑([sys.executable, 安装脚本] + list(参数), self.环境(**(环境额外 or {})), 目录 or self.项目, 120, 输入)
        r.输出 = r.stdout
        return r

    def 是仓库(self, 目录=None):
        return os.path.isdir(os.path.join(目录 or self.项目, ".git"))

    def 路(self, *段):
        return os.path.join(self.项目, *段)

    def 提交的文件(self, 提交="HEAD"):
        return set(跑git(self.项目, "show", "--name-only", "--format=", 提交).splitlines())

    def 提交数(self):
        r = subprocess.run(["git", "-C", self.项目, "rev-list", "--count", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
        return r.stdout.strip() if r.returncode == 0 else "0"

    def 先有一次提交(self):
        跑git(self.项目, "init", "-q", "-b", "main")
        写文本(self.路("读者的.txt"), "读者自己的文件\n")
        跑git(self.项目, "add", "读者的.txt")
        跑git(self.项目, "commit", "-q", "-m", "读者的第一次提交")


class 一条命令装(安装基类):
    def 检查装好了(self, r):
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(self.是仓库())
        self.assertEqual(跑git(self.项目, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")  # 刚建的空仓库：有一次提交
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertIn("工具包/板.py", 文件们)
        self.assertIn("工具包/提示词/工位循环.md", 文件们)
        self.assertIn("规矩.md", 文件们)
        self.assertIn("读者的.txt", 文件们)  # 新建的仓库：读者现有的文件也进第一次提交
        self.assertTrue(os.path.isfile(self.路("工具包", "板.py")))
        self.assertFalse(os.path.exists(self.路("工具包", "测试")), "我们自己的测试不该装进读者的项目")
        self.assertFalse(os.path.exists(self.路("工具包", "__pycache__")))
        self.assertNotIn("源里不该被拷的", 读文本(self.路("工具包", "配置.json")))
        self.assertFalse(any("测试" in x or "pycache" in x for x in 文件们))
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=no"), "")

    def test_空文件夹带建仓库参数_从本地文件夹装并认出测试命令(self):
        写文本(self.路("package.json"), json.dumps({"scripts": {"test": "node t.js"}}))
        写文本(self.路("读者的.txt"), "读者自己的文件\n")
        r = self.装("--建仓库")
        self.检查装好了(r)
        配 = json.loads(读文本(self.路("工具包", "配置.json")))
        self.assertEqual(配["测试命令"], "npm install && npm test")
        self.assertIn("npm install && npm test", r.输出)
        self.assertIn("工位一", r.输出)
        self.assertLessEqual(len(r.输出.split("下一步（")[1].strip().splitlines()), 8)

    def test_从本地zip装也一样(self):
        包 = 打zip(self.源, os.path.join(self.外层, "main.zip"))
        写文本(self.路("读者的.txt"), "读者自己的文件\n")
        r = self.装("--建仓库", 环境额外={"AITUANDUI_SOURCE": 包})
        self.检查装好了(r)
        self.assertIn("本地压缩包", r.输出)

    def test_没建仓库也没参数_非交互就拒绝并说清原因(self):
        r = self.装()
        self.assertEqual(r.returncode, 2, r.输出)
        self.assertIn("--建仓库", r.输出)
        self.assertIn("不是 git 仓库", r.输出)
        self.assertFalse(self.是仓库())
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_交互时问要不要建仓库_答是就建(self):
        r = self.装(输入="y\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("建一个？", r.输出)
        self.assertTrue(self.是仓库())
        self.assertTrue(os.path.isfile(self.路("工具包", "板.py")))

    def test_交互时答不就什么都不装(self):
        r = self.装(输入="n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertFalse(self.是仓库())
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_没有git就说怎么装_退出码不是0(self):
        空夹 = os.path.join(self.外层, "空")
        os.makedirs(空夹)
        r = self.装("--建仓库", 环境额外={"PATH": 空夹})
        self.assertNotEqual(r.returncode, 0, r.输出)
        for 词 in ("xcode-select", "winget", "apt"):
            self.assertIn(词, r.输出)
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_已经是仓库_不带提交参数就不提交_带了才提交且不碰读者暂存的改动(self):
        self.先有一次提交()
        写文本(self.路("暂存的.txt"), "读者暂存着的\n")
        跑git(self.项目, "add", "暂存的.txt")
        写文本(self.路("读者的.txt"), "读者改了还没暂存\n")
        r = self.装()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")
        self.assertIn("没有提交", r.输出)
        r = self.装("--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "2")
        提了 = self.提交的文件()
        self.assertIn("工具包/板.py", 提了)
        self.assertNotIn("暂存的.txt", 提了)
        self.assertNotIn("读者的.txt", 提了)
        self.assertEqual(跑git(self.项目, "diff", "--cached", "--name-only"), "暂存的.txt")  # 读者暂存的还在暂存区
        self.assertEqual(跑git(self.项目, "diff", "--name-only"), "读者的.txt")  # 改了没暂存的也原样

    def test_交互时问要不要提交_答不就不提交_以后加提交参数重跑还能补上(self):
        self.先有一次提交()
        写文本(self.路("go.mod"), "module x\n")  # 让初始化认得出测试命令：管道输入不分行缓冲，它要是也提问，会把后面的回答一起吃掉
        r = self.装(输入="n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("提交它们吗", r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")
        r = self.装("--提交")  # 这回文件早就装好了，没有「这次新装」的：靠安装记录认出哪些还是我们的、还没提交
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "2", r.输出)
        self.assertIn("工具包/板.py", self.提交的文件())

    def test_交互时问要不要提交_答是就提交(self):
        self.先有一次提交()
        写文本(self.路("go.mod"), "module x\n")
        r = self.装(输入="y\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "2", r.输出)
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=no"), "")

    def test_读者的gitignore有没提交的改动_不替他提交它(self):
        写文本(self.路(".gitignore"), "a\n")
        跑git(self.项目, "init", "-q", "-b", "main")
        跑git(self.项目, "add", ".gitignore")
        跑git(self.项目, "commit", "-q", "-m", "读者的")
        写文本(self.路(".gitignore"), "a\nb\n")
        r = self.装("--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn(".gitignore", self.提交的文件())
        self.assertIn(".gitignore", 跑git(self.项目, "diff", "--name-only"))
        self.assertIn("任务卡/", 读文本(self.路(".gitignore")))
        self.assertIn("b", 读文本(self.路(".gitignore")).splitlines())

    def test_用c加exec的写法也能跑_和网上那条命令一样(self):
        for 模式 in ("rb", "r"):
            with self.subTest(模式=模式):
                夹 = os.path.join(self.外层, "用exec-" + 模式)
                os.makedirs(夹)
                代码 = "exec(open(%r, %r%s).read())" % (安装脚本, 模式, "" if 模式 == "rb" else ", encoding='utf-8'")
                r = 带超时跑([sys.executable, "-c", 代码, "--建仓库"], self.环境(), 夹, 120)
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertTrue(os.path.isfile(os.path.join(夹, "工具包", "板.py")))
                self.assertEqual(跑git(夹, "rev-list", "--count", "HEAD"), "1")

    def test_到参数换一个文件夹装(self):
        别处 = os.path.join(self.外层, "别的项目")
        os.makedirs(别处)  # --到 要指一个已经有的文件夹，不存在就直接说不存在
        r = self.装("--建仓库", "--到", 别处, 目录=self.外层)
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(os.path.isfile(os.path.join(别处, "工具包", "板.py")))
        self.assertFalse(os.path.exists(os.path.join(self.外层, "工具包")))

    def test_装完用板自己能走通_建卡_提示词(self):
        r = self.装("--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        板路径 = self.路("工具包", "板.py")
        环 = self.环境()
        r = 带超时跑([sys.executable, 板路径, "建卡", "试一试", "--验收", "看到通过", "--最晚", "2099-01-01 12:00", "--原话", "试"], 环, self.项目, 60)
        self.assertEqual(r.returncode, 0, r.stdout)
        r = 带超时跑([sys.executable, 板路径, "提示词", "--不复制"], 环, self.项目, 60)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(板路径.replace("\\", "/"), r.stdout.replace("\\", "/"))   # 提示词里的路径统一写成正斜杠、带引号（Windows 上也是）


class 升级(安装基类):
    def test_升级时配置一个字不动_改过的文件备份成旧_没改过的直接换(self):
        r = self.装("--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        配置路径 = self.路("工具包", "配置.json")
        配 = json.loads(读文本(配置路径))
        配.update({"测试命令": "make 我自己的", "等待分钟数": 9, "我加的项": "x"})
        写文本(配置路径, json.dumps(配, ensure_ascii=False, indent=4) + "\n")
        配前 = 读字节(配置路径)
        写文本(self.路("规矩.md"), "读者自己改过的规矩\n")
        改过 = self.路("工具包", "提示词", "工位循环.md")
        写文本(改过, 读文本(改过) + "\n读者加的一句\n")
        # 我们出了新版：工位循环.md、验收窗口.md、板.py 都变了
        for 相对 in ("提示词/工位循环.md", "提示词/验收窗口.md", "板.py"):
            路 = os.path.join(self.源, "工具包", *相对.split("/"))
            写文本(路, 读文本(路) + "\n# 新版加的一行\n")
        r = self.装()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("已升级", r.输出)
        self.assertIn("配置没动", r.输出)
        self.assertEqual(读字节(配置路径), 配前)
        self.assertIn("工位循环.md.旧", r.输出)
        self.assertIn("读者加的一句", 读文本(改过 + ".旧"))
        self.assertNotIn("读者加的一句", 读文本(改过))
        self.assertIn("新版加的一行", 读文本(改过))
        self.assertFalse(os.path.exists(self.路("工具包", "提示词", "验收窗口.md.旧")), "读者没改过的文件不用备份")
        self.assertIn("新版加的一行", 读文本(self.路("工具包", "提示词", "验收窗口.md")))
        self.assertIn("新版加的一行", 读文本(self.路("工具包", "板.py")))
        self.assertEqual(读文本(self.路("规矩.md")), "读者自己改过的规矩\n")

    def test_同一版重装_什么都不换_也没有备份(self):
        self.assertEqual(self.装("--建仓库").returncode, 0)
        r = self.装()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("更新 0 个", r.输出)
        self.assertIn("没有（你没改过里面的文件）", r.输出)
        self.assertEqual([x for x in os.listdir(self.路("工具包")) if x.endswith(".旧")], [])

    def test_没有安装记录的旧工具包_有差别的文件当成改过先备份(self):
        self.assertEqual(self.装("--建仓库").returncode, 0)
        os.remove(self.路("工具包", ".安装记录.json"))
        路 = os.path.join(self.源, "工具包", "板.py")
        写文本(路, 读文本(路) + "\n# 新版\n")
        r = self.装()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(os.path.exists(self.路("工具包", "板.py.旧")))

    def test_升级时已经有的旧备份不会被盖掉(self):
        self.assertEqual(self.装("--建仓库").returncode, 0)
        提示 = self.路("工具包", "提示词", "工位循环.md")
        写文本(提示, "第一次改\n")
        新 = os.path.join(self.源, "工具包", "提示词", "工位循环.md")
        写文本(新, 读文本(新) + "\n新版一\n")
        self.assertEqual(self.装().returncode, 0)
        写文本(提示, "第二次改\n")
        写文本(新, 读文本(新) + "\n新版二\n")
        self.assertEqual(self.装().returncode, 0)
        self.assertIn("第一次改", 读文本(提示 + ".旧"))
        self.assertIn("第二次改", 读文本(提示 + ".旧2"))


class 取工具包的办法(安装基类):
    """不碰网络：把 install.py 当模块读进来，换掉里面的地址。"""

    def 装载(self):
        规格 = importlib.util.spec_from_file_location("install_模块_%d" % id(self), 安装脚本)
        模块 = importlib.util.module_from_spec(规格)
        规格.loader.exec_module(模块)
        return 模块

    def test_git_clone优先(self):
        远 = os.path.join(self.外层, "远端")
        shutil.copytree(self.源, 远)
        跑git(远, "init", "-q", "-b", "main")
        跑git(远, "add", "-A")
        跑git(远, "commit", "-q", "-m", "x")
        模块 = self.装载()
        模块.仓库地址 = pathlib.Path(远).as_uri()
        with unittest.mock.patch.dict(os.environ, {"AITUANDUI_SOURCE": ""}):
            with 模块.取工具包() as (源, 来源):
                self.assertEqual(来源, "git clone")
                self.assertTrue(os.path.isfile(os.path.join(源, "板.py")))
                临时 = 源
        self.assertFalse(os.path.exists(临时), "用完要清掉临时文件夹")

    def test_clone不行就下压缩包(self):
        包 = 打zip(self.源, os.path.join(self.外层, "main.zip"))
        模块 = self.装载()
        模块.仓库地址 = os.path.join(self.外层, "不存在的仓库")
        模块.压缩包地址 = pathlib.Path(包).as_uri()
        with unittest.mock.patch.dict(os.environ, {"AITUANDUI_SOURCE": ""}):
            with 模块.取工具包() as (源, 来源):
                self.assertEqual(来源, "压缩包")
                self.assertTrue(os.path.isfile(os.path.join(源, "板.py")))

    def test_都取不到就说清怎么手动下载(self):
        模块 = self.装载()
        模块.仓库地址 = os.path.join(self.外层, "不存在的仓库")
        模块.压缩包地址 = pathlib.Path(os.path.join(self.外层, "不存在.zip")).as_uri()
        with unittest.mock.patch.dict(os.environ, {"AITUANDUI_SOURCE": ""}):
            with self.assertRaises(模块.装不了) as 抓:
                with 模块.取工具包():
                    pass
        for 词 in ("Download ZIP", "工具包", "板.py 初始化", "git clone 失败"):
            self.assertIn(词, 抓.exception.信息)

    def test_压缩包里带点点的路径不会写到外面(self):
        包 = os.path.join(self.外层, "坏.zip")
        with zipfile.ZipFile(包, "w") as z:
            z.writestr("aituandui-main/工具包/板.py", "print('x')\n")
            z.writestr("aituandui-main/工具包/../../出界.txt", "坏\n")
            z.writestr("aituandui-main/其他/文件.txt", "不是工具包\n")
        模块 = self.装载()
        到 = os.path.join(self.外层, "解开")
        os.makedirs(到)
        模块.从zip取出(包, 到)
        self.assertTrue(os.path.isfile(os.path.join(到, "工具包", "板.py")))
        self.assertFalse(os.path.exists(os.path.join(self.外层, "出界.txt")))
        self.assertFalse(os.path.exists(os.path.join(到, "其他")))
        self.assertEqual(sorted(os.listdir(到)), ["工具包"])


class 自动认测试命令(unittest.TestCase):
    def setUp(self):
        self.夹 = 新临时目录("认命令-")
        self.addCleanup(shutil.rmtree, self.夹, True)
        self.py = "{python}"

    def 写(self, 名, 内容=""):
        路 = os.path.join(self.夹, *名.split("/"))
        os.makedirs(os.path.dirname(路), exist_ok=True)
        写文本(路, 内容)

    def 认(self):
        结果 = 板.认测试命令(self.夹)
        return 结果[0] if 结果 else None

    def test_npm_有脚本才算_npm默认的那句不算(self):
        self.写("package.json", json.dumps({"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}}))
        self.assertIsNone(self.认())
        self.写("package.json", json.dumps({"scripts": {"build": "x"}}))
        self.assertIsNone(self.认())
        self.写("package.json", json.dumps({"scripts": {"test": "jest"}}))
        self.assertEqual(self.认(), "npm install && npm test")

    def test_有pnpm或yarn的锁文件就用它(self):
        self.写("package.json", json.dumps({"scripts": {"test": "vitest"}}))
        self.写("yarn.lock")
        self.assertEqual(self.认(), "yarn install --frozen-lockfile && yarn test")
        self.写("pnpm-lock.yaml")
        self.assertEqual(self.认(), "pnpm install --frozen-lockfile && pnpm test")

    def test_package_json写坏了不报错_当没有(self):
        self.写("package.json", "{坏的")
        self.assertIsNone(self.认())

    def test_pytest(self):
        self.写("pytest.ini", "[pytest]\n")
        self.assertEqual(self.认(), "%s -m pytest -q" % self.py)

    def test_pytest_从pyproject或conftest认(self):
        self.写("pyproject.toml", "[tool.pytest.ini_options]\n")
        self.assertEqual(self.认(), "%s -m pytest -q" % self.py)
        os.remove(os.path.join(self.夹, "pyproject.toml"))
        self.assertIsNone(self.认())
        self.写("tests/conftest.py")
        self.assertEqual(self.认(), "%s -m pytest -q" % self.py)

    def test_unittest_文件在最上层(self):
        self.写("test_a.py", "import unittest\n")
        self.assertEqual(self.认(), "%s -m unittest" % self.py)

    def test_unittest_文件都在一个子文件夹里_指给它(self):
        self.写("tests/test_a.py", "import unittest\n")
        self.assertEqual(self.认(), "%s -m unittest discover -s tests" % self.py)

    def test_unittest_只有_test结尾的文件_换匹配规则(self):
        self.写("a_test.py", "import unittest\n")
        self.assertEqual(self.认(), '%s -m unittest discover -p "*_test.py"' % self.py)

    def test_unittest_测试分在几个并列的文件夹里_从最上层找(self):
        self.写("a/test_x.py", "import unittest\n")
        self.写("b/test_y.py", "import unittest\n")
        self.assertIsNone(self.认(), "两个都不是包，从最上层找不到：这样认出的命令会一个测试都不跑也算过，宁可不认")
        self.写("a/__init__.py")
        self.写("b/__init__.py")
        self.assertEqual(self.认(), "%s -m unittest" % self.py)
        os.remove(os.path.join(self.夹, "a", "__init__.py"))
        os.remove(os.path.join(self.夹, "b", "__init__.py"))
        self.写("tests/unit/test_x.py", "import unittest\n")
        self.写("tests/e2e/test_y.py", "import unittest\n")
        os.remove(os.path.join(self.夹, "a", "test_x.py"))
        os.remove(os.path.join(self.夹, "b", "test_y.py"))
        self.assertEqual(self.认(), "%s -m unittest discover -s tests" % self.py)

    def test_认出来的unittest真能跑到测试(self):
        """认出的命令不能「跑了 0 个测试也算过」：子文件夹没有 __init__.py 时尤其要小心。"""
        self.写("tests/test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n")
        命令 = self.认().replace(self.py, '"%s"' % sys.executable, 1)
        r = subprocess.run(命令, shell=True, cwd=self.夹, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Ran 1 test", r.stdout)

    def test_go_cargo_mvn(self):
        self.写("go.mod", "module x\n")
        self.assertEqual(self.认(), "go test ./...")
        os.remove(os.path.join(self.夹, "go.mod"))
        self.写("Cargo.toml")
        self.assertEqual(self.认(), "cargo test")
        os.remove(os.path.join(self.夹, "Cargo.toml"))
        self.写("pom.xml")
        self.assertEqual(self.认(), "mvn -q test")

    def test_gradle_有gradlew用它(self):
        self.写("build.gradle")
        self.assertEqual(self.认(), "gradle test")
        self.写("gradlew")
        self.写("gradlew.bat")
        self.assertEqual(self.认(), "gradlew.bat test" if os.name == "nt" else "./gradlew test")
        os.remove(os.path.join(self.夹, "build.gradle"))
        self.写("build.gradle.kts")
        self.assertEqual(self.认(), "gradlew.bat test" if os.name == "nt" else "./gradlew test")

    def test_makefile里有test目标(self):
        self.写("Makefile", "build:\n\techo b\n")
        self.assertIsNone(self.认())
        self.写("Makefile", "build:\n\techo b\n\ntest:\n\techo t\n")
        self.assertEqual(self.认(), "make test")

    def test_什么都认不出就是None(self):
        self.写("README.md", "你好\n")
        self.写("src/main.c", "int main(){}\n")
        self.assertIsNone(self.认())

    def test_跳过工具包自己的测试和依赖文件夹(self):
        self.写("工具包/测试/test_板.py", "import unittest\n")
        self.写("工具包/conftest.py")
        self.写("node_modules/x/test_y.py", "")
        self.写(".venv/lib/test_z.py", "")
        self.assertIsNone(self.认())
        self.写("测试夹/test_我的.py", "import unittest\n")
        self.assertEqual(self.认(), "%s -m unittest discover -s 测试夹" % self.py)

    def test_按优先顺序_npm先于pytest先于unittest先于go(self):
        self.写("go.mod", "module x\n")
        self.写("test_a.py", "import unittest\n")
        self.assertEqual(self.认(), "%s -m unittest" % self.py)
        self.写("pytest.ini", "")
        self.assertEqual(self.认(), "%s -m pytest -q" % self.py)
        self.写("package.json", json.dumps({"scripts": {"test": "jest"}}))
        self.assertEqual(self.认(), "npm install && npm test")


class 强删(unittest.TestCase):
    """Windows 上 .git 里的文件是只读的，shutil.rmtree(ignore_errors=True) 悄悄删不掉，留下半截文件夹。
    （Windows 实测：第二台电脑初始化被拒绝以后，任务卡/.git 还留着，和「什么都不动」对不上。）
    在 Mac 上用「只读文件放在不可写的文件夹里」模拟同一类删不掉。"""
    def test_里面有只读文件和不可写文件夹也删得掉(self):
        根 = 新临时目录("强删-")
        self.addCleanup(板.强删, 根)
        子 = os.path.join(根, "子")
        os.makedirs(子)
        文件 = os.path.join(子, "只读.txt")
        写文本(文件, "x\n")
        os.chmod(文件, 0o444)
        os.chmod(子, 0o555)
        shutil.rmtree(根, ignore_errors=True)
        if os.name != "nt":
            self.assertTrue(os.path.exists(根), "前提：普通的 rmtree(ignore_errors=True) 在这里删不掉")
        板.强删(根)
        self.assertFalse(os.path.exists(根))

    def test_不存在的路径不报错(self):
        板.强删(os.path.join(新临时目录("强删-"), "没有这个"))


class 初始化自动填(板测试基类):
    def 配置(self):
        return json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))

    def test_认出来就写进配置并说一声(self):
        写文本(os.path.join(self.根, "go.mod"), "module x\n")
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.配置()["测试命令"], "go test ./...")
        self.assertIn("测试命令：自动认成 go test ./...；不对就改 工具包/配置.json", r.输出)
        self.assertNotIn("下一步：把", r.输出)

    def test_读者自己改过的不动(self):
        self.初始化()
        self.改配置(测试命令="我自己的命令")
        写文本(os.path.join(self.根, "go.mod"), "module x\n")
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.配置()["测试命令"], "我自己的命令")
        self.assertNotIn("自动认成", r.输出)

    def test_工具包自己的测试不算(self):
        os.makedirs(os.path.join(self.根, "工具包", "测试"))
        写文本(os.path.join(self.根, "工具包", "测试", "test_板.py"), "")
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.配置()["测试命令"], 板.默认配置["测试命令"])
        self.assertIn("下一步：把", r.输出)

    def test_认不出_非交互就保持默认并照旧提示(self):
        r = self.跑("初始化")
        self.assertEqual(self.配置()["测试命令"], 板.默认配置["测试命令"])
        self.assertNotIn("直接回车先跳过", r.输出)
        self.assertIn("测试命令", r.输出)

    def test_认不出_交互终端里问一句_回车就跳过_写了就记下(self):
        r = self.跑("初始化", 环境额外={"BOARD_TTY": "1"}, 输入="\n")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("直接回车先跳过", r.输出)
        self.assertEqual(self.配置()["测试命令"], 板.默认配置["测试命令"])
        r = self.跑("初始化", 环境额外={"BOARD_TTY": "1"}, 输入="make check\n")
        self.assertEqual(self.配置()["测试命令"], "make check")

    def test_输入流到头了也不卡(self):
        r = self.跑("初始化", 环境额外={"BOARD_TTY": "1"}, 输入="")
        self.assertEqual(r.returncode, 0, r.输出)

    def test_不动配置参数_什么都不改(self):
        self.初始化()
        配前 = 读文本(os.path.join(self.根, "工具包", "配置.json"))
        写文本(os.path.join(self.根, "go.mod"), "module x\n")
        r = self.跑("初始化", "--不动配置")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(读文本(os.path.join(self.根, "工具包", "配置.json")), 配前)

    @不是windows
    def test_claude在PATH上就填AI命令_白名单带测试命令_不放开权限(self):
        假 = os.path.join(self.外层, "假bin")
        os.makedirs(假)
        装假命令(假, "claude")
        写文本(os.path.join(self.根, "go.mod"), "module x\n")
        r = self.跑("初始化", 环境额外={"PATH": 假 + os.pathsep + os.environ["PATH"]})
        self.assertEqual(r.returncode, 0, r.输出)
        命令 = self.配置()["AI 命令"]
        self.assertEqual(命令[:3], ["claude", "-p", "--allowedTools"])
        self.assertEqual(len(命令), 6)
        白 = 命令[3].split(",")
        # Claude Code 里 Edit 只管改已有的文件，新建文件要 Write（2.1.311 实测：没有 Write，新建被拒）
        self.assertEqual(白[:4], ["Read", "Edit", "Write", "Bash(git *)"])
        # 工作区在项目文件夹旁边，不在启动目录里：不加 --add-dir，AI 没法 cd 进去跑测试（实测：cd 被拒）
        self.assertEqual(命令[4], "--add-dir")
        self.assertEqual(命令[5], "../%s-工作区" % os.path.basename(self.根))
        self.assertIn("Bash(%s *)" % 板.可用python名(), 白)
        self.assertIn("Bash(go test ./...)", 白)
        self.assertNotIn("danger" + "ously", json.dumps(命令))
        self.assertNotIn("skip", json.dumps(命令).lower())
        self.assertIn("无人值守才用到；用别的工具就改这一项", r.输出)

    @不是windows
    def test_配了工作区根目录_add_dir跟着它走(self):
        假 = os.path.join(self.外层, "假bin")
        os.makedirs(假)
        装假命令(假, "claude")
        写文本(os.path.join(self.根, "go.mod"), "module x\n")
        self.初始化()
        self.改配置(**{"工作区根目录": "/data/ws"})
        self.assertEqual(板.AI白名单命令("{python} -m unittest", self.根, self.配置())[-2:], ["--add-dir", "/data/ws"])

    @不是windows
    def test_AI命令读者填过的不动_PATH上没有claude也不填(self):
        假 = os.path.join(self.外层, "假bin")
        os.makedirs(假)
        装假命令(假, "claude")
        self.初始化()
        self.assertEqual(self.配置()["AI 命令"], [])  # PATH 上没有 claude
        self.改配置(**{"AI 命令": ["别家的工具", "{提示词文件}"]})
        r = self.跑("初始化", 环境额外={"PATH": 假 + os.pathsep + os.environ["PATH"]})
        self.assertEqual(self.配置()["AI 命令"], ["别家的工具", "{提示词文件}"])
        self.assertNotIn("AI 命令：", r.输出)


class 建卡一步一步问(板测试基类):
    问答 = "第一张卡\n跑 python3 -m unittest，全部通过\n打开页面看到按钮\n\n\n说明页加个按钮\n"

    def setUp(self):
        super().setUp()
        self.初始化()

    def test_交互时不带标题_一步一步问_最晚回车就是三天后十八点(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入=self.问答, 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("直接回车就是 2026-12-16 18:00", r.输出)
        头 = self.头("001")
        self.assertEqual(头["标题"], "第一张卡")
        self.assertRegex(头["预计完成"], r"^2026-12-16 18:00 [+-][0-9]{2}[:][0-9]{2}$")
        self.assertEqual(头["老板原话"], "说明页加个按钮")
        卡 = self.读("001")
        self.assertIn("- 跑 python3 -m unittest，全部通过", 卡)
        self.assertIn("- 打开页面看到按钮", 卡)
        self.assertEqual(self.跑("检查").returncode, 0)

    def test_原话可以空(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n验收一\n\n2026-12-20 09:30\n\n一句来源\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["预计完成"], "2026-12-20 09:30")
        self.assertEqual(self.头("001")["老板原话"], "")
        self.assertIn("来源: 一句来源", self.读("001"))  # 原话空着就问来源，建出的卡过得了检查

    def test_验收为空会再问_至少一条(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n\n\n验收一\n\n\n\n来源\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(r.输出.count("至少要写一条"), 2)
        self.assertIn("- 验收一", self.读("001"))

    def test_最晚格式不对会再问(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n验收一\n\n明天下午\n2026-12-14 08:00\n\n来源\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("格式要是 YYYY-MM-DD HH:MM", r.输出)
        self.assertEqual(self.头("001")["预计完成"], "2026-12-14 08:00")

    def test_标题为空会再问(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="\n标题\n验收一\n\n\n\n来源\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["标题"], "标题")

    def test_输入中途断了就拒建_没留半张卡(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 2, r.输出)
        self.assertEqual([x for x in os.listdir(self.卡目录) if x.endswith(".md")], [])

    def test_非交互不带标题_照旧报参数错(self):
        r = self.跑("建卡", "--验收", "x", "--最晚", "2099-01-01 12:00")
        self.assertEqual(r.returncode, 2, r.输出)
        self.assertIn("缺标题", r.输出)
        self.assertEqual([x for x in os.listdir(self.卡目录) if x.endswith(".md")], [])

    def test_带标题的老写法不受影响(self):
        self.assertEqual(self.建("老写法"), "001")

    def test_函数接受注入的输入函数(self):
        答 = iter(["标题甲", "验收甲", "", "", "原话甲"])
        提示们 = []

        def 读(提示):
            提示们.append(提示)
            return next(答)
        ns = 板.造解析器().parse_args(["建卡"])
        with unittest.mock.patch.dict(os.environ, {"BOARD_NOW": "2026-12-13 10:00"}), unittest.mock.patch("builtins.print"):
            板.问卡(ns, 读)
        self.assertEqual((ns.标题, ns.验收, ns.原话), ("标题甲", ["验收甲"], "原话甲"))
        self.assertRegex(ns.最晚, r"^2026-12-16 18:00 [+-][0-9]{2}[:][0-9]{2}$")
        self.assertTrue(any("2026-12-16 18:00" in x for x in 提示们))


class 提示词子命令(板测试基类):
    def setUp(self):
        super().setUp()
        shutil.copytree(os.path.join(工具包目录, "提示词"), os.path.join(self.根, "工具包", "提示词"))
        self.初始化()
        self.改配置(测试命令="python3 -m unittest", 主分支="trunk", 等待分钟数=7)

    def 提示(self, *参数, **键):
        r = self.跑("提示词", "--不复制", *参数, **键)
        self.assertEqual(r.returncode, 0, r.输出)
        return r.输出

    def 没有空(self, 文):
        self.assertEqual(sorted(set(re.findall(r"〈[^〉\n]*〉", 文)) - {"〈卡号〉", "〈分支名〉"}), [])

    def test_工位提示词_要填的空全填好_留给AI的原样保留(self):
        文 = self.提示("工位二")
        self.没有空(文)
        self.assertIn("〈卡号〉", 文)
        self.assertIn("你是工位二，一个 AI 工位", 文)
        self.assertIn("--工位 工位二", 文)
        板路径 = os.path.join(self.根, "工具包", "板.py")
        self.assertIn(板路径.replace("\\", "/"), 文.replace("\\", "/"))
        self.assertRegex(文.replace("\\", "/").replace('"', ""), r"板命令一律这样调用：\S+ " + re.escape(板路径.replace("\\", "/")) + " 子命令")
        self.assertIn("项目-工作区", 文)
        self.assertIn("trunk", 文)
        self.assertIn("python3 -m unittest", 文)
        self.assertIn("7分钟", 文)
        self.assertNotIn("先填这几个空", 文)
        self.assertNotIn("| 占位 |", 文)
        self.assertFalse(文.startswith("#"))

    def test_默认名字是工位一和验收窗口(self):
        self.assertIn("你是工位一，", self.提示())
        文 = self.提示("--验收")
        self.assertIn("你是验收窗口，", 文)
        self.assertIn("项目-验收区", 文)

    def test_验收提示词_也全填好(self):
        文 = self.提示("--验收", "验收一号")
        self.没有空(文)
        self.assertIn("你是验收一号，", 文)
        self.assertIn("--工位 验收一号", 文)
        self.assertNotIn("先填这几个空", 文)

    def test_没配代码远端_验收提示词里没有代码远端名也没有取分支那一步(self):
        文 = self.提示("--验收")
        self.assertNotIn("〈代码远端名〉", 文)
        self.assertNotIn("fetch", 文)
        self.assertNotIn("【代码远端】", 文)
        self.assertNotIn("FETCH_HEAD", 文)
        self.assertIn("worktree add --detach", 文)

    def test_配了代码远端_就带上取分支那一步(self):
        self.改配置(代码远端="origin")
        文 = self.提示("--验收")
        self.没有空(文)
        self.assertIn(" fetch origin 〈分支名〉", 文)
        self.assertIn("FETCH_HEAD", 文)
        self.assertNotIn("【代码远端】", 文)

    def test_配置里改工作区位置(self):
        self.改配置(工作区根目录="/大盘/工作区", 验收工作区根目录="/大盘/验收区")
        self.assertIn("/大盘/工作区/工位一-〈卡号〉", self.提示())
        self.assertIn("/大盘/验收区/〈卡号〉", self.提示("--验收"))

    def test_代码仓库在别处时_git命令指到代码仓库(self):
        self.改配置(仓库目录="../代码在这")
        文 = self.提示()
        self.assertIn("worktree remove", 文)
        self.assertIn("git -C %s worktree remove" % os.path.normpath(os.path.join(self.根, "../代码在这")).replace("\\", "/"), 文.replace("\\", "/").replace('"', ""))

    @不是windows
    def test_路径带空格就按shell的规矩加引号(self):
        夹 = os.path.join(self.外层, "带 空格的项目")
        os.makedirs(os.path.join(夹, "工具包"))
        shutil.copy(脚本, os.path.join(夹, "工具包", "板.py"))
        shutil.copytree(os.path.join(工具包目录, "提示词"), os.path.join(夹, "工具包", "提示词"))
        r = 带超时跑([sys.executable, os.path.join(夹, "工具包", "板.py"), "提示词", "--不复制"], dict(os.environ), 夹, 60)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("'%s'" % os.path.join(夹, "工具包", "板.py"), r.stdout)
        self.assertIn("'%s'" % 夹, r.stdout)

    def test_名字带空格或引号就拒绝(self):
        r = self.跑("提示词", "--不复制", "工位 一")
        self.assertEqual(r.returncode, 2, r.输出)

    def test_模板被删了就报清楚(self):
        shutil.rmtree(os.path.join(self.根, "工具包", "提示词"))
        r = self.跑("提示词", "--不复制")
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertIn("找不到提示词模板", r.输出)

    def test_测试命令还是默认值_打印时提醒(self):
        self.改配置(测试命令=板.默认配置["测试命令"])
        r = self.跑("提示词", "--不复制")
        self.assertEqual(r.returncode, 0)
        self.assertIn("测试命令」还是默认值", r.输出)

    @不是windows
    def test_交互终端里自动复制_不复制参数和非交互都不复制(self):
        假 = os.path.join(self.外层, "假剪贴板")
        os.makedirs(假)
        存 = os.path.join(self.外层, "剪贴板里的字.txt")
        for 名 in ("pbcopy", "wl-copy", "xclip"):
            装假命令(假, 名, 'cat > "$CLIPFILE"')
        环 = {"PATH": 假 + os.pathsep + os.environ["PATH"], "CLIPFILE": 存, "BOARD_TTY": "1"}
        r = self.跑("提示词", 环境额外=环)
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("已复制，去 AI 窗口粘贴", r.输出)
        内容 = 读文本(存)
        self.assertTrue(内容.startswith("你是工位一，"), 内容[:50])
        self.assertIn("〈卡号〉", 内容)
        os.remove(存)
        r = self.跑("提示词", "--不复制", 环境额外=环)
        self.assertFalse(os.path.exists(存))
        r = self.跑("提示词", 环境额外=dict(环, BOARD_TTY="0"))
        self.assertFalse(os.path.exists(存), "被 AI 或脚本调用时不动剪贴板")

    @不是windows
    def test_没有剪贴板工具_只打印并说一声(self):
        空夹 = os.path.join(self.外层, "空")
        os.makedirs(空夹)
        r = self.跑("提示词", 环境额外={"PATH": 空夹, "BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("没能自动复制", r.输出)
        self.assertIn("你是工位一", r.输出)


class 循环喂的提示词已填好(基.循环基类):
    def 填没填好(self, 文):
        self.assertEqual(sorted(set(re.findall(r"〈[^〉\n]*〉", 文)) - {"〈卡号〉", "〈分支名〉"}), [])

    def test_工位循环喂给AI的提示词_除了卡号和分支名没有尖括号空(self):
        拷 = os.path.join(self.外层, "喂进去的提示.md")
        self.建("功能")
        r = self.循环("--工位", "甲", "--一次", 环境额外={"提示拷贝": 拷})
        self.assertEqual(r.returncode, 0, r.输出)
        文 = 读文本(拷)
        self.填没填好(文)
        self.assertIn("你是甲，一个 AI 工位", 文)
        self.assertIn(os.path.join(self.根, "工具包", "板.py").replace("\\", "/"), 文.replace("\\", "/"))
        self.assertNotIn("先填这几个空", 文)
        self.assertIn("## 这一轮（循环填好的）", 文)  # 后面照旧接着循环填的卡全文
        self.assertIn("领到卡 001", 文)

    def test_验收循环喂给验收AI的提示词也填好了(self):
        拷 = os.path.join(self.外层, "喂给验收的提示.md")
        self.写("验收拷贝.py", "import os, sys\nopen(os.environ['验收提示拷贝'], 'w', encoding='utf-8').write(open(sys.argv[1], encoding='utf-8').read())\n")
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "验收拷贝.py"), "{提示词文件}"]})
        self.git("add", "-A")
        self.建("功能")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        r = self.循环("--验收", "--工位", "验收窗口", "--一次", 环境额外={"验收提示拷贝": 拷})
        self.assertEqual(r.returncode, 0, r.输出)
        文 = 读文本(拷)
        self.填没填好(文)
        self.assertIn("你是验收窗口，一个验收窗口", 文)
        self.assertNotIn("先填这几个空", 文)


# ======================== 返修：下面每一条都先写复现、看它红了再修 ========================
class 新仓库带上读者原有的文件(安装基类):
    def 读者的文件(self):
        写文本(self.路("calc.py"), "def add(a, b):\n    return a + b\n")
        写文本(self.路("test_calc.py"), "import unittest\nimport calc\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(calc.add(1, 2), 3)\n")
        写文本(self.路(".env"), "SECRET=1\n")
        os.makedirs(self.路("node_modules", "x"))
        写文本(self.路("node_modules", "x", "i.js"), "1\n")
        写文本(self.路(".DS_Store"), "x")
        写文本(self.路("跑过.log"), "x")

    def test_建仓库时_第一次提交把读者现有的文件也带上_敏感文件和依赖文件夹不带(self):
        self.读者的文件()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertIn("calc.py", 文件们)
        self.assertIn("test_calc.py", 文件们)
        self.assertIn("工具包/板.py", 文件们)
        for 不该 in (".env", "node_modules/x/i.js", ".DS_Store"):
            self.assertNotIn(不该, 文件们)
        self.assertIn("跑过.log", 文件们)  # 日志不再被挡：本机提交不算公开，缺文件才是真伤
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")
        忽略 = 读文本(self.路(".gitignore")).splitlines()
        for 行 in (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "node_modules/", ".venv/", "__pycache__/", ".DS_Store", "任务卡/"):
            self.assertIn(行, 忽略)
        for 行 in ("*.log", "venv/", "env/", "build/", "dist/", "*.db", "id_*"):
            self.assertNotIn(行, 忽略)
        self.assertRegex(r.输出, r"提交了 \d+ 个文件")
        self.assertIn("calc.py", r.输出)  # 列出前几个

    def test_清单最多只列前30个(self):
        for i in range(40):
            写文本(self.路("f%02d.txt" % i), "x")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("f00.txt", r.输出)
        self.assertNotIn("f39.txt", r.输出)
        self.assertIn("还有", r.输出)

    def test_读者已有的gitignore保留_只补缺的几行_不重复(self):
        写文本(self.路(".gitignore"), "mine/\n.env\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        行们 = 读文本(self.路(".gitignore")).splitlines()
        self.assertIn("mine/", 行们)
        self.assertEqual(行们.count(".env"), 1)
        self.assertIn("node_modules/", 行们)

    def test_交互时问_答不就只提交我们的(self):
        self.读者的文件()
        r = self.装(输入="y\nn\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("AI 干活的副本只看得到提交过的东西", r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertNotIn("calc.py", 文件们)
        self.assertIn("工具包/板.py", 文件们)

    def test_交互时问_答是就带上(self):
        self.读者的文件()
        r = self.装(输入="y\ny\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("calc.py", 跑git(self.项目, "ls-files"))

    def test_带了建仓库参数就不再问这件事(self):
        self.读者的文件()
        r = self.装("--建仓库", 输入="", 环境额外={"BOARD_TTY": "1"})
        self.assertNotIn("一起提交成第一次提交", r.输出)
        self.assertIn("calc.py", 跑git(self.项目, "ls-files"))

    def test_已有仓库里读者的代码没提交_只提醒不代办_最多列10个(self):
        self.先有一次提交()
        for i in range(13):
            写文本(self.路("代码%02d.py" % i), "x\n")
        写文本(self.路("读者的.txt"), "改了没提交\n")
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("还没提交", r.输出)
        self.assertIn("代码00.py", r.输出)
        self.assertNotIn("代码12.py", r.输出)
        self.assertIn("共 14 个", r.输出)
        提了 = self.提交的文件()
        self.assertNotIn("代码00.py", 提了)
        self.assertNotIn("读者的.txt", 提了)
        self.assertNotIn("工具包/板.py 还没提交", r.输出)

    def test_给AI的说明里装之前要看git_status(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertIn("git status", 文)


class 提交只认真正有改动的文件(安装基类):
    def test_gitignore已提交且干净时_我们加的几行也被提交(self):
        写文本(self.路(".gitignore"), "a\n")
        跑git(self.项目, "init", "-q", "-b", "main")
        跑git(self.项目, "add", ".gitignore")
        跑git(self.项目, "commit", "-q", "-m", "读者的")
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn(".gitignore", self.提交的文件())
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=no"), "")

    def test_升级以后工作区是干净的(self):
        self.assertEqual(self.装("--不问", "--建仓库").returncode, 0)
        路 = os.path.join(self.源, "工具包", "板.py")
        写文本(路, 读文本(路) + "\n# 新版\n")
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertIn("工具包/.安装记录.json", self.提交的文件())
        self.assertIn("工具包/板.py", self.提交的文件())


class 装在子文件夹里(安装基类):
    def test_仓库的子文件夹里装_拒绝并说清楚(self):
        跑git(self.外层, "init", "-q", "-b", "main")
        r = self.装("--不问", "--提交")
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertIn("最上层", r.输出)
        self.assertNotIn("--建仓库", r.输出)  # 外层仓库管着这里：只说回到最上层，不推荐在这里另建一个
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_外层管着这里时_带了建仓库也拒绝(self):
        跑git(self.外层, "init", "-q", "-b", "main")
        r = self.装("--不问", "--建仓库")
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertIn("最上层", r.输出)
        self.assertFalse(os.path.exists(self.路(".git")))

    def test_外层仓库没管这里_才提建仓库(self):
        跑git(self.外层, "init", "-q", "-b", "main")
        写文本(os.path.join(self.外层, ".gitignore"), "我的项目/\n")
        r = self.装("--不问")
        self.assertEqual(r.returncode, 2, r.输出)
        self.assertIn("--建仓库", r.输出)

    def test_外层已经跟踪了这个文件夹里的文件_算管着(self):
        跑git(self.外层, "init", "-q", "-b", "main")
        写文本(self.路("a.txt"), "x\n")
        跑git(self.外层, "add", "我的项目/a.txt")
        跑git(self.外层, "commit", "-q", "-m", "x")
        写文本(os.path.join(self.外层, ".gitignore"), "我的项目/\n")  # 就算又写了忽略，已跟踪的文件还是它管着
        r = self.装("--不问", "--建仓库")
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertNotIn("--建仓库", r.输出)

    def test_带建仓库就在这里单独建一个(self):
        跑git(self.外层, "init", "-q", "-b", "main")
        写文本(os.path.join(self.外层, ".gitignore"), "我的项目/\n")  # 外层仓库没管这里（比如家目录的配置仓库）
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(self.是仓库())
        self.assertIn("工具包/板.py", 跑git(self.项目, "ls-files"))

    def test_加了提交参数却什么都没提交_要明说(self):
        self.assertEqual(self.装("--不问", "--建仓库").returncode, 0)
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("没有要提交的", r.输出)


class 不问与不提交(安装基类):
    def test_不问_即使有终端也不问_非git文件夹照旧拒绝(self):
        r = self.装("--不问", 输入="y\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 2, r.输出)
        self.assertNotIn("建一个？", r.输出)
        self.assertNotIn("unrecognized", r.输出)
        self.assertIn("--建仓库", r.输出)  # 是「要加 --建仓库」的拒绝，不是参数认不得

    def test_不问_初始化也不问测试命令_不卡(self):
        r = self.装("--不问", "--建仓库", 输入=None, 环境额外={"BOARD_TTY": "1"})  # 输入=None：stdin 是 /dev/null
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("直接回车先跳过", r.输出)
        self.assertNotIn("提交它们吗", r.输出)

    def test_不问_子进程的标准输入是空的(self):
        """有终端但没人回答的环境：就算子进程想读，也读到的是空，不会卡住。"""
        假 = os.path.join(self.源, "工具包", "板.py")
        写文本(假, 读文本(假).replace("def 命令_初始化(a, 根, 配):", "def 命令_初始化(a, 根, 配):\n    print('标准输入读到：%r' % sys.stdin.read())", 1))
        r = self.装("--不问", "--建仓库", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("标准输入读到：''", r.输出)

    def test_不提交_不问也不提交_已有仓库(self):
        self.先有一次提交()
        r = self.装("--不问", "--不提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")
        self.assertIn("没有提交", r.输出)

    def test_不提交_交互时也不再问(self):
        self.先有一次提交()
        写文本(self.路("go.mod"), "module x\n")
        r = self.装("--不提交", 输入="y\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("提交它们吗", r.输出)
        self.assertEqual(跑git(self.项目, "rev-list", "--count", "HEAD"), "1")

    def test_新建的仓库带了不提交_照办_但说清楚后果(self):
        r = self.装("--不问", "--建仓库", "--不提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.提交数(), "0")
        self.assertIn("还没有任何提交", r.输出)

    def test_提交和不提交不能同时给(self):
        r = self.装("--提交", "--不提交")
        self.assertEqual(r.returncode, 2)
        self.assertIn("不能一起用", r.输出)
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_给AI的说明里命令都带不问(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertIn("--不问", 文)
        self.assertIn("--不提交", 文)


class 读者自己建的空仓库(安装基类):
    def 建空仓库(self):
        跑git(self.项目, "init", "-q", "-b", "main")
        写文本(self.路("读者的.txt"), "x\n")

    def test_非交互不带提交参数_不提交_并说清后果(self):
        self.建空仓库()
        r = self.装("--不问")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.提交数(), "0")
        self.assertIn("没有提交", r.输出)

    def test_非交互带了提交参数才提交(self):
        self.建空仓库()
        r = self.装("--不问", "--提交")
        self.assertEqual(self.提交数(), "1", r.输出)
        self.assertNotIn("读者的.txt", 跑git(self.项目, "ls-files"))

    def test_交互时先问(self):
        self.建空仓库()
        写文本(self.路("go.mod"), "module x\n")
        r = self.装(输入="n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertIn("提交它们吗", r.输出)
        self.assertEqual(self.提交数(), "0")
        r = self.装(输入="y\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(self.提交数(), "1", r.输出)


class 提交失败要撤回暂存(安装基类):
    @不是windows
    def test_提交钩子拦下_撤回暂存_明说失败和git原话(self):
        self.先有一次提交()
        钩子 = self.路(".git", "hooks", "pre-commit")
        装假命令(os.path.dirname(钩子), "pre-commit", 'echo "钩子说：不许提交" >&2\nexit 1')
        r = self.装("--不问", "--提交")
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertIn("钩子说：不许提交", r.输出)
        self.assertIn("没成功", r.输出)
        self.assertEqual(跑git(self.项目, "diff", "--cached", "--name-only"), "", "我们暂存的要撤回")
        self.assertTrue(os.path.isfile(self.路("工具包", "板.py")), "文件还在，没丢")


class 不在家目录或磁盘根目录装(安装基类):
    def test_在家目录拒装(self):
        r = self.装("--不问", "--建仓库", "--到", self.外层)  # HOME 就是外层
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertIn("家目录", r.输出)
        self.assertFalse(os.path.exists(os.path.join(self.外层, "工具包")))

    def test_在磁盘根目录拒装(self):
        r = self.装("--不问", "--建仓库", "--到", os.path.abspath(os.sep))
        self.assertNotEqual(r.returncode, 0, r.输出)
        self.assertIn("根目录", r.输出)


@不是windows
class 板命令用PATH上的python名(板测试基类):
    def setUp(self):
        super().setUp()
        shutil.copytree(os.path.join(工具包目录, "提示词"), os.path.join(self.根, "工具包", "提示词"))
        self.初始化()
        self.改配置(测试命令="{python} -m unittest")

    def 提示(self, PATH):
        r = self.跑("提示词", "--不复制", 环境额外={"PATH": PATH})
        self.assertEqual(r.returncode, 0, r.输出)
        return r.输出

    def 假python(self, 名, 内容):
        夹 = os.path.join(self.外层, "假python-" + 名)
        os.makedirs(夹, exist_ok=True)
        装假命令(夹, 名, 内容)
        return 夹

    def test_PATH上有能跑的python3_板命令就用这个名字开头(self):
        夹 = self.假python("python3", 'exec "%s" "$@"' % sys.executable)
        文 = self.提示(夹 + os.pathsep + os.environ["PATH"])
        板路径 = os.path.join(self.根, "工具包", "板.py")
        self.assertIn("python3 %s 子命令" % 板路径, 文)
        self.assertNotIn(sys.executable, 文)
        self.assertIn("python3 -m unittest", 文)  # 测试命令里的 {python} 换成同一个名字
        self.assertNotIn("{python}", 文)

    def test_python3太旧就不用_退回解释器的完整路径(self):
        夹 = self.假python("python3", 'echo False')
        空 = os.path.join(self.外层, "空夹")
        os.makedirs(空)
        文 = self.提示(夹 + os.pathsep + 空)
        self.assertIn(sys.executable, 文)

    def test_PATH上什么python都没有_退回解释器的完整路径(self):
        空 = os.path.join(self.外层, "空夹")
        os.makedirs(空)
        文 = self.提示(空)
        self.assertIn(sys.executable, 文)
        self.assertNotIn("{python}", 文)

    def test_合并时测试命令里的python换成当前解释器(self):
        self.assertIn("{python}", 读文本(os.path.join(self.根, "工具包", "配置.json")))
        展 = 板.展开测试命令("{python} -m unittest")
        self.assertTrue(展.endswith(" -m unittest"))
        self.assertNotIn("{python}", 展)
        self.assertIn(板.显示路径(sys.executable), 展.replace("'", ""))
        self.assertEqual(板.展开测试命令("python3 -m unittest"), "python3 -m unittest")  # 老配置里写死的照旧


class 合并时展开python占位(合并基类):
    def test_测试命令里写了python占位_合并能跑通(self):
        self.改配置(测试命令="{python} 检查.py")
        self.开分支("甲-001", "feature.txt", "新功能\n")
        编号 = self.交一张卡()
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)


class 认测试命令_返修(unittest.TestCase):
    def setUp(self):
        self.夹 = 新临时目录("认命令2-")
        self.addCleanup(shutil.rmtree, self.夹, True)

    def 写(self, 名, 内容=""):
        路 = os.path.join(self.夹, *名.split("/"))
        os.makedirs(os.path.dirname(路), exist_ok=True)
        写文本(路, 内容)

    def 认(self):
        结果 = 板.认测试命令(self.夹)
        return 结果[0] if 结果 else None

    def test_npm_先装再测_有锁文件用ci(self):
        self.写("package.json", json.dumps({"scripts": {"test": "jest"}}))
        self.assertEqual(self.认(), "npm install && npm test")
        self.写("package-lock.json", "{}")
        self.assertEqual(self.认(), "npm ci && npm test")

    def test_pnpm和yarn也先装再测(self):
        self.写("package.json", json.dumps({"scripts": {"test": "vitest"}}))
        self.写("yarn.lock")
        self.assertEqual(self.认(), "yarn install --frozen-lockfile && yarn test")
        self.写("pnpm-lock.yaml")
        self.assertEqual(self.认(), "pnpm install --frozen-lockfile && pnpm test")

    def test_普通脚本叫test_开头_不是测试_不认(self):
        self.写("test_connection.py", "print('连一下数据库')\n")
        self.assertIsNone(self.认())

    def test_星_test结尾的普通脚本也不认(self):
        self.写("a_test.py", "print('x')\n")
        self.assertIsNone(self.认())

    def test_文件里有unittest才认unittest_用占位(self):
        self.写("test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n")
        self.assertEqual(self.认(), "{python} -m unittest")

    def test_只有TestCase字样也算(self):
        self.写("test_a.py", "from unittest import TestCase\n")
        self.assertEqual(self.认(), "{python} -m unittest")

    def test_裸写的test函数是pytest写法(self):
        self.写("test_a.py", "def test_x():\n    assert 1\n")
        self.assertEqual(self.认(), "{python} -m pytest -q")

    def test_import_pytest也是pytest(self):
        self.写("test_a.py", "import pytest\n")
        self.assertEqual(self.认(), "{python} -m pytest -q")

    def test_unittest和pytest写法都有_认pytest(self):
        self.写("test_a.py", "import unittest\nclass T(unittest.TestCase):\n    pass\n")
        self.写("test_b.py", "def test_y():\n    pass\n")
        self.assertEqual(self.认(), "{python} -m pytest -q")

    def test_requirements或Pipfile里写了pytest_认pytest(self):
        self.写("test_a.py", "print('x')\n")
        self.写("requirements-dev.txt", "pytest>=7\n")
        self.assertEqual(self.认(), "{python} -m pytest -q")
        os.remove(os.path.join(self.夹, "requirements-dev.txt"))
        self.assertIsNone(self.认())
        self.写("Pipfile", "[dev-packages]\npytest = '*'\n")
        self.assertEqual(self.认(), "{python} -m pytest -q")

    def test_manage_py_认成django的测试(self):
        self.写("manage.py", "import django\nfrom django.core.management import execute_from_command_line\n")
        self.assertEqual(self.认(), "{python} manage.py test")

    def test_Makefile_的test冒号等号不算目标(self):
        self.写("Makefile", "test := foo\nbuild:\n\techo b\n")
        self.assertIsNone(self.认())
        self.写("Makefile", "test: build\n\techo t\n")
        self.assertEqual(self.认(), "make test")

    def test_空跑的判定(self):
        self.assertTrue(板.是空跑("....\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n", 5))
        self.assertTrue(板.是空跑("Ran 0 tests in 0.000s\nOK\n", 0))
        self.assertTrue(板.是空跑("collected 0 items\n", 5))
        self.assertFalse(板.是空跑("Ran 3 tests in 0.1s\nOK\n", 0))
        self.assertFalse(板.是空跑("1 failed", 1))

    def test_试跑一遍_真跑到了测试才可用(self):
        self.写("tests/test_a.py", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n")
        结论, _ = 板.试跑一遍("{python} -m unittest discover -s tests", self.夹, 60)
        self.assertEqual(结论, "可用")

    def test_试跑一遍_一个测试都没跑_判空跑(self):
        self.写("tests/test_a.py", "import unittest\n")
        结论, 说明 = 板.试跑一遍("{python} -m unittest discover -s tests", self.夹, 60)
        self.assertEqual(结论, "空跑", 说明)

    def test_试跑一遍_超时照认只提示(self):
        self.写("tests/test_a.py", "import unittest, time\nclass T(unittest.TestCase):\n    def test_x(self):\n        time.sleep(30)\n")
        结论, _ = 板.试跑一遍("{python} -m unittest discover -s tests", self.夹, 2)
        self.assertEqual(结论, "超时")


class 初始化认出后先试跑(板测试基类):
    def 配置(self):
        return json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))

    def 提交一下(self):
        for 参 in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            跑git(self.根, *参)

    def test_认出的unittest真跑到测试_写进配置_带占位(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n")
        self.提交一下()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.配置()["测试命令"], "{python} -m unittest")
        self.assertIn("自动认成 {python} -m unittest", r.输出)

    def test_一个测试都没跑到_不认_说明原因(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest\n")
        self.提交一下()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.配置()["测试命令"], 板.默认配置["测试命令"])
        self.assertIn("一个测试都没跑到", r.输出)

    def test_最后一句不再叫人git_add_点(self):
        r = self.跑("初始化")
        self.assertNotIn("git add .", r.输出)
        self.assertIn("git add 工具包 规矩.md 手册.md 进度.md 决定记录.md .gitignore", r.输出)


class 建卡一步一步问_返修(板测试基类):
    def setUp(self):
        super().setUp()
        self.初始化()

    def test_原话空了就问来源_建出的卡过得了检查(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n验收一\n\n2026-12-20 09:30\n\n路线图第二条\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("来源", r.输出)
        self.assertIn("来源: 路线图第二条", self.读("001"))
        self.assertEqual(self.跑("检查").returncode, 0, self.跑("检查").输出)

    def test_原话和来源都空_再问(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n验收一\n\n\n\n\n线上报错\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("至少写一样", r.输出)
        self.assertIn("来源: 线上报错", self.读("001"))

    def test_默认最晚带时区偏移(self):
        r = self.跑("建卡", 环境额外={"BOARD_TTY": "1"}, 输入="标题\n验收一\n\n\n原话\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertRegex(self.头("001")["预计完成"], r"^2026-12-16 18:00 [+-][0-9]{2}[:][0-9]{2}$")
        self.assertRegex(r.输出, r"直接回车就是 2026-12-16 18:00 [+-][0-9]{2}[:][0-9]{2}")

    def test_已经给了的参数不再问_也不覆盖(self):
        r = self.跑("建卡", "--验收", "命令已给的验收", "--最晚", "2030-01-02 03:04", "--原话", "已给原话", 环境额外={"BOARD_TTY": "1"}, 输入="只问标题\n", 时间="2026-12-13 10:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("怎么算做完", r.输出)
        self.assertNotIn("最晚什么时候", r.输出)
        self.assertNotIn("你的原话", r.输出)
        头 = self.头("001")
        self.assertEqual((头["标题"], 头["预计完成"], 头["老板原话"]), ("只问标题", "2030-01-02 03:04", "已给原话"))
        self.assertIn("- 命令已给的验收", self.读("001"))


class 文档里的网址和口径(unittest.TestCase):
    raw说明 = "https://raw.githubusercontent.com/tiangebushangban/aituandui/main/工具包/给AI的安装说明.md"

    def test_两份README里那句话用raw链接(self):
        for 路 in (os.path.join(仓库根, "README.md"), os.path.join(工具包目录, "README.md")):
            self.assertIn("照 " + self.raw说明, 读文本(路), 路)
            self.assertNotIn("github.com/tiangebushangban/aituandui/blob/", 读文本(路), 路)

    def test_给AI的说明_默认下载读一遍再运行_装完删掉(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertIn("curl -fsSLo", 文)
        self.assertIn("curl.exe -fsSLo", 文)
        self.assertIn("删掉", 文)
        self.assertIn("数量大于 0", 文)

    def test_README讲白名单不说成稳的做法(self):
        文 = 读文本(os.path.join(工具包目录, "README.md"))
        self.assertNotIn("稳的做法", 文)
        self.assertIn("收窄", 文)

    def test_README写明Windows的两处(self):
        文 = 读文本(os.path.join(工具包目录, "README.md"))
        self.assertIn("没有 `py` 就用 `python`", 文)
        self.assertIn("Windows 上不会自动复制", 文)

    def test_README_Mac证书那条要删掉install_py(self):
        文 = 读文本(os.path.join(工具包目录, "README.md"))
        证书 = [x for x in 文.splitlines() if "CERTIFICATE_VERIFY_FAILED" in x]
        self.assertTrue(证书 and any("删掉" in x for x in 证书), 证书)


# ======================== 第三轮返修：先写复现，看红了再修 ========================
def 写文本多层(路径, 内容):
    os.makedirs(os.path.dirname(路径), exist_ok=True)
    写文本(路径, 内容)


def 写大文件(路径, 兆):
    os.makedirs(os.path.dirname(路径), exist_ok=True)
    with open(路径, "wb") as f:
        f.truncate(兆 * 1024 * 1024)  # 稀疏文件，不占真磁盘


class 第一次提交的清单(安装基类):
    def 造一堆(self):
        for 名, 内容 in ((".aws/credentials", "k"), (".netrc", "k"), (".npmrc", "registry=x"), (".pypirc", "k"),
                       ("config/credentials.json", "{}"), ("config/service-account.json", "{}"), ("keys/id_ed25519", "k"),
                       ("keys/id_ed25519.pub", "公钥可以进"), ("keys/cert.p12", "k"), ("keys/a.pfx", "k"), ("keys/a.jks", "k"),
                       ("keys/a.keystore", "k"), (".ssh/config", "k"), ("infra/x.tfstate", "{}"), ("infra/x.tfstate.backup", "{}"),
                       (".env.example", "KEY=\n"), (".env.local", "K=1"), (".env", "S=1"), ("id_rsa", "k"),
                       ("src/app.py", "print(1)\n"), ("README.md", "# 读者的\n")):
            写文本多层(self.路(*名.split("/")), 内容)
        写大文件(self.路("data", "model.bin"), 21)
        os.makedirs(self.路("vendor", "sdk"))
        跑git(self.路("vendor", "sdk"), "init", "-q")
        写文本多层(self.路("vendor", "sdk", "a.c"), "x\n")

    def test_密钥_大文件_套着的仓库都不进第一次提交(self):
        self.造一堆()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        for 该进 in ("src/app.py", "README.md", ".env.example", "keys/id_ed25519.pub"):
            self.assertIn(该进, 文件们)
        for 不该 in (".aws/credentials", ".netrc", ".npmrc", ".pypirc", "config/credentials.json", "config/service-account.json",
                   "keys/id_ed25519", "keys/cert.p12", "keys/a.pfx", "keys/a.jks", "keys/a.keystore", ".ssh/config", "infra/x.tfstate",
                   "infra/x.tfstate.backup", ".env.local", ".env", "id_rsa", "data/model.bin"):
            self.assertNotIn(不该, 文件们)
        self.assertFalse([x for x in 文件们 if x.startswith("vendor/")], "套着的仓库不能被记成指针")
        self.assertNotIn("160000", 跑git(self.项目, "ls-files", "-s"))
        self.assertIn("data/model.bin", r.输出)   # 跳过了哪些要打印出来
        self.assertIn("vendor/sdk", r.输出)
        self.assertIn("超过 20MB", r.输出)
        self.assertIn("自带 .git", r.输出)

    def test_清单有个数_总大小_前30个_还说挡不全请过目(self):
        self.造一堆()
        r = self.装("--不问", "--建仓库")
        self.assertRegex(r.输出, r"会一起提交 \d+ 个文件，共 [0-9.]+ [KM]B")
        self.assertIn("清单请你过目", r.输出)
        self.assertNotIn("不带密钥", r.输出)

    def test_只列_什么都不改不建(self):
        self.造一堆()
        前 = sorted(os.listdir(self.项目))
        r = self.装("--不问", "--只列")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("src/app.py", r.输出)
        self.assertNotIn("keys/id_ed25519 ", r.输出.replace("keys/id_ed25519.pub", ""))
        self.assertIn("这只是清单", r.输出)
        self.assertEqual(sorted(os.listdir(self.项目)), 前)
        self.assertFalse(os.path.exists(self.路(".git")))
        self.assertFalse(os.path.exists(self.路(".gitignore")))
        self.assertFalse(os.path.exists(self.路("工具包")))

    def test_只列_已是仓库的文件夹也不改任何东西(self):
        self.先有一次提交()
        写文本(self.路("没提交.py"), "x\n")
        r = self.装("--不问", "--只列")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("没提交.py", r.输出)
        self.assertFalse(os.path.exists(self.路("工具包")))
        self.assertEqual(self.提交数(), "1")

    def test_清单大于200个文件_交互时默认是N(self):
        for i in range(201):
            写文本多层(self.路("多", "f%03d.txt" % i), "x")
        r = self.装(输入="y\n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("[y/N]", r.输出)
        self.assertNotIn("多/f000.txt", 跑git(self.项目, "ls-files"))
        self.assertIn("工具包/板.py", 跑git(self.项目, "ls-files"))

    def test_清单不大_交互时默认是Y(self):
        写文本(self.路("a.txt"), "x\n")
        r = self.装(输入="y\n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertIn("[Y/n]", r.输出)
        self.assertIn("a.txt", 跑git(self.项目, "ls-files"))

    def test_清单总大小超过50MB_交互时默认是N(self):
        for i in range(3):
            写大文件(self.路("d%d.bin" % i), 19)  # 每个不到 20MB，合起来 57MB
        r = self.装(输入="y\n\n", 环境额外={"BOARD_TTY": "1"})
        self.assertIn("[y/N]", r.输出)
        self.assertNotIn("d0.bin", 跑git(self.项目, "ls-files"))

    @unittest.skipIf(os.name == "nt", "Windows 的文件名里不许有星号")
    def test_文件名里有星号和方括号也按原样提交(self):
        写文本(self.路("a[1]*.txt"), "x\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("a[1]*.txt", 跑git(self.项目, "ls-files"))

    def test_说明里先跑只列_再让用户过目(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertIn("--只列", 文)
        self.assertIn("清单请你过目", 文)
        self.assertNotIn("不带密钥", 文)
        self.assertNotIn("不带 `.env`", 文)


class 试跑在临时副本里(安装基类):
    def 读者的项目(self):
        """读者自己的仓库：有一个会在当前文件夹里留下 test.db 的 unittest。"""
        写文本(self.路("calc.py"), "def add(a, b):\n    return a + b\n")
        写文本(self.路("test_calc.py"), "import unittest, calc\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        open('test.db', 'w').write('x')\n"
                                       "        self.assertEqual(calc.add(1, 2), 3)\n")
        跑git(self.项目, "init", "-q", "-b", "main")
        跑git(self.项目, "add", "calc.py", "test_calc.py")
        跑git(self.项目, "commit", "-q", "-m", "读者的")

    def 工作区们(self):
        return [x for x in 跑git(self.项目, "worktree", "list").splitlines() if x.strip()]

    def test_试跑不在读者自己的文件夹里_不留产物(self):
        self.读者的项目()
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("正在试跑你的测试确认它真能跑，最多 60 秒", r.输出)
        self.assertFalse(os.path.exists(self.路("test.db")), "试跑把产物留在读者的文件夹里了")
        self.assertFalse(os.path.exists(self.路("__pycache__")))
        self.assertNotIn("test.db", r.输出.split("注意：")[-1] if "注意：" in r.输出 else "")
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=all").count("test.db"), 0)

    def test_试跑完工作区删干净_worktree列表里只剩主的(self):
        self.读者的项目()
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(len(self.工作区们()), 1, self.工作区们())
        self.assertEqual([x for x in os.listdir(进程根) if x.startswith("板试跑-")], [])

    def test_不试跑_不跑也说明白(self):
        self.读者的项目()
        r = self.装("--不问", "--提交", "--不试跑")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("正在试跑", r.输出)
        self.assertIn("没试跑", r.输出)
        self.assertIn("{python} -m unittest", 读文本(self.路("工具包", "配置.json")))

    def test_不提交时没有任何提交_不试跑_只说没法确认(self):
        写文本(self.路("test_a.py"), "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n")
        r = self.装("--不问", "--建仓库", "--不提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("正在试跑", r.输出)
        self.assertIn("没试跑，没法确认真跑到了测试", r.输出)

    def test_新建的仓库_提交以后试跑_一个测试都没跑到就退回默认值并并进同一次提交(self):
        写文本(self.路("test_a.py"), "import unittest\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("一个测试都没跑到", r.输出)
        配 = json.loads(读文本(self.路("工具包", "配置.json")))
        self.assertEqual(配["测试命令"], 板.默认配置["测试命令"])
        self.assertEqual(self.提交数(), "1")
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=all"), "")
        提交里的 = json.loads(跑git(self.项目, "show", "HEAD:工具包/配置.json"))
        self.assertEqual(提交里的["测试命令"], 板.默认配置["测试命令"])

    def test_新建的仓库_真有测试_试跑通过_配置保留(self):
        写文本(self.路("test_a.py"), "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("正在试跑", r.输出)
        self.assertEqual(json.loads(读文本(self.路("工具包", "配置.json")))["测试命令"], "{python} -m unittest")
        self.assertEqual(self.提交数(), "1")

    def test_文档写明装的时候会在临时副本里试跑_和怎么跳过(self):
        for 路 in (os.path.join(工具包目录, "README.md"), os.path.join(工具包目录, "给AI的安装说明.md")):
            文 = 读文本(路)
            self.assertIn("临时副本", 文, 路)
            self.assertIn("--不试跑", 文, 路)
            self.assertIn("--只列", 文, 路)
        self.assertIn("--不试跑", 读文本(os.path.join(仓库根, "README.md")) + 读文本(os.path.join(工具包目录, "README.md")))


class 板初始化的试跑(板测试基类):
    def 提交一下(self):
        for 参 in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            跑git(self.根, *参)

    def 写测试(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        open('产物.db', 'w').write('x')\n")

    def test_没有任何提交_不试跑_说没法确认(self):
        self.写测试()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("没试跑，没法确认真跑到了测试", r.输出)
        self.assertFalse(os.path.exists(os.path.join(self.根, "产物.db")))

    def test_在临时副本里试跑_读者的文件夹里没有产物(self):
        self.写测试()
        self.提交一下()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("正在试跑你的测试确认它真能跑，最多 60 秒", r.输出)
        self.assertFalse(os.path.exists(os.path.join(self.根, "产物.db")))
        self.assertEqual([x for x in 跑git(self.根, "worktree", "list").splitlines()], [跑git(self.根, "worktree", "list").splitlines()[0]])

    def test_不试跑参数(self):
        self.写测试()
        self.提交一下()
        r = self.跑("初始化", "--不试跑")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("正在试跑", r.输出)
        self.assertIn("没试跑", r.输出)
        self.assertIn("自动认成 {python} -m unittest", r.输出)


class 自身不提交不提醒(安装基类):
    def 放进项目再跑(self, *参数):
        副本 = self.路("install.py")
        shutil.copy(安装脚本, 副本)
        r = 带超时跑([sys.executable, 副本] + list(参数), self.环境(), self.项目, 120, None)
        r.输出 = r.stdout
        return r

    def test_新建仓库_下载在项目里的install_py不进第一次提交也不被提醒(self):
        r = self.放进项目再跑("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("install.py", 跑git(self.项目, "ls-files"))
        self.assertNotIn("install.py", r.输出)

    def test_已有仓库_下载在项目里的install_py不当成没提交的文件(self):
        self.先有一次提交()
        r = self.放进项目再跑("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("install.py", r.输出)
        self.assertNotIn("install.py", self.提交的文件())

    def test_文档叫人下载到临时文件夹_不是项目里(self):
        for 路 in (os.path.join(工具包目录, "README.md"), os.path.join(工具包目录, "给AI的安装说明.md")):
            文 = 读文本(路)
            self.assertIn("mktemp -d", 文, 路)
            self.assertIn("python3 -I", 文, 路)
            self.assertIn("py -I", 文, 路)
            self.assertIn("New-Item -ItemType Directory", 文, 路)
            self.assertIn("[guid]::NewGuid()", 文, 路)
            self.assertNotIn("${TMPDIR:-/tmp}/aituandui-install.py", 文, "共享临时目录里的固定文件名会被人顶替")
        self.assertNotIn("curl -fsSLo install.py", 读文本(os.path.join(工具包目录, "给AI的安装说明.md")))


class 先不提交再提交(安装基类):
    def test_先不提交_再带提交重跑_我们建的gitignore照常提交_也不被说成读者的(self):
        r1 = self.装("--不问", "--建仓库", "--不提交")
        self.assertEqual(r1.returncode, 0, r1.输出)
        self.assertEqual(self.提交数(), "0")
        r2 = self.装("--不问", "--提交")
        self.assertEqual(r2.returncode, 0, r2.输出)
        self.assertNotIn("你的 .gitignore 里有没提交的改动", r2.输出)
        self.assertIn(".gitignore", self.提交的文件())
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=all"), "")

    def test_读者自己改过的gitignore_还是不替他提交(self):
        self.先有一次提交()
        写文本(self.路(".gitignore"), "读者的\n")
        跑git(self.项目, "add", ".gitignore")
        跑git(self.项目, "commit", "-q", "-m", "忽略")
        写文本(self.路(".gitignore"), "读者的\n读者新加的\n")  # 没提交的改动
        r = self.装("--不问", "--提交")
        self.assertIn("你的 .gitignore 里有没提交的改动", r.输出)
        self.assertNotIn(".gitignore", self.提交的文件())


class 路径大小写和已有仓库(安装基类):
    def setUp(self):
        super().setUp()
        新名 = os.path.join(self.外层, "MyProj")  # 名字里要有字母，才分得出大小写
        os.rename(self.项目, 新名)
        self.项目 = 新名

    def 换大小写(self):
        上, 名 = os.path.split(self.项目)
        换 = 名.swapcase()
        if 换 == 名:
            self.skipTest("名字没有大小写之分")
        路 = os.path.join(上, 换)
        if not os.path.exists(路) or not os.path.samefile(路, self.项目):
            self.skipTest("这块磁盘分大小写，不会出现这种情况")
        return 路

    def test_同一个地方的判断不看大小写(self):
        路 = self.换大小写()
        规格 = importlib.util.spec_from_file_location("安装_大小写2", 安装脚本)
        模块 = importlib.util.module_from_spec(规格)
        规格.loader.exec_module(模块)
        self.assertTrue(模块.同一个地方(路, self.项目))
        self.assertFalse(模块.同一个地方(self.外层, self.项目))

    def test_大小写不一样的路径_不被当成在别的仓库里面_建仓库也不会重新init(self):
        路 = self.换大小写()
        跑git(self.项目, "init", "-q", "-b", "dev")
        写文本(self.路("读者改一半.py"), "x\n")
        r = self.装("--不问", "--建仓库", "--提交", "--到", 路)
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(跑git(self.项目, "symbolic-ref", "--short", "HEAD"), "dev")
        self.assertNotIn("读者改一半.py", 跑git(self.项目, "ls-files"))
        self.assertEqual(self.提交数(), "1")  # 只有我们那一次提交（没有「全部带上」）

    def test_已经是仓库时_建仓库什么都不做_只说一声(self):
        跑git(self.项目, "init", "-q", "-b", "dev")
        写文本(self.路("读者改一半.py"), "x\n")
        r = self.装("--不问", "--建仓库", "--不提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("已经是 git 仓库", r.输出)
        self.assertIn("--建仓库 什么都没做", r.输出)
        self.assertEqual(跑git(self.项目, "symbolic-ref", "--short", "HEAD"), "dev")
        self.assertNotIn("读者改一半.py", 跑git(self.项目, "ls-files"))
        self.assertNotIn("会一起提交", r.输出)  # 没有走「新仓库带上现有文件」那条路


class 展开测试命令在Windows上(unittest.TestCase):
    def test_用list2cmdline_不改成正斜杠(self):
        盘 = "C" + ":\\"
        假 = 盘 + "Program Files\\Python39\\python.exe"
        with unittest.mock.patch.object(板.os, "name", "nt"), unittest.mock.patch.object(板.sys, "executable", 假):
            展 = 板.展开测试命令("{python} -m unittest")
        self.assertEqual(展, '"' + 假 + '" -m unittest')
        with unittest.mock.patch.object(板.os, "name", "nt"), unittest.mock.patch.object(板.sys, "executable", 盘 + "Py\\python.exe"):
            self.assertEqual(板.展开测试命令("{python} -m x"), 盘 + "Py\\python.exe -m x")


# ======================== 第四轮返修：先写测试、看它红了再修 ========================
class 全局忽略文件(安装基类):
    """读者有全局忽略文件（XDG 的 git/ignore）时，不能被我们的清单顶掉。"""
    def setUp(self):
        super().setUp()
        写文本多层(os.path.join(self.外层, "git", "ignore"), ".idea/\n*.swp\n")
        写文本多层(self.路(".idea", "workspace.xml"), "x\n")
        写文本多层(self.路("a.swp"), "x\n")
        写文本多层(self.路("src.py"), "print(1)\n")

    def test_全局忽略里写了idea_新建仓库的第一次提交不失败(self):
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertIn("src.py", 文件们)
        self.assertIn("工具包/板.py", 文件们)
        self.assertNotIn(".idea/workspace.xml", 文件们)
        self.assertNotIn("a.swp", 文件们)
        self.assertEqual(self.提交数(), "1")

    def test_只列也认全局忽略(self):
        r = self.装("--不问", "--只列")
        self.assertEqual(r.returncode, 0, r.输出)
        前半 = r.输出.split("这次不提交")[0]
        self.assertIn("src.py", 前半)
        self.assertNotIn("workspace.xml", 前半)
        self.assertIn(".idea/", r.输出)   # 在「这次不提交」里，带着原因
        self.assertFalse(os.path.exists(self.路(".git")))

    def test_add只因为路径被忽略而失败_去掉那几个_告诉用户_接着提交(self):
        模块 = importlib.util.module_from_spec(importlib.util.spec_from_file_location("安装_兜底", 安装脚本))
        规格 = importlib.util.spec_from_file_location("安装_兜底2", 安装脚本)
        模块 = importlib.util.module_from_spec(规格)
        规格.loader.exec_module(模块)
        跑git(self.项目, "init", "-q", "-b", "main")
        输出 = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.外层, "HOME": self.外层, "GIT_CONFIG_NOSYSTEM": "1", **身份环境}), \
                unittest.mock.patch.object(sys, "stdout", 输出):
            成, 出, 名单 = 模块.提交这些(self.项目, [], 清单=["src.py", ".idea/workspace.xml", "a.swp"])
        self.assertTrue(成, 出)
        self.assertEqual(名单, ["src.py"])
        self.assertIn(".idea/workspace.xml", 输出.getvalue())
        self.assertIn("没提交", 输出.getvalue())
        self.assertEqual(跑git(self.项目, "ls-files"), "src.py")


class 清单只挡密钥和依赖(安装基类):
    正常源码 = ["id_generator.py", "build/gen_version.py", "config/env/settings.py", "tests/fixtures/sample.db", "tests/data/app.log",
              ".env.sample", ".env.example", ".env.template", ".env.dist", "dist/readme.txt", "x.sqlite3", "out.log"]

    def 造(self):
        for 名 in self.正常源码:
            写文本多层(self.路(*名.split("/")), "x\n")
        for 名 in (".env", ".env.local", "id_rsa", "keys/id_dsa", "keys/id_ecdsa", "id_ed25519", "k.pem", "k.key", "c.p12", "c.pfx", "c.jks",
                 "c.keystore", ".aws/credentials", ".ssh/known_hosts", ".netrc", ".npmrc", ".pypirc", "my-credentials.json",
                 "a-service-account-1.json", "t.tfstate", "t.tfstate.backup", "node_modules/x/i.js", "__pycache__/a.pyc", ".DS_Store",
                 ".venv/bin/python"):
            写文本多层(self.路(*名.split("/")), "x\n")

    def test_正常源码一个都不挡_密钥和依赖挡掉(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        for 名 in self.正常源码:
            self.assertIn(名, 文件们)
        for 名 in (".env", ".env.local", "id_rsa", "keys/id_dsa", "keys/id_ecdsa", "id_ed25519", "k.pem", "k.key", "c.p12", "c.pfx",
                 "c.jks", "c.keystore", ".aws/credentials", ".ssh/known_hosts", ".netrc", ".npmrc", ".pypirc", "my-credentials.json",
                 "a-service-account-1.json", "t.tfstate", "t.tfstate.backup", "node_modules/x/i.js", "__pycache__/a.pyc", ".DS_Store",
                 ".venv/bin/python"):
            self.assertNotIn(名, 文件们)

    def test_gitignore里只写密钥和依赖两类_不写别的(self):
        self.造()
        self.装("--不问", "--建仓库")
        行们 = 读文本(self.路(".gitignore")).splitlines()
        for 行 in (".env", ".env.*", "!.env.example", "!.env.sample", "!.env.template", "!.env.dist", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "!*.pub", "*.ppk", ".git-credentials", "client_secret*.json",
                 "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", ".aws/", ".ssh/", ".netrc", ".npmrc", ".pypirc",
                 "*credentials*.json", "*service-account*.json", "*.tfstate", "*.tfstate.*", "node_modules/", "__pycache__/", ".DS_Store", ".venv/"):
            self.assertIn(行, 行们)
        for 行 in ("id_*", "build/", "dist/", "*.db", "*.sqlite", "*.sqlite3", "*.log", "venv/", "env/", "!id_*.pub"):
            self.assertNotIn(行, 行们)

    def test_虚拟环境看有没有pyvenv_cfg_有才不提交_不写规则(self):
        写文本多层(self.路("venv", "pyvenv.cfg"), "home = x\n")
        写文本多层(self.路("venv", "lib", "x.py"), "x\n")
        写文本多层(self.路("env", "pyvenv.cfg"), "home = x\n")
        写文本多层(self.路("env", "lib", "y.py"), "x\n")
        写文本多层(self.路("config", "env", "settings.py"), "x\n")   # 名字叫 env 但不是虚拟环境
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertIn("config/env/settings.py", 文件们)
        self.assertFalse([x for x in 文件们 if x.startswith("venv/") or x.startswith("env/")])
        self.assertIn("虚拟环境", r.输出)
        self.assertIn("venv/", r.输出)
        行们 = 读文本(self.路(".gitignore")).splitlines()
        self.assertNotIn("venv/", 行们)
        self.assertNotIn("env/", 行们)

    def test_挡掉和跳过的逐个列出来_带路径和原因(self):
        self.造()
        写大文件(self.路("data", "model.bin"), 21)
        r = self.装("--不问", "--建仓库")
        输出 = r.输出
        self.assertIn("这次不提交", 输出)
        self.assertRegex(输出, r"\.env（被规则 `\.env` 挡掉")
        self.assertIn("我们加的", 输出)
        self.assertRegex(输出, r"id_rsa（被规则 `id_rsa\*` 挡掉")
        self.assertIn("data/model.bin（超过 20MB", 输出)

    def test_只列也逐个列出来(self):
        self.造()
        r = self.装("--不问", "--只列")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertRegex(r.输出, r"\.env（被规则 `\.env` 挡掉")
        self.assertFalse(os.path.exists(self.路(".gitignore")))

    def test_最多列30个_再写总数(self):
        for i in range(40):
            写文本多层(self.路("keys", "x%02d.pem" % i), "x\n")
        r = self.装("--不问", "--只列")
        self.assertIn("x00.pem", r.输出)
        self.assertNotIn("x35.pem", r.输出)
        m = re.search(r"这次不提交，共 (\d+) 个", r.输出)
        self.assertTrue(m, r.输出)
        self.assertGreaterEqual(int(m.group(1)), 40)

    def test_不再提旧规则_旧版从来没公开过(self):
        self.先有一次提交()
        写文本(self.路(".gitignore"), "build/\n*.db\nid_*\n我自己的\n")
        跑git(self.项目, "add", ".gitignore")
        跑git(self.项目, "commit", "-q", "-m", "忽略")
        r = self.装("--不问", "--提交")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("旧版", r.输出)
        self.assertNotIn("要不要删你定", r.输出)
        self.assertIn("build/", 读文本(self.路(".gitignore")))   # 当然也没删

    def test_说明第一条要求把挡掉跳过的清单一起给用户看(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertRegex(文, r"挡掉.{0,12}跳过")
        self.assertIn("原因", 文)


class 文档小修(unittest.TestCase):
    def test_说明里没有curl时的例子带只列(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        行 = [x for x in 文.splitlines() if "urlopen" in x and "没有 `curl`" in x or "exec(u.urlopen" in x]
        self.assertTrue(行)
        self.assertTrue(all("--不问 --只列" in x for x in 行), 行)

    def test_README子文件夹那句照实写(self):
        文 = 读文本(os.path.join(工具包目录, "README.md"))
        self.assertIn("回到仓库最上层", 文)
        self.assertIn("只有外层仓库忽略了这个文件夹", 文)
        self.assertNotIn("要么回到仓库最上层，要么带 `--建仓库` 在那里单独建一个", 文)


class 到不存在的文件夹(安装基类):
    def test_直接说文件夹不存在(self):
        不存在 = os.path.join(self.外层, "没有这个")
        for 参 in ([], ["--只列"]):
            r = self.装("--不问", "--建仓库", *参, "--到", 不存在)
            self.assertNotEqual(r.returncode, 0, r.输出)
            self.assertIn("这个文件夹不存在", r.输出)
            self.assertNotIn("fatal", r.输出)
        self.assertFalse(os.path.exists(不存在))


class 试跑的提示(板测试基类):
    def 提交一下(self):
        for 参 in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            跑git(self.根, *参)

    def test_没过时印出第一条带Error的行_和可能的原因(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest, sys\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                                              "        sys.stderr.write('ImportError: 缺了一个没提交的文件\\n')\n"
                                              "        for i in range(30):\n            print('填充', i)\n        self.fail('红')\n")
        self.提交一下()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("ImportError: 缺了一个没提交的文件", r.输出)
        self.assertIn("也可能是要用的文件没提交，或者被 .gitignore 挡了", r.输出)

    def test_测试文件还没提交_不说没认成_命令照写进配置(self):
        写文本(os.path.join(self.根, "keep.txt"), "x\n")
        self.提交一下()
        写文本(os.path.join(self.根, "test_new.py"), "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertTrue(True)\n")
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("测试文件还没提交", r.输出)
        self.assertNotIn("没认成", r.输出)
        配 = json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))
        self.assertEqual(配["测试命令"], "{python} -m unittest")


# ======================== 第五轮返修：先写测试、看它红了再修 ========================
def 清单里的名字(输出):
    m = re.search(r"会一起提交 \d+ 个文件，共 [^。]+。前 30 个：(.*)", 输出)
    return set(m.group(1).strip().split("、")) if m else set()


class 读者的gitignore优先(安装基类):
    def 造(self):
        写文本(self.路(".gitignore"), "mine/\n.env*\n")
        for 名, 内容 in ((".env.dist", "PASSWORD=x\n"), (".env.example", "PASSWORD=\n"), (".env", "S=1\n"), ("src/app.py", "x\n")):
            写文本多层(self.路(*名.split("/")), 内容)

    def test_读者写了env星号_我们的放行不能把它推翻(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertNotIn(".env.dist", 文件们)
        self.assertNotIn(".env.example", 文件们)   # 读者自己的 .env* 算数
        self.assertNotIn(".env", 文件们)
        self.assertIn("src/app.py", 文件们)

    def test_我们那一段写在最前面_读者的规则在后面(self):
        self.造()
        self.装("--不问", "--建仓库")
        行们 = 读文本(self.路(".gitignore")).splitlines()
        self.assertLess(行们.index("!.env.dist"), 行们.index(".env*"))
        self.assertLess(行们.index(".env"), 行们.index("mine/"))

    def test_只列的清单和实际提交逐个一致(self):
        self.造()
        写文本多层(self.路("keys", "k.pem"), "x\n")
        写文本多层(self.路("docs", "a.md"), "x\n")
        只列 = 清单里的名字(self.装("--不问", "--只列").输出)
        self.assertTrue(只列)
        r = self.装("--不问", "--建仓库")
        实际 = {x for x in 跑git(self.项目, "ls-files").splitlines() if not x.startswith("工具包/") and x not in ("规矩.md", "手册.md", "进度.md", "决定记录.md")}
        self.assertEqual(只列, 实际)

    def test_新建仓库_读者原有的gitignore已进第一次提交_不再说它有没提交的改动(self):
        写文本(self.路(".gitignore"), "mine/\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn(".gitignore", self.提交的文件())
        self.assertNotIn("你的 .gitignore 里有没提交的改动", r.输出)


class 改过名的私钥(安装基类):
    规则挡的 = ["id_rsa_deploy", "id_ed25519_sk", "keys/server.ppk", ".git-credentials", "client_secret_123.json", "id_dsa_old", "id_ecdsa_x"]
    内容挡的 = {"deploy_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n",
              "keys/server_rsa": "-----BEGIN RSA PRIVATE KEY-----\nabc\n",
              "notes/putty.txt": "PuTTY-User-Key-File-3: ssh-rsa\nEncryption: none\n"}

    def 造(self):
        for 名 in self.规则挡的:
            写文本多层(self.路(*名.split("/")), "x\n")
        for 名, 内容 in self.内容挡的.items():
            写文本多层(self.路(*名.split("/")), 内容)
        写文本多层(self.路("id_rsa.pub"), "ssh-rsa AAAA\n")
        写文本多层(self.路("keys", "ok.pub"), "ssh-rsa AAAA\n")
        写文本多层(self.路("README.md"), "# 正常\n")
        # 超过 1MB 的不读：看不出来就照常提交；二进制不读
        with open(self.路("big.txt"), "wb") as f:
            f.write(b"-----BEGIN PRIVATE KEY-----\n" + b"x" * (1024 * 1024 + 10))
        with open(self.路("blob.bin"), "wb") as f:
            f.write(b"\0\0-----BEGIN PRIVATE KEY-----\n")

    def test_改过名的私钥一个都不进提交(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        for 名 in list(self.规则挡的) + list(self.内容挡的):
            self.assertNotIn(名, 文件们)
        for 名 in ("id_rsa.pub", "keys/ok.pub", "README.md", "big.txt", "blob.bin"):
            self.assertIn(名, 文件们)
        self.assertIn("看内容像私钥", r.输出)
        for 名 in self.内容挡的:
            self.assertIn(名, r.输出)

    def test_内容拦下的写进本机的exclude_不改读者的gitignore_以后add_A也带不进去(self):
        self.造()
        self.装("--不问", "--建仓库")
        排除 = 读文本(self.路(".git", "info", "exclude"))
        for 名 in self.内容挡的:
            self.assertIn("/" + 名, 排除)
        忽略 = 读文本(self.路(".gitignore"))
        for 名 in self.内容挡的:
            self.assertNotIn(名, 忽略)
        跑git(self.项目, "add", "-A")
        暂存 = 跑git(self.项目, "diff", "--cached", "--name-only")
        for 名 in self.内容挡的:
            self.assertNotIn(名, 暂存)

    def test_只列也列出来_但不写任何东西(self):
        self.造()
        r = self.装("--不问", "--只列")
        self.assertIn("deploy_key", r.输出)
        self.assertIn("看内容像私钥", r.输出)
        self.assertFalse(os.path.exists(self.路(".git")))


class 一条命令装带减I(安装基类):
    def test_项目里有和标准库重名的文件_用减I照样装得上(self):
        for 名 in ("email.py", "string.py", "socket.py"):
            写文本(self.路(名), "raise SystemExit('我是读者的，不该被导入')\n")
        代码 = "import urllib.request as u; exec(u.urlopen('%s').read())" % pathlib.Path(安装脚本).as_uri()
        r = 带超时跑([sys.executable, "-I", "-c", 代码, "--不问", "--建仓库"], self.环境(), self.项目, 120, None)
        r.输出 = r.stdout
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(os.path.isfile(self.路("工具包", "板.py")))

    def test_文档里不下载的那条命令都带减I(self):
        命中 = 0
        for 路 in (os.path.join(仓库根, "README.md"), os.path.join(工具包目录, "README.md"), 安装脚本, os.path.join(工具包目录, "给AI的安装说明.md")):
            for 行 in 读文本(路).splitlines():
                if "import urllib.request as u" in 行 and "exec(" in 行 and ("python3 " in 行 or "py " in 行):
                    命中 += 1
                    self.assertRegex(行, r"(python3|py|python) -I -c ", 路 + "：" + 行)
        self.assertGreaterEqual(命中, 4)


class 说明里的命令每条自带路径(unittest.TestCase):
    """很多 AI 工具每条命令开一个新 shell，变量留不到下一条：用到 $D、$d 的行，必须自己建文件夹。"""
    def test_没有靠上一条命令留下的变量(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        for 行 in 文.splitlines():
            if '$D/' in 行 or '"$D"' in 行:
                self.assertIn("mktemp -d", 行, 行)
            if "$d\\" in 行 or "$d.FullName" in 行:
                self.assertIn("New-Item", 行, 行)

    def test_建文件夹的那条命令把完整路径打印出来(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertRegex(文, r'mktemp -d\) && curl [^\n]*&& echo "\$D"')
        self.assertIn("FullName", 文)

    def test_说明里写了只列和正式运行各一条完整命令(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        self.assertRegex(文, r'mktemp -d\) && curl [^\n]*&& python3 -I "\$D/install\.py" --不问 --只列')
        self.assertRegex(文, r'mktemp -d\) && curl [^\n]*&& python3 -I "\$D/install\.py" --不问 --建仓库')


class 虚拟环境和故意不提交的(安装基类):
    def 造(self):
        写文本多层(self.路("myenv", "pyvenv.cfg"), "home = x\n")
        写文本多层(self.路("myenv", "lib", "a.py"), "x\n")
        写文本多层(self.路("condaenv", "conda-meta", "history"), "x\n")
        写文本多层(self.路("condaenv", "lib", "b.py"), "x\n")
        写大文件(self.路("data", "model.bin"), 21)
        os.makedirs(self.路("vendor", "sdk"))
        跑git(self.路("vendor", "sdk"), "init", "-q")
        写文本多层(self.路("vendor", "sdk", "a.c"), "x\n")
        写文本多层(self.路("src", "app.py"), "x\n")

    def test_凡是有pyvenv_cfg或conda_meta的文件夹都不提交_不限名字(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertIn("src/app.py", 文件们)
        self.assertFalse([x for x in 文件们 if x.startswith(("myenv/", "condaenv/"))])
        self.assertIn("myenv/", r.输出)
        self.assertIn("condaenv/", r.输出)

    def test_故意跳过的写进本机exclude_不改读者的gitignore(self):
        self.造()
        self.装("--不问", "--建仓库")
        排除 = 读文本(self.路(".git", "info", "exclude"))
        for 行 in ("/myenv/", "/condaenv/", "/data/model.bin", "/vendor/sdk/"):
            self.assertIn(行, 排除)
        忽略 = 读文本(self.路(".gitignore"))
        for 名 in ("myenv", "condaenv", "model.bin", "vendor"):
            self.assertNotIn(名, 忽略)

    def test_装完不再催用户提交这些_单独说一句是故意不提交的(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertIn("故意不提交", r.输出)
        self.assertNotIn("你这几个还没提交", r.输出)
        self.assertEqual(跑git(self.项目, "status", "--porcelain", "--untracked-files=all"), "")


class 我们加的和你自己的(安装基类):
    def 理由(self, 输出, 名):
        m = re.search(re.escape(名) + r"（被规则 `[^`]*` 挡掉（([^）]*)）", 输出)
        return m.group(1) if m else None

    def test_按来源文件和行号判断_不按规则文字(self):
        写文本(self.路(".gitignore"), "mine/\n*.pem\n")   # 读者自己写了 *.pem：规则文字和我们的一样，但这一行是他的
        for 名 in ("a.pem", "b.key", "mine/x.txt"):
            写文本多层(self.路(*名.split("/")), "x\n")
        r = self.装("--不问", "--建仓库")
        self.assertEqual(self.理由(r.输出, "a.pem"), "你自己的", r.输出)
        self.assertEqual(self.理由(r.输出, "b.key"), "我们加的", r.输出)
        self.assertEqual(self.理由(r.输出, "mine/"), "你自己的", r.输出)

    def test_只列也一样(self):
        写文本(self.路(".gitignore"), "*.pem\n")
        for 名 in ("a.pem", "b.key"):
            写文本多层(self.路(*名.split("/")), "x\n")
        r = self.装("--不问", "--只列")
        self.assertEqual(self.理由(r.输出, "a.pem"), "你自己的", r.输出)
        self.assertEqual(self.理由(r.输出, "b.key"), "我们加的", r.输出)


class 试跑没过先印真原因(板测试基类):
    def 提交一下(self):
        for 参 in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            跑git(self.根, *参)

    def test_优先印没有这个模块那一行_不是第一条Error(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest, sys\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                                              "        sys.stderr.write('ValueError: 先出现的别的错\\n')\n"
                                              "        sys.stderr.write(\"ModuleNotFoundError: No module named 'foo_bar'\\n\")\n"
                                              "        for i in range(30):\n            print('填充', i)\n        self.fail('红')\n")
        self.提交一下()
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("No module named 'foo_bar'", r.输出)
        self.assertNotIn("ValueError: 先出现的别的错", r.输出)

    def test_没有模块类的行_再退回第一条Error(self):
        写文本(os.path.join(self.根, "test_a.py"), "import unittest, sys\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                                              "        sys.stderr.write('ValueError: 只有这一条\\n')\n"
                                              "        for i in range(30):\n            print('填充', i)\n        self.fail('红')\n")
        self.提交一下()
        r = self.跑("初始化")
        self.assertIn("ValueError: 只有这一条", r.输出)


# ======================== 第六轮返修：先写测试、看它红了再修 ========================
class 看内容只认开头(安装基类):
    钥 = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n"
    测试文件 = 'import unittest\nKEY = """' + 钥 + '"""\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertIn("PRIVATE KEY", KEY)\n'

    def 造(self):
        写文本多层(self.路("test_keys.py"), self.测试文件)
        写文本多层(self.路("docs", "keys.md"), "私钥第一行长这样：\n\n    -----BEGIN RSA PRIVATE KEY-----\n\n还有 PuTTY-User-Key-File-3 这种。\n")
        写文本多层(self.路("docs", "cat.md"), "-----BEGIN 这里不是私钥，只是一句话\n")
        with open(self.路("deploy_key"), "wb") as f:
            f.write("﻿\n  ".encode("utf-8") + self.钥.encode())   # BOM 加空白后才是私钥头
        写文本多层(self.路("putty.txt"), "PuTTY-User-Key-File-3: ssh-rsa\nEncryption: none\n")

    def test_测试文件和文档里提到私钥那一行_照常提交(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        for 名 in ("test_keys.py", "docs/keys.md", "docs/cat.md"):
            self.assertIn(名, 文件们)
        self.assertNotIn("deploy_key", 文件们)
        self.assertNotIn("putty.txt", 文件们)
        排除 = 读文本(self.路(".git", "info", "exclude"))
        self.assertNotIn("test_keys.py", 排除)
        self.assertNotIn("keys.md", 排除)
        self.assertIn("/deploy_key", 排除)

    def test_唯一的测试文件含示例私钥_试跑照样跑到测试(self):
        写文本多层(self.路("test_keys.py"), self.测试文件)
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("test_keys.py", 跑git(self.项目, "ls-files"))
        self.assertIn("Ran 1 test", r.输出)

    def test_按内容拦下的_紧跟着说怎么撤(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertIn("deploy_key（看内容像私钥", r.输出)
        self.assertIn("要是拦错了：删掉 .git/info/exclude 里这一行，再 git add 它", r.输出)

    def test_只列也说怎么撤(self):
        self.造()
        r = self.装("--不问", "--只列")
        self.assertIn("deploy_key（看内容像私钥", r.输出)
        self.assertIn("要是拦错了：删掉 .git/info/exclude 里这一行，再 git add 它", r.输出)


class 读者的gitignore带BOM和CRLF(安装基类):
    def 造(self):
        with open(self.路(".gitignore"), "wb") as f:
            f.write(b"\xef\xbb\xbfsecrets/\r\nmine.txt\r\n")
        写文本多层(self.路("secrets", "a.txt"), "x\n")
        写文本多层(self.路("mine.txt"), "x\n")
        写文本多层(self.路("src", "app.py"), "x\n")

    def test_第一行规则照样挡住_只列和实际提交一致(self):
        self.造()
        只列 = 清单里的名字(self.装("--不问", "--只列").输出)
        self.assertNotIn("secrets/a.txt", 只列)
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        self.assertNotIn("secrets/a.txt", 文件们)
        self.assertNotIn("mine.txt", 文件们)
        self.assertIn("src/app.py", 文件们)
        实际 = {x for x in 文件们 if not x.startswith("工具包/") and x not in ("规矩.md", "手册.md", "进度.md", "决定记录.md")}
        self.assertEqual(只列, 实际)

    def test_写回时不带BOM_读者原来的换行保持原样(self):
        self.造()
        self.装("--不问", "--建仓库")
        字节 = open(self.路(".gitignore"), "rb").read()
        self.assertNotIn(b"\xef\xbb\xbf", 字节)
        self.assertIn(b"\r\nsecrets/\r\nmine.txt\r\n", 字节)   # 他原来的两行，在我们那段后面，板.py 后加的几行也用 CRLF
        self.assertNotIn(b"\n", 字节.replace(b"\r\n", b""))   # 一个单独的 LF 都没有：我们那段也用他的换行

    def test_LF的gitignore不变成CRLF(self):
        写文本(self.路(".gitignore"), "mine/\n")
        self.装("--不问", "--建仓库")
        self.assertNotIn(b"\r", open(self.路(".gitignore"), "rb").read())


class 混合文件夹里被挡的也列出来(安装基类):
    def test_config里有app_py和_env_env也列(self):
        写文本多层(self.路("config", "app.py"), "x\n")
        写文本多层(self.路("config", ".env"), "S=1\n")
        写文本多层(self.路("config", "deep", "k.pem"), "x\n")
        写文本多层(self.路("node_modules", "a", "b.js"), "x\n")
        for 参数 in (("--只列",), ("--建仓库",)):
            r = self.装("--不问", *参数)
            self.assertEqual(r.returncode, 0, r.输出)
            self.assertRegex(r.输出, r"config/\.env（被规则 `\.env` 挡掉（我们加的））", 参数)
            self.assertRegex(r.输出, r"config/deep/k\.pem（被规则", 参数)
            self.assertEqual(r.输出.count("node_modules/（被规则"), 1, 参数)   # 整个文件夹同一条规则：合并成一行
            self.assertNotIn("node_modules/a/b.js（", r.输出)
        self.assertNotIn("config/.env", 跑git(self.项目, "ls-files"))
        self.assertIn("config/app.py", 跑git(self.项目, "ls-files"))


class 删掉git重装不再补我们那段(安装基类):
    def test_已经有我们的起止注释_当那段是读者的_不再补(self):
        self.装("--不问", "--建仓库")
        原 = 读文本(self.路(".gitignore"))
        self.assertIn("*.pem", 原)
        写文本(self.路(".gitignore"), "\n".join(x for x in 原.splitlines() if x != "*.pem") + "\n")   # 读者删掉了一条
        板.强删(self.路(".git"))
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        后 = 读文本(self.路(".gitignore"))
        self.assertNotIn("*.pem", 后.splitlines())
        self.assertEqual(后.count("任务板安装脚本加的：常见的密钥和依赖（开始）"), 1)


class 说明里的先后和两个临时文件夹(unittest.TestCase):
    def test_先只列再读再正式_两个文件夹都要删(self):
        文 = 读文本(os.path.join(工具包目录, "给AI的安装说明.md"))
        只列 = 文.index("--不问 --只列\n```")
        读 = 文.index("把 install.py 读一遍")
        正式 = 文.index("--不问 --建仓库\n```")
        self.assertLess(只列, 读)
        self.assertLess(读, 正式)
        self.assertIn("两个临时文件夹", 文)
        self.assertRegex(文, r"两个临时文件夹[^\n]*都要删")


# ======================== 第七轮：放宽「看内容像私钥」的开头判断 ========================
class 看内容放宽开头(安装基类):
    钥 = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n"
    该拦的 = {
        "commented_key": "# 部署用的钥匙\n\n# 别提交\n-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n",
        "exported_key": "Bag Attributes\n    localKeyID: 01 00 00 00\n    friendlyName: mykey\nKey Attributes: <No Attributes>\n-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
        "keys/exported_crlf": "Bag Attributes\r\n    localKeyID: 01\r\nKey Attributes\r\n    X509v3 Key Usage: 10\r\n-----BEGIN ENCRYPTED PRIVATE KEY-----\r\nabc\r\n",
        "pgp_secret": "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQOYBF\n-----END PGP PRIVATE KEY BLOCK-----\n",
    }
    该提交的 = {
        "test_a.py": 'import unittest\nTEST_KEY = """\n' + 钥 + '"""\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertIn("PRIVATE", TEST_KEY)\n',
        "test_b.py": 'TEST_KEY = """\n' + 钥 + '"""\n',
        "docs/说明.md": "私钥第一行长这样：\n-----BEGIN RSA PRIVATE KEY-----\n",
        "docs/缩进.txt": "随便一行\n    缩进的一行\n-----BEGIN RSA PRIVATE KEY-----\n",
        "docs/属性后别的.txt": "Bag Attributes\n    localKeyID: 01\n正文来了\n-----BEGIN RSA PRIVATE KEY-----\n",
        "docs/证书.txt": "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----\n",
    }

    def 造(self):
        for 名, 内容 in list(self.该拦的.items()) + list(self.该提交的.items()):
            路 = self.路(*名.split("/"))
            os.makedirs(os.path.dirname(路), exist_ok=True)
            with open(路, "wb") as f:
                f.write(内容.encode("utf-8"))

    def test_注释开头_带属性行_PGP私钥都拦下_内嵌示例和正文提到的照常提交(self):
        self.造()
        r = self.装("--不问", "--建仓库")
        self.assertEqual(r.returncode, 0, r.输出)
        文件们 = set(跑git(self.项目, "ls-files").splitlines())
        for 名 in self.该拦的:
            self.assertNotIn(名, 文件们, 名)
            self.assertIn("/" + 名, 读文本(self.路(".git", "info", "exclude")))
        for 名 in self.该提交的:
            self.assertIn(名, 文件们, 名)

    def test_只列也一样(self):
        self.造()
        r = self.装("--不问", "--只列")
        for 名 in self.该拦的:
            self.assertIn(名 + "（看内容像私钥", r.输出)
        只列 = 清单里的名字(r.输出)
        for 名 in self.该提交的:
            self.assertIn(名, 只列)


if __name__ == "__main__":
    unittest.main()
