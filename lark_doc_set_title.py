#!/usr/bin/env python3
"""
飞书文档标题设置工具 v1.1

设置飞书 docx 文档的标题。跨租户誊写流程的最后一步。

用法：
    python3 lark_doc_set_title.py <document_id> <标题文本>
    python3 lark_doc_set_title.py <document_id> @/path/to/title.txt
    python3 lark_doc_set_title.py --version

为什么需要这个脚本：
  `docs +update --command block_replace/str_replace` 对 <title> 无效（返回 degrade 1011），
  必须走原始 API：PATCH /open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}

两个容易踩的坑：
  1. fetch 返回的标题是 HTML 转义过的（`&` 会写成 `&amp;`），直接写回会双重转义。
     本脚本会自动 unescape。
  2. 源标题里可能带标签（如 <br/> 开头），写进 title 字段会变成字面文本。
     本脚本会先剥标签再 unescape。
"""
import html
import json
import os
import re
import subprocess
import sys

# Windows 控制台默认 GBK，打印 ✅ 等字符会崩溃，强制 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lark_path import find_lark, wrap_cmd
LARK = find_lark() or os.path.expanduser("~/.npm-global/bin/lark-cli")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] in ('--version', '-V'):
        print("lark_doc_set_title v1.1")
        print(f"Python: {sys.version.split()[0]}")
        return

    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    doc_id, raw = sys.argv[1], sys.argv[2]

    if raw.startswith('@'):
        with open(os.path.expanduser(raw[1:]), encoding='utf-8') as f:
            raw = f.read()
    # 先剥标签再反转义，两步都不能少
    title = re.sub(r'<br\s*/?>', '', raw)
    title = re.sub(r'<[^>]+>', '', title)
    title = html.unescape(title).strip()

    data = json.dumps(
        {'update_text_elements': {'elements': [{'text_run': {'content': title}}]}},
        ensure_ascii=False,
    )
    r = subprocess.run(
        wrap_cmd([LARK, 'api', 'PATCH',
                  f'/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}',
                  '--data', data, '--as', 'user']),
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    out = (r.stdout or '').strip() or (r.stderr or '').strip()
    try:
        d = json.loads(out)
    except json.JSONDecodeError:
        raise SystemExit(f"❌ 返回非 JSON：\n{out[:600]}")

    if d.get('ok'):
        print(f"✅ 标题已设置：{title}")
    else:
        err = d.get('error', {})
        code = err.get('code', '未知')
        msg = err.get('message', '未知错误')
        hint = ""
        if code == 1770002:
            hint = ("\n   → block 不存在，请确认 document_id 是否正确\n"
                    "   → 注意：block_id 就等于 document_id（docx 的 page block）")
        elif code in (3380004, 131006):
            hint = "\n   → 当前账号对目标文档没有编辑权限"
        raise SystemExit(f"❌ 设置标题失败 (code={code}): {msg}{hint}")


if __name__ == '__main__':
    main()
