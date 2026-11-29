from __future__ import annotations

from typing import Any

from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.database.database_manager import DatabaseManager


class AuthServiceError(RuntimeError):
    pass


class AuthConflictError(AuthServiceError):
    pass

class AuthInvalidCredentials(AuthServiceError):
    pass


class AuthNotFoundError(AuthServiceError):
    pass


class AuthService:
    def __init__(self, manager: DatabaseManager, signing_secret: bytes) -> None:
        self.manager = manager
        self.signing_secret = signing_secret

    @staticmethod
    def _public_user(row: Any) -> dict[str, Any]:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        data: dict[str, Any] = {
            "user_id": int(row["UserId"]),
            "username": str(row["Username"]),
            "full_name": str(row["FullName"]),
            "role_name": str(row["RoleName"]),
            "is_active": bool(row["IsActive"]),
        }
        if "CreatedAt" in keys:
            data["created_at"] = row["CreatedAt"]
        if "LastLoginAt" in keys:
            data["last_login_at"] = row["LastLoginAt"]
        if "CourseCount" in keys:
            data["course_count"] = int(row["CourseCount"] or 0)
        if "ExamCount" in keys:
            data["exam_count"] = int(row["ExamCount"] or 0)
        return data

    def _token_response(self, row: Any) -> dict[str, Any]:
        return {
            "access_token": create_access_token(int(row["UserId"]), self.signing_secret),
            "token_type": "bearer",
            "expires_in": 8 * 60 * 60,
            "user": self._public_user(row),
        }

    def bootstrap_admin(self, *, username: str, full_name: str, password: str) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            count = int(conn.execute("SELECT COUNT(*) FROM Users WHERE RoleName='Admin'").fetchone()[0])
            if count:
                raise AuthConflictError("An administrator account already exists; bootstrap is disabled")
            cursor = conn.execute(
                "INSERT INTO Users (Username, FullName, PasswordHash, RoleName) VALUES (?, ?, ?, 'Admin')",
                (username.strip(), full_name.strip(), hash_password(password)),
            )
            user_id = int(cursor.lastrowid)
            conn.execute(
                "INSERT INTO AuditLogs (EntityName, EntityId, ActionType, Details) VALUES ('Users', ?, 'BOOTSTRAP_ADMIN_CREATED', 'Initial administrator account created')",
                (str(user_id),),
            )
            row = conn.execute(
                "SELECT UserId, Username, FullName, RoleName, IsActive FROM Users WHERE UserId=?",
                (user_id,),
            ).fetchone()
        return self._token_response(row)

    def login(self, *, username: str, password: str) -> dict[str, Any]:
        with self.manager.connection() as conn:
            row = conn.execute(
                "SELECT UserId, Username, FullName, PasswordHash, RoleName, IsActive FROM Users WHERE Username=? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
            if row is None or int(row["IsActive"]) != 1 or not verify_password(password, str(row["PasswordHash"])):
                raise AuthInvalidCredentials("Invalid username or password")
            conn.execute("UPDATE Users SET LastLoginAt=CURRENT_TIMESTAMP WHERE UserId=?", (row["UserId"],))
            fresh = conn.execute(
                "SELECT UserId, Username, FullName, RoleName, IsActive FROM Users WHERE UserId=?",
                (row["UserId"],),
            ).fetchone()
        return self._token_response(fresh)

    def register_user(self, *, username: str, full_name: str, password: str) -> dict[str, Any]:
        """Self-register a Teacher account and immediately issue its access token."""
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "INSERT INTO Users (Username, FullName, PasswordHash, RoleName) VALUES (?, ?, ?, 'Teacher')",
                (username.strip(), full_name.strip(), hash_password(password)),
            )
            user_id = int(cursor.lastrowid)
            conn.execute(
                "INSERT INTO AuditLogs (EntityName, EntityId, ActionType, Details) VALUES ('Users', ?, 'SELF_REGISTRATION', 'New Teacher account registered')",
                (str(user_id),),
            )
            row = conn.execute(
                "SELECT UserId, Username, FullName, RoleName, IsActive FROM Users WHERE UserId=?",
                (user_id,),
            ).fetchone()
        return self._token_response(row)

    def create_user(
        self,
        *,
        username: str,
        full_name: str,
        password: str,
        role_name: str,
        actor_user_id: int,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                "INSERT INTO Users (Username, FullName, PasswordHash, RoleName) VALUES (?, ?, ?, ?)",
                (username.strip(), full_name.strip(), hash_password(password), role_name),
            )
            user_id = int(cursor.lastrowid)
            conn.execute(
                "INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details) VALUES (?, 'Users', ?, 'USER_CREATED', ?)",
                (actor_user_id, str(user_id), f"Created user with role {role_name}"),
            )
            row = conn.execute(
                "SELECT UserId, Username, FullName, RoleName, IsActive, CreatedAt, LastLoginAt FROM Users WHERE UserId=?",
                (user_id,),
            ).fetchone()
        return self._public_user(row)

    def list_users(self) -> dict[str, Any]:
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT U.UserId, U.Username, U.FullName, U.RoleName, U.IsActive,
                          U.CreatedAt, U.LastLoginAt,
                          (SELECT COUNT(*) FROM Courses C WHERE C.CreatedByUserId=U.UserId AND C.IsActive=1) AS CourseCount,
                          (SELECT COUNT(*) FROM Exams E WHERE E.CreatedByUserId=U.UserId) AS ExamCount
                   FROM Users U
                   ORDER BY CASE U.RoleName WHEN 'Admin' THEN 1 WHEN 'Teacher' THEN 2 ELSE 3 END,
                            U.CreatedAt DESC, U.UserId DESC"""
            ).fetchall()
        items = [self._public_user(row) for row in rows]
        return {"items": items, "total": len(items)}

    def update_user(
        self,
        *,
        target_user_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
    ) -> dict[str, Any]:
        if not payload:
            raise AuthServiceError("At least one field must be provided")
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute(
                "SELECT UserId, Username, FullName, RoleName, IsActive FROM Users WHERE UserId=?",
                (target_user_id,),
            ).fetchone()
            if current is None:
                raise AuthNotFoundError(f"User {target_user_id} was not found")

            new_role = payload.get("role_name", current["RoleName"])
            new_active = int(payload["is_active"]) if "is_active" in payload else int(current["IsActive"])

            if current["RoleName"] == "Admin" and int(current["IsActive"]) == 1:
                if new_role != "Admin" or new_active == 0:
                    other_admins = int(conn.execute(
                        "SELECT COUNT(*) FROM Users WHERE RoleName='Admin' AND IsActive=1 AND UserId<>?",
                        (target_user_id,),
                    ).fetchone()[0])
                    if other_admins == 0:
                        raise AuthConflictError("لا يمكن تعطيل أو تغيير دور آخر مسؤول نظام نشط.")

            updates: list[str] = []
            params: list[Any] = []
            if "full_name" in payload and payload["full_name"] is not None:
                updates.append("FullName=?")
                params.append(payload["full_name"].strip())
            if "role_name" in payload and payload["role_name"] is not None:
                updates.append("RoleName=?")
                params.append(payload["role_name"])
            if "is_active" in payload and payload["is_active"] is not None:
                updates.append("IsActive=?")
                params.append(1 if payload["is_active"] else 0)
            if "password" in payload and payload["password"] is not None:
                updates.append("PasswordHash=?")
                params.append(hash_password(payload["password"]))

            if updates:
                conn.execute(
                    f"UPDATE Users SET {', '.join(updates)}, UpdatedAt=CURRENT_TIMESTAMP WHERE UserId=?",
                    (*params, target_user_id),
                )
                conn.execute(
                    "INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details) VALUES (?, 'Users', ?, 'USER_UPDATED', ?)",
                    (actor_user_id, str(target_user_id), f"Updated fields: {', '.join(k for k in payload if k != 'password') or 'password'}"),
                )

            row = conn.execute(
                """SELECT U.UserId, U.Username, U.FullName, U.RoleName, U.IsActive,
                          U.CreatedAt, U.LastLoginAt,
                          (SELECT COUNT(*) FROM Courses C WHERE C.CreatedByUserId=U.UserId AND C.IsActive=1) AS CourseCount,
                          (SELECT COUNT(*) FROM Exams E WHERE E.CreatedByUserId=U.UserId) AS ExamCount
                   FROM Users U WHERE U.UserId=?""",
                (target_user_id,),
            ).fetchone()
        return self._public_user(row)

