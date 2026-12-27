from concurrent.futures import Future, ThreadPoolExecutor
from flask import current_app
from typing import Callable


# Enough to clear a thousand messages in minutes without swamping a small server
SENDERS = 8


class ThreadedNotificationService:
    """Sends texts and emails in the background, a few at a time"""

    def __init__(self):
        self._senders = ThreadPoolExecutor(max_workers=SENDERS, thread_name_prefix='messages')

    def execute_in_thread(self, func: Callable, *args, **kwargs) -> Future:
        """Run this soon. The caller does not wait for it"""
        app = current_app._get_current_object()

        def send():
            with app.app_context():
                try:
                    func(*args, **kwargs)
                except Exception as error:
                    app.logger.error(f'Error in threaded execution: {error}')

        return self._senders.submit(send)


# Global instance
threaded_service = ThreadedNotificationService()


def send_sms_threaded(sms_service, phone_number: str, message: str):
    """Send SMS in a separate thread"""
    try:
        sms_service.send_sms(phone_number, message)
        # Try to use current_app logger, fallback to print if not available
        try:
            current_app.logger.info(f"SMS sent successfully to {phone_number}")
        except RuntimeError:
            print(f"SMS sent successfully to {phone_number}")
    except Exception as e:
        try:
            current_app.logger.error(f"Failed to send SMS to {phone_number}: {str(e)}")
        except RuntimeError:
            print(f"Failed to send SMS to {phone_number}: {str(e)}")


def send_email_threaded(mailer_service, recipients: list, subject: str, text: str, sender: str = None, html: bool = False, attachments: list = None):
    """Send email in a separate thread"""
    try:
        mailer_service.send_email(
            recipients=recipients,
            subject=subject,
            text=text,
            sender=sender,
            html=html,
            attachments=attachments
        )
        # Try to use current_app logger, fallback to print if not available
        try:
            current_app.logger.info(f"Email sent successfully to {recipients}")
        except RuntimeError:
            print(f"Email sent successfully to {recipients}")
    except Exception as e:
        try:
            current_app.logger.error(f"Failed to send email to {recipients}: {str(e)}")
        except RuntimeError:
            print(f"Failed to send email to {recipients}: {str(e)}")
