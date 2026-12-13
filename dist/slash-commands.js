/*
 * 斜杠命令清单（供现有 suggestions 面板接线）
 *
 * window.BudianSlashCommands = [{ name, hint, hintEn, usage, acceptsArgument }]
 *
 * - hint:    中文说明（可直接给现有 t()/命令面板）
 * - hintEn:  英文说明
 * - usage:   用法示例
 * - acceptsArgument: 是否需要/支持参数
 *
 * 本文件只提供数据，不修改 app.js 的 DOM 或事件。
 */
(function (global) {
  'use strict';

  var commands = [
    {
      name: '/plan',
      hint: '先整理任务与实施步骤，确认后再开始执行',
      hintEn: 'Outline tasks and implementation steps, then wait for approval',
      usage: '/plan [补充说明]',
      acceptsArgument: true
    },
    {
      name: '/goal',
      hint: '设定持续目标，让代理围绕目标推进任务',
      hintEn: 'Set a persistent goal the agent keeps working toward',
      usage: '/goal <目标内容>',
      acceptsArgument: true
    },
    {
      name: '/compact',
      hint: '整理当前上下文，保留可回查的历史记录',
      hintEn: 'Compact the current context while keeping history reviewable',
      usage: '/compact',
      acceptsArgument: false
    },
    {
      name: '/model',
      hint: '切换本会话模型，可写 id 或序号',
      hintEn: "Switch this session's model by id or index",
      usage: '/model <id 或序号>',
      acceptsArgument: true
    },
    {
      name: '/context',
      hint: '查看当前上下文用量',
      hintEn: 'Show current context usage',
      usage: '/context',
      acceptsArgument: false
    }
  ];

  if (Object.freeze) {
    commands.forEach(function (item) { Object.freeze(item); });
    Object.freeze(commands);
  }

  global.BudianSlashCommands = commands;
})(typeof window !== 'undefined' ? window : this);
