"""Persistent Playwright browser context manager with session-cookie preservation."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from playwright.sync_api import BrowserContext, Playwright, sync_playwright

from .config import PROFILES_DIR

logger = logging.getLogger(__name__)


def _state_path(platform: str) -> Path:
    return PROFILES_DIR / f"{platform}_state.json"


def _launch_persistent(
    pw: Playwright,
    profile_dir: Path,
    *,
    headless: bool,
) -> BrowserContext:
    """Launch persistent Edge context, falling back to Chromium if Edge is unavailable."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    common_args = [
        "--disable-blink-features=AutomationControlled",
    ]
    launch_kwargs: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": headless,
        "args": common_args,
    }
    if headless:
        launch_kwargs["viewport"] = {"width": 1280, "height": 800}
    else:
        launch_kwargs["no_viewport"] = True

    try:
        return pw.chromium.launch_persistent_context(
            channel="msedge",
            **launch_kwargs,
        )
    except Exception:  # noqa: BLE001
        logger.warning("msedge channel unavailable, falling back to bundled chromium")
        return pw.chromium.launch_persistent_context(**launch_kwargs)


def _normalize_platform_cookies(platform: str, cookies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure cross-domain SSO cookies (e.g. NetEase STUDY_SESS) cover main domain."""
    if platform != "mooc" or not cookies:
        return cookies

    has_org_sess = any(
        c.get("name") == "STUDY_SESS" and c.get("domain") == ".icourse163.org"
        for c in cookies
    )
    if has_org_sess:
        return cookies

    mirrored = list(cookies)
    for key in ("STUDY_SESS", "STUDY_INFO"):
        donor = next(
            (
                c
                for c in cookies
                if c.get("name") == key
                and c.get("domain") in (".icourse163.com", ".icourse163.cn", ".study.163.com")
                and c.get("value")
            ),
            None,
        )
        if donor:
            cloned = dict(donor)
            cloned["domain"] = ".icourse163.org"
            mirrored.append(cloned)
    return mirrored


def _restore_cookies(ctx: BrowserContext, platform: str) -> None:
    """Restore saved cookies (including session cookies) into the context."""
    state_file = _state_path(platform)
    if not state_file.exists():
        return
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        cookies = _normalize_platform_cookies(platform, data.get("cookies") or [])
        if cookies:
            ctx.add_cookies(cookies)
    except Exception:  # noqa: BLE001
        logger.warning("Failed to restore cookies for %s", platform)


def _safe_save_state(ctx: BrowserContext, platform: str) -> None:
    """Save storage_state without wiping out existing MOOC session cookies."""
    state_file = _state_path(platform)
    try:
        new_state = ctx.storage_state()
        if platform == "mooc" and state_file.exists():
            old_state = json.loads(state_file.read_text(encoding="utf-8"))
            old_cookies = old_state.get("cookies") or []
            new_cookies = new_state.get("cookies") or []
            new_has_sess = any(c.get("name") == "STUDY_SESS" for c in new_cookies)
            old_has_sess = any(c.get("name") == "STUDY_SESS" for c in old_cookies)
            if old_has_sess and not new_has_sess:
                return
            new_state["cookies"] = _normalize_platform_cookies(platform, new_cookies)
        state_file.write_text(
            json.dumps(new_state, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def open_platform_context(platform: str, *, headless: bool = True) -> Iterator[BrowserContext]:
    """Open a platform's persistent browser profile with restored session cookies."""
    profile_dir = PROFILES_DIR / platform
    with sync_playwright() as pw:
        ctx = _launch_persistent(pw, profile_dir, headless=headless)
        _restore_cookies(ctx, platform)
        try:
            yield ctx
        finally:
            _safe_save_state(ctx, platform)
            ctx.close()


def _safe_save_cookies_only(ctx: BrowserContext, platform: str) -> None:
    """Lightweight cookie-only snapshot during interactive login (zero DOM/UI interference)."""
    state_file = _state_path(platform)
    try:
        new_cookies = ctx.cookies()
        if platform == "mooc" and state_file.exists():
            old_state = json.loads(state_file.read_text(encoding="utf-8"))
            old_cookies = old_state.get("cookies") or []
            new_has_sess = any(c.get("name") == "STUDY_SESS" for c in new_cookies)
            old_has_sess = any(c.get("name") == "STUDY_SESS" for c in old_cookies)
            if old_has_sess and not new_has_sess:
                return
            new_cookies = _normalize_platform_cookies(platform, new_cookies)
        state_file.write_text(
            json.dumps({"cookies": new_cookies, "origins": []}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


def run_interactive_login(platform: str, login_url: str) -> None:
    """Open a visible browser window for QR/SSO login and snapshot session cookies."""
    profile_dir = PROFILES_DIR / platform
    state_file = _state_path(platform)
    state_file.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        ctx = _launch_persistent(pw, profile_dir, headless=False)
        _restore_cookies(ctx, platform)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(login_url, wait_until="domcontentloaded")

        ticks = 0
        while len(ctx.pages) > 0:
            try:
                ctx.pages[0].wait_for_timeout(500)
                ticks += 1
                if ticks % 6 == 0:
                    _safe_save_cookies_only(ctx, platform)
            except Exception:  # noqa: BLE001
                break
        _safe_save_cookies_only(ctx, platform)
        try:
            ctx.close()
        except Exception:  # noqa: BLE001
            pass
