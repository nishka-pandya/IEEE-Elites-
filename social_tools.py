"""social_tools.py (Person B) - alliances, groups and private marks.

Everything here reads and changes the shared `world` dictionary. These are the
shapes of the records this file creates (agree on them with Person A):

PROPOSAL   world["proposals"][proposal_id] = {
    "id":            "P1",
    "kind":          "alliance" | "invite",
    "from":          agent id of the sender,
    "to":            agent id of the person being offered the alliance / invite
                     (also the only person who can answer it),
    "terms":         free text (alliances only; "" for invites),
    "visibility":    "public" | "group" | "private",
    "group_id":      the group being joined (invites only, else None),
    "status":        "pending" | "accepted" | "rejected" | "countered"
                     | "expired" | "cancelled",
    "round":         round it was created,
    "expires_round": last round in which it can still be answered,
}

GROUP      world["groups"][group_id] = {
    "id": "G1",
    "anchor": the agent who founded the group. This is only a record of who
              started it. It gives NO special powers, and it is not updated if
              that agent later leaves.
    "members": [agent ids],       # always 2 or more
    "formed_round": round the group was created,
}

MARK       world["agents"][caller_id]["marks"][target_id] = {
    "stance": "ally" | "neutral" | "enemy",
    "confidence": 0.0-1.0,
    "reason": short text,
    "history": [{"round", "stance", "confidence", "reason"}, ...],
}

NOTICE     world["notices"] = [{"round": 3, "to": [agent ids], "text": "..."}, ...]
           Short messages telling agents what happened (a proposal was rejected,
           someone left a group). Person A's log and the prompt builder can read them.

MINGLE LOG world["agents"][agent_id]["mingle_log"] = the last few conversations:
           [{"round", "with", "transcript": [{"speaker", "text"}, ...]}, ...]

Counters stored in world: "next_proposal_id", "next_group_id".
Optional setting in world: "round", "proposal_expiry_rounds" (default 2).
All the keys this file adds to `world` (proposals, notices, counters, llm logs)
are created on first use, so init_world does not need to know about them.

ROUND NUMBERS: Person A's execute_round adds 1 to world["round"] BEFORE it runs
the actions. So a tool that runs during round n sees world["round"] == n, while
between rounds (when agents are choosing, and when expire_proposals runs)
world["round"] is the last round that finished.

Every tool returns a dict. Success has "ok": True plus the keys from the spec.
Failure is {"ok": False, "error": "why"} and changes nothing.
"""
import copy

import movement   # Person A's file: in_interaction_range
from personality import ask_llm, build_prompt, get_llm   # used by mingle (Person B's own file)

STANCES = ("ally", "neutral", "enemy")
VISIBILITIES = ("public", "group", "private")
MAX_TEXT = 240                 # longest free-text field we store (matches Person A's limit)
DEFAULT_EXPIRY_ROUNDS = 2      # a proposal can be answered for this many rounds

MAX_EXCHANGES_CAP = 3     # no conversation can be longer than this, whatever the agent asks for
MAX_WORDS = 40            # longest single message
MAX_MINGLE_LOG = 5        # how many past conversations each agent remembers

# Light guidance given to each side of a conversation. It suggests what the chat
# is for, but does not force any question or topic.
MINGLE_GUIDANCE = (
    "\n\nYOU ARE IN A PRIVATE, SHORT CONVERSATION with {name} (id: {id}). "
    "It is a chance to get to know them: what they want, whether you can trust them, "
    "and whether an alliance could work. You do not have to ask anything in particular. "
    "Say what feels natural for you, and share or hold back as your personality suggests. "
    "Reply with plain text only (no JSON), at most 40 words."
)


# ---------------------------------------------------------------------------
# Small private helpers
# ---------------------------------------------------------------------------
def _error(message):
    return {"ok": False, "error": message}


def _clip(text, limit=MAX_TEXT):
    return str(text or "")[:limit]


def _find_group(world, agent_id):
    """The group this agent is in, or None."""
    for group in world.get("groups", {}).values():
        if agent_id in group["members"]:
            return group
    return None


def _next_id(world, counter_key, prefix):
    """Hand out ids like P1, P2... or G1, G2... using a counter stored in world."""
    n = world.get(counter_key, 1)
    world[counter_key] = n + 1
    return f"{prefix}{n}"


def _notify(world, to_ids, text):
    world.setdefault("notices", []).append(
        {"round": world.get("round", 0), "to": list(to_ids), "text": text})


def _has_open_proposal(world, agent_a, agent_b):
    """True if an unanswered proposal already exists between these two (either direction)."""
    for p in world.get("proposals", {}).values():
        if p["status"] == "pending" and {p["from"], p["to"]} == {agent_a, agent_b}:
            return True
    return False


def _cancel_open(world, agent_ids, except_id=None):
    """Cancel every unanswered proposal sent by or to these agents.
    Used when they have just joined a group and can no longer act on old offers."""
    for p in world.get("proposals", {}).values():
        if p["id"] != except_id and p["status"] == "pending" \
                and (p["from"] in agent_ids or p["to"] in agent_ids):
            p["status"] = "cancelled"


def _expiry(world):
    return world.get("proposal_expiry_rounds", DEFAULT_EXPIRY_ROUNDS)


# ---------------------------------------------------------------------------
# 1. propose_alliance
# ---------------------------------------------------------------------------
def propose_alliance(world, caller_id, target_id, terms, visibility="private"):
    """Offer an alliance to a nearby agent. Both of you must be outside any group.

    If the target accepts, a group is created with YOU recorded as its founder.
    Returns {"ok": True, "proposal_id": "P1", "status": "pending"}.
    """
    agents = world["agents"]
    if caller_id not in agents or target_id not in agents:
        return _error("unknown agent")
    if caller_id == target_id:
        return _error("you cannot ally with yourself")
    if _find_group(world, caller_id):
        return _error("you are already in a group; use invite_to_group to add people")
    if _find_group(world, target_id):
        return _error("the target is already in a group")
    if visibility not in VISIBILITIES:
        return _error(f"visibility must be one of {VISIBILITIES}")
    if not movement.in_interaction_range(world, caller_id, target_id):
        return _error("the target is out of range; move closer first")
    if _has_open_proposal(world, caller_id, target_id):
        return _error("there is already an unanswered proposal between you two")

    now = world.get("round", 0)
    proposal_id = _next_id(world, "next_proposal_id", "P")
    world.setdefault("proposals", {})[proposal_id] = {
        "id": proposal_id, "kind": "alliance",
        "from": caller_id, "to": target_id,
        "terms": _clip(terms), "visibility": visibility, "group_id": None,
        "status": "pending",
        "round": now, "expires_round": now + _expiry(world),
    }
    return {"ok": True, "proposal_id": proposal_id, "status": "pending"}


# ---------------------------------------------------------------------------
# 2. respond_to_alliance
# ---------------------------------------------------------------------------
def respond_to_alliance(world, caller_id, proposal_id, response, counter_terms=""):
    """Answer a proposal addressed to you: "accept", "reject" or "counter".

    Works for both kinds of proposal:
      - an alliance offered to you: accept -> a new group is created (the
        offerer is recorded as founder); counter -> a new proposal goes back
        to the offerer with your terms
      - a group invite addressed to you: accept -> you join the group
        (invites cannot be countered)

    You can only answer from the round after the proposal was made.
    Returns {"ok": True, "status": ..., "group_id": ...} (group_id only if you joined).
    """
    proposals = world.get("proposals", {})
    p = proposals.get(proposal_id)
    if p is None:
        return _error("no such proposal")
    if p["status"] != "pending":
        return _error(f"that proposal is already {p['status']}")
    if p["to"] != caller_id:
        return _error("that proposal is not addressed to you")
    if response not in ("accept", "reject", "counter"):
        return _error('response must be "accept", "reject" or "counter"')

    now = world.get("round", 0)
    if now <= p["round"]:
        return _error("you can answer from the next round")
    if now > p["expires_round"]:
        p["status"] = "expired"
        _notify(world, [p["from"]], f"Your proposal {proposal_id} to {p['to']} expired with no answer.")
        return _error("that proposal has expired")

    groups = world.setdefault("groups", {})

    # --- Reject ---------------------------------------------------------------
    if response == "reject":
        p["status"] = "rejected"
        _notify(world, [p["from"]], f"{caller_id} rejected your proposal {proposal_id}.")
        return {"ok": True, "status": "rejected"}

    # --- Counter (alliances only): close this one, send a new one back --------
    if response == "counter":
        if p["kind"] != "alliance":
            return _error("only alliance proposals can be countered")
        if not str(counter_terms).strip():
            return _error("a counter needs counter_terms")
        if _find_group(world, caller_id) or _find_group(world, p["from"]):
            p["status"] = "cancelled"
            return _error("one of you has joined a group; the proposal was cancelled")
        p["status"] = "countered"
        new_id = _next_id(world, "next_proposal_id", "P")
        proposals[new_id] = {
            "id": new_id, "kind": "alliance",
            "from": caller_id, "to": p["from"],
            "terms": _clip(counter_terms), "visibility": p["visibility"], "group_id": None,
            "status": "pending",
            "round": now, "expires_round": now + _expiry(world),
        }
        _notify(world, [p["from"]], f"{caller_id} countered your proposal {proposal_id} (new proposal {new_id}).")
        return {"ok": True, "status": "countered", "new_proposal_id": new_id}

    # --- Accept ---------------------------------------------------------------
    if _find_group(world, caller_id):
        p["status"] = "cancelled"
        return _error("you are already in a group")

    if p["kind"] == "alliance":
        if _find_group(world, p["from"]):
            p["status"] = "cancelled"
            return _error("the proposer has joined another group")
        group_id = _next_id(world, "next_group_id", "G")
        groups[group_id] = {
            "id": group_id, "anchor": p["from"],          # founder: a record only, no powers
            "members": [p["from"], caller_id], "formed_round": now,
        }
        joined = [p["from"], caller_id]
    else:                                                 # a group invite addressed to you
        group = groups.get(p["group_id"])
        if group is None:
            p["status"] = "cancelled"
            return _error("that group no longer exists")
        group["members"].append(caller_id)
        group_id = group["id"]
        joined = [caller_id]

    p["status"] = "accepted"
    _cancel_open(world, joined, except_id=proposal_id)    # old offers to/from new members lapse
    _notify(world, [p["from"]], f"{caller_id} accepted proposal {proposal_id}; group {group_id}.")
    return {"ok": True, "status": "accepted", "group_id": group_id}


# ---------------------------------------------------------------------------
# 3. invite_to_group
# ---------------------------------------------------------------------------
def invite_to_group(world, caller_id, group_id, target_id):
    """Invite a nearby, ungrouped agent into a group you belong to.

    Any member can invite. There is no approval step: the invite goes straight
    to the target, who answers with respond_to_alliance.

    Returns {"ok": True, "invite_id": ..., "status": "pending", "needs_member_approval": False}.
    (needs_member_approval is always False now; it is kept because the spec lists it.)
    """
    agents = world["agents"]
    group = world.get("groups", {}).get(group_id)
    if group is None:
        return _error("no such group")
    if caller_id not in group["members"]:
        return _error("you are not a member of that group")
    if target_id not in agents or target_id == caller_id:
        return _error("bad target")
    if _find_group(world, target_id):
        return _error("the target is already in a group")
    if not movement.in_interaction_range(world, caller_id, target_id):
        return _error("the target is out of range; move closer first")
    if _has_open_proposal(world, caller_id, target_id):
        return _error("there is already an unanswered invite between you two")

    now = world.get("round", 0)
    invite_id = _next_id(world, "next_proposal_id", "P")
    world.setdefault("proposals", {})[invite_id] = {
        "id": invite_id, "kind": "invite",
        "from": caller_id, "to": target_id,
        "terms": "", "visibility": "group", "group_id": group_id,
        "status": "pending",
        "round": now, "expires_round": now + _expiry(world),
    }
    return {"ok": True, "invite_id": invite_id, "status": "pending",
            "needs_member_approval": False}


# ---------------------------------------------------------------------------
# 4. leave_group
# ---------------------------------------------------------------------------
def leave_group(world, caller_id, group_id, announce=False):
    """Leave a group. If announce is True, the remaining members get a notice.

    A group needs at least 2 members, so if only one person would be left,
    the group is dissolved. Nobody takes over as leader, because there is none.
    Returns {"ok": True, "left": True, "group_id": ..., "dissolved": bool}.
    """
    groups = world.get("groups", {})
    group = groups.get(group_id)
    if group is None:
        return _error("no such group")
    if caller_id not in group["members"]:
        return _error("you are not a member of that group")

    group["members"].remove(caller_id)
    remaining = list(group["members"])
    dissolved = len(remaining) < 2

    for p in world.get("proposals", {}).values():
        if p["status"] != "pending" or p["group_id"] != group_id:
            continue
        # Invites the leaver sent, or any invite into a group that no longer exists
        if p["from"] == caller_id or dissolved:
            p["status"] = "cancelled"

    if dissolved:
        del groups[group_id]

    if announce and remaining:
        _notify(world, remaining, f"{caller_id} left group {group_id}."
                + (" The group has dissolved." if dissolved else ""))
    return {"ok": True, "left": True, "group_id": group_id, "dissolved": dissolved}


# ---------------------------------------------------------------------------
# 5. mark_agent
# ---------------------------------------------------------------------------
def mark_agent(world, caller_id, target_id, stance, confidence, reason):
    """Privately record how you see another agent: ally, neutral or enemy.

    Marks are only stored in the caller's own memory; nobody else sees them.
    Every change is kept in the mark's history.
    Returns {"ok": True, "previous_stance": ..., "changed": bool, "history_length": n}.
    """
    agents = world["agents"]
    if caller_id not in agents or target_id not in agents:
        return _error("unknown agent")
    if caller_id == target_id:
        return _error("you cannot mark yourself")
    if stance not in STANCES:
        return _error(f"stance must be one of {STANCES}")
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        return _error("confidence must be a number between 0 and 1")

    marks = agents[caller_id].setdefault("marks", {})
    entry = {"round": world.get("round", 0), "stance": stance,
             "confidence": confidence, "reason": _clip(reason)}
    old = marks.get(target_id)
    previous = old["stance"] if old else None

    if old:
        old.update(stance=stance, confidence=confidence, reason=entry["reason"])
        old["history"].append(entry)
    else:
        marks[target_id] = {"stance": stance, "confidence": confidence,
                            "reason": entry["reason"], "history": [entry]}
    return {"ok": True, "previous_stance": previous,
            "changed": previous != stance, "history_length": len(marks[target_id]["history"])}


# ---------------------------------------------------------------------------
# 6. get_marks
# ---------------------------------------------------------------------------
def get_marks(world, caller_id, target_id=None):
    """Look up your own marks, with history. Give target_id for just one agent.

    Returns {"ok": True, "marks": {target_id: {...}}}. The data is a copy, so
    changing it does not change the stored marks.
    """
    if caller_id not in world["agents"]:
        return _error("unknown agent")
    marks = world["agents"][caller_id].get("marks", {})
    if target_id is not None:
        found = marks.get(target_id)
        return {"ok": True, "marks": {target_id: copy.deepcopy(found)} if found else {}}
    return {"ok": True, "marks": copy.deepcopy(marks)}


# ---------------------------------------------------------------------------
# 7. mingle (free chat)
# ---------------------------------------------------------------------------
# Conversations are stored on each agent as agent["mingle_log"] (see the header).

def _limit_words(text, max_words=MAX_WORDS):
    """Cut a message down to at most max_words words (also removes extra line breaks)."""
    return " ".join(str(text or "").split()[:max_words])


def _remember_mingle(world, agent_id, other_id, transcript):
    """Store a conversation in an agent's memory, keeping only the most recent few."""
    log = world["agents"][agent_id].setdefault("mingle_log", [])
    log.append({"round": world.get("round", 0), "with": other_id,
                "transcript": copy.deepcopy(transcript)})
    del log[:-MAX_MINGLE_LOG]


def _mingle_reply(world, speaker_id, other_id, transcript, llm):
    """Ask `speaker_id`'s LLM to say the next line of the conversation, in character.

    The speaker sees: its personality prompt, the light guidance, its own private
    mark on the other agent (if any), its last conversation with them (if any),
    and the conversation so far. Returns the reply text, or "" if the call failed.
    """
    agents = world["agents"]
    speaker, other = agents[speaker_id], agents[other_id]

    system = build_prompt(speaker, world.get("past_summaries", {}).get(speaker_id, ""))
    system += MINGLE_GUIDANCE.format(name=other["name"], id=other_id)

    lines = []
    mark = speaker.get("marks", {}).get(other_id)
    if mark:
        lines.append(f"Your private mark on {other['name']}: {mark['stance']} "
                     f"({mark['confidence']:.1f}) because: {mark['reason']}")
    earlier = [m for m in speaker.get("mingle_log", []) if m["with"] == other_id]
    if earlier:
        last = earlier[-1]
        lines.append(f"You talked with {other['name']} before (round {last['round']}). "
                     f"Last thing said: {last['transcript'][-1]['text']}")
    lines.append("Conversation so far:")
    for turn in transcript:
        lines.append(f"{agents[turn['speaker']]['name']}: {turn['text']}")
    lines.append("\nYour reply:")

    reply = ask_llm(world, speaker_id, "mingle", system, "\n".join(lines), llm).strip()
    prefix = f"{speaker['name']}:"             # models sometimes start with their own name
    if reply.startswith(prefix):
        reply = reply[len(prefix):].strip()
    return _limit_words(reply)


def mingle(world, caller_id, target_id, opening_message, max_exchanges=2, llm=None):
    """Open a short, private, free-text conversation with a nearby agent.

    You write the opening message. Then the target replies (in their own
    personality), you follow up, and so on, for up to max_exchanges replies from
    the target (capped at MAX_EXCHANGES_CAP). Every message is limited to 40 words.
    Nothing is forced: neither side has to ask a particular question.

    Costs the CALLER one mingle slot, even if the target does not answer.
    Both of you keep the conversation in memory (the target only if it replied).

    Returns {"ok": True, "transcript": [{"speaker", "text"}, ...],
             "responded": bool, "slots_remaining": n}.
    Pass llm=... only in tests; otherwise it uses the model set with personality.set_llm.
    """
    agents = world["agents"]
    if caller_id not in agents or target_id not in agents:
        return _error("unknown agent")
    if caller_id == target_id:
        return _error("you cannot mingle with yourself")
    opening = _limit_words(opening_message)
    if not opening:
        return _error("opening_message cannot be empty")
    if not movement.in_interaction_range(world, caller_id, target_id):
        return _error("the target is out of range; move closer first")
    if agents[caller_id].get("mingle_slots", 0) <= 0:
        return _error("you have no mingle slots left")

    try:
        max_exchanges = int(max_exchanges)
    except (TypeError, ValueError):
        max_exchanges = 2
    max_exchanges = max(1, min(MAX_EXCHANGES_CAP, max_exchanges))

    llm = llm or get_llm()
    if llm is None:       # checked before spending the slot, so a setup mistake costs nothing
        raise ValueError("No LLM set. Call personality.set_llm(...) first, or pass llm=...")

    agents[caller_id]["mingle_slots"] -= 1
    transcript = [{"speaker": caller_id, "text": opening}]
    responded = False

    for i in range(max_exchanges):
        reply = _mingle_reply(world, target_id, caller_id, transcript, llm)
        if not reply:                           # the target said nothing (or the call failed)
            break
        responded = True
        transcript.append({"speaker": target_id, "text": reply})
        if i < max_exchanges - 1:               # the caller follows up, except after the last reply
            follow_up = _mingle_reply(world, caller_id, target_id, transcript, llm)
            if not follow_up:
                break
            transcript.append({"speaker": caller_id, "text": follow_up})

    _remember_mingle(world, caller_id, target_id, transcript)
    if responded:
        _remember_mingle(world, target_id, caller_id, transcript)

    return {"ok": True, "transcript": transcript, "responded": responded,
            "slots_remaining": agents[caller_id]["mingle_slots"]}


# ---------------------------------------------------------------------------
# Not one of the six tools, but needed: proposal expiry
# ---------------------------------------------------------------------------
def expire_proposals(world):
    """Mark old unanswered proposals as expired (counts as rejected) and tell the sender.

    A proposal made in round r can be answered in rounds r+1 and r+2, and
    expires before round r+3 (the length is world["proposal_expiry_rounds"]).
    main.py calls this once at the start of every round, BEFORE agents choose.
    At that moment world["round"] is the last round that finished, so the round
    about to be played is world["round"] + 1. The proposal has expired once that
    upcoming round is past its expires_round, which is the test written below.
    Returns the list of proposal ids that just expired.
    """
    now = world.get("round", 0)
    expired = []
    for p in world.get("proposals", {}).values():
        if p["status"] == "pending" and now >= p["expires_round"]:
            p["status"] = "expired"
            expired.append(p["id"])
            _notify(world, [p["from"]], f"Your proposal {p['id']} to {p['to']} expired with no answer.")
    return expired