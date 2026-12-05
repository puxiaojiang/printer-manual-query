"""SQLAlchemy 声明式基类（可移植类型：SQLite 测试 / PostgreSQL 生产）。"""

from __future__ import annotations

from sqlalchemy import BigInteger, Integer
from sqlalchemy.orm import DeclarativeBase

# 可移植自增大整数：PostgreSQL 用 BIGSERIAL，SQLite 用 INTEGER PRIMARY KEY
BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""
