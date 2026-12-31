# -*- coding: utf-8 -*-
"""第二版返修的测试：板远端不丢本机内容、合并重跑补记、跨时区、验收循环不连挑坏卡、清后台进程等。
在「工具包」的上一级目录运行：python3 -m unittest discover -s 工具包/测试 -v
"""
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

import test_远端与循环 as 基
from test_板 import 板测试基类, 读文本, 写文本, 最晚, 脚本

跑git = 基.跑git
工具包目录 = 基.工具包目录


class 板远端不丢本机内容(基.多机基类):
    def 卡路径(self, 机, 名="001.md"):
        return os.path.join(机, "任务卡", 名)

    def test_手改卡后跑检查改动还在_并随下一次改板推走(self):
        self.建(self.甲机, "A")
        self.assertEqual(self.跑(self.乙机, "看板").returncode, 0)
        self.建(self.乙机, "B")  # 远端往前走了
        写文本(self.卡路径(self.甲机), 读文本(self.卡路径(self.甲机)) + "\n手改的一行\n")
        self.assertEqual(self.跑(self.甲机, "检查").returncode, 0)
        self.assertIn("手改的一行", 读文本(self.卡路径(self.甲机)))
        self.assertIn("002.md", os.listdir(os.path.join(self.甲机, "任务卡")))  # 也拿到了远端的新卡
        self.assertIn("本机手改", 跑git(os.path.join(self.甲机, "任务卡"), "log", "--format=%s"))
        self.建(self.甲机, "C")
        self.跑(self.乙机, "看板")
        self.assertIn("手改的一行", 读文本(self.卡路径(self.乙机)))

    def test_写命令被拒时手建的卡和附件不被删(self):
        self.建(self.甲机, "A")
        写文本(self.卡路径(self.甲机, "099.md"), "---\n编号: 099\n标题: 手建的\n状态: 待做\n---\n正文\n")
        写文本(self.卡路径(self.甲机, "附件.txt"), "附件内容\n")
        r = self.跑(self.甲机, "进展", "001", "不是我的卡", "--工位", "甲")
        self.assertEqual(r.returncode, 9, r.输出)
        self.assertEqual(读文本(self.卡路径(self.甲机, "附件.txt")), "附件内容\n")
        self.assertIn("手建的", 读文本(self.卡路径(self.甲机, "099.md")))

    def test_第二台带着旧卡初始化_远端也有卡就拒绝_什么都不动(self):
        丙机 = os.path.join(self.总, "丙机")
        os.makedirs(os.path.join(丙机, "工具包"))
        shutil.copy(脚本, os.path.join(丙机, "工具包", "板.py"))
        写文本(os.path.join(丙机, "工具包", "配置.json"), json.dumps({"测试命令": "echo ok"}))
        self.assertEqual(self.跑(丙机, "初始化").returncode, 0)
        self.建(丙机, "丙机自己的旧卡")
        self.建(self.甲机, "远端上的同号卡")
        写文本(os.path.join(丙机, "工具包", "配置.json"), json.dumps({"测试命令": "echo ok", "板远端": self.板远端}))
        r = self.跑(丙机, "初始化")
        self.assertEqual(r.returncode, 15, r.输出)
        self.assertIn("挪开", r.输出)
        self.assertIn("丙机自己的旧卡", 读文本(self.卡路径(丙机)))
        self.assertFalse(os.path.isdir(os.path.join(丙机, "任务卡", ".git")))

    def test_远端是空的就把本机的卡推上去(self):
        新远端 = os.path.join(self.总, "空.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", 新远端], check=True)
        丙机 = os.path.join(self.总, "丙机")
        os.makedirs(os.path.join(丙机, "工具包"))
        shutil.copy(脚本, os.path.join(丙机, "工具包", "板.py"))
        写文本(os.path.join(丙机, "工具包", "配置.json"), json.dumps({"测试命令": "echo ok"}))
        self.跑(丙机, "初始化")
        self.建(丙机, "本机已有的卡")
        写文本(os.path.join(丙机, "工具包", "配置.json"), json.dumps({"测试命令": "echo ok", "板远端": 新远端}))
        self.assertEqual(self.跑(丙机, "初始化").returncode, 0)
        self.assertIn("001.md", 跑git(新远端, "ls-tree", "--name-only", "main"))
        self.assertIn("本机已有的卡", 读文本(self.卡路径(丙机)))

    def test_相邻行冲突时本机手改备份_采用远端版本_命令照常成功并通知(self):
        通知文件 = os.path.join(self.总, "通知.txt")
        写文本(os.path.join(self.总, "通知.py"), "import sys\nopen(sys.argv[1], 'a', encoding='utf-8').write(sys.argv[2] + '\\n')\n")
        配 = json.loads(读文本(os.path.join(self.甲机, "工具包", "配置.json")))
        配["通知命令"] = [sys.executable, os.path.join(self.总, "通知.py"), 通知文件, "{消息}"]
        写文本(os.path.join(self.甲机, "工具包", "配置.json"), json.dumps(配, ensure_ascii=False))
        self.建(self.甲机, "A")
        self.跑(self.乙机, "看板")
        旧 = 读文本(self.卡路径(self.甲机))
        写文本(self.卡路径(self.甲机), 旧.replace("状态: 待做", "状态: 卡住"))  # 手改
        self.assertEqual(self.跑(self.乙机, "领卡", "--工位", "乙").returncode, 0)  # 同一行远端也改了
        r = self.跑(self.甲机, "建卡", "B", "--验收", "通过", "--最晚", 最晚, "--原话", "x")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("冲突备份", r.输出)
        备份们 = []
        for 根, _, 文件们 in os.walk(os.path.join(self.甲机, "任务卡", ".冲突备份")):
            备份们 += [os.path.join(根, f) for f in 文件们]
        self.assertEqual([os.path.basename(x) for x in 备份们], ["001.md"])
        self.assertIn("状态: 卡住", 读文本(备份们[0]))
        self.assertIn("状态: 在做", 读文本(self.卡路径(self.甲机)))  # 冲突的文件用了远端的版本
        self.assertTrue(os.path.exists(self.卡路径(self.甲机, "002.md")))
        self.assertIn("冲突", 读文本(通知文件))
        self.assertFalse(os.path.exists(os.path.join(self.甲机, "任务卡", ".git", "rebase-merge")))
        r = self.跑(self.甲机, "检查")  # 备份目录不当成卡读
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertIn("2 张卡", r.输出)

    def test_冲突的附件文件名是中文_备份里有它且是手改版(self):
        写文本(self.卡路径(self.甲机, "附件说明.txt"), "第一行\n第二行\n第三行\n")
        self.建(self.甲机, "A")
        self.跑(self.乙机, "看板")
        写文本(self.卡路径(self.甲机, "附件说明.txt"), "第一行\n甲的手改\n第三行\n")
        写文本(self.卡路径(self.乙机, "附件说明.txt"), "第一行\n乙的改动\n第三行\n")
        self.assertEqual(self.建(self.乙机, "B").returncode, 0)  # 乙机把它的改动推上去
        r = self.跑(self.甲机, "看板")
        self.assertEqual(r.returncode, 0, r.输出)
        备份 = [os.path.join(根, f) for 根, _, 文件们 in os.walk(os.path.join(self.甲机, "任务卡", ".冲突备份")) for f in 文件们]
        self.assertEqual([os.path.basename(x) for x in 备份], ["附件说明.txt"], r.输出)
        self.assertIn("甲的手改", 读文本(备份[0]))
        self.assertIn("乙的改动", 读文本(self.卡路径(self.甲机, "附件说明.txt")))

    def test_写板被远端拒收且不是因为远端前进了_照抄原话_不重试(self):
        计数 = os.path.join(self.总, "钩子次数.txt")
        路径 = os.path.join(self.板远端, "hooks", "pre-receive")
        写文本(路径, '#!/bin/sh\necho x >> "%s"\nwhile read old new ref; do\n  git log -1 --format=%%s "$new" | grep -q "^建卡" && { echo 本站规定不收建卡 >&2; exit 1; }\ndone\nexit 0\n' % 计数)
        os.chmod(路径, 0o755)
        r = self.跑(self.甲机, "建卡", "A", "--验收", "通过", "--最晚", 最晚, "--原话", "x")
        self.assertEqual(r.returncode, 15, r.输出)
        self.assertIn("本站规定不收建卡", r.输出)
        self.assertNotIn("同时改的人太多", r.输出)
        self.assertEqual(len(读文本(计数).split()), 1)
        self.assertFalse(os.path.exists(self.卡路径(self.甲机)))


class 合并重跑补记(基.多机基类):
    def 交卡(self, 提交=True):
        self.建(self.甲机, "跨机的卡")
        self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
        工作区 = os.path.join(self.总, "甲-001")
        if 提交:
            跑git(self.甲机, "worktree", "add", 工作区, "-b", "甲-001", "main")
            写文本(os.path.join(工作区, "新.txt"), "新\n")
            跑git(工作区, "add", "-A")
            跑git(工作区, "commit", "-q", "-m", "甲的活")
        else:
            跑git(self.甲机, "branch", "甲-001", "main")
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "已测", "--工位", "甲").returncode, 0)

    def 装钩子(self):
        路径 = os.path.join(self.板远端, "hooks", "pre-receive")
        写文本(路径, '#!/bin/sh\nwhile read old new ref; do\n  git log -1 --format=%s "$new" | grep -q "^合并" && { echo 拒收 >&2; exit 1; }\ndone\nexit 0\n')
        os.chmod(路径, 0o755)
        return 路径

    @unittest.skipUnless(os.name == "posix", "钩子脚本只在 POSIX 上跑")
    def test_代码已进主线但写板失败_重跑认出来并补记完成(self):
        self.交卡()
        钩子 = self.装钩子()
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 15, r.输出)
        self.assertIn("新.txt", 跑git(self.甲机, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "main"))
        os.remove(钩子)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        头 = self.卡头(self.甲机, "001")
        self.assertEqual(头["状态"], "完成")
        self.assertIn("补记", 头["证据"])

    @unittest.skipUnless(os.name == "posix", "命令里用到 POSIX 的 git 路径写法")
    def test_完成的卡改回待做_没有新提交就交卡_不补记得7(self):
        self.交卡()
        self.assertEqual(self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口").returncode, 0)
        self.assertEqual(self.跑(self.甲机, "改状态", "001", "待做", "--说明", "重做", "--清负责", "--工位", "验收窗口").returncode, 0)
        self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "没改动", "--工位", "甲").returncode, 0)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待做")

    def test_挪走任务卡重新开板_新的001被同名工位领走交卡_不补记得7(self):
        self.交卡()
        self.assertEqual(self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口").returncode, 0)
        配 = json.loads(读文本(os.path.join(self.甲机, "工具包", "配置.json")))
        配["板远端"] = ""
        写文本(os.path.join(self.甲机, "工具包", "配置.json"), json.dumps(配, ensure_ascii=False))
        shutil.move(os.path.join(self.甲机, "任务卡"), os.path.join(self.总, "旧任务卡"))
        self.assertEqual(self.跑(self.甲机, "初始化").returncode, 0)
        self.建(self.甲机, "新板上的卡")
        self.assertEqual(self.跑(self.甲机, "领卡", "--工位", "甲").returncode, 0)
        self.assertEqual(self.跑(self.甲机, "交卡", "001", "--证据", "没改动", "--工位", "甲").returncode, 0)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待做")

    def test_有人在主线上手工合并照抄说明_不补记_照常走合并得7(self):
        self.交卡()
        跑git(self.甲机, "merge", "--no-ff", "-q", "-m", "合并卡 001：跨机的卡", "甲-001")
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待做")

    @unittest.skipUnless(os.name == "posix", "钩子脚本只在 POSIX 上跑")
    def test_交卡后分支又提交了一次_合并写板失败_重跑照样补记完成(self):
        self.交卡()
        工作区 = os.path.join(self.总, "甲-001")
        写文本(os.path.join(工作区, "后来加的.txt"), "后来\n")
        跑git(工作区, "add", "-A")
        跑git(工作区, "commit", "-q", "-m", "交卡之后又改了一次")
        钩子 = self.装钩子()
        self.assertEqual(self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口").returncode, 15)
        os.remove(钩子)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        头 = self.卡头(self.甲机, "001")
        self.assertEqual(头["状态"], "完成")
        self.assertIn("补记", 头["证据"])

    @unittest.skipUnless(os.name == "posix", "钩子脚本只在 POSIX 上跑")
    def test_写板失败后分支又有新提交_重跑照常合并_不补记(self):
        self.交卡()
        钩子 = self.装钩子()
        self.assertEqual(self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口").returncode, 15)
        工作区 = os.path.join(self.总, "甲-001")
        写文本(os.path.join(工作区, "合并后又加的.txt"), "又\n")
        跑git(工作区, "add", "-A")
        跑git(工作区, "commit", "-q", "-m", "合并之后又提交")
        os.remove(钩子)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("补记", self.卡头(self.甲机, "001")["证据"])
        self.assertIn("合并后又加的.txt", 跑git(self.甲机, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "main"))

    def test_从来没有新提交的空分支照旧得7(self):
        self.交卡(提交=False)
        r = self.跑(self.甲机, "合并", "001", "--分支", "甲-001", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 7, r.输出)
        self.assertEqual(self.卡头(self.甲机, "001")["状态"], "待做")


class 跨时区(板测试基类):
    def setUp(self):
        super().setUp()
        self.初始化()

    def test_西八区领的卡东八区收回不误收_过了两小时才收(self):
        编号 = self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 20:10 -08:00")
        self.跑("收回", 时间="2026-12-13 12:20 +08:00")  # 同一个时刻的十分钟后
        self.assertEqual(self.头(编号)["状态"], "在做")
        self.跑("收回", 时间="2026-12-13 14:30 +08:00")  # 两小时二十分钟后
        self.assertEqual(self.头(编号)["状态"], "待做")

    def test_程序写的时间带偏移(self):
        编号 = self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 20:10 +08:00")
        文 = self.读(编号)
        self.assertRegex(文, r"- 2026-12-12 20:10 \+08:00 甲：领卡")
        self.assertRegex(self.头(编号)["开工"], r"^2026-12-12 20:10 \+08:00$")

    def test_旧格式没带偏移的卡照样能读(self):
        编号 = self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        文 = re.sub(r"2026-12-12 08:00 \+?\-?[0-9][0-9]:[0-9][0-9]", "2026-12-12 08:00", self.读(编号))
        self.assertNotRegex(文, r"08:00 [+-][0-9][0-9]:[0-9][0-9]")
        写文本(self.卡(编号), 文)
        self.跑("收回", 时间="2026-12-12 09:30")
        self.assertEqual(self.头(编号)["状态"], "在做")
        self.跑("收回", 时间="2026-12-12 10:30")
        self.assertEqual(self.头(编号)["状态"], "待做")
        self.assertEqual(self.跑("看板", 时间="2026-12-12 12:00").returncode, 0)


class 测试场地隔离(板测试基类):
    def test_工作区命令里的上一级是本测试自己的文件夹_不是共用的临时目录(self):
        self.assertNotEqual(os.path.realpath(os.path.dirname(self.根)), os.path.realpath(tempfile.gettempdir()))
        self.assertEqual(os.listdir(os.path.dirname(self.根)), [os.path.basename(self.根)])


class 初始化提示(板测试基类):
    def test_测试命令已填就不提示改(self):
        self.改配置(测试命令="echo 我的测试")
        r = self.跑("初始化")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertNotIn("改成你自己的", r.输出)

    def test_测试命令还是默认值才提示改(self):
        r = self.跑("初始化")
        self.assertIn("改成你自己的", r.输出)


class 提示词文字(unittest.TestCase):
    def test_验收窗口提示词_退出码和跨电脑取分支(self):
        文 = 读文本(os.path.join(工具包目录, "提示词", "验收窗口.md"))
        行15 = [x for x in 文.splitlines() if x.strip().startswith("- 15：")]
        行6 = [x for x in 文.splitlines() if x.strip().startswith("- 6：")]
        self.assertEqual(len(行15), 1)
        self.assertNotIn("推主分支", 行15[0])
        self.assertIn("推主分支", 行6[0])
        self.assertIn("fetch", 文)
        self.assertIn("FETCH_HEAD", 文)


class 验收循环不连挑坏卡(基.循环基类):
    def test_找不到分支的卡退回待做_好卡接着被合(self):
        坏 = self.建("坏卡")
        self.assertEqual(self.跑("领卡", "--工位", "乙").returncode, 0)
        self.assertEqual(self.跑("交卡", 坏, "--分支", "没推的分支", "--证据", "x", "--工位", "乙").returncode, 0)
        好 = self.建("好卡")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(self.头(坏)["状态"], "待做", r.输出)
        self.assertEqual(self.头(坏)["负责"], "乙")
        self.assertIn("没推的分支", self.读(坏))
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(好)["状态"], "完成")

    def test_验收循环失败一轮先等等待分钟数(self):
        self.改配置(**{"验收 AI 命令": ["不存在的命令-xyz", "{提示词文件}"], "等待分钟数": 0.03, "连续失败上限": 2})
        self.建("功能")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        开始 = time.time()
        r = self.循环("--验收", "--工位", "验收窗口")
        self.assertEqual(r.returncode, 17, r.输出)
        self.assertGreaterEqual(time.time() - 开始, 1.5)


class 工位循环失败先等(基.循环基类):
    def test_失败一轮先等等待分钟数再来(self):
        self.改配置(**{"等待分钟数": 0.03, "连续失败上限": 2})
        self.建("会失败")
        开始 = time.time()
        r = self.循环("--工位", "甲", 环境额外={"假AI模式": "不交卡"})
        self.assertEqual(r.returncode, 17, r.输出)
        self.assertGreaterEqual(time.time() - 开始, 1.5)


class 验收循环遇到死循环的分支测试(基.循环基类):
    def test_分支测试死循环的卡退回待做_后面的好卡照样被合(self):
        self.写("慢.py", "import os, time\nif os.path.exists('done-001.txt'):\n    time.sleep(30)\n")
        self.git("add", "慢.py")
        self.git("commit", "-q", "-m", "慢测试")
        self.改配置(测试命令='"%s" 慢.py' % sys.executable, 测试超时秒=1)
        坏, 好 = self.建("分支测试会死循环"), self.建("好卡")
        self.assertEqual(self.循环("--工位", "甲", "--一次").returncode, 0)
        self.assertEqual(self.循环("--工位", "乙", "--一次").returncode, 0)
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual((self.头(坏)["状态"], self.头(坏)["负责"]), ("待做", "甲"))
        r = self.循环("--验收", "--工位", "验收窗口", "--一次")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(好)["状态"], "完成")


@unittest.skipUnless(os.name == "posix", "信号只在 POSIX 上测")
class 循环被终止时清子进程(基.循环基类):
    def test_收到终止信号_连AI子进程一起清掉_不留进程(self):
        pid文件 = os.path.join(self.根, "ai.pid")
        self.写("睡AI.py", "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(120)\n")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "睡AI.py"), pid文件, "{提示词文件}"]})
        self.建("A")
        命令, 环境 = self.命令行("循环", "--工位", "甲", "--一次")
        循环 = subprocess.Popen(命令, cwd=self.根, env=环境, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: 循环.poll() is None and os.killpg(循环.pid, signal.SIGKILL))
        for _ in range(100):
            if os.path.exists(pid文件) and 读文本(pid文件):
                break
            time.sleep(0.1)
        pid = int(读文本(pid文件))
        self.addCleanup(lambda: os.path.exists("/proc/%d" % pid) and os.kill(pid, signal.SIGKILL))
        os.kill(循环.pid, signal.SIGTERM)
        循环.wait(timeout=20)
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("AI 子进程还活着")


    def _发信号看退出(self, 信号):
        pid文件 = os.path.join(self.根, "ai.pid")
        输出文件 = os.path.join(self.根, "循环输出.txt")
        self.写("睡AI.py", "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(120)\n")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "睡AI.py"), pid文件, "{提示词文件}"]})
        self.建("A")
        命令, 环境 = self.命令行("循环", "--工位", "甲", "--一次")
        with open(输出文件, "wb") as 出:
            循环 = subprocess.Popen(命令, cwd=self.根, env=环境, stdout=出, stderr=subprocess.STDOUT, start_new_session=True)
            self.addCleanup(lambda: 循环.poll() is None and os.killpg(循环.pid, signal.SIGKILL))
            for _ in range(100):
                if os.path.exists(pid文件) and 读文本(pid文件):
                    break
                time.sleep(0.1)
            pid = int(读文本(pid文件))
            self.addCleanup(lambda: os.path.exists("/proc/%d" % pid) and os.kill(pid, signal.SIGKILL))
            os.kill(循环.pid, 信号)
            循环.wait(timeout=20)
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("AI 子进程还活着")
        return 循环.returncode, 读文本(输出文件)

    def test_SIGTERM_退出码143_提示是终止信号_不说Ctrl_C(self):
        码值, 输出 = self._发信号看退出(signal.SIGTERM)
        self.assertEqual(码值, 143, 输出)
        self.assertIn("收到终止信号，循环已停。", 输出)
        self.assertNotIn("Ctrl+C", 输出)

    def test_SIGHUP_退出码129_提示是终端挂断(self):
        码值, 输出 = self._发信号看退出(signal.SIGHUP)
        self.assertEqual(码值, 129, 输出)
        self.assertIn("终端断开", 输出)
        self.assertNotIn("Ctrl+C", 输出)

    def test_SIGINT_仍是Ctrl_C_退出码0(self):
        码值, 输出 = self._发信号看退出(signal.SIGINT)
        self.assertEqual(码值, 0, 输出)
        self.assertIn("收到 Ctrl+C，循环已停。", 输出)


class 清后台进程(基.循环基类):
    @unittest.skipUnless(os.name == "posix", "进程组只在 POSIX 上测")
    def test_AI命令正常退出后留下的后台进程被清掉(self):
        pid文件 = os.path.join(self.根, "后台.pid")
        self.写("后台.py", "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(60)\n")
        self.写("留后台AI.py", "import os, subprocess, sys, time\n"
                           "subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), '后台.py'), sys.argv[2]])\n"
                           "for _ in range(50):\n    time.sleep(0.1)\n    if os.path.exists(sys.argv[2]) and open(sys.argv[2]).read():\n        break\n")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "留后台AI.py"), "{提示词文件}", pid文件]})
        self.建("A")
        开始 = time.time()
        self.循环("--工位", "甲", "--一次")
        self.assertLess(time.time() - 开始, 30, "后台进程握着输出管道，循环被拖住了")
        pid = int(读文本(pid文件))
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("后台进程还活着")


if __name__ == "__main__":
    unittest.main()
