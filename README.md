# Feishu Cross-Tenant Document Copy — 飞书跨租户文档誊写工具

将飞书文档从一个租户完整誊写到另一个租户的工具集。自动处理跨租户复制的各种兼容性问题（画板、内嵌表格、视频附件、权限限制等），确保内容尽可能完整迁移。

## 适用场景

- 跨租户飞书文档迁移与备份
- 需要保留格式、表格、图片、引用的文档迁移

---

## 环境与版本要求

### 工具版本

| 工具 | 最低版本 | 推荐版本 | 用途 |
|------|----------|----------|------|
| **lark-cli** | 1.0.90 | 1.0.96+ | 飞书 API 命令行客户端（核心依赖） |
| **Python** | 3.8 | 3.9+ | 运行脚本 |
| **Pillow** | 9.0（可选） | 11.0+ | 裁剪画板导出图片的白边 |
| **Node.js** | 18（仅安装时需要） | 24+ | 安装 lark-cli |
| **npm** | 9（仅安装时需要） | 11+ | 安装 lark-cli |

> 本工具是**纯命令行工具**，不依赖任何 AI 模型或 MCP 服务。所有飞书 API 调用通过 lark-cli 完成。

### 飞书 OpenAPI 版本

| API 端点 | 版本 | 用途 |
|----------|------|------|
| `docx/v1/documents/{id}/blocks` | v1 | 读取文档全部块（GET） |
| `docx/v1/documents/{id}/blocks/{id}` | v1 | 修改文档标题（PATCH） |
| `docx/v1/documents/{id}/blocks/batch_update` | v1 | 批量写入文档块（POST） |
| `docx/v1/documents/{id}/media/{token}` | v1 | 下载/预览文档素材 |
| `sheets/v3/spreadsheets/{token}/sheets/{id}` | v3 | 读取内嵌电子表格数据 |

> 这些是飞书开放平台的标准 API，v1/v3 版本稳定。lark-cli 封装了这些 API 的调用。
> 详细 API 文档：https://open.feishu.cn/document/server-docs/docs/docs/docx-v1/docx-overview

> **注意**：本工具不依赖任何 AI 模型（如 LLM、MCP 服务等）。所有飞书 API 调用通过 lark-cli 命令行完成。

### 安装命令汇总

```bash
# 1. 安装 Node.js（如果还没有）
#    macOS: brew install node
#    其他: https://nodejs.org

# 2. 安装 lark-cli
npm install -g @larksuite/cli

# 3. 安装 Python 依赖（可选）
pip install Pillow

# 4. 验证
lark-cli --version    # 预期 >= 1.0.90
python3 --version     # 预期 >= 3.8
```

---

## 前置条件（必须全部满足）

### 1. 安装 lark-cli

这是本工具唯一依赖的飞书客户端（**不是 MCP，是命令行工具**）。

```bash
# 安装
npm install -g @larksuite/cli

# 验证安装
lark-cli --version
```

> 如果 `npm` 不可用，参考 [lark-cli 官方文档](https://open.feishu.cn) 获取其他安装方式。

### 2. 完成 lark-cli 用户认证

```bash
lark-cli auth login
```

认证流程会打开浏览器，用你的飞书账号授权。认证完成后验证：

```bash
lark-cli auth status
```

预期输出中 `identity.user.status` 为 `ready` 或 `needs_refresh`（会自动刷新）。

> **注意**：你需要用**源文档所在租户的账号**认证。如果要写入另一个租户的目标文档，目标租户的账号也需要能访问该文档（见下方权限说明）。

### 3. 安装 Python 3.8+

```bash
python3 --version
```

可选安装 Pillow（用于自动裁剪画板导出图片的白边）：

```bash
pip install Pillow
```

> 没有 Pillow 也能用，只是画板图片不会自动裁剪白边。

### 4. 确认 lark-cli 路径

脚本会自动探测 lark-cli 安装路径（支持 macOS / Windows），通常**不需要手动配置**。

如果探测失败，设置 `LARK_CLI` 环境变量指向实际安装路径：

```bash
# macOS / Linux（bash/zsh）
export LARK_CLI="$(which lark-cli)"

# Windows CMD
set LARK_CLI=C:\Users\你的用户名\AppData\Roaming\npm\lark-cli.cmd

# Windows PowerShell
$env:LARK_CLI = "C:\Users\你的用户名\AppData\Roaming\npm\lark-cli.cmd"
```

---

## 权限要求

### 源文档（读取）

当前认证账号需要对源文档有**阅读权限**。如果源文档开了「禁止下载/导出」，图片会通过 preview 降级获取（可能带防泄漏水印），但正文和结构不受影响。

### 目标文档（写入）

在目标租户创建一个**空文档**，并确保当前认证账号有**可编辑权限**。

**操作步骤**：
1. 在目标租户的飞书中新建一个空白文档
2. 点击右上角「分享」→ 添加协作者（输入你的飞书账号）→ 权限设为「可编辑」
3. 复制文档 URL 备用

> **为什么必须是空文档**：写入工具使用 `append` 模式追加内容。如果目标文档已有内容，新内容会追加到末尾而不是替换。需要先清空时用 `--clear` 参数（会连标题一起重置）。

---

## 使用流程

> Windows 用户：若命令行中 `python3` 不可用，请改用 `python`（安装 Python 时勾选 "Add to PATH"）。下文命令均写 `python3`，两者等价。

### 第 0 步：初始化检查（首次使用必跑）

```bash
python3 check-env.py
```

**预期输出**：
```
==================================================
  飞书跨租户文档誊写工具 - 环境检查
==================================================

【1/5】lark-cli 安装
  ✅ lark-cli 已安装 | lark-cli version 1.0.96
【2/5】Python 版本
  ✅ Python 已安装 | 3.9.6
【3/5】Pillow（可选）
  ✅ Pillow 已安装 | 11.3.0
【4/5】lark-cli 认证
  ✅ 用户认证 | 用户名 | ready
【5/5】磁盘空间
  ✅ 磁盘空间 | XXXXX MB 可用

  ✅ 所有检查通过，可以开始使用
==================================================
```

> 注：磁盘空间检查已使用跨平台 `shutil.disk_usage()`，Windows / macOS / Linux 均可正常显示。

**如果有 ❌**：按提示解决后重跑。常见问题：
- lark-cli 未安装 → `npm install -g @larksuite/cli`
- 认证失败 → `lark-cli auth login`
- lark-cli 路径不对 → 设置 `LARK_CLI` 环境变量（见上文「确认 lark-cli 路径」）

### 第 1 步：导出源文档

```bash
python3 lark_doc_export.py "https://源文档URL" ./output
```

**预期输出**：
```
展平 N 处 | 正文 XXXXX 字符
纯文本校验: 源 XXXX / 稿 XXXX → ✅ 一致
结构校验: ✅ 通过
标题: [文档标题]
写入: python3 lark_doc_write.py <目标URL> ./output/content.xml
```

**如果看到 ⚠️ 警告**：
- `含内嵌电子表格 N 个` → 写入后需要手动重建（见 known-issues.md）
- `素材降级: N 个` → 有图片走了 preview 通道（可能带水印），需抽查确认
- `替换了 N 个视频/附件为占位符` → 视频跨租户不可复制，已替换为文字说明
- `上提 li 内嵌套列表后的块: N 处` → 自动修复了服务端会丢内容的结构

**如果校验失败**（`❌`）：不要继续写入，先检查错误信息。

### 第 2 步：写入目标文档

```bash
python3 lark_doc_write.py "https://目标文档URL" ./output/content.xml
```

**预期输出**：
```
顶层块 XX 个 / 共 XXXXX 字符 → 分 X 批（每批上限 6000 字符、120 块）
  第 1/X 批（块 0~XX，XXXXX 字符）: success
  第 2/X 批（块 XX~XX，XXXXX 字符）: success
  ...
```

**如果某批失败**：
- `4000030 Block relationship validation failed` → 检查是否有未替换的视频/附件 token
- `degrade_code=2113 Sheet content copy failed` → 内嵌表格复制失败，记下位置后续重建
- `partial_success` → 部分内容成功，检查 warnings 了解哪些被丢弃

**如果需要先清空目标文档**：
```bash
python3 lark_doc_write.py "https://目标文档URL" ./output/content.xml --clear
```

### 第 3 步：设置标题

```bash
python3 lark_doc_set_title.py <document_id> @./output/title.txt
```

> `document_id` 获取方式：
> - 从文档 URL 中提取（如 `https://xxx.feishu.cn/docx/ABC123` 中的 `ABC123`）
> - 或运行 `lark-cli docs +fetch --doc "URL" --detail with-ids` 查看 `document_id`

**预期输出**：`✅ 标题已设置：[文档标题]`

### 第 4 步：校验（强烈建议）

用 lark-cli 回读目标文档，与源文档比对：

```bash
# 回读源文档和目标文档（在当前目录生成两个 json）
lark-cli docs +fetch --doc "https://源文档URL" --detail full --as user > source.json
lark-cli docs +fetch --doc "https://目标文档URL" --detail full --as user > target.json

# 比对纯文本长度
python3 -c "
import json, re
src = json.load(open('source.json', encoding='utf-8'))['data']['document']['content']
tgt = json.load(open('target.json', encoding='utf-8'))['data']['document']['content']
def plain(x):
    x = re.sub(r'<[^>]+>', '', x)
    return re.sub(r'\s+', '', x)
a, b = plain(src), plain(tgt)
print(f'源: {len(a)} 字符 / 目标: {len(b)} 字符 / 差: {len(b)-len(a)}')
"
```

> macOS / Linux 直接在终端运行；Windows 建议在 Git Bash 中运行本段。

**判断标准**：
- 差值 = 0 → ✅ 完美复制
- 差值 > 0 且 ≈ 重建表格/占位符文字量 → ✅ 正常
- 差值 < 0 → ⚠️ 有内容丢失，需排查

---

## 自动处理的兼容性问题

| 问题 | 处理方式 | 影响 |
|------|----------|------|
| 画板（whiteboard） | 导出为图片（自动裁剪白边） | 不可编辑 |
| 图片 token 跨租户不可用 | 下载到本地再上传 | 无 |
| 禁导出文档的图片 | 回退 `media-preview` | 可能带水印 |
| `<li>` 内嵌套列表后的块被静默丢弃 | 自动上提到列表外层 | 缩进可能变化 |
| `<p>` 内嵌块级元素 | 自动展平 | 无 |
| 视频/附件 `<source>` | 替换为占位符 | 丢失视频内容 |
| 标题双重转义 / 带标签 | 自动清理 | 无 |
| 单请求过大导致静默丢块 | 分批写入 | 无 |

## 已知限制

| 类型 | 说明 | 影响程度 |
|------|------|----------|
| 内嵌电子表格 `<sheet>` | 可能复制失败，需读数据重建 | 中（可修复） |
| 内嵌多维表格 `<bitable>` | 同上 | 中（可修复） |
| 群聊卡片 `<chat_card>` | 跨租户无法分享 | 低（仅丢失卡片） |
| 视频/大附件 | 跨租户 token 不可复用 | 中（替换为占位符） |
| 评论、@提醒 | 不迁移 | 低 |
| 封面图 | 不迁移 | 低 |
| 链接预览卡片 | 可能退化为普通超链接 | 低 |

---

## 脚本说明

| 脚本 | 作用 | 关键参数 |
|------|------|----------|
| `check-env.py` | 环境检查（首次使用必跑） | 无参数 |
| `lark_doc_export.py` | 拉取源文档 → 导出资源 → 清洗 XML → 展平/上提 → 双重校验 | `源URL 输出目录` |
| `lark_doc_write.py` | 分批写入目标文档 | `目标URL content.xml [--clear] [--maxchars N]` |
| `lark_doc_set_title.py` | 设置文档标题 | `document_id 标题或@文件` |

## 详细问题排查

见 [docs/known-issues.md](docs/known-issues.md)。
