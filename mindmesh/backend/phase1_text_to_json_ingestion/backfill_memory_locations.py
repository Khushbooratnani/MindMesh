import asyncio
import logging
from sqlalchemy import text
from app.database.connection.session import get_async_engine
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.geocoding_service import LocationIQGeocoder
from app.orchestration.orchestrator import _upsert_memory_location

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("backfill")

async def backfill():
    engine = get_async_engine()
    geocoder = LocationIQGeocoder()

    async with AsyncSession(engine) as session:
        # Clear previous incorrect 'unknown_location' if any
        await session.execute(text("DELETE FROM memory_locations;"))
        await session.execute(text("DELETE FROM locations;"))
        await session.commit()

        # Fetch all memories with their full payload
        res = await session.execute(text("""
            SELECT memory_id, payload
            FROM phase1_outputs
        """))
        rows = res.fetchall()
        logger.info("Found %d memories to process for location linking", len(rows))

        known_venues_and_cities = [
            ("the art cafe", "The Art Cafe, Dehradun"),
            ("art cafe", "The Art Cafe, Dehradun"),
            ("café bistro", "Café Bistro, Dehradun"),
            ("cafe bistro", "Café Bistro, Dehradun"),
            ("rumors daradul", "Rumors Daradul, Dehradun"),
            ("daradul", "Dehradun"),
            ("german bakery", "German Bakery, Koregaon Park, Pune"),
            ("koregao park", "Koregaon Park, Pune"),
            ("koregaon park", "Koregaon Park, Pune"),
            ("panjim", "Panjim, Goa"),
            ("bidholi", "Bidholi, Dehradun"),
            ("rajpur road", "Rajpur Road, Dehradun"),
            ("mussoorie", "Mussoorie, Uttarakhand"),
            ("kanatal", "Kanatal, Uttarakhand"),
            ("rishikesh", "Rishikesh, Uttarakhand"),
            ("tungnath", "Tungnath, Uttarakhand"),
            ("chakrata", "Chakrata, Uttarakhand"),
            ("dehradun", "Dehradun, Uttarakhand"),
            ("goa", "Goa, India"),
            ("pune", "Pune, Maharashtra"),
            ("delhi", "Delhi, India"),
            ("indiranagar", "Indiranagar, Bengaluru"),
            ("bengaluru", "Bengaluru, Karnataka"),
            ("mumbai", "Mumbai, Maharashtra"),
            ("palampur", "Palampur, Himachal Pradesh"),
            ("darjeeling", "Darjeeling, West Bengal"),
            ("jaipur", "Jaipur, Rajasthan"),
            ("gwalior", "Gwalior, Madhya Pradesh"),
        ]

        linked_count = 0
        for r in rows:
            mid = r.memory_id
            payload = r.payload or {}
            content = payload.get("content", {})
            entities = payload.get("entities", {})
            user_context = payload.get("user_context", "") or content.get("user_context", "") or ""
            summary = content.get("summary", "") or ""
            clean_text = content.get("clean_text", "") or content.get("raw_text", "") or ""
            description = content.get("description", "") or ""
            combined_text = f"{user_context} {summary} {clean_text} {description}".lower()

            places_to_check = []
            for pl in entities.get("places", []) or []:
                if isinstance(pl, str) and pl.strip():
                    places_to_check.append(pl.strip())
            for loc in entities.get("locations", []) or []:
                if isinstance(loc, str) and loc.strip():
                    places_to_check.append(loc.strip())

            # Check specific venue/city matches in combined_text
            geo_found = None
            for key, display_lookup in known_venues_and_cities:
                if key in combined_text:
                    geo = geocoder.geocode(display_lookup)
                    if geo and geo.get("latitude") and geo.get("longitude"):
                        geo_found = geo
                        break

            # If not matched via known table, check entities
            if not geo_found:
                for pl in places_to_check:
                    geo = geocoder.geocode(pl)
                    if geo and geo.get("latitude") and geo.get("longitude"):
                        geo_found = geo
                        break

            if geo_found:
                await _upsert_memory_location(session, mid, geo_found)
                linked_count += 1

        await session.commit()
        logger.info("Successfully linked %d memories with distinct spatial locations!", linked_count)

if __name__ == "__main__":
    asyncio.run(backfill())
