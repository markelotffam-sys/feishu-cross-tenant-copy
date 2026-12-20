#!/usr/bin/env python3
"""feishu-cross-tenant-copy 回归测试（标准库 unittest）。"""
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import _lark_path
import lark_doc_export as ex
import lark_doc_set_title as set_title


class TestExportTransformations(unittest.TestCase):
    def test_flatten_and_put_no_duplication_no_loss(self):
        """flatten + put 不得重复追加 tail，也不得丢弃连续字符串。"""
        src = '<wrap><p>a<b>x</b>T1<b>y</b>T2</p><ul><li>i1<ul><li>n</li></ul><p>tail-p</p></li><li>i2</li></ul></wrap>'
        root = ET.fromstring(src)
        res = ex.flatten(root, [0])
        out = ''.join(ex.ser(c) for c in res)
        self.assertEqual(out, src)

        # 验证 put() 遇到连续 str 时拼接而不覆盖
        p = ET.Element('p')
        b = ET.Element('b')
        b.text = 'x'
        ex.put(p, ['pre', b, 'T1', 'T2'])
        self.assertEqual(ex.ser(p), '<p>pre<b>x</b>T1T2</p>')

    def test_replace_source_tags_preserves_image_figures(self):
        """文档中存在 <source> 时，不得误伤只包含图片的 <figure>。"""
        xml_in = (
            '<figure><img path="@a.png"/></figure>'
            '<p>正文</p>'
            '<figure><source name="demo.mp4" token="tok1"/></figure>'
        )
        out, n_src = ex.replace_source_tags(xml_in)
        self.assertEqual(n_src, 1)
        self.assertIn('<figure><img path="@a.png"/></figure>', out)
        self.assertIn('【附件：demo.mp4（跨租户无法复制，请从源文档下载）】', out)
        self.assertNotIn('<source', out)

    def test_hoist_li_tails_preserves_order(self):
        src = '<wrap><ul><li><b>A</b><ul><li><b>B</b></li></ul><p>tail</p></li><li>C</li></ul></wrap>'
        root = ET.fromstring(src)
        moved = ex.hoist_li_tails(root)
        self.assertEqual(moved, 1)
        out = ''.join(ex.ser(c) for c in list(root))
        self.assertEqual(ex.structural_issues(out), [])
        self.assertEqual(ex.plain(out), 'ABtailC')

    def test_hoist_li_tails_preserves_interleaved_order(self):
        """豆包/Dola 交错嵌套场景：豆包 → A 组 → 待改进 → B 组 → Dola 必须严格保序。"""
        src = (
            '<wrap><ul>'
            '<li>豆包'
            '<ul><li>A1增长</li><li>A2交易</li></ul>'
            '<p>待改进的地方</p>'
            '<ul><li>B1反馈信号</li><li>B2生产力重心</li></ul>'
            '</li>'
            '<li>Dola</li>'
            '</ul></wrap>'
        )
        root = ET.fromstring(src)
        moved = ex.hoist_li_tails(root)
        self.assertEqual(moved, 1)
        out = ''.join(ex.ser(c) for c in list(root))
        self.assertEqual(ex.structural_issues(out), [])
        self.assertEqual(ex.plain(out), '豆包A1增长A2交易待改进的地方B1反馈信号B2生产力重心Dola')

    def test_hoist_li_tails_deep_nesting_and_leading_block(self):
        """多层嵌套交错以及 <li> 开头即块级元素时，仍不留空列表且严格保序。"""
        src = (
            '<wrap><ul>'
            '<li>外层<ul>'
            '<li>豆包<ul><li>A</li></ul><p>待改进</p><ul><li>B</li></ul></li>'
            '<li><p>段首块</p><ul><li>C</li></ul></li>'
            '</ul></li>'
            '<li>Dola</li>'
            '</ul></wrap>'
        )
        root = ET.fromstring(src)
        ex.hoist_li_tails(root)
        out = ''.join(ex.ser(c) for c in list(root))
        self.assertEqual(ex.structural_issues(out), [])
        self.assertEqual(ex.plain(out), '外层豆包A待改进B段首块CDola')
        self.assertNotIn('<li></li>', out)
        self.assertNotIn('<ul></ul>', out)

    def test_hoist_li_tails_does_not_drop_inline_tail_in_normal_li(self):
        """不含非列表块的普通 <li> 中，行内元素后的 tail 必须原样保留，不得被提前清空。"""
        src = (
            '<wrap><ul>'
            '<li>hello <b>world</b> tail</li>'
            '<li>前文<span>中段</span>后文<ul><li>子项 <code>x</code> 尾注</li></ul></li>'
            '</ul></wrap>'
        )
        root = ET.fromstring(src)
        moved = ex.hoist_li_tails(root)
        self.assertEqual(moved, 0)
        out = ''.join(ex.ser(c) for c in list(root))
        self.assertEqual(out, src[len('<wrap>'):-len('</wrap>')])

        # 同时覆盖：同一 <li> 既有行内元素+tail，后面又跟非列表块
        src2 = '<wrap><ul><li>hello <b>world</b> tail<p>块段</p>尾字<ul><li>B</li></ul></li></ul></wrap>'
        root2 = ET.fromstring(src2)
        moved2 = ex.hoist_li_tails(root2)
        self.assertEqual(moved2, 1)
        out2 = ''.join(ex.ser(c) for c in list(root2))
        self.assertEqual(ex.structural_issues(out2), [])
        self.assertEqual(ex.plain(out2), 'helloworldtail块段尾字B')

    def test_hoist_li_tails_preserves_inline_text_around_hoisted_blocks(self):
        """嵌套列表后的行内尾随文本、块级元素首项后的尾文本均不得丢失（2026-12-08 实测语境）。"""
        cases = [
            ('<wrap><ul><li>lead<ul><li>A</li></ul> tail-after <span>S</span> more<p>P</p></li><li>N</li></ul></wrap>',
             'leadAtail-afterSmorePN'),
            ('<wrap><ul><li><p>段首</p><ul><li>C</li></ul>尾</li><li>N</li></ul></wrap>',
             '段首C尾N'),
        ]
        for src, expected in cases:
            root = ET.fromstring(src)
            ex.hoist_li_tails(root)
            out = ''.join(ex.ser(c) for c in list(root))
            self.assertEqual(ex.structural_issues(out), [])
            self.assertEqual(ex.plain(out), expected)

    def test_normalize_cite_keeps_title_fallback(self):
        """跨租户 cite 保留 title 兜底，属性顺序不限；用户 cite 不动。"""
        self.assertEqual(
            ex.normalize_cite('<cite type="doc" doc-id="doxcnA" title="季度复盘"/>'),
            '<cite type="doc" doc-id="doxcnA" title="季度复盘"/>',
        )
        self.assertEqual(
            ex.normalize_cite('<cite doc-id="doxcnB"></cite>'),
            '<cite type="doc" doc-id="doxcnB"/>',
        )
        self.assertEqual(
            ex.normalize_cite('<cite title="T" doc-id="doxcnC" type="doc"/>'),
            '<cite type="doc" doc-id="doxcnC" title="T"/>',
        )
        self.assertEqual(
            ex.normalize_cite('<cite type="user" user-id="ou_1" user-name="张三"/>'),
            '<cite type="user" user-id="ou_1" user-name="张三"/>',
        )

    def test_verify_text_integrity_catches_reordering_even_with_placeholders(self):
        """即使添加了视频占位符（长度变长），错序也必须被 verify_text_integrity 拦截。"""
        body_raw = '<p>豆包</p><p>A组</p><p>待改进</p><p>B组</p><p>Dola</p>'
        good_with_ph = (
            '<p>豆包</p><p>A组</p><p>待改进</p><p>B组</p>'
            '<p>【附件：demo.mp4（跨租户无法复制，请从源文档下载）】</p><p>Dola</p>'
        )
        reordered_with_ph = (
            '<p>豆包</p><p>A组</p><p>B组</p><p>待改进</p>'
            '<p>【附件：demo.mp4（跨租户无法复制，请从源文档下载）】</p><p>Dola</p>'
        )
        ok_good, _, _, _ = ex.verify_text_integrity(body_raw, good_with_ph)
        ok_bad, msg_bad, _, _ = ex.verify_text_integrity(body_raw, reordered_with_ph)
        self.assertTrue(ok_good)
        self.assertFalse(ok_bad)
        self.assertIn('顺序', msg_bad)


class TestLarkPathWindowsPriority(unittest.TestCase):
    def test_prefers_npm_real_exe_over_path_cmd(self):
        fake_appdata = r"C:\fake\appdata"
        path_cmd = os.path.join(fake_appdata, "npm", "lark-cli.cmd")
        real_exe = os.path.join(fake_appdata, "npm", "node_modules", "@larksuite", "cli", "bin", "lark-cli.exe")

        def fake_which(name):
            return path_cmd if name in ("lark-cli", "lark-cli.cmd") else None

        def fake_isfile(p):
            return os.path.normcase(p) in (os.path.normcase(path_cmd), os.path.normcase(real_exe))

        with mock.patch.object(sys, "platform", "win32"), \
             mock.patch.dict(os.environ, {"APPDATA": fake_appdata}, clear=False), \
             mock.patch.dict(os.environ, {"LARK_CLI": ""}, clear=False), \
             mock.patch.object(_lark_path.shutil, "which", side_effect=fake_which), \
             mock.patch.object(_lark_path.os.path, "isfile", side_effect=fake_isfile):
            self.assertEqual(_lark_path.find_lark(), real_exe)

    def test_wrap_cmd_only_wraps_batch_files(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(_lark_path.wrap_cmd([r"C:\bin\lark-cli.exe", "--version"]),
                             [r"C:\bin\lark-cli.exe", "--version"])
            self.assertEqual(_lark_path.wrap_cmd([r"C:\npm\lark-cli.cmd", "--version"]),
                             ["cmd", "/c", r"C:\npm\lark-cli.cmd", "--version"])


class TestSetTitleAndTokenName(unittest.TestCase):
    def test_resolve_doc_id_supports_id_docx_and_wiki_url(self):
        self.assertEqual(set_title.resolve_doc_id("doxcnABC123"), "doxcnABC123")
        self.assertEqual(
            set_title.resolve_doc_id("https://example.feishu.cn/docx/doxcnXYZ789?from=from_copylink"),
            "doxcnXYZ789",
        )
        fake = mock.Mock(stdout='{"ok": true, "data": {"document": {"document_id": "doxcnWIKI99"}}}', stderr="")
        with mock.patch.object(set_title.subprocess, "run", return_value=fake):
            self.assertEqual(set_title.resolve_doc_id("https://example.feishu.cn/wiki/wikcnNode1"), "doxcnWIKI99")

    def test_safe_token_name_avoids_prefix_collision(self):
        a = ex.safe_token_name("img_v3_0001_aaaa")
        b = ex.safe_token_name("img_v3_0001_bbbb")
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()
