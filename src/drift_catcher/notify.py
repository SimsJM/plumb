"""Notifications via Apprise."""

import logging
from typing import Any

import apprise

from .diff import CheckResult, DriftEntry


logger = logging.getLogger(__name__)


class NotificationManager:
    """Manage notifications using Apprise."""

    def __init__(self, config):  # noqa: F821
        self.config = config
        self.apprise = apprise.Apprise()
        for url in config.notifications.urls:  # type: ignore
            self.apprise.add(url)

    def _should_notify(self, event_type: str) -> bool:
        """Check if this event type should be notified."""
        return self.config.notifications.events.get(event_type, True)  # type: ignore

    def notify_drift_found(
        self,
        instance_name: str,
        drift_count: int,
        setting_counts: dict[str, int],
    ) -> None:
        """Notify that drift was found on an instance."""
        if not self._should_notify("drift_found"):
            return

        message = f"{instance_name}: {drift_count} Drift ({', '.join(f'{k}:{v}' for k, v in setting_counts.items())})"

        try:
            self.apprise.notify(
                body=message,
                title="Drift Catcher: Drift Found",
                notify_type=apprise.NotifyType.INFO,
            )
            logger.debug("Sent drift_found notification for %s", instance_name)
        except Exception as e:
            logger.warning("Failed to send drift_found notification: %s", e)

    def notify_drift_cleared(self, instance_name: str) -> None:
        """Notify that drift was cleared on an instance."""
        if not self._should_notify("drift_cleared"):
            return

        message = f"{instance_name}: All Drift Cleared"

        try:
            self.apprise.notify(
                body=message,
                title="Drift Catcher: Drift Cleared",
                notify_type=apprise.NotifyType.SUCCESS,
            )
            logger.debug("Sent drift_cleared notification for %s", instance_name)
        except Exception as e:
            logger.warning("Failed to send drift_cleared notification: %s", e)

    def notify_instance_unreachable(self, instance_name: str) -> None:
        """Notify that an instance became unreachable."""
        if not self._should_notify("instance_unreachable"):
            return

        message = f"{instance_name}: Unreachable"

        try:
            self.apprise.notify(
                body=message,
                title="Drift Catcher: Instance Unreachable",
                notify_type=apprise.NotifyType.WARNING,
            )
            logger.debug("Sent instance_unreachable notification for %s", instance_name)
        except Exception as e:
            logger.warning("Failed to send instance_unreachable notification: %s", e)

    def notify_instance_recovered(self, instance_name: str) -> None:
        """Notify that an instance became reachable again."""
        if not self._should_notify("instance_recovered"):
            return

        message = f"{instance_name}: Recovered"

        try:
            self.apprise.notify(
                body=message,
                title="Drift Catcher: Instance Recovered",
                notify_type=apprise.NotifyType.SUCCESS,
            )
            logger.debug("Sent instance_recovered notification for %s", instance_name)
        except Exception as e:
            logger.warning("Failed to send instance_recovered notification: %s", e)

    def notify_gravity_failed(self, instance_name: str, error: str) -> None:
        """Notify that gravity failed on an instance."""
        if not self._should_notify("gravity_failed"):
            return

        message = f"{instance_name}: Gravity Failed - {error}"

        try:
            self.apprise.notify(
                body=message,
                title="Drift Catcher: Gravity Failed",
                notify_type=apprise.NotifyType.ERROR,
            )
            logger.debug("Sent gravity_failed notification for %s", instance_name)
        except Exception as e:
            logger.warning("Failed to send gravity_failed notification: %s", e)

    def get_public_url(self) -> str | None:
        """Get the public URL for links in notifications."""
        return self.config.public_url  # type: ignore