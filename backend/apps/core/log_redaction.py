"""Keeps sign-in tokens out of the server log.

Uvicorn logs the full address of every request and websocket. App versions that still connect to team chat with
/ws/chat/?token=<jwt> would leave a working token in the log for as long as it lives, so the value is masked here.
(Nginx has its own log: deploy/enable_log_redaction.sh.)
"""
import logging
import re

TOKEN = re.compile(r'([?&][a-z_]*token=)[^&\s"]+', re.IGNORECASE)


def redact(value):
    return TOKEN.sub(r'\1[hidden]', value) if isinstance(value, str) else value


class RedactTokens(logging.Filter):
    def filter(self, record):
        record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) for a in record.args)
        return True


def install():
    """On the loggers themselves: the Gunicorn worker replaces their handlers, which would drop a handler's filter."""
    for name in ('uvicorn.error', 'uvicorn.access'):
        logger = logging.getLogger(name)
        if not any(isinstance(f, RedactTokens) for f in logger.filters):
            logger.addFilter(RedactTokens())
