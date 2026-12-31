"""Fetcher for China University MOOC (icourse163.org)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from playwright.sync_api import BrowserContext, Response

from ..models import TaskItem, TaskStatus, TaskType
from .base import BasePlatformFetcher, LoginRequiredError

logger = logging.getLogger(__name__)

MOOC_HOME_URL = "https://www.icourse163.org/home.htm#/home/course"
MOOC_LOGIN_URL = "https://www.icourse163.org/"


def _ms_to_dt(value: Any) -> datetime | None:
    """Convert a millisecond epoch timestamp to local datetime."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    ts = value / 1000.0 if value > 1e12 else float(value)
    return datetime.fromtimestamp(ts)


def _extract_csrf_key(context: BrowserContext) -> str:
    """Read NTESSTUDYSI cookie used as csrfKey by icourse163 RPCs."""
    for cookie in context.cookies("https://www.icourse163.org"):
        if cookie.get("name") == "NTESSTUDYSI" and cookie.get("value"):
            return str(cookie["value"])
    return ""


def _ensure_study_sess(context: BrowserContext) -> bool:
    """Ensure STUDY_SESS exists on .icourse163.org, mirroring from sibling NetEase domains if needed."""
    all_cookies = context.cookies()
    if any(
        c.get("name") == "STUDY_SESS" and c.get("domain") == ".icourse163.org" and c.get("value")
        for c in all_cookies
    ):
        return True

    to_add: list[dict[str, Any]] = []
    for key in ("STUDY_SESS", "STUDY_INFO"):
        donor = next(
            (
                c
                for c in all_cookies
                if c.get("name") == key
                and c.get("domain") in (".icourse163.com", ".icourse163.cn", ".study.163.com")
                and c.get("value")
            ),
            None,
        )
        if donor:
            cloned = dict(donor)
            cloned["domain"] = ".icourse163.org"
            to_add.append(cloned)
    if to_add:
        context.add_cookies(to_add)
        return True
    return False


def _parse_status(item: dict[str, Any], *, view_status: int | None = None) -> TaskStatus:
    """Infer whether a task is already submitted/finished."""
    if item.get("submitted") is True or item.get("finished") is True:
        return "submitted"
    used_tries = item.get("usedTryCount")
    if isinstance(used_tries, int) and used_tries > 0:
        return "submitted"
    if item.get("testStatus") in (1, 2):
        return "submitted"
    if view_status in (3, 5):
        return "submitted"
    return "pending"


def _parse_exam_status(exam: dict[str, Any]) -> TaskStatus:
    """Infer whether a MOOC exam (objective + optional subjective) is submitted."""
    obj_vo = exam.get("objectTestVo") if isinstance(exam.get("objectTestVo"), dict) else None
    sub_vo = exam.get("subjectTestVo") if isinstance(exam.get("subjectTestVo"), dict) else None
    if obj_vo or sub_vo:
        obj_done = not obj_vo or (obj_vo.get("usedTryCount") or 0) > 0
        sub_done = not sub_vo or (sub_vo.get("usedTryCount") or 0) > 0
        if obj_done and sub_done:
            return "submitted"
    return _parse_status(exam)


def _build_course_base_url(course: dict[str, Any], term_id: int) -> str:
    """Build base learning URL for a MOOC or SPOC course."""
    course_id = course.get("id") or (course.get("termPanel") or {}).get("courseId") or ""
    school_short = ((course.get("schoolPanel") or {}).get("shortName") or "").strip()
    course_type = course.get("courseType")
    route_prefix = "spoc/learn" if course_type == 2 else "learn"
    slug = f"{school_short}-{course_id}" if school_short and course_id else str(course_id or f"tid-{term_id}")
    return f"https://www.icourse163.org/{route_prefix}/{slug}?tid={term_id}"


def _build_exam_url(base_url: str, exam: dict[str, Any]) -> str:
    """Build direct jump URL for an exam (objective paper, subjective paper, or exam list)."""
    obj_vo = exam.get("objectTestVo") if isinstance(exam.get("objectTestVo"), dict) else None
    sub_vo = exam.get("subjectTestVo") if isinstance(exam.get("subjectTestVo"), dict) else None
    obj_id = exam.get("objectTestId") or (obj_vo or {}).get("id")
    sub_id = exam.get("subjectTestId") or (sub_vo or {}).get("id")

    if obj_id and (not obj_vo or (obj_vo.get("usedTryCount") or 0) == 0):
        return f"{base_url}#/learn/examObject?id={obj_id}"
    if sub_id and (not sub_vo or (sub_vo.get("usedTryCount") or 0) == 0):
        return f"{base_url}#/learn/examSubject?id={sub_id}"
    if obj_id:
        return f"{base_url}#/learn/examObject?id={obj_id}"
    return f"{base_url}#/learn/examlist"


class MoocFetcher(BasePlatformFetcher):
    """Fetch homework, quizzes, exams, and peer-reviews from icourse163.org."""

    platform = "mooc"
    display_name = "中国大学MOOC"
    login_url = MOOC_LOGIN_URL

    def __init__(self) -> None:
        self.discovered_courses: set[str] = set()

    def fetch_tasks(self, context: BrowserContext) -> list[TaskItem]:
        self.discovered_courses = set()
        page = context.pages[0] if context.pages else context.new_page()
        captured_courses: list[dict[str, Any]] = []

        def on_response(resp: Response) -> None:
            if "getMyLearnedCoursePanelList.rpc" not in resp.url:
                return
            try:
                payload = resp.json()
                result = payload.get("result") or {}
                rows = result.get("result") or result.get("list") or []
                if isinstance(rows, list):
                    captured_courses.extend(rows)
            except Exception:  # noqa: BLE001
                logger.debug("Failed to parse MOOC course panel response")

        page.on("response", on_response)
        try:
            page.goto(MOOC_HOME_URL, wait_until="domcontentloaded", timeout=30000)
            for _ in range(16):
                if captured_courses or "login" in page.url.lower():
                    break
                page.wait_for_timeout(500)
        finally:
            page.remove_listener("response", on_response)

        csrf_key = _extract_csrf_key(context)
        if not csrf_key or not _ensure_study_sess(context) or "login" in page.url.lower():
            raise LoginRequiredError("未检测到有效的中国大学MOOC登录态 (STUDY_SESS)，请重新登录")

        # Always fetch full pages (MOOC + SPOC) via RPC to ensure we don't stop at first 8 cards
        rpc_courses = self._fetch_courses_via_rpc(page, csrf_key)
        if rpc_courses:
            captured_courses = rpc_courses

        if not captured_courses:
            raise LoginRequiredError("未能获取到任何MOOC在学课程，登录态可能已过期，请重新登录")

        now = datetime.now()
        tasks: list[TaskItem] = []
        seen_terms: set[int] = set()
        for course in captured_courses:
            term_id = (course.get("termPanel") or {}).get("id") or course.get("termId") or course.get("id")
            course_name = str(course.get("name") or course.get("courseName") or "未知课程").strip()
            term_end = _ms_to_dt((course.get("termPanel") or {}).get("endTime"))
            if term_end and (now - term_end).days > 30:
                continue
            if not term_id or int(term_id) in seen_terms:
                continue
            seen_terms.add(int(term_id))
            self.discovered_courses.add(course_name)

            base_url = _build_course_base_url(course, int(term_id))
            term_dto = self._fetch_term_dto(page, csrf_key, int(term_id))
            if term_dto:
                tasks.extend(self._parse_term_dto(int(term_id), course_name, base_url, term_dto, now))

        return tasks

    def _fetch_courses_via_rpc(self, page: Any, csrf_key: str) -> list[dict[str, Any]]:
        """Fetch MOOC (courseType=1) and SPOC (courseType=2) enrolled courses."""
        url = (
            "https://www.icourse163.org/web/j/"
            f"learnerCourseRpcBean.getMyLearnedCoursePanelList.rpc?csrfKey={csrf_key}"
        )
        courses: list[dict[str, Any]] = []
        for course_type in (1, 2):
            data = page.evaluate(
                """async ({ url, courseType }) => {
                    const res = await fetch(url, {
                        method: 'POST',
                        credentials: 'include',
                        headers: { 'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8' },
                        body: `type=30&p=1&psize=30&courseType=${courseType}`
                    });
                    return await res.json();
                }""",
                {"url": url, "courseType": course_type},
            )
            if data.get("code") == 0:
                rows = (data.get("result") or {}).get("result") or []
                courses.extend(rows)
        return courses

    def _fetch_term_dto(self, page: Any, csrf_key: str, term_id: int) -> dict[str, Any] | None:
        """Fetch full term DTO containing chapters, exams, and homeworks."""
        url = (
            "https://www.icourse163.org/web/j/"
            f"courseBean.getLastLearnedMocTermDto.rpc?csrfKey={csrf_key}"
        )
        data = page.evaluate(
            """async ({ url, termId }) => {
                const res = await fetch(url, {
                    method: 'POST',
                    credentials: 'include',
                    headers: { 'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8' },
                    body: 'termId=' + encodeURIComponent(String(termId))
                });
                return await res.json();
            }""",
            {"url": url, "termId": term_id},
        )
        if data.get("code") != 0:
            logger.warning("Failed to fetch termId=%s: %s", term_id, data.get("message"))
            return None
        return (data.get("result") or {}).get("mocTermDto")

    def _parse_term_dto(
        self,
        term_id: int,
        course_name: str,
        base_url: str,
        dto: dict[str, Any],
        now: datetime,
    ) -> list[TaskItem]:
        """Extract upcoming deadlines with direct URLs from mocTermDto."""
        items: list[TaskItem] = []

        # 1. Exams / Tests
        for exam in dto.get("exams") or []:
            dl = _ms_to_dt(exam.get("deadline") or exam.get("endTime"))
            if not dl or dl < now:
                continue
            eid = exam.get("objectTestId") or exam.get("id")
            items.append(
                TaskItem(
                    platform="mooc",
                    raw_id=f"exam-{term_id}-{eid}",
                    course_name=course_name,
                    title=str(exam.get("name") or exam.get("title") or "测验/考试"),
                    task_type="exam",
                    deadline=dl,
                    status=_parse_exam_status(exam),
                    url=_build_exam_url(base_url, exam),
                )
            )

        # 2. Chapters -> homeworks, quizs, lessons/units
        for chapter in dto.get("chapters") or []:
            for hw in chapter.get("homeworks") or []:
                items.extend(
                    self._parse_assessment_obj(term_id, course_name, base_url, hw, "homework", now)
                )
            for qz in chapter.get("quizs") or []:
                items.extend(
                    self._parse_assessment_obj(term_id, course_name, base_url, qz, "quiz", now)
                )
            for lesson in chapter.get("lessons") or []:
                for unit in lesson.get("units") or []:
                    items.extend(self._parse_unit(term_id, course_name, base_url, unit, now))

        # 3. Top-level homeworks if present
        for hw in dto.get("homeworks") or []:
            items.extend(
                self._parse_assessment_obj(term_id, course_name, base_url, hw, "homework", now)
            )

        return items

    def _parse_assessment_obj(
        self,
        term_id: int,
        course_name: str,
        base_url: str,
        obj: dict[str, Any],
        task_type: TaskType,
        now: datetime,
    ) -> list[TaskItem]:
        """Parse a chapter homework or quiz DTO with direct jump URL and peer-review filter."""
        items: list[TaskItem] = []
        test_meta = obj.get("test") if isinstance(obj.get("test"), dict) else {}
        test_id = test_meta.get("id") or obj.get("contentId") or obj.get("id")
        oid = obj.get("id") or test_id
        title = str(obj.get("name") or test_meta.get("name") or "课程任务")

        if task_type == "homework":
            direct_url = f"{base_url}#/learn/hw?id={test_id}" if test_id else f"{base_url}#/learn/testlist"
        else:
            direct_url = f"{base_url}#/learn/quiz?id={test_id}" if test_id else f"{base_url}#/learn/testlist"

        view_status = obj.get("viewStatus")
        hw_status = _parse_status(test_meta or obj, view_status=view_status)

        dl = _ms_to_dt(
            test_meta.get("deadline")
            or obj.get("testDeadline")
            or obj.get("submitEndTime")
            or obj.get("deadline")
            or obj.get("endTime")
        )
        if dl and dl >= now:
            items.append(
                TaskItem(
                    platform="mooc",
                    raw_id=f"{task_type}-{term_id}-{oid}",
                    course_name=course_name,
                    title=title,
                    task_type=task_type,
                    deadline=dl,
                    status=hw_status,
                    url=direct_url,
                )
            )

        # Peer review only applies after the student has submitted the homework (hw_status == "submitted").
        # viewStatus == 5 indicates >= 5 peer reviews completed.
        eval_dl = _ms_to_dt(test_meta.get("evaluateEnd") or obj.get("evaluateEndTime"))
        if task_type == "homework" and eval_dl and eval_dl >= now and hw_status == "submitted":
            eval_status: TaskStatus = "submitted" if view_status == 5 else "pending"
            items.append(
                TaskItem(
                    platform="mooc",
                    raw_id=f"eval-{term_id}-{oid}",
                    course_name=course_name,
                    title=f"{title}（互评）",
                    task_type="peer_review",
                    deadline=eval_dl,
                    status=eval_status,
                    url=direct_url,
                )
            )
        return items

    def _parse_unit(
        self,
        term_id: int,
        course_name: str,
        base_url: str,
        unit: dict[str, Any],
        now: datetime,
    ) -> list[TaskItem]:
        """Parse a single lesson unit for discussion/quiz/homework deadlines."""
        items: list[TaskItem] = []
        content_type = unit.get("contentType")
        type_map: dict[int, TaskType] = {
            4: "discussion",
            5: "quiz",
            6: "homework",
        }
        task_type = type_map.get(content_type)
        if not task_type:
            return items

        uid = unit.get("id") or unit.get("contentId")
        content_id = unit.get("contentId") or uid
        title = str(unit.get("name") or unit.get("title") or "课程任务")
        dl = _ms_to_dt(
            unit.get("deadline")
            or unit.get("endTime")
            or (unit.get("test") or {}).get("deadline")
            or (unit.get("homework") or {}).get("submitEndTime")
        )
        if task_type == "homework":
            direct_url = f"{base_url}#/learn/hw?id={content_id}"
        elif task_type == "quiz":
            direct_url = f"{base_url}#/learn/quiz?id={content_id}"
        else:
            direct_url = f"{base_url}#/learn/forumindex"

        if dl and dl >= now:
            items.append(
                TaskItem(
                    platform="mooc",
                    raw_id=f"unit-{term_id}-{uid}",
                    course_name=course_name,
                    title=title,
                    task_type=task_type,
                    deadline=dl,
                    status=_parse_status(unit),
                    url=direct_url,
                )
            )
        return items
