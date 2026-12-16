# 持续集成（CI）报告

## 工作流文件

路径：`.github/workflows/ci.yml`（已创建并通过 YAML 语法校验）。

```yaml
# 工作流名称：在 GitHub Actions 的 Actions 页面显示
name: Python Project CI

# 触发条件：
# - 向 main 或 lab3-impl 分支推送代码时自动运行
# - 有人向 main 分支发起 Pull Request 时自动运行
on:
  push:
    branches: [ main, lab3-impl ]
  pull_request:
    branches: [ main ]

# 工作流包含的任务
jobs:
  build-and-test:
    # 运行环境：最新 Ubuntu
    runs-on: ubuntu-latest
    # 最小权限：仅读取仓库内容
    permissions:
      contents: read

    steps:
      # 1. 检出仓库代码
      - name: Checkout repository
        uses: actions/checkout@v4

      # 2. 配置 Python 3.12（与项目开发/运行版本一致）
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      # 3. 打印当前 Python 版本，便于排查环境问题
      - name: Show Python version
        run: python --version

      # 4. 运行项目全部单元测试（零第三方依赖，使用标准库 unittest）
      - name: Run unit tests
        run: |
          python -m unittest discover -s tests -v
```

## 关键配置说明

- **触发条件**：`push` 到 `main` / `lab3-impl` 分支或向 `main` 发起 `pull_request` 时触发。
- **运行环境**：`ubuntu-latest`，通过 `actions/setup-python@v5` 安装 Python 3.12。
- **主要步骤**：`actions/checkout@v4` 检出代码 → 配置 Python → 打印版本 → `python -m unittest discover -s tests -v` 执行 `tests/` 下全部 236 个单元测试。
- **依赖说明**：项目运行时零第三方依赖，CI 无需 `pip install`。

## 本地验证

- YAML 已用 PyYAML 解析校验，`name`、`on`、`jobs` 结构正确。
- 与 CI 相同的命令在本地运行通过：`Ran 236 tests ... OK`（见 `test/unit/full_suite_output.txt`）。

## GitHub Actions 运行截图

**待补充**：CI 文件尚未推送到 GitHub 仓库（需用户确认后执行 `git push`），因此尚未产生 Actions 运行记录与截图。推送后请前往仓库 **Actions** 标签页打开 `Python Project CI` 运行记录，截取清晰显示工作流名称、触发事件及所有步骤绿色对勾的截图，放入本目录（例如 `actions-success.png`）。
