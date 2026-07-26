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
import subprocess
from datetime import date

DATABASE_URL = os.getenv('DATABASE_URL', 'postgresql:///jira_delivery_metrics?host=/tmp&port=5432')
PSQL = os.getenv('PSQL_BIN', '/opt/homebrew/bin/psql')
TARGET_POINTS_PER_PERSON = 12
MIN_TEAM_SIZE = 2


def query(sql):
    result = subprocess.run([PSQL, DATABASE_URL, '--csv', '-v', 'ON_ERROR_STOP=1', '-c', sql], text=True, capture_output=True, check=True)
    return list(csv.DictReader(result.stdout.splitlines())) if result.stdout else []


def execute(sql):
    """Use stdin for large deterministic seed payloads, not argv."""
    subprocess.run([PSQL, DATABASE_URL, '-v', 'ON_ERROR_STOP=1'], input=sql, text=True, capture_output=True, check=True)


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
    """Return real delivery signals used to weight simulated team capacity."""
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
        # Workload remains the allocation driver.  Flow and quality signals
        # add bounded pressure but do not replace the story-point basis.
        target = max(1, points / TARGET_POINTS_PER_PERSON)
        if 0 < throughput < 25: target += 1
        if defects >= 25: target += 1
        by_month.setdefault(row['period_start'], []).append({
            'team': row['team'], 'target': target, 'points': points,
            'throughput': throughput, 'defects': defects,
        })
    return by_month


def organizational_headcount(month):
    """A transparent workforce trajectory requested for the simulation."""
    if month.year == 2024:
        # Hiring-led expansion: about 300 at the beginning, 600 by year end.
        return round(300 + (month.month - 1) * 300 / 11)
    if month.year == 2025:
        # Quarterly exit waves begin in 2025 while delivery allocations remain
        # proportional to the actual active team workload.
        return {1:560, 2:560, 3:560, 4:500, 5:500, 6:500,
                7:400, 8:400, 9:400, 10:300, 11:300, 12:240}[month.month]
    return {1:200, 2:205, 3:210, 4:215}[month.month]


def allocate_team_capacity(signals, total):
    """Apportion organizational capacity to currently effective delivery teams."""
    if not signals: return {}
    minimum = MIN_TEAM_SIZE if total >= len(signals) * MIN_TEAM_SIZE else 1
    remainder = total - minimum * len(signals)
    weights = [item['target'] for item in signals]
    denominator = sum(weights) or 1
    raw = [remainder * value / denominator for value in weights]
    values = [minimum + math.floor(value) for value in raw]
    for _, index in sorted(((raw[index] - math.floor(raw[index]), index) for index in range(len(signals))), reverse=True)[:total - sum(values)]:
        values[index] += 1
    return {item['team']: values[index] for index, item in enumerate(signals)}


def stabilize_capacity(targets, previous, total):
    """Favor current workload while retaining a limited continuity component."""
    minimum = MIN_TEAM_SIZE if total >= len(targets) * MIN_TEAM_SIZE else 1
    # 70% current delivery demand prevents stale large teams from persisting;
    # 30% continuity avoids treating one noisy month as a full re-org.
    capacity = {team: max(minimum, round(0.70 * targets[team] + 0.30 * previous.get(team, 0))) for team in targets}
    while sum(capacity.values()) > total:
        candidates = [team for team in capacity if capacity[team] > minimum]
        if not candidates: break
        team = max(candidates, key=lambda item: (capacity[item] - targets[item], capacity[item]))
        capacity[team] -= 1
    while sum(capacity.values()) < total:
        team = max(capacity, key=lambda item: (targets[item] - capacity[item], targets[item]))
        capacity[team] += 1
    return capacity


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
        signals = demand.get(month.isoformat(), [])
        if not signals: continue
        workload_capacity = allocate_team_capacity(signals, organizational_headcount(month))
        previous_capacity = {}
        for person in active:
            if person['team'] in workload_capacity:
                previous_capacity[person['team']] = previous_capacity.get(person['team'], 0) + 1
        capacities = stabilize_capacity(workload_capacity, previous_capacity, organizational_headcount(month))
        required, changes = sum(capacities.values()), {}
        departing = []
        # Capacity reductions and inactive teams are handled as exits.  The
        # remaining staff retain their team, avoiding artificial remaps.
        active_by_team = {}
        for person in active: active_by_team.setdefault(person['team'], []).append(person)
        for team, members in active_by_team.items():
            keep = capacities.get(team, 0)
            for person in members[keep:]:
                active.remove(person)
                person['employment_end'] = month; changes[person['employee_id']] = 'leave'; departing.append(person)
                for offset, account in enumerate(accounts):
                    if account[1] == person['employee_id']:
                        accounts[offset] = (*account[:4], 'disabled', account[5], month)
        # Growth in 2024 is hire-led.  From 2025 declines are executed as
        # quarter-start exit waves, so monthly movement is not exaggerated.
        while len(active) > required:
            person = active.pop()
            person['employment_end'] = month; changes[person['employee_id']] = 'leave'; departing.append(person)
            for offset, account in enumerate(accounts):
                if account[1] == person['employee_id']:
                    accounts[offset] = (*account[:4], 'disabled', account[5], month)
        while len(active) < required:
            person = hire(month); changes[person['employee_id']] = 'hire'

        # Preserve people in their existing team first.  This makes delivery
        # capacity shifts visible without randomly remapping the whole org.
        retained, available = {team: [] for team in capacities}, []
        for person in active:
            if person['team'] in capacities and len(retained[person['team']]) < capacities[person['team']]:
                retained[person['team']].append(person)
            else:
                available.append(person)
        for team in capacities:
            needed = capacities[team] - len(retained[team])
            for _ in range(needed):
                person = available.pop(0)
                if person['employee_id'] not in changes and person['team'] and person['team'] != team:
                    changes[person['employee_id']] = 'transfer_in'
                person['team'] = team
                retained[team].append(person)

        # Controlled monthly rotation starts in 2025.  Swaps preserve each
        # team's delivery-weighted capacity and keep the ratio at 10-15%.
        if month.year >= 2025 and len(active) > 1:
            desired_rate = 0.10 + (month.month % 6) / 100
            desired_moves = math.ceil(len(active) * desired_rate)
            transferred = sum(1 for value in changes.values() if value == 'transfer_in')
            candidates = {team: [person for person in retained[team] if person['employee_id'] not in changes]
                          for team in retained}
            cursor = 0
            while transferred + 1 < desired_moves:
                eligible_teams = [team for team in sorted(candidates) if candidates[team]]
                if len(eligible_teams) < 2: break
                first_team = eligible_teams[cursor % len(eligible_teams)]
                second_team = eligible_teams[(cursor + len(eligible_teams) // 2) % len(eligible_teams)]
                cursor += 1
                if first_team == second_team: break
                first, second = candidates[first_team].pop(), candidates[second_team].pop()
                first['team'], second['team'] = second['team'], first['team']
                changes[first['employee_id']] = changes[second['employee_id']] = 'transfer_in'
                transferred += 2

        for person in active:
            person['project'] = projects[sum(map(ord, person['team'])) % len(projects)]
            assignments.append((person['employee_id'], month, person['team'], person['project'], 'active',
                                changes.get(person['employee_id'], 'stable'), 1))
        for person in departing:
            assignments.append((person['employee_id'], month, person['team'] or '历史团队', person['project'], 'left', 'leave', 1))

    people_values = ','.join(f"({lit(p['employee_id'])},{lit(p['display_name'])},{lit(p['role_name'])},{lit(p['employment_start'])},{lit(p['employment_end']) if p['employment_end'] else 'NULL'},'simulated_delivery_coupled')" for p in people)
    account_values = ','.join(f"({lit(a[0])},{lit(a[1])},{lit(a[2])},{lit(a[3])},{lit(a[4])},{lit(a[5])},{lit(a[6]) if a[6] else 'NULL'},'simulated_delivery_coupled')" for a in accounts)
    assignment_values = ','.join(f"({lit(a[0])},{lit(a[1])},{lit(a[2])},{lit(a[3])},{lit(a[4])},{lit(a[5])},{a[6]})" for a in assignments)
    execute(f"""BEGIN;
      TRUNCATE workforce_assignments, workforce_accounts, workforce_people CASCADE;
      INSERT INTO workforce_people (employee_id,display_name,role_name,employment_start,employment_end,source_kind) VALUES {people_values};
      INSERT INTO workforce_accounts (account_id,employee_id,account_name,account_type,account_status,created_at,deactivated_at,source_kind) VALUES {account_values};
      INSERT INTO workforce_assignments (employee_id,effective_month,delivery_team,project,employment_status,change_type,fte) VALUES {assignment_values};
      COMMIT;""")
    print(f'Seeded {len(people)} delivery-coupled people, {len(accounts)} accounts and {len(assignments)} active monthly assignments.')


if __name__ == '__main__':
    main()
