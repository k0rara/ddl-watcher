"""Main entrypoint: scheduler, local web dashboard, and Windows system tray."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
import webbrowser
from typing import Iterable

from apscheduler.schedulers.background import BackgroundScheduler

try:
    from PIL import Image, ImageDraw
    import pystray
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    pystray = None  # type: ignore[assignment]

from .browser import open_platform_context, run_interactive_login
from .config import DATA_DIR, load_config
from .notifier import PLATFORM_NAMES, dispatch_deadline_alerts, notify_all_channels
from .platforms.base import BasePlatformFetcher, LoginRequiredError
from .platforms.mooc import MoocFetcher
from .platforms.xuexitong import XuexitongFetcher
from .platforms.yuketang import YuketangFetcher
from .storage import Storage
from .web_ui import create_web_app

DATA_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(DATA_DIR / "app.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


def _create_tray_image() -> Image.Image:
    """Draw a minimal tray icon."""
    img = Image.new("RGB", (64, 64), color=(9, 105, 218))
    draw = ImageDraw.Draw(img)
    draw.ellipse((14, 14, 50, 50), fill=(255, 255, 255))
    draw.rectangle((30, 20, 34, 35), fill=(9, 105, 218))
    draw.rectangle((30, 32, 42, 36), fill=(9, 105, 218))
    return img


class DDLWatcherApp:
    """Coordinates fetchers, scheduler, web UI, and system tray."""

    def __init__(self, fetchers: Iterable[BasePlatformFetcher]) -> None:
        self.fetchers = {f.platform: f for f in fetchers}
        self.storage = Storage()
        self.cfg = load_config()
        self._poll_lock = threading.Lock()
        self._active_logins: set[str] = set()
        self.is_polling: bool = False
        self.polling_platform: str = ""
        self.scheduler = BackgroundScheduler()

    def get_runtime_status(self) -> dict:
        """Return live polling and login window state for Web UI polling."""
        return {
            "is_polling": self.is_polling,
            "polling_platform": self.polling_platform,
            "active_logins": sorted(self._active_logins),
        }

    def reschedule_poll(self, interval_minutes: int) -> None:
        """Update background polling interval dynamically."""
        if self.scheduler.running:
            self.scheduler.add_job(
                self.check_all_platforms,
                "interval",
                minutes=max(5, interval_minutes),
                id="poll_all",
                replace_existing=True,
            )

    def check_platforms(self, target_platforms: list[str] | None = None) -> None:
        """Poll specified (or all) platforms sequentially under a lock."""
        if not self._poll_lock.acquire(blocking=False):
            logger.info("Poll already in progress, skipping")
            return
        self.is_polling = True
        try:
            self.cfg = load_config()
            targets = target_platforms or list(self.fetchers.keys())
            for platform_id in targets:
                fetcher = self.fetchers.get(platform_id)
                if not fetcher:
                    continue
                if platform_id in self._active_logins:
                    logger.info("Skipping %s because login window is currently open", platform_id)
                    continue
                self.polling_platform = PLATFORM_NAMES.get(platform_id, platform_id)
                try:
                    with open_platform_context(platform_id, headless=True) as ctx:
                        tasks = fetcher.fetch_tasks(ctx)
                    self.storage.upsert_platform_tasks(platform_id, tasks)
                    course_names = set(getattr(fetcher, "discovered_courses", set())) | {
                        t.course_name for t in tasks
                    }
                    self.storage.sync_courses_from_tasks(platform_id, course_names)
                    pending_cnt = sum(1 for t in tasks if t.status == "pending")
                    self.storage.set_platform_state(
                        platform_id,
                        "ok",
                        f"已发现 {len(course_names)} 门课程 · {pending_cnt} 条待办",
                    )
                except LoginRequiredError as exc:
                    logger.warning("%s login required: %s", platform_id, exc)
                    self.storage.set_platform_state(platform_id, "login_required", str(exc))
                    notify_all_channels(
                        self.cfg,
                        f"[{PLATFORM_NAMES[platform_id]}] 登录态已失效",
                        "请打开 DDL 看板点击该平台的“扫码/网页登录”重新登录。",
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Error fetching %s", platform_id)
                    self.storage.set_platform_state(platform_id, "error", str(exc))

            # Evaluate alerts against all stored active tasks
            from datetime import datetime
            from .models import TaskItem

            deselected = self.storage.get_deselected_courses()
            stored_items = [
                TaskItem(
                    platform=row["platform"],
                    raw_id=row["raw_id"],
                    course_name=row["course_name"],
                    title=row["title"],
                    task_type=row["task_type"],
                    deadline=datetime.fromisoformat(row["deadline"]),
                    status=row["status"],
                    url=row["url"],
                )
                for row in self.storage.list_tasks()
                if (row["platform"], row["course_name"]) not in deselected
            ]
            sent = dispatch_deadline_alerts(stored_items, self.cfg, self.storage)
            logger.info("Poll complete: %d active tasks, %d new alerts sent", len(stored_items), sent)
        finally:
            self.polling_platform = ""
            self.is_polling = False
            self._poll_lock.release()

    def check_all_platforms(self) -> None:
        """Poll all registered platforms."""
        self.check_platforms(None)

    def check_single_platform(self, platform_id: str) -> None:
        """Poll a single platform."""
        self.check_platforms([platform_id])

    def login_platform(self, platform_id: str) -> None:
        """Open interactive browser window for the specified platform."""
        fetcher = self.fetchers.get(platform_id)
        if not fetcher or platform_id in self._active_logins:
            return
        self._active_logins.add(platform_id)
        try:
            run_interactive_login(platform_id, fetcher.login_url)
        finally:
            self._active_logins.discard(platform_id)
        self.check_single_platform(platform_id)

    def run(self) -> None:
        """Start web server, scheduler, and system tray (or headless loop on Linux/Docker)."""
        web_host = os.environ.get("DDL_WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
        web_port = int(os.environ.get("DDL_WEB_PORT", str(self.cfg.web_port)))
        headless_mode = (
            os.environ.get("DDL_HEADLESS", "").strip().lower() in ("1", "true", "yes")
            or sys.platform != "win32"
            or pystray is None
        )

        web_app = create_web_app(
            storage=self.storage,
            on_check_now=self.check_all_platforms,
            on_login=self.login_platform,
            on_check_single=self.check_single_platform,
            get_runtime_status=self.get_runtime_status,
            on_reschedule=self.reschedule_poll,
        )
        threading.Thread(
            target=lambda: web_app.run(
                host=web_host,
                port=web_port,
                debug=False,
                use_reloader=False,
            ),
            daemon=True,
        ).start()

        self.scheduler.add_job(
            self.check_all_platforms,
            "interval",
            minutes=self.cfg.poll_interval_minutes,
            id="poll_all",
            replace_existing=True,
        )
        self.scheduler.start()

        if headless_mode:
            logger.info("Running in headless server mode on http://%s:%d", web_host, web_port)
            try:
                while self.scheduler.running:
                    time.sleep(1)
            except KeyboardInterrupt:
                self.scheduler.shutdown(wait=False)
            return

        dashboard_url = f"http://127.0.0.1:{web_port}"

        def _make_login_cb(platform_id: str):
            def _cb(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
                threading.Thread(
                    target=self.login_platform, args=(platform_id,), daemon=True
                ).start()

            return _cb

        menu_items = [
            pystray.MenuItem(
                "打开 DDL 看板",
                lambda _icon, _item: webbrowser.open(dashboard_url),
                default=True,
            ),
            pystray.MenuItem(
                "立即巡检全部",
                lambda _icon, _item: threading.Thread(
                    target=self.check_all_platforms, daemon=True
                ).start(),
            ),
            pystray.Menu.SEPARATOR,
        ]
        for pid, pname in PLATFORM_NAMES.items():
            if pid in self.fetchers:
                menu_items.append(
                    pystray.MenuItem(f"登录：{pname}", _make_login_cb(pid))
                )
        menu_items.extend(
            [
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", lambda icon, _item: self._stop(icon)),
            ]
        )

        icon = pystray.Icon("ddl_watcher", _create_tray_image(), "课程 DDL 提醒助手", pystray.Menu(*menu_items))
        try:
            icon.run()
        except Exception:  # noqa: BLE001
            logger.exception("System tray failed to start; running in headless server mode")
            while self.scheduler.running:
                time.sleep(1)

    def _stop(self, icon: pystray.Icon) -> None:
        self.scheduler.shutdown(wait=False)
        icon.stop()


def _is_already_running(port: int) -> bool:
    """Check if another instance is already serving on the local dashboard port."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def main() -> None:
    """Application entrypoint."""
    cfg = load_config()
    dashboard_url = f"http://127.0.0.1:{cfg.web_port}"
    if _is_already_running(cfg.web_port):
        webbrowser.open(dashboard_url)
        return

    # Auto-open dashboard once Flask is ready when launched as standalone desktop app
    import sys

    if getattr(sys, "frozen", False):
        threading.Timer(1.5, lambda: webbrowser.open(dashboard_url)).start()

    app = DDLWatcherApp(fetchers=[MoocFetcher(), YuketangFetcher(), XuexitongFetcher()])
    app.run()


if __name__ == "__main__":
    main()
