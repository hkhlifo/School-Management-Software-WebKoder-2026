"""Deterministic, network-free provider for disposable databases."""

from collections import deque
from collections.abc import Iterable

from app.services.email_delivery_provider import (
    DeliveryEvent,
    EmailSubmission,
    SubmissionResult,
    SubmissionStatus,
)


class MockEmailProvider:
    name = "mock-email"

    def __init__(self, outcomes: Iterable[SubmissionStatus | DeliveryEvent]):
        self.outcomes = deque(outcomes)
        self.attempt_ids: list[str] = []

    async def submit(self, message: EmailSubmission) -> SubmissionResult:
        self.attempt_ids.append(message.attempt_id)
        outcome = self.outcomes.popleft()
        if isinstance(outcome, DeliveryEvent) or outcome == SubmissionStatus.ACCEPTED:
            return SubmissionResult(
                SubmissionStatus.ACCEPTED,
                message_id=f"simulated:{message.attempt_id}",
                simulated_event=outcome if isinstance(outcome, DeliveryEvent) else None,
            )
        return SubmissionResult(
            outcome, retry_after_seconds=120 if outcome == SubmissionStatus.RATE_LIMITED else 0
        )
