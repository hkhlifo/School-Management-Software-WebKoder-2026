"""Keep legacy verification query strings out of Uvicorn access logs."""

import logging


def is_verification_token_path(path: str) -> bool:
    return path.rstrip("/") in {
        "/verify-email",
        "/api/v1/email-verification/preview",
        "/api/v1/email-verification/confirm",
    }


class VerificationQueryRedactor(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True
        client, method, target, version, status = args
        if isinstance(target, str):
            path, _, _ = target.partition("?")
            if is_verification_token_path(path):
                record.args = (client, method, path, version, status)
        return True


verification_query_redactor = VerificationQueryRedactor()
