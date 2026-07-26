"""Auditable lightweight knowledge graph and lexical vector retrieval."""
import hashlib
import json
import re
import uuid

STOPWORDS = {'的', '和', '与', '及', '在', '对', '是', '为', '了', '并', '将', '通过', '进行', '一个', 'this', 'that', 'with', 'from'}
CMMI_SEED = [
    ('过程治理基线', 'CMMI 3.0 过程能力强调以可验证证据支持过程执行、测量、改进和治理决策。评价应区分组织级资产治理与团队级项目执行证据。'),
    ('沟通与干系人协同', '沟通管理应覆盖规划、会议纪要、决策、行动项、责任人、风险升级和闭环验证。团队评价关注证据及时性、一致性和闭环。'),
    ('项目策划与跟踪', '项目管理评价关注计划、进展、依赖、风险、问题和纠偏证据之间的可追溯关系，不能只根据结果指标推断过程成熟度。'),
    ('质量保证与度量', '过程与产品质量保证需要独立的客观证据。效能指标可识别波动与异常，但应结合故事点口径、缺陷状态和发布节奏解释。'),
    ('技术与架构治理', '技术治理应保留架构决策、评审、接口约束、风险和行动项的记录，并建立与知识资产和交付结果的追溯关系。'),
    ('组织知识与资产', '组织级知识资产应维护版本、责任人、评审状态、完整性和可追溯性。无日期资产只能说明当前基线，不能证明历史时期状态。'),
]

def vectorize(text):
    tokens = re.findall(r'[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9_.-]{1,}', str(text or '').lower())
    result = {}
    for token in tokens:
        if token not in STOPWORDS: result[token] = result.get(token, 0) + 1
    return result

def score(query_vector, item_vector):
    return sum(query_vector.get(token, 0) * count for token, count in item_vector.items())

def make_document(source_type, title, content, metadata=None, source_ref=None, stable=False):
    source_ref = source_ref or ''
    key = f'{source_type}|{source_ref}|{title}'
    knowledge_id = 'kg_' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:32] if stable else 'kg_' + uuid.uuid4().hex
    return {'knowledge_id':knowledge_id, 'source_type':source_type, 'title':str(title or '未命名知识'),
            'content':str(content or '').strip()[:12000], 'metadata':metadata or {}, 'source_ref':source_ref or ''}

def seed_documents():
    return [make_document('cmmi3_professional', title, content, {'category':'CMMI 3.0 专业知识', 'seed':True}, f'cmmi3:{index}', stable=True)
            for index, (title, content) in enumerate(CMMI_SEED, 1)]

def row_vector(row):
    try: return json.loads(row.get('vector_json') or '{}')
    except (TypeError, ValueError): return {}
