"""
User model for authentication and user management.
"""

from sqlalchemy import Column, Integer, String, Boolean, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database import Base


class User(Base):
    """User model for storing user account information."""
    
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationship to query history
    query_history = relationship("QueryHistory", back_populates="user", cascade="all, delete-orphan")
    connections = relationship("UserConnection", back_populates="user", cascade="all, delete-orphan")
    
    role_assignment = relationship("RoleAssignment", uselist=False, cascade="all, delete-orphan")

    @property
    def role(self):
        return self.role_assignment.role if self.role_assignment and self.role_assignment.role == "admin" else "user"

    def __repr__(self):
        return f"<User(id={self.id}, email={self.email}, username={self.username})>"
