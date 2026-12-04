import argparse
from copy import deepcopy
import json

from tests.support import Match, make_draft


APPEALS = "/timing-appeals"


def rehearse_appeal(match, round_id, case, old_stop, old_finish):
    site = match.sites["A"]
    tick = match.clocks["A"].set
    opened = site.post(APPEALS + "/register", {
        "round_id": round_id,
        "completion_id": old_finish["completion"]["completion_id"],
        "stop_receipt_id": old_stop["receipt_id"],
        "operation_id": "register",
    })
    appeal_id = opened["appeal_id"]
    assert opened["mode"] in ("reserve", "at_receipt"), opened
    assert site.get(APPEALS + "/" + appeal_id, 202)["status"] == "waiting_ruling"
    match.finish("A", round_id, "Q", "q-finish", 202)
    request = {"registration": opened["registration"], "operation_id": "rule"}
    if case == "rejected":
        request.update(verdict="reject", reason="原记录无误")
    else:
        request.update(verdict="approve", corrected_end=3)
    ruled = match.desk.post(APPEALS + "/rule", request)
    deducted = 0 if case == "rejected" else 2
    assert ruled["deducted_seconds"] == deducted, ruled
    assert match.desk.get(APPEALS + "/" + appeal_id)["ruling"] == ruled["ruling"]

    next_started = case == "ordered" and opened["mode"] == "at_receipt"
    if case == "ordered":
        tick(10)
        match.clock("A", round_id, "Q", "q-start", "start", 200 if next_started else 409)
    tick(11 if case == "ordered" else 9)
    match.desk.stop()
    application = {"ruling": ruled["ruling"], "operation_id": "apply"}
    applied = site.post_losing_reply(APPEALS + "/apply", application)
    site.reopen()
    assert site.post(APPEALS + "/apply", application) == applied
    assert applied["appeal_id"] == appeal_id, applied

    supplement = {"appeal_id": appeal_id, "operation_id": "s-start", "action": "start"}
    receipts = []
    if case == "rejected" or next_started:
        expected = "rejected" if case == "rejected" else "record_only"
        assert applied["status"] == expected, applied
        site.post(APPEALS + "/supplement", supplement, 409)
    else:
        assert applied["status"] == "supplement_available", applied
        match.finish("A", round_id, "Q", "q-finish", 202)
        match.clock("A", round_id, "Q", "q-premature", "start", 409)
        start = 12 if case == "ordered" else 10
        tick(start)
        receipts.append(site.post(APPEALS + "/supplement", supplement)["receipt"])
        tick(start + 5)
        stop = dict(supplement, operation_id="s-stop", action="stop")
        receipts.append(site.post_losing_reply(APPEALS + "/supplement", stop)["receipt"])
        site.reopen()
        assert site.post(APPEALS + "/supplement", stop)["receipt"] == receipts[-1]
        assert receipts[-1]["interval"] == [start, start + 2], receipts
        assert receipts[-1]["elapsed"] == 2, receipts
        expected = "supplemented"

    assert site.get(APPEALS + "/" + appeal_id)["status"] == expected
    match.desk.start()
    proof = {"appeal_id": appeal_id, "registration": opened["registration"],
             "ruling": ruled["ruling"], "application": applied,
             "supplement_receipts": receipts}
    formal_old = 5 - deducted + (receipts[-1]["elapsed"] if receipts else 0)
    return next_started, formal_old, proof


def run(case):
    round_id = "appeal-" + case
    draft = make_draft(round_id, (("P", 5), ("Q", 6)), (("P", 5),))
    if case != "baseline":
        draft["appeal_seat"] = "A"
    with Match() as match:
        match.open_round(draft)
        tick = match.clocks["A"].set
        match.clock("A", round_id, "P", "p-start", "start")
        tick(8)
        old_stop = match.clock("A", round_id, "P", "p-stop", "stop")
        old_finish = match.finish("A", round_id, "P", "p-finish")
        assert old_stop["interval"] == [0, 5], old_stop
        assert old_finish["completion"]["elapsed"] == 5, old_finish
        if case == "baseline":
            match.clock("A", round_id, "P", "p-reopen", "start", 409)
            next_started, formal_old, proof = False, 5, None
        else:
            next_started, formal_old, proof = rehearse_appeal(
                match, round_id, case, old_stop, old_finish)

        if next_started:
            tick(13)
        else:
            start_next = 18 if case == "ordered" else 16
            tick(start_next)
            match.clock("A", round_id, "Q", "q-start", "start")
            tick(start_next + 3)
        match.clock("A", round_id, "Q", "q-stop", "stop")
        report = match.finish("A", round_id, "Q", "q-finish")["report"]
        assert match.clock("A", round_id, "P", "p-stop", "stop") == old_stop
        assert match.finish("A", round_id, "P", "p-finish") == old_finish
        if proof is not None:
            for field, value in proof.items():
                assert report["appeal"][field] == value, field
            stripped = deepcopy(report)
            del stripped["appeal"]
            match.submit(round_id, stripped, 409)
            if proof["supplement_receipts"]:
                altered = deepcopy(report)
                altered["appeal"]["supplement_receipts"][-1]["interval"][1] += 1
                match.submit(round_id, altered, 409)
        other = match.finish("B", round_id, "P", "b-finish")["report"]
        match.submit(round_id, other)
        pending = match.seal(round_id)
        assert pending["missing_seats"] == ["A"] and pending["volume_id"] is None, pending
        match.submit(round_id, report)
        volume = match.seal(round_id)
        assert volume["status"] == "sealed", volume
        segments = volume["seats"][0]["segments"]
        assert [row["seconds"] for row in segments] == [formal_old, 3], segments
        original = volume["sources"]["A"]["P"]
        assert original["completion"] == old_finish["completion"], original
        assert original["receipts"][-1] == old_stop, original
        if proof is not None:
            for field, value in proof.items():
                assert original["appeal"][field] == value, field
        match.desk.reopen()
        assert match.desk.get("/volumes/" + volume["volume_id"]) == volume
        print(json.dumps({"case": case, "volume_id": volume["volume_id"],
                          "official_segments": segments, "original_stop": old_stop,
                          "appeal": original.get("appeal")}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HTTP rehearsal for debate timing appeals")
    parser.add_argument("case", choices=("baseline", "early", "ordered", "rejected"))
    run(parser.parse_args().case)
