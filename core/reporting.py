"""Markdown and HTML report generation with priority sorting and badges."""

from __future__ import annotations

import html as html_module
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from zoneinfo import ZoneInfo

try:
    NAIROBI = ZoneInfo("Africa/Nairobi")
except Exception:  # pragma: no cover
    from datetime import timedelta
    NAIROBI = timezone(timedelta(hours=3))

from core.models import OpportunityItem

CATEGORY_SECTIONS = [
    ("Events", "Funded Events and Sponsored Travel"),
    ("GitHub Bounty", "GitHub Bounties"),
    ("Open-Source Bounty", "Open-Source Bounties"),
    ("Cybersecurity", "Security Bug Bounty Programs"),
    ("Remote Job", "Remote QA and Backend Jobs"),
    ("Kenya Job", "Kenyan Technology Jobs"),
    ("Grant", "Grants and Fellowships"),
    ("Crowdtesting", "Crowdtesting Dashboard Check"),
]


def format_nairobi(dt: Optional[datetime], with_time: bool = True) -> str:
    if dt is None:
        return "Not stated"
    local = dt.astimezone(NAIROBI)
    return local.strftime("%d %b %Y %H:%M EAT" if with_time else "%d %b %Y")


def days_until(dt: Optional[datetime]) -> Optional[int]:
    if dt is None:
        return None
    now = datetime.now(timezone.utc)
    return (dt - now).days


def badges_for(item: OpportunityItem) -> list[str]:
    badges: list[str] = []
    meta = item.metadata or {}
    if item.category == "Events" and item.funding_benefits:
        badges.append("FUNDED TRAVEL")
    if item.kenya_eligible is True:
        badges.append("KENYA ELIGIBLE")
    if meta.get("nairobi_event"):
        badges.append("NAIROBI EVENT")
    if item.compensation_type.value == "bounty" and (item.reward_amount or 0) >= 500:
        badges.append("HIGH BOUNTY")
    if item.category == "Remote Job" and any(
        s.lower() in ("qa", "sdet", "test automation", "playwright") for s in item.required_skills
    ):
        badges.append("REMOTE QA")
    if item.category == "Kenya Job" and "backend" in item.title.lower():
        badges.append("BACKEND JOB")
    if item.category == "Cybersecurity":
        badges.append("CYBERSECURITY")
    if item.category == "Grant":
        badges.append("GRANT")
    if days_until(item.application_deadline) is not None and 0 <= days_until(item.application_deadline) <= 7:
        badges.append("DEADLINE SOON")
    if item.metadata.get("is_new"):
        badges.append("NEW OPPORTUNITY")
    return badges


def verification_emoji(status: str) -> str:
    return {
        "verified": "[VERIFIED]",
        "partially_verified": "[PARTIALLY VERIFIED]",
        "unverified": "[UNVERIFIED]",
        "expired": "[EXPIRED]",
        "withdrawn": "[WITHDRAWN]",
    }.get(status, "[UNVERIFIED]")


class ReportBuilder:
    def __init__(self, report_dir: Path) -> None:
        self.report_dir = report_dir
        self.archive_dir = report_dir / "archive"
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "templates").mkdir(parents=True, exist_ok=True)

    # -- markdown --------------------------------------------------------------
    def build_markdown(
        self,
        new_items: list[OpportunityItem],
        scored_items: list[OpportunityItem],
        run_summary: dict[str, Any],
        updates: list[dict[str, Any]],
        failed_collectors: list[str],
    ) -> str:
        now_text = format_nairobi(datetime.now(timezone.utc))
        lines: list[str] = []
        lines.append("# ScoutBot Opportunity Digest")
        lines.append("")
        lines.append(f"*Generated {now_text} - {run_summary.get('sources_checked', 0)} sources checked*")
        lines.append("")
        if failed_collectors:
            lines.append(f"**Failed collectors:** {', '.join(failed_collectors)}")
            lines.append("")

        # 1. Executive summary
        high_priority = [i for i in scored_items if (i.priority_score or 0) >= 75]
        kenya = [i for i in scored_items if i.kenya_eligible is True]
        urgent = sorted(
            [i for i in scored_items if i.application_deadline
             and 0 <= days_until(i.application_deadline) <= 7],
            key=lambda i: i.application_deadline,
        )
        lines.append("## 1. Executive Summary")
        lines.append("")
        lines.append(f"- New opportunities this run: **{len(new_items)}**")
        lines.append(f"- High-priority matches: **{len(high_priority)}**")
        lines.append(f"- Kenya-eligible: **{len(kenya)}**")
        lines.append(f"- Updated listings: **{len(updates)}**")
        lines.append(f"- Urgent deadlines (7 days): **{len(urgent)}**")
        lines.append("")

        def section(title: str, items: list[OpportunityItem], number: str | None = None) -> None:
            heading = f"## {number}. {title}" if number else f"## {title}"
            lines.append(heading)
            lines.append("")
            if not items:
                lines.append("*No new items since last check*")
                lines.append("")
                return
            for item in sorted(items, key=lambda i: i.priority_score or 0, reverse=True):
                lines.extend(self._item_md(item))
            lines.append("")

        section("New Opportunities", new_items, "2")
        section("High-Priority Opportunities", high_priority, "3")
        section("Kenya-Eligible Opportunities", kenya, "4")

        international = [i for i in new_items if i.kenya_eligible is not True and (
            i.africa_eligible is True or (i.eligible_countries or []))]
        section("International Opportunities", international, "5")

        for idx, (cat, title) in enumerate(CATEGORY_SECTIONS, start=6):
            cat_items = [i for i in new_items if i.category == cat]
            section(title, cat_items, str(idx))

        # 13. Crowdtesting dashboard check
        lines.append("## 13. Crowdtesting Dashboard Check")
        lines.append("")
        lines.append(
            "Active cycle data requires a manual account check: "
            "[Testlio](https://app.testlio.com/) | "
            "[Test IO](https://tester.test-io.net/) | "
            "[Applause](https://dashboard.applause.com/)"
        )
        lines.append("")

        # 14. Updated opportunities
        lines.append("## 14. Updated Existing Opportunities")
        lines.append("")
        if not updates:
            lines.append("*No changes since last check*")
        else:
            for upd in updates[:15]:
                lines.append(f"- **{upd.get('title', 'Opportunity')}**: `{upd['field']}` changed")
        lines.append("")

        # 15. Upcoming deadlines
        lines.append("## 15. Upcoming Deadlines")
        lines.append("")
        if not urgent:
            lines.append("*No deadlines within 7 days*")
        else:
            for item in urgent:
                lines.append(
                    f"- **{item.title}** - due {format_nairobi(item.application_deadline, False)} "
                    f"({days_until(item.application_deadline)}d) - {item.source_url}"
                )
        lines.append("")

        # 16. Expired or withdrawn
        expired = [i for i in scored_items if i.status == "expired" or i.verification_status.value == "expired"]
        lines.append("## 16. Expired or Withdrawn Opportunities")
        lines.append("")
        if not expired:
            lines.append("*None this run*")
        else:
            for item in expired[:10]:
                lines.append(f"- {item.title} ({item.source_name})")
        lines.append("")

        # 17. Collector summary
        lines.append("## 17. Collector Execution Summary")
        lines.append("")
        lines.append("| Collector | Status | Items | New |")
        lines.append("|---|---|---|---|")
        for run in run_summary.get("collector_runs", []):
            lines.append(
                f"| {run['name']} | {run['status']} | {run['items']} | {run['new']} |"
            )
        lines.append("")

        return "\n".join(lines)

    def _item_md(self, item: OpportunityItem) -> list[str]:
        badges = " ".join(f"`[{b}]`" for b in badges_for(item))
        lines = [f"### {item.title} {badges}"]
        lines.append("")
        org = item.organization or "Organization not stated"
        lines.append(f"- **Source:** {item.source_name} | **Organization:** {org}")
        if item.location or item.country:
            lines.append(f"- **Location:** {item.location or item.country or 'Not stated'}")
        if item.reward_amount:
            lines.append(f"- **Reward:** {item.reward_currency or 'USD'} {item.reward_amount:,.0f} ({item.compensation_type.value})")
        if item.funding_benefits:
            lines.append(f"- **Funding/perks:** {', '.join(item.funding_benefits)}")
        if item.event_date:
            lines.append(f"- **Event date:** {format_nairobi(item.event_date, False)}")
        if item.application_deadline:
            d = days_until(item.application_deadline)
            lines.append(f"- **Deadline:** {format_nairobi(item.application_deadline, False)}"
                         + (f" ({d} days)" if d is not None and d >= 0 else " (passed)"))
        if item.required_skills:
            lines.append(f"- **Skills:** {', '.join(item.required_skills[:6])}")
        lines.append(f"- **Score:** {item.priority_score or 'n/a'}/100 "
                     f"| **Verification:** {verification_emoji(item.verification_status.value)}")
        for reason in item.priority_reasons[:3]:
            lines.append(f"- Why: {reason}")
        lines.append(f"- [Apply / view]({item.source_url})")
        lines.append("")
        return lines

    # -- html -------------------------------------------------------------------
    def build_html(self, items: list[OpportunityItem], run_summary: dict[str, Any]) -> str:
        cards = []
        for item in sorted(items, key=lambda i: i.priority_score or 0, reverse=True):
            cards.append(self._item_card(item))
        now_text = format_nairobi(datetime.now(timezone.utc))
        return self._render_template(
            title="ScoutBot Opportunity Dashboard",
            generated=now_text,
            summary=run_summary,
            cards="".join(cards),
        )

    def _e(self, text: Any) -> str:
        return html_module.escape(str(text)) if text is not None else ""

    def _item_card(self, item: OpportunityItem) -> str:
        badges = "".join(
            f'<span class="badge badge-{b.lower().replace(" ", "-")}">{self._e(b)}</span>'
            for b in badges_for(item)
        )
        deadline_html = ""
        if item.application_deadline:
            d = days_until(item.application_deadline)
            cls = "deadline-urgent" if d is not None and 0 <= d <= 7 else ""
            deadline_html = (
                f'<div class="field deadline {cls}"><span class="label">Deadline</span> '
                f'{self._e(format_nairobi(item.application_deadline, False))}'
                + (f' ({d} days)' if d is not None and d >= 0 else ' (passed)') + '</div>'
            )
        reward_html = ""
        if item.reward_amount:
            reward_html = (
                f'<div class="field reward"><span class="label">Reward</span> '
                f'{self._e(item.reward_currency or "USD")} {item.reward_amount:,.0f}</div>'
            )
        reasons = "".join(f"<li>{self._e(r)}</li>" for r in item.priority_reasons[:3])
        skills = ", ".join(item.required_skills[:5])
        score = item.priority_score or 0
        score_class = "high" if score >= 75 else ("mid" if score >= 60 else "low")
        return f"""<article class="card">
  <div class="card-header"><h3>{self._e(item.title)}</h3>
  <span class="score score-{score_class}">{score}</span></div>
  <div class="badges">{badges}</div>
  <p class="org">{self._e(item.organization or 'Organization not stated')} &middot; {self._e(item.source_name)}</p>
  <div class="fields">
    {deadline_html}{reward_html}
    {f'<div class="field"><span class="label">Skills</span> {self._e(skills)}</div>' if skills else ''}
    {f'<div class="field"><span class="label">Location</span> {self._e(item.location or item.country)}</div>' if (item.location or item.country) else ''}
    {f'<div class="field"><span class="label">Perks</span> {self._e(", ".join(item.funding_benefits[:3]))}</div>' if item.funding_benefits else ''}
  </div>
  {f'<ul class="reasons">{reasons}</ul>' if reasons else ''}
  <div class="card-footer">
    <span class="verify">{self._e(verification_emoji(item.verification_status.value))}</span>
    <a class="apply" href="{self._e(item.source_url)}" rel="noopener noreferrer" target="_blank">Apply / view</a>
  </div>
</article>"""

    def _render_template(self, **context: Any) -> str:
        from jinja2 import Environment, FileSystemLoader, select_autoescape
        env = Environment(
            loader=FileSystemLoader(str(self.report_dir / "templates")),
            autoescape=select_autoescape(["html"]),
        )
        template = env.get_template("digest.html")
        return template.render(**context)

    # -- write ---------------------------------------------------------------
    def write_reports(self, markdown_text: str, html_text: str, stamp: Optional[str] = None) -> dict[str, str]:
        stamp = stamp or datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")
        md_path = self.report_dir / "archive" / f"digest_{stamp}.md"
        html_path = self.report_dir / "latest.html"
        md_path.write_text(markdown_text, encoding="utf-8")
        html_path.write_text(html_text, encoding="utf-8")
        return {"markdown": str(md_path), "html": str(html_path)}
