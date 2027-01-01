# -*- coding: utf-8 -*-
"""另派没参与的 AI 挑出来、又逐处核实过的几处毛病，每处一组测试。
在「工具包」的上一级目录运行：python3 -m unittest discover -s 工具包/测试 -v
"""
import os
import subprocess
import sys
import time
import unittest

import test_远端与循环 as 基
from test_板 import 合并基类, 板测试基类, 脚本, 读文本, 写文本


class 工位名要能当分支名(基.循环基类):
    """领卡会拿「工位名-编号」当分支名、当文件夹名，还会印进一条让人照抄的命令。起得不对就该当场说，不能领到手才发现建不了。"""

    def test_带空格或别的特殊字符时领卡当场拒绝_卡还在待做(self):
        self.建("A")
        for 名 in ("工位 一", "/a", "a;b", "a$b", "-a", "a..b", "a；b", "a~1", "a'b", "#a", "=a", "+a"):
            with self.subTest(名=名):
                r = self.跑("领卡", "--工位=" + 名)
                self.assertEqual(r.returncode, 2, r.输出)
                self.assertIn("工位名", r.输出)
                self.assertEqual(self.头("001")["状态"], "待做")

    def test_平常的名字照样能领_照给的命令建得了工作区(self):
        self.改配置(在做上限=20)
        for 名 in ("工位一", "a/b", "claude-2", "甲_3", "甲@家", "c++", "工位（一）", "🐱"):
            with self.subTest(名=名):
                编号 = self.建("A")
                r = self.跑("领卡", "--工位", 名)
                self.assertEqual(r.returncode, 0, r.输出)
                命令 = next(x for x in r.输出.splitlines() if "worktree add" in x)
                做 = subprocess.run(命令, shell=True, cwd=self.根, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(做.returncode, 0, 做.stdout.decode("utf-8", "replace"))
                self.assertEqual(self.git("rev-parse", "--verify", "-q", "refs/heads/%s-%s" % (名, 编号)), self.git("rev-parse", "main"))

    def test_循环和提示词也在开头就拒绝(self):
        self.assertEqual(self.跑("循环", "--工位", "工位 一", "--一次").returncode, 2)
        self.assertEqual(self.跑("提示词", "工位 一").returncode, 2)


class 不能拿别人的分支顶账(合并基类):
    def test_分支正记在别的卡上就不合_两张卡和主线都不动(self):
        self.建("乙的活")
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)
        self.开分支("乙-001", "乙做的.txt", "x\n")
        self.建("丙的活")
        self.assertEqual(self.跑("领卡", "--工位", "丙").returncode, 0)
        self.assertEqual(self.跑("交卡", "002", "--证据", "做完了", "--工位", "丙").returncode, 0)
        旧 = self.git("rev-parse", "main")
        r = self.跑("合并", "002", "--分支", "乙-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 19, r.输出)
        self.assertIn("001", r.输出)
        self.assertEqual(self.git("rev-parse", "main"), 旧)
        self.assertEqual((self.头("001")["状态"], self.头("002")["状态"]), ("在做", "待合并"))
        # 丙交卡时就写成别人的分支，也一样拦
        self.建("丁的活")
        self.assertEqual(self.跑("领卡", "--工位", "丁").returncode, 0)
        self.assertEqual(self.跑("交卡", "003", "--分支", "乙-001", "--证据", "做完了", "--工位", "丁").returncode, 19)

    def test_那张卡作废或已经合进主线_它的分支可以给别的卡用(self):
        for 状态 in ("作废", "等生效"):
            with self.subTest(状态=状态):
                self.接着用旧分支(状态)

    def 接着用旧分支(self, 状态):
        旧号 = self.建("旧卡")
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)
        支 = "乙-" + 旧号
        self.开分支(支, 状态 + ".txt", "x\n")
        self.assertEqual(self.跑("改状态", 旧号, 状态, "--工位", "乙").returncode, 0)
        新号 = self.建("新卡")
        self.assertEqual(self.跑("领卡", "--工位", "丙").returncode, 0)
        self.assertEqual(self.跑("交卡", 新号, "--分支", 支, "--证据", "接着用旧分支", "--工位", "丙").returncode, 0)
        r = self.跑("合并", 新号, "--分支", 支, "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)

    def test_换人接手以后_前一个人的分支还是那张卡的_不能拿去给别的卡用(self):
        self.建("甲的活")
        self.assertEqual(self.跑("领卡", "--工位", "甲").returncode, 0)
        self.开分支("甲-001", "甲做的.txt", "x\n")
        self.assertEqual(self.跑("改状态", "001", "待做", "--工位", "甲", "--清负责").returncode, 0)
        self.assertEqual(self.跑("领卡", "--工位", "丁").returncode, 0)
        self.建("丙的活")
        self.assertEqual(self.跑("领卡", "--工位", "丙").returncode, 0)
        self.assertEqual(self.跑("进展", "002", "看了那张卡的记录：领卡，工作分支：甲-001", "--工位", "丙").returncode, 0)  # 抄一句也不算自己领的
        self.assertEqual(self.跑("交卡", "002", "--证据", "做完了", "--工位", "丙").returncode, 0)
        for 分支, 码 in (("甲-001", 19), ("甲-001~0", 8)):  # 后一种写法指的是同一个提交，但它不是分支名
            with self.subTest(分支=分支):
                r = self.跑("合并", "002", "--分支", 分支, "--工位", "验收窗口")
                self.assertEqual(r.returncode, 码, r.输出)
                self.assertEqual(self.头("002")["状态"], "待合并")

    def test_只有卡还是说好的那个状态才改(self):
        """循环看完结果再去标卡，中间卡可能已经被别人改成完成：不能盖掉。"""
        self.建("A")
        self.assertEqual(self.跑("改状态", "001", "完成").returncode, 0)
        self.assertEqual(self.跑("改状态", "001", "卡住", "--原状态", "待合并").returncode, 9)
        self.assertEqual(self.头("001")["状态"], "完成")
        self.assertEqual(self.跑("改状态", "001", "卡住", "--原状态", "完成").returncode, 0)


class 合不了的卡别挡住后面的(基.循环基类):
    def test_正主不受连累_冒用它分支的那张才标卡住(self):
        self.git("commit", "-q", "-m", "底子")
        self.开分支("甲-001", "甲做的.txt", "x\n")
        self.assertEqual(self.交一张卡("正主"), "001")
        self.建("冒用的")
        self.assertEqual(self.跑("领卡", "--工位", "丙").returncode, 0)
        self.assertEqual(self.跑("交卡", "002", "--证据", "做完了", "--工位", "丙").returncode, 0)
        路 = os.path.join(self.根, "任务卡", "002.md")
        写文本(路, 读文本(路).replace("分支 丙-002", "分支 甲-001").replace("优先级: P2", "优先级: P0"))  # 让冒用的先被轮到
        for _ in range(2):
            r = self.循环("--验收", "--工位", "验收窗口", "--一次")
            self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual([self.头(x)["状态"] for x in ("001", "002")], ["完成", "卡住"])

    def test_无人值守验收碰上别人的分支_那张卡标卡住_下一张照合(self):
        self.git("commit", "-q", "-m", "底子")
        self.建("乙的活")
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)
        self.开分支("乙-001", "乙做的.txt", "x\n")
        self.建("丙的活")
        self.assertEqual(self.跑("领卡", "--工位", "丙").returncode, 0)
        self.assertEqual(self.跑("交卡", "002", "--证据", "做完了", "--工位", "丙").returncode, 0)
        路 = os.path.join(self.根, "任务卡", "002.md")  # 老版本交上来的卡，证据里记着别人的分支
        文 = 读文本(路)
        self.assertIn("分支 丙-002", 文)
        写文本(路, 文.replace("分支 丙-002", "分支 乙-001"))
        self.开分支("甲-003", "feature.txt", "x\n")
        self.assertEqual(self.交一张卡(), "003")
        for _ in range(2):
            r = self.循环("--验收", "--工位", "验收窗口", "--一次")
            self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual([self.头(x)["状态"] for x in ("001", "002", "003")], ["在做", "卡住", "完成"])
        self.assertIn("乙-001", 读文本(路).split("合不了")[1])


class 分支改写强推以后(基.多机基类):
    """乙机先取过旧版（合并没过），甲机改写后强推。再合要么合新版，要么停下来说清楚，不能悄悄合旧版还报完成。"""

    def 甲机交卡(self, 内容, 首次=True):
        区 = os.path.join(self.总, "甲区")
        if 首次:
            self.建(self.甲机, "A")
            self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
            基.跑git(self.甲机, "worktree", "add", 区, "-b", "甲-001", "main")
        else:
            self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
        写文本(os.path.join(区, "新.txt"), 内容)
        写文本(os.path.join(区, "ok.txt"), "0\n" if 首次 else "1\n")
        基.跑git(区, "add", "-A")
        基.跑git(区, "commit", "-q", "-m", "做", *([] if 首次 else ["--amend"]))
        基.跑git(区, "push", "-q", "--force", "origin", "甲-001")
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "已测", "--工位", "甲").returncode, 0)

    def 合(self):
        return self.跑(self.乙机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")

    def test_本机没有自己的改动就跟上新版(self):
        self.甲机交卡("旧版\n")
        self.assertEqual(self.合().returncode, 7)
        self.甲机交卡("新版\n", 首次=False)
        基.跑git(self.乙机, "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/板代码远端/*")  # 中间合过别的卡，已经取过一次
        r = self.合()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(基.跑git(self.代码远端, "show", "main:新.txt"), "新版")

    def test_本机分支有没推上去的改动就停下说清楚_卡和主线不动(self):
        self.甲机交卡("旧版\n")
        self.assertEqual(self.合().returncode, 7)
        区 = os.path.join(self.总, "乙区")
        基.跑git(self.乙机, "worktree", "add", 区, "甲-001")
        写文本(os.path.join(区, "乙机的.txt"), "x\n")
        基.跑git(区, "add", "-A")
        基.跑git(区, "commit", "-q", "-m", "乙机自己的改动")
        本机 = 基.跑git(区, "rev-parse", "HEAD")
        self.甲机交卡("新版\n", 首次=False)
        旧 = 基.跑git(self.代码远端, "rev-parse", "main")
        r = self.合()
        self.assertEqual(r.returncode, 19, r.输出)
        self.assertIn("甲-001", r.输出)
        self.assertEqual(基.跑git(self.代码远端, "rev-parse", "main"), 旧)
        self.assertEqual(基.跑git(self.乙机, "rev-parse", "refs/heads/甲-001"), 本机)
        self.assertEqual(self.卡头(self.乙机, "001")["状态"], "待合并")

    def test_那条分支的文件夹还开着_合新版也不挪它_免得再提交时冲掉新版(self):
        self.甲机交卡("旧版\n")
        self.assertEqual(self.合().returncode, 7)
        区 = os.path.join(self.总, "乙区")
        基.跑git(self.乙机, "worktree", "add", 区, "甲-001")
        原 = 基.跑git(区, "rev-parse", "HEAD")
        self.甲机交卡("新版\n", 首次=False)
        r = self.合()
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(基.跑git(self.代码远端, "show", "main:新.txt"), "新版")
        self.assertEqual(基.跑git(区, "rev-parse", "HEAD"), 原)
        self.assertEqual(基.跑git(区, "status", "--porcelain"), "")

    def test_旧版是自己从远端取下来的_也认得出来_跟上新版(self):
        self.甲机交卡("旧版\n")
        基.跑git(self.乙机, "fetch", "-q", "origin")
        基.跑git(self.乙机, "branch", "-q", "--no-track", "甲-001", "origin/甲-001")
        区 = os.path.join(self.总, "甲区")
        写文本(os.path.join(区, "新.txt"), "新版\n")
        写文本(os.path.join(区, "ok.txt"), "1\n")
        基.跑git(区, "commit", "-q", "--amend", "-am", "改写")
        基.跑git(区, "push", "-q", "--force", "origin", "甲-001")
        r = self.跑(self.乙机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(基.跑git(self.代码远端, "show", "main:新.txt"), "新版")

    def test_推过新版又在本机退回旧版_不猜_停下问人(self):
        self.甲机交卡("旧版\n")
        区 = os.path.join(self.总, "甲区")
        写文本(os.path.join(区, "ok.txt"), "1\n")
        基.跑git(区, "commit", "-q", "-am", "第二版")
        基.跑git(区, "push", "-q", "origin", "甲-001")
        基.跑git(区, "reset", "-q", "--hard", "HEAD~1")
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 19, r.输出)
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待合并")

    def test_改写的是本机自己_还没推上去_照旧合本机这份(self):
        self.甲机交卡("旧版\n")
        区 = os.path.join(self.总, "甲区")
        self.assertEqual(self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口").returncode, 7)
        self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
        写文本(os.path.join(区, "新.txt"), "新版\n")
        写文本(os.path.join(区, "ok.txt"), "1\n")
        基.跑git(区, "add", "-A")
        基.跑git(区, "commit", "-q", "--amend", "-m", "改写了，忘了推")
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "已测", "--工位", "甲").returncode, 0)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(基.跑git(self.代码远端, "show", "main:新.txt"), "新版")


class 占着锁的还活着就不抢(板测试基类):
    def test_占得比过期时间久_别的进程也要等它放手(self):
        记 = os.path.join(self.外层, "记.txt")
        共 = ("import importlib.util, os, time\n"
             "s = importlib.util.spec_from_file_location('board_module', %r); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
             "def 写(x):\n    open(%r, 'a', encoding='utf-8').write(x + '\\n')\n" % (脚本, 记))
        锁 = os.path.join(self.外层, "一把.锁")
        占 = subprocess.Popen([sys.executable, "-c", 共 + "with m.锁(%r, 过期秒=1):\n    写('甲拿到'); time.sleep(4); 写('甲放手')\n" % 锁])
        try:
            截止 = time.time() + 20
            while not os.path.exists(记) and time.time() < 截止:
                time.sleep(0.05)
            subprocess.run([sys.executable, "-c", 共 + "with m.锁(%r, 过期秒=1):\n    写('乙拿到')\n" % 锁], check=True,
                           env=dict(os.environ, BOARD_LOCK_WAIT="30"), timeout=60)
        finally:
            占.wait(timeout=60)
        with open(记, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["甲拿到", "甲放手", "乙拿到"])


class 测试留了后台程序(合并基类):
    def test_测试命令自己已经结束就按它的结果算_不等后台的(self):
        self.开分支("甲-001", "feature.txt", "x\n")
        self.写("留后台.py", "import subprocess, sys\n"
                           "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'])\n"
                           "open(%r, 'a').write(str(p.pid) + '\\n')\nprint('测试全过')\n" % os.path.join(self.外层, "后台号.txt"))
        self.git("add", "留后台.py")
        self.git("commit", "-q", "-m", "测试会留一个后台程序")
        self.改配置(测试命令='"%s" 留后台.py' % sys.executable, 测试超时秒=12)
        编号 = self.交一张卡()
        起 = time.time()
        r = self.跑("合并", 编号, "--分支", "甲-001")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertLess(time.time() - 起, 12)
        self.assertEqual(self.头(编号)["状态"], "完成")
        if os.name == "posix":  # 临时工作区马上要删，留着的后台程序一起收掉
            time.sleep(0.3)
            for 号 in open(os.path.join(self.外层, "后台号.txt")).read().split():
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(号), 0)


if __name__ == "__main__":
    unittest.main()
