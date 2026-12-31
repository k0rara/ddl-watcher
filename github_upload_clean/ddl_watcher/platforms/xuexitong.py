"""Fetcher for Chaoxing Xuexitong (i.chaoxing.com / mooc1-api.chaoxing.com)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import BrowserContext

from ..models import TaskItem, TaskStatus, TaskType
from .base import BasePlatformFetcher, LoginRequiredError

logger = logging.getLogger(__name__)

XUEXI_LOGIN_URL = "https://i.chaoxing.com/"
XUEXI_WORK_URL = "https://mooc1-api.chaoxing.com/work/stu-work"
XUEXI_EXAM_URL = "https://mooc1-api.chaoxing.com/exam-ans/exam/phone/examcode"

_ABS_DT_RE = re.compile(
    r"(?:(\d{4})[-/])?(\d{1,2})[-/](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?"
)
_REL_DT_RE = re.compile(
    r"剩余\s*(?:(\d+)\s*天)?\s*(?:(\d+)\s*(?:小时|时))?\s*(?:(\d+)\s*分(?:钟)?)?"
)
_BOOK_COURSE_RE = re.compile(r"《([^》]+)》")


def parse_xuexitong_deadline(text: str, now: datetime | None = None) -> datetime | None:
    """Parse absolute or relative Chinese deadline text into datetime."""
    now = now or datetime.now()
    m_abs = _ABS_DT_RE.search(text)
    if m_abs:
        year = int(m_abs.group(1)) if m_abs.group(1) else now.year
        month = int(m_abs.group(2))
        day = int(m_abs.group(3))
        hour = int(m_abs.group(4))
        minute = int(m_abs.group(5))
        second = int(m_abs.group(6) or 0)
        dt = datetime(year, month, day, hour, minute, second)
        if not m_abs.group(1) and (now - dt).days > 180:
            dt = dt.replace(year=year + 1)
        return dt

    m_rel = _REL_DT_RE.search(text)
    if m_rel and any(m_rel.groups()):
        days = int(m_rel.group(1) or 0)
        hours = int(m_rel.group(2) or 0)
        minutes = int(m_rel.group(3) or 0)
        return now + timedelta(days=days, hours=hours, minutes=minutes)

    return None


def _has_auth_cookies(context: BrowserContext) -> bool:
    """Check whether core Chaoxing/Fanya session cookies exist on any domain."""
    names = {c.get("name") for c in context.cookies()}
    return "_uid" in names or "UID" in names or "vc3" in names


def _infer_status(text: str) -> TaskStatus:
    """Infer submission status from Chaoxing item text."""
    if any(k in text for k in ("已完成", "已提交", "待批阅", "已交", "已考")):
        return "submitted"
    if "已过期" in text or "已截止" in text:
        return "expired"
    return "pending"


def _extract_query_param(url: str, *keys: str) -> str:
    """Extract first matching query parameter from URL."""
    if not url:
        return ""
    qs = parse_qs(urlparse(url).query)
    for key in keys:
        vals = qs.get(key)
        if vals:
            return str(vals[0])
    return ""


def _extract_course_id_from_url(url: str) -> str:
    """Extract courseId query parameter from Chaoxing task data URL."""
    return _extract_query_param(url, "courseId", "courseid")


def _extract_raw_task_id(url: str, fallback: str) -> str:
    """Extract stable taskrefId/examId from Chaoxing task URL."""
    if url:
        qs = parse_qs(urlparse(url).query)
        for key in ("taskrefId", "workId", "examId", "id"):
            if qs.get(key):
                return f"{key}-{qs[key][0]}"
    return fallback


class XuexitongFetcher(BasePlatformFetcher):
    """Fetch upcoming homework and exams from Chaoxing Xuexitong."""

    platform = "xuexitong"
    display_name = "超星学习通"
    login_url = XUEXI_LOGIN_URL

    def __init__(self) -> None:
        self.discovered_courses: set[str] = set()

    def fetch_tasks(self, context: BrowserContext) -> list[TaskItem]:
        self.discovered_courses = set()
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(XUEXI_LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)

        if "passport2" in page.url or "login" in page.url.lower() or not _has_auth_cookies(context):
            raise LoginRequiredError("未检测到有效的超星学习通登录态，请重新扫码/账号登录")

        now = datetime.now()
        tasks: list[TaskItem] = []

        discovered_urls = page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a[href], li[data-url], [onclick]'));
                let workUrl = '';
                let examUrl = '';
                for (const el of links) {
                    const txt = (el.innerText || '').trim();
                    const href = el.getAttribute('href') || el.getAttribute('data-url') || '';
                    if (!workUrl && (txt === '作业' || href.includes('stu-work'))) {
                        if (href && !href.startsWith('javascript')) workUrl = new URL(href, location.href).href;
                    }
                    if (!examUrl && (txt === '考试' || href.includes('examcode'))) {
                        if (href && !href.startsWith('javascript')) examUrl = new URL(href, location.href).href;
                    }
                }
                return { workUrl, examUrl };
            }"""
        )

        work_url = discovered_urls.get("workUrl") or XUEXI_WORK_URL
        exam_url = discovered_urls.get("examUrl") or XUEXI_EXAM_URL

        work_resp = page.goto(work_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        work_html = page.content()
        work_status = work_resp.status if work_resp else 200
        if "passport2" in page.url or "login" in page.url.lower():
            raise LoginRequiredError("超星学习通作业页跳转到登录，请重新扫码/账号登录")
        if work_status == 403 or "没有权限访问这个页面" in work_html or page.title().strip() == "403":
            raise RuntimeError(
                "超星学习通返回 403 拒绝访问（云服务器机房 IP 可能被风控拦截，建议使用本地 Windows 运行）"
            )

        course_map, cpi_map = self._fetch_course_maps(page)
        self.discovered_courses.update(course_map.values())

        if "Sorry, Page Not Found" not in work_html:
            tasks.extend(self._scrape_current_page(page, work_url, "homework", now, course_map))

        exam_resp = page.goto(exam_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        exam_html = page.content()
        exam_status = exam_resp.status if exam_resp else 200
        if (
            exam_status != 403
            and "没有权限访问这个页面" not in exam_html
            and "Sorry, Page Not Found" not in exam_html
        ):
            tasks.extend(self._scrape_current_page(page, exam_url, "exam", now, course_map))

        # Upgrade mobile WebView URLs (which require App JSBridge) to PC web homework URLs
        self._resolve_pc_urls(page, tasks, cpi_map)

        for t in tasks:
            self.discovered_courses.add(t.course_name)

        return tasks

    def _fetch_course_maps(self, page: Any) -> tuple[dict[str, str], dict[str, str]]:
        """Fetch courseId -> full course name and courseId -> cpi mappings from backclazzdata."""
        data: dict[str, Any] | None = None
        api_url = "https://mooc1-api.chaoxing.com/mycourse/backclazzdata?view=json&rss=1"
        try:
            resp = page.context.request.get(api_url, timeout=15000)
            if resp.ok:
                data = resp.json()
        except Exception:  # noqa: BLE001
            data = None

        if not isinstance(data, dict):
            try:
                data = page.evaluate(
                    """async (url) => {
                        const r = await fetch(url, { credentials: 'include' });
                        return await r.json();
                    }""",
                    api_url,
                )
            except Exception:  # noqa: BLE001
                return {}, {}

        name_map: dict[str, str] = {}
        cpi_map: dict[str, str] = {}
        for ch in data.get("channelList") or []:
            cpi = ch.get("cpi")
            content = ch.get("content") or {}
            courses = (content.get("course") or {}).get("data") or []
            if courses and isinstance(courses[0], dict):
                cid = courses[0].get("id")
                cname = (courses[0].get("name") or "").strip()
                if cid and cname:
                    name_map[str(cid)] = cname
                if cid and cpi:
                    cpi_map[str(cid)] = str(cpi)
        return name_map, cpi_map

    def _resolve_pc_urls(self, page: Any, tasks: list[TaskItem], cpi_map: dict[str, str]) -> None:
        """Replace mobile-only mtaskmsgspecial URLs with new-UI PC Chaoxing (mooc2-ans v=2) URLs."""
        course_groups: dict[tuple[str, str], list[TaskItem]] = {}
        for t in tasks:
            if t.status != "pending":
                continue
            cid = _extract_query_param(t.url, "courseId", "courseid")
            clazz_id = _extract_query_param(t.url, "clazzId", "classId", "clazzid")
            if cid and clazz_id:
                course_groups.setdefault((cid, clazz_id), []).append(t)

        for (cid, clazz_id), group_tasks in course_groups.items():
            cpi = cpi_map.get(cid, "")
            middle_url = (
                f"https://mooc1-2.chaoxing.com/visit/stucoursemiddle"
                f"?courseid={cid}&clazzid={clazz_id}&vc=1"
                + (f"&cpi={cpi}" if cpi else "")
            )
            pc_v2_base = middle_url
            try:
                page.goto(middle_url, wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(1500)
                v2_href = page.evaluate(
                    """() => {
                        const a = Array.from(document.querySelectorAll('a[href]')).find(
                            el => (el.getAttribute('href') || '').includes('v=2') || (el.innerText || '').includes('体验新版')
                        );
                        return a ? a.href : '';
                    }"""
                )
                if v2_href:
                    page.goto(v2_href, wait_until="domcontentloaded", timeout=20000)
                    page.wait_for_timeout(1500)
                    if "mooc2-ans" in page.url:
                        pc_v2_base = page.url
            except Exception:  # noqa: BLE001
                logger.debug("PC v=2 URL resolution fallback for courseId=%s", cid)

            for t in group_tasks:
                target_url = pc_v2_base
                if "pageHeader=" in target_url:
                    header_val = "9" if t.task_type == "exam" else "8"
                    target_url = re.sub(r"pageHeader=\d+", f"pageHeader={header_val}", target_url)
                t.url = target_url

    def _scrape_current_page(
        self,
        page: Any,
        page_url: str,
        task_type: TaskType,
        now: datetime,
        course_map: dict[str, str],
    ) -> list[TaskItem]:
        """Extract task cards from rendered Chaoxing work/exam list DOM."""
        raw_cards: list[dict[str, str]] = page.evaluate(
            """() => {
                const selectors = [
                    'li[data]', '.ulDiv li', '.bottomList li',
                    '.work-list li', '.exam-list li', '.list-item'
                ];
                let nodes = [];
                for (const sel of selectors) {
                    const found = Array.from(document.querySelectorAll(sel));
                    if (found.length > 0) {
                        nodes = found;
                        break;
                    }
                }
                return nodes.map((el, idx) => {
                    const titleEl = el.querySelector('p, .tit, .title, h3, h4');
                    const linkEl = el.querySelector('a[href]');
                    const dataUrl = el.getAttribute('data') || el.getAttribute('data-url') || '';
                    return {
                        idx: String(idx),
                        dataAttr: dataUrl || el.getAttribute('data-id') || '',
                        title: titleEl ? titleEl.innerText.trim() : '',
                        course: '',
                        text: el.innerText.trim(),
                        href: (dataUrl.startsWith('http') ? dataUrl : '') || (linkEl ? linkEl.href : '')
                    };
                });
            }"""
        )
        return self.parse_cards(raw_cards, page_url, task_type, now, course_map=course_map)

    def parse_cards(
        self,
        raw_cards: list[dict[str, str]],
        fallback_url: str,
        task_type: TaskType,
        now: datetime,
        course_map: dict[str, str] | None = None,
    ) -> list[TaskItem]:
        """Parse extracted DOM card dicts into TaskItem instances with direct URLs."""
        course_map = course_map or {}
        items: list[TaskItem] = []
        for card in raw_cards:
            text = card.get("text") or ""
            dl = parse_xuexitong_deadline(text, now=now)
            if not dl or dl < now:
                continue

            status = _infer_status(text)
            title = (card.get("title") or (text.splitlines()[0] if text else "学习通任务")).strip()
            data_attr = card.get("dataAttr") or ""
            direct_url = card.get("href") or (data_attr if data_attr.startswith("http") else "") or fallback_url

            cid = _extract_course_id_from_url(direct_url)
            course_name = course_map.get(cid, "")
            if not course_name:
                m_book = _BOOK_COURSE_RE.search(text)
                course_name = m_book.group(1).strip() if m_book else (card.get("course") or "超星学习通课程").strip()

            fallback_id = f"{task_type}-{abs(hash((course_name, title)))}"
            raw_id = _extract_raw_task_id(direct_url, data_attr if not data_attr.startswith("http") else fallback_id)
            items.append(
                TaskItem(
                    platform="xuexitong",
                    raw_id=raw_id,
                    course_name=course_name,
                    title=title[:80],
                    task_type=task_type,
                    deadline=dl,
                    status=status,
                    url=direct_url,
                )
            )
        return items
