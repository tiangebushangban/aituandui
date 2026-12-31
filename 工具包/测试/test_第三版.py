# -*- coding: utf-8 -*-
"""第三版的测试：用量到顶的调度、换用命令、标准输入喂提示词、看板工位栏。
在「工具包」的上一级目录运行：python3 -m unittest discover -s 工具包/测试 -v
"""
import os
import sys
import time

import test_远端与循环 as 基
from test_板 import 读文本

到顶AI = r'''
import os, subprocess, sys
模式 = os.environ.get("到顶模式", "")
旗 = os.environ.get("旗文件", "")
if 模式 == "会话":
    print("Usage limit reached. Session limit hit, resets 5pm"); sys.exit(1)
if 模式 == "退0带字样":
    print("改好了 weekly limit 解析"); sys.exit(0)
if 模式 == "前面带字样":
    print("weekly limit 只在最前面"); print("\n".join("普通输出行 %d" % i for i in range(80))); sys.exit(1)
if 模式 == "Opus":
    print("Opus limit reached"); sys.exit(1)
if 模式 == "周":
    print("You have hit your Weekly Limit"); sys.exit(1)
if 模式 == "首次会话" and not os.path.exists(旗):
    open(旗, "w").write("x"); print("SESSION LIMIT reached"); sys.exit(1)
码 = subprocess.call([sys.executable, os.environ["假AI路径"], sys.argv[1]])
if 模式 == "首次会话":
    open(os.path.join(os.environ["BOARD_ROOT"], "任务卡", ".停"), "w").write("")
sys.exit(码)
'''


class 到顶基类(基.循环基类):
    def setUp(self):
        super().setUp()
        self.写("到顶AI.py", 到顶AI)
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "到顶AI.py"), "{提示词文件}"]})
        self.环境 = {"假AI路径": os.path.join(self.根, "假AI.py"), "旗文件": os.path.join(self.根, "旗.txt")}

    def 转(self, *参数, 模式="", 时间=None):
        return self.循环(*参数, 时间=时间, 环境额外=dict(self.环境, 到顶模式=模式))


class 用量到顶(到顶基类):
    def test_会话到顶_卡留着不算失败_收回不收_到点接着做(self):
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="会话", 时间="2026-12-12 08:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("在做", "甲"))
        self.assertTrue(self.头(编号)["到顶等到"].startswith("2026-12-12 13:00 "), self.头(编号))  # 默认歇 300 分钟
        self.assertNotIn("没交卡", self.读(编号))
        self.跑("收回", 时间="2026-12-12 11:00")  # 已经超过无进展小时数，但卡头写着还在歇
        self.assertEqual(self.头(编号)["状态"], "在做")
        r = self.转("--工位", "甲", "--一次", 模式="", 时间="2026-12-12 11:00")  # 没到点：不该调 AI
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "在做")
        r = self.转("--工位", "甲", "--一次", 模式="", 时间="2026-12-12 13:30")  # 到点：接着做同一张卡并交卡
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")

    def test_会话到顶_真等到点再接着做(self):
        self.改配置(**{"到顶歇多久分钟": 0.03, "等待分钟数": 0.01})
        编号 = self.建("A")
        开始 = time.time()
        r = self.转("--工位", "甲", 模式="首次会话")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertGreaterEqual(time.time() - 开始, 1.5)
        self.assertEqual(self.头(编号)["状态"], "待合并")

    def test_周到顶_卡退回待做_别的工位能领(self):
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="周")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("待做", ""))
        self.assertIn("周", self.读(编号))
        r = self.跑("领卡", "--工位", "乙")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["负责"], "乙")

    def test_到顶换用_同一轮由换用命令交卡(self):
        self.改配置(**{"到顶换用": [[sys.executable, os.path.join(self.根, "假AI.py"), "{提示词文件}"]]})
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="会话")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")
        self.assertEqual(self.头(编号).get("到顶等到", ""), "")  # 没歇，卡头里没有有值的到顶等到

    def test_退出码0带到顶字样不算到顶_按没交卡算失败(self):
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="退0带字样")
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertEqual((self.头(编号)["状态"], self.头(编号)["负责"]), ("在做", "甲"))
        self.assertEqual(self.头(编号).get("到顶等到", ""), "")
        self.assertIn("没交卡", self.读(编号))

    def test_非0退出但字样只在最前面的输出里不算到顶(self):
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="前面带字样")
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertEqual(self.头(编号).get("到顶等到", ""), "")
        self.assertEqual(self.头(编号)["负责"], "甲")
        self.assertIn("没交卡", self.读(编号))

    def test_Opus字样按会话到顶处理_不算失败(self):
        编号 = self.建("A")
        r = self.转("--工位", "甲", "--一次", 模式="Opus", 时间="2026-12-12 08:00")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertTrue(self.头(编号)["到顶等到"].startswith("2026-12-12 13:00 "))
        self.assertNotIn("没交卡", self.读(编号))

    def test_验收AI退出码0带字样照常放行合并(self):
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "到顶AI.py"), "{提示词文件}"]})
        编号 = self.建("A")
        self.assertEqual(self.转("--工位", "甲", "--一次").returncode, 0)
        r = self.转("--验收", "--工位", "验收窗口", "--一次", 模式="退0带字样")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "完成")

    def test_验收AI非0退出但字样只在最前面_照常当驳回(self):
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "到顶AI.py"), "{提示词文件}"]})
        编号 = self.建("A")
        self.assertEqual(self.转("--工位", "甲", "--一次").returncode, 0)
        r = self.转("--验收", "--工位", "验收窗口", "--一次", 模式="前面带字样")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待做")

    def test_到顶等到写成很远的将来_收回照收_检查点名(self):
        编号 = self.建("A")
        self.跑("领卡", "--工位", "甲", 时间="2026-12-12 08:00")
        文 = self.读(编号).replace("状态: 在做", "状态: 在做\n到顶等到: 2062-01-01 10:00 +08:00", 1)
        写 = open(self.卡(编号), "w", encoding="utf-8")
        写.write(文)
        写.close()
        r = self.跑("检查", 时间="2026-12-12 12:00")
        self.assertEqual(r.returncode, 1, r.输出)
        self.assertIn("到顶等到", r.输出)
        self.assertIn("卡 %s" % 编号, r.输出)
        self.跑("收回", 时间="2026-12-12 12:00")
        self.assertEqual(self.头(编号)["状态"], "待做")

    def test_看板对歇着的卡不标无进展_写歇到某时(self):
        编号 = self.建("A")
        self.转("--工位", "甲", "--一次", 模式="会话", 时间="2026-12-12 08:00")
        self.跑("看板", 时间="2026-12-12 11:00")  # 已经超过无进展小时数，但还在歇
        md = 读文本(os.path.join(self.根, "看板.md"))
        行 = [x for x in md.splitlines() if x.startswith("- %s " % 编号)]
        self.assertEqual(len(行), 1, md)
        self.assertNotIn("无进展", 行[0])
        self.assertIn("歇到 2026-12-12 13:00", 行[0])

    def test_验收AI到顶不当成驳回_卡留在待合并(self):
        self.改配置(**{"验收 AI 命令": [sys.executable, os.path.join(self.根, "到顶AI.py"), "{提示词文件}"]})
        编号 = self.建("A")
        self.assertEqual(self.转("--工位", "甲", "--一次").returncode, 0)
        r = self.转("--验收", "--工位", "验收窗口", "--一次", 模式="会话")
        self.assertEqual(r.returncode, 0, r.输出)
        self.assertEqual(self.头(编号)["状态"], "待合并")


class 标准输入喂提示词(基.循环基类):
    def test_AI命令里没有占位符时_提示词从标准输入来(self):
        拷贝 = os.path.join(self.根, "stdin.txt")
        self.写("读标准输入AI.py", "import sys\nopen(sys.argv[1], 'w', encoding='utf-8').write(sys.stdin.read())\n")
        self.改配置(**{"AI 命令": [sys.executable, os.path.join(self.根, "读标准输入AI.py"), 拷贝]})
        self.建("A")
        self.循环("--工位", "甲", "--一次")
        文 = 读文本(拷贝)
        self.assertIn("被循环调用时", 文)
        self.assertIn("编号: 001", 文)
        self.assertIn("worktree add", 文)


class 看板工位栏(到顶基类):
    def test_看板显示每个工位在干哪张_歇到几点_停了没有(self):
        编号 = self.建("A")
        self.转("--工位", "甲", "--一次", 模式="会话", 时间="2026-12-12 08:00")
        写 = os.path.join(self.卡目录, ".停")
        open(写, "w").close()
        self.assertEqual(self.转("--工位", "乙").returncode, 0)  # 有 .停：登记一下就停
        r = self.跑("看板", 时间="2026-12-12 09:00")
        self.assertEqual(r.returncode, 0, r.输出)
        for 文件 in ("看板.md", "看板.html"):
            文 = 读文本(os.path.join(self.根, 文件))
            self.assertIn("工位", 文)
            self.assertIn("甲", 文)
            self.assertIn("歇到 2026-12-12 13:00", 文)
            self.assertIn(编号, 文)
            self.assertIn("乙", 文)
            self.assertIn("已停", 文)
