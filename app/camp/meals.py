"""Serving meals: one scan or typed code per camper."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func

from app._shared.api_errors import NotFoundError
from app._shared.paging import Page
from app.extensions import db

from .camper_lookup import camper_from_text
from .models import Camp, Food, FoodAllocation, Registration
from .people import camper_rows

SERVED, ALREADY, UNKNOWN, NONE_LEFT, NOT_REGISTERED = (
    'served', 'already_served', 'unknown', 'none_left', 'not_registered',
)


def serve(camp_id: str, food_id: str, text: str, user) -> Dict[str, Any]:
    """
    Serve one plate to whoever was scanned or typed, and say what happened.

    Every outcome is a normal answer rather than an error, because the person serving has
    to act on all of them.
    """
    food = Food.query.filter_by(id=food_id, camp_id=camp_id).with_for_update().first()
    if food is None:
        raise NotFoundError('That meal is not in this camp')
    camper = camper_from_text(text, [camp_id])
    result = _outcome(food, camper)
    if result == SERVED:
        db.session.add(FoodAllocation(
            food_id=food.id, registration_id=camper.id, camp_id=camp_id, allocated_by=user.id
        ))
    db.session.commit()
    served = plates_served(camp_id).get(food.id, 0)
    return {
        'result': result,
        'camper': camper_rows([camper])[0] if camper else None,
        'served': served,
        'left': max(food.quantity - served, 0),
    }


def _outcome(food: Food, camper: Optional[Registration]) -> str:
    if camper is None:
        return UNKNOWN
    if camper.status != Registration.REGISTERED:
        return NOT_REGISTERED
    if _plates_had(food, camper) >= Camp.query.filter_by(id=food.camp_id).one().plates_per_camper:
        return ALREADY
    if plates_served(food.camp_id).get(food.id, 0) >= food.quantity:
        return NONE_LEFT
    return SERVED


def _plates_had(food: Food, camper: Registration) -> int:
    """Plates this camper has had at this sitting. Two dishes at one lunch are one sitting."""
    return FoodAllocation.query.join(Food, Food.id == FoodAllocation.food_id).filter(
        FoodAllocation.registration_id == camper.id,
        Food.category == food.category,
        func.date(Food.date) == func.date(food.date),
    ).count()


def plates_served(camp_id: str) -> Dict[str, int]:
    """How many plates of each meal have gone out."""
    return dict(db.session.query(FoodAllocation.food_id, func.count(FoodAllocation.id)).filter(
        FoodAllocation.camp_id == camp_id
    ).group_by(FoodAllocation.food_id).all())


def meal_list(camp_id: str) -> List[Dict[str, Any]]:
    """Every meal with what is served and left."""
    served = plates_served(camp_id)
    meals = Food.query.filter_by(camp_id=camp_id).order_by(Food.date, Food.category, Food.name)
    return [{
        **meal.to_dict(),
        'date': _day(meal.date),
        'served': served.get(meal.id, 0),
        'left': max(meal.quantity - served.get(meal.id, 0), 0),
    } for meal in meals]


def served_to(camp_id: str, food_id: str, page: Page) -> Dict[str, Any]:
    """Who has had this meal, latest first, so a mistake can be undone."""
    query = db.session.query(FoodAllocation, Registration).join(
        Registration, Registration.id == FoodAllocation.registration_id
    ).filter(FoodAllocation.camp_id == camp_id, FoodAllocation.food_id == food_id).order_by(FoodAllocation.allocation_date.desc(), FoodAllocation.id)
    return page.of(query, lambda plates: [{
        'id': plate.id,
        'camper_name': camper.full_name,
        'camper_code': camper.camper_code,
        'served_at': plate.allocation_date.isoformat(),
    } for plate, camper in plates])


def _day(moment: datetime) -> str:
    return moment.date().isoformat()
