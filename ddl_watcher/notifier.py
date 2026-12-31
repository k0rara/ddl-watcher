"""Notification channels (Windows Toast, Email, ServerChan, WxPusher, PushPlus, Bark)."""

from __future__ import annotations

import logging
import re
import smtplib
from datetime import datetime
from email.header import Header
from email.mime.text import MIMEText
from urllib.parse import urlparse

import requests

try:
    from winotify import Notification, audio
except ImportError:  # Linux / headless server environments
    Notification = None  # type: ignore[assignment]
    audio = None  # type: ignore[assignment]

from .config import AppConfig
from .models import TaskItem
from .storage import Storage

logger = logging.getLogger(__name__)

PLATFORM_NAMES = {
    "mooc": "中国大学MOOC",
    "xuexitong": "超星学习通",
    "yuketang": "雨课堂",
}

TASK_TYPE_NAMES = {
    "homework": "作业",
    "quiz": "测验",
    "exam": "考试",
    "discussion": "讨论",
    "peer_review": "互评",
    "courseware": "课件",
    "other": "任务",
}


def is_windows_toast_available() -> bool:
    """Return True only when running directly on a Windows desktop with winotify installed."""
    return Notification is not None and audio is not None


def send_windows_toast(title: str, message: str, url: str = "") -> tuple[bool, str]:
    """Display a Windows 10/11 desktop toast notification."""
    if not is_windows_toast_available():
        return (
            False,
            "程序当前运行在 Linux / 云服务器环境（非本机 Windows），无法向远程浏览器弹出系统通知；请使用微信/邮箱/Bark 推送",
        )
    try:
        toast = Notification(
            app_id="课程 DDL 提醒助手",
            title=title,
            msg=message,
            duration="long",
        )
        toast.set_audio(audio.Default, loop=False)
        if url:
            toast.add_actions(label="直达任务页面", launch=url)
        toast.show()
        return True, "Windows 桌面弹窗已发送"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Windows toast failed")
        return False, f"Windows 弹窗失败: {exc}"


def send_email(cfg: AppConfig, subject: str, body: str, url: str = "") -> tuple[bool, str]:
    """Send an email via SMTP SSL/TLS."""
    email_cfg = cfg.email
    if not email_cfg.enabled:
        return False, "QQ/SMTP 邮件推送未启用"
    if not (email_cfg.sender_email and email_cfg.auth_code and email_cfg.recipient_email):
        return False, "邮件发件人、授权码或收件人未配置完整"

    full_body = f"{body}\n\n直达链接：{url}" if url else body
    msg = MIMEText(full_body, "plain", "utf-8")
    msg["From"] = email_cfg.sender_email
    msg["To"] = email_cfg.recipient_email
    msg["Subject"] = Header(subject, "utf-8")

    try:
        if email_cfg.smtp_port == 465:
            with smtplib.SMTP_SSL(email_cfg.smtp_host, email_cfg.smtp_port, timeout=15) as smtp:
                smtp.login(email_cfg.sender_email, email_cfg.auth_code)
                smtp.sendmail(email_cfg.sender_email, [email_cfg.recipient_email], msg.as_string())
        else:
            with smtplib.SMTP(email_cfg.smtp_host, email_cfg.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                smtp.login(email_cfg.sender_email, email_cfg.auth_code)
                smtp.sendmail(email_cfg.sender_email, [email_cfg.recipient_email], msg.as_string())
        return True, "邮件发送成功"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send email")
        return False, f"邮件发送失败: {exc}"


def send_serverchan(cfg: AppConfig, title: str, desp: str, url: str = "") -> tuple[bool, str]:
    """Push a message via ServerChan (sctapi.ftqq.com)."""
    sc_cfg = cfg.serverchan
    if not sc_cfg.enabled:
        return False, "Server酱未启用"
    if not sc_cfg.sendkey:
        return False, "Server酱 SendKey 未配置"

    full_desp = f"{desp}\n\n[点击直达任务页面]({url})" if url else desp
    api_url = f"https://sctapi.ftqq.com/{sc_cfg.sendkey}.send"
    try:
        resp = requests.post(api_url, data={"title": title, "desp": full_desp}, timeout=15)
        data = resp.json()
        if resp.ok and data.get("code") == 0:
            return True, "Server酱推送成功"
        return False, f"Server酱返回异常: {data.get('message') or data}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send ServerChan notification")
        return False, f"Server酱推送失败: {exc}"


def send_wxpusher(cfg: AppConfig, title: str, content: str, url: str = "") -> tuple[bool, str]:
    """Push a message via WxPusher Simple-Push (SPT)."""
    wxp_cfg = cfg.wxpusher
    if not wxp_cfg.enabled:
        return False, "WxPusher 未启用"
    spt = wxp_cfg.spt.strip()
    if not spt:
        return False, "WxPusher SPT 令牌未配置"

    md_body = f"### {title}\n\n" + content.replace("\n", "\n\n")
    if url:
        md_body += f"\n\n[点击直达任务页面]({url})"

    payload: dict[str, object] = {
        "content": md_body,
        "summary": title[:100],
        "contentType": 3,
        "spt": spt,
    }
    if url:
        payload["url"] = url

    try:
        resp = requests.post(
            "https://wxpusher.zjiecode.com/api/send/message/simple-push",
            json=payload,
            timeout=15,
        )
        data = resp.json()
        if resp.ok and data.get("code") == 1000:
            items = data.get("data")
            if isinstance(items, list) and items and any(
                isinstance(item, dict) and item.get("code") != 1000 for item in items
            ):
                return False, f"WxPusher 推送异常: {items}"
            return True, "WxPusher 推送成功"
        return False, f"WxPusher 返回异常: {data.get('msg') or data}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send WxPusher notification")
        return False, f"WxPusher 推送失败: {exc}"


def send_pushplus(cfg: AppConfig, title: str, content: str, url: str = "") -> tuple[bool, str]:
    """Push a message via PushPlus (pushplus.plus/send)."""
    pp_cfg = cfg.pushplus
    if not pp_cfg.enabled:
        return False, "PushPlus 未启用"
    if not pp_cfg.token:
        return False, "PushPlus Token 未配置"

    md_body = content.replace("\n", "\n\n")
    if url:
        md_body += f"\n\n[点击直达任务页面]({url})"

    try:
        resp = requests.post(
            "https://www.pushplus.plus/send",
            json={
                "token": pp_cfg.token,
                "title": title,
                "content": md_body,
                "template": "markdown",
            },
            timeout=15,
        )
        data = resp.json()
        if resp.ok and data.get("code") == 200:
            return True, "PushPlus 推送成功"
        return False, f"PushPlus 返回异常: {data.get('msg') or data}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send PushPlus notification")
        return False, f"PushPlus 推送失败: {exc}"


def _resolve_bark_endpoint(server_url: str, device_key: str) -> tuple[str, str]:
    """Support bare device_key, full Bark URL, or pasted curl command containing a Bark URL."""
    raw_key = device_key.strip()
    base = (server_url.strip() or "https://api.day.app").rstrip("/")
    m_url = re.search(r"https?://[^\s'\"]+", raw_key)
    if m_url:
        parsed = urlparse(m_url.group(0))
        base = f"{parsed.scheme}://{parsed.netloc}"
        segments = [seg for seg in parsed.path.split("/") if seg]
        raw_key = segments[0] if segments else ""
    return f"{base}/push", raw_key


def send_bark(cfg: AppConfig, title: str, body: str, url: str = "") -> tuple[bool, str]:
    """Push an iOS notification via Bark (/push JSON API)."""
    bark_cfg = cfg.bark
    if not bark_cfg.enabled:
        return False, "Bark 未启用"
    push_url, key = _resolve_bark_endpoint(bark_cfg.server_url, bark_cfg.device_key)
    if not key:
        return False, "Bark Device Key 未配置"

    payload: dict[str, str] = {
        "device_key": key,
        "title": title,
        "body": body,
        "group": "课程DDL",
    }
    if url:
        payload["url"] = url

    try:
        resp = requests.post(push_url, json=payload, timeout=15)
        data = resp.json()
        if resp.ok and data.get("code") == 200:
            return True, "Bark 推送成功"
        return False, f"Bark 返回异常: {data.get('message') or data}"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to send Bark notification")
        return False, f"Bark 推送失败: {exc}"


def test_single_channel(cfg: AppConfig, channel: str) -> tuple[bool, str]:
    """Send a test message through a single specified notification channel."""
    title = "课程 DDL 提醒助手 - 通道测试"
    body = "如果你看到这条消息，说明该提醒通道已配置成功。"
    test_url = f"http://127.0.0.1:{cfg.web_port}"

    dispatchers = {
        "toast": lambda: send_windows_toast(title, body, url=test_url),
        "email": lambda: send_email(cfg, title, body, url=test_url),
        "serverchan": lambda: send_serverchan(cfg, title, body, url=test_url),
        "wxpusher": lambda: send_wxpusher(cfg, title, body, url=test_url),
        "pushplus": lambda: send_pushplus(cfg, title, body, url=test_url),
        "bark": lambda: send_bark(cfg, title, body, url=test_url),
    }
    fn = dispatchers.get(channel)
    if not fn:
        return False, f"未知推送通道: {channel}"
    return fn()


def notify_all_channels(cfg: AppConfig, title: str, body: str, url: str = "") -> list[tuple[str, bool, str]]:
    """Send notification to all enabled and configured channels."""
    results: list[tuple[str, bool, str]] = []

    if cfg.windows_toast_enabled and is_windows_toast_available():
        ok, msg = send_windows_toast(title, body, url=url)
        results.append(("toast", ok, msg))

    if cfg.email.enabled and cfg.email.sender_email and cfg.email.auth_code:
        ok, msg = send_email(cfg, title, body, url=url)
        results.append(("email", ok, msg))

    if cfg.serverchan.enabled and cfg.serverchan.sendkey:
        ok, msg = send_serverchan(cfg, title, body, url=url)
        results.append(("serverchan", ok, msg))

    if cfg.wxpusher.enabled and cfg.wxpusher.spt:
        ok, msg = send_wxpusher(cfg, title, body, url=url)
        results.append(("wxpusher", ok, msg))

    if cfg.pushplus.enabled and cfg.pushplus.token:
        ok, msg = send_pushplus(cfg, title, body, url=url)
        results.append(("pushplus", ok, msg))

    if cfg.bark.enabled and cfg.bark.device_key:
        ok, msg = send_bark(cfg, title, body, url=url)
        results.append(("bark", ok, msg))

    return results


def dispatch_deadline_alerts(
    tasks: list[TaskItem],
    cfg: AppConfig,
    storage: Storage,
) -> int:
    """Evaluate pending tasks against thresholds and dispatch new alerts."""
    now = datetime.now()
    thresholds = sorted(cfg.alert_thresholds_hours)
    dispatched = 0

    for task in tasks:
        if task.status != "pending":
            continue
        remaining_hours = (task.deadline - now).total_seconds() / 3600.0
        if remaining_hours <= 0:
            continue

        crossed = [t for t in thresholds if remaining_hours <= t]
        if not crossed:
            continue
        target_threshold = crossed[0]
        if storage.has_alert_sent(task.unique_key, target_threshold):
            continue

        platform_cn = PLATFORM_NAMES.get(task.platform, task.platform)
        type_cn = TASK_TYPE_NAMES.get(task.task_type, task.task_type)
        title = f"[{platform_cn}] {type_cn}即将截止（剩余约 {remaining_hours:.1f} 小时）"
        body = (
            f"课程：{task.course_name}\n"
            f"任务：{task.title}\n"
            f"截止时间：{task.deadline.strftime('%Y-%m-%d %H:%M')}"
        )
        notify_all_channels(cfg, title, body, url=task.url)
        storage.mark_alert_sent(task.unique_key, target_threshold)
        dispatched += 1

    return dispatched
