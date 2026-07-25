Feature: 图表智能解读的响应延迟
  为了避免把长模型推理误判为前端故障
  作为交付效能看板使用者
  我需要清楚地区分首 token、完整输出和网络超时

  Scenario: 固定图表分析协议等待完整模型输出
    Given 使用 Gemma 31B 模型生成图表解读
    When 应用构造 OpenAI 兼容请求
    Then 请求必须标记为非流式且允许最多 320 个输出 token

  Scenario: 长推理不会被客户端主动截断
    Given 模型配置没有设置超时秒数
    When 应用等待模型响应
    Then urllib 请求应使用无限 socket 等待

  Scenario: 图表入口使用统一 API 并持续显示等待状态
    Given 用户从任意图表点击智能解读
    When Gemma 正在进行长推理
    Then 浏览器应调用统一的图表分析 API 且不主动中止请求
    And 用户应看到持续更新的等待时长

  Scenario: 模型未返回时 API 保持统一响应契约
    Given 模型调用进入规则解读
    When 图表分析 API 返回结果
    Then 响应应包含状态、提供方、请求编号和解读内容

  Scenario: 长推理期间服务不会因开发热重载中断请求
    Given 图表分析请求正在等待模型完整输出
    When Flask 提供本地服务
    Then 服务应以非调试且支持并发请求的方式运行

  Scenario: 管理员切换模型时保留服务连接配置
    Given 管理员选择 Qwen 35B 模型
    When 模型配置保存
    Then 仅模型名称被更新，Base URL 与 API Key 保持不变

  Scenario: Gemma 可以在完整回答前输出增量内容
    Given 图表智能解读使用统一的流式 API
    When Gemma 返回第一个内容分片
    Then 页面应立即显示该分片并继续等待后续内容

  Scenario: CMMI 评估通过队列反馈实时阶段
    Given 用户刷新 CMMI 流程评估
    When 服务接受评估任务
    Then 应立即返回队列任务编号而不等待模型完成
    And 页面应能查询排队、指标收集、模型评估和保存快照状态

  Scenario: CMMI 初筛吸收人工证据但允许证据不完整
    Given 用户上传沟通协同或产出物模板
    When 服务校验日期和组织范围并保存证据
    Then 下一次 CMMI 队列评估应纳入已存在的证据与效能数据
    And 缺失产出物证据不能阻断沟通与效能的范围受限评估

  Scenario: 团队与组织采用不同的 CMMI 初筛边界
    Given 团队级评价的会议治理数据与组织级产出物证据
    When 用户选择团队或组织评价层级
    Then 团队级仅评价会议过程域且不使用产出物评分
    And 组织级快照应联合会议综合态势和组织级产出物过程域
