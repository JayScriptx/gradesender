"""
Manually view or adjust a user's credit balance. Useful while testing,
before the credit-purchase flow is built.

Usage:
    # List every user and their current credits
    python scripts/set_credits.py --list

    # Set someone's credits to an exact number
    python scripts/set_credits.py --email teacher@gmail.com --set 500

    # Add credits to whatever they currently have
    python scripts/set_credits.py --email teacher@gmail.com --add 100

Run this from inside backend/, with your virtualenv active, so it can
import the same models/database config the app uses.
"""
import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import SessionLocal
from models import User


def main():
    parser = argparse.ArgumentParser(description="View or adjust user credits")
    parser.add_argument("--email", help="User's email address")
    parser.add_argument("--set", type=int, help="Set credits to this exact value")
    parser.add_argument("--add", type=int, help="Add this many credits to the current balance")
    parser.add_argument("--list", action="store_true", help="List all users and their credits")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.list:
            users = db.query(User).all()
            if not users:
                print("No users found. (They're created on first login.)")
                return
            print(f"{'Email':35s} {'Name':25s} Credits")
            print("-" * 70)
            for u in users:
                print(f"{u.email:35s} {(u.name or ''):25s} {u.credits}")
            return

        if not args.email:
            parser.error("--email is required unless using --list")

        user = db.query(User).filter(User.email == args.email).first()
        if not user:
            print(f"No user found with email {args.email}. "
                  f"They need to log in at least once first.")
            return

        if args.set is not None:
            user.credits = args.set
        elif args.add is not None:
            user.credits += args.add
        else:
            print(f"{user.email}: {user.credits} credits")
            return

        db.commit()
        print(f"{user.email} now has {user.credits} credits")
    finally:
        db.close()


if __name__ == "__main__":
    main()
