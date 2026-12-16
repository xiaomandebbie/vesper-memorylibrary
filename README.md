# Vesper Memory Library

一个把两个人的聊天、记忆和重要日子收进「私人图书馆」的完整 Web 项目。

GitHub：<https://github.com/xiaomandebbie/vesper-memorylibrary>

项目包含 3D 皮革书架、读者证、记忆库、原文检索明信片、倒计时、记忆可视化，以及只有馆主可以进入的「馆长日志」。界面面向手机和桌面，后端使用 Flask + SQLite，数据完全留在自己的服务器上。

> 当前仓库是**可运行的代码框架 + 合成演示数据**。不包含任何真实聊天原文、真实记忆、个人姓名、邮箱、API Key 或生产服务器地址。演示里的读者、记忆、聊天和日期全部是为本仓库生成的虚构内容。

![记忆图书馆 3D 书架](docs/screenshots/home.jpg)

![馆长日志](docs/screenshots/curator-log.jpg)

![关键词网络](docs/screenshots/keyword-network.jpg)

![对话原文反馈](docs/screenshots/chat-feedback.jpg)

## 功能

- **3D 书架**：Three.js 皮革书架，桌面与手机尺寸自适应，支持拖动、书脊提示、打开书册和读者证。
- **读者证**：两位读者的称呼、颜色、手写字体、头像、收藏和读者证编号。
- **记忆库**：新增、编辑、删除、标签、搜索、批注、修订记录、封存与恢复。
- **记忆手册**：三本记忆手册、今日记忆浮现、记忆页的翻页/批注/收藏。
- **聊天原文**：明信片式对话原文页，支持原文全文检索；配置 Embedding 后可切换语义检索。
- **对话反馈**：检索结果可以标记“相关 / 不相关”，反馈会缓慢修正对应记忆及其一级相关记忆的自动权重。
- **定位原句**：从记忆跳到聊天原文，并定位到支撑这条记忆的消息上下文。
- **倒计时**：纪念日、节日和自定义事件。
- **记忆可视化**：聊天量、发言比例、按月分布、时段分布、消息类型等。
- **关键词网络**：记忆可视化第二页，展示已审核记忆的标签共现网络；支持悬停详情、点击展开邻居和深度滑杆。关键词连接度也参与“心动书单”的每日推荐权重。
- **记忆权重成长**：查看、搜索命中、对话反馈会缓慢增加有效权重，并向共享标签的一级相关记忆传播；手动权重仍可在编辑页调整为 1–10，自动修正不会覆盖手动值。
- **首屏轻量与按需加载**：首页只下发记忆摘要；记忆库全文索引在打开记忆库时按需加载，完整故事、批注和修改记录在打开记忆时加载。关键词网络在 Web Worker 中计算布局，不阻塞主线程。
- **PWA 主屏幕模式**：提供 Web App Manifest、192/512 图标、maskable 图标和 Service Worker；添加到主屏幕后以 standalone 方式打开，不显示浏览器地址栏和底部浏览器工具栏。Service Worker 只缓存静态资源，不缓存登录态、记忆数据和聊天数据。
- **馆长日志**：邀请、封存记录、阅览者记录、站点设置、称呼设置和可选的本机微信更新任务。
- **可选 AI**：配置 SiliconFlow API 后启用记忆与聊天片段的语义向量；不配置时使用 SQLite 全文检索，基础功能仍然可用。
- **开袋即食**：仓库自带可重复运行的合成演示数据生成脚本。

## 技术栈

| 层 | 技术 |
| --- | --- |
| Web | Flask 3、Jinja、原生 HTML/CSS/JS |
| 数据库 | SQLite、FTS5（trigram） |
| 3D / 图谱 | Three.js 165、d3-force 3（均已本地打包） |
| 图像 | Pillow（可选封面生成） |
| 生产 | Gunicorn，可接 Caddy / Nginx |
| AI（可选） | SiliconFlow Embedding API |

## 目录

```text
.
├── app.py                     Flask 应用、路由、认证、管理页、管理 API
├── prototype_data.py          记忆、读者、书架、统计等数据聚合
├── chat_search.py             聊天全文 / 语义检索
├── chat_stats.py              可视化统计
├── schema.sql                 记忆库表结构和默认索引
├── chat_schema.sql            聊天索引表结构
├── shelf_book_styles.json     3D 书册皮革样式
├── templates/                 登录、邀请、馆长日志、聊天明信片等页面
├── prototype/                 3D 书架、记忆手册、主页脚本与本地素材
├── scripts/                   导入、提取、向量化、演示数据、更新脚本
├── tests/                     单元测试与路由测试
└── docs/                      架构说明和截图
```

## 快速开始

需要 Python 3.11+。

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

`.env` 里的 `SECRET_KEY` 留空时，应用会为本地数据目录自动生成一个持久密钥；生产环境建议显式填写。

### 方式 A：先跑合成演示库（推荐第一次体验）

```bash
python scripts/seed_demo.py
python app.py
```

打开 <http://127.0.0.1:8001>，使用演示账号登录：

| 角色 | 邮箱 | 密码 |
| --- | --- | --- |
| 馆主 | `owner@example.com` | `demo-password` |
| 搭档 | `partner@example.com` | `demo-password` |

> `seed_demo.py` 会重建 `data/memory.db`、`data/chat.db` 和 `data/chat_stats.json`。第一次体验后请立刻在「馆长日志 → 称呼」里更换演示密码和称呼。

### 方式 B：从空库开始

不要运行演示种子脚本，直接：

```bash
python app.py
```

打开 <http://127.0.0.1:8001>，系统会进入 `/setup` 初始化馆主账号。登录后从「馆长日志 → 邀请」生成邀请链接，让另一位读者加入。

### 开启对话原文的向量语义检索

公开仓库**有意不包含** API Key，`seed_demo.py` 也只生成原文/FTS 数据，不生成向量。因此全新 Demo 的「对话原文」默认显示“关键词匹配”，这是预期行为，不是检索代码失效。

要开启向量语义：

1. 在 `.env` 填入你自己的 `SILICONFLOW_API_KEY`。
2. 如果刚跑过 `seed_demo.py`，再执行：

   ```bash
   python scripts/embed_chat.py
   python scripts/embed_memories.py
   ```

3. 重启应用。
4. 打开「馆长日志 → 更新」确认：
   - `语义检索：已开启`
   - `对话原文语义索引：N / N 个片段`
5. 回到「对话原文」，搜索结果底部应显示“语义 + 原文排序”。

如果馆长页显示 API Key 已开启但索引为 `0 / N`，说明还没有生成向量，执行 `scripts/embed_chat.py`；如果显示“语义请求暂不可用”，说明当次查询向量请求失败（网络、额度或服务端错误），可查看服务日志。

## 权重与反馈

- **手动权重**：记忆编辑页和阅读器编辑面板都提供 1–10 的手动权重。人类随时可以调高或调低。
- **自动修正**：有效权重 = 手动权重 + 自动修正，封顶 10。自动修正来自查看次数、搜索命中次数和对话反馈得分，使用对数增长，越往后每次影响越小。
- **相关记忆**：自动修正会按共享标签向一级相关记忆传播一小部分，避免只有被点开的那本书记得更多。
- **查看次数**：在记忆详情页或书架里打开一条记忆会累计一次。
- **搜索命中**：记忆库检索结果会为命中的记忆累计；对话原文检索到、并且关联到某条记忆的片段也会累计。
- **对话反馈**：对话原文的每个检索结果都有“相关 / 不相关”按钮。相关会增加关联记忆的自动修正，不相关会降低；反馈同时记录在活动日志中。
- **心动书单**：每日权重先使用有效权重，再叠加关键词连接度；因此查看、搜索、反馈和关键词网络都会影响下一次每日上新。

## 环境变量

| 变量 | 用途 | 默认 |
| --- | --- | --- |
| `APP_TITLE` | 站点标题 | `记忆图书馆` |
| `APP_SUBTITLE` | 站点副标题 | `私人阅读室` |
| `STORY_SINCE` | 故事起始日 | `2026-01-01` |
| `SECRET_KEY` | Flask session 签名密钥 | 本地自动生成 |
| `SETUP_CODE` | 可选的首个馆主初始化码 | 空 |
| `DATA_DIR` | 数据目录 | `./data` |
| `DATABASE` | 记忆库路径 | `DATA_DIR/memory.db` |
| `CHAT_DATABASE` | 聊天索引路径 | `DATA_DIR/chat.db` |
| `SILICONFLOW_API_KEY` | 可选，语义向量 API Key | 空（关闭语义检索） |
| `SILICONFLOW_BASE_URL` | Embedding API 地址 | `https://api.siliconflow.cn/v1` |
| `SILICONFLOW_EMBEDDING_MODEL` | Embedding 模型 | `BAAI/bge-m3` |
| `ALLOWED_HOSTS` | 允许访问的应用 Host 白名单（逗号分隔）；留空不启用 | 空 |
| `SESSION_COOKIE_NAME` | Session Cookie 名称；建议使用 `__Host-` 前缀并配合 HTTPS | `memory_library_session` |
| `SESSION_COOKIE_SECURE` | 仅通过 HTTPS 发送 Session Cookie | `0` |
| `MEMORY_SSH_HOST` / `MEMORY_SSH_PORT` | 可选的桌面更新器远程主机 | 空 / `22` |
| `MEMORY_REMOTE_DIR` | 可选的远程部署目录 | `/opt/memory-library` |
| `MEMORY_WECHAT_TOOLS_DIR` | 可选的 WeChat 工具目录 | 仓库根目录 |

`.env` 不应提交进 Git。生产环境把 `SESSION_COOKIE_SECURE=1` 打开，并让站点只通过 HTTPS 访问。

如果站点放在子域名上，建议同时做三层隔离：

1. 反向代理只写该子域名的独立 vhost 和独立证书，不改主域名配置；
2. 设置 `ALLOWED_HOSTS=该子域名`，让应用直接拒绝其他 Host（可在列表里保留本机健康检查地址）；
3. 把 `SESSION_COOKIE_NAME` 设为 `__Host-` 前缀名称，例如 `__Host-memory-session`，并保持 `SESSION_COOKIE_SECURE=1`。浏览器会强制它只用于当前精确主机、必须 Secure、且不能带 Domain。

`__Host-` 前缀会让旧 Cookie 失效，升级后需要重新登录一次。

## 数据与隐私

- 仓库不含真实数据库、聊天原文、真实记忆、个人姓名、个人邮箱、API Key 或生产地址。
- `data/` 默认被 `.gitignore` 忽略；所有 SQLite 数据、上传文件和生成报告都留在本机。
- 演示用户是 `owner@example.com` / `partner@example.com`，称呼是“读者甲/读者乙”，可自行修改。
- 开启 `SILICONFLOW_API_KEY` 后，检索文本会发送到配置的 Embedding 服务；如果不希望数据离开自己的机器，请保持 Key 为空。
- 微信原文导入、语义向量和桌面更新器都是可选组件；它们需要的真实数据不在本仓库里。

## 可选：导入真实聊天

项目不附带微信数据库。要使用聊天原文功能，需要自己准备解密后的本地聊天导出，然后运行：

```bash
python scripts/import_chat.py \
  --source-dir ./wechat-report/data/decrypted/Multi \
  --output ./data/chat.db \
  --talker wxid_你的对象 \
  --target-name 对方 \
  --owner-label 读者甲 \
  --partner-label 读者乙
```

聊天索引只写入指定的单个会话。脚本不会把其他会话导入网站数据库。真实微信导出目录不要提交进 Git。

导入后可以继续使用：

- `scripts/extract_memories.py`：用 AI 从聊天中提取记忆候选（需要自己的 API Key）。
- `scripts/import_memory_candidates.py`：把候选导入记忆库。
- `scripts/embed_chat.py` / `scripts/embed_memories.py`：生成语义向量。
- `scripts/build_chat_stats.py`：更新可视化统计。

完整的手工流程见 `docs/ARCHITECTURE.md`。

## 可选：桌面更新器

「馆长日志 → 更新」提供一个可选的 Windows 更新流程，用于从本机微信数据更新聊天索引和记忆。它不随仓库附带微信解密工具，也不会预填任何主机或路径。使用前请设置：

```env
MEMORY_SSH_HOST=your-server
MEMORY_SSH_PORT=22
MEMORY_REMOTE_DIR=/opt/memory-library
MEMORY_WECHAT_TOOLS_DIR=path-to-wechat-report
```

相关脚本：

- `scripts/update_wechat_local.py`
- `scripts/wechat_update_listener.py`
- `scripts/wechat_update_job.py`
- `scripts/install_wechat_listener.ps1`

## 生产运行

```bash
gunicorn -w 2 -b 127.0.0.1:8008 wsgi:app
```

建议把 Gunicorn 放在 HTTPS 反向代理后面，并把 `DATA_DIR`、`DATABASE`、`CHAT_DATABASE` 指向 web 根目录之外。`instance/`、`data/`、`.env` 不要暴露。

服务器启动时会自动初始化表结构，并尝试预热聊天语义缓存。没有配置 Embedding Key 时，语义缓存会自动回退到关键词 / FTS 检索。

## 测试

```bash
python -m unittest discover tests
```

当前测试覆盖登录、初始化、记忆 CRUD、聊天检索、馆长日志、协议、压缩、缓存、摘要/全文索引载荷、Host 白名单和 PWA 资源。

## 后续方向

- 增加 Docker Compose / 一键部署脚本和 CI。
- 为演示数据增加更完整的导入、导出和备份工具。
- 继续做手机端性能与可访问性优化。
- 增加英文 README 和更多截图。

完整的第一版施工记录与下一步计划见维护文档；架构细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 授权

- 代码：MIT，见 [LICENSE](LICENSE)。
- 第三方依赖、字体的授权与演示素材说明见 [NOTICE.md](NOTICE.md)。
- 仓库中的演示封面、贴图、字体和视频素材请在再分发前按 `NOTICE.md` 核对授权；如果用于商业产品，建议替换为自己的素材。
