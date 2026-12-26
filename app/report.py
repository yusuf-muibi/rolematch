"""A short look at what is stored. Run with: python -m app.report"""
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .advert import read_advert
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
        unknown = Counter(name for job in session.scalars(select(Job)) for group in read_advert(job.title, job.description, job.years_min).unknown
                          for name in group.split(" or "))
        print("\nAsked for most and not known to rolematch: " + ", ".join(f"{name} {n}" for name, n in unknown.most_common(60) if n > 1))
        print("\nHow they take applications: " + ", ".join(f"{n} {way}" for way, n in ways.most_common()) + "\n")
        for job in session.scalars(select(Job).order_by(Job.role, Job.reach, Job.title)):
            how = for_job(job)
            where = how.to[0].split("@")[1] if how.to else how.site  # not the whole address, which belongs to someone
            print(f"{job.role:17} {job.reach:11} {how.way or 'not clear':9} {where[:28]:28} {job.title[:60]:60} {job.reach_reason[:70]}")


if __name__ == "__main__":
    main()
