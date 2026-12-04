r"""自动探测 lark-cli 安装路径，支持 macOS / Linux / Windows。"""
import os
import shutil
import sys


def find_lark():
    r"""按优先级查找 lark-cli（Windows 优先真 .exe，避免 .cmd 经 cmd.exe 破坏 < > & 参数）：
    1. 环境变量 LARK_CLI 覆盖
    2. PATH 上的真二进制（Unix 二进制或 Windows .exe；同目录存在 .exe 时优先于 .cmd）
    3. Windows npm 包内的真 .exe（%APPDATA%\npm\node_modules\@larksuite\cli\bin\lark-cli.exe）
    4. Unix 常见用户安装路径（~/.npm-global/bin/lark-cli、~/.local/bin/lark-cli）
    5. 兜底：PATH 上的 .cmd 或 %APPDATA%\npm\lark-cli.cmd
    """
    env = os.environ.get('LARK_CLI')
    if env and os.path.isfile(env):
        return env

    cmd_fallback = None
    for name in ('lark-cli.exe', 'lark-cli', 'lark-cli.cmd'):
        alt = shutil.which(name)
        if not alt:
            continue
        if alt.lower().endswith(('.cmd', '.bat')):
            sibling = os.path.splitext(alt)[0] + '.exe'
            if os.path.isfile(sibling):
                return sibling
            if cmd_fallback is None:
                cmd_fallback = alt
            continue
        return alt

    exe_candidates = []
    if sys.platform == 'win32':
        appdata = os.environ.get('APPDATA', '')
        bases = [appdata] if appdata else []
        user_roaming = os.path.expanduser('~/AppData/Roaming')
        if user_roaming not in bases:
            bases.append(user_roaming)
        for base in bases:
            exe_candidates.extend([
                os.path.join(base, 'npm', 'node_modules', '@larksuite', 'cli', 'bin', 'lark-cli.exe'),
                os.path.join(base, 'npm', 'node_modules', '@larksuite', 'cli', 'lark-cli.exe'),
                os.path.join(base, 'npm', 'node_modules', '.bin', 'lark-cli.exe'),
            ])

    exe_candidates.extend([
        os.path.expanduser("~/.npm-global/bin/lark-cli"),
        os.path.expanduser("~/.local/bin/lark-cli"),
    ])

    for p in exe_candidates:
        if os.path.isfile(p):
            return p

    if cmd_fallback:
        return cmd_fallback

    if sys.platform == 'win32':
        appdata = os.environ.get('APPDATA', '')
        for p in [
            os.path.join(appdata, 'npm', 'lark-cli.cmd') if appdata else '',
            os.path.expanduser('~/AppData/Roaming/npm/lark-cli.cmd'),
        ]:
            if p and os.path.isfile(p):
                return p

    return None


def wrap_cmd(args):
    """Windows 下仅当目标确为 .cmd/.bat 兜底脚本时才包一层 cmd /c，真 .exe 直接调用。"""
    args = list(args)
    if sys.platform == 'win32' and args and str(args[0]).lower().endswith(('.cmd', '.bat')):
        return ['cmd', '/c', *args]
    return args
