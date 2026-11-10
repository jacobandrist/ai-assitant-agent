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


def initialize(engine):
    # Version 1 has no predecessor. Refuse unknown versions instead of silently
    # running incompatible code. Future changes require an explicit migration.
    from . import models  # noqa: F401
    with engine.begin() as connection:
        version = connection.execute(text('PRAGMA user_version')).scalar()
        if version not in (0, 1):
            raise RuntimeError('Unsupported database schema; restore matching application version.')
        Base.metadata.create_all(connection)
        connection.execute(text('PRAGMA user_version=1'))
