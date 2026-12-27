"""
Camp report routes.

Kept in its own module and blueprint: `routes.py` is already very large, and a separate
blueprint avoids importing `camp_bp` from it (and the circular import that would risk).
"""

from app._shared.blueprint import Blueprint
from flask import current_app

from .report_schemas import CampReportResponseWrapperSchema
from .report_service import ReportService

report_bp = Blueprint('report', __name__, url_prefix='/camps')

report_service = ReportService()

@report_bp.get('/<camp_id>/report')
@report_bp.output(CampReportResponseWrapperSchema)
@report_bp.doc(
    summary='Get full camp report',
    description=(
        'Comprehensive end-of-camp analytics: registration and check-in, demographics, '
        'categories, church spread, payments, accommodation, pledges, financials, '
        'inventory and food.'
    )
)
def get_camp_report(camp_id):
    """Get the full analytics report for a camp"""
    try:
        report = report_service.get_camp_report(camp_id)

        if not report:
            return {
                'data': {
                    'code': 'CAMP_NOT_FOUND',
                    'message': 'Camp not found',
                    'details': None
                }
            }, 404

        return {
            'data': report
        }, 200

    except Exception as e:
        current_app.logger.error(f"Get camp report error: {str(e)}")
        return {
            'data': {
                'code': 'GET_REPORT_ERROR',
                'message': 'Failed to generate camp report',
                'details': None
            }
        }, 500
