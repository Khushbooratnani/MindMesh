import asyncio
import json
import os
import sys
import uuid
import httpx

sys.path.insert(0, "/home/coeai/mindmesh_copy/mindmesh/backend/phase1_text_to_json_ingestion")

from app.database.connection.session import get_session_maker
from app.services.auth_service import AuthService
from app.database.models.user import UserModel
from sqlalchemy import select, text

API_BASE = "http://127.0.0.1:8002"

async def main():
    print("=" * 80)
    print("MINDSEEK MASTER PIPELINE: LIVE END-TO-END DEBIAN VERIFICATION (PORT 8002)")
    print("=" * 80)

    # 1. Fetch authorized test user
    session_maker = get_session_maker()
    async with session_maker() as session:
        user_res = await session.execute(select(UserModel).limit(1))
        user_a = user_res.scalars().first()
        if not user_a:
            print("[FATAL] No user found in database.")
            sys.exit(1)

        auth_svc = AuthService(session)
        token_a, _ = await auth_svc.create_session(user_a.id)

    headers = {"Authorization": f"Bearer {token_a}", "Content-Type": "application/json"}
    print(f"[AUTH] User: {user_a.id} ({user_a.email})")

    report_data = {}

    async with httpx.AsyncClient(base_url=API_BASE, headers=headers, timeout=60.0) as client:
        # ------------------------------------------------------------------
        # TEST 1: RDR2 / Games Retrieval (Calibrated 0.40 threshold)
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 1: 'What did I say about RDR2?' (Specific Recall)")
        print("-" * 70)
        r1_th = await client.post("/api/v1/conversations", json={"title": "RDR2 Test"})
        assert r1_th.status_code == 201, f"Thread creation failed: {r1_th.text}"
        th1_id = r1_th.json()["id"]

        r1 = await client.post(f"/api/v1/conversations/{th1_id}/messages", json={"message": "What did I say about RDR2?"})
        assert r1.status_code == 200, f"Message failed: {r1.text}"
        init_msg1 = r1.json()
        results1 = init_msg1.get("results", [])
        answer1 = init_msg1.get("assistant_message", "")
        turn_type1 = init_msg1.get("turn_type")
        rdr2_found = any("rdr" in (r.get("clean_text") or r.get("summary") or "").lower() or "red dead" in (r.get("clean_text") or r.get("summary") or "").lower() for r in results1)
        accident_in_1 = any("activa" in (r.get("clean_text") or r.get("summary") or "").lower() for r in results1)

        print(f"Turn Type: {turn_type1}")
        print(f"Answer: {answer1}")
        print(f"Results Count: {len(results1)}")
        for idx, res in enumerate(results1):
            print(f"  [{idx+1}] Score: {res.get('similarity_score')} | {res.get('summary')[:80]}...")
        print(f"Target RDR2 Memory Found: {rdr2_found}")
        print(f"Activa Accident Distractor Excluded: {not accident_in_1}")

        report_data["test1"] = {
            "query": "What did I say about RDR2?",
            "turn_type": turn_type1,
            "answer": answer1,
            "results_count": len(results1),
            "rdr2_found": rdr2_found,
            "distractor_excluded": not accident_in_1,
            "scores": [r.get("similarity_score") for r in results1]
        }

        # ------------------------------------------------------------------
        # TEST 2: MAC Lipstick Retrieval (Calibrated threshold & zero clarification)
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 2: 'What lipstick did I mention?' (Specific Recall)")
        print("-" * 70)
        r2_th = await client.post("/api/v1/conversations", json={"title": "Lipstick Test"})
        assert r2_th.status_code == 201, f"Thread creation failed: {r2_th.text}"
        th2_id = r2_th.json()["id"]

        r2 = await client.post(f"/api/v1/conversations/{th2_id}/messages", json={"message": "What lipstick did I mention?"})
        assert r2.status_code == 200, f"Message failed: {r2.text}"
        init_msg2 = r2.json()
        results2 = init_msg2.get("results", [])
        answer2 = init_msg2.get("assistant_message", "")
        turn_type2 = init_msg2.get("turn_type")
        lipstick_found = any("lipstick" in (r.get("clean_text") or r.get("summary") or "").lower() or "nykaa" in (r.get("clean_text") or r.get("summary") or "").lower() for r in results2)

        print(f"Turn Type: {turn_type2}")
        print(f"Answer: {answer2}")
        print(f"Results Count: {len(results2)}")
        for idx, res in enumerate(results2):
            print(f"  [{idx+1}] Score: {res.get('similarity_score')} | {res.get('summary')[:80]}...")
        print(f"Target Lipstick Memory Found: {lipstick_found}")

        report_data["test2"] = {
            "query": "What lipstick did I mention?",
            "turn_type": turn_type2,
            "answer": answer2,
            "results_count": len(results2),
            "lipstick_found": lipstick_found,
            "scores": [r.get("similarity_score") for r in results2]
        }

        # ------------------------------------------------------------------
        # TEST 3: Multi-turn Topic Switching Isolation (Bag -> Lipstick -> Games)
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 3: Multi-turn Topic Switching (Bag -> Lipstick -> Games)")
        print("-" * 70)
        # Turn 1: Bag
        r3_thread = await client.post("/api/v1/conversations", json={"title": "Topic Switch Flow"})
        th3_id = r3_thread.json()["id"]
        t1_resp_raw = await client.post(f"/api/v1/conversations/{th3_id}/messages", json={"message": "I want a college bag."})
        t1_resp = t1_resp_raw.json()
        print(f"Turn 1 ('I want a college bag.'):")
        print(f"  Rewritten: {t1_resp.get('rewritten_query')}")
        print(f"  Slots: {t1_resp.get('active_slots')}")

        # Turn 2: Lipstick
        r3_turn2 = await client.post(f"/api/v1/conversations/{th3_id}/messages", json={"message": "Suggest lipstick."})
        t2_resp = r3_turn2.json()
        print(f"Turn 2 ('Suggest lipstick.'):")
        print(f"  Turn Type: {t2_resp.get('turn_type')}")
        print(f"  Assistant: {t2_resp.get('assistant_message')}")
        print(f"  Slots: {t2_resp.get('active_slots')}")
        print(f"  Suggested: {t2_resp.get('suggested_options')}")
        # Check no bag in slots
        bag_in_t2_slots = "bag" in str(t2_resp.get("active_slots", {}).get("target_concept", "")).lower()

        # Turn 3: Games
        r3_turn3 = await client.post(f"/api/v1/conversations/{th3_id}/messages", json={"message": "Suggest games."})
        t3_resp = r3_turn3.json()
        print(f"Turn 3 ('Suggest games.'):")
        print(f"  Turn Type: {t3_resp.get('turn_type')}")
        print(f"  Assistant: {t3_resp.get('assistant_message')}")
        print(f"  Slots: {t3_resp.get('active_slots')}")
        print(f"  Suggested: {t3_resp.get('suggested_options')}")
        lipstick_in_t3_slots = "lipstick" in str(t3_resp.get("active_slots", {}).get("target_concept", "")).lower()
        bag_in_t3_slots = "bag" in str(t3_resp.get("active_slots", {}).get("target_concept", "")).lower()

        print(f"Isolation Verification:")
        print(f"  Bag purged from Turn 2 slots: {not bag_in_t2_slots}")
        print(f"  Lipstick & Bag purged from Turn 3 slots: {not lipstick_in_t3_slots and not bag_in_t3_slots}")

        report_data["test3"] = {
            "turn1": {"msg": "I want a college bag.", "slots": t1_resp.get("active_slots")},
            "turn2": {"msg": "Suggest lipstick.", "turn_type": t2_resp.get("turn_type"), "slots": t2_resp.get("active_slots"), "bag_purged": not bag_in_t2_slots},
            "turn3": {"msg": "Suggest games.", "turn_type": t3_resp.get("turn_type"), "slots": t3_resp.get("active_slots"), "lipstick_purged": not lipstick_in_t3_slots}
        }

        # ------------------------------------------------------------------
        # TEST 4: Sentiment Safety & Warnings (HRX Bag)
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 4: Sentiment-Aware Warning for Negative Memories (HRX Bag)")
        print("-" * 70)
        r4 = await client.post("/api/v1/memories/search", json={"query": "Suggest college bags", "top_k": 5})
        assert r4.status_code == 200, f"Search failed: {r4.text}"
        data4 = r4.json()
        ans4 = data4.get("answer", "")
        results4 = data4.get("results", [])
        has_warning = "negative" in ans4.lower() or "worst" in ans4.lower() or "avoid" in ans4.lower() or "caution" in ans4.lower()
        print(f"Search Answer: {ans4}")
        print(f"Negative Warning Present (Not Recommended Positively): {has_warning}")
        for idx, res in enumerate(results4):
            print(f"  [{idx+1}] Score: {res.get('similarity_score')} | {res.get('summary')[:80]}...")

        report_data["test4"] = {
            "query": "Suggest college bags",
            "answer": ans4,
            "negative_warning_present": has_warning,
            "results_count": len(results4)
        }

        # ------------------------------------------------------------------
        # TEST 5: Zero-Results & Unrelated Distractor Protection
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 5: Zero-Result Scenario (No Hallucination, Zero False Evidence)")
        print("-" * 70)
        r5 = await client.post("/api/v1/memories/search", json={"query": "quantum computing algorithms in antarctica", "top_k": 5})
        assert r5.status_code == 200, f"Search failed: {r5.text}"
        data5 = r5.json()
        print(f"Answer: {data5.get('answer')}")
        print(f"Grounded: {data5.get('grounded')}")
        print(f"Results Count: {len(data5.get('results', []))}")
        print(f"Zero Supporting Memories Displayed: {len(data5.get('results', [])) == 0}")

        report_data["test5"] = {
            "query": "quantum computing algorithms in antarctica",
            "answer": data5.get("answer"),
            "grounded": data5.get("grounded"),
            "results_count": len(data5.get("results", []))
        }

        # ------------------------------------------------------------------
        # TEST 6: Protected Features Regression
        # ------------------------------------------------------------------
        print("\n" + "-" * 70)
        print("TEST 6: Protected Feature Regression Checks")
        print("-" * 70)
        r_health = await client.get("/health")
        r_groups = await client.get("/api/v1/groups")
        r_inbox = await client.get("/api/v1/inbox")
        r_locker = await client.get("/api/v1/locker/status")

        print(f"/health status: {r_health.status_code}")
        print(f"/api/v1/groups status: {r_groups.status_code}")
        print(f"/api/v1/inbox status: {r_inbox.status_code}")
        print(f"/api/v1/locker/status status: {r_locker.status_code}")

        report_data["test6"] = {
            "health_status": r_health.status_code,
            "groups_status": r_groups.status_code,
            "inbox_status": r_inbox.status_code,
            "locker_status": r_locker.status_code,
        }

    # Save summary report JSON
    with open("/tmp/live_mindseek_master_report.json", "w") as f:
        json.dump(report_data, f, indent=2)

    print("\n" + "=" * 80)
    print("ALL LIVE VERIFICATION TESTS COMPLETED!")
    print("=" * 80)

if __name__ == "__main__":
    asyncio.run(main())
