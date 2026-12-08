# 橡胶材料文献检索系统 V1.1

## 许可与来源

本项目新增代码以 [MIT 许可证](LICENSE)发布；部分实现参考了 Apache-2.0 授权的上游材料，相关说明和限制见 [第三方声明](THIRD_PARTY_NOTICES.md)及 [Apache-2.0 许可文本](licenses/Apache-2.0.txt)。MIT 许可不取代上游许可义务。

本包是可独立运行的 Python 文献检索代码。OpenAlex 负责文献发现，Crossref 用于 DOI 查询和元数据补充；程序不需要大语言模型参与日常检索，也不下载 PDF。输出仅为待人工筛选的候选文献，不是已批准的材料实验数据库。

## 1. 安装

需要 macOS、Python 3.9 或以上和可访问 PyPI、OpenAlex 与 Crossref 的网络。解压后在 Finder 找到 `rubber_literature_v1_1` 文件夹，在终端输入 `cd `（含空格），把该文件夹拖进终端，按回车。随后执行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

测试使用模拟 API，不进行真实文献检索。所有命令均须在包的根目录执行。若 macOS 的 Python 显示 LibreSSL 警告，可先查看测试是否通过；如连接出现 TLS 问题，建议安装带现代 OpenSSL 的 Python 并重新创建虚拟环境。

## 2. 设置 API 信息

在 [OpenAlex 网站](https://openalex.org/) 注册并验证免费账号，获取 API key。在终端执行：

```bash
cp -n .env.example .env
open -e .env
```

在打开的文件中填入 `OPENALEX_API_KEY` 和有效的 `OPENALEX_MAILTO`、`CROSSREF_MAILTO`，保存后关闭。Crossref 免费接口不需要 key，邮箱用于礼貌访问。`.env` 包含密钥，不要发送给别人或提交到版本库；本交接包未包含原用户密钥。

使用免费个人密钥，确认账户未配置可产生额外费用的预付费或付费方案。程序遇到额度限制会停止，但程序本身无法保证账户不具有付费余额，也不会自动购买额度。API 政策可能变化，请使用前查看 [OpenAlex 文档](https://help.openalex.org/api/authentication/)及 [Crossref 文档](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication)。

## 3. 调整检索

```bash
open -e config/search_topics.yaml
open -e config/search_queries.yaml
```

`search_topics.yaml` 中每个主题的 `queries` 是检索词，`max_results` 是该主题**每个检索词**的最大获取量；`kind` 为实验文献用途或方法参考用途，并不是对文章研究类型的确认。`search_queries.yaml` 设置 `year_from`、`year_to`、超时和限速；年份写 `null` 可取消该边界。在线入口以主题文件的 `queries` 和 `max_results` 为准，旧配置中的 `queries` 仅供旧版兼容。

## 4. 运行

pilot 模式按检索词轮询，最多输出 100 篇去重候选：

```bash
.venv/bin/python scripts/search_papers.py --mode pilot --limit 100
```

full 模式保留所有按配置获取、DOI 去重后的记录：

```bash
.venv/bin/python scripts/search_papers.py --mode full
```

两种模式都实际访问 API，先按各组数量检索，再去重和选择。默认复用 `literature/state/search_state.json` 中相同参数的记录及已保存的 Crossref 响应；追加 `--refresh-completed` 会重新查询 OpenAlex。请控制检索数量和账户额度。默认输出在 `literature/v1_1/online/pilot/` 或 `literature/v1_1/online/full/`，再次运行同一模式会更新该模式的结果；需要保留历史时先复制整个输出目录或使用 `--output` 指定新目录。

```bash
open literature/v1_1/online/pilot/candidate_papers.csv
open literature/v1_1/online/pilot/search_report.md
```

结果目录还包含全部去重记录、按用途分表、疑似重复清单、逐词覆盖 CSV 和 `summary.json`。题名相近但 DOI 不同的记录只标记供人工审核；缺 DOI 的记录不会自动合并。`not_found_crossref` 不代表 DOI 一定无效；`not_checked` 表示未能从缓存确认。缺摘要或 PDF 链接不会导致删除。`article` 也不排除综述，须人工审核。

## 5. 离线回放与历史数据

代码包**不含**历史文献数据或原始 API 响应。离线回放默认需要先取得原项目中的 `literature/raw_api/` 以及 `literature/v1_0_backup/search_state.json`，按相同相对路径放入本包。对比报告还需要 `literature/v1_0_backup/candidate_papers.csv`。数据可能含摘要、邮箱或其他需审慎共享的内容，请由原项目负责人确认分享范围；不要复制 `.env`。

数据齐备后：

```bash
.venv/bin/python scripts/replay_v11.py --mode pilot --limit 100
.venv/bin/python scripts/replay_v11.py --mode full
mkdir -p reports
.venv/bin/python scripts/compare_v11.py
open reports/v1_1_comparison.md
```

离线回放不会联网，找不到原始响应或对应状态时会报错。回放脚本会按查询匹配 `raw_api/openalex` 下所有运行目录，若同一检索词有多次历史运行，应先由负责人确认选用的原始批次，避免重复计入；勿改动原始证据。

## 6. 测试与已知限制

`.venv/bin/python -m pytest -q` 覆盖基础去重、摘要还原、轮询、模拟在线入口与缓存、分页遇限时保留已取得记录。最近一次交付前运行结果见 `交接说明.md`。模拟测试不能证明接收者的网络、账号、额度或未来 API 版本可用。

历史状态缓存与原始响应都可能包含未公开的联系信息；转交前应检查。程序不自动进行综述排除、全文评价、实验数据抽取或人类审核。Crossref 的部分摘要可能受版权保护，分享时应遵守来源规定。
