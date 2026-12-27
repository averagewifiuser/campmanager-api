"""One page of a long list."""

from dataclasses import dataclass
from typing import Any, Callable, Dict, List

from apiflask import Schema
from marshmallow import fields, validate

DEFAULT_PER_PAGE = 25
MAX_PER_PAGE = 200


class PageQuery(Schema):
    """Add to a route's query schema to page its list."""
    page = fields.Integer(load_default=1, validate=validate.Range(min=1))
    per_page = fields.Integer(load_default=DEFAULT_PER_PAGE, validate=validate.Range(min=1, max=MAX_PER_PAGE))


@dataclass(frozen=True)
class Page:
    number: int
    size: int

    @classmethod
    def take(cls, query_data: Dict[str, Any]) -> 'Page':
        """Take the paging fields out of the query, leaving only filters."""
        return cls(query_data.pop('page'), query_data.pop('per_page'))

    def of(self, query, view: Callable[[List[Any]], List[Dict[str, Any]]]) -> Dict[str, Any]:
        """Run the query for this page and describe where it sits in the whole."""
        total = query.order_by(None).count()
        rows = query.limit(self.size).offset((self.number - 1) * self.size).all()
        return {
            'data': view(rows),
            'pagination': {'page': self.number, 'per_page': self.size, 'total': total},
        }
