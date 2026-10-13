"""自动探测 lark-cli 安装路径，支持 macOS / Linux / Windows。"""
import os
import shutil
import sys


def find_lark():
    """按优先级查找 lark-cli：
    1. 常见安装路径（Mac/Linux: ~/.npm-global/bin/lark-cli）
    2. PATH 中的 lark-cli
    3. Windows: npm 全局目录下的 lark-cli.cmd
    4. 环境变量 LARK_CLI 覆盖
    """
    # 环境变量优先
    env = os.environ.get('LARK_CLI')
    if env and os.path.isfile(env):
        return env

    # Mac/Linux 常见路径
    candidates = [
        os.path.expanduser("~/.npm-global/bin/lark-cli"),
        os.path.expanduser("~/.local/bin/lark-cli"),
    ]

    # Windows npm 全局路径
    if sys.platform == 'win32':
        appdata = os.environ.get('APPDATA', '')
        if appdata:
            candidates.append(os.path.join(appdata, 'npm', 'lark-cli.cmd'))
            candidates.append(os.path.join(appdata, 'npm', 'lark-cli'))
        # 用户目录下的 npm
        candidates.append(os.path.expanduser('~/AppData/Roaming/npm/lark-cli.cmd'))

    for p in candidates:
        if os.path.isfile(p):
            return p

    # PATH 查找
    for name in ('lark-cli', 'lark-cli.cmd', 'lark-cli.exe'):
        alt = shutil.which(name)
        if alt:
            return alt

    return None
