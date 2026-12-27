"""The texts and emails people get around signing up."""

from typing import List

from flask import current_app

from app.integrations.mailer import mailer
from app.integrations.messages import send_email, send_text

from .models import Registration
from .payment_messages import DATE_FORMAT, SUPPORT_EMAIL
from .people_models import WaitlistEntry

OFFER_HOURS = 48


def welcome(campers: List[Registration]) -> None:
    """Tell everyone who signed up, and whoever is paying for them."""
    for camper in campers:
        _welcome_one(camper)
    group = campers[0].group
    if group:
        total = sum(camper.total_amount for camper in campers)
        codes = ', '.join(f'{camper.surname} {camper.camper_code}' for camper in campers)
        send_text(campers[0].camp.organisation, group.payer_phone, (
            f'Hi {group.payer_name}, {len(campers)} people are registered for {campers[0].camp.name}. '
            f'Total to pay: GHS {total:.2f}. Camper codes: {codes}.'
        ))


def _welcome_one(camper: Registration) -> None:
    camp = camper.camp
    if camper.status == Registration.PENDING:
        send_text(camp.organisation, camper.phone_number, (
            f'Hi {camper.surname}, we have your details for {camp.name}. '
            'We will text you when the camp team has approved them.'
        ))
        return
    send_text(camp.organisation, camper.phone_number, (
        f'Hi {camper.surname}, you are registered for {camp.name}, starting '
        f'{camp.start_date.strftime(DATE_FORMAT)}. Your camper code is {camper.camper_code}. '
        f"See your registration: {current_app.config['FRONTEND_URL']}/camper-verification"
    ))
    if camper.email:
        body = mailer.generate_email_text('registration-successful.html', {
            'camp_name': camp.name,
            'participant_surname': camper.surname,
            'participant_middle_name': camper.middle_name,
            'participant_last_name': camper.last_name,
            'camper_code': camper.camper_code,
            'total_amount': camper.total_amount,
            'camp_start_date': camp.start_date,
            'camp_end_date': camp.end_date,
            'camp_location': camp.location,
            'support_email': camp.organisation.reply_to_email or SUPPORT_EMAIL,
        })
        send_email(camper.email, f'You are registered for {camp.name}', body, is_html=True)


def approved(camper: Registration) -> None:
    _welcome_one(camper)


def cancelled(camper: Registration) -> None:
    send_text(camper.camp.organisation, camper.phone_number, (
        f'Hi {camper.surname}, your registration for {camper.camp.name} has been cancelled. '
        'Contact the camp team if this is a mistake.'
    ))


def place_offered(entry: WaitlistEntry) -> None:
    door = entry.link.link_token if entry.link else entry.camp_id
    link = f"{current_app.config['FRONTEND_URL']}/register/{door}?offer={entry.offer_token}"
    send_text(entry.camp.organisation, entry.phone, (
        f'Hi {entry.name}, a place has opened at {entry.camp.name}. '
        f'Register within {OFFER_HOURS} hours to keep it: {link}'
    ))
