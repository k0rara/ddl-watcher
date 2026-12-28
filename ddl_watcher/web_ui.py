"""Local Flask dashboard & browser-tabbed configuration UI for ddl-watcher."""

from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import datetime
from typing import Callable

from flask import Flask, Response, jsonify, redirect, render_template_string, request, url_for

from .config import PROFILES_DIR, load_config, save_config
from .notifier import (
    PLATFORM_NAMES,
    TASK_TYPE_NAMES,
    notify_all_channels,
    test_single_channel,
)
from .storage import Storage

HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>课程 DDL 提醒助手</title>
  <style>
    :root {
      --bg: #f3f5f9;
      --surface: #ffffff;
      --border: #dfe4ec;
      --text: #1e293b;
      --muted: #64748b;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --tab-strip: #dee0e1;
      --tab-inactive: #d0d3d6;
      --tab-inactive-text: #475569;
    }
    * { box-sizing: border-box; }
    body {
      font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
      background: var(--bg);
      color: var(--text);
      margin: 0;
      padding: 24px 16px 48px;
      line-height: 1.5;
    }
    .container { max-width: 1100px; margin: 0 auto; }
    .topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 20px;
    }
    .brand h1 { margin: 0; font-size: 22px; font-weight: 700; letter-spacing: -0.3px; }
    .brand p { margin: 2px 0 0; font-size: 13px; color: var(--muted); }
    .actions { display: flex; gap: 10px; align-items: center; }

    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      margin-bottom: 18px;
      box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 14px;
    }
    .card-title { margin: 0; font-size: 16px; font-weight: 600; }

    /* Buttons */
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: var(--primary);
      color: #fff;
      border: 1px solid transparent;
      border-radius: 8px;
      padding: 8px 14px;
      cursor: pointer;
      font-size: 13px;
      font-weight: 500;
      text-decoration: none;
      transition: background 0.15s, opacity 0.15s;
    }
    .btn:hover { background: var(--primary-hover); }
    .btn:disabled { opacity: 0.6; cursor: not-allowed; }
    .btn-sec {
      background: #f1f5f9;
      color: #334155;
      border-color: #cbd5e1;
    }
    .btn-sec:hover { background: #e2e8f0; }
    .btn-sm { padding: 5px 10px; font-size: 12px; border-radius: 6px; }
    .btn-link {
      display: inline-flex;
      align-items: center;
      gap: 3px;
      color: var(--primary);
      background: #eff6ff;
      padding: 4px 10px;
      border-radius: 6px;
      text-decoration: none;
      font-size: 12px;
      font-weight: 600;
    }
    .btn-link:hover { background: #dbeafe; }

    /* Platform status grid */
    .platforms { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }
    .p-card {
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px 16px;
      background: #fafbfd;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }
    .p-top { display: flex; justify-content: space-between; align-items: center; }
    .p-meta { font-size: 12px; color: var(--muted); margin: 8px 0 12px; min-height: 34px; }
    .p-btns { display: flex; gap: 8px; }
    .badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; }
    .ok { background: #dcfce7; color: #15803d; }
    .warn { background: #fef9c3; color: #a16207; }
    .info { background: #dbeafe; color: #1d4ed8; }
    .err { background: #fee2e2; color: #b91c1c; }

    /* Filter pills & search */
    .filter-bar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
    .pills { display: flex; flex-wrap: wrap; gap: 6px; }
    .pill {
      background: #f1f5f9;
      color: #475569;
      border: 1px solid transparent;
      border-radius: 999px;
      padding: 4px 12px;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
    }
    .pill.active { background: #eff6ff; color: var(--primary); border-color: #93c5fd; font-weight: 600; }
    .search-input {
      padding: 6px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 13px;
      width: 220px;
    }

    /* Tasks table */
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
    th, td { text-align: left; padding: 11px 10px; border-bottom: 1px solid #eef2f6; }
    th { color: var(--muted); font-weight: 600; font-size: 12.5px; background: #f8fafc; }
    tr:hover td { background: #f8fafc; }
    .plat-tag { display: inline-block; padding: 2px 8px; border-radius: 5px; font-size: 12px; font-weight: 600; }
    .plat-mooc { background: #ecfdf5; color: #047857; }
    .plat-yuketang { background: #eef2ff; color: #4338ca; }
    .plat-xuexitong { background: #eff6ff; color: #1d4ed8; }
    .type-tag {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 5px;
      font-size: 12px;
      background: #f1f5f9;
      color: #334155;
    }
    .urgent { color: #dc2626; font-weight: 700; }
    .soon { color: #d97706; font-weight: 600; }

    /* Course selector */
    details.course-details summary {
      cursor: pointer;
      font-weight: 600;
      font-size: 15px;
      user-select: none;
      list-style: none;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    details.course-details summary::-webkit-details-marker { display: none; }
    .course-groups { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin-top: 14px; }
    .cg-box { border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fafbfd; }
    .cg-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 13px; font-weight: 600; }
    .cg-list { display: flex; flex-direction: column; gap: 6px; max-height: 180px; overflow-y: auto; }
    .cg-item { display: flex; align-items: center; gap: 7px; font-size: 13px; color: var(--text); cursor: pointer; }

    /* Browser-style Tabbed Config Card */
    .browser-window {
      border: 1px solid #cbd5e1;
      border-radius: 12px;
      overflow: hidden;
      background: var(--surface);
      margin-bottom: 18px;
      box-shadow: 0 2px 6px rgba(15, 23, 42, 0.05);
    }
    .global-settings-bar {
      display: flex;
      flex-wrap: wrap;
      gap: 18px;
      align-items: center;
      justify-content: space-between;
      padding: 14px 20px;
      background: #f8fafc;
      border-bottom: 1px solid var(--border);
    }
    .gs-group { display: flex; align-items: center; gap: 8px; font-size: 13px; }
    .gs-group input[type=number], .gs-group input[type=text] {
      width: 110px;
      padding: 5px 8px;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      font-size: 13px;
    }

    .browser-tab-strip {
      background: var(--tab-strip);
      padding: 8px 10px 0;
      display: flex;
      gap: 4px;
      overflow-x: auto;
    }
    .browser-tab {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 9px 16px;
      background: var(--tab-inactive);
      color: var(--tab-inactive-text);
      border: none;
      border-radius: 9px 9px 0 0;
      font-size: 13px;
      font-weight: 500;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.15s, color 0.15s;
    }
    .browser-tab:hover { background: #e8eaec; color: #1e293b; }
    .browser-tab.active {
      background: var(--surface);
      color: var(--text);
      font-weight: 600;
      box-shadow: 0 -1px 3px rgba(15, 23, 42, 0.06);
    }
    .dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: #64748b;
      display: inline-block;
    }
    .dot.on { background: #22c55e; box-shadow: 0 0 6px rgba(34, 197, 94, 0.6); }

    .tab-pane { display: none; padding: 20px 22px; }
    .tab-pane.active { display: block; }
    .pane-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 14px;
      padding-bottom: 12px;
      border-bottom: 1px dashed var(--border);
    }
    .hint { font-size: 12.5px; color: var(--muted); margin: 0 0 14px; }
    .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; }
    .field label { display: block; font-size: 12.5px; font-weight: 600; color: #475569; margin-bottom: 5px; }
    .field input[type=text], .field input[type=password], .field input[type=number] {
      width: 100%;
      padding: 8px 11px;
      border: 1px solid #cbd5e1;
      border-radius: 7px;
      font-size: 13.5px;
    }
    .pane-actions { margin-top: 16px; display: flex; gap: 10px; align-items: center; }

    /* Switch */
    .switch-label { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13.5px; font-weight: 600; }
    .switch-label input { width: 16px; height: 16px; accent-color: var(--primary); cursor: pointer; }

    /* Floating toast */
    #toast {
      position: fixed;
      bottom: 22px;
      right: 22px;
      background: #1e293b;
      color: #fff;
      padding: 10px 16px;
      border-radius: 8px;
      font-size: 13px;
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
      opacity: 0;
      transform: translateY(10px);
      pointer-events: none;
      transition: opacity 0.2s, transform 0.2s;
      z-index: 9999;
    }
    #toast.show { opacity: 1; transform: translateY(0); }
    .spin {
      width: 13px; height: 13px;
      border: 2px solid rgba(255,255,255,0.35);
      border-top-color: #fff;
      border-radius: 50%;
      animation: rot 0.7s linear infinite;
      display: none;
    }
    @keyframes rot { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
<div class="container">
  <div class="topbar">
    <div class="brand">
      <h1>课程 DDL 提醒助手</h1>
      <p>自动巡检 中国大学MOOC · 雨课堂 · 超星学习通 作业、课件、测验、互评与考试截止时间</p>
    </div>
    <div class="actions">
      <button id="btnCheckAll" class="btn" type="button" onclick="triggerCheckAll()">
        <span id="spinAll" class="spin"></span>
        <span id="txtCheckAll">立即巡检全部平台</span>
      </button>
      <button class="btn btn-sec" type="button" onclick="testAllEnabled()">测试全部已启用提醒</button>
    </div>
  </div>

  <!-- 1. 平台登录状态 -->
  <div class="card">
    <div class="card-header" style="margin-bottom:10px;">
      <h2 class="card-title">平台连接与登录态</h2>
      <span style="font-size:12px; color:var(--muted);">首次使用或会话过期时点击“扫码/网页登录”，完成后关闭弹窗即自动刷新</span>
    </div>
    <div class="platforms">
      {% for pid, pname in platform_names.items() %}
      {% set st = states.get(pid, {}) %}
      <div class="p-card">
        <div>
          <div class="p-top">
            <strong>{{ pname }}</strong>
            {% if pid in runtime.active_logins %}
              <span class="badge info">登录窗口已打开</span>
            {% elif st.get('status') == 'ok' %}
              <span class="badge ok">已连接</span>
            {% elif st.get('status') == 'login_required' %}
              <span class="badge warn">需重新登录</span>
            {% elif st.get('status') == 'error' %}
              <span class="badge err">连接异常</span>
            {% else %}
              <span class="badge warn">未巡检</span>
            {% endif %}
          </div>
          <div class="p-meta">
            <div>{{ st.get('message') or '等待首次巡检' }}</div>
            <div style="margin-top:2px;">上次更新：{{ st.get('last_checked', '从未') }}</div>
          </div>
        </div>
        <div class="p-btns">
          <button class="btn btn-sec btn-sm" type="button" onclick="triggerLogin('{{ pid }}', '{{ pname }}')">扫码 / 网页登录</button>
          <button class="btn btn-sec btn-sm" type="button" onclick="triggerCheckSingle('{{ pid }}', '{{ pname }}')">单独刷新</button>
          <button class="btn btn-sec btn-sm" type="button" title="适用于无头云服务器：导入本地扫码生成的 *_state.json" onclick="document.getElementById('upload-{{ pid }}').click()">导入会话</button>
          <input id="upload-{{ pid }}" type="file" accept=".json" style="display:none" onchange="uploadState('{{ pid }}', '{{ pname }}', this)" />
        </div>
      </div>
      {% endfor %}
    </div>
  </div>

  <!-- 2. 待办任务看板 -->
  <div class="card">
    <div class="card-header">
      <h2 class="card-title">待办截止任务（共 <span id="visibleCount">{{ tasks|length }}</span> 项）</h2>
    </div>
    <div class="filter-bar">
      <div class="pills" id="filterPills">
        <button class="pill active" data-filter="all" onclick="applyFilter('all', this)">全部 ({{ tasks|length }})</button>
        <button class="pill" data-filter="24h" onclick="applyFilter('24h', this)">24小时内</button>
        <button class="pill" data-filter="72h" onclick="applyFilter('72h', this)">3天内</button>
        <button class="pill" data-filter="mooc" onclick="applyFilter('mooc', this)">中国大学MOOC</button>
        <button class="pill" data-filter="yuketang" onclick="applyFilter('yuketang', this)">雨课堂</button>
        <button class="pill" data-filter="xuexitong" onclick="applyFilter('xuexitong', this)">超星学习通</button>
      </div>
      <input type="text" id="taskSearch" class="search-input" placeholder="搜索课程或作业名称..." oninput="filterRows()" />
    </div>

    {% if tasks %}
    <div class="table-wrap">
      <table id="taskTable">
        <thead>
          <tr>
            <th>平台</th>
            <th>类型</th>
            <th>课程名称</th>
            <th>任务名称</th>
            <th>截止时间</th>
            <th>剩余时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {% for t in tasks %}
          <tr class="task-row"
              data-platform="{{ t.platform }}"
              data-hours="{{ t.remaining_hours }}"
              data-course="{{ t.course_key }}"
              data-search="{{ (t.course_name ~ ' ' ~ t.title)|lower }}">
            <td><span class="plat-tag plat-{{ t.platform }}">{{ platform_names.get(t.platform, t.platform) }}</span></td>
            <td><span class="type-tag">{{ type_names.get(t.task_type, t.task_type) }}</span></td>
            <td>{{ t.course_name }}</td>
            <td style="font-weight:500;">{{ t.title }}</td>
            <td>{{ t.deadline_fmt }}</td>
            <td class="{{ t.urgency_cls }}">{{ t.remaining_text }}</td>
            <td>
              {% if t.url %}
              <a class="btn-link" href="{{ t.url }}" target="_blank" rel="noopener">直达页面 ↗</a>
              {% else %}-{% endif %}
            </td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% else %}
    <p style="color:var(--muted); margin:10px 0 4px;">当前没有待完成的截止任务。若刚完成登录，请点击右上角“立即巡检全部平台”。</p>
    {% endif %}
  </div>

  <!-- 3. 监控课程筛选（点击即自动保存） -->
  <div class="card">
    <details class="course-details">
      <summary>
        <span>监控课程选择（共 {{ courses|length }} 门课程 · 勾选自动生效，取消勾选则不再提醒和展示）</span>
        <span style="font-size:12px; color:var(--primary); font-weight:500;">展开 / 收起 ▾</span>
      </summary>
      {% if courses %}
      <div class="course-groups">
        {% for pid, pname in platform_names.items() %}
        <div class="cg-box">
          <div class="cg-head">
            <span>{{ pname }}</span>
            <span>
              <a href="javascript:void(0)" style="font-size:12px; color:var(--primary); text-decoration:none;" onclick="togglePlatformCourses('{{ pid }}', true)">全选</a>
              ·
              <a href="javascript:void(0)" style="font-size:12px; color:var(--muted); text-decoration:none;" onclick="togglePlatformCourses('{{ pid }}', false)">全不选</a>
            </span>
          </div>
          <div class="cg-list">
            {% set ns = namespace(cnt=0) %}
            {% for c in courses if c.platform == pid %}
              {% set ns.cnt = ns.cnt + 1 %}
              <label class="cg-item">
                <input type="checkbox" class="course-cb" data-platform="{{ pid }}" value="{{ c.course_key }}" {% if c.selected %}checked{% endif %} onchange="autoSaveCourses()" />
                <span>{{ c.course_name }}</span>
              </label>
            {% endfor %}
            {% if ns.cnt == 0 %}
              <span style="font-size:12px; color:var(--muted);">暂未发现课程</span>
            {% endif %}
          </div>
        </div>
        {% endfor %}
      </div>
      {% else %}
      <p style="color:var(--muted); margin-top:10px;">巡检一次后将自动列出已发现的课程供筛选。</p>
      {% endif %}
    </details>
  </div>

  <!-- 4. 浏览器标签页式：巡检与多通道推送配置 -->
  <form id="configForm" onsubmit="event.preventDefault(); saveConfigOnly();">
    <div class="browser-window">
      <div class="global-settings-bar">
        <div style="display:flex; flex-wrap:wrap; gap:18px; align-items:center;">
          <strong style="font-size:15px;">推送与巡检配置</strong>
          <div class="gs-group">
            <label for="pollInterval">自动巡检间隔(分钟)</label>
            <input id="pollInterval" type="number" name="poll_interval_minutes" value="{{ cfg.poll_interval_minutes }}" min="5" />
          </div>
          <div class="gs-group">
            <label for="thresholds">提前提醒节点(小时)</label>
            <input id="thresholds" type="text" name="alert_thresholds_hours" value="{{ cfg.alert_thresholds_hours|join(', ') }}" placeholder="24, 6, 1" />
          </div>
          <label class="switch-label" style="font-weight:500; font-size:13px;">
            <input type="checkbox" name="windows_toast_enabled" {% if cfg.windows_toast_enabled %}checked{% endif %} />
            <span>Windows 右下角弹窗</span>
          </label>
        </div>
        <div style="display:flex; gap:8px;">
          <button type="button" class="btn btn-sec btn-sm" onclick="saveAndTest('toast')">测试桌面弹窗</button>
          <button type="submit" class="btn btn-sm">保存全局设置</button>
        </div>
      </div>

      <!-- Browser-style Tab Strip -->
      <div class="browser-tab-strip" role="tablist">
        <button type="button" class="browser-tab active" data-tab="email" onclick="switchTab('email')">
          <span id="dot-email" class="dot {% if cfg.email.enabled and cfg.email.sender_email and cfg.email.auth_code %}on{% endif %}"></span>
          <span>QQ邮箱提醒</span>
        </button>
        <button type="button" class="browser-tab" data-tab="serverchan" onclick="switchTab('serverchan')">
          <span id="dot-serverchan" class="dot {% if cfg.serverchan.enabled and cfg.serverchan.sendkey %}on{% endif %}"></span>
          <span>Server酱提醒</span>
        </button>
        <button type="button" class="browser-tab" data-tab="pushplus" onclick="switchTab('pushplus')">
          <span id="dot-pushplus" class="dot {% if cfg.pushplus.enabled and cfg.pushplus.token %}on{% endif %}"></span>
          <span>PushPlus提醒</span>
        </button>
        <button type="button" class="browser-tab" data-tab="bark" onclick="switchTab('bark')">
          <span id="dot-bark" class="dot {% if cfg.bark.enabled and cfg.bark.device_key %}on{% endif %}"></span>
          <span>Bark提醒</span>
        </button>
        <button type="button" class="browser-tab" data-tab="feishu" onclick="switchTab('feishu')">
          <span id="dot-feishu" class="dot {% if cfg.feishu.enabled and cfg.feishu.webhook_url %}on{% endif %}"></span>
          <span>飞书 Webhook</span>
        </button>
        <button type="button" class="browser-tab" data-tab="dingtalk" onclick="switchTab('dingtalk')">
          <span id="dot-dingtalk" class="dot {% if cfg.dingtalk.enabled and cfg.dingtalk.webhook_url %}on{% endif %}"></span>
          <span>钉钉 Webhook</span>
        </button>
      </div>

      <!-- Tab 1: QQ邮箱提醒 -->
      <div class="tab-pane active" id="pane-email">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="email_enabled" {% if cfg.email.enabled %}checked{% endif %} />
            <span>启用 QQ / SMTP 邮箱提醒</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">支持微信绑定 QQ邮箱提醒实时收信</span>
        </div>
        <p class="hint">前往 QQ 邮箱网页版「设置 → 账号 → POP3/IMAP/SMTP服务」开启服务并生成 16 位授权码（非 QQ 登录密码）。</p>
        <div class="form-grid">
          <div class="field">
            <label>发件人邮箱</label>
            <input type="text" name="sender_email" value="{{ cfg.email.sender_email }}" placeholder="例如: your_qq@qq.com" />
          </div>
          <div class="field">
            <label>SMTP 16位授权码</label>
            <input type="password" name="auth_code" value="{{ cfg.email.auth_code }}" placeholder="填入生成的 16 位字母授权码" />
          </div>
          <div class="field">
            <label>收件人邮箱</label>
            <input type="text" name="recipient_email" value="{{ cfg.email.recipient_email }}" placeholder="接收提醒的邮箱地址" />
          </div>
          <div class="field">
            <label>SMTP 服务器与端口</label>
            <div style="display:flex; gap:8px;">
              <input type="text" name="smtp_host" value="{{ cfg.email.smtp_host }}" style="flex:2;" placeholder="smtp.qq.com" />
              <input type="number" name="smtp_port" value="{{ cfg.email.smtp_port }}" style="flex:1;" placeholder="465" />
            </div>
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('email')">保存并测试 QQ邮箱</button>
        </div>
      </div>

      <!-- Tab 2: Server酱提醒 -->
      <div class="tab-pane" id="pane-serverchan">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="serverchan_enabled" {% if cfg.serverchan.enabled %}checked{% endif %} />
            <span>启用 Server酱 微信提醒</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">sct.ftqq.com</span>
        </div>
        <p class="hint">登录 Server酱官网（sct.ftqq.com）微信扫码绑定后复制 SendKey（以 SCT 开头）。注：免费版每日限额 5 条。</p>
        <div class="form-grid">
          <div class="field">
            <label>Server酱 SendKey</label>
            <input type="password" name="sendkey" value="{{ cfg.serverchan.sendkey }}" placeholder="SCT..." />
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('serverchan')">保存并测试 Server酱</button>
        </div>
      </div>

      <!-- Tab 3: PushPlus提醒 -->
      <div class="tab-pane" id="pane-pushplus">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="pushplus_enabled" {% if cfg.pushplus.enabled %}checked{% endif %} />
            <span>启用 PushPlus（推送加）微信提醒</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">www.pushplus.plus · 免费额度充裕</span>
        </div>
        <p class="hint">微信扫码登录 pushplus.plus，在「一对一推送」页面复制你的 32 位用户 Token，消息将直接推送到微信服务号。</p>
        <div class="form-grid">
          <div class="field">
            <label>PushPlus Token</label>
            <input type="password" name="pushplus_token" value="{{ cfg.pushplus.token }}" placeholder="32位用户 Token" />
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('pushplus')">保存并测试 PushPlus</button>
        </div>
      </div>

      <!-- Tab 4: Bark提醒 -->
      <div class="tab-pane" id="pane-bark">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="bark_enabled" {% if cfg.bark.enabled %}checked{% endif %} />
            <span>启用 Bark（iOS 原生推送）</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">苹果手机首选 · 开源免费无条数限制</span>
        </div>
        <p class="hint">在 iPhone App Store 安装「Bark」，复制首页的 Device Key（或直接粘贴完整测试链接如 https://api.day.app/xxxxxx/）。</p>
        <div class="form-grid">
          <div class="field">
            <label>Bark Device Key（或完整 URL）</label>
            <input type="password" name="bark_device_key" value="{{ cfg.bark.device_key }}" placeholder="Device Key 或 https://api.day.app/xxx/" />
          </div>
          <div class="field">
            <label>Bark 服务器地址（默认官方）</label>
            <input type="text" name="bark_server_url" value="{{ cfg.bark.server_url }}" placeholder="https://api.day.app" />
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('bark')">保存并测试 Bark</button>
        </div>
      </div>

      <!-- Tab 5: 飞书 Webhook -->
      <div class="tab-pane" id="pane-feishu">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="feishu_enabled" {% if cfg.feishu.enabled %}checked{% endif %} />
            <span>启用 飞书群机器人 Webhook</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">免费无条数限制 · 支持签名校验</span>
        </div>
        <p class="hint">在飞书新建个人单人群 →「设置 → 群机器人 → 添加自定义机器人」，复制 Webhook 地址；若开启了「签名校验」，将密钥填入右侧。</p>
        <div class="form-grid">
          <div class="field">
            <label>飞书 Webhook 地址</label>
            <input type="text" name="feishu_webhook_url" value="{{ cfg.feishu.webhook_url }}" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." />
          </div>
          <div class="field">
            <label>签名校验密钥 Secret（可选）</label>
            <input type="password" name="feishu_secret" value="{{ cfg.feishu.secret }}" placeholder="未开启签名校验可留空" />
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('feishu')">保存并测试飞书</button>
        </div>
      </div>

      <!-- Tab 6: 钉钉 Webhook -->
      <div class="tab-pane" id="pane-dingtalk">
        <div class="pane-top">
          <label class="switch-label">
            <input type="checkbox" name="dingtalk_enabled" {% if cfg.dingtalk.enabled %}checked{% endif %} />
            <span>启用 钉钉群机器人 Webhook</span>
          </label>
          <span style="font-size:12px; color:var(--muted);">免费无条数限制 · 支持 SEC 加签</span>
        </div>
        <p class="hint">在钉钉群「智能群助手 → 添加自定义机器人」，安全设置建议勾选「加签」并将 SEC 开头的密钥填入右侧。</p>
        <div class="form-grid">
          <div class="field">
            <label>钉钉 Webhook 地址</label>
            <input type="text" name="dingtalk_webhook_url" value="{{ cfg.dingtalk.webhook_url }}" placeholder="https://oapi.dingtalk.com/robot/send?access_token=..." />
          </div>
          <div class="field">
            <label>加签密钥 Secret（可选，SEC开头）</label>
            <input type="password" name="dingtalk_secret" value="{{ cfg.dingtalk.secret }}" placeholder="SEC..." />
          </div>
        </div>
        <div class="pane-actions">
          <button type="submit" class="btn">保存配置</button>
          <button type="button" class="btn btn-sec" onclick="saveAndTest('dingtalk')">保存并测试钉钉</button>
        </div>
      </div>
    </div>
  </form>
</div>

<div id="toast"></div>

<script>
  let currentFilter = 'all';
  let pollTimer = null;

  function showToast(msg, duration = 3000) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(window._toastTimer);
    window._toastTimer = setTimeout(() => el.classList.remove('show'), duration);
  }

  // Restore last active browser tab
  function switchTab(tabId) {
    document.querySelectorAll('.browser-tab').forEach(b => {
      b.classList.toggle('active', b.dataset.tab === tabId);
    });
    document.querySelectorAll('.tab-pane').forEach(p => {
      p.classList.toggle('active', p.id === 'pane-' + tabId);
    });
    try { localStorage.setItem('ddl_active_tab', tabId); } catch (e) {}
  }

  (function initTab() {
    try {
      const saved = localStorage.getItem('ddl_active_tab');
      if (saved && document.getElementById('pane-' + saved)) {
        switchTab(saved);
      }
    } catch (e) {}
  })();

  // Task filtering & instant search
  function applyFilter(filter, btn) {
    currentFilter = filter;
    document.querySelectorAll('#filterPills .pill').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    filterRows();
  }

  function filterRows() {
    const q = (document.getElementById('taskSearch').value || '').trim().toLowerCase();
    const uncheckedCourses = new Set(
      Array.from(document.querySelectorAll('.course-cb')).filter(cb => !cb.checked).map(cb => cb.value)
    );
    let visible = 0;
    document.querySelectorAll('.task-row').forEach(row => {
      const plat = row.dataset.platform;
      const hours = parseFloat(row.dataset.hours || '9999');
      const ckey = row.dataset.course;
      const hay = row.dataset.search || '';

      let show = !uncheckedCourses.has(ckey);
      if (show && q && !hay.includes(q)) show = false;
      if (show) {
        if (currentFilter === '24h') show = hours >= 0 && hours <= 24;
        else if (currentFilter === '72h') show = hours >= 0 && hours <= 72;
        else if (currentFilter !== 'all') show = plat === currentFilter;
      }
      row.style.display = show ? '' : 'none';
      if (show) visible++;
    });
    const vc = document.getElementById('visibleCount');
    if (vc) vc.textContent = visible;
  }

  // Auto-save course selection without page reload
  async function autoSaveCourses() {
    filterRows();
    const selected = Array.from(document.querySelectorAll('.course-cb'))
      .filter(cb => cb.checked)
      .map(cb => cb.value);
    try {
      const res = await fetch('/api/courses', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ selected_courses: selected })
      });
      if (res.ok) showToast('已自动更新监控课程筛选');
    } catch (e) {
      showToast('保存课程筛选失败');
    }
  }

  function togglePlatformCourses(pid, checked) {
    document.querySelectorAll(`.course-cb[data-platform="${pid}"]`).forEach(cb => { cb.checked = checked; });
    autoSaveCourses();
  }

  // Polling status watcher
  function watchPolling() {
    if (pollTimer) return;
    const btn = document.getElementById('btnCheckAll');
    const spin = document.getElementById('spinAll');
    const txt = document.getElementById('txtCheckAll');
    btn.disabled = true;
    spin.style.display = 'inline-block';

    let sawPolling = false;
    pollTimer = setInterval(async () => {
      try {
        const res = await fetch('/api/status');
        const st = await res.json();
        if (st.is_polling) {
          sawPolling = true;
          txt.textContent = st.polling_platform ? `正在巡检：${st.polling_platform}...` : '正在巡检...';
        } else if (sawPolling) {
          clearInterval(pollTimer);
          pollTimer = null;
          location.reload();
        }
      } catch (e) {}
    }, 1000);

    // Safety fallback reload after 4s if poll finished faster than 1s interval
    setTimeout(async () => {
      if (!pollTimer) return;
      const res = await fetch('/api/status');
      const st = await res.json();
      if (!st.is_polling) {
        clearInterval(pollTimer);
        pollTimer = null;
        location.reload();
      }
    }, 3500);
  }

  async function triggerCheckAll() {
    showToast('已启动全平台后台巡检，完成后页面将自动刷新...');
    await fetch('/api/check-now', { method: 'POST' });
    watchPolling();
  }

  async function triggerCheckSingle(pid, pname) {
    showToast(`正在刷新 ${pname}...`);
    await fetch(`/api/check/${pid}`, { method: 'POST' });
    watchPolling();
  }

  async function triggerLogin(pid, pname) {
    showToast(`正在弹出 ${pname} 登录窗口，登录完成后关闭该窗口即可自动刷新`, 5000);
    await fetch(`/login/${pid}`, { method: 'POST' });
  }

  async function uploadState(pid, pname, inputEl) {
    const file = inputEl.files && inputEl.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    showToast(`正在导入 ${pname} 会话文件...`);
    const res = await fetch(`/api/upload-state/${pid}`, { method: 'POST', body: fd });
    const data = await res.json();
    inputEl.value = '';
    showToast((data.ok ? '✅ ' : '❌ ') + data.message, 4000);
    if (data.ok) watchPolling();
  }

  // Save config & test single channel via AJAX
  function updateTabDots(fd) {
    const map = {
      email: fd.get('email_enabled') && fd.get('sender_email') && fd.get('auth_code'),
      serverchan: fd.get('serverchan_enabled') && fd.get('sendkey'),
      pushplus: fd.get('pushplus_enabled') && fd.get('pushplus_token'),
      bark: fd.get('bark_enabled') && fd.get('bark_device_key'),
      feishu: fd.get('feishu_enabled') && fd.get('feishu_webhook_url'),
      dingtalk: fd.get('dingtalk_enabled') && fd.get('dingtalk_webhook_url'),
    };
    Object.entries(map).forEach(([k, on]) => {
      const d = document.getElementById('dot-' + k);
      if (d) d.classList.toggle('on', Boolean(on));
    });
  }

  async function saveConfigOnly() {
    const form = document.getElementById('configForm');
    const fd = new FormData(form);
    const res = await fetch('/api/save-config', { method: 'POST', body: fd });
    const data = await res.json();
    updateTabDots(fd);
    showToast(data.ok ? '✅ 配置已保存' : ('❌ 保存失败: ' + data.message));
    return data.ok;
  }

  async function saveAndTest(channel) {
    const saved = await saveConfigOnly();
    if (!saved) return;
    showToast('正在发送测试提醒...');
    const res = await fetch(`/api/test-channel/${channel}`, { method: 'POST' });
    const data = await res.json();
    showToast((data.ok ? '✅ ' : '❌ ') + data.message, 4500);
  }

  async function testAllEnabled() {
    await saveConfigOnly();
    showToast('正在向全部已启用通道发送测试提醒...');
    const res = await fetch('/api/test-all', { method: 'POST' });
    const data = await res.json();
    showToast(data.message, 4500);
  }

  {% if runtime.is_polling %}
  watchPolling();
  {% endif %}
</script>
</body>
</html>
"""


def _format_tasks(raw_tasks: list[dict]) -> list[dict]:
    now = datetime.now()
    formatted: list[dict] = []
    for row in raw_tasks:
        if row["status"] != "pending":
            continue
        dt = datetime.fromisoformat(row["deadline"])
        diff_sec = (dt - now).total_seconds()
        hours = diff_sec / 3600.0
        if diff_sec <= 0:
            remaining_text = "已截止"
            urgency_cls = "urgent"
        elif hours < 1:
            remaining_text = f"{int(diff_sec // 60)} 分钟"
            urgency_cls = "urgent"
        elif hours < 24:
            remaining_text = f"{hours:.1f} 小时"
            urgency_cls = "urgent" if hours <= 6 else "soon"
        else:
            remaining_text = f"{hours / 24:.1f} 天"
            urgency_cls = ""
        formatted.append(
            {
                **row,
                "course_key": f"{row['platform']}:{row['course_name']}",
                "deadline_fmt": dt.strftime("%Y-%m-%d %H:%M"),
                "remaining_hours": round(hours, 2),
                "remaining_text": remaining_text,
                "urgency_cls": urgency_cls,
            }
        )
    return formatted


def _parse_thresholds(raw_str: str) -> list[int]:
    vals: list[int] = []
    for part in raw_str.replace("，", ",").split(","):
        part = part.strip()
        if part.isdigit() and int(part) > 0:
            vals.append(int(part))
    return sorted(set(vals), reverse=True) or [24, 6, 1]


def _apply_form_to_config(form, cfg) -> None:
    cfg.poll_interval_minutes = max(5, int(form.get("poll_interval_minutes") or 60))
    if form.get("alert_thresholds_hours") is not None:
        cfg.alert_thresholds_hours = _parse_thresholds(form.get("alert_thresholds_hours", ""))
    cfg.windows_toast_enabled = form.get("windows_toast_enabled") == "on"

    cfg.email.enabled = form.get("email_enabled") == "on"
    cfg.email.smtp_host = (form.get("smtp_host") or "smtp.qq.com").strip()
    cfg.email.smtp_port = int(form.get("smtp_port") or 465)
    cfg.email.sender_email = form.get("sender_email", "").strip()
    cfg.email.auth_code = form.get("auth_code", "").strip()
    cfg.email.recipient_email = form.get("recipient_email", "").strip()

    cfg.serverchan.enabled = form.get("serverchan_enabled") == "on"
    cfg.serverchan.sendkey = form.get("sendkey", "").strip()

    cfg.pushplus.enabled = form.get("pushplus_enabled") == "on"
    cfg.pushplus.token = form.get("pushplus_token", "").strip()

    cfg.bark.enabled = form.get("bark_enabled") == "on"
    cfg.bark.server_url = (form.get("bark_server_url") or "https://api.day.app").strip()
    cfg.bark.device_key = form.get("bark_device_key", "").strip()

    cfg.feishu.enabled = form.get("feishu_enabled") == "on"
    cfg.feishu.webhook_url = form.get("feishu_webhook_url", "").strip()
    cfg.feishu.secret = form.get("feishu_secret", "").strip()

    cfg.dingtalk.enabled = form.get("dingtalk_enabled") == "on"
    cfg.dingtalk.webhook_url = form.get("dingtalk_webhook_url", "").strip()
    cfg.dingtalk.secret = form.get("dingtalk_secret", "").strip()


def create_web_app(
    storage: Storage,
    on_check_now: Callable[[], None],
    on_login: Callable[[str], None],
    on_check_single: Callable[[str], None] | None = None,
    get_runtime_status: Callable[[], dict] | None = None,
    on_reschedule: Callable[[int], None] | None = None,
) -> Flask:
    """Create the local Flask dashboard app."""
    app = Flask(__name__)

    @app.before_request
    def _check_optional_auth():
        access_pwd = os.environ.get("DDL_ACCESS_PASSWORD", "").strip()
        if not access_pwd or request.path == "/api/health":
            return None
        auth = request.authorization
        if auth and secrets.compare_digest(auth.password or "", access_pwd):
            return None
        return Response(
            "请输入操作台访问密码（用户名任意，如 admin）",
            401,
            {"WWW-Authenticate": 'Basic realm="DDL Watcher Dashboard"'},
        )

    def _runtime() -> dict:
        if get_runtime_status:
            return get_runtime_status()
        return {"is_polling": False, "polling_platform": "", "active_logins": []}

    @app.get("/")
    def index():
        cfg = load_config()
        deselected = storage.get_deselected_courses()
        raw_tasks = [
            t
            for t in storage.list_tasks()
            if (t["platform"], t["course_name"]) not in deselected
        ]
        tasks = _format_tasks(raw_tasks)
        states = storage.get_platform_states()
        courses = storage.list_courses()
        return render_template_string(
            HTML_TEMPLATE,
            cfg=cfg,
            tasks=tasks,
            states=states,
            courses=courses,
            runtime=_runtime(),
            platform_names=PLATFORM_NAMES,
            type_names=TASK_TYPE_NAMES,
        )

    @app.post("/check-now")
    def check_now():
        threading.Thread(target=on_check_now, daemon=True).start()
        return redirect(url_for("index"))

    @app.post("/api/check-now")
    def api_check_now():
        threading.Thread(target=on_check_now, daemon=True).start()
        return jsonify({"ok": True})

    @app.post("/api/check/<platform>")
    def api_check_single(platform: str):
        target = on_check_single or (lambda _p: on_check_now())
        threading.Thread(target=target, args=(platform,), daemon=True).start()
        return jsonify({"ok": True})

    @app.get("/api/status")
    def api_status():
        return jsonify(_runtime())

    @app.post("/login/<platform>")
    def trigger_login(platform: str):
        threading.Thread(target=on_login, args=(platform,), daemon=True).start()
        return jsonify({"ok": True})

    @app.post("/api/upload-state/<platform>")
    def api_upload_state(platform: str):
        if platform not in PLATFORM_NAMES:
            return jsonify({"ok": False, "message": "未知平台"}), 400
        up = request.files.get("file")
        if not up:
            return jsonify({"ok": False, "message": "未选择会话文件"}), 400
        try:
            parsed = json.loads(up.read().decode("utf-8"))
            if not isinstance(parsed, dict) or not isinstance(parsed.get("cookies"), list):
                return jsonify({"ok": False, "message": "文件格式无效，请选择 data/profiles/*_state.json"}), 400
            PROFILES_DIR.mkdir(parents=True, exist_ok=True)
            target_file = PROFILES_DIR / f"{platform}_state.json"
            target_file.write_text(json.dumps(parsed, ensure_ascii=False), encoding="utf-8")
            target = on_check_single or (lambda _p: on_check_now())
            threading.Thread(target=target, args=(platform,), daemon=True).start()
            return jsonify({"ok": True, "message": f"已导入 {PLATFORM_NAMES[platform]} 登录态，正在后台刷新任务..."})
        except Exception as exc:  # noqa: BLE001
            return jsonify({"ok": False, "message": f"导入失败: {exc}"}), 400

    @app.post("/api/courses")
    def api_save_courses():
        payload = request.get_json(silent=True) or {}
        selected = set(payload.get("selected_courses") or [])
        storage.set_selected_courses(selected)
        return jsonify({"ok": True})

    @app.post("/save-courses")
    def save_courses():
        selected = set(request.form.getlist("selected_courses"))
        storage.set_selected_courses(selected)
        return redirect(url_for("index"))

    @app.post("/api/save-config")
    def api_save_cfg():
        cfg = load_config()
        _apply_form_to_config(request.form, cfg)
        save_config(cfg)
        if on_reschedule:
            on_reschedule(cfg.poll_interval_minutes)
        return jsonify({"ok": True, "message": "配置已保存"})

    @app.post("/save-config")
    def save_cfg():
        cfg = load_config()
        _apply_form_to_config(request.form, cfg)
        save_config(cfg)
        if on_reschedule:
            on_reschedule(cfg.poll_interval_minutes)
        return redirect(url_for("index"))

    @app.post("/api/test-channel/<channel>")
    def api_test_channel(channel: str):
        cfg = load_config()
        # Allow testing a channel directly even before user checks 'enabled', if credentials exist
        temp_enable_map = {
            "email": cfg.email,
            "serverchan": cfg.serverchan,
            "pushplus": cfg.pushplus,
            "bark": cfg.bark,
            "feishu": cfg.feishu,
            "dingtalk": cfg.dingtalk,
        }
        if channel in temp_enable_map:
            temp_enable_map[channel].enabled = True
        ok, msg = test_single_channel(cfg, channel)
        return jsonify({"ok": ok, "message": msg})

    @app.post("/api/test-all")
    def api_test_all():
        cfg = load_config()
        results = notify_all_channels(
            cfg,
            "课程 DDL 提醒助手 - 全通道测试",
            "如果你收到这条通知，说明该推送通道已配置成功。",
            url=f"http://127.0.0.1:{cfg.web_port}",
        )
        if not results:
            return jsonify({"ok": False, "message": "当前没有已启用且填写完整的推送通道"})
        ok_cnt = sum(1 for _, ok, _ in results if ok)
        detail = "；".join(f"{msg}" for _, _, msg in results)
        return jsonify({"ok": ok_cnt > 0, "message": f"已触发 {len(results)} 个通道（成功 {ok_cnt} 个）：{detail}"})

    @app.post("/test-notify")
    def test_notify():
        cfg = load_config()
        notify_all_channels(
            cfg,
            "课程 DDL 提醒助手 - 测试通知",
            "如果你收到这条消息，说明提醒通道配置正常。",
        )
        return redirect(url_for("index"))

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True})

    return app
