"""Local operator command. No web route can grant itself an administrator role."""
import argparse
from app.database import SessionLocal, init_db
from app.models.user import User
from app.models.auth_session import RoleAssignment


def main():
    parser = argparse.ArgumentParser(description="Manage SQL Agent administrative roles")
    parser.add_argument("action", choices=["grant-admin", "revoke-admin"])
    parser.add_argument("--user-id", type=int, required=True)
    args = parser.parse_args()
    init_db()
    with SessionLocal() as db:
        user = db.get(User, args.user_id)
        if user is None or not user.is_active:
            parser.error("User not found or inactive")
        assignment = db.get(RoleAssignment, user.id)
        if assignment is None:
            assignment = RoleAssignment(user_id=user.id, role="user")
            db.add(assignment)
        assignment.role = "admin" if args.action == "grant-admin" else "user"
        db.commit()
        print(f"Role updated for user {user.id}: {assignment.role}")


if __name__ == "__main__":
    main()
