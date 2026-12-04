# AgentOS 内核

课程《计算机操作系统实现》期末大作业。以多智能体论文简报为验证场景的轻量 AgentOS 内核。

## 1 项目状态

项目已实现完成：契约层冻结，三个模块全部实现，论文简报应用与评测器可运行。

286 条测试全部通过，语句覆盖率 93%。`ruff check`、`ruff format --check`、`mypy --strict` 无问题，CI 三个必需检查在 Python 3.11 与 3.12 上全绿。简报质量经 DeepEval 的 G-Eval 方法测评，两轮均分为 4.73 与 4.87（五分制）；系统综合测评 99.87 分，结果见 `eval-results/` 与 `docx/07-测评报告.md`。

## 2 目录结构

```
agent-os/
├── README.md                 本文件，项目入口
├── pyproject.toml            包定义、依赖、pytest/ruff/mypy 配置
├── .gitignore
├── .github/
│   ├── workflows/ci.yml      持续集成工作流
│   └── pull_request_template.md  合并请求模板
├── docx/                     全部文档
├── configs/                  运行配置与策略
│   ├── kernel.yaml           内核配置样例
│   ├── permission.yaml       权限策略样例
│   ├── demo/papers.json      演示用离线语料
│   └── eval/suite.json       评测用例集
├── scripts/                  本地脚本
│   ├── check.ps1             一键质量门禁
│   ├── evaluate_digest.py    简报质量测评
│   ├── run_evaluation.py     系统测评（对照、消融、故障注入）
│   └── summarize_eval.py     测评结果汇总
├── eval-results/             测评结果
│   ├── digest-quality/       两轮测评的简报、评分与汇总
│   ├── system-evaluation/    对照、消融、内核指标与综合得分
│   └── functional/           真实接口生成记录与缺陷清单
├── src/agentos/
│   ├── core/                 冻结契约层
│   ├── exec/                 执行平面（成员 A）
│   ├── state/                状态平面（成员 B）
│   ├── control/              管控平面（成员 C）
│   ├── apps/                 演示应用与只读面板（成员 C）
│   └── eval/                 评测指标、用例集、汇总与绘图（成员 C）
└── tests/
    ├── fakes.py              测试替身
    ├── conftest.py           公共夹具
    ├── unit/                 模块单元测试
    └── integration/          集成测试与接口冻结测试
```

## 3 文档索引

| 文档 | 内容 |
| --- | --- |
| `docx/01-选题与初步设计.md` | 选题登记、设计目标、实现方案、路线选择、进度与分工 |
| `docx/02-系统评价方案.md` | 评价目标、参考工作、指标体系、评价方法、计分规则 |
| `docx/03-模块分工与边界.md` | 切分原则、模块职责、文件归属、协作规约 |
| `docx/04-接口规范.md` | 冻结接口：数据结构、异常、端口、执行语义、应用接口 |
| `docx/05-测试规范.md` | 测试分层、测试替身、覆盖矩阵、运行方式、质量门禁 |
| `docx/06-项目说明.md` | 项目介绍：定位、系统结构、核心概念、服务说明、端到端流程、使用与演示 |
| `docx/07-测评报告.md` | 系统测评：平台与方法、对照与消融、内核指标、简报质量、综合得分 |

## 4 模块与负责人

| 平面 | 包路径 | 负责人 | 主要内容 |
| --- | --- | --- | --- |
| 执行平面 | `src/agentos/exec/` | 成员 A | 模型接入、执行管理、任务调度、内核装配 |
| 状态平面 | `src/agentos/state/` | 成员 B | 状态存储、三层记忆、消息总线与共享状态 |
| 管控平面 | `src/agentos/control/`、`apps/`、`eval/` | 成员 C | 工具运行时、权限控制、简报应用、评测用例集与指标 |
| 契约层 | `src/agentos/core/` | 冻结 | 数据模型、异常、端口、配置、时钟 |

依赖方向为 `core ← state ← control ← exec ← apps`，跨模块调用只允许经过 `core/ports.py` 中的 Protocol。

## 5 环境与安装

要求 Python 3.11 或 3.12。项目根目录下执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,server,plots]"
```

附加依赖说明：

1. `server` 提供只读状态面板所需的 FastAPI 与测试客户端。
2. `plots` 提供评测绘图所需的 matplotlib。
3. `eval` 提供简报质量测评所需的 DeepEval。
4. `dev` 提供 pytest、ruff、mypy 与 YAML 类型存根。

全部依赖为纯 Python 包，无编译扩展与版本冲突，因此不提供容器化运行环境。

## 6 常用命令

```powershell
# 全量测试
.\.venv\Scripts\python.exe -m pytest -q

# 按模块执行
.\.venv\Scripts\python.exe -m pytest tests/unit/exec -q
.\.venv\Scripts\python.exe -m pytest tests/unit/state -q
.\.venv\Scripts\python.exe -m pytest tests/unit/control -q

# 代码检查
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\ruff.exe format --check src tests
.\.venv\Scripts\mypy.exe

# 一键门禁
powershell -ExecutionPolicy Bypass -File scripts/check.ps1
```

运行演示应用需要模型服务凭据：

```powershell
$env:OPENAI_API_KEY = "<key>"
$env:OPENAI_BASE_URL = "https://api.deepseek.com/v1"
.\.venv\Scripts\agentos-digest.exe --date 2026-11-08 --topic 网络安全
```

## 7 接口冻结

1. 接口规范版本为 v1.1，对应 `src/agentos/core/ports.py`。
2. `src/agentos/core/` 为冻结层，三个模块均不得修改。
3. 契约测试 `tests/integration/test_interface_contract.py` 校验实现类的端口方法与参数名，签名不符即失败。
4. 变更接口需按 `docx/04-接口规范.md` 第 8 节流程升版本，并同步修改实现、文档与契约测试。

## 8 分支与提交

1. 主干 `main` 保持可安装、可运行。
2. 成员固定分支：`feat/exec`、`feat/state`、`feat/control`。
3. 提交信息格式：`type(scope): subject`，`type` 取 `feat`、`fix`、`test`、`docs`、`refactor`、`chore`。
4. 管理员可直接向 `main` 提交；组员必须从 `feat/<scope>` 分支发起合并请求，由管理员审批后合并。
5. 合并请求需通过 `质量门禁` 检查。远程仓库为 `https://github.com/kutlia/Agent_OS.git`，保护规则见 `docx/03-模块分工与边界.md` 第 5.5 节。

## 9 持续集成

`.github/workflows/ci.yml` 定义两个作业：

| 作业 | 内容 | 当前状态 |
| --- | --- | --- |
| `质量门禁` | ruff 风格检查、格式检查、mypy、契约测试 | 全绿，作为必需检查 |
| `全量测试` | Python 3.11 与 3.12 上的全量用例，上传覆盖率产物 | 全绿，作为必需检查 |

模块完成以该模块单元测试全部通过为准，不以 CI 整体颜色为准。三个模块已全部转绿，`全量测试` 已移除 `continue-on-error` 并加入必需检查；判据见 `docx/05-测试规范.md` 第 6 节与第 7 节。
