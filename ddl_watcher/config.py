"""Configuration management for ddl-watcher."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = DATA_DIR / "config.json"
PROFILES_DIR = DATA_DIR / "profiles"
DB_PATH = DATA_DIR / "ddl.db"


@dataclass
class EmailConfig:
    enabled: bool = True
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    sender_email: str = ""
    auth_code: str = ""
    recipient_email: str = ""


@dataclass
class ServerChanConfig:
    enabled: bool = True
    sendkey: str = ""


@dataclass
class PushPlusConfig:
    enabled: bool = False
    token: str = ""


@dataclass
class BarkConfig:
    enabled: bool = False
    server_url: str = "https://api.day.app"
    device_key: str = ""


@dataclass
class FeishuConfig:
    enabled: bool = False
    webhook_url: str = ""
    secret: str = ""


@dataclass
class DingTalkConfig:
    enabled: bool = False
    webhook_url: str = ""
    secret: str = ""


@dataclass
class AppConfig:
    poll_interval_minutes: int = 60
    alert_thresholds_hours: list[int] = field(default_factory=lambda: [24, 6, 1])
    windows_toast_enabled: bool = True
    web_port: int = 18765
    email: EmailConfig = field(default_factory=EmailConfig)
    serverchan: ServerChanConfig = field(default_factory=ServerChanConfig)
    pushplus: PushPlusConfig = field(default_factory=PushPlusConfig)
    bark: BarkConfig = field(default_factory=BarkConfig)
    feishu: FeishuConfig = field(default_factory=FeishuConfig)
    dingtalk: DingTalkConfig = field(default_factory=DingTalkConfig)


def load_config() -> AppConfig:
    """Load configuration from disk, creating or upgrading defaults seamlessly."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg

    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    email_raw = raw.get("email", {})
    sc_raw = raw.get("serverchan", {})
    pp_raw = raw.get("pushplus", {})
    bark_raw = raw.get("bark", {})
    fs_raw = raw.get("feishu", {})
    dt_raw = raw.get("dingtalk", {})

    return AppConfig(
        poll_interval_minutes=int(raw.get("poll_interval_minutes", 60)),
        alert_thresholds_hours=list(raw.get("alert_thresholds_hours", [24, 6, 1])),
        windows_toast_enabled=bool(raw.get("windows_toast_enabled", True)),
        web_port=int(raw.get("web_port", 18765)),
        email=EmailConfig(
            enabled=bool(email_raw.get("enabled", True)),
            smtp_host=str(email_raw.get("smtp_host", "smtp.qq.com")),
            smtp_port=int(email_raw.get("smtp_port", 465)),
            sender_email=str(email_raw.get("sender_email", "")),
            auth_code=str(email_raw.get("auth_code", "")),
            recipient_email=str(email_raw.get("recipient_email", "")),
        ),
        serverchan=ServerChanConfig(
            enabled=bool(sc_raw.get("enabled", True)),
            sendkey=str(sc_raw.get("sendkey", "")),
        ),
        pushplus=PushPlusConfig(
            enabled=bool(pp_raw.get("enabled", False)),
            token=str(pp_raw.get("token", "")),
        ),
        bark=BarkConfig(
            enabled=bool(bark_raw.get("enabled", False)),
            server_url=str(bark_raw.get("server_url", "https://api.day.app") or "https://api.day.app"),
            device_key=str(bark_raw.get("device_key", "")),
        ),
        feishu=FeishuConfig(
            enabled=bool(fs_raw.get("enabled", False)),
            webhook_url=str(fs_raw.get("webhook_url", "")),
            secret=str(fs_raw.get("secret", "")),
        ),
        dingtalk=DingTalkConfig(
            enabled=bool(dt_raw.get("enabled", False)),
            webhook_url=str(dt_raw.get("webhook_url", "")),
            secret=str(dt_raw.get("secret", "")),
        ),
    )


def save_config(cfg: AppConfig) -> None:
    """Persist configuration to disk."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
