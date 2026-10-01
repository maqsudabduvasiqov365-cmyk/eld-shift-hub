from sqlalchemy import select
from app.database import SessionLocal, init_db
from app.models import Member

SAMPLE = [
    ('Aziz', 'DAY SHIFT'),
    ('Bekzod', 'MAIN SHIFT'),
    ('Sardor', 'NIGHT SHIFT'),
]


def main():
    init_db()
    with SessionLocal() as db:
        for name, shift in SAMPLE:
            if not db.execute(select(Member).where(Member.name == name)).scalar_one_or_none():
                db.add(Member(name=name, shift_name=shift))
        db.commit()
    print('Seeded sample members: Aziz, Bekzod, Sardor')


if __name__ == '__main__':
    main()
