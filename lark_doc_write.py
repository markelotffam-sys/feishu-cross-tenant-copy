#!/usr/bin/env python3
"""
飞书跨租户文档写入工具 v1.1

将导出稿分块写入飞书文档，避免单请求过大导致静默丢块。

用法：
    python3 lark_doc_write.py <目标文档URL或token> <content.xml> [--clear] [--maxchars N]
    python3 lark_doc_write.py --version

参数：
    --clear      先清空目标文档正文（block_delete 0 -1，会连标题一起重置）
    --maxchars   每批最大字符数，默认 6000

前置条件：
    - 已安装 lark-cli 并完成认证
    - 目标文档为空文档或已有编辑权限

为什么分块：
    一次性 append 整篇（实测 ~900 块 / 20K+ 字符）时，服务端会**静默丢掉个别块**
    （result=success、warnings 为空，只有回读比对才发现）。
    分块写入后每块独立成请求，避免触发上限。
"""
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

# Windows 控制台默认 GBK，打印 ✅ 等字符会崩溃，强制 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lark_path import find_lark
LARK = find_lark() or os.path.expanduser("~/.npm-global/bin/lark-cli")
VOID = {'br', 'img', 'col', 'cite', 'hr'}


def run(args):
    r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    for stream in (r.stdout, r.stderr):
        s = (stream or '').strip()
        if s.startswith('{'):
            try:
                return json.loads(s)
            except json.JSONDecodeError:
                pass
    raise SystemExit(f"返回非 JSON：\n{' '.join(args)}\n{r.stdout[:500]}\n{r.stderr[:500]}")


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def ser(e):
    attrs = ''.join(f' {k}="{esc(str(v)).replace(chr(34), "&quot;")}"'
                    for k, v in e.attrib.items())
    if e.tag in VOID and not len(e) and not e.text:
        return f'<{e.tag}{attrs}/>'
    inner = esc(e.text) if e.text else ''
    for ch in list(e):
        inner += ser(ch)
        if ch.tail:
            inner += esc(ch.tail)
    return f'<{e.tag}{attrs}>{inner}</{e.tag}>'


def main():
    if len(sys.argv) >= 2 and sys.argv[1] in ('--version', '-V'):
        print("lark_doc_write v1.1")
        print(f"Python: {sys.version.split()[0]}")
        return

    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    doc, src = sys.argv[1], sys.argv[2]
    do_clear = '--clear' in sys.argv
    chunk = 120
    if '--chunk' in sys.argv:
        chunk = int(sys.argv[sys.argv.index('--chunk') + 1])
    maxchars = 6000
    if '--maxchars' in sys.argv:
        maxchars = int(sys.argv[sys.argv.index('--maxchars') + 1])

    if not os.path.isfile(src):
        raise SystemExit(f"❌ 导出稿不存在: {src}\n   请先运行 lark_doc_export.py 生成")

    body = open(src, encoding='utf-8').read()
    if not body.strip():
        raise SystemExit(f"❌ 导出稿为空: {src}")

    try:
        root = ET.fromstring('<wrap>' + body + '</wrap>')
    except ET.ParseError as e:
        raise SystemExit(f"❌ 导出稿 XML 格式错误: {e}\n   请检查 {src} 是否完整")

    blocks = [ser(c) for c in root]
    if not blocks:
        raise SystemExit(f"❌ 导出稿没有可写入的内容块")

    # 同时受两个约束：单个请求不超过 maxchars 字符，且不超过 chunk 个顶层块
    batches, cur, curlen = [], [], 0
    for b in blocks:
        if cur and (curlen + len(b) > maxchars or len(cur) >= chunk):
            batches.append(cur); cur, curlen = [], 0
        cur.append(b); curlen += len(b)
    if cur:
        batches.append(cur)

    print(f"顶层块 {len(blocks)} 个 / 共 {len(body)} 字符 → 分 {len(batches)} 批"
          f"（每批上限 {maxchars} 字符、{chunk} 块）")

    if do_clear:
        d = run([LARK, 'docs', '+update', '--doc', doc, '--command', 'block_delete',
                 '--start-block-id', '0', '--end-block-id', '-1', '--as', 'user'])
        if not d.get('ok'):
            err = d.get('error', {})
            code = err.get('code', '未知')
            msg = err.get('message', '未知错误')
            hint = ""
            if code in (3380004, 131006):
                hint = "\n   → 当前账号对目标文档没有编辑权限"
            raise SystemExit(f"❌ 清空目标文档失败 (code={code}): {msg}{hint}")
        print("清空:", d.get('ok'), d.get('data', {}).get('result'))

    done = 0
    failed_batch = None
    for n, batch in enumerate(batches, 1):
        part = ''.join(batch)
        d = run([LARK, 'docs', '+update', '--doc', doc, '--command', 'append',
                 '--content', part, '--as', 'user'])
        w = d.get('data', {}).get('warnings') or []
        status = d.get('data', {}).get('result') or d.get('error', {}).get('message', '?')
        ok = d.get('ok')
        print(f"  第 {n}/{len(batches)} 批（块 {done}~{done+len(batch)}，{len(part)} 字符）: "
              f"{status}{'  ⚠️ ' + str(w) if w else ''}")

        if not ok:
            err = d.get('error', {})
            code = err.get('code', '未知')
            msg = err.get('message', '未知错误')
            hint = ""
            if code == 4000030:
                hint = ("\n   → 块关系校验失败，通常是视频/附件 token 引用导致\n"
                        "   → 检查导出稿中是否有未替换的 <figure><source> 标签")
            elif code in (3380004, 131006):
                hint = "\n   → 当前账号对目标文档没有编辑权限"
            failed_batch = n
            raise SystemExit(f"❌ 第 {n} 批写入失败 (code={code}): {msg}{hint}\n"
                            f"   已成功写入前 {n-1} 批，可从第 {n} 批继续")
        done += len(batch)

    if failed_batch is None:
        print(f"\n✅ 全部 {len(batches)} 批写入完成")


if __name__ == '__main__':
    main()
