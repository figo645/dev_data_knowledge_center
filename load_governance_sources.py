#!/usr/bin/env python3
"""Load the supplied CMMI meeting, knowledge-governance and user-account ledgers."""
import csv
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
MEETING_SOURCE = Path("/Users/xuchenfei/Downloads/2026年4-7月会议CMMI3.0评估台账（最终版）.xlsx")
KNOWLEDGE_SOURCE = Path("/Users/xuchenfei/Downloads/沃尔沃数字化研发知识库治理台账.xlsx")
USER_SOURCE = Path("/Users/xuchenfei/Documents/咨询/百度云同步盘/#网盘同步资料/2022项目/Volvo项目资料/2025员工账户治理/用户列表_20251031135500.xls")
MEETING_UPLOAD_ID = "source_cmmi_meeting_ledger_202604_202607"
KNOWLEDGE_UPLOAD_ID = "source_knowledge_governance_ledger"


def sql(command):
    subprocess.run([PSQL, DATABASE_URL, "-v", "ON_ERROR_STOP=1", "-c", command], check=True)


def clean(value):
    return "" if pd.isna(value) else str(value).strip()


def timestamp(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(parsed) else parsed.to_pydatetime()


def score(value, minimum=0):
    try:
        raw = float(value)
    except (TypeError, ValueError):
        raw = minimum
    raw /= 2
    return round(min(5, max(minimum, raw)), 1)


def scaled_score(value):
    try:
        raw = float(value)
    except (TypeError, ValueError):
        return None
    return round(min(5, max(0, raw / 20)), 2)


def action_count(value):
    text = clean(value)
    if not text or any(term in text for term in ("无行动项", "未生成", "无待执行")):
        return 0
    items = [item for item in re.split(r"[\n；;]+", text) if item.strip()]
    return max(1, len(items))


def copy_rows(table, columns, rows):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", suffix=".csv", delete=False) as output:
        path = output.name
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerows([["\\N" if cell is None else cell for cell in row] for row in rows])
    try:
        command = "\\copy " + table + " (" + ",".join(columns) + ") FROM '" + path.replace("'", "''") + "' WITH (FORMAT csv, HEADER true, NULL '\\N')"
        sql(command)
    finally:
        os.unlink(path)


def load_meetings():
    frame = pd.read_excel(MEETING_SOURCE, sheet_name="会议评估记录", dtype=object).fillna("")
    rows, communication = [], []
    for index, record in frame.iterrows():
        occurred_at = timestamp(record.get("会议日期时间"))
        title = clean(record.get("会议主题"))
        if occurred_at is None or not title:
            continue
        team = clean(record.get("主办团队")) or "未提供团队"
        duration = clean(record.get("会议时长"))
        try:
            duration = float(duration)
        except ValueError:
            duration = 60
        minutes = max(1, round(duration * 60 if duration <= 8 else duration))
        meeting_id = "meeting-cmmi-" + hashlib.sha1(f"{index}|{occurred_at.isoformat()}|{team}|{title}".encode()).hexdigest()[:20]
        quality = score(record.get("会议质量等级"), 1)
        risk = score(record.get("风险等级"), 0)
        cmmi = score(record.get("合规程度"), 1)
        meeting_type = clean(record.get("会议类型")) or "未分类会议"
        action = clean(record.get("行动项"))
        rows.append([meeting_id, occurred_at.strftime("%Y-%m-%d %H:%M:%S"), team, "未提供项目", "未提供SA", meeting_type, title, minutes, quality, risk, cmmi, action_count(action), "cmmi_review_ledger", title, MEETING_SOURCE.name, "从真实 CMMI 会议评估台账导入；源数据未提供项目与 SA 归属。"])
        communication.append([MEETING_UPLOAD_ID, occurred_at.date().isoformat(), "Volvo", team, "未提供项目", "未提供SA", meeting_type, clean(record.get("核心参会人")), title, action, "已记录" if action_count(action) else "无行动项", clean(record.get("风险等级")), ""])
    sql("DELETE FROM meeting_records WHERE source_file=" + quote(MEETING_SOURCE.name))
    sql("DELETE FROM cmmi_communication_evidence WHERE upload_id=" + quote(MEETING_UPLOAD_ID))
    sql("DELETE FROM cmmi_evidence_uploads WHERE upload_id=" + quote(MEETING_UPLOAD_ID))
    sql("INSERT INTO cmmi_evidence_uploads (upload_id,evidence_type,source_filename,row_count,columns) VALUES (" + quote(MEETING_UPLOAD_ID) + ",'communication'," + quote(MEETING_SOURCE.name) + "," + str(len(communication)) + "," + quote(json.dumps(list(frame.columns), ensure_ascii=False)) + "::jsonb)")
    copy_rows("meeting_records", ["meeting_id", "occurred_at", "delivery_team", "project", "sa_name", "meeting_type", "title", "duration_minutes", "quality_score", "risk_score", "cmmi_score", "action_item_count", "source_kind", "source_template_title", "source_file", "simulation_note"], rows)
    copy_rows("cmmi_communication_evidence", ["upload_id", "evidence_date", "organization", "delivery_team", "project", "architect", "communication_type", "stakeholder", "topic", "decision_or_action", "action_status", "risk_level", "evidence_link"], communication)
    sql("SELECT refresh_meeting_metric_eav()")
    return len(rows)


def load_knowledge():
    frame = pd.read_excel(KNOWLEDGE_SOURCE, sheet_name="知识资产台账", dtype=object).fillna("")
    evidence, documents = [], []
    for _, record in frame.iterrows():
        knowledge_id = clean(record.get("知识唯一ID"))
        title = clean(record.get("知识名称"))
        if not knowledge_id or not title:
            continue
        created = timestamp(record.get("创建日期")) or timestamp(record.get("更新日期"))
        known_date = created is not None
        evidence_date = (created.date() if created else date(2026, 4, 1)).isoformat()
        team = clean(record.get("归属团队")) or "未提供团队"
        project = clean(record.get("归属产品线/项目")) or "未提供项目"
        completeness = scaled_score(record.get("内容完整性得分"))
        traceability = scaled_score(record.get("内容规范性得分"))
        raw = {str(key): clean(value) for key, value in record.items()}
        evidence.append([KNOWLEDGE_UPLOAD_ID, evidence_date, "Volvo", team, project, "未提供SA", clean(record.get("一级文档类型")) or "知识资产", title, clean(record.get("版本迭代次数")) or "1", clean(record.get("责任Owner")) or clean(record.get("创建人")), clean(record.get("知识生命周期状态")), completeness, traceability, "", known_date, "源台账未提供创建/更新日期" if not known_date else ""])
        content = "；".join([
            "摘要：" + clean(record.get("知识核心摘要")),
            "适用场景：" + clean(record.get("适用业务场景")),
            "研发阶段：" + clean(record.get("归属研发阶段")),
            "CMMI过程域：" + clean(record.get("归属CMMI过程域")),
            "标签：" + clean(record.get("知识标签")),
        ])
        documents.append(["knowledge_asset:" + knowledge_id, "knowledge_asset", title, content, KNOWLEDGE_SOURCE.name + "#" + knowledge_id, json.dumps(raw, ensure_ascii=False), "{}"])
    sql("DELETE FROM cmmi_deliverable_evidence WHERE upload_id=" + quote(KNOWLEDGE_UPLOAD_ID))
    sql("DELETE FROM cmmi_evidence_uploads WHERE upload_id=" + quote(KNOWLEDGE_UPLOAD_ID))
    sql("DELETE FROM knowledge_documents WHERE source_ref LIKE " + quote(KNOWLEDGE_SOURCE.name + "#%"))
    sql("INSERT INTO cmmi_evidence_uploads (upload_id,evidence_type,source_filename,row_count,columns) VALUES (" + quote(KNOWLEDGE_UPLOAD_ID) + ",'deliverable'," + quote(KNOWLEDGE_SOURCE.name) + "," + str(len(evidence)) + "," + quote(json.dumps(list(frame.columns), ensure_ascii=False)) + "::jsonb)")
    copy_rows("cmmi_deliverable_evidence", ["upload_id", "evidence_date", "organization", "delivery_team", "project", "architect", "artifact_type", "artifact_name", "version", "owner_name", "review_status", "completeness_score", "traceability_score", "evidence_link", "source_date_known", "temporal_note"], evidence)
    copy_rows("knowledge_documents", ["knowledge_id", "source_type", "title", "content", "source_ref", "metadata", "vector_json"], documents)
    return len(evidence)


def load_users():
    frame = pd.read_excel(USER_SOURCE, sheet_name="需求信息", dtype=object).fillna("")
    snapshot_month = date(2025, 10, 1)
    people, accounts, assignments, audit_logs = [], [], [], []
    for _, record in frame.iterrows():
        employee_id = clean(record.get("CDSID"))
        if not employee_id:
            continue
        created = timestamp(record.get("创建时间"))
        created_date = (created.date() if created else date(2025, 10, 31)).isoformat()
        enabled = clean(record.get("状态")) == "启用"
        teams = [part.strip() for part in re.split(r"[;；]", clean(record.get("团队"))) if part.strip()]
        primary_team = teams[0] if teams else "未提供团队"
        people.append([employee_id, clean(record.get("姓名")) or employee_id, clean(record.get("角色")) or "未设置角色", created_date, None if enabled else created_date, "user_list_export"])
        accounts.append(["USER-" + employee_id, employee_id, clean(record.get("邮箱")) or employee_id, clean(record.get("用户类型")) or "用户账户", "active" if enabled else "disabled", created_date, None if enabled else created_date, "user_list_export"])
        assignments.append([employee_id, snapshot_month.isoformat(), primary_team, None, "active" if enabled else "left", "stable", 1])
        audit_logs.extend([
            ["source_user_list_20251031", employee_id, "person", "created", "人员快照", None, clean(record.get("姓名")) or employee_id, snapshot_month.isoformat()],
            ["source_user_list_20251031", employee_id, "account", "created" if enabled else "disabled", "账户状态", None, "active" if enabled else "disabled", snapshot_month.isoformat()],
            ["source_user_list_20251031", employee_id, "assignment", "created", "主归属团队", None, primary_team, snapshot_month.isoformat()],
        ])
    sql("DELETE FROM workforce_people WHERE source_kind='user_list_export'")
    copy_rows("workforce_people", ["employee_id", "display_name", "role_name", "employment_start", "employment_end", "source_kind"], people)
    copy_rows("workforce_accounts", ["account_id", "employee_id", "account_name", "account_type", "account_status", "created_at", "deactivated_at", "source_kind"], accounts)
    copy_rows("workforce_assignments", ["employee_id", "effective_month", "delivery_team", "project", "employment_status", "change_type", "fte"], assignments)
    batch_id = "source_user_list_20251031"
    sql("DELETE FROM workforce_update_logs WHERE batch_id=" + quote(batch_id))
    sql("DELETE FROM workforce_import_batches WHERE batch_id=" + quote(batch_id))
    sql("INSERT INTO workforce_import_batches (batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note) VALUES (" + quote(batch_id) + "," + quote(USER_SOURCE.name) + "," + str(len(people)) + "," + str(len(people) * 3) + ",0,0,'user_list_export','从真实用户列表恢复人员、账户和 2025-10 月度快照；多团队人员采用源字段中的首个团队作为主归属。')")
    copy_rows("workforce_update_logs", ["batch_id", "employee_id", "entity_type", "action_type", "field_name", "before_value", "after_value", "effective_month"], audit_logs)
    return len(people)


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def main():
    for source in (MEETING_SOURCE, KNOWLEDGE_SOURCE, USER_SOURCE):
        if not source.exists():
            raise SystemExit("Source file missing: " + str(source))
    sql("DELETE FROM workforce_update_logs WHERE batch_id='workforce_simulated_change_history_202604'; DELETE FROM workforce_import_batches WHERE batch_id='workforce_simulated_change_history_202604';")
    meetings = load_meetings()
    knowledge = load_knowledge()
    users = load_users()
    print(f"Imported {meetings} CMMI meetings, {knowledge} knowledge assets, and {users} user accounts.")


if __name__ == "__main__":
    main()
