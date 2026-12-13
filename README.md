# SOP 新版本上线前核对包

此包提供四组 24 项检查表、离线核对脚本和可复现验收材料。Markdown 与 Excel 逐项使用相同编号、分组、检查项、核对方法、责任角色、不通过处理和核对方式。所有样例及接口桩数据均为虚构。

## 使用方式

在干净副本的目录下运行。CLI 和验收脚本需要 Python 3.11 或更新版本，仅使用标准库，无安装或联网步骤。

```sh
python3 -B check_sop_release.py fixtures/pass.json
python3 -B check_sop_release.py fixtures/fail_duplicate_step_key.json
python3 -B check_sop_release.py fixtures/fail_unpublished_article.json
python3 -B check_sop_release.py fixtures/fail_proposal_status.json
python3 -B acceptance_test.py
```

三份埋错样例按设计返回退出码 1。逐条运行时应记录各自退出码。验收脚本自行核对这些预期退出码，整套通过时返回 0。归档实测的完整命令、退出码和未经改写的标准输出与标准错误见证据文件。

| 样例 | 预期退出码 | 通过 | 失败 | 人工确认 | 唯一失败项 |
| --- | ---: | ---: | ---: | ---: | --- |
| fixtures/pass.json | 0 | 11 | 0 | 13 | 无 |
| fixtures/fail_duplicate_step_key.json | 1 | 10 | 1 | 13 | D01（步骤键重复） |
| fixtures/fail_unpublished_article.json | 1 | 10 | 1 | 13 | C05（文章存在但未发布） |
| fixtures/fail_proposal_status.json | 1 | 10 | 1 | 13 | R02（提案状态不允许） |

脚本每次有效运行生成 24 项报告。每项的 `status` 为 `pass`、`fail` 或 `manual`，`reason` 解释判定。报告也包含检查方法、责任角色和不通过处理。退出码 0 表示没有自动检查失败，仍须复核所有 `manual` 项。退出码 1 表示至少一项自动检查失败。退出码 2 表示命令用法、输入格式或文件读写有问题，错误信息写到 stderr。人工签核人员按编号另行保存版本、证据和结论。

默认向 stdout 写 JSON。将报告写入新文件，或改用同格式的本地桩数据，可使用：

```sh
python3 -B check_sop_release.py fixtures/pass.json --lookups fixtures/lookups.json --output local_report.json
```

## 示例字段与对接点

本包使用 `sop-release-demo-v1` 演示格式。正式导出规范与 S6-SOPR-014 原文未提供，以下字段和类型为可替换假设。真实导出接口、正式权限、生产联调和部署未验证。

| 演示字段 | 处理方式 |
| --- | --- |
| schema_version、template_id、version | 识别演示格式及版本标识。未知格式报输入错误。版本递增由 D05 按正式规则和上一有效版本人工比对。 |
| steps[].owner_role、completion_criteria、materials、no_materials | 核对 C01–C03。材料清单须有实际非空条目。无需材料须明确为布尔 true，且不能同时列材料。 |
| steps[].kb_article_ids | 核对 C04–C05。先确认每个引用存在，再检查是否已发布。引用缺失时先修正 C04，发布状态保留待确认。 |
| steps[].step_key | 核对 D01。键须有效且在当前模板版本内唯一。 |
| form_fields[].field_key、type、required | 核对 D02–D03。演示类型词表为 text、integer、number、boolean、date、select。required 必须是 JSON 布尔值。 |
| reporting_dependencies | 核对 D04。将已申报的复盘依赖字段和当前表单的字段键对照。正式使用时由数据负责人确认依赖列表完整。 |
| change_log、improvement_proposal_ids | 核对 R01–R02。变更说明须为非空文本，关联提案须为 accepted 或 scheduled。 |

显式空数组表示来源声明无相应记录。缺少必要数组、根对象错误、未知格式等输入问题会返回 2。自动规则核对数据中的可验证事实。内容适用性、真实营业日历、现场评审、通知稿、归档及审批等仍须人工查看证据。

`lookup_stubs.StatusLookup` 声明 `article_status(id)` 和 `proposal_status(id)`，查不到时返回 `None`。`LocalStatusLookup` 读取两个本地 ID 到状态的对象映射 `articles`、`proposals`。集成时先依据已批准的正式导出规范建立转换，再将合规状态来源的适配器传给 `check_sop_release.build_report(data, checklist, lookup)`。现有脚本不包含网络实现或身份材料。

## 完整文件清单

```text
README.md                              本说明及重跑命令
MANIFEST.sha256                        其余文件的 SHA-256 完整性清单
checklist.json                         24 项主清单，供脚本读取
checklist.md                           Markdown 检查表
checklist.xlsx                         Excel 检查表
check_sop_release.py                   离线核对 CLI
lookup_stubs.py                        本地接口桩与可替换接口
acceptance_test.py                     独立验收脚本
fixtures/pass.json                     合格输入样例
fixtures/fail_duplicate_step_key.json 埋错样例：步骤键重复
fixtures/fail_unpublished_article.json 埋错样例：引用文章未发布
fixtures/fail_proposal_status.json     埋错样例：提案状态不允许
fixtures/lookups.json                  虚构的文章及提案状态映射
reports/pass.json                      合格样例原始 stdout
reports/fail_duplicate_step_key.json   步骤键样例原始 stdout
reports/fail_unpublished_article.json  文章样例原始 stdout
reports/fail_proposal_status.json      提案样例原始 stdout
evidence/commands.txt                  干净副本中实际执行的命令与输出位置
evidence/exit-codes.tsv                 实际进程退出码
evidence/acceptance.stdout.txt         独立验收原始 stdout
evidence/acceptance.stderr.txt         独立验收原始 stderr
evidence/pass.stderr.txt               合格样例原始 stderr
evidence/fail_duplicate_step_key.stderr.txt  步骤键样例原始 stderr
evidence/fail_unpublished_article.stderr.txt 文章样例原始 stderr
evidence/fail_proposal_status.stderr.txt     提案样例原始 stderr
evidence/environment.stdout.txt        系统、Python 解释器与依赖核查的实际输出
evidence/environment.stderr.txt        环境核验原始 stderr
```

空的 stderr 文件表示该次运行没有标准错误输出。校验文件完整性可在解压后的包目录运行 `sha256sum -c MANIFEST.sha256`。
