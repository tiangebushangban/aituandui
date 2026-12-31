# -*- coding: utf-8 -*-
"""两段提示词要对得上：验收窗口要核对的，工位提示词和建卡出来的卡里都得有对应的要求。
（12-17 在 Mac 上真跑一轮撞出的：验收要核对「回退办法」，工位提示词、建卡都没说，三张卡各被退回一次。）"""
import os
import re
import shutil
import sys
import unittest

from test_板 import 板测试基类, 读文本, 脚本

sys.path.insert(0, os.path.dirname(脚本))
import 板  # noqa: E402  进程内直接调函数用

工具包目录 = os.path.dirname(脚本)
提示词目录 = os.path.join(工具包目录, "提示词")
卡模板 = os.path.join(os.path.dirname(工具包目录), "01-任务板", "任务卡模板.md")

# 验收提示词里「要核对」的几样 → 工位那边必须有的字。以后验收多核对一样，在这里加一行。
对应 = {"回退办法": "回退办法"}


class 提示词对齐(板测试基类):
    def 验收要核对的(self):
        return 读文本(os.path.join(提示词目录, "验收窗口.md"))

    def test_验收要核对的每一样_工位提示词里都有要求(self):
        验收, 工位 = self.验收要核对的(), 读文本(os.path.join(提示词目录, "工位循环.md"))
        for 项, 关键字 in 对应.items():
            self.assertTrue(项 in 验收, "验收提示词里已经没有「%s」，这条对应关系该删" % 项)
            self.assertTrue(关键字 in 工位, "验收窗口要核对「%s」，工位提示词里没有要求" % 项)

    def test_回退办法在工位交卡之前就要写_不是交完才补(self):
        工位 = 读文本(os.path.join(提示词目录, "工位循环.md"))
        行 = [x for x in 工位.splitlines() if "回退办法" in x]
        self.assertTrue(行)
        第几 = lambda 关键: next(i for i, x in enumerate(工位.splitlines()) if 关键 in x)
        self.assertLess(第几("回退办法"), 第几("交卡：板 交卡"))

    def test_建出来的卡里留着回退办法这一栏(self):
        self.初始化()
        编号 = self.建("功能")
        self.assertTrue("回退办法" in self.读(编号), "建出来的卡里没有回退办法这一栏")

    @unittest.skipUnless(os.path.exists(卡模板), "只在完整仓库里测（装进读者项目的工具包没有 01-任务板）")
    def test_任务卡模板里也留着回退办法这一栏(self):
        self.assertTrue("回退办法" in 读文本(卡模板), "任务卡模板里没有回退办法这一栏")


class 领卡路径和提示词一致(板测试基类):
    """领卡打印的 git worktree add 路径，要和提示词里收工删除用的工作区路径是同一个（12-19 复现：一个落在 ../工位一-001，一个在 项目-工作区/ 下）。"""

    def setUp(self):
        super().setUp()
        shutil.copytree(提示词目录, os.path.join(self.根, "工具包", "提示词"))

    def 领卡路径(self):
        self.初始化()
        self.建("功能")
        r = self.跑("领卡", "--工位", "工位一")
        self.assertEqual(r.returncode, 0, r.输出)
        m = re.search(r'worktree add "([^"]+)" ', r.输出)
        self.assertTrue(m, r.输出)
        return m.group(1)

    def 提示词里的路径(self):
        r = self.跑("提示词", "--不复制", "工位一")
        self.assertEqual(r.returncode, 0, r.输出)
        行 = [x for x in r.输出.splitlines() if "worktree remove" in x]
        self.assertEqual(len(行), 1, r.输出)
        路径 = 行[0].split("worktree remove", 1)[1].strip().replace("'", "").replace('"', "")
        return 路径.replace("〈卡号〉", "001")

    def 对得上(self):
        领, 提 = self.领卡路径(), self.提示词里的路径()
        self.assertTrue(os.path.isabs(领), 领)
        self.assertEqual(os.path.normpath(领), os.path.normpath(提))
        return 领

    def test_默认配置_领卡路径等于提示词里的工作区路径(self):
        路径 = self.对得上()
        self.assertEqual(os.path.normpath(路径), os.path.normpath(os.path.join(self.外层, "项目-工作区", "工位一-001")))

    def test_配了工作区根目录_也一致(self):
        self.初始化()
        自定 = os.path.join(self.外层, "大盘", "ws")
        self.改配置(工作区根目录=自定)
        self.assertEqual(os.path.normpath(self.对得上()), os.path.normpath(os.path.join(自定, "工位一-001")))

    def test_路径带空格和中文_也一致(self):
        self.初始化()
        自定 = os.path.join(self.外层, "我 的 工作区", "中文 目录")
        self.改配置(工作区根目录=自定)
        self.assertEqual(os.path.normpath(self.对得上()), os.path.normpath(os.path.join(自定, "工位一-001")))

    def test_AI命令里的add_dir写相对路径_指的还是同一个工作区(self):
        # --add-dir 会写进配置，配置提交后几台电脑共用，所以写相对路径；换算到项目文件夹，要和领卡、提示词是同一个文件夹
        for 自定 in ("", "../别处-ws"):
            配 = {"工作区根目录": 自定}
            命令 = 板.AI白名单命令("{python} -m unittest", self.根, 配)
            相对 = 命令[命令.index("--add-dir") + 1]
            self.assertFalse(os.path.isabs(相对), 相对)
            self.assertEqual(os.path.normpath(os.path.join(self.根, 相对)), os.path.normpath(板.工作区根(self.根, 配)))

    def test_提示词和装进去的说明里不再有换路径的话(self):
        文 = 读文本(os.path.join(提示词目录, "工位循环.md"))
        self.assertNotIn("只把路径换成", 文)


if __name__ == "__main__":
    unittest.main()
