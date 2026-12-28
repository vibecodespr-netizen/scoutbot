"""Optional Telegram and Discord notifications. Never blocks reporting."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)


class NotificationManager:
    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self.channels: list[str] = []
        if getattr(settings, "telegram_bot_token", "") and getattr(settings, "telegram_chat_id", ""):
            self.channels.append("telegram")
        if getattr(settings, "discord_webhook_url", ""):
            self.channels.append("discord")

    def format_summary(self, summary: dict[str, Any]) -> str:
        """Build the concise post-run summary text shared by all channels."""
        lines: list[str] = []
        lines.append(f"ScoutBot run complete - {summary.get('timestamp', '')}")
        lines.append("")
        lines.append(f"New opportunities: {summary.get('new_count', 0)}")
        lines.append(f"High-priority matches: {summary.get('high_priority_count', 0)}")
        lines.append(f"Kenya-eligible: {summary.get('kenya_eligible_count', 0)}")
        lines.append(f"Updated listings: {summary.get('updated_count', 0)}")

        urgent = summary.get("urgent_deadlines", [])
        if urgent:
            lines.append("")
            lines.append("Urgent deadlines (7 days):")
            for entry in urgent[:3]:
                lines.append(f"- {entry['title']} ({entry['deadline']})")

        failed = summary.get("failed_collectors", [])
        if failed:
            lines.append("")
            lines.append(f"Failed collectors: {', '.join(failed)}")

        lines.append("")
        report_path = summary.get("report_path", "")
        if report_path:
            lines.append(f"Report: {report_path}")
        return "\n".join(lines)

    async def send(self, summary: dict[str, Any]) -> dict[str, bool]:
        """Deliver to every configured channel. Returns per-channel success."""
        results: dict[str, bool] = {}
        if not self.channels:
            logger.info("No notification channels configured; skipping")
            return results
        text = self.format_summary(summary)
        if "telegram" in self.channels:
            results["telegram"] = await self._send_telegram(text)
        if "discord" in self.channels:
            results["discord"] = await self._send_discord(text)
        return results

    async def _send_telegram(self, text: str) -> bool:
        token = self.settings.telegram_bot_token
        chat_id = self.settings.telegram_chat_id
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(url, json={"chat_id": chat_id, "text": text})
                if response.status_code == 200:
                    return True
                logger.error("Telegram send failed: HTTP %s", response.status_code)
                return False
        except httpx.HTTPError as exc:
            logger.error("Telegram send failed: %s", exc.__class__.__name__)
            return False

    async def _send_discord(self, text: str) -> bool:
        url = self.settings.discord_webhook_url
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(url, json={"content": text[:1900]})
                if response.status_code in (200, 204):
                    return True
                logger.error("Discord send failed: HTTP %s", response.status_code)
                return False
        except httpx.HTTPError as exc:
            logger.error("Discord send failed: %s", exc.__class__.__name__)
            return False
