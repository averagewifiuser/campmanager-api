from typing import Optional, Dict, Any, Iterable, List
from flask import current_app
from sqlalchemy.exc import SQLAlchemyError
from datetime import datetime, timezone
from decimal import Decimal

from app._shared.api_errors import APIError
from app._shared.one_time_code import utc_now

from app.integrations.messages import send_email, send_text

from .camp_setup import copy_setup, delete_unused_camp
from .money import add_entry
from .models import (
    Camp,
    Category,
    CustomField,
    RegistrationLink,
    Registration,
    Inventory,
    Pledge,
    Room,
    RoomAllocation,
    db,
)


class CampService:
    """Service class for camp-related business logic"""

    def get_camp_by_id(self, camp_id: str) -> Optional[Camp]:
        """Get camp by ID"""
        try:
            return Camp.query.filter_by(id=camp_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_by_id: {str(e)}")
            return None

    def get_camps(self, camp_ids: Iterable[str]) -> List[Camp]:
        """These camps, latest first"""
        return Camp.query.filter(Camp.id.in_(list(camp_ids))).order_by(Camp.start_date.desc()).all()

    def create_camp(self, camp_data: Dict[str, Any]) -> Optional[Camp]:
        """Create a new camp"""
        try:
            # Validate required fields
            required_fields = [
                "name",
                "start_date",
                "end_date",
                "location",
                "base_fee",
                "capacity",
                "registration_deadline",
                "organisation_id",
            ]
            for field in required_fields:
                if field not in camp_data or camp_data[field] is None:
                    raise ValueError(f"Missing required field: {field}")

            # Validate dates
            start_date = camp_data["start_date"]
            end_date = camp_data["end_date"]
            registration_deadline = camp_data["registration_deadline"]

            if isinstance(start_date, str):
                start_date = datetime.fromisoformat(start_date).date()
            if isinstance(end_date, str):
                end_date = datetime.fromisoformat(end_date).date()
            if isinstance(registration_deadline, str):
                registration_deadline = datetime.fromisoformat(registration_deadline)

            if end_date <= start_date:
                raise ValueError("End date must be after start date")

            if registration_deadline.date() > start_date:
                raise ValueError(
                    "Registration deadline must be before or on start date"
                )

            # Validate numeric fields
            if float(camp_data["base_fee"]) < 0:
                raise ValueError("Base fee must be non-negative")

            if int(camp_data["capacity"]) < 1:
                raise ValueError("Capacity must be at least 1")

            # Create camp
            new_camp = Camp(
                name=camp_data["name"].strip(),
                start_date=start_date,
                end_date=end_date,
                location=camp_data["location"].strip(),
                base_fee=Decimal(str(camp_data["base_fee"])),
                capacity=int(camp_data["capacity"]),
                description=camp_data.get("description", "").strip(),
                registration_deadline=registration_deadline,
                is_active=camp_data.get("is_active", True),
                organisation_id=camp_data["organisation_id"],
            )

            db.session.add(new_camp)
            db.session.flush()
            if camp_data.get("copy_from_camp_id"):
                copy_setup(camp_data["copy_from_camp_id"], new_camp)
            db.session.commit()

            current_app.logger.info(f"New camp created: {new_camp.name}")
            return new_camp

        except (APIError, ValueError):
            db.session.rollback()
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_camp: {str(e)}")
            raise Exception("Failed to create camp due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_camp: {str(e)}")
            raise Exception("Failed to create camp")

    def update_camp(self, camp_id: str, update_data: Dict[str, Any]) -> Optional[Camp]:
        """Update camp information"""
        try:
            camp = self.get_camp_by_id(camp_id)
            if not camp:
                return None

            start_date = update_data.get("start_date") or camp.start_date
            end_date = update_data.get("end_date") or camp.end_date
            if end_date <= start_date:
                raise ValueError("End date must be after start date")

            # Update fields
            updatable_fields = [
                "name",
                "start_date",
                "end_date",
                "location",
                "base_fee",
                "capacity",
                "description",
                "registration_deadline",
                "is_active",
                "allow_unpaid_checkin",
                "plates_per_camper",
            ]
            for field in updatable_fields:
                if field in update_data:
                    if field in ["base_fee"] and update_data[field] is not None:
                        if float(update_data[field]) < 0:
                            raise ValueError(f"{field} must be non-negative")
                        setattr(camp, field, Decimal(str(update_data[field])))
                    elif field in ["capacity"] and update_data[field] is not None:
                        if int(update_data[field]) < 1:
                            raise ValueError("Capacity must be at least 1")
                        setattr(camp, field, int(update_data[field]))
                    elif (
                        field in ["registration_deadline"]
                        and update_data[field] is not None
                    ):
                        deadline = update_data[field]
                        if isinstance(deadline, str):
                            deadline = datetime.fromisoformat(deadline)
                        setattr(camp, field, deadline)
                    elif (
                        field in ["start_date", "end_date"]
                        and update_data[field] is not None
                    ):
                        date_val = update_data[field]
                        if isinstance(date_val, str):
                            date_val = datetime.fromisoformat(date_val).date()
                        setattr(camp, field, date_val)
                    else:
                        if update_data[field] is not None:
                            value = (
                                update_data[field].strip()
                                if isinstance(update_data[field], str)
                                else update_data[field]
                            )
                            setattr(camp, field, value)

            db.session.commit()

            current_app.logger.info(f"Camp updated: {camp.name}")
            return camp

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_camp: {str(e)}")
            raise Exception("Failed to update camp due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_camp: {str(e)}")
            raise Exception("Failed to update camp")

    def delete_camp(self, camp_id: str) -> bool:
        """Delete a camp nobody has used. Raises ValueError when it holds campers or money."""
        camp = self.get_camp_by_id(camp_id)
        if not camp:
            return False
        delete_unused_camp(camp)
        return True

class CategoryService:
    """Service class for category-related business logic"""

    def get_category_by_id(self, category_id: str) -> Optional[Category]:
        """Get category by ID"""
        try:
            return Category.query.filter_by(id=category_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_category_by_id: {str(e)}")
            return None

    def get_camp_categories(self, camp_id: str) -> List[Category]:
        """Get all categories for a camp"""
        try:
            return (
                Category.query.filter_by(camp_id=camp_id).order_by(Category.name).all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_categories: {str(e)}")
            return []

    def create_category(self, category_data: Dict[str, Any]) -> Optional[Category]:
        """Create a new category"""
        try:
            # Validate required fields
            if "name" not in category_data or not category_data["name"].strip():
                raise ValueError("Category name is required")

            if "camp_id" not in category_data:
                raise ValueError("Camp ID is required")

            # Validate discount fields
            discount_percentage = category_data.get("discount_percentage", 0)
            discount_amount = category_data.get("discount_amount", 0)

            if discount_percentage and discount_amount:
                raise ValueError(
                    "Cannot set both discount percentage and discount amount"
                )

            if discount_percentage and (
                discount_percentage < 0 or discount_percentage > 100
            ):
                raise ValueError("Discount percentage must be between 0 and 100")

            if discount_amount and discount_amount < 0:
                raise ValueError("Discount amount must be non-negative")

            # Check for duplicate category name in the same camp
            existing_category = Category.query.filter_by(
                name=category_data["name"].strip(), camp_id=category_data["camp_id"]
            ).first()

            if existing_category:
                raise ValueError(
                    "A category with this name already exists in this camp"
                )

            new_category = Category(
                name=category_data["name"].strip(),
                camp_id=category_data["camp_id"],
                discount_percentage=(
                    Decimal(str(discount_percentage)) if discount_percentage else 0
                ),
                discount_amount=Decimal(str(discount_amount)) if discount_amount else 0,
                is_default=category_data.get("is_default", False),
            )

            db.session.add(new_category)
            db.session.commit()


            current_app.logger.info(
                f"New category created: {new_category.name} for camp {category_data['camp_id']}"
            )
            return new_category

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_category: {str(e)}")
            raise Exception("Failed to create category due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_category: {str(e)}")

    def update_category(
        self, category_id: str, update_data: Dict[str, Any]
    ) -> Optional[Category]:
        """Update category information"""
        try:
            category = self.get_category_by_id(category_id)
            if not category:
                return None

            # Validate discount fields if provided
            if (
                "discount_percentage" in update_data
                and "discount_amount" in update_data
            ):
                if (
                    update_data["discount_percentage"]
                    and update_data["discount_amount"]
                ):
                    raise ValueError(
                        "Cannot set both discount percentage and discount amount"
                    )

            if (
                "discount_percentage" in update_data
                and update_data["discount_percentage"] is not None
            ):
                if (
                    update_data["discount_percentage"] < 0
                    or update_data["discount_percentage"] > 100
                ):
                    raise ValueError("Discount percentage must be between 0 and 100")

            if (
                "discount_amount" in update_data
                and update_data["discount_amount"] is not None
            ):
                if update_data["discount_amount"] < 0:
                    raise ValueError("Discount amount must be non-negative")

            # Check for duplicate name if name is being updated
            if "name" in update_data:
                name = update_data["name"].strip()
                if not name:
                    raise ValueError("Category name cannot be empty")

                existing_category = (
                    Category.query.filter_by(name=name, camp_id=category.camp_id)
                    .filter(Category.id != category_id)
                    .first()
                )

                if existing_category:
                    raise ValueError(
                        "A category with this name already exists in this camp"
                    )

                category.name = name

            # Update other fields
            updatable_fields = ["discount_percentage", "discount_amount", "is_default"]
            for field in updatable_fields:
                if field in update_data:
                    if (
                        field in ["discount_percentage", "discount_amount"]
                        and update_data[field] is not None
                    ):
                        setattr(category, field, Decimal(str(update_data[field])))
                    else:
                        setattr(category, field, update_data[field])

            db.session.commit()

            current_app.logger.info(f"Category updated: {category.name}")
            return category

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_category: {str(e)}")
            raise Exception("Failed to update category due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_category: {str(e)}")
            raise Exception("Failed to update category")

    def delete_category(self, category_id: str) -> bool:
        """Delete a category"""
        try:
            category = self.get_category_by_id(category_id)
            if not category:
                return False

            # Check if category has registrations
            if len(category.registrations) > 0:
                raise ValueError("Cannot delete category with existing registrations")

            db.session.delete(category)
            db.session.commit()

            current_app.logger.info(f"Category deleted: {category.name}")
            return True

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_category: {str(e)}")
            raise Exception("Failed to delete category due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_category: {str(e)}")
            raise Exception("Failed to delete category")


class CustomFieldService:
    """Service class for custom field-related business logic"""

    def get_custom_field_by_id(self, field_id: str) -> Optional[CustomField]:
        """Get custom field by ID"""
        try:
            return CustomField.query.filter_by(id=field_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_custom_field_by_id: {str(e)}"
            )
            return None

    def get_camp_custom_fields(self, camp_id: str) -> List[CustomField]:
        """Get all custom fields for a camp"""
        try:
            return (
                CustomField.query.filter_by(camp_id=camp_id)
                .order_by(CustomField.order, CustomField.field_name)
                .all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_camp_custom_fields: {str(e)}"
            )
            return []

    def create_custom_field(self, field_data: Dict[str, Any]) -> Optional[CustomField]:
        """Create a new custom field"""
        try:
            # Validate required fields
            required_fields = ["field_name", "field_type", "camp_id"]
            for field in required_fields:
                if field not in field_data or not field_data[field]:
                    raise ValueError(f"Missing required field: {field}")

            # Validate field type
            valid_types = ["text", "number", "dropdown", "checkbox", "date"]
            if field_data["field_type"] not in valid_types:
                raise ValueError(
                    f"Invalid field type. Must be one of: {', '.join(valid_types)}"
                )

            # Validate options for dropdown/checkbox
            if field_data["field_type"] in ["dropdown", "checkbox"]:
                options = field_data.get("options", [])
                if not options or len(options) == 0:
                    raise ValueError(
                        "Options are required for dropdown and checkbox fields"
                    )

            # Check for duplicate field name in the same camp
            existing_field = CustomField.query.filter_by(
                field_name=field_data["field_name"].strip(),
                camp_id=field_data["camp_id"],
            ).first()

            if existing_field:
                raise ValueError(
                    "A custom field with this name already exists in this camp"
                )

            new_field = CustomField(
                field_name=field_data["field_name"].strip(),
                field_type=field_data["field_type"],
                camp_id=field_data["camp_id"],
                is_required=field_data.get("is_required", False),
                options=field_data.get("options"),
                order=field_data.get("order", 0),
            )

            db.session.add(new_field)
            db.session.commit()


            current_app.logger.info(
                f"New custom field created: {new_field.field_name} for camp {field_data['camp_id']}"
            )
            return new_field

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_custom_field: {str(e)}")
            raise Exception("Failed to create custom field due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in create_custom_field: {str(e)}"
            )
            raise Exception("Failed to create custom field")

    def update_custom_field(
        self, field_id: str, update_data: Dict[str, Any]
    ) -> Optional[CustomField]:
        """Update custom field information"""
        try:
            custom_field = self.get_custom_field_by_id(field_id)
            if not custom_field:
                return None

            # Validate field type if being updated
            if "field_type" in update_data:
                valid_types = ["text", "number", "dropdown", "checkbox", "date"]
                if update_data["field_type"] not in valid_types:
                    raise ValueError(
                        f"Invalid field type. Must be one of: {', '.join(valid_types)}"
                    )

            # Validate options for dropdown/checkbox
            field_type = update_data.get("field_type", custom_field.field_type)
            if field_type in ["dropdown", "checkbox"]:
                options = update_data.get("options", custom_field.options)
                if not options or len(options) == 0:
                    raise ValueError(
                        "Options are required for dropdown and checkbox fields"
                    )

            # Check for duplicate name if name is being updated
            if "field_name" in update_data:
                name = update_data["field_name"].strip()
                if not name:
                    raise ValueError("Field name cannot be empty")

                existing_field = (
                    CustomField.query.filter_by(
                        field_name=name, camp_id=custom_field.camp_id
                    )
                    .filter(CustomField.id != field_id)
                    .first()
                )

                if existing_field:
                    raise ValueError(
                        "A custom field with this name already exists in this camp"
                    )

                custom_field.field_name = name

            # Update other fields
            updatable_fields = ["field_type", "is_required", "options", "order"]
            for field in updatable_fields:
                if field in update_data:
                    setattr(custom_field, field, update_data[field])

            db.session.commit()

            current_app.logger.info(f"Custom field updated: {custom_field.field_name}")
            return custom_field

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_custom_field: {str(e)}")
            raise Exception("Failed to update custom field due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in update_custom_field: {str(e)}"
            )
            raise Exception("Failed to update custom field")

    def delete_custom_field(self, field_id: str) -> bool:
        """Delete a custom field"""
        try:
            custom_field = self.get_custom_field_by_id(field_id)
            if not custom_field:
                return False

            # Note: Custom field responses in registrations will still exist
            # You might want to handle this differently in production
            db.session.delete(custom_field)
            db.session.commit()

            current_app.logger.info(f"Custom field deleted: {custom_field.field_name}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_custom_field: {str(e)}")
            raise Exception("Failed to delete custom field due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in delete_custom_field: {str(e)}"
            )
            raise Exception("Failed to delete custom field")


def _closing_date(value: Optional[datetime], current: Optional[datetime] = None) -> Optional[datetime]:
    """A link's closing date in UTC without a zone, as stored. A new one must be in the future."""
    if value is None:
        return None
    if value.tzinfo:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    if value != current and value <= utc_now():
        raise ValueError("Choose a closing date in the future")
    return value


class RegistrationLinkService:
    """Service class for registration link-related business logic"""

    def get_registration_link_by_id(self, link_id: str) -> Optional[RegistrationLink]:
        """Get registration link by ID"""
        try:
            return RegistrationLink.query.filter_by(id=link_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_registration_link_by_id: {str(e)}"
            )
            return None

    def get_camp_registration_links(self, camp_id: str) -> List[RegistrationLink]:
        """Get all registration links for a camp"""
        try:
            return (
                RegistrationLink.query.filter_by(camp_id=camp_id)
                .order_by(RegistrationLink.created_at.desc())
                .all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_camp_registration_links: {str(e)}"
            )
            return []

    def create_registration_link(
        self, link_data: Dict[str, Any]
    ) -> Optional[RegistrationLink]:
        """Create a new registration link"""
        try:
            # Validate required fields
            required_fields = ["name", "allowed_categories", "camp_id", "created_by"]
            for field in required_fields:
                if field not in link_data or not link_data[field]:
                    raise ValueError(f"Missing required field: {field}")

            # Validate allowed_categories
            if (
                not isinstance(link_data["allowed_categories"], list)
                or len(link_data["allowed_categories"]) == 0
            ):
                raise ValueError("At least one category must be allowed")

            # Validate expiration date if provided
            expires_at = _closing_date(link_data.get("expires_at"))

            new_link = RegistrationLink(
                name=link_data["name"].strip(),
                camp_id=link_data["camp_id"],
                allowed_categories=link_data["allowed_categories"],
                created_by=link_data["created_by"],
                expires_at=expires_at,
                usage_limit=link_data.get("usage_limit"),
                is_active=link_data.get("is_active", True),
                form_description=link_data.get("form_description"),
                requires_approval=link_data.get("requires_approval", False),
                fee=link_data.get("fee"),
                question_ids=link_data.get("question_ids"),
            )

            db.session.add(new_link)
            db.session.commit()

            current_app.logger.info(
                f"New registration link created: {new_link.name} for camp {link_data['camp_id']}"
            )
            return new_link

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(
                f"Database error in create_registration_link: {str(e)}"
            )
            raise Exception("Failed to create registration link due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in create_registration_link: {str(e)}"
            )

    def update_registration_link(
        self, link_id: str, update_data: Dict[str, Any]
    ) -> Optional[RegistrationLink]:
        """Update registration link information"""
        try:
            link = self.get_registration_link_by_id(link_id)
            if not link:
                return None

            # Validate allowed_categories if being updated
            if "allowed_categories" in update_data:
                allowed_categories = update_data["allowed_categories"]
                if (
                    not isinstance(allowed_categories, list)
                    or len(allowed_categories) == 0
                ):
                    raise ValueError("At least one category must be allowed")

            # Validate expiration date if being updated
            if "expires_at" in update_data:
                update_data["expires_at"] = _closing_date(update_data["expires_at"], link.expires_at)

            # Check for duplicate name if name is being updated
            if "name" in update_data:
                name = update_data["name"].strip()
                if not name:
                    raise ValueError("Link name cannot be empty")
                link.name = name

            # Update other fields
            updatable_fields = [
                "allowed_categories",
                "expires_at",
                "usage_limit",
                "is_active",
                "form_description",
                "requires_approval",
                "fee",
                "question_ids",
            ]
            for field in updatable_fields:
                if field in update_data:
                    setattr(link, field, update_data[field])

            db.session.commit()

            current_app.logger.info(f"Registration link updated: {link.name}")
            return link

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(
                f"Database error in update_registration_link: {str(e)}"
            )
            raise Exception("Failed to update registration link due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in update_registration_link: {str(e)}"
            )
            raise Exception("Failed to update registration link")

    def delete_registration_link(self, link_id: str) -> bool:
        """Delete a registration link"""
        try:
            link = self.get_registration_link_by_id(link_id)
            if not link:
                return False

            # Check if link has registrations
            if len(link.registrations) > 0:
                raise ValueError(
                    "Cannot delete registration link with existing registrations"
                )

            db.session.delete(link)
            db.session.commit()

            current_app.logger.info(f"Registration link deleted: {link.name}")
            return True

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(
                f"Database error in delete_registration_link: {str(e)}"
            )
            raise Exception("Failed to delete registration link due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in delete_registration_link: {str(e)}"
            )
            raise Exception("Failed to delete registration link")

    def toggle_registration_link(self, link_id: str) -> Optional[RegistrationLink]:
        """Toggle registration link active status"""
        try:
            link = self.get_registration_link_by_id(link_id)
            if not link:
                return None

            link.is_active = not link.is_active
            db.session.commit()

            status = "activated" if link.is_active else "deactivated"
            current_app.logger.info(f"Registration link {status}: {link.name}")
            return link

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(
                f"Database error in toggle_registration_link: {str(e)}"
            )
            raise Exception("Failed to toggle registration link due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in toggle_registration_link: {str(e)}"
            )
            raise Exception("Failed to toggle registration link")


class InventoryService:
    """Service class for inventory-related business logic"""

    def get_inventory_by_id(
        self, inventory_id: str, camp_id: str
    ) -> Optional[Inventory]:
        """Get inventory record by ID"""
        try:
            return Inventory.query.filter_by(
                id=inventory_id, camp_id=camp_id, is_deleted=False
            ).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_inventory_by_id: {str(e)}")
            return None

    def get_inventory_by_camp(self, camp_id: str) -> List[Inventory]:
        """Get all inventory records for a camp"""
        try:
            return Inventory.query.filter_by(camp_id=camp_id, is_deleted=False).all()
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_inventory_by_camp: {str(e)}"
            )
            return []

    def create_inventory(self, inventory_data: Dict[str, Any]) -> Optional[Inventory]:
        """Create a new inventory record"""
        try:
            # Validate required fields
            required_fields = ["cost", "name", "inventory_type", "quantity", "camp_id"]
            for field in required_fields:
                if field not in inventory_data or inventory_data[field] is None:
                    raise ValueError(f"Missing required field: {field}")

            # Validate cost and quantity
            if float(inventory_data["cost"]) < 0:
                raise ValueError("Cost must be non-negative")

            if int(inventory_data["quantity"]) < 0:
                raise ValueError("Quantity must be non-negative")

            # Validate inventory type
            valid_types = [
                "shirts",
                "hoodies",
                "wristbands",
                "sweat-shirts",
                "keychain",
                "caps",
                "other",
            ]
            if inventory_data["inventory_type"] not in valid_types:
                raise ValueError(
                    f"Invalid inventory type. Must be one of: {', '.join(valid_types)}"
                )

            inventory_data["is_deleted"] = False
            inventory = Inventory(**inventory_data)
            db.session.add(inventory)
            db.session.commit()

            current_app.logger.info(
                f"New inventory item created: {inventory.name} for camp {inventory_data['camp_id']}"
            )
            return inventory

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_inventory: {str(e)}")
            raise Exception("Failed to create inventory due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_inventory: {str(e)}")
            raise Exception("Failed to create inventory")

    def update_inventory(
        self, inventory_id: str, update_data: Dict[str, Any], camp_id: str
    ) -> Optional[Inventory]:
        """Update inventory record information"""
        try:
            inventory = self.get_inventory_by_id(inventory_id, camp_id)
            if not inventory:
                return None

            # Validate cost and quantity if being updated
            if "cost" in update_data and update_data["cost"] is not None:
                if float(update_data["cost"]) < 0:
                    raise ValueError("Cost must be non-negative")

            if "quantity" in update_data and update_data["quantity"] is not None:
                if int(update_data["quantity"]) < 0:
                    raise ValueError("Quantity must be non-negative")

            # Validate inventory type if being updated
            if "inventory_type" in update_data:
                valid_types = [
                    "shirts",
                    "hoodies",
                    "wristbands",
                    "sweat-shirts",
                    "keychain",
                    "caps",
                    "other",
                ]
                if update_data["inventory_type"] not in valid_types:
                    raise ValueError(
                        f"Invalid inventory type. Must be one of: {', '.join(valid_types)}"
                    )

            # Update fields
            updatable_fields = [
                "cost",
                "name",
                "description",
                "inventory_type",
                "quantity",
            ]
            for field in updatable_fields:
                if field in update_data:
                    if field == "cost" and update_data[field] is not None:
                        setattr(inventory, field, Decimal(str(update_data[field])))
                    elif field == "quantity" and update_data[field] is not None:
                        setattr(inventory, field, int(update_data[field]))
                    else:
                        if update_data[field] is not None:
                            value = (
                                update_data[field].strip()
                                if isinstance(update_data[field], str)
                                else update_data[field]
                            )
                            setattr(inventory, field, value)

            db.session.commit()

            current_app.logger.info(f"Inventory updated: {inventory.name}")
            return inventory

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_inventory: {str(e)}")
            raise Exception("Failed to update inventory due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_inventory: {str(e)}")
            raise Exception("Failed to update inventory")

    def delete_inventory(self, inventory_id: str, camp_id: str) -> bool:
        """Soft delete an inventory record"""
        try:
            inventory = self.get_inventory_by_id(inventory_id, camp_id)
            if not inventory:
                return False

            # Soft delete by setting is_deleted to True
            inventory.is_deleted = True
            db.session.commit()

            current_app.logger.info(f"Inventory deleted: {inventory.name}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_inventory: {str(e)}")
            raise Exception("Failed to delete inventory due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_inventory: {str(e)}")
            raise Exception("Failed to delete inventory")


class PurchaseService:
    """Service class for purchase-related business logic"""

    def get_purchase_by_id(
        self, purchase_id: str, camp_id: str
    ) -> Optional["Purchase"]:
        """Get purchase record by ID"""
        try:
            from .models import Purchase

            purchase = Purchase.query.filter_by(id=purchase_id, camp_id=camp_id).first()
            return purchase
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_purchase_by_id: {str(e)}")
            return None

    def get_purchases_by_camp(self, camp_id: str) -> List["Purchase"]:
        """Get all purchase records for a camp"""
        try:
            from .models import Purchase

            purchases = (
                Purchase.query.filter_by(camp_id=camp_id)
                .order_by(Purchase.purchase_date.desc())
                .all()
            )
            return purchases
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_purchases_by_camp: {str(e)}"
            )
            return []

    def create_purchase(self, purchase_data: Dict[str, Any]) -> Optional["Purchase"]:
        """Create a new purchase record"""
        try:
            from .models import Purchase

            # Validate required fields - now supporting both old and new format
            if "items" in purchase_data and purchase_data["items"]:
                # New format with items and quantities
                required_fields = ["amount", "camp_id", "items", "sold_by"]
                for field in required_fields:
                    if field not in purchase_data or purchase_data[field] is None:
                        raise ValueError(f"Missing required field: {field}")

                # Validate items structure
                if (
                    not isinstance(purchase_data["items"], list)
                    or len(purchase_data["items"]) == 0
                ):
                    raise ValueError("Items must be a non-empty list")

                # Validate each item
                inventory_ids = []
                total_quantity = 0
                for item in purchase_data["items"]:
                    if not isinstance(item, dict):
                        raise ValueError("Each item must be a dictionary")
                    if "inventory_id" not in item or "quantity" not in item:
                        raise ValueError(
                            "Each item must have inventory_id and quantity"
                        )
                    if not isinstance(item["quantity"], int) or item["quantity"] < 1:
                        raise ValueError("Quantity must be a positive integer")

                    # Validate inventory exists
                    inventory_svc = InventoryService()
                    inventory = inventory_svc.get_inventory_by_id(
                        item["inventory_id"], purchase_data["camp_id"]
                    )
                    if not inventory:
                        raise ValueError(
                            f"Inventory item {item['inventory_id']} not found"
                        )

                    # Check if enough quantity is available (only when supplying items now)
                    if purchase_data.get("is_item_supplied"):
                        if inventory.quantity < item["quantity"]:
                            raise ValueError(
                                f"Not enough quantity available for {inventory.name}. Available: {inventory.quantity}, Requested: {item['quantity']}"
                            )

                    inventory_ids.append(item["inventory_id"])
                    total_quantity += item["quantity"]

                # Create backward-compatible inventory_ids string
                purchase_data["inventory_ids"] = ",".join(inventory_ids)

                # Update inventory quantities only if items are being supplied now
                if purchase_data.get("is_item_supplied"):
                    inventory_svc = InventoryService()
                    for item in purchase_data["items"]:
                        inventory = inventory_svc.get_inventory_by_id(
                            item["inventory_id"], purchase_data["camp_id"]
                        )
                        inventory.quantity -= item["quantity"]

            else:
                # Old format with inventory_ids string - maintain backward compatibility
                required_fields = ["amount", "camp_id", "inventory_ids", "sold_by"]
                for field in required_fields:
                    if field not in purchase_data or purchase_data[field] is None:
                        raise ValueError(f"Missing required field: {field}")

                # Validate inventory_ids format (should be comma-separated string)
                if not isinstance(purchase_data["inventory_ids"], str):
                    raise ValueError("inventory_ids must be a comma-separated string")

                # Convert old format to new format for storage
                inventory_ids = purchase_data["inventory_ids"].split(",")
                items = []
                for inventory_id in inventory_ids:
                    inventory_id = inventory_id.strip()
                    if inventory_id:
                        items.append({"inventory_id": inventory_id, "quantity": 1})
                purchase_data["items"] = items

            # Validate amount
            if float(purchase_data["amount"]) <= 0:
                raise ValueError("Amount must be greater than 0")

            purchase = Purchase(**purchase_data)
            db.session.add(purchase)
            db.session.commit()

            current_app.logger.info(
                f"New purchase created: {purchase.amount} for camp {purchase_data['camp_id']}"
            )
            return purchase

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_purchase: {str(e)}")
            raise Exception("Failed to create purchase due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_purchase: {str(e)}")
            raise Exception("Failed to create purchase")

    def update_purchase(
        self, purchase_id: str, update_data: Dict[str, Any], camp_id: str
    ) -> Optional["Purchase"]:
        """Update purchase record information (supports items JSON, camper_name, and is_item_supplied).
        
        Inventory adjustment rules:
        - When toggling is_item_supplied from False->True: deduct all item quantities from inventory.
        - When toggling True->False: restock all item quantities back to inventory.
        - When is_item_supplied stays True and items change: apply the delta per inventory_id.
        - When is_item_supplied is False and items change: do not touch inventory.
        """
        try:
            from .models import Purchase  # type: ignore
            inventory_svc = InventoryService()

            purchase = self.get_purchase_by_id(purchase_id, camp_id)
            if not purchase:
                return None

            # Validate amount if being updated
            if "amount" in update_data and update_data["amount"] is not None:
                if float(update_data["amount"]) <= 0:
                    raise ValueError("Amount must be greater than 0")

            # Legacy inventory_ids (string) support: if provided and no items provided, convert to items
            new_items = None
            if "items" in update_data and update_data["items"] is not None:
                # Validate items structure
                if not isinstance(update_data["items"], list) or len(update_data["items"]) == 0:
                    raise ValueError("Items must be a non-empty list")
                tmp_items = []
                for item in update_data["items"]:
                    if not isinstance(item, dict):
                        raise ValueError("Each item must be a dictionary")
                    if "inventory_id" not in item or "quantity" not in item:
                        raise ValueError("Each item must have inventory_id and quantity")
                    if not isinstance(item["quantity"], int) or item["quantity"] < 1:
                        raise ValueError("Quantity must be a positive integer")

                    # Validate inventory exists
                    inv = inventory_svc.get_inventory_by_id(item["inventory_id"], camp_id)
                    if not inv:
                        raise ValueError(f"Inventory item {item['inventory_id']} not found")
                    tmp_items.append({"inventory_id": item["inventory_id"], "quantity": int(item["quantity"])})
                new_items = tmp_items
            elif "inventory_ids" in update_data and update_data["inventory_ids"] is not None:
                # Validate inventory_ids format (should be comma-separated string)
                if not isinstance(update_data["inventory_ids"], str):
                    raise ValueError("inventory_ids must be a comma-separated string")
                ids = [x.strip() for x in update_data["inventory_ids"].split(",") if x.strip()]
                tmp_items = []
                for inv_id in ids:
                    inv = inventory_svc.get_inventory_by_id(inv_id, camp_id)
                    if not inv:
                        raise ValueError(f"Inventory item {inv_id} not found")
                    tmp_items.append({"inventory_id": inv_id, "quantity": 1})
                new_items = tmp_items

            # Determine supply state
            old_items_list = purchase.items or []
            old_supplied = bool(purchase.is_item_supplied)
            target_supplied = old_supplied if "is_item_supplied" not in update_data or update_data["is_item_supplied"] is None else bool(update_data["is_item_supplied"])

            # If items not provided in update, keep current items
            if new_items is None:
                new_items = old_items_list

            # Helper map builders
            def to_map(items_list: List[Dict[str, Any]]) -> Dict[str, int]:
                m: Dict[str, int] = {}
                for it in items_list or []:
                    iid = str(it["inventory_id"])
                    qty = int(it.get("quantity", 0))
                    m[iid] = m.get(iid, 0) + qty
                return m

            old_map = to_map(old_items_list) if old_supplied else {}  # if not supplied, treated as zero baseline
            new_map = to_map(new_items) if target_supplied else {}     # if not going to be supplied, zero baseline

            # Compute deltas (new - old) for supplied state transitions
            all_ids = set(old_map.keys()) | set(new_map.keys())
            deltas: Dict[str, int] = {iid: new_map.get(iid, 0) - old_map.get(iid, 0) for iid in all_ids}

            # Validate inventory availability for positive deltas (deductions)
            for iid, delta in deltas.items():
                if delta > 0:
                    inv = inventory_svc.get_inventory_by_id(iid, camp_id)
                    if not inv:
                        raise ValueError(f"Inventory item {iid} not found")
                    if inv.quantity < delta:
                        raise ValueError(f"Not enough quantity available for {inv.name}. Available: {inv.quantity}, Requested additional: {delta}")

            # Apply inventory adjustments
            for iid, delta in deltas.items():
                if delta != 0:
                    inv = inventory_svc.get_inventory_by_id(iid, camp_id)
                    if not inv:
                        raise ValueError(f"Inventory item {iid} not found")
                    if delta > 0:
                        inv.quantity -= delta
                    else:
                        inv.quantity += (-delta)

            # Update purchase fields
            if "amount" in update_data and update_data["amount"] is not None:
                purchase.amount = Decimal(str(update_data["amount"]))
            if "camper_name" in update_data:
                purchase.camper_name = update_data["camper_name"]
            # Persist normalized items and inventory_ids
            purchase.items = new_items
            purchase.inventory_ids = ",".join([iid for iid in to_map(new_items).keys()]) if new_items else None
            purchase.is_item_supplied = target_supplied

            db.session.commit()

            current_app.logger.info(f"Purchase updated: {purchase.id}")
            return purchase

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_purchase: {str(e)}")
            raise Exception("Failed to update purchase due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_purchase: {str(e)}")
            raise Exception("Failed to update purchase")

    def delete_purchase(self, purchase_id: str, camp_id: str) -> bool:
        """Delete a purchase record"""
        try:
            purchase = self.get_purchase_by_id(purchase_id, camp_id)
            if not purchase:
                return False

            db.session.delete(purchase)
            db.session.commit()

            current_app.logger.info(f"Purchase deleted: {purchase.id}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_purchase: {str(e)}")
            raise Exception("Failed to delete purchase due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_purchase: {str(e)}")
            raise Exception("Failed to delete purchase")


class PledgeService:
    """Service class for pledge-related business logic"""

    def get_pledge_by_id(self, pledge_id: str, camp_id: str) -> Optional[Pledge]:
        """Get pledge record by ID"""
        try:
            return Pledge.query.filter_by(id=pledge_id, camp_id=camp_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_pledge_by_id: {str(e)}")
            return None

    def get_pledges_by_camp(self, camp_id: str) -> List[Pledge]:
        """Get all pledge records for a camp"""
        try:
            return (
                Pledge.query.filter_by(camp_id=camp_id)
                .order_by(Pledge.pledge_date.desc())
                .all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_pledges_by_camp: {str(e)}")
            return []

    def get_pledges_by_camper(self, camper_id: str, camp_id: str) -> List[Pledge]:
        """Get all pledges for a specific camper"""
        try:
            return (
                Pledge.query.filter_by(camper_id=camper_id, camp_id=camp_id)
                .order_by(Pledge.pledge_date.desc())
                .all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(
                f"Database error in get_pledges_by_camper: {str(e)}"
            )
            return []

    def create_pledge(self, pledge_data: Dict[str, Any]) -> Optional[Pledge]:
        """Create a new pledge record"""
        try:
            # Validate required fields
            required_fields = ["amount", "camper_id", "camp_id", "status"]
            for field in required_fields:
                if field not in pledge_data or pledge_data[field] is None:
                    raise ValueError(f"Missing required field: {field}")

            # Validate amount
            if float(pledge_data["amount"]) <= 0:
                raise ValueError("Amount must be greater than 0")

            # Validate status
            valid_statuses = ["pending", "fulfilled", "cancelled"]
            if pledge_data["status"] not in valid_statuses:
                raise ValueError(
                    f"Invalid status. Must be one of: {', '.join(valid_statuses)}"
                )

            # Validate camper exists and belongs to the camp
            camper = Registration.query.filter_by(
                id=pledge_data["camper_id"], camp_id=pledge_data["camp_id"]
            ).first()
            if not camper:
                raise ValueError(
                    "Invalid camper selection or camper does not belong to this camp"
                )

            pledge = Pledge(
                amount=Decimal(str(pledge_data["amount"])),
                camper_id=pledge_data["camper_id"],
                camp_id=pledge_data["camp_id"],
                status=pledge_data["status"],
                notes=pledge_data.get("notes"),
            )

            db.session.add(pledge)
            db.session.commit()

            current_app.logger.info(
                f"New pledge created: {pledge.amount} for camper {pledge_data['camper_id']} in camp {pledge_data['camp_id']}"
            )
            return pledge

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_pledge: {str(e)}")
            raise Exception("Failed to create pledge due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_pledge: {str(e)}")
            raise Exception("Failed to create pledge")

    def update_pledge(
        self, pledge_id: str, update_data: Dict[str, Any], camp_id: str
    ) -> Optional[Pledge]:
        """Update pledge record information"""
        try:
            pledge = self.get_pledge_by_id(pledge_id, camp_id)
            if not pledge:
                return None

            # Validate amount if being updated
            if "amount" in update_data and update_data["amount"] is not None:
                if float(update_data["amount"]) <= 0:
                    raise ValueError("Amount must be greater than 0")
                # Don't allow reducing pledge amount below already fulfilled amount
                new_amount = float(update_data["amount"])
                if new_amount < float(pledge.fulfilled_amount):
                    raise ValueError(f"Cannot reduce pledge amount below already fulfilled amount of {pledge.fulfilled_amount}")

            # Validate status if being updated
            if "status" in update_data:
                valid_statuses = ["pending", "fulfilled", "cancelled"]
                if update_data["status"] not in valid_statuses:
                    raise ValueError(
                        f"Invalid status. Must be one of: {', '.join(valid_statuses)}"
                    )

            # Validate camper if being updated
            if "camper_id" in update_data:
                camper = Registration.query.filter_by(
                    id=update_data["camper_id"], camp_id=camp_id
                ).first()
                if not camper:
                    raise ValueError(
                        "Invalid camper selection or camper does not belong to this camp"
                    )

            # Update fields
            updatable_fields = ["amount", "camper_id", "status", "notes"]
            for field in updatable_fields:
                if field in update_data:
                    if field == "amount" and update_data[field] is not None:
                        setattr(pledge, field, Decimal(str(update_data[field])))
                    else:
                        setattr(pledge, field, update_data[field])

            # Update status automatically based on fulfillment
            if pledge.is_fully_fulfilled() and pledge.status == "pending":
                pledge.status = "fulfilled"

            db.session.commit()

            current_app.logger.info(f"Pledge updated: {pledge.id}")
            return pledge

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_pledge: {str(e)}")
            raise Exception("Failed to update pledge due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_pledge: {str(e)}")
            raise Exception("Failed to update pledge")

    def delete_pledge(self, pledge_id: str, camp_id: str) -> bool:
        """Delete a pledge record"""
        try:
            pledge = self.get_pledge_by_id(pledge_id, camp_id)
            if not pledge:
                return False

            db.session.delete(pledge)
            db.session.commit()

            current_app.logger.info(f"Pledge deleted: {pledge.id}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_pledge: {str(e)}")
            raise Exception("Failed to delete pledge due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_pledge: {str(e)}")
            raise Exception("Failed to delete pledge")

    def get_camp_pledge_stats(self, camp_id: str) -> Dict[str, Any]:
        """Get pledge statistics for a camp including partial fulfillment stats"""
        try:
            pledges = self.get_pledges_by_camp(camp_id)

            total_pledges = len(pledges)
            total_pledged_amount = sum(float(pledge.amount) for pledge in pledges)
            total_fulfilled_amount = sum(float(pledge.fulfilled_amount) for pledge in pledges)

            pending_pledges = [p for p in pledges if p.status == "pending"]
            fulfilled_pledges = [p for p in pledges if p.status == "fulfilled"]
            cancelled_pledges = [p for p in pledges if p.status == "cancelled"]

            pending_pledged_amount = sum(float(pledge.amount) for pledge in pending_pledges)
            pending_fulfilled_amount = sum(float(pledge.fulfilled_amount) for pledge in pending_pledges)
            pending_outstanding_amount = sum(pledge.get_outstanding_balance() for pledge in pending_pledges)

            fulfilled_amount = sum(float(pledge.amount) for pledge in fulfilled_pledges)
            cancelled_amount = sum(float(pledge.amount) for pledge in cancelled_pledges)

            # Partially fulfilled pledges (have some fulfillment but not complete)
            partially_fulfilled = [p for p in pledges if float(p.fulfilled_amount) > 0 and not p.is_fully_fulfilled()]

            return {
                "total_pledges": total_pledges,
                "total_pledged_amount": total_pledged_amount,
                "total_fulfilled_amount": total_fulfilled_amount,
                "total_outstanding_amount": total_pledged_amount - total_fulfilled_amount,
                "pending_pledges": len(pending_pledges),
                "pending_pledged_amount": pending_pledged_amount,
                "pending_fulfilled_amount": pending_fulfilled_amount,
                "pending_outstanding_amount": pending_outstanding_amount,
                "fulfilled_pledges": len(fulfilled_pledges),
                "fulfilled_amount": fulfilled_amount,
                "cancelled_pledges": len(cancelled_pledges),
                "cancelled_amount": cancelled_amount,
                "partially_fulfilled_pledges": len(partially_fulfilled),
                "fulfillment_rate": (
                    (total_fulfilled_amount / total_pledged_amount * 100)
                    if total_pledged_amount > 0
                    else 0
                ),
            }

        except Exception as e:
            current_app.logger.error(f"Error in get_camp_pledge_stats: {str(e)}")
            return {
                "total_pledges": 0,
                "total_pledged_amount": 0,
                "total_fulfilled_amount": 0,
                "total_outstanding_amount": 0,
                "pending_pledges": 0,
                "pending_pledged_amount": 0,
                "pending_fulfilled_amount": 0,
                "pending_outstanding_amount": 0,
                "fulfilled_pledges": 0,
                "fulfilled_amount": 0,
                "cancelled_pledges": 0,
                "cancelled_amount": 0,
                "partially_fulfilled_pledges": 0,
                "fulfillment_rate": 0,
            }

    def change_pledge_status(
        self, pledge_id: str, new_status: str, camp_id: str
    ) -> Optional[Pledge]:
        """Change the status of a pledge between pending, fulfilled, and cancelled"""
        try:
            pledge = self.get_pledge_by_id(pledge_id, camp_id)
            if not pledge:
                return None

            # Validate status
            valid_statuses = ["pending", "fulfilled", "cancelled"]
            if new_status not in valid_statuses:
                raise ValueError(
                    f"Invalid status. Must be one of: {', '.join(valid_statuses)}"
                )

            # Check if status is actually changing
            if pledge.status == new_status:
                raise ValueError(f"Pledge is already {new_status}")

            old_status = pledge.status
            pledge.status = new_status

            # If changing to fulfilled, ensure the pledge amount is fully marked as fulfilled
            if new_status == "fulfilled" and old_status != "fulfilled":
                # Set fulfilled_amount to full pledge amount if changing to fulfilled
                remaining_amount = pledge.get_outstanding_balance()
                if remaining_amount > 0:
                    pledge.fulfilled_amount = pledge.amount

            db.session.commit()

            current_app.logger.info(
                f"Pledge status changed: {pledge.id} from {old_status} to {new_status}"
            )
            return pledge

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(
                f"Database error in change_pledge_status: {str(e)}"
            )
            raise Exception("Failed to change pledge status due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(
                f"Unexpected error in change_pledge_status: {str(e)}"
            )
            raise Exception("Failed to change pledge status")

    def add_fulfillment(self, pledge_id: str, fulfillment_data: Dict[str, Any], recorded_by: str, camp_id: str) -> Optional['PledgeFulfillment']:
        """Add a partial fulfillment to a pledge"""
        try:
            from .models import PledgeFulfillment
            
            # Validate required fields
            required_fields = ["amount", "payment_method"]
            for field in required_fields:
                if field not in fulfillment_data or fulfillment_data[field] is None:
                    raise ValueError(f"Missing required field: {field}")

            pledge = self.get_pledge_by_id(pledge_id, camp_id)
            if not pledge:
                raise ValueError("Pledge not found")

            fulfillment_amount = float(fulfillment_data["amount"])
            
            # Validate fulfillment amount
            if fulfillment_amount <= 0:
                raise ValueError("Fulfillment amount must be greater than 0")

            if not pledge.can_add_fulfillment(fulfillment_amount):
                outstanding = pledge.get_outstanding_balance()
                raise ValueError(f"Fulfillment amount ({fulfillment_amount}) exceeds outstanding balance ({outstanding})")

            # Validate payment method
            valid_payment_methods = ['momo', 'cash', 'cheque', 'bank_transfer', 'card']
            if fulfillment_data["payment_method"] not in valid_payment_methods:
                raise ValueError(f"Invalid payment method. Must be one of: {', '.join(valid_payment_methods)}")

            # Create fulfillment record
            fulfillment = PledgeFulfillment(
                pledge_id=pledge_id,
                amount=Decimal(str(fulfillment_amount)),
                payment_method=fulfillment_data["payment_method"],
                recorded_by=recorded_by,
                reference_number=fulfillment_data.get("reference_number"),
                notes=fulfillment_data.get("notes"),
                camp_id=camp_id
            )

            # Update pledge fulfilled amount
            pledge.fulfilled_amount = Decimal(str(float(pledge.fulfilled_amount) + fulfillment_amount))

            # Update pledge status if now fully fulfilled
            if pledge.is_fully_fulfilled() and pledge.status == "pending":
                pledge.status = "fulfilled"

            # Create financial record for the fulfillment
            financial_data = {
                "amount": fulfillment_amount,
                "received_by": recorded_by,
                "transaction_type": "income",
                "transaction_category": "pledge",
                "date": datetime.now(timezone.utc),
                "description": f"Pledge fulfillment - {fulfillment_amount} (Partial: {pledge.fulfilled_amount}/{pledge.amount})",
                "payment_method": fulfillment_data["payment_method"],
                "approved_by": recorded_by,
            }
            add_entry(camp_id, financial_data, commit=False)

            db.session.add(fulfillment)
            db.session.commit()

            current_app.logger.info(
                f"Pledge fulfillment added: {fulfillment_amount} to pledge {pledge_id}"
            )
            return fulfillment

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in add_fulfillment: {str(e)}")
            raise Exception("Failed to add fulfillment due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in add_fulfillment: {str(e)}")
            raise Exception("Failed to add fulfillment")

    def get_pledge_fulfillments(self, pledge_id: str, camp_id: str) -> List['PledgeFulfillment']:
        """Get all fulfillments for a pledge"""
        try:
            from .models import PledgeFulfillment
            
            pledge = self.get_pledge_by_id(pledge_id, camp_id)
            if not pledge:
                return []
                
            return (
                PledgeFulfillment.query.filter_by(pledge_id=pledge_id, camp_id=camp_id)
                .order_by(PledgeFulfillment.fulfillment_date.desc())
                .all()
            )
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_pledge_fulfillments: {str(e)}")
            return []

    def get_fulfillment_by_id(self, fulfillment_id: str, camp_id: str) -> Optional['PledgeFulfillment']:
        """Get a specific fulfillment by ID"""
        try:
            from .models import PledgeFulfillment
            return PledgeFulfillment.query.filter_by(id=fulfillment_id, camp_id=camp_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_fulfillment_by_id: {str(e)}")
            return None

    def delete_fulfillment(self, fulfillment_id: str, camp_id: str) -> bool:
        """Delete a fulfillment record and adjust pledge accordingly"""
        try:
            from .models import PledgeFulfillment
            
            fulfillment = self.get_fulfillment_by_id(fulfillment_id, camp_id)
            if not fulfillment:
                return False

            pledge = self.get_pledge_by_id(fulfillment.pledge_id, camp_id)
            if not pledge:
                return False

            # Adjust pledge fulfilled amount
            pledge.fulfilled_amount = Decimal(str(float(pledge.fulfilled_amount) - float(fulfillment.amount)))
            
            # Update pledge status if no longer fully fulfilled
            if pledge.status == "fulfilled" and not pledge.is_fully_fulfilled():
                pledge.status = "pending"

            # Create reversal financial record
            financial_data = {
                "amount": float(fulfillment.amount),
                "received_by": "System",
                "transaction_type": "expense",
                "transaction_category": "other",
                "date": datetime.now(timezone.utc),
                "description": f"Pledge fulfillment reversal - {fulfillment.amount}",
                "payment_method": fulfillment.payment_method,
                "approved_by": "System",
            }
            add_entry(camp_id, financial_data, commit=False)

            db.session.delete(fulfillment)
            db.session.commit()

            current_app.logger.info(f"Pledge fulfillment deleted: {fulfillment_id}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_fulfillment: {str(e)}")
            raise Exception("Failed to delete fulfillment due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_fulfillment: {str(e)}")
            raise Exception("Failed to delete fulfillment")


class RoomService:
    """Service class for room-related business logic"""

    def get_room_by_id(self, room_id: str) -> Optional[Room]:
        """Get room by ID"""
        try:
            return Room.query.filter_by(id=room_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_room_by_id: {str(e)}")
            return None

    def get_camp_rooms(self, camp_id: str) -> List[Room]:
        """Get all rooms for a camp"""
        try:
            return Room.query.filter_by(camp_id=camp_id).order_by(Room.hostel_name, Room.block, Room.room_number).all()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_rooms: {str(e)}")
            return []

    def create_room(self, room_data: Dict[str, Any]) -> Optional[Room]:
        """Create a new room"""
        try:
            # Validate required fields
            required_fields = ["hostel_name", "room_number", "room_gender", "camp_id"]
            for field in required_fields:
                if field not in room_data or not room_data[field]:
                    raise ValueError(f"Missing required field: {field}")

            # Validate room_gender
            valid_genders = ["male", "female", "other"]
            if room_data["room_gender"] not in valid_genders:
                raise ValueError(f"Invalid room gender. Must be one of: {', '.join(valid_genders)}")

            # Validate numeric fields
            if "room_capacity" in room_data and room_data["room_capacity"] is not None:
                if int(room_data["room_capacity"]) < 1:
                    raise ValueError("Room capacity must be at least 1")

            if "extra_beds" in room_data and room_data["extra_beds"] is not None:
                if int(room_data["extra_beds"]) < 0:
                    raise ValueError("Extra beds must be non-negative")

            # Check for duplicate room in the same camp
            existing_room = Room.query.filter_by(
                hostel_name=room_data["hostel_name"].strip(),
                block=room_data.get("block", "").strip() if room_data.get("block") else None,
                room_number=room_data["room_number"].strip(),
                camp_id=room_data["camp_id"]
            ).first()

            if existing_room:
                raise ValueError("A room with this hostel name, block, and room number already exists in this camp")

            new_room = Room(
                hostel_name=room_data["hostel_name"].strip(),
                block=room_data.get("block", "").strip() if room_data.get("block") else None,
                room_number=room_data["room_number"].strip(),
                room_capacity=int(room_data.get("room_capacity", 1)),
                is_special_room=room_data.get("is_special_room", False),
                extra_beds=int(room_data.get("extra_beds", 0)),
                room_gender=room_data["room_gender"],
                is_damaged=room_data.get("is_damaged", False),
                misc_info=room_data.get("misc_info"),
                camp_id=room_data["camp_id"],
                adjoining_to=room_data.get("adjoining_to")
            )

            db.session.add(new_room)
            db.session.commit()

            current_app.logger.info(f"New room created: {new_room.hostel_name} {new_room.block}-{new_room.room_number} for camp {room_data['camp_id']}")
            return new_room

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_room: {str(e)}")
            raise Exception("Failed to create room due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_room: {str(e)}")
            raise Exception("Failed to create room")

    def update_room(self, room_id: str, update_data: Dict[str, Any]) -> Optional[Room]:
        """Update room information"""
        try:
            room = self.get_room_by_id(room_id)
            if not room:
                return None

            # Validate room_gender if being updated
            if "room_gender" in update_data:
                valid_genders = ["male", "female", "other"]
                if update_data["room_gender"] not in valid_genders:
                    raise ValueError(f"Invalid room gender. Must be one of: {', '.join(valid_genders)}")

            # Validate numeric fields if being updated
            if "room_capacity" in update_data and update_data["room_capacity"] is not None:
                if int(update_data["room_capacity"]) < 1:
                    raise ValueError("Room capacity must be at least 1")

            if "extra_beds" in update_data and update_data["extra_beds"] is not None:
                if int(update_data["extra_beds"]) < 0:
                    raise ValueError("Extra beds must be non-negative")

            # Check for duplicate room if key fields are being updated
            if any(field in update_data for field in ["hostel_name", "block", "room_number"]):
                hostel_name = update_data.get("hostel_name", room.hostel_name).strip()
                block = update_data.get("block", room.block)
                if block:
                    block = block.strip()
                room_number = update_data.get("room_number", room.room_number).strip()

                existing_room = Room.query.filter_by(
                    hostel_name=hostel_name,
                    block=block,
                    room_number=room_number,
                    camp_id=room.camp_id
                ).filter(Room.id != room_id).first()

                if existing_room:
                    raise ValueError("A room with this hostel name, block, and room number already exists in this camp")

            # Update fields
            updatable_fields = [
                "hostel_name", "block", "room_number", "room_capacity", 
                "is_special_room", "extra_beds", "room_gender", "is_damaged", 
                "misc_info", "adjoining_to"
            ]
            
            for field in updatable_fields:
                if field in update_data:
                    if field in ["room_capacity", "extra_beds"] and update_data[field] is not None:
                        setattr(room, field, int(update_data[field]))
                    elif field in ["hostel_name", "room_number"] and update_data[field] is not None:
                        setattr(room, field, update_data[field].strip())
                    elif field == "block" and update_data[field] is not None:
                        setattr(room, field, update_data[field].strip() if update_data[field] else None)
                    else:
                        setattr(room, field, update_data[field])

            db.session.commit()

            current_app.logger.info(f"Room updated: {room.hostel_name} {room.block}-{room.room_number}")
            return room

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_room: {str(e)}")
            raise Exception("Failed to update room due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_room: {str(e)}")
            raise Exception("Failed to update room")

    def delete_room(self, room_id: str) -> bool:
        """Delete a room"""
        try:
            room = self.get_room_by_id(room_id)
            if not room:
                return False

            # Check if room has active allocations
            active_allocations = [allocation for allocation in room.room_allocations if allocation.is_active]
            if active_allocations:
                raise ValueError("Cannot delete room with active allocations")

            db.session.delete(room)
            db.session.commit()

            current_app.logger.info(f"Room deleted: {room.hostel_name} {room.block}-{room.room_number}")
            return True

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_room: {str(e)}")
            raise Exception("Failed to delete room due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_room: {str(e)}")
            raise Exception("Failed to delete room")

class RoomAllocationService:
    """Service class for room allocation-related business logic"""

    def get_allocation_by_id(self, allocation_id: str) -> Optional[RoomAllocation]:
        """Get room allocation by ID"""
        try:
            return RoomAllocation.query.filter_by(id=allocation_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_allocation_by_id: {str(e)}")
            return None

    def get_camp_allocations(self, camp_id: str, active_only: bool = True) -> List[RoomAllocation]:
        """Get all room allocations for a camp"""
        try:
            query = RoomAllocation.query.filter_by(camp_id=camp_id)
            if active_only:
                query = query.filter_by(is_active=True)
            
            return query.options(
                db.joinedload(RoomAllocation.room).selectinload(Room.room_allocations),
                db.joinedload(RoomAllocation.registration),
                db.joinedload(RoomAllocation.allocator),
            ).order_by(RoomAllocation.allocation_date.desc()).all()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_allocations: {str(e)}")
            return []

    def get_registration_allocation(self, registration_id: str, camp_id: str) -> Optional[RoomAllocation]:
        """Get active room allocation for a registration"""
        try:
            return RoomAllocation.query.filter_by(
                registration_id=registration_id,
                camp_id=camp_id,
                is_active=True
            ).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_registration_allocation: {str(e)}")
            return None

    def allocate_room(self, allocation_data: Dict[str, Any], allocated_by: str) -> List[RoomAllocation]:
        """Allocate multiple registrations to a room"""
        try:
            # Validate required fields
            required_fields = ["room_id", "registration_ids", "camp_id"]
            for field in required_fields:
                if field not in allocation_data or not allocation_data[field]:
                    raise ValueError(f"Missing required field: {field}")

            # Lock the room so two people cannot both take the last bed
            room = Room.query.filter_by(
                id=allocation_data["room_id"]
            ).populate_existing().with_for_update().first()
            if not room:
                raise ValueError("Room not found")

            if room.camp_id != allocation_data["camp_id"]:
                raise ValueError("Room does not belong to this camp")

            if room.is_damaged:
                raise ValueError("Cannot allocate to a damaged room")

            # Get registrations and validate
            registration_ids = allocation_data["registration_ids"]
            if not isinstance(registration_ids, list) or len(registration_ids) == 0:
                raise ValueError("At least one registration ID must be provided")

            registrations = []
            for reg_id in registration_ids:
                registration = Registration.query.filter_by(
                    id=reg_id, camp_id=allocation_data["camp_id"], status=Registration.REGISTERED
                ).first()
                if not registration:
                    raise ValueError("One of those campers is not registered in this camp")
                
                # Check if registration already has an active allocation
                existing_allocation = self.get_registration_allocation(reg_id, allocation_data["camp_id"])
                if existing_allocation:
                    raise ValueError(f"{registration.surname} {registration.last_name} already has a room")
                
                registrations.append(registration)

            # Check room capacity
            current_occupancy = room.get_current_occupancy()
            available_capacity = room.get_available_capacity()
            
            if len(registrations) > available_capacity:
                raise ValueError(f"Room has only {available_capacity} available spaces, but {len(registrations)} registrations were provided")

            # Check gender compatibility
            for registration in registrations:
                if room.room_gender != "other" and registration.sex != "other":
                    if room.room_gender != registration.sex:
                        raise ValueError(f"Gender mismatch: Room is for {room.room_gender} but registration {registration.surname} {registration.last_name} is {registration.sex}")

            # Create allocations
            allocations = []
            for registration in registrations:
                allocation = RoomAllocation(
                    room_id=allocation_data["room_id"],
                    registration_id=registration.id,
                    camp_id=allocation_data["camp_id"],
                    allocated_by=allocated_by,
                    notes=allocation_data.get("notes")
                )
                
                db.session.add(allocation)
                allocations.append(allocation)

            db.session.commit()

            # Send notifications to allocated campers
            for allocation in allocations:
                self._send_allocation_notification(allocation)

            current_app.logger.info(f"Room allocated: {len(allocations)} registrations allocated to room {room.hostel_name} {room.block}-{room.room_number}")
            return allocations

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in allocate_room: {str(e)}")
            raise Exception("Failed to allocate room due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in allocate_room: {str(e)}")
            raise Exception("Failed to allocate room")

    def update_allocation(self, allocation_id: str, update_data: Dict[str, Any]) -> Optional[RoomAllocation]:
        """Update room allocation information"""
        try:
            allocation = self.get_allocation_by_id(allocation_id)
            if not allocation:
                return None

            if update_data.get("is_active") and not allocation.is_active:
                raise ValueError("Assign the camper to the room again instead")

            # Update fields
            updatable_fields = ["is_active", "notes"]
            for field in updatable_fields:
                if field in update_data:
                    setattr(allocation, field, update_data[field])

            db.session.commit()

            current_app.logger.info(f"Room allocation updated: {allocation.id}")
            return allocation

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_allocation: {str(e)}")
            raise Exception("Failed to update allocation due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_allocation: {str(e)}")
            raise Exception("Failed to update allocation")

    def deallocate_room(self, allocation_id: str) -> bool:
        """Take a camper out of a room. Whether they have arrived does not change."""
        try:
            allocation = self.get_allocation_by_id(allocation_id)
            if not allocation:
                return False

            db.session.delete(allocation)
            db.session.commit()

            current_app.logger.info(f"Room deallocated: allocation {allocation.id}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in deallocate_room: {str(e)}")
            raise Exception("Failed to deallocate room due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in deallocate_room: {str(e)}")
            raise Exception("Failed to deallocate room")

    def _send_allocation_notification(self, allocation: RoomAllocation) -> None:
        """Send room allocation notification to camper via SMS and email using threads"""
        try:
            registration = allocation.registration
            room = allocation.room
            camp_name = registration.camp.name
            camper_name = f"{registration.surname} {registration.last_name}"

            # Create room description
            room_description = f"{room.hostel_name}"
            if room.block:
                room_description += f", Block {room.block}"
            room_description += f", Room {room.room_number}"

            # SMS message
            sms_message = (
                f"Hi {camper_name}! You've been allocated to {room_description} "
                f"for {camp_name}. Your camper code is {registration.camper_code}. "
                f"See you at service!"
            )

            # Email message
            email_subject = f"Room Allocation - {camp_name}"
            email_message = f"""
Dear {camper_name},

Great news! Your room has been allocated for {camp_name}.

Room Details:
- Hostel: {room.hostel_name}
- Block: {room.block or 'N/A'}
- Room Number: {room.room_number}
- Camper Code: {registration.camper_code}

Additional Information:
- Room Capacity: {room.room_capacity + room.extra_beds} people
{f"- Notes: {allocation.notes}" if allocation.notes else ""}

We're excited to have you at camp!

Best regards,
The Camp Management Team
            """

            send_text(registration.camp.organisation, registration.phone_number, sms_message)
            send_email(registration.email, email_subject, email_message)

        except Exception as e:
            current_app.logger.error(f"Error in _send_allocation_notification: {str(e)}")
            # Don't raise the exception to avoid breaking the allocation process


class FoodService:
    """Service class for food-related business logic"""

    def get_food_by_id(self, food_id: str) -> Optional['Food']:
        """Get food by ID"""
        try:
            from .models import Food
            return Food.query.filter_by(id=food_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_food_by_id: {str(e)}")
            return None

    def get_camp_foods(self, camp_id: str, category: str = None, date: datetime = None) -> List['Food']:
        """Get all foods for a camp, optionally filtered by category and date"""
        try:
            from .models import Food
            query = Food.query.filter_by(camp_id=camp_id)
            
            if category:
                query = query.filter_by(category=category.lower())
            
            if date:
                # Filter by date (ignoring time)
                query = query.filter(db.func.date(Food.date) == date.date())
            
            return query.order_by(Food.date.desc(), Food.category).all()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_foods: {str(e)}")
            return []

    def create_food(self, food_data: Dict[str, Any]) -> Optional['Food']:
        """Create a new food entry"""
        try:
            from .models import Food
            
            # Validate required fields
            required_fields = ["name", "quantity", "vendor", "date", "category", "camp_id"]
            for field in required_fields:
                if field not in food_data or food_data[field] is None:
                    raise ValueError(f"Missing required field: {field}")

            # Validate category
            valid_categories = ["lunch", "supper", "snacks", "breakfast"]
            if food_data["category"].lower() not in valid_categories:
                raise ValueError(f"Invalid category. Must be one of: {', '.join(valid_categories)}")

            # Validate quantity
            if int(food_data["quantity"]) < 1:
                raise ValueError("Quantity must be at least 1")

            # Convert date string to datetime if needed
            if isinstance(food_data["date"], str):
                food_data["date"] = datetime.fromisoformat(food_data["date"])

            new_food = Food(
                name=food_data["name"].strip(),
                quantity=int(food_data["quantity"]),
                vendor=food_data["vendor"].strip(),
                date=food_data["date"],
                category=food_data["category"].lower(),
                camp_id=food_data["camp_id"]
            )

            db.session.add(new_food)
            db.session.commit()

            current_app.logger.info(f"New food created: {new_food.name} ({new_food.quantity}) for camp {food_data['camp_id']}")
            return new_food

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in create_food: {str(e)}")
            raise Exception("Failed to create food due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in create_food: {str(e)}")
            raise Exception("Failed to create food")

    def update_food(self, food_id: str, update_data: Dict[str, Any]) -> Optional['Food']:
        """Update food information"""
        try:
            food = self.get_food_by_id(food_id)
            if not food:
                return None

            # Validate category if being updated
            if "category" in update_data:
                valid_categories = ["lunch", "supper", "snacks", "breakfast"]
                if update_data["category"].lower() not in valid_categories:
                    raise ValueError(f"Invalid category. Must be one of: {', '.join(valid_categories)}")

            # Validate quantity if being updated
            if "quantity" in update_data and update_data["quantity"] is not None:
                if int(update_data["quantity"]) < 0:
                    raise ValueError("Quantity must be non-negative")

            # Update fields
            updatable_fields = ["name", "quantity", "vendor", "date", "category"]
            for field in updatable_fields:
                if field in update_data:
                    if field == "quantity" and update_data[field] is not None:
                        setattr(food, field, int(update_data[field]))
                    elif field == "category" and update_data[field] is not None:
                        setattr(food, field, update_data[field].lower())
                    elif field == "date" and update_data[field] is not None:
                        date_val = update_data[field]
                        if isinstance(date_val, str):
                            date_val = datetime.fromisoformat(date_val)
                        setattr(food, field, date_val)
                    elif field in ["name", "vendor"] and update_data[field] is not None:
                        setattr(food, field, update_data[field].strip())

            db.session.commit()

            current_app.logger.info(f"Food updated: {food.name}")
            return food

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in update_food: {str(e)}")
            raise Exception("Failed to update food due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in update_food: {str(e)}")
            raise Exception("Failed to update food")

    def delete_food(self, food_id: str) -> bool:
        """Delete a food entry"""
        try:
            food = self.get_food_by_id(food_id)
            if not food:
                return False

            # Check if food has allocations
            from .models import FoodAllocation
            allocations = FoodAllocation.query.filter_by(food_id=food_id).count()
            if allocations > 0:
                allocations = FoodAllocation.query.filter_by(food_id=food_id).all()
                for allocation in allocations:
                    db.session.delete(allocation)
                # db.session.commit()
                # raise ValueError("Cannot delete food with existing allocations")

            db.session.delete(food)
            db.session.commit()

            current_app.logger.info(f"Food deleted: {food.name}")
            return True

        except ValueError:
            raise
        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in delete_food: {str(e)}")
            raise Exception("Failed to delete food due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in delete_food: {str(e)}")
            raise Exception("Failed to delete food")

class FoodAllocationService:
    """Service class for food allocation-related business logic with race condition protection"""

    def get_allocation_by_id(self, allocation_id: str) -> Optional['FoodAllocation']:
        """Get food allocation by ID"""
        try:
            from .models import FoodAllocation
            return FoodAllocation.query.filter_by(id=allocation_id).first()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_allocation_by_id: {str(e)}")
            return None

    def get_camp_allocations(self, camp_id: str, food_category: str = None) -> List['FoodAllocation']:
        """Get all food allocations for a camp"""
        try:
            from .models import FoodAllocation, Food
            
            query = FoodAllocation.query.filter_by(camp_id=camp_id)
            
            if food_category:
                query = query.join(Food).filter(Food.category == food_category.lower())
            
            return query.order_by(FoodAllocation.allocation_date.desc()).all()
        except SQLAlchemyError as e:
            current_app.logger.error(f"Database error in get_camp_allocations: {str(e)}")
            return []

    def deallocate_food(self, allocation_id: str) -> bool:
        """Remove a food allocation"""
        try:
            allocation = self.get_allocation_by_id(allocation_id)
            if not allocation:
                return False

            db.session.delete(allocation)
            db.session.commit()

            current_app.logger.info(f"Food allocation removed: {allocation.id}")
            return True

        except SQLAlchemyError as e:
            db.session.rollback()
            current_app.logger.error(f"Database error in deallocate_food: {str(e)}")
            raise Exception("Failed to deallocate food due to database error")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Unexpected error in deallocate_food: {str(e)}")
            raise Exception("Failed to deallocate food")
