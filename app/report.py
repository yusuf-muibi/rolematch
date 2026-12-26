"""A short look at what is stored. Run with: python -m app.report"""
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import get_engine
from .how_to_apply import for_job
from .models import Job


def main():
    with Session(get_engine()) as session:
        for role, reach, number in session.execute(
            select(Job.role, Job.reach, func.count()).group_by(Job.role, Job.reach).order_by(Job.role, Job.reach)
        ):
            print(f"{number:4}  {role:17} {reach}")
        ways = Counter(for_job(job).way or "not clear" for job in session.scalars(select(Job)))
        print("\nHow they take applications: " + ", ".join(f"{n} {way}" for way, n in ways.most_common()) + "\n")
        for job in session.scalars(select(Job).order_by(Job.role, Job.reach, Job.title)):
            print(f"{job.role:17} {job.reach:11} {job.title[:70]:70} {job.reach_reason[:80]}")


if __name__ == "__main__":
    main()
