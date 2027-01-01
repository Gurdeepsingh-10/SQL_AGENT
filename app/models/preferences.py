"""Additive account preferences; existing users require no ALTER migration."""
from sqlalchemy import Column, ForeignKey, Integer, String
from app.database import Base


class AccountPreferences(Base):
    __tablename__ = "account_preferences"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    display_name = Column(String(80), nullable=False, default="")
    theme = Column(String(12), nullable=False, default="light")
    provider_mode = Column(String(16), nullable=False, default="server")
    page_size = Column(Integer, nullable=False, default=25)


class ProviderPreference(Base):
    __tablename__ = "personal_provider_preferences"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    provider = Column(String(16), primary_key=True)
    model = Column(String(120), nullable=False)
