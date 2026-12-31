# -*- coding: utf-8 -*-
"""第二版功能的测试：多台电脑共用一块板、自动循环、按活类选命令、通知。
在「工具包」的上一级目录运行：python3 -m unittest discover -s 工具包/测试 -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from test_板 import 合并基类, 板测试基类, 读文本, 写文本, 最晚, 脚本, 新临时目录, 进程根, 带超时跑

工具包目录 = os.path.dirname(脚本)
环境空身份 = dict(os.environ, GIT_AUTHOR_NAME="测试", GIT_COMMITTER_NAME="测试", GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")


def 跑git(目录, *参数, 检查=True):
    r = subprocess.run(["git", "-C", 目录] + list(参数), env=环境空身份, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, encoding="utf-8")
    if 检查 and r.returncode != 0:
        raise AssertionError("git %s 失败：%s" % (参数, r.stdout))
    return r.stdout.strip()


class 多机基类(unittest.TestCase):
    """一个临时的裸仓库当板的远端，一个当代码的远端；两个克隆当两台电脑。"""

    def setUp(self):
        self.总 = 新临时目录("板多机-")
        self.addCleanup(shutil.rmtree, self.总, True)
        self.板远端 = os.path.join(self.总, "板.git")
        self.代码远端 = os.path.join(self.总, "代码.git")
        for 路径 in (self.板远端, self.代码远端):
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", 路径], check=True)
        self.甲机 = os.path.join(self.总, "甲机")
        os.makedirs(self.甲机)
        跑git(self.甲机, "init", "-q", "-b", "main")
        写文本(os.path.join(self.甲机, "a.txt"), "第一版\n")
        写文本(os.path.join(self.甲机, "ok.txt"), "1\n")
        写文本(os.path.join(self.甲机, "检查.py"), "import sys\nsys.exit(0 if open('ok.txt').read().strip() == '1' else 1)\n")
        跑git(self.甲机, "add", "-A")
        跑git(self.甲机, "commit", "-q", "-m", "初始")
        跑git(self.甲机, "remote", "add", "origin", self.代码远端)
        跑git(self.甲机, "push", "-q", "-u", "origin", "main")
        self.乙机 = os.path.join(self.总, "乙机")
        subprocess.run(["git", "clone", "-q", self.代码远端, self.乙机], check=True)
        for 机 in (self.甲机, self.乙机):
            os.makedirs(os.path.join(机, "工具包"), exist_ok=True)
            shutil.copy(脚本, os.path.join(机, "工具包", "板.py"))
            写文本(os.path.join(机, "工具包", "配置.json"), json.dumps({
                "板远端": self.板远端, "代码远端": "origin", "测试命令": '"%s" 检查.py' % sys.executable}, ensure_ascii=False))
        self.assertEqual(self.跑(self.甲机, "初始化").returncode, 0)
        self.assertEqual(self.跑(self.乙机, "初始化").returncode, 0)

    def 命令(self, 机, *参数, 环境额外=None):
        环境 = dict(os.environ, PYTHONIOENCODING="utf-8", TMPDIR=进程根, TEMP=进程根, TMP=进程根)
        环境.update(环境额外 or {})
        return [sys.executable, os.path.join(机, "工具包", "板.py")] + list(参数), 环境

    def 跑(self, 机, *参数, 环境额外=None, 超时=300):
        命令, 环境 = self.命令(机, *参数, 环境额外=环境额外)
        r = 带超时跑(命令, 环境, 机, 超时)
        r.输出 = r.stdout
        return r

    def 建(self, 机, 标题):
        r = self.跑(机, "建卡", 标题, "--验收", "通过", "--最晚", 最晚, "--原话", "x")
        self.assertEqual(r.returncode, 0, r.输出)
        return r

    def 卡头(self, 机, 编号):
        文本 = 读文本(os.path.join(机, "任务卡", "%s.md" % 编号))
        return dict(x.split(": ", 1) for x in 文本.split("---")[1].strip().splitlines() if ": " in x)

    def 并发(self, *任务):
        进程 = []
        for 机, 参数 in 任务:
            命令, 环境 = self.命令(机, *参数)
            进程.append(subprocess.Popen(命令, cwd=机, env=环境, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        码 = []
        for p in 进程:
            try:
                p.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                for q in 进程:
                    q.kill()
                raise
            码.append(p.returncode)
        return 码


class 多台电脑共用一块板(多机基类):
    def test_初始化把任务卡目录建成git仓库并对上远端(self):
        for 机 in (self.甲机, self.乙机):
            self.assertTrue(os.path.isdir(os.path.join(机, "任务卡", ".git")))
        self.assertIn("main", 跑git(self.板远端, "branch", "--list"))
        忽略 = 读文本(os.path.join(self.甲机, "任务卡", ".gitignore"))
        self.assertIn(".板.锁", 忽略)
        self.assertIn(".停", 忽略)

    def test_甲机建的卡乙机能看到(self):
        self.建(self.甲机, "共用的卡")
        self.assertEqual(self.跑(self.乙机, "看板").returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.乙机, "任务卡", "001.md")))
        self.assertIn("共用的卡", 读文本(os.path.join(self.乙机, "看板.md")))

    def test_两台电脑同时领同一张唯一的卡只成一个(self):
        self.建(self.甲机, "唯一的卡")
        码 = self.并发((self.甲机, ["领卡", "--工位", "甲"]), (self.乙机, ["领卡", "--工位", "乙"]))
        self.assertEqual(sorted(码), [0, 3], 码)
        self.跑(self.甲机, "看板")
        负责 = self.卡头(self.甲机, "001")["负责"]
        self.assertIn(负责, ("甲", "乙"))
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "在做")

    def test_两台电脑同时建卡编号不撞(self):
        码 = self.并发(*([(self.甲机, ["建卡", "甲%d" % i, "--验收", "通过", "--最晚", 最晚, "--原话", "x"]) for i in range(3)]
                       + [(self.乙机, ["建卡", "乙%d" % i, "--验收", "通过", "--最晚", 最晚, "--原话", "x"]) for i in range(3)]))
        self.assertEqual(码, [0] * 6, 码)
        self.跑(self.甲机, "看板")
        名 = sorted(n for n in os.listdir(os.path.join(self.甲机, "任务卡")) if n.endswith(".md"))
        self.assertEqual(名, ["%03d.md" % i for i in range(1, 7)])

    def test_远端不通时改板命令返回15读板命令用本地的并写明不是最新(self):
        self.建(self.甲机, "A")
        跑git(os.path.join(self.甲机, "任务卡"), "remote", "set-url", "origin", os.path.join(self.总, "不存在.git"))
        r = self.跑(self.甲机, "领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 15, r.输出)
        r = self.跑(self.甲机, "看板")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("不是最新", r.输出)
        self.assertIn("不是最新", 读文本(os.path.join(self.甲机, "看板.md")))
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待做")

    def test_推被拒就重新拉再做且不强推(self):
        # 乙机先抢走卡：甲机本地还以为它待做，但改板命令先拉最新，所以甲机得到"没卡"，而不是覆盖乙机的结果
        self.建(self.甲机, "A")
        self.assertEqual(self.跑(self.乙机, "领卡", "--工位", "乙").returncode, 0)
        r = self.跑(self.甲机, "领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 3, r.输出)
        self.assertEqual(self.卡头(self.乙机, "001")["负责"], "乙")
        self.assertEqual(跑git(self.板远端, "log", "--format=%s", "-n", "1"), "领卡 001")


class 代码也跨电脑(多机基类):
    def 甲机交一张卡(self, 文件="新.txt"):
        self.建(self.甲机, "跨机的卡")
        r = self.跑(self.甲机, "领卡", "--工位", "甲")
        self.assertEqual(r.returncode, 0, r.输出)
        推送 = [x for x in r.输出.splitlines() if x.startswith("git -C") and " push " in x]
        self.assertEqual(len(推送), 1, r.输出)
        self.assertIn("origin", 推送[0])
        跑git(self.甲机, "worktree", "add", os.path.join(self.总, "甲-001"), "-b", "甲-001", "main")
        写文本(os.path.join(self.总, "甲-001", 文件), "新\n")
        跑git(os.path.join(self.总, "甲-001"), "add", "-A")
        跑git(os.path.join(self.总, "甲-001"), "commit", "-q", "-m", "甲的活")
        跑git(os.path.join(self.总, "甲-001"), "push", "-q", "-u", "origin", "甲-001")
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "已测", "--工位", "甲").returncode, 0)

    def test_甲机交卡乙机合并能取到分支并把主分支推到远端(self):
        self.甲机交一张卡()
        self.assertNotEqual(subprocess.run(["git", "-C", self.乙机, "rev-parse", "--verify", "-q", "refs/heads/甲-001"],
                                           stdout=subprocess.DEVNULL).returncode, 0)
        r = self.跑(self.乙机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        远端主线 = 跑git(self.代码远端, "rev-parse", "main")
        self.assertEqual(远端主线, 跑git(self.乙机, "rev-parse", "main"))
        self.assertIn("新.txt", 跑git(self.代码远端, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "main"))
        self.跑(self.甲机, "看板")
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "完成")

    def test_远端主分支前进导致推被拒时返回6且不强推(self):
        self.甲机交一张卡()
        写文本(os.path.join(self.甲机, "别人的.txt"), "x\n")
        跑git(self.甲机, "add", "-A")
        跑git(self.甲机, "commit", "-q", "-m", "远端主线前进")
        跑git(self.甲机, "push", "-q", "origin", "main")
        写文本(os.path.join(self.乙机, "本地的.txt"), "y\n")  # 乙机本地主线另有提交，和远端分叉
        跑git(self.乙机, "add", "-A")
        跑git(self.乙机, "commit", "-q", "-m", "乙机本地提交")
        远端旧 = 跑git(self.代码远端, "rev-parse", "main")
        乙机旧 = 跑git(self.乙机, "rev-parse", "main")
        r = self.跑(self.乙机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 6, r.输出)
        self.assertEqual(跑git(self.代码远端, "rev-parse", "main"), 远端旧)
        self.assertEqual(跑git(self.乙机, "rev-parse", "main"), 乙机旧)
        self.跑(self.乙机, "看板")
        self.assertEqual(self.卡头(self.乙机, "001")["状态"], "待合并")


class 循环基类(合并基类):
    def setUp(self):
        super().setUp()
        shutil.copy(os.path.join(工具包目录, "循环.py"), os.path.join(self.根, "工具包", "循环.py"))
        shutil.copytree(os.path.join(工具包目录, "提示词"), os.path.join(self.根, "工具包", "提示词"))
        self.写("假AI.py", r'''
import os, re, shlex, subprocess, sys, time
提示 = open(sys.argv[1], encoding="utf-8").read()
模式 = os.environ.get("假AI模式", "正常")
标记 = os.environ.get("假AI标记")
if 标记:
    open(标记, "a", encoding="utf-8").write(os.path.basename(sys.argv[0]) + "\n")
if os.environ.get("提示拷贝"):
    open(os.environ["提示拷贝"], "w", encoding="utf-8").write(提示)
if 模式 == "超时":
    time.sleep(60)
if 模式 == "不交卡":
    sys.exit(0)
if 模式 == "只标记":
    sys.exit(0)
编号 = re.search(r"^编号: (\d+)", 提示, re.M).group(1)
行 = [x for x in 提示.splitlines() if x.startswith('git -C "') and "worktree add" in x]
工位, 根 = os.environ["BOARD_WORKER"], os.environ["BOARD_ROOT"]
命令 = shlex.split(行[-1])
工作区 = os.path.normpath(os.path.join(命令[2], 命令[5]))
if not os.path.exists(工作区):
    subprocess.run(命令, check=True)
分支 = "%s-%s" % (工位, 编号)
open(os.path.join(工作区, "done-%s.txt" % 编号), "w", encoding="utf-8").write("done %s\n" % time.time())
for 参数 in (["add", "-A"], ["commit", "-q", "-m", "假 AI 的活"]):
    subprocess.run(["git", "-C", 工作区, "-c", "user.name=测试", "-c", "user.email=t@t"] + 参数, check=True)
sys.exit(subprocess.run([sys.executable, os.path.join(根, "工具包", "板.py"), "交卡", 编号, "--分支", 分支,
                         "--证据", "假AI已测", "--工位", 工位]).returncode)
''')
        self.写("假验收.py", "import os, sys\nsys.exit(int(os.environ.get('假验收码', '0')))\n")
        self.写("通知.py", "import sys\nopen(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[2] + '\\n')\n")
        self.通知文件 = os.path.join(self.根, "通知.txt")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "假AI.py"), "{提示词文件}"],
                      "通知命令": [sys.executable, os.path.join(self.根, "通知.py"), self.通知文件, "{消息}"]})
        for 名 in ("甲-001", "甲-002", "验收窗口-001"):
            self.addCleanup(shutil.rmtree, os.path.join(os.path.dirname(self.根), 名), True)
        self.git("add", "-A")  # 把配置之外的辅助脚本也留在工作区里，不影响测试

    def 循环(self, *参数, **键):
        键.setdefault("超时", 120)  # 循环自己不会停，测试里一律加超时，超时连它的 AI 子进程一起清掉
        return self.跑("循环", *参数, **键)

    def 通知内容(self):
        return 读文本(self.通知文件) if os.path.exists(self.通知文件) else ""


class 自动循环(循环基类):
    def test_没配AI命令就拒绝(self):
        self.改配置(**{"AI 命令": []})
        r = self.循环("--工位", "甲", "--一次")
        self.assertEqual(r.returncode, 16, r.输出)
        self.assertIn("AI 命令", r.输出)
        self.assertIn("配置.json", r.输出)

    def test_没有卡时一次循环返回3(self):
        r = self.循环("--工位", "甲", "--一次")
        self.assertEqual(r.returncode, 3, r.输出)
        self.assertEqual(self.循环("--验收", "--工位", "验收窗口", "--一次").returncode, 3)

    def test_一次循环领卡交卡_再验收合并(self):
        编号 = self.建("功能")
        r = self.循环("--工位", "甲", "--一次")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待合并", "甲"))
        self.assertTrue(self.头(编号)["证据"].startswith("分支 甲-001；"))
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")
        self.assertIn("done-001.txt", self.git("-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "main"))

    def test_AI命令超时就连子进程一起终止并记一行(self):
        self.改配置(**{"AI 超时分钟": 0.03})
        编号 = self.建("会超时")
        开始 = time.time()
        r = self.循环("--工位", "甲", "--一次", 环境额外={"假AI模式": "超时"})
        self.assertLess(time.time() - 开始, 40)
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertEqual(self.头(编号)["状态"], "在做")
        self.assertIn("超过", self.读(编号))
        self.assertIn("已终止", self.读(编号))

    def test_AI命令退出但没交卡算一次失败(self):
        编号 = self.建("不交卡")
        r = self.循环("--工位", "甲", "--一次", 环境额外={"假AI模式": "不交卡"})
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertIn("AI 命令退出但没交卡", self.读(编号))
        self.assertEqual(self.头(编号)["状态"], "在做")

    def test_连续失败到上限就停并通知(self):
        self.改配置(**{"连续失败上限": 2, "等待分钟数": 0.01})
        编号 = self.建("总是失败")
        r = self.循环("--工位", "甲", 环境额外={"假AI模式": "不交卡"})
        self.assertEqual(r.returncode, 17, r.输出)
        self.assertEqual(len([x for x in self.读(编号).splitlines() if x.startswith("- ") and "AI 命令退出但没交卡" in x]), 2)
        self.assertIn("连续失败", self.通知内容())

    def test_停文件让循环当前这轮做完就停(self):
        编号 = self.建("不该被领")
        写文本(os.path.join(self.卡目录, ".停"), "")
        r = self.循环("--工位", "甲")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("停", r.输出)
        self.assertEqual(self.头(编号)["状态"], "待做")

    def test_验收AI命令退出码不是0就不合_是0才合(self):
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "假验收.py"), "{提示词文件}"]})
        编号 = self.建("功能")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        旧 = self.git("rev-parse", "main")
        r = self.循环("--验收", "--工位", "验收窗口", "--一次", 环境额外={"假验收码": "1"})
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.头(编号)["状态"], "待做")
        self.assertEqual(self.头(编号)["负责"], "甲")
        self.assertIn("验收 AI", self.读(编号))
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)  # 原工位修好重交
        r = self.循环("--验收", "--工位", "验收窗口", "--一次", 环境额外={"假验收码": "0"})
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")

    def test_验收AI退回后卡被原工位重新领走_说的是工位还在改_不像又拦了一次(self):
        self.写("假验收退回再领.py", r"""
import os, re, subprocess, sys
提示 = open(sys.argv[1], encoding="utf-8").read()
编号 = re.search(r"卡号：(\d+)", 提示).group(1)
板 = [sys.executable, os.path.join(os.environ["BOARD_ROOT"], "工具包", "板.py")]
subprocess.run(板 + ["改状态", 编号, "待做", "--说明", "验收：缺回退办法", "--工位", os.environ["BOARD_WORKER"]], check=True)
subprocess.run(板 + ["领卡", "--工位", "甲"], check=True)  # 原工位马上又领走了
sys.exit(1)
""")
        self.git("add", "-A")
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "假验收退回再领.py"), "{提示词文件}"]})
        编号 = self.建("功能")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(self.头(编号)["状态"], "在做", r.输出)
        self.assertNotIn("这轮不合", r.输出)
        self.assertIn("工位还在改（在做）", r.输出)
        self.assertIn("交上来再合", r.输出)

    def test_人工放行的卡验收循环只改等老板不合(self):
        编号 = self.建("要老板看", "--人工放行")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        旧 = self.git("rev-parse", "main")
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual(self.头(编号)["状态"], "等老板")
        self.assertIn(编号, self.通知内容())

    def test_主线本身红时验收循环停下并通知(self):
        self.建("功能")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        self.写("ok.txt", "0\n")
        self.git("add", "ok.txt")
        self.git("commit", "-q", "-m", "主线坏了")
        r = self.循环("--验收", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 14, r.输出)
        self.assertEqual(self.头("001")["状态"], "卡住")
        self.assertIn("主线", self.通知内容())


class 提示词内容(循环基类):
    def test_交给AI的提示词含工位循环正文卡全文和工作区命令(self):
        拷贝 = os.path.join(self.根, "提示.txt")
        self.建("功能甲")
        self.循环("--工位", "甲", "--一次", 环境额外={"假AI模式": "只标记", "提示拷贝": 拷贝})
        文 = 读文本(拷贝)
        self.assertIn("被循环调用时", 文)
        self.assertIn("编号: 001", 文)
        self.assertIn("## 验收标准", 文)
        self.assertIn("worktree add", 文)
        self.assertIn("只做这一张卡", 文)


class 按活类选命令(循环基类):
    def test_两个活类两条命令各跑各的(self):
        标记 = os.path.join(self.根, "跑到.txt")
        for 名 in ("命令开发.py", "命令查证.py"):
            self.写(名, "import os, sys\nopen(os.environ['标记'], 'a', encoding='utf-8').write(os.path.basename(sys.argv[0]) + '\\n')\n")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "假AI.py"), "{提示词文件}"],
                      "活类命令": {"开发": [sys.executable, os.path.join(self.根, "命令开发.py"), "{提示词文件}"],
                                  "查证": [sys.executable, os.path.join(self.根, "命令查证.py"), "{提示词文件}"]}})
        self.建("写代码", "--活类", "开发")
        self.建("查资料", "--活类", "查证")
        self.循环("--工位", "甲", "--一次", 环境额外={"标记": 标记})
        self.循环("--工位", "乙", "--一次", 环境额外={"标记": 标记})
        self.assertEqual(读文本(标记).split(), ["命令开发.py", "命令查证.py"])

    def test_表里没有的活类用默认AI命令(self):
        标记 = os.path.join(self.根, "跑到.txt")
        self.改配置(**{"活类命令": {"查证": [sys.executable, os.path.join(self.根, "假验收.py"), "{提示词文件}"]}})
        self.建("没写活类")
        r = self.循环("--工位", "甲", "--一次", 环境额外={"假AI标记": 标记, "假AI模式": "只标记"})
        self.assertEqual(读文本(标记).split(), ["假AI.py"])


class 通知老板(循环基类):
    def test_等老板和卡住时调通知命令(self):
        self.建("A")
        self.建("B")
        self.跑("领卡", "--工位", "甲")
        self.assertEqual(self.跑("改状态", "001", "卡住", "--说明", "卡在接口", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑("改状态", "002", "等老板", "--说明", "要老板点一下").returncode, 0)
        内容 = self.通知内容()
        self.assertIn("001", 内容)
        self.assertIn("卡住", 内容)
        self.assertIn("002", 内容)
        self.assertIn("等老板", 内容)

    def test_通知命令失败不影响主流程(self):
        self.改配置(**{"通知命令": ["不存在的命令-xyz", "{消息}"]})
        self.建("A")
        r = self.跑("改状态", "001", "等老板", "--说明", "x")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头("001")["状态"], "等老板")
        self.assertIn("通知", r.输出)

    def test_没配通知命令就不通知(self):
        self.改配置(**{"通知命令": []})
        self.建("A")
        self.assertEqual(self.跑("改状态", "001", "等老板", "--说明", "x").returncode, 0)
        self.assertEqual(self.通知内容(), "")


if __name__ == "__main__":
    unittest.main()
