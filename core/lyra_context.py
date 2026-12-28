"""Local context candidates. Only an explicit, one-use selection crosses the wire."""
from collections import deque
from dataclasses import dataclass
import json
import re

from memory import config_manager, memory_manager

LIMIT = 3000
_STOP = set("a an and are be for from how i in is it my of on or please s the this to we what which with you your saya aku yang apa".split())
_FOLLOW = re.compile(r"(?:tell me more|go on|continue|what else|why|explain that|elaborate|lanjut|apa lagi)(?: please)?$")


def normalized(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def words(text):
    return set(normalized(text).split()) - _STOP


def followup(text):
    return bool(_FOLLOW.fullmatch(normalized(text)))


def _private(text):
    return (memory_manager._sensitive_fact("", text) or
            re.search(r"(?:/home/|file:/{2}|data:.*;base64|-----BEGIN|\[(?:attachment|file):|\x60{3})", text, re.I)
            or any(not c.isprintable() and c not in "\n\r\t" for c in text))


@dataclass(frozen=True, repr=False)
class Item:
    kind: str
    label: str
    text: str

    def record(self):
        return {"source":self.kind, "label":self.label, "text":self.text}


def facts():
    return [Item(row["category"],row["key"],row["value"])
            for row in memory_manager.confirmed_facts() if not _private(row["value"])]


def remember_request(text):
    match=re.fullmatch(r"(?i)(?:please )?(?:/remember|remember|ingat|make a note)(?: that| bahwa)? (.+)",text)
    if not match:
        return None
    name=re.fullmatch(r"(?i)(?:my name is|call me|nama saya|panggil aku) (.+)",match[1])
    if name:
        return "identity",name[1].strip(" .")
    return "notes",match[1]


def local_answer(role, text):
    """Local identity and explicit recall never require a key or consent."""
    query = re.sub(r"^(?:(?:hey|hi|hello|halo|hai|lyra|hades) )+", "", normalized(text))
    if query == role.name.casefold():
        return "Yes, sir?" if role.use_sir else "Yes?"
    if query in {"who are you","who is this","who am i talking to","who am i speaking to",
                 "what is your name","what s your name","whats your name","siapa kamu","siapa ini","siapa namamu"}:
        return ("Aku " if query.startswith("siapa") else "I’m ") + role.name.title() + "."
    if query in {"who am i","what is my name","what s my name","whats my name","do you know my name",
                 "siapa aku","siapa saya","siapa namaku","siapa nama saya"}:
        name = next((v.text for v in facts() if v.kind=="identity" and v.label=="name"),
                    config_manager.get_user_name())
        if not isinstance(name,str) or not re.fullmatch(r"[\w.'’ -]{1,60}",name) or _private(name):
            name = ""
        if name.strip().casefold() in ("","lyra","hades"):
            return "Set your preferred name in Memory." if not query.startswith("siapa") else "Atur nama panggilanmu di Memory."
        return ("Kamu " if query.startswith("siapa") else "You’re ") + name.strip() + "."
    match = re.fullmatch(r"(?:what is my|what s my|whats my|do you remember my|what do you remember about|recall) (.+)", query)
    if match:
        topic=words(match[1])
        hits=[f for f in facts() if topic and topic <= words(f.label)]
        if hits:
            return "\n".join(f"{v.label} · {v.text}" for v in hits[:4])
        if query.startswith(("recall ","do you remember ","what do you remember ")):
            return "I don't have a matching confirmed fact. You can add one in Memory."
    return ""


class Recent:
    """Small RAM-only pool. Never read message logs, file contents or saved sessions."""
    def __init__(self):
        self.items=deque(maxlen=6)

    def add(self,role,reply,question=None):
        if not reply.strip() or _private(reply) or (question is not None and _private(question)):
            return
        if question is None:
            item=Item("voice reply",role.name,reply[:900])
        else:
            item=Item("chat",role.name,"User: "+question[:360]+"\n"+role.name+": "+reply[:740])
        if not self.items or self.items[-1]!=item:
            self.items.append(item)

    def candidates(self,text):
        query=words(text)
        # Only explicit follow-ups and an empty Live review show unmatched turns.
        recent=list(reversed(self.items))
        if text and not followup(text):
            recent=[t for t in recent if query & words(t.text)]
        pool=recent+facts()
        def score(item):
            # Rank owner facts and settings locally, never preselect them.
            return len(query & words(item.label+" "+item.text)) + int(
                item.kind=="identity" and not query.isdisjoint({"name","identity","caller"}))
        return sorted(pool,key=score,reverse=True)[:64]


def encode(items):
    if not items:
        return ""
    return json.dumps([item.record() for item in items], ensure_ascii=False,indent=1)
