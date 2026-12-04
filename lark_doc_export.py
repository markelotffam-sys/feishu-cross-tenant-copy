#!/usr/bin/env python3
"""
飞书跨租户文档导出工具 v1.1

将飞书文档导出为可写入另一租户的 XML 稿，处理各种跨租户兼容性问题。

用法：
    python3 lark_doc_export.py <源文档URL或token> <输出目录>
    python3 lark_doc_export.py --version

产出：
    <输出目录>/content.xml     正文 XML 稿（不含 <title>），可直接喂给 lark_doc_write.py
    <输出目录>/title.txt       文档标题（已清理标签和转义）
    <输出目录>/assets/         图片/画板等素材的本地文件

前置条件：
    - 已安装 lark-cli 并完成认证（lark-cli auth login）
    - lark-cli 在 PATH 中，或修改下方 LARK 变量指向安装路径

处理的跨租户兼容性问题：
    1. 画板 → 导出为图片（自动裁剪白边）
    2. 图片 → 下载到本地（跨租户 token 不可复用）
    3. 禁导出文档 → 回退 media-preview（可能带防泄漏水印）
    4. <li> 内嵌套列表后的块 → 自动上提（服务端会静默丢弃）
    5. <li> 内的 <p> → 保留（转 <br/> 反而丢文本）
    6. 标签清洗 → 去掉 id/seq-marker/comment-refs 等元数据
    7. <p> 内嵌块级元素 → 展平（fetch 的渲染副作用）
    8. 视频/附件 <source> → 替换为占位符（跨租户 token 不可复用）
    9. 内嵌 <sheet>/<bitable> → 预警（写入会失败，需手动重建）
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

# Windows 控制台默认 GBK，打印 ✅ 等字符会崩溃，强制 UTF-8 输出
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# lark-cli 路径，按实际安装位置修改
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _lark_path import find_lark, wrap_cmd
LARK = find_lark() or os.path.expanduser("~/.npm-global/bin/lark-cli")

BLOCK = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'h7', 'h8', 'h9',
         'ul', 'ol', 'blockquote', 'table', 'img', 'pre', 'hr',
         'grid', 'callout', 'whiteboard', 'div'}
VOID = {'br', 'img', 'col', 'cite', 'hr'}
DEGRADED = []   # 记录降级取回的素材


def run(args):
    """执行 lark-cli。注意：成功走 stdout，失败的错误 JSON 走 stderr，两边都要认。"""
    r = subprocess.run(wrap_cmd(args), capture_output=True, text=True, encoding='utf-8', errors='replace')
    for stream in (r.stdout, r.stderr):
        s = (stream or '').strip()
        if s.startswith('{'):
            try:
                return json.loads(s), r.stderr
            except json.JSONDecodeError:
                pass
    raise SystemExit(f"返回非 JSON：\n{' '.join(args)}\n{r.stdout[:600]}\n{r.stderr[:600]}")


def preflight():
    """运行前检查：lark-cli 是否可用、认证是否正常。"""
    # 检查 lark-cli 是否存在
    if not os.path.isfile(LARK):
        alt = shutil.which('lark-cli')
        if alt:
            print(f"⚠️ 未找到 {LARK}，但 PATH 中有 {alt}，请修改脚本顶部的 LARK 变量", file=sys.stderr)
        else:
            raise SystemExit(
                f"❌ 未找到 lark-cli（路径: {LARK}）\n"
                f"   请先安装: npm install -g @larksuite/cli\n"
                f"   或设置环境变量 LARK_CLI 指向实际安装路径"
            )

    # 检查认证状态（auth status 直接返回认证对象，无 ok 字段）
    try:
        r = subprocess.run(wrap_cmd([LARK, 'auth', 'status']), capture_output=True, text=True, encoding='utf-8', errors='replace')
        d = json.loads((r.stdout or r.stderr or '').strip())
    except (SystemExit, json.JSONDecodeError):
        raise SystemExit(
            "❌ lark-cli 认证检查失败\n"
            "   请先运行: lark-cli auth login\n"
            "   认证完成后重试"
        )

    user = d.get('identities', {}).get('user', {})
    if not user.get('available', False):
        raise SystemExit(
            f"❌ 用户身份不可用，请运行: lark-cli auth login\n"
            f"   当前状态: {user.get('message', '未知')}"
        )
    print(f"✅ lark-cli 认证正常（用户: {user.get('userName', '未知')}，"
          f"状态: {user.get('status', '未知')}）")


def fetch_media(token, path, whiteboard=False):
    """取素材：先试 +media-download；文档开了「禁止下载/导出」时会 permission_denied，
    此时图片可回退 +media-preview（画板不支持 preview，只能失败）。"""
    args = [LARK, 'docs', '+media-download']
    if whiteboard:
        args += ['--type', 'whiteboard']
    d, _ = run(args + ['--token', token, '--output', path, '--overwrite', '--as', 'user'])
    if d.get('ok'):
        return d['data']['saved_path']
    if whiteboard:
        return None
    d2, _ = run([LARK, 'docs', '+media-preview', '--token', token, '--output', path, '--overwrite', '--as', 'user'])
    if d2.get('ok'):
        DEGRADED.append((token, 'preview'))
        return d2['data']['saved_path']
    return None


def find_saved(path):
    if not path or not isinstance(path, str):
        return None
    if os.path.exists(path):
        return path
    for ext in ('.png', '.jpg', '.jpeg', '.gif', '.webp'):
        if os.path.exists(path + ext):
            return path + ext
    return None


def crop_whitespace(path, threshold=12, pad=24):
    """裁掉图片四周的空白区域（画板导出通常有大量留白）。"""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return
    im = Image.open(path).convert('RGB')
    bg = Image.new('RGB', im.size, (255, 255, 255))
    diff = ImageChops.difference(im, bg).convert('L')
    bbox = diff.point(lambda p: 255 if p > threshold else 0).getbbox()
    if not bbox:
        return
    w, h = im.size
    box = (max(0, bbox[0]-pad), max(0, bbox[1]-pad),
           min(w, bbox[2]+pad), min(h, bbox[3]+pad))
    if box == (0, 0, w, h):
        return
    ext = os.path.splitext(path)[1].lower() or '.png'
    out = os.path.splitext(path)[0] + "_crop" + ext
    save_kwargs = {'quality': 92} if ext in ('.jpg', '.jpeg', '.webp') else {}
    im.crop(box).save(out, **save_kwargs)
    os.replace(out, path)


def has_block_child(e):
    return any(isinstance(x, ET.Element) and x.tag in BLOCK for x in list(e))


def put(e, kids):
    """kids 必须已归一化（元素不带 tail）。原样写回 e，tail 覆盖而非累加。"""
    e.text = None
    for ch in list(e):
        e.remove(ch)
    prev = None
    for k in kids:
        if isinstance(k, str):
            if prev is None:
                e.text = (e.text or '') + k
            else:
                prev.tail = (prev.tail or '') + k
        else:
            k.tail = None
            e.append(k)
            prev = k
    return e


def normalize(items):
    out = []
    for it in items:
        if isinstance(it, str):
            out.append(it)
        else:
            out.append(it)
            if it.tail:
                out.append(it.tail)
                it.tail = None
    return out


def safe_token_name(token):
    """将资源 token 清洗为安全文件名片段，保留完整 token 避免前缀截断碰撞。"""
    cleaned = re.sub(r'[^A-Za-z0-9_-]+', '_', str(token)).strip('_')
    return cleaned or 'asset'


def flatten(e, counter=None):
    """展平 <p> 内嵌的块级元素（fetch 的渲染副作用）。

    注意：<li> 不要展平——li 内嵌 <ul>/<ol> 是合法的子列表结构，
    拆开会让 <ul> 直接挂在 <ul> 下（非法），服务端会静默丢弃。
    """
    if counter is None:
        counter = [0]
    kids = []
    if e.text:
        kids.append(e.text)
    for ch in list(e):
        if isinstance(ch, ET.Element):
            tail = ch.tail
            ch.tail = None  # 清空后再递归，避免 normalize() 把同一段 tail 重复追加
            kids.extend(flatten(ch, counter))
            if tail:
                kids.append(tail)
    kids = normalize(kids)

    if e.tag != 'p' or not has_block_child(e):
        return [put(e, kids)]

    counter[0] += 1
    groups, cur = [], []
    for k in kids:
        if isinstance(k, ET.Element) and k.tag in BLOCK:
            if cur:
                groups.append(('inline', cur)); cur = []
            groups.append(('block', k))
        else:
            cur.append(k)
    if cur:
        groups.append(('inline', cur))

    out = []
    for kind, payload in groups:
        if kind == 'inline':
            if all(isinstance(x, str) and not x.strip() for x in payload):
                continue
            out.append(put(ET.Element('p', dict(e.attrib)), payload))
        else:
            out.append(payload)
    return out or [put(ET.Element('p', dict(e.attrib)), [])]


def hoist_li_tails(root):
    """把 <li> 里的非列表块级元素提到所属列表之外。

    服务端会静默丢弃「嵌套列表之后的块」：实测
    <li><b>A</b><ul><li><b>B</b></li></ul><p>文本</p></li>
    这类结构里那个 <p> 整段消失——result=success、warnings 为空。

    策略：把 li 里的所有非列表块（p/blockquote/table 等）一次性提到 li 之外，
    只留 inline 内容和嵌套 ul/ol。顺序按原文档流保留。
    """
    def pmap(node):
        return {c: p for p in node.iter() for c in p}

    moved = 0
    while True:
        pm = pmap(root)
        changed = False
        for li in list(root.iter('li')):
            parent = pm.get(li)
            if parent is None or parent.tag not in ('ul', 'ol'):
                continue
            kids = list(li)
            tail = [k for k in kids if k.tag in BLOCK and k.tag not in ('ul', 'ol')]
            if not tail:
                continue
            gp = pm.get(parent)
            if gp is None:
                continue
            for k in tail:
                li.remove(k)

            pos = list(parent).index(li)
            insert_at = list(gp).index(parent) + 1
            if pos == len(parent) - 1:
                # 该 li 是本列表最后一项：直接插到列表后面，顺序不变
                for n, k in enumerate(tail):
                    gp.insert(insert_at + n, k)
            else:
                # 后面还有别的 li：在这一点把列表拆成两个，否则顺序会错
                newul = ET.Element(parent.tag, dict(parent.attrib))
                for k in list(parent)[pos + 1:]:
                    parent.remove(k)
                    newul.append(k)
                for n, k in enumerate(tail):
                    gp.insert(insert_at + n, k)
                gp.insert(insert_at + len(tail), newul)

            moved += len(tail)
            changed = True
            break          # 结构已变，重新扫描
        if not changed:
            break
    return moved


INLINE = {'a', 'b', 'em', 'u', 'del', 'span', 'code', 'br', 'cite', 'latex'}


def structural_issues(x):
    """文本校验抓不到的坑：非法的父子嵌套会让服务端静默丢内容。"""
    issues = []
    try:
        root = ET.fromstring('<wrap>' + x + '</wrap>')
    except ET.ParseError as ex:
        return [f"XML 解析失败: {ex}"]
    for parent in root.iter():
        kids = [k.tag for k in list(parent)]
        if parent.tag in ('ul', 'ol'):
            bad = [t for t in kids if t != 'li']
            if bad:
                issues.append(f"<{parent.tag}> 下出现了非 <li> 的块: {sorted(set(bad))}")
        elif parent.tag == 'p':
            bad = [t for t in kids if t not in INLINE]
            if bad:
                issues.append(f"<p> 下出现块级元素: {sorted(set(bad))}")
    return issues


def plain(x):
    x = re.sub(r'<[^>]+>', '', x)
    for a, b in [('&amp;', '&'), ('&lt;', '<'), ('&gt;', '>'),
                 ('&quot;', '"'), ('&#39;', "'")]:
        x = x.replace(a, b)
    return re.sub(r'\s+', '', x)


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def esc_attr(s):
    return esc(str(s)).replace('"', '&quot;')


def replace_source_tags(xml_str):
    """仅将包含 <source> 的 <figure> 或独立 <source> 替换为占位符，不误伤普通图片 <figure>。"""
    def src_to_placeholder(m):
        tag = m.group(0)
        name = re.search(r'name="([^"]*)"', tag)
        nm = esc(name.group(1)) if name else '附件'
        return f'<p>【附件：{nm}（跨租户无法复制，请从源文档下载）】</p>'

    def fig_to_placeholder(m):
        block = m.group(0)
        if not re.search(r'<source\b', block):
            return block
        return src_to_placeholder(m)

    n_src = len(re.findall(r'<source\b[^>]*/?>', xml_str))
    if not n_src:
        return xml_str, 0
    out = re.sub(r'<figure\b[^>]*>.*?</figure>', fig_to_placeholder, xml_str, flags=re.S)
    out = re.sub(r'<source\b[^>]*/?>', src_to_placeholder, out)
    return out, n_src


def ser(e, parent=None):
    attrs = ''.join(f' {k}="{esc(str(v)).replace(chr(34), "&quot;")}"'
                    for k, v in e.attrib.items())
    if e.tag in VOID and not len(e) and not e.text:
        return f'<{e.tag}{attrs}/>'
    inner = esc(e.text) if e.text else ''
    for ch in list(e):
        inner += ser(ch, e.tag)
        if ch.tail:
            inner += esc(ch.tail)
    return f'<{e.tag}{attrs}>{inner}</{e.tag}>'


def main():
    if len(sys.argv) >= 2 and sys.argv[1] in ('--version', '-V'):
        print("lark_doc_export v1.1")
        print(f"Python: {sys.version.split()[0]}")
        try:
            import PIL
            print(f"Pillow: {PIL.__version__}")
        except ImportError:
            print("Pillow: 未安装（画板白边裁剪不可用）")
        try:
            r = subprocess.run(wrap_cmd([LARK, '--version']), capture_output=True, text=True, encoding='utf-8', errors='replace')
            ver = (r.stdout or r.stderr or '').strip()
            print(f"lark-cli: {ver or '未知'}")
        except Exception:
            print("lark-cli: 无法获取版本")
        return

    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    doc, outdir = sys.argv[1], sys.argv[2]

    # 运行前检查
    preflight()

    os.makedirs(os.path.join(outdir, 'assets'), exist_ok=True)
    assets = os.path.join(outdir, 'assets')

    print(f"正在读取源文档: {doc}")
    res, _ = run([LARK, 'docs', '+fetch', '--doc', doc, '--detail', 'full', '--as', 'user'])
    if not res.get('ok'):
        err = res.get('error', {})
        code = err.get('code', '未知')
        msg = err.get('message', '未知错误')
        hint = ""
        if code in (3380004, 131006):
            hint = "\n   → 当前账号对源文档没有读取权限，请确认已获得授权"
        elif code == 99991672:
            hint = "\n   → 文档 token 无效或已删除，请检查 URL 是否正确"
        raise SystemExit(f"❌ 读取源文档失败 (code={code}): {msg}{hint}")
    content = res['data']['document']['content']

    # 标题：先剥标签再反转义（兼容缺少 <title> 的文档）
    m_title = re.search(r'<title[^>]*>(.*?)</title>', content, flags=re.S)
    if m_title:
        raw_title = m_title.group(1)
        title = html.unescape(re.sub(r'<[^>]+>', '', raw_title)).strip()
        body = content[m_title.end():]
    else:
        title = ''
        body = content
    body_raw = body          # 转换前的原文，校验必须拿它比
    with open(os.path.join(outdir, 'title.txt'), 'w', encoding='utf-8') as f:
        f.write(title)

    # 画板 → 图片
    def wb_to_img(m):
        tag = m.group(0)
        mm = re.search(r'token="([^"]+)"', tag) or re.search(r'src="([^"]+)"', tag)
        if not mm:
            return tag
        token = mm.group(1)
        p = os.path.join(assets, f'whiteboard_{safe_token_name(token)}')
        real = find_saved(fetch_media(token, p, whiteboard=True))
        if real:
            crop_whitespace(real)
            ext = os.path.splitext(real)[1] or '.png'
            return f'<img path="@{esc_attr(real)}" name="画板{ext}"/>'
        print(f"  ⚠️ 画板 {token} 导出失败（画板不支持 preview 回退）", file=sys.stderr)
        return f'<p>【画板，导出失败，token={esc(token)}】</p>'

    body = re.sub(r'<whiteboard[^>]*>.*?</whiteboard>', wb_to_img, body, flags=re.S)
    body = re.sub(r'<whiteboard[^>]*/>', wb_to_img, body)

    # 图片 → 本地文件
    def img_to_local(m):
        tag = m.group(0)
        src = re.search(r'src="([^"]+)"', tag) or re.search(r'token="([^"]+)"', tag)
        if not src:
            return tag
        token = src.group(1)
        p = os.path.join(assets, f'img_{safe_token_name(token)}')
        real = find_saved(fetch_media(token, p))
        if real:
            return f'<img path="@{esc_attr(real)}"/>'
        print(f"  ⚠️ 图片 {token} 取回失败，保留原 token", file=sys.stderr)
        DEGRADED.append((token, 'failed'))
        return f'<img src="{esc_attr(token)}"/>'

    body = re.sub(r'<img\b[^>]*/>|<img\b[^>]*></img>', img_to_local, body)

    # cite 规范化
    body = re.sub(r'<cite\s+doc-id="([^"]+)"[^>]*>(?:</cite>)?',
                  r'<cite type="doc" doc-id="\1"/>', body)

    # 清属性
    for attr in ['id', 'seq-marker', 'seq-level', 'comment-refs']:
        body = re.sub(r'\s+' + attr + r'="[^"]*"', '', body)
    body = re.sub(r'<(li)\b([^>]*?)\s+seq="[^"]*"', r'<\1\2', body)

    # 展平 + 上提
    root = ET.fromstring('<wrap>' + body + '</wrap>')
    counter = [0]
    res_list = flatten(root, counter)
    hoisted = sum(hoist_li_tails(e) for e in res_list if isinstance(e, ET.Element))
    if hoisted:
        print(f"上提 li 内嵌套列表后的块: {hoisted} 处")
    final = ''.join(ser(c) for c in res_list)
    final = re.sub(r'^<wrap>|</wrap>$', '', final)

    # <source> 视频/附件：跨租户 token 不可复用，仅替换含 <source> 的块，不误伤图片 <figure>
    final, n_src = replace_source_tags(final)
    if n_src:
        print(f"⚠️ 替换了 {n_src} 个视频/附件为占位符（跨租户 token 不可复用）", file=sys.stderr)

    with open(os.path.join(outdir, 'content.xml'), 'w', encoding='utf-8') as f:
        f.write(final + '\n')

    # 校验文本完整性（扣除有意替换掉的画板内联内容）
    expected = re.sub(r'<whiteboard[^>]*>.*?</whiteboard>', '', body_raw, flags=re.S)
    expected = re.sub(r'<whiteboard[^>]*/>', '', expected)
    a, b = plain(expected), plain(final)
    text_loss = len(b) < len(a)
    if a == b:
        status = '✅ 一致'
    elif text_loss:
        status = f'❌ 内容减少 {len(a) - len(b)} 字符（疑似丢字，请勿直接写入）'
    else:
        status = f'⚠️ 有差异（+{len(b) - len(a)} 字符，通常为占位符增量）'
    print(f"纯文本校验: 源 {len(a)} / 稿 {len(b)} → {status}")

    # 结构校验
    issues = structural_issues(final)
    print(f"结构校验: {'✅ 通过' if not issues else '❌ ' + str(len(issues)) + ' 处非法嵌套'}")
    for it in issues[:10]:
        print("   " + it)
    if issues or text_loss:
        sys.exit(1)

    # 跨租户复制不了的资源块预警
    for tag, label in [('sheet', '内嵌电子表格'), ('bitable', '多维表格'),
                       ('synced_reference', '同步块'), ('mindnote', '思维笔记')]:
        n = len(re.findall(r'<' + tag + r'[ >/]', final))
        if n:
            print(f"⚠️ 含{label} {n} 个：写入时可能报 sheet/bitable copy failed 并整块丢失，"
                  f"需先读出内容重建（sheet 可用 sheets +cells-get 读成原生表格）", file=sys.stderr)

    if DEGRADED:
        prev = sum(1 for _, k in DEGRADED if k == 'preview')
        bad = sum(1 for _, k in DEGRADED if k == 'failed')
        print(f"素材降级: {len(DEGRADED)} 个（preview 回退 {prev}，失败 {bad}）")

    print(f"\n标题: {title}")
    print(f"写入: python3 lark_doc_write.py <目标URL> {outdir}/content.xml")


if __name__ == '__main__':
    main()
