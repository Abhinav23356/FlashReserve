"""Insert a small, repeatable movie catalogue for local UI demos."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Event, EventSeat, EventStatus


MOVIES = [
    ("The Last Monsoon", "Drama", "mumbai", "PVR Icon, Andheri", 249),
    ("Neon Skies", "Sci-Fi", "bengaluru", "Orion Mall Cinemas", 299),
    ("A Little More Chaos", "Comedy", "delhi", "PVR Select Citywalk", 199),
    ("Kingdom of Ash", "Fantasy", "hyderabad", "AMB Cinemas", 349),
    ("Blue Hour", "Thriller", "mumbai", "INOX Megaplex", 249),
    ("Chai & Chapters", "Romance", "delhi", "PVR Pacific Mall", 199),
    ("The Long Run", "Action", "chennai", "Luxe Cinemas", 299),
    ("Paper Planets", "Animation", "bengaluru", "PVR Vega City", 199),
    ("Midnight Frequency", "Mystery", "chennai", "PVR Grand Galada", 249),
    ("One More Summer", "Drama", "hyderabad", "PVR Inorbit", 229),
]


def main() -> None:
    now = datetime.now(UTC)
    with SessionLocal.begin() as db:
        for index, (title, category, city, venue, price) in enumerate(MOVIES):
            existing = db.scalar(select(Event).where(Event.title == title))
            if existing:
                existing.city = city
                existing.venue_name = venue
                existing.category = category
                existing.base_price = Decimal(price)
                continue
            starts_at = now + timedelta(days=1 + index, hours=18)
            event = Event(
                city=city,
                venue_name=venue,
                title=title,
                category=category,
                starts_at=starts_at,
                ends_at=starts_at + timedelta(hours=2),
                status=EventStatus.PUBLISHED,
                base_price=Decimal(price),
            )
            db.add(event)
            db.flush()
            for number in range(1, 31):
                db.add(EventSeat(
                    event_id=event.id,
                    label=f"R{(number - 1) // 10 + 1}-{(number - 1) % 10 + 1}",
                    price=Decimal(price),
                ))
        print("Movie demo catalogue is ready (existing movie events were kept).")


if __name__ == "__main__":
    main()
