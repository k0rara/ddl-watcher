"""Fetcher for Yuketang (yuketang.cn/v2/web/index)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from playwright.sync_api import BrowserContext, Response

from ..models import TaskItem, TaskStatus, TaskType
from .base import BasePlatformFetcher, LoginRequiredError

logger = logging.getLogger(__name__)

YUKETANG_HOME_URL = "https://www.yuketang.cn/v2/web/index"
YUKETANG_LOGIN_URL = "https://www.yuketang.cn/web"

ACTIVITY_TYPE_MAP: dict[int, TaskType] = {
    2: "courseware",
    4: "quiz",
    5: "exam",
    14: "discussion",
    15: "quiz",
    19: "homework",
    20: "exam",
}


def _ts_to_dt(value: Any) -> datetime | None:
    """Convert epoch timestamp (seconds or milliseconds) to local datetime."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    ts = value / 1000.0 if value > 1e12 else float(value)
    return datetime.fromtimestamp(ts)


def _infer_status(act: dict[str, Any]) -> TaskStatus:
    """Determine if a Yuketang activity/courseware is pending or already completed."""
    act_type = act.get("type")
    if act_type == 2:
        view = act.get("view")
        if isinstance(view, dict) and view.get("done") is True:
            return "submitted"
        return "pending"

    if act.get("is_finished") is True or act.get("has_finished") is True:
        return "submitted"
    if act.get("status") == 3 or act.get("score") is not None or act.get("submit_time"):
        return "submitted"
    if act.get("status") in (1, 2) and (act.get("score") is not None or act.get("submit_time")):
        return "submitted"
    return "pending"


def _build_direct_url(classroom_id: int, act: dict[str, Any]) -> str:
    """Build direct Yuketang jump URL for courseware homework, quiz, or log fallback."""
    act_type = act.get("type")
    cw_id = act.get("courseware_id")
    act_id = act.get("id")

    if act_type == 2 and cw_id and act_id:
        return f"https://www.yuketang.cn/v2/web/studentCards/{classroom_id}/{cw_id}/{act_id}/ppt"
    if act_type in (4, 15) and cw_id:
        return f"https://www.yuketang.cn/v2/web/quizSummary/{classroom_id}/{cw_id}"
    return f"https://www.yuketang.cn/v2/web/studentLog/{classroom_id}"


class YuketangFetcher(BasePlatformFetcher):
    """Fetch courseware homework, quizzes, and exams from yuketang.cn."""

    platform = "yuketang"
    display_name = "雨课堂"
    login_url = YUKETANG_LOGIN_URL

    def __init__(self) -> None:
        self.discovered_courses: set[str] = set()

    def fetch_tasks(self, context: BrowserContext) -> list[TaskItem]:
        self.discovered_courses = set()
        page = context.pages[0] if context.pages else context.new_page()
        captured_courses: list[dict[str, Any]] = []
        auth_failed = False

        def on_response(resp: Response) -> None:
            nonlocal auth_failed
            if "/v2/api/web/courses/list" not in resp.url or "identity=2" not in resp.url:
                return
            try:
                payload = resp.json()
                if payload.get("errcode") != 0:
                    auth_failed = True
                    return
                rows = (payload.get("data") or {}).get("list") or []
                if isinstance(rows, list):
                    captured_courses.extend(rows)
            except Exception:  # noqa: BLE001
                logger.debug("Failed to parse Yuketang courses response")

        page.on("response", on_response)
        try:
            page.goto(YUKETANG_HOME_URL, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)
        finally:
            page.remove_listener("response", on_response)

        if auth_failed or "login" in page.url.lower():
            raise LoginRequiredError("未检测到有效的雨课堂登录态，请重新扫码登录")

        if not captured_courses:
            captured_courses = self._fetch_courses(page)

        if not captured_courses:
            logger.info("No enrolled Yuketang courses found")
            return []

        now = datetime.now()
        tasks: list[TaskItem] = []
        for course in captured_courses:
            classroom_id = course.get("classroom_id")
            course_name = str(
                (course.get("course") or {}).get("name") or course.get("name") or "未知课程"
            ).strip()
            if not classroom_id:
                continue
            self.discovered_courses.add(course_name)
            activities = self._fetch_activities(page, int(classroom_id))
            tasks.extend(self._parse_activities(int(classroom_id), course_name, activities, now))

        return tasks

    def _fetch_courses(self, page: Any) -> list[dict[str, Any]]:
        """Explicit API call for student course list (identity=2)."""
        data = page.evaluate(
            """async () => {
                const res = await fetch('/v2/api/web/courses/list?identity=2', {
                    credentials: 'include',
                    headers: { 'xtbz': 'ykt' }
                });
                return await res.json();
            }"""
        )
        if data.get("errcode") != 0:
            raise LoginRequiredError(f"雨课堂登录态异常: {data.get('errmsg')}")
        return (data.get("data") or {}).get("list") or []

    def _fetch_activities(self, page: Any, classroom_id: int) -> list[dict[str, Any]]:
        """Fetch paginated learning logs for a classroom."""
        all_acts: list[dict[str, Any]] = []
        for page_idx in range(0, 5):
            data = page.evaluate(
                """async ({ cid, pageIdx }) => {
                    const url = `/v2/api/web/logs/learn/${cid}?actype=-1&page=${pageIdx}&offset=20&sort=-1`;
                    const res = await fetch(url, {
                        credentials: 'include',
                        headers: { 'xtbz': 'ykt', 'classroom-id': String(cid) }
                    });
                    return await res.json();
                }""",
                {"cid": classroom_id, "pageIdx": page_idx},
            )
            if data.get("errcode") != 0:
                break
            body = data.get("data") or {}
            acts = body.get("activities") or []
            all_acts.extend(acts)
            if not body.get("has_more"):
                break
        return all_acts

    def _parse_activities(
        self,
        classroom_id: int,
        course_name: str,
        activities: list[dict[str, Any]],
        now: datetime,
    ) -> list[TaskItem]:
        """Convert Yuketang activities (including type=2 courseware homework) into TaskItems."""
        items: list[TaskItem] = []

        for act in activities:
            act_type = act.get("type")
            task_type = ACTIVITY_TYPE_MAP.get(act_type)
            if not task_type:
                continue

            # Yuketang uses 'end' on type=2 courseware homework and 'deadline' on quizzes/exams.
            dl = _ts_to_dt(act.get("deadline") or act.get("end") or act.get("end_time"))
            if not dl or dl < now:
                continue

            aid = act.get("id") or act.get("courseware_id") or act.get("title")
            items.append(
                TaskItem(
                    platform="yuketang",
                    raw_id=f"ykt-{classroom_id}-{aid}",
                    course_name=course_name,
                    title=str(act.get("title") or "雨课堂任务"),
                    task_type=task_type,
                    deadline=dl,
                    status=_infer_status(act),
                    url=_build_direct_url(classroom_id, act),
                )
            )
        return items
