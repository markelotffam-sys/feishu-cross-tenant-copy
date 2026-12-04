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
