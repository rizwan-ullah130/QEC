"""
database.py
============
PostgreSQL connection layer for the QEC Students Portal.

This module ONLY sets up the SQLAlchemy engine/session and creates tables.
It does not contain any business logic — that lives in crud.py, and the
table/column definitions live in models.py.

Environment variables (see .env.example):
    DATABASE_URL   e.g. postgresql+psycopg2://user:password@host:5432/qec_db
    (or individual DB_HOST / DB_PORT / DB_NAME / DB_USER / DB_PASSWORD)
"""

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session, declarative_base

load_dotenv()

# ------------------------------------------------------------------
# Connection string
# ------------------------------------------------------------------
# Prefer a single DATABASE_URL if provided (works well with Streamlit Cloud
# secrets, Render, Railway, Supabase, etc.). Falls back to building one from
# individual DB_* variables so local development is easy too.
DATABASE_URL = os.environ.get("DATABASE_URL")

if not DATABASE_URL:
    DB_HOST = os.environ.get("DB_HOST", "localhost")
    DB_PORT = os.environ.get("DB_PORT", "5432")
    DB_NAME = os.environ.get("DB_NAME", "qec_db")
    DB_USER = os.environ.get("DB_USER", "postgres")
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "postgres")
    DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# Streamlit can also provide this via st.secrets["database"]["url"] — if the
# app is run inside Streamlit and that secret exists, prefer it. This import
# is wrapped so database.py can still be imported/tested outside Streamlit.
try:
    import streamlit as st
    if "database" in st.secrets and st.secrets["database"].get("url"):
        DATABASE_URL = st.secrets["database"]["url"]
except Exception:
    pass

# ------------------------------------------------------------------
# Engine / Session
# ------------------------------------------------------------------
# pool_pre_ping avoids "server closed the connection unexpectedly" errors
# that are common with free-tier/managed Postgres instances that close idle
# connections — very relevant for a Streamlit app that reruns constantly.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    future=True,
)

SessionLocal = scoped_session(sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True))

Base = declarative_base()


def init_db():
    """
    Creates every table declared in models.py if it doesn't already exist.
    Safe to call on every app startup — SQLAlchemy's create_all() is a no-op
    for tables that already exist.
    """
    import models  # local import to avoid circular import at module load time
    Base.metadata.create_all(bind=engine)


def get_session():
    """Returns a SQLAlchemy session. Caller is responsible for closing it
    (or use it as a context manager via `with get_session() as db:`)."""
    return SessionLocal()

# # # # New 
# # # """
# # # database.py
# # # ============
# # # PostgreSQL connection layer for the QEC Students Portal.

# # # This module ONLY sets up the SQLAlchemy engine/session and creates tables.
# # # It does not contain any business logic — that lives in crud.py, and the
# # # table/column definitions live in models.py.

# # # Environment variables (see .env.example):
# # #     DATABASE_URL   e.g. postgresql+psycopg2://user:password@host:5432/qec_db
# # #     (or individual DB_HOST / DB_PORT / DB_NAME / DB_USER / DB_PASSWORD)
# # # """

# # # import os
# # # from dotenv import load_dotenv
# # # from sqlalchemy import create_engine
# # # from sqlalchemy.orm import sessionmaker, scoped_session, declarative_base

# # # # .env file se naye variables load karne ke liye
# # # load_dotenv()

# # # # ------------------------------------------------------------------
# # # # Connection string
# # # # ------------------------------------------------------------------
# # # # .env file ke variables ko pehle check karne ke liye os.getenv use kiya hai
# # # DATABASE_URL = os.getenv("DATABASE_URL")

# # # if not DATABASE_URL:
# # #     DB_HOST = os.getenv("DB_HOST", "localhost")
# # #     DB_PORT = os.getenv("DB_PORT", "5432")
# # #     DB_NAME = os.getenv("DB_NAME", "postgres")
# # #     DB_USER = os.getenv("DB_USER", "postgres")
# # #     DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
# # #     DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# # # # Streamlit secrets check karne ke liye
# # # try:
# # #     import streamlit as st
# # #     if "database" in st.secrets and st.secrets["database"].get("url"):
# # #         DATABASE_URL = st.secrets["database"]["url"]
# # # except Exception:
# # #     pass

# # # # ------------------------------------------------------------------
# # # # Engine / Session
# # # # ------------------------------------------------------------------
# # # engine = create_engine(
# # #     DATABASE_URL,
# # #     pool_pre_ping=True,
# # #     pool_size=5,
# # #     max_overflow=10,
# # #     future=True,
# # # )

# # # SessionLocal = scoped_session(sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True))

# # # Base = declarative_base()


# # # def init_db():
# # #     """
# # #     Creates every table declared in models.py if it doesn't already exist.
# # #     """
# # #     import models  # local import to avoid circular import
# # #     Base.metadata.create_all(bind=engine)


# # # def get_session():
# # #     """Returns a SQLAlchemy session."""
# # #     return SessionLocal()

# # """
# # database.py
# # ============
# # PostgreSQL connection layer for the QEC Students Portal.
# # """

# # import os
# # from dotenv import load_dotenv
# # from sqlalchemy import create_engine
# # from sqlalchemy.orm import sessionmaker, scoped_session, declarative_base

# # # .env file se variables load karne ke liye
# # load_dotenv()

# # # Forcefully .env variables ko priority dene ke liye os.environ direct override
# # DB_HOST = os.getenv("DB_HOST", "db.lcgwrltkqubajptdqetg.supabase.co")
# # DB_PORT = os.getenv("DB_PORT", "5432")
# # DB_NAME = os.getenv("DB_NAME", "postgres")
# # DB_USER = os.getenv("DB_USER", "postgres")
# # DB_PASSWORD = os.getenv("DB_PASSWORD", "qec@12345")

# # # Direct safe connection URL string build karna
# # DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# # # ------------------------------------------------------------------
# # # Engine / Session Setup
# # # ------------------------------------------------------------------
# # engine = create_engine(
# #     DATABASE_URL,
# #     pool_pre_ping=True,
# #     pool_size=5,
# #     max_overflow=10,
# #     future=True,
# # )

# # SessionLocal = scoped_session(sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True))

# # Base = declarative_base()


# # def init_db():
# #     """
# #     Creates every table declared in models.py if it doesn't already exist.
# #     """
# #     import models  # local import to avoid circular import
# #     Base.metadata.create_all(bind=engine)


# # def get_session():
# #     """Returns a SQLAlchemy session."""
# #     return SessionLocal()

# """
# database.py
# ============
# PostgreSQL connection layer for the QEC Students Portal.
# """

# import os
# import urllib.parse
# from dotenv import load_dotenv
# from sqlalchemy import create_engine
# from sqlalchemy.orm import sessionmaker, scoped_session, declarative_base

# # .env file se variables load karne ke liye
# load_dotenv()

# # Variables fetch karna
# DB_HOST = os.getenv("DB_HOST", "db.lcgwrltkqubajptdqetg.supabase.co")
# DB_PORT = os.getenv("DB_PORT", "5432")
# DB_NAME = os.getenv("DB_NAME", "postgres")
# DB_USER = os.getenv("DB_USER", "postgres")
# raw_password = os.getenv("DB_PASSWORD", "qec@12345")

# # Password mein '@' sign ko encode karna zaroori hai taake connection URL kharab na ho
# DB_PASSWORD = urllib.parse.quote_plus(raw_password)

# # Direct safe connection URL string
# DATABASE_URL = f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# # ------------------------------------------------------------------
# # Engine / Session Setup
# # ------------------------------------------------------------------
# engine = create_engine(
#     DATABASE_URL,
#     pool_pre_ping=True,
#     pool_size=5,
#     max_overflow=10,
#     future=True,
# )

# SessionLocal = scoped_session(sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True))

# Base = declarative_base()


# def init_db():
#     """
#     Creates every table declared in models.py if it doesn't already exist.
#     """
#     import models  # local import to avoid circular import
#     Base.metadata.create_all(bind=engine)


# def get_session():
#     """Returns a SQLAlchemy session."""
#     return SessionLocal()
