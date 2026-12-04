---
name: feishu-cross-tenant-copy
description: 飞书跨租户文档完整誊写工具：把飞书 docx/wiki 文档从一个租户导出并重建到另一个租户，自动处理图片/画板下载与白边裁剪、<li> 嵌套上提、视频占位符替换、分批写入与纯文本完整性校验。当用户需要跨租户迁移、复制、备份飞书文档时使用。
---

# feishu-cross-tenant-copy —— 飞书跨租户文档誊写

将飞书文档从一个租户完整誊写到另一个租户。底层通过 `lark-cli`（`@larksuite/cli`）完成飞书 API 调用，纯标准库脚本（可选 Pillow 裁剪画板白边）。

## 执行流程（按顺序执行，不要跳步）

> Windows 下若 `python3` 不可用，替换为 `python` 或 `py -3`；命令路径请使用本 skill 的绝对目录。

### 0. 环境与认证检查（首次使用必跑）

```bash
python3 check-env.py
```

失败时按提示安装 `npm install -g @larksuite/cli` 并完成 `lark-cli auth login`。

### 1. 导出源文档（含资源下载、结构清洗与完整性校验）

```bash
python3 lark_doc_export.py "<源文档URL>" ./output
```

- 产出：`./output/content.xml`、`./output/title.txt`、`./output/assets/`。
- 若纯文本校验报 `❌`（内容减少）或结构校验失败，脚本会以非零状态退出——**不要继续写入**，先排查原因。
- 若提示内嵌 `<sheet>`/`<bitable>` 预警或图片走了 preview 降级，需告知用户并在写入后复核。

### 2. 分批写入目标文档

确保当前账号对目标空白文档有编辑权限（如需先清空加 `--clear`；中途某批失败可加 `--from-batch N` 续传）：

```bash
python3 lark_doc_write.py "<目标文档URL>" ./output/content.xml
```

### 3. 设置目标文档标题

支持直接传 `document_id`、`/docx/<id>` URL 或 `/wiki/<token>` URL：

```bash
python3 lark_doc_set_title.py "<目标文档URL或document_id>" @./output/title.txt
```

### 4. 回读校验与排障

写入完成后建议按 [README.md](README.md) 第 4 步回读源/目标文档比对纯文本长度；常见兼容性与排障见 [docs/known-issues.md](docs/known-issues.md)。
