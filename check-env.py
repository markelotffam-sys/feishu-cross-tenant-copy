#!/usr/bin/env python3
"""
飞书跨租户文档誊写工具 - 环境检查

首次使用前运行此脚本，确认所有前置条件满足。

用法：
    python3 check-env.py
"""
import json
import os
import shutil
import subprocess
import sys

# Windows 控制台默认 GBK，打印 ✅ 等字符会崩溃，强制 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lark_path import find_lark, wrap_cmd
LARK = find_lark() or os.path.expanduser("~/.npm-global/bin/lark-cli")

def check(name, ok, detail=""):
    icon = "✅" if ok else "❌"
    print(f"  {icon} {name}" + (f" | {detail}" if detail else ""))
    return ok

def main():
    print("=" * 50)
    print("  飞书跨租户文档誊写工具 - 环境检查")
    print("=" * 50)
    print()
    all_ok = True

    # 1. lark-cli
    print("【1/5】lark-cli 安装")
    if os.path.isfile(LARK):
        r = subprocess.run(wrap_cmd([LARK, '--version']), capture_output=True, text=True, encoding='utf-8', errors='replace')
        ver = (r.stdout or r.stderr or '').strip()
        all_ok &= check("lark-cli 已安装", True, ver)
    else:
        alt = shutil.which('lark-cli')
        if alt:
            all_ok &= check(f"lark-cli 不在默认路径，PATH 中有: {alt}", False,
                          "请设置 LARK_CLI 环境变量指向该路径")
        else:
            all_ok &= check("lark-cli 未安装", False,
                          "请运行: npm install -g @larksuite/cli")

    # 2. Python
    print("\n【2/5】Python 版本")
    ver = sys.version.split()[0]
    ok = sys.version_info >= (3, 8)
    all_ok &= check("Python 已安装", ok, ver + ("" if ok else "（需要 >= 3.8）"))

    # 3. Pillow
    print("\n【3/5】Pillow（可选）")
    try:
        import PIL
        check("Pillow 已安装", True, PIL.__version__)
    except ImportError:
        check("Pillow 未安装", True, "画板白边裁剪不可用，不影响核心功能")

    # 4. lark-cli 认证
    print("\n【4/5】lark-cli 认证")
    if os.path.isfile(LARK):
        try:
            r = subprocess.run(wrap_cmd([LARK, 'auth', 'status']), capture_output=True, text=True, encoding='utf-8', errors='replace')
            d = json.loads((r.stdout or r.stderr or '').strip())
            user = d.get('identities', {}).get('user', {})
            avail = user.get('available', False)
            name = user.get('userName', '未知')
            status = user.get('status', '未知')
            all_ok &= check("用户认证", avail, f"{name} | {status}")
            if not avail:
                print("     → 请运行: lark-cli auth login")
        except Exception as e:
            all_ok &= check("认证检查失败", False, str(e)[:80])
            print("     → 请运行: lark-cli auth login")
    else:
        check("跳过（lark-cli 未安装）", False)

    # 5. 磁盘空间
    print("\n【5/5】磁盘空间")
    try:
        usage = shutil.disk_usage(os.path.expanduser("~"))
        free_mb = usage.free / (1024 * 1024)
        ok = free_mb > 100
        all_ok &= check("磁盘空间", ok, f"{free_mb:.0f} MB 可用" + ("" if ok else "（建议 > 100MB）"))
    except Exception:
        check("磁盘空间", True, "无法检测")

    print()
    print("=" * 50)
    if all_ok:
        print("  ✅ 所有检查通过，可以开始使用")
        print()
        print("  下一步：")
        print("    python3 lark_doc_export.py <源文档URL> ./output")
        print("    python3 lark_doc_write.py <目标文档URL> ./output/content.xml")
        print("    python3 lark_doc_set_title.py <document_id> @./output/title.txt")
    else:
        print("  ❌ 有检查项未通过，请先解决上述问题")
    print("=" * 50)
    sys.exit(0 if all_ok else 1)

if __name__ == '__main__':
    main()
