"""Deterministic fact router for the Stella Research conversational agent.

The model receives the returned JSON as evidence only.  This module owns all
query shapes and never accepts model-generated SQL or identifiers.
"""
from __future__ import annotations

import re

TOPICS = (
    ("delivery", "交付效率", ("吞吐", "交付", "故事点", "效率", "产能", "趋势")),
    ("quality", "质量与缺陷", ("缺陷", "故障", "质量", "返工")),
    ("comparison", "横向比较", ("比较", "横向", "排名", "最好", "最差")),
    ("sa_ranking", "架构师排名", ("架构师", "sa", "负责人")),
    ("meeting_cmmi", "会议与 CMMI", ("会议", "scrum", "retro", "review", "cmmi", "成熟度", "过程")),
    ("deliverables", "产出物", ("产出物", "文档", "评审", "可追溯")),
    ("ops", "B/C 端运维工单", ("运维", "b端", "c端", "客服")),
    ("devops", "DevOps 运营", ("devops", "流水线", "环境", "部署")),
    ("release", "发布治理", ("发布", "cab", "变更", "审批", "hotfix")),
    ("risk_actions", "风险与行动", ("风险", "行动", "预警", "治理")),
    ("glossary", "指标小百科", ("名词", "解释", "定义", "口径", "指标", "公式", "计算方法")),
    ("people", "人员信息", ("人员", "员工", "账户", "账号", "归属", "角色", "人名")),
)
ALLOWED_GRAINS = {"month", "week", "quarter", "year", "sprint"}


def _n(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def route_intents(question, requested=()):
    """Return an explicit and bounded route set, preserving user topic chips."""
    lowered = str(question or "").lower()
    requested = [str(value) for value in (requested or ())]
    allowed = {key for key, _, _ in TOPICS}
    # A clicked starter question is an explicit user-selected API composition.
    # Do not silently widen it just because the prose repeats another metric word.
    selected = list(dict.fromkeys(key for key in requested if key in allowed))
    if selected:
        return selected[:12]
    found = [key for key, _, terms in TOPICS if any(term in lowered for term in terms)]
    # A question without an obvious domain still has an auditable default.
    return list(dict.fromkeys(found or ["delivery", "quality"]))[:5]


def options(query):
    periods_by_grain = {grain: query(f"SELECT DISTINCT period_start,period_label FROM metric_eav WHERE time_grain='{grain}' AND dimension_type='all' ORDER BY period_start") for grain in ALLOWED_GRAINS}
    return {
        "grains": [{"value": key, "label": label} for key, label in (("month", "月度"), ("week", "周度"), ("quarter", "季度"), ("year", "年度"), ("sprint", "Sprint"))],
        "topics": [{"id": key, "label": label} for key, label, _ in TOPICS],
        "teams": [row["value"] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team' ORDER BY 1")],
        "projects": [row["value"] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='project' ORDER BY 1")],
        "architects": [row["value"] for row in query("SELECT DISTINCT entity_name AS value FROM sa_metric_eav WHERE entity_type='architect' ORDER BY 1")],
        "periods": periods_by_grain.get("month", []), "periods_by_grain": periods_by_grain,
    }


def safe_scope(query, quote, raw):
    """Resolve scopes only against enumerated database values, never free text."""
    raw = raw if isinstance(raw, dict) else {}
    grain = str(raw.get("grain") or "month")
    grain = grain if grain in ALLOWED_GRAINS else "month"
    team = str(raw.get("team") or "").strip()
    project = str(raw.get("project") or "").strip()
    architect = str(raw.get("architect") or "").strip()
    period = str(raw.get("period") or "").strip()
    teams = {row["value"] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team' ORDER BY 1")}
    projects = {row["value"] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='project' ORDER BY 1")}
    architects = {row["value"] for row in query("SELECT DISTINCT entity_name AS value FROM sa_metric_eav WHERE entity_type='architect' ORDER BY 1")}
    scope = {
        "grain": grain,
        "team": team if team in teams else "",
        "project": project if project in projects else "",
        "architect": architect if architect in architects else "",
        "period": period,
    }
    periods = query(f"SELECT DISTINCT period_start,period_label FROM metric_eav WHERE time_grain={quote(grain)} AND dimension_type='all' ORDER BY period_start")
    allowed_periods = {str(row["period_start"]) for row in periods}
    if scope["period"] not in allowed_periods:
        scope["period"] = str(periods[-1]["period_start"]) if periods else ""
    scope["period_label"] = next((row["period_label"] for row in periods if str(row["period_start"]) == scope["period"]), scope["period"])
    scope["rejected"] = {key: value for key, value in {"team": team, "project": project, "architect": architect}.items() if value and not scope[key]}
    return scope, {"teams":sorted(teams), "projects":sorted(projects), "architects":sorted(architects), "periods":periods}


def _delivery(query, q, scope):
    dimension, value = ("team", scope["team"]) if scope["team"] else (("project", scope["project"]) if scope["project"] else ("all", "全部"))
    rows = query(f"""SELECT period_label,period_start,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_count') delivery_count,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') story_points,
      max(metric_value) FILTER (WHERE metric_key='defect_completed_count') defect_count,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') defect_rate
      FROM metric_eav WHERE time_grain={q(scope['grain'])} AND dimension_type={q(dimension)} AND dimension_value={q(value)}
      GROUP BY period_label,period_start ORDER BY period_start DESC LIMIT 8""")
    return {"source":"统一交付指标 EAV", "scope":{"dimension":dimension,"value":value,"grain":scope["grain"]}, "periods":[{key: (_n(value) if key not in {"period_label","period_start"} else value) for key,value in row.items()} for row in reversed(rows)]}


def _comparison(query, q, scope):
    rows = query(f"""SELECT dimension_value AS team,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') defect_rate,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') story_points
      FROM metric_eav WHERE time_grain={q(scope['grain'])} AND period_start={q(scope['period'])} AND dimension_type='team'
      GROUP BY dimension_value ORDER BY throughput DESC NULLS LAST,defect_rate ASC NULLS LAST LIMIT 20""")
    return {"source":"统一交付指标 EAV", "period":scope["period_label"], "teams":[{key:_n(value) if key != "team" else value for key,value in row.items()} for row in rows]}


def _sa(query, q, scope):
    rows = query(f"""SELECT entity_name AS architect,
      max(metric_value) FILTER (WHERE metric_key='efficiency_rank') rank,
      max(metric_value) FILTER (WHERE metric_key='efficiency_score') score,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') defect_rate
      FROM sa_metric_eav WHERE time_grain={q(scope['grain'])} AND period_start={q(scope['period'])} AND entity_type='architect'
      GROUP BY entity_name ORDER BY rank,architect LIMIT 20""")
    return {"source":"SA 效能 EAV", "period":scope["period_label"], "architects":[{key:_n(value) if key != "architect" else value for key,value in row.items()} for row in rows]}


def _meetings(query, q, scope):
    dimension, value = ("team", scope["team"]) if scope["team"] else (("project", scope["project"]) if scope["project"] else ("all", "全部"))
    rows = query(f"""SELECT metric_key,metric_value FROM meeting_metric_eav WHERE time_grain={q(scope['grain'])}
      AND period_start={q(scope['period'])} AND dimension_type={q(dimension)} AND dimension_value={q(value)} ORDER BY metric_key""")
    return {"source":"会议治理 EAV", "period":scope["period_label"], "scope":value, "metrics":{row['metric_key']:_n(row['metric_value']) for row in rows}, "boundary":"会议模拟台账用于过程观察，不构成 CMMI 等级或人员能力结论。"}


def _deliverables(query, q, scope):
    where = ""
    if scope["team"]: where = f" WHERE delivery_team={q(scope['team'])}"
    elif scope["project"]: where = f" WHERE project={q(scope['project'])}"
    rows = query(f"SELECT count(*) artifact_count,round(avg(completeness_score)::numeric,2) completeness,round(avg(traceability_score)::numeric,2) traceability,count(*) FILTER (WHERE review_status IN ('已通过','通过','Approved')) reviewed FROM cmmi_deliverable_evidence{where}")
    return {"source":"产出物证据台账", "scope":scope["team"] or scope["project"] or "组织", "summary":rows[0] if rows else {}, "boundary":"未提供日期的产出物只能说明当前证据基线。"}


def _ops(query, q, scope):
    rows = query("""SELECT endpoint,max(metric_value) FILTER (WHERE metric_key='ticket_count') ticket_count,max(metric_value) FILTER (WHERE metric_key='resolved_count') resolved_count,max(metric_value) FILTER (WHERE metric_key='overdue_count') overdue_count,max(metric_value) FILTER (WHERE metric_key='overdue_rate') overdue_rate FROM (SELECT dimension_value endpoint,metric_key,metric_value FROM ops_ticket_eav WHERE time_grain='month' AND period_start=(SELECT max(period_start) FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type='all')) x GROUP BY endpoint ORDER BY endpoint""")
    return {"source":"B/C 端运维工单 EAV", "period":"各源最新月度", "endpoints":[{key:_n(value) if key != "endpoint" else value for key,value in row.items()} for row in rows], "boundary":"工单数据未必与交付团队存在一一映射，按系统范围解读。"}


def _devops(query, q, scope):
    rows = query("""SELECT metric_key,metric_value FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND period_start=(SELECT max(period_start) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部')""")
    return {"source":"DevOps 工单 EAV", "period":"各源最新月度", "metrics":{row['metric_key']:_n(row['metric_value']) for row in rows}}


def _release(query, q, scope):
    rows = query("""SELECT metric_key,metric_value FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部' AND period_start=(SELECT max(period_start) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='all' AND dimension_value='全部')""")
    return {"source":"CAB 发布治理 EAV", "period":"各源最新月度", "metrics":{row['metric_key']:_n(row['metric_value']) for row in rows}}


def _glossary(entries=()):
    """Expose the governed metric catalogue supplied by the application layer."""
    return {"source":"指标小百科", "definitions":list(entries or []),
            "boundary":"定义、标准、系统出处和月度事实均来自指标小百科的受管目录；完成状态、故事点和 Jira 团队字段仍受源数据填写质量影响。"}


def _people(query, q, scope, question):
    """Return a bounded, period-aware workforce view without accepting SQL from users."""
    period = scope.get("period") or ""
    people = query("SELECT employee_id,display_name,role_name FROM workforce_people ORDER BY display_name,employee_id LIMIT 240")
    lowered = str(question or "").lower()
    matches = [row for row in people if str(row.get("display_name") or "").strip() and str(row.get("display_name") or "").lower() in lowered]
    requested = matches[:8]
    identifiers = ",".join(q(row["employee_id"]) for row in requested)
    where = f"AND assignment.employee_id IN ({identifiers})" if identifiers else ""
    rows = query(f"""SELECT person.employee_id,person.display_name,person.role_name,assignment.delivery_team,
      assignment.project,assignment.employment_status,assignment.change_type,assignment.fte,
      count(account.account_id) FILTER (WHERE account.account_status='active') AS active_accounts
      FROM workforce_assignments assignment JOIN workforce_people person ON person.employee_id=assignment.employee_id
      LEFT JOIN workforce_accounts account ON account.employee_id=person.employee_id
      WHERE assignment.effective_month={q(period)} {where}
      GROUP BY person.employee_id,person.display_name,person.role_name,assignment.delivery_team,assignment.project,
        assignment.employment_status,assignment.change_type,assignment.fte
      ORDER BY person.display_name,person.employee_id LIMIT 16""")
    summary = query(f"""SELECT count(DISTINCT employee_id) FILTER (WHERE employment_status='active') AS active_people,
      count(DISTINCT employee_id) FILTER (WHERE change_type IN ('hire','transfer_in')) AS inflow,
      count(DISTINCT employee_id) FILTER (WHERE change_type IN ('leave','transfer_out')) AS outflow
      FROM workforce_assignments WHERE effective_month={q(period)}""")
    return {"source":"人员与账户月度快照", "period":scope.get("period_label"),
            "requested_names":[row["display_name"] for row in requested], "summary":summary[0] if summary else {},
            "people":rows, "boundary":"仅显示所选月度的人员与账户快照；人员变动反映数据源记录，不构成个人绩效结论。"}


def collect_facts(query, quote, question, scope, requested=(), risk_provider=None, encyclopedia_provider=None):
    routes = route_intents(question, requested)
    adapters = {"delivery":_delivery, "quality":_delivery, "comparison":_comparison, "sa_ranking":_sa, "meeting_cmmi":_meetings, "deliverables":_deliverables, "ops":_ops, "devops":_devops, "release":_release}
    facts, trace = [], []
    seen = set()
    for route in routes:
        if route in seen: continue
        seen.add(route)
        if route == "risk_actions":
            payload = risk_provider() if risk_provider else {}
            facts.append({"source":"风险与行动透明规则", "candidates":(payload.get("candidates") or [])[:8], "boundary":payload.get("notice", "治理候选项，需人工验证。")})
        elif route == "people":
            facts.append(_people(query, quote, scope, question))
        elif route == "glossary":
            facts.append(_glossary(encyclopedia_provider() if encyclopedia_provider else ()))
        else:
            facts.append(adapters[route](query, quote, scope))
        trace.append(next(label for key,label,_ in TOPICS if key == route))
    return routes, trace, facts


def question_title(question):
    compact = re.sub(r"\s+", " ", str(question or "")).strip()
    if not compact:
        return "未命名研究"
    if re.fullmatch(r"\d{1,4}[/-]\d{1,2}", compact):
        return "未命名研究"
    lowered = compact.lower()
    routes = set(route_intents(compact))
    if any(term in lowered for term in ("综合评估", "综合效能", "整体评估", "组织评估")):
        return "组织综合效能评估"
    if "glossary" in routes:
        return "指标口径与定义说明"
    if "people" in routes:
        return "人员归属与变动查询"
    if "comparison" in routes:
        return "团队横向效能比较"
    if {"delivery", "quality"}.issubset(routes) and any(term in lowered for term in ("趋势", "变化", "近期", "最近")):
        return "交付与质量趋势分析"
    if "sa_ranking" in routes:
        return "架构师综合效能排名"
    labels = {key: label for key, label, _ in TOPICS}
    if routes:
        return f"{labels[next(iter(routes))]}分析"
    return compact[:36]
