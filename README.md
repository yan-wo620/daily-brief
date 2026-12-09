# 全球要闻 · 个人情报简报（PWA + GitHub Actions + DeepSeek）

面向个人的三时段全球政经、顶级记者、A股科技/AI/半导体基金、GitHub 热门开源与科技大厂动态（CEO 发言、优惠政策、额度重置）自动简报工具。

## 定时与费用设计

- **云端执行时间（北京时间）**：`05:35`（晨报 06:00 档）、`12:35`（午报 13:00 档）、`19:35`（晚报 20:00 档）
- **精准命中 DeepSeek 5 折空闲时段**：工作日 09:00–12:00 与 14:00–18:00 为高峰，其余时段及周末/节假日全天 5 折。默认调用 `deepseek-flash`（自动回退 `deepseek-chat`），每天 3 期月成本约 2–4 元人民币。
- **零第三方依赖**：抓取与编审全使用 Python 3 标准库，前端为纯静态深色极简 PWA（直接托管在 `docs/`）。

---

## 3 分钟上线到安卓手机（GitHub Pages 方案 A）

### 1. 创建公开 GitHub 仓库并推送代码
在 GitHub 新建一个 **Public** 仓库（例如 `daily-brief`），然后在 `E:\项目\daily-brief` 执行：

```powershell
cd E:\项目\daily-brief
git init
git branch -M main
git add .
git commit -m "init: daily brief PWA and pipeline"
git remote add origin https://github.com/<你的用户名>/daily-brief.git
git push -u origin main
```

### 2. 配置 DeepSeek API Key（不进代码，安全存于 Secrets）
进入仓库页面 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**：
- Name：`DEEPSEEK_API_KEY`
- Secret：填入你的 DeepSeek API Key

*(可选：如果想切换模型，在同页 Variables  tab 新增 `DEEPSEEK_MODEL`，默认 `deepseek-flash`，也可改为 `deepseek-v4-pro` 或 `deepseek-chat`。)*

### 3. 开启 GitHub Pages
进入仓库页面 → **Settings** → **Pages**：
- Source 选择 **Deploy from a branch**
- Branch 选择 **`main`**，目录选择 **`/docs`** → 点 **Save**
- 等待约 1 分钟，页面顶部会出现你的专属网址：`https://<你的用户名>.github.io/daily-brief/`

### 4. 手动触发第一期正式 DeepSeek 简报
进入仓库 **Actions** → 左侧点 **Daily Brief Generator** → 点 **Run workflow** → 选 `auto`（或指定 `morning`/`noon`/`evening`）→ 约 30–60 秒完成，自动写回 `docs/data/` 并刷新网页。

### 5. 安卓手机添加到主屏幕（像原生 App 一样使用）
1. 用安卓手机 **Chrome** 或 **Edge** 打开你的 GitHub Pages 网址。
2. 点击页面顶部弹出的「安装」提示，或点浏览器右上角菜单 → **「添加到主屏幕」/「安装应用」**。
3. 桌面会出现「全球要闻」深色图标，点开全屏无地址栏，随时切换 06:00 / 13:00 / 20:00 三档与历史日期。

---

## 日常微调信源

所有记者、媒体、大厂博客、GitHub 与政策追踪源都在 [`config/sources.json`](config/sources.json) 中，直接在 GitHub 网页或本地修改推送即可生效。

## 本地测试命令

```powershell
# 运行单元测试
python tests/test_pipeline.py

# 使用 DeepSeek API 本地生成一期（需先设置 $env:DEEPSEEK_API_KEY）
python scripts/generate_brief.py --slot auto

# 无 Key 本地直出预览（验证抓取与前端渲染）
python scripts/generate_brief.py --slot auto --allow-fallback

# 本地预览手机网页
python -m http.server 8765 -d docs
```
