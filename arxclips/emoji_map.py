"""Keyword emoji map and power words for the rules-only caption plan.

EMOJI_KEYWORD_MAP, POWER_WORDS, normalize_token and _singularize are taken from
SupoClip's emoji_captions.py (AGPL-3.0, via Arx Clips). The GTA, roast and
politics entries at the end are additions for this channel.
"""

from __future__ import annotations

import re
from typing import Dict, Optional, Set

EMOJI_KEYWORD_MAP: Dict[str, str] = {
    # money / business
    "money": "💰", "cash": "💵", "dollar": "💵", "dollars": "💵", "rich": "🤑",
    "wealth": "💰", "wealthy": "💰", "millionaire": "🤑", "billionaire": "🤑",
    "million": "💰", "billion": "💰", "profit": "📈", "revenue": "📈",
    "income": "💵", "salary": "💸", "price": "🏷️", "cost": "💲", "free": "🆓",
    "invest": "📊", "investment": "📊", "investing": "📊", "stock": "📈",
    "stocks": "📈", "crypto": "🪙", "bitcoin": "₿", "business": "💼",
    "company": "🏢", "startup": "🚀", "deal": "🤝", "sale": "🛒", "buy": "🛒",
    "sell": "💸", "bank": "🏦", "tax": "🧾", "taxes": "🧾", "budget": "📒",
    "save": "🏦", "savings": "🏦", "debt": "💳", "fund": "💰",
    # growth / success / winning
    "growth": "📈", "grow": "📈", "growing": "📈", "scale": "📊", "success": "🏆",
    "successful": "🏆", "win": "🏆", "winning": "🏆", "winner": "🥇", "won": "🏆",
    "goal": "🎯", "goals": "🎯", "target": "🎯", "achieve": "✅", "result": "✅",
    "results": "✅", "best": "🥇", "first": "🥇", "top": "⬆️", "champion": "🏆",
    "level": "🆙", "upgrade": "⬆️", "boost": "🚀", "rocket": "🚀",
    # ideas / mind / learning
    "idea": "💡", "ideas": "💡", "think": "🤔", "thinking": "🤔", "thought": "💭",
    "smart": "🧠", "genius": "🧠", "brain": "🧠", "mind": "🧠", "learn": "📚",
    "learning": "📚", "study": "📚", "school": "🎓", "knowledge": "🧠",
    "lesson": "📖", "book": "📖", "books": "📚", "read": "📖", "question": "❓",
    "answer": "💡", "secret": "🤫", "truth": "💯", "fact": "📌", "facts": "💯",
    "remember": "🧠", "focus": "🎯", "discover": "🔍", "research": "🔬",
    # emotion / hype
    "love": "❤️", "loved": "❤️", "heart": "❤️", "amazing": "🤩", "incredible": "🤯",
    "insane": "🤯", "crazy": "🤯", "wow": "😮", "shocking": "😱", "scary": "😱",
    "fear": "😱", "happy": "😄", "happiness": "😄", "sad": "😢", "angry": "😡",
    "fire": "🔥", "hot": "🔥", "lit": "🔥", "cool": "😎", "perfect": "👌",
    "beautiful": "😍", "favorite": "⭐", "epic": "🤩", "magic": "✨",
    "powerful": "💪", "power": "⚡", "strong": "💪", "energy": "⚡",
    "stop": "✋", "warning": "⚠️", "danger": "⚠️", "boom": "💥", "explode": "💥",
    # time
    "time": "⏰", "today": "📅", "tomorrow": "📅", "now": "⏰", "fast": "⚡",
    "quick": "⚡", "quickly": "⚡", "instantly": "⚡", "minute": "⏱️",
    "minutes": "⏱️", "hour": "⏰", "hours": "⏰", "day": "📅", "days": "📅",
    "year": "📆", "years": "📆", "future": "🔮", "forever": "♾️", "deadline": "⏳",
    # people / social
    "people": "👥", "team": "🤝", "family": "👨‍👩‍👧", "friend": "🫂", "friends": "🫂",
    "everyone": "🙌", "everybody": "🙌", "you": "👉", "audience": "👀",
    "followers": "📲", "subscribe": "🔔", "viral": "📈", "famous": "🌟",
    "customer": "🛍️", "customers": "🛍️", "boss": "💼", "leader": "🫡",
    # work / hustle / health
    "work": "💼", "working": "💼", "hustle": "💪", "grind": "💪", "effort": "💪",
    "hard": "💪", "build": "🛠️", "building": "🏗️", "create": "🎨",
    "creating": "🎨", "health": "🏥", "healthy": "🥗", "food": "🍽️", "eat": "🍴",
    "gym": "🏋️", "workout": "🏋️", "muscle": "💪", "sleep": "😴", "water": "💧",
    "run": "🏃", "running": "🏃",
    # tech / world
    "ai": "🤖", "robot": "🤖", "tech": "💻", "technology": "💻", "computer": "💻",
    "phone": "📱", "internet": "🌐", "online": "🌐", "data": "📊", "code": "👨‍💻",
    "world": "🌍", "earth": "🌍", "global": "🌍", "space": "🚀", "science": "🔬",
    "game": "🎮", "games": "🎮", "music": "🎵", "video": "🎬", "movie": "🎬",
    "car": "🚗", "house": "🏠", "home": "🏠", "travel": "✈️", "light": "💡",
    "key": "🔑",
}

EMOJI_KEYWORD_MAP.update({
    # GTA and games
    "gta": "🎮", "rockstar": "⭐", "trailer": "🎬", "map": "🗺️", "police": "🚔",
    "cops": "🚔", "cop": "🚔", "heist": "💰", "gun": "🔫", "guns": "🔫",
    "delay": "⏳", "delayed": "⏳", "leak": "👀", "leaks": "👀", "leaked": "👀",
    "release": "📅", "console": "🎮", "pc": "💻", "miami": "🌴", "vice": "🌴",
    # roasting and reactions
    "dumb": "🤡", "stupid": "🤡", "clown": "🤡", "idiot": "🤡", "joke": "😂",
    "funny": "😂", "lol": "😂", "embarrassing": "🤦", "cringe": "😬",
    "lie": "🤥", "lied": "🤥", "lying": "🤥", "liar": "🤥", "fake": "🤥",
    "dead": "💀", "skull": "💀", "wild": "🤯",
    # news and politics
    "news": "📰", "media": "📺", "tv": "📺", "president": "🏛️", "election": "🗳️",
    "vote": "🗳️", "law": "⚖️", "court": "⚖️", "illegal": "🚨",
})

POWER_WORDS: Set[str] = {
    "never", "always", "everything", "nothing", "everyone", "nobody", "anyone",
    "best", "worst", "most", "biggest", "huge", "massive", "tiny", "every",
    "only", "first", "last", "free", "now", "today", "instantly", "forever",
    "guaranteed", "proven", "secret", "truth", "fact", "literally", "actually",
    "exactly", "must", "need", "stop", "warning", "danger", "critical", "key",
    "important", "remember", "mistake", "wrong", "right", "perfect", "ultimate",
    "powerful", "insane", "crazy", "incredible", "amazing", "shocking", "viral",
    "million", "billion", "thousand", "percent", "double", "triple", "ten",
}

_NORMALIZE_RE = re.compile(r"[^a-z0-9%$]+")


def normalize_token(text: str) -> str:
    """Lowercase a word and strip surrounding punctuation."""
    return _NORMALIZE_RE.sub("", (text or "").lower())


def _singularize(token: str) -> str:
    """Very small naive singular form for plural keyword matching."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("es") and not token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def lookup_emoji(word: str) -> Optional[str]:
    token = normalize_token(word).strip("$%")
    if not token:
        return None
    if token in EMOJI_KEYWORD_MAP:
        return EMOJI_KEYWORD_MAP[token]
    singular = _singularize(token)
    return EMOJI_KEYWORD_MAP.get(singular)


NEGATIVE_WORDS: Set[str] = {
    "wrong", "worst", "lie", "lied", "lying", "liar", "fake", "bad", "terrible",
    "awful", "fail", "failed", "failure", "dead", "die", "kill", "killed", "lost",
    "lose", "broke", "broken", "scam", "fraud", "illegal", "danger", "warning",
    "never", "nobody", "nothing", "hate", "stupid", "dumb", "delay", "delayed",
}
POSITIVE_WORDS: Set[str] = {
    "money", "cash", "rich", "win", "won", "winning", "best", "profit", "free",
    "true", "truth", "right", "perfect", "great", "love", "success", "million",
    "billion", "dollars",
}
HYPE_WORDS: Set[str] = {
    "insane", "crazy", "huge", "massive", "incredible", "amazing", "epic", "wild",
    "fire", "biggest", "literally",
}
