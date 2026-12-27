import requests

from globals import SMS_API_KEY

SMS_URL = 'https://sms.arkesel.com/api/v2/sms/send'
TIMEOUT_SECONDS = 20


class SMS(object):
    """Sends texts through Arkesel under one sender name"""

    def __init__(self, sender_id):
        self.api_key = SMS_API_KEY
        self.sender_id = sender_id

    def send_sms(self, phone_number, message):
        """Send one text. Raises when Arkesel refuses it, so the caller can log the failure."""
        response = requests.post(
            SMS_URL,
            headers={'api-key': self.api_key, 'Content-Type': 'application/json'},
            json={'sender': self.sender_id, 'message': message, 'recipients': [phone_number]},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()
