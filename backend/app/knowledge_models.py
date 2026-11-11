"""Phase 2 tables. Existing health/activity tables remain unchanged."""
from sqlalchemy import ForeignKey, Table, Column, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base
from .models import now


def association(name, target):
    return Table(name, Base.metadata,
        Column('resource_id', ForeignKey('resources.id', ondelete='CASCADE'), primary_key=True),
        Column('target_id', ForeignKey(f'{target}.id', ondelete='CASCADE'), primary_key=True))


resource_topics = association('resource_topics', 'topics')
resource_tags = association('resource_tags', 'tags')
resource_collections = association('resource_collections', 'collections')
resource_concepts = association('resource_concepts', 'concepts')


class InboxMessage(Base):
    __tablename__ = 'inbox_messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    request_key: Mapped[str] = mapped_column(unique=True)
    fingerprint: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(default=now, index=True)
    destination: Mapped[str] = mapped_column(default='clarify')
    state: Mapped[str] = mapped_column(default='captured')
    classification: Mapped[dict] = mapped_column(JSON, default=dict)
    reply: Mapped[str] = mapped_column(Text, default='')
    target_id: Mapped[int | None]
    attachments: Mapped[list['Attachment']] = relationship(cascade='all, delete-orphan', lazy='selectin')


class Attachment(Base):
    __tablename__ = 'inbox_attachments'
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey('inbox_messages.id', ondelete='CASCADE'), index=True)
    filename: Mapped[str]
    storage_name: Mapped[str]
    media_type: Mapped[str]


class IntentEvent(Base):
    __tablename__ = 'intent_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey('inbox_messages.id'), index=True)
    created_at: Mapped[str] = mapped_column(default=now)
    data: Mapped[dict] = mapped_column(JSON)


class Domain(Base):
    __tablename__ = 'domains'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class Topic(Base):
    __tablename__ = 'topics'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('topics.id'), index=True)
    domain_id: Mapped[int | None] = mapped_column(ForeignKey('domains.id'), index=True)
    locked: Mapped[bool] = mapped_column(default=False)
    archived: Mapped[bool] = mapped_column(default=False)


class Tag(Base):
    __tablename__ = 'tags'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class Collection(Base):
    __tablename__ = 'collections'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    description: Mapped[str] = mapped_column(Text, default='')


class Concept(Base):
    __tablename__ = 'concepts'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class Resource(Base):
    __tablename__ = 'resources'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_message_id: Mapped[int | None] = mapped_column(ForeignKey('inbox_messages.id'), unique=True)
    title: Mapped[str]
    url: Mapped[str] = mapped_column(default='')
    source_type: Mapped[str] = mapped_column(default='note')
    capture_notes: Mapped[str] = mapped_column(Text, default='')
    content: Mapped[str] = mapped_column(Text, default='')
    personal_notes: Mapped[str] = mapped_column(Text, default='')
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    suggestions: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis_state: Mapped[str] = mapped_column(default='not_analyzed')
    learning_status: Mapped[str] = mapped_column(default='saved', index=True)
    review_due: Mapped[str | None] = mapped_column(index=True)
    review_interval: Mapped[int] = mapped_column(default=0)
    archived: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)
    topics: Mapped[list[Topic]] = relationship(secondary=resource_topics, lazy='selectin')
    tags: Mapped[list[Tag]] = relationship(secondary=resource_tags, lazy='selectin')
    collections: Mapped[list[Collection]] = relationship(secondary=resource_collections, lazy='selectin')
    concepts: Mapped[list[Concept]] = relationship(secondary=resource_concepts, lazy='selectin')


class OrganizerItem(Base):
    __tablename__ = 'organizer_items'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(index=True)
    source_message_id: Mapped[int | None] = mapped_column(ForeignKey('inbox_messages.id'), unique=True)
    title: Mapped[str]
    description: Mapped[str] = mapped_column(Text, default='')
    original_thought: Mapped[str] = mapped_column(Text, default='')
    summary: Mapped[str] = mapped_column(Text, default='')
    notes: Mapped[str] = mapped_column(Text, default='')
    category: Mapped[str] = mapped_column(default='')
    topic_ids: Mapped[list] = mapped_column(JSON, default=list)
    due_at: Mapped[str | None] = mapped_column(index=True)
    priority: Mapped[str] = mapped_column(default='normal')
    status: Mapped[str] = mapped_column(default='open', index=True)
    price: Mapped[float | None]
    url: Mapped[str] = mapped_column(default='')
    archived: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)


class TopicMerge(Base):
    __tablename__ = 'topic_merges'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int]
    target_id: Mapped[int]
    snapshot: Mapped[dict] = mapped_column(JSON)
    undone: Mapped[bool] = mapped_column(default=False)


class LearningSession(Base):
    __tablename__ = 'learning_sessions'
    id: Mapped[int] = mapped_column(primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey('resources.id'), index=True)
    mode: Mapped[str]
    material: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)


class ReviewAttempt(Base):
    __tablename__ = 'review_attempts'
    id: Mapped[int] = mapped_column(primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey('resources.id'), index=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey('learning_sessions.id'))
    answer: Mapped[str] = mapped_column(Text)
    rating: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)
