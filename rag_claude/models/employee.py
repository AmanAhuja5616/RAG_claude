"""
SQLAlchemy ORM model for Employee table.
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""

    pass


# The 15 canonical office locations used throughout the entire system.
# These MUST match the location strings stored in ChromaDB weather vectors
# and are what location_mapper_tool normalises all Tavily data to.
CANONICAL_LOCATIONS: list[str] = [
    "New York, USA",
    "London, UK",
    "San Francisco, USA",
    "Berlin, Germany",
    "Tokyo, Japan",
    "Sydney, Australia",
    "Toronto, Canada",
    "Mumbai, India",
    "Singapore",
    "Paris, France",
    "Dubai, UAE",
    "São Paulo, Brazil",
    "Chicago, USA",
    "Seattle, USA",
    "Austin, USA",
]


class Employee(Base):
    """
    HR employee master table — 500 rows, 15 office locations.
    """

    __tablename__ = "employees"

    __table_args__ = (
        {
            "comment": "HR employee master table — 500 rows, 15 office locations"
        },
    )

    employee_id = Column(String(10), primary_key=True)
    name = Column(String(100), nullable=False, index=True)
    age = Column(Integer, nullable=False)
    department = Column(String(50), nullable=False, index=True)
    office_location = Column(String(100), nullable=False, index=True)
    email = Column(String(120), nullable=False, unique=True)
    salary = Column(Integer, nullable=False)
    hire_date = Column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        """Return string representation of Employee."""
        return (
            f"<Employee(employee_id={self.employee_id!r}, name={self.name!r}, "
            f"department={self.department!r}, office_location={self.office_location!r})>"
        )

    def to_dict(self) -> dict:
        """
        Convert Employee instance to plain dict.

        Returns all column values without SQLAlchemy internals.
        """
        return {
            "employee_id": self.employee_id,
            "name": self.name,
            "age": self.age,
            "department": self.department,
            "office_location": self.office_location,
            "email": self.email,
            "salary": self.salary,
            "hire_date": self.hire_date.isoformat() if self.hire_date else None,
        }
