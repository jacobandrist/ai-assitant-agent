import sqlite3
from pathlib import Path
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def database(path):
    engine = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread': False})

    @event.listens_for(engine, 'connect')
    def configure(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('PRAGMA busy_timeout=5000')

    return engine, sessionmaker(engine, expire_on_commit=False)


V1 = {'meals', 'workouts', 'workout_exercises', 'study_sessions', 'water_entries', 'activities', 'daily_goals', 'chat_history'}


def initialize(engine):
    from . import models, knowledge_models  # noqa: F401
    with engine.connect() as connection:
        version = connection.exec_driver_sql('PRAGMA user_version').scalar()
    if version not in (0, 1, 2):
        raise RuntimeError('Unsupported database schema; restore matching application version.')
    if version == 2:
        return
    if version == 1:
        path = Path(engine.url.database)
        backup = path.with_name(path.name + '.pre-v2.bak')
        if not backup.exists():
            # SQLite backup includes WAL state; never copy an open DB file directly.
            with sqlite3.connect(path) as source, sqlite3.connect(backup) as target:
                source.backup(target)
            backup.chmod(0o600)
    with engine.connect() as connection:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
        try:
            version = connection.exec_driver_sql('PRAGMA user_version').scalar()
            if version == 0:
                for table in Base.metadata.sorted_tables:
                    if table.name in V1:
                        table.create(connection, checkfirst=True)
                connection.exec_driver_sql('PRAGMA user_version=1')
                version = 1
            if version == 1:
                # Migration 002: add only new tables and full-text indexes. No ALTER,
                # DROP, or replacement of existing user tables/rows.
                for table in Base.metadata.sorted_tables:
                    if table.name not in V1:
                        table.create(connection, checkfirst=True)
                connection.exec_driver_sql('CREATE VIRTUAL TABLE resource_search USING fts5(title, body, tokenize="unicode61")')
                connection.exec_driver_sql('''CREATE TRIGGER resource_search_insert AFTER INSERT ON resources BEGIN
                    INSERT INTO resource_search(rowid,title,body) VALUES(new.id,new.title,new.content || ' ' || new.capture_notes || ' ' || new.personal_notes); END''')
                connection.exec_driver_sql('''CREATE TRIGGER resource_search_update AFTER UPDATE ON resources BEGIN
                    DELETE FROM resource_search WHERE rowid=old.id;
                    INSERT INTO resource_search(rowid,title,body) VALUES(new.id,new.title,new.content || ' ' || new.capture_notes || ' ' || new.personal_notes); END''')
                connection.exec_driver_sql('''CREATE TRIGGER resource_search_delete AFTER DELETE ON resources BEGIN
                    DELETE FROM resource_search WHERE rowid=old.id; END''')
                connection.exec_driver_sql('PRAGMA user_version=2')
            connection.commit()
        except Exception:
            connection.rollback()
            raise
