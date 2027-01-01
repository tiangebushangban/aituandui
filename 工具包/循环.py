# -*- coding: utf-8 -*-
"""循环.py：让工位、验收窗口自己一轮一轮转。由 板.py 的「循环」子命令调用，只用标准库。

  python3 工具包/板.py 循环 --工位 甲            工位循环：收回 → 领卡 → 调 AI 命令做这一张 → 看交没交
  python3 工具包/板.py 循环 --验收 --工位 验收窗口  验收循环：取一张待合并的卡 → （验收 AI）→ 合并
加 --一次 只转一轮。停：在任务卡目录里放一个叫 .停 的空文件（做完当前这一轮再停）、Ctrl+C，或连续失败到上限。
AI 命令写在 配置.json：命令列表，其中一项写 {提示词文件}，不经过 shell。
"""
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

import 板
from 板 import 板错误, 码

这里 = os.path.dirname(os.path.abspath(__file__))

def 板命令(根, *参数):
    环境 = dict(os.environ, PYTHONIOENCODING="utf-8", BOARD_ROOT=根)
    r = subprocess.run([sys.executable, os.path.join(这里, "板.py")] + list(参数), env=环境, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.returncode, r.stdout.decode("utf-8", "replace")

def 读提示词(根, 配, 名, 工位):
    """喂给 AI 的提示词：模板里要填的空（板命令、项目文件夹、测试命令……）都已经填好，和 板.py 提示词 打出来的一样。"""
    return 板.提示词填空(根, 配, 名, 工位)

def 命令有效(x):  # 命令列表。有一项写 {提示词文件} 就把提示词写进文件交给它；没有就从标准输入喂
    return isinstance(x, list) and bool(x) and all(isinstance(i, str) for i in x)

def 卡原文(c):
    with open(c.路径, encoding="utf-8-sig") as f:
        return f.read()

def 说(文本):
    print("[%s] %s" % (板.时间串(板.现在()), 文本), flush=True)

def 跑AI(命令, 文本, 超时分钟, 根, 工位):
    """调 AI 命令，最多等 超时分钟，超时连子进程一起杀。命令里有 {提示词文件} 就把提示词写进临时文件，没有就从标准输入喂。
    它的输出（标准输出加错误输出）一边显示一边留一份，用来认「用量到顶」。返回（退出码, 是否超时, 错误说明, 输出）。"""
    用文件 = any("{提示词文件}" in x for x in 命令)
    路径 = ""
    if 用文件:
        句柄, 路径 = tempfile.mkstemp(prefix="板循环-", suffix=".md")
        with os.fdopen(句柄, "w", encoding="utf-8", newline="\n") as f:
            f.write(文本)
    收 = bytearray()
    try:
        环境 = dict(os.environ, BOARD_ROOT=根, BOARD_WORKER=工位)
        额外 = {"start_new_session": True} if os.name == "posix" else {}
        try:
            p = subprocess.Popen([x.replace("{提示词文件}", 路径) for x in 命令], cwd=根, env=环境, stdin=subprocess.DEVNULL if 用文件 else subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **额外)
        except OSError as e:
            return None, False, "AI 命令起不来：%s" % e, ""

        def 读():
            while True:
                块 = os.read(p.stdout.fileno(), 4096)
                if not 块:
                    break
                收.extend(块)
                del 收[:-200000]  # 只留最后 200KB
                sys.stdout.buffer.write(块)
                sys.stdout.buffer.flush()

        def 喂():
            try:
                p.stdin.write(文本.encode("utf-8"))
                p.stdin.close()
            except OSError:
                pass
        线程 = [threading.Thread(target=读, daemon=True)] + ([] if 用文件 else [threading.Thread(target=喂, daemon=True)])
        for t in 线程:
            t.start()
        超时 = False
        try:
            p.wait(timeout=float(超时分钟) * 60)
        except subprocess.TimeoutExpired:
            超时 = True
        except KeyboardInterrupt:
            板.杀树(p)
            raise
        板.杀树(p)  # 超时要杀；正常退出也清：它留在后台的子进程（POSIX 清整个进程组，Windows 用 taskkill /T）
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        线程[0].join(5)
        return p.returncode, 超时, "", bytes(收).decode("utf-8", "replace")
    finally:
        if 路径:
            try:
                os.remove(路径)
            except OSError:
                pass

# ---------- 用量到顶 ----------
def 到顶了(配, 输出, 退出码):
    """只有 AI 命令退出码不是 0、而且「到顶字样」之一出现在输出的最后 50 行里，才算用量到顶（失败时才返回非 0；
    退出码 0 的正常输出里碰巧有这几个字不算）。返回 "周"（命中的字样里有 weekly）、"会话"，不是就返回空。"""
    if 退出码 in (0, None):
        return ""
    小写 = "\n".join(输出.splitlines()[-50:]).lower()
    命中 = [x for x in (配.get("到顶字样") or []) if x and x.lower() in 小写]
    return "周" if any("weekly" in x.lower() for x in 命中) else "会话" if 命中 else ""

def 歇多久秒(配, 型):
    return float(配["周到顶歇多久小时"]) * 3600 if 型 == "周" else float(配["到顶歇多久分钟"]) * 60

def 状态文件(目录, 工位):
    return os.path.join(目录, "工位状态", "%s.json" % re.sub(r'[\\/:*?"<>|\s]', "_", 工位))

def 读工位状态(目录, 工位):
    try:
        with open(状态文件(目录, 工位), encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

def 写工位状态(配, 目录, 工位, 状态, 卡="", 歇到="", 原因=""):
    """把这个工位现在的样子写进 任务卡/工位状态/名字.json（和卡一起跟着板远端走，别的电脑的看板也看得到）。只在内容变了才写。"""
    新 = {"状态": 状态, "卡": 卡, "歇到": 歇到, "原因": 原因}
    if all(读工位状态(目录, 工位).get(k) == v for k, v in 新.items()):
        return

    def 动作():
        路径 = 状态文件(目录, 工位)
        os.makedirs(os.path.dirname(路径), exist_ok=True)
        with open(路径 + ".写", "w", encoding="utf-8", newline="\n") as f:
            json.dump(dict(新, 更新=板.时间串(板.现在())), f, ensure_ascii=False, indent=1)
        板.重试(lambda: os.replace(路径 + ".写", 路径))
    try:
        板.事务(目录, 配, "工位 %s %s" % (工位, 状态), 动作)
    except 板错误 as e:
        说("工位状态没写进板里（不影响干活）：%s" % e.信息.splitlines()[0])

def 歇一歇(根, 配, 目录, 工位, 编号, 型, 原因):
    """用量到顶，所有命令都试过了：会话到顶＝卡留在手上、卡头写「到顶等到」；周到顶＝卡退回待做、清掉负责人，让别的工位接走。返回要歇多少秒。"""
    t = 板.现在()
    秒 = 歇多久秒(配, 型)
    到 = t + dt.timedelta(seconds=秒)

    def 改(c):
        if 型 == "周":
            c.头.update({"状态": "待做", "负责": "", "开工": "", "到顶等到": ""})
            板.加进展(c, 工位, "用量到顶（周）：卡退回待做，让登着别的号的工位接走；这个工位歇到 %s。" % 板.时间串(到), t)
        else:
            c.头["到顶等到"] = 板.时间串(到)
            板.加进展(c, 工位, "用量到顶（会话）：卡留在这个工位手上，歇到 %s 再接着做。" % 板.时间串(到), t)
    板.改卡(目录, 配, 编号, 改, "到顶")
    写工位状态(配, 目录, 工位, "歇", "" if 型 == "周" else 编号, 板.时间串(到), 原因 + "，" + ("周到顶，卡已退回待做" if 型 == "周" else "会话到顶，卡留着"))
    说("用量到顶（%s）：这个工位歇到 %s。%s" % (型, 板.时间串(到), "卡 %s 已退回待做。" % 编号 if 型 == "周" else "卡 %s 留着，到点接着做。" % 编号))
    return 秒

def 选命令(配, c):
    活类 = c.取("活类")
    命令 = (配.get("活类命令") or {}).get(活类) if 活类 else None
    return 命令 or 配.get("AI 命令")

def 工位一轮(根, 配, 目录, 工位):
    歇到 = 板.解析时间(读工位状态(目录, 工位).get("歇到") if 读工位状态(目录, 工位).get("状态") == "歇" else "")
    if 歇到 and 歇到 > 板.现在():  # 还在歇：这一轮什么都不做
        return "歇", (歇到 - 板.现在()).total_seconds()
    板命令(根, "收回")
    码值, 出 = 板命令(根, "领卡", "--工位", 工位)
    仓库 = 板.绝对(根, 配["仓库目录"])
    if 码值 == 0:
        编号 = re.search(r"领到卡 (\d+)", 出).group(1)
        说明 = 出.strip()
    elif 码值 in (码["无卡"], 码["上限"], 码["忙"]):
        说(出.strip().splitlines()[0] if 出.strip() else "没有可领的卡")
        写工位状态(配, 目录, 工位, "等卡")
        return "无卡", 码值
    elif 码值 == 码["已有"]:
        板.同步板(目录, 配)
        我的 = [c for c in 板.全部卡(目录) if c.取("状态") == "在做" and c.取("负责") == 工位]
        if not 我的:
            说("领卡说手上有在做的卡，但板上找不到：" + 出.strip())
            return "败", 1
        编号 = 我的[0].编号
        歇到 = 板.有效歇到(我的[0], 板.现在(), 配)
        if 歇到:  # 卡头写着还在歇（用量到顶）：没到点不动
            写工位状态(配, 目录, 工位, "歇", 编号, 板.时间串(歇到), "会话到顶，卡留着")
            return "歇", (歇到 - 板.现在()).total_seconds()
        if 我的[0].取("到顶等到"):  # 到点了（或写得离谱，不按它算）：清掉，接着做
            板.改卡(目录, 配, 编号, lambda c: c.头.update({"到顶等到": ""}), "到点接着做")
        分支 = 板.卡上分支(我的[0]) or "%s-%s" % (工位, 编号)
        有分支 = 板.跑git(仓库, "rev-parse", "--verify", "-q", "refs/heads/" + 分支, 允许缺git=True)[0] == 0
        说明 = ("这张卡你之前已经领过，接着做；先读它的进展记录，不要从头来。\n工作分支：%s。工作区没有就用下面这条建（已有就直接进去）：\n"
              'git -C "%s" worktree add "%s" %s' % (分支, 仓库, os.path.join(板.工作区根(根, 配), 分支), 分支 if 有分支 else "-b %s %s" % (分支, 配["主分支"])))
    else:
        说("领卡失败（退出码 %d）：%s" % (码值, 出.strip()))
        return "败", 码值
    c = 板.取卡(目录, 编号)
    命令 = 选命令(配, c)
    if not 命令有效(命令):
        说("卡 %s（活类「%s」）没有可用的 AI 命令：到 配置.json 填「AI 命令」或「活类命令」。" % (编号, c.取("活类") or "未填"))
        return "败", 码["无AI"]
    之前 = c.取("最后进展")
    头 = ("## 这一轮（循环填好的）\n\n- 工位名：%s（环境变量 BOARD_WORKER 里也有）\n- 卡号：%s\n- 你被循环调用：只做这一张卡，交卡后就退出，不要再领下一张。\n\n"
        "### 领卡命令的输出（工作区命令在这里）\n\n%s\n" % (工位, 编号, 说明))
    文本 = 读提示词(根, 配, "工位循环", 工位) + "\n\n---\n\n" + 头 + "\n---\n\n## 这张卡的全文\n\n" + 卡原文(c) + "\n\n---\n\n" + 说明 + "\n"
    说("工位 %s 开始做卡 %s：%s" % (工位, 编号, c.取("标题")))
    写工位状态(配, 目录, 工位, "在做", 编号)
    型 = ""
    for 用 in [命令] + [x for x in (配.get("到顶换用") or []) if 命令有效(x)]:  # 主命令到顶了，同一轮按顺序试换用的；都到顶了才歇
        码值, 超时, 错, 输出 = 跑AI(用, 文本, 配["AI 超时分钟"], 根, 工位)
        if 错:
            说(错)
        板.同步板(目录, 配)
        c = 板.取卡(目录, 编号)
        本次 = 到顶了(配, 输出, 码值) if c.取("状态") == "在做" and not 超时 else ""  # 已经交卡的不算到顶
        if not 本次:
            型 = ""
            break
        说("这条 AI 命令用量到顶（%s）。" % 本次)
        型 = "周" if "周" in (型, 本次) else 本次
    if 型:
        return "歇", 歇一歇(根, 配, 目录, 工位, 编号, 型, "卡 %s" % 编号)
    if c.取("状态") != "在做":
        说("卡 %s 现在是「%s」。" % (编号, c.取("状态")))
        return "好", 0
    if 超时 or c.取("最后进展") == 之前:
        原因 = ("AI 命令超过 %s 分钟没结束，已终止" % 配["AI 超时分钟"]) if 超时 else "AI 命令退出但没交卡（退出码 %s）" % 码值
        板命令(根, "进展", 编号, 原因 + "。这一轮算失败，下一轮接着做。", "--工位", 工位)
        说("卡 %s：%s" % (编号, 原因))
        return "败", 1
    说("卡 %s 有新进展，还没交卡，下一轮接着做。" % 编号)
    return "好", 0

def 验收一轮(根, 配, 目录, 工位):
    板.同步板(目录, 配)
    按号 = {c.编号: c for c in 板.全部卡(目录)}
    可 = [c for c in 按号.values() if c.取("状态") == "待合并" and c.取("负责") != 工位 and not 板.被阻塞(c, 按号)]
    if not 可:
        说("没有可验收的待合并的卡。")
        return "无卡", 码["无卡"]
    c = sorted(可, key=lambda x: (板.优先级序(x), int(x.编号)))[0]
    编号 = c.编号
    if c.取("人工放行") == "是":
        码值, 出 = 板命令(根, "改状态", 编号, "等老板", "--说明", "这张卡写了人工放行，验收窗口不合，等老板亲自放行。", "--工位", 工位)
        说("卡 %s 要老板亲自放行，已改成等老板。" % 编号 if 码值 == 0 else "改状态失败：" + 出.strip())
        return ("好", 0) if 码值 == 0 else ("败", 码值)
    分支 = 板.卡上分支(c) or "%s-%s" % (c.取("负责"), 编号)
    命令 = 配.get("验收 AI 命令")
    if 命令:
        if not 命令有效(命令):
            说("「验收 AI 命令」要写成命令列表。")
            return "败", 码["无AI"]
        头 = ("## 这一轮（循环填好的）\n\n- 验收窗口名：%s\n- 卡号：%s，分支：%s\n- 你被循环调用：只看这一张卡。不要自己运行 合并，也不要加 --老板亲自放行；"
            "合并由循环在你以退出码 0 结束之后做。\n- 看过觉得不能合：用 改状态 %s 待做 --说明 写清哪里不行，再以非 0 退出码结束。\n" % (工位, 编号, 分支, 编号))
        说("验收窗口 %s 开始验卡 %s：%s" % (工位, 编号, c.取("标题")))
        码值, 超时, 错, 输出 = 跑AI(命令, 读提示词(根, 配, "验收窗口", 工位) + "\n\n---\n\n" + 头 + "\n---\n\n## 这张卡的全文\n\n" + 卡原文(c) + "\n", 配["AI 超时分钟"], 根, 工位)
        if 超时 or 码值 is None:
            说(错 or "验收 AI 命令超过 %s 分钟没结束，已终止，这张卡先不动。" % 配["AI 超时分钟"])
            return "败", 1
        板.同步板(目录, 配)
        现 = 板.取卡(目录, 编号)
        型 = 到顶了(配, 输出, 码值) if 现.取("状态") == "待合并" else ""
        if 型:  # 验收 AI 用量到顶：不是驳回，卡原样留着，这个窗口歇一歇再来
            秒 = 歇多久秒(配, 型)
            到 = 板.时间串(板.现在() + dt.timedelta(seconds=秒))
            写工位状态(配, 目录, 工位, "歇", 编号, 到, "验收 AI 用量到顶（%s），卡原样留着" % 型)
            说("验收 AI 命令用量到顶（%s）：卡 %s 原样留在待合并，这个窗口歇到 %s。" % (型, 编号, 到))
            return "歇", 秒
        if 现.取("状态") != "待合并":
            状 = 现.取("状态")
            if 状 == "在做":
                说("卡 %s 工位还在改（在做），这轮先跳过，交上来再合。" % 编号)
            elif 状 == "待做":
                说("卡 %s 已退回待做，等工位修好再交，这轮没合。" % 编号)
            else:
                说("卡 %s 现在是「%s」，不是待合并，这轮先跳过。" % (编号, 状))
            return "好", 0
        if 码值 != 0:
            板命令(根, "改状态", 编号, "待做", "--说明", "验收 AI 命令退出码 %s，没通过，退回待做；原因看它写的进展或说明。" % 码值, "--工位", 工位)
            说("卡 %s 验收没通过（验收 AI 命令退出码 %s），已退回待做。" % (编号, 码值))
            return "好", 0
    码值, 出 = 板命令(根, "合并", 编号, "--分支", 分支, "--工位", 工位)
    说("合并卡 %s（退出码 %d）：%s" % (编号, 码值, (出.strip().splitlines() or [""])[0]))
    if 码值 in (0, 码["没过关"]):
        return "好", 0
    if 码值 == 码["找不到"]:  # 分支没推或没了：退回待做、负责人不变，写清原因，别让它挡住后面的好卡
        板命令(根, "改状态", 编号, "待做", "--说明", "合并时找不到分支「%s」：%s 退回待做，负责人不变，请原工位把分支推上去（或重新建好）再交卡。"
             % (分支, (出.strip().splitlines() or [""])[0]), "--工位", 工位)
        说("卡 %s 找不到分支「%s」，已退回待做。" % (编号, 分支))
        return "好", 0
    if 码值 in (码["默认命令"], 码["主线红"]):
        print(出.strip(), file=sys.stderr)
        return "停", 码值
    if 码值 == 码["分支"]:  # 这条分支现在不能合（是别的卡的，或本机和远端对不上）：再试也一样，改成卡住等人看，别挡住后面的好卡
        改码, 改出 = 板命令(根, "改状态", 编号, "卡住", "--原状态", "待合并", "--说明", "合不了，要人看一眼：" + " ".join(出.split()), "--工位", 工位)
        说("卡 %s 已改成卡住，原因写在卡末。" % 编号 if 改码 == 0 else 改出.strip())
        return "好", 0
    print(出.strip(), file=sys.stderr)
    return "败", 码值

def 等(秒, 停文件):
    截止 = time.time() + 秒
    while time.time() < 截止 and not os.path.exists(停文件):  # 放一个 .停 文件就能提前叫醒
        time.sleep(1 if 截止 - time.time() > 1 else max(截止 - time.time(), 0))

def 等待(配, 停文件):
    等(float(配["等待分钟数"]) * 60, 停文件)

def 运行(a, 根, 配):
    工位 = 板.取工位(a)
    if not a.验收:
        板.核工位名(工位)
        if not (配.get("AI 命令") or 配.get("活类命令")):
            raise 板错误("循环要调 AI：到 工具包/配置.json 把「AI 命令」填好，写成命令列表。例如\n"
                      '  "AI 命令": ["你的AI工具", "它一次跑完就退出的参数", "{提示词文件}"]\n'
                      "{提示词文件} 会换成每轮写好的提示词文件；命令里没有它，提示词就从标准输入喂。AI 命令要做完一张卡就退出。还没配，循环不会启动。", 码["无AI"])
        坏 = [k for k, v in [("AI 命令", 配.get("AI 命令"))] + sorted((配.get("活类命令") or {}).items()) if v and not 命令有效(v)]
        坏 += ["到顶换用" for x in (配.get("到顶换用") or []) if not 命令有效(x)]
        if 坏:
            raise 板错误("这几项要写成命令列表（字符串组成的列表）：%s" % "、".join(坏), 码["无AI"])
    目录 = 板.卡目录(根, 配)
    停文件, 上限, 连败 = os.path.join(目录, ".停"), int(配["连续失败上限"]), 0
    收到信号 = []  # 被 SIGTERM / SIGHUP 打断时记下是哪个，退出时照它说话、给退出码
    一轮 = 验收一轮 if a.验收 else 工位一轮
    if os.name == "posix" and threading.current_thread() is threading.main_thread():
        def 被终止(信号号, _帧):  # 收到终止或挂断信号：当成 Ctrl+C 抛出，让正在跑的 AI 命令连子进程一起被清掉再退出，不留后台进程
            收到信号.append(信号号)
            raise KeyboardInterrupt()
        signal.signal(signal.SIGTERM, 被终止)
        signal.signal(signal.SIGHUP, 被终止)

    def 停下(码值, 原因):
        说(原因)
        写工位状态(配, 目录, 工位, "已停", 原因=原因)
        return 码值
    try:
        while True:
            if os.path.exists(停文件):
                return 停下(0, "发现 .停：循环已停。要再开，先把任务卡目录里的 .停 删掉。")
            try:
                种类, 码值 = 一轮(根, 配, 目录, 工位)
            except 板错误 as e:
                说("这一轮出错：%s" % e.信息)
                种类, 码值 = "败", e.码
            if 种类 == "停":
                return 停下(码值, "循环已停（退出码 %d）。" % 码值)
            连败 = 连败 + 1 if 种类 == "败" else 0 if 种类 == "好" else 连败  # 无卡、歇都不算失败
            if a.一次:
                return 0 if 种类 in ("好", "歇") else 码值 if 种类 == "无卡" else 1
            if 连败 >= 上限:
                板.通知(配, "循环（工位 %s）连续失败 %d 次，已停下，需要人看一眼。" % (工位, 连败))
                return 停下(码["连败"], "连续失败 %d 次，循环已停。" % 连败)
            if 种类 == "歇":
                等(码值, 停文件)
            elif 种类 in ("无卡", "败"):  # 没卡、或失败了一轮：先等一等再来，免得空转
                等待(配, 停文件)
    except KeyboardInterrupt:
        if 收到信号 and 收到信号[-1] == getattr(signal, "SIGTERM", None):
            return 停下(143, "收到终止信号，循环已停。")
        if 收到信号 and 收到信号[-1] == getattr(signal, "SIGHUP", None):
            return 停下(129, "收到终端断开（挂断）信号，循环已停。")
        return 停下(0, "收到 Ctrl+C，循环已停。")
