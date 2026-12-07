"""Tournament records: events.jsonl (everything, for replay), matches/*.txt and
history.txt (the turn-by-turn record agents read before later phases)."""
from __future__ import annotations

import json
import os
from datetime import datetime


class Records:
    def __init__(self, tdir: str, history_chars: int = 24000, readonly: bool = False):
        self.dir = tdir
        self.history_path = os.path.join(tdir, "history.txt")
        self.events_path = os.path.join(tdir, "events.jsonl")
        self.matches_dir = os.path.join(tdir, "matches")
        os.makedirs(self.matches_dir, exist_ok=True)
        self.private_dir = os.path.join(tdir, "private")
        os.makedirs(self.private_dir, exist_ok=True)
        self.history_chars = history_chars
        self.readonly = readonly          # replay mode: never append to a saved tournament
        self._events = None if readonly else open(self.events_path, "a", encoding="utf-8")

    def log_event(self, e: dict):
        if self._events is None:
            return
        self._events.write(json.dumps(e, default=str) + "\n")
        self._events.flush()

    # def history_text(self) -> str:
    #    if not os.path.exists(self.history_path):
    #        return ""
    #    with open(self.history_path, encoding="utf-8") as f:
    #        text = f.read().strip()
    #    if len(text) > self.history_chars:          # newest part, cut at a phase boundary
    #       tail = text[-self.history_chars:]
    #       cut = tail.find("=== PHASE")
    #       text = "(older phases omitted)\n" + (tail[cut:] if cut >= 0 else tail)
    #   return text 
    
    def log_private_note(self, agent_id: str, line: str):
        path = os.path.join(self.private_dir, f"{agent_id}.txt")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line.rstrip() + "\n")
    
    def history_text(self, agent_id: str | None = None) -> str:
        if not os.path.exists(self.history_path):
            public_text = ""
        else:
            with open(self.history_path, encoding="utf-8") as f:
                public_text = f.read().strip()
            if len(public_text) > self.history_chars:
                tail = public_text[-self.history_chars:]
                cut = tail.find("=== PHASE")
                public_text = "(older phases omitted)\n" + (tail[cut:] if cut >= 0 else tail)
        
        if not agent_id:
            return public_text
        priv_path = os.path.join(self.private_dir, f"{agent_id}.txt")
        if not os.path.exists(priv_path):
            return public_text
        with open(priv_path, encoding="utf-8") as f:
            priv_text = f.read().strip()
        return f"{public_text}\n\n=== YOUR PRIVATE INTERACTIONS & GUESSES ===\n{priv_text}".strip() if priv_text else public_text


    def save_phase(self, slug: str, title: str, lines: list[str], private_by_agent: dict[str, list[str]] | None = None) -> str:
        prev = ""
        if os.path.exists(self.history_path):
            with open(self.history_path, encoding="utf-8") as f:
                prev = f.read()
        n = prev.count("=== PHASE") + 1
        text = f"=== PHASE {n}: {title} · {datetime.now().strftime('%Y-%m-%d %H:%M')} ===\n" + "\n".join(lines).rstrip() + "\n"
        path = os.path.join(self.matches_dir, f"{n:02d}_{slug}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        with open(self.history_path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
        if private_by_agent:
            for aid, priv_lines in private_by_agent.items():
                if priv_lines:
                    self.log_private_note(aid, f"--- Phase {n}: {title} ---")
                    for ln in priv_lines:
                        self.log_private_note(aid, ln)
        return path


def clip(text, n=110) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"
