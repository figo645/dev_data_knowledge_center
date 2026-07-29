import csv
import html
import hashlib
import io
import json
import math
import os
import subprocess
import threading
import time
import uuid
import re
from datetime import datetime, timedelta
from queue import Queue
from urllib.parse import parse_qsl, urlencode, urlparse
from urllib.request import Request, urlopen

import pandas as pd
from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context
from llm_insights import (activate_model_profile, analyze, analyze_stream, delete_model_profile,
                          model_health, model_settings, save_model_profile, set_capability_provider, update_model)
from knowledge_graph import make_document, row_vector, score, seed_documents, vectorize
from stella_research import collect_facts as stella_collect_facts, options as stella_options, question_title as stella_question_title, safe_scope as stella_safe_scope

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 15 * 1024 * 1024

@app.after_request
def refresh_retrospective_frontend(response):
    """Keep the wizard script fresh while the local Flask service is iterated."""
    if request.path in {'/static/retrospectives.js', '/static/stella_research.js', '/static/stella_research.css', '/static/scheduled_tasks.js', '/static/scheduled_tasks.css', '/static/dashboard.js', '/static/dashboard.css'}:
        response.cache_control.no_cache = True
        response.cache_control.must_revalidate = True
    return response

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql:///jira_delivery_metrics?host=/tmp&port=5432")
PSQL = os.getenv("PSQL_BIN", "/opt/homebrew/bin/psql")
GRAINS = {"month": "月度", "week": "周度", "quarter": "季度", "year": "年度", "sprint": "Sprint"}
DIMENSIONS = {"all": "全部", "team": "交付团队", "project": "项目集"}
METRIC_ENCYCLOPEDIA = [
    {'id':'throughput', 'name':'百人天吞吐量', 'category':'研发效能', 'unit':'指数', 'standard':'Flow Metrics / Agile throughput', 'source':'metric_eav · throughput_per_100_story_points', 'formula':'(完成故事数 + 完成技术需求数) / 完成故事点 x 100', 'page':'/delivery-efficiency', 'page_label':'交付效能', 'definition':'在统一完成口径下，用已完成的故事与技术需求数量相对已完成故事点规模观察交付流动效率。数值越高通常表示在同等点数下完成了更多事项，但应同时检查事项粒度。', 'history':'敏捷团队早期常以 Velocity 观察完成量；随着跨团队比较需求增加，组织会把完成事项与规模口径同时呈现，以降低单看故事点带来的估算差异。', 'table':'metric_eav', 'metric_key':'throughput_per_100_story_points'},
    {'id':'defect_rate', 'name':'百人天缺陷率', 'category':'研发效能', 'unit':'指数', 'standard':'ISO/IEC 25010 quality measurement practice', 'source':'metric_eav · defect_rate_per_100_story_points', 'formula':'完成缺陷数 / 完成故事与技术需求总故事点 x 100', 'page':'/delivery-efficiency', 'page_label':'交付效能', 'definition':'以同一完成月份内关闭的缺陷数量相对已完成交付规模观察质量压力。数值越低越好；它是过程质量信号，不等同于线上事故率或客户影响。', 'history':'软件质量管理从缺陷密度逐步发展为按交付规模归一化的质量度量，用于让不同规模的团队可以在同一张趋势图中讨论风险。', 'table':'metric_eav', 'metric_key':'defect_rate_per_100_story_points'},
    {'id':'delivery_points', 'name':'完成故事点', 'category':'研发效能', 'unit':'SP', 'standard':'Agile estimation practice', 'source':'metric_eav · delivery_completed_story_points', 'formula':'已完成故事与技术需求的 Story Point 求和', 'page':'/delivery-efficiency', 'page_label':'交付效能', 'definition':'在用户定义的完成状态且 Resolved 有值时，故事和技术需求的故事点合计。它是吞吐量和缺陷率的共同规模分母。', 'history':'故事点由敏捷估算中的相对复杂度概念发展而来，强调团队内部的一致估算，不应直接当作工时或跨组织的人力计量。', 'table':'metric_eav', 'metric_key':'delivery_completed_story_points'},
    {'id':'completed_delivery', 'name':'完成交付事项', 'category':'研发效能', 'unit':'项', 'standard':'Flow Metrics / Throughput', 'source':'metric_eav · delivery_completed_count', 'formula':'完成状态且 Resolved 有值的故事数 + 技术需求数', 'page':'/delivery-efficiency', 'page_label':'交付效能', 'definition':'按完成日期归集的故事与技术需求数量，用来补充故事点规模，帮助识别拆分粒度变化。', 'history':'看板方法把“完成事项数”作为最直观的流动信号之一；与在制品、周期时间一起，构成理解交付系统的基础视角。', 'table':'metric_eav', 'metric_key':'delivery_completed_count'},
    {'id':'completed_defects', 'name':'完成缺陷数', 'category':'质量', 'unit':'项', 'standard':'Defect management practice', 'source':'metric_eav · defect_completed_count', 'formula':'完成状态且 Resolved 有值的故障事项计数', 'page':'/delivery-efficiency', 'page_label':'交付效能', 'definition':'进入完成口径的故障数量。应结合缺陷率、严重度和发布节奏判断，单独的关闭数量既可能代表治理改善，也可能代表质量压力。', 'history':'缺陷管理最初关注关闭量，现代工程治理更强调缺陷来源、逃逸率和修复时延，以避免把“关闭得快”误读成“质量更好”。', 'table':'metric_eav', 'metric_key':'defect_completed_count'},
    {'id':'meeting_count', 'name':'会议数量', 'category':'协作治理', 'unit':'场', 'standard':'CMMI governance evidence practice', 'source':'meeting_metric_eav · meeting_count', 'formula':'期间内已记录的敏捷、业务、架构与治理会议计数', 'page':'/meetings', 'page_label':'会议治理', 'definition':'按会议日期统计的协作活动数量。它反映协作节奏，而不代表会议越多越好；应和质量、时长、行动项闭环一起阅读。', 'history':'Scrum 的事件设计强调固定节奏与目的明确。组织级治理进一步把跨团队协作会议纳入可回溯的过程证据。', 'table':'meeting_metric_eav', 'metric_key':'meeting_count'},
    {'id':'meeting_hours', 'name':'会议投入时长', 'category':'协作治理', 'unit':'小时', 'standard':'Collaboration capacity management', 'source':'meeting_metric_eav · meeting_hours', 'formula':'期间内会议时长求和', 'page':'/meetings', 'page_label':'会议治理', 'definition':'团队用于正式协作与治理的会议投入时间。用于观察协作成本与节奏，不能独立推导生产率。', 'history':'知识工作中的协作成本长期难以量化；现代组织通常把会议时长作为容量分配信号，而不是个人绩效指标。', 'table':'meeting_metric_eav', 'metric_key':'meeting_hours'},
    {'id':'meeting_quality', 'name':'会议平均质量分', 'category':'协作治理', 'unit':'分', 'standard':'CMMI process evidence scoring', 'source':'meeting_metric_eav · avg_quality_score', 'formula':'期间内会议质量评分的平均值', 'page':'/meetings', 'page_label':'会议治理', 'definition':'根据会议记录完整性、议题和决策等过程证据计算的平均观察分，用于发现需要复盘的协作质量信号。', 'history':'过程改进体系从“是否召开”走向“是否产生可追溯的决策、责任与闭环”，会议质量评分正服务于这一转变。', 'table':'meeting_metric_eav', 'metric_key':'avg_quality_score'},
    {'id':'meeting_cmmi', 'name':'会议 CMMI 观察分', 'category':'过程能力', 'unit':'分', 'standard':'CMMI 3.0 evidence observation', 'source':'meeting_metric_eav · avg_cmmi_score', 'formula':'期间内会议过程证据映射分的平均值', 'page':'/meetings', 'page_label':'会议治理', 'definition':'针对会议证据的过程观察分，用来提示过程证据覆盖与改进机会，不构成组织 CMMI 成熟度定级。', 'history':'CMMI 的核心是以过程证据支持改进，而非对单一团队贴标签。系统保留这一分数的证据边界。', 'table':'meeting_metric_eav', 'metric_key':'avg_cmmi_score'},
    {'id':'meeting_risk', 'name':'会议平均风险分', 'category':'协作治理', 'unit':'分', 'standard':'PMI risk management practice', 'source':'meeting_metric_eav · avg_risk_score', 'formula':'期间内会议记录风险评分的平均值', 'page':'/meetings', 'page_label':'会议治理', 'definition':'会议中识别的风险信号平均强度，用于定位需进入风险与行动中心的协作主题。数值应与风险数量和处置状态一并判断。', 'history':'项目风险管理从风险清单发展为持续识别、责任分配、处置和复盘的闭环，例会是最常见的风险信号来源。', 'table':'meeting_metric_eav', 'metric_key':'avg_risk_score'},
    {'id':'action_items', 'name':'会议行动项', 'category':'协作治理', 'unit':'项', 'standard':'Action tracking practice', 'source':'meeting_metric_eav · action_item_count', 'formula':'期间内会议记录中提取的行动项计数', 'page':'/meetings', 'page_label':'会议治理', 'definition':'会议决策形成的待办事项数。高值可能说明执行活跃，也可能说明问题堆积，需要结合完成状态和逾期情况。', 'history':'行动项是把讨论转化为组织承诺的最小单位；现代 PMO 关注其责任人、截止时间、验证与关闭记录。', 'table':'meeting_metric_eav', 'metric_key':'action_item_count'},
    {'id':'meeting_compliance', 'name':'会议合规率', 'category':'过程能力', 'unit':'%', 'standard':'Process compliance monitoring', 'source':'meeting_metric_eav · compliance_rate', 'formula':'符合会议记录与过程要求的会议数 / 会议总数 x 100', 'page':'/meetings', 'page_label':'会议治理', 'definition':'满足组织定义的会议过程与记录要求的比例。用于发现过程执行缺口，而不是评价个人或替代质量结果。', 'history':'合规度量常用于确认流程是否被稳定执行；成熟组织会把它同结果指标和定性复盘结合，避免形式化达标。', 'table':'meeting_metric_eav', 'metric_key':'compliance_rate'},
]

def _catalog_metric(metric_id, name, category, unit, standard, source, formula, page, page_label, definition, history, table, metric_key):
    return {'id': metric_id, 'name': name, 'category': category, 'unit': unit, 'standard': standard, 'source': source,
            'formula': formula, 'page': page, 'page_label': page_label, 'definition': definition, 'history': history,
            'table': table, 'metric_key': metric_key}

# Remaining operational EAV measures are catalogued separately when the same
# metric key appears in distinct domains (for example, operations vs DevOps).
METRIC_ENCYCLOPEDIA.extend([
    _catalog_metric('sa_score','SA 综合效率得分','组织效能','分','Composite performance index','sa_metric_eav · efficiency_score','吞吐量、缺陷率及治理观察信号的受控综合计算','/sa-rankings','SA 效能','用于在相同时间范围内观察架构师负责团队组合的综合表现；仅供组织治理讨论，不替代个人绩效评价。','组合指数适合帮助治理者聚焦比较范围，成熟实践要求公开构成、避免把单一得分当成因果结论。','sa_metric_eav','efficiency_score'),
    _catalog_metric('sa_rank','SA 效能排名','组织效能','名次','Relative performance ranking','sa_metric_eav · efficiency_rank','按综合效率得分在当前时间范围内排序','/sa-rankings','SA 效能','当前选择周期内的相对位置，随团队组合、时间范围与事实更新而变化。','排名是有限资源下的注意力分配工具，必须配合得分构成和置信边界，不能脱离样本规模使用。','sa_metric_eav','efficiency_rank'),
    _catalog_metric('ops_ticket_count','运维工单量','运行治理','项','ITSM incident management','ops_ticket_eav · ticket_count','期间内纳入范围的运维工单计数','/ops-tickets','运维工单','反映运行支持需求规模，应与解决量、逾期率和严重度一起用于容量与风险判断。','ITSM 将事件数量作为服务运行的基础信号，并强调通过趋势、分类和根因分析识别系统性问题。','ops_ticket_eav','ticket_count'),
    _catalog_metric('ops_resolved','运维已解决工单','运行治理','项','ITSM resolution management','ops_ticket_eav · resolved_count','期间内状态为已解决或已关闭的运维工单计数','/ops-tickets','运维工单','观察运行支持的闭环产出；需要同进入量和积压量配合，避免把短期集中关闭误解为风险消失。','服务管理实践强调以解决质量和复发情况校验关闭结果，而非只追求工单的关闭速度。','ops_ticket_eav','resolved_count'),
    _catalog_metric('ops_overdue','运维逾期工单','运行治理','项','SLA monitoring','ops_ticket_eav · overdue_count','超过承诺处理时限的活跃运维工单计数','/ops-tickets','运维工单','用于识别服务承诺风险和待处置积压，是风险与行动中心的重要运行信号。','SLA 机制将响应与解决时限转成可监控承诺，使服务团队可以在客户影响扩大前调整优先级。','ops_ticket_eav','overdue_count'),
    _catalog_metric('ops_overdue_rate','运维逾期率','运行治理','%','SLA compliance monitoring','ops_ticket_eav · overdue_rate','逾期活跃运维工单 / 活跃运维工单 x 100','/ops-tickets','运维工单','标准化后的服务时限压力指标，适合在不同工单规模间比较。','比例型 SLA 指标广泛用于服务运营，需注意小样本月份的波动会被放大。','ops_ticket_eav','overdue_rate'),
    _catalog_metric('devops_ticket_count','DevOps 工单量','运行治理','项','DevOps flow monitoring','devops_ticket_eav · ticket_count','期间内纳入范围的 DevOps 工单计数','/devops-tickets','DevOps 工单','反映工程平台与发布支持需求规模，应与在途和解决时长共同解读。','DevOps 指标从部署频率和恢复时长扩展到端到端工作流可视化，使支持活动能够进入持续改进循环。','devops_ticket_eav','ticket_count'),
    _catalog_metric('devops_completed','DevOps 已完成工单','运行治理','项','DevOps flow monitoring','devops_ticket_eav · completed_count','期间内完成的 DevOps 工单计数','/devops-tickets','DevOps 工单','用于观察支持工作流的完成产出，需与进入量和在途量同时阅读。','流动度量关注系统是否稳定地将工作从进入推进到完成，避免只在某一环节优化局部吞吐。','devops_ticket_eav','completed_count'),
    _catalog_metric('devops_active','DevOps 在途工单','运行治理','项','Kanban work-in-progress practice','devops_ticket_eav · active_count','期末处于未完成状态的 DevOps 工单计数','/devops-tickets','DevOps 工单','显示当前工作负荷与潜在等待，异常增长通常需要检查阻塞、依赖或容量约束。','看板方法把在制品视为影响周期时间和可预测性的关键系统变量。','devops_ticket_eav','active_count'),
    _catalog_metric('devops_resolution_hours','DevOps 平均解决时长','运行治理','小时','DORA / service restoration practice','devops_ticket_eav · avg_resolution_hours','已完成 DevOps 工单的解决时长平均值','/devops-tickets','DevOps 工单','衡量从工单处理到解决的平均时间；应配合分位数与工单类型，避免平均值掩盖长尾。','工程效能研究长期关注恢复和解决时长，以观察系统面对变更与故障时的响应能力。','devops_ticket_eav','avg_resolution_hours'),
    _catalog_metric('devops_critical','DevOps 严重工单','运行治理','项','Incident severity management','devops_ticket_eav · critical_count','期间内被标记为严重的 DevOps 工单计数','/devops-tickets','DevOps 工单','用于定位需优先复盘的运行风险；数量不等于业务影响，应查看严重度定义和影响范围。','事件分级帮助组织将有限响应资源优先投入客户、服务连续性或安全影响更高的问题。','devops_ticket_eav','critical_count'),
    _catalog_metric('release_count','发布数量','发布治理','次','Release management practice','cab_release_ticket_eav · release_count','期间内纳入 CAB 治理的发布记录计数','/cab-releases','发布治理','反映受治理的变更节奏，适合与审批、热修和驳回情况一同观察。','发布管理从固定窗口演进到持续交付，但仍要求风险分级、变更可追溯与回滚准备。','cab_release_ticket_eav','release_count'),
    _catalog_metric('release_approved','发布批准数','发布治理','次','Change approval governance','cab_release_ticket_eav · approved_count','期间内已批准的发布记录计数','/cab-releases','发布治理','用于了解发布治理的放行产出，不代表发布后一定没有风险。','变更审批的目标是让风险决策可追溯；现代实践会按变更类型优化审批深度。','cab_release_ticket_eav','approved_count'),
    _catalog_metric('release_hotfix','紧急修复发布','发布治理','次','Emergency change management','cab_release_ticket_eav · hotfix_count','期间内标记为紧急修复的发布记录计数','/cab-releases','发布治理','紧急变更节奏信号。上升时应结合缺陷、事故和常规发布质量复盘。','紧急变更流程为高优先级业务风险保留快速通道，同时要求事后评审维持治理完整性。','cab_release_ticket_eav','hotfix_count'),
    _catalog_metric('release_rejected','发布驳回数','发布治理','次','Change governance control','cab_release_ticket_eav · rejected_count','期间内被驳回的发布记录计数','/cab-releases','发布治理','提示发布准备或风险控制存在缺口；应回到驳回原因与后续纠正行动，而非单纯追求降低数量。','治理机制通过驳回保留必要的风险闸门，重点是把原因反馈到准备流程中。','cab_release_ticket_eav','rejected_count'),
    _catalog_metric('release_pending','待决发布数','发布治理','次','Change backlog management','cab_release_ticket_eav · pending_count','期末仍待审批或待决的发布记录计数','/cab-releases','发布治理','观察发布决策积压与依赖等待，长期积压可能影响交付节奏或暴露决策瓶颈。','变更队列管理强调透明化等待状态，使风险、依赖和授权路径可以被及时处置。','cab_release_ticket_eav','pending_count'),
])

def stella_encyclopedia_entries():
    """Use the same governed entries and monthly EAV facts as the encyclopedia page."""
    entries = []
    for metric_id in ('throughput', 'defect_rate'):
        item = next((metric for metric in METRIC_ENCYCLOPEDIA if metric['id'] == metric_id), None)
        if not item:
            continue
        trend = query(f"""SELECT period_label,period_start,max(metric_value) AS value
          FROM {item['table']} WHERE time_grain='month' AND dimension_type='all'
            AND metric_key={sql_lit(item['metric_key'])}
          GROUP BY period_label,period_start ORDER BY period_start""")
        entries.append({key:value for key,value in item.items() if key not in {'table', 'metric_key'}} | {'trend':trend})
    return entries

CMMI_TARGET_SETTING = 'cmmi_target_maturity_level'
AI_CAPABILITY_SETTING = 'ai_capability_mode'
PRESENTATION_MASK_COOKIE = 'stella_presentation_mask'
PRESENTATION_MASK_TTL_SECONDS = 60 * 60 * 24 * 30
PRESENTATION_BRAND_PATTERN = re.compile(r'沃尔沃|volvo', re.IGNORECASE)
PRESENTATION_IDENTITY_CACHE_TTL_SECONDS = 60
PRESENTATION_IDENTITY_CACHE = {'expires_at': 0.0, 'replacements': ()}
PRESENTATION_IDENTITY_LOCK = threading.Lock()
PRESENTATION_IDENTITY_EXCLUSIONS = {
    '', '全部', '组织范围', '未映射 SA', '未映射', '未分配交付团队', '未指定交付团队',
    '未填写团队', '未知', '--', 'n/a', 'na', 'null',
}
PRESENTATION_TEAM_KEYS = {'team', 'teams', 'delivery_team', 'source_team', 'submit_team', 'team_name'}
PRESENTATION_PERSON_KEYS = {'person', 'people', 'architect', 'architects', 'sa_name', 'assignee_name', 'assignees',
                            'display_name', 'employee_name', 'owner_name', 'responsible_person', 'owner', 'assignee',
                            'operator', 'responsible', 'employee', 'stakeholder'}
WORKFLOW_CATALOG = [
    {'id':'delivery_efficiency_insight','title':'交付效能智能解读','summary':'以当前图表范围为输入，生成基于指标的可验证解读。','trigger':'图表角落的智能解读按钮','nodes':[
        {'id':'metric_snapshot','title':'指标快照','settings':'读取当前筛选范围、吞吐量、缺陷率与排名。'},
        {'id':'benchmark','title':'同期基准','settings':'仅使用同范围均值、极值与历史可用指标。'},
        {'id':'model_synthesis','title':'模型生成','settings':'温度 0.1；最多 320 tokens；图表解读使用流式输出。'},
        {'id':'result','title':'结果封装','settings':'呈现现状、对比、可验证假设与下一步核查。'}]},
    {'id':'cmmi_pa_screening','title':'CMMI 3.0 PA 初筛','summary':'把组织目标映射为过程域证据覆盖与待补证信号。','trigger':'CMMI 页面“进入 PA 初筛队列”','nodes':[
        {'id':'evidence_collection','title':'证据收集','settings':'组合效能、沟通管理、组织级产出物与 CMMI 知识。'},
        {'id':'pa_gap_mapping','title':'PA 差距映射','settings':'以 Admin 设置的 L3/L4/L5 为目标，输出覆盖率而非能力定级。'},
        {'id':'expert_reasoning','title':'专家推理','settings':'温度 0.1；最多 320 tokens；后台持久化队列执行。'},
        {'id':'snapshot_persistence','title':'快照存档','settings':'保存模型、请求 ID、指标上下文与专家文本，便于复核。'}]},
    {'id':'knowledge_ingestion','title':'知识入库与结构化','summary':'解析 URL、文件、写作与语音材料，转成可检索向量知识。','trigger':'知识图谱的多模态补充入口','nodes':[
        {'id':'source_parsing','title':'来源解析','settings':'提取可读文本，保留来源、标题与原始证据边界。'},
        {'id':'structure_extraction','title':'结构化提炼','settings':'温度 0.1；最多 320 tokens；输出摘要、主题、实体与可检索知识。'},
        {'id':'vector_indexing','title':'向量索引','settings':'写入本地词项向量、元数据和来源引用。'}]},
    {'id':'knowledge_relationship_rebuild','title':'知识语义关系重组','summary':'由模型筛选跨来源候选对，只写入可审计的关系。','trigger':'知识图谱“AI 重组语义关系”','nodes':[
        {'id':'candidate_selection','title':'候选关系筛选','settings':'按跨来源词项相似度生成候选对。'},
        {'id':'semantic_reasoning','title':'语义关系判断','settings':'温度 0.1；最多 640 tokens；关系限定为支撑、风险信号、治理约束、验证证据、同主题。'},
        {'id':'edge_validation','title':'关系验证与写入','settings':'校验 JSON、置信度 0.50-0.95 与证据摘要后才写入。'}]},
    {'id':'stella_research','title':'星图智研','summary':'以固定事实路由组合交付、质量、过程与运行数据，支持多轮研究与知识存档。','trigger':'知识与智能体中的星图智研','nodes':[
        {'id':'intent_routing','title':'意图路由','settings':'关键词和用户主题选择映射到受控事实 API；不生成 SQL。'},
        {'id':'fact_collection','title':'事实采集','settings':'仅查询统一 EAV、证据台账和透明风险规则；校验团队、项目集、SA 和周期。'},
        {'id':'model_synthesis','title':'模型综合','settings':'温度 0.1；最多 520 tokens；流式输出，仅使用结构化事实。'},
        {'id':'knowledge_save','title':'知识存档','settings':'用户确认后写入可检索知识段，保留事实范围与请求 ID。'}]},
]
CMMI_JOB_QUEUE = Queue()
CMMI_QUEUE_LOCK = threading.Lock()
CMMI_WORKER_STARTED = False
KNOWLEDGE_REFRESH_QUEUE = Queue()
KNOWLEDGE_REFRESH_LOCK = threading.Lock()
KNOWLEDGE_REFRESH_WORKER_STARTED = False
KNOWLEDGE_RELATION_QUEUE = Queue()
KNOWLEDGE_RELATION_LOCK = threading.Lock()
KNOWLEDGE_RELATION_WORKER_STARTED = False
PMO_SIGNAL_CACHE = {'created_at': 0, 'value': None}
PMO_SIGNAL_CACHE_LOCK = threading.Lock()
PMO_SIGNAL_CACHE_TTL_SECONDS = 60
DATA_AGENT_BATCHES = {}
DATA_AGENT_BATCH_LOCK = threading.Lock()
DATA_AGENT_BATCH_TTL_SECONDS = 30 * 60
DATA_AGENT_MAX_ROWS = 2000
DATA_AGENT_MAX_FILE_BYTES = 6 * 1024 * 1024
DATA_AGENT_FIELDS = ('period_column', 'team_column', 'project_column', 'status_column', 'status_constant', 'status_mappings', 'metric_key_column', 'metric_value_column', 'time_grain', 'dimension_type', 'metric_key_constant', 'team_constant', 'project_constant', 'period_constant', 'metric_mappings')
DATA_AGENT_AGGREGATIONS = {'sum', 'average', 'count', 'min', 'max', 'latest'}
DATA_AGENT_FILTER_OPERATORS = {'equals', 'not_equals', 'contains', 'not_contains', 'not_empty', 'empty', 'in'}
DATA_AGENT_METRIC_LABELS = {
    **{item['metric_key']:item['name'] for item in METRIC_ENCYCLOPEDIA if item.get('metric_key') and item.get('name')},
    'planned_requirement_effort_hours':'计划需求投入工时',
    'planned_requirement_count':'计划需求数量',
    'planned_business_requirement_count':'计划业务需求数量',
    'planned_technical_requirement_count':'计划技术需求数量',
    'custom_imported_metric':'自定义导入指标',
}
DATA_AGENT_STATUS_LABELS = {
    'not_started':'待开始', 'in_progress':'进行中', 'completed':'已完成',
    'closed':'已关闭', 'cancelled':'已取消', 'unmapped':'未映射',
}
GOVERNANCE_STATUS = {
    'triage': '待研判', 'assigned': '已派发', 'accepted': '已接受', 'in_progress': '处理中',
    'pending_validation': '待验证', 'closed': '已关闭', 'risk_accepted': '风险已接受', 'rejected': '不成立',
}
GOVERNANCE_TRANSITIONS = {
    'assign': ('assigned', {'triage','assigned','accepted','in_progress','pending_validation'}),
    'accept': ('accepted', {'triage','assigned'}), 'start': ('in_progress', {'triage','assigned','accepted'}),
    'submit_validation': ('pending_validation', {'triage','assigned','accepted','in_progress'}),
    'close': ('closed', {'triage','assigned','accepted','in_progress','pending_validation'}), 'accept_risk': ('risk_accepted', {'triage','assigned','accepted','in_progress','pending_validation'}),
    'reject': ('rejected', {'triage','assigned','accepted','pending_validation'}),
    'reopen': ('triage', {'closed','risk_accepted','rejected'}),
}

def sql_lit(value):
    return "'" + str(value).replace("'", "''") + "'"

def cmmi_target_level():
    """Return the organization-selected target; this is a planning target, not a rating."""
    rows = query(f"SELECT setting_value FROM metric_settings WHERE setting_key={sql_lit(CMMI_TARGET_SETTING)}")
    if not rows:
        return 3
    value = rows[0].get('setting_value')
    try:
        value = json.loads(value) if isinstance(value, str) else value
        value = int(value.get('level') if isinstance(value, dict) else value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 3
    return value if value in {3, 4, 5} else 3

def ai_capability_enabled():
    """Return the persisted global inference policy.

    A missing setting preserves the historic model-enabled behaviour; an
    explicit false value prevents every adapter call from reaching a model.
    """
    rows = query(f"SELECT setting_value FROM metric_settings WHERE setting_key={sql_lit(AI_CAPABILITY_SETTING)}")
    if not rows:
        return True
    value = rows[0].get('setting_value')
    try:
        value = json.loads(value) if isinstance(value, str) else value
        enabled = value.get('enabled') if isinstance(value, dict) else value
        return enabled if isinstance(enabled, bool) else True
    except (TypeError, ValueError, json.JSONDecodeError):
        return True

set_capability_provider(ai_capability_enabled)

def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, "--csv", "-v", "ON_ERROR_STOP=1", "-c", sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []

def data_agent_cleanup_batches():
    now = time.time()
    with DATA_AGENT_BATCH_LOCK:
        for batch_id, item in list(DATA_AGENT_BATCHES.items()):
            if now - item['created_at'] > DATA_AGENT_BATCH_TTL_SECONDS:
                DATA_AGENT_BATCHES.pop(batch_id, None)

def data_agent_import_fingerprint(batch, mapping):
    """Prevent an identical source and governed mapping from being confirmed twice."""
    payload = {'columns':batch.get('columns') or [], 'rows':batch.get('rows') or [], 'mapping':mapping}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()

def data_agent_read_frame(file):
    filename = file.filename or ''
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in {'xlsx', 'xls', 'csv'}:
        raise ValueError('数据智能体仅支持 .xlsx、.xls 或 .csv 文件。')
    content = file.read()
    if not content:
        raise ValueError('上传文件为空。')
    if len(content) > DATA_AGENT_MAX_FILE_BYTES:
        raise ValueError('单次文件最大为 6 MB。')
    try:
        frame = pd.read_csv(io.BytesIO(content), dtype=object) if extension == 'csv' else pd.read_excel(io.BytesIO(content), dtype=object)
    except Exception as error:
        raise ValueError(f'无法解析表格：{str(error)[:160]}') from error
    frame.columns = [str(column).strip() for column in frame.columns]
    if not len(frame.columns) or len(frame) == 0:
        raise ValueError('表格没有可分析的数据。')
    if len(frame) > DATA_AGENT_MAX_ROWS:
        raise ValueError(f'单次最多分析 {DATA_AGENT_MAX_ROWS} 行。')
    rows = []
    for row_number, (_, source) in enumerate(frame.iterrows(), start=2):
        values = {column: normalize_cell(source[column]) for column in frame.columns}
        if any(value not in (None, '') for value in values.values()):
            rows.append({'_source_row': row_number, **values})
    if not rows:
        raise ValueError('未发现可导入的有效数据行。')
    return filename, list(frame.columns), rows

def data_agent_column(columns, *keywords):
    normalized = {column: re.sub(r'[\s_\-（）()]', '', column).lower() for column in columns}
    for keyword in keywords:
        token = re.sub(r'[\s_\-（）()]', '', keyword).lower()
        matched = next((column for column, value in normalized.items() if value == token), None)
        if matched:
            return matched
    for keyword in keywords:
        token = re.sub(r'[\s_\-（）()]', '', keyword).lower()
        matched = next((column for column, value in normalized.items() if token in value), None)
        if matched:
            return matched
    return ''

def data_agent_default_mapping(columns):
    team = data_agent_column(columns, '交付团队', '团队', 'delivery team', 'team')
    project = data_agent_column(columns, '项目集', '项目', 'project')
    metric_key = data_agent_column(columns, '指标', '指标名称', 'metric key', 'metric', '度量项')
    metric_value = data_agent_column(columns, '指标值', '数值', '值', 'metric value', 'value', '数量', '预估工时', '工时', 'hours', 'effort')
    return {'period_column':data_agent_column(columns, '周期', '月份', '日期', '时间', 'period', 'month', 'date'),
            'team_column':team, 'project_column':project, 'metric_key_column':metric_key,
            'metric_value_column':metric_value, 'time_grain':'month',
            'dimension_type':'team' if team else ('project' if project else 'all'),
            'status_column':data_agent_column(columns, '状态', 'status', 'state', '进度'), 'status_constant':'', 'status_mappings':[],
            'metric_key_constant':'', 'team_constant':'', 'project_constant':'', 'period_constant':'', 'metric_mappings':[]}

def data_agent_sanitize_mapping(mapping, columns):
    mapping = mapping if isinstance(mapping, dict) else {}
    default = data_agent_default_mapping(columns)
    clean = {}
    for field in ('period_column', 'team_column', 'project_column', 'status_column', 'metric_key_column', 'metric_value_column'):
        value = str(mapping.get(field, default[field]) or '').strip()
        clean[field] = value if value in columns else ''
    clean['time_grain'] = str(mapping.get('time_grain', default['time_grain']) or 'month').strip()
    clean['time_grain'] = clean['time_grain'] if clean['time_grain'] in GRAINS else 'month'
    clean['dimension_type'] = str(mapping.get('dimension_type', default['dimension_type']) or 'all').strip()
    clean['dimension_type'] = clean['dimension_type'] if clean['dimension_type'] in DIMENSIONS else 'all'
    clean['metric_key_constant'] = re.sub(r'[^a-zA-Z0-9_.:\-]', '_', str(mapping.get('metric_key_constant', '') or '').strip())[:120]
    clean['team_constant'] = str(mapping.get('team_constant', '') or '').strip()[:160]
    clean['project_constant'] = str(mapping.get('project_constant', '') or '').strip()[:160]
    clean['status_constant'] = str(mapping.get('status_constant', '') or '').strip()
    clean['status_constant'] = clean['status_constant'] if clean['status_constant'] in DATA_AGENT_STATUS_LABELS and clean['status_constant'] != 'unmapped' else ''
    clean['status_mappings'] = []
    for item in (mapping.get('status_mappings') if isinstance(mapping.get('status_mappings'), list) else [])[:40]:
        item = item if isinstance(item, dict) else {}
        source_value = str(item.get('source_value') or '').strip()[:160]
        normalized_status = str(item.get('normalized_status') or '').strip()
        if source_value and normalized_status in DATA_AGENT_STATUS_LABELS and normalized_status != 'unmapped':
            clean['status_mappings'].append({'source_value':source_value, 'normalized_status':normalized_status})
    period_constant = pd.to_datetime(mapping.get('period_constant'), errors='coerce')
    clean['period_constant'] = '' if pd.isna(period_constant) else str(period_constant.date())
    if not clean['metric_key_constant']:
        clean['metric_key_constant'] = 'custom_imported_metric'
    raw_metric_mappings = mapping.get('metric_mappings') if isinstance(mapping.get('metric_mappings'), list) else []
    has_explicit_metric_mappings = bool(raw_metric_mappings)
    if not raw_metric_mappings:
        raw_metric_mappings = [{'metric_key':clean['metric_key_constant'], 'metric_key_column':clean['metric_key_column'], 'value_column':clean['metric_value_column'], 'aggregation':'sum', 'filters':[]}]
    clean['metric_mappings'] = []
    for item in raw_metric_mappings[:12]:
        item = item if isinstance(item, dict) else {}
        raw_metric_key = str(item.get('metric_key') or clean['metric_key_constant']).strip()
        metric_name = str(item.get('metric_name') or '').strip()[:120]
        label_to_key = {label:key for key, label in DATA_AGENT_METRIC_LABELS.items()}
        if metric_name:
            metric_key = label_to_key.get(metric_name)
            if not metric_key:
                metric_key = 'custom_metric_' + hashlib.sha256(metric_name.encode('utf-8')).hexdigest()[:16]
        else:
            metric_key = re.sub(r'[^a-zA-Z0-9_.:\-]', '_', raw_metric_key)[:120]
            metric_name = DATA_AGENT_METRIC_LABELS.get(metric_key, '自定义导入指标')
        metric_key_column = str(item.get('metric_key_column') or ('' if has_explicit_metric_mappings else clean['metric_key_column'])).strip()
        value_column = str(item.get('value_column') or clean['metric_value_column']).strip()
        aggregation = str(item.get('aggregation') or 'sum').strip()
        if metric_key and aggregation in DATA_AGENT_AGGREGATIONS and (value_column in columns or aggregation == 'count'):
            filters = []
            for condition in (item.get('filters') if isinstance(item.get('filters'), list) else [])[:6]:
                condition = condition if isinstance(condition, dict) else {}
                column = str(condition.get('column') or '').strip()
                operator = str(condition.get('operator') or 'equals').strip()
                value = str(condition.get('value') or '').strip()[:160]
                if column in columns and operator in DATA_AGENT_FILTER_OPERATORS and (value or operator in {'not_empty', 'empty'}):
                    filters.append({'column':column, 'operator':operator, 'value':value})
            clean['metric_mappings'].append({'metric_key':metric_key, 'metric_name':metric_name, 'metric_key_column':metric_key_column if metric_key_column in columns else '', 'value_column':value_column if value_column in columns else '', 'aggregation':aggregation, 'filters':filters})
    if not clean['metric_mappings']:
        clean['metric_mappings'] = [{'metric_key':clean['metric_key_constant'], 'metric_name':DATA_AGENT_METRIC_LABELS.get(clean['metric_key_constant'], '自定义导入指标'), 'metric_key_column':clean['metric_key_column'], 'value_column':clean['metric_value_column'], 'aggregation':'sum', 'filters':[]}]
    return clean

def data_agent_filter_matches(row, filters):
    for condition in filters:
        actual = str(row.get(condition['column']) or '').strip()
        expected = condition['value']
        operator = condition['operator']
        if operator == 'equals' and actual != expected: return False
        if operator == 'not_equals' and actual == expected: return False
        if operator == 'contains' and expected not in actual: return False
        if operator == 'not_contains' and expected in actual: return False
        if operator == 'not_empty' and not actual: return False
        if operator == 'empty' and actual: return False
        if operator == 'in' and actual not in {item.strip() for item in expected.split(',') if item.strip()}: return False
    return True

def data_agent_suggest_normalized_status(value):
    token = str(value or '').strip().lower()
    if any(item in token for item in ('已关闭', '关闭', 'closed')): return 'closed'
    if any(item in token for item in ('已完成', '完成', '已解决', '解决', 'done', 'resolved', 'completed', 'complete')): return 'completed'
    if any(item in token for item in ('取消', '终止', 'cancel')): return 'cancelled'
    if any(item in token for item in ('进行', '开发', '处理中', 'in progress', 'doing')): return 'in_progress'
    return 'not_started'

def data_agent_status_values(rows, columns=None):
    columns = columns or []
    return {column:list(dict.fromkeys(str(row.get(column) or '').strip() for row in rows if str(row.get(column) or '').strip()))[:24] for column in columns}

def data_agent_apply_status_defaults(mapping, rows):
    column = mapping.get('status_column')
    if column and not mapping.get('status_mappings'):
        mapping['status_mappings'] = [{'source_value':value, 'normalized_status':data_agent_suggest_normalized_status(value)}
                                      for value in data_agent_status_values(rows, [column]).get(column, [])]
    return mapping

def data_agent_transform_rows(rows, mapping):
    if not (mapping['period_column'] or mapping['period_constant']) or not mapping.get('metric_mappings'):
        raise ValueError('请至少映射“周期/日期”和一个指标。')
    transformed, rejected = [], []
    for row in rows:
        parsed = pd.to_datetime(row.get(mapping['period_column']) if mapping['period_column'] else mapping['period_constant'], errors='coerce')
        if pd.isna(parsed):
            rejected.append({'source_row':row['_source_row'], 'reason':'周期或日期无法解析'})
            continue
        period = parsed.date().replace(day=1)
        team = str(row.get(mapping['team_column']) or '').strip() if mapping['team_column'] else mapping['team_constant']
        project = str(row.get(mapping['project_column']) or '').strip() if mapping['project_column'] else mapping['project_constant']
        source_status = str(row.get(mapping['status_column']) or '').strip() if mapping.get('status_column') else ''
        status_lookup = {item['source_value']:item['normalized_status'] for item in mapping.get('status_mappings', [])}
        normalized_status = status_lookup.get(source_status, mapping.get('status_constant') or 'unmapped')
        dimension_type = mapping['dimension_type']
        dimension_value = {'team':team or '未分配交付团队', 'project':project or '未分配项目集', 'all':'全部'}[dimension_type]
        label = {'month':period.strftime('%Y-%m'), 'quarter':f'{period.year}-Q{((period.month - 1) // 3) + 1}', 'year':str(period.year), 'week':f'{period.isocalendar().year}-W{period.isocalendar().week:02d}'}.get(mapping['time_grain'], period.strftime('%Y-%m'))
        row_valid = False
        row_eligible = False
        for metric in mapping['metric_mappings']:
            if not data_agent_filter_matches(row, metric.get('filters', [])):
                continue
            row_eligible = True
            if metric['aggregation'] == 'count':
                value = 1.0
            else:
                try: value = float(str(row.get(metric['value_column']) or '').replace(',', ''))
                except (TypeError, ValueError): value = None
            if value is None or not math.isfinite(value):
                continue
            metric_key = str(row.get(metric['metric_key_column']) or '').strip() if metric.get('metric_key_column') else metric['metric_key']
            metric_key = re.sub(r'[^a-zA-Z0-9_.:\-]', '_', metric_key)[:120] or 'custom_imported_metric'
            transformed.append({'source_row':row['_source_row'], 'time_grain':mapping['time_grain'], 'period_start':str(period),
                                'period_label':label, 'dimension_type':dimension_type, 'dimension_value':dimension_value,
                                'metric_key':metric_key, 'metric_value':round(value, 6), 'aggregation':metric['aggregation'], 'team':team, 'project':project,
                                'source_status':source_status, 'normalized_status':normalized_status})
            row_valid = True
        if row_eligible and not row_valid:
            rejected.append({'source_row':row['_source_row'], 'reason':'指标列无法按所选聚合方式解析'})
    if not transformed:
        raise ValueError('映射后没有可导入的数据；请检查周期和指标值列。')
    grouped = {}
    for row in transformed:
        key = tuple(row[field] for field in ('time_grain','period_start','period_label','dimension_type','dimension_value','metric_key','aggregation','team','project','source_status','normalized_status'))
        grouped.setdefault(key, []).append(row)
    aggregated = []
    for key, values in grouped.items():
        aggregation = values[0]['aggregation']; numbers = [row['metric_value'] for row in values]
        value = {'sum':sum(numbers), 'count':sum(numbers), 'average':sum(numbers) / len(numbers), 'min':min(numbers), 'max':max(numbers), 'latest':values[-1]['metric_value']}[aggregation]
        item = {field:values[0][field] for field in values[0] if field != 'aggregation'}
        item['source_row'] = min(row['source_row'] for row in values); item['metric_value'] = round(value, 6)
        aggregated.append(item)
    return aggregated, rejected

def data_agent_mapping_suggestion(columns, rows, import_instructions=''):
    mapping = data_agent_sanitize_mapping(data_agent_default_mapping(columns), columns)
    recommendations = data_agent_reference_options(columns, mapping, import_instructions)
    result = analyze({'assessment_kind':'data_import_mapping', 'title':'数据智能体字段映射',
                      'columns':columns, 'sample_rows':[{key:value for key, value in row.items() if key != '_source_row'} for row in rows[:12]],
                      'allowed_mapping_fields':list(DATA_AGENT_FIELDS), 'deterministic_mapping':mapping,
                      'import_instructions':str(import_instructions or '')[:1200],
                      'metric_name_recommendations':recommendations['recommended_metric_keys'], 'max_tokens':420})
    if result.get('mode') == 'llm':
        try:
            candidate = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', result.get('text','').strip(), flags=re.I))
            mapping = data_agent_sanitize_mapping(candidate.get('mapping', candidate), columns)
        except (TypeError, ValueError, json.JSONDecodeError):
            result = {**result, 'mode':'fallback', 'warning':'模型映射结果未满足受控 JSON 格式，已使用规则映射。'}
    return data_agent_apply_status_defaults(mapping, rows), result

def data_agent_missing_questions(mapping, requirement_ledger=False):
    questions = []
    if not mapping.get('project_column') and not mapping.get('project_constant'):
        questions.append({'field':'project_constant', 'label':'项目集', 'hint':'此文件未识别项目集，请输入本次导入归属的项目集。', 'required':requirement_ledger})
    if not mapping.get('team_column') and not mapping.get('team_constant'):
        questions.append({'field':'team_constant', 'label':'交付团队', 'hint':'此文件未识别交付团队，请输入本次导入归属的交付团队。', 'required':requirement_ledger})
    if not mapping.get('period_column') and not mapping.get('period_constant'):
        questions.append({'field':'period_constant', 'label':'统计周期', 'hint':'请输入统一归集日期，例如 2026-06-01。', 'required':True, 'type':'date'})
    if requirement_ledger and not mapping.get('status_column') and not mapping.get('status_constant'):
        questions.append({'field':'status_constant', 'label':'状态口径', 'hint':'未识别状态列。请在下方选择本批数据的固定标准状态。', 'required':True})
    if requirement_ledger and mapping.get('status_column') and not mapping.get('status_mappings'):
        questions.append({'field':'status_mappings', 'label':'状态映射', 'hint':'请把源状态映射为标准状态后再确认导入。', 'required':True})
    return questions

def data_agent_requirement_ledger(columns):
    names = {str(column).strip() for column in columns}
    return bool(names & {'需求ID', '需求类型', '用户故事ID', '用户故事'})

def data_agent_reference_options(columns, mapping, import_instructions=''):
    """Offer governed choices while retaining free-text creation for new master data."""
    try:
        teams = [row['value'] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team' ORDER BY 1") if row.get('value')]
        projects = [row['value'] for row in query("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='project' ORDER BY 1") if row.get('value')]
    except (subprocess.CalledProcessError, KeyError):
        teams, projects = [], []
    try:
        teams.extend(row['value'] for row in query("SELECT DISTINCT source_team AS value FROM metric_import_eav WHERE source_team IS NOT NULL AND source_team<>'' ORDER BY 1") if row.get('value'))
        projects.extend(row['value'] for row in query("SELECT DISTINCT source_project AS value FROM metric_import_eav WHERE source_project IS NOT NULL AND source_project<>'' ORDER BY 1") if row.get('value'))
        imported_metrics = [row['value'] for row in query("SELECT DISTINCT metric_key AS value FROM metric_import_eav ORDER BY 1") if row.get('value')]
    except (subprocess.CalledProcessError, KeyError):
        imported_metrics = []
    metric_keys = {str(item.get('metric_key') or '') for item in METRIC_ENCYCLOPEDIA}
    metric_keys.update({'planned_requirement_count', 'planned_business_requirement_count', 'planned_technical_requirement_count',
                        'planned_requirement_effort_hours', 'custom_imported_metric'})
    metric_keys.update(imported_metrics)
    lowered = (' '.join(str(column) for column in columns) + ' ' + str(import_instructions)).lower()
    recommended = []
    if data_agent_requirement_ledger(columns) or '需求' in lowered:
        recommended.extend(['planned_requirement_effort_hours', 'planned_requirement_count', 'planned_business_requirement_count', 'planned_technical_requirement_count'])
    if any(token in lowered for token in ('工时', 'hours', 'effort')):
        recommended.append('planned_requirement_effort_hours')
    if mapping.get('metric_key_constant') and mapping['metric_key_constant'] != 'custom_imported_metric':
        recommended.insert(0, mapping['metric_key_constant'])
    metric_options = [{'key':key, 'name':DATA_AGENT_METRIC_LABELS[key]} for key in sorted(metric_keys) if key in DATA_AGENT_METRIC_LABELS]
    return {'teams':sorted(set(teams))[:400], 'projects':sorted(set(projects))[:400], 'metric_keys':sorted(metric_keys), 'metric_options':metric_options,
            'recommended_metric_keys':list(dict.fromkeys(recommended))[:6]}

def data_agent_metric_label(metric_key, mapping=None):
    """Keep generated metric codes internal when supplemental facts are presented."""
    if isinstance(mapping, str):
        try:
            mapping = json.loads(mapping)
        except (TypeError, ValueError, json.JSONDecodeError):
            mapping = {}
    if isinstance(mapping, dict):
        for rule in mapping.get('metric_mappings') or []:
            if isinstance(rule, dict) and rule.get('metric_key') == metric_key and rule.get('metric_name'):
                return str(rule['metric_name'])
    return DATA_AGENT_METRIC_LABELS.get(metric_key, '自定义导入指标')

def data_agent_analysis_trace(columns, mapping, questions, valid_rows, rejected_rows, mode='algorithm'):
    mapped = [('周期/日期', mapping.get('period_column') or mapping.get('period_constant')),
              ('交付团队', mapping.get('team_column') or mapping.get('team_constant')),
              ('项目集', mapping.get('project_column') or mapping.get('project_constant')),
              ('状态', mapping.get('status_column') or mapping.get('status_constant')),
              ('指标名称', mapping.get('metric_key_column') or mapping.get('metric_key_constant')),
              ('指标值', mapping.get('metric_value_column'))]
    resolved = '；'.join(f'{label} -> {value}' for label, value in mapped if value) or '尚未形成可用字段映射'
    metric_rules = mapping.get('metric_mappings') or []
    condition_count = sum(len(item.get('filters') or []) for item in metric_rules if isinstance(item, dict))
    rule_summary = f'；{len(metric_rules)} 条指标规则，{condition_count} 条适用条件（每条规则内按全部满足执行）'
    missing = '、'.join(item['label'] for item in questions) or '未发现需要补充的关键治理口径'
    return [
        {'id':'parse', 'title':'解析源文件', 'detail':f'识别 {len(columns)} 个字段，读取 {valid_rows + rejected_rows} 条有效源记录。'},
        {'id':'mapping', 'title':'推断字段与指标映射', 'detail':resolved + rule_summary},
        {'id':'model', 'title':'校验映射建议', 'detail':'所选模型已在受控字段白名单内给出建议。' if mode == 'model' else '当前使用规则与字段语义完成映射建议。'},
        {'id':'gaps', 'title':'识别缺失治理口径', 'detail':missing},
        {'id':'preview', 'title':'生成 EAV 预览', 'detail':f'可导入 {valid_rows} 条，拒绝 {rejected_rows} 条；确认前不会写入数据库。'},
    ]

def data_agent_schema_interview(columns, rows, mapping):
    numeric_columns = []
    for column in columns:
        values = []
        for row in rows[:80]:
            try: values.append(float(str(row.get(column) or '').replace(',', '')))
            except (TypeError, ValueError): pass
        if len(values) >= min(3, max(1, len(rows))): numeric_columns.append(column)
    interview = []
    if numeric_columns:
        interview.append({'id':'metrics', 'title':'指标列与聚合方式', 'detail':f'检测到数值候选列：{ "、".join(numeric_columns[:8]) }。请在下方为每个需要导入的指标选择来源列和聚合方式（求和、平均、计数、最小、最大或最新值）。'})
    else:
        interview.append({'id':'metrics', 'title':'指标列与聚合方式', 'detail':'未可靠识别数值列。请选取一个字段作为指标值，或新增“计数”指标以按记录数统计。'})
    if not mapping.get('period_column') and not mapping.get('period_constant'):
        interview.append({'id':'time', 'title':'时间口径', 'detail':'未识别日期字段。请提供统一统计周期，或指定可作为日期的源列。'})
    else:
        interview.append({'id':'time', 'title':'时间口径', 'detail':f"当前建议使用：{mapping.get('period_column') or mapping.get('period_constant')}；请确认其代表发生、计划、完成还是快照日期。"})
    if not mapping.get('team_column') and not mapping.get('team_constant'):
        interview.append({'id':'team', 'title':'交付团队归属', 'detail':'未识别交付团队字段。请从已有团队选择或输入本批次的新团队。'})
    if not mapping.get('project_column') and not mapping.get('project_constant'):
        interview.append({'id':'project', 'title':'项目集归属', 'detail':'未识别项目集字段。请从已有项目集选择或输入本批次的新项目集。'})
    return interview

def presentation_masking_enabled():
    """Return the current browser's display-only masking preference."""
    return request.cookies.get(PRESENTATION_MASK_COOKIE) == '1'


def presentation_identity_replacements():
    """Return stable display-only aliases for known teams and people.

    The lookup is intentionally used only after a response has been produced.
    No source table, API request, metric key, or calculation is modified.
    """
    now = time.monotonic()
    if now < PRESENTATION_IDENTITY_CACHE['expires_at']:
        return PRESENTATION_IDENTITY_CACHE['replacements']
    with PRESENTATION_IDENTITY_LOCK:
        if now < PRESENTATION_IDENTITY_CACHE['expires_at']:
            return PRESENTATION_IDENTITY_CACHE['replacements']
        def values(sql):
            try:
                return {str(row.get('value') or '').strip() for row in query(sql)}
            except Exception:
                return set()
        teams = set().union(
            values("SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team'"),
            values("SELECT DISTINCT delivery_team AS value FROM jira_issues"),
            values("SELECT DISTINCT delivery_team AS value FROM workforce_assignments"),
            values("SELECT DISTINCT delivery_team AS value FROM sa_team_assignments"),
        )
        people = set().union(
            values("SELECT DISTINCT display_name AS value FROM workforce_people"),
            values("SELECT DISTINCT sa_name AS value FROM sa_team_assignments"),
            values("SELECT DISTINCT entity_name AS value FROM sa_metric_eav WHERE entity_type='architect'"),
        )
        replacements = []
        for kind, entries, label in (('team', teams, '交付团队'), ('person', people, '成员')):
            for entry in entries:
                normalized = str(entry).strip()
                if normalized.lower() in PRESENTATION_IDENTITY_EXCLUSIONS or len(normalized) < 2:
                    continue
                digest = hashlib.sha256(f'{kind}:{normalized}'.encode('utf-8')).hexdigest()[:6].upper()
                replacements.append((normalized, f'{label}-{digest}'))
        # Longest match first prevents a short member/team name from partially
        # replacing a longer one in a page response.
        result = tuple(sorted(set(replacements), key=lambda item: len(item[0]), reverse=True))
        PRESENTATION_IDENTITY_CACHE.update({'expires_at': now + PRESENTATION_IDENTITY_CACHE_TTL_SECONDS, 'replacements': result})
        return result


def presentation_identity_alias(kind, value):
    normalized = str(value or '').strip()
    if normalized.lower() in PRESENTATION_IDENTITY_EXCLUSIONS or len(normalized) < 2:
        return ''
    digest = hashlib.sha256(f'{kind}:{normalized}'.encode('utf-8')).hexdigest()[:6].upper()
    return f'{"交付团队" if kind == "team" else "成员"}-{digest}'


def presentation_identity_original(value, replacements=None):
    """Resolve a display-only alias back to its server-side identity.

    Masked API responses deliberately contain aliases, which a browser may
    subsequently send back in a team/person filter or a drill-down link.  The
    underlying queries must always receive the original value; otherwise a
    masked label is treated as a new, non-existent team and the time-range
    result appears to disappear.  This reverse lookup stays on the server and
    never exposes the original identity to the browser.
    """
    candidate = str(value or '').strip()
    if not candidate:
        return candidate
    aliases = presentation_identity_replacements() if replacements is None else replacements
    return next((original for original, alias in aliases if alias == candidate), candidate)


@app.before_request
def resolve_presentation_aliases_in_query_string():
    """Accept masked display aliases in URL filters and chart drill-downs.

    The UI can safely keep using the labels it received from a masked API.  At
    the request boundary they are converted to their original database values
    before any endpoint reads ``request.args``.  Dates, metric keys and item
    IDs are unchanged.
    """
    if not presentation_masking_enabled() or not request.query_string:
        return None
    replacements = presentation_identity_replacements()
    aliases = {alias: original for original, alias in replacements}
    if not aliases:
        return None
    original_pairs = parse_qsl(request.query_string.decode('utf-8'), keep_blank_values=True)
    normalized_pairs = [(key, aliases.get(value, value)) for key, value in original_pairs]
    if normalized_pairs != original_pairs:
        query_string = urlencode(normalized_pairs, doseq=True)
        request.environ['QUERY_STRING'] = query_string
        request.query_string = query_string.encode('utf-8')
        # Werkzeug evaluates ``args`` lazily.  Deleting a pre-existing cached
        # value also keeps this robust if an earlier extension inspected it.
        request.__dict__.pop('args', None)
    return None


def presentation_payload_replacements(payload):
    """Discover identity values in the outgoing JSON itself as a safe fallback.

    This covers screens such as workforce and risk actions even if a newly
    imported team/person is not yet present in the small identity cache.
    """
    found = []
    def add(kind, value):
        if isinstance(value, str):
            alias = presentation_identity_alias(kind, value)
            if alias: found.append((value.strip(), alias))
        elif isinstance(value, list):
            for item in value: add(kind, item)
    def visit(value, parent_key=''):
        if isinstance(value, list):
            for item in value: visit(item, parent_key)
        elif isinstance(value, dict):
            entity_type = str(value.get('entity_type') or '').lower()
            if entity_type in {'team', 'architect'} and isinstance(value.get('entity_name'), str):
                add('team' if entity_type == 'team' else 'person', value['entity_name'])
            for key, item in value.items():
                lowered = str(key).lower()
                if lowered in PRESENTATION_TEAM_KEYS: add('team', item)
                if lowered in PRESENTATION_PERSON_KEYS: add('person', item)
                visit(item, lowered)
    visit(payload)
    return tuple(sorted(set(found), key=lambda item: len(item[0]), reverse=True))


def mask_presentation_text(value, replacements=None):
    masked = PRESENTATION_BRAND_PATTERN.sub('***', str(value))
    # Flask's default JSON serializer uses ASCII escapes for Chinese text.
    # The browser decodes those escapes after receiving the response, so mask
    # their serialized form too; otherwise an API response can bypass a
    # perfectly valid Unicode replacement list.
    masked = masked.replace(json.dumps('沃尔沃', ensure_ascii=True)[1:-1], '***')
    aliases = presentation_identity_replacements() if replacements is None else replacements
    for original, alias in aliases:
        masked = masked.replace(original, alias)
        escaped_original = json.dumps(original, ensure_ascii=True)[1:-1]
        if escaped_original != original:
            masked = masked.replace(escaped_original, json.dumps(alias, ensure_ascii=True)[1:-1])
    return masked

@app.after_request
def apply_presentation_masking(response):
    """Mask display responses only; source data and calculations stay untouched."""
    if not presentation_masking_enabled():
        return response
    # A response is specific to this browser preference.  Never let a raw
    # response cached before the switch was enabled reappear in a later view.
    response.cache_control.no_store = True
    response.cache_control.no_cache = True
    response.vary.add('Cookie')
    if response.is_streamed:
        if response.mimetype != 'text/event-stream':
            return response
        replacements = presentation_identity_replacements()
        source = response.response
        def masked_stream():
            pending = ''
            for chunk in source:
                pending += chunk.decode('utf-8') if isinstance(chunk, bytes) else str(chunk)
                # A transport chunk can stop in the middle of an SSE event.
                # Hold only until that event boundary, then mask the whole
                # event so an identity split between chunks cannot escape.
                while '\n\n' in pending:
                    event, pending = pending.split('\n\n', 1)
                    yield mask_presentation_text(f'{event}\n\n', replacements)
            if pending:
                yield mask_presentation_text(pending, replacements)
        response.response = stream_with_context(masked_stream())
        return response
    if response.mimetype not in {'text/html', 'application/json'}:
        return response
    raw = response.get_data(as_text=True)
    replacements = presentation_identity_replacements()
    if response.mimetype == 'application/json':
        try:
            # Cached aliases are canonical. Dynamic inspection protects a
            # just-imported identity without changing an existing alias.
            dynamic = dict(presentation_payload_replacements(json.loads(raw)))
            dynamic.update(dict(replacements))
            replacements = tuple(sorted(dynamic.items(), key=lambda item: len(item[0]), reverse=True))
        except (TypeError, ValueError):
            pass
    response.set_data(mask_presentation_text(raw, replacements))
    return response

EVIDENCE_COLUMNS = {
    'communication': ['日期', '组织', '交付团队', '项目集', '架构师', '沟通类型', '干系人', '议题', '决策或行动项', '行动项状态', '风险等级', '证据链接'],
    'deliverable': ['日期', '组织', '交付团队', '项目集', '架构师', '产出物类型', '产出物名称', '版本', '责任人', '评审状态', '完整性评分', '可追溯性评分', '证据链接'],
}
WORKFORCE_IMPORT_COLUMNS = ['员工编号', '姓名', '岗位', '生效月份', '交付团队', '项目集', '人员状态', '变动类型', 'FTE', '账户动作', '账户编号', '账户名称', '账户类型', '账户状态']
WORKFORCE_IMPORT_REQUIRED = ['员工编号', '生效月份', '交付团队', '人员状态']

def normalize_cell(value):
    if value is None or pd.isna(value): return None
    value = str(value).strip()
    return value or None

def evidence_rows_from_upload(evidence_type, file):
    filename = file.filename or ''
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in {'xlsx', 'xls', 'csv'}:
        raise ValueError('仅支持 .xlsx、.xls 或 .csv 文件。')
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    try:
        if extension == 'csv':
            frame = pd.read_csv(io.BytesIO(content), dtype=object)
        else:
            frame = pd.read_excel(io.BytesIO(content), dtype=object)
    except Exception as error:
        raise ValueError(f'无法解析表格：{str(error)[:160]}') from error
    frame.columns = [str(column).strip() for column in frame.columns]
    required = EVIDENCE_COLUMNS[evidence_type]
    missing = [column for column in required if column not in frame.columns]
    if missing: raise ValueError('缺少必填列：' + '、'.join(missing))
    rows = []
    for index, source in frame[required].iterrows():
        item = {column: normalize_cell(source[column]) for column in required}
        if not any(item.values()): continue
        raw_date = item['日期']
        parsed = pd.to_datetime(raw_date, errors='coerce')
        if pd.isna(parsed): raise ValueError(f'第 {index + 2} 行的“日期”无效。')
        if not item['交付团队'] and not item['项目集'] and not item['架构师']:
            raise ValueError(f'第 {index + 2} 行至少填写交付团队、项目集或架构师之一。')
        item['日期'] = parsed.date()
        for score in ('完整性评分', '可追溯性评分'):
            if score in item and item[score] is not None:
                try: item[score] = float(item[score])
                except (TypeError, ValueError) as error: raise ValueError(f'第 {index + 2} 行的“{score}”必须为 0 至 5 的数值。') from error
                if not 0 <= item[score] <= 5: raise ValueError(f'第 {index + 2} 行的“{score}”必须介于 0 和 5。')
        rows.append(item)
    if not rows: raise ValueError('未发现可导入的有效数据行。')
    return rows, filename, required


def workforce_rows_from_upload(file):
    filename = file.filename or ''
    extension = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if extension not in {'xlsx', 'xls', 'csv'}:
        raise ValueError('仅支持 .xlsx、.xls 或 .csv 文件。')
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    try:
        if extension == 'csv':
            frame = pd.read_csv(io.BytesIO(content), dtype=object)
        else:
            sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=object)
            frame = sheets.get('员工账户导入')
            if frame is None:
                frame = next((item for item in sheets.values() if set(WORKFORCE_IMPORT_REQUIRED).issubset({str(column).strip() for column in item.columns})), None)
            if frame is None: frame = next(iter(sheets.values()))
    except Exception as error:
        raise ValueError(f'无法解析表格：{str(error)[:160]}') from error
    frame.columns = [str(column).strip() for column in frame.columns]
    missing = [column for column in WORKFORCE_IMPORT_REQUIRED if column not in frame.columns]
    if missing: raise ValueError('缺少必填列：' + '、'.join(missing))
    if len(frame) > 1000: raise ValueError('单次最多导入 1000 行。')
    rows = []
    for index, source in frame.iterrows():
        row = {column: normalize_cell(source[column]) if column in frame.columns else None for column in WORKFORCE_IMPORT_COLUMNS}
        if not any(row.values()): continue
        required_missing = [column for column in WORKFORCE_IMPORT_REQUIRED if not row[column]]
        if required_missing: raise ValueError(f'第 {index + 2} 行缺少：' + '、'.join(required_missing))
        parsed_month = pd.to_datetime(row['生效月份'], errors='coerce')
        if pd.isna(parsed_month): raise ValueError(f'第 {index + 2} 行的“生效月份”无效。')
        row['生效月份'] = parsed_month.to_period('M').to_timestamp().date()
        status = row['人员状态'].lower()
        if status not in {'active', 'left', '在岗', '离职'}: raise ValueError(f'第 {index + 2} 行的“人员状态”仅支持 在岗、离职、active 或 left。')
        row['人员状态'] = 'active' if status in {'active', '在岗'} else 'left'
        row['变动类型'] = {'入职':'hire', '转入':'transfer_in', '转出':'transfer_out', '离职':'leave', '稳定':'stable'}.get(row['变动类型'], row['变动类型'] or 'stable')
        if row['变动类型'] not in {'stable', 'hire', 'transfer_in', 'transfer_out', 'leave'}:
            raise ValueError(f'第 {index + 2} 行的“变动类型”无效。')
        try: row['FTE'] = float(row['FTE']) if row['FTE'] is not None else 1.0
        except (TypeError, ValueError) as error: raise ValueError(f'第 {index + 2} 行的 FTE 必须是 0 至 1 的数值。') from error
        if not 0 < row['FTE'] <= 1: raise ValueError(f'第 {index + 2} 行的 FTE 必须介于 0 和 1。')
        if row['账户动作'] and row['账户动作'] not in {'新增', '更新', '停用'}:
            raise ValueError(f'第 {index + 2} 行的“账户动作”仅支持 新增、更新 或 停用。')
        rows.append(row)
    if not rows: raise ValueError('未发现可导入的有效数据行。')
    return rows, filename


def persist_workforce_import(rows, filename):
    batch_id = 'workforce_' + uuid.uuid4().hex
    people = {row['employee_id']: row for row in query('SELECT employee_id,display_name,role_name,employment_start,employment_end FROM workforce_people')}
    assignments = {(row['employee_id'], row['effective_month']): row for row in query('SELECT employee_id,effective_month,delivery_team,project,employment_status,change_type,fte FROM workforce_assignments')}
    accounts = {row['account_id']: row for row in query('SELECT account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at FROM workforce_accounts')}
    statements, logs = [], []
    inserted = updated = skipped = 0

    def log(employee_id, entity_type, action_type, field_name=None, before=None, after=None, month=None):
        logs.append((employee_id, entity_type, action_type, field_name, before, after, month))

    for row in rows:
        employee_id, month = row['员工编号'], row['生效月份']
        person = people.get(employee_id)
        if not person:
            statements.append(f"INSERT INTO workforce_people (employee_id,display_name,role_name,employment_start,employment_end,source_kind) VALUES ({sql_lit(employee_id)},{sql_lit(row['姓名'] or employee_id)},{sql_lit(row['岗位'] or '未设置岗位')},{sql_lit(month)},{'NULL' if row['人员状态']=='active' else sql_lit(month)},'user_upload')")
            people[employee_id] = {'employee_id':employee_id, 'display_name':row['姓名'] or employee_id, 'role_name':row['岗位'] or '未设置岗位', 'employment_start':str(month), 'employment_end':None}
            log(employee_id, 'person', 'created', '员工', None, row['姓名'] or employee_id, month); inserted += 1
        else:
            updates = {'display_name': row['姓名'], 'role_name': row['岗位']}
            changed = False
            for field, value in updates.items():
                if value and str(person.get(field) or '') != value:
                    statements.append(f"UPDATE workforce_people SET {field}={sql_lit(value)},source_kind='user_upload' WHERE employee_id={sql_lit(employee_id)}")
                    log(employee_id, 'person', 'updated', field, person.get(field), value, month); person[field] = value; changed = True
            if changed: updated += 1
        assignment_key = (employee_id, str(month))
        assignment = assignments.get(assignment_key)
        desired = {'delivery_team':row['交付团队'], 'project':row['项目集'], 'employment_status':row['人员状态'], 'change_type':row['变动类型'], 'fte':str(row['FTE'])}
        if not assignment:
            statements.append(f"INSERT INTO workforce_assignments (employee_id,effective_month,delivery_team,project,employment_status,change_type,fte) VALUES ({sql_lit(employee_id)},{sql_lit(month)},{sql_lit(desired['delivery_team'])},{sql_lit(desired['project']) if desired['project'] else 'NULL'},{sql_lit(desired['employment_status'])},{sql_lit(desired['change_type'])},{row['FTE']})")
            assignments[assignment_key] = {**desired, 'employee_id':employee_id, 'effective_month':str(month)}
            log(employee_id, 'assignment', 'created', '月度快照', None, desired['delivery_team'], month); inserted += 1
        else:
            changed_fields = [field for field, value in desired.items() if str(assignment.get(field) or '') != str(value or '')]
            if changed_fields:
                sets = ','.join(f"{field}={sql_lit(desired[field]) if desired[field] is not None else 'NULL'}" for field in changed_fields)
                statements.append(f"UPDATE workforce_assignments SET {sets} WHERE employee_id={sql_lit(employee_id)} AND effective_month={sql_lit(month)}")
                for field in changed_fields: log(employee_id, 'assignment', 'updated', field, assignment.get(field), desired[field], month)
                assignment.update(desired); updated += 1
        if row['账户动作']:
            account_id = row['账户编号'] or f"UPL-{employee_id}-{(row['账户类型'] or '账号').upper()}"
            account = accounts.get(account_id)
            account_status = 'disabled' if row['账户动作'] == '停用' else (row['账户状态'] or 'active')
            if not account:
                statements.append(f"INSERT INTO workforce_accounts (account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at,source_kind) VALUES ({sql_lit(account_id)},{sql_lit(employee_id)},{sql_lit(row['账户名称'] or account_id)},{sql_lit(row['账户类型'] or '企业账号')},{sql_lit(account_status)},{sql_lit(month)},{sql_lit(month) if account_status=='disabled' else 'NULL'},'user_upload')")
                accounts[account_id] = {'account_id':account_id, 'employee_id':employee_id, 'account_name':row['账户名称'] or account_id, 'account_type':row['账户类型'] or '企业账号', 'account_status':account_status}
                log(employee_id, 'account', 'created' if account_status != 'disabled' else 'disabled', 'account_status', None, account_status, month); inserted += 1
            else:
                account_updates = {'account_name':row['账户名称'] or account.get('account_name'), 'account_type':row['账户类型'] or account.get('account_type'), 'account_status':account_status}
                changed_fields = [field for field, value in account_updates.items() if str(account.get(field) or '') != str(value or '')]
                if changed_fields:
                    sets = ','.join(f"{field}={sql_lit(account_updates[field])}" for field in changed_fields)
                    sets += f",deactivated_at={'NULL' if account_status!='disabled' else sql_lit(month)},source_kind='user_upload'"
                    statements.append(f"UPDATE workforce_accounts SET {sets} WHERE account_id={sql_lit(account_id)}")
                    for field in changed_fields:
                        action = 'disabled' if field == 'account_status' and account_status == 'disabled' else 'updated'
                        log(employee_id, 'account', action, field, account.get(field), account_updates[field], month)
                    account.update(account_updates); updated += 1
        if not logs or logs[-1][0] != employee_id: skipped += 1
    log_values = ','.join('(' + ','.join([sql_lit(batch_id), sql_lit(item[0]), sql_lit(item[1]), sql_lit(item[2]), sql_lit(item[3]) if item[3] else 'NULL', sql_lit(item[4]) if item[4] is not None else 'NULL', sql_lit(item[5]) if item[5] is not None else 'NULL', sql_lit(item[6]) if item[6] else 'NULL']) + ')' for item in logs)
    statements.insert(0, f"INSERT INTO workforce_import_batches (batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note) VALUES ({sql_lit(batch_id)},{sql_lit(filename)},{len(rows)},{inserted},{updated},{skipped},'user_upload','Excel 增量导入')")
    if log_values: statements.append(f"INSERT INTO workforce_update_logs (batch_id,employee_id,entity_type,action_type,field_name,before_value,after_value,effective_month) VALUES {log_values}")
    query('BEGIN;' + ';'.join(statements) + ';COMMIT;')
    return {'batch_id':batch_id, 'row_count':len(rows), 'inserted_count':inserted, 'updated_count':updated, 'skipped_count':skipped}

def persist_evidence(evidence_type, rows, filename, columns):
    upload_id = 'evidence_' + uuid.uuid4().hex
    if evidence_type == 'communication':
        db_columns = ['upload_id', 'evidence_date', 'organization', 'delivery_team', 'project', 'architect', 'communication_type', 'stakeholder', 'topic', 'decision_or_action', 'action_status', 'risk_level', 'evidence_link']
        source_columns = ['日期', '组织', '交付团队', '项目集', '架构师', '沟通类型', '干系人', '议题', '决策或行动项', '行动项状态', '风险等级', '证据链接']
        table = 'cmmi_communication_evidence'
    else:
        db_columns = ['upload_id', 'evidence_date', 'organization', 'delivery_team', 'project', 'architect', 'artifact_type', 'artifact_name', 'version', 'owner_name', 'review_status', 'completeness_score', 'traceability_score', 'evidence_link']
        source_columns = ['日期', '组织', '交付团队', '项目集', '架构师', '产出物类型', '产出物名称', '版本', '责任人', '评审状态', '完整性评分', '可追溯性评分', '证据链接']
        table = 'cmmi_deliverable_evidence'
    values = []
    for row in rows:
        fields = [sql_lit(upload_id)] + [sql_lit(row[column].isoformat() if column == '日期' else row[column]) if row[column] is not None else 'NULL' for column in source_columns]
        values.append('(' + ', '.join(fields) + ')')
    query(f"""BEGIN;
      INSERT INTO cmmi_evidence_uploads (upload_id, evidence_type, source_filename, row_count, columns)
      VALUES ({sql_lit(upload_id)}, {sql_lit(evidence_type)}, {sql_lit(filename)}, {len(rows)}, {sql_lit(json.dumps(columns, ensure_ascii=False))}::jsonb);
      INSERT INTO {table} ({', '.join(db_columns)}) VALUES {', '.join(values)};
      COMMIT;""")
    return upload_id

def save_knowledge_documents(documents, replace_sources=()):
    if not documents: return 0
    deletions = []
    for source in replace_sources:
        source_ids = [document['knowledge_id'] for document in documents if document['source_type'] == source]
        keep = ','.join(sql_lit(item) for item in source_ids) or "''"
        deletions.append(f"DELETE FROM knowledge_documents WHERE source_type={sql_lit(source)} AND knowledge_id NOT IN ({keep});")
    values = []
    for document in documents:
        values.append('(' + ','.join([
            sql_lit(document['knowledge_id']), sql_lit(document['source_type']), sql_lit(document['title']),
            sql_lit(document['content']), sql_lit(document.get('source_ref') or ''),
            sql_lit(json.dumps(document.get('metadata') or {}, ensure_ascii=False)) + '::jsonb',
            sql_lit(json.dumps(vectorize(document['content']), ensure_ascii=False)) + '::jsonb']) + ')')
    edge_values = []
    for document in documents:
        label = str((document.get('metadata') or {}).get('category') or document['source_type'])
        edge_values.append(f"({sql_lit(document['knowledge_id'])},{sql_lit(label)},'来自',1)")
    query(f"""BEGIN; {''.join(deletions)}
      INSERT INTO knowledge_documents (knowledge_id,source_type,title,content,source_ref,metadata,vector_json) VALUES {','.join(values)}
      ON CONFLICT (knowledge_id) DO UPDATE SET source_type=EXCLUDED.source_type, title=EXCLUDED.title,
        content=EXCLUDED.content, source_ref=EXCLUDED.source_ref, metadata=EXCLUDED.metadata,
        vector_json=EXCLUDED.vector_json, updated_at=now();
      INSERT INTO knowledge_graph_edges (from_knowledge_id,to_label,relation_type,weight) VALUES {','.join(edge_values)}
        ON CONFLICT (from_knowledge_id,to_label,relation_type) DO UPDATE SET weight=EXCLUDED.weight;
      COMMIT;""")
    return len(documents)

def sync_system_knowledge():
    documents = seed_documents()
    for row in query("""SELECT id,artifact_name,artifact_type,project,version,review_status,completeness_score,traceability_score,evidence_link
                         FROM cmmi_deliverable_evidence ORDER BY artifact_name LIMIT 200"""):
        documents.append(make_document('knowledge_asset', row.get('artifact_name'),
            f"产出物类型：{row.get('artifact_type')}；项目：{row.get('project')}；版本：{row.get('version')}；评审：{row.get('review_status')}；完整性：{row.get('completeness_score')}；可追溯性：{row.get('traceability_score')}",
            {'category':'组织产出物'}, f"artifact:{row.get('id')}", stable=True))
    for row in query("""SELECT meeting_id,occurred_at::date AS occurred_at,delivery_team,project,meeting_type,title,quality_score,cmmi_score,action_item_count
                         FROM meeting_records ORDER BY occurred_at DESC LIMIT 500"""):
        documents.append(make_document('communication', row.get('title'),
            f"日期：{row.get('occurred_at')}；团队：{row.get('delivery_team')}；项目：{row.get('project')}；沟通类型：{row.get('meeting_type')}；质量：{row.get('quality_score')}；CMMI：{row.get('cmmi_score')}；行动项：{row.get('action_item_count')}",
            {'category':'沟通管理', 'team':row.get('delivery_team'), 'project':row.get('project')}, f"meeting:{row.get('meeting_id')}", stable=True))
    for row in query("""SELECT period_label,
          max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
          max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects,
          max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS points
        FROM metric_eav WHERE time_grain='month' AND dimension_type='all' GROUP BY period_label ORDER BY period_label"""):
        documents.append(make_document('delivery_efficiency', f"{row.get('period_label')} 研发效能",
            f"月份：{row.get('period_label')}；百人天吞吐量：{row.get('throughput')}；百人天缺陷率：{row.get('defects')}；完成故事点：{row.get('points')}",
            {'category':'研发效能数据', 'period':row.get('period_label')}, f"metric:{row.get('period_label')}", stable=True))
    return save_knowledge_documents(documents, ('cmmi3_professional','knowledge_asset','communication','delivery_efficiency'))

def sync_ops_ticket_knowledge_data():
    docs=[]
    for row in query("""SELECT endpoint,coalesce(nullif(category_1,''),'未分类') category_1,coalesce(nullif(category_2,''),'未分类') category_2,count(*) ticket_count,count(*) FILTER (WHERE overdue) overdue_count,max(coalesce(nullif(summary,''),'未填写概述')) examples FROM ops_tickets GROUP BY 1,2,3 ORDER BY ticket_count DESC LIMIT 500"""):
        side=row['endpoint']; title=f"{side}运维 · {row['category_1']} / {row['category_2']}"
        content=f"工单量：{row['ticket_count']}；超时量：{row['overdue_count']}；代表性工单：{str(row.get('examples') or '')[:1800]}"
        docs.append(make_document('ops_ticket_b' if side=='B端' else 'ops_ticket_c',title,content,{'category':'运维工单知识','endpoint':side,'ticket_count':row['ticket_count']},'ops_tickets'))
    return save_knowledge_documents(docs,('ops_ticket_b','ops_ticket_c'))

def sync_devops_ticket_knowledge_data():
    docs=[]
    for row in query("""SELECT issue_type,coalesce(nullif(environment,''),'未填写环境') environment,coalesce(nullif(project,''),'未填写项目') project,count(*) ticket_count,count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) active_count,max(coalesce(nullif(summary,''),'未填写概述')) examples FROM devops_tickets GROUP BY 1,2,3 ORDER BY ticket_count DESC LIMIT 500"""):
        title=f"DevOps · {row['issue_type']} · {row['environment']}"
        content=f"项目：{row['project']}；工单量：{row['ticket_count']}；未完成量：{row['active_count']}；代表性工单：{str(row.get('examples') or '')[:1800]}"
        docs.append(make_document('devops_ticket',title,content,{'category':'DevOps 工单知识','issue_type':row['issue_type'],'environment':row['environment'],'ticket_count':row['ticket_count']},f"devops:{row['issue_type']}:{row['environment']}:{row['project']}",stable=True))
    return save_knowledge_documents(docs,('devops_ticket',))

def sync_cab_release_knowledge_data():
    docs=[]
    for row in query("""SELECT coalesce(nullif(submit_team,''),'未填写团队') submit_team,coalesce(nullif(release_category,''),'未分类') release_category,count(*) release_count,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count,max(coalesce(nullif(summary,''),'未填写发布说明')) example FROM cab_release_tickets GROUP BY 1,2 ORDER BY release_count DESC LIMIT 500"""):
        title=f"CAB 发布治理 · {row['submit_team']} · {row['release_category']}"
        content=f"发布申请量：{row['release_count']}；审批拒绝量：{row['rejected_count']}；代表性发布说明：{str(row.get('example') or '')[:1800]}"
        docs.append(make_document('cab_release',title,content,{'category':'CAB 变更发布知识','submit_team':row['submit_team'],'release_category':row['release_category'],'release_count':row['release_count']},f"cab:{row['submit_team']}:{row['release_category']}",stable=True))
    return save_knowledge_documents(docs,('cab_release',))

def update_knowledge_refresh_job(job_id, status, phase, progress, message, **fields):
    values=[f"status={sql_lit(status)}",f"phase={sql_lit(phase)}",f"progress={int(progress)}",f"message={sql_lit(message)}"]
    values.extend(f"{key}=now()" if value == 'now()' else f"{key}={sql_lit(value)}" for key,value in fields.items())
    query(f"UPDATE knowledge_refresh_jobs SET {', '.join(values)} WHERE job_id={sql_lit(job_id)}")

def run_knowledge_refresh_job(job_id):
    rows=query(f"SELECT job_type,status FROM knowledge_refresh_jobs WHERE job_id={sql_lit(job_id)}")
    if not rows or rows[0]['status'] != 'queued': return
    job_type=rows[0]['job_type']
    actions={'system':sync_system_knowledge,'ops':sync_ops_ticket_knowledge_data,'devops':sync_devops_ticket_knowledge_data,'cab':sync_cab_release_knowledge_data}
    labels={'system':'系统知识','ops':'运维工单知识','devops':'DevOps 工单知识','cab':'CAB 发布治理知识'}
    try:
        update_knowledge_refresh_job(job_id,'running','collecting',10,'正在收集来源记录并识别增量。',started_at='now()')
        update_knowledge_refresh_job(job_id,'running','structuring',45,'正在提炼知识段、来源与治理标签。')
        count=actions[job_type]()
        update_knowledge_refresh_job(job_id,'running','indexing',82,'正在写入向量索引与知识关系。',document_count=count)
        update_knowledge_refresh_job(job_id,'completed','completed',100,f"{labels[job_type]}已刷新完成，共写入 {count} 个知识段。",document_count=count,completed_at='now()')
    except Exception as error:
        update_knowledge_refresh_job(job_id,'failed','failed',100,'知识刷新未完成。',error_message=str(error)[:500],completed_at='now()')

def knowledge_refresh_worker():
    while True:
        run_knowledge_refresh_job(KNOWLEDGE_REFRESH_QUEUE.get())
        KNOWLEDGE_REFRESH_QUEUE.task_done()

def ensure_knowledge_refresh_worker():
    global KNOWLEDGE_REFRESH_WORKER_STARTED
    with KNOWLEDGE_REFRESH_LOCK:
        if not KNOWLEDGE_REFRESH_WORKER_STARTED:
            threading.Thread(target=knowledge_refresh_worker,name='knowledge-refresh-worker',daemon=True).start()
            KNOWLEDGE_REFRESH_WORKER_STARTED=True

def enqueue_knowledge_refresh(job_type):
    job_id='knowledge_'+uuid.uuid4().hex
    query(f"INSERT INTO knowledge_refresh_jobs (job_id,job_type) VALUES ({sql_lit(job_id)},{sql_lit(job_type)})")
    ensure_knowledge_refresh_worker()
    KNOWLEDGE_REFRESH_QUEUE.put(job_id)
    return job_id

SEMANTIC_RELATIONS = {'支撑', '风险信号', '治理约束', '验证证据', '同主题'}

def knowledge_relation_candidates(limit=18):
    rows = query("SELECT knowledge_id,source_type,title,content,vector_json FROM knowledge_documents ORDER BY updated_at DESC LIMIT 420")
    candidates = []
    for index, left in enumerate(rows):
        left_vector = row_vector(left)
        for right in rows[index + 1:]:
            if left.get('source_type') == right.get('source_type'): continue
            similarity = score(left_vector, row_vector(right))
            if similarity < 2: continue
            candidates.append((similarity, left, right))
    candidates.sort(key=lambda item: item[0], reverse=True)
    result, used_pairs = [], set()
    for similarity, left, right in candidates:
        pair = tuple(sorted((left['knowledge_id'], right['knowledge_id'])))
        if pair in used_pairs: continue
        used_pairs.add(pair)
        result.append({'a':left['knowledge_id'], 'a_title':left['title'][:90], 'a_source':left['source_type'], 'a_excerpt':left['content'][:280],
                       'b':right['knowledge_id'], 'b_title':right['title'][:90], 'b_source':right['source_type'], 'b_excerpt':right['content'][:280],
                       'candidate_score':similarity})
        if len(result) >= limit: break
    return result

def rebuild_knowledge_relations(progress_callback=None):
    report = progress_callback or (lambda *_args, **_kwargs: None)
    report('candidate_selection',20,'正在筛选跨来源候选知识对。')
    candidates = knowledge_relation_candidates()
    if not candidates: return {'status':'no_candidates', 'count':0, 'message':'当前知识段之间缺少可供模型复核的跨来源候选关系。'}
    report('model_reasoning',55,f'正在由 Stella 判断 {len(candidates)} 个候选关系。', candidate_count=len(candidates))
    result = analyze({'assessment_kind':'knowledge_relationship_rebuild', 'candidates':candidates, 'max_tokens':640})
    if result.get('mode') != 'llm':
        return {'status':'fallback', 'count':0, 'message':'模型未返回可审计的关系判断，保留现有语义关系。', 'warning':result.get('warning','')}
    report('validating',82,'正在解析模型结论并校验关系证据。',candidate_count=len(candidates),request_id=result.get('request_id',''))
    raw = str(result.get('text') or '').strip()
    match = re.search(r'\[\s*\{.*\}\s*\]', raw, flags=re.S)
    if not match: return {'status':'invalid', 'count':0, 'message':'模型响应未满足关系 JSON 格式，现有语义关系未改动。'}
    try: decisions = json.loads(match.group(0))
    except ValueError: return {'status':'invalid', 'count':0, 'message':'模型响应无法解析为关系 JSON，现有语义关系未改动。'}
    document_map = {item['a']:{'title':item['a_title']} for item in candidates}
    document_map.update({item['b']:{'title':item['b_title']} for item in candidates})
    approved = []
    for item in decisions if isinstance(decisions, list) else []:
        if not isinstance(item, dict): continue
        source, target, relation = str(item.get('a','')), str(item.get('b','')), str(item.get('relation',''))
        try: confidence = float(item.get('confidence', 0))
        except (TypeError, ValueError): continue
        if source not in document_map or target not in document_map or source == target or relation not in SEMANTIC_RELATIONS or not .5 <= confidence <= .95: continue
        approved.append((source, target, relation, confidence, str(item.get('evidence',''))[:160]))
    if not approved: return {'status':'no_relations', 'count':0, 'message':'模型未确认足够明确的语义关系，现有语义关系未改动。'}
    values = ','.join(f"({sql_lit(source)},{sql_lit(document_map[target]['title'])},{sql_lit(target)},{sql_lit(relation)},{confidence},'llm',{confidence},{sql_lit(evidence)})" for source, target, relation, confidence, evidence in approved)
    report('writing_graph',95,'正在写入已确认的语义关系。',candidate_count=len(candidates),relation_count=len(approved),request_id=result.get('request_id',''))
    query(f"""BEGIN;
      DELETE FROM knowledge_graph_edges WHERE method='llm';
      INSERT INTO knowledge_graph_edges (from_knowledge_id,to_label,to_knowledge_id,relation_type,weight,method,confidence,evidence)
      VALUES {values}
      ON CONFLICT (from_knowledge_id,to_label,relation_type) DO UPDATE SET to_knowledge_id=EXCLUDED.to_knowledge_id,
        weight=EXCLUDED.weight, method=EXCLUDED.method, confidence=EXCLUDED.confidence, evidence=EXCLUDED.evidence;
      COMMIT;""")
    return {'status':'completed', 'count':len(approved), 'candidate_count':len(candidates), 'message':f'模型已从 {len(candidates)} 个候选对中确认 {len(approved)} 条语义关系。', 'request_id':result.get('request_id','')}

def update_knowledge_relation_job(job_id, status, phase, progress, message, **fields):
    values=[f"status={sql_lit(status)}",f"phase={sql_lit(phase)}",f"progress={int(progress)}",f"message={sql_lit(message)}"]
    values.extend(f"{key}=now()" if value=='now()' else f"{key}={sql_lit(value)}" for key,value in fields.items())
    query(f"UPDATE knowledge_relation_jobs SET {', '.join(values)} WHERE job_id={sql_lit(job_id)}")

def run_knowledge_relation_job(job_id):
    rows=query(f"SELECT status FROM knowledge_relation_jobs WHERE job_id={sql_lit(job_id)}")
    if not rows or rows[0]['status'] != 'queued': return
    try:
        update_knowledge_relation_job(job_id,'running','candidate_selection',8,'正在加载知识图谱并准备候选关系。',started_at='now()')
        def report(phase, progress, message, **fields):
            update_knowledge_relation_job(job_id,'running',phase,progress,message,**fields)
        result=rebuild_knowledge_relations(report)
        final_status='completed' if result.get('status') in {'completed','no_candidates','no_relations','fallback','invalid'} else 'failed'
        update_knowledge_relation_job(job_id,final_status,'completed' if final_status=='completed' else 'failed',100,result.get('message','语义关系重组结束。'),relation_count=result.get('count',0),candidate_count=result.get('candidate_count',0),request_id=result.get('request_id',''),completed_at='now()')
    except Exception as error:
        update_knowledge_relation_job(job_id,'failed','failed',100,'语义关系重组未完成。',error_message=str(error)[:500],completed_at='now()')

def knowledge_relation_worker():
    while True:
        run_knowledge_relation_job(KNOWLEDGE_RELATION_QUEUE.get())
        KNOWLEDGE_RELATION_QUEUE.task_done()

def ensure_knowledge_relation_worker():
    global KNOWLEDGE_RELATION_WORKER_STARTED
    with KNOWLEDGE_RELATION_LOCK:
        if not KNOWLEDGE_RELATION_WORKER_STARTED:
            threading.Thread(target=knowledge_relation_worker,name='knowledge-relation-worker',daemon=True).start()
            KNOWLEDGE_RELATION_WORKER_STARTED=True

def enqueue_knowledge_relation_job():
    job_id='relation_'+uuid.uuid4().hex
    query(f"INSERT INTO knowledge_relation_jobs (job_id) VALUES ({sql_lit(job_id)})")
    ensure_knowledge_relation_worker()
    KNOWLEDGE_RELATION_QUEUE.put(job_id)
    return job_id

def retrieve_knowledge(query_text, limit=6):
    try:
        vector = vectorize(query_text)
        rows = query("SELECT knowledge_id,source_type,title,content,source_ref,metadata,vector_json FROM knowledge_documents ORDER BY updated_at DESC LIMIT 1200")
        ranked = sorted(((score(vector, row_vector(row)), row) for row in rows), key=lambda item: item[0], reverse=True)
        selected, used_sources = [], set()
        # CMMI assessments need both the normative frame and organization evidence.
        for value, row in ranked:
            if value > 0 and row.get('source_type') not in used_sources:
                selected.append((value, row)); used_sources.add(row.get('source_type'))
        selected.sort(key=lambda item: (item[1].get('source_type') != 'cmmi3_professional', -item[0]))
        if len(selected) < limit:
            selected_ids = {row['knowledge_id'] for _, row in selected}
            selected.extend((value, row) for value, row in ranked if value > 0 and row['knowledge_id'] not in selected_ids)
        return [{key:row.get(key) for key in ('knowledge_id','source_type','title','content','source_ref','metadata')} for _,row in selected[:limit]]
    except Exception:
        return []

def selection():
    grain = request.args.get("grain", "month")
    dimension = request.args.get("dimension", "all")
    grain = grain if grain in GRAINS else "month"
    dimension = dimension if dimension in DIMENSIONS else "all"
    # Supplemental facts are intentionally stored outside metric_eav, but their
    # organization members must still be discoverable from the delivery dashboard.
    if dimension == 'team':
        members = query("""SELECT value FROM (
            SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team'
            UNION SELECT DISTINCT source_team AS value FROM metric_import_eav WHERE coalesce(source_team,'')<>''
        ) members ORDER BY value""")
    elif dimension == 'project':
        members = query("""SELECT value FROM (
            SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='project'
            UNION SELECT DISTINCT source_project AS value FROM metric_import_eav WHERE coalesce(source_project,'')<>''
        ) members ORDER BY value""")
    else:
        members = query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(dimension)} ORDER BY 1")
    valid_members = {row["value"] for row in members}
    value = request.args.get("value", "")
    default = "全部" if dimension == "all" else ""
    return grain, dimension, value if value in valid_members else default, members

@app.get("/")
def stella_overview():
    return render_template("stella_overview.html")

@app.get('/pmo-command')
def pmo_command():
    return render_template('pmo_command.html')

@app.get('/risk-actions')
def risk_actions():
    return render_template('risk_actions.html')

@app.get('/retrospectives')
def retrospectives():
    return render_template('retrospectives.html')

@app.post('/api/retrospectives/ingest')
def ingest_retrospective():
    file = request.files.get('file')
    if not file: return jsonify({'error':'请选择复盘会议纪要文件。'}), 400
    try:
        title, raw = knowledge_content_from_file(file)
        team, project, scope = (request.form.get('team') or '').strip(), (request.form.get('project') or '').strip(), (request.form.get('scope') or 'delivery').strip()
        if scope not in {'delivery','project','operations'}:
            raise ValueError('复盘范围仅支持交付团队、项目集或运维团队。')
        period = (request.form.get('period') or '').strip()
        if period and not re.fullmatch(r'\d{4}-\d{2}', period):
            raise ValueError('复盘月份需使用 YYYY-MM 格式。')
        content, ai_mode = structure_knowledge(title, raw, 'PMO 复盘会议纪要')
        document = make_document('pmo_retrospective', f"复盘 · {title}", content, {'category':'PMO 复盘纪要','team':team,'project':project,'scope':scope,'period':period,'ai_structure_mode':ai_mode}, title)
        save_knowledge_documents([document])
        return jsonify({'knowledge_id':document['knowledge_id'], 'ai_mode':ai_mode, 'message':'纪要已结构化解析并加入组织复盘知识库。'})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('retrospective ingestion failed')
        return jsonify({'error':f'复盘纪要处理失败：{str(error)[:160]}'}), 500

@app.get('/api/retrospectives')
def retrospective_data():
    filters = retrospective_filters(request.args)
    items = retrospective_documents(filters, include_content=False)
    actions = retrospective_actions(filters, open_only=True)
    return jsonify({'retrospectives':items, 'open_actions':actions, 'filters':retrospective_filter_options(),
                    'available_periods':governance_available_periods(), 'selected_range':{'start':filters['start'],'end':filters['end']},
                    'assignees':governance_assignees(), 'statuses':GOVERNANCE_STATUS})

@app.post('/api/retrospectives/summary')
def retrospective_summary():
    try:
        payload=request.get_json(silent=True) or {}
        filters = retrospective_filters(payload)
        rows = retrospective_documents(filters, include_content=True)
        risks = retrospective_actions(filters, open_only=False)
        selected_action_ids = payload.get('action_ids') if isinstance(payload.get('action_ids'), list) else []
        selected_action_ids = {str(item).strip() for item in selected_action_ids[:80] if str(item).strip()}
        if selected_action_ids:
            risks = [item for item in risks if item.get('item_id') in selected_action_ids]
        scope_label = {'organization':'组织级', 'delivery':'交付团队', 'project':'项目集', 'operations':'运维团队'}.get(filters['scope'], '组织级')
        context={'assessment_kind':'retrospective_summary', 'title':f'{scope_label} 阶段复盘组织汇总',
                 'subject':f'{scope_label} 阶段复盘组织汇总', 'scope':filters, 'retrospectives':rows,
                 'governance_actions':risks, 'max_tokens':650,
                 'data_boundary':'仅基于当前筛选范围内已入库的 PMO 复盘纪要与风险行动状态，输出阶段性组织汇总。'}
        result=analyze(context)
        analysis = result.get('text','')
        used_model = result.get('mode') == 'llm'
        analysis_mode = 'model' if used_model else 'algorithm'
        analysis_label = f"所选模型解析 · {model_settings().get('model','当前模型')}" if used_model else '算法与受控事实解析'
        saved_id = ''
        persistence_warning = ''
        if payload.get('persist', True):
            try:
                source_ref = 'retro-summary:' + ':'.join(filters.get(key) or 'all' for key in ('scope','team','project','start','end'))
                document = make_document('pmo_retrospective_summary', f"{scope_label} 阶段复盘汇总", analysis, {
                    'category':'PMO 阶段复盘材料', 'scope':filters['scope'], 'team':filters['team'], 'project':filters['project'],
                    'start':filters['start'], 'end':filters['end'], 'retrospective_count':len(rows), 'governance_action_count':len(risks),
                    'selected_action_ids':sorted(selected_action_ids), 'analysis_mode':analysis_mode}, source_ref, stable=True)
                save_knowledge_documents([document])
                saved_id = document['knowledge_id']
            except Exception as error:
                app.logger.exception('retrospective summary persistence failed')
                persistence_warning = f'结论已生成，但未能写入知识库：{str(error)[:120]}'
        return jsonify({'status':'completed','analysis':analysis, 'analysis_mode':analysis_mode,
                        'analysis_label':analysis_label, 'model':model_settings().get('model',''),
                        'request_id':result.get('request_id',''), 'warning':result.get('warning',''),
                        'persistence_warning':persistence_warning, 'knowledge_id':saved_id,
                        'source_counts':{'retrospectives':len(rows), 'governance_actions':len(risks)}})
    except Exception as error:
        app.logger.exception('retrospective summary failed')
        return jsonify({'error':f'复盘结论生成失败：{str(error)[:160]}', 'analysis_mode':'error'}), 500

def retrospective_filters(source):
    """Normalize the PMO-owned retrospective filters before they reach SQL."""
    source = source or {}
    scope = str(source.get('scope') or 'organization').strip()
    if scope not in {'organization','delivery','project','operations'}:
        scope = 'organization'
    periods = set(governance_available_periods())
    start, end = str(source.get('start') or '').strip(), str(source.get('end') or '').strip()
    start = start if start in periods else ''
    end = end if end in periods else ''
    if start and end and start > end:
        start, end = end, start
    return {'scope':scope, 'team':str(source.get('team') or '').strip()[:240],
            'project':str(source.get('project') or '').strip()[:240],
            'assignee':str(source.get('assignee') or '').strip()[:240],
            'status':str(source.get('status') or '').strip()[:80], 'start':start, 'end':end}

def retrospective_documents(filters, include_content=False):
    columns = 'knowledge_id,title,metadata,updated_at' + (',content' if include_content else '')
    clauses = ["source_type='pmo_retrospective'"]
    if filters['scope'] != 'organization': clauses.append(f"metadata->>'scope'={sql_lit(filters['scope'])}")
    if filters['team']: clauses.append(f"metadata->>'team'={sql_lit(filters['team'])}")
    if filters['project']: clauses.append(f"metadata->>'project'={sql_lit(filters['project'])}")
    period_expression = "coalesce(nullif(metadata->>'period',''), to_char(updated_at,'YYYY-MM'))"
    if filters['start']: clauses.append(f"{period_expression} >= {sql_lit(filters['start'])}")
    if filters['end']: clauses.append(f"{period_expression} <= {sql_lit(filters['end'])}")
    rows = query(f"SELECT {columns} FROM knowledge_documents WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT 160")
    items = []
    for row in rows:
        try: metadata = json.loads(row.get('metadata') or '{}')
        except (TypeError, ValueError): metadata = {}
        items.append({**row, 'metadata':metadata})
    return items

def retrospective_actions(filters, open_only=False):
    # Refresh source candidates first so the retrospective uses the same governed queue as the PMO center.
    actions = governance_action_items(pmo_signal_data()['candidates'])
    terminal = {'closed','risk_accepted','rejected'}
    filtered = []
    for item in actions:
        updated_month = str(item.get('updated_at') or '')[:7]
        if open_only and item.get('governance_status') in terminal: continue
        if filters['team'] and item.get('delivery_team') != filters['team']: continue
        if filters['project'] and item.get('project') != filters['project']: continue
        if filters['assignee'] and item.get('assignee_name') != filters['assignee']: continue
        if filters['status'] and item.get('governance_status') != filters['status']: continue
        if filters['start'] and updated_month and updated_month < filters['start']: continue
        if filters['end'] and updated_month and updated_month > filters['end']: continue
        filtered.append(item)
    return filtered

def retrospective_filter_options():
    return organization_dimension_options()

@app.get("/delivery-efficiency")
def dashboard():
    return render_template("dashboard.html")

@app.get("/comparison")
def comparison():
    return render_template("comparison.html")

@app.get("/sa-rankings")
def sa_rankings():
    return render_template("sa_rankings.html")

@app.get("/meetings")
def meetings():
    return render_template("meetings.html")

@app.get('/knowledge-assets')
def knowledge_assets():
    return render_template('knowledge_assets.html')

@app.get('/metric-encyclopedia')
def metric_encyclopedia():
    return render_template('metric_encyclopedia.html')

@app.get('/workforce')
def workforce():
    return render_template('workforce.html', view='people')

@app.get('/workforce/teams')
def workforce_teams():
    return render_template('workforce.html', view='teams')

@app.get('/workforce/accounts')
def workforce_accounts():
    return render_template('workforce.html', view='accounts')

@app.get('/knowledge-graph')
def knowledge_graph():
    return render_template('knowledge_graph.html')

@app.get('/stella-research')
def stella_research():
    return render_template('stella_research.html')

@app.get('/scheduled-tasks')
def scheduled_tasks():
    return render_template('scheduled_tasks.html')

@app.get('/ops-tickets')
def ops_tickets():
    return render_template('ops_tickets.html')

@app.get('/devops-tickets')
def devops_tickets():
    return render_template('devops_tickets.html')

@app.get('/cab-releases')
def cab_releases():
    return render_template('cab_releases.html')

def _number(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0

def governance_dimensions(candidate):
    source, scope = candidate['source'], candidate['scope']
    if candidate.get('dimension_type') == 'team':
        return {'project':'', 'delivery_team':scope}
    if candidate.get('dimension_type') == 'project':
        return {'project':scope, 'delivery_team':''}
    if source == '自定义风险规则':
        return {'project': scope if candidate.get('dimension_type') == 'project' else '',
                'delivery_team': scope if candidate.get('dimension_type') == 'team' else ''}
    return {'project': scope if source in {'研发效能','DevOps 工单'} else '',
            'delivery_team': scope if source in {'会议治理','发布治理'} else ''}

def sync_governance_candidates(candidates):
    """Upsert factual candidates without overwriting the PMO-owned lifecycle."""
    if not candidates:
        return
    values = []
    for candidate in candidates:
        dimensions = governance_dimensions(candidate)
        values.append('(' + ','.join([sql_lit('gai_' + hashlib.sha256(candidate['id'].encode()).hexdigest()[:20]),
            sql_lit(candidate['id']), sql_lit(candidate['source']), sql_lit(candidate['scope']),
            sql_lit(dimensions['project']) if dimensions['project'] else 'NULL',
            sql_lit(dimensions['delivery_team']) if dimensions['delivery_team'] else 'NULL',
            sql_lit(candidate['severity']), sql_lit(candidate['title']), sql_lit(candidate['facts']),
            sql_lit(candidate['hypothesis']), sql_lit(candidate['next_step'])]) + ')')
    query(f"""INSERT INTO governance_action_items
      (item_id,candidate_key,source,source_scope,project,delivery_team,severity,title,facts,hypothesis,next_step)
      VALUES {','.join(values)}
      ON CONFLICT (candidate_key) DO UPDATE SET source=EXCLUDED.source,source_scope=EXCLUDED.source_scope,
        project=EXCLUDED.project,delivery_team=EXCLUDED.delivery_team,severity=EXCLUDED.severity,title=EXCLUDED.title,
        facts=EXCLUDED.facts,hypothesis=EXCLUDED.hypothesis,next_step=EXCLUDED.next_step,last_seen_at=now(),updated_at=now()""")

def governance_action_items(candidates):
    sync_governance_candidates(candidates)
    rows = query("""SELECT item.item_id,item.candidate_key,item.source,item.source_scope,item.project,item.delivery_team,
      item.severity,item.title,item.facts,item.hypothesis,item.next_step,item.governance_status,item.assignee_employee_id,
      person.display_name AS assignee_name,item.assigned_at,item.accepted_at,item.closed_at,item.decision_note,item.last_seen_at,item.updated_at
      FROM governance_action_items item LEFT JOIN workforce_people person ON person.employee_id=item.assignee_employee_id
      ORDER BY CASE item.governance_status WHEN 'triage' THEN 0 WHEN 'assigned' THEN 1 WHEN 'accepted' THEN 2 WHEN 'in_progress' THEN 3 WHEN 'pending_validation' THEN 4 ELSE 5 END,
        CASE item.severity WHEN 'risk' THEN 0 ELSE 1 END,item.updated_at DESC""")
    for row in rows:
        row['status_label'] = GOVERNANCE_STATUS.get(row['governance_status'], row['governance_status'])
        row['href'] = {'研发效能':'/delivery-efficiency', '自定义风险规则':'/delivery-efficiency', '会议治理':'/meetings', '运维工单':'/ops-tickets',
                       'DevOps 工单':'/devops-tickets', '发布治理':'/cab-releases'}.get(row['source'], '/pmo-command')
        row['risk_category'] = 'operations' if row['source'] in {'运维工单','DevOps 工单'} else 'delivery'
    return rows

def governance_assignees():
    return query("""SELECT DISTINCT person.employee_id,person.display_name,person.role_name
      FROM workforce_people person JOIN workforce_accounts account ON account.employee_id=person.employee_id
      WHERE account.account_status='active' ORDER BY person.display_name,person.employee_id""")

def governance_available_periods():
    return [row['period'] for row in query("""SELECT period FROM (
      SELECT to_char(period_start,'YYYY-MM') AS period FROM metric_eav
        WHERE time_grain='month' AND dimension_type='all'
      UNION
      SELECT to_char(greatest(last_seen_at,updated_at),'YYYY-MM') AS period FROM governance_action_items
    ) timeline WHERE period IS NOT NULL ORDER BY period""")]

def governance_time_window():
    periods = governance_available_periods()
    latest = periods[-1] if periods else ''
    start = request.args.get('start','').strip() or latest
    end = request.args.get('end','').strip() or latest
    if start not in periods: start = latest
    if end not in periods: end = latest
    if start > end: start, end = end, start
    return start, end, periods

def governance_action_trends(start, end):
    """Return daily new and cumulative governance-action counts by risk domain."""
    if not start or not end:
        return {'delivery':[], 'operations':[]}
    project = request.args.get('project','').strip(); team = request.args.get('team','').strip()
    assignee = request.args.get('assignee','').strip(); status = request.args.get('status','').strip()
    status = next((code for code, label in GOVERNANCE_STATUS.items() if status == label), status)
    clauses = []
    if project: clauses.append(f"coalesce(item.project,'')={sql_lit(project)}")
    if team: clauses.append(f"coalesce(item.delivery_team,'')={sql_lit(team)}")
    if assignee: clauses.append(f"coalesce(person.display_name,'')={sql_lit(assignee)}")
    if status: clauses.append(f"item.governance_status={sql_lit(status)}")
    where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
    rows = query(f"""WITH calendar AS (
      SELECT day::date AS day FROM generate_series({sql_lit(start + '-01')}::date,
        ({sql_lit(end + '-01')}::date + interval '1 month' - interval '1 day')::date, interval '1 day') AS day
    ), domains(domain) AS (VALUES ('delivery'),('operations')), daily AS (
      SELECT date_trunc('day',item.created_at)::date AS day,
        CASE WHEN item.source IN ('运维工单','DevOps 工单') THEN 'operations' ELSE 'delivery' END AS domain,
        count(*)::int AS new_count
      FROM governance_action_items item LEFT JOIN workforce_people person ON person.employee_id=item.assignee_employee_id
      {where} GROUP BY 1,2
    ), series AS (
      SELECT calendar.day,domains.domain,coalesce(daily.new_count,0)::int AS new_count
      FROM calendar CROSS JOIN domains LEFT JOIN daily ON daily.day=calendar.day AND daily.domain=domains.domain
    ) SELECT to_char(day,'YYYY-MM-DD') AS day,domain,new_count,
      sum(new_count) OVER (PARTITION BY domain ORDER BY day)::int AS cumulative_count
      FROM series ORDER BY day,domain""")
    result = {'delivery':[], 'operations':[]}
    for row in rows:
        domain = row.get('domain')
        if domain in result:
            result[domain].append({'day':row['day'], 'new_count':int(row.get('new_count') or 0),
                                   'cumulative_count':int(row.get('cumulative_count') or 0)})
    return result

def pmo_signal_data():
    """Read-only governance signals assembled from the existing evidence layers.

    The returned records intentionally distinguish source facts from governance
    attention. They are candidates for PMO review, never an inferred incident
    or a formal compliance conclusion.
    """
    now = time.monotonic()
    with PMO_SIGNAL_CACHE_LOCK:
        cached = PMO_SIGNAL_CACHE.get('value')
        if cached and now - PMO_SIGNAL_CACHE['created_at'] < PMO_SIGNAL_CACHE_TTL_SECONDS:
            return cached

    # One database round-trip keeps the command center responsive even when the
    # local psql bridge has noticeable connection setup latency.
    rows = query("""WITH periods AS (
      SELECT (SELECT max(period_start) FROM metric_eav WHERE time_grain='month' AND dimension_type='project') AS delivery,
        (SELECT max(period_start) FROM meeting_metric_eav WHERE time_grain='month' AND dimension_type='team') AS meetings,
        (SELECT max(period_start) FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type='resolution_group') AS ops,
        (SELECT max(period_start) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type='project') AS devops,
        (SELECT max(period_start) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type='submit_team') AS releases
    ), completed_statuses AS (
      SELECT jsonb_array_elements_text(setting_value) AS status
      FROM metric_settings WHERE setting_key='completed_statuses'
    ), project_teams AS (
      SELECT DISTINCT coalesce(nullif(issue.project,''),'未分配项目集') AS name,
        coalesce(nullif(issue.delivery_team,''),'未分配交付团队') AS delivery_team
      FROM jira_issues issue
      JOIN completed_statuses status ON status.status=issue.status
      CROSS JOIN periods
      WHERE date_trunc('month', issue.resolved_at)::date=periods.delivery
    ), project_meetings AS (
      SELECT project_teams.name, count(meeting.meeting_id)::numeric AS meeting_count
      FROM project_teams
      JOIN meeting_records meeting ON meeting.delivery_team=project_teams.delivery_team
      CROSS JOIN periods
      WHERE date_trunc('month', meeting.occurred_at)::date=periods.delivery
      GROUP BY project_teams.name
    ), project_deliverables AS (
      SELECT project_teams.name, count(DISTINCT evidence.id)::numeric AS deliverable_count
      FROM project_teams
      JOIN cmmi_deliverable_evidence evidence
        ON evidence.delivery_team=project_teams.delivery_team OR evidence.project=project_teams.name
      GROUP BY project_teams.name
    ), projects AS (SELECT delivery.dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS story_points,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS completed_count,
      coalesce(max(project_meetings.meeting_count), 0) AS meeting_count,
      coalesce(max(project_deliverables.deliverable_count), 0) AS deliverable_count
      FROM metric_eav delivery
      CROSS JOIN periods
      LEFT JOIN project_meetings ON project_meetings.name=delivery.dimension_value
      LEFT JOIN project_deliverables ON project_deliverables.name=delivery.dimension_value
      WHERE delivery.time_grain='month' AND delivery.dimension_type='project' AND delivery.period_start=periods.delivery
      GROUP BY delivery.dimension_value
    ), meeting_teams AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count
      FROM meeting_metric_eav, periods WHERE time_grain='month' AND dimension_type='team' AND period_start=periods.meetings GROUP BY dimension_value
    ), ops_groups AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='overdue_count') AS overdue_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count
      FROM ops_ticket_eav, periods WHERE time_grain='month' AND dimension_type='resolution_group' AND period_start=periods.ops GROUP BY dimension_value
    ), devops_projects AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count,
      max(metric_value) FILTER (WHERE metric_key='critical_count') AS critical_count
      FROM devops_ticket_eav, periods WHERE time_grain='month' AND dimension_type='project' AND period_start=periods.devops GROUP BY dimension_value
      HAVING max(metric_value) FILTER (WHERE metric_key='active_count') > 0
    ), release_teams AS (SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='release_count') AS release_count,
      max(metric_value) FILTER (WHERE metric_key='rejected_count') AS rejected_count,
      max(metric_value) FILTER (WHERE metric_key='pending_count') AS pending_count
      FROM cab_release_ticket_eav, periods WHERE time_grain='month' AND dimension_type='submit_team' AND period_start=periods.releases GROUP BY dimension_value
      HAVING max(metric_value) FILTER (WHERE metric_key='rejected_count') > 0 OR max(metric_value) FILTER (WHERE metric_key='pending_count') > 0
    ) SELECT json_build_object('delivery',delivery,'meetings',meetings,'ops',ops,'devops',devops,'releases',releases)::text AS periods,
      coalesce((SELECT json_agg(projects ORDER BY defect_rate DESC NULLS LAST, completed_count DESC)::text FROM projects),'[]') AS projects,
      coalesce((SELECT json_agg(meeting_teams ORDER BY compliance_rate ASC NULLS LAST)::text FROM meeting_teams),'[]') AS meeting_teams,
      coalesce((SELECT json_agg(ops_groups ORDER BY overdue_count DESC NULLS LAST)::text FROM ops_groups),'[]') AS ops_groups,
      coalesce((SELECT json_agg(devops_projects ORDER BY critical_count DESC NULLS LAST, active_count DESC)::text FROM devops_projects),'[]') AS devops_projects,
      coalesce((SELECT json_agg(release_teams ORDER BY rejected_count DESC NULLS LAST, pending_count DESC NULLS LAST)::text FROM release_teams),'[]') AS release_teams
      FROM periods""")
    raw = rows[0] if rows else {}
    periods = json.loads(raw.get('periods') or '{}')
    projects = json.loads(raw.get('projects') or '[]')
    meeting_teams = json.loads(raw.get('meeting_teams') or '[]')
    ops_groups = json.loads(raw.get('ops_groups') or '[]')
    devops_projects = json.loads(raw.get('devops_projects') or '[]')
    release_teams = json.loads(raw.get('release_teams') or '[]')

    delivery_teams = query("""WITH latest AS (SELECT max(period_start) AS period_start FROM metric_eav
      WHERE time_grain='month' AND dimension_type='team')
      SELECT dimension_value AS name,max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
        max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate,
        max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS story_points,
        max(metric_value) FILTER (WHERE metric_key='delivery_completed_count') AS completed_count
      FROM metric_eav delivery CROSS JOIN latest WHERE delivery.time_grain='month' AND delivery.dimension_type='team' AND delivery.period_start=latest.period_start
      GROUP BY delivery.dimension_value ORDER BY defect_rate DESC NULLS LAST""")

    candidates = []
    nonzero_defects = [_number(item.get('defect_rate')) for item in delivery_teams if _number(item.get('defect_rate')) > 0]
    defect_baseline = sum(nonzero_defects) / len(nonzero_defects) if nonzero_defects else 0
    for row in delivery_teams:
        rate = _number(row.get('defect_rate'))
        if rate > 0 and rate >= max(10, defect_baseline * 1.35):
            candidates.append({'id':f"delivery_team:{row['name']}", 'severity':'attention', 'source':'研发效能', 'scope':row['name'], 'dimension_type':'team',
                'title':'交付团队缺陷率高于团队基准', 'facts':f"缺陷率 {rate:.2f}；完成故事点 {_number(row.get('story_points')):.0f}。",
                'hypothesis':'需结合缺陷关闭口径、版本节奏与需求变更核查质量压力来源。', 'next_step':'复核高缺陷事项与最近发布、需求变更的关联。', 'href':'/delivery-efficiency', 'status':'待判断'})
    for row in meeting_teams:
        compliance = _number(row.get('compliance_rate'))
        if compliance and compliance < 85:
            candidates.append({'id':f"meeting:{row['name']}", 'severity':'attention', 'source':'会议治理', 'scope':row['name'],
                'title':'沟通治理记录存在覆盖缺口', 'facts':f"合规观察 {compliance:.2f}%；会议 {_number(row.get('meeting_count')):.0f} 场；行动项 {_number(row.get('action_item_count')):.0f} 个。",
                'hypothesis':'可能存在纪要、行动责任或关闭记录未完整沉淀。', 'next_step':'抽查会议纪要与行动项责任人、截止日期和关闭依据。', 'href':'/meetings', 'status':'待验证'})
    for row in ops_groups[:8]:
        candidates.append({'id':f"ops:{row['name']}", 'severity':'risk', 'source':'运维工单', 'scope':row['name'],
            'title':'解决组存在逾期工单', 'facts':f"逾期 {_number(row.get('overdue_count')):.0f}；处理中 {_number(row.get('active_count')):.0f}；本期工单 {_number(row.get('ticket_count')):.0f}。",
            'hypothesis':'需由责任组确认是否为资源瓶颈、依赖阻塞或工单状态滞后。', 'next_step':'核对逾期工单负责人、预计恢复时间与升级路径。', 'href':'/ops-tickets', 'status':'待派发'})
    for row in devops_projects[:8]:
        critical = _number(row.get('critical_count'))
        active = _number(row.get('active_count'))
        if critical > 0 or active >= 3:
            candidates.append({'id':f"devops:{row['name']}", 'severity':'risk' if critical else 'attention', 'source':'DevOps 工单', 'scope':row['name'],
                'title':'存在未关闭的运行交付事项', 'facts':f"处理中 {active:.0f}；高优先级 {critical:.0f}；本期工单 {_number(row.get('ticket_count')):.0f}。",
                'hypothesis':'需要确认事项是否影响近期交付承诺或发布窗口。', 'next_step':'在项目周例会确认负责人、目标日期与依赖项。', 'href':'/devops-tickets', 'status':'待判断'})
    for row in release_teams[:8]:
        rejected, pending = _number(row.get('rejected_count')), _number(row.get('pending_count'))
        candidates.append({'id':f"release:{row['name']}", 'severity':'risk' if rejected else 'attention', 'source':'发布治理', 'scope':row['name'],
            'title':'发布审批存在待处理或拒绝记录', 'facts':f"拒绝 {rejected:.0f}；待审批 {pending:.0f}；本期发布 {_number(row.get('release_count')):.0f}。",
            'hypothesis':'可能需要补齐发布准入材料、审批意见或窗口协调信息。', 'next_step':'检查 CAB 审批意见，并明确下一次提交前的补证责任。', 'href':'/cab-releases', 'status':'待派发'})
    priority = {'risk': 0, 'attention': 1}
    candidates.sort(key=lambda item: (priority.get(item['severity'], 2), item['source'], item['scope']))
    result = {'periods':periods, 'projects':projects, 'delivery_teams':delivery_teams, 'meeting_teams':meeting_teams, 'ops_groups':ops_groups, 'candidates':candidates,
              'notice':'所有事项均为跨系统事实信号形成的治理候选项；需由 PMO 或责任人判断、派发和验证后才可关闭。'}
    with PMO_SIGNAL_CACHE_LOCK:
        PMO_SIGNAL_CACHE.update({'created_at': time.monotonic(), 'value': result})
    return result

@app.get('/api/pmo-command')
def pmo_command_data():
    start, end, available_periods = governance_time_window()
    signals = pmo_signal_data()
    project_filter = request.args.get('project','').strip(); team_filter = request.args.get('team','').strip()
    relations = organization_dimension_options()['team_project_pairs']
    allowed_projects = {item['project'] for item in relations if not team_filter or item['team'] == team_filter}
    projects = [project for project in signals['projects'] if (not project_filter or project.get('name') == project_filter)
                and (not team_filter or project.get('name') in allowed_projects)]
    items = governance_action_items(signals['candidates'])
    filters = governance_filters(items)
    items = filter_governance_items(items)
    def queue_rows(rows, source):
        # A governance item remains relevant until the PMO closes it.  Include
        # its persisted scope even if the newest source snapshot no longer has
        # that member, otherwise Risk & Action and the command centre diverge.
        known = {row.get('name') for row in rows}
        sources = {source} if isinstance(source, str) else set(source)
        rows = list(rows) + [{'name':item['source_scope']} for item in items
                             if item.get('source') in sources and item.get('source_scope') and item['source_scope'] not in known]
        queue = []
        for row in rows:
            scoped = [item for item in items if item.get('source') in sources and item.get('source_scope') == row.get('name')]
            queue.append({**row, 'queue_count':len(scoped),
                'risk_count':sum(1 for item in scoped if item.get('severity') == 'risk'),
                'attention_count':sum(1 for item in scoped if item.get('severity') == 'attention'),
                'queue_items':[{
                    'item_id':item.get('item_id'), 'title':item.get('title'), 'severity':item.get('severity'),
                    'status_label':item.get('status_label'), 'facts':item.get('facts'), 'next_step':item.get('next_step')
                } for item in scoped]})
        return queue
    delivery_queue = queue_rows(signals.get('delivery_teams') or signals.get('projects', []), {'研发效能','自定义风险规则'})
    operations_queue = queue_rows(signals.get('ops_groups', []), '运维工单')
    return jsonify({'periods':signals['periods'], 'available_periods':available_periods, 'selected_range':{'start':start,'end':end}, 'projects':projects[:12],
        'delivery_queue':delivery_queue, 'operations_queue':operations_queue, 'candidate_preview':items[:6], 'filters':filters, 'summary':{'project_count':len(projects), 'operations_team_count':len(operations_queue), 'attention_count':len(items),
        'risk_count':sum(1 for item in items if item['severity']=='risk'),
        'meeting_count':sum(_number(item.get('meeting_count')) for item in signals['meeting_teams'])},
        'governance_trends':governance_action_trends(start, end), 'notice':signals['notice']})

@app.get('/api/risk-actions')
def risk_action_data():
    start, end, available_periods = governance_time_window()
    signals = pmo_signal_data()
    items = governance_action_items(signals['candidates'])
    return jsonify({'periods':signals['periods'], 'available_periods':available_periods, 'selected_range':{'start':start,'end':end}, 'items':filter_governance_items(items), 'filters':governance_filters(items),
                    'assignees':governance_assignees(), 'statuses':GOVERNANCE_STATUS, 'notice':signals['notice']})

def governance_filters(items):
    dimensions = organization_dimension_options()
    return {**dimensions,
            'assignees': sorted({item['assignee_name'] for item in items if item.get('assignee_name')}),
            'statuses': [{'value':key,'label':label} for key,label in GOVERNANCE_STATUS.items()]}

def organization_dimension_options():
    """One authoritative project-to-delivery-team relationship for all filter UIs."""
    pairs = query("""SELECT DISTINCT coalesce(nullif(project,''),'未分配项目集') AS project,
      coalesce(nullif(delivery_team,''),'未分配交付团队') AS team
      FROM jira_issues ORDER BY project,team""")
    return {'projects':sorted({row['project'] for row in pairs if row.get('project')}),
            'teams':sorted({row['team'] for row in pairs if row.get('team')}),
            'team_project_pairs':[{'project':row['project'], 'team':row['team']} for row in pairs if row.get('project') and row.get('team')]}

def filter_governance_items(items):
    project = request.args.get('project','').strip(); team = request.args.get('team','').strip()
    assignee = request.args.get('assignee','').strip(); status = request.args.get('status','').strip()
    source = request.args.get('source','').strip(); scope = request.args.get('scope','').strip()
    item_ids = {item_id for item_id in request.args.get('item_ids','').split(',') if re.fullmatch(r'gai_[a-z0-9]+', item_id)}
    # The searchable datalist displays the Chinese governance label (for
    # example “待研判”), while persistence uses the stable state code
    # (“triage”).  Accept both forms so a UI selection and an API caller have
    # the identical result.
    status = next((code for code, label in GOVERNANCE_STATUS.items() if status == label), status)
    start = request.args.get('start','').strip(); end = request.args.get('end','').strip()
    start = start if re.fullmatch(r'\d{4}-\d{2}', start) else ''
    end = end if re.fullmatch(r'\d{4}-\d{2}', end) else ''
    if start and end and start > end: start, end = end, start
    def lifecycle_period(item):
        # A scan refreshes last_seen_at; a human decision refreshes updated_at.
        # The most recent of the two is the month in which this governance item
        # belongs in the PMO work queue.
        values = [str(item.get(key) or '')[:7] for key in ('last_seen_at','updated_at')]
        values = [value for value in values if re.fullmatch(r'\d{4}-\d{2}', value)]
        return max(values) if values else ''
    return [item for item in items if (not project or item.get('project') == project)
            and (not team or item.get('delivery_team') == team)
            and (not assignee or item.get('assignee_name') == assignee)
            and (not status or item.get('governance_status') == status)
            and (not start or lifecycle_period(item) >= start)
            and (not end or lifecycle_period(item) <= end)
            and (not source or item.get('source') == source)
            and (not scope or item.get('source_scope') == scope)
            and (not item_ids or item.get('item_id') in item_ids)]

@app.post('/api/risk-actions/<item_id>/transition')
def transition_governance_action(item_id):
    payload = request.get_json(silent=True) or {}; action = str(payload.get('action') or '')
    if action not in GOVERNANCE_TRANSITIONS:
        return jsonify({'error':'不支持的治理动作。'}), 400
    rows = query(f"SELECT governance_status,assignee_employee_id FROM governance_action_items WHERE item_id={sql_lit(item_id)}")
    if not rows: return jsonify({'error':'治理事项不存在。'}), 404
    current = rows[0]['governance_status']; target, allowed = GOVERNANCE_TRANSITIONS[action]
    if current not in allowed:
        return jsonify({'error':f'当前“{GOVERNANCE_STATUS.get(current,current)}”状态不能执行该动作。'}), 409
    assignee_id = str(payload.get('assignee_employee_id') or '').strip()
    operator_id = str(payload.get('operator_employee_id') or '').strip()
    def person(employee_id):
        return query(f"SELECT employee_id,display_name FROM workforce_people WHERE employee_id={sql_lit(employee_id)}") if employee_id else []
    assignee = person(assignee_id)
    operator = person(operator_id)
    if assignee_id and not assignee: return jsonify({'error':'请选择账户列表中的责任人。'}), 400
    if operator_id and not operator: return jsonify({'error':'请选择账户列表中的操作人。'}), 400
    if action == 'assign' and not assignee: return jsonify({'error':'请选择账户列表中的责任人。'}), 400
    if action != 'assign' and not rows[0].get('assignee_employee_id') and not (assignee or operator):
        return jsonify({'error':'未派发事项请先填写本次操作人；系统会将其作为默认责任人。'}), 400
    note = str(payload.get('note') or '').strip()[:1200]
    if action in {'close','accept_risk','reject'} and len(note) < 6:
        return jsonify({'error':'请填写不少于 6 个字的验证依据或决策说明，再完成终态处理。'}), 400
    updates = [f"governance_status={sql_lit(target)}", 'updated_at=now()']
    if action == 'assign': updates += [f"assignee_employee_id={sql_lit(assignee_id)}", 'assigned_at=now()']
    elif not rows[0].get('assignee_employee_id') and (assignee or operator):
        default_assignee = assignee[0]['employee_id'] if assignee else operator[0]['employee_id']
        updates += [f"assignee_employee_id={sql_lit(default_assignee)}", 'assigned_at=now()']
    if action == 'accept': updates.append('accepted_at=now()')
    if action in {'close','accept_risk','reject'}: updates += ['closed_at=now()', f"decision_note={sql_lit(note) if note else 'NULL'}"]
    query(f"""BEGIN; UPDATE governance_action_items SET {','.join(updates)} WHERE item_id={sql_lit(item_id)};
      INSERT INTO governance_action_history (item_id,action_code,from_status,to_status,actor_name,note)
      VALUES ({sql_lit(item_id)},{sql_lit(action)},{sql_lit(current)},{sql_lit(target)},{sql_lit(operator[0]['display_name'] if operator else 'PMO 界面操作')},{sql_lit(note) if note else 'NULL'}); COMMIT;""")
    return jsonify({'item_id':item_id, 'status':target, 'status_label':GOVERNANCE_STATUS[target], 'message':'治理事项已更新。'})

@app.get('/api/risk-actions/<item_id>/history')
def governance_action_history(item_id):
    item = query(f"SELECT item_id,title,governance_status,decision_note,updated_at FROM governance_action_items WHERE item_id={sql_lit(item_id)}")
    if not item: return jsonify({'error':'治理事项不存在。'}), 404
    history = query(f"""SELECT action_code,from_status,to_status,actor_name,note,created_at
      FROM governance_action_history WHERE item_id={sql_lit(item_id)} ORDER BY created_at DESC LIMIT 40""")
    return jsonify({'item':item[0], 'history':history, 'statuses':GOVERNANCE_STATUS})

@app.get('/api/cab-releases')
def cab_release_data():
    release_type = request.args.get('release_type', '全部')
    release_type = release_type if release_type in {'A类','B类','C类'} else '全部'
    dimension_type = 'all' if release_type == '全部' else 'release_type'
    scope_value = '全部' if release_type == '全部' else release_type
    ticket_where = '' if release_type == '全部' else f"WHERE release_type={sql_lit(release_type)}"
    and_ticket_where = '' if release_type == '全部' else f"AND release_type={sql_lit(release_type)}"
    latest_period = f"(SELECT max(period_start) FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"SELECT metric_key,metric_value FROM cab_release_ticket_eav WHERE time_grain='month' AND period_start={latest_period} AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}")
    trend = query(f"""SELECT period_label,period_start,max(metric_value) FILTER (WHERE metric_key='release_count') release_count,max(metric_value) FILTER (WHERE metric_key='approved_count') approved_count,max(metric_value) FILTER (WHERE metric_key='hotfix_count') hotfix_count,max(metric_value) FILTER (WHERE metric_key='rejected_count') rejected_count FROM cab_release_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    categories = query(f"""SELECT coalesce(nullif(release_category,''),'未分类') name,count(*) value,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY value DESC,name LIMIT 10""")
    teams = query(f"""SELECT coalesce(nullif(submit_team,''),'未填写团队') name,count(*) release_count,count(*) FILTER (WHERE online_approval_result='审批通过') approved_count,count(*) FILTER (WHERE online_approval_result='审批拒绝') rejected_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY release_count DESC,name LIMIT 12""")
    approvals = query(f"""SELECT coalesce(nullif(online_approval_result,''),'未填写审批') name,count(*) value,count(*) FILTER (WHERE lower(coalesce(release_category,''))='hotfix' OR release_category='紧急发布') hotfix_count FROM cab_release_tickets WHERE date_trunc('month',created_at)::date={latest_period} {and_ticket_where} GROUP BY 1 ORDER BY value DESC,name LIMIT 10""")
    recent = query(f"SELECT release_id,release_type,release_category,workflow_stage,release_status,submit_team,project_name,summary,created_at FROM cab_release_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120")
    labels = query(f"SELECT to_char({latest_period},'YYYY-MM') label")
    return jsonify({'release_type':release_type,'latest_period':labels[0].get('label','') if labels else '', 'summary':{item['metric_key']:item['metric_value'] for item in summary},'trend':trend,'categories':categories,'teams':teams,'approvals':approvals,'recent':recent})

@app.post('/api/knowledge-graph/sync-cab-releases')
def sync_cab_release_knowledge():
    count=sync_cab_release_knowledge_data()
    return jsonify({'count':count,'message':'已按 CAB 提交团队和发布分类归纳发布治理知识。'})

@app.get('/api/devops-tickets')
def devops_ticket_data():
    issue_type = request.args.get('issue_type', '全部')
    allowed_types = {'DevOps运维工单', 'DevOps发布工单', 'DevOps运维任务', 'DevOps研发故事'}
    issue_type = issue_type if issue_type in allowed_types else '全部'
    dimension_type = 'all' if issue_type == '全部' else 'issue_type'
    scope_value = '全部' if issue_type == '全部' else issue_type
    ticket_where = '' if issue_type == '全部' else f"WHERE issue_type={sql_lit(issue_type)}"
    and_ticket_where = '' if issue_type == '全部' else f"AND issue_type={sql_lit(issue_type)}"
    latest_period = f"(SELECT max(period_start) FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"""SELECT metric_key, metric_value FROM devops_ticket_eav
      WHERE time_grain='month' AND period_start={latest_period}
        AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}""")
    trend = query(f"""SELECT period_label, period_start,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='completed_count') AS completed_count,
      max(metric_value) FILTER (WHERE metric_key='active_count') AS active_count,
      max(metric_value) FILTER (WHERE metric_key='avg_resolution_hours') AS avg_resolution_hours
      FROM devops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)}
        AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    environments = query(f"""SELECT coalesce(nullif(environment,''),'未填写环境') AS name, count(*) AS value,
      count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) AS active_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    assignees = query(f"""SELECT coalesce(nullif(assignee,''),'未分配负责人') AS name, count(*) AS ticket_count,
      count(*) FILTER (WHERE resolved_at IS NULL AND status NOT IN ('Done','任务完成 v1.0','无效工单')) AS active_count,
      count(*) FILTER (WHERE priority IN ('Critical: P1','High: P2')) AS critical_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY ticket_count DESC, name LIMIT 12""")
    statuses = query(f"""SELECT coalesce(nullif(status,''),'未填写状态') AS name, count(*) AS value,
      count(*) FILTER (WHERE priority IN ('Critical: P1','High: P2')) AS critical_count
      FROM devops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    recent = query(f"""SELECT ticket_id,issue_type,environment,priority,status,assignee,project,summary,created_at,resolved_at
      FROM devops_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120""")
    label_rows = query(f"SELECT to_char({latest_period}, 'YYYY-MM') AS label")
    return jsonify({'issue_type':issue_type, 'latest_period':label_rows[0].get('label', '') if label_rows else '',
                    'summary':{item['metric_key']:item['metric_value'] for item in summary}, 'trend':trend,
                    'environments':environments, 'assignees':assignees, 'statuses':statuses, 'recent':recent})

@app.post('/api/knowledge-graph/sync-devops-tickets')
def sync_devops_ticket_knowledge():
    count=sync_devops_ticket_knowledge_data()
    return jsonify({'count':count,'message':'已按 DevOps 工单类型、环境和项目归纳知识并写入向量库。'})

@app.get('/api/ops-tickets')
def ops_ticket_data():
    endpoint = request.args.get('endpoint', '全部')
    endpoint = endpoint if endpoint in {'全部', 'B端', 'C端'} else '全部'
    dimension_type = 'all' if endpoint == '全部' else 'endpoint'
    scope_value = '全部' if endpoint == '全部' else endpoint
    ticket_where = '' if endpoint == '全部' else f"WHERE endpoint={sql_lit(endpoint)}"
    and_ticket_where = '' if endpoint == '全部' else f"AND endpoint={sql_lit(endpoint)}"
    latest_period = f"(SELECT max(period_start) FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)})"
    summary = query(f"""SELECT metric_key, metric_value FROM ops_ticket_eav
      WHERE time_grain='month' AND period_start={latest_period}
        AND dimension_type={sql_lit(dimension_type)} AND dimension_value={sql_lit(scope_value)}""")
    trend = query(f"""SELECT period_label, period_start,
      max(metric_value) FILTER (WHERE metric_key='ticket_count') AS ticket_count,
      max(metric_value) FILTER (WHERE metric_key='resolved_count') AS resolved_count,
      max(metric_value) FILTER (WHERE metric_key='overdue_rate') AS overdue_rate
      FROM ops_ticket_eav WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)}
        AND dimension_value={sql_lit(scope_value)} GROUP BY 1,2 ORDER BY period_start""")
    categories = query(f"""SELECT coalesce(nullif(category_1,''),'未分类') AS name, count(*) AS value,
      count(*) FILTER (WHERE overdue) AS overdue_count
      FROM ops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    resolution_groups = query(f"""SELECT coalesce(nullif(resolution_group,''),'未分配解决组') AS name,
      count(*) AS ticket_count, count(*) FILTER (WHERE overdue) AS overdue_count,
      count(*) FILTER (WHERE status NOT IN ('已解决','已关闭','Closed','Resolved')) AS active_count
      FROM ops_tickets WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY ticket_count DESC, name LIMIT 12""")
    statuses = query(f"""SELECT coalesce(nullif(status,''),'未填写状态') AS name, count(*) AS value,
      count(*) FILTER (WHERE overdue) AS overdue_count FROM ops_tickets
      WHERE date_trunc('month', created_at)::date={latest_period} {and_ticket_where}
      GROUP BY 1 ORDER BY value DESC, name LIMIT 10""")
    recent = query(f"""SELECT ticket_id,endpoint,created_at,priority,status,resolution_group,category_1,summary,overdue
      FROM ops_tickets {ticket_where} ORDER BY created_at DESC LIMIT 120""")
    label_rows = query(f"SELECT to_char({latest_period}, 'YYYY-MM') AS label")
    return jsonify({'endpoint':endpoint, 'latest_period': label_rows[0].get('label', '') if label_rows else '',
                    'summary':{item['metric_key']:item['metric_value'] for item in summary}, 'trend':trend,
                    'categories':categories, 'resolution_groups':resolution_groups, 'statuses':statuses, 'recent':recent})

@app.post('/api/knowledge-graph/sync-ops-tickets')
def sync_ops_ticket_knowledge():
    count=sync_ops_ticket_knowledge_data()
    return jsonify({'count':count,'message':'已按 C/B 端分别归纳运维工单知识并写入向量库。'})

@app.post('/api/knowledge-graph/sync')
def sync_knowledge_graph():
    try:
        return jsonify({'count':sync_system_knowledge(), 'message':'已从 CMMI 专业知识、产出物、沟通管理和研发效能数据刷新知识图谱。'})
    except Exception as error:
        app.logger.exception('knowledge graph sync failed')
        return jsonify({'error':f'知识图谱同步失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-refresh/jobs')
def create_knowledge_refresh_job():
    payload=request.get_json(silent=True) or {}
    job_type=payload.get('job_type','')
    if job_type not in {'system','ops','devops','cab'}:
        return jsonify({'error':'不支持的知识刷新任务类型。'}),400
    job_id=enqueue_knowledge_refresh(job_type)
    return jsonify({'job_id':job_id,'status':'queued','progress':0,'message':'已加入知识刷新队列。'}),202

@app.get('/api/knowledge-refresh/jobs/latest')
def latest_knowledge_refresh_job():
    job_type=request.args.get('job_type','')
    if job_type not in {'system','ops','devops','cab'}:
        return jsonify({'job':None})
    rows=query(f"SELECT job_id,job_type,status,phase,progress,message,document_count,error_message,created_at,started_at,completed_at FROM knowledge_refresh_jobs WHERE job_type={sql_lit(job_type)} ORDER BY created_at DESC LIMIT 1")
    return jsonify({'job':rows[0] if rows else None})

@app.post('/api/knowledge-graph/rebuild-relations')
def rebuild_knowledge_graph_relations():
    try:
        return jsonify(rebuild_knowledge_relations())
    except Exception as error:
        app.logger.exception('knowledge relation rebuild failed')
        return jsonify({'error':f'AI 关系重组失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-graph/relation-jobs')
def create_knowledge_relation_job():
    job_id=enqueue_knowledge_relation_job()
    return jsonify({'job_id':job_id,'status':'queued','progress':0,'message':'已加入 AI 语义关系重组队列。'}),202

@app.get('/api/knowledge-graph/relation-jobs/latest')
def latest_knowledge_relation_job():
    rows=query("SELECT job_id,status,phase,progress,message,relation_count,candidate_count,request_id,error_message,created_at,started_at,completed_at FROM knowledge_relation_jobs ORDER BY created_at DESC LIMIT 1")
    return jsonify({'job':rows[0] if rows else None})

@app.get('/api/knowledge-graph')
def knowledge_graph_data():
    source = request.args.get('source', '').strip()
    where = f"WHERE source_type={sql_lit(source)}" if source else ''
    try:
        summary = query(f"SELECT source_type,count(*) AS count FROM knowledge_documents {where} GROUP BY source_type ORDER BY source_type")
        documents = query(f"SELECT knowledge_id,source_type,title,content,source_ref,metadata,updated_at FROM knowledge_documents {where} ORDER BY updated_at DESC LIMIT 160")
        edges = query("""SELECT e.from_knowledge_id,e.to_label,e.to_knowledge_id,e.relation_type,e.method,e.confidence,e.evidence,d.source_type,d.title
                         FROM knowledge_graph_edges e JOIN knowledge_documents d ON d.knowledge_id=e.from_knowledge_id
                         ORDER BY e.edge_id DESC LIMIT 400""")
    except Exception as error:
        return jsonify({'error':'知识库尚未初始化，请先同步。', 'detail':str(error)[:120]}), 503
    nodes = [{'id':f"source:{row['source_type']}", 'name':row['source_type'], 'category':0, 'symbolSize':42} for row in summary]
    nodes += [{'id':row['knowledge_id'], 'name':row['title'][:28], 'category':1, 'symbolSize':14, 'source_type':row['source_type']} for row in documents]
    visible_ids = {row['knowledge_id'] for row in documents}
    links = [{'source':row['from_knowledge_id'], 'target':row['to_knowledge_id'] if row.get('to_knowledge_id') else f"source:{row['source_type']}",
              'name':row['relation_type'], 'method':row.get('method') or 'system', 'confidence':row.get('confidence'), 'evidence':row.get('evidence')}
             for row in edges if row['from_knowledge_id'] in visible_ids and (not row.get('to_knowledge_id') or row['to_knowledge_id'] in visible_ids)]
    return jsonify({'summary':summary, 'documents':documents, 'graph':{'nodes':nodes, 'links':links}})

@app.delete('/api/knowledge-graph/documents/<knowledge_id>')
def delete_knowledge_document(knowledge_id):
    rows=query(f"SELECT title FROM knowledge_documents WHERE knowledge_id={sql_lit(knowledge_id)}")
    if not rows:
        return jsonify({'error':'知识内容不存在或已删除。'}),404
    query(f"""BEGIN;
      DELETE FROM knowledge_graph_edges WHERE from_knowledge_id={sql_lit(knowledge_id)} OR to_knowledge_id={sql_lit(knowledge_id)};
      DELETE FROM knowledge_documents WHERE knowledge_id={sql_lit(knowledge_id)};
      COMMIT;""")
    return jsonify({'message':f"已删除知识内容：{rows[0]['title']}，并清理关联关系。"})

def knowledge_content_from_file(file):
    name = file.filename or 'uploaded-file'
    extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    content = file.read()
    if not content: raise ValueError('上传文件为空。')
    if extension in {'csv'}:
        return name, pd.read_csv(io.BytesIO(content), dtype=str).fillna('').to_csv(index=False)
    if extension in {'xlsx','xls'}:
        sheets = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=str)
        return name, '\n'.join(f"工作表：{sheet}\n{frame.fillna('').to_csv(index=False)}" for sheet, frame in sheets.items())
    if extension == 'pdf':
        from pypdf import PdfReader
        return name, '\n'.join(page.extract_text() or '' for page in PdfReader(io.BytesIO(content)).pages)
    if extension == 'docx':
        from docx import Document
        return name, '\n'.join(paragraph.text for paragraph in Document(io.BytesIO(content)).paragraphs)
    if extension in {'txt','md'}: return name, content.decode('utf-8', errors='replace')
    raise ValueError('支持 PDF、Word、Excel、CSV、TXT 或 Markdown 文件。')

def structure_knowledge(title, content, source_mode):
    """Keep the original evidence while adding one AI-generated retrieval layer."""
    clean = str(content or '').strip()
    if not clean: raise ValueError('未提取到可分析文本。')
    result = analyze({'assessment_kind':'knowledge_ingestion', 'title':title, 'source_mode':source_mode, 'content':clean})
    structured = str(result.get('text') or '').strip()
    return clean + ('\n\n[AI 结构化解析]\n' + structured if structured else ''), result.get('mode','fallback')

def web_page_text(content):
    content = re.sub(r'<script[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', content, flags=re.I | re.S)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', content))).strip()

@app.post('/api/knowledge-graph/ingest')
def ingest_knowledge():
    payload = request.form if request.form else (request.get_json(silent=True) or {})
    mode = str(payload.get('mode') or 'text').strip()
    try:
        if mode == 'file':
            file = request.files.get('file')
            if not file: raise ValueError('请选择知识文件。')
            title, content = knowledge_content_from_file(file)
            source_type, source_ref = 'user_file', title
        elif mode == 'url':
            source_ref = str(payload.get('url') or '').strip()
            parsed = urlparse(source_ref)
            if parsed.scheme not in {'http','https'} or not parsed.netloc: raise ValueError('请输入有效的 HTTP 或 HTTPS URL。')
            with urlopen(Request(source_ref, headers={'User-Agent':'CMMI-Knowledge-Graph/1.0'}), timeout=12) as response:
                content = web_page_text(response.read(1_500_000).decode('utf-8', errors='replace'))
            title, source_type = str(payload.get('title') or parsed.netloc), 'user_url'
        else:
            content = str(payload.get('content') or '').strip()
            if not content: raise ValueError('请输入需要沉淀的知识内容。')
            title = str(payload.get('title') or '用户知识笔记').strip()
            source_type = 'user_voice' if mode == 'voice' else 'user_text'
            source_ref = 'browser_speech' if mode == 'voice' else 'manual_authoring'
        content, ai_mode = structure_knowledge(title, content, {'file':'文件', 'url':'网页', 'voice':'语音转写', 'text':'富文本写作'}.get(mode, mode))
        document = make_document(source_type, title, content, {'category':'用户补充知识', 'mode':mode, 'ai_structure_mode':ai_mode}, source_ref)
        save_knowledge_documents([document])
        return jsonify({'knowledge_id':document['knowledge_id'], 'message':'已完成 AI 结构解析、向量化并加入图谱。', 'ai_mode':ai_mode})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('knowledge ingest failed')
        return jsonify({'error':f'知识导入失败：{str(error)[:160]}'}), 500

@app.post('/api/knowledge-graph/refine')
def refine_knowledge_voice():
    payload = request.get_json(silent=True) or {}
    content = str(payload.get('content') or '').strip()
    if not content: return jsonify({'error':'请先完成语音转写。'}), 400
    try:
        refined, mode = structure_knowledge(str(payload.get('title') or '语音知识草稿'), content, '语音转写')
        return jsonify({'content':refined, 'ai_mode':mode, 'message':'已生成可编辑的 AI 优化稿。'})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400

@app.get('/cmmi-assessment')
def cmmi_assessment():
    return render_template('cmmi_assessment.html')

@app.get('/api/cmmi/templates/<evidence_type>')
def cmmi_evidence_template(evidence_type):
    if evidence_type not in EVIDENCE_COLUMNS: return jsonify({'error':'未知证据类型。'}), 404
    filename = f'cmmi_{evidence_type}_template.xlsx'
    path = os.path.join(app.static_folder, 'cmmi_templates', filename)
    if not os.path.exists(path): return jsonify({'error':'模板文件尚未生成。'}), 503
    return send_file(path, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.post('/api/cmmi/evidence/<evidence_type>')
def upload_cmmi_evidence(evidence_type):
    if evidence_type not in EVIDENCE_COLUMNS: return jsonify({'error':'未知证据类型。'}), 404
    file = request.files.get('file')
    if not file: return jsonify({'error':'请选择要上传的表格文件。'}), 400
    try:
        rows, filename, columns = evidence_rows_from_upload(evidence_type, file)
        upload_id = persist_evidence(evidence_type, rows, filename, columns)
        return jsonify({'upload_id':upload_id, 'evidence_type':evidence_type, 'filename':filename,
                        'row_count':len(rows), 'message':f'已导入 {len(rows)} 条{ "沟通" if evidence_type == "communication" else "产出物" }证据。'})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('CMMI evidence upload failed')
        return jsonify({'error':f'证据保存失败：{str(error)[:160]}'}), 500

@app.get('/api/cmmi/evidence/summary')
def cmmi_evidence_summary():
    rows = query("""SELECT evidence_type, count(*) AS uploads, coalesce(sum(row_count),0) AS rows,
                     max(uploaded_at) AS latest_upload
                   FROM cmmi_evidence_uploads GROUP BY evidence_type ORDER BY evidence_type""")
    return jsonify({'evidence':{row['evidence_type']:row for row in rows}})

@app.get('/api/workforce')
def workforce_data():
    grain = request.args.get('grain', 'month')
    grain = grain if grain in {'month', 'quarter'} else 'month'
    period_expression = "date_trunc('quarter', effective_month)::date" if grain == 'quarter' else 'effective_month'
    label_expression = "to_char(date_trunc('quarter', effective_month), 'YYYY') || '-Q' || extract(quarter FROM effective_month)" if grain == 'quarter' else "to_char(effective_month, 'YYYY-MM')"
    periods = query(f"""SELECT DISTINCT {period_expression} AS period_start, {label_expression} AS period_label
        FROM workforce_assignments ORDER BY period_start""")
    period = request.args.get('period', periods[-1]['period_start'] if periods else '')
    valid_periods = {row['period_start'] for row in periods}
    period = period if period in valid_periods else (periods[-1]['period_start'] if periods else '')
    if not period:
        return jsonify({'error':'人员与账户数据库尚未初始化。'}), 503
    trend = query(f"""SELECT {period_expression} AS period_start, {label_expression} AS period_label,
        count(DISTINCT employee_id) FILTER (WHERE employment_status='active') AS active_people,
        count(DISTINCT employee_id) FILTER (WHERE change_type='hire') AS hires,
        count(DISTINCT employee_id) FILTER (WHERE change_type='leave') AS leavers,
        count(DISTINCT employee_id) FILTER (WHERE change_type='transfer_in') AS transfers
      FROM workforce_assignments GROUP BY 1,2 ORDER BY 1""")
    current = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)} AND employment_status='active'
      ), delivery_selected AS (
        SELECT selected.*
        FROM selected JOIN metric_eav metric ON metric.time_grain={sql_lit(grain)}
          AND metric.period_start={sql_lit(period)} AND metric.dimension_type='team'
          AND metric.dimension_value=selected.delivery_team
          AND metric.metric_key='delivery_completed_story_points' AND metric.metric_value > 0
      ), named_delivery_selected AS (
        SELECT * FROM delivery_selected WHERE delivery_team <> '未分配交付团队'
      ) SELECT count(DISTINCT selected.employee_id) AS active_people,
        coalesce(sum(selected.fte),0) AS active_fte,
        count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type='hire') AS hires,
        count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type='transfer_in') AS transfers,
        (SELECT count(DISTINCT employee_id) FROM named_delivery_selected) AS delivery_active_people,
        (SELECT coalesce(sum(fte),0) FROM named_delivery_selected) AS delivery_active_fte,
        (SELECT count(DISTINCT employee_id) FROM delivery_selected WHERE delivery_team='未分配交付团队') AS unassigned_delivery_people,
        (SELECT count(*) FROM workforce_accounts account WHERE account.account_status='active' AND account.created_at <= ({sql_lit(period)}::date + interval '{'3 months' if grain == 'quarter' else '1 month'}')::date AND (account.deactivated_at IS NULL OR account.deactivated_at > {sql_lit(period)}::date)) AS active_accounts,
        (SELECT count(*) FROM workforce_accounts WHERE account_status='pending_review') AS accounts_pending_review
      FROM selected""")[0]
    teams = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)} AND employment_status='active'
      ), delivery_metrics AS (
        SELECT dimension_value AS team,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='delivery_completed_count'),0) AS delivery_count,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'),0) AS story_points,
          coalesce(sum(metric_value) FILTER (WHERE metric_key='defect_completed_count'),0) AS defect_count
        FROM metric_eav
        WHERE time_grain={sql_lit(grain)} AND dimension_type='team' AND period_start={sql_lit(period)}
        GROUP BY dimension_value
      ) SELECT selected.delivery_team AS team, max(selected.project) AS project, count(DISTINCT selected.employee_id) AS people_count,
        count(DISTINCT selected.employee_id)::numeric AS fte, count(DISTINCT selected.employee_id) FILTER (WHERE selected.change_type IN ('hire','transfer_in')) AS inflow,
        count(DISTINCT account.account_id) FILTER (WHERE account.account_status='active') AS account_count,
        coalesce(max(delivery_metrics.story_points),0) AS story_points,
        round(100 * max(delivery_metrics.delivery_count) / nullif(max(delivery_metrics.story_points),0),2) AS throughput,
        round(100 * max(delivery_metrics.defect_count) / nullif(max(delivery_metrics.story_points),0),2) AS defect_rate,
        round(max(delivery_metrics.story_points) / nullif(count(DISTINCT selected.employee_id),0),2) AS story_points_per_person
      FROM selected
      LEFT JOIN workforce_accounts account ON account.employee_id=selected.employee_id
      INNER JOIN delivery_metrics ON delivery_metrics.team=selected.delivery_team AND delivery_metrics.story_points > 0
      WHERE selected.delivery_team NOT IN ('组织支持（未纳入交付容量）', '未分配交付团队')
      GROUP BY selected.delivery_team ORDER BY people_count DESC, team""")
    people = query(f"""WITH selected AS (
        SELECT * FROM workforce_assignments WHERE {period_expression}={sql_lit(period)}
      ) SELECT person.employee_id, person.display_name, person.role_name, selected.delivery_team, selected.project,
        selected.employment_status, selected.change_type, count(account.account_id) FILTER (WHERE account.account_status='active') AS active_accounts,
        count(account.account_id) FILTER (WHERE account.account_status='disabled') AS disabled_accounts
      FROM selected JOIN workforce_people person ON person.employee_id=selected.employee_id
      LEFT JOIN workforce_accounts account ON account.employee_id=person.employee_id
      GROUP BY person.employee_id,person.display_name,person.role_name,selected.delivery_team,selected.project,selected.employment_status,selected.change_type
      ORDER BY selected.employment_status, selected.delivery_team, person.employee_id LIMIT 120""")
    return jsonify({'grain':grain, 'period':period, 'periods':periods, 'trend':trend, 'summary':current,
                    'teams':teams, 'people':people,
                    'data_notice':'组织规模来自真实用户列表；团队容量仅统计当期有完成故事点且 Jira 已填写交付团队的记录。Jira 未填写交付团队的故事点对应人员单列为待归属容量，不强行映射到团队。'})


@app.get('/api/workforce/template')
def workforce_import_template():
    path = os.path.join(app.static_folder, 'templates', 'workforce_import_template.xlsx')
    if not os.path.exists(path): return jsonify({'error':'员工导入模板尚未生成。'}), 503
    return send_file(path, as_attachment=True, download_name='员工与账户增量导入模板.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.post('/api/workforce/import')
def import_workforce():
    file = request.files.get('file')
    if not file: return jsonify({'error':'请选择 Excel 或 CSV 文件。'}), 400
    try:
        rows, filename = workforce_rows_from_upload(file)
        result = persist_workforce_import(rows, filename)
        result['message'] = f"已处理 {result['row_count']} 行：新增 {result['inserted_count']}，更新 {result['updated_count']}，无变化 {result['skipped_count']}。"
        return jsonify(result)
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('workforce import failed')
        return jsonify({'error':f'人员与账户导入失败：{str(error)[:160]}'}), 500


@app.get('/api/workforce/import-history')
def workforce_import_history():
    batches = query("""SELECT batch_id,source_filename,row_count,inserted_count,updated_count,skipped_count,source_kind,note,uploaded_at
      FROM workforce_import_batches ORDER BY uploaded_at DESC LIMIT 24""")
    logs = query("""SELECT log.batch_id,log.employee_id,log.entity_type,log.action_type,log.field_name,log.before_value,log.after_value,
      log.effective_month,log.created_at,batch.source_filename,batch.source_kind
      FROM workforce_update_logs log JOIN workforce_import_batches batch ON batch.batch_id=log.batch_id
      ORDER BY log.created_at DESC,log.log_id DESC LIMIT 80""")
    return jsonify({'batches':batches, 'logs':logs})

@app.get('/api/knowledge-assets')
def knowledge_asset_data():
    summary = query("""SELECT count(*) AS asset_count,
        round(avg(completeness_score),2) AS average_completeness_score,
        round(avg(traceability_score),2) AS average_traceability_score,
        count(*) FILTER (WHERE review_status IN ('已评审','通过','Approved','Done')) AS reviewed_count,
        count(*) FILTER (WHERE source_date_known=false) AS current_baseline_count,
        count(*) FILTER (WHERE upload_id='simulation_deliverable_timeline_2024_2026') AS simulated_timeline_count
      FROM cmmi_deliverable_evidence""")[0]
    assets = query("""SELECT artifact_name, artifact_type, project, owner_name, version, review_status, upload_id,
        completeness_score, traceability_score, source_date_known, temporal_note, evidence_link
      FROM cmmi_deliverable_evidence
      ORDER BY source_date_known, completeness_score ASC NULLS LAST, artifact_name
      LIMIT 80""")
    by_type = query("""SELECT coalesce(nullif(artifact_type,''), '未分类') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name LIMIT 12""")
    by_project = query("""SELECT coalesce(nullif(project,''), '未归属项目集') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name LIMIT 12""")
    by_review = query("""SELECT coalesce(nullif(review_status,''), '未标记') AS name, count(*) AS value
      FROM cmmi_deliverable_evidence GROUP BY 1 ORDER BY value DESC, name""")
    cmmi_domains = query("""WITH source AS (
        SELECT id, concat_ws(' ', artifact_type, artifact_name, project) AS source_text
        FROM cmmi_deliverable_evidence
      ), mapped AS (
        SELECT source.id, domain.code, domain.name
        FROM source CROSS JOIN LATERAL (VALUES
          ('MPA', '过程资产管理', true),
          ('GOV', '治理', source.source_text ~* '治理|规范|制度'),
          ('PCM', '过程管理', source.source_text ~* '过程|PAD|流程'),
          ('CAR', '因果分析与解决', source.source_text ~* 'CAR|复盘|根因|经验'),
          ('TS', '技术解决方案', source.source_text ~* '架构|技术|设计|方案'),
          ('RDM', '需求开发与管理', source.source_text ~* '需求|requirement'),
          ('VV', '验证与确认', source.source_text ~* '测试|验证|确认'),
          ('PQA', '过程与产品质量保证', source.source_text ~* '质量|评审|审核'),
          ('MRO', '风险与机会管理', source.source_text ~* '风险|机会'),
          ('PLAN', '策划', source.source_text ~* '计划|策划')
        ) AS domain(code, name, matched) WHERE domain.matched
      ) SELECT code, name, count(DISTINCT id) AS value
      FROM mapped GROUP BY code, name ORDER BY value DESC, code""")
    trend = query("""WITH delivery_bounds AS (
        SELECT date '2024-01-01' AS start_month, max(period_start) AS end_month
        FROM metric_eav
        WHERE time_grain='month' AND dimension_type='all'
          AND metric_key='delivery_completed_story_points' AND metric_value > 0
          AND period_start >= date '2024-01-01'
      ) SELECT date_trunc('month', evidence_date)::date AS period_start,
        to_char(evidence_date, 'YYYY-MM') AS period_label, count(*) AS added_count
      FROM cmmi_deliverable_evidence CROSS JOIN delivery_bounds
      WHERE source_date_known=true
        AND evidence_date >= delivery_bounds.start_month
        AND evidence_date < delivery_bounds.end_month + interval '1 month'
      GROUP BY 1,2 ORDER BY 1""")
    simulated_range_rows = query("""SELECT to_char(min(evidence_date), 'YYYY-MM') AS start_label,
        to_char(max(evidence_date), 'YYYY-MM') AS end_label
      FROM cmmi_deliverable_evidence WHERE upload_id='simulation_deliverable_timeline_2024_2026'""")
    simulated_range = simulated_range_rows[0] if simulated_range_rows else {}
    simulated_timeline = (f"{simulated_range.get('start_label')} 至 {simulated_range.get('end_label')}"
                          if simulated_range.get('start_label') and simulated_range.get('end_label') else '无')
    return jsonify({'summary':summary, 'assets':assets,
                    'distributions': {'type':by_type, 'project':by_project, 'review':by_review, 'cmmi_domain':cmmi_domains},
                    'trend':trend,
                    'trend_notice':f'趋势包含明确标识的 {simulated_timeline} 模拟产出物时间序列；现有上传的无日期真实基线仍仅作为当前库存展示。',
                    'cmmi_domain_notice':'过程域图为产出物证据标签映射，可用于识别证据覆盖与补证方向；不代表 CMMI 成熟度或能力评级。'})

@app.get('/ai-admin')
def ai_admin():
    return render_template('ai_admin.html')

def ensure_data_agent_tables():
    query("""CREATE TABLE IF NOT EXISTS metric_import_batches (
        batch_id text PRIMARY KEY, source_filename text NOT NULL, row_count integer NOT NULL,
        mapping jsonb NOT NULL, analysis_mode text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        confirmed_at timestamptz, imported_count integer NOT NULL DEFAULT 0, source_fingerprint text
    );
    ALTER TABLE metric_import_batches ADD COLUMN IF NOT EXISTS source_fingerprint text;
    CREATE UNIQUE INDEX IF NOT EXISTS metric_import_batches_source_fingerprint_uidx
      ON metric_import_batches (source_fingerprint) WHERE source_fingerprint IS NOT NULL;
    CREATE TABLE IF NOT EXISTS metric_import_eav (
        source_batch_id text NOT NULL REFERENCES metric_import_batches(batch_id), source_row integer NOT NULL,
        time_grain text NOT NULL, period_start date NOT NULL, period_label text NOT NULL,
        dimension_type text NOT NULL, dimension_value text NOT NULL, metric_key text NOT NULL,
        metric_value numeric NOT NULL, source_team text, source_project text, source_status text, normalized_status text, imported_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (source_batch_id, source_row, time_grain, dimension_type, dimension_value, metric_key)
    );
    ALTER TABLE metric_import_eav ADD COLUMN IF NOT EXISTS source_status text;
    ALTER TABLE metric_import_eav ADD COLUMN IF NOT EXISTS normalized_status text;
    CREATE INDEX IF NOT EXISTS metric_import_eav_lookup_idx ON metric_import_eav (time_grain, period_start, dimension_type, dimension_value, metric_key);""")

def data_agent_batch(batch_id):
    data_agent_cleanup_batches()
    with DATA_AGENT_BATCH_LOCK:
        batch = DATA_AGENT_BATCHES.get(batch_id)
    if not batch:
        raise ValueError('导入预览已过期，请重新上传文件。原始上传数据仅在内存中保留 30 分钟。')
    return batch

@app.post('/api/admin/data-agent/analyze')
def data_agent_analyze():
    file = request.files.get('file')
    if not file:
        return jsonify({'error':'请选择 Excel 或 CSV 文件。'}), 400
    try:
        filename, columns, rows = data_agent_read_frame(file)
        import_instructions = str(request.form.get('import_instructions') or '').strip()[:1200]
        mapping, result = data_agent_mapping_suggestion(columns, rows, import_instructions)
        preview, rejected = data_agent_transform_rows(rows, mapping)
        batch_id = 'data_agent_' + uuid.uuid4().hex
        batch = {'created_at':time.time(), 'filename':filename, 'columns':columns, 'rows':rows,
                 'mapping':mapping, 'import_instructions':import_instructions, 'requirement_ledger':data_agent_requirement_ledger(columns),
                 'analysis_mode':'model' if result.get('mode') == 'llm' else 'algorithm',
                 'analysis_label':f"所选模型映射 · {model_settings().get('model','当前模型')}" if result.get('mode') == 'llm' else '规则与算法映射',
                 'warning':result.get('warning','')}
        with DATA_AGENT_BATCH_LOCK:
            DATA_AGENT_BATCHES[batch_id] = batch
        summary = {'source_rows':len(rows), 'valid_rows':len(preview), 'rejected_rows':len(rejected), 'rejected':rejected[:20]}
        questions = data_agent_missing_questions(mapping, batch['requirement_ledger'])
        return jsonify({'batch_id':batch_id, 'filename':filename, 'columns':columns, 'mapping':mapping,
                        'analysis_mode':batch['analysis_mode'], 'analysis_label':batch['analysis_label'], 'warning':batch['warning'],
                        'questions':questions, 'status_values':data_agent_status_values(rows, columns), 'status_labels':DATA_AGENT_STATUS_LABELS,
                        'reference_options':data_agent_reference_options(columns, mapping, import_instructions),
                        'preview':preview[:100], 'summary':summary,
                        'interview':data_agent_schema_interview(columns, rows, mapping),
                        'trace':data_agent_analysis_trace(columns, mapping, questions, len(preview), len(rejected), batch['analysis_mode'])})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('data agent analysis failed')
        return jsonify({'error':f'数据智能体分析失败：{str(error)[:160]}'}), 500

@app.post('/api/admin/data-agent/preview')
def data_agent_preview():
    payload = request.get_json(silent=True) or {}
    try:
        batch = data_agent_batch(str(payload.get('batch_id') or '').strip())
        mapping = data_agent_apply_status_defaults(data_agent_sanitize_mapping(payload.get('mapping'), batch['columns']), batch['rows'])
        preview, rejected = data_agent_transform_rows(batch['rows'], mapping)
        batch['mapping'] = mapping
        questions = data_agent_missing_questions(mapping, batch.get('requirement_ledger', False))
        summary = {'source_rows':len(batch['rows']), 'valid_rows':len(preview), 'rejected_rows':len(rejected), 'rejected':rejected[:20]}
        return jsonify({'mapping':mapping, 'questions':questions, 'status_values':data_agent_status_values(batch['rows'], batch['columns']), 'status_labels':DATA_AGENT_STATUS_LABELS,
                        'reference_options':data_agent_reference_options(batch['columns'], mapping, batch.get('import_instructions', '')), 'preview':preview[:100], 'summary':summary,
                        'interview':data_agent_schema_interview(batch['columns'], batch['rows'], mapping),
                        'trace':data_agent_analysis_trace(batch['columns'], mapping, questions, len(preview), len(rejected), batch.get('analysis_mode', 'algorithm'))})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400

@app.post('/api/admin/data-agent/confirm')
def data_agent_confirm():
    payload = request.get_json(silent=True) or {}
    try:
        batch_id = str(payload.get('batch_id') or '').strip()
        batch = data_agent_batch(batch_id)
        mapping = data_agent_sanitize_mapping(payload.get('mapping', batch['mapping']), batch['columns'])
        unanswered = [item['label'] for item in data_agent_missing_questions(mapping, batch.get('requirement_ledger', False)) if item.get('required')]
        if unanswered:
            raise ValueError('需求台账导入前请补充：' + '、'.join(unanswered) + '。')
        rows, rejected = data_agent_transform_rows(batch['rows'], mapping)
        ensure_data_agent_tables()
        source = sql_lit(batch_id)
        fingerprint = data_agent_import_fingerprint(batch, mapping)
        existing = query(f"SELECT batch_id,imported_count FROM metric_import_batches WHERE source_fingerprint={sql_lit(fingerprint)} LIMIT 1")
        if existing:
            prior = existing[0]
            return jsonify({'error':f"检测到相同源数据与映射已导入（批次 {prior.get('batch_id')}，{prior.get('imported_count', 0)} 条事实）。为避免重复写入，本次未执行导入。", 'duplicate_batch_id':prior.get('batch_id'), 'duplicate':True}), 409
        query(f"""INSERT INTO metric_import_batches (batch_id,source_filename,row_count,mapping,analysis_mode,source_fingerprint)
          VALUES ({source},{sql_lit(batch['filename'])},{len(batch['rows'])},{sql_lit(json.dumps(mapping, ensure_ascii=False))}::jsonb,{sql_lit(batch['analysis_mode'])},{sql_lit(fingerprint)});
          INSERT INTO metric_import_eav (source_batch_id,source_row,time_grain,period_start,period_label,dimension_type,dimension_value,metric_key,metric_value,source_team,source_project,source_status,normalized_status)
          VALUES {','.join(f"({source},{row['source_row']},{sql_lit(row['time_grain'])},{sql_lit(row['period_start'])},{sql_lit(row['period_label'])},{sql_lit(row['dimension_type'])},{sql_lit(row['dimension_value'])},{sql_lit(row['metric_key'])},{row['metric_value']},{sql_lit(row['team']) if row['team'] else 'NULL'},{sql_lit(row['project']) if row['project'] else 'NULL'},{sql_lit(row['source_status']) if row['source_status'] else 'NULL'},{sql_lit(row['normalized_status'])})" for row in rows)};
          UPDATE metric_import_batches SET confirmed_at=now(),imported_count={len(rows)} WHERE batch_id={source};""")
        with DATA_AGENT_BATCH_LOCK:
            DATA_AGENT_BATCHES.pop(batch_id, None)
        teams = sorted({str(row.get('team') or '').strip() for row in rows if str(row.get('team') or '').strip()})
        projects = sorted({str(row.get('project') or '').strip() for row in rows if str(row.get('project') or '').strip()})
        grains = sorted({str(row.get('time_grain') or '').strip() for row in rows if str(row.get('time_grain') or '').strip()})
        return jsonify({'message':f'已确认导入 {len(rows)} 条补充 EAV 事实。Jira 自动指标未被覆盖。', 'imported_count':len(rows), 'rejected_count':len(rejected), 'batch_id':batch_id,
                        'locator':{'team':teams[0] if len(teams) == 1 else '', 'project':projects[0] if len(projects) == 1 else '', 'grain':grains[0] if len(grains) == 1 else 'month'}})
    except ValueError as error:
        return jsonify({'error':str(error)}), 400
    except Exception as error:
        app.logger.exception('data agent confirmation failed')
        return jsonify({'error':f'确认导入失败：{str(error)[:160]}'}), 500

@app.get('/api/admin/llm-usage')
def admin_llm_usage():
    summary=query("SELECT count(*) AS requests, coalesce(sum(total_tokens),0) AS tokens, coalesce(sum(latency_ms),0) AS latency_ms FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'")[0]
    models=query("SELECT model_provider,model_name,count(*) AS requests,sum(total_tokens) AS tokens,round(avg(latency_ms)) AS avg_latency_ms FROM llm_usage_logs GROUP BY 1,2 ORDER BY tokens DESC")
    features=query("""SELECT feature_code,count(*) AS requests,coalesce(sum(input_tokens),0) AS input_tokens,
      coalesce(sum(output_tokens),0) AS output_tokens,coalesce(sum(total_tokens),0) AS tokens,
      round(avg(latency_ms)) AS avg_latency_ms,count(*) FILTER (WHERE status <> 'success') AS non_success_count
      FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'
      GROUP BY 1 ORDER BY tokens DESC, feature_code""")
    daily=query("""SELECT to_char(date_trunc('day',created_at),'MM-DD') AS day,
      coalesce(sum(total_tokens),0) AS tokens,count(*) AS requests
      FROM llm_usage_logs WHERE created_at >= now()-interval '30 days'
      GROUP BY 1,date_trunc('day',created_at) ORDER BY date_trunc('day',created_at)""")
    recent=query("SELECT feature_code,entry_point,model_provider,model_name,input_tokens,output_tokens,total_tokens,latency_ms,status,created_at FROM llm_usage_logs ORDER BY created_at DESC LIMIT 80")
    return jsonify({'summary':summary,'models':models,'features':features,'daily':daily,'recent':recent})

@app.get('/api/admin/agent-workflows')
def admin_agent_workflows():
    runs=query("SELECT run_id,workflow_id,entry_point,status,elapsed_ms,steps,context,created_at FROM agent_workflow_runs ORDER BY created_at DESC LIMIT 60")
    return jsonify({'catalog':WORKFLOW_CATALOG,'runs':runs})

@app.get('/api/admin/agent-workflows/<workflow_id>')
def admin_agent_workflow_detail(workflow_id):
    workflow = next((item for item in WORKFLOW_CATALOG if item['id'] == workflow_id), None)
    if not workflow: return jsonify({'error':'工作流不存在。'}), 404
    runs=query(f"SELECT run_id,status,elapsed_ms,steps,context,created_at FROM agent_workflow_runs WHERE workflow_id={sql_lit(workflow_id)} ORDER BY created_at DESC LIMIT 16")
    return jsonify({'workflow':workflow,'runs':runs})

@app.post('/api/admin/model-health')
def admin_model_health():
    health = model_health()
    recent = query("SELECT status, latency_ms, created_at FROM llm_usage_logs WHERE model_provider = 'open_webui' ORDER BY created_at DESC LIMIT 1")
    health['last_inference'] = recent[0] if recent else None
    return jsonify(health)

@app.route('/api/admin/model-config', methods=['GET', 'POST'])
def admin_model_config():
    if request.method == 'GET':
        return jsonify(model_settings())
    payload = request.get_json(silent=True) or {}
    try:
        action = str(payload.get('action') or 'select')
        if action == 'save_profile': return jsonify(save_model_profile(payload))
        if action == 'activate_profile': return jsonify(activate_model_profile(str(payload.get('id') or '').strip()))
        if action == 'delete_profile': return jsonify(delete_model_profile(str(payload.get('id') or '').strip()))
        return jsonify(update_model(str(payload.get('model', '')).strip()))
    except ValueError as error:
        return jsonify({'error': str(error)}), 400

@app.route('/api/admin/ai-capability', methods=['GET', 'POST'])
def admin_ai_capability():
    if request.method == 'GET':
        enabled = ai_capability_enabled()
        return jsonify({'enabled': enabled,
                        'mode': 'model_enhanced' if enabled else 'algorithmic_retrieval',
                        'notice': '模型增强模式会调用当前活动模型。' if enabled else '已关闭全部模型推理；系统仅使用算法、规则、固定事实路由与向量检索。'})
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get('enabled'), bool):
        return jsonify({'error':'enabled 必须为布尔值。'}), 400
    enabled = payload['enabled']
    query(f"""INSERT INTO metric_settings (setting_key, setting_value, updated_at)
              VALUES ({sql_lit(AI_CAPABILITY_SETTING)}, {sql_lit(json.dumps({'enabled': enabled}))}::jsonb, now())
              ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, updated_at=now()""")
    return jsonify({'enabled': enabled,
                    'mode': 'model_enhanced' if enabled else 'algorithmic_retrieval',
                    'notice': '模型增强模式已启用。' if enabled else '模型能力已关闭；后续分析不会向任何模型服务发起推理请求。'})

@app.route('/api/admin/presentation-masking', methods=['GET', 'POST'])
def admin_presentation_masking():
    if request.method == 'GET':
        enabled = presentation_masking_enabled()
        return jsonify({'enabled': enabled,
                        'notice': '当前浏览器正在以脱敏模式展示品牌、团队与人员名称。' if enabled else '当前浏览器展示原始页面文本。'})
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get('enabled'), bool):
        return jsonify({'error':'enabled 必须为布尔值。'}), 400
    enabled = payload['enabled']
    PRESENTATION_IDENTITY_CACHE.update({'expires_at': 0.0, 'replacements': ()})
    response = jsonify({'enabled': enabled,
                        'notice': '脱敏模式已开启；刷新后的页面与图表数据会隐藏品牌、团队与人员名称。' if enabled else '脱敏模式已关闭；页面将恢复原始展示文本。'})
    response.set_cookie(PRESENTATION_MASK_COOKIE, '1' if enabled else '0', max_age=PRESENTATION_MASK_TTL_SECONDS,
                        secure=request.is_secure, httponly=False, samesite='Lax', path='/')
    return response

@app.get('/api/admin/queues')
def admin_queues():
    cmmi_batches=query("""SELECT 'cmmi_batch' AS queue_type,b.batch_id AS job_id,'CMMI PA 初筛' AS queue_name,
      b.status,count(*) FILTER (WHERE j.status='completed') AS completed_count,
      count(*) FILTER (WHERE j.status='failed') AS failed_count,
      count(*) FILTER (WHERE j.status='running') AS running_count,b.total_count,
      concat(b.time_grain, ' · ', b.dimension_type) AS scope,b.message,b.created_at,b.completed_at
      FROM meeting_cmmi_assessment_batches b LEFT JOIN meeting_cmmi_assessment_jobs j ON j.batch_id=b.batch_id
      GROUP BY b.batch_id ORDER BY b.created_at DESC LIMIT 24""")
    refresh=query("""SELECT 'knowledge_refresh' AS queue_type,job_id,concat('知识刷新 · ',job_type) AS queue_name,status,
      CASE WHEN status='completed' THEN 1 ELSE 0 END AS completed_count,CASE WHEN status='failed' THEN 1 ELSE 0 END AS failed_count,
      CASE WHEN status='running' THEN 1 ELSE 0 END AS running_count,1 AS total_count,phase AS scope,message,created_at,completed_at,progress,error_message
      FROM knowledge_refresh_jobs ORDER BY created_at DESC LIMIT 24""")
    relations=query("""SELECT 'knowledge_relation' AS queue_type,job_id,'知识语义关系重组' AS queue_name,status,
      CASE WHEN status='completed' THEN 1 ELSE 0 END AS completed_count,CASE WHEN status='failed' THEN 1 ELSE 0 END AS failed_count,
      CASE WHEN status='running' THEN 1 ELSE 0 END AS running_count,1 AS total_count,phase AS scope,message,created_at,completed_at,progress,error_message
      FROM knowledge_relation_jobs ORDER BY created_at DESC LIMIT 24""")
    items=cmmi_batches + refresh + relations
    summary={'active':sum(1 for item in items if item['status'] in {'queued','running'}), 'failed':sum(1 for item in items if item['status']=='failed'), 'items':len(items)}
    return jsonify({'summary':summary,'items':items})

@app.post('/api/admin/queues/<queue_type>/<job_id>/<action>')
def admin_queue_action(queue_type, job_id, action):
    if action not in {'restart','delete'}: return jsonify({'error':'不支持的队列操作。'}), 400
    if queue_type == 'cmmi_batch':
        batch=query(f"SELECT status FROM meeting_cmmi_assessment_batches WHERE batch_id={sql_lit(job_id)}")
        if not batch: return jsonify({'error':'CMMI 批次不存在。'}),404
        if action == 'delete':
            query(f"""BEGIN; UPDATE meeting_cmmi_assessment_batches SET status='cancelled',message='已由 Admin 从队列停止。',completed_at=now() WHERE batch_id={sql_lit(job_id)};
              UPDATE meeting_cmmi_assessment_jobs SET status='cancelled',phase='cancelled',message='已由 Admin 从队列停止。',completed_at=now() WHERE batch_id={sql_lit(job_id)} AND status='queued'; COMMIT;""")
            return jsonify({'message':'已停止 CMMI 批次；审计记录将保留。'})
        if batch[0]['status'] in {'queued','running'}: return jsonify({'error':'批次仍在执行或排队中，无需重复重启。'}),409
        query(f"""BEGIN; UPDATE meeting_cmmi_assessment_batches SET status='queued',message='已由 Admin 重新加入队列。',completed_at=NULL WHERE batch_id={sql_lit(job_id)};
          UPDATE meeting_cmmi_assessment_jobs SET status='queued',phase='queued',message='已由 Admin 重新加入队列。',started_at=NULL,completed_at=NULL,error_message=NULL WHERE batch_id={sql_lit(job_id)} AND status IN ('failed','cancelled'); COMMIT;""")
        rows=query(f"SELECT job_id FROM meeting_cmmi_assessment_jobs WHERE batch_id={sql_lit(job_id)} AND status='queued' ORDER BY created_at")
        ensure_cmmi_worker()
        for row in rows: CMMI_JOB_QUEUE.put(row['job_id'])
        return jsonify({'message':f'已重新加入 {len(rows)} 个 CMMI 周期任务。'})
    table = {'knowledge_refresh':'knowledge_refresh_jobs','knowledge_relation':'knowledge_relation_jobs'}.get(queue_type)
    if not table: return jsonify({'error':'未知队列。'}),400
    rows=query(f"SELECT status{',job_type' if queue_type == 'knowledge_refresh' else ''} FROM {table} WHERE job_id={sql_lit(job_id)}")
    if not rows: return jsonify({'error':'队列节点不存在。'}),404
    if rows[0]['status'] == 'running': return jsonify({'error':'节点正在运行，请等待完成后再重试或删除。'}),409
    if action == 'delete':
        query(f"DELETE FROM {table} WHERE job_id={sql_lit(job_id)}")
        return jsonify({'message':'队列节点已删除。'})
    query(f"UPDATE {table} SET status='queued',phase='queued',progress=0,message='已由 Admin 重新加入队列。',started_at=NULL,completed_at=NULL,error_message=NULL WHERE job_id={sql_lit(job_id)}")
    if queue_type == 'knowledge_refresh': ensure_knowledge_refresh_worker(); KNOWLEDGE_REFRESH_QUEUE.put(job_id)
    else: ensure_knowledge_relation_worker(); KNOWLEDGE_RELATION_QUEUE.put(job_id)
    return jsonify({'message':'队列节点已重新加入执行队列。'})

@app.route('/api/admin/cmmi-target', methods=['GET', 'POST'])
def admin_cmmi_target():
    if request.method == 'GET':
        return jsonify({'target_level': cmmi_target_level(), 'available_levels': [3, 4, 5],
                        'notice': '目标等级用于过程域改进差距映射，不构成 CMMI 认证、成熟度或能力评级。'})
    payload = request.get_json(silent=True) or {}
    try:
        level = int(payload.get('target_level'))
    except (TypeError, ValueError):
        level = 0
    if level not in {3, 4, 5}:
        return jsonify({'error': 'CMMI 目标等级仅可设置为 3、4 或 5。'}), 400
    query(f"""INSERT INTO metric_settings (setting_key, setting_value, updated_at)
              VALUES ({sql_lit(CMMI_TARGET_SETTING)}, {sql_lit(json.dumps({'level': level}))}::jsonb, now())
              ON CONFLICT (setting_key) DO UPDATE SET setting_value=EXCLUDED.setting_value, updated_at=now()""")
    return jsonify({'target_level': level, 'notice': '目标已保存。后续 PA 差距评估将按此目标等级映射要求项。'})

@app.get("/api/options")
def options():
    dimensions = {}
    for key in DIMENSIONS:
        if key == 'team':
            dimensions[key] = query("""SELECT value FROM (
                SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='team'
                UNION SELECT DISTINCT source_team AS value FROM metric_import_eav WHERE coalesce(source_team,'')<>''
            ) members ORDER BY value""")
        elif key == 'project':
            dimensions[key] = query("""SELECT value FROM (
                SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type='project'
                UNION SELECT DISTINCT source_project AS value FROM metric_import_eav WHERE coalesce(source_project,'')<>''
            ) members ORDER BY value""")
        else:
            dimensions[key] = query(f"SELECT DISTINCT dimension_value AS value FROM metric_eav WHERE dimension_type = {sql_lit(key)} ORDER BY 1")
    statuses = query("SELECT jsonb_array_elements_text(setting_value) AS value FROM metric_settings WHERE setting_key = 'completed_statuses'")
    return jsonify({"grains": [{"value": k, "label": v} for k, v in GRAINS.items()], "dimensions": [{"value": k, "label": v} for k, v in DIMENSIONS.items()], "members": dimensions,
                    "organization_relations":organization_dimension_options(), "completed_statuses": [row["value"] for row in statuses]})

@app.get("/api/metrics")
def metrics():
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({"grain": grain, "dimension": dimension, "value": "", "months": [], "summary": {}})
    where = f"time_grain = {sql_lit(grain)} AND dimension_type = {sql_lit(dimension)} AND dimension_value = {sql_lit(value)}"
    rows = query(f"""
        SELECT period_label, period_start,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count') AS completed_delivery,
          max(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points') AS delivery_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_completed_count') AS completed_defects,
          max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput_per_100_points,
          max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects_per_100_points
        FROM metric_eav WHERE {where} GROUP BY period_label, period_start ORDER BY period_start, period_label
    """)
    totals = query(f"""
        SELECT coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_count'), 0) AS completed_delivery,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'delivery_completed_story_points'), 0) AS delivery_points,
          coalesce(sum(metric_value) FILTER (WHERE metric_key = 'defect_completed_count'), 0) AS completed_defects
        FROM metric_eav WHERE {where}
    """)[0]
    points = float(totals["delivery_points"] or 0)
    totals["throughput_per_100_points"] = round(100 * float(totals["completed_delivery"]) / points, 2) if points else None
    totals["defects_per_100_points"] = round(100 * float(totals["completed_defects"]) / points, 2) if points else None
    return jsonify({"grain": grain, "dimension": dimension, "value": value, "periods": rows, "summary": totals})

@app.get('/api/imported-metrics')
def imported_metrics():
    """Return user-confirmed supplemental facts without blending them into Jira KPIs."""
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({'grain':grain, 'dimension':dimension, 'value':'', 'facts':[], 'summary':{}})
    where = [f"facts.time_grain={sql_lit(grain)}"]
    if dimension == 'team':
        where.append(f"(facts.source_team={sql_lit(value)} OR (coalesce(facts.source_team,'')='' AND facts.dimension_type='team' AND facts.dimension_value={sql_lit(value)}))")
    elif dimension == 'project':
        where.append(f"(facts.source_project={sql_lit(value)} OR (coalesce(facts.source_project,'')='' AND facts.dimension_type='project' AND facts.dimension_value={sql_lit(value)}))")
    metric = str(request.args.get('metric') or '').strip()
    if metric:
        where.append(f"facts.metric_key={sql_lit(metric)}")
    rows = query(f"""SELECT facts.period_label, facts.period_start, facts.metric_key, facts.metric_value, facts.source_status, facts.normalized_status,
              coalesce(nullif(facts.source_project,''), '未指定项目集') AS source_project,
              coalesce(nullif(facts.source_team,''), '未指定交付团队') AS source_team,
              facts.source_batch_id, batches.source_filename, batches.confirmed_at, batches.mapping AS source_mapping
          FROM metric_import_eav facts
          JOIN metric_import_batches batches ON batches.batch_id=facts.source_batch_id
          WHERE {' AND '.join(where)}
          ORDER BY facts.period_start DESC, facts.metric_key, facts.source_batch_id
          LIMIT 240""")
    for row in rows:
        row['metric_name'] = data_agent_metric_label(row.get('metric_key'), row.get('source_mapping'))
        row.pop('source_mapping', None)
    return jsonify({'grain':grain, 'dimension':dimension, 'value':value, 'facts':rows,
                    'summary':{'fact_count':len(rows), 'batch_count':len({row['source_batch_id'] for row in rows})},
                    'notice':'补充导入 EAV 仅用于呈现用户确认的外部事实；不会参与 Jira 百人天吞吐量或百人天缺陷率的计算。'})

@app.post('/api/imported-metrics/promote')
def promote_imported_metrics():
    payload = request.get_json(silent=True) or {}
    requested = payload.get('promotions') if isinstance(payload.get('promotions'), list) else []
    allowed = {'delivery_completed_count', 'delivery_completed_story_points', 'defect_completed_count'}
    promotions = []
    for item in requested[:60]:
        item = item if isinstance(item, dict) else {}
        batch_id, source_key, target_key = (str(item.get(key) or '').strip() for key in ('source_batch_id','source_metric_key','target_metric_key'))
        if batch_id and source_key and target_key in allowed:
            promotions.append((batch_id, source_key, target_key))
    if not promotions:
        return jsonify({'error':'请至少选择一个指标，并指定其正式交付口径。'}), 400
    values = ','.join(f"({sql_lit(batch_id)},{sql_lit(source_key)},{sql_lit(target_key)})" for batch_id, source_key, target_key in promotions)
    eligible = query(f"""SELECT count(*) AS count FROM metric_import_eav facts JOIN (VALUES {values}) AS selected(batch_id,source_key,target_key)
      ON facts.source_batch_id=selected.batch_id AND facts.metric_key=selected.source_key
      WHERE facts.normalized_status IN ('completed','closed')""")[0]
    if int(eligible.get('count') or 0) == 0:
        return jsonify({'error':'所选指标没有状态为“已完成”或“已关闭”的事实，不能发布到正式交付 EAV。'}), 400
    query(f"""INSERT INTO metric_import_promotions (source_batch_id,source_metric_key,target_metric_key)
      VALUES {values} ON CONFLICT (source_batch_id,source_metric_key)
      DO UPDATE SET target_metric_key=EXCLUDED.target_metric_key,approved_at=now(),approved_by='dashboard_reviewer';
      SELECT refresh_metric_eav(); SELECT apply_metric_import_promotions(); SELECT refresh_sa_metric_eav();""")
    return jsonify({'message':f'已审核发布 {len(promotions)} 条指标映射；符合完成口径的补充事实已进入正式 EAV，并已重算交付指标。', 'published_mappings':len(promotions), 'eligible_facts':int(eligible.get('count') or 0)})

@app.get('/api/metric-encyclopedia')
def metric_encyclopedia_data():
    """Return governed metric definitions and their organization-wide monthly facts.

    The catalogue is deliberately allow-listed in code: this endpoint never turns a
    user-supplied metric name into SQL and preserves the source boundary shown to
    the reader in the encyclopedia.
    """
    metric_id = request.args.get('metric', '')
    selected = next((item for item in METRIC_ENCYCLOPEDIA if item['id'] == metric_id), None)
    if not metric_id:
        return jsonify({'metrics': [{key: value for key, value in item.items() if key not in {'table', 'metric_key'}} for item in METRIC_ENCYCLOPEDIA]})
    if not selected:
        return jsonify({'error': '未找到该指标。'}), 404
    table = selected['table']
    metric_key = selected['metric_key']
    rows = query(f"""
        SELECT period_label, period_start, max(metric_value) AS value
        FROM {table}
        WHERE time_grain='month' AND dimension_type='all'
          AND metric_key={sql_lit(metric_key)}
        GROUP BY period_label, period_start
        ORDER BY period_start
    """)
    values = [float(row['value']) for row in rows if row.get('value') not in (None, '')]
    metric = {key: value for key, value in selected.items() if key not in {'table', 'metric_key'}}
    return jsonify({'metric': metric, 'trend': rows, 'summary': {
        'average': round(sum(values) / len(values), 2) if values else None,
        'minimum': round(min(values), 2) if values else None,
        'maximum': round(max(values), 2) if values else None,
        'period_count': len(values),
    }, 'notice': '月度均值曲线来自组织级统一 EAV 事实；每个点为当月组织范围值。'})

@app.get('/api/dashboard-delivery-mix')
def dashboard_delivery_mix():
    """Monthly completed delivery throughput split by story and technical request."""
    _, dimension, value, _ = selection()
    if not value:
        return jsonify({'periods': [], 'notice': '当前筛选范围没有可用的交付维度。'})
    dimension_filter = ''
    if dimension == 'team':
        dimension_filter = f"AND coalesce(nullif(delivery_team,''),'未分配交付团队')={sql_lit(value)}"
    elif dimension == 'project':
        dimension_filter = f"AND coalesce(nullif(project,''),'未分配项目集')={sql_lit(value)}"
    rows = query(f"""
        WITH completed_statuses AS (
          SELECT jsonb_array_elements_text(setting_value) AS status
          FROM metric_settings WHERE setting_key='completed_statuses'
        ), completed AS (
          SELECT source_type, resolved_at
          FROM jira_issues
          WHERE source_type IN ('story','technical_request') AND resolved_at IS NOT NULL
            AND status IN (SELECT status FROM completed_statuses) {dimension_filter}
        ) SELECT date_trunc('month', resolved_at)::date AS period_start, to_char(resolved_at, 'YYYY-MM') AS period_label,
          count(*) FILTER (WHERE source_type='story') AS story_completed,
          count(*) FILTER (WHERE source_type='technical_request') AS technical_completed,
          count(*) AS completed_total,
          round(100 * count(*) FILTER (WHERE source_type='story')::numeric / nullif(count(*), 0), 2) AS story_share_percent,
          round(100 * count(*) FILTER (WHERE source_type='technical_request')::numeric / nullif(count(*), 0), 2) AS technical_share_percent
        FROM completed GROUP BY 1,2 ORDER BY period_start
    """)
    return jsonify({'periods': rows,
                    'notice': '按 Resolved 月份与当前完成状态配置统计。每根柱由已完成的故事和技术需求构成，表示月度完成吞吐量及其工作项结构。'})

@app.get('/api/dashboard-governance')
def dashboard_governance():
    """Aggregate monthly governance facts into the dashboard's selected time grain."""
    grain, dimension, value, _ = selection()
    if not value:
        return jsonify({'periods': [], 'asset_current_baseline_count': 0, 'asset_note': '当前筛选范围没有交付效能数据。'})
    metric_where = f"time_grain={sql_lit(grain)} AND dimension_type={sql_lit(dimension)} AND dimension_value={sql_lit(value)}"
    delivery_rows = query(f"""SELECT period_start, period_label,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM metric_eav WHERE {metric_where} GROUP BY 1,2 ORDER BY period_start""")
    meeting_dimension = 'all' if dimension == 'all' else dimension
    meeting_value_filter = "AND dimension_value='全部'" if dimension == 'all' else f"AND dimension_value={sql_lit(value)}"
    meeting_rows = query(f"""SELECT period_start,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type={sql_lit(meeting_dimension)} {meeting_value_filter}
      GROUP BY period_start""")
    asset_grain = {'month': 'month', 'quarter': 'quarter', 'year': 'year'}.get(grain)
    dated_assets = query(f"""SELECT date_trunc('{asset_grain}', evidence_date)::date AS period_start, count(*) AS asset_count
      FROM cmmi_deliverable_evidence WHERE source_date_known=true GROUP BY 1 ORDER BY 1""") if asset_grain else []
    baseline = query("SELECT count(*) AS asset_count FROM cmmi_deliverable_evidence WHERE source_date_known=false")[0]
    meetings = {row['period_start']: row.get('meeting_count') for row in meeting_rows}
    assets = {row['period_start']: int(row.get('asset_count') or 0) for row in dated_assets}
    cumulative_assets = 0
    periods = []
    for index, row in enumerate(delivery_rows):
        period = row['period_start']
        cumulative_assets += assets.get(period, 0)
        periods.append({**row, 'meeting_count': meetings.get(period), 'dated_asset_cumulative': cumulative_assets,
                        'current_asset_baseline': int(baseline.get('asset_count') or 0) if index == len(delivery_rows) - 1 else None})
    baseline_count = int(baseline.get('asset_count') or 0)
    grain_note = {'month': '月度原子数据', 'quarter': '月度数据按季度聚合', 'year': '月度数据按年度聚合'}.get(grain, '产出物暂不按 Sprint 归属')
    note = (f'当前真实产出物基线无历史日期，仅在最新{GRAINS[grain]}标记；趋势包含明确标识的模拟产出物，后续上传的带日期产出物也会按月份累计。{grain_note}。'
            if baseline_count else '当前没有无日期产出物基线；带日期的产出物会按月份累计。')
    return jsonify({'grain': grain, 'periods': periods, 'asset_current_baseline_count': baseline_count, 'asset_note': note,
                    'scope_label': '组织级产出物基线（不参与团队成熟度评分）'})

@app.get("/api/comparison")
def comparison_data():
    grain = request.args.get("grain", "month")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "month"
    date_part = {"year": "year", "quarter": "quarter", "month": "month", "week": "week"}[grain]
    records = query(f"""
        WITH team_metrics AS (
          SELECT period_start, period_label, dimension_value AS team,
            max(metric_value) FILTER (WHERE metric_key = 'throughput_per_100_story_points') AS throughput,
            max(metric_value) FILTER (WHERE metric_key = 'defect_rate_per_100_story_points') AS defects
          FROM metric_eav
          WHERE time_grain = {sql_lit(grain)} AND dimension_type = 'team'
          GROUP BY period_start, period_label, dimension_value
        ), meeting_metrics AS (
          SELECT date_trunc({sql_lit(date_part)}, occurred_at)::date AS period_start,
            delivery_team AS team,
            count(*)::numeric AS meeting_count,
            round(sum(duration_minutes)::numeric / 60, 2) AS meeting_hours,
            round(avg(cmmi_score), 2) AS cmmi_quantitative_score,
            sum(action_item_count)::numeric AS action_item_count
          FROM meeting_records
          GROUP BY 1, 2
        ), communication_evidence AS (
          SELECT date_trunc({sql_lit(date_part)}, evidence_date)::date AS period_start,
            delivery_team AS team,
            count(*)::numeric AS communication_evidence_count
          FROM cmmi_communication_evidence
          WHERE coalesce(delivery_team, '') <> ''
          GROUP BY 1, 2
        ), unified AS (
          SELECT delivery.period_start, delivery.period_label, delivery.team, delivery.throughput, delivery.defects,
            coalesce(meeting.meeting_count, 0) AS meeting_count,
            coalesce(meeting.meeting_hours, 0) AS meeting_hours,
            meeting.cmmi_quantitative_score,
            coalesce(meeting.action_item_count, 0) AS action_item_count,
            coalesce(evidence.communication_evidence_count, 0) AS communication_evidence_count
          FROM team_metrics delivery
          LEFT JOIN meeting_metrics meeting ON meeting.period_start = delivery.period_start AND meeting.team = delivery.team
          LEFT JOIN communication_evidence evidence ON evidence.period_start = delivery.period_start AND evidence.team = delivery.team
        ), annotated AS (
          SELECT *,
            round(avg(throughput) OVER (PARTITION BY period_start), 2) AS throughput_avg,
            round(min(throughput) OVER (PARTITION BY period_start), 2) AS throughput_min,
            round(max(throughput) OVER (PARTITION BY period_start), 2) AS throughput_max,
            round(avg(defects) OVER (PARTITION BY period_start), 2) AS defects_avg,
            round(min(defects) OVER (PARTITION BY period_start), 2) AS defects_min,
            round(max(defects) OVER (PARTITION BY period_start), 2) AS defects_max,
            round(avg(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_avg,
            round(min(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_min,
            round(max(meeting_count) OVER (PARTITION BY period_start), 2) AS communication_max,
            round(avg(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_avg,
            round(min(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_min,
            round(max(cmmi_quantitative_score) OVER (PARTITION BY period_start), 2) AS cmmi_quantitative_max
          FROM unified
          WHERE throughput IS NOT NULL AND defects IS NOT NULL
        )
        SELECT * FROM annotated ORDER BY period_start, team
    """)
    return jsonify({"grain": grain, "grain_label": GRAINS[grain], "records": records,
                    "cmmi_notice": "CMMI 量化观察分来自会议量化台账，仅用于过程数据横向观察；不代表 CMMI 成熟度或能力评级。"})

def ai_analyze_payload(payload):
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    subject = str(context.get("subject") or "当前图表").strip()
    model_result = analyze({"title": subject, "entity_name": subject, **context, "assessment_kind":"chart_insight"})
    if model_result.get("mode") == "llm":
        return jsonify({"status":"completed", "analysis": model_result["text"], "provider": "open_webui", "request_id": model_result.get("request_id")})
    return jsonify({"status":"fallback", "provider":"algorithmic", "request_id": model_result.get("request_id"), "warning":model_result.get("warning"), "analysis": model_result["text"]})

@app.post("/api/ai/analyze")
def ai_analyze():
    return ai_analyze_payload(request.get_json(silent=True) or {})

@app.post("/api/ai/analyze/stream")
def ai_analyze_stream():
    payload = request.get_json(silent=True) or {}
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    subject = str(context.get("subject") or "当前图表").strip()

    def event_stream():
        for item in analyze_stream({"title": subject, "entity_name": subject, **context, "assessment_kind":"chart_insight"}):
            yield f"event: {item['event']}\ndata: {json.dumps(item['data'], ensure_ascii=False)}\n\n"

    return Response(stream_with_context(event_stream()), mimetype="text/event-stream", headers={"Cache-Control":"no-cache", "X-Accel-Buffering":"no"})

@app.get('/api/stella-research/options')
def stella_research_options():
    """Enumerations for the research scope selector; no free-form identifiers."""
    return jsonify(stella_options(query))

STELLA_MEMORY_LOCK = threading.Lock()
STELLA_MEMORY_READY = False
STELLA_CONVERSATION_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{16,80}$')
STELLA_REPORT_TYPES = {
    'monthly_project_report': {
        'title':'本月项目月报',
        'question':'请基于当前受控数据生成本月项目月报，聚焦交付、质量、风险、协作、产出物和下月治理行动。',
        'topics':['delivery','quality','comparison','meeting_cmmi','deliverables','risk_actions','ops','devops','release'],
        'sections':['执行摘要','交付与质量','项目状态与关键风险','沟通、产出物与过程观察','运行与发布影响','下月治理行动','数据边界'],
    },
    'annual_project_management_report': {
        'title':'项目管理年报',
        'question':'请基于当前受控数据生成项目管理年报，聚焦年度交付质量、项目组合、风险闭环、过程治理、组织能力和下一年度重点。',
        'topics':['delivery','quality','comparison','sa_ranking','meeting_cmmi','deliverables','risk_actions','ops','devops','release','people'],
        'sections':['执行摘要','年度交付质量与趋势','风险、行动和复盘闭环','协作与过程治理','组织能力与 SA/团队观察','AI 治理与 Token 产出观察','下一年度治理重点','数据边界'],
    },
}
STELLA_SCHEDULE_CADENCES = {
    'minutely': {'label':'每分钟', 'sql_interval':"interval '1 minute'"},
    'hourly': {'label':'每小时', 'sql_interval':"interval '1 hour'"},
    'daily': {'label':'每日', 'sql_interval':"interval '1 day'"},
    'weekly': {'label':'每周', 'sql_interval':"interval '7 days'"},
    'monthly': {'label':'每月', 'sql_interval':"interval '1 month'"},
}
STELLA_SCHEDULER_LOCK = threading.Lock()
STELLA_SYSTEM_CLIENT_ID = 'system_governance'
STELLA_SYSTEM_RISK_SCAN_ID = 'system_risk_action_scan'

def ensure_system_risk_scan_task():
    """Keep the existing risk-centre signal scan visible and schedulable.

    This is deliberately a database-backed task rather than a UI-only card: its
    reports and runs are auditable in exactly the same way as user-created work.
    """
    prompt = ('每日扫描风险与行动中心，按以下规则生成候选事项：\n'
              '1. 交付质量偏离：项目集百人天缺陷率大于等于 10，且不低于当前项目集均值的 1.35 倍。\n'
              '2. 会议治理覆盖缺口：交付团队会议合规观察低于 85%。\n'
              '3. 运维逾期工单：解决组存在逾期工单。\n'
              '4. 运行交付事项：项目集存在高优先级 DevOps 工单，或处理中事项不少于 3 个。\n'
              '5. 发布审批阻塞：提交团队存在被拒绝或待审批的发布记录。\n'
              '命中后同步到风险与行动中心，并保留 PMO 已维护的责任人、状态与治理历史。')
    script = "const signals = await stella.facts.collect(['delivery','meetings','ops','devops','releases']);\nconst candidates = [projects.defectRate >= 10 && projects.defectRate >= baseline * 1.35, meetingTeams.complianceRate < 85, opsGroups.overdueCount > 0, devops.criticalCount > 0 || devops.activeCount >= 3, releases.rejectedCount > 0 || releases.pendingCount > 0];\nawait stella.governance.syncCandidates(candidates);"
    plan = {
        'version':'v1', 'compiler':'stella system governance', 'task_kind':'risk_scan',
        'routes':['统一交付指标 EAV','会议治理 EAV','运维工单 EAV','DevOps 工单 EAV','发布治理 EAV'],
        'steps':[{'adapter':'governance_signal_scan','purpose':'生成并同步跨系统治理候选事项'}], 'script':script,
        'boundary':'系统扫描只读取已注册证据并同步候选事项；不会改写 PMO 已维护的治理状态、责任人或历史。'
    }
    rules = {'version':'v1', 'rules':[
        {'name':'交付质量偏离', 'condition':'项目集百人天缺陷率大于等于 10，且不低于当前项目集均值的 1.35 倍', 'source':'研发效能 EAV'},
        {'name':'会议治理覆盖缺口', 'condition':'交付团队会议合规观察低于 85%', 'source':'会议治理 EAV'},
        {'name':'运维逾期工单', 'condition':'解决组存在逾期工单', 'source':'运维工单 EAV'},
        {'name':'运行交付事项', 'condition':'项目集存在高优先级 DevOps 工单，或处理中事项不少于 3 个', 'source':'DevOps 工单 EAV'},
        {'name':'发布审批阻塞', 'condition':'提交团队存在被拒绝或待审批的发布记录', 'source':'发布治理 EAV'},
    ]}
    query(f"""INSERT INTO stella_scheduled_tasks
      (schedule_id,client_id,title,prompt,execution_mode,cadence,api_plan,task_kind,system_managed,rule_config,active,next_run_at)
      VALUES ({sql_lit(STELLA_SYSTEM_RISK_SCAN_ID)},{sql_lit(STELLA_SYSTEM_CLIENT_ID)},'风险与行动中心 · 跨系统信号扫描',
      {sql_lit(prompt)},
      'algorithm','daily',{sql_lit(json.dumps(plan,ensure_ascii=False))}::jsonb,'risk_scan',true,{sql_lit(json.dumps(rules,ensure_ascii=False))}::jsonb,true,now())
      ON CONFLICT (schedule_id) DO UPDATE SET system_managed=true,task_kind='risk_scan',
      prompt=CASE WHEN stella_scheduled_tasks.prompt LIKE '扫描研发效能、会议治理、运维工单%' THEN EXCLUDED.prompt ELSE stella_scheduled_tasks.prompt END,
      api_plan=EXCLUDED.api_plan,rule_config=EXCLUDED.rule_config,updated_at=now()""")

def ensure_stella_memory_storage():
    """Apply the small additive migration for persisted Stella conversations."""
    global STELLA_MEMORY_READY
    if STELLA_MEMORY_READY:
        return
    with STELLA_MEMORY_LOCK:
        if STELLA_MEMORY_READY:
            return
        query("""CREATE TABLE IF NOT EXISTS stella_research_conversations (
          conversation_id text PRIMARY KEY, client_id text NOT NULL,
          title text NOT NULL DEFAULT '新对话', created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now())""")
        query("""CREATE INDEX IF NOT EXISTS stella_research_conversations_client_idx
          ON stella_research_conversations (client_id, updated_at DESC)""")
        query("""CREATE TABLE IF NOT EXISTS stella_research_messages (
          id bigserial PRIMARY KEY,
          conversation_id text NOT NULL REFERENCES stella_research_conversations(conversation_id) ON DELETE CASCADE,
          role text NOT NULL CHECK (role IN ('user', 'assistant')), content text NOT NULL,
          metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now())""")
        query("""CREATE INDEX IF NOT EXISTS stella_research_messages_conversation_idx
          ON stella_research_messages (conversation_id, id)""")
        query("""CREATE TABLE IF NOT EXISTS stella_report_tasks (
          task_id text PRIMARY KEY, client_id text NOT NULL, report_type text NOT NULL, title text NOT NULL,
          execution_mode text NOT NULL CHECK (execution_mode IN ('algorithm','llm')), status text NOT NULL,
          phase text NOT NULL DEFAULT 'queued', progress integer NOT NULL DEFAULT 0, scope jsonb NOT NULL DEFAULT '{}'::jsonb,
          report_content text, source_summary jsonb NOT NULL DEFAULT '{}'::jsonb, request_id text,
          error_message text, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz)""")
        query("""CREATE INDEX IF NOT EXISTS stella_report_tasks_client_idx
          ON stella_report_tasks (client_id, created_at DESC)""")
        query("""CREATE TABLE IF NOT EXISTS stella_scheduled_tasks (
          schedule_id text PRIMARY KEY, client_id text NOT NULL, title text NOT NULL, prompt text NOT NULL,
          execution_mode text NOT NULL CHECK (execution_mode IN ('algorithm','llm')), cadence text NOT NULL,
          scope jsonb NOT NULL DEFAULT '{}'::jsonb, api_plan jsonb NOT NULL DEFAULT '{}'::jsonb,
          active boolean NOT NULL DEFAULT true, next_run_at timestamptz NOT NULL DEFAULT now(),
          last_run_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now())""")
        query("ALTER TABLE stella_scheduled_tasks ADD COLUMN IF NOT EXISTS task_kind text NOT NULL DEFAULT 'report'")
        query("ALTER TABLE stella_scheduled_tasks ADD COLUMN IF NOT EXISTS system_managed boolean NOT NULL DEFAULT false")
        query("ALTER TABLE stella_scheduled_tasks ADD COLUMN IF NOT EXISTS rule_config jsonb NOT NULL DEFAULT '{}'::jsonb")
        query("ALTER TABLE stella_scheduled_tasks ADD COLUMN IF NOT EXISTS schedule_config jsonb NOT NULL DEFAULT '{}'::jsonb")
        query("""CREATE TABLE IF NOT EXISTS stella_scheduled_task_runs (
          run_id text PRIMARY KEY, schedule_id text NOT NULL REFERENCES stella_scheduled_tasks(schedule_id) ON DELETE CASCADE,
          status text NOT NULL, phase text NOT NULL DEFAULT 'queued', report_content text, execution_log jsonb NOT NULL DEFAULT '[]'::jsonb,
          error_message text, started_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz)""")
        query("CREATE INDEX IF NOT EXISTS stella_scheduled_tasks_due_idx ON stella_scheduled_tasks (active,next_run_at)")
        query("CREATE INDEX IF NOT EXISTS stella_scheduled_task_runs_schedule_idx ON stella_scheduled_task_runs (schedule_id,started_at DESC)")
        ensure_system_risk_scan_task()
        STELLA_MEMORY_READY = True

def stella_client_id(payload):
    client_id = str((payload or {}).get('client_id') or '').strip()
    if not STELLA_CONVERSATION_ID_RE.fullmatch(client_id):
        raise ValueError('无效的星图智研工作区标识。请刷新页面后重试。')
    return client_id

def stella_owned_conversation(conversation_id, client_id):
    if not STELLA_CONVERSATION_ID_RE.fullmatch(str(conversation_id or '')):
        return None
    rows = query(f"""SELECT conversation_id,title,created_at,updated_at FROM stella_research_conversations
      WHERE conversation_id={sql_lit(conversation_id)} AND client_id={sql_lit(client_id)}""")
    return rows[0] if rows else None

def stella_conversation_history(conversation_id, limit=8):
    rows = query(f"""SELECT role,content FROM stella_research_messages
      WHERE conversation_id={sql_lit(conversation_id)} ORDER BY id DESC LIMIT {int(limit)}""")
    return [{'role':row['role'], 'content':row['content']} for row in reversed(rows)]

def stella_store_message(conversation_id, role, content, metadata=None):
    text = str(content or '').strip()
    if role not in {'user', 'assistant'} or not text:
        return
    query(f"""INSERT INTO stella_research_messages (conversation_id,role,content,metadata)
      VALUES ({sql_lit(conversation_id)},{sql_lit(role)},{sql_lit(text[:12000])},{sql_lit(json.dumps(metadata or {}, ensure_ascii=False))}::jsonb)""")
    title_update = ''
    if role == 'user':
        title_update = f", title=CASE WHEN title='新对话' THEN {sql_lit(stella_question_title(text)[:72])} ELSE title END"
    query(f"UPDATE stella_research_conversations SET updated_at=now(){title_update} WHERE conversation_id={sql_lit(conversation_id)}")

@app.get('/api/stella-research/conversations')
def stella_research_conversations():
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        rows = query(f"""SELECT c.conversation_id,c.title,c.created_at,c.updated_at,
          coalesce((SELECT m.content FROM stella_research_messages m WHERE m.conversation_id=c.conversation_id
                    AND m.role='user' ORDER BY m.id DESC LIMIT 1), '') AS preview,
          (SELECT count(*) FROM stella_research_messages m WHERE m.conversation_id=c.conversation_id) AS message_count
          FROM stella_research_conversations c WHERE c.client_id={sql_lit(client_id)}
          ORDER BY c.updated_at DESC LIMIT 80""")
        return jsonify({'conversations':rows})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.post('/api/stella-research/conversations')
def create_stella_research_conversation():
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload)
        ensure_stella_memory_storage()
        conversation_id = 'stella_' + uuid.uuid4().hex
        query(f"""INSERT INTO stella_research_conversations (conversation_id,client_id,title)
          VALUES ({sql_lit(conversation_id)},{sql_lit(client_id)},'新对话')""")
        return jsonify({'conversation':{'conversation_id':conversation_id, 'title':'新对话', 'messages':[]}}), 201
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.get('/api/stella-research/conversations/<conversation_id>')
def stella_research_conversation_detail(conversation_id):
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        conversation = stella_owned_conversation(conversation_id, client_id)
        if not conversation:
            return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
        messages = query(f"""SELECT role,content,metadata,created_at FROM stella_research_messages
          WHERE conversation_id={sql_lit(conversation_id)} ORDER BY id""")
        return jsonify({'conversation':{**conversation, 'messages':messages}})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.delete('/api/stella-research/conversations/<conversation_id>')
def delete_stella_research_conversation(conversation_id):
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        if not stella_owned_conversation(conversation_id, client_id):
            return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
        query(f"DELETE FROM stella_research_conversations WHERE conversation_id={sql_lit(conversation_id)} AND client_id={sql_lit(client_id)}")
        return jsonify({'status':'deleted'})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

def stella_research_request(payload):
    question = str(payload.get('question') or '').strip()
    if not question:
        raise ValueError('请输入需要研究的问题。')
    if len(question) > 1200:
        raise ValueError('问题最多 1200 个字符。')
    execution_mode = str(payload.get('execution_mode') or 'llm').strip()
    if execution_mode not in {'algorithm', 'llm'}:
        raise ValueError('执行方式仅支持算法归纳或模型增强。')
    scope, _ = stella_safe_scope(query, sql_lit, payload.get('scope'))
    requested_topics = payload.get('topics') if isinstance(payload.get('topics'), list) else []
    routes, trace, facts = stella_collect_facts(query, sql_lit, question, scope, requested_topics, pmo_signal_data, stella_encyclopedia_entries)
    history = payload.get('history') if isinstance(payload.get('history'), list) else []
    bounded_history = []
    for item in history[-8:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get('role') or '')
        content = str(item.get('content') or '').strip()
        if role in {'user', 'assistant'} and content:
            bounded_history.append({'role':role, 'content':content[:1200]})
    knowledge = retrieve_knowledge(question + ' ' + ' '.join(trace), limit=4)
    context = {
        'assessment_kind':'stella_research', 'title':'星图智研', 'entity_name':scope.get('team') or scope.get('project') or scope.get('architect') or '组织范围',
        'question':question, 'scope':scope, 'intent_routes':routes, 'route_trace':trace, 'facts':facts,
        'knowledge_context':knowledge, 'conversation_history':bounded_history, 'max_tokens':520, 'execution_mode':execution_mode,
        'data_boundary':'全部结论仅基于受控事实适配器和检索知识。不同数据源可能使用各自最新可用周期；系统不执行模型生成的 SQL，也不把过程观察作为个人绩效或正式 CMMI 定级。',
    }
    return context

def stella_report_request(payload):
    report_type = str(payload.get('report_type') or '').strip()
    template = STELLA_REPORT_TYPES.get(report_type)
    if not template:
        raise ValueError('请选择受支持的报告任务。')
    execution_mode = str(payload.get('execution_mode') or 'algorithm').strip()
    if execution_mode not in {'algorithm', 'llm'}:
        raise ValueError('执行方式仅支持算法归纳或模型增强。')
    scope_payload = payload.get('scope') if isinstance(payload.get('scope'), dict) else {}
    if report_type == 'annual_project_management_report':
        scope_payload = {**scope_payload, 'grain':'year'}
    base = stella_research_request({'question':template['question'], 'scope':scope_payload, 'topics':template['topics'], 'history':[]})
    return {**base, 'assessment_kind':'stella_report', 'title':'星图任务 · ' + template['title'],
            'entity_name':base['scope'].get('team') or base['scope'].get('project') or '组织范围',
            'report_type':report_type, 'report_template':template['title'], 'report_sections':template['sections'],
            'execution_mode':execution_mode, 'max_tokens':1600,
            'data_boundary':base['data_boundary']}

def stella_report_task_payload(row):
    def parsed(value, default):
        try: return json.loads(value) if isinstance(value, str) else (value or default)
        except (TypeError, ValueError): return default
    return {**row, 'scope':parsed(row.get('scope'), {}), 'source_summary':parsed(row.get('source_summary'), {}),
            'progress':int(row.get('progress') or 0)}

def stella_report_snapshot(context):
    """Persist a small display/export snapshot, separate from raw EAV evidence."""
    snapshot = {'period':(context.get('scope') or {}).get('period_label') or '', 'metrics':{}}
    for fact in context.get('facts') or []:
        if not isinstance(fact, dict): continue
        source = str(fact.get('source') or '')
        if source == '统一交付指标 EAV' and fact.get('periods'):
            latest = (fact.get('periods') or [])[-1]
            snapshot['metrics'].update({'吞吐量':latest.get('throughput'), '缺陷率':latest.get('defect_rate'),
                '完成事项':latest.get('delivery_count'), '完成故事点':latest.get('story_points')})
        elif fact.get('teams') is not None:
            snapshot['metrics']['可比较团队'] = len(fact.get('teams') or [])
        elif source == '会议治理 EAV':
            metrics = fact.get('metrics') or {}
            snapshot['metrics']['会议数量'] = metrics.get('meeting_count')
            snapshot['metrics']['行动项'] = metrics.get('action_item_count')
        elif source == '产出物证据台账':
            snapshot['metrics']['产出物'] = (fact.get('summary') or {}).get('artifact_count')
    return snapshot

def stella_run_report_task(task_id, context):
    try:
        query(f"UPDATE stella_report_tasks SET status='running',phase='fact_collection',progress=22 WHERE task_id={sql_lit(task_id)}")
        query(f"UPDATE stella_report_tasks SET phase='evidence_summary',progress=46 WHERE task_id={sql_lit(task_id)}")
        query(f"UPDATE stella_report_tasks SET phase='generation',progress=62 WHERE task_id={sql_lit(task_id)}")
        # Gemma's OpenAI-compatible endpoint responds reliably as an SSE stream.
        # Aggregate only the public final-content deltas; never persist hidden reasoning.
        result, streamed_parts, streamed_characters, next_progress = {}, [], 0, 66
        for item in analyze_stream(context):
            if item.get('event') == 'delta':
                delta = str((item.get('data') or {}).get('text') or '')
                streamed_parts.append(delta)
                streamed_characters += len(delta)
                # Progress represents received public output, never hidden reasoning.
                if streamed_characters >= 160 and next_progress < 94:
                    query(f"UPDATE stella_report_tasks SET progress={next_progress} WHERE task_id={sql_lit(task_id)}")
                    next_progress += 7
                    streamed_characters = 0
            elif item.get('event') == 'complete':
                result = item.get('data') or {}
        if not result:
            raise RuntimeError('报告任务未收到模型或规则编制结果。')
        if not result.get('analysis') and streamed_parts:
            result['analysis'] = ''.join(streamed_parts).strip()
        result['text'] = result.get('analysis') or ''
        actual_mode = 'llm' if result.get('status') == 'completed' and result.get('provider') == 'open_webui' else 'algorithm'
        completion_status = 'completed' if actual_mode == 'llm' or context.get('execution_mode') == 'algorithm' else 'completed_with_fallback'
        query(f"""UPDATE stella_report_tasks SET status={sql_lit(completion_status)},phase='completed',progress=100,
          report_content={sql_lit(result.get('text','')[:40000])},request_id={sql_lit(result.get('request_id',''))},
          source_summary={sql_lit(json.dumps({'routes':context['route_trace'],'fact_count':len(context['facts']),'requested_mode':context['execution_mode'],'actual_mode':actual_mode,'warning':result.get('warning',''),'report_snapshot':stella_report_snapshot(context)}, ensure_ascii=False))}::jsonb,
          completed_at=now() WHERE task_id={sql_lit(task_id)}""")
    except Exception as error:
        app.logger.exception('stella report task failed')
        query(f"UPDATE stella_report_tasks SET status='failed',phase='failed',error_message={sql_lit(str(error)[:500])},completed_at=now() WHERE task_id={sql_lit(task_id)}")

@app.post('/api/stella-research/tasks')
def create_stella_report_task():
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload)
        ensure_stella_memory_storage()
        context = stella_report_request(payload)
        task_id = 'stella_task_' + uuid.uuid4().hex
        query(f"""INSERT INTO stella_report_tasks (task_id,client_id,report_type,title,execution_mode,status,phase,progress,scope,source_summary)
          VALUES ({sql_lit(task_id)},{sql_lit(client_id)},{sql_lit(context['report_type'])},{sql_lit(context['report_template'])},
          {sql_lit(context['execution_mode'])},'queued','queued',5,{sql_lit(json.dumps(context['scope'], ensure_ascii=False))}::jsonb,
          {sql_lit(json.dumps({'routes':context['route_trace'],'fact_count':len(context['facts']),'report_snapshot':stella_report_snapshot(context)}, ensure_ascii=False))}::jsonb)""")
        threading.Thread(target=stella_run_report_task, args=(task_id, context), daemon=True, name=task_id[:36]).start()
        return jsonify({'task_id':task_id, 'status':'queued', 'phase':'queued', 'progress':5, 'title':context['report_template']}), 202
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.get('/api/stella-research/tasks')
def stella_report_tasks():
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        rows = query(f"SELECT * FROM stella_report_tasks WHERE client_id={sql_lit(client_id)} ORDER BY created_at DESC LIMIT 40")
        return jsonify({'tasks':[stella_report_task_payload(row) for row in rows]})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.get('/api/stella-research/tasks/<task_id>')
def stella_report_task_detail(task_id):
    try:
        client_id = stella_client_id(request.args)
        ensure_stella_memory_storage()
        if not re.fullmatch(r'stella_task_[a-f0-9]{32}', task_id): return jsonify({'error':'任务标识无效。'}), 404
        rows = query(f"SELECT * FROM stella_report_tasks WHERE task_id={sql_lit(task_id)} AND client_id={sql_lit(client_id)}")
        if not rows: return jsonify({'error':'任务不存在或不属于当前工作区。'}), 404
        return jsonify({'task':stella_report_task_payload(rows[0])})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

def stella_schedule_payload(row):
    def parsed(value, fallback):
        try: return json.loads(value) if isinstance(value, str) else (value or fallback)
        except (TypeError, ValueError, json.JSONDecodeError): return fallback
    return {**row, 'scope':parsed(row.get('scope'), {}), 'api_plan':parsed(row.get('api_plan'), {}), 'schedule_config':parsed(row.get('schedule_config'), {}),
            'rule_config':parsed(row.get('rule_config'), {}),
            'system_managed':str(row.get('system_managed')).lower() in {'true','t','1'},
            'active':str(row.get('active')).lower() in {'true','t','1'}}

RISK_RULE_METRICS = {
    'throughput_per_100_story_points': {'label':'百人天吞吐量', 'aliases':['吞吐量','throughput'], 'direction':'low'},
    'defect_rate_per_100_story_points': {'label':'百人天缺陷率', 'aliases':['缺陷率','defect rate'], 'direction':'high'},
    'delivery_completed_story_points': {'label':'完成故事点', 'aliases':['故事点','story point'], 'direction':'low'},
    'delivery_completed_count': {'label':'完成需求与技术需求数', 'aliases':['完成数量','需求数量','完成事项'], 'direction':'low'},
}

def stella_compile_risk_rule(prompt):
    """Compile a narrow, auditable rule grammar from a natural-language goal.

    A model may help the user phrase a goal, but the runtime accepts only this
    whitelist.  It prevents a task prompt from becoming arbitrary SQL/JS.
    """
    text = str(prompt or '').strip()
    normalized = text.lower()
    metric_key = next((key for key, item in RISK_RULE_METRICS.items()
                       if any(alias.lower() in normalized for alias in item['aliases'])), '')
    operator = 'lt' if re.search(r'低于|小于|不足|少于|低过|<', text) else ('gt' if re.search(r'高于|大于|超过|超出|>', text) else '')
    # Chinese characters are matched by ``\w``; only reject a preceding digit
    # or decimal separator so phrases such as “大于50的交付团队” compile.
    numbers = re.findall(r'(?<![0-9.])(-?\d+(?:\.\d+)?)\s*(?:%|个百分点)?', text)
    if not metric_key or not operator or not numbers:
        return None
    threshold = float(numbers[-1])
    if threshold < 0 or threshold > 1000000:
        return None
    dimension_type = 'team' if re.search(r'交付团队|团队', text) else ('all' if re.search(r'组织|整体|全局', text) else 'project')
    metric = RISK_RULE_METRICS[metric_key]
    return {'version':'v1', 'metric_key':metric_key, 'metric_label':metric['label'], 'operator':operator,
            'threshold':threshold, 'dimension_type':dimension_type, 'time_grain':'month',
            'interpretation':f"最新月度 · {'交付团队' if dimension_type == 'team' else ('组织' if dimension_type == 'all' else '项目集')} · {metric['label']} {'低于' if operator == 'lt' else '高于'} {threshold:g}"}

def stella_custom_risk_candidates(schedule):
    rule = schedule.get('rule_config') if isinstance(schedule.get('rule_config'), dict) else {}
    metric_key, operator = rule.get('metric_key'), rule.get('operator')
    if metric_key not in RISK_RULE_METRICS or operator not in {'lt','gt'}:
        raise ValueError('自定义风险规则缺少受支持的指标、比较方式或阈值。')
    dimension_type = rule.get('dimension_type') if rule.get('dimension_type') in {'all','team','project'} else 'project'
    threshold = float(rule.get('threshold'))
    rows = query(f"""WITH latest AS (SELECT max(period_start) AS period_start FROM metric_eav
      WHERE time_grain='month' AND dimension_type={sql_lit(dimension_type)} AND metric_key={sql_lit(metric_key)})
      SELECT metric.dimension_value,metric.metric_value,to_char(metric.period_start,'YYYY-MM') AS period
      FROM metric_eav metric CROSS JOIN latest WHERE metric.time_grain='month'
        AND metric.dimension_type={sql_lit(dimension_type)} AND metric.metric_key={sql_lit(metric_key)}
        AND metric.period_start=latest.period_start ORDER BY metric.metric_value""")
    matched = [row for row in rows if (_number(row.get('metric_value')) < threshold if operator == 'lt' else _number(row.get('metric_value')) > threshold)]
    label = RISK_RULE_METRICS[metric_key]['label']; comparator = '低于' if operator == 'lt' else '高于'
    return [{'id':f"custom:{schedule['schedule_id']}:{row['dimension_value']}", 'severity':'risk', 'source':'自定义风险规则',
             'scope':row['dimension_value'], 'dimension_type':dimension_type,
             'title':f'{label}{comparator}风险阈值',
             'facts':f"{row.get('period') or '最新月度'} {label} {_number(row.get('metric_value')):.2f}；规则阈值：{comparator} {threshold:g}。",
             'hypothesis':'该规则仅标识需要 PMO 核验的数值偏离，不能单独证明根因。',
             'next_step':'复核完成故事点、工作项状态、容量变化与相关阻塞，再决定派发或关闭。',
             'href':'/delivery-efficiency'} for row in matched]

def stella_schedule_plan(prompt, context, rule_config=None):
    """Expose a governed API composition; prompts never become executable code."""
    routes = list(dict.fromkeys(context.get('route_trace') or []))
    rule_config = rule_config or {}
    is_risk_rule = bool(rule_config.get('metric_key'))
    if is_risk_rule:
        routes = list(dict.fromkeys(routes + ['统一交付指标 EAV','风险与行动中心治理事项']))
    return {'version':'v1', 'compiler':'stella governed prompt planner', 'task_kind':'risk_rule' if is_risk_rule else 'report', 'routes':routes,
            'steps':[{'adapter':route, 'purpose':'采集受控事实'} for route in routes] +
                    [{'adapter':'governance_candidate_sync' if is_risk_rule else 'report_packager', 'purpose':'同步候选事项' if is_risk_rule else '合并事实、组织知识与报告模板'}],
            'rule_interpretation':rule_config.get('interpretation',''),
            'boundary':'仅调用 Stella 已注册的只读事实适配器；不执行模型生成的 JavaScript、SQL 或外部写操作。'}

def stella_schedule_start_at(value):
    """Validate a browser-local schedule datetime before it reaches SQL."""
    text = str(value or '').strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError('定时日期格式无效。') from error
    if moment < datetime.now():
        raise ValueError('首次执行日期需要晚于当前时间。')
    return moment.replace(second=0, microsecond=0).isoformat(sep=' ')

def stella_schedule_config(payload, fallback_cadence='weekly'):
    """Validate a small Cron-like schedule grammar without accepting code."""
    raw = payload.get('schedule_config') if isinstance(payload.get('schedule_config'), dict) else {}
    mode = str(raw.get('mode') or '').strip()
    if not mode:
        legacy = str(payload.get('cadence') or fallback_cadence)
        unit = {'minutely':'minutes','hourly':'hours','daily':'days'}.get(legacy)
        return {'mode':'interval','unit':unit,'every':1} if unit else {'mode':'weekly','days':[0],'time':'09:00'}
    if mode in {'interval','custom'}:
        unit = str(raw.get('unit') or 'hours'); every = int(raw.get('every') or 1)
        if unit not in {'minutes','hours','days'} or not 1 <= every <= 999: raise ValueError('间隔调度需要设置 1 至 999 的分钟、小时或天数。')
        return {'mode':'interval','unit':unit,'every':every}
    time_of_day = str(raw.get('time') or '09:00')
    if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time_of_day): raise ValueError('执行时间应为 HH:MM。')
    if mode == 'daily': return {'mode':'daily','time':time_of_day}
    if mode == 'weekly':
        days = sorted({int(day) for day in raw.get('days',[]) if str(day).isdigit()})
        if not days or any(day not in range(7) for day in days): raise ValueError('每周调度至少选择一个星期。')
        return {'mode':'weekly','days':days,'time':time_of_day}
    if mode == 'monthly':
        start_text = str(payload.get('start_at') or '').strip()
        try: start_day = datetime.fromisoformat(start_text).day if start_text else 1
        except ValueError: start_day = 1
        day = int(raw.get('day') or start_day)
        if not 1 <= day <= 28: raise ValueError('每月执行日期需在 1 至 28 日之间。')
        return {'mode':'monthly','day':day,'time':time_of_day}
    raise ValueError('不支持的调度模式。')

def stella_next_run(schedule_config, reference=None):
    now = reference or datetime.now(); mode = schedule_config['mode']
    if mode == 'interval': return now + timedelta(**{schedule_config['unit']:schedule_config['every']})
    hour, minute = map(int, schedule_config['time'].split(':'))
    if mode == 'daily':
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return candidate if candidate > now else candidate + timedelta(days=1)
    if mode == 'monthly':
        candidate = now.replace(day=schedule_config['day'], hour=hour, minute=minute, second=0, microsecond=0)
        if candidate > now: return candidate
        month = 1 if candidate.month == 12 else candidate.month + 1; year = candidate.year + (1 if candidate.month == 12 else 0)
        return candidate.replace(year=year, month=month)
    candidates = [now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=(day-now.weekday()) % 7) for day in schedule_config['days']]
    future = [item if item > now else item + timedelta(days=7) for item in candidates]
    return min(future)

def stella_scheduled_context(schedule):
    scope = schedule.get('scope') if isinstance(schedule.get('scope'), dict) else {}
    context = stella_research_request({'question':schedule['prompt'], 'scope':scope,
                                       'execution_mode':schedule.get('execution_mode','algorithm')})
    return {**context, 'assessment_kind':'scheduled_pmo_task', 'title':schedule['title'],
            'max_tokens':1200, 'schedule_id':schedule['schedule_id']}

def stella_run_scheduled_task(schedule_id, run_id):
    logs = []
    def log(phase, message):
        logs.append({'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'phase':phase, 'message':message})
        query(f"UPDATE stella_scheduled_task_runs SET phase={sql_lit(phase)},execution_log={sql_lit(json.dumps(logs, ensure_ascii=False))}::jsonb WHERE run_id={sql_lit(run_id)}")
    try:
        row = query(f"SELECT * FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)}")
        if not row: raise ValueError('定时任务不存在。')
        schedule = stella_schedule_payload(row[0]); log('planning','已解析提示词，并锁定受控事实适配器。')
        # Older tasks created before the Chinese threshold parser was corrected
        # may have been stored as reports.  Upgrade them just before execution
        # so “交付团队吞吐量大于 50” never falls back to organization reporting.
        if schedule.get('task_kind') == 'report':
            inferred_rule = stella_compile_risk_rule(schedule.get('prompt'))
            if inferred_rule:
                context = stella_research_request({'question':schedule['prompt'], 'scope':schedule.get('scope') or {}, 'execution_mode':schedule.get('execution_mode','algorithm')})
                plan = stella_schedule_plan(schedule['prompt'], context, inferred_rule)
                query(f"UPDATE stella_scheduled_tasks SET task_kind='risk_rule',rule_config={sql_lit(json.dumps(inferred_rule,ensure_ascii=False))}::jsonb,api_plan={sql_lit(json.dumps(plan,ensure_ascii=False))}::jsonb,updated_at=now() WHERE schedule_id={sql_lit(schedule_id)}")
                schedule = {**schedule, 'task_kind':'risk_rule', 'rule_config':inferred_rule, 'api_plan':plan}
                log('rule_upgrade','已将历史治理报告重新编译为交付团队风险规则。')
        if schedule.get('task_kind') in {'risk_scan','risk_rule'}:
            if schedule.get('task_kind') == 'risk_scan':
                with PMO_SIGNAL_CACHE_LOCK:
                    PMO_SIGNAL_CACHE.update({'created_at':0.0, 'value':None})
                log('fact_collection','已刷新研发效能、会议、运维、DevOps 与发布治理证据。')
                candidates = pmo_signal_data().get('candidates', [])
                source_label = '跨系统固定规则'
            else:
                log('fact_collection','已读取统一交付指标 EAV 的最新月度受控事实。')
                candidates = stella_custom_risk_candidates(schedule)
                source_label = (schedule.get('rule_config') or {}).get('interpretation') or '自定义阈值规则'
            log('candidate_sync',f"规则命中 {len(candidates)} 条候选事项，正在保留既有治理生命周期并同步。")
            sync_governance_candidates(candidates)
            report = f"{schedule['title']}\n\n规则：{source_label}\n本次命中：{len(candidates)} 条候选事项。\n\n已同步至风险与行动中心；既有事项的派发、接受、处理中、待验证和关闭状态均保持不被扫描覆盖。\n查看与处置：/risk-actions"
            log('completed','候选事项已同步至风险与行动中心，保留本次执行审计记录。')
            query(f"UPDATE stella_scheduled_task_runs SET status='completed',phase='completed',report_content={sql_lit(report)},execution_log={sql_lit(json.dumps(logs, ensure_ascii=False))}::jsonb,completed_at=now() WHERE run_id={sql_lit(run_id)}")
            return
        context = stella_scheduled_context(schedule); log('fact_collection',f"已组合 {len(context.get('route_trace') or [])} 个受控 API 适配器。")
        parts, result = [], {}
        log('generation','正在生成本次执行报告。')
        for item in analyze_stream(context):
            if item.get('event') == 'delta': parts.append(str((item.get('data') or {}).get('text') or ''))
            elif item.get('event') == 'complete': result = item.get('data') or {}
        report = str(result.get('analysis') or result.get('text') or ''.join(parts)).strip()
        if not report: raise RuntimeError('未返回可保存的报告内容。')
        log('completed','报告已生成并保留执行日志。')
        query(f"UPDATE stella_scheduled_task_runs SET status='completed',phase='completed',report_content={sql_lit(report[:40000])},execution_log={sql_lit(json.dumps(logs, ensure_ascii=False))}::jsonb,completed_at=now() WHERE run_id={sql_lit(run_id)}")
    except Exception as error:
        logs.append({'at':time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'phase':'failed', 'message':str(error)[:500]})
        app.logger.exception('scheduled Stella task failed')
        query(f"UPDATE stella_scheduled_task_runs SET status='failed',phase='failed',error_message={sql_lit(str(error)[:500])},execution_log={sql_lit(json.dumps(logs, ensure_ascii=False))}::jsonb,completed_at=now() WHERE run_id={sql_lit(run_id)}")

def start_stella_scheduled_run(schedule_id):
    run_id = 'stella_run_' + uuid.uuid4().hex
    query(f"INSERT INTO stella_scheduled_task_runs (run_id,schedule_id,status,phase) VALUES ({sql_lit(run_id)},{sql_lit(schedule_id)},'running','queued')")
    threading.Thread(target=stella_run_scheduled_task, args=(schedule_id,run_id), daemon=True, name=run_id[:36]).start()
    return run_id

@app.get('/api/stella-schedules')
def stella_schedules():
    try:
        client_id = stella_client_id(request.args); ensure_stella_memory_storage()
        rows = query(f"""SELECT schedule.*, latest.run_id,latest.status AS last_status,latest.started_at AS last_started_at
          FROM stella_scheduled_tasks schedule LEFT JOIN LATERAL (SELECT run_id,status,started_at FROM stella_scheduled_task_runs run
          WHERE run.schedule_id=schedule.schedule_id ORDER BY started_at DESC LIMIT 1) latest ON true
          WHERE schedule.client_id IN ({sql_lit(client_id)},{sql_lit(STELLA_SYSTEM_CLIENT_ID)})
          ORDER BY schedule.system_managed DESC,schedule.active DESC,schedule.next_run_at""")
        return jsonify({'schedules':[stella_schedule_payload(row) for row in rows], 'cadences':[{**{'value':key}, **value} for key,value in STELLA_SCHEDULE_CADENCES.items()]})
    except (ValueError, subprocess.CalledProcessError) as error: return jsonify({'error':str(error)[:240]}), 400

@app.post('/api/stella-research/schedules')
@app.post('/api/stella-schedules')
def create_stella_schedule():
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload); ensure_stella_memory_storage()
        prompt = str(payload.get('prompt') or '').strip(); title = str(payload.get('title') or '').strip()
        cadence = str(payload.get('cadence') or 'weekly'); mode = str(payload.get('execution_mode') or 'algorithm')
        if len(prompt) < 8 or len(prompt) > 1200: raise ValueError('请填写 8 至 1200 字的任务提示词。')
        if not title: title = stella_question_title(prompt)[:72]
        if cadence not in {*STELLA_SCHEDULE_CADENCES, 'custom'} or mode not in {'algorithm','llm'}: raise ValueError('定时频率或编制方式无效。')
        scope = payload.get('scope') if isinstance(payload.get('scope'), dict) else {}
        start_at = stella_schedule_start_at(payload.get('start_at'))
        schedule_config = stella_schedule_config(payload, cadence)
        if cadence == 'custom': cadence = 'minutely'
        context = stella_research_request({'question':prompt,'scope':scope,'execution_mode':mode})
        rule_config = stella_compile_risk_rule(prompt)
        schedule_id = 'stella_schedule_' + uuid.uuid4().hex; plan = stella_schedule_plan(prompt, context, rule_config)
        task_kind = 'risk_rule' if rule_config else 'report'
        query(f"""INSERT INTO stella_scheduled_tasks (schedule_id,client_id,title,prompt,execution_mode,cadence,scope,api_plan,task_kind,rule_config,schedule_config,next_run_at)
          VALUES ({sql_lit(schedule_id)},{sql_lit(client_id)},{sql_lit(title)},{sql_lit(prompt)},{sql_lit(mode)},{sql_lit(cadence)},
          {sql_lit(json.dumps(scope,ensure_ascii=False))}::jsonb,{sql_lit(json.dumps(plan,ensure_ascii=False))}::jsonb,{sql_lit(task_kind)},
          {sql_lit(json.dumps(rule_config or {},ensure_ascii=False))}::jsonb,{sql_lit(json.dumps(schedule_config,ensure_ascii=False))}::jsonb,{sql_lit(start_at) + '::timestamptz' if start_at else sql_lit(stella_next_run(schedule_config).isoformat(sep=' ')) + '::timestamptz'})""")
        message = '风险规则定时任务已创建；命中结果会同步到风险与行动中心。' if rule_config else '定时任务已创建；可在任务中心查看下一次执行与历史报告。'
        return jsonify({'schedule_id':schedule_id,'title':title,'task_kind':task_kind,'rule_config':rule_config or {},'plan':plan,'message':message}), 201
    except (ValueError, subprocess.CalledProcessError) as error: return jsonify({'error':str(error)[:240]}), 400

@app.put('/api/stella-schedules/<schedule_id>')
def update_stella_schedule(schedule_id):
    payload = request.get_json(silent=True) or {}
    try:
        client_id=stella_client_id(payload); ensure_stella_memory_storage()
        row=query(f"SELECT * FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id IN ({sql_lit(client_id)},{sql_lit(STELLA_SYSTEM_CLIENT_ID)})")
        if not row: return jsonify({'error':'定时任务不存在或不属于当前工作区。'}),404
        schedule=stella_schedule_payload(row[0]); prompt=str(payload.get('prompt',schedule['prompt'])).strip(); cadence=str(payload.get('cadence',schedule['cadence'])); mode=str(payload.get('execution_mode',schedule['execution_mode']))
        start_at = stella_schedule_start_at(payload.get('start_at')); schedule_config = stella_schedule_config(payload, cadence)
        if cadence == 'custom': cadence = 'minutely'
        if schedule.get('system_managed'):
            if cadence not in STELLA_SCHEDULE_CADENCES or mode not in {'algorithm','llm'}: raise ValueError('定时频率或编制方式无效。')
            if len(prompt) < 8 or len(prompt) > 1200: raise ValueError('治理提示词需要为 8 至 1200 个字符。')
            next_run = sql_lit(start_at) + '::timestamptz' if start_at else sql_lit(stella_next_run(schedule_config).isoformat(sep=' ')) + '::timestamptz'
            query(f"UPDATE stella_scheduled_tasks SET title={sql_lit(str(payload.get('title') or schedule['title'])[:120])},prompt={sql_lit(prompt)},cadence={sql_lit(cadence)},execution_mode={sql_lit(mode)},schedule_config={sql_lit(json.dumps(schedule_config,ensure_ascii=False))}::jsonb,active=true,next_run_at={next_run},updated_at=now() WHERE schedule_id={sql_lit(schedule_id)}")
            return jsonify({'message':'系统风险扫描的提示词、频率、首次执行时间和编制方式已更新；受控执行脚本与治理闭环保持可审计。','plan':schedule['api_plan']})
        if len(prompt)<8 or cadence not in STELLA_SCHEDULE_CADENCES or mode not in {'algorithm','llm'}: raise ValueError('提示词、定时频率或编制方式无效。')
        context=stella_research_request({'question':prompt,'scope':schedule['scope'],'execution_mode':mode}); rule_config=stella_compile_risk_rule(prompt); plan=stella_schedule_plan(prompt,context,rule_config)
        task_kind='risk_rule' if rule_config else 'report'
        next_run = sql_lit(start_at) + '::timestamptz' if start_at else sql_lit(stella_next_run(schedule_config).isoformat(sep=' ')) + '::timestamptz'
        query(f"UPDATE stella_scheduled_tasks SET title={sql_lit(str(payload.get('title') or schedule['title'])[:120])},prompt={sql_lit(prompt)},execution_mode={sql_lit(mode)},cadence={sql_lit(cadence)},schedule_config={sql_lit(json.dumps(schedule_config,ensure_ascii=False))}::jsonb,active={sql_lit(bool(payload.get('active',schedule['active'])))},api_plan={sql_lit(json.dumps(plan,ensure_ascii=False))}::jsonb,task_kind={sql_lit(task_kind)},rule_config={sql_lit(json.dumps(rule_config or {},ensure_ascii=False))}::jsonb,next_run_at={next_run},updated_at=now() WHERE schedule_id={sql_lit(schedule_id)}")
        return jsonify({'message':'定时任务已更新。','plan':plan})
    except (ValueError, subprocess.CalledProcessError) as error: return jsonify({'error':str(error)[:240]}),400

@app.patch('/api/stella-schedules/<schedule_id>/activation')
def set_stella_schedule_activation(schedule_id):
    """Suspend or resume a user task without recompiling its governed plan."""
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload); ensure_stella_memory_storage()
        rows = query(f"SELECT * FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id={sql_lit(client_id)}")
        if not rows: return jsonify({'error':'定时任务不存在或不属于当前工作区。'}), 404
        schedule = stella_schedule_payload(rows[0])
        if schedule.get('system_managed'):
            return jsonify({'error':'系统默认风险扫描不可挂起；可在“配置计划”中调整其提示词与频率。'}), 403
        active = payload.get('active')
        if not isinstance(active, bool): raise ValueError('请明确指定任务是启用还是挂起。')
        if active:
            config = schedule.get('schedule_config') or stella_schedule_config({}, schedule['cadence'])
            next_run = sql_lit(stella_next_run(config).isoformat(sep=' ')) + '::timestamptz'
            query(f"UPDATE stella_scheduled_tasks SET active=true,next_run_at={next_run},updated_at=now() WHERE schedule_id={sql_lit(schedule_id)}")
            return jsonify({'active':True, 'message':'定时任务已恢复；下次执行时间已按原计划重新计算。'})
        query(f"UPDATE stella_scheduled_tasks SET active=false,updated_at=now() WHERE schedule_id={sql_lit(schedule_id)}")
        return jsonify({'active':False, 'message':'定时任务已挂起；提示词、规则、配置与历史报告均已保留。'})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.delete('/api/stella-schedules/<schedule_id>')
def delete_stella_schedule(schedule_id):
    """Delete only a user-owned execution definition and its cascaded run history."""
    payload = request.get_json(silent=True) or {}
    try:
        client_id = stella_client_id(payload); ensure_stella_memory_storage()
        rows = query(f"SELECT * FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id={sql_lit(client_id)}")
        if not rows: return jsonify({'error':'定时任务不存在或不属于当前工作区。'}), 404
        schedule = stella_schedule_payload(rows[0])
        if schedule.get('system_managed'):
            return jsonify({'error':'系统默认风险扫描不可删除。'}), 403
        running = query(f"SELECT 1 FROM stella_scheduled_task_runs WHERE schedule_id={sql_lit(schedule_id)} AND status='running' LIMIT 1")
        if running: return jsonify({'error':'任务正在执行，完成后再删除。'}), 409
        query(f"DELETE FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id={sql_lit(client_id)}")
        return jsonify({'schedule_id':schedule_id, 'message':'定时任务及其执行记录已删除。'})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

@app.post('/api/stella-schedules/<schedule_id>/run')
def run_stella_schedule(schedule_id):
    payload=request.get_json(silent=True) or {}
    try:
        client_id=stella_client_id(payload); ensure_stella_memory_storage()
        rows=query(f"SELECT schedule_id FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id IN ({sql_lit(client_id)},{sql_lit(STELLA_SYSTEM_CLIENT_ID)})")
        if not rows: return jsonify({'error':'定时任务不存在或不属于当前工作区。'}),404
        return jsonify({'run_id':start_stella_scheduled_run(schedule_id),'status':'running'}),202
    except (ValueError, subprocess.CalledProcessError) as error: return jsonify({'error':str(error)[:240]}),400

@app.get('/api/stella-schedules/<schedule_id>/runs')
def stella_schedule_runs(schedule_id):
    try:
        client_id=stella_client_id(request.args); ensure_stella_memory_storage()
        owns=query(f"SELECT 1 FROM stella_scheduled_tasks WHERE schedule_id={sql_lit(schedule_id)} AND client_id IN ({sql_lit(client_id)},{sql_lit(STELLA_SYSTEM_CLIENT_ID)})")
        if not owns: return jsonify({'error':'定时任务不存在或不属于当前工作区。'}),404
        rows=query(f"SELECT * FROM stella_scheduled_task_runs WHERE schedule_id={sql_lit(schedule_id)} ORDER BY started_at DESC LIMIT 30")
        for row in rows:
            try: row['execution_log']=json.loads(row.get('execution_log') or '[]')
            except (TypeError,ValueError): row['execution_log']=[]
        return jsonify({'runs':rows})
    except (ValueError, subprocess.CalledProcessError) as error: return jsonify({'error':str(error)[:240]}),400

def stella_schedule_dispatcher():
    """Small in-process scheduler for the local Flask deployment.
    The DB remains the source of truth; a restart only delays a due run until
    the next polling cycle and never loses its task definition or reports.
    """
    while True:
        try:
            with STELLA_SCHEDULER_LOCK:
                ensure_stella_memory_storage()
                due=query("SELECT schedule_id,cadence,schedule_config FROM stella_scheduled_tasks WHERE active=true AND next_run_at<=now() ORDER BY next_run_at LIMIT 6")
                for item in due:
                    cadence=item.get('cadence')
                    config=STELLA_SCHEDULE_CADENCES.get(cadence)
                    if not config: continue
                    try: schedule_config=json.loads(item.get('schedule_config') or '{}')
                    except (TypeError, ValueError): schedule_config={}
                    next_run = stella_next_run(schedule_config or stella_schedule_config({}, cadence)).isoformat(sep=' ')
                    query(f"UPDATE stella_scheduled_tasks SET last_run_at=now(),next_run_at={sql_lit(next_run)}::timestamptz,updated_at=now() WHERE schedule_id={sql_lit(item['schedule_id'])}")
                    start_stella_scheduled_run(item['schedule_id'])
        except Exception:
            app.logger.exception('scheduled task dispatcher cycle failed')
        time.sleep(30)

def start_stella_schedule_dispatcher():
    thread=threading.Thread(target=stella_schedule_dispatcher, daemon=True, name='stella-schedule-dispatcher')
    thread.start()

@app.post('/api/stella-research/query/stream')
def stella_research_query_stream():
    payload = request.get_json(silent=True) or {}
    conversation_id = str(payload.get('conversation_id') or '').strip()
    client_id = ''
    try:
        if conversation_id:
            client_id = stella_client_id(payload)
            ensure_stella_memory_storage()
            if not stella_owned_conversation(conversation_id, client_id):
                return jsonify({'error':'会话不存在或不属于当前工作区。'}), 404
            payload = {**payload, 'history':stella_conversation_history(conversation_id)}
        context = stella_research_request(payload)
        if conversation_id:
            stella_store_message(conversation_id, 'user', context['question'])
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400

    def event_stream():
        # This is an auditable progress trace, not a model chain-of-thought.
        completed = None
        yield f"event: routed\ndata: {json.dumps({'routes':context['intent_routes'], 'labels':context['route_trace'], 'scope':context['scope'], 'rejected':context['scope'].get('rejected', {})}, ensure_ascii=False)}\n\n"
        yield f"event: progress\ndata: {json.dumps({'phase':'fact_collection', 'status':'completed', 'message':'已完成受控事实采集与范围校验。'}, ensure_ascii=False)}\n\n"
        yield f"event: progress\ndata: {json.dumps({'phase':'benchmark', 'status':'active', 'message':'正在建立可用周期与同范围基准。'}, ensure_ascii=False)}\n\n"
        for item in analyze_stream(context):
            data = item['data']
            if item['event'] == 'meta':
                yield f"event: progress\ndata: {json.dumps({'phase':'benchmark', 'status':'completed', 'message':'已完成范围基准整理。'}, ensure_ascii=False)}\n\n"
                yield f"event: progress\ndata: {json.dumps({'phase':'model_synthesis', 'status':'active', 'message':'正在基于受控事实生成解读。'}, ensure_ascii=False)}\n\n"
            if item['event'] == 'complete':
                data = {**data, 'facts':context['facts'], 'routes':context['intent_routes'], 'labels':context['route_trace'], 'scope':context['scope']}
                completed = data
                yield f"event: progress\ndata: {json.dumps({'phase':'model_synthesis', 'status':'completed', 'message':'已完成事实综合与边界校验。'}, ensure_ascii=False)}\n\n"
            yield f"event: {item['event']}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        if conversation_id and completed and completed.get('analysis'):
            try:
                stella_store_message(conversation_id, 'assistant', completed['analysis'], {
                    'request_id':completed.get('request_id', ''), 'status':completed.get('status', ''),
                    'labels':context['route_trace'], 'scope':context['scope'], 'facts':context['facts'],
                })
            except Exception:
                app.logger.exception('stella conversation response persistence failed')

    return Response(stream_with_context(event_stream()), mimetype='text/event-stream', headers={'Cache-Control':'no-cache', 'X-Accel-Buffering':'no'})

@app.post('/api/stella-research/save')
def stella_research_save():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get('question') or '').strip()
    answer = str(payload.get('analysis') or '').strip()
    if not question or not answer:
        return jsonify({'error':'需要问题和已完成的分析，才能加入知识源。'}), 400
    if len(answer) > 12000:
        return jsonify({'error':'分析内容超出知识存档上限。'}), 400
    try:
        context = stella_research_request({**payload, 'question':question, 'history':[]})
    except (ValueError, subprocess.CalledProcessError) as error:
        return jsonify({'error':str(error)[:240]}), 400
    request_id = str(payload.get('request_id') or '')[:120]
    content = '\n'.join([
        f"研究问题：{question}", f"事实路由：{'、'.join(context['route_trace'])}",
        f"数据范围：{json.dumps(context['scope'], ensure_ascii=False)}", f"事实依据：{json.dumps(context['facts'], ensure_ascii=False)}",
        f"智能解读：{answer}", f"数据边界：{context['data_boundary']}",
    ])
    document = make_document('stella_research', '星图智研 · ' + stella_question_title(question), content,
        {'category':'星图智研分析', 'intent_routes':context['intent_routes'], 'scope':context['scope'], 'request_id':request_id,
         'model':model_settings().get('model',''), 'saved_by':'user_confirmation'},
        'stella_research:' + (request_id or uuid.uuid4().hex), stable=True)
    save_knowledge_documents([document])
    return jsonify({'status':'saved', 'knowledge_id':document['knowledge_id'], 'message':'分析已作为可检索知识加入知识源。'})

@app.get("/api/sa-rankings")
def sa_ranking_data():
    grain = request.args.get("grain", "quarter")
    grain = grain if grain in {"year", "quarter", "month", "week"} else "quarter"
    periods = query(f"SELECT DISTINCT period_start, period_label FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} ORDER BY period_start")
    period = request.args.get("period", periods[-1]["period_start"] if periods else "")
    if period not in {row["period_start"] for row in periods}: period = periods[-1]["period_start"] if periods else ""
    rows = query(f"""SELECT entity_type, entity_name,
      max(metric_value) FILTER (WHERE metric_key='efficiency_rank') AS rank,
      max(metric_value) FILTER (WHERE metric_key='efficiency_score') AS score,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
      GROUP BY entity_type,entity_name ORDER BY entity_type, rank, entity_name""") if period else []
    interval = {'week': "1 week", 'month': "1 month", 'quarter': "3 months", 'year': "1 year"}[grain]
    observations = query(f"""WITH ranked_teams AS (
        SELECT entity_name AS delivery_team FROM sa_metric_eav
        WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND entity_type='team'
      ), team_observations AS (
        SELECT ranked_teams.delivery_team,
          max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
          max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi_observation
        FROM ranked_teams LEFT JOIN meeting_metric_eav meeting
          ON meeting.time_grain={sql_lit(grain)} AND meeting.period_start={sql_lit(period)}
          AND meeting.dimension_type='team' AND meeting.dimension_value=ranked_teams.delivery_team
        GROUP BY 1
      ), assignments AS (
        SELECT DISTINCT assignment.sa_name, assignment.delivery_team
        FROM sa_team_assignments assignment JOIN ranked_teams ON ranked_teams.delivery_team=assignment.delivery_team
        WHERE assignment.quarter_start < ({sql_lit(period)}::date + interval '{interval}')::date
          AND assignment.quarter_end >= {sql_lit(period)}::date
      ) SELECT assignments.sa_name AS architect, assignments.delivery_team,
          count(*) OVER (PARTITION BY assignments.sa_name) AS team_count,
          coalesce(team_observations.meeting_count, 0) AS meeting_count,
          team_observations.cmmi_observation
        FROM assignments LEFT JOIN team_observations ON team_observations.delivery_team=assignments.delivery_team""") if period else []
    by_architect = {}
    by_team = {}
    portfolio_teams = {}
    seen_assignments = set()
    team_metrics = {row['entity_name']: row for row in rows if row['entity_type'] == 'team'}
    for item in observations:
        architect = item.get('architect')
        team = item.get('delivery_team')
        assignment_key = (architect, team)
        if architect and team and assignment_key in seen_assignments:
            continue
        if architect and team:
            seen_assignments.add(assignment_key)
        if architect:
            summary = by_architect.setdefault(architect, {'team_count': 0, 'meeting_count': 0, 'cmmi_values': []})
            summary['team_count'] = max(summary['team_count'], int(item.get('team_count') or 0))
            summary['meeting_count'] += float(item.get('meeting_count') or 0)
            try:
                cmmi_observation = float(item.get('cmmi_observation'))
            except (TypeError, ValueError):
                cmmi_observation = None
            if cmmi_observation is not None:
                summary['cmmi_values'].append(cmmi_observation)
        if team and architect and team not in by_team: by_team[team] = architect
        if team and architect:
            metrics = team_metrics.get(team, {})
            portfolio_teams.setdefault(architect, []).append({
                'entity_name': team, 'rank': metrics.get('rank'), 'score': metrics.get('score'),
                'throughput': metrics.get('throughput'), 'defects': metrics.get('defects'),
                'meeting_count': item.get('meeting_count'), 'cmmi_quantitative_score': item.get('cmmi_observation'),
            })
    for row in rows:
        if row['entity_type'] == 'architect':
            summary = by_architect.get(row['entity_name'], {})
            row['team_count'] = summary.get('team_count', 0)
            row['meeting_count'] = round(summary.get('meeting_count', 0), 2)
            values = summary.get('cmmi_values', [])
            row['cmmi_quantitative_score'] = round(sum(values) / len(values), 2) if values else None
        else:
            row['architect'] = by_team.get(row['entity_name'], '未映射 SA')
            row['meeting_count'] = next((item.get('meeting_count') for item in observations if item.get('delivery_team') == row['entity_name']), None)
            row['cmmi_quantitative_score'] = next((item.get('cmmi_observation') for item in observations if item.get('delivery_team') == row['entity_name']), None)
    response = jsonify({"grain":grain,"period":period,"periods":periods,"rows":rows,"portfolios":portfolio_teams})
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    return response

@app.get('/api/meetings')
def meeting_data():
    grain = request.args.get('grain', 'month')
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    dimension = request.args.get('dimension', 'team')
    dimension = dimension if dimension in {'team', 'project', 'organization'} else 'team'
    entity_dimension = 'team' if dimension == 'organization' else dimension
    periods = query(f"SELECT DISTINCT period_start, period_label FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start")
    period = request.args.get('period', periods[-1]['period_start'] if periods else '')
    valid_periods = {row['period_start'] for row in periods}
    period = period if period in valid_periods else (periods[-1]['period_start'] if periods else '')
    trend = query(f"""SELECT period_start, period_label,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all'
      GROUP BY 1,2 ORDER BY period_start""")
    if not period:
        return jsonify({'grain':grain,'dimension':dimension,'period':'','periods':[],'trend':[],'summary':{},'entities':[],'types':[]})
    summary = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='all'""")[0]
    entities = query(f"""SELECT dimension_value AS name,
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(entity_dimension)}
      GROUP BY dimension_value ORDER BY quality DESC, meeting_count DESC, dimension_value""")
    date_trunc = {'month':'month','quarter':'quarter','year':'year'}[grain]
    types = query(f"""SELECT meeting_type, count(*) AS meeting_count, round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE date_trunc({sql_lit(date_trunc)}, occurred_at)::date={sql_lit(period)}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    return jsonify({'grain':grain,'dimension':dimension,'period':period,'periods':periods,'trend':trend,'summary':summary,'entities':entities,'types':types,
                    'simulation':False,'data_source':'meeting_records 与 meeting_metric_eav（已导入会议 CMMI 评估台账）'})

def cmmi_target_gap_map(process_domains, target_level, summary, evidence, efficiency, meeting_types):
    """Map available, auditable evidence to the organization-selected target requirements.

    This is deliberately a gap map rather than an inferred appraisal result: a missing
    record stays missing even when proxy operational metrics look favorable.
    """
    meeting_count = int(summary.get('meeting_count') or 0)
    action_count = int(summary.get('action_item_count') or 0)
    has_communication = bool(evidence.get('communication_evidence_available')) or meeting_count > 0
    has_deliverables = bool(evidence.get('deliverable_evidence_available'))
    reviewed = int((evidence.get('deliverables') or {}).get('reviewed_artifacts') or 0) > 0
    has_efficiency = bool(efficiency)
    has_quality = summary.get('average_quality_score') is not None
    has_risk = summary.get('average_risk_score') is not None
    closed_actions = int((evidence.get('communication') or {}).get('closed_actions') or 0) > 0
    technical = any(item.get('meeting_type') == '技术架构会议' and int(item.get('meeting_count') or 0) > 0 for item in meeting_types)
    specific = {
        'GOV': ('治理决策与责任记录', action_count > 0), 'MPA': ('版本、评审与可追溯性产出物', has_deliverables and reviewed),
        'PCM': ('过程改进或部署行动记录', action_count > 0), 'MPM': ('效能度量与趋势基线', has_efficiency),
        'PQA': ('质量评价或合规检查记录', has_quality), 'MRO': ('风险识别与处置记录', has_risk and action_count > 0),
        'TS': ('技术方案或架构评审记录', technical), 'VV': ('验证结果或闭环记录', closed_actions),
        'PLAN': ('计划、承诺或跟踪行动记录', action_count > 0), 'RDM': ('需求沟通、变更或追溯记录', has_communication),
    }
    results = []
    for domain in process_domains:
        label, specific_met = specific.get(domain['code'], ('该过程域的实施证据', False))
        requirements = [
            {'tier': 3, 'label': '已定义并执行的过程活动记录', 'met': meeting_count > 0},
            {'tier': 3, 'label': label, 'met': specific_met},
            {'tier': 3, 'label': '责任、沟通或评审证据链', 'met': has_communication or (domain['code'] == 'MPA' and has_deliverables)},
        ]
        if target_level >= 4:
            requirements += [
                {'tier': 4, 'label': '量化度量基线或目标记录', 'met': has_efficiency},
                {'tier': 4, 'label': '定量偏差分析与管理行动', 'met': has_efficiency and action_count > 0},
            ]
        if target_level >= 5:
            requirements += [
                {'tier': 5, 'label': '根因分析与预防措施记录', 'met': False},
                {'tier': 5, 'label': '改进部署效果或验证证据', 'met': closed_actions},
            ]
        covered = sum(1 for requirement in requirements if requirement['met'])
        results.append({**domain, 'target_level': target_level, 'requirements': requirements,
                        'required_count': len(requirements), 'covered_count': covered,
                        'coverage_percent': round(100 * covered / len(requirements)) if requirements else 0,
                        'gaps': [requirement['label'] for requirement in requirements if not requirement['met']]})
    return results

def normalize_cmmi_projects(values):
    if isinstance(values, str): values = values.split(',')
    values = values or []
    return sorted({str(value).strip() for value in values if str(value).strip()})[:80]

def cmmi_project_scope(values):
    return json.dumps(normalize_cmmi_projects(values), ensure_ascii=False)

def meeting_cmmi_context(grain, dimension, period, projects=None):
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    dimension = dimension if dimension in {'team', 'project', 'organization'} else 'team'
    projects = normalize_cmmi_projects(projects)
    project_values = ','.join(sql_lit(project) for project in projects)
    record_project_clause = f" AND project IN ({project_values})" if projects else ''
    entity_dimension = 'team' if dimension == 'organization' else dimension
    summary_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS average_quality_score,
      max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS average_cmmi_score,
      max(metric_value) FILTER (WHERE metric_key='avg_risk_score') AS average_risk_score,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='all'""")
    summary = summary_rows[0] if summary_rows else {}
    if projects:
        summary_rows = query(f"""SELECT count(*) AS meeting_count,
          round(sum(duration_minutes)::numeric/60,2) AS meeting_hours,
          round(avg(quality_score),2) AS average_quality_score,
          round(avg(cmmi_score),2) AS average_cmmi_score,
          round(avg(risk_score),2) AS average_risk_score,
          sum(action_item_count) AS action_item_count,
          round(100 * avg(CASE WHEN quality_score >= 3 THEN 1 ELSE 0 END),2) AS compliance_rate
          FROM meeting_records WHERE date_trunc({sql_lit({'month':'month','quarter':'quarter','year':'year'}[grain])}, occurred_at)::date={sql_lit(period)}{record_project_clause}""")
        summary = summary_rows[0] if summary_rows else {}
    is_organization = dimension == 'organization'
    if is_organization and projects:
        entities = query(f"""SELECT delivery_team AS name, count(*) AS meeting_count,
          round(avg(quality_score),2) AS quality, round(avg(cmmi_score),2) AS cmmi,
          round(100 * avg(CASE WHEN quality_score >= 3 THEN 1 ELSE 0 END),2) AS compliance_rate
          FROM meeting_records WHERE date_trunc({sql_lit({'month':'month','quarter':'quarter','year':'year'}[grain])}, occurred_at)::date={sql_lit(period)}{record_project_clause}
          GROUP BY delivery_team ORDER BY meeting_count DESC, delivery_team""")
    elif is_organization:
        entities = query(f"""WITH delivery_teams AS (
            SELECT dimension_value AS name
            FROM metric_eav
            WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
              AND dimension_type='team' AND dimension_value <> '未分配交付团队'
            GROUP BY dimension_value
            HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'), 0) > 0
          ), meeting_observations AS (
            SELECT dimension_value AS name,
              max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
              max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
              max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
              max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
            FROM meeting_metric_eav
            WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type='team'
            GROUP BY dimension_value
          ) SELECT delivery_teams.name, coalesce(meeting_observations.meeting_count, 0) AS meeting_count,
              meeting_observations.quality, meeting_observations.cmmi, meeting_observations.compliance_rate
            FROM delivery_teams LEFT JOIN meeting_observations ON meeting_observations.name=delivery_teams.name
            ORDER BY meeting_observations.meeting_count DESC NULLS LAST, delivery_teams.name""")
    else:
        entities = query(f"""SELECT dimension_value AS name,
          max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
          max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS quality,
          max(metric_value) FILTER (WHERE metric_key='avg_cmmi_score') AS cmmi,
          max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
          FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(entity_dimension)}
          GROUP BY dimension_value ORDER BY quality DESC, dimension_value""")
    types = query(f"""SELECT meeting_type, count(*) AS meeting_count, round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE date_trunc({sql_lit({'month':'month','quarter':'quarter','year':'year'}[grain])}, occurred_at)::date={sql_lit(period)}{record_project_clause}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    date_part = {'month':'month','quarter':'quarter','year':'year'}[grain]
    scope = f"date_trunc({sql_lit(date_part)}, evidence_date)::date={sql_lit(period)}"
    evidence_project_clause = f" AND project IN ({project_values})" if projects else ''
    communication_summary = query(f"""SELECT count(*) AS evidence_count,
        count(DISTINCT nullif(delivery_team,'')) AS team_coverage,
        count(DISTINCT nullif(project,'')) AS project_coverage,
        count(DISTINCT nullif(architect,'')) AS architect_coverage,
        count(*) FILTER (WHERE action_status IN ('已完成','完成','Closed','Done')) AS closed_actions
      FROM cmmi_communication_evidence WHERE {scope}{evidence_project_clause}""")[0]
    deliverable_summary = query(f"""SELECT count(*) AS evidence_count,
        count(*) FILTER (WHERE source_date_known=false) AS current_real_baseline_count,
        count(*) FILTER (WHERE source_date_known=true) AS dated_evidence_count,
        count(DISTINCT nullif(delivery_team,'')) AS team_coverage,
        count(DISTINCT nullif(project,'')) AS project_coverage,
        count(DISTINCT nullif(architect,'')) AS architect_coverage,
        round(avg(completeness_score),2) AS average_completeness_score,
        round(avg(traceability_score),2) AS average_traceability_score,
        count(*) FILTER (WHERE review_status IN ('已评审','通过','Approved','Done')) AS reviewed_artifacts
      FROM cmmi_deliverable_evidence WHERE ({'(' + scope + ')' if projects else 'source_date_known=false OR ' + scope}){evidence_project_clause}""")[0]
    team_evidence = query(f"""WITH evidence AS (
        SELECT delivery_team AS entity_name, 'communication' AS source FROM cmmi_communication_evidence WHERE {scope}{evidence_project_clause}
        UNION ALL SELECT delivery_team, 'deliverable' FROM cmmi_deliverable_evidence WHERE source_date_known=true AND {scope}{evidence_project_clause}
      ) SELECT entity_name, count(*) AS evidence_count,
        count(*) FILTER (WHERE source='communication') AS communication_count,
        count(*) FILTER (WHERE source='deliverable') AS deliverable_count
      FROM evidence WHERE coalesce(entity_name,'')<>'' GROUP BY entity_name ORDER BY evidence_count DESC, entity_name LIMIT 12""")
    architect_evidence = query(f"""WITH evidence AS (
        SELECT architect AS entity_name, 'communication' AS source FROM cmmi_communication_evidence WHERE {scope}{evidence_project_clause}
        UNION ALL SELECT architect, 'deliverable' FROM cmmi_deliverable_evidence WHERE source_date_known=true AND {scope}{evidence_project_clause}
      ) SELECT entity_name, count(*) AS evidence_count,
        count(*) FILTER (WHERE source='communication') AS communication_count,
        count(*) FILTER (WHERE source='deliverable') AS deliverable_count
      FROM evidence WHERE coalesce(entity_name,'')<>'' GROUP BY entity_name ORDER BY evidence_count DESC, entity_name LIMIT 12""")
    efficiency_scope = f"dimension_type='project' AND dimension_value IN ({project_values})" if projects else "dimension_type IN ('all','team','project')"
    efficiency = query(f"""SELECT dimension_type, dimension_value AS entity_name,
        max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
        max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate
      FROM metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND {efficiency_scope}
      GROUP BY dimension_type, dimension_value ORDER BY dimension_type, entity_name LIMIT 80""")
    architect_efficiency = [] if projects else query(f"""SELECT entity_name,
        max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
        max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate,
        max(metric_value) FILTER (WHERE metric_key='efficiency_rank') AS efficiency_rank
      FROM sa_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND entity_type='architect'
      GROUP BY entity_name ORDER BY efficiency_rank NULLS LAST, entity_name LIMIT 30""")
    evidence = {
        'communication_evidence_available': int(communication_summary.get('evidence_count') or 0) > 0,
        'deliverable_evidence_available': int(deliverable_summary.get('evidence_count') or 0) > 0,
        'communication': communication_summary,
        'deliverables': deliverable_summary,
        'team_coverage': team_evidence,
        'architect_coverage': architect_evidence,
    }
    communication_management_available = int(summary.get('meeting_count') or 0) > 0 or evidence['communication_evidence_available']
    process_domains = ([
        {'code':'GOV', 'name':'治理', 'scope':'组织治理决策、责任与监督'},
        {'code':'MPA', 'name':'过程资产管理', 'scope':'组织级产出物、版本、评审与可追溯性'},
        {'code':'PCM', 'name':'过程管理', 'scope':'过程定义、部署与持续改进'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能度量、趋势和管理决策'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'客观评价、合规和问题闭环'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、升级和行动项验证'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'架构决策、技术评审和方案证据'},
        {'code':'VV', 'name':'验证与确认', 'scope':'评审、验证记录和反馈闭环'}
    ] if is_organization else [
        {'code':'PLAN', 'name':'策划', 'scope':'工作策划、承诺和跟踪'},
        {'code':'RDM', 'name':'需求开发与管理', 'scope':'需求沟通、变更与追溯'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、行动项和升级'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能指标、趋势和偏差'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'会议过程质量与合规证据'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'技术评审和架构决策'},
        {'code':'VV', 'name':'验证与确认', 'scope':'行动项关闭与结果验证'}
    ])
    if not is_organization:
        evidence['deliverables'] = {'included': False, 'reason': '产出物属于组织级证据，不进入团队级评分。'}
        evidence['team_coverage'] = [row for row in team_evidence if int(row.get('communication_count') or 0) > 0]
    target_level = cmmi_target_level()
    process_domains = cmmi_target_gap_map(process_domains, target_level, summary, evidence, efficiency, types)
    knowledge_context = retrieve_knowledge('CMMI 过程治理 沟通 协同 项目管理 风险 架构 质量 产出物 效能', limit=6)
    return {'assessment_kind':'meeting_cmmi','subject':'组织级 CMMI 治理初筛' if is_organization else '团队级会议治理 CMMI 初筛','period':period,'time_grain':grain,
            'evaluation_level':'organization' if is_organization else 'team',
            'process_domains':process_domains,
            'target_maturity_level':target_level,
            'target_assessment_notice':'组织设定的目标等级用于过程域要求差距评估，不等同于 CMMI 认证、成熟度或能力评级。',
            'comparison_dimension':('项目集范围：' + '、'.join(projects)) if projects else ('组织级（团队会议汇总）' if is_organization else ('交付团队' if dimension == 'team' else '项目集')),'summary':summary,
            'scope_projects':projects,
            'entities':entities,'meeting_types':types,'efficiency_data':efficiency,'architect_efficiency':architect_efficiency,
            'evidence':evidence,
            'communication_evidence_available':evidence['communication_evidence_available'],
            'communication_management_available':communication_management_available,
            'deliverable_evidence_available':evidence['deliverable_evidence_available'] if is_organization else False,
            'deliverable_temporal_notice':('产出物台账未提供日期，当前真实产出物基线仅反映现状，不用于证明历史月份的产出物状态。'
                                          if int(deliverable_summary.get('current_real_baseline_count') or 0) > 0 else ''),
            'knowledge_context':knowledge_context,
            'data_notice':('组织级评估将会议综合态势与组织级产出物证据并列纳入初筛。' if is_organization else
                           '团队级评估仅基于会议治理过程数据；产出物证据不用于团队成熟度评分。') + ' 会议数据来自已导入会议 CMMI 评审台账，仅用于过程协同证据观察。'}

def team_cmmi_detail(grain, period, team):
    """Return a deterministic, team-scoped evidence view without triggering an LLM call."""
    grain = grain if grain in {'year', 'quarter', 'month'} else 'month'
    date_part = {'month':'month', 'quarter':'quarter', 'year':'year'}[grain]
    summary_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='meeting_count') AS meeting_count,
      max(metric_value) FILTER (WHERE metric_key='meeting_hours') AS meeting_hours,
      max(metric_value) FILTER (WHERE metric_key='avg_quality_score') AS average_quality_score,
      max(metric_value) FILTER (WHERE metric_key='avg_risk_score') AS average_risk_score,
      max(metric_value) FILTER (WHERE metric_key='action_item_count') AS action_item_count,
      max(metric_value) FILTER (WHERE metric_key='compliance_rate') AS compliance_rate
      FROM meeting_metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND dimension_type='team' AND dimension_value={sql_lit(team)}""")
    summary = summary_rows[0] if summary_rows else {}
    meeting_types = query(f"""SELECT meeting_type, count(*) AS meeting_count,
      round(sum(duration_minutes)::numeric/60,2) AS meeting_hours
      FROM meeting_records WHERE delivery_team={sql_lit(team)}
        AND date_trunc({sql_lit(date_part)}, occurred_at)::date={sql_lit(period)}
      GROUP BY meeting_type ORDER BY meeting_count DESC, meeting_type""")
    communication_rows = query(f"""SELECT count(*) AS evidence_count,
      count(*) FILTER (WHERE action_status IN ('已完成','完成','Closed','Done')) AS closed_actions
      FROM cmmi_communication_evidence
      WHERE delivery_team={sql_lit(team)}
        AND date_trunc({sql_lit(date_part)}, evidence_date)::date={sql_lit(period)}""")
    communication = communication_rows[0] if communication_rows else {}
    efficiency_rows = query(f"""SELECT
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defect_rate
      FROM metric_eav WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)}
        AND dimension_type='team' AND dimension_value={sql_lit(team)}""")
    efficiency = efficiency_rows[0] if efficiency_rows else {}
    evidence = {
        'communication_evidence_available': int(communication.get('evidence_count') or 0) > 0,
        'deliverable_evidence_available': False,
        'communication': communication,
        'deliverables': {'included': False, 'reason': '产出物仅作为组织级证据。'},
    }
    domains = [
        {'code':'PLAN', 'name':'策划', 'scope':'工作策划、承诺和跟踪'},
        {'code':'RDM', 'name':'需求开发与管理', 'scope':'需求沟通、变更与追溯'},
        {'code':'MRO', 'name':'风险与机会管理', 'scope':'风险识别、行动项和升级'},
        {'code':'MPM', 'name':'绩效与度量管理', 'scope':'效能指标、趋势和偏差'},
        {'code':'PQA', 'name':'过程与产品质量保证', 'scope':'会议过程质量与合规证据'},
        {'code':'TS', 'name':'技术解决方案', 'scope':'技术评审和架构决策'},
        {'code':'VV', 'name':'验证与确认', 'scope':'行动项关闭与结果验证'},
    ]
    process_domains = cmmi_target_gap_map(domains, cmmi_target_level(), summary, evidence, [efficiency], meeting_types)
    recommendations = []
    for domain in process_domains:
        if domain['gaps']:
            recommendations.append(f"{domain['code']}：补充“{domain['gaps'][0]}”的会议纪要、责任人与可追溯链接，并在下一个周期复核。")
    if not recommendations:
        recommendations.append('保持当前证据链：每项行动项应明确责任人、完成状态与验证记录，并在下一个周期抽样复核。')
    return {
        'team': team, 'period': period, 'time_grain': grain, 'summary': summary,
        'meeting_types': meeting_types, 'communication': communication, 'efficiency': efficiency,
        'process_domains': process_domains, 'recommendations': recommendations[:3],
        'notice': '团队级过程观察仅使用该团队的会议治理、沟通闭环与交付效能数据。产出物仅参与组织级证据归纳；本观察不构成 CMMI 过程域评级或认证结论。',
    }

def update_cmmi_job(job_id, status, phase, message, **fields):
    additions = [f"status={sql_lit(status)}", f"phase={sql_lit(phase)}", f"message={sql_lit(message)}"]
    additions.extend(f"{key}=now()" if value == 'now()' else f"{key}={sql_lit(value)}" for key, value in fields.items())
    query(f"UPDATE meeting_cmmi_assessment_jobs SET {', '.join(additions)} WHERE job_id={sql_lit(job_id)}")

def run_cmmi_job(job_id):
    rows = query(f"""SELECT j.time_grain, j.period_start, j.dimension_type, j.scope_projects, j.status,
      coalesce(b.status, '') AS batch_status
      FROM meeting_cmmi_assessment_jobs j LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
      WHERE j.job_id={sql_lit(job_id)}""")
    if not rows: return
    job = rows[0]
    if job['status'] == 'cancelled' or job.get('batch_status') == 'cancelled': return
    try:
        update_cmmi_job(job_id, 'running', 'collecting_metrics', '正在收集会议治理指标与比较范围。', started_at='now()')
        scope_projects = json.loads(job.get('scope_projects') or '[]') if isinstance(job.get('scope_projects'), str) else (job.get('scope_projects') or [])
        context = meeting_cmmi_context(job['time_grain'], job['dimension_type'], job['period_start'], scope_projects)
        scope_label = '组织级会议综合与产出物治理' if context.get('evaluation_level') == 'organization' else '团队级会议治理过程域'
        update_cmmi_job(job_id, 'running', 'model_reasoning', f'默认模型正在进行{scope_label}评估。')
        result = analyze(context)
        result_status = 'completed' if result.get('mode') == 'llm' else 'fallback'
        model = model_settings()['model'] if result_status == 'completed' else 'rule_based_fallback'
        cancelled = query(f"""SELECT j.status, coalesce(b.status, '') AS batch_status
          FROM meeting_cmmi_assessment_jobs j LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
          WHERE j.job_id={sql_lit(job_id)}""")
        if cancelled and (cancelled[0]['status'] == 'cancelled' or cancelled[0].get('batch_status') == 'cancelled'):
            update_cmmi_job(job_id, 'cancelled', 'cancelled', '队列已停止，未保存本周期初筛快照。', completed_at='now()')
            return
        update_cmmi_job(job_id, 'running', 'saving_snapshot', '正在保存评估快照与审计记录。', request_id=result.get('request_id') or '')
        query(f"""INSERT INTO meeting_cmmi_assessment_snapshots
          (time_grain, period_start, dimension_type, scope_projects, model_name, assessment, status, request_id, source_metrics)
          VALUES ({sql_lit(job['time_grain'])}, {sql_lit(job['period_start'])}, {sql_lit(job['dimension_type'])},
                  {sql_lit(cmmi_project_scope(scope_projects))}::jsonb, {sql_lit(model)}, {sql_lit(result['text'])},
                  {sql_lit(result_status)}, {sql_lit(result.get('request_id') or '')}, {sql_lit(json.dumps(context, ensure_ascii=False))}::jsonb)""")
        update_cmmi_job(job_id, 'completed', 'completed', '评估已完成，新的 CMMI 快照已保存。', request_id=result.get('request_id') or '', completed_at='now()')
    except Exception as error:
        update_cmmi_job(job_id, 'failed', 'failed', '评估任务未完成。', error_message=str(error)[:500], completed_at='now()')

def cmmi_worker():
    while True:
        run_cmmi_job(CMMI_JOB_QUEUE.get())
        CMMI_JOB_QUEUE.task_done()

def ensure_cmmi_worker():
    global CMMI_WORKER_STARTED
    with CMMI_QUEUE_LOCK:
        if not CMMI_WORKER_STARTED:
            threading.Thread(target=cmmi_worker, name='cmmi-assessment-worker', daemon=True).start()
            CMMI_WORKER_STARTED = True

def ensure_cmmi_scope_schema():
    """Apply the small, idempotent scope migration before local workers run."""
    query("""ALTER TABLE meeting_cmmi_assessment_snapshots ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;
      ALTER TABLE meeting_cmmi_assessment_jobs ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;
      ALTER TABLE meeting_cmmi_assessment_batches ADD COLUMN IF NOT EXISTS scope_projects jsonb NOT NULL DEFAULT '[]'::jsonb;""")

def recover_pending_cmmi_jobs():
    """Restore durable CMMI work interrupted by a previous process.

    The database is the source of truth for assessment jobs. Queue instances are
    intentionally in-memory, so a Flask restart must put persisted work back
    onto the new worker queue. A `running` row has no live worker after this
    process starts, so it is returned to `queued` before recovery. Cancelled
    batches are excluded because their pending jobs are deliberately retained
    only as audit history.
    """
    query("""UPDATE meeting_cmmi_assessment_jobs j
      SET status='queued', phase='queued',
          message='服务重启后已恢复到 CMMI 评估队列。', started_at=NULL
      FROM meeting_cmmi_assessment_batches b
      WHERE j.batch_id=b.batch_id AND j.status='running' AND b.status <> 'cancelled'""")
    query("""UPDATE meeting_cmmi_assessment_jobs
      SET status='queued', phase='queued',
          message='服务重启后已恢复到 CMMI 评估队列。', started_at=NULL
      WHERE batch_id IS NULL AND status='running'""")
    rows = query("""SELECT j.job_id
      FROM meeting_cmmi_assessment_jobs j
      LEFT JOIN meeting_cmmi_assessment_batches b ON b.batch_id=j.batch_id
      WHERE j.status='queued' AND coalesce(b.status, '') <> 'cancelled'
      ORDER BY j.created_at, j.job_id""")
    if not rows:
        return 0
    ensure_cmmi_worker()
    for row in rows:
        CMMI_JOB_QUEUE.put(row['job_id'])
    app.logger.info('Restored %s persisted CMMI assessment job(s) after startup.', len(rows))
    return len(rows)

def enqueue_cmmi_job(grain, dimension, period, batch_id=None, projects=None):
    projects = normalize_cmmi_projects(projects)
    job_id = 'cmmi_' + uuid.uuid4().hex
    query(f"""INSERT INTO meeting_cmmi_assessment_jobs
      (job_id, time_grain, period_start, dimension_type, scope_projects, batch_id, status, phase, message)
      VALUES ({sql_lit(job_id)}, {sql_lit(grain)}, {sql_lit(period)}, {sql_lit(dimension)}, {sql_lit(cmmi_project_scope(projects))}::jsonb, {sql_lit(batch_id) if batch_id else 'NULL'}, 'queued', 'queued', '已加入 CMMI 评估队列，等待前序任务完成。')""")
    ensure_cmmi_worker()
    CMMI_JOB_QUEUE.put(job_id)
    return job_id

def enqueue_cmmi_batch(grain, dimension, projects=None):
    projects = normalize_cmmi_projects(projects)
    periods = query(f"SELECT DISTINCT period_start FROM metric_eav WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start")
    if not periods: raise ValueError('当前时间粒度没有可评价的交付效能周期。')
    batch_id = 'cmmi_batch_' + uuid.uuid4().hex
    jobs = [('cmmi_' + uuid.uuid4().hex, row['period_start']) for row in periods]
    job_values = ','.join(
        f"({sql_lit(job_id)},{sql_lit(grain)},{sql_lit(period)},{sql_lit(dimension)},{sql_lit(cmmi_project_scope(projects))}::jsonb,'queued','queued','已加入 CMMI 评估队列，等待前序任务完成。',{sql_lit(batch_id)})"
        for job_id, period in jobs
    )
    query(f"""BEGIN;
      INSERT INTO meeting_cmmi_assessment_batches (batch_id,time_grain,dimension_type,scope_projects,total_count,status,message)
      VALUES ({sql_lit(batch_id)},{sql_lit(grain)},{sql_lit(dimension)},{sql_lit(cmmi_project_scope(projects))}::jsonb,{len(jobs)},'queued','已加入全周期 CMMI 3.0 PA 初筛队列。');
      INSERT INTO meeting_cmmi_assessment_jobs (job_id,time_grain,period_start,dimension_type,scope_projects,status,phase,message,batch_id)
      VALUES {job_values};
      COMMIT;""")
    ensure_cmmi_worker()
    for job_id, _ in jobs:
        CMMI_JOB_QUEUE.put(job_id)
    return batch_id, len(periods)

@app.get('/api/meetings/cmmi-assessment')
def meeting_cmmi_assessment():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'team')
    period = request.args.get('period', '')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'} or not period:
        return jsonify({'snapshot':None})
    projects = normalize_cmmi_projects(request.args.getlist('project') or request.args.get('projects', '').split(','))
    rows = query(f"""SELECT model_name, assessment, status, request_id, source_metrics, created_at
      FROM meeting_cmmi_assessment_snapshots WHERE time_grain={sql_lit(grain)} AND period_start={sql_lit(period)} AND dimension_type={sql_lit(dimension)}
        AND scope_projects={sql_lit(cmmi_project_scope(projects))}::jsonb
      ORDER BY created_at DESC LIMIT 1""")
    if rows and isinstance(rows[0].get('source_metrics'), str):
        try: rows[0]['source_metrics'] = json.loads(rows[0]['source_metrics'])
        except ValueError: rows[0]['source_metrics'] = {}
    return jsonify({'snapshot': rows[0] if rows else None})

@app.get('/api/cmmi/periods')
def cmmi_assessment_periods():
    """CMMI review follows the delivery-efficiency timeline, not meeting availability alone."""
    grain = request.args.get('grain', 'month')
    if grain not in {'year', 'quarter', 'month'}:
        return jsonify({'error': '请提供月度、季度或年度时间粒度。'}), 400
    periods = query(f"""SELECT DISTINCT period_start, period_label FROM metric_eav
      WHERE time_grain={sql_lit(grain)} AND dimension_type='all' ORDER BY period_start""")
    return jsonify({'grain': grain, 'periods': periods})

@app.get('/api/meetings/cmmi-assessment/context')
def meeting_cmmi_assessment_context():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'team')
    period = request.args.get('period', '')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'} or not period:
        return jsonify({'error':'请先选择有效的评价范围。'}), 400
    projects = normalize_cmmi_projects(request.args.getlist('project') or request.args.get('projects', '').split(','))
    context = meeting_cmmi_context(grain, dimension, period, projects) if projects else meeting_cmmi_context(grain, dimension, period)
    return jsonify({'context':context})

@app.get('/api/meetings/cmmi-assessment/projects')
def meeting_cmmi_assessment_projects():
    return jsonify({'projects': organization_dimension_options()['projects']})

@app.get('/api/meetings/cmmi-assessment/team-detail')
def meeting_cmmi_team_detail():
    grain = request.args.get('grain', 'month')
    period = request.args.get('period', '')
    team = request.args.get('team', '').strip()
    if grain not in {'year', 'quarter', 'month'} or not period or not team:
        return jsonify({'error':'请提供有效的时间粒度、周期和团队。'}), 400
    return jsonify({'detail': team_cmmi_detail(grain, period, team)})

@app.post('/api/meetings/cmmi-assessment/refresh')
def refresh_meeting_cmmi_assessment():
    payload = request.get_json(silent=True) or {}
    grain = str(payload.get('grain', 'month'))
    dimension = str(payload.get('dimension', 'team'))
    period = str(payload.get('period', ''))
    projects = normalize_cmmi_projects(payload.get('projects'))
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'}:
        return jsonify({'error':'请先选择有效的时间粒度、比较维度和周期。'}), 400
    if payload.get('refresh_scope') == 'grain':
        try:
            batch_id, total = enqueue_cmmi_batch(grain, dimension, projects) if projects else enqueue_cmmi_batch(grain, dimension)
            return jsonify({'batch_id':batch_id, 'status':'queued', 'total_count':total, 'message':f'已加入 {total} 个{GRAINS[grain]}周期的 CMMI 3.0 PA 初筛队列。'}), 202
        except ValueError as error:
            return jsonify({'error':str(error)}), 400
    if not period:
        return jsonify({'error':'请先选择有效的周期。'}), 400
    job_id = enqueue_cmmi_job(grain, dimension, period, projects=projects) if projects else enqueue_cmmi_job(grain, dimension, period)
    return jsonify({'job_id':job_id, 'status':'queued', 'message':'已加入 CMMI 评估队列。'}), 202

@app.get('/api/meetings/cmmi-assessment/jobs/<job_id>')
def cmmi_assessment_job(job_id):
    rows = query(f"""SELECT job_id, status, phase, message, request_id, error_message, created_at, started_at, completed_at
      FROM meeting_cmmi_assessment_jobs WHERE job_id={sql_lit(job_id)}""")
    if not rows: return jsonify({'error':'评估任务不存在。'}), 404
    return jsonify({'job':rows[0]})

@app.get('/api/meetings/cmmi-assessment/batches/<batch_id>')
def cmmi_assessment_batch(batch_id):
    rows = query(f"""SELECT b.batch_id,b.time_grain,b.dimension_type,b.total_count,b.status,b.message,
      count(j.job_id) AS job_count,
      count(j.job_id) FILTER (WHERE j.status='completed') AS completed_count,
      count(j.job_id) FILTER (WHERE j.status='failed') AS failed_count,
      count(j.job_id) FILTER (WHERE j.status='running') AS running_count
      FROM meeting_cmmi_assessment_batches b LEFT JOIN meeting_cmmi_assessment_jobs j ON j.batch_id=b.batch_id
      WHERE b.batch_id={sql_lit(batch_id)} GROUP BY b.batch_id""")
    if not rows: return jsonify({'error':'批量初筛任务不存在。'}), 404
    batch = rows[0]; completed = int(batch.get('completed_count') or 0); failed = int(batch.get('failed_count') or 0); total = int(batch.get('total_count') or 0); jobs = int(batch.get('job_count') or 0)
    if batch['status'] == 'cancelled':
        batch['message'] = batch.get('message') or '队列已停止；已完成的周期快照会保留。'
    elif jobs != total:
        batch['status'] = 'failed'
        batch['message'] = f'批次任务不完整：预期 {total} 个周期，实际创建 {jobs} 个任务。请重新刷新 PA 初筛。'
    else:
        batch['status'] = 'completed' if completed + failed >= total else ('running' if int(batch.get('running_count') or 0) else 'queued')
        batch['message'] = f"已完成 {completed} / {total} 个周期" + (f"，失败 {failed} 个。" if failed else '。')
    return jsonify({'batch':batch})

@app.get('/api/meetings/cmmi-assessment/batches/latest')
def latest_cmmi_assessment_batch():
    grain = request.args.get('grain', 'month')
    dimension = request.args.get('dimension', 'organization')
    if grain not in {'year', 'quarter', 'month'} or dimension not in {'team', 'project', 'organization'}:
        return jsonify({'batch':None})
    projects = normalize_cmmi_projects(request.args.getlist('project') or request.args.get('projects', '').split(','))
    rows = query(f"""SELECT batch_id FROM meeting_cmmi_assessment_batches
      WHERE time_grain={sql_lit(grain)} AND dimension_type={sql_lit(dimension)} AND scope_projects={sql_lit(cmmi_project_scope(projects))}::jsonb
      ORDER BY created_at DESC LIMIT 1""")
    if not rows: return jsonify({'batch':None})
    return cmmi_assessment_batch(rows[0]['batch_id'])

@app.post('/api/meetings/cmmi-assessment/batches/<batch_id>/cancel')
def cancel_cmmi_assessment_batch(batch_id):
    rows = query(f"SELECT status FROM meeting_cmmi_assessment_batches WHERE batch_id={sql_lit(batch_id)}")
    if not rows: return jsonify({'error':'批量初筛任务不存在。'}), 404
    if rows[0]['status'] in {'completed', 'failed', 'cancelled'}:
        return jsonify({'error':'该批次已经结束，无法停止。'}), 409
    query(f"""BEGIN;
      UPDATE meeting_cmmi_assessment_batches SET status='cancelled', message='队列已由用户停止；已完成的周期快照会保留。', completed_at=now()
      WHERE batch_id={sql_lit(batch_id)};
      UPDATE meeting_cmmi_assessment_jobs SET status='cancelled', phase='cancelled', message='队列已停止。', completed_at=now()
      WHERE batch_id={sql_lit(batch_id)} AND status='queued';
      COMMIT;""")
    return jsonify({'batch_id':batch_id, 'status':'cancelled', 'message':'队列已停止；正在推理的任务将不会保存新的快照。'})

@app.post('/api/ai/insight')
def ai_insight():
    context=request.get_json(silent=True) or {}
    return ai_analyze_payload({'context': context})

@app.post("/api/settings/completed-statuses")
def update_completed_statuses():
    values = request.get_json(silent=True) or {}
    statuses = [str(item).strip() for item in values.get("statuses", []) if str(item).strip()]
    if not statuses:
        return jsonify({"error": "至少保留一个完成状态。"}), 400
    payload = json.dumps(statuses, ensure_ascii=False)
    query(f"UPDATE metric_settings SET setting_value = {sql_lit(payload)}::jsonb, updated_at = now() WHERE setting_key = 'completed_statuses'")
    query("SELECT refresh_metric_eav()")
    query("SELECT apply_metric_import_promotions()")
    query("SELECT refresh_sa_metric_eav()")
    return jsonify({"completed_statuses": statuses})

if __name__ == "__main__":
    ensure_cmmi_scope_schema()
    recover_pending_cmmi_jobs()
    start_stella_schedule_dispatcher()
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5003")), debug=False, threaded=True)
