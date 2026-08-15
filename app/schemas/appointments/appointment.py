"""appointment.read / appointment.create"""
from pydantic import BaseModel

from app.schemas.base import AbstractRequest, SuccessResponse
from app.schemas.common import Page


class Appointment(BaseModel):
    id: str
    start: str | None = None
    end: str | None = None
    status: str | None = None
    type: str | None = None
    patient_id: str | None = None
    provider_id: str | None = None
    location: str | None = None


class AppointmentCreateRequest(AbstractRequest):
    start: str
    patient_id: str
    end: str | None = None
    provider_id: str | None = None
    type: str | None = None
    location: str | None = None


class AppointmentReadResponse(SuccessResponse):
    appointments: Page[Appointment]
