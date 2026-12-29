import logging

from django.test import SimpleTestCase

from .log_redaction import install, redact


class LogRedactionTests(SimpleTestCase):
    def test_masks_only_the_token(self):
        self.assertEqual(redact('/ws/chat/?token=eyJ.a-b_c'), '/ws/chat/?token=[hidden]')
        self.assertEqual(redact('/x/?a=1&access_token=abc&b=2'), '/x/?a=1&access_token=[hidden]&b=2')
        self.assertEqual(redact('/api/events/public/?when=upcoming'), '/api/events/public/?when=upcoming')
        self.assertEqual(redact(200), 200)

    def test_uvicorn_loggers(self):
        import config.asgi  # noqa: F401  (installs it, as in production)
        install()  # twice is fine
        for name, msg, args in (
            ('uvicorn.error', '%s - "WebSocket %s" [accepted]', ('1.2.3.4:0', '/ws/chat/?token=SECRET')),
            ('uvicorn.access', '%s - "%s %s HTTP/%s" %d', ('1.2.3.4:0', 'GET', '/x/?token=SECRET', '1.0', 200)),
        ):
            with self.assertLogs(name, 'INFO') as logs:
                logging.getLogger(name).info(msg, *args)
            self.assertNotIn('SECRET', logs.output[0])
            self.assertIn('token=[hidden]', logs.output[0])
