"""Check a fictional SOP release export offline and emit a JSON report."""
import argparse
import json
from pathlib import Path
import sys

from lookup_stubs import InputError, LocalStatusLookup, StatusLookup, read_json


ROOT = Path(__file__).resolve().parent
PROFILE = "sop-release-demo-v1"
GROUPS = {"C": "内容完整性", "E": "执行可行性", "D": "数据与系统", "R": "发布与沟通"}
EXPECTED_IDS = tuple(f"{group}{n:02}" for group in GROUPS for n in range(1, 7))
AUTO_IDS = frozenset(("C01", "C02", "C03", "C04", "C05", "D01", "D02", "D03", "D04", "R01", "R02"))
FORM_TYPES = frozenset(("text", "integer", "number", "boolean", "date", "select"))
APPROVED_PROPOSAL_STATUSES = frozenset(("accepted", "scheduled"))


def text_present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def id_present(value: object) -> bool:
    return text_present(value) and value == value.strip()


def record_list(value: object, name: str, *, allow_empty: bool = True) -> list[dict]:
    if not isinstance(value, list) or (not allow_empty and not value):
        qualifier = "" if allow_empty else "非空"
        raise InputError(f"{name} 必须是{qualifier}对象数组")
    for index, record in enumerate(value):
        if not isinstance(record, dict):
            raise InputError(f"{name}[{index}] 必须是对象")
    return value


def id_list(value: object, name: str) -> list[str]:
    if not isinstance(value, list) or any(not id_present(item) for item in value):
        raise InputError(f"{name} 必须是 ID 数组，可以明确填写 []")
    return value


def load_checklist(path: Path) -> list[dict]:
    data = read_json(path)
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise InputError("检查清单 schema_version 必须为整数 1")
    items = record_list(data.get("items"), "checklist.items")
    if tuple(item.get("id") for item in items) != EXPECTED_IDS:
        raise InputError("检查清单应依序包含 C、E、D、R 四组各六项")
    for item in items:
        item_id = item["id"]
        if item.get("group") != GROUPS[item_id[0]]:
            raise InputError(f"{item_id} 不在预期分组")
        mode = "auto" if item_id in AUTO_IDS else "manual"
        if item.get("mode") != mode:
            raise InputError(f"{item_id} 的核对方式应为 {mode}")
        for field in ("check", "method", "role", "remediation"):
            if not text_present(item.get(field)):
                raise InputError(f"{item_id} 缺少 {field}")
    return items


def material_choice_valid(step: dict) -> bool:
    materials = step.get("materials", [])
    no_materials = step.get("no_materials", False)
    if type(no_materials) is not bool or not isinstance(materials, list):
        return False
    if no_materials:
        return not materials
    return bool(materials) and all(text_present(value) for value in materials)


def step_issues(steps: list[dict]) -> list[str]:
    locations: dict[str, int] = {}
    issues = []
    for index, step in enumerate(steps):
        key = step.get("step_key")
        if not id_present(key):
            issues.append(f"steps[{index}].step_key 无有效 ID")
        elif key in locations:
            issues.append(f"steps[{index}].step_key 与 steps[{locations[key]}] 重复")
        else:
            locations[key] = index
    return issues


def check_result(issues: list[str], on_pass: str) -> tuple[str, str]:
    return ("fail", "；".join(issues)) if issues else ("pass", on_pass)


def run_rules(data: dict, lookup: StatusLookup) -> dict[str, tuple[str, str]]:
    if data.get("schema_version") != PROFILE:
        raise InputError(f"未知导出格式，schema_version 应为演示格式 {PROFILE!r}")
    for key in ("template_id", "version"):
        if not text_present(data.get(key)):
            raise InputError(f"{key} 须为非空字符串")
    steps = record_list(data.get("steps"), "steps", allow_empty=False)
    fields = record_list(data.get("form_fields"), "form_fields")
    field_keys = [field.get("field_key") for field in fields]
    if any(not id_present(key) for key in field_keys):
        raise InputError("每个 form_fields 元素须有有效的 field_key")
    if len(set(field_keys)) != len(field_keys):
        raise InputError("演示格式要求 form_fields 的 field_key 唯一")
    article_ids = sorted({
        article_id
        for i, step in enumerate(steps)
        for article_id in id_list(step.get("kb_article_ids"), f"steps[{i}].kb_article_ids")
    })
    dependencies = id_list(data.get("reporting_dependencies"), "reporting_dependencies")
    proposals = id_list(data.get("improvement_proposal_ids"), "improvement_proposal_ids")

    article_statuses = {item: lookup.article_status(item) for item in article_ids}
    missing_articles = [
        f"本地桩未找到文章 {item!r}"
        for item, status in article_statuses.items() if status is None
    ]
    unpublished_articles = [
        f"文章 {item!r} 的记录状态为 {status!r}，要求 'published'"
        for item, status in article_statuses.items() if status is not None and status != "published"
    ]
    publication = check_result(
        unpublished_articles,
        f"本地桩中 {len(article_ids)} 篇已声明文章均为 published" if article_ids
        else "输入明确声明没有文章引用",
    )
    if missing_articles and not unpublished_articles:
        publication = ("manual", "本地桩缺少部分引用，无法确认发布状态。先处理 C04。")

    proposal_issues = []
    for item in dict.fromkeys(proposals):
        status = lookup.proposal_status(item)
        if status is None:
            proposal_issues.append(f"本地桩未找到提案 {item!r}")
        elif status not in APPROVED_PROPOSAL_STATUSES:
            proposal_issues.append(f"提案 {item!r} 的记录状态为 {status!r}，要求 accepted 或 scheduled")

    type_issues = []
    required_issues = []
    for index, field in enumerate(fields):
        value = field.get("type")
        if not isinstance(value, str) or value not in FORM_TYPES:
            type_issues.append(f"form_fields[{index}].type 不在演示格式允许列表")
        if type(field.get("required")) is not bool:
            required_issues.append(f"form_fields[{index}].required 必须为 JSON 布尔值")

    return {
        "C01": check_result(
            [f"steps[{i}].owner_role 为空或无效" for i, step in enumerate(steps)
             if not text_present(step.get("owner_role"))],
            f"{len(steps)} 个步骤均填写负责角色",
        ),
        "C02": check_result(
            [f"steps[{i}].completion_criteria 为空或无效" for i, step in enumerate(steps)
             if not text_present(step.get("completion_criteria"))],
            f"{len(steps)} 个步骤均填写完成标准",
        ),
        "C03": check_result(
            [f"steps[{i}] 需要有效材料列表或明确的 no_materials=true，两者不可矛盾"
             for i, step in enumerate(steps) if not material_choice_valid(step)],
            f"{len(steps)} 个步骤均声明材料需求",
        ),
        "C04": check_result(
            missing_articles,
            f"本地桩找到全部 {len(article_ids)} 篇已声明文章" if article_ids
            else "输入明确声明没有文章引用",
        ),
        "C05": publication,
        "D01": check_result(step_issues(steps), f"{len(steps)} 个步骤 ID 均非空且唯一"),
        "D02": check_result(
            type_issues,
            f"{len(fields)} 个表单字段类型均在演示格式允许列表中" if fields
            else "输入明确声明没有表单字段",
        ),
        "D03": check_result(
            required_issues,
            f"{len(fields)} 个表单字段的 required 均为布尔值" if fields
            else "输入明确声明没有表单字段",
        ),
        "D04": check_result(
            [f"表单清单缺少复盘依赖字段 {key!r}"
             for key in dict.fromkeys(dependencies) if key not in field_keys],
            f"已申报的 {len(set(dependencies))} 个复盘依赖字段均保留" if dependencies
            else "输入明确声明没有复盘依赖字段",
        ),
        "R01": check_result(
            [] if text_present(data.get("change_log")) else ["change_log 为空或无效"],
            "change_log 有非空变更说明，内容充分性由负责人复核",
        ),
        "R02": check_result(
            proposal_issues,
            f"本地桩确认全部 {len(set(proposals))} 项关联提案为 accepted 或 scheduled"
            if proposals else "输入明确声明没有关联提案",
        ),
    }


def build_report(data: dict, checklist: list[dict], lookup: StatusLookup) -> dict:
    results = run_rules(data, lookup)
    if set(results) != AUTO_IDS:
        raise InputError("自动检查实现与清单不一致")
    items = []
    counts = {"pass": 0, "fail": 0, "manual": 0}
    for item in checklist:
        item_id = item["id"]
        if item["mode"] == "auto":
            status, reason = results[item_id]
        elif item_id == "D05":
            status = "manual"
            reason = "未提供正式 S6-SOPR-014 规则和比对证据，示例版本值仅用于演示。"
        else:
            status = "manual"
            reason = f"需要人工证据。{item['method']}"
        counts[status] += 1
        items.append({**item, "status": status, "reason": reason})
    return {
        "schema_version": 1,
        "input_profile": PROFILE,
        "template_id": data["template_id"],
        "version": data["version"],
        "summary": counts,
        "release_state": "failed_checks" if counts["fail"] else "requires_manual_confirmation",
        "items": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="演示格式 SOP JSON 文件")
    parser.add_argument(
        "--lookups", type=Path, default=ROOT / "fixtures" / "lookups.json",
        help="本地接口桩的状态映射文件（默认使用交付样例）",
    )
    parser.add_argument("--output", type=Path, help="写 UTF-8 JSON 报告（缺省为 stdout）")
    options = parser.parse_args(argv)
    checklist_path = ROOT / "checklist.json"
    try:
        report = build_report(
            read_json(options.export),
            load_checklist(checklist_path),
            LocalStatusLookup(options.lookups),
        )
        output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if options.output:
            inputs = (options.export, options.lookups, checklist_path)
            if any(options.output.resolve() == path.resolve() for path in inputs):
                raise InputError("报告输出不能覆盖输入、接口桩数据或检查清单")
            options.output.write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)
    except InputError as error:
        print(f"输入错误：{error}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError):
        print("输出错误：无法写入报告", file=sys.stderr)
        return 2
    return int(report["summary"]["fail"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
