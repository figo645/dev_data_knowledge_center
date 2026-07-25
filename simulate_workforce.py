"""Seed a deterministic workforce simulation coupled to delivery workload.

The identities remain synthetic.  Every active monthly assignment, however, is
anchored to a real `metric_eav` team/month with completed story points.  Team
capacity is derived from delivery load, then adjusted modestly for sustained
low throughput and elevated defect rate.  This makes the workforce view a
consistent planning scenario, rather than an unrelated people fixture.
"""
import csv
import math
import os
import random
import subprocess
from datetime import date

DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://127.0.0.1:55432/jira_delivery_metrics')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
RANDOM = random.Random(20260726)
TARGET_POINTS_PER_PERSON = 12
MIN_TEAM_SIZE = 2
MAX_TEAM_SIZE = 12


def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def lit(value):
    return "'" + str(value).replace("'", "''") + "'"


def months():
    result, year, month = [], 2024, 1
    while (year, month) <= (2026, 4):
        result.append(date(year, month, 1))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return result


def workload_targets():
    """Return active team capacity targets keyed by actual delivery month."""
    rows = query("""SELECT period_start, dimension_value AS team,
      max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points') AS points,
      max(metric_value) FILTER (WHERE metric_key='throughput_per_100_story_points') AS throughput,
      max(metric_value) FILTER (WHERE metric_key='defect_rate_per_100_story_points') AS defects
      FROM metric_eav
      WHERE time_grain='month' AND dimension_type='team'
      GROUP BY period_start, dimension_value
      HAVING coalesce(max(metric_value) FILTER (WHERE metric_key='delivery_completed_story_points'), 0) > 0
      ORDER BY period_start, dimension_value""")
    by_month = {}
    for row in rows:
        points = float(row['points'] or 0)
        throughput = float(row['throughput'] or 0)
        defects = float(row['defects'] or 0)
        # Completed story points establish staffing demand.  Low delivery flow
        # and quality pressure add a bounded resilience slot, never a large
        # artificial headcount jump.
        target = math.ceil(points / TARGET_POINTS_PER_PERSON)
        if 0 < throughput < 25:
            target += 1
        if defects >= 25:
            target += 1
        target = max(MIN_TEAM_SIZE, min(MAX_TEAM_SIZE, target))
        by_month.setdefault(row['period_start'], []).append({
            'team': row['team'], 'target': target, 'points': points,
            'throughput': throughput, 'defects': defects,
        })
    return by_month


def main():
    demand = workload_targets()
    if not demand:
        raise RuntimeError('No monthly delivery team metrics with completed story points were found.')
    projects = [row['project'] for row in query("""SELECT DISTINCT dimension_value AS project FROM metric_eav
        WHERE time_grain='month' AND dimension_type='project' AND dimension_value <> '未分配项目集'
        ORDER BY project LIMIT 8""")] or ['数字研发项目集']
    roles = ['开发工程师', '测试工程师', '产品经理', '技术负责人', '解决方案架构师', '数据工程师']
    names = ['陈昕', '林澈', '赵宁', '周芮', '吴楠', '孙朗', '冯语', '高扬', '许诺', '陆晨', '宋安', '谢颖', '方予', '叶青', '程安', '顾言', '罗欣', '梁川', '韩松', '任远', '杜航', '魏宁', '白帆', '姚青', '邵然', '陶然', '彭越', '蒋悦', '邱森', '贺昀', '何伊', '戴宁', '莫凡', '苏清', '乔宇', '唐澄', '姜明', '傅欣', '沈岩', '潘越', '章澜', '袁朗', '易安', '夏宁', '丁一', '施航', '郝然', '金妍', '常乐', '钟晗', '黎晨', '汪远', '孔宁', '郭昕', '马辰', '余乐', '史然', '邓青', '罗森', '许安', '韦宁', '范晨', '胡悦', '廖远', '邹然']
    people, assignments, accounts, active = [], [], [], []
    serial = 1

    def hire(month):
        nonlocal serial
        employee_id = f'EMP{serial:04d}'
        person = {'employee_id': employee_id, 'display_name': names[(serial - 1) % len(names)],
                  'role_name': roles[(serial - 1) % len(roles)], 'employment_start': month,
                  'employment_end': None, 'team': None, 'project': None}
        people.append(person); active.append(person); serial += 1
        accounts.extend([
            (f'ACC{employee_id[3:]}-AD', employee_id, f'v{employee_id.lower()}', '企业账号', 'active', month, None),
            (f'ACC{employee_id[3:]}-JIRA', employee_id, f'jira-{employee_id.lower()}', 'Jira', 'active', month, None),
        ])
        if int(employee_id[-2:]) % 3 == 0:
            accounts.append((f'ACC{employee_id[3:]}-VPN', employee_id, f'vpn-{employee_id.lower()}', 'VPN', 'active', month, None))
        return person

    for month in months():
        targets = demand.get(month.isoformat(), [])
        if not targets:
            continue
        required = sum(item['target'] for item in targets)
        changes = {}
        # Teams without a current delivery signal disappear from allocation;
        # surplus people exit periodically, otherwise they are reassigned.
        while len(active) > required:
            person = active.pop()
            person['employment_end'] = month
            changes[person['employee_id']] = 'leave'
            for offset, account in enumerate(accounts):
                if account[1] == person['employee_id']:
                    accounts[offset] = (*account[:4], 'disabled', account[5], month)
        while len(active) < required:
            person = hire(month)
            changes[person['employee_id']] = 'hire'

        cursor = 0
        for target in targets:
            for person in active[cursor:cursor + target['target']]:
                previous_team = person['team']
                person['team'] = target['team']
                # Avoid Python's process-randomised hash: a team must retain
                # the same simulated project on every regeneration.
                person['project'] = projects[sum(map(ord, target['team'])) % len(projects)]
                if person['employee_id'] not in changes and previous_team and previous_team != person['team']:
                    changes[person['employee_id']] = 'transfer_in'
                assignments.append((person['employee_id'], month, person['team'], person['project'], 'active',
                                    changes.get(person['employee_id'], 'stable'), 1))
            cursor += target['target']

    people_values = ','.join(f"({lit(p['employee_id'])},{lit(p['display_name'])},{lit(p['role_name'])},{lit(p['employment_start'])},{lit(p['employment_end']) if p['employment_end'] else 'NULL'},'simulated_delivery_coupled')" for p in people)
    account_values = ','.join(f"({lit(a[0])},{lit(a[1])},{lit(a[2])},{lit(a[3])},{lit(a[4])},{lit(a[5])},{lit(a[6]) if a[6] else 'NULL'},'simulated_delivery_coupled')" for a in accounts)
    assignment_values = ','.join(f"({lit(a[0])},{lit(a[1])},{lit(a[2])},{lit(a[3])},{lit(a[4])},{lit(a[5])},{a[6]})" for a in assignments)
    query(f"""BEGIN;
      TRUNCATE workforce_assignments, workforce_accounts, workforce_people CASCADE;
      INSERT INTO workforce_people (employee_id,display_name,role_name,employment_start,employment_end,source_kind) VALUES {people_values};
      INSERT INTO workforce_accounts (account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at,source_kind) VALUES {account_values};
      INSERT INTO workforce_assignments (employee_id,effective_month,delivery_team,project,employment_status,change_type,fte) VALUES {assignment_values};
      COMMIT;""")
    print(f'Seeded {len(people)} delivery-coupled people, {len(accounts)} accounts and {len(assignments)} active monthly assignments.')


if __name__ == '__main__':
    main()
