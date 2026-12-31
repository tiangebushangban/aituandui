# -*- coding: utf-8 -*-
"""板.py 的测试。在「工具包」的上一级目录运行：
python3 -m unittest discover -s 工具包/测试 -v
"""
import atexit
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

# 测试里一律当「没人坐在终端前」：在终端里跑测试时，也不会被「没认出测试命令」这类提问卡住
os.environ["BOARD_TTY"] = "0"


def _不带claude的PATH():
    """初始化会在 claude 存在时替读者填「AI 命令」。测试要和这台电脑装没装它无关，所以把含 claude 的文件夹从 PATH 里拿掉（git 所在的文件夹留着）。"""
    留 = [d for d in os.environ.get("PATH", "").split(os.pathsep)
         if not any(os.path.isfile(os.path.join(d, n)) for n in ("claude", "claude.exe", "claude.cmd"))]
    git路 = shutil.which("git")
    if git路 and os.path.dirname(git路) not in 留:
        留.append(os.path.dirname(git路))
    return os.pathsep.join(留)


os.environ["PATH"] = _不带claude的PATH()

# 这一次测试进程用到的全部临时文件夹都建在一个「进程根」里：测试过、挂了、被 Ctrl+C 或终止信号打断，退出时都会整个删掉
进程根 = tempfile.mkdtemp(prefix="板测试-")


def 清进程根():
    shutil.rmtree(进程根, ignore_errors=True)


atexit.register(清进程根)
if os.name == "posix":
    def _被终止(*_):  # 被终止时当成 Ctrl+C：unittest 遇到它会整个停下，并走 atexit 清掉进程根
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, _被终止)


def 新临时目录(前缀):
    return tempfile.mkdtemp(prefix=前缀, dir=进程根)


def 带超时跑(命令, 环境, 目录, 超时=300, 输入=None):
    """跑一条命令，最多等 超时 秒。超时（或被打断）就先发终止信号让它收拾自己的子进程，再把整个进程组杀掉，不留进程。"""
    额外 = {"start_new_session": True} if os.name == "posix" else {}
    p = subprocess.Popen(命令, cwd=目录, env=环境, stdin=subprocess.DEVNULL if 输入 is None else subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", **额外)
    try:
        出, _ = p.communicate(输入, timeout=超时)
        return subprocess.CompletedProcess(命令, p.returncode, 出)
    except BaseException:
        if os.name == "posix":
            try:
                os.kill(p.pid, signal.SIGTERM)
                p.communicate(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
        else:
            p.kill()
        raise
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


脚本 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "板.py")
最晚 = "2099-01-01 12:00"


def 读文本(路径):
    with open(路径, encoding="utf-8") as f:
        return f.read()


def 写文本(路径, 内容):
    with open(路径, "w", encoding="utf-8", newline="\n") as f:   # 不让 Windows 把 \n 悄悄换成 \r\n
        f.write(内容)


def 读头(路径):
    文本 = 读文本(路径)
    头 = {}
    for 行 in 文本.split("---")[1].strip().splitlines():
        键, _, 值 = 行.partition(":")
        头[键.strip()] = 值.strip()
    return 头


class 板测试基类(unittest.TestCase):
    def setUp(self):
        # 每个测试一个自己的外层文件夹：领卡给的工作区命令落在「项目名-工作区」文件夹里（项目文件夹的旁边），
        # 上一级要是大家共用的临时目录，几个测试（或几个进程同时跑测试）就会抢同一个路径
        self.外层 = 新临时目录("外层-")
        self.addCleanup(shutil.rmtree, self.外层, True)  # 一建好就登记清理，后面哪一步挂了也会删
        self.根 = os.path.join(self.外层, "项目")
        os.makedirs(os.path.join(self.根, "工具包"))
        shutil.copy(脚本, os.path.join(self.根, "工具包", "板.py"))
        self.卡目录 = os.path.join(self.根, "任务卡")

    def 命令行(self, *参数, 时间=None):
        环境 = dict(os.environ, PYTHONIOENCODING="utf-8", TMPDIR=进程根, TEMP=进程根, TMP=进程根)  # 板的临时工作区也落进进程根
        if 时间:
            环境["BOARD_NOW"] = 时间
        return [sys.executable, os.path.join(self.根, "工具包", "板.py")] + list(参数), 环境

    def 跑(self, *参数, 时间=None, 环境额外=None, 超时=300, 输入=None):
        命令, 环境 = self.命令行(*参数, 时间=时间)
        环境.update(环境额外 or {})
        r = 带超时跑(命令, 环境, self.根, 超时, 输入)
        r.输出 = r.stdout
        return r

    def 初始化(self):
        self.assertEqual(self.跑("初始化").returncode, 0)

    def 建(self, 标题, *额外, 时间=None):
        参数 = ["建卡", 标题, "--验收", "跑命令看到通过", "--最晚", 最晚, "--原话", "示例原话"] + list(额外)
        r = self.跑(*参数, 时间=时间)
        self.assertEqual(r.returncode, 0, r.输出)
        return re.search(r"(\d{3,})", r.输出).group(1)

    def 卡(self, 编号):
        return os.path.join(self.卡目录, "%s.md" % 编号)

    def 头(self, 编号):
        return 读头(self.卡(编号))

    def 读(self, 编号):
        return 读文本(self.卡(编号))

    def 改配置(self, **键值):
        路径 = os.path.join(self.根, "工具包", "配置.json")
        配置 = json.loads(读文本(路径)) if os.path.exists(路径) else {}
        配置.update(键值)
        写文本(路径, json.dumps(配置, ensure_ascii=False))


class 初始化与建卡(板测试基类):
    def test_初始化建出文件且不覆盖(self):
        self.初始化()
        for 名 in ["规矩.md", "进度.md", "决定记录.md", "手册.md", os.path.join("工具包", "配置.json")]:
            self.assertTrue(os.path.exists(os.path.join(self.根, 名)), 名)
        self.assertTrue(os.path.isdir(self.卡目录))
        配置 = json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))
        self.assertEqual(配置["在做上限"], 3)
        self.assertEqual(配置["无进展小时数"], 2)
        self.assertEqual(配置["等待分钟数"], 5)
        self.assertEqual(配置["主分支"], "main")
        自己的 = os.path.join(self.根, "规矩.md")
        写文本(自己的, "我自己写的")
        self.assertEqual(self.跑("初始化").returncode, 0)
        self.assertEqual(读文本(自己的), "我自己写的")

    def test_编号从001连续(self):
        self.初始化()
        self.assertEqual([self.建("甲"), self.建("乙"), self.建("丙")], ["001", "002", "003"])
        头 = self.头("001")
        self.assertEqual(头["标题"], "甲")
        self.assertEqual(头["状态"], "待做")
        self.assertEqual(头["优先级"], "P2")
        self.assertEqual(头["预计完成"], 最晚)
        self.assertEqual(头["老板原话"], "示例原话")
        self.assertIn("## 验收标准", self.读("001"))
        self.assertIn("跑命令看到通过", self.读("001"))

    def test_删掉最后一张卡编号也不复用(self):
        self.初始化()
        self.建("甲")
        self.建("乙")
        os.remove(self.卡("002"))
        self.assertEqual(self.建("丙"), "003")

    def test_缺验收拒建(self):
        self.初始化()
        r = self.跑("建卡", "没验收", "--最晚", 最晚, "--原话", "x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("验收", r.输出)
        r = self.跑("建卡", "空验收", "--验收", "  ", "--最晚", 最晚)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.listdir(self.卡目录), [])

    def test_缺最晚时间或格式不对拒建(self):
        self.初始化()
        r = self.跑("建卡", "没时间", "--验收", "看到通过")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("最晚", r.输出)
        r = self.跑("建卡", "格式错", "--验收", "看到通过", "--最晚", "明天")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(os.listdir(self.卡目录), [])

    def test_优先级活类父卡阻塞写进卡头(self):
        self.初始化()
        self.建("母")
        self.建("子", "--优先级", "P0", "--活类", "开发", "--父卡", "1", "--阻塞于", "001")
        头 = self.头("002")
        self.assertEqual((头["优先级"], 头["活类"], 头["父卡"], 头["阻塞于"]), ("P0", "开发", "001", "001"))
        self.assertNotEqual(self.跑("建卡", "坏", "--验收", "x", "--最晚", 最晚, "--优先级", "P9").returncode, 0)
        self.assertNotEqual(self.跑("建卡", "坏", "--验收", "x", "--最晚", 最晚, "--阻塞于", "099").returncode, 0)

    def test_并发建卡不撞号(self):
        self.初始化()
        进程 = []
        for i in range(12):
            命令, 环境 = self.命令行("建卡", "并发%d" % i, "--验收", "通过", "--最晚", 最晚, "--原话", "x")
            进程.append(subprocess.Popen(命令, cwd=self.根, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        for p in 进程:
            p.communicate(timeout=300)
            self.assertEqual(p.returncode, 0)
        名字 = sorted(n for n in os.listdir(self.卡目录) if n.endswith(".md"))
        self.assertEqual(名字, ["%03d.md" % i for i in range(1, 13)])

    def test_锁残留会被清掉(self):
        self.初始化()
        锁 = os.path.join(self.卡目录, ".板.锁")
        写文本(锁, "99999999 1")
        os.utime(锁, (1, 1))
        self.assertEqual(self.建("过期锁"), "001")
        if os.name == "posix":
            写文本(锁, "99999999 %s" % 9999999999)
            self.assertEqual(self.建("进程已死的锁"), "002")


    def test_板正忙时退出码10(self):
        self.初始化()
        锁 = os.path.join(self.卡目录, ".板.锁")
        写文本(锁, "%d %.3f" % (os.getpid(), time.time()))
        r = self.跑("建卡", "忙", "--验收", "通过", "--最晚", 最晚, "--原话", "x", 环境额外={"BOARD_LOCK_WAIT": "1"})
        self.assertEqual(r.returncode, 10, r.输出)
        self.assertIn("正忙", r.输出)


class 领卡与进展(板测试基类):
    def test_优先级和阻塞(self):
        self.初始化()
        self.建("A", "--优先级", "P2")
        self.建("C", "--优先级", "P3")
        self.建("B", "--优先级", "P0", "--阻塞于", "002")
        self.建("D", "--优先级", "P1")
        self.assertIn("004", self.跑("领卡", "--工位", "甲").输出)
        self.assertEqual(self.头("004")["状态"], "在做")
        self.assertEqual(self.头("004")["负责"], "甲")
        self.assertTrue(self.头("004")["开工"])
        self.assertIn("001", self.跑("领卡", "--工位", "乙").输出)
        r = self.跑("领卡", "--工位", "丙")
        self.assertEqual(self.头("002")["负责"], "丙", r.输出)
        self.assertEqual(self.头("003")["状态"], "待做")
        self.assertEqual(self.跑("领卡", "--工位", "丁").returncode, 5)
        self.assertEqual(self.跑("改状态", "002", "完成", "--说明", "做完了", "--工位", "丙").returncode, 0)
        r = self.跑("领卡", "--工位", "丁")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("003")["负责"], "丁")

    def test_同一工位只能一张在做(self):
        self.初始化()
        self.建("A")
        self.建("B")
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        r = self.跑("领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.头("002")["状态"], "待做")
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)

    def test_在做上限(self):
        self.初始化()
        self.改配置(**{"在做上限": 2})
        for 名 in "ABC":
            self.建(名)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)
        r = self.跑("领卡", "--工位", "丙")
        self.assertEqual(r.returncode, 5)
        self.assertIn("上限", r.输出)
        self.assertEqual(self.头("003")["状态"], "待做")

    def test_没卡可领退出码和提示(self):
        self.初始化()
        r = self.跑("领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 3)
        self.assertIn("没有可领的卡", r.输出)
        self.assertIn("5 分钟", r.输出)

    def test_没有验收标准的卡不领(self):
        self.初始化()
        self.建("好卡")
        路径 = self.卡("001")
        文本 = 读文本(路径)
        文本 = re.sub(r"## 验收标准\n.*?(?=\n## )", "## 验收标准\n", 文本, flags=re.S)
        写文本(路径, 文本)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 3)

    def test_两个进程同时领只成一个(self):
        self.初始化()
        self.建("唯一的卡")
        进程 = []
        for 名 in ["甲", "乙", "丙", "丁", "戊", "己"]:
            命令, 环境 = self.命令行("领卡", "--工位", 名)
            进程.append(subprocess.Popen(命令, cwd=self.根, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        码 = []
        for p in 进程:
            p.communicate(timeout=300)
            码.append(p.returncode)
        self.assertEqual(码.count(0), 1, 码)
        self.assertEqual(码.count(3), 5, 码)

    def test_同一工位的两个窗口同时领也只成一个(self):
        self.初始化()
        self.建("A")
        self.建("B")
        进程 = []
        for _ in range(4):
            命令, 环境 = self.命令行("领卡", "--工位", "甲")
            进程.append(subprocess.Popen(命令, cwd=self.根, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        码 = []
        for p in 进程:
            p.communicate(timeout=300)
            码.append(p.returncode)
        self.assertEqual(码.count(0), 1, 码)

    def test_进展追加(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        前 = self.读("001")
        r = self.跑("进展", "1", "写完了解析；下一步写测试", "--工位", "甲", 时间="2026-12-12 08:30")
        self.assertEqual(r.returncode, 0, r.输出)
        后 = self.读("001")
        self.assertRegex(后.rstrip(), r"2026-12-12 08:30 [+-][0-9][0-9]:[0-9][0-9] 甲：写完了解析；下一步写测试$")  # 程序写的时间带时区偏移
        self.assertIn("领卡", 前)
        self.assertTrue(后.startswith(前.split("最后进展")[0]))
        self.assertTrue(self.头("001")["最后进展"].startswith("2026-12-12 08:30"))
        self.assertIn("写完了解析", self.头("001")["最后进展"])

    def test_交卡(self):
        self.初始化()
        self.建("A")
        self.assertNotEqual(self.跑("交卡", "001", "--证据", "x", "--工位", "甲").returncode, 0)
        self.跑("领卡", "--工位", "甲")
        self.assertNotEqual(self.跑("交卡", "001", "--工位", "甲").returncode, 0)
        self.assertEqual(self.头("001")["状态"], "在做")
        r = self.跑("交卡", "001", "--证据", "测试通过", "--工位", "甲")
        self.assertEqual(r.returncode, 0, r.输出)
        头 = self.头("001")
        self.assertEqual(头["状态"], "待合并")
        self.assertEqual(头["证据"], "分支 甲-001；测试通过")  # 分支名是领卡时记下的，交卡没写 --分支就沿用
        self.assertIn("测试通过", self.读("001").split("## 进展记录")[1])

    def test_收回超时的在做卡(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        r = self.跑("收回", 时间="2026-12-12 09:30")
        self.assertEqual(self.头("001")["状态"], "在做", r.输出)
        r = self.跑("收回", 时间="2026-12-12 10:30")
        self.assertEqual(r.returncode, 0)
        头 = self.头("001")
        self.assertEqual((头["状态"], 头["负责"], 头["开工"]), ("待做", "", ""))
        self.assertIn("收回", self.读("001").split("## 进展记录")[1])
        self.assertIn("甲", self.读("001").split("## 进展记录")[1])
        self.assertEqual(self.跑("领卡", "--工位", "乙", 时间="2026-12-12 10:31").returncode, 0)

    def test_有新进展的卡不收回(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        self.跑("进展", "001", "还在做", "--工位", "甲", 时间="2026-12-12 10:00")
        self.跑("收回", 时间="2026-12-12 11:30")
        self.assertEqual(self.头("001")["状态"], "在做")


class 合并基类(板测试基类):
    def git(self, *参数, 目录=None, 检查=True):
        环境 = dict(os.environ, GIT_AUTHOR_NAME="测试", GIT_COMMITTER_NAME="测试",
                    GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")
        r = subprocess.run(["git"] + list(参数), cwd=目录 or self.根, env=环境, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, encoding="utf-8")
        if 检查:
            self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout.strip()

    def 写(self, 名, 内容):
        写文本(os.path.join(self.根, 名), 内容)

    def setUp(self):
        super().setUp()
        self.初始化()
        self.git("init", "-q", "-b", "main")
        self.写("a.txt", "第一版\n")
        self.写("ok.txt", "1\n")
        self.写("检查.py", "import sys\nfor i in range(1, 31):\n    print('输出行-%02d' % i)\n"
                        "print('失败原因XYZ' if open('ok.txt').read().strip() != '1' else '全部通过')\n"
                        "sys.exit(0 if open('ok.txt').read().strip() == '1' else 1)\n")
        self.改配置(测试命令='"%s" 检查.py' % sys.executable)
        self.git("add", "a.txt", "ok.txt", "检查.py")
        self.git("commit", "-q", "-m", "初始")

    def 写文本到(self, 目录, 名, 内容):
        写文本(os.path.join(目录, 名), 内容)

    def 在里面提交(self, 目录, 说明):
        环境 = dict(os.environ, GIT_AUTHOR_NAME="测试", GIT_COMMITTER_NAME="测试", GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")
        for 参数 in (["add", "-A"], ["commit", "-q", "-m", 说明]):
            r = subprocess.run(["git", "-C", 目录] + 参数, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout)

    def 交一张卡(self, 标题="功能"):
        编号 = self.建(标题)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑("交卡", 编号, "--证据", "已测", "--工位", "甲").returncode, 0)
        return 编号

    def 开分支(self, 名, 文件, 内容):
        self.git("checkout", "-q", "-b", 名)
        self.写(文件, 内容)
        self.git("add", 文件)
        self.git("commit", "-q", "-m", "改 " + 文件)
        self.git("checkout", "-q", "main")


class 合并(合并基类):
    def test_测试绿就进主线并更新干净的主工作区(self):
        self.开分支("甲-001", "feature.txt", "新功能\n")
        self.写("other.txt", "主线上后来的提交\n")
        self.git("add", "other.txt")
        self.git("commit", "-q", "-m", "主线先前进了")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)
        新 = self.git("rev-parse", "main")
        self.assertNotEqual(旧, 新)
        self.assertEqual(self.git("rev-parse", "甲-001"), self.git("rev-parse", "main^2"))
        self.assertEqual(self.git("rev-parse", "main^1"), 旧)
        self.assertTrue(os.path.exists(os.path.join(self.根, "feature.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.根, "other.txt")))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")
        头 = self.头(编号)
        self.assertEqual(头["状态"], "完成")
        self.assertIn(新[:7], 头["证据"])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_测试红就拦住主分支不动(self):
        self.开分支("甲-001", "ok.txt", "0\n")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待做", "甲"))
        进展 = self.读(编号).split("## 进展记录")[1]
        self.assertIn("失败原因XYZ", 进展)
        self.assertIn("输出行-30", 进展)
        self.assertNotIn("输出行-05", 进展)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.assertEqual(读文本(os.path.join(self.根, "ok.txt")), "1\n")

    def test_测试命令还是默认值就直接拒绝且不碰卡(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.交一张卡()
        os.remove(os.path.join(self.根, "工具包", "配置.json"))
        self.assertEqual(self.跑("初始化").returncode, 0)
        旧 = self.git("rev-parse", "main")
        前 = self.读(编号)
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 13, r.输出)
        self.assertIn("配置.json", r.输出)
        self.assertIn("测试命令", r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.读(编号), 前)

    def test_分支测试超时而主线没超时_算没过关_退回待做(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        self.写("慢.py", "import os, time\nif os.path.exists('feature.txt'):\n    time.sleep(30)\n")
        self.git("add", "慢.py")
        self.git("commit", "-q", "-m", "慢测试")
        self.改配置(测试命令='"%s" 慢.py' % sys.executable, 测试超时秒=1)
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)  # 主线同样的测试没超时，说明是分支的测试写成了死循环之类
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待做", "甲"))
        self.assertIn("已终止", self.读(编号))
        self.assertIn("测试超时，主线同样的测试没超时", self.读(编号))

    def test_分支和主线都超时_算暂时失败_退出码18_卡仍待合并(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        self.写("慢.py", "import time\ntime.sleep(30)\n")
        self.git("add", "慢.py")
        self.git("commit", "-q", "-m", "慢测试")
        self.改配置(测试命令='"%s" 慢.py' % sys.executable, 测试超时秒=1)
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 18, r.输出)  # 机器太慢：不当成测试红，也不退回待做
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.头(编号)["状态"], "待合并")
        self.assertIn("稍后重试", self.读(编号))
        self.assertIn("测试超时秒", r.输出)

    def test_有冲突就拦住(self):
        self.开分支("甲-001", "a.txt", "分支的改法\n")
        self.写("a.txt", "主线的改法\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "主线改 a")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待做", "甲"))
        self.assertIn("冲突", self.读(编号))
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_主工作区有不相干的未提交改动时合并成功且改动原样还在(self):
        self.开分支("甲-001", "feature.txt", "新功能\n")
        编号 = self.交一张卡()
        self.写("a.txt", "我还没提交的改动\n")
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(读文本(os.path.join(self.根, "a.txt")), "我还没提交的改动\n")
        self.assertTrue(os.path.exists(os.path.join(self.根, "feature.txt")))

    def test_有重叠的未提交改动时返回6且主分支和改动都没变(self):
        self.开分支("甲-001", "a.txt", "分支的改法\n")
        编号 = self.交一张卡()
        self.写("a.txt", "我还没提交的改动\n")
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 6, r.输出)
        self.assertIn("a.txt", r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(读文本(os.path.join(self.根, "a.txt")), "我还没提交的改动\n")
        self.assertEqual(self.头(编号)["状态"], "待合并")
        self.git("checkout", "--", "a.txt")
        self.assertEqual(self.跑("合并", 编号, "--分支", "甲-001").returncode, 0)

    def test_主分支没被检出时直接推进(self):
        self.开分支("甲-001", "feature.txt", "新功能\n")
        编号 = self.交一张卡()
        self.git("checkout", "-q", "-b", "别的分支")
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "别的分支")
        self.assertFalse(os.path.exists(os.path.join(self.根, "feature.txt")))

    def test_分支不存在或卡不在待合并就拒绝(self):
        编号 = self.交一张卡()
        r = self.跑("合并", 编号, "--分支", "没有这个分支")
        self.assertEqual(r.returncode, 8, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")
        新卡 = self.建("没交的卡")
        self.开分支("甲-009", "f.txt", "x\n")
        self.assertEqual(self.跑("合并", 新卡, "--分支", "甲-009").returncode, 9)


class 看板与检查(板测试基类):
    def test_看板分栏标记停滞和逾期(self):
        self.初始化()
        self.建("普通待做")
        self.建("会停滞")
        self.建("已逾期", "--优先级", "P1")
        self.建("特殊<标题>&")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        路径 = self.卡("003")
        文本 = 读文本(路径).replace(最晚, "2026-12-12 09:00")
        写文本(路径, 文本)
        r = self.跑("看板", 时间="2026-12-12 12:00")
        self.assertEqual(r.returncode, 0, r.输出)
        md = 读文本(os.path.join(self.根, "看板.md"))
        html = 读文本(os.path.join(self.根, "看板.html"))
        for 栏 in ["待做", "在做", "待合并", "卡住", "等老板", "等生效", "完成", "作废"]:
            self.assertIn(栏, md)
        self.assertIn("## 待做（3 张）", md)
        self.assertIn("## 在做（1 张）", md)
        self.assertIn("无进展", md)
        self.assertIn("已过最晚时间", md)
        self.assertIn("无进展", html)
        self.assertIn("已过最晚时间", html)
        self.assertIn("特殊&lt;标题&gt;&amp;", html)
        self.assertIn("甲", md)
        for 外部 in ["http://", "https://", "src=", "<link", "@import", "<script"]:
            self.assertNotIn(外部, html)

    def test_检查报缺字段(self):
        self.初始化()
        self.建("好卡")
        self.assertEqual(self.跑("检查").returncode, 0)
        路径 = self.卡("001")
        坏 = 读文本(路径).replace("预计完成: " + 最晚, "预计完成: ")
        坏 = 坏.replace("老板原话: 示例原话", "老板原话: ")
        写文本(路径, 坏)
        r = self.跑("检查")
        self.assertEqual(r.returncode, 1)
        self.assertIn("001", r.输出)
        self.assertIn("预计完成", r.输出)
        self.assertIn("来源", r.输出)

    def test_检查报缺验收和坏状态(self):
        self.初始化()
        self.建("好卡")
        路径 = self.卡("001")
        文本 = 读文本(路径).replace("状态: 待做", "状态: 瞎写")
        文本 = re.sub(r"## 验收标准\n.*?(?=\n## )", "## 验收标准\n", 文本, flags=re.S)
        写文本(路径, 文本)
        r = self.跑("检查")
        self.assertEqual(r.returncode, 1)
        self.assertIn("验收标准", r.输出)
        self.assertIn("状态", r.输出)

    def test_没写来源的卡会被检查提醒(self):
        self.初始化()
        r = self.跑("建卡", "没来源", "--验收", "通过", "--最晚", 最晚)
        self.assertEqual(r.returncode, 0, r.输出)
        r = self.跑("检查")
        self.assertEqual(r.returncode, 1)
        self.assertIn("来源", r.输出)
        r = self.跑("建卡", "有来源", "--验收", "通过", "--最晚", 最晚, "--来源", "路线图第 1 条")
        self.assertEqual(self.跑("检查").returncode, 1)
        os.remove(self.卡("001"))
        self.assertEqual(self.跑("检查").returncode, 0)


class 工位身份(板测试基类):
    def test_被收回又被别人领走后原工位写不进去(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        self.跑("收回", 时间="2026-12-12 11:00")
        self.assertEqual(self.跑("领卡", "--工位", "乙", 时间="2026-12-12 11:01").returncode, 0)
        前 = self.读("001")
        r = self.跑("进展", "001", "我还以为是我的", "--工位", "甲")
        self.assertEqual(r.returncode, 9, r.输出)
        r = self.跑("交卡", "001", "--证据", "x", "--工位", "甲")
        self.assertEqual(r.returncode, 9, r.输出)
        self.assertEqual(self.读("001"), 前)
        self.assertEqual(self.头("001")["状态"], "在做")
        self.assertEqual(self.头("001")["负责"], "乙")

    def test_进展和交卡必须带工位(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲")
        self.assertEqual(self.跑("进展", "001", "没署名").returncode, 2)
        self.assertEqual(self.跑("交卡", "001", "--证据", "x").returncode, 2)
        r = self.跑("进展", "001", "用环境变量署名", 环境额外={"BOARD_WORKER": "甲"})
        self.assertEqual(r.returncode, 0, r.输出)

    def test_不在做的卡不能写进展(self):
        self.初始化()
        self.建("A")
        self.assertEqual(self.跑("进展", "001", "还没领", "--工位", "甲").returncode, 9)


class 引用字段容错(板测试基类):
    def 手写卡(self, 编号, **头):
        原 = self.读(编号)
        for 键, 值 in 头.items():
            原 = re.sub(r"^%s:.*$" % 键, "%s: %s" % (键, 值), 原, count=1, flags=re.M) if re.search(r"^%s:" % 键, 原, re.M) \
                else 原.replace("\n---\n", "\n%s: %s\n---\n" % (键, 值), 1)
        写文本(self.卡(编号), 原)

    def test_空无没有都当没填(self):
        self.初始化()
        for _ in range(3):
            self.建("A")
        self.手写卡("001", 阻塞于="无")
        self.手写卡("002", 阻塞于="没有", 父卡="无")
        self.手写卡("003", 阻塞于="  ")
        for 工位 in "甲乙丙":
            self.assertEqual(self.跑("领卡", "--工位", 工位).returncode, 0)
        self.assertEqual(self.跑("检查").returncode, 0)
        self.assertEqual(self.建("D", "--阻塞于", "无"), "004")

    def test_认不出的值不拖垮整块板(self):
        self.初始化()
        self.建("好卡")
        self.建("坏卡")
        self.手写卡("002", 父卡="示例-001", 阻塞于="等上游")
        r = self.跑("领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["负责"], "甲")
        r = self.跑("领卡", "--工位", "乙")
        self.assertEqual(r.returncode, 3, r.输出)
        r = self.跑("检查")
        self.assertEqual(r.returncode, 1)
        self.assertIn("002", r.输出)
        self.assertIn("父卡", r.输出)
        self.assertIn("阻塞于", r.输出)
        self.assertIn("示例-001", r.输出)
        self.assertEqual(self.跑("看板").returncode, 0)
        self.assertEqual(self.跑("收回").returncode, 0)

    def test_读不了的卡文件不拖垮看板和检查(self):
        self.初始化()
        self.建("好卡")
        with open(os.path.join(self.卡目录, "002.md"), "wb") as f:
            f.write(b"\xff\xfe\x00bad")
        self.assertEqual(self.跑("看板").returncode, 0)
        r = self.跑("检查")
        self.assertEqual(r.returncode, 1)
        self.assertIn("002", r.输出)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)


class 卡头安全(板测试基类):
    def test_单行字段里的换行被换成空格(self):
        self.初始化()
        r = self.跑("建卡", "标题第一行\n状态: 完成", "--验收", "第一条\n## 进展记录\n状态: 完成", "--最晚", 最晚,
                    "--原话", "原话\n状态: 完成", "--来源", "来源\n状态: 完成")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["状态"], "待做")
        self.assertEqual(self.头("001")["标题"], "标题第一行 状态: 完成")
        self.assertEqual(self.读("001").count("\n状态:"), 1)
        self.assertEqual(len(re.findall(r"^## 进展记录", self.读("001"), re.M)), 1)
        self.跑("领卡", "--工位", "甲")
        self.assertEqual(self.跑("进展", "001", "第一行\n状态: 完成\n## 验收标准", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑("交卡", "001", "--证据", "分支\n状态: 完成\n---", "--工位", "甲").returncode, 0)
        头 = self.头("001")
        self.assertEqual(头["状态"], "待合并")
        self.assertEqual(self.读("001").count("\n状态:"), 1)
        self.assertEqual(len(re.findall(r"^## 验收标准", self.读("001"), re.M)), 1)
        self.assertNotIn("\n---\n状态", self.读("001"))
        self.assertEqual(self.跑("检查").returncode, 0)

    def test_带BOM的卡能读也不叠出两个卡头(self):
        self.初始化()
        self.建("A")
        with open(self.卡("001"), "rb") as f:
            原 = f.read()
        with open(self.卡("001"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + 原)
        r = self.跑("改状态", "001", "卡住", "--说明", "测试")
        self.assertEqual(r.returncode, 0, r.输出)
        文本 = self.读("001")
        self.assertEqual(文本.count("编号: 001"), 1)
        self.assertEqual(文本.count("\n---\n"), 1)
        self.assertEqual(self.头("001")["状态"], "卡住")
        self.assertEqual(self.跑("检查").returncode, 0)

    def test_没有卡头的文件拒绝改写(self):
        self.初始化()
        self.建("A")
        写文本(self.卡("001"), "随手写的一段话，没有卡头\n")
        r = self.跑("改状态", "001", "完成")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.读("001"), "随手写的一段话，没有卡头\n")
        self.assertEqual(self.跑("检查").returncode, 1)


class 改状态规矩(板测试基类):
    def test_在做的卡只有负责的工位能改状态(self):
        self.初始化()
        self.建("A")
        self.跑("领卡", "--工位", "甲")
        self.assertEqual(self.跑("改状态", "001", "卡住", "--工位", "乙").returncode, 9)
        self.assertEqual(self.跑("改状态", "001", "卡住").returncode, 9)
        self.assertEqual(self.头("001")["状态"], "在做")
        self.assertEqual(self.跑("改状态", "001", "卡住", "--说明", "卡在接口", "--工位", "甲").returncode, 0)
        self.assertEqual(self.头("001")["状态"], "卡住")

    def test_人工放行的卡改成完成要老板亲自放行(self):
        self.初始化()
        self.建("要老板看", "--人工放行")
        r = self.跑("改状态", "001", "完成")
        self.assertEqual(r.returncode, 12, r.输出)
        self.assertEqual(self.头("001")["状态"], "待做")
        r = self.跑("改状态", "001", "完成", "--老板亲自放行")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["状态"], "完成")


class 合并关口补充(合并基类):
    def test_分支上没有新提交就不合也不标完成(self):
        self.git("branch", "甲-001", "main")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertIn("分支上没有新提交", r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        头 = self.头(编号)
        self.assertEqual((头["状态"], 头["负责"]), ("待做", "甲"))
        self.assertIn("分支上没有新提交", self.读(编号))

    def test_人工放行的卡不自动合(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.建("要老板亲自看", "--人工放行")
        self.assertEqual(self.头(编号)["人工放行"], "是")
        self.跑("领卡", "--工位", "甲")
        self.跑("交卡", 编号, "--证据", "已测", "--工位", "甲")
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 12, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.头(编号)["状态"], "待合并")
        r = self.跑("合并", 编号, "--分支", "甲-001", "--老板亲自放行")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")

    def test_写了等生效的卡合并后进等生效(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.建("要等读数", "--等生效", "线上点击率；我来读；高于上周算过")
        self.跑("领卡", "--工位", "甲")
        self.跑("交卡", 编号, "--证据", "已测", "--工位", "甲")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "等生效")
        self.assertEqual(self.头(编号)["等生效"], "线上点击率；我来读；高于上周算过")

    def test_写的工位不能合自己的卡(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001", "--工位", "甲")
        self.assertEqual(r.returncode, 9, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        r = self.跑("合并", 编号, "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)

    def test_验收窗口可以把待合并的卡退回待做且负责人不变(self):
        编号 = self.交一张卡()
        r = self.跑("改状态", 编号, "待做", "--说明", "验收标准第二条没做到\n请补", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        头 = self.头(编号)
        self.assertEqual((头["状态"], 头["负责"]), ("待做", "甲"))
        self.assertIn("验收标准第二条没做到", self.读(编号))
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 3)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        r = self.跑("改状态", 编号, "卡住", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 9, r.输出)

    def test_主线本身也红就把卡改成卡住并给单独的码(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        self.写("ok.txt", "0\n")
        self.git("add", "ok.txt")
        self.git("commit", "-q", "-m", "主线坏了")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 14, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.头(编号)["状态"], "卡住")
        self.assertIn("主线本身测试不过，先修主线", self.读(编号))
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 3)
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 3)

    def test_老板亲自放行时等老板的卡也能合(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.建("要老板亲自看", "--人工放行")
        self.跑("领卡", "--工位", "甲")
        self.跑("交卡", 编号, "--证据", "已测", "--工位", "甲")
        r = self.跑("改状态", 编号, "等老板", "--说明", "要老板本人看过后亲自放行", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.跑("合并", 编号, "--分支", "甲-001", "--工位", "验收窗口").returncode, 9)
        r = self.跑("合并", 编号, "--分支", "甲-001", "--老板亲自放行")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")

    def test_退回待做的卡先只留给原工位再过时间谁都能领(self):
        self.开分支("甲-001", "ok.txt", "0\n")
        编号 = self.交一张卡()
        self.assertEqual(self.跑("合并", 编号, "--分支", "甲-001", 时间="2026-12-12 09:00").returncode, 7)
        self.assertEqual(self.头(编号)["负责"], "甲")
        self.assertEqual(self.跑("领卡", "--工位", "乙", 时间="2026-12-12 09:30").returncode, 3)
        r = self.跑("领卡", "--工位", "乙", 时间="2026-12-12 11:30")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["负责"], "乙")

    def test_合并锁的过期时间比两次测试跑满还长(self):
        import importlib.util
        规格 = importlib.util.spec_from_file_location("board_module", 脚本)
        模块 = importlib.util.module_from_spec(规格)
        规格.loader.exec_module(模块)
        for 超时 in (60, 300, 900):
            self.assertGreaterEqual(模块.合并锁过期秒(超时), 2 * 超时 + 120)

    def test_测试会改已跟踪文件时主线那一遍也不误报14(self):
        self.写("lock.txt", "v1\n")
        self.写("检查锁.py", "import sys\nopen('lock.txt', 'a').write('x')\n"
                         "sys.exit(0 if open('ok.txt').read().strip() == '1' else 1)\n")
        self.git("add", "lock.txt", "检查锁.py")
        self.git("commit", "-q", "-m", "锁文件")
        self.改配置(测试命令='"%s" 检查锁.py' % sys.executable)
        self.git("checkout", "-q", "-b", "甲-001")
        self.写("ok.txt", "0\n")
        self.写("lock.txt", "v2\n")
        self.git("add", "ok.txt", "lock.txt")
        self.git("commit", "-q", "-m", "分支也改了锁文件")
        self.git("checkout", "-q", "main")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待做", "甲"))
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_被忽略的本地文件不会被分支里的同名文件悄悄覆盖(self):
        self.写(".gitignore", ".env\n")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "忽略 .env")
        self.git("checkout", "-q", "-b", "甲-001")
        self.写(".env", "分支里的\n")
        self.git("add", "-f", ".env")
        self.git("commit", "-q", "-m", "分支里有 .env")
        self.git("checkout", "-q", "main")
        self.写(".env", "我本地的秘密配置\n")
        编号 = self.交一张卡()
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 6, r.输出)
        self.assertIn(".env", r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(读文本(os.path.join(self.根, ".env")), "我本地的秘密配置\n")
        self.assertEqual(self.头(编号)["状态"], "待合并")

    def test_交卡把分支名写进卡且换工位领走时能看到(self):
        self.开分支("甲-001", "ok.txt", "0\n")
        编号 = self.建("功能")
        self.跑("领卡", "--工位", "甲")
        r = self.跑("交卡", 编号, "--分支", "甲-001", "--证据", "测试输出见上", "--工位", "甲")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(self.头(编号)["证据"].startswith("分支 甲-001；"), self.头(编号)["证据"])
        self.assertEqual(self.跑("合并", 编号, "--分支", "甲-001", 时间="2026-12-12 09:00").returncode, 7)
        r = self.跑("领卡", "--工位", "乙", 时间="2026-12-12 11:30")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("-b 乙-001 甲-001", r.输出)

    def test_领卡就把分支名记进卡_被收回后乙从甲的分支另开(self):
        import shlex
        编号 = self.建("功能")
        r = self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        self.assertIn("-b 甲-001 main", r.输出)
        self.assertTrue(self.头(编号)["证据"].startswith("分支 甲-001"), self.头(编号)["证据"])
        甲目录 = os.path.join(新临时目录("板甲-"), "甲-001")
        self.addCleanup(shutil.rmtree, os.path.dirname(甲目录), True)
        self.git("worktree", "add", 甲目录, "-b", "甲-001", "main")
        self.写文本到(甲目录, "a1.txt", "甲的第一次提交\n")
        self.在里面提交(甲目录, "甲提交")
        self.assertEqual(self.跑("收回", 时间="2026-12-12 11:00").returncode, 0)
        乙目录 = os.path.join(os.path.dirname(self.根), "项目-工作区", "乙-001")
        shutil.rmtree(乙目录, True)
        self.addCleanup(shutil.rmtree, 乙目录, True)
        r = self.跑("领卡", "--工位", "乙", 时间="2026-12-12 11:01")
        self.assertEqual(r.returncode, 0, r.输出)
        命令 = [x for x in r.输出.splitlines() if x.startswith("git -C")]
        self.assertEqual(len(命令), 1, r.输出)
        self.assertIn("-b 乙-001 甲-001", 命令[0])
        self.assertNotIn("--force", r.输出)
        self.assertTrue(self.头(编号)["证据"].startswith("分支 乙-001"), self.头(编号)["证据"])
        self.assertEqual(subprocess.run(shlex.split(命令[0]), cwd=self.根).returncode, 0)
        self.git("merge-base", "--is-ancestor", "甲-001", "乙-001")  # 乙的分支包含甲已提交的内容
        self.写文本到(乙目录, "b.txt", "乙的修复\n")
        self.在里面提交(乙目录, "乙提交")
        self.写文本到(甲目录, "c.txt", "甲之后又提交的\n")  # 甲在旧分支上继续提交，不该影响乙
        self.在里面提交(甲目录, "甲又提交")
        乙的文件 = self.git("ls-tree", "-r", "--name-only", "乙-001").splitlines()
        self.assertIn("a1.txt", 乙的文件)
        self.assertNotIn("c.txt", 乙的文件)
        self.assertEqual(self.跑("交卡", 编号, "--证据", "已测", "--工位", "乙").returncode, 0)
        self.assertTrue(self.头(编号)["证据"].startswith("分支 乙-001；"))
        r = self.跑("合并", 编号, "--分支", "乙-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        主线文件 = self.git("ls-tree", "-r", "--name-only", "main").splitlines()
        self.assertTrue({"a1.txt", "b.txt"} <= set(主线文件))
        self.assertNotIn("c.txt", 主线文件)

    def test_被阻塞的卡先不合(self):
        self.开分支("甲-002", "feature.txt", "x\n")
        self.建("前一张")
        编号 = self.建("叠在前一张上", "--阻塞于", "001")
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        self.跑("改状态", "002", "在做")  # 在做只能靠领卡，所以这里应被拒绝
        路径 = self.卡(编号)
        写文本(路径, 读文本(路径).replace("状态: 待做", "状态: 待合并"))
        r = self.跑("合并", 编号, "--分支", "甲-002")
        self.assertEqual(r.returncode, 9, r.输出)
        self.assertIn("001", r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")

    def test_主分支不存在时说清去哪改(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.交一张卡()
        self.改配置(主分支="不存在的主分支")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 8, r.输出)
        self.assertIn("不存在的主分支", r.输出)
        self.assertIn("主分支", r.输出)
        self.assertIn("配置.json", r.输出)

    def test_建工作区失败退出码11(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        编号 = self.交一张卡()
        写文本(os.path.join(self.根, ".git", "worktrees"), "占位，让 git 建不出临时工作区")
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 11, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")

    @unittest.skipUnless(os.name == "posix", "用进程组脱离模拟孙进程")
    def test_超时后孙进程还握着管道也不会挂死(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        self.写("孙.py", "import os, subprocess, sys, time\n"
                      "if os.path.exists('feature.txt'):\n"
                      "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(14)'], start_new_session=True)\n"
                      "    time.sleep(60)\n")
        self.git("add", "孙.py")
        self.git("commit", "-q", "-m", "孙进程")
        self.改配置(测试命令='"%s" 孙.py' % sys.executable, 测试超时秒=1)
        编号 = self.交一张卡()
        开始 = time.time()
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertLess(time.time() - 开始, 14)
        self.assertIn("已终止", self.读(编号))


class 全新仓库走通(板测试基类):
    def git(self, *参数):
        环境 = dict(os.environ, GIT_AUTHOR_NAME="测试", GIT_COMMITTER_NAME="测试", GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")
        r = subprocess.run(["git"] + list(参数), cwd=self.根, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout)
        return r.stdout.strip()

    def test_照README从初始化走到合并成功(self):
        self.git("init", "-q", "-b", "trunk")
        写文本(os.path.join(self.根, "工具包", "配置.json"), json.dumps({"主分支": "main"}))  # 复制来的配置里写着 main
        self.初始化()
        配置 = json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))
        self.assertEqual(配置["主分支"], "trunk")
        忽略 = 读文本(os.path.join(self.根, ".gitignore")).splitlines()
        for 行 in ("任务卡/", "看板.md", "看板.html"):
            self.assertEqual(忽略.count(行), 1, 忽略)
        self.assertEqual(self.跑("初始化").returncode, 0)
        self.assertEqual(读文本(os.path.join(self.根, ".gitignore")).splitlines().count("任务卡/"), 1)
        self.改配置(测试命令='"%s" -c "import os, sys; sys.exit(0 if os.path.exists(\'a.txt\') else 1)"' % sys.executable)
        写文本(os.path.join(self.根, "a.txt"), "第一版\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "初始")
        编号 = self.建("全新仓库里的卡")
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")
        工作区 = os.path.join(新临时目录("板工作区-"), "甲-001")
        self.addCleanup(shutil.rmtree, os.path.dirname(工作区), True)
        self.git("worktree", "add", 工作区, "-b", "甲-001", "trunk")
        写文本(os.path.join(工作区, "b.txt"), "新\n")
        subprocess.run(["git", "-C", 工作区, "add", "b.txt"], check=True)
        subprocess.run(["git", "-C", 工作区, "-c", "user.name=测试", "-c", "user.email=", "commit", "-q", "-m", "新增"], check=True)
        self.assertEqual(self.跑("进展", 编号, "写好了；下一步交卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑("交卡", 编号, "--证据", "分支 甲-001", "--工位", "甲").returncode, 0)
        r = self.跑("合并", 编号, "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")
        self.assertTrue(os.path.exists(os.path.join(self.根, "b.txt")))
        self.assertEqual(self.跑("看板").returncode, 0)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")

    def test_初始化时主分支跟随当前分支但不改已存在的分支名(self):
        self.git("init", "-q", "-b", "master")
        self.初始化()
        self.assertEqual(json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))["主分支"], "master")
        写文本(os.path.join(self.根, "x.txt"), "x\n")
        self.git("add", "x.txt")
        self.git("commit", "-q", "-m", "x")
        self.git("checkout", "-q", "-b", "别的")
        self.assertEqual(self.跑("初始化").returncode, 0)
        self.assertEqual(json.loads(读文本(os.path.join(self.根, "工具包", "配置.json")))["主分支"], "master")


if __name__ == "__main__":
    unittest.main()
