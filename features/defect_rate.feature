Feature: 百人天缺陷率的 Jira 故障口径
  为了让交付质量指标反映实际完成故障
  作为交付效能看板的使用者
  我需要缺陷分子来自故障导出表，并覆盖主要的已修复状态

  Scenario: 已修复故障进入 EAV 缺陷分子
    Given 完成状态包含 "Resolved 问题已修复"
    When 刷新的 EAV 月度缺陷数被读取
    Then 它应等于 jira_defects 中已解决且状态为完成的故障数

  Scenario: 缺陷率符合已定义公式
    Given EAV 中有已完成交付故事点
    When 读取全局月度缺陷率的基础指标
    Then 缺陷率应等于 完成故障数 除以 完成交付故事点 再乘以 100
