from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit
import ipaddress
from pydantic import Field, field_validator
from .schemas import Schema, Name

Destination = Literal['knowledge', 'task', 'idea', 'wishlist', 'meals', 'workouts', 'study', 'water', 'activities', 'chat', 'clarify']


def safe_url(value):
    if not value:
        return ''
    try:
        u = urlsplit(value)
        host = (u.hostname or '').lower().rstrip('.')
        if u.scheme not in ('http', 'https') or not host or u.username or u.password or u.port not in (None, 80, 443):
            raise ValueError()
        if '.' not in host or host.endswith(('.local', '.localhost', '.internal', '.ts.net')) or host == 'localhost':
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError as exc:
            if ':' in host or host.replace('.', '').isdigit():
                raise ValueError() from exc
        else:
            if not address.is_global:
                raise ValueError()
        return value
    except ValueError:
        raise ValueError('Use a public HTTP(S) URL without credentials or custom ports.') from None


class Classification(Schema):
    destination: Destination
    title: str = Field(max_length=200)
    explanation: str = Field(max_length=2000)
    clarification: str = Field(max_length=1000)
    minutes: int | None = Field(ge=1, le=1440)
    # Scheduling is deliberately only accepted through an explicit user form.


class RouteIn(Schema):
    destination: Destination
    title: Name
    confirm_correction: bool = False
    minutes: int | None = Field(default=None, ge=1, le=1440)


class Named(Schema):
    name: Name


class TopicIn(Named):
    parent_id: int | None = None
    domain_id: int | None = None
    locked: bool = False


class CollectionIn(Named):
    description: str = Field(default='', max_length=4000)


class ResourceIn(Schema):
    title: Name
    url: str = Field(default='', max_length=2000)
    capture_notes: str = Field(default='', max_length=8000)
    content: str = Field(default='', max_length=30000)
    personal_notes: str = Field(default='', max_length=8000)
    topic_ids: list[int] = Field(default_factory=list, max_length=50)
    collection_ids: list[int] = Field(default_factory=list, max_length=50)
    tags: list[Name] = Field(default_factory=list, max_length=30)
    _url = field_validator('url')(safe_url)


class ItemIn(Schema):
    kind: Literal['task', 'idea', 'wishlist']
    title: Name
    description: str = Field(default='', max_length=8000)
    summary: str = Field(default='', max_length=8000)
    notes: str = Field(default='', max_length=8000)
    category: str = Field(default='', max_length=200)
    topic_ids: list[int] = Field(default_factory=list, max_length=50)
    due_at: datetime | None = None
    priority: Literal['low', 'normal', 'high'] = 'normal'
    status: Literal['open', 'in_progress', 'done', 'dismissed'] = 'open'
    price: float | None = Field(default=None, ge=0, le=100000000, allow_inf_nan=False)
    url: str = Field(default='', max_length=2000)
    _url = field_validator('url')(safe_url)

    @field_validator('due_at')
    @classmethod
    def aware(cls, value):
        if value and value.tzinfo is None:
            raise ValueError('Include a timezone offset.')
        return value.astimezone(timezone.utc) if value else None


class Analysis(Schema):
    summary: str = Field(max_length=6000)
    explanation: str = Field(max_length=6000)
    claims: list[str] = Field(max_length=20)
    uncertainty: str = Field(max_length=3000)
    concepts: list[Name] = Field(max_length=20)
    topic_ids: list[int] = Field(max_length=20)
    tags: list[Name] = Field(max_length=20)
    new_topic: str = Field(max_length=200)


class LearningMaterial(Schema):
    explanation: str = Field(max_length=6000)
    question: str = Field(max_length=2000)
    suggested_answer: str = Field(max_length=3000)
    exercise: str = Field(max_length=3000)


class ProgressIn(Schema):
    status: Literal['saved', 'explored', 'understood', 'practiced', 'reviewed']


class AttemptIn(Schema):
    session_id: int | None = None
    answer: str = Field(default='', max_length=8000)
    rating: Literal['again', 'hard', 'good']


class MergeIn(Schema):
    target_id: int
    confirmed: bool


class SearchQuery(Schema):
    query: str = Field(min_length=1, max_length=300)


class KnowledgeAnswer(Schema):
    answer: str = Field(max_length=8000)
    resource_ids: list[int] = Field(max_length=20)
